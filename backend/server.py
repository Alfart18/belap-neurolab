"""Servidor local de NeuroLab Desktop (Hardware real + liblsl 1.18 + EEG + Tobii G3)."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import mimetypes
from pathlib import Path
import secrets
import shutil
import tempfile
from threading import Lock, Thread
import time
from urllib.parse import unquote, urlsplit
import webbrowser

import numpy as np
from PIL import Image
from plotly.offline import get_plotlyjs

from .adapters import AdapterRegistry, BitbrainLSLAdapter, TobiiProScreenAdapter, TobiiSparkBridgeManager
from .batch_runner import procesar_item_lote
from .eeg_analysis import ejecutar_pipeline_eeg, exportar_eeg_excel
from .experiments import ExperimentManager, construir_cola_ejecucion, importar_condiciones_csv
from .exporter import consolidar_lote, exportar, listar_historial
from .hal import (
    BITBRAIN_DEVICE_CATALOG,
    EXTERNAL_PLUGIN_CATALOG,
    BitbrainSimulatorManager,
    DeviceConfigStore,
    check_pc_readiness,
    open_windows_bluetooth_settings,
)
from .hardware import check_tobii_g3_network, scan_windows_hardware
from .lsl_recorder import RealLSLRecorder
from .multimodal_timeline import (
    calcular_evolucion_temporal_multimodal,
    exportar_timeline_csv,
    exportar_timeline_excel,
)
from .group_analysis import analizar_grupo_xdf, exportar_grupo_r_spss
from .fixation_locked import analizar_fusion_fixation_locked
from .parser import cargar, extraer_preview, leer_metadatos
from .repository import ResearchRepository
from .ring_analysis import ejecutar_pipeline_ring, exportar_ring_excel
from .senns_export import export_senns_format
from .sync_audit import auditar_sincronizacion_xdf
from .xdf_fusion import estimar_offset_xdf, exportar_xdf_solo, extraer_datos_tobii_desde_xdf
from .xdf_io import read_xdf, summarize_xdf

MIME_EXTRA = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".xdf": "application/octet-stream",
    ".xdfz": "application/gzip",
}


def decodificar_frame(data_url: str | None, ancho: int, alto: int):
    if not data_url:
        return None
    jpg = base64.b64decode(data_url.split(",", 1)[1], validate=True)
    with Image.open(BytesIO(jpg)) as img:
        if img.size != (ancho, alto):
            img = img.resize((ancho, alto))
        return np.array(img.convert("RGB"))[:, :, ::-1]


def iniciar_servidor(
    destino: str | Path = "datos_neurolab",
    puerto: int = 0,
    abrir: bool = False,
    usar_token: bool = True,
):
    proyecto_dir = Path(__file__).resolve().parent.parent
    frontend_dir = proyecto_dir / "frontend"
    salida = Path(destino).resolve()
    salida.mkdir(parents=True, exist_ok=True)
    eeg_export_dir = salida / "exportaciones_eeg"
    eeg_export_dir.mkdir(parents=True, exist_ok=True)
    ring_export_dir = salida / "exportaciones_ring"
    ring_export_dir.mkdir(parents=True, exist_ok=True)
    senns_export_dir = salida / "exportaciones_senns"
    senns_export_dir.mkdir(parents=True, exist_ok=True)

    recorder = RealLSLRecorder(salida / "grabaciones_xdf", dll_path=proyecto_dir / "libs" / "lsl.dll")
    config_store = DeviceConfigStore(salida)
    recorder.set_visual_filters({"notch_hz": config_store.get_all().get("power_line_freq", 60)})
    sim_mgr = BitbrainSimulatorManager(libs_dir=proyecto_dir / "libs")
    exp_mgr = ExperimentManager(salida)
    repo = ResearchRepository(salida)
    adapters = AdapterRegistry()
    adapters.register(BitbrainLSLAdapter(recorder, proyecto_dir))
    adapters.register(TobiiProScreenAdapter(recorder, proyecto_dir))
    tobii_bridge = TobiiSparkBridgeManager(proyecto_dir, lsl_engine=recorder.lsl, config_dir=salida)

    token = secrets.token_urlsafe(20) if usar_token else ""
    sesiones = tempfile.TemporaryDirectory(prefix="neurolab_ses_")
    base = Path(sesiones.name)
    eeg_uploads = base / "eeg_uploads"
    eeg_uploads.mkdir(exist_ok=True)
    active_rec_meta = {"participant": "P001", "session": "S001", "task": "Default", "devices": []}

    lotes: dict[str, dict] = {}
    lock = Lock()
    plotly_js_cache = {"bytes": None}

    def get_plotly_bytes() -> bytes:
        if plotly_js_cache["bytes"] is None:
            plotly_js_cache["bytes"] = get_plotlyjs().encode("utf-8")
        return plotly_js_cache["bytes"]

    def guardar_stream(handler: BaseHTTPRequestHandler, destino_archivo: Path):
        restante = int(handler.headers.get("Content-Length", "0"))
        with destino_archivo.open("wb") as f:
            while restante > 0:
                paquete = handler.rfile.read(min(1 << 20, restante))
                if not paquete:
                    raise ValueError("Carga incompleta del archivo.")
                f.write(paquete)
                restante -= len(paquete)

    class NeuroLabHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def respuesta(self, contenido="", tipo="text/plain; charset=utf-8", codigo=200):
            data = contenido.encode("utf-8") if isinstance(contenido, str) else contenido
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(data)

        def json_resp(self, obj, codigo=200):
            self.respuesta(json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8", codigo)

        def servir_archivo(self, ruta_archivo: Path):
            mime = MIME_EXTRA.get(ruta_archivo.suffix.lower()) or mimetypes.guess_type(ruta_archivo.name)[0] or "application/octet-stream"
            file_size = ruta_archivo.stat().st_size
            range_hdr = self.headers.get("Range")

            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr[6:].split(",", 1)[0].strip()
                try:
                    start_s, end_s = spec.split("-", 1)
                    if start_s == "":
                        suffix_len = int(end_s)
                        start = max(0, file_size - suffix_len)
                        end = file_size - 1
                    else:
                        start = int(start_s)
                        end = int(end_s) if end_s else file_size - 1
                    if start < 0 or start >= file_size or end < start:
                        raise ValueError("Rango fuera de límites")
                    end = min(end, file_size - 1)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return

                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Type", mime)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
                self.send_header("Content-Length", str(length))
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                try:
                    with ruta_archivo.open("rb") as f:
                        f.seek(start)
                        rem = length
                        while rem > 0:
                            chunk = f.read(min(65536, rem))
                            if not chunk:
                                break
                            self.wfile.write(chunk)
                            rem -= len(chunk)
                except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                    pass
                return

            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(file_size))
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            try:
                with ruta_archivo.open("rb") as f:
                    shutil.copyfileobj(f, self.wfile)
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass

        def ruta(self) -> list[str] | None:
            partes = unquote(urlsplit(self.path).path).split("/")
            if any(p in (".", "..") or "\\" in p for p in partes):
                return None
            if token:
                if len(partes) < 3 or partes[1] != token:
                    return None
                return partes[2:]
            return partes[1:]

        def do_GET(self):
            p = self.ruta()
            if p is None:
                return self.respuesta("Acceso no autorizado.", codigo=404)

            if p == [""] or p == []:
                self.server.client_seen = True
                self.server.client_closed = False
                self.server.last_client_ping = time.monotonic()
                return self.servir_archivo(frontend_dir / "index.html")

            if p == ["favicon.svg"]:
                return self.servir_archivo(frontend_dir / "favicon.svg")

            if p == ["plotly.min.js"]:
                return self.respuesta(get_plotly_bytes(), "application/javascript; charset=utf-8")

            if p == ["api", "historial"]:
                return self.json_resp({"items": listar_historial(salida), "carpeta": str(salida)})

            if p == ["api", "hardware", "scan"]:
                return self.json_resp(scan_windows_hardware())

            if p == ["api", "adapters", "status"]:
                adapters.discover_all(streams=recorder.get_status().get("streams", []))
                return self.json_resp({"adapters": adapters.status_all(), "tobii_bridge": tobii_bridge.get_status()})

            if p == ["api", "tobii", "bridge", "status"]:
                return self.json_resp(tobii_bridge.get_status())

            if p == ["api", "lsl", "status"]:
                return self.json_resp(recorder.get_status())

            if p == ["api", "lsl", "live-waves"]:
                return self.json_resp(recorder.get_live_monitor())

            if p == ["api", "lsl", "recordings"]:
                return self.json_resp({"items": recorder.list_recordings(), "carpeta": str(recorder.recordings_dir)})

            if len(p) == 4 and p[:3] == ["api", "lsl", "exports"]:
                ef = (senns_export_dir / p[3]).resolve()
                if senns_export_dir in ef.parents and ef.is_file():
                    return self.servir_archivo(ef)
                return self.respuesta("Archivo de exportación no encontrado.", codigo=404)

            if p == ["api", "hal", "catalog"]:
                return self.json_resp({
                    "bitbrain": [v.to_dict() for v in BITBRAIN_DEVICE_CATALOG.values()],
                    "external": [v.to_dict() for v in EXTERNAL_PLUGIN_CATALOG.values()],
                    "config": config_store.get_all(),
                    "simulated": sim_mgr.list_status(),
                    "visual_filters": recorder.get_visual_filters(),
                })

            if p == ["api", "hal", "sim", "status"]:
                return self.json_resp({"items": sim_mgr.list_status()})

            if len(p) == 4 and p[:3] == ["api", "lsl", "recordings"]:
                rec_f = (recorder.recordings_dir / p[3]).resolve()
                if recorder.recordings_dir in rec_f.parents and rec_f.is_file():
                    return self.servir_archivo(rec_f)
                return self.respuesta("Grabación XDF no encontrada.", codigo=404)

            if len(p) == 4 and p[:3] == ["api", "eeg", "exports"]:
                ef = (eeg_export_dir / p[3]).resolve()
                if eeg_export_dir in ef.parents and ef.is_file():
                    return self.servir_archivo(ef)
                return self.respuesta("Archivo EEG no encontrado.", codigo=404)

            if len(p) == 4 and p[:3] == ["api", "ring", "exports"]:
                rf = (ring_export_dir / p[3]).resolve()
                if ring_export_dir in rf.parents and rf.is_file():
                    return self.servir_archivo(rf)
                return self.respuesta("Archivo Ring no encontrado.", codigo=404)

            if p == ["api", "research", "overview"]:
                return self.json_resp({
                    "studies": repo.list_studies(),
                    "participants": repo.list_participants(),
                    "sessions": repo.list_sessions(),
                })

            if p == ["api", "research", "export.csv"]:
                csv_txt = repo.export_sessions_csv()
                return self.respuesta(csv_txt, "text/csv; charset=utf-8", 200)

            if p == ["api", "experiments"]:
                return self.json_resp({"items": exp_mgr.list_experiments(), "runs": exp_mgr.list_runs()})

            if len(p) == 3 and p[:2] == ["api", "experiments"] and p[2] not in ("media", "save", "delete", "run-log"):
                try:
                    return self.json_resp(exp_mgr.get_experiment(p[2]))
                except FileNotFoundError:
                    return self.respuesta("Experimento no encontrado.", codigo=404)

            if len(p) == 4 and p[:3] == ["api", "experiments", "media"]:
                mf = (exp_mgr.media_dir / p[3]).resolve()
                if exp_mgr.media_dir in mf.parents and mf.is_file():
                    return self.servir_archivo(mf)
                return self.respuesta("Estímulo no encontrado.", codigo=404)

            if len(p) == 4 and p[:3] == ["api", "experiments", "runs"]:
                rf = (exp_mgr.runs_dir / p[3]).resolve()
                if exp_mgr.runs_dir in rf.parents and rf.is_file():
                    return self.servir_archivo(rf)
                return self.respuesta("Archivo de ejecución no encontrado.", codigo=404)

            if p[0] in ("css", "js", "assets"):
                f = frontend_dir.joinpath(*p).resolve()
                if frontend_dir in f.parents and f.is_file():
                    return self.servir_archivo(f)

            if len(p) >= 3 and p[0] == "informes":
                raiz_inf = (salida / p[1]).resolve()
                if salida in raiz_inf.parents and raiz_inf.is_dir():
                    f = raiz_inf.joinpath(*p[2:]).resolve()
                    if (raiz_inf in f.parents or f == raiz_inf) and f.is_file():
                        return self.servir_archivo(f)

            self.respuesta("Recurso no encontrado.", codigo=404)

        def tarea(self):
            p = self.ruta()
            if p is None:
                return self.respuesta("Acceso no autorizado.", codigo=404)

            if p == ["sesion"] and self.command == "POST":
                sid = secrets.token_hex(16)
                (base / sid).mkdir()
                return self.respuesta(sid)

            # ---- Heartbeat de ciclo de vida de ventana cliente ----
            if p == ["api", "client", "ping"] and self.command == "POST":
                self.server.client_seen = True
                self.server.client_closed = False
                self.server.last_client_ping = time.monotonic()
                return self.json_resp({"ok": True})

            if p == ["api", "client", "bye"] and self.command == "POST":
                self.server.client_closed = True
                return self.json_resp({"ok": True})

            # ---- Puente LSL nativo para Tobii Pro Spark (60/33 Hz) ----
            if len(p) == 4 and p[:3] == ["api", "tobii", "bridge"] and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(clen)) if clen > 0 else {}
                if p[3] == "start":
                    st = tobii_bridge.start(
                        python_path=req.get("python_path"),
                        frequency_hz=float(req.get("frequency_hz") or 60.0),
                        address=str(req.get("address") or ""),
                        simulate=bool(req.get("simulate", False)),
                    )
                    if st.get("running"):
                        try:
                            recorder.discover_streams(timeout=0.5)
                        except Exception:
                            pass
                    return self.json_resp(st)
                if p[3] == "stop":
                    st = tobii_bridge.stop()
                    return self.json_resp(st)

            # ---- Hardware Tobii G3 en red ----
            if p == ["api", "hardware", "tobii-check"] and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(clen)) if clen > 0 else {}
                return self.json_resp(check_tobii_g3_network(req.get("host", "192.168.75.51")))

            # ---- HAL SennsLite V2.0 (Catálogo, Configuración, PC Check, Bluetooth y Simulador) ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "hal" and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(clen)) if clen > 0 else {}

                if p[2] == "config":
                    cfg = config_store.update_settings(req_json)
                    recorder.set_visual_filters({"notch_hz": cfg.get("power_line_freq", 60)})
                    return self.json_resp({"ok": True, "config": cfg})

                if p[2] == "devices" and len(p) == 4 and p[3] == "save":
                    dev = config_store.save_device(req_json)
                    return self.json_resp({"ok": True, "device": dev, "config": config_store.get_all()})

                if p[2] == "devices" and len(p) == 4 and p[3] == "delete":
                    devs = config_store.delete_device(str(req_json.get("uuid") or ""))
                    return self.json_resp({"ok": True, "devices": devs, "config": config_store.get_all()})

                if p[2] == "pc-check":
                    return self.json_resp(check_pc_readiness(strict_sleep_device=bool(req_json.get("strict_sleep_device", False))))

                if p[2] == "bt-settings":
                    return self.json_resp(open_windows_bluetooth_settings())

                if p[2] == "sim" and len(p) == 4:
                    if p[3] == "start":
                        st = sim_mgr.start_device(
                            device_type=str(req_json.get("device_type") or "bth_diadem_ec"),
                            name=str(req_json.get("name") or ""),
                            layout=req_json.get("layout") or None,
                            power_line_hz=int(config_store.get_all().get("power_line_freq", 60)),
                        )
                        return self.json_resp({"ok": True, "device": st, "simulated": sim_mgr.list_status()})
                    if p[3] == "stop":
                        rem = sim_mgr.stop_device(req_json.get("device_id") or None)
                        return self.json_resp({"ok": True, "simulated": rem})
                    if p[3] == "quality":
                        st = sim_mgr.set_quality(
                            str(req_json.get("device_id") or ""),
                            int(req_json.get("channel_index", 0)),
                            int(req_json.get("level", 1)),
                        )
                        return self.json_resp({"ok": True, "device": st, "simulated": sim_mgr.list_status()})

            # ---- Análisis EEG (Preprocesamiento + PSD + ERP N200/P300) ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "eeg":
                if p[2] == "upload" and self.command == "PUT":
                    orig = self.headers.get("X-File-Name") or "registro.xdf"
                    eid = secrets.token_hex(8)
                    ext = Path(orig).suffix.lower()
                    if ext not in (".xdf", ".xdfz", ".edf"):
                        ext = ".xdf"
                    dst = eeg_uploads / f"{eid}_{Path(orig).stem}{ext}"
                    guardar_stream(self, dst)
                    return self.json_resp({"ok": True, "upload_id": dst.name, "file_name": orig})

                if p[2] == "analyze" and self.command == "POST":
                    req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    source = req.get("source", "recording")
                    fname = str(req.get("file_name") or "")
                    if source == "upload":
                        target = (eeg_uploads / fname).resolve()
                        if eeg_uploads not in target.parents or not target.is_file():
                            raise ValueError("Archivo XDF subido no encontrado.")
                    else:
                        target = (recorder.recordings_dir / fname).resolve()
                        if recorder.recordings_dir not in target.parents or not target.is_file():
                            raise ValueError(f"Grabación XDF no encontrada: {fname}")

                    res = ejecutar_pipeline_eeg(
                        target,
                        l_freq=float(req.get("l_freq", 0.1)),
                        h_freq=float(req.get("h_freq", 30.0)),
                        notch_hz=float(req.get("notch_hz", 60.0)),
                        resample_hz=float(req.get("resample_hz", 128.0)),
                        avg_ref=bool(req.get("avg_ref", True)),
                        erp_patterns=req.get("erp_patterns") or None,
                        erp_reject_uv=float(req.get("erp_reject_uv", 100.0)),
                    )
                    xl_path = exportar_eeg_excel(res, eeg_export_dir)
                    res["excel_url"] = f"api/eeg/exports/{xl_path.name}"
                    return self.json_resp(res)

                if p[2] == "timeline" and self.command == "POST":
                    req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    source = req.get("source", "recording")
                    fname = str(req.get("file_name") or "")
                    if source == "upload":
                        target = (eeg_uploads / fname).resolve()
                        if eeg_uploads not in target.parents or not target.is_file():
                            raise ValueError("Archivo XDF subido no encontrado.")
                    else:
                        target = (recorder.recordings_dir / fname).resolve()
                        if recorder.recordings_dir not in target.parents or not target.is_file():
                            raise ValueError(f"Grabación XDF no encontrada: {fname}")

                    tl = calcular_evolucion_temporal_multimodal(
                        target,
                        window_s=float(req.get("window_s", 2.0)),
                        step_s=float(req.get("step_s", 0.5)),
                        l_freq=float(req.get("l_freq", 0.1)),
                        h_freq=float(req.get("h_freq", 30.0)),
                        notch_hz=float(req.get("notch_hz", 60.0)),
                        resample_hz=float(req.get("resample_hz", 128.0)),
                        avg_ref=bool(req.get("avg_ref", True)),
                        artifact_uv=float(req.get("artifact_uv", 150.0)),
                    )
                    csv_path = exportar_timeline_csv(tl, eeg_export_dir)
                    xl_path = exportar_timeline_excel(tl, eeg_export_dir)
                    tl["csv_url"] = f"api/eeg/exports/{csv_path.name}"
                    tl["excel_url"] = f"api/eeg/exports/{xl_path.name}"
                    return self.json_resp(tl)

            # ---- Análisis Grupal Multi-Participante (Grand Average + Estadística A vs B) ----
            if p == ["api", "group", "analyze"] and self.command == "POST":
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                fnames = [str(f).strip() for f in (req.get("file_names") or []) if str(f).strip()]
                targets = []
                for fn in fnames:
                    tpath = (recorder.recordings_dir / fn).resolve()
                    if recorder.recordings_dir in tpath.parents and tpath.is_file():
                        targets.append(tpath)
                if not targets:
                    raise ValueError("No se encontraron grabaciones XDF válidas para consolidar.")
                res_g = analizar_grupo_xdf(
                    targets,
                    repo=repo,
                    window_s=float(req.get("window_s", 2.0)),
                    step_s=float(req.get("step_s", 0.5)),
                    l_freq=float(req.get("l_freq", 0.1)),
                    h_freq=float(req.get("h_freq", 30.0)),
                    notch_hz=float(req.get("notch_hz", 60.0)),
                    resample_hz=float(req.get("resample_hz", 128.0)),
                    avg_ref=bool(req.get("avg_ref", True)),
                )
                csv_p, xl_p = exportar_grupo_r_spss(res_g, eeg_export_dir)
                res_g.pop("_master_rows", None)
                res_g["csv_url"] = f"api/eeg/exports/{csv_p.name}"
                res_g["excel_url"] = f"api/eeg/exports/{xl_p.name}"
                return self.json_resp(res_g)

            # ---- Fusión Fixation-Locked (Tobii Gaze + EEG + Bitbrain Ring por AOI) ----
            if p == ["api", "fusion", "fixation-locked"] and self.command == "POST":
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                source = req.get("source", "recording")
                fname = str(req.get("file_name") or "")
                if source == "upload":
                    target = (eeg_uploads / fname).resolve()
                    if eeg_uploads not in target.parents or not target.is_file():
                        raise ValueError("Archivo XDF subido no encontrado.")
                else:
                    target = (recorder.recordings_dir / fname).resolve()
                    if recorder.recordings_dir not in target.parents or not target.is_file():
                        raise ValueError(f"Grabación XDF no encontrada: {fname}")
                res_fl = analizar_fusion_fixation_locked(
                    target,
                    aois=req.get("aois"),
                    l_freq=float(req.get("l_freq", 0.5)),
                    h_freq=float(req.get("h_freq", 30.0)),
                    notch_hz=float(req.get("notch_hz", 60.0)),
                )
                return self.json_resp(res_fl)

            # ---- Experimentos ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "experiments":
                if p[2] == "media" and self.command == "PUT":
                    clen = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(clen) if clen > 0 else b""
                    orig_name = self.headers.get("X-File-Name") or "estimulo.png"
                    return self.json_resp(exp_mgr.save_media(orig_name, raw))
                if self.command == "POST":
                    clen = int(self.headers.get("Content-Length", "0"))
                    req_json = json.loads(self.rfile.read(clen)) if clen > 0 else {}
                    if p[2] == "save":
                        saved = exp_mgr.save_experiment(req_json)
                        return self.json_resp({"ok": True, "experiment": saved, "items": exp_mgr.list_experiments()})
                    if p[2] == "import-conditions":
                        blocks = importar_condiciones_csv(str(req_json.get("csv_text") or ""))
                        return self.json_resp({"ok": True, "bloques": blocks, "count": len(blocks)})
                    if p[2] == "delete":
                        exp_mgr.delete_experiment(str(req_json.get("id") or ""))
                        return self.json_resp({"ok": True, "items": exp_mgr.list_experiments()})
                    if p[2] == "run-log":
                        res = exp_mgr.save_run_log(req_json)
                        return self.json_resp({"ok": True, **res, "runs": exp_mgr.list_runs()})
                    if p[2] == "plan":
                        exp_obj = req_json.get("experiment") or {}
                        part_id = str(req_json.get("participant") or "P001")
                        queue = construir_cola_ejecucion(exp_obj, participant_id=part_id)
                        return self.json_resp({"ok": True, "queue": queue, "participant": part_id})

            # ---- Adaptadores de hardware ----
            if p == ["api", "adapters", "discover"] and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(clen)) if clen > 0 else {}
                streams = recorder.discover_streams(timeout=float(req.get("timeout", 0.8)))
                adapters.discover_all(streams=streams)
                return self.json_resp({"streams": streams, "adapters": adapters.status_all(), "status": recorder.get_status()})

            # ---- Análisis Bitbrain Ring (EDA / BVP / ACC) ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "ring":
                if p[2] == "upload" and self.command == "PUT":
                    orig = self.headers.get("X-File-Name") or "ring.xdf"
                    rid = secrets.token_hex(8)
                    ext = Path(orig).suffix.lower()
                    if ext not in (".xdf", ".xdfz"):
                        ext = ".xdf"
                    dst = eeg_uploads / f"{rid}_{Path(orig).stem}{ext}"
                    guardar_stream(self, dst)
                    return self.json_resp({"ok": True, "upload_id": dst.name, "file_name": orig})

                if p[2] == "analyze" and self.command == "POST":
                    req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    source = req.get("source", "recording")
                    fname = str(req.get("file_name") or "")
                    if source == "upload":
                        target = (eeg_uploads / fname).resolve()
                        if eeg_uploads not in target.parents or not target.is_file():
                            raise ValueError("Archivo XDF subido no encontrado.")
                    else:
                        target = (recorder.recordings_dir / fname).resolve()
                        if recorder.recordings_dir not in target.parents or not target.is_file():
                            raise ValueError(f"Grabación XDF no encontrada: {fname}")
                    res = ejecutar_pipeline_ring(
                        target,
                        scr_thresh_uS=float(req.get("scr_thresh_uS", 0.03)),
                        motion_thresh_g=float(req.get("motion_thresh_g", 0.25)),
                    )
                    xl_path = exportar_ring_excel(res, ring_export_dir)
                    res["excel_url"] = f"api/ring/exports/{xl_path.name}"
                    return self.json_resp(res)

            # ---- Auditoría de sincronización multimodal XDF ----
            if p == ["api", "sync", "audit"] and self.command == "POST":
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                source = req.get("source", "recording")
                fname = str(req.get("file_name") or "")
                if source == "upload":
                    target = (eeg_uploads / fname).resolve()
                    if eeg_uploads not in target.parents or not target.is_file():
                        raise ValueError("Archivo XDF subido no encontrado.")
                else:
                    target = (recorder.recordings_dir / fname).resolve()
                    if recorder.recordings_dir not in target.parents or not target.is_file():
                        raise ValueError(f"Grabación XDF no encontrada: {fname}")
                audit = auditar_sincronizacion_xdf(target)
                if source != "upload":
                    try:
                        repo.update_session_sync(fname, audit["overall_status"])
                    except Exception:
                        pass
                return self.json_resp(audit)

            # ---- Gestión de Estudios, Participantes y Sesiones (SQLite) ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "research" and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req = json.loads(self.rfile.read(clen)) if clen > 0 else {}
                if len(p) == 3 and p[2] == "studies":
                    st_row = repo.create_study(req.get("code", ""), req.get("title", ""), req.get("description", ""))
                    return self.json_resp({"ok": True, "study": st_row, "studies": repo.list_studies()})
                if len(p) == 3 and p[2] == "participants":
                    p_row = repo.create_participant(
                        code=req.get("code", ""),
                        study_id=req.get("study_id"),
                        age=req.get("age"),
                        sex=req.get("sex", ""),
                        handedness=req.get("handedness", ""),
                        notes=req.get("notes", ""),
                    )
                    return self.json_resp({"ok": True, "participant": p_row, "participants": repo.list_participants()})
                if len(p) == 4 and p[2] == "participants" and p[3] == "upsert":
                    p_row = repo.upsert_participant(
                        code=req.get("code", ""),
                        study_id=req.get("study_id"),
                        study_code=req.get("study_code", ""),
                        age=req.get("age"),
                        sex=req.get("sex", ""),
                        handedness=req.get("handedness", ""),
                        notes=req.get("notes", ""),
                    )
                    return self.json_resp({"ok": True, "participant": p_row, "participants": repo.list_participants()})
                if len(p) == 3 and p[2] == "sessions":
                    s_row = repo.create_session(
                        participant_code=req.get("participant_code", "P001"),
                        study_id=req.get("study_id"),
                        session_code=req.get("session_code", "S001"),
                        task_name=req.get("task_name", "Default"),
                        protocol_id=req.get("protocol_id", ""),
                        devices=req.get("devices") or [],
                        xdf_file=req.get("xdf_file", ""),
                        eyetracking_file=req.get("eyetracking_file", ""),
                        sync_status=req.get("sync_status", "pending"),
                        notes=req.get("notes", ""),
                    )
                    return self.json_resp({"ok": True, "session": s_row, "sessions": repo.list_sessions()})

            # ---- Grabador LSL real (liblsl 1.18) ----
            if len(p) >= 3 and p[0] == "api" and p[1] == "lsl" and self.command == "POST":
                clen = int(self.headers.get("Content-Length", "0"))
                req_json = json.loads(self.rfile.read(clen)) if clen > 0 else {}

                if p[2] == "refresh":
                    streams = recorder.discover_streams(timeout=float(req_json.get("timeout", 0.8)))
                    adapters.discover_all(streams=streams)
                    return self.json_resp({"streams": streams, "adapters": adapters.status_all(), "status": recorder.get_status()})

                if p[2] == "monitor" and len(p) == 4:
                    if p[3] == "start":
                        return self.json_resp(
                            recorder.start_live_monitor(
                                str(req_json.get("uid") or ""),
                                exclusive=bool(req_json.get("exclusive", False)),
                            )
                        )
                    if p[3] == "stop":
                        uid_opt = req_json.get("uid") or None
                        recorder.stop_live_monitor(str(uid_opt) if uid_opt else None)
                        return self.json_resp(recorder.get_live_monitor())

                if p[2] == "start":
                    st = recorder.start_recording(
                        stream_uids=req_json.get("stream_uids") or [],
                        participant=req_json.get("participant", "P001"),
                        session=req_json.get("session", "S001"),
                        task=req_json.get("task", "Default"),
                        run=req_json.get("run", "001"),
                        compress=bool(req_json.get("compress", False)),
                    )
                    active_rec_meta["participant"] = req_json.get("participant", "P001")
                    active_rec_meta["session"] = req_json.get("session", "S001")
                    active_rec_meta["task"] = req_json.get("task", "Default")
                    active_rec_meta["devices"] = [
                        s["name"] for s in st.get("active_stats", []) if s["uid"] != "neurolab_markers"
                    ]
                    return self.json_resp(st)

                if p[2] == "stop":
                    stopped = recorder.stop_recording()
                    sync_status = "pending"
                    if stopped.get("file_name"):
                        try:
                            aud = auditar_sincronizacion_xdf(recorder.recordings_dir / stopped["file_name"])
                            sync_status = aud["overall_status"]
                            stopped["sync_audit"] = aud
                        except Exception:
                            pass
                        try:
                            repo.create_session(
                                participant_code=active_rec_meta["participant"],
                                session_code=active_rec_meta["session"],
                                task_name=active_rec_meta["task"],
                                devices=active_rec_meta["devices"],
                                xdf_file=stopped["file_name"],
                                sync_status=sync_status,
                            )
                        except Exception:
                            pass
                    return self.json_resp(stopped)

                if p[2] == "marker":
                    ev = recorder.inject_marker(req_json.get("label", ""))
                    return self.json_resp({"ok": True, "marker": ev})

                if p[2] == "visual-filters":
                    vf = recorder.set_visual_filters(req_json)
                    return self.json_resp({"ok": True, "visual_filters": vf})

                if p[2] == "export-format":
                    fname = str(req_json.get("file_name") or "")
                    src = (recorder.recordings_dir / fname).resolve()
                    if recorder.recordings_dir not in src.parents or not src.is_file():
                        raise ValueError(f"Grabación XDF no encontrada: {fname}")
                    fmt = str(req_json.get("format") or config_store.get_all().get("csv_export_mode", "full"))
                    if fmt == "full":
                        fmt = "csv_full"
                    elif fmt == "lite":
                        fmt = "csv_lite"
                    out = export_senns_format(src, senns_export_dir, fmt=fmt)
                    out["download_url"] = f"api/lsl/exports/{out['zip_name']}"
                    return self.json_resp(out)

                if p[2] == "attach":
                    fname = str(req_json.get("file_name") or "")
                    src = (recorder.recordings_dir / fname).resolve()
                    if recorder.recordings_dir not in src.parents or not src.is_file():
                        raise ValueError(f"Grabación XDF no encontrada: {fname}")
                    sid = str(req_json.get("sid") or "")
                    if not sid or len(sid) != 32 or not (base / sid).is_dir():
                        sid = secrets.token_hex(16)
                        (base / sid).mkdir()
                    shutil.copy2(src, base / sid / "xdfdata")
                    (base / sid / "xdf_name.txt").write_text(src.name, encoding="utf-8")
                    xdf_d = read_xdf(base / sid / "xdfdata", synchronize_clocks=True)
                    xdf_d["file_name"] = src.name
                    ev_tobii = None
                    if (base / sid / "gazedata").is_file():
                        try:
                            _, _, ev_tobii = cargar(base / sid, origen=float(req_json.get("origen", 0.0)))
                        except Exception:
                            ev_tobii = None
                    return self.json_resp({"sid": sid, "summary": summarize_xdf(xdf_d), "sync": estimar_offset_xdf(ev_tobii, xdf_d)})

                if p[2] == "analyze":
                    fname = str(req_json.get("file_name") or "")
                    src = (recorder.recordings_dir / fname).resolve()
                    if recorder.recordings_dir not in src.parents or not src.is_file():
                        raise ValueError(f"Grabación XDF no encontrada: {fname}")
                    xdf_d = read_xdf(src, synchronize_clocks=True)
                    datos_gaze = extraer_datos_tobii_desde_xdf(xdf_d)
                    if datos_gaze is not None:
                        g_df, _, _ = datos_gaze
                        dur = max(0.2, float(g_df["t"].max() - g_df["t"].min())) if len(g_df) >= 2 else max(0.2, float(xdf_d["duration_s"]))
                        bloques = [{
                            "nombre": f"XDF · {src.stem}",
                            "frame_inicio": 0, "frame_fin": max(0, int(round(dur * 25)) - 1),
                            "fps": 25.0, "t_ini": 0.0, "t_fin": dur,
                            "recortar_aoi": False, "apartados": [], "frame_base": None,
                        }]
                        meta = {"participante": src.stem, "grabacion": src.name}
                        ruta = exportar(
                            datos_gaze, bloques, 1920, 1080, salida,
                            350.0, 100.0, 75.0, 0.0, modo_ivt="pixeles",
                            meta=meta, xdf_data=xdf_d, xdf_offset_s=0.0,
                        )
                        rep_id = ruta.parent.name
                        return self.json_resp({
                            "report_id": rep_id, "url": f"informes/{rep_id}/index.html",
                            "data_url": f"informes/{rep_id}/data.json",
                            "excel": f"informes/{rep_id}/resumen.xlsx",
                            "pdf": f"informes/{rep_id}/informe_detallado.pdf", "has_gaze": True,
                        })
                    return self.json_resp(exportar_xdf_solo(src, salida))

            # ---- Lotes (Batch) ----
            if len(p) >= 2 and p[0] == "lote":
                if p == ["lote", "iniciar"] and self.command == "POST":
                    bid = secrets.token_hex(16)
                    bdir = base / f"batch_{bid}"
                    out_dir = Path(tempfile.mkdtemp(dir=salida, prefix="tmp_lote_"))
                    bdir.mkdir()
                    with lock:
                        lotes[bid] = {"in_dir": bdir, "out_dir": out_dir, "items": []}
                    return self.respuesta(bid)

                bid = p[1]
                with lock:
                    lote = lotes.get(bid)
                if not lote:
                    return self.respuesta("Lote no encontrado.", codigo=404)

                if len(p) == 4 and self.command == "PUT" and p[3] in ("gazedata", "imudata", "eventdata", "participant", "recording.g3"):
                    idx_dir = lote["in_dir"] / f"item_{int(p[2]):04d}"
                    idx_dir.mkdir(exist_ok=True)
                    guardar_stream(self, idx_dir / p[3])
                    return self.respuesta("OK")

                if len(p) == 4 and self.command == "POST" and p[3] == "procesar":
                    idx = int(p[2])
                    idx_dir = lote["in_dir"] / f"item_{idx:04d}"
                    req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    ancho, alto = int(req["ancho"]), int(req["alto"])
                    frame_base = decodificar_frame(req.get("imagen"), ancho, alto)
                    item_record, resp_json = procesar_item_lote(idx, idx_dir, lote["out_dir"], req, frame_base)
                    with lock:
                        lote["items"].append(item_record)
                    return self.json_resp(resp_json)

                if len(p) == 3 and self.command == "POST" and p[2] == "finalizar":
                    with lock:
                        lote = lotes.pop(bid, None)
                    if not lote or not lote["items"]:
                        raise ValueError("No se procesó ninguna sesión en el lote.")
                    ruta = consolidar_lote(salida, lote["items"], lote["out_dir"])
                    shutil.rmtree(lote["in_dir"], ignore_errors=True)
                    rep_id = ruta.parent.name
                    return self.json_resp({
                        "report_id": rep_id, "url": f"informes/{rep_id}/index.html",
                        "data_url": f"informes/{rep_id}/data.json",
                        "excel": f"informes/{rep_id}/consolidado_lote.xlsx", "pdf": None,
                    })

            # ---- Sesión individual (Tobii G3 + XDF) ----
            if len(p) != 2 or len(p[0]) != 32 or any(c not in "0123456789abcdef" for c in p[0]):
                return self.respuesta("Ruta desconocida.", codigo=404)
            carpeta = base / p[0]
            if not carpeta.is_dir():
                return self.respuesta("Sesión caducada.", codigo=404)

            if self.command == "PUT" and p[1] in ("gazedata", "imudata", "eventdata", "participant", "recording.g3", "xdfdata"):
                guardar_stream(self, carpeta / p[1])
                if p[1] == "xdfdata":
                    (carpeta / "xdf_name.txt").write_text(self.headers.get("X-File-Name") or "grabacion.xdf", encoding="utf-8")
                return self.respuesta("OK")

            if self.command == "POST" and p[1] == "preview":
                return self.json_resp(extraer_preview(carpeta))

            if self.command == "POST" and p[1] == "xdf-preview":
                xdf_file = carpeta / "xdfdata"
                if not xdf_file.is_file():
                    raise ValueError("No hay archivo XDF cargado.")
                xdf_d = read_xdf(xdf_file, synchronize_clocks=True)
                if (carpeta / "xdf_name.txt").is_file():
                    xdf_d["file_name"] = (carpeta / "xdf_name.txt").read_text(encoding="utf-8").strip()
                ev_tobii = None
                if (carpeta / "gazedata").is_file():
                    try:
                        _, _, ev_tobii = cargar(carpeta, origen=0.0)
                    except Exception:
                        ev_tobii = None
                return self.json_resp({"summary": summarize_xdf(xdf_d), "sync": estimar_offset_xdf(ev_tobii, xdf_d)})

            if self.command == "POST" and p[1] == "xdf-analyze":
                xdf_file = carpeta / "xdfdata"
                if not xdf_file.is_file():
                    raise ValueError("No hay archivo XDF cargado.")
                fname = (carpeta / "xdf_name.txt").read_text(encoding="utf-8").strip() if (carpeta / "xdf_name.txt").is_file() else "sesion.xdf"
                tmp_named = carpeta / fname
                if tmp_named != xdf_file:
                    shutil.copy2(xdf_file, tmp_named)
                xdf_d = read_xdf(tmp_named, synchronize_clocks=True)
                datos_gaze = extraer_datos_tobii_desde_xdf(xdf_d)
                if datos_gaze is not None:
                    g_df, _, _ = datos_gaze
                    dur = max(0.2, float(g_df["t"].max() - g_df["t"].min())) if len(g_df) >= 2 else max(0.2, float(xdf_d["duration_s"]))
                    bloques = [{
                        "nombre": f"XDF · {Path(fname).stem}",
                        "frame_inicio": 0, "frame_fin": max(0, int(round(dur * 25)) - 1),
                        "fps": 25.0, "t_ini": 0.0, "t_fin": dur,
                        "recortar_aoi": False, "apartados": [], "frame_base": None,
                    }]
                    meta = {"participante": Path(fname).stem, "grabacion": fname}
                    ruta = exportar(
                        datos_gaze, bloques, 1920, 1080, salida,
                        350.0, 100.0, 75.0, 0.0, modo_ivt="pixeles",
                        meta=meta, xdf_data=xdf_d, xdf_offset_s=0.0,
                    )
                    rep_id = ruta.parent.name
                    return self.json_resp({
                        "report_id": rep_id, "url": f"informes/{rep_id}/index.html",
                        "data_url": f"informes/{rep_id}/data.json",
                        "excel": f"informes/{rep_id}/resumen.xlsx",
                        "pdf": f"informes/{rep_id}/informe_detallado.pdf", "has_gaze": True,
                    })
                return self.json_resp(exportar_xdf_solo(tmp_named, salida))

            if self.command == "POST" and p[1] == "cerrar":
                shutil.rmtree(carpeta, ignore_errors=True)
                return self.respuesta("OK")

            if self.command == "POST" and p[1] == "analizar":
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                vel, minimo, salto, origen = map(float, req["params"])
                modo_ivt = req.get("modo_ivt", "angular")
                ancho, alto = int(req["ancho"]), int(req["alto"])
                xdf_offset_s = float(req.get("xdf_offset_s", 0.0) or 0.0)
                bloques = req["bloques"]
                if not bloques:
                    raise ValueError("Selecciona al menos un bloque.")
                for b in bloques:
                    b["frame_base"] = decodificar_frame(b.pop("imagen", None), ancho, alto)
                meta = leer_metadatos(carpeta)
                xdf_d = None
                if (carpeta / "xdfdata").is_file():
                    xdf_d = read_xdf(carpeta / "xdfdata", synchronize_clocks=True)
                    if (carpeta / "xdf_name.txt").is_file():
                        xdf_d["file_name"] = (carpeta / "xdf_name.txt").read_text(encoding="utf-8").strip()
                ruta = exportar(
                    cargar(carpeta, origen), bloques, ancho, alto, salida,
                    vel, minimo, salto, origen, modo_ivt=modo_ivt, meta=meta,
                    xdf_data=xdf_d, xdf_offset_s=xdf_offset_s,
                )
                rep_id = ruta.parent.name
                return self.json_resp({
                    "report_id": rep_id, "url": f"informes/{rep_id}/index.html",
                    "data_url": f"informes/{rep_id}/data.json",
                    "excel": f"informes/{rep_id}/resumen.xlsx",
                    "pdf": f"informes/{rep_id}/informe_detallado.pdf",
                    "carpeta": str(ruta.parent),
                })

            self.respuesta("Acción desconocida.", codigo=404)

        def do_POST(self):
            try:
                self.tarea()
            except Exception as err:
                self.respuesta(f"No se completó la operación: {err}", codigo=400)

        do_PUT = do_POST

    class _NeuroLabHTTPServer(ThreadingHTTPServer):
        def server_close(self):
            try:
                tobii_bridge.stop()
            except Exception:
                pass
            try:
                sim_mgr.stop_device()
            except Exception:
                pass
            super().server_close()

    servidor = _NeuroLabHTTPServer(("127.0.0.1", puerto), NeuroLabHandler)
    servidor.sesiones = sesiones
    servidor.recorder = recorder
    servidor.sim_mgr = sim_mgr
    servidor.tobii_bridge = tobii_bridge
    servidor.config_store = config_store
    servidor.client_seen = False
    servidor.client_closed = False
    servidor.last_client_ping = 0.0
    Thread(target=servidor.serve_forever, daemon=True).start()
    prefijo = f"/{token}/" if token else "/"
    url = f"http://127.0.0.1:{servidor.server_port}{prefijo}"
    if abrir:
        webbrowser.open(url)
    return servidor, url

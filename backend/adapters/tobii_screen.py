"""Adaptador desacoplado para Eye Trackers Tobii Pro de Pantalla:
- Tobii Pro Spark (33 / 60 Hz · USB) — confirmado en BELAP
- Tobii Pro Fusion (60 / 120 / 250 Hz · USB-C · eye openness <= 120 Hz)
- Tobii Pro Spectrum (300 / 600 / 1200 Hz · Ethernet/USB · TTL 8-bit)

Proporciona:
1. Detección de SDK local (`tobii_research.dll` del Tobii Pro C SDK o módulo Python `tobii_research`)
   y detección de streams LSL de Tobii activos (`TobiiPro_Gaze`, `TittaLSL`, `tobiilsl`).
2. Importador offline científico de exportaciones TSV / CSV de Tobii Pro Lab y Tobii Pro SDK,
   devolviendo el formato unificado (g, m, ev) con soporte de `EyeOpenness_mm` cuando exista.
"""

from __future__ import annotations

import atexit
import ctypes
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from typing import Any
import weakref
import numpy as np
import pandas as pd

from .base import DeviceAdapter
from .tobii_lsl_bridge import TOBII_SPARK_CHANNELS, TOBII_SPARK_STREAM_NAME, run_bridge_loop


def locate_tobii_c_sdk(project_root: Path) -> str | None:
    """Localiza `tobii_research.dll` si el Tobii Pro C SDK está disponible en el PC."""
    candidates = [
        project_root / "libs" / "tobii_research.dll",
        Path(r"C:\Program Files\Tobii\Tobii Pro SDK"),
        Path(r"C:\Program Files (x86)\Tobii\Tobii Pro SDK"),
        Path(r"C:\Program Files\Tobii\Tobii Pro Eye Tracker Manager"),
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
        if p.is_dir():
            for dll in p.rglob("tobii_research*.dll"):
                return str(dll)
    return None


def classify_tobii_stream(meta: dict[str, Any]) -> dict[str, Any] | None:
    name = str(meta.get("name") or "")
    stype = str(meta.get("type") or "")
    srate = float(meta.get("nominal_srate") or 0.0)
    low = f"{name} {stype}".lower()
    if not any(k in low for k in ("tobii", "gaze", "eyetrack", "spark", "fusion", "spectrum", "titta")):
        return None
    if "spectrum" in low or srate >= 300:
        model_id, model_name = "tobii_spectrum", "Tobii Pro Spectrum"
    elif "fusion" in low or (100 < srate <= 260):
        model_id, model_name = "tobii_fusion", "Tobii Pro Fusion"
    elif "g3" in low or "glasses" in low:
        model_id, model_name = "tobii_g3", "Tobii Pro Glasses 3"
    else:
        model_id, model_name = "tobii_spark", "Tobii Pro Spark (60 Hz)"
    return {
        "model_id": model_id,
        "model_name": model_name,
        "modality": "eyetracking",
        "expected_srate": srate or 60.0,
    }


class TobiiProScreenAdapter(DeviceAdapter):
    adapter_id = "tobii_screen"
    vendor = "Tobii Pro"
    device_family = "Screen-Based Eye Tracking (Spark · Fusion · Spectrum)"
    supported_models = [
        "Tobii Pro Spark (33/60 Hz · USB)",
        "Tobii Pro Fusion (60/120/250 Hz · USB-C)",
        "Tobii Pro Spectrum (300/600/1200 Hz · Ethernet/USB)",
    ]

    def __init__(self, recorder, project_root: Path):
        super().__init__()
        self._recorder = recorder
        self._project_root = Path(project_root)
        self.c_dll_path = locate_tobii_c_sdk(self._project_root)
        self.py_sdk_installed = importlib.util.find_spec("tobii_research") is not None
        self._c_lib_loaded = False

    def _try_load_c_dll(self) -> bool:
        if not self.c_dll_path:
            return False
        try:
            ctypes.CDLL(self.c_dll_path)
            self._c_lib_loaded = True
            return True
        except Exception:
            self._c_lib_loaded = False
            return False

    def discover(self, streams: list[dict[str, Any]] | None = None, **kwargs) -> list[dict[str, Any]]:
        self.c_dll_path = locate_tobii_c_sdk(self._project_root)
        self.py_sdk_installed = importlib.util.find_spec("tobii_research") is not None
        if self.c_dll_path and not self._c_lib_loaded:
            self._try_load_c_dll()

        found = []

        # 1. Descubrimiento vía Python tobii_research si está instalado en el intérprete activo
        if self.py_sdk_installed:
            try:
                import tobii_research as tr  # type: ignore

                for et in tr.find_all_eyetrackers():
                    found.append({
                        "uid": f"tobii_sdk:{et.serial_number}",
                        "stream_name": f"{et.model} ({et.serial_number})",
                        "stream_type": "Gaze",
                        "model_id": "tobii_spark" if "spark" in et.model.lower() else (
                            "tobii_fusion" if "fusion" in et.model.lower() else (
                                "tobii_spectrum" if "spectrum" in et.model.lower() else "tobii_screen"
                            )
                        ),
                        "model_name": et.model,
                        "modality": "eyetracking",
                        "nominal_srate": float(et.get_gaze_output_frequency()),
                        "address": et.address,
                        "transport": "Tobii Pro SDK (directo)",
                    })
            except Exception as exc:
                self._last_error = f"Tobii SDK Python: {exc}"

        # 2. Descubrimiento vía LSL (ej. puente tobiilsl / TittaLSL / SennsLite)
        active = streams if streams is not None else self._recorder.get_status().get("streams", [])
        for st in active:
            cls = classify_tobii_stream(st)
            if cls is None:
                continue
            found.append({
                "uid": st["uid"],
                "stream_name": st["name"],
                "stream_type": st["type"],
                "channel_count": st["channel_count"],
                "nominal_srate": st["nominal_srate"],
                "hostname": st.get("hostname", ""),
                "transport": "LSL (liblsl 1.18)",
                **cls,
            })

        is_rec = bool(self._recorder.get_status().get("recording"))
        state = "acquiring" if (found and is_rec) else ("ready" if found else "disconnected")
        self._mark_check(state, found, self._last_error if not found else None)
        return found

    def get_status(self) -> dict[str, Any]:
        st = super().get_status()
        st["py_sdk_installed"] = self.py_sdk_installed
        st["c_dll_detected"] = bool(self.c_dll_path)
        st["c_dll_path"] = self.c_dll_path
        st["c_dll_loaded"] = self._c_lib_loaded
        return st


def _pick_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    low_map = {str(c).strip().lower(): c for c in df.columns}
    for cand in candidates:
        cl = cand.lower()
        if cl in low_map:
            return low_map[cl]
    for cand in candidates:
        cl = cand.lower()
        for k, orig in low_map.items():
            if cl in k:
                return orig
    return None


def _to_num(series: pd.Series) -> pd.Series:
    if series.dtype == object:
        s = series.astype(str).str.replace(",", ".", regex=False).str.strip()
        return pd.to_numeric(s, errors="coerce")
    return pd.to_numeric(series, errors="coerce")


def cargar_tobii_screen_tsv(
    path: str | Path,
    screen_width: int = 1920,
    screen_height: int = 1080,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict]:
    """Importa exportaciones TSV/CSV de Tobii Pro Lab o Tobii Pro SDK (Spark / Fusion / Spectrum).

    Devuelve `(g, m, ev, meta)` totalmente compatible con `backend/analysis.py`.
    Incluye `Openness_Izq_mm` / `Openness_Der_mm` si el archivo proviene de Fusion/Spectrum.
    """
    p = Path(path)
    sample_line = p.read_text(encoding="utf-8-sig", errors="replace").splitlines()[:5]
    sep = "\t" if any("\t" in ln for ln in sample_line) else ","
    df = pd.read_csv(p, sep=sep, low_memory=False)
    if df.empty:
        raise ValueError("El archivo Tobii Pro TSV/CSV está vacío.")

    # 1. Timestamp (microsegundos o segundos)
    t_col = _pick_col(df, [
        "recording timestamp", "system_time_stamp", "device_time_stamp",
        "computer timestamp", "timestamp", "time_s", "t",
    ])
    if t_col is None:
        raise ValueError("No se encontró columna de tiempo en el archivo Tobii Pro TSV/CSV.")
    t_raw = _to_num(df[t_col])
    valid_t = t_raw.dropna()
    if valid_t.empty:
        raise ValueError("La columna de tiempo no contiene valores numéricos válidos.")
    # Detectar microsegundos / milisegundos vs segundos
    span = float(valid_t.max() - valid_t.min())
    dt_med = float(valid_t.diff().dropna().median()) if len(valid_t) > 2 else 0.0
    if "recording timestamp" in t_col.lower() or "system_time_stamp" in t_col.lower() or "device_time_stamp" in t_col.lower() or dt_med > 100.0:
        scale = 1e-6 if (dt_med > 500.0 or span > 1e6) else 1e-3
    else:
        scale = 1.0
    t_sec = (t_raw - float(valid_t.min())) * scale

    # 2. Resolución de pantalla si está en el archivo
    w_col = _pick_col(df, ["recording resolution width", "screen width"])
    h_col = _pick_col(df, ["recording resolution height", "screen height"])
    if w_col is not None and _to_num(df[w_col]).dropna().size:
        screen_width = int(round(float(_to_num(df[w_col]).dropna().iloc[0])))
    if h_col is not None and _to_num(df[h_col]).dropna().size:
        screen_height = int(round(float(_to_num(df[h_col]).dropna().iloc[0])))

    # 3. Coordenadas de mirada (normalizadas 0..1 o píxeles de pantalla)
    x_col = _pick_col(df, ["gaze point x", "gaze_x", "left_gaze_point_x", "x_norm", "x"])
    y_col = _pick_col(df, ["gaze point y", "gaze_y", "left_gaze_point_y", "y_norm", "y"])
    if x_col is None or y_col is None:
        raise ValueError("No se encontraron columnas de coordenadas de mirada (Gaze point X/Y).")
    gx = _to_num(df[x_col])
    gy = _to_num(df[y_col])
    if gx.dropna().abs().max() > 1.5 or gy.dropna().abs().max() > 1.5:
        gx = gx / max(1, screen_width)
        gy = gy / max(1, screen_height)

    # 4. Pupila izquierda / derecha (mm)
    pl_col = _pick_col(df, ["pupil diameter left", "left_pupil_diameter", "pupil_l", "izq_mm"])
    pr_col = _pick_col(df, ["pupil diameter right", "right_pupil_diameter", "pupil_r", "der_mm"])
    pl = _to_num(df[pl_col]) if pl_col else pd.Series(np.nan, index=df.index)
    pr = _to_num(df[pr_col]) if pr_col else pd.Series(np.nan, index=df.index)

    # 5. Coordenadas 3D UCS (mm) opcionales
    x3_col = _pick_col(df, ["gaze point 3d x", "gaze_3d_x"])
    y3_col = _pick_col(df, ["gaze point 3d y", "gaze_3d_y"])
    z3_col = _pick_col(df, ["gaze point 3d z", "eye position left z", "gaze_3d_z"])
    x3 = _to_num(df[x3_col]) if x3_col else pd.Series(np.nan, index=df.index)
    y3 = _to_num(df[y3_col]) if y3_col else pd.Series(np.nan, index=df.index)
    z3 = _to_num(df[z3_col]) if z3_col else pd.Series(np.nan, index=df.index)

    # 6. Eye openness (Fusion <=120 Hz / Spectrum)
    ol_col = _pick_col(df, ["eye openness left", "left_eye_openness"])
    or_col = _pick_col(df, ["eye openness right", "right_eye_openness"])
    ol = _to_num(df[ol_col]) if ol_col else pd.Series(np.nan, index=df.index)
    or_ = _to_num(df[or_col]) if or_col else pd.Series(np.nan, index=df.index)

    g = pd.DataFrame({
        "t": t_sec,
        "x": gx,
        "y": gy,
        "X_mm": x3,
        "Y_mm": y3,
        "Z_mm": z3,
        "Izq_mm": pl,
        "Der_mm": pr,
        "Openness_Izq_mm": ol,
        "Openness_Der_mm": or_,
    }).dropna(subset=["t"]).sort_values("t", kind="stable").reset_index(drop=True)

    # 7. Eventos de Tobii Pro Lab / TTL
    ev_rows = []
    ev_col = _pick_col(df, ["event", "event value", "ttl", "marker"])
    if ev_col is not None:
        ev_val_col = _pick_col(df, ["event value"])
        mask_ev = df[ev_col].notna() & df[ev_col].astype(str).str.strip().ne("")
        for idx in df.index[mask_ev]:
            lbl = str(df.loc[idx, ev_col]).strip()
            detail = str(df.loc[idx, ev_val_col]).strip() if (ev_val_col and pd.notna(df.loc[idx, ev_val_col])) else ""
            cat = "ttl" if "ttl" in lbl.lower() else "experimento"
            ev_rows.append([float(t_sec.loc[idx]), cat, lbl[:60], detail])
    ev = pd.DataFrame(ev_rows, columns=["t", "Categoría", "Evento", "Detalle"]).sort_values("t", kind="stable").reset_index(drop=True)
    m = pd.DataFrame(columns=["t", "gx", "gy", "gz", "ax", "ay", "az", "Giro_deg_s", "Acel_m_s2"])

    dt_pos = g["t"].diff()
    dt_pos = dt_pos[dt_pos > 0]
    hz_est = round(float(1.0 / dt_pos.median()), 1) if len(dt_pos) else 60.0

    part_col = _pick_col(df, ["participant name", "participant"])
    part_name = str(df[part_col].dropna().iloc[0]).strip() if (part_col and df[part_col].dropna().size) else p.stem

    meta = {
        "participante": part_name,
        "grabacion": p.name,
        "dispositivo": "Tobii Pro Screen (TSV/CSV)",
        "hz_meta": hz_est,
        "ancho_meta": screen_width,
        "alto_meta": screen_height,
        "fps_meta": 60.0 if hz_est >= 55 else 30.0,
        "tiene_eye_openness": bool(ol.notna().any() or or_.notna().any()),
    }
    return g, m, ev, meta


def _probe_python_has_tobii(py_exe: str) -> bool:
    """Comprueba de forma rápida y segura si un intérprete Python externo tiene `tobii_research`."""
    p = Path(py_exe)
    if not p.is_file():
        return False
    try:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [str(p), "-c", "import importlib.util, sys; sys.exit(0 if importlib.util.find_spec('tobii_research') else 1)"],
            capture_output=True,
            timeout=5,
            creationflags=flags,
        )
        return proc.returncode == 0
    except Exception:
        return False


def discover_tobii_python_candidates(project_root: Path) -> list[str]:
    """Busca entornos Python 3.10 típicos en Windows donde suele instalarse `tobii-research`."""
    candidates: list[Path] = [
        project_root / ".venv_tobii" / "Scripts" / "python.exe",
        project_root / "tobii_env" / "Scripts" / "python.exe",
        Path.home() / "tobii_env" / "Scripts" / "python.exe",
        Path.home() / ".venv_tobii" / "Scripts" / "python.exe",
        Path(r"C:\tobii_env\Scripts\python.exe"),
        Path(r"C:\Python310\python.exe"),
        Path.home() / "AppData" / "Local" / "Programs" / "Python" / "Python310" / "python.exe",
    ]
    found: list[str] = []
    seen = set()
    for c in candidates:
        cs = str(c)
        if cs.lower() not in seen and c.is_file():
            seen.add(cs.lower())
            found.append(cs)
    return found


class TobiiSparkBridgeManager:
    """Gestiona el puente LSL nativo del Tobii Pro Spark (in-process o subproceso Python 3.10 aislado).
    Registra limpieza automática mediante `atexit` para impedir procesos huérfanos bloqueando el USB.
    """

    _active_instances: "weakref.WeakSet[TobiiSparkBridgeManager]" = weakref.WeakSet()
    _atexit_registered: bool = False

    @classmethod
    def _cleanup_all_at_exit(cls) -> None:
        for mgr in list(cls._active_instances):
            try:
                mgr.stop()
            except Exception:
                pass

    def __init__(self, project_root: str | Path, lsl_engine: Any = None, config_dir: str | Path | None = None):
        self.project_root = Path(project_root).resolve()
        self.lsl_engine = lsl_engine
        self.config_path = (Path(config_dir).resolve() / "tobii_bridge_config.json") if config_dir else None
        self._lock = threading.RLock()
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop_ev: threading.Event | None = None
        self._reader_thread: threading.Thread | None = None

        self._python_path: str = self._load_saved_python_path()
        self._state: dict[str, Any] = {
            "running": False,
            "state": "stopped",
            "mode": "none",
            "stream_name": TOBII_SPARK_STREAM_NAME,
            "channels": list(TOBII_SPARK_CHANNELS),
            "model": "",
            "serial": "",
            "frequency_hz": 60.0,
            "samples_sent": 0,
            "effective_hz": 0.0,
            "lsl_backend": "",
            "error": "",
            "hint": "",
        }
        TobiiSparkBridgeManager._active_instances.add(self)
        if not TobiiSparkBridgeManager._atexit_registered:
            atexit.register(TobiiSparkBridgeManager._cleanup_all_at_exit)
            TobiiSparkBridgeManager._atexit_registered = True

    def _load_saved_python_path(self) -> str:
        if self.config_path and self.config_path.is_file():
            try:
                data = json.loads(self.config_path.read_text(encoding="utf-8"))
                return str(data.get("python_path") or "").strip()
            except Exception:
                return ""
        return ""

    def _save_python_path(self, py_path: str) -> None:
        self._python_path = str(py_path or "").strip()
        if self.config_path:
            try:
                self.config_path.parent.mkdir(parents=True, exist_ok=True)
                self.config_path.write_text(
                    json.dumps({"python_path": self._python_path}, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
            except Exception:
                pass

    def _is_alive_unlocked(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        if self._thread is not None and self._thread.is_alive():
            return True
        return False

    def get_status(self) -> dict[str, Any]:
        in_proc_sdk = importlib.util.find_spec("tobii_research") is not None
        detected_py = discover_tobii_python_candidates(self.project_root)
        with self._lock:
            alive = self._is_alive_unlocked()
            if not alive and self._state.get("running"):
                self._state["running"] = False
                if self._state.get("state") == "streaming":
                    self._state["state"] = "stopped"
            out = dict(self._state)
            out["running"] = alive
            out["python_path"] = self._python_path
            out["current_python_version"] = sys.version.split()[0]
            out["in_process_sdk"] = in_proc_sdk
            out["detected_python_candidates"] = detected_py
            out["sdk_available"] = in_proc_sdk or bool(self._python_path and Path(self._python_path).is_file()) or bool(detected_py)
            return out

    def start(
        self,
        python_path: str | None = None,
        frequency_hz: float = 60.0,
        address: str = "",
        simulate: bool = False,
    ) -> dict[str, Any]:
        if python_path is not None:
            self._save_python_path(python_path)

        with self._lock:
            if self._is_alive_unlocked():
                return self.get_status()

            freq = float(frequency_hz or 60.0)
            if freq not in (33.0, 60.0, 120.0, 250.0, 300.0, 600.0):
                freq = 60.0

            self._state.update({
                "running": False,
                "state": "starting",
                "mode": "none",
                "model": "",
                "serial": "",
                "frequency_hz": freq,
                "samples_sent": 0,
                "effective_hz": 0.0,
                "error": "",
                "hint": "",
            })

            in_proc_sdk = importlib.util.find_spec("tobii_research") is not None
            lsl_dll = self.project_root / "libs" / "lsl.dll"

            # Modo 1: In-process (si el intérprete principal tiene tobii_research o es prueba sintética controlada)
            if simulate or in_proc_sdk:
                stop_ev = threading.Event()
                self._stop_ev = stop_ev

                def _on_status(payload: dict[str, Any]) -> None:
                    with self._lock:
                        self._state.update(payload)
                        st_name = payload.get("state")
                        self._state["running"] = (st_name == "streaming")

                def _runner() -> None:
                    try:
                        run_bridge_loop(
                            stop_event=stop_ev,
                            frequency_hz=freq,
                            address=address,
                            lsl_dll_path=lsl_dll,
                            native_lsl=self.lsl_engine,
                            simulate=simulate,
                            on_status=_on_status,
                        )
                    except Exception as exc:
                        with self._lock:
                            self._state["running"] = False
                            self._state["state"] = "error"
                            self._state["error"] = f"Error interno puente Tobii LSL: {exc}"

                self._state["mode"] = "in_process_sim" if simulate else "in_process"
                t = threading.Thread(target=_runner, daemon=True, name="tobii-lsl-bridge")
                self._thread = t
                t.start()
            else:
                # Modo 2: Subproceso aislado Python 3.10 configurado o autodetectado
                chosen_py = self._python_path if (self._python_path and Path(self._python_path).is_file()) else ""
                if not chosen_py:
                    for cand in discover_tobii_python_candidates(self.project_root):
                        if _probe_python_has_tobii(cand):
                            chosen_py = cand
                            break

                if not chosen_py:
                    self._state.update({
                        "running": False,
                        "state": "error",
                        "mode": "unavailable",
                        "error": (
                            f"El SDK oficial 'tobii-research' no está disponible en Python {sys.version.split()[0]} "
                            "y no se encontró un entorno externo Python 3.10 configurado."
                        ),
                        "hint": (
                            "Crea un entorno aislado Python 3.10 con 'pip install tobii-research' y coloca la ruta "
                            "de su python.exe (ej. C:\\tobii_env\\Scripts\\python.exe) en el campo 'Intérprete Python 3.10' "
                            "de 01 Dispositivos, o transmite desde Tobii Pro Lab / TittaLSL."
                        ),
                    })
                    return self.get_status()

                bridge_script = Path(__file__).resolve().parent / "tobii_lsl_bridge.py"
                cmd = [
                    chosen_py, "-u", str(bridge_script),
                    "--freq", str(freq),
                    "--lsl-dll", str(lsl_dll),
                ]
                if address:
                    cmd += ["--address", address]

                flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=flags,
                    )
                except Exception as exc:
                    self._state.update({
                        "running": False,
                        "state": "error",
                        "error": f"No se pudo lanzar el subproceso Tobii ({chosen_py}): {exc}",
                    })
                    return self.get_status()

                self._proc = proc
                self._state["mode"] = f"subprocess ({Path(chosen_py).name})"

                def _read_stdout(p_obj: subprocess.Popen) -> None:
                    try:
                        assert p_obj.stdout is not None
                        for raw_line in p_obj.stdout:
                            line = raw_line.strip()
                            if line.startswith("BRIDGE_STATUS "):
                                try:
                                    payload = json.loads(line[len("BRIDGE_STATUS "):])
                                    with self._lock:
                                        self._state.update(payload)
                                        self._state["running"] = (payload.get("state") == "streaming")
                                except Exception:
                                    pass
                    finally:
                        err_txt = ""
                        try:
                            if p_obj.stderr:
                                err_txt = p_obj.stderr.read().strip()
                        except Exception:
                            pass
                        with self._lock:
                            self._state["running"] = False
                            if self._state.get("state") not in ("error", "stopped"):
                                self._state["state"] = "error" if (p_obj.returncode not in (0, None)) else "stopped"
                            if err_txt and not self._state.get("error"):
                                self._state["error"] = err_txt.splitlines()[-1][:280]

                rt = threading.Thread(target=_read_stdout, args=(proc,), daemon=True, name="tobii-bridge-reader")
                self._reader_thread = rt
                rt.start()

        # Esperar brevemente hasta que el puente reporte 'streaming' o 'error' (máx 2.0 s)
        deadline = time.perf_counter() + 2.0
        while time.perf_counter() < deadline:
            st = self.get_status()
            if st["state"] in ("streaming", "error"):
                return st
            time.sleep(0.06)
        return self.get_status()

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._stop_ev is not None:
                self._stop_ev.set()
            proc = self._proc
            self._proc = None
            th = self._thread
            self._thread = None

        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.8)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        if proc is not None:
            for pipe in (proc.stdout, proc.stderr, proc.stdin):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass
        if th is not None and th.is_alive():
            th.join(timeout=2.0)

        with self._lock:
            self._state["running"] = False
            self._state["state"] = "stopped"
        return self.get_status()

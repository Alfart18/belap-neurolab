"""Grabador LSL real (usando `libs/lsl.dll` 1.18 nativo) SIN datos simulados.

Evolución BELAP:
- Monitorización simultánea multipanel (hasta 3 streams en vivo a la vez: ej. EEG + Ring + Eye Tracking).
- Detección en tiempo real de huecos/pérdida de paquetes y latencia por stream.
- Clasificación automática por equipo (Bitbrain Diadem 12ch, Versatile 32ch, Ring 32Hz, Tobii Pro).
- Si no hay equipos ni streams LSL transmitiendo en la red, todos los paneles permanecen
  limpiamente en estado desconectado (0 datos falsos).
"""

from __future__ import annotations

from collections import deque
from datetime import datetime
from pathlib import Path
import re
from threading import Event, Lock, Thread
import time
import numpy as np

from .adapters.bitbrain_lsl import classify_bitbrain_stream
from .adapters.tobii_screen import classify_tobii_stream
from .eeg_analysis import _zero_phase_bandpass_notch
from .hal.catalog import sort_channels_anatomic
from .hardware import BITBRAIN_12_CH, BITBRAIN_32_CH, BITBRAIN_RING_CH, check_labrecorder_rcs
from .liblsl_native import NativeLSL
from .xdf_io import XDFWriter, build_stream_header_xml


def _safe_slug(s: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "", str(s or "").strip())
    return cleaned or fallback


def _classify_stream_modality(meta: dict) -> dict:
    sname = str(meta.get("name") or "").lower()
    stype = str(meta.get("type") or "").lower()
    # Clasificación explícita de señales auxiliares Bitbrain/Tobii (IMU, ExG, Fotodiodo, DIN/DIO, Gaze)
    if sname.endswith("_imu") or sname.endswith("_imu_left") or sname.endswith("_imu_right") or stype == "imu":
        return {
            "model_id": "bitbrain_imu",
            "model_name": "IMU Movimiento (ACC · GYR · MAG)",
            "modality": "imu",
            "expected_srate": float(meta.get("nominal_srate") or 32.0),
        }
    if sname.endswith("_exg") or stype == "exg":
        return {
            "model_id": "bitbrain_exg",
            "model_name": "ExG Bipolar (ECG · EMG · EOG)",
            "modality": "exg",
            "expected_srate": float(meta.get("nominal_srate") or 256.0),
        }
    if sname.endswith("_photodiode") or "photodiode" in stype:
        return {
            "model_id": "bitbrain_photodiode",
            "model_name": "Fotodiodo Sync",
            "modality": "photodiode",
            "expected_srate": float(meta.get("nominal_srate") or 256.0),
        }
    if sname.endswith(("_din", "_dio", "_dout")) or stype in ("din", "dio", "digital"):
        return {
            "model_id": "bitbrain_digital",
            "model_name": "Digital TTL (DIN/DIO)",
            "modality": "digital",
            "expected_srate": float(meta.get("nominal_srate") or 256.0),
        }
    bb = classify_bitbrain_stream(meta)
    if bb:
        return bb
    tb = classify_tobii_stream(meta)
    if tb:
        return tb
    if "gaze" in sname or "gaze" in stype or "tobii" in sname:
        return {
            "model_id": "tobii_gaze",
            "model_name": "Eye Tracking (Mirada · Pupila)",
            "modality": "gaze",
            "expected_srate": float(meta.get("nominal_srate") or 60.0),
        }
    return {
        "model_id": "generic_lsl",
        "model_name": meta.get("type") or "Stream LSL",
        "modality": "other",
        "expected_srate": float(meta.get("nominal_srate") or 0.0),
    }


def _detrend_ac(arr: np.ndarray) -> np.ndarray:
    """Elimina offset DC y deriva lineal lenta para evaluar/visualizar EEG seco AC sin alterar la grabación cruda."""
    n = len(arr)
    if n == 0:
        return arr
    if n < 3 or not np.all(np.isfinite(arr)):
        return arr - float(np.nanmean(arr)) if np.any(np.isfinite(arr)) else arr
    x = np.arange(n, dtype=np.float64)
    dx = x - (n - 1) * 0.5
    denom = float(np.dot(dx, dx))
    if denom <= 0.0:
        return arr - float(np.mean(arr))
    y_mean = float(np.mean(arr))
    slope = float(np.dot(dx, arr - y_mean)) / denom
    return arr - (y_mean + slope * dx)


class RealLSLRecorder:
    """Grabador LSL real respaldado por `libs/lsl.dll` 1.18 y XDF 1.0 con monitor multipanel."""

    MAX_MONITORS = 8

    def __init__(self, recordings_dir: str | Path, dll_path: str | Path | None = None):
        self.recordings_dir = Path(recordings_dir).resolve()
        self.recordings_dir.mkdir(parents=True, exist_ok=True)
        self.lsl = NativeLSL(dll_path)

        self._lock = Lock()
        self._discovered: dict[str, dict] = {}
        self._stream_ptrs: dict[str, object] = {}

        # Monitores simultáneos en vivo: uid -> estado dict
        self._monitors: dict[str, dict] = {}
        # Filtros de visualización en vivo (no alteran nunca la grabación cruda XDF)
        self._visual_filters: dict = {
            "enabled": True,
            "notch_enabled": False,
            "notch_hz": 60.0,
            "pass_enabled": False,
            "pass_mode": "bandpass",  # bandpass | highpass | lowpass | none
            "low_hz": 1.0,
            "high_hz": 30.0,
            "channel_order": "sensor",  # sensor | anatomic
            "ikon_reref": "none",       # none | A1 | A2
        }

        # Estado de grabación activa en disco (.xdf / .xdfz)
        self._recording = False
        self._stop_ev = Event()
        self._writer: XDFWriter | None = None
        self._writer_lock = Lock()
        self._active_path: Path | None = None
        self._start_wall = 0.0
        self._threads: list[Thread] = []
        self._stream_stats: dict[str, dict] = {}
        self._marker_outlet = None
        self._marker_stream_id: int | None = None
        self._marker_uid: str | None = None
        self._marker_count = 0
        self._recent_markers: list[dict] = []

    def _clear_discovered_ptrs(self):
        for ptr in self._stream_ptrs.values():
            self.lsl.destroy_streaminfo(ptr)
        self._stream_ptrs.clear()

    def discover_streams(self, timeout: float = 0.8) -> list[dict]:
        """Descubre únicamente streams LSL reales activos en la red local."""
        if not self.lsl.available:
            return []
        resolved = self.lsl.resolve_streams(wait_time=timeout)
        with self._lock:
            self._clear_discovered_ptrs()
            self._discovered = {}
            for meta, ptr in resolved:
                uid = meta["uid"]
                cls = _classify_stream_modality(meta)
                meta.update(cls)
                self._discovered[uid] = meta
                self._stream_ptrs[uid] = ptr
            return list(self._discovered.values())

    def start_live_monitor(self, stream_uid: str, exclusive: bool = False) -> dict:
        """Conecta un inlet real al stream seleccionado (soporta hasta 3 monitores simultáneos)."""
        if exclusive:
            self.stop_live_monitor()
        else:
            self.stop_live_monitor(stream_uid)

        with self._lock:
            if not self.lsl.available:
                raise RuntimeError("liblsl no está disponible.")
            if stream_uid not in self._stream_ptrs:
                raise ValueError("Stream no encontrado. Actualiza la lista de streams LSL.")
            if len(self._monitors) >= self.MAX_MONITORS:
                # Liberar el monitor más antiguo para mantener techo de recursos
                oldest = next(iter(self._monitors.keys()))
                self._lock.release()
                try:
                    self.stop_live_monitor(oldest)
                finally:
                    self._lock.acquire()
            ptr = self._stream_ptrs[stream_uid]
            meta = dict(self._discovered[stream_uid])

        inlet = self.lsl.create_inlet(ptr, max_buflen=15, recover=1)
        _, labels, _ = inlet.get_full_xml(timeout=1.5)
        nch = meta["channel_count"]
        modality = meta.get("modality", "other")

        if all(l.startswith("Ch") for l in labels):
            if modality == "ring" and nch in (5, 6):
                labels = list(BITBRAIN_RING_CH) + (["sequenceNumber"] if nch == 6 else [])
            elif modality == "ring" and nch < len(BITBRAIN_RING_CH):
                labels = list(BITBRAIN_RING_CH[:nch])
            elif modality == "imu":
                imu_def = ["ACC_X", "ACC_Y", "ACC_Z", "GYR_X", "GYR_Y", "GYR_Z", "MAG_X", "MAG_Y", "MAG_Z"]
                if nch in (9, 10):
                    labels = imu_def + (["sequenceNumber"] if nch == 10 else [])
                elif nch in (6, 7):
                    labels = imu_def[:6] + (["sequenceNumber"] if nch == 7 else [])
                else:
                    labels = imu_def[:nch]
            elif modality == "exg":
                has_sq = (nch > 1 and nch in (3, 10))
                cnt = nch - 1 if has_sq else nch
                labels = [f"ExG_{i + 1}" for i in range(cnt)] + (["sequenceNumber"] if has_sq else [])
            elif modality == "photodiode":
                labels = ["Photodiode"] + (["sequenceNumber"] if nch == 2 else [])
            elif modality == "digital":
                has_sq = (nch in (2, 4))
                cnt = nch - 1 if has_sq else nch
                labels = [f"TTL_{i + 1}" for i in range(cnt)] + (["sequenceNumber"] if has_sq else [])
            elif modality == "gaze":
                g9 = ["GazeX_L", "GazeY_L", "GazeX_R", "GazeY_R", "Pupil_L", "Pupil_R", "Valid_L", "Valid_R", "DevTS"]
                g6 = ["GazeX", "GazeY", "Pupil_L", "Pupil_R", "Valid_L", "Valid_R"]
                labels = g9[:nch] if nch >= 7 else g6[:nch]
            elif modality == "eeg" and nch in (32, 33):
                labels = list(BITBRAIN_32_CH) + (["sequenceNumber"] if nch == 33 else [])
            elif modality == "eeg" and nch > 33:
                labels = list(BITBRAIN_32_CH) + labels[32:]
            elif modality == "eeg" and nch in (12, 13):
                labels = list(BITBRAIN_12_CH) + (["sequenceNumber"] if nch == 13 else [])

        has_seq_ch = bool(labels and labels[-1].lower() == "sequencenumber")
        disp_nch = nch - 1 if has_seq_ch else nch
        disp_labels = labels[:disp_nch]

        srate_nom = float(meta["nominal_srate"] or 0.0)
        if srate_nom <= 0:
            srate_nom = 256.0 if modality == "eeg" else (60.0 if modality == "gaze" else 32.0)
        # Diezmado fijo determinista (128 Hz visual para EEG 256 Hz -> Nyquist 64 Hz para Notch 60 Hz limpio)
        vis_step = max(1, int(round(srate_nom / 128.0))) if srate_nom > 140.0 else 1
        disp_fs = srate_nom / float(vis_step)
        buf_len = max(160, min(2048, int(round(disp_fs * 10.0))))

        stop_ev = Event()
        mon = {
            "uid": stream_uid,
            "stream_name": meta["name"],
            "stream_type": meta["type"],
            "modality": modality,
            "model_id": meta.get("model_id", "generic_lsl"),
            "model_name": meta.get("model_name", meta["name"]),
            "srate": float(meta["nominal_srate"]),
            "vis_step": vis_step,
            "disp_fs": disp_fs,
            "vis_samples_total": 0,
            "vis_phase": 0,
            "has_seq_channel": has_seq_ch,
            "channels": disp_labels,
            "waves": [deque(maxlen=buf_len) for _ in range(disp_nch)],
            "quality": [{"label": lbl, "status": "wait", "level": 0, "rms_uv": None} for lbl in disp_labels],
            "stop_ev": stop_ev,
            "thread": None,
            "samples_total": 0,
            "gap_count": 0,
            "live_hz": 0.0,
            "last_ts": None,
            "last_wall": time.perf_counter(),
        }

        with self._lock:
            self._monitors[stream_uid] = mon

        def worker():
            rate_t0 = time.perf_counter()
            rate_n = 0
            expected_dt = (1.0 / mon["srate"]) if mon["srate"] > 0 else 0.0
            try:
                while not stop_ev.is_set():
                    samples, timestamps = inlet.pull_chunk(timeout=0.03, max_samples=128)
                    now = time.perf_counter()
                    if samples:
                        with self._lock:
                            mon["last_wall"] = now
                            mon["samples_total"] += len(samples)
                            rate_n += len(samples)

                            if expected_dt > 0 and timestamps:
                                gap_thresh = max(0.25, expected_dt * 4.5)
                                prev_t = mon["last_ts"]
                                for t_val in timestamps:
                                    if prev_t is not None and (t_val - prev_t) > gap_thresh:
                                        mon["gap_count"] += 1
                                    prev_t = t_val
                                mon["last_ts"] = prev_t

                            vstep = mon["vis_step"]
                            vphase = mon["vis_phase"]
                            for row in samples:
                                if vphase == 0:
                                    for ci in range(min(disp_nch, len(row))):
                                        try:
                                            mon["waves"][ci].append(float(row[ci]))
                                        except Exception:
                                            pass
                                    mon["vis_samples_total"] += 1
                                vphase += 1
                                if vphase >= vstep:
                                    vphase = 0
                            mon["vis_phase"] = vphase

                            # Evaluar calidad real de 5 niveles por canal (últimos ~1.5 s)
                            q_win = max(24, int(round(mon["disp_fs"] * 1.5)))
                            for ci in range(disp_nch):
                                buf = list(mon["waves"][ci])
                                if len(buf) < 12:
                                    continue
                                arr = np.asarray(buf[-q_win:], dtype=np.float64)
                                if not np.all(np.isfinite(arr)):
                                    mon["quality"][ci] = {"label": disp_labels[ci], "status": "bad", "level": 3, "rms_uv": None}
                                    continue
                                if modality == "eeg":
                                    arr_eval = _detrend_ac(arr)
                                    sd = float(np.std(arr_eval))
                                    pk = float(np.max(np.abs(arr_eval)))
                                    scale = 1e6 if sd < 0.01 and pk < 0.05 else 1.0
                                    sd_uv = sd * scale
                                    pk_uv = pk * scale
                                    if pk_uv >= 1500.0 or sd_uv > 400.0:
                                        status, level = "saturated", 4
                                    elif sd_uv < 0.25 or sd_uv > 160.0:
                                        status, level = "bad", 3
                                    elif sd_uv > 75.0:
                                        status, level = "warn", 2
                                    else:
                                        status, level = "ok", 1
                                    mon["quality"][ci] = {
                                        "label": disp_labels[ci],
                                        "status": status,
                                        "level": level,
                                        "rms_uv": round(sd_uv, 1),
                                    }
                                else:
                                    sd = float(np.std(arr))
                                    st_s, lv = ("ok", 1) if sd > 1e-9 else ("warn", 2)
                                    mon["quality"][ci] = {
                                        "label": disp_labels[ci],
                                        "status": st_s,
                                        "level": lv,
                                        "rms_uv": round(float(arr[-1]), 3),
                                    }

                    dt = now - rate_t0
                    if dt >= 0.8:
                        with self._lock:
                            mon["live_hz"] = round(rate_n / dt, 1)
                        rate_t0 = now
                        rate_n = 0
            finally:
                inlet.close()

        t = Thread(target=worker, daemon=True)
        mon["thread"] = t
        t.start()
        return self.get_live_monitor()

    def stop_live_monitor(self, stream_uid: str | None = None):
        """Detiene un monitor específico (por uid) o todos si stream_uid es None."""
        to_join = []
        with self._lock:
            if stream_uid is None:
                keys = list(self._monitors.keys())
            else:
                keys = [stream_uid] if stream_uid in self._monitors else []
            for k in keys:
                mon = self._monitors.pop(k, None)
                if mon:
                    mon["stop_ev"].set()
                    if mon["thread"]:
                        to_join.append(mon["thread"])
        for t in to_join:
            t.join(timeout=1.5)

    def set_visual_filters(self, cfg: dict) -> dict:
        with self._lock:
            for k in ("enabled", "notch_enabled", "pass_enabled"):
                if k in cfg:
                    self._visual_filters[k] = bool(cfg[k])
            if "notch_hz" in cfg:
                self._visual_filters["notch_hz"] = float(cfg["notch_hz"] or 60.0)
            if "pass_mode" in cfg and cfg["pass_mode"] in ("bandpass", "highpass", "lowpass", "none"):
                self._visual_filters["pass_mode"] = str(cfg["pass_mode"])
            if "low_hz" in cfg:
                self._visual_filters["low_hz"] = max(0.0, float(cfg["low_hz"] or 0.0))
            if "high_hz" in cfg:
                self._visual_filters["high_hz"] = max(0.0, float(cfg["high_hz"] or 0.0))
            if "channel_order" in cfg and cfg["channel_order"] in ("sensor", "anatomic"):
                self._visual_filters["channel_order"] = str(cfg["channel_order"])
            if "ikon_reref" in cfg and cfg["ikon_reref"] in ("none", "A1", "A2"):
                self._visual_filters["ikon_reref"] = str(cfg["ikon_reref"])
            return dict(self._visual_filters)

    def get_visual_filters(self) -> dict:
        with self._lock:
            return dict(self._visual_filters)

    def _serialize_monitor(self, mon: dict) -> dict:
        age = round(max(0.0, time.perf_counter() - mon["last_wall"]), 2)
        vf = dict(self._visual_filters)
        ch_names = list(mon["channels"])
        order = (
            sort_channels_anatomic(ch_names)
            if (mon["modality"] == "eeg" and vf.get("channel_order") == "anatomic")
            else list(range(len(ch_names)))
        )

        # Frecuencia exacta del buffer visual (10 s completos)
        disp_fs = float(mon.get("disp_fs") or 64.0)

        waves_out = []
        quality_out = []
        ordered_channels = []
        for idx in order:
            lbl = ch_names[idx]
            ordered_channels.append(lbl)
            quality_out.append(mon["quality"][idx])
            raw_vals = list(mon["waves"][idx])
            if mon["modality"] == "eeg" and len(raw_vals) >= 4:
                arr = _detrend_ac(np.asarray(raw_vals, dtype=np.float64))
                if vf.get("enabled") and len(arr) >= 24:
                    l_f = vf["low_hz"] if (vf["pass_enabled"] and vf["pass_mode"] in ("bandpass", "highpass")) else 0.0
                    h_f = vf["high_hz"] if (vf["pass_enabled"] and vf["pass_mode"] in ("bandpass", "lowpass")) else 0.0
                    n_f = vf["notch_hz"] if vf["notch_enabled"] else 0.0
                    if (l_f > 0 or h_f > 0 or n_f > 0) and disp_fs > 4.0:
                        arr = _zero_phase_bandpass_notch(arr[None, :], disp_fs, l_freq=l_f, h_freq=h_f, notch_hz=n_f)[0]
                vals_out = [round(float(v), 2) for v in arr]
            else:
                vals_out = raw_vals
            waves_out.append({"label": lbl, "values": vals_out})

        return {
            "stream_uid": mon["uid"],
            "stream_name": mon["stream_name"],
            "stream_type": mon["stream_type"],
            "modality": mon["modality"],
            "model_id": mon["model_id"],
            "model_name": mon["model_name"],
            "srate": mon["srate"],
            "disp_fs": round(disp_fs, 3),
            "vis_samples_total": int(mon.get("vis_samples_total") or 0),
            "live_hz": mon["live_hz"],
            "samples_total": mon["samples_total"],
            "gap_count": mon["gap_count"],
            "stale": age > 2.5,
            "last_sample_age_s": age,
            "channel_count": len(ordered_channels),
            "channels": ordered_channels,
            "quality": quality_out,
            "waves": waves_out,
            "visual_filters": vf,
        }

    def get_live_monitor(self) -> dict:
        """Devuelve todos los monitores simultáneos activos + vista primaria retrocompatible."""
        with self._lock:
            if not self._monitors:
                return {
                    "connected": False,
                    "stream_uid": None,
                    "stream_name": "",
                    "srate": 0.0,
                    "channel_count": 0,
                    "channels": [],
                    "quality": [],
                    "waves": [],
                    "monitors": [],
                }
            monitors_list = [self._serialize_monitor(m) for m in self._monitors.values()]
            # Preferir EEG como primario para el mapa topográfico de electrodos
            primary = next((m for m in monitors_list if m["modality"] == "eeg"), monitors_list[0])
            return {
                "connected": True,
                "stream_uid": primary["stream_uid"],
                "stream_name": primary["stream_name"],
                "modality": primary["modality"],
                "model_id": primary["model_id"],
                "srate": primary["srate"],
                "channel_count": primary["channel_count"],
                "channels": primary["channels"],
                "quality": primary["quality"],
                "waves": primary["waves"],
                "monitors": monitors_list,
            }

    def build_output_path(
        self,
        participant: str = "P001",
        session: str = "S001",
        task: str = "Default",
        run: str = "001",
        compress: bool = False,
    ) -> Path:
        p = _safe_slug(participant, "P001")
        s = _safe_slug(session, "S001")
        t = _safe_slug(task, "Default")
        r = _safe_slug(run, "001")
        ext = ".xdfz" if compress else ".xdf"
        base = f"sub-{p}_ses-{s}_task-{t}_run-{r}"
        target = self.recordings_dir / f"{base}{ext}"
        if target.exists():
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            target = self.recordings_dir / f"{base}_{stamp}{ext}"
        return target

    def start_recording(
        self,
        stream_uids: list[str],
        participant: str = "P001",
        session: str = "S001",
        task: str = "Default",
        run: str = "001",
        compress: bool = False,
    ) -> dict:
        if not self.lsl.available:
            raise RuntimeError("liblsl no está disponible en libs/lsl.dll.")
        with self._lock:
            if self._recording:
                raise RuntimeError("Ya hay una grabación XDF en curso.")
            selected = [(u, self._discovered[u], self._stream_ptrs[u]) for u in stream_uids if u in self._stream_ptrs]
            if not selected:
                raise ValueError("No hay streams LSL reales seleccionados. Conecta tus equipos y actualiza la lista.")

            out_path = self.build_output_path(participant, session, task, run, compress=compress)
            writer = XDFWriter(out_path, compress=compress)

            self._writer = writer
            self._active_path = out_path
            self._recording = True
            self._stop_ev.clear()
            self._start_wall = time.perf_counter()
            self._threads = []
            self._stream_stats = {}
            self._marker_count = 0
            self._recent_markers = []

            sid_counter = 1
            for uid, meta, ptr in selected:
                sid = sid_counter
                sid_counter += 1
                self._stream_stats[uid] = {
                    "stream_id": sid,
                    "uid": uid,
                    "name": meta["name"],
                    "type": meta["type"],
                    "modality": meta.get("modality", "other"),
                    "channel_count": meta["channel_count"],
                    "nominal_srate": meta["nominal_srate"],
                    "samples": 0,
                    "gap_count": 0,
                    "live_hz": 0.0,
                    "first_ts": None,
                    "last_ts": None,
                    "clock_offsets": [],
                }
                t = Thread(target=self._record_stream_worker, args=(sid, uid, meta, ptr), daemon=True)
                self._threads.append(t)

            m_sid = sid_counter
            m_uid = "neurolab_markers"
            self._marker_stream_id = m_sid
            self._marker_uid = m_uid
            self._stream_stats[m_uid] = {
                "stream_id": m_sid,
                "uid": m_uid,
                "name": "NeuroLab_Markers",
                "type": "Markers",
                "modality": "markers",
                "channel_count": 1,
                "nominal_srate": 0.0,
                "samples": 0,
                "gap_count": 0,
                "live_hz": 0.0,
                "first_ts": None,
                "last_ts": None,
                "clock_offsets": [],
            }
            xml_m = build_stream_header_xml(
                name="NeuroLab_Markers", stype="Markers", channel_count=1,
                nominal_srate=0.0, channel_format="string",
                source_id="neurolab_desktop_markers", hostname="localhost",
                channel_labels=["Marker"],
            )
            with self._writer_lock:
                writer.write_stream_header(m_sid, xml_m)
            try:
                self._marker_outlet = self.lsl.create_outlet("NeuroLab_Markers", "Markers", 1, 0.0, "string", "neurolab_desktop_markers")
            except Exception:
                self._marker_outlet = None

            for t in self._threads:
                t.start()

        self.inject_marker("REC_START")
        return self.get_status()

    def _record_stream_worker(self, sid: int, uid: str, meta: dict, info_ptr):
        inlet = self.lsl.create_inlet(info_ptr, max_buflen=60, recover=1)
        xml, _, _ = inlet.get_full_xml(timeout=2.0)
        if not xml:
            xml = build_stream_header_xml(
                name=meta["name"], stype=meta["type"], channel_count=meta["channel_count"],
                nominal_srate=meta["nominal_srate"], channel_format=meta["channel_format"],
                source_id=meta.get("source_id", ""), hostname=meta.get("hostname", ""),
            )
        with self._writer_lock:
            if self._writer:
                self._writer.write_stream_header(sid, xml)

        st = self._stream_stats[uid]
        last_co = 0.0
        rate_t0 = time.perf_counter()
        rate_n = 0
        expected_dt = (1.0 / float(meta["nominal_srate"])) if float(meta["nominal_srate"] or 0) > 0 else 0.0

        try:
            while not self._stop_ev.is_set():
                now = time.perf_counter()
                if now - last_co >= 5.0:
                    off = inlet.time_correction(timeout=0.15)
                    if off is not None:
                        col_t = self.lsl.local_clock()
                        st["clock_offsets"].append((col_t, off))
                        with self._writer_lock:
                            if self._writer:
                                self._writer.write_clock_offset(sid, col_t, off)
                    last_co = now

                samples, timestamps = inlet.pull_chunk(timeout=0.06, max_samples=256)
                if samples:
                    if expected_dt > 0 and timestamps:
                        prev_t = st["last_ts"]
                        for tv in timestamps:
                            if prev_t is not None and (tv - prev_t) > expected_dt * 1.8:
                                st["gap_count"] += 1
                            prev_t = tv
                    with self._writer_lock:
                        if self._writer:
                            self._writer.write_samples(sid, meta["channel_format"], samples, timestamps)
                    st["samples"] += len(samples)
                    rate_n += len(samples)
                    if st["first_ts"] is None:
                        st["first_ts"] = float(timestamps[0])
                    st["last_ts"] = float(timestamps[-1])

                dt = now - rate_t0
                if dt >= 0.8:
                    st["live_hz"] = round(rate_n / dt, 1)
                    rate_t0 = now
                    rate_n = 0
        finally:
            inlet.close()

    def inject_marker(self, label: str) -> dict:
        clean = str(label or "").strip()[:120]
        if not clean:
            raise ValueError("El marcador no puede estar vacío.")
        with self._lock:
            if not self._recording or self._marker_stream_id is None:
                raise RuntimeError("No hay una grabación activa.")
            ts = self.lsl.local_clock()
            sid = self._marker_stream_id
            uid = self._marker_uid
            t_rel = round(max(0.0, time.perf_counter() - self._start_wall), 3)
            outlet = self._marker_outlet

        if outlet is not None:
            try:
                outlet.push_string(clean)
            except Exception:
                pass
        with self._writer_lock:
            if self._writer:
                self._writer.write_samples(sid, "string", [[clean]], [ts])
                self._writer.flush()

        st = self._stream_stats[uid]
        st["samples"] += 1
        if st["first_ts"] is None:
            st["first_ts"] = float(ts)
        st["last_ts"] = float(ts)
        self._marker_count += 1
        ev = {"t_rel": t_rel, "label": clean}
        self._recent_markers.append(ev)
        self._recent_markers = self._recent_markers[-25:]
        return ev

    def stop_recording(self) -> dict:
        with self._lock:
            if not self._recording:
                raise RuntimeError("No hay ninguna grabación activa.")
            self._stop_ev.set()
            threads = list(self._threads)

        try:
            self.inject_marker("REC_STOP")
        except Exception:
            pass

        for t in threads:
            t.join(timeout=2.0)

        with self._lock:
            if self._marker_outlet:
                self._marker_outlet.close()
                self._marker_outlet = None
            writer = self._writer
            out_path = self._active_path
            if writer is not None:
                with self._writer_lock:
                    for st in self._stream_stats.values():
                        writer.write_stream_footer(
                            st["stream_id"], st["first_ts"], st["last_ts"], st["samples"], st["clock_offsets"]
                        )
                    writer.close()
            self._writer = None
            self._recording = False
            self._threads = []

        return {
            "ok": True,
            "file_name": out_path.name if out_path else "",
            "path": str(out_path) if out_path else "",
            "size_bytes": out_path.stat().st_size if (out_path and out_path.is_file()) else 0,
            "recordings": self.list_recordings(),
        }

    def get_status(self) -> dict:
        with self._lock:
            size_b = 0
            if self._recording and self._active_path and self._active_path.is_file():
                try:
                    size_b = self._active_path.stat().st_size
                except OSError:
                    size_b = 0
            mon_uids = list(self._monitors.keys())
            return {
                "liblsl_available": self.lsl.available,
                "liblsl_version": self.lsl.version,
                "liblsl_error": self.lsl.error,
                "external_rcs": check_labrecorder_rcs(),
                "recording": self._recording,
                "file_name": self._active_path.name if (self._recording and self._active_path) else "",
                "elapsed_s": round(time.perf_counter() - self._start_wall, 1) if self._recording else 0.0,
                "size_bytes": size_b,
                "marker_count": self._marker_count,
                "recent_markers": list(self._recent_markers),
                "streams": list(self._discovered.values()),
                "active_stats": [
                    {
                        "uid": s["uid"], "name": s["name"], "type": s["type"],
                        "modality": s.get("modality", "other"),
                        "channel_count": s["channel_count"], "nominal_srate": s["nominal_srate"],
                        "samples": s["samples"], "gap_count": s.get("gap_count", 0), "live_hz": s["live_hz"],
                    }
                    for s in self._stream_stats.values()
                ],
                "monitor_uid": mon_uids[0] if mon_uids else None,
                "monitor_uids": mon_uids,
                "recordings_dir": str(self.recordings_dir),
            }

    def list_recordings(self) -> list[dict]:
        items = []
        if not self.recordings_dir.is_dir():
            return items
        for p in sorted(self.recordings_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.is_file() and p.suffix.lower() in (".xdf", ".xdfz"):
                items.append({
                    "file_name": p.name,
                    "size_bytes": p.stat().st_size,
                    "modified": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M:%S"),
                })
        return items

    def shutdown(self):
        self.stop_live_monitor()
        if self._recording:
            try:
                self.stop_recording()
            except Exception:
                pass
        with self._lock:
            self._clear_discovered_ptrs()

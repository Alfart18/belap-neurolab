"""Puente LSL autónomo para Tobii Pro Spark (60 / 33 Hz).

Diseñado para ejecutarse tanto:
1. In-process dentro de BELAP NeuroLab (si el intérprete principal tiene `tobii_research`), o
2. Como subproceso aislado bajo un venv Python 3.10 configurado (cuando el entorno principal
   usa Python 3.11–3.15 donde `tobii-research` no provee ruedas binarias oficiales).

Publica un stream LSL estándar de 9 canales (`float64`):
  gaze_x_left, gaze_y_left, gaze_x_right, gaze_y_right,
  pupil_left, pupil_right, validity_left, validity_right, device_timestamp_s

Soporta `pylsl` si está instalado en el entorno del subproceso, y como respaldo
carga directamente `libs/lsl.dll` vía `ctypes` (100 % offline, cero dependencias extra).
"""

from __future__ import annotations

import argparse
import atexit
import ctypes
from ctypes import c_char_p, c_double, c_int, c_void_p
import json
import math
from pathlib import Path
import signal
import sys
import threading
import time
from typing import Any, Callable

TOBII_SPARK_STREAM_NAME = "TobiiPro_Spark_Gaze"
TOBII_SPARK_STREAM_TYPE = "Gaze"
TOBII_SPARK_CHANNELS: tuple[str, ...] = (
    "gaze_x_left",
    "gaze_y_left",
    "gaze_x_right",
    "gaze_y_right",
    "pupil_left",
    "pupil_right",
    "validity_left",
    "validity_right",
    "device_timestamp_s",
)
TOBII_SPARK_UNITS: tuple[str, ...] = (
    "norm", "norm", "norm", "norm",
    "mm", "mm", "bool", "bool", "s",
)


class _StandaloneLslOutlet:
    """Emisor LSL de 9 canales float64 usando `pylsl` o directamente `libs/lsl.dll` vía ctypes."""

    def __init__(
        self,
        name: str,
        stype: str,
        srate: float,
        source_id: str,
        lsl_dll_path: str | Path | None = None,
        native_lsl: Any = None,
    ):
        self._mode = "none"
        self._pylsl_outlet = None
        self._native_outlet = None
        self._lib = None
        self._info = None
        self._outlet = None
        self._n_ch = len(TOBII_SPARK_CHANNELS)

        # Opción 1: pylsl instalado en el entorno (ej. venv Python 3.10)
        try:
            import pylsl  # type: ignore

            info = pylsl.StreamInfo(
                name, stype, self._n_ch, float(srate), pylsl.cf_double64, source_id
            )
            desc = info.desc()
            desc.append_child_value("manufacturer", "Tobii Pro")
            desc.append_child_value("model", "Tobii Pro Spark")
            chs = desc.append_child("channels")
            for lbl, unit in zip(TOBII_SPARK_CHANNELS, TOBII_SPARK_UNITS):
                ch = chs.append_child("channel")
                ch.append_child_value("label", lbl)
                ch.append_child_value("unit", unit)
                ch.append_child_value("type", "Gaze")
            self._pylsl_outlet = pylsl.StreamOutlet(info)
            self._mode = "pylsl"
            return
        except Exception:
            pass

        # Opción 2: carga directa de libs/lsl.dll vía ctypes (incluye metadatos XML completos de los 9 canales)
        dll_file = Path(lsl_dll_path) if lsl_dll_path else (
            Path(__file__).resolve().parents[2] / "libs" / "lsl.dll"
        )
        if not dll_file.is_file() and native_lsl is not None and getattr(native_lsl, "available", False):
            # Respaldo si no existe ruta explícita pero tenemos NativeLSL cargado
            self._native_outlet = native_lsl.create_outlet(
                name=name,
                stype=stype,
                channel_count=self._n_ch,
                nominal_srate=float(srate),
                channel_format="double64",
                source_id=source_id,
            )
            self._mode = "native"
            return
        if not dll_file.is_file():
            raise RuntimeError(f"No se encontró pylsl ni la librería nativa liblsl en: {dll_file}")

        lib = ctypes.CDLL(str(dll_file))
        lib.lsl_create_streaminfo.argtypes = [c_char_p, c_char_p, c_int, c_double, c_int, c_char_p]
        lib.lsl_create_streaminfo.restype = c_void_p
        lib.lsl_destroy_streaminfo.argtypes = [c_void_p]
        lib.lsl_get_desc.argtypes = [c_void_p]
        lib.lsl_get_desc.restype = c_void_p
        lib.lsl_append_child.argtypes = [c_void_p, c_char_p]
        lib.lsl_append_child.restype = c_void_p
        lib.lsl_append_child_value.argtypes = [c_void_p, c_char_p, c_char_p]
        lib.lsl_append_child_value.restype = c_void_p
        lib.lsl_create_outlet.argtypes = [c_void_p, c_int, c_int]
        lib.lsl_create_outlet.restype = c_void_p
        lib.lsl_destroy_outlet.argtypes = [c_void_p]
        lib.lsl_push_sample_d.argtypes = [c_void_p, ctypes.POINTER(c_double)]
        lib.lsl_push_sample_d.restype = c_int

        # cf_double64 = 2 en liblsl C API
        info = lib.lsl_create_streaminfo(
            name.encode("utf-8"),
            stype.encode("utf-8"),
            self._n_ch,
            float(srate),
            2,
            source_id.encode("utf-8"),
        )
        if not info:
            raise RuntimeError("lsl_create_streaminfo devolvió puntero nulo.")
        desc = lib.lsl_get_desc(info)
        if desc:
            lib.lsl_append_child_value(desc, b"manufacturer", b"Tobii Pro")
            lib.lsl_append_child_value(desc, b"model", b"Tobii Pro Spark")
            chs = lib.lsl_append_child(desc, b"channels")
            if chs:
                for lbl, unit in zip(TOBII_SPARK_CHANNELS, TOBII_SPARK_UNITS):
                    c = lib.lsl_append_child(chs, b"channel")
                    if c:
                        lib.lsl_append_child_value(c, b"label", lbl.encode("utf-8"))
                        lib.lsl_append_child_value(c, b"unit", unit.encode("utf-8"))
                        lib.lsl_append_child_value(c, b"type", b"Gaze")
        outlet = lib.lsl_create_outlet(info, 0, 360)
        if not outlet:
            lib.lsl_destroy_streaminfo(info)
            raise RuntimeError("lsl_create_outlet devolvió puntero nulo.")

        self._lib = lib
        self._info = info
        self._outlet = outlet
        self._buf_type = c_double * self._n_ch
        self._mode = "ctypes"

    @property
    def backend_name(self) -> str:
        return self._mode

    def push_sample(self, sample: list[float]) -> None:
        if self._mode == "native" and self._native_outlet is not None:
            self._native_outlet.push_sample(sample)
        elif self._mode == "pylsl" and self._pylsl_outlet is not None:
            self._pylsl_outlet.push_sample(sample)
        elif self._mode == "ctypes" and self._outlet is not None:
            buf = self._buf_type(*sample)
            self._lib.lsl_push_sample_d(self._outlet, buf)

    def close(self) -> None:
        if self._mode == "native" and self._native_outlet is not None:
            try:
                self._native_outlet.close()
            except Exception:
                pass
            self._native_outlet = None
        elif self._mode == "ctypes":
            if self._outlet:
                try:
                    self._lib.lsl_destroy_outlet(self._outlet)
                except Exception:
                    pass
                self._outlet = None
            if self._info:
                try:
                    self._lib.lsl_destroy_streaminfo(self._info)
                except Exception:
                    pass
                self._info = None
        self._pylsl_outlet = None
        self._mode = "closed"


def pack_tobii_gaze_sample(gaze_data: dict[str, Any]) -> list[float]:
    """Convierte un diccionario `gaze_data` de `tobii_research` al vector LSL de 9 canales.

    Convención estricta de coordenadas normalizadas (0.0 – 1.0, esquina superior izquierda = (0,0),
    esquina inferior derecha = (1,1)), idéntica al importador TSV/CSV de `backend/parser.py`.
    Si un ojo reporta `validity == 0`, sus coordenadas (gaze_x, gaze_y) se emiten como NaN.
    """
    lg = gaze_data.get("left_gaze_point_on_display_area") or (float("nan"), float("nan"))
    rg = gaze_data.get("right_gaze_point_on_display_area") or (float("nan"), float("nan"))
    lp = gaze_data.get("left_pupil_diameter", float("nan"))
    rp = gaze_data.get("right_pupil_diameter", float("nan"))
    lv = 1.0 if int(gaze_data.get("left_gaze_point_validity", 0) or 0) == 1 else 0.0
    rv = 1.0 if int(gaze_data.get("right_gaze_point_validity", 0) or 0) == 1 else 0.0
    dev_ts_us = gaze_data.get("device_time_stamp")
    dev_ts_s = float(dev_ts_us) * 1e-6 if dev_ts_us is not None else time.perf_counter()

    def _f(v: Any) -> float:
        try:
            fv = float(v)
            return fv if math.isfinite(fv) else float("nan")
        except Exception:
            return float("nan")

    def _norm_coord(v: Any, valid: float) -> float:
        if valid < 0.5:
            return float("nan")
        fv = _f(v)
        if not math.isfinite(fv) or fv < -0.5 or fv > 1.5:
            return float("nan")
        return max(0.0, min(1.0, fv))

    return [
        _norm_coord(lg[0], lv) if len(lg) >= 2 else float("nan"),
        _norm_coord(lg[1], lv) if len(lg) >= 2 else float("nan"),
        _norm_coord(rg[0], rv) if len(rg) >= 2 else float("nan"),
        _norm_coord(rg[1], rv) if len(rg) >= 2 else float("nan"),
        _f(lp),
        _f(rp),
        lv,
        rv,
        dev_ts_s,
    ]


def run_bridge_loop(
    stop_event: threading.Event,
    frequency_hz: float = 60.0,
    address: str = "",
    lsl_dll_path: str | Path | None = None,
    native_lsl: Any = None,
    simulate: bool = False,
    on_status: Callable[[dict[str, Any]], None] | None = None,
) -> None:
    """Ejecuta el puente Tobii Pro Spark → LSL hasta que `stop_event` sea activado."""

    def _emit(payload: dict[str, Any]) -> None:
        if on_status:
            on_status(payload)
        else:
            print("BRIDGE_STATUS " + json.dumps(payload, ensure_ascii=False), flush=True)

    if simulate:
        srate = float(frequency_hz or 60.0)
        outlet = _StandaloneLslOutlet(
            name=TOBII_SPARK_STREAM_NAME,
            stype=TOBII_SPARK_STREAM_TYPE,
            srate=srate,
            source_id="tobii_pro_spark_sim_test",
            lsl_dll_path=lsl_dll_path,
            native_lsl=native_lsl,
        )
        t0 = time.perf_counter()
        n = 0
        _emit({
            "state": "streaming",
            "stream_name": TOBII_SPARK_STREAM_NAME,
            "model": "Tobii Pro Spark (Test Synthetic)",
            "serial": "TPSP-TEST-0001",
            "frequency_hz": srate,
            "lsl_backend": outlet.backend_name,
            "samples_sent": 0,
            "effective_hz": srate,
        })
        dt = 1.0 / max(1.0, srate)
        last_report = t0
        try:
            while not stop_event.is_set():
                t_rel = n * dt
                target = t0 + t_rel
                now = time.perf_counter()
                if target > now:
                    stop_event.wait(min(0.05, target - now))
                    if stop_event.is_set():
                        break
                gx = 0.50 + 0.18 * math.sin(2.0 * math.pi * 0.25 * t_rel)
                gy = 0.48 + 0.12 * math.cos(2.0 * math.pi * 0.18 * t_rel)
                pup = 3.45 + 0.15 * math.sin(2.0 * math.pi * 0.10 * t_rel)
                outlet.push_sample([
                    gx, gy, gx + 0.004, gy - 0.002,
                    pup, pup + 0.02, 1.0, 1.0, t_rel,
                ])
                n += 1
                now2 = time.perf_counter()
                if now2 - last_report >= 1.0:
                    eff = n / max(1e-6, now2 - t0)
                    _emit({
                        "state": "streaming",
                        "stream_name": TOBII_SPARK_STREAM_NAME,
                        "model": "Tobii Pro Spark (Test Synthetic)",
                        "serial": "TPSP-TEST-0001",
                        "frequency_hz": srate,
                        "lsl_backend": outlet.backend_name,
                        "samples_sent": n,
                        "effective_hz": round(eff, 1),
                    })
                    last_report = now2
        finally:
            outlet.close()
            _emit({"state": "stopped", "samples_sent": n})
        return

    # ---- Modo hardware real vía SDK oficial `tobii_research` ----
    try:
        import tobii_research as tr  # type: ignore
    except Exception as exc:
        _emit({
            "state": "error",
            "error": f"No se encontró el módulo 'tobii_research' en Python {sys.version.split()[0]}: {exc}",
            "hint": "Configura la ruta a un entorno Python 3.10 con 'pip install tobii-research' en 01 Dispositivos.",
        })
        return

    try:
        eyetrackers = tr.find_all_eyetrackers()
    except Exception as exc:
        _emit({"state": "error", "error": f"Error buscando eye trackers Tobii Pro: {exc}"})
        return

    if not eyetrackers:
        _emit({
            "state": "error",
            "error": "No se detectó ningún Tobii Pro Spark conectado por USB.",
            "hint": "Verifica el cable USB, el LED del Tobii Pro Spark y que Tobii Pro Eye Tracker Manager lo reconozca.",
        })
        return

    et = None
    if address:
        et = next((e for e in eyetrackers if address.lower() in str(e.address).lower()), None)
    if et is None:
        et = next((e for e in eyetrackers if "spark" in str(e.model).lower()), eyetrackers[0])

    # Configurar frecuencia solicitada (60 o 33 Hz para Spark) si está soportada
    try:
        supported = list(et.get_all_gaze_output_frequencies())
        if float(frequency_hz) in supported:
            et.set_gaze_output_frequency(float(frequency_hz))
    except Exception:
        pass

    actual_hz = float(et.get_gaze_output_frequency() or frequency_hz or 60.0)
    outlet = _StandaloneLslOutlet(
        name=TOBII_SPARK_STREAM_NAME,
        stype=TOBII_SPARK_STREAM_TYPE,
        srate=actual_hz,
        source_id=f"tobii_pro_{et.serial_number}",
        lsl_dll_path=lsl_dll_path,
        native_lsl=native_lsl,
    )

    state_box = {"n": 0, "t0": time.perf_counter()}

    def _on_gaze(gaze_data: dict[str, Any]) -> None:
        try:
            outlet.push_sample(pack_tobii_gaze_sample(gaze_data))
            state_box["n"] += 1
        except Exception:
            pass

    et.subscribe_to(tr.EYETRACKER_GAZE_DATA, _on_gaze, as_dictionary=True)
    _emit({
        "state": "streaming",
        "stream_name": TOBII_SPARK_STREAM_NAME,
        "model": str(et.model),
        "serial": str(et.serial_number),
        "address": str(et.address),
        "frequency_hz": actual_hz,
        "lsl_backend": outlet.backend_name,
        "samples_sent": 0,
        "effective_hz": 0.0,
    })

    try:
        while not stop_event.is_set():
            stop_event.wait(1.0)
            if stop_event.is_set():
                break
            elapsed = max(1e-6, time.perf_counter() - state_box["t0"])
            _emit({
                "state": "streaming",
                "stream_name": TOBII_SPARK_STREAM_NAME,
                "model": str(et.model),
                "serial": str(et.serial_number),
                "address": str(et.address),
                "frequency_hz": actual_hz,
                "lsl_backend": outlet.backend_name,
                "samples_sent": state_box["n"],
                "effective_hz": round(state_box["n"] / elapsed, 1),
            })
    finally:
        try:
            et.unsubscribe_from(tr.EYETRACKER_GAZE_DATA, _on_gaze)
        except Exception:
            pass
        outlet.close()
        _emit({"state": "stopped", "samples_sent": state_box["n"]})


def main() -> int:
    ap = argparse.ArgumentParser(description="Puente LSL nativo para Tobii Pro Spark (BELAP NeuroLab)")
    ap.add_argument("--freq", type=float, default=60.0)
    ap.add_argument("--address", type=str, default="")
    ap.add_argument("--lsl-dll", type=str, default="")
    ap.add_argument("--simulate", action="store_true", help="Solo para pruebas automatizadas")
    args = ap.parse_args()

    stop_ev = threading.Event()

    def _sig(*_a):
        stop_ev.set()

    atexit.register(stop_ev.set)
    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is not None:
            try:
                signal.signal(sig, _sig)
            except Exception:
                pass

    run_bridge_loop(
        stop_event=stop_ev,
        frequency_hz=args.freq,
        address=args.address,
        lsl_dll_path=args.lsl_dll or None,
        simulate=bool(args.simulate),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

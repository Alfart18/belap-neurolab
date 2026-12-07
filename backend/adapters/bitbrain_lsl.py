"""Adaptador desacoplado para dispositivos Bitbrain:
- Bitbrain Diadem (12 ch EEG + IMU 9 ejes, 256 SPS)
- Bitbrain Versatile EEG (32 ch EEG + IMU 9 ejes, 256 SPS)
- Bitbrain Ring (EDA + BVP/PPG + ACC 3 ejes, 32 SPS)

Opera mediante streams LSL reales emitidos por Bitbrain SennsLite / Bitbrain Programming Platform
(vía libs/lsl.dll) y detecta además si existe una biblioteca nativa del Bitbrain C SDK instalada.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import DeviceAdapter


def classify_bitbrain_stream(meta: dict[str, Any]) -> dict[str, Any] | None:
    """Clasifica un stream LSL descubierto según los equipos Bitbrain confirmados en BELAP."""
    name = str(meta.get("name") or "")
    stype = str(meta.get("type") or "")
    n_ch = int(meta.get("channel_count") or 0)
    srate = float(meta.get("nominal_srate") or 0.0)
    name_low = name.lower()
    type_low = stype.lower()
    if type_low == "markers" or name_low.endswith("_quality") or name_low in ("markers", "sync", "start_stop"):
        return None
    low = f"{name_low} {type_low}"

    if any(k in low for k in ("ring", "eda", "gsr", "bvp", "ppg", "galvanic")):
        return {
            "model_id": "bitbrain_ring",
            "model_name": "Bitbrain Ring (EDA · BVP · ACC)",
            "modality": "ring",
            "expected_srate": 32.0,
        }
    if "diadem" in low or ("eeg" in low and n_ch == 12):
        return {
            "model_id": "bitbrain_12",
            "model_name": "Bitbrain Diadem (12 ch)",
            "modality": "eeg",
            "expected_srate": 256.0,
        }
    if "versatile" in low or "bitbrain" in low or ("eeg" in low and n_ch >= 28):
        return {
            "model_id": "bitbrain_32",
            "model_name": "Bitbrain Versatile EEG (32 ch)",
            "modality": "eeg",
            "expected_srate": 256.0,
        }
    if "eeg" in low:
        return {
            "model_id": "eeg_generic",
            "model_name": f"EEG genérico ({n_ch} ch)",
            "modality": "eeg",
            "expected_srate": srate or 256.0,
        }
    return None


def locate_bitbrain_c_sdk(project_root: Path) -> str | None:
    """Busca si el Bitbrain C SDK está instalado localmente (sin inventar rutas ni librerías)."""
    candidates = [
        project_root / "libs" / "bitbrain_sdk.dll",
        project_root / "libs" / "BitbrainSDK.dll",
        Path(r"C:\Program Files\Bitbrain"),
        Path(r"C:\Program Files (x86)\Bitbrain"),
    ]
    for p in candidates:
        if p.is_file():
            return str(p)
        if p.is_dir():
            for dll in p.rglob("*bitbrain*.dll"):
                return str(dll)
    return None


class BitbrainLSLAdapter(DeviceAdapter):
    adapter_id = "bitbrain"
    vendor = "Bitbrain"
    device_family = "EEG & Biosignals (Diadem · Versatile 32 · Ring)"
    supported_models = [
        "Bitbrain Diadem (12 ch · 256 Hz)",
        "Bitbrain Versatile EEG (32 ch · 256 Hz)",
        "Bitbrain Ring (EDA/BVP/ACC · 32 Hz)",
    ]

    def __init__(self, recorder, project_root: Path):
        super().__init__()
        self._recorder = recorder
        self._project_root = Path(project_root)
        self.sdk_path = locate_bitbrain_c_sdk(self._project_root)

    def discover(self, streams: list[dict[str, Any]] | None = None, **kwargs) -> list[dict[str, Any]]:
        self.sdk_path = locate_bitbrain_c_sdk(self._project_root)
        active = streams if streams is not None else self._recorder.get_status().get("streams", [])
        found = []
        for st in active:
            cls = classify_bitbrain_stream(st)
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
        self._mark_check(state, found)
        return found

    def get_status(self) -> dict[str, Any]:
        st = super().get_status()
        st["c_sdk_detected"] = bool(self.sdk_path)
        st["c_sdk_path"] = self.sdk_path
        st["lsl_ready"] = bool(self._recorder.lsl.available)
        return st

"""Catálogo oficial de los 15 dispositivos Bitbrain (SennsLite V2.0) + plugins externos y almacén de configuración."""

from __future__ import annotations

import json
from pathlib import Path
import re
import uuid
from typing import Any

from .interfaces import DeviceProfile, SignalSpec

# Orden anatómico 10-10 de frente hacia atrás y de izquierda a derecha (SennsLite V2.0)
ANATOMIC_ORDER_10_10: tuple[str, ...] = (
    # Prefrontal / Frontal
    "Fp1", "Fpz", "Fp2",
    "AF7", "AF3", "AFz", "AF4", "AF8",
    "F9", "F7", "F5", "F3", "F1", "Fz", "F2", "F4", "F6", "F8", "F10",
    # Fronto-central / Fronto-temporal
    "FT9", "FT7", "FC5", "FC3", "FC1", "FCz", "FC2", "FC4", "FC6", "FT8", "FT10",
    # Central / Temporal
    "T7", "C5", "C3", "C1", "Cz", "C2", "C4", "C6", "T8",
    # Centro-parietal / Temporo-parietal
    "TP9", "TP7", "CP5", "CP3", "CP1", "CPz", "CP2", "CP4", "CP6", "TP8", "TP10",
    "A1", "A2", "M1", "M2",
    # Parietal
    "P9", "P7", "P5", "P3", "P1", "Pz", "P2", "P4", "P6", "P8", "P10",
    # Parieto-occipital / Occipital
    "PO7", "PO3", "POz", "PO4", "PO8",
    "O1", "Oz", "O2", "Iz",
)

_ANATOMIC_RANK = {ch.lower(): idx for idx, ch in enumerate(ANATOMIC_ORDER_10_10)}

_LAYOUT_DIADEM_12 = ("AF7", "Fp1", "Fp2", "AF8", "F3", "F4", "P3", "P4", "PO7", "O1", "O2", "PO8")
_LAYOUT_AIR_8 = ("Fp1", "Fp2", "F3", "F4", "P3", "P4", "O1", "O2")
_LAYOUT_HERO_10 = ("FC3", "FCz", "FC4", "C3", "Cz", "C4", "CP3", "CPz", "CP4", "Pz")
_LAYOUT_IKON_5 = ("AF7", "A1", "Fp2", "AF8", "A2")
_LAYOUT_IKON_SLEEP_2 = ("AF7", "AF8")
_LAYOUT_CAP_8 = ("Fpz", "F3", "Fz", "F4", "P3", "P4", "O1", "O2")
_LAYOUT_CAP_16 = ("Fpz", "F7", "F3", "Fz", "F4", "F8", "C3", "Cz", "C4", "P7", "P3", "Pz", "P4", "P8", "O1", "O2")
_LAYOUT_CAP_32 = (
    "Fp1", "Fpz", "Fp2", "AF3", "AF4", "F7", "F3", "Fz", "F4", "F8",
    "FC5", "FC1", "FC2", "FC6", "T7", "C3", "Cz", "C4", "T8",
    "CP5", "CP1", "CP2", "CP6", "P7", "P3", "Pz", "P4", "P8", "POz", "O1", "Oz", "O2",
)
_LAYOUT_CAP_64 = (
    "Fp1", "Fpz", "AF7", "AF3", "F9", "F7", "F5", "F3", "F1", "Fz",
    "FT9", "FT7", "FC5", "FC3", "FC1", "FCz", "T7", "C5", "C3", "C1",
    "Cz", "TP7", "CP5", "CP3", "CP1", "P7", "P5", "P3", "P1", "PO7",
    "PO3", "O1", "Fp2", "AF4", "AF8", "F2", "F4", "F6", "F8", "F10",
    "FC2", "FC4", "FC6", "FT8", "FT10", "C2", "C4", "C6", "T8", "CPz",
    "CP2", "CP4", "CP6", "TP8", "Pz", "P2", "P4", "P6", "P8", "POz",
    "PO4", "PO8", "Oz", "O2",
)


def _imu9(sig_id: str = "imu") -> SignalSpec:
    return SignalSpec(sig_id, 9, 32.0, 1, "g / deg/s / uT", f"_{sig_id}", "IMU 9 ejes (ACC+GYRO+MAG)")


def _imu6() -> SignalSpec:
    return SignalSpec("imu", 6, 32.0, 1, "g / deg/s", "_imu", "IMU 6 ejes (ACC+GYRO)")


BITBRAIN_DEVICE_CATALOG: dict[str, DeviceProfile] = {
    "bth_diadem_ec": DeviceProfile(
        device_type="bth_diadem_ec", vendor="Bitbrain", display_name="Bitbrain Diadem (12 ch)",
        category="eeg", serial_prefix="BBT-E12-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 12, 256.0, 8, "uV", "_eeg", "EEG seco 12 canales (DC–40 Hz)"),
            _imu9(),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo (excluyente con DIN)"),
            SignalSpec("din", 1, 256.0, 8, "bit", "_din", "Entrada digital TTL (excluyente con Photodiode)"),
        ),
        default_signals=("eeg", "imu"),
        exclusive_signal_pairs=(("photodiode", "din"),),
        default_layout=_LAYOUT_DIADEM_12, default_reference="A1", default_ground="Fpz",
        sd_card_supported=True, notes="EEG seco 12 ch · 256 SPS · 24-bit · Bluetooth Classic + SD ext. 8 GB.",
    ),
    "bth_diadem_b": DeviceProfile(
        device_type="bth_diadem_b", vendor="Bitbrain", display_name="Bitbrain Air (8 ch)",
        category="eeg", serial_prefix="BBT-E08-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 8, 256.0, 8, "uV", "_eeg", "EEG seco 8 canales"),
            _imu9(),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 1, 256.0, 8, "bit", "_din", "Entrada digital TTL"),
        ),
        default_signals=("eeg", "imu"),
        exclusive_signal_pairs=(("photodiode", "din"),),
        default_layout=_LAYOUT_AIR_8, default_reference="A1", default_ground="Fpz",
        sd_card_supported=True, notes="EEG seco 8 ch · 256 SPS · Bluetooth Classic + SD ext.",
    ),
    "bth_motor_cap": DeviceProfile(
        device_type="bth_motor_cap", vendor="Bitbrain", display_name="Bitbrain Hero (10 ch)",
        category="eeg", serial_prefix="BBT-SMT-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 10, 256.0, 8, "uV", "_eeg", "EEG seco motor 10 canales"),
            _imu9(),
        ),
        default_signals=("eeg", "imu"),
        default_layout=_LAYOUT_HERO_10, default_reference="A1", default_ground="Fpz",
        sd_card_supported=True, notes="EEG seco motor 10 ch (sin conector photodiode/DIN).",
    ),
    "ikon_back": DeviceProfile(
        device_type="ikon_back", vendor="Bitbrain", display_name="Bitbrain Ikon (5 ch BLE)",
        category="eeg", serial_prefix="BBT-E05-", connectivity=("ble",),
        signals=(
            SignalSpec("eeg", 5, 256.0, 8, "uV", "_eeg", "EEG textil 5 canales (ref amp Fp1)"),
            _imu9(),
        ),
        default_signals=("eeg", "imu"),
        default_layout=_LAYOUT_IKON_5, default_reference="Fp1", default_ground="Fpz",
        sd_card_supported=True, supports_reref_visual=True,
        notes="BLE (Windows 11) + SD int. 16 GB. Re-referenciación visual A1/A2/None (guarda crudo ref Fp1).",
    ),
    "ikon_snap": DeviceProfile(
        device_type="ikon_snap", vendor="Bitbrain", display_name="Bitbrain Ikon Sleep (2 ch + PPG BLE)",
        category="eeg", serial_prefix="BBT-E05-", connectivity=("ble",),
        signals=(
            SignalSpec("eeg", 2, 256.0, 8, "uV", "_eeg", "EEG textil sueño 2 canales"),
            _imu9(),
            SignalSpec("ppg", 3, 32.0, 1, "nA", "_ppg", "PPG óptico 3 ch (Rojo/IR/Verde)"),
        ),
        default_signals=("eeg", "imu", "ppg"),
        default_layout=_LAYOUT_IKON_SLEEP_2, default_reference="Fp1", default_ground="Fpz",
        sd_card_supported=True, supports_reref_visual=True,
        notes="BLE + SD int. 16 GB. Requiere AC y suspensión desactivada para grabaciones nocturnas.",
    ),
    "bth_ring": DeviceProfile(
        device_type="bth_ring", vendor="Bitbrain", display_name="Bitbrain Ring (EDA · BVP · ACC)",
        category="biosignal", serial_prefix="BBT-FBR-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("gsr_bvp_acc", 5, 32.0, 2, "S / uV / g", "_signal", "GSR (ch1), BVP (ch2), ACC x/y/z (ch3-5)"),
        ),
        default_signals=("gsr_bvp_acc",),
        default_layout=("GSR", "BVP", "ACC_X", "ACC_Y", "ACC_Z"),
        sd_card_supported=False,
        notes="32 SPS (2 muestras/bloque) · Calidad ring_quality (GSR/BVP/ACC) · Outlet LSL <name>_signal.",
    ),
    "bth_biosensing": DeviceProfile(
        device_type="bth_biosensing", vendor="Bitbrain", display_name="Bitbrain Versatile Bio",
        category="biosignal", serial_prefix="BBT-BIO-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("exg", 9, 256.0, 8, "uV", "_exg", "9 canales bipolares ExG (ECG/EMG)"),
            SignalSpec("analog", 7, 256.0, 8, "uV", "_analog", "7 entradas analógicas (GSR/Resp/Temp)"),
            _imu9(),
            SignalSpec("din", 3, 256.0, 8, "bit", "_din", "3 entradas digitales TTL"),
            SignalSpec("dout", 1, 256.0, 8, "bit", "_dout", "Salida digital TTL sync"),
        ),
        default_signals=("exg", "analog", "imu"),
        sd_card_supported=True, notes="Sistema multipropósito ExG/Analógico (sin calidad EEG).",
    ),
    "bth_cap_08": DeviceProfile(
        device_type="bth_cap_08", vendor="Bitbrain", display_name="Bitbrain Versatile EEG 8",
        category="eeg", serial_prefix="BBT-E08-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 8, 256.0, 8, "uV", "_eeg", "EEG semi-seco 8 canales"),
            _imu9(),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 1, 256.0, 8, "bit", "_din", "Entrada digital TTL"),
        ),
        default_signals=("eeg", "imu"),
        exclusive_signal_pairs=(("photodiode", "din"),),
        default_layout=_LAYOUT_CAP_8, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=True,
    ),
    "bth_cap_16": DeviceProfile(
        device_type="bth_cap_16", vendor="Bitbrain", display_name="Bitbrain Versatile EEG 16",
        category="eeg", serial_prefix="BBT-E16-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 16, 256.0, 8, "uV", "_eeg", "EEG semi-seco 16 canales"),
            _imu9(),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 1, 256.0, 8, "bit", "_din", "Entrada digital TTL"),
        ),
        default_signals=("eeg", "imu"),
        exclusive_signal_pairs=(("photodiode", "din"),),
        default_layout=_LAYOUT_CAP_16, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=True,
    ),
    "bth_cap_32": DeviceProfile(
        device_type="bth_cap_32", vendor="Bitbrain", display_name="Bitbrain Versatile EEG 32",
        category="eeg", serial_prefix="BBT-E32-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 32, 256.0, 8, "uV", "_eeg", "EEG semi-seco 32 canales (DC–70 Hz)"),
            _imu9(),
            SignalSpec("exg", 2, 256.0, 8, "uV", "_exg", "2 canales bipolares ExG"),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 3, 256.0, 8, "bit", "_din", "3 entradas digitales TTL"),
        ),
        default_signals=("eeg", "imu", "photodiode"),
        default_layout=_LAYOUT_CAP_32, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=True,
        notes="EEG semi-seco 32 ch (10-10) · 256 SPS · Layout 10-10 editable + orden anatómico.",
    ),
    "bth_cap_64": DeviceProfile(
        device_type="bth_cap_64", vendor="Bitbrain", display_name="Bitbrain Versatile EEG 64 (Dual)",
        category="eeg", serial_prefix="BBT-E32-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 64, 256.0, 8, "uV", "_eeg", "EEG semi-seco 64 canales (Main+Secondary)"),
            _imu9("imu_left"),
            _imu9("imu_right"),
            SignalSpec("exg", 2, 256.0, 8, "uV", "_exg", "2 canales bipolares ExG"),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
        ),
        default_signals=("eeg", "imu_left", "imu_right"),
        default_layout=_LAYOUT_CAP_64, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=False, dual_serial=True,
        notes="Requiere dos amplificadores de 32 ch emparejados (Main izq. + Secondary der.). Sin SD card.",
    ),
    "bth_baby_cap_16": DeviceProfile(
        device_type="bth_baby_cap_16", vendor="Bitbrain", display_name="Bitbrain Versatile Kids 16",
        category="eeg", serial_prefix="BBT-E16-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 16, 256.0, 8, "uV", "_eeg", "EEG pediátrico 16 canales"),
            _imu9(),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 1, 256.0, 8, "bit", "_din", "Entrada digital TTL"),
        ),
        default_signals=("eeg", "imu"),
        exclusive_signal_pairs=(("photodiode", "din"),),
        default_layout=_LAYOUT_CAP_16, default_reference="FCz", default_ground="AFz",
        custom_layout_supported=True, reference_editable=True, sd_card_supported=True,
    ),
    "bth_baby_cap_32": DeviceProfile(
        device_type="bth_baby_cap_32", vendor="Bitbrain", display_name="Bitbrain Versatile Kids 32",
        category="eeg", serial_prefix="BBT-E32-", connectivity=("bt_classic",),
        signals=(
            SignalSpec("eeg", 32, 256.0, 8, "uV", "_eeg", "EEG pediátrico 32 canales"),
            _imu9(),
            SignalSpec("exg", 2, 256.0, 8, "uV", "_exg", "2 canales bipolares ExG"),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo"),
            SignalSpec("din", 3, 256.0, 8, "bit", "_din", "3 entradas digitales TTL"),
        ),
        default_signals=("eeg", "imu"),
        default_layout=_LAYOUT_CAP_32, default_reference="FCz", default_ground="AFz",
        custom_layout_supported=True, reference_editable=True, sd_card_supported=True,
    ),
    "versatile_plus_16": DeviceProfile(
        device_type="versatile_plus_16", vendor="Bitbrain", display_name="Bitbrain Versatile Plus 16",
        category="eeg", serial_prefix="BBT-VP2-", connectivity=("bt_classic", "usb"),
        signals=(
            SignalSpec("eeg", 16, 256.0, 8, "uV", "_eeg", "EEG 16 ch (BT 256 / USB hasta 1024 / SD hasta 2048 Hz)"),
            _imu6(),
            SignalSpec("exg", 2, 256.0, 8, "uV", "_exg", "2 canales bipolares ExG"),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo (excluyente con DIO)"),
            SignalSpec("dio", 1, 256.0, 8, "bit", "_dio", "Digital I/O configurable (Input TTL o Output sync)"),
        ),
        default_signals=("eeg", "imu", "dio"),
        exclusive_signal_pairs=(("photodiode", "dio"),),
        default_layout=_LAYOUT_CAP_16, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=True,
        configurable_srates_bt_sd=(256, 512, 1024, 2048),
        configurable_srates_usb=(256, 512, 1024),
        notes="Soporta USB (con Isolator, hasta 1024 Hz) o Bluetooth + SD interna 64 GB (hasta 2048 Hz).",
    ),
    "versatile_plus_32": DeviceProfile(
        device_type="versatile_plus_32", vendor="Bitbrain", display_name="Bitbrain Versatile Plus 32",
        category="eeg", serial_prefix="BBT-VP2-", connectivity=("bt_classic", "usb"),
        signals=(
            SignalSpec("eeg", 32, 256.0, 8, "uV", "_eeg", "EEG 32 ch (BT 256 / USB hasta 1024 / SD hasta 2048 Hz)"),
            _imu6(),
            SignalSpec("exg", 2, 256.0, 8, "uV", "_exg", "2 canales bipolares ExG"),
            SignalSpec("photodiode", 1, 256.0, 8, "uV", "_photodiode", "Fotodiodo (excluyente con DIO)"),
            SignalSpec("dio", 1, 256.0, 8, "bit", "_dio", "Digital I/O configurable (Input TTL o Output sync)"),
        ),
        default_signals=("eeg", "imu", "dio"),
        exclusive_signal_pairs=(("photodiode", "dio"),),
        default_layout=_LAYOUT_CAP_32, default_reference="A1", default_ground="AFz",
        custom_layout_supported=True, sd_card_supported=True,
        configurable_srates_bt_sd=(256, 512, 1024, 2048),
        configurable_srates_usb=(256, 512, 1024),
        notes="Soporta USB (con Isolator, hasta 1024 Hz) o Bluetooth + SD interna 64 GB (hasta 2048 Hz).",
    ),
}

EXTERNAL_PLUGIN_CATALOG: dict[str, DeviceProfile] = {
    "tobii_pro_spark": DeviceProfile(
        device_type="tobii_pro_spark", vendor="Tobii Pro", display_name="Tobii Pro Spark (60 Hz USB)",
        category="eye_tracking", serial_prefix="TPS-", connectivity=("usb",),
        signals=(
            SignalSpec("gaze", 6, 60.0, 1, "norm / mm", "_gaze", "Mirada X/Y, pupila izq/der, validez"),
        ),
        default_signals=("gaze",),
        default_layout=("GazeX", "GazeY", "PupilL", "PupilR", "ValidL", "ValidR"),
        notes="Plugin externo Tobii Pro Spark vía puente LSL o importación TSV/CSV.",
    ),
    "tobii_pro_glasses3": DeviceProfile(
        device_type="tobii_pro_glasses3", vendor="Tobii Pro", display_name="Tobii Pro Glasses 3 (50/100 Hz LAN)",
        category="eye_tracking", serial_prefix="TG03-", connectivity=("wifi",),
        signals=(
            SignalSpec("gaze", 6, 50.0, 1, "norm / mm", "_gaze", "Mirada 2D/3D, pupila, escena"),
            SignalSpec("imu", 6, 100.0, 1, "g / deg/s", "_imu", "IMU 6 ejes de las gafas"),
        ),
        default_signals=("gaze",),
        default_layout=("GazeX", "GazeY", "PupilL", "PupilR", "GazeZ", "Valid"),
        notes="Plugin externo Tobii Pro Glasses 3 vía LAN REST (192.168.75.51) o carpeta de grabación.",
    ),
}


def get_full_catalog() -> dict[str, DeviceProfile]:
    out = dict(BITBRAIN_DEVICE_CATALOG)
    out.update(EXTERNAL_PLUGIN_CATALOG)
    return out


def sort_channels_anatomic(channels: list[str]) -> list[int]:
    """Devuelve índices para ordenar canales EEG por región anatómica 10-10 (frontal → occipital)."""
    return sorted(
        range(len(channels)),
        key=lambda i: (_ANATOMIC_RANK.get(channels[i].strip().lower(), 9999), i),
    )


def validate_device_signals(device_type: str, signals: list[str]) -> list[str]:
    """Valida exclusiones mutuas oficiales (ej. photodiode vs din/dio) y filtra señales válidas."""
    cat = get_full_catalog()
    prof = cat.get(device_type)
    if prof is None:
        raise ValueError(f"Tipo de dispositivo desconocido: {device_type}")
    allowed = {s.signal_id for s in prof.signals}
    clean = [s for s in dict.fromkeys(signals) if s in allowed]
    if not clean:
        clean = list(prof.default_signals)
    for a, b in prof.exclusive_signal_pairs:
        if a in clean and b in clean:
            raise ValueError(
                f"En {prof.display_name}, las señales '{a}' y '{b}' comparten conector físico "
                "y son mutuamente excluyentes."
            )
    return clean


SERIAL_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9\-_]{2,31}$")


def validate_device_serial(serial: str, prof: DeviceProfile) -> str:
    """Valida que el código/serial tenga formato científico válido y prefijo coherente."""
    s = str(serial or "").strip().upper()
    if not s:
        raise ValueError(
            f"El código/serial es obligatorio para {prof.display_name} (ejemplo: {prof.serial_prefix}001)."
        )
    if not SERIAL_PATTERN.match(s):
        raise ValueError(
            f"Formato de serial inválido ('{s}'). Usa 3–32 caracteres alfanuméricos y guiones (ej. {prof.serial_prefix}001)."
        )
    if prof.serial_prefix and not s.startswith(prof.serial_prefix.upper()):
        raise ValueError(
            f"El serial de {prof.display_name} debe iniciar con '{prof.serial_prefix}' (ej. {prof.serial_prefix}001)."
        )
    if prof.serial_prefix and len(s) <= len(prof.serial_prefix):
        raise ValueError(
            f"Completa el identificador después del prefijo '{prof.serial_prefix}' (ej. {prof.serial_prefix}001)."
        )
    return s


DEFAULT_USER_SETTINGS: dict[str, Any] = {
    "theme": "light",  # "light" (predeterminado escritorio científico) | "dark"
    "power_line_freq": 60,  # 60 Hz Perú / América; 50 Hz Europa
    "csv_export_mode": "full",  # "full" | "lite"
    "lsl_events": {
        "enabled": True,
        "add_start_stop": True,
        "add_user_markers": True,
        "add_impedances": True,
        "add_sync": True,
    },
    "markers": [
        {"key": "Space", "label": "STIM_ONSET"},
        {"key": "Tab", "label": "BASELINE"},
        {"key": "Enter", "label": "RESPONSE"},
    ],
    "study": {
        "participant_id": "P001",
        "dataset_name": "BELAP_Study_01",
        "session_code": "S001",
    },
    "devices": [],
}

ALLOWED_MARKER_KEYS = {
    "Space", "Tab", "Enter",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
}


class DeviceConfigStore:
    """Persiste configuración de dispositivos, layouts 10-10, marcadores y preferencias en JSON."""

    def __init__(self, data_dir: Path):
        self.path = Path(data_dir) / "senns_config.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                merged = json.loads(json.dumps(DEFAULT_USER_SETTINGS))
                merged.update({k: v for k, v in raw.items() if k in merged})
                if isinstance(raw.get("lsl_events"), dict):
                    merged["lsl_events"].update(raw["lsl_events"])
                if isinstance(raw.get("study"), dict):
                    merged["study"].update(raw["study"])
                return merged
            except Exception:
                pass
        return json.loads(json.dumps(DEFAULT_USER_SETTINGS))

    def _save(self) -> None:
        self.path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")

    def get_all(self) -> dict[str, Any]:
        return json.loads(json.dumps(self._data))

    def update_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        if "theme" in payload:
            th = str(payload["theme"] or "light").strip().lower()
            if th not in ("light", "dark"):
                raise ValueError("El tema de interfaz debe ser 'light' o 'dark'.")
            self._data["theme"] = th

        if "power_line_freq" in payload:
            pf = int(payload["power_line_freq"])
            if pf not in (50, 60):
                raise ValueError("La frecuencia de red eléctrica debe ser 50 o 60 Hz.")
            self._data["power_line_freq"] = pf

        if "csv_export_mode" in payload:
            mode = str(payload["csv_export_mode"]).lower()
            if mode not in ("full", "lite"):
                raise ValueError("El modo CSV debe ser 'full' o 'lite'.")
            self._data["csv_export_mode"] = mode

        if isinstance(payload.get("lsl_events"), dict):
            for k in ("enabled", "add_start_stop", "add_user_markers", "add_impedances", "add_sync"):
                if k in payload["lsl_events"]:
                    self._data["lsl_events"][k] = bool(payload["lsl_events"][k])

        if isinstance(payload.get("study"), dict):
            for k in ("participant_id", "dataset_name", "session_code"):
                if k in payload["study"]:
                    self._data["study"][k] = str(payload["study"][k]).strip() or DEFAULT_USER_SETTINGS["study"][k]

        if "markers" in payload:
            markers = payload["markers"] or []
            if len(markers) > 5:
                raise ValueError("SennsLite permite configurar hasta 5 teclas de marcador.")
            seen_keys: set[str] = set()
            clean_m = []
            for item in markers:
                k = str(item.get("key") or "").strip()
                lbl = str(item.get("label") or "").strip()
                if not k or k not in ALLOWED_MARKER_KEYS:
                    raise ValueError(f"Tecla de marcador no válida: '{k}' (usa Space, Tab, Enter o F1–F12).")
                if k in seen_keys:
                    raise ValueError(f"La tecla '{k}' está duplicada; cada marcador debe usar una tecla única.")
                seen_keys.add(k)
                clean_m.append({"key": k, "label": lbl or f"MARKER_{len(clean_m) + 1}"})
            self._data["markers"] = clean_m

        self._save()
        return self.get_all()

    def save_device(self, dev: dict[str, Any]) -> dict[str, Any]:
        cat = get_full_catalog()
        dtype = str(dev.get("device_type") or "").strip()
        if dtype not in cat:
            raise ValueError(f"Perfil de hardware no soportado: {dtype}")
        prof = cat[dtype]

        signals = validate_device_signals(dtype, list(dev.get("signals") or prof.default_signals))
        dev_uuid = str(dev.get("uuid") or "").strip() or str(uuid.uuid4())
        name = str(dev.get("name") or prof.display_name).strip()
        if not name:
            raise ValueError("El nombre del dispositivo no puede estar vacío.")
        raw_serial = dev.get("serial")
        serial = validate_device_serial(
            str(raw_serial if raw_serial is not None else f"{prof.serial_prefix}001"),
            prof,
        )
        # Impedir duplicación de número de serie entre dispositivos distintos del inventario
        for existing in self._data["devices"]:
            if existing.get("uuid") != dev_uuid and str(existing.get("serial") or "").strip().upper() == serial.upper():
                raise ValueError(
                    f"El número de serie '{serial}' ya está registrado en el dispositivo '{existing.get('name', existing.get('device_type'))}'."
                )
        serial_sec = ""
        if prof.dual_serial:
            raw_sec = str(dev.get("serial_secondary") or "").strip()
            if raw_sec:
                serial_sec = validate_device_serial(raw_sec, prof)

        layout_sensors = [str(s).strip() for s in (dev.get("layout_sensors") or []) if str(s).strip()]
        if not layout_sensors:
            layout_sensors = list(prof.default_layout)
        channel_order = str(dev.get("channel_order") or "anatomic").lower()
        if channel_order not in ("anatomic", "sensor"):
            channel_order = "anatomic"

        conn = str(dev.get("connection") or prof.connectivity[0]).strip()
        if conn not in prof.connectivity:
            conn = prof.connectivity[0]

        srate_stream = int(dev.get("srate_streaming") or (256 if prof.category == "eeg" else (60 if dtype == "tobii_pro_spark" else 32)))
        srate_sd = int(dev.get("srate_sd") or srate_stream)
        if conn == "bt_classic" and prof.configurable_srates_bt_sd:
            srate_stream = 256
            if srate_sd not in prof.configurable_srates_bt_sd:
                srate_sd = 256
        elif conn == "usb" and prof.configurable_srates_usb:
            if srate_stream not in prof.configurable_srates_usb:
                srate_stream = 256

        host_val = str(dev.get("host") or ("192.168.75.51" if dtype == "tobii_pro_glasses3" else "")).strip()
        freq_hz = float(dev.get("frequency_hz") or (60.0 if dtype == "tobii_pro_spark" else srate_stream))
        if dtype == "tobii_pro_spark" and freq_hz not in (33.0, 60.0):
            freq_hz = 60.0

        record = {
            "uuid": dev_uuid,
            "device_type": dtype,
            "display_name": prof.display_name,
            "vendor": prof.vendor,
            "category": prof.category,
            "name": name,
            "serial": serial,
            "serial_secondary": serial_sec,
            "signals": signals,
            "sd_card": bool(dev.get("sd_card", False)) and prof.sd_card_supported and conn != "usb",
            "lsl_streaming": bool(dev.get("lsl_streaming", True)),
            "connection": conn,
            "srate_streaming": srate_stream,
            "srate_sd": srate_sd,
            "frequency_hz": freq_hz,
            "host": host_val,
            "dio_mode": int(dev.get("dio_mode", 1)) if int(dev.get("dio_mode", 1)) in (1, 2) else 1,
            "layout_sensors": layout_sensors,
            "layout_reference": str(dev.get("layout_reference") or prof.default_reference),
            "layout_ground": str(dev.get("layout_ground") or prof.default_ground),
            "channel_order": channel_order,
            "assigned_participant": str(dev.get("assigned_participant") or "").strip(),
        }

        devices = [d for d in self._data["devices"] if d.get("uuid") != dev_uuid]
        devices.append(record)
        self._data["devices"] = devices
        self._save()
        return record

    def delete_device(self, dev_uuid: str) -> list[dict[str, Any]]:
        self._data["devices"] = [d for d in self._data["devices"] if d.get("uuid") != dev_uuid]
        self._save()
        return self.get_all()["devices"]

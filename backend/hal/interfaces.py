"""Interfaces base del Hardware Abstraction Layer (HAL) para dispositivos biométricos."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any


class QualityLevel(IntEnum):
    """Escala oficial de 5 niveles de calidad de señal (SennsLite V2.0)."""

    NO_MEASUREMENT = 0  # Gris claro
    OPTIMAL = 1         # Verde
    FAIR = 2            # Amarillo
    BAD = 3             # Rojo
    SATURATED = 4       # Gris oscuro


@dataclass(frozen=True)
class SignalSpec:
    signal_id: str
    channels: int
    srate_hz: float
    samples_per_block: int
    unit: str
    lsl_suffix: str
    description: str = ""


@dataclass(frozen=True)
class DeviceProfile:
    device_type: str
    vendor: str
    display_name: str
    category: str  # "eeg" | "biosignal" | "eye_tracking" | "generic"
    serial_prefix: str
    connectivity: tuple[str, ...]  # ("bt_classic",), ("ble",), ("bt_classic", "usb"), ("usb",), ("wifi",)
    signals: tuple[SignalSpec, ...]
    default_signals: tuple[str, ...]
    exclusive_signal_pairs: tuple[tuple[str, str], ...] = ()
    default_layout: tuple[str, ...] = ()
    default_reference: str = ""
    default_ground: str = ""
    custom_layout_supported: bool = False
    reference_editable: bool = False
    sd_card_supported: bool = False
    dual_serial: bool = False
    configurable_srates_bt_sd: tuple[int, ...] = ()
    configurable_srates_usb: tuple[int, ...] = ()
    supports_reref_visual: bool = False
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_type": self.device_type,
            "vendor": self.vendor,
            "display_name": self.display_name,
            "category": self.category,
            "serial_prefix": self.serial_prefix,
            "connectivity": list(self.connectivity),
            "signals": [
                {
                    "id": s.signal_id,
                    "channels": s.channels,
                    "srate_hz": s.srate_hz,
                    "samples_per_block": s.samples_per_block,
                    "unit": s.unit,
                    "lsl_suffix": s.lsl_suffix,
                    "description": s.description,
                }
                for s in self.signals
            ],
            "default_signals": list(self.default_signals),
            "exclusive_signal_pairs": [list(p) for p in self.exclusive_signal_pairs],
            "default_layout": list(self.default_layout),
            "default_reference": self.default_reference,
            "default_ground": self.default_ground,
            "custom_layout_supported": self.custom_layout_supported,
            "reference_editable": self.reference_editable,
            "sd_card_supported": self.sd_card_supported,
            "dual_serial": self.dual_serial,
            "configurable_srates_bt_sd": list(self.configurable_srates_bt_sd),
            "configurable_srates_usb": list(self.configurable_srates_usb),
            "supports_reref_visual": self.supports_reref_visual,
            "notes": self.notes,
        }


@dataclass
class ConfiguredDevice:
    uuid: str
    device_type: str
    name: str
    serial: str
    serial_secondary: str = ""
    signals: list[str] = field(default_factory=list)
    sd_card: bool = False
    lsl_streaming: bool = True
    connection: str = "bt_classic"
    srate_streaming: int = 256
    srate_sd: int = 256
    dio_mode: int = 1  # 1 = Input, 2 = Output
    layout_sensors: list[str] = field(default_factory=list)
    layout_reference: str = ""
    layout_ground: str = ""
    channel_order: str = "anatomic"  # "anatomic" | "sensor"
    assigned_participant: str = ""


class IBiometricDevice(ABC):
    """Interfaz unificada y dinámica para cualquier sensor (Bitbrain, Tobii, LSL, simulador)."""

    @property
    @abstractmethod
    def device_id(self) -> str:
        ...

    @property
    @abstractmethod
    def profile(self) -> DeviceProfile:
        ...

    @abstractmethod
    def connect(self) -> bool:
        ...

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def start_streaming(self) -> None:
        ...

    @abstractmethod
    def stop_streaming(self) -> None:
        ...

    @abstractmethod
    def get_quality(self) -> list[dict[str, Any]]:
        ...

    @abstractmethod
    def get_status(self) -> dict[str, Any]:
        ...

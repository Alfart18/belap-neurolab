"""Interfaz abstracta de adaptadores de hardware desacoplada por fabricante."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any


class DeviceAdapter(ABC):
    """Contrato estándar para cualquier dispositivo fisiológico o comportamental."""

    adapter_id: str = "generic"
    vendor: str = "Generic"
    device_family: str = "Unknown"
    supported_models: list[str] = []

    def __init__(self):
        self._state: str = "disconnected"  # disconnected | ready | acquiring | error
        self._last_error: str | None = None
        self._last_check: str | None = None
        self._devices: list[dict[str, Any]] = []

    @abstractmethod
    def discover(self, **kwargs) -> list[dict[str, Any]]:
        """Descubre hardware o streams reales disponibles (0 datos simulados)."""

    def get_status(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "vendor": self.vendor,
            "device_family": self.device_family,
            "supported_models": list(self.supported_models),
            "state": self._state,
            "devices": list(self._devices),
            "device_count": len(self._devices),
            "last_error": self._last_error,
            "last_check": self._last_check,
        }

    def _mark_check(self, state: str, devices: list[dict[str, Any]], error: str | None = None):
        self._state = state
        self._devices = devices
        self._last_error = error
        self._last_check = datetime.now().strftime("%H:%M:%S")


class AdapterRegistry:
    """Registro central de adaptadores activos en la estación BELAP."""

    def __init__(self):
        self._adapters: dict[str, DeviceAdapter] = {}

    def register(self, adapter: DeviceAdapter):
        self._adapters[adapter.adapter_id] = adapter

    def get(self, adapter_id: str) -> DeviceAdapter | None:
        return self._adapters.get(adapter_id)

    def discover_all(self, **kwargs) -> dict[str, Any]:
        out = {}
        for aid, ad in self._adapters.items():
            try:
                ad.discover(**kwargs)
            except Exception as exc:
                ad._mark_check("error", [], str(exc))
            out[aid] = ad.get_status()
        return out

    def status_all(self) -> list[dict[str, Any]]:
        return [ad.get_status() for ad in self._adapters.values()]

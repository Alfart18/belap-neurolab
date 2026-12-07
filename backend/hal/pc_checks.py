"""Verificaciones pre-vuelo de estabilidad del equipo Windows y asistente Bluetooth (paridad SennsLite V2.0)."""

from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
from typing import Any


class _SYSTEM_POWER_STATUS(ctypes.Structure):
    _fields_ = [
        ("ACLineStatus", ctypes.c_ubyte),
        ("BatteryFlag", ctypes.c_ubyte),
        ("BatteryLifePercent", ctypes.c_ubyte),
        ("SystemStatusFlag", ctypes.c_ubyte),
        ("BatteryLifeTime", ctypes.c_ulong),
        ("BatteryFullLifeTime", ctypes.c_ulong),
    ]


def check_pc_readiness(strict_sleep_device: bool = False) -> dict[str, Any]:
    """Evalúa condiciones de energía y suspensión de Windows antes de iniciar una grabación."""
    warnings: list[str] = []
    ac_plugged: bool | None = None
    battery_pct: int | None = None
    sleep_timeout_min: int | None = None

    if sys.platform == "win32":
        try:
            st = _SYSTEM_POWER_STATUS()
            if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
                if st.ACLineStatus in (0, 1):
                    ac_plugged = st.ACLineStatus == 1
                if st.BatteryLifePercent <= 100:
                    battery_pct = int(st.BatteryLifePercent)
        except Exception:
            pass

        if ac_plugged is False:
            warnings.append("El equipo está operando con batería. Conéctalo a corriente AC para evitar cortes de Bluetooth.")
        if battery_pct is not None and battery_pct < 25 and ac_plugged is not True:
            warnings.append(f"Nivel de batería bajo ({battery_pct}%). Riesgo de interrupción durante la adquisición.")

        try:
            proc = subprocess.run(
                ["powercfg", "/q", "SCHEME_CURRENT", "SUB_SLEEP", "STANDBYIDLE"],
                capture_output=True,
                text=True,
                encoding="latin1",
                errors="ignore",
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if proc.returncode == 0 and proc.stdout:
                key = "AC" if ac_plugged is not False else "DC"
                # Buscar índice hexadecimal de tiempo de suspensión en segundos
                matches = re.findall(r"0x([0-9a-fA-F]{8})", proc.stdout)
                if len(matches) >= 2:
                    sec = int(matches[-2 if key == "AC" else -1], 16)
                    sleep_timeout_min = 0 if sec == 0 else max(1, sec // 60)
                    if 0 < sleep_timeout_min < 120:
                        warnings.append(
                            f"La suspensión automática está en {sleep_timeout_min} min (< 2 h). "
                            "Se recomienda desactivarla en Configuración > Energía."
                        )
        except Exception:
            pass

    ok = len(warnings) == 0
    return {
        "ok": ok,
        "blocking": bool(strict_sleep_device and not ok),
        "ac_plugged": ac_plugged,
        "battery_pct": battery_pct,
        "sleep_timeout_min": sleep_timeout_min,
        "warnings": warnings,
    }


def open_windows_bluetooth_settings() -> dict[str, Any]:
    """Abre el panel nativo de emparejamiento Bluetooth de Windows para vincular equipos BT Classic."""
    if sys.platform != "win32":
        return {"ok": False, "message": "Disponible solo en Windows 10/11."}
    try:
        os.startfile("ms-settings:bluetooth")  # type: ignore[attr-defined]
        return {"ok": True, "message": "Panel Bluetooth de Windows abierto para emparejar tu dispositivo Bitbrain."}
    except Exception as exc:
        return {"ok": False, "message": f"No se pudo abrir Configuración Bluetooth: {exc}"}

"""Capa de Abstracción de Hardware (HAL) extensible para BELAP NeuroLab Desktop.

Implementa paridad con los 15 perfiles descubiertos en Bitbrain SennsLite V2.0
junto con extensiones desacopladas para Tobii Pro y streams LSL genéricos.
"""

from .catalog import (
    ANATOMIC_ORDER_10_10,
    BITBRAIN_DEVICE_CATALOG,
    EXTERNAL_PLUGIN_CATALOG,
    DeviceConfigStore,
    get_full_catalog,
    sort_channels_anatomic,
    validate_device_signals,
)
from .interfaces import ConfiguredDevice, DeviceProfile, IBiometricDevice, QualityLevel
from .pc_checks import check_pc_readiness, open_windows_bluetooth_settings
from .simulator import BitbrainSimulatorManager

__all__ = [
    "ANATOMIC_ORDER_10_10",
    "BITBRAIN_DEVICE_CATALOG",
    "EXTERNAL_PLUGIN_CATALOG",
    "BitbrainSimulatorManager",
    "ConfiguredDevice",
    "DeviceConfigStore",
    "DeviceProfile",
    "IBiometricDevice",
    "QualityLevel",
    "check_pc_readiness",
    "get_full_catalog",
    "open_windows_bluetooth_settings",
    "sort_channels_anatomic",
    "validate_device_signals",
]

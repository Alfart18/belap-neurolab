"""Capa de adaptadores independientes por dispositivo para la plataforma BELAP."""

from .base import AdapterRegistry, DeviceAdapter
from .bitbrain_lsl import BitbrainLSLAdapter
from .tobii_screen import TobiiProScreenAdapter, TobiiSparkBridgeManager, cargar_tobii_screen_tsv

__all__ = [
    "AdapterRegistry",
    "DeviceAdapter",
    "BitbrainLSLAdapter",
    "TobiiProScreenAdapter",
    "TobiiSparkBridgeManager",
    "cargar_tobii_screen_tsv",
]

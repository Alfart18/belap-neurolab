"""Enlace nativo directo a `lsl.dll` (liblsl 1.18) mediante ctypes.

No requiere `pylsl` ni compilación externa: carga `libs/lsl.dll` directamente
para descubrimiento real de streams LSL en red, captura en tiempo real con
corrección de reloj (`time_correction`) y emisión real de marcadores LSL.
"""

from __future__ import annotations

import ctypes
from ctypes import (
    POINTER,
    byref,
    c_char_p,
    c_double,
    c_float,
    c_int,
    c_int8,
    c_int16,
    c_int32,
    c_uint32,
    c_void_p,
)
from pathlib import Path
import xml.etree.ElementTree as ET

CF_FLOAT32 = 1
CF_DOUBLE64 = 2
CF_STRING = 3
CF_INT32 = 4
CF_INT16 = 5
CF_INT8 = 6
CF_INT64 = 7

FMT_ID_TO_NAME = {
    CF_FLOAT32: "float32",
    CF_DOUBLE64: "double64",
    CF_STRING: "string",
    CF_INT32: "int32",
    CF_INT16: "int16",
    CF_INT8: "int8",
    CF_INT64: "int64",
}

FMT_NAME_TO_ID = {v: k for k, v in FMT_ID_TO_NAME.items()}


class NativeLSL:
    """Wrapper limpio y seguro sobre liblsl C API (lsl.dll)."""

    def __init__(self, dll_path: str | Path | None = None):
        self.dll_path = self._locate_dll(dll_path)
        self.lib = None
        self.version = 0
        self.error = None
        if self.dll_path and self.dll_path.is_file():
            try:
                self.lib = ctypes.CDLL(str(self.dll_path))
                self._bind_signatures()
                self.version = int(self.lib.lsl_library_version())
            except Exception as exc:
                self.lib = None
                self.error = str(exc)
        else:
            self.error = "No se encontró libs/lsl.dll"

    @staticmethod
    def _locate_dll(explicit: str | Path | None) -> Path | None:
        if explicit:
            p = Path(explicit)
            if p.is_file():
                return p
        root = Path(__file__).resolve().parent.parent
        candidates = [
            root / "libs" / "lsl.dll",
            root / "lsl.dll",
        ]
        for c in candidates:
            if c.is_file():
                return c
        return None

    @property
    def available(self) -> bool:
        return self.lib is not None

    def _bind_signatures(self):
        L = self.lib
        L.lsl_library_version.argtypes = []
        L.lsl_library_version.restype = c_int
        L.lsl_local_clock.argtypes = []
        L.lsl_local_clock.restype = c_double
        L.lsl_destroy_string.argtypes = [c_void_p]
        L.lsl_destroy_string.restype = None

        L.lsl_resolve_all.argtypes = [POINTER(c_void_p), c_uint32, c_double]
        L.lsl_resolve_all.restype = c_int32

        L.lsl_create_streaminfo.argtypes = [c_char_p, c_char_p, c_int32, c_double, c_int32, c_char_p]
        L.lsl_create_streaminfo.restype = c_void_p
        L.lsl_destroy_streaminfo.argtypes = [c_void_p]
        L.lsl_destroy_streaminfo.restype = None

        for fn in ("lsl_get_name", "lsl_get_type", "lsl_get_source_id", "lsl_get_uid", "lsl_get_hostname"):
            f = getattr(L, fn)
            f.argtypes = [c_void_p]
            f.restype = c_char_p

        L.lsl_get_channel_count.argtypes = [c_void_p]
        L.lsl_get_channel_count.restype = c_int32
        L.lsl_get_nominal_srate.argtypes = [c_void_p]
        L.lsl_get_nominal_srate.restype = c_double
        L.lsl_get_channel_format.argtypes = [c_void_p]
        L.lsl_get_channel_format.restype = c_int32
        L.lsl_get_xml.argtypes = [c_void_p]
        L.lsl_get_xml.restype = c_void_p

        L.lsl_create_inlet.argtypes = [c_void_p, c_int32, c_int32, c_int32]
        L.lsl_create_inlet.restype = c_void_p
        L.lsl_destroy_inlet.argtypes = [c_void_p]
        L.lsl_destroy_inlet.restype = None
        L.lsl_get_fullinfo.argtypes = [c_void_p, c_double, POINTER(c_int32)]
        L.lsl_get_fullinfo.restype = c_void_p
        L.lsl_time_correction.argtypes = [c_void_p, c_double, POINTER(c_int32)]
        L.lsl_time_correction.restype = c_double

        L.lsl_pull_sample_f.argtypes = [c_void_p, POINTER(c_float), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_f.restype = c_double
        L.lsl_pull_sample_d.argtypes = [c_void_p, POINTER(c_double), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_d.restype = c_double
        L.lsl_pull_sample_i.argtypes = [c_void_p, POINTER(c_int32), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_i.restype = c_double
        L.lsl_pull_sample_s.argtypes = [c_void_p, POINTER(c_int16), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_s.restype = c_double
        L.lsl_pull_sample_c.argtypes = [c_void_p, POINTER(c_int8), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_c.restype = c_double
        L.lsl_pull_sample_str.argtypes = [c_void_p, POINTER(c_void_p), c_int32, c_double, POINTER(c_int32)]
        L.lsl_pull_sample_str.restype = c_double

        L.lsl_create_outlet.argtypes = [c_void_p, c_int32, c_int32]
        L.lsl_create_outlet.restype = c_void_p
        L.lsl_destroy_outlet.argtypes = [c_void_p]
        L.lsl_destroy_outlet.restype = None
        L.lsl_push_sample_str.argtypes = [c_void_p, POINTER(c_char_p)]
        L.lsl_push_sample_str.restype = c_int32
        L.lsl_push_sample_f.argtypes = [c_void_p, POINTER(c_float)]
        L.lsl_push_sample_f.restype = c_int32

    def local_clock(self) -> float:
        return float(self.lib.lsl_local_clock()) if self.lib else 0.0

    def _info_to_dict(self, info_ptr: c_void_p) -> dict:
        L = self.lib
        name = (L.lsl_get_name(info_ptr) or b"").decode("utf-8", errors="replace")
        stype = (L.lsl_get_type(info_ptr) or b"").decode("utf-8", errors="replace")
        source_id = (L.lsl_get_source_id(info_ptr) or b"").decode("utf-8", errors="replace")
        uid = (L.lsl_get_uid(info_ptr) or b"").decode("utf-8", errors="replace")
        hostname = (L.lsl_get_hostname(info_ptr) or b"").decode("utf-8", errors="replace")
        ch_count = int(L.lsl_get_channel_count(info_ptr))
        srate = float(L.lsl_get_nominal_srate(info_ptr))
        fmt_id = int(L.lsl_get_channel_format(info_ptr))
        cformat = FMT_ID_TO_NAME.get(fmt_id, "float32")
        return {
            "uid": uid,
            "name": name,
            "type": stype or "Generic",
            "channel_count": ch_count,
            "nominal_srate": srate,
            "channel_format": cformat,
            "format_id": fmt_id,
            "source_id": source_id,
            "hostname": hostname,
            "channel_labels": [],
            "channel_units": [],
        }

    def get_xml(self, info_ptr: c_void_p) -> str:
        ptr = self.lib.lsl_get_xml(info_ptr)
        if not ptr:
            return ""
        try:
            raw = ctypes.cast(ptr, c_char_p).value or b""
            return raw.decode("utf-8", errors="replace")
        finally:
            self.lib.lsl_destroy_string(ptr)

    def resolve_streams(self, wait_time: float = 0.8, max_streams: int = 64) -> list[tuple[dict, c_void_p]]:
        """Devuelve pares (meta_dict, streaminfo_ptr). El llamador debe liberar los punteros con destroy_streaminfo."""
        if not self.lib:
            return []
        buf = (c_void_p * max_streams)()
        found = int(self.lib.lsl_resolve_all(buf, max_streams, float(wait_time)))
        out = []
        for i in range(max(0, min(found, max_streams))):
            ptr = buf[i]
            if ptr:
                out.append((self._info_to_dict(ptr), ptr))
        return out

    def destroy_streaminfo(self, ptr: c_void_p):
        if self.lib and ptr:
            self.lib.lsl_destroy_streaminfo(ptr)

    def create_inlet(self, info_ptr: c_void_p, max_buflen: int = 60, max_chunklen: int = 0, recover: int = 1):
        return NativeInlet(self, info_ptr, max_buflen=max_buflen, max_chunklen=max_chunklen, recover=recover)

    def create_outlet(
        self,
        name: str,
        stype: str,
        channel_count: int = 1,
        nominal_srate: float = 0.0,
        channel_format: str = "string",
        source_id: str = "neurolab_outlet",
    ):
        return NativeOutlet(self, name, stype, channel_count, nominal_srate, channel_format, source_id)


def parse_channels_from_xml(xml_str: str, ch_count: int) -> tuple[list[str], list[str]]:
    labels, units = [], []
    try:
        root = ET.fromstring(xml_str)
        for ch in root.findall(".//desc/channels/channel"):
            lbl = ch.find("label")
            un = ch.find("unit")
            labels.append(lbl.text.strip() if (lbl is not None and lbl.text) else f"Ch{len(labels) + 1}")
            units.append(un.text.strip() if (un is not None and un.text) else "")
    except Exception:
        pass
    while len(labels) < ch_count:
        labels.append(f"Ch{len(labels) + 1}")
        units.append("")
    return labels[:ch_count], units[:ch_count]


class NativeInlet:
    def __init__(self, lsl: NativeLSL, info_ptr: c_void_p, max_buflen: int = 60, max_chunklen: int = 0, recover: int = 1):
        self.lsl = lsl
        self.lib = lsl.lib
        self._inlet = self.lib.lsl_create_inlet(info_ptr, max_buflen, max_chunklen, recover)
        self._closed = False
        self.meta = lsl._info_to_dict(info_ptr)
        self.ch_count = max(1, self.meta["channel_count"])
        self.fmt_id = self.meta["format_id"]

    def get_full_xml(self, timeout: float = 2.0) -> tuple[str, list[str], list[str]]:
        ec = c_int32(0)
        full_ptr = self.lib.lsl_get_fullinfo(self._inlet, float(timeout), byref(ec))
        if not full_ptr:
            return "", [f"Ch{i+1}" for i in range(self.ch_count)], [""] * self.ch_count
        try:
            xml = self.lsl.get_xml(full_ptr)
            labels, units = parse_channels_from_xml(xml, self.ch_count)
            return xml, labels, units
        finally:
            self.lib.lsl_destroy_streaminfo(full_ptr)

    def time_correction(self, timeout: float = 0.25) -> float | None:
        ec = c_int32(0)
        val = float(self.lib.lsl_time_correction(self._inlet, float(timeout), byref(ec)))
        return val if ec.value == 0 else None

    def pull_chunk(self, timeout: float = 0.05, max_samples: int = 256) -> tuple[list, list[float]]:
        samples, timestamps = [], []
        if self._closed or not self._inlet:
            return samples, timestamps

        ec = c_int32(0)
        nch = self.ch_count
        fid = self.fmt_id

        if fid == CF_STRING:
            buf = (c_void_p * nch)()
            cur_to = float(timeout)
            for _ in range(max_samples):
                ts = float(self.lib.lsl_pull_sample_str(self._inlet, buf, nch, cur_to, byref(ec)))
                if ts == 0.0 or ec.value != 0:
                    break
                row = []
                for c in range(nch):
                    ptr = buf[c]
                    if ptr:
                        raw = ctypes.cast(ptr, c_char_p).value or b""
                        row.append(raw.decode("utf-8", errors="replace"))
                        self.lib.lsl_destroy_string(ptr)
                    else:
                        row.append("")
                samples.append(row)
                timestamps.append(ts)
                cur_to = 0.0
            return samples, timestamps

        ctype_map = {
            CF_FLOAT32: (c_float, self.lib.lsl_pull_sample_f),
            CF_DOUBLE64: (c_double, self.lib.lsl_pull_sample_d),
            CF_INT32: (c_int32, self.lib.lsl_pull_sample_i),
            CF_INT16: (c_int16, self.lib.lsl_pull_sample_s),
            CF_INT8: (c_int8, self.lib.lsl_pull_sample_c),
        }
        ctype, pull_fn = ctype_map.get(fid, (c_float, self.lib.lsl_pull_sample_f))
        buf = (ctype * nch)()
        cur_to = float(timeout)
        for _ in range(max_samples):
            ts = float(pull_fn(self._inlet, buf, nch, cur_to, byref(ec)))
            if ts == 0.0 or ec.value != 0:
                break
            samples.append([buf[c] for c in range(nch)])
            timestamps.append(ts)
            cur_to = 0.0
        return samples, timestamps

    def close(self):
        if not self._closed and self._inlet:
            self.lib.lsl_destroy_inlet(self._inlet)
            self._inlet = None
            self._closed = True


class NativeOutlet:
    def __init__(
        self,
        lsl: NativeLSL,
        name: str,
        stype: str,
        channel_count: int = 1,
        nominal_srate: float = 0.0,
        channel_format: str = "string",
        source_id: str = "neurolab_outlet",
    ):
        self.lib = lsl.lib
        self.ch_count = max(1, int(channel_count))
        self.fmt_id = FMT_NAME_TO_ID.get(channel_format, CF_STRING)
        info = self.lib.lsl_create_streaminfo(
            name.encode("utf-8"),
            stype.encode("utf-8"),
            self.ch_count,
            float(nominal_srate),
            self.fmt_id,
            source_id.encode("utf-8"),
        )
        self._outlet = self.lib.lsl_create_outlet(info, 0, 360)
        self.lib.lsl_destroy_streaminfo(info)
        self._closed = False

    def push_string(self, text: str):
        if self._closed or not self._outlet:
            return
        arr = (c_char_p * 1)(text.encode("utf-8"))
        self.lib.lsl_push_sample_str(self._outlet, arr)

    def push_floats(self, values: list[float]):
        if self._closed or not self._outlet:
            return
        arr = (c_float * len(values))(*[float(v) for v in values])
        self.lib.lsl_push_sample_f(self._outlet, arr)

    def close(self):
        if not self._closed and self._outlet:
            self.lib.lsl_destroy_outlet(self._outlet)
            self._outlet = None
            self._closed = True

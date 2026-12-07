"""Lectura y escritura estándar XDF 1.0 (Extensible Data Format) en Python puro.

Totalmente compatible con archivos `.xdf` y `.xdfz` de LabRecorder / pyxdf / EEGLAB.
Si `pyxdf` está instalado en el entorno, puede usarse opcionalmente; por defecto
este módulo garantiza lectura/escritura sin dependencias C++ adicionales.
"""

from __future__ import annotations

from datetime import datetime, timezone
import gzip
from io import BytesIO
from pathlib import Path
import struct
import xml.etree.ElementTree as ET
import numpy as np

XDF_MAGIC = b"XDF:"

TAG_FILE_HEADER = 1
TAG_STREAM_HEADER = 2
TAG_SAMPLES = 3
TAG_CLOCK_OFFSET = 4
TAG_BOUNDARY = 5
TAG_STREAM_FOOTER = 6

BOUNDARY_UUID = bytes([
    0x43, 0xA5, 0x46, 0xDC, 0xCB, 0xF5, 0x41, 0x0F,
    0xB3, 0x0E, 0xD5, 0x46, 0x73, 0x83, 0xCB, 0xE4,
])

FMT_STRUCT = {
    "float32": ("<f", 4),
    "double64": ("<d", 8),
    "int8": ("<b", 1),
    "int16": ("<h", 2),
    "int32": ("<i", 4),
    "int64": ("<q", 8),
}


def _pack_varlen_int(val: int) -> bytes:
    if val < 0:
        raise ValueError("VarlenInt no admite valores negativos.")
    if val <= 0xFF:
        return struct.pack("<BB", 1, val)
    if val <= 0xFFFFFFFF:
        return struct.pack("<BI", 4, val)
    return struct.pack("<BQ", 8, val)


def _read_varlen_int(f) -> int | None:
    b = f.read(1)
    if not b:
        return None
    nbytes = b[0]
    if nbytes == 1:
        raw = f.read(1)
        return struct.unpack("<B", raw)[0] if len(raw) == 1 else None
    if nbytes == 4:
        raw = f.read(4)
        return struct.unpack("<I", raw)[0] if len(raw) == 4 else None
    if nbytes == 8:
        raw = f.read(8)
        return struct.unpack("<Q", raw)[0] if len(raw) == 8 else None
    raise ValueError(f"NumLengthBytes XDF inválido: {nbytes}")


def build_stream_header_xml(
    name: str,
    stype: str,
    channel_count: int,
    nominal_srate: float,
    channel_format: str = "float32",
    source_id: str = "",
    hostname: str = "localhost",
    channel_labels: list[str] | None = None,
    channel_units: list[str] | None = None,
) -> str:
    """Construye el XML estándar `<info>` compatible con LSL / XDF 1.0."""
    info = ET.Element("info")
    ET.SubElement(info, "name").text = str(name)
    ET.SubElement(info, "type").text = str(stype)
    ET.SubElement(info, "channel_count").text = str(int(channel_count))
    ET.SubElement(info, "nominal_srate").text = f"{float(nominal_srate):.6f}".rstrip("0").rstrip(".") or "0"
    ET.SubElement(info, "channel_format").text = str(channel_format)
    ET.SubElement(info, "source_id").text = str(source_id or f"{name}_{stype}")
    ET.SubElement(info, "version").text = "1.100000"
    ET.SubElement(info, "hostname").text = str(hostname)

    desc = ET.SubElement(info, "desc")
    if channel_labels:
        chans = ET.SubElement(desc, "channels")
        for i, lbl in enumerate(channel_labels):
            ch = ET.SubElement(chans, "channel")
            ET.SubElement(ch, "label").text = str(lbl)
            if channel_units and i < len(channel_units) and channel_units[i]:
                ET.SubElement(ch, "unit").text = str(channel_units[i])
    return '<?xml version="1.0"?>' + ET.tostring(info, encoding="unicode")


class XDFWriter:
    """Escritor streaming de archivos XDF 1.0 (`.xdf` o `.xdfz` comprimido)."""

    def __init__(self, path: str | Path, compress: bool = False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.compress = compress or self.path.suffix.lower() == ".xdfz"
        self._fh = gzip.open(self.path, "wb") if self.compress else self.path.open("wb")
        self._fh.write(XDF_MAGIC)
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
        hdr_xml = f'<?xml version="1.0"?><info><version>1.0</version><datetime>{now_iso}</datetime></info>'
        self._write_chunk(TAG_FILE_HEADER, hdr_xml.encode("utf-8"))
        self._closed = False

    def _write_chunk(self, tag: int, payload: bytes):
        length = 2 + len(payload)
        self._fh.write(_pack_varlen_int(length))
        self._fh.write(struct.pack("<H", tag))
        self._fh.write(payload)

    def write_stream_header(self, stream_id: int, xml_str: str):
        payload = struct.pack("<I", stream_id) + xml_str.encode("utf-8")
        self._write_chunk(TAG_STREAM_HEADER, payload)

    def write_samples(
        self,
        stream_id: int,
        channel_format: str,
        samples: list,
        timestamps: list[float],
    ):
        n = len(samples)
        if n == 0:
            return
        buf = BytesIO()
        buf.write(struct.pack("<I", stream_id))
        buf.write(_pack_varlen_int(n))

        is_str = channel_format == "string"
        fmt_info = None if is_str else FMT_STRUCT.get(channel_format, ("<f", 4))

        for i in range(n):
            ts = timestamps[i] if i < len(timestamps) else None
            if ts is not None and np.isfinite(ts):
                buf.write(b"\x08")
                buf.write(struct.pack("<d", float(ts)))
            else:
                buf.write(b"\x00")
            row = samples[i]
            if not isinstance(row, (list, tuple, np.ndarray)):
                row = [row]
            if is_str:
                for val in row:
                    enc = str(val).encode("utf-8")
                    buf.write(_pack_varlen_int(len(enc)))
                    buf.write(enc)
            else:
                pack_fmt = fmt_info[0]
                for val in row:
                    try:
                        buf.write(struct.pack(pack_fmt, val))
                    except Exception:
                        buf.write(struct.pack(pack_fmt, 0))
        self._write_chunk(TAG_SAMPLES, buf.getvalue())

    def write_clock_offset(self, stream_id: int, collection_time: float, offset_value: float):
        payload = struct.pack("<Idd", stream_id, float(collection_time), float(offset_value))
        self._write_chunk(TAG_CLOCK_OFFSET, payload)

    def write_boundary(self):
        self._write_chunk(TAG_BOUNDARY, BOUNDARY_UUID)

    def write_stream_footer(
        self,
        stream_id: int,
        first_ts: float | None,
        last_ts: float | None,
        sample_count: int,
        clock_offsets: list[tuple[float, float]] | None = None,
    ):
        info = ET.Element("info")
        ET.SubElement(info, "first_timestamp").text = f"{first_ts:.6f}" if first_ts is not None else "0"
        ET.SubElement(info, "last_timestamp").text = f"{last_ts:.6f}" if last_ts is not None else "0"
        ET.SubElement(info, "sample_count").text = str(int(sample_count))
        if clock_offsets:
            co_el = ET.SubElement(info, "clock_offsets")
            for ct, ov in clock_offsets:
                o = ET.SubElement(co_el, "offset")
                ET.SubElement(o, "time").text = f"{ct:.6f}"
                ET.SubElement(o, "value").text = f"{ov:.6f}"
        xml_str = '<?xml version="1.0"?>' + ET.tostring(info, encoding="unicode")
        payload = struct.pack("<I", stream_id) + xml_str.encode("utf-8")
        self._write_chunk(TAG_STREAM_FOOTER, payload)

    def flush(self):
        if not self._closed:
            self._fh.flush()

    def close(self):
        if not self._closed:
            self._fh.flush()
            self._fh.close()
            self._closed = True


def _parse_stream_xml(xml_bytes: bytes) -> dict:
    info = {
        "name": "Stream",
        "type": "Generic",
        "channel_count": 1,
        "nominal_srate": 0.0,
        "channel_format": "float32",
        "source_id": "",
        "hostname": "",
        "channel_labels": [],
        "channel_units": [],
    }
    try:
        root = ET.fromstring(xml_bytes.decode("utf-8", errors="replace"))
        for key in ("name", "type", "channel_format", "source_id", "hostname"):
            el = root.find(key)
            if el is not None and el.text:
                info[key] = el.text.strip()
        cc = root.find("channel_count")
        if cc is not None and cc.text:
            info["channel_count"] = max(1, int(float(cc.text.strip())))
        sr = root.find("nominal_srate")
        if sr is not None and sr.text:
            info["nominal_srate"] = float(sr.text.strip())
        labels, units = [], []
        for ch in root.findall(".//desc/channels/channel"):
            lbl = ch.find("label")
            un = ch.find("unit")
            labels.append(lbl.text.strip() if (lbl is not None and lbl.text) else f"Ch{len(labels) + 1}")
            units.append(un.text.strip() if (un is not None and un.text) else "")
        if labels:
            info["channel_labels"] = labels
            info["channel_units"] = units
    except Exception:
        pass
    if len(info["channel_labels"]) < info["channel_count"]:
        base = list(info["channel_labels"])
        for i in range(len(base), info["channel_count"]):
            base.append(f"Ch{i + 1}")
        info["channel_labels"] = base
    return info


def read_xdf(path: str | Path, synchronize_clocks: bool = True) -> dict:
    """Lee un archivo `.xdf` o `.xdfz` y devuelve metadatos + streams sincronizados."""
    path = Path(path)
    with path.open("rb") as probe:
        head2 = probe.read(2)
    is_gz = head2 == b"\x1f\x8b"
    opener = gzip.open if is_gz else open

    file_header = {}
    streams: dict[int, dict] = {}

    with opener(path, "rb") as f:
        magic = f.read(4)
        if magic != XDF_MAGIC:
            raise ValueError(f"Archivo inválido: no comienza con cabecera XDF: ({path.name})")

        while True:
            length = _read_varlen_int(f)
            if length is None:
                break
            chunk = f.read(length)
            if len(chunk) < 2:
                break
            tag = struct.unpack("<H", chunk[:2])[0]
            body = chunk[2:]

            if tag == TAG_FILE_HEADER:
                try:
                    root = ET.fromstring(body.decode("utf-8", errors="replace"))
                    for child in root:
                        file_header[child.tag] = (child.text or "").strip()
                except Exception:
                    pass

            elif tag == TAG_STREAM_HEADER and len(body) >= 4:
                sid = struct.unpack("<I", body[:4])[0]
                info = _parse_stream_xml(body[4:])
                streams[sid] = {
                    "stream_id": sid,
                    "info": info,
                    "timestamps": [],
                    "samples": [],
                    "clock_times": [],
                    "clock_values": [],
                    "footer": {},
                }

            elif tag == TAG_SAMPLES and len(body) >= 5:
                sid = struct.unpack("<I", body[:4])[0]
                st = streams.get(sid)
                if st is None:
                    continue
                bio = BytesIO(body[4:])
                nsamp = _read_varlen_int(bio) or 0
                cformat = st["info"]["channel_format"]
                ch_count = st["info"]["channel_count"]
                srate = st["info"]["nominal_srate"]
                is_str = cformat == "string"
                fmt_str, elem_size = (None, 0) if is_str else FMT_STRUCT.get(cformat, ("<f", 4))
                last_ts = st["timestamps"][-1] if st["timestamps"] else 0.0

                for _ in range(nsamp):
                    tb = bio.read(1)
                    if not tb:
                        break
                    tbytes = tb[0]
                    if tbytes == 8:
                        raw_t = bio.read(8)
                        if len(raw_t) < 8:
                            break
                        ts = struct.unpack("<d", raw_t)[0]
                    else:
                        ts = (last_ts + 1.0 / srate) if srate > 0 else last_ts
                    last_ts = ts

                    if is_str:
                        row = []
                        for _c in range(ch_count):
                            slen = _read_varlen_int(bio) or 0
                            row.append(bio.read(slen).decode("utf-8", errors="replace"))
                    else:
                        need = elem_size * ch_count
                        raw_s = bio.read(need)
                        if len(raw_s) < need:
                            break
                        row = list(struct.unpack("<" + fmt_str[1] * ch_count, raw_s))
                    st["timestamps"].append(ts)
                    st["samples"].append(row)

            elif tag == TAG_CLOCK_OFFSET and len(body) >= 20:
                sid, ct, ov = struct.unpack("<Idd", body[:20])
                if sid in streams:
                    streams[sid]["clock_times"].append(ct)
                    streams[sid]["clock_values"].append(ov)

            elif tag == TAG_STREAM_FOOTER and len(body) >= 4:
                sid = struct.unpack("<I", body[:4])[0]
                if sid in streams:
                    try:
                        root = ET.fromstring(body[4:].decode("utf-8", errors="replace"))
                        for child in root:
                            if child.tag != "clock_offsets" and child.text:
                                streams[sid]["footer"][child.tag] = child.text.strip()
                    except Exception:
                        pass

    # Aplicar sincronización de relojes (regresión lineal de ClockOffset por stream)
    out_streams = []
    t_global_min = None
    t_global_max = None

    for sid, st in streams.items():
        ts_arr = np.asarray(st["timestamps"], dtype=np.float64)
        if synchronize_clocks and len(ts_arr) > 0 and len(st["clock_times"]) > 0:
            ct = np.asarray(st["clock_times"], dtype=np.float64)
            ov = np.asarray(st["clock_values"], dtype=np.float64)
            if len(ct) >= 2 and (ct.max() - ct.min()) > 1e-6:
                slope, intercept = np.polyfit(ct, ov, 1)
                ts_arr = ts_arr + (intercept + slope * ts_arr)
            else:
                ts_arr = ts_arr + float(np.median(ov))

        if len(ts_arr) > 0:
            tmin, tmax = float(ts_arr.min()), float(ts_arr.max())
            t_global_min = tmin if t_global_min is None else min(t_global_min, tmin)
            t_global_max = tmax if t_global_max is None else max(t_global_max, tmax)

        cformat = st["info"]["channel_format"]
        if cformat == "string":
            series = st["samples"]
        else:
            series = (
                np.asarray(st["samples"], dtype=np.float64)
                if st["samples"]
                else np.empty((0, st["info"]["channel_count"]), dtype=np.float64)
            )

        out_streams.append({
            "stream_id": sid,
            "info": st["info"],
            "time_stamps": ts_arr,
            "time_series": series,
            "sample_count": int(len(ts_arr)),
            "clock_offset_count": len(st["clock_times"]),
        })

    return {
        "file_name": path.name,
        "file_header": file_header,
        "t_min": t_global_min if t_global_min is not None else 0.0,
        "t_max": t_global_max if t_global_max is not None else 0.0,
        "duration_s": round(max(0.0, (t_global_max - t_global_min)), 3) if (t_global_min is not None and t_global_max is not None) else 0.0,
        "streams": out_streams,
    }


def summarize_xdf(xdf_data: dict, max_preview_pts: int = 1200) -> dict:
    """Resumen ligero JSON-serializable de un archivo XDF para la interfaz del Studio."""
    t0 = float(xdf_data.get("t_min") or 0.0)
    streams_meta = []
    markers = []

    for st in xdf_data.get("streams", []):
        info = st["info"]
        ts = st["time_stamps"]
        ts_rel = ts - t0 if len(ts) else np.array([], dtype=np.float64)
        dur = float(ts_rel[-1] - ts_rel[0]) if len(ts_rel) >= 2 else 0.0
        eff_hz = round(float(len(ts_rel) / dur), 1) if dur > 0.1 else float(info["nominal_srate"])
        is_str = info["channel_format"] == "string"

        ch_stats = []
        preview = None
        if is_str:
            for t_val, row in zip(ts_rel, st["time_series"]):
                lbl = " | ".join(str(x) for x in row) if isinstance(row, list) else str(row)
                markers.append({
                    "t_rel": round(float(t_val), 3),
                    "t_abs": round(float(t_val + t0), 3),
                    "stream": info["name"],
                    "label": lbl[:100],
                })
        else:
            arr = st["time_series"]
            if arr.ndim == 2 and len(arr) > 0:
                for ci in range(arr.shape[1]):
                    col = arr[:, ci]
                    valid = col[np.isfinite(col)]
                    lbl = info["channel_labels"][ci] if ci < len(info["channel_labels"]) else f"Ch{ci + 1}"
                    unit = info["channel_units"][ci] if ci < len(info["channel_units"]) else ""
                    ch_stats.append({
                        "index": ci,
                        "label": lbl,
                        "unit": unit,
                        "mean": round(float(np.mean(valid)), 3) if len(valid) else None,
                        "std": round(float(np.std(valid)), 3) if len(valid) else None,
                        "min": round(float(np.min(valid)), 3) if len(valid) else None,
                        "max": round(float(np.max(valid)), 3) if len(valid) else None,
                    })
                if len(ts_rel) > max_preview_pts:
                    idx = np.linspace(0, len(ts_rel) - 1, max_preview_pts, dtype=int)
                    ts_p, arr_p = ts_rel[idx], arr[idx]
                else:
                    ts_p, arr_p = ts_rel, arr
                # Enviar hasta 8 canales para vista previa rápida
                n_show = min(arr_p.shape[1], 8)
                preview = {
                    "t": [round(float(v), 3) for v in ts_p],
                    "channels": [
                        {
                            "label": ch_stats[ci]["label"],
                            "unit": ch_stats[ci]["unit"],
                            "y": [round(float(v), 4) if np.isfinite(v) else None for v in arr_p[:, ci]],
                        }
                        for ci in range(n_show)
                    ],
                }

        streams_meta.append({
            "stream_id": st["stream_id"],
            "name": info["name"],
            "type": info["type"],
            "channel_count": info["channel_count"],
            "nominal_srate": info["nominal_srate"],
            "effective_srate": eff_hz,
            "channel_format": info["channel_format"],
            "hostname": info["hostname"],
            "sample_count": st["sample_count"],
            "clock_offsets": st["clock_offset_count"],
            "duration_s": round(dur, 2),
            "channel_labels": info["channel_labels"],
            "channel_stats": ch_stats,
            "preview": preview,
        })

    markers.sort(key=lambda m: m["t_rel"])
    return {
        "file_name": xdf_data.get("file_name", ""),
        "file_header": xdf_data.get("file_header", {}),
        "t_min": round(t0, 4),
        "duration_s": xdf_data.get("duration_s", 0.0),
        "streams": streams_meta,
        "markers": markers,
    }

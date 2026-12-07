"""Lector nativo EDF / EDF+ en Python puro + NumPy (cero dependencias externas).

Convierte archivos estándar European Data Format (.edf) a la estructura
interna compatible con read_xdf() para alimentar directamente el pipeline
científico EEG (Preprocesamiento, CAR, PSD, FAA y ERP N200/P300).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
import re
import numpy as np


def _clean_edf_label(lbl: str) -> str:
    txt = lbl.strip()
    txt = re.sub(r"^(?:EEG|EOG|EMG|ECG)\s*[-_:]?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*[-_](?:REF|LE|AR|AVG|A1|A2|M1|M2)$", "", txt, flags=re.IGNORECASE)
    return txt.strip() or lbl.strip()


def _parse_tal_record(raw_bytes: bytes) -> list[tuple[float, str]]:
    """Extrae anotaciones TAL (Time-stamped Annotations Lists) de EDF+."""
    events: list[tuple[float, str]] = []
    # Cada paquete TAL termina en \x00 (o múltiples \x00 de relleno)
    for chunk in raw_bytes.split(b"\x00"):
        if not chunk:
            continue
        parts = chunk.split(b"\x14")
        if len(parts) < 2:
            continue
        onset_raw = parts[0].split(b"\x15")[0].decode("latin1", errors="ignore").strip()
        try:
            onset = float(onset_raw)
        except ValueError:
            continue
        for lbl_b in parts[1:]:
            lbl = lbl_b.decode("utf-8", errors="replace").strip()
            if lbl:
                events.append((onset, lbl))
    return events


def read_edf_as_xdf(edf_path: str | Path) -> dict:
    """Lee un archivo .edf/.edf+ y retorna un diccionario equivalente a read_xdf()."""
    p = Path(edf_path)
    raw = p.read_bytes()
    if len(raw) < 256:
        raise ValueError(f"Archivo EDF inválido o truncado (< 256 bytes): {p.name}")

    header_bytes = int(raw[184:192].decode("latin1").strip())
    num_records = int(raw[236:244].decode("latin1").strip())
    record_dur = float(raw[244:252].decode("latin1").strip() or "1.0")
    if record_dur <= 0:
        record_dur = 1.0
    ns = int(raw[252:256].decode("latin1").strip())

    if ns <= 0 or len(raw) < header_bytes or header_bytes < 256 + ns * 256:
        raise ValueError(f"Cabecera EDF corrupta en {p.name}")

    pos = 256

    def _read_fields(width: int) -> list[str]:
        nonlocal pos
        vals = [
            raw[pos + i * width : pos + (i + 1) * width].decode("latin1", errors="ignore").strip()
            for i in range(ns)
        ]
        pos += ns * width
        return vals

    labels = _read_fields(16)
    _transducers = _read_fields(80)
    phys_dims = _read_fields(8)
    phys_mins = [float(v or "0") for v in _read_fields(8)]
    phys_maxs = [float(v or "1") for v in _read_fields(8)]
    dig_mins = [int(float(v or "-32768")) for v in _read_fields(8)]
    dig_maxs = [int(float(v or "32767")) for v in _read_fields(8)]
    _prefilters = _read_fields(80)
    n_samps = [int(v or "0") for v in _read_fields(8)]

    rec_samples = sum(n_samps)
    if rec_samples <= 0:
        raise ValueError(f"El archivo EDF {p.name} no contiene muestras por registro.")

    payload = raw[header_bytes:]
    rec_bytes = rec_samples * 2
    max_possible = len(payload) // rec_bytes
    if num_records < 0 or num_records > max_possible:
        num_records = max_possible
    if num_records <= 0:
        raise ValueError(f"El archivo EDF {p.name} no tiene registros de datos completos.")

    mat = np.frombuffer(payload[: num_records * rec_bytes], dtype="<i2").reshape(num_records, rec_samples)

    # Identificar señal de anotaciones EDF+ vs señales fisiológicas
    annot_indices = [i for i, l in enumerate(labels) if "edf annotations" in l.lower()]
    sig_indices = [i for i in range(ns) if i not in annot_indices and n_samps[i] > 0]
    if not sig_indices:
        raise ValueError(f"No se encontraron canales fisiológicos en {p.name}.")

    # Seleccionar la frecuencia dominante de las señales (típico EEG uniforme)
    dom_n_samp = Counter(n_samps[i] for i in sig_indices).most_common(1)[0][0]
    eeg_indices = [i for i in sig_indices if n_samps[i] == dom_n_samp]
    sfreq = float(dom_n_samp) / float(record_dur)

    offsets = []
    cur = 0
    for cnt in n_samps:
        offsets.append((cur, cur + cnt))
        cur += cnt

    total_samples = num_records * dom_n_samp
    eeg_mat = np.empty((total_samples, len(eeg_indices)), dtype=np.float64)
    eeg_labels: list[str] = []

    for col_i, sig_i in enumerate(eeg_indices):
        a, b = offsets[sig_i]
        dig = mat[:, a:b].reshape(-1).astype(np.float64)
        d_span = float(dig_maxs[sig_i] - dig_mins[sig_i])
        scale = (phys_maxs[sig_i] - phys_mins[sig_i]) / d_span if abs(d_span) > 1e-12 else 1.0
        phys = phys_mins[sig_i] + (dig - dig_mins[sig_i]) * scale
        dim = phys_dims[sig_i].lower().replace("µ", "u")
        if dim == "mv":
            phys *= 1000.0
        elif dim == "v":
            phys *= 1e6
        eeg_mat[:, col_i] = phys
        eeg_labels.append(_clean_edf_label(labels[sig_i]))

    ts = np.arange(total_samples, dtype=np.float64) / sfreq
    dur_s = float(ts[-1]) if total_samples > 1 else 0.0

    streams = [
        {
            "info": {
                "stream_id": 1,
                "name": f"EDF_{p.stem}",
                "type": "EEG",
                "channel_count": len(eeg_labels),
                "nominal_srate": round(sfreq, 4),
                "channel_format": "float32",
                "channel_labels": eeg_labels,
            },
            "time_series": eeg_mat,
            "time_stamps": ts,
            "sample_count": total_samples,
        }
    ]

    # Extraer anotaciones TAL si el archivo es EDF+
    ev_ts: list[float] = []
    ev_labels: list[str] = []
    for ai in annot_indices:
        a, b = offsets[ai]
        for r in range(num_records):
            rec_b = mat[r, a:b].tobytes()
            for onset, lbl in _parse_tal_record(rec_b):
                ev_ts.append(onset)
                ev_labels.append(lbl)

    if ev_labels:
        streams.append(
            {
                "info": {
                    "stream_id": 2,
                    "name": "EDF_Annotations",
                    "type": "Markers",
                    "channel_count": 1,
                    "nominal_srate": 0.0,
                    "channel_format": "string",
                    "channel_labels": ["Marker"],
                },
                "time_series": [[lbl] for lbl in ev_labels],
                "time_stamps": np.asarray(ev_ts, dtype=np.float64),
                "sample_count": len(ev_labels),
            }
        )

    return {
        "file_name": p.name,
        "duration_s": round(dur_s, 3),
        "streams": streams,
    }

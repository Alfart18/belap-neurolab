"""Exportadores compatibles con Bitbrain SennsLite V2.0: EDF+, CSV-Full, CSV-Lite e info.json.

Implementado en Python puro + NumPy (cero dependencias externas adicionales):
- EDF+ (`_EDF`): pasa-altos 0.1 Hz + recorte [-3000, 3000] uV, canal booleano `mask_eeg`
  para muestras perdidas y anotaciones TAL (`EDF Annotations`) para marcadores.
- CSV-Full (`_CSV_full`): alineación a `t0` común entre streams y expansión con `NaN`
  en huecos de paquetes perdidos + CSV de eventos + `info.json`.
- CSV-Lite (`_CSV_lite`): `t0` individual por stream, columnas `sequenceNumber`,
  `timestampReception` y `timestamp` en microsegundos + `info.json`.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import zipfile
from typing import Any

import numpy as np
import pandas as pd

from .eeg_analysis import _zero_phase_bandpass_notch
from .hardware import BITBRAIN_12_CH, BITBRAIN_32_CH, BITBRAIN_RING_CH
from .xdf_io import read_xdf


def _safe_name(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(s or "stream")).strip("_") or "stream"


def _infer_labels(st: dict) -> list[str]:
    n_ch = int(st["time_series"].shape[1]) if st["time_series"].ndim == 2 else 1
    raw = list(st["info"].get("channel_labels") or [])
    name_low = (st["info"].get("name") or "").lower()
    type_low = (st["info"].get("type") or "").lower()

    if raw and not all(str(l).startswith("Ch") for l in raw):
        return [str(l).strip() for l in raw[:n_ch]]

    if "ring" in name_low or "_signal" in name_low:
        base = list(BITBRAIN_RING_CH)
        if n_ch == 6:
            return base + ["sequenceNumber"]
        return base[:n_ch] + [f"Ch{i + 1}" for i in range(len(base), n_ch)]
    if "eeg" in name_low or "eeg" in type_low:
        if n_ch in (12, 13):
            base = list(BITBRAIN_12_CH)
            return base + (["sequenceNumber"] if n_ch == 13 else [])
        if n_ch in (32, 33):
            base = list(BITBRAIN_32_CH)
            return base + (["sequenceNumber"] if n_ch == 33 else [])
    return [f"Ch{i + 1}" for i in range(n_ch)]


def _expand_stream_with_gaps(
    ts: np.ndarray, mat: np.ndarray, sfreq: float, t0_ref: float
) -> tuple[np.ndarray, np.ndarray, int]:
    """Expande un stream en grilla uniforme desde t0_ref marcando huecos con NaN y máscara booleana."""
    if len(ts) == 0 or sfreq <= 0:
        return mat.copy(), np.zeros((len(ts),), dtype=np.int16), 0
    dt = 1.0 / float(sfreq)
    pad_ini = max(0, int(round((float(ts[0]) - float(t0_ref)) * sfreq)))
    total_dur = max(0.0, float(ts[-1] - t0_ref))
    n_grid = max(len(ts) + pad_ini, int(round(total_dur * sfreq)) + 1)
    # Limitar expansión extrema ante saltos corruptos (> 200k muestras extra)
    if n_grid > len(ts) + 200_000:
        n_grid = len(ts)
        pad_ini = 0
        out = mat.astype(np.float64, copy=True)
        mask = np.zeros((len(ts),), dtype=np.int16)
        return out, mask, 0

    out = np.full((n_grid, mat.shape[1]), np.nan, dtype=np.float64)
    mask = np.ones((n_grid,), dtype=np.int16)
    idx = np.clip(np.round((ts - t0_ref) * sfreq).astype(np.int64), 0, n_grid - 1)
    out[idx, :] = mat.astype(np.float64)
    mask[idx] = 0
    return out, mask, pad_ini


def _write_edf_plus_file(
    path: Path,
    eeg_mat_uv: np.ndarray,
    ch_names: list[str],
    mask_lost: np.ndarray,
    sfreq: float,
    events: list[tuple[float, str]],
    patient_id: str = "P000",
    equipment: str = "BELAP_NeuroLab",
) -> Path:
    """Escribe un archivo binario EDF+ válido (16-bit little-endian + canal mask_eeg + TAL annotations)."""
    fs = max(1, int(round(sfreq)))
    n_samp, n_eeg = eeg_mat_uv.shape
    n_recs = max(1, int(np.ceil(n_samp / float(fs))))
    target_n = n_recs * fs

    # Rellenar último registro si hace falta y aplicar filtro pasa-altos 0.1 Hz + clip [-3000, 3000] uV
    filled = np.zeros((target_n, n_eeg), dtype=np.float64)
    clean_in = np.nan_to_num(eeg_mat_uv, nan=0.0)
    filled[:n_samp, :] = clean_in
    hp = _zero_phase_bandpass_notch(filled.T, float(fs), l_freq=0.1, h_freq=0.0, notch_hz=0.0).T
    hp = np.clip(hp, -3000.0, 3000.0)

    mask_full = np.ones((target_n,), dtype=np.int16)
    mask_full[: len(mask_lost)] = mask_lost[:target_n]

    ann_samps = 48  # 96 bytes por registro de 1 s para anotaciones TAL
    sig_labels = [f"eeg_{c}" for c in ch_names] + ["mask_eeg", "EDF Annotations"]
    ns = len(sig_labels)
    hdr_bytes = 256 + ns * 256

    now_utc = datetime.now(timezone.utc)
    start_date = now_utc.strftime("%d.%m.%y")
    start_time = now_utc.strftime("%H.%M.%S")

    def pad(s: str, n: int) -> bytes:
        return str(s).encode("latin1", errors="ignore")[:n].ljust(n, b" ")

    main_hdr = (
        pad("0", 8)
        + pad(patient_id, 80)
        + pad(f"Startdate {now_utc.strftime('%d-%b-%Y').upper()} {equipment}", 80)
        + pad(start_date, 8)
        + pad(start_time, 8)
        + pad(str(hdr_bytes), 8)
        + pad("EDF+C", 44)
        + pad(str(n_recs), 8)
        + pad("1", 8)
        + pad(str(ns), 4)
    )

    dims = ["uV"] * n_eeg + ["bool", ""]
    pmins = ["-3000"] * n_eeg + ["0", "-1"]
    pmaxs = ["3000"] * n_eeg + ["1", "1"]
    dmins = ["-32768"] * n_eeg + ["0", "-32768"]
    dmaxs = ["32767"] * n_eeg + ["1", "32767"]
    nsamps = [str(fs)] * (n_eeg + 1) + [str(ann_samps)]
    prefs = ["HP:0.1Hz"] * n_eeg + ["", ""]

    chunks = [
        main_hdr,
        b"".join(pad(s, 16) for s in sig_labels),
        b"".join(pad("Bitbrain/BELAP", 80) for _ in range(ns)),
        b"".join(pad(s, 8) for s in dims),
        b"".join(pad(s, 8) for s in pmins),
        b"".join(pad(s, 8) for s in pmaxs),
        b"".join(pad(s, 8) for s in dmins),
        b"".join(pad(s, 8) for s in dmaxs),
        b"".join(pad(s, 80) for s in prefs),
        b"".join(pad(s, 8) for s in nsamps),
        b"".join(pad("", 32) for _ in range(ns)),
    ]

    # Agrupar eventos por segundo de registro
    ev_by_rec: dict[int, list[tuple[float, str]]] = {}
    for onset, lbl in events:
        if onset >= 0:
            ri = min(n_recs - 1, int(onset))
            ev_by_rec.setdefault(ri, []).append((onset, lbl))

    for r in range(n_recs):
        a, b = r * fs, (r + 1) * fs
        for ch in range(n_eeg):
            dig = np.clip(np.round((hp[a:b, ch] + 3000.0) / 6000.0 * 65535.0 - 32768.0), -32768, 32767).astype("<i2")
            chunks.append(dig.tobytes())
        chunks.append(mask_full[a:b].astype("<i2").tobytes())

        tal = f"+{r}\x14\x14\x00".encode("utf-8")
        for onset, lbl in ev_by_rec.get(r, []):
            tal += f"+{onset:.4f}\x14{lbl}\x14\x00".encode("utf-8", errors="ignore")
        tal_bytes = ann_samps * 2
        chunks.append(tal.ljust(tal_bytes, b"\x00")[:tal_bytes])

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"".join(chunks))
    return path


def export_senns_format(
    xdf_path: str | Path,
    out_root: str | Path,
    fmt: str = "csv_full",
) -> dict[str, Any]:
    """Exporta una grabación XDF a formato SennsLite V2.0 (`edf`, `csv_full` o `csv_lite`) + `info.json` + `.zip`."""
    fmt = str(fmt or "csv_full").lower().strip()
    if fmt not in ("edf", "csv_full", "csv_lite"):
        raise ValueError(f"Formato de exportación no soportado: {fmt}")

    src = Path(xdf_path).resolve()
    xdf = read_xdf(src, synchronize_clocks=True)
    streams = xdf.get("streams") or []
    if not streams:
        raise ValueError("El archivo XDF no contiene streams exportables.")

    num_streams = [
        st for st in streams
        if st["info"]["channel_format"] != "string" and st["sample_count"] > 0
    ]
    marker_streams = [
        st for st in streams
        if st["info"]["channel_format"] == "string" or (st["info"].get("type") or "").lower() == "markers"
    ]

    suffix_map = {"edf": "_EDF", "csv_full": "_CSV_full", "csv_lite": "_CSV_lite"}
    folder_name = f"{src.stem}{suffix_map[fmt]}"
    out_dir = Path(out_root).resolve() / folder_name
    out_dir.mkdir(parents=True, exist_ok=True)

    t0_common = min((float(st["time_stamps"][0]) for st in num_streams if len(st["time_stamps"])), default=0.0)
    tn_common = max((float(st["time_stamps"][-1]) for st in num_streams if len(st["time_stamps"])), default=0.0)
    utc_now_us = datetime.now(timezone.utc).timestamp() * 1e6

    # Recopilar eventos globales
    events_abs: list[tuple[float, str]] = []
    for ms in marker_streams:
        for tv, row in zip(ms["time_stamps"], ms["time_series"]):
            lbl = str(row[0] if isinstance(row, list) and row else row).strip()
            if lbl:
                events_abs.append((float(tv), lbl))
    events_abs.sort(key=lambda e: e[0])

    generated_files: list[str] = []
    meta_signals: list[dict[str, Any]] = []

    if fmt == "edf":
        eeg_exported = 0
        for st in num_streams:
            n_low = (st["info"].get("name") or "").lower()
            t_low = (st["info"].get("type") or "").lower()
            if "eeg" not in n_low and "eeg" not in t_low:
                continue
            ts = st["time_stamps"]
            mat = st["time_series"].astype(np.float64)
            labels = _infer_labels(st)
            # Excluir canal sequenceNumber si viene al final
            if labels and labels[-1].lower() == "sequencenumber":
                labels = labels[:-1]
                mat = mat[:, :-1]
            sfreq = float(st["info"].get("nominal_srate") or 0.0)
            if sfreq <= 0 and len(ts) >= 2:
                diffs = np.diff(ts)
                pos = diffs[diffs > 0]
                sfreq = float(1.0 / np.median(pos)) if len(pos) else 256.0
            max_abs = float(np.nanmax(np.abs(mat))) if mat.size else 0.0
            if 0 < max_abs < 0.02:
                mat = mat * 1e6

            exp_mat, mask, pad_ini = _expand_stream_with_gaps(ts, mat, sfreq, t0_common)
            ev_rel = [(tv - t0_common, lbl) for tv, lbl in events_abs if tv >= t0_common - 0.1]
            edf_file = out_dir / f"{_safe_name(st['info']['name'])}.edf"
            _write_edf_plus_file(
                edf_file, exp_mat, labels, mask, sfreq, ev_rel,
                patient_id=src.stem[:20], equipment="BELAP_NeuroLab",
            )
            generated_files.append(edf_file.name)
            eeg_exported += 1
            meta_signals.append({
                "id": st["info"]["name"],
                "num_channels": len(labels),
                "sampling_rate": int(round(sfreq)),
                "signal_loc": labels,
                "status": {"enabled": True, "sd_sync_read": False, "sd_data_read": False},
                "internal": {"pad_ini": pad_ini, "pad_end": 0, "t0": round(t0_common * 1e6, 2), "tn": round(float(ts[-1]) * 1e6, 2)},
            })
        if eeg_exported == 0:
            raise ValueError("EDF+ solo aplica a streams EEG y esta grabación no contiene ningún stream EEG.")
    else:
        is_full = fmt == "csv_full"
        for st in num_streams:
            ts = st["time_stamps"]
            mat = st["time_series"].astype(np.float64)
            labels = _infer_labels(st)
            seq_col = None
            if labels and labels[-1].lower() == "sequencenumber":
                seq_col = mat[:, -1]
                labels = labels[:-1]
                mat = mat[:, :-1]

            sfreq = float(st["info"].get("nominal_srate") or 0.0)
            if sfreq <= 0 and len(ts) >= 2:
                diffs = np.diff(ts)
                pos = diffs[diffs > 0]
                sfreq = float(1.0 / np.median(pos)) if len(pos) else 256.0

            cols = [f"ch{i + 1}-{lbl}" for i, lbl in enumerate(labels)]
            if is_full:
                exp_mat, _, pad_ini = _expand_stream_with_gaps(ts, mat, sfreq, t0_common)
                df = pd.DataFrame(exp_mat, columns=cols)
            else:
                pad_ini = 0
                df = pd.DataFrame(mat, columns=cols)
                df["sequenceNumber"] = seq_col.astype(np.int64) if seq_col is not None else np.arange(len(ts), dtype=np.int64)
                df["timestampReception"] = np.round(ts * 1e6, 2)
                t_corr = ts[0] + np.arange(len(ts), dtype=np.float64) / max(1e-6, sfreq)
                df["timestamp"] = np.round(t_corr * 1e6, 2)

            csv_file = out_dir / f"{_safe_name(st['info']['name'])}.csv"
            df.to_csv(csv_file, index=False)
            generated_files.append(csv_file.name)
            meta_signals.append({
                "id": st["info"]["name"],
                "num_channels": len(labels),
                "sampling_rate": int(round(sfreq)),
                "signal_loc": labels,
                "status": {"enabled": True, "sd_sync_read": False, "sd_data_read": False},
                "internal": {
                    "pad_ini": pad_ini,
                    "pad_end": 0,
                    "t0": round(float(t0_common if is_full else ts[0]) * 1e6, 2),
                    "tn": round(float(ts[-1]) * 1e6, 2),
                },
            })

    # Exportar eventos en formato SennsLite CSV (timestamp, value1)
    if events_abs:
        ev_df = pd.DataFrame([
            {"timestamp": round(tv * 1e6, 2), "value1": lbl}
            for tv, lbl in events_abs
        ])
        ev_file = out_dir / "userMarker.csv"
        ev_df.to_csv(ev_file, index=False)
        generated_files.append(ev_file.name)

    # Escribir info.json compatible con Sección 9.4 de SennsLite V2.0
    info_json = {
        "system": {"version": "BELAP-NeuroLab-2.2.0", "adjust": "full" if fmt != "csv_lite" else "lite"},
        "status": {
            "ok": True,
            "t0": round(t0_common * 1e6, 2),
            "tn": round(tn_common * 1e6, 2),
            "utc": {"enabled": True, "stable": True, "t0": round(utc_now_us, 2), "tn": round(utc_now_us + max(0.0, tn_common - t0_common) * 1e6, 2)},
        },
        "signals": meta_signals,
        "event": [{"id": "userMarker", "num_channels": 1, "count": len(events_abs)}] if events_abs else [],
    }
    info_path = out_dir / "info.json"
    info_path.write_text(json.dumps(info_json, indent=2, ensure_ascii=False), encoding="utf-8")
    generated_files.append("info.json")

    # Empaquetar ZIP descargable para la interfaz
    zip_path = Path(out_root).resolve() / f"{folder_name}.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fn in generated_files:
            zf.write(out_dir / fn, arcname=f"{folder_name}/{fn}")

    return {
        "ok": True,
        "format": fmt,
        "folder_name": folder_name,
        "output_dir": str(out_dir),
        "zip_name": zip_path.name,
        "files": generated_files,
        "info": info_json,
    }

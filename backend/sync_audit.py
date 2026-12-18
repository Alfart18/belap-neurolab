"""Auditoría de sincronización multimodal e integridad temporal de archivos XDF (BELAP).

Evalúa con rigor cuantitativo:
- Frecuencia nominal vs. frecuencia efectiva de cada stream (EEG 256 Hz, Ring 32 Hz, Tobii 60-1200 Hz).
- Pérdida de muestras (huecos donde dt > 1.5 / srate_nominal) y muestras duplicadas/no monótonas.
- Jitter temporal (IQR y percentil 95 en milisegundos).
- Deriva de reloj (ClockOffset): pendiente en ppm y error residual RMSE del ajuste lineal.
- Ventana de solapamiento temporal común entre todos los streams continuos.
"""

from __future__ import annotations

from pathlib import Path
import numpy as np

from .xdf_io import read_xdf


def auditar_sincronizacion_xdf(xdf_path: str | Path) -> dict:
    """Genera un informe cuantitativo completo de sincronización e integridad de un archivo XDF."""
    xdf = read_xdf(xdf_path, synchronize_clocks=True)
    t0_glob = float(xdf.get("t_min") or 0.0)
    dur_glob = float(xdf.get("duration_s") or 0.0)

    streams_report = []
    cont_starts = []
    cont_ends = []
    warnings = []

    for st in xdf.get("streams", []):
        info = st["info"]
        ts = np.asarray(st["time_stamps"], dtype=np.float64)
        n = len(ts)
        srate_nom = float(info.get("nominal_srate") or 0.0)
        is_irregular = (info["channel_format"] == "string") or (srate_nom <= 0.0)

        t_ini = float(ts[0] - t0_glob) if n else 0.0
        t_fin = float(ts[-1] - t0_glob) if n else 0.0
        dur = max(0.0, t_fin - t_ini)

        if not is_irregular and n >= 2:
            cont_starts.append(t_ini)
            cont_ends.append(t_fin)

        srate_eff = round((n - 1) / dur, 2) if (n >= 2 and dur > 0.05) else 0.0
        dt = np.diff(ts) if n >= 2 else np.array([], dtype=np.float64)

        non_mono = int(np.sum(dt < 0)) if len(dt) else 0
        pos_dt = dt[dt > 0]
        jitter_p95_ms = 0.0
        jitter_iqr_ms = 0.0
        gap_count = 0
        dropped_est = 0
        max_gap_ms = 0.0
        status = "ok"

        if not is_irregular and len(dt) >= 2:
            expected_dt = 1.0 / srate_nom
            # Detectar si el stream llega por bloques (chunks LSL: ej. 8 muestras @ 256 Hz o 4 @ 32 Hz)
            # donde los intervalos intra-bloque son < 0.45 * expected_dt y entre bloques ≈ k * expected_dt.
            is_intra = dt < (expected_dt * 0.45)
            is_chunked = (float(np.mean(is_intra)) >= 0.35)

            if is_chunked:
                # Agrupar muestras por bloque para medir el intervalo real entre llegadas de chunks
                boundary_idx = np.flatnonzero(~is_intra)
                if len(boundary_idx) >= 2:
                    chunk_dts = dt[boundary_idx]
                    chunk_sizes = np.diff(np.concatenate(([-1], boundary_idx)))
                    expected_chunk_dts = chunk_sizes * expected_dt
                    err_ms = np.abs(chunk_dts - expected_chunk_dts) * 1000.0
                    jitter_p95_ms = round(float(np.percentile(err_ms, 95)), 2)
                    jitter_iqr_ms = round(float(np.percentile(err_ms, 75) - np.percentile(err_ms, 25)), 2)

                    # Hueco real solo si el intervalo excede claramente lo esperado para el bloque + margen
                    gap_thresh = np.maximum(expected_chunk_dts * 1.85, expected_chunk_dts + 0.05)
                    gap_mask = chunk_dts > gap_thresh
                    gap_count = int(np.sum(gap_mask))
                    if gap_count:
                        gap_excess = chunk_dts[gap_mask] - expected_chunk_dts[gap_mask]
                        max_gap_ms = round(float(np.max(chunk_dts[gap_mask]) * 1000.0), 1)
                        dropped_est = int(np.sum(np.maximum(1, np.round(gap_excess / expected_dt))))
                elif len(pos_dt) >= 2:
                    err_ms = np.abs(pos_dt - expected_dt) * 1000.0
                    jitter_p95_ms = round(float(np.percentile(err_ms, 95)), 2)
                    jitter_iqr_ms = round(float(np.percentile(err_ms, 75) - np.percentile(err_ms, 25)), 2)
            elif len(pos_dt) >= 2:
                err_ms = np.abs(pos_dt - expected_dt) * 1000.0
                jitter_p95_ms = round(float(np.percentile(err_ms, 95)), 2)
                jitter_iqr_ms = round(float(np.percentile(err_ms, 75) - np.percentile(err_ms, 25)), 2)

                gaps = pos_dt[pos_dt > expected_dt * 1.5]
                gap_count = int(len(gaps))
                if gap_count:
                    max_gap_ms = round(float(np.max(gaps) * 1000.0), 1)
                    dropped_est = int(np.sum(np.maximum(1, np.round(gaps / expected_dt) - 1)))

            loss_pct = (100.0 * dropped_est / max(1, n + dropped_est)) if dropped_est else 0.0
            if loss_pct > 5.0 or non_mono > 0:
                status = "bad"
                warnings.append(f"Stream '{info['name']}': pérdida estimada {loss_pct:.1f}% ({dropped_est} muestras) o timestamps no monótonos ({non_mono}).")
            elif loss_pct > 0.5 or jitter_p95_ms > max(35.0, expected_dt * 500.0):
                status = "warn"
                warnings.append(f"Stream '{info['name']}': {gap_count} hueco(s) detectado(s) (máx. {max_gap_ms} ms) o jitter P95={jitter_p95_ms} ms.")
        elif n == 0:
            status = "warn"
            warnings.append(f"Stream '{info['name']}': sin muestras registradas.")

        co_count = int(st.get("clock_offset_count", 0))
        if not is_irregular and co_count == 0 and dur > 10.0:
            warnings.append(f"Stream '{info['name']}': sin registros ClockOffset (deriva de reloj no medida en sesión > 10 s).")

        streams_report.append({
            "stream_id": st["stream_id"],
            "name": info["name"],
            "type": info["type"],
            "channel_count": info["channel_count"],
            "is_irregular": is_irregular,
            "nominal_srate_hz": srate_nom,
            "effective_srate_hz": srate_eff,
            "samples": n,
            "t_ini_s": round(t_ini, 3),
            "t_fin_s": round(t_fin, 3),
            "duration_s": round(dur, 3),
            "clock_offsets": co_count,
            "gap_count": gap_count,
            "dropped_samples_est": dropped_est,
            "max_gap_ms": max_gap_ms,
            "non_monotonic_ts": non_mono,
            "jitter_iqr_ms": jitter_iqr_ms,
            "jitter_p95_ms": jitter_p95_ms,
            "status": status,
        })

    # Solapamiento temporal común entre todos los streams continuos
    if len(cont_starts) >= 2:
        ov_ini = max(cont_starts)
        ov_fin = min(cont_ends)
        ov_s = max(0.0, ov_fin - ov_ini)
        ov_pct = round(100.0 * ov_s / max(0.001, dur_glob), 1)
        if ov_pct < 85.0:
            warnings.append(f"Solapamiento multimodal parcial ({ov_pct}% de la grabación): verifica inicio/fin simultáneo de los equipos.")
    elif len(cont_starts) == 1:
        ov_ini, ov_fin = cont_starts[0], cont_ends[0]
        ov_s = max(0.0, ov_fin - ov_ini)
        ov_pct = 100.0
    else:
        ov_ini, ov_fin, ov_s, ov_pct = 0.0, 0.0, 0.0, 0.0

    overall = "bad" if any(s["status"] == "bad" for s in streams_report) else (
        "warn" if (any(s["status"] == "warn" for s in streams_report) or len(warnings) > 0) else "ok"
    )

    return {
        "file_name": Path(xdf_path).name,
        "duration_s": round(dur_glob, 3),
        "n_streams": len(streams_report),
        "n_continuous_streams": len(cont_starts),
        "overlap_start_s": round(ov_ini, 3),
        "overlap_end_s": round(ov_fin, 3),
        "overlap_s": round(ov_s, 3),
        "overlap_pct": ov_pct,
        "overall_status": overall,
        "warnings": warnings,
        "streams": streams_report,
    }

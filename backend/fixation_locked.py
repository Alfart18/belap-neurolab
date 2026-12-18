"""Fusión Fixation-Locked (Ojo + Cerebro EEG + Bitbrain Ring por AOI) — BELAP v3.3.

Cruza cada fijación ocular en un área de interés (AOI) con la actividad cerebral
simultánea (FAA, Engagement β/(α+θ), Theta Frontal, Alpha) y la respuesta electrodérmica
fásica del Bitbrain Ring en la ventana fisiológica (+1 s a +5 s).
"""

from __future__ import annotations

from pathlib import Path
import numpy as np

from .eeg_analysis import _welch_psd, _zero_phase_bandpass_notch, extraer_eeg_y_eventos_xdf
from .ring_analysis import _extract_ring_channels, _find_ring_stream, analizar_acelerometro, analizar_eda
from .xdf_io import read_xdf


def _point_in_rect(x: float, y: float, r: dict) -> bool:
    return (r["x0"] <= x <= r["x1"]) and (r["y0"] <= y <= r["y1"])


DEFAULT_SCREEN_AOIS = [
    {"name": "Centro (Foco / Logo)", "x0": 0.30, "y0": 0.30, "x1": 0.70, "y1": 0.70},
    {"name": "Superior Izquierda", "x0": 0.00, "y0": 0.00, "x1": 0.50, "y1": 0.50},
    {"name": "Superior Derecha", "x0": 0.50, "y0": 0.00, "x1": 1.00, "y1": 0.50},
    {"name": "Inferior Izquierda", "x0": 0.00, "y0": 0.50, "x1": 0.50, "y1": 1.00},
    {"name": "Inferior Derecha", "x0": 0.50, "y0": 0.50, "x1": 1.00, "y1": 1.00},
]


def _find_gaze_stream(xdf: dict):
    for st in xdf.get("streams", []):
        stype = str(st["info"].get("type") or "").lower()
        sname = str(st["info"].get("name") or "").lower()
        if any(k in stype or k in sname for k in ("gaze", "tobii", "eye")):
            if st["info"]["channel_format"] != "string" and len(st["time_stamps"]) >= 10:
                return st
    return None


def _detect_fixations_idt(t: np.ndarray, gx: np.ndarray, gy: np.ndarray, disp_thresh: float = 0.06, min_dur_s: float = 0.12) -> list[dict]:
    """Detector ligero de fijaciones I-DT sobre coordenadas normalizadas (0–1)."""
    valid = np.isfinite(gx) & np.isfinite(gy) & (gx >= 0.0) & (gx <= 1.0) & (gy >= 0.0) & (gy <= 1.0)
    n = len(t)
    fixs: list[dict] = []
    i = 0
    while i < n:
        if not valid[i]:
            i += 1
            continue
        j = i
        while j < n and valid[j] and (t[j] - t[i]) < min_dur_s:
            j += 1
        if j >= n or not valid[j]:
            i += 1
            continue
        wx, wy = gx[i : j + 1], gy[i : j + 1]
        disp = (float(np.max(wx) - np.min(wx)) + float(np.max(wy) - np.min(wy))) * 0.5
        if disp <= disp_thresh:
            while j + 1 < n and valid[j + 1]:
                nx = gx[i : j + 2]
                ny = gy[i : j + 2]
                d2 = (float(np.max(nx) - np.min(nx)) + float(np.max(ny) - np.min(ny))) * 0.5
                if d2 <= disp_thresh:
                    j += 1
                else:
                    break
            dur = float(t[j] - t[i])
            if dur >= min_dur_s:
                fixs.append({
                    "t_start": float(t[i]),
                    "t_end": float(t[j]),
                    "dur_ms": round(dur * 1000.0, 1),
                    "x": round(float(np.mean(gx[i : j + 1])), 4),
                    "y": round(float(np.mean(gy[i : j + 1])), 4),
                })
            i = j + 1
        else:
            i += 1
    return fixs


def analizar_fusion_fixation_locked(
    xdf_path: str | Path,
    aois: list[dict] | None = None,
    l_freq: float = 0.5,
    h_freq: float = 30.0,
    notch_hz: float = 60.0,
) -> dict:
    """Cruza fijaciones oculares (Tobii en XDF) con métricas EEG y Ring SCR por AOI."""
    xdf = read_xdf(xdf_path, synchronize_clocks=True)
    ext = extraer_eeg_y_eventos_xdf(xdf_path)
    eeg_data = _zero_phase_bandpass_notch(ext["eeg_uv"], ext["sfreq_raw"], l_freq, h_freq, notch_hz)
    sfreq = float(ext["sfreq_raw"])
    channels = ext["channels"]
    ch_low = {c.lower(): idx for idx, c in enumerate(channels)}
    t0_eeg = float(ext.get("t_start") or 0.0)
    # Recuperar t0 real del stream EEG para alinear exactamente con el stream Tobii
    for st in xdf.get("streams", []):
        if st["info"]["name"] == ext["stream_name"] and len(st["time_stamps"]):
            t0_eeg = float(st["time_stamps"][0])
            break

    # Ring SCR opcional
    ring_t = None
    ring_scr = None
    ring_st = _find_ring_stream(xdf)
    if ring_st is not None and len(ring_st["time_stamps"]) >= 16:
        rt = np.asarray(ring_st["time_stamps"], dtype=np.float64) - t0_eeg
        rsf = float(ring_st["info"].get("nominal_srate") or 32.0)
        rchs = _extract_ring_channels(ring_st)
        if rchs["eda"] is not None:
            acc_r = analizar_acelerometro(rt, rchs["acc"], rsf)
            eda_r = analizar_eda(rt, rchs["eda"], rsf, motion_mask=acc_r["motion_mask"])
            ring_t = rt
            ring_scr = eda_r["scr"]

    # Stream de mirada Tobii en XDF (o síntesis por eventos si no hay stream gaze, avisando claramente)
    gaze_st = _find_gaze_stream(xdf)
    aoi_defs = aois if (aois and len(aois)) else DEFAULT_SCREEN_AOIS
    used_gaze_source = "tobii_xdf"

    if gaze_st is not None:
        gt = np.asarray(gaze_st["time_stamps"], dtype=np.float64) - t0_eeg
        garr = np.asarray(gaze_st["time_series"], dtype=np.float64)
        # Convención puente Tobii Spark: col 0,1 = left (x,y), col 2,3 = right (x,y)
        if garr.shape[1] >= 4:
            gx = np.nanmean(np.stack([garr[:, 0], garr[:, 2]], axis=0), axis=0)
            gy = np.nanmean(np.stack([garr[:, 1], garr[:, 3]], axis=0), axis=0)
        else:
            gx = garr[:, 0]
            gy = garr[:, 1] if garr.shape[1] >= 2 else np.full_like(gx, 0.5)
        fixations = _detect_fixations_idt(gt, gx, gy)
    else:
        used_gaze_source = "none"
        fixations = []

    if not fixations:
        return {
            "available": False,
            "gaze_source": used_gaze_source,
            "message": (
                "Este archivo XDF no contiene un stream de mirada Tobii Pro con fijaciones válidas. "
                "Graba con el puente Tobii Pro Spark activo en 01 Dispositivos (o carga Tobii + XDF en Eye Tracking: Carga)."
            ),
            "n_fixations": 0,
            "by_aoi": [],
            "fixations": [],
        }

    # Índices EEG para FAA, Engagement y Theta Frontal
    idx_f4 = ch_low.get("f4")
    idx_f3 = ch_low.get("f3")
    frontal_idx = [i for i, c in enumerate(channels) if c.upper().startswith(("FP", "AF", "F")) and not c.upper().startswith("FC")] or list(range(len(channels)))
    fp_idx = [i for i, c in enumerate(channels) if c.upper().startswith(("F", "P", "PO"))] or list(range(len(channels)))

    enriched_fix: list[dict] = []
    n_t = eeg_data.shape[1]

    for fx in fixations:
        aoi_name = "Fuera de AOI"
        for a in aoi_defs:
            if _point_in_rect(fx["x"], fx["y"], a):
                aoi_name = a["name"]
                break

        # Ventana EEG centrada en la fijación (mínimo 1.0 s para resolución espectral limpia)
        t_mid = 0.5 * (fx["t_start"] + fx["t_end"])
        half_w = max(0.5, 0.5 * (fx["t_end"] - fx["t_start"]))
        i0 = max(0, int(round((t_mid - half_w) * sfreq)))
        i1 = min(n_t, int(round((t_mid + half_w) * sfreq)))
        if (i1 - i0) < int(round(0.5 * sfreq)):
            continue

        seg = eeg_data[:, i0:i1]
        freqs, psd = _welch_psd(seg, sfreq, 0.5, 30.0)
        if not freqs.size:
            continue
        m_th = (freqs >= 4.0) & (freqs < 8.0)
        m_al = (freqs >= 8.0) & (freqs < 13.0)
        m_be = (freqs >= 13.0) & (freqs < 30.0)

        tot_p = np.maximum(np.sum(psd, axis=1), 1e-12)
        th_fr = float(np.mean(np.sum(psd[frontal_idx][:, m_th], axis=1) / tot_p[frontal_idx] * 100.0)) if m_th.any() else 0.0
        al_all = float(np.mean(np.sum(psd[:, m_al], axis=1) / tot_p * 100.0)) if m_al.any() else 0.0
        be_fp = float(np.mean(np.sum(psd[fp_idx][:, m_be], axis=1))) if m_be.any() else 0.0
        al_fp = float(np.mean(np.sum(psd[fp_idx][:, m_al], axis=1))) if m_al.any() else 1e-9
        th_fp = float(np.mean(np.sum(psd[fp_idx][:, m_th], axis=1))) if m_th.any() else 1e-9
        eng = be_fp / max(al_fp + th_fp, 1e-9)

        faa = None
        if idx_f4 is not None and idx_f3 is not None and m_al.any():
            p4 = float(np.sum(psd[idx_f4, m_al]))
            p3 = float(np.sum(psd[idx_f3, m_al]))
            faa = round(float(np.log(max(p4, 1e-12)) - np.log(max(p3, 1e-12))), 4)

        scr_peak = None
        if ring_t is not None and ring_scr is not None:
            rm = (ring_t >= fx["t_start"] + 1.0) & (ring_t <= fx["t_start"] + 5.0)
            if rm.any():
                scr_peak = round(float(np.max(ring_scr[rm])), 4)

        enriched_fix.append({
            **fx,
            "aoi": aoi_name,
            "faa_F4_F3": faa,
            "engagement": round(float(eng), 3),
            "theta_frontal_pct": round(th_fr, 2),
            "alpha_pct": round(al_all, 2),
            "scr_peak_uS": scr_peak,
        })

    # Agrupar por AOI
    by_aoi: list[dict] = []
    aoi_groups: dict[str, list[dict]] = {}
    for row in enriched_fix:
        aoi_groups.setdefault(row["aoi"], []).append(row)

    for aname, rows in sorted(aoi_groups.items(), key=lambda kv: -len(kv[1])):
        faas = [r["faa_F4_F3"] for r in rows if r["faa_F4_F3"] is not None]
        scrs = [r["scr_peak_uS"] for r in rows if r["scr_peak_uS"] is not None]
        by_aoi.append({
            "AOI": aname,
            "n_fijaciones": len(rows),
            "duracion_media_ms": round(float(np.mean([r["dur_ms"] for r in rows])), 1),
            "faa_mean": round(float(np.mean(faas)), 4) if faas else None,
            "engagement_mean": round(float(np.mean([r["engagement"] for r in rows])), 3),
            "theta_frontal_mean": round(float(np.mean([r["theta_frontal_pct"] for r in rows])), 2),
            "alpha_mean": round(float(np.mean([r["alpha_pct"] for r in rows])), 2),
            "scr_peak_mean_uS": round(float(np.mean(scrs)), 4) if scrs else None,
        })

    return {
        "available": True,
        "gaze_source": used_gaze_source,
        "file_name": Path(xdf_path).name,
        "n_fixations": len(enriched_fix),
        "by_aoi": by_aoi,
        "fixations": enriched_fix[:300],
    }

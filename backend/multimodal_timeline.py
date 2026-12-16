"""Análisis multimodal segundo a segundo (ventanas deslizantes EEG + Ring EDA)
alineado a marcadores de estímulos audiovisuales (STIM_START / STIM_END / SUB_EVENT).

Calcula sobre EEG preprocesado (0.1–30 Hz, Notch 60 Hz, CAR excluyendo canales malos):
- Asimetría Alfa Frontal (FAA): ln(P_alpha_der) - ln(P_alpha_izq) para F4-F3, Fp2-Fp1 y AF8-AF7
- Índice de Engagement / Atención: beta / (alpha + theta) en canales fronto-parietales
- Potencia Theta Frontal (4–8 Hz): absoluta (µV²) y relativa (%)
- Señal fásica GSR (SCR µS) y tónica (SCL µS) del Bitbrain Ring alineada al mismo eje t=0
- Ventanas fisiológicas SCR [+1.0 s, +5.0 s] respecto a sub-eventos del comercial (BRAND_ONSET, etc.)
- Exportación ordenada (tidy) a .csv y .xlsx lista para R / SPSS / JASP.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re

import numpy as np
import pandas as pd

from .eeg_analysis import (
    _resample_linear,
    _zero_phase_bandpass_notch,
    detectar_canales_y_segmentos_malos,
    extraer_eeg_y_eventos_xdf,
)
from .ring_analysis import _extract_ring_channels, _find_ring_stream, analizar_eda
from .xdf_io import read_xdf


FAA_ALL_PAIRS = [("F4", "F3"), ("Fp2", "Fp1"), ("AF8", "AF7")]
FRONTAL_THETA_ROIS = {"fp1", "fp2", "af7", "af8", "f3", "f4", "fz", "f7", "f8", "fc1", "fc2", "fc5", "fc6"}
FRONTO_PARIETAL_ROIS = {
    "f3", "f4", "fz", "fp1", "fp2", "af7", "af8",
    "p3", "p4", "pz", "p7", "p8", "po7", "po8", "cp1", "cp2", "cp5", "cp6",
}


def _trapz(y: np.ndarray, x: np.ndarray) -> float:
    fn = getattr(np, "trapezoid", None) or np.trapz
    return float(fn(y, x))


def _safe_slug(txt: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(txt or "").strip()).strip("_")[:48] or "COM"


def extraer_segmentos_comerciales(eventos: list[dict], total_dur_s: float) -> list[dict]:
    """Detecta segmentos de estímulos audiovisuales desde STIM_START|<id> .. STIM_END|<id>
    (con respaldo en BLOCK_START/BLOCK_END o grabación completa).
    """
    evs = sorted(eventos or [], key=lambda e: float(e.get("onset_s", 0.0)))
    segments: list[dict] = []

    # 1) Buscar pares explícitos STIM_START|<id> ... STIM_END|<id>
    open_stim: dict | None = None
    for ev in evs:
        lbl = str(ev.get("label") or "").strip()
        t = float(ev.get("onset_s", 0.0))
        if lbl.startswith("STIM_START|"):
            if open_stim is not None and t > open_stim["t_start_s"] + 0.5:
                open_stim["t_end_s"] = t
                segments.append(open_stim)
            vid_id = lbl.split("|", 1)[1].strip() or f"COM_{len(segments) + 1}"
            open_stim = {"commercial_id": vid_id, "t_start_s": t, "t_end_s": None}
        elif lbl.startswith("STIM_END|") and open_stim is not None:
            vid_id = lbl.split("|", 1)[1].strip()
            if not vid_id or vid_id == open_stim["commercial_id"]:
                if t > open_stim["t_start_s"] + 0.2:
                    open_stim["t_end_s"] = t
                    segments.append(open_stim)
                open_stim = None
    if open_stim is not None:
        end_t = max(open_stim["t_start_s"] + 0.5, total_dur_s)
        open_stim["t_end_s"] = min(total_dur_s, end_t)
        if open_stim["t_end_s"] > open_stim["t_start_s"] + 0.5:
            segments.append(open_stim)

    # 2) Fallback: BLOCK_START:<id> ... BLOCK_END:<id> (ignorando instrucciones/baseline/washout/survey)
    if not segments:
        skip_prefixes = ("INSTR", "BASELINE", "WASHOUT", "SAM", "SURVEY", "EXP_")
        open_blk: dict | None = None
        for ev in evs:
            lbl = str(ev.get("label") or "").strip()
            t = float(ev.get("onset_s", 0.0))
            if lbl.startswith("BLOCK_START:"):
                name = lbl.split(":", 1)[1].strip()
                if any(name.upper().startswith(sp) for sp in skip_prefixes):
                    continue
                if open_blk is not None and t > open_blk["t_start_s"] + 0.5:
                    open_blk["t_end_s"] = t
                    segments.append(open_blk)
                open_blk = {"commercial_id": name or f"BLK_{len(segments) + 1}", "t_start_s": t, "t_end_s": None}
            elif lbl.startswith("BLOCK_END:") and open_blk is not None:
                if t > open_blk["t_start_s"] + 0.2:
                    open_blk["t_end_s"] = t
                    segments.append(open_blk)
                open_blk = None
        if open_blk is not None and total_dur_s > open_blk["t_start_s"] + 0.5:
            open_blk["t_end_s"] = total_dur_s
            segments.append(open_blk)

    # 3) Fallback global: toda la grabación
    if not segments:
        segments = [{"commercial_id": "GRABACION_COMPLETA", "t_start_s": 0.0, "t_end_s": float(total_dur_s)}]

    # Asociar sub-eventos internos a cada segmento
    for seg in segments:
        t0, t1 = float(seg["t_start_s"]), float(seg["t_end_s"])
        seg["duration_s"] = round(max(0.0, t1 - t0), 3)
        sub_evs = []
        for ev in evs:
            t = float(ev.get("onset_s", 0.0))
            if t < t0 - 0.01 or t > t1 + 0.01:
                continue
            lbl = str(ev.get("label") or "").strip()
            if lbl.upper().startswith((
                "STIM_START|", "STIM_END|", "WASHOUT_", "EXP_",
                "BLOCK_START:", "BLOCK_END:", "BASELINE_START", "BASELINE_END",
            )):
                continue
            if lbl.startswith("SUB_EVENT|"):
                parts = lbl.split("|", 2)
                if len(parts) == 3:
                    ev_vid, ev_name = parts[1].strip(), parts[2].strip()
                    if ev_vid and ev_vid != seg["commercial_id"] and seg["commercial_id"] != "GRABACION_COMPLETA":
                        continue
                    sub_evs.append({
                        "t_rel_s": round(max(0.0, t - t0), 3),
                        "t_abs_s": round(t, 3),
                        "label": ev_name or lbl,
                        "scr_win_start_s": round(max(0.0, t - t0) + 1.0, 3),
                        "scr_win_end_s": round(min(t1 - t0, max(0.0, t - t0) + 5.0), 3),
                    })
                    continue
            sub_evs.append({
                "t_rel_s": round(max(0.0, t - t0), 3),
                "t_abs_s": round(t, 3),
                "label": lbl,
                "scr_win_start_s": round(max(0.0, t - t0) + 1.0, 3),
                "scr_win_end_s": round(min(t1 - t0, max(0.0, t - t0) + 5.0), 3),
            })
        sub_evs.sort(key=lambda x: x["t_rel_s"])
        seg["sub_events"] = sub_evs

    return segments


def extraer_segmento_baseline(eventos: list[dict], total_dur_s: float) -> dict | None:
    """Localiza el segmento de línea base (Baseline) a partir de marcadores LSL del XDF.
    Soporta: 'BASELINE_START', 'BLOCK_START:BASELINE...', 'BASELINE', emparejados con
    'BASELINE_END', 'BLOCK_END:BASELINE...' o el siguiente inicio de bloque/estímulo.
    """
    evs = sorted(eventos or [], key=lambda e: float(e.get("onset_s", 0.0)))
    for i, ev in enumerate(evs):
        lbl = str(ev.get("label") or "").strip()
        up = lbl.upper()
        if "BASELINE" not in up or up.endswith("_END") or up.startswith("BLOCK_END:"):
            continue
        t_ini = max(0.0, float(ev.get("onset_s", 0.0)))
        t_fin = None
        for nxt in evs[i + 1 :]:
            nlbl = str(nxt.get("label") or "").strip().upper()
            nt = float(nxt.get("onset_s", 0.0))
            if nt <= t_ini + 0.5:
                continue
            if (
                "BASELINE_END" in nlbl
                or (nlbl.startswith("BLOCK_END:") and "BASELINE" in nlbl)
                or nlbl.startswith(("STIM_START|", "BLOCK_START:", "WASHOUT_START|", "EXP_END", "EXP_ABORT"))
            ):
                t_fin = min(total_dur_s, nt)
                break
        if t_fin is None:
            t_fin = min(total_dur_s, t_ini + 10.0)
        if t_fin - t_ini >= 1.5:
            return {
                "marker": lbl,
                "t_start_s": round(t_ini, 3),
                "t_end_s": round(t_fin, 3),
                "duration_s": round(t_fin - t_ini, 3),
            }
    return None


def _band_powers_window(
    seg_ch_t: np.ndarray,
    sfreq: float,
    target_df_hz: float = 0.5,
) -> tuple[dict[str, np.ndarray], float]:
    """Calcula potencia espectral integrada (Delta, Theta, Alpha, Beta) por canal en una ventana Hann.
    Garantiza resolución espectral <= `target_df_hz` (exactamente 0.5 Hz para ventanas de 2.0 s).
    """
    n_ch, n_t = seg_ch_t.shape
    if n_t < 8 or sfreq <= 0:
        zeros = np.full(n_ch, np.nan, dtype=np.float64)
        return {"delta": zeros, "theta": zeros, "alpha": zeros, "beta": zeros, "total": zeros}, 0.0

    x = seg_ch_t - np.mean(seg_ch_t, axis=1, keepdims=True)
    win = np.hanning(n_t)
    scale = 1.0 / (sfreq * float(np.sum(win ** 2)))
    n_fft = max(n_t, int(round(sfreq / target_df_hz))) if target_df_hz > 0 else n_t
    spec = np.fft.rfft(x * win[None, :], n=n_fft, axis=1)
    psd = (np.abs(spec) ** 2) * scale
    if n_fft > 2:
        psd[:, 1:-1] *= 2.0
    freqs = np.fft.rfftfreq(n_fft, d=1.0 / sfreq)
    df_hz = float(sfreq / n_fft)

    def _int(f0: float, f1: float) -> np.ndarray:
        m = (freqs >= f0) & (freqs <= f1)
        if m.sum() < 2:
            if m.sum() == 1:
                return psd[:, m][:, 0] * df_hz
            return np.full(n_ch, np.nan, dtype=np.float64)
        fn = getattr(np, "trapezoid", None) or np.trapz
        return fn(psd[:, m], freqs[m], axis=1)

    p_delta = _int(0.5, 4.0)
    p_theta = _int(4.0, 8.0)
    p_alpha = _int(8.0, 13.0)
    p_beta = _int(13.0, 30.0)
    p_total = _int(0.5, min(30.0, float(freqs[-1])))
    return {
        "delta": p_delta,
        "theta": p_theta,
        "alpha": p_alpha,
        "beta": p_beta,
        "total": np.maximum(p_total, 1e-12),
    }, df_hz


def _extraer_ring_eda_alineado(xdf_path: Path, t_start_eeg: float, scr_thresh_uS: float = 0.03) -> dict | None:
    """Extrae y descompone la señal EDA (SCL/SCR) del stream Bitbrain Ring alineada al reloj del EEG."""
    if xdf_path.suffix.lower() == ".edf":
        return None
    try:
        xdf = read_xdf(xdf_path, synchronize_clocks=True)
    except Exception:
        return None
    ring_st = _find_ring_stream(xdf)
    if ring_st is None:
        return None
    ch = _extract_ring_channels(ring_st)
    if ch["eda"] is None or len(ch["eda"]) < 16:
        return None

    ts = np.asarray(ring_st["time_stamps"], dtype=np.float64)
    t_rel_eeg = ts - float(t_start_eeg)
    sfreq = float(ring_st["info"].get("nominal_srate") or 0.0)
    if sfreq <= 0 and len(ts) >= 2:
        diffs = np.diff(ts)
        pos = diffs[diffs > 0]
        sfreq = float(1.0 / np.median(pos)) if len(pos) else 32.0
    if sfreq <= 0:
        sfreq = 32.0

    eda_res = analizar_eda(t_rel_eeg, ch["eda"], sfreq, scr_thresh_uS=scr_thresh_uS)
    return {
        "stream_name": ring_st["info"]["name"],
        "srate": round(sfreq, 2),
        "t": t_rel_eeg,
        "scr": np.asarray(eda_res["scr"], dtype=np.float64),
        "scl": np.asarray(eda_res["scl"], dtype=np.float64),
        "peaks": eda_res["peaks"],
    }


def calcular_evolucion_temporal_multimodal(
    xdf_path: str | Path,
    window_s: float = 2.0,
    step_s: float = 0.5,
    l_freq: float = 0.1,
    h_freq: float = 30.0,
    notch_hz: float = 60.0,
    resample_hz: float = 128.0,
    avg_ref: bool = True,
    artifact_uv: float = 150.0,
    scr_thresh_uS: float = 0.03,
) -> dict:
    """Ejecuta el análisis en ventanas deslizantes alineado a STIM_START/STIM_END combinando EEG y Ring EDA."""
    p = Path(xdf_path)
    window_s = max(0.5, min(10.0, float(window_s)))
    step_s = max(0.1, min(window_s, float(step_s)))

    ext = extraer_eeg_y_eventos_xdf(p)
    eeg = ext["eeg_uv"]
    sfreq = float(ext["sfreq_raw"])
    channels = list(ext["channels"])
    eventos = list(ext["eventos"])
    t_start_eeg = float(ext.get("t_start", 0.0))

    # Preprocesamiento idéntico al pipeline principal EEG
    eeg = _zero_phase_bandpass_notch(eeg, sfreq, l_freq=l_freq, h_freq=h_freq, notch_hz=notch_hz)
    if resample_hz > 0 and resample_hz < sfreq - 1.0:
        eeg, sfreq = _resample_linear(eeg, sfreq, resample_hz)

    qual = detectar_canales_y_segmentos_malos(eeg, channels, sfreq, amp_thresh_uv=artifact_uv)
    good_idx = list(qual["good_indices"])
    bad_set = set(qual["bad_indices"])

    if avg_ref and len(good_idx) >= 2:
        car = np.mean(eeg[good_idx, :], axis=0, keepdims=True)
        eeg = eeg - car

    n_t = eeg.shape[1]
    total_dur_s = n_t / sfreq if sfreq > 0 else 0.0

    # Mapa de canales buenos por nombre en minúsculas
    ch_map = {c.lower(): i for i, c in enumerate(channels) if i not in bad_set}
    good_frontal_idx = [i for i in good_idx if channels[i].lower() in FRONTAL_THETA_ROIS] or good_idx
    good_fp_idx = [i for i in good_idx if channels[i].lower() in FRONTO_PARIETAL_ROIS] or good_idx

    faa_avail_pairs = []
    for r_name, l_name in FAA_ALL_PAIRS:
        ir = ch_map.get(r_name.lower())
        il = ch_map.get(l_name.lower())
        if ir is not None and il is not None:
            faa_avail_pairs.append((f"{r_name}-{l_name}", ir, il))

    # Extraer Ring EDA (si existe en el mismo XDF)
    ring_eda = _extraer_ring_eda_alineado(p, t_start_eeg, scr_thresh_uS=scr_thresh_uS)

    win_n = max(16, int(round(window_s * sfreq)))
    n_fft_eff = max(win_n, int(round(sfreq / 0.5)))
    spectral_res_hz = round(float(sfreq / n_fft_eff), 4)

    def _eval_window_metrics(i0: int, i1: int, t_abs_start: float, t_abs_end: float) -> dict:
        chunk = eeg[:, i0:i1]
        bp, _df = _band_powers_window(chunk, sfreq, target_df_hz=0.5)
        art_flag = bool(np.nanmax(np.abs(chunk[good_idx, :])) > artifact_uv) if good_idx else False

        faa_vals: dict[str, float | None] = {"F4-F3": None, "Fp2-Fp1": None, "AF8-AF7": None}
        for pair_key, ir, il in faa_avail_pairs:
            pr = float(bp["alpha"][ir])
            pl = float(bp["alpha"][il])
            if np.isfinite(pr) and np.isfinite(pl) and pr > 0 and pl > 0:
                faa_vals[pair_key] = round(float(np.log(pr) - np.log(pl)), 4)

        faa_primary = next((faa_vals[k] for k in ("F4-F3", "Fp2-Fp1", "AF8-AF7") if faa_vals[k] is not None), None)

        fp_beta = float(np.nanmean(bp["beta"][good_fp_idx]))
        fp_alpha = float(np.nanmean(bp["alpha"][good_fp_idx]))
        fp_theta = float(np.nanmean(bp["theta"][good_fp_idx]))
        denom_eng = fp_alpha + fp_theta
        engagement = round(fp_beta / denom_eng, 4) if (np.isfinite(denom_eng) and denom_eng > 1e-12) else None

        f_theta_abs = float(np.nanmean(bp["theta"][good_frontal_idx]))
        f_theta_rel = float(np.nanmean(100.0 * bp["theta"][good_frontal_idx] / bp["total"][good_frontal_idx]))

        scr_val = None
        scl_val = None
        if ring_eda is not None:
            m_ring = (ring_eda["t"] >= t_abs_start) & (ring_eda["t"] <= t_abs_end)
            if m_ring.any():
                scr_val = round(float(np.nanmean(ring_eda["scr"][m_ring])), 4)
                scl_val = round(float(np.nanmean(ring_eda["scl"][m_ring])), 4)

        return {
            "faa_F4_F3": faa_vals["F4-F3"],
            "faa_Fp2_Fp1": faa_vals["Fp2-Fp1"],
            "faa_AF8_AF7": faa_vals["AF8-AF7"],
            "faa_primary": faa_primary,
            "engagement": engagement,
            "frontal_theta_abs_uV2": round(f_theta_abs, 4) if np.isfinite(f_theta_abs) else None,
            "frontal_theta_rel_pct": round(f_theta_rel, 2) if np.isfinite(f_theta_rel) else None,
            "scr_phasic_uS": scr_val,
            "scl_tonic_uS": scl_val,
            "artifact_flag": art_flag,
        }

    # Calcular línea base (Baseline) si existe marcador de baseline en el XDF
    base_seg = extraer_segmento_baseline(eventos, total_dur_s)
    baseline_stats: dict | None = None
    if base_seg is not None:
        bt0, bt1 = float(base_seg["t_start_s"]), float(base_seg["t_end_s"])
        b_dur = max(0.0, bt1 - bt0)
        b_rows = []
        tr_b = 0.0
        while tr_b + window_s <= b_dur + 1e-6:
            bi0 = int(round((bt0 + tr_b) * sfreq))
            bi1 = min(n_t, bi0 + win_n)
            if bi1 - bi0 < max(16, win_n // 2):
                break
            b_rows.append(_eval_window_metrics(bi0, bi1, bt0 + tr_b, bt0 + tr_b + window_s))
            tr_b = round(tr_b + step_s, 6)
        if not b_rows and b_dur >= 1.0:
            bi0 = int(round(bt0 * sfreq))
            bi1 = min(n_t, int(round(bt1 * sfreq)))
            if bi1 - bi0 >= 16:
                b_rows.append(_eval_window_metrics(bi0, bi1, bt0, bt1))
        if b_rows:
            b_clean = [r for r in b_rows if not r["artifact_flag"]] or b_rows

            def _bmean(k: str):
                vs = [r[k] for r in b_clean if r[k] is not None]
                return round(float(np.mean(vs)), 4) if vs else None

            baseline_stats = {
                **base_seg,
                "n_windows": len(b_rows),
                "faa_F4_F3": _bmean("faa_F4_F3"),
                "faa_Fp2_Fp1": _bmean("faa_Fp2_Fp1"),
                "faa_AF8_AF7": _bmean("faa_AF8_AF7"),
                "faa_primary": _bmean("faa_primary"),
                "engagement": _bmean("engagement"),
                "frontal_theta_abs_uV2": _bmean("frontal_theta_abs_uV2"),
                "frontal_theta_rel_pct": _bmean("frontal_theta_rel_pct"),
                "scr_phasic_uS": _bmean("scr_phasic_uS"),
                "scl_tonic_uS": _bmean("scl_tonic_uS"),
            }

    def _diff_opt(val, ref):
        if val is None or ref is None:
            return None
        return round(float(val) - float(ref), 4)

    def _pct_opt(val, ref):
        if val is None or ref is None or abs(float(ref)) < 1e-9:
            return None
        return round(100.0 * (float(val) - float(ref)) / float(ref), 2)

    segments = extraer_segmentos_comerciales(eventos, total_dur_s)

    commercials_out = []
    for seg in segments:
        t_ini = max(0.0, float(seg["t_start_s"]))
        t_fin = min(total_dur_s, float(seg["t_end_s"]))
        dur_seg = max(0.0, t_fin - t_ini)
        sub_evs = seg["sub_events"]

        rows = []
        t_rel = 0.0
        while t_rel + window_s <= dur_seg + 1e-6:
            i0 = int(round((t_ini + t_rel) * sfreq))
            i1 = min(n_t, i0 + win_n)
            if i1 - i0 < max(16, win_n // 2):
                break
            t_center = round(t_rel + 0.5 * window_s, 3)
            t_end_w = round(t_rel + window_s, 3)
            wm = _eval_window_metrics(i0, i1, t_ini + t_rel, t_ini + t_end_w)

            # Verificar si cae en ventana fisiológica SCR [+1 s, +5 s] de algún sub-evento
            in_scr_win = False
            nearest_ev = ""
            for sev in sub_evs:
                dt_ev = t_center - float(sev["t_rel_s"])
                if 1.0 <= dt_ev <= 5.0:
                    in_scr_win = True
                    nearest_ev = sev["label"]
                    break
                if abs(dt_ev) <= 0.5 * window_s and not nearest_ev:
                    nearest_ev = sev["label"]

            rows.append({
                "t_start_s": round(t_rel, 3),
                "t_center_s": t_center,
                "t_end_s": t_end_w,
                **wm,
                "faa_F4_F3_norm_base": _diff_opt(wm["faa_F4_F3"], baseline_stats["faa_F4_F3"]) if baseline_stats else None,
                "faa_Fp2_Fp1_norm_base": _diff_opt(wm["faa_Fp2_Fp1"], baseline_stats["faa_Fp2_Fp1"]) if baseline_stats else None,
                "faa_AF8_AF7_norm_base": _diff_opt(wm["faa_AF8_AF7"], baseline_stats["faa_AF8_AF7"]) if baseline_stats else None,
                "faa_primary_norm_base": _diff_opt(wm["faa_primary"], baseline_stats["faa_primary"]) if baseline_stats else None,
                "engagement_norm_base_pct": _pct_opt(wm["engagement"], baseline_stats["engagement"]) if baseline_stats else None,
                "frontal_theta_abs_norm_base_pct": _pct_opt(wm["frontal_theta_abs_uV2"], baseline_stats["frontal_theta_abs_uV2"]) if baseline_stats else None,
                "frontal_theta_rel_norm_base_diff": _diff_opt(wm["frontal_theta_rel_pct"], baseline_stats["frontal_theta_rel_pct"]) if baseline_stats else None,
                "scr_phasic_norm_base_uS": _diff_opt(wm["scr_phasic_uS"], baseline_stats["scr_phasic_uS"]) if baseline_stats else None,
                "nearest_event": nearest_ev,
                "in_scr_window_1_5s": in_scr_win,
            })
            t_rel = round(t_rel + step_s, 6)

        # Serie Ring de alta resolución para el trazado suave en la pista 4
        ring_trace = None
        if ring_eda is not None:
            m_seg = (ring_eda["t"] >= t_ini) & (ring_eda["t"] <= t_fin)
            if m_seg.any():
                rt = ring_eda["t"][m_seg] - t_ini
                rs = ring_eda["scr"][m_seg]
                rl = ring_eda["scl"][m_seg]
                # Decimar si es muy largo (> 1200 muestras)
                stride = max(1, len(rt) // 1200)
                ring_trace = {
                    "t_rel_s": [round(float(v), 3) for v in rt[::stride]],
                    "scr_phasic_uS": [round(float(v), 4) for v in rs[::stride]],
                    "scl_tonic_uS": [round(float(v), 4) for v in rl[::stride]],
                }

        valid_rows = [r for r in rows if not r["artifact_flag"]]
        def _mean_col(key: str):
            vals = [r[key] for r in valid_rows if r[key] is not None]
            return round(float(np.mean(vals)), 4) if vals else None

        commercials_out.append({
            "commercial_id": seg["commercial_id"],
            "t_start_abs_s": round(t_ini, 3),
            "t_end_abs_s": round(t_fin, 3),
            "duration_s": round(dur_seg, 3),
            "n_windows": len(rows),
            "artifact_windows": sum(1 for r in rows if r["artifact_flag"]),
            "sub_events": sub_evs,
            "summary": {
                "faa_primary_mean": _mean_col("faa_primary"),
                "engagement_mean": _mean_col("engagement"),
                "frontal_theta_abs_mean": _mean_col("frontal_theta_abs_uV2"),
                "frontal_theta_rel_mean": _mean_col("frontal_theta_rel_pct"),
                "scr_phasic_mean_uS": _mean_col("scr_phasic_uS"),
            },
            "rows": rows,
            "ring_trace": ring_trace,
        })

    return {
        "meta": {
            "file_name": p.name,
            "sfreq_proc": round(sfreq, 2),
            "channels_good": [channels[i] for i in good_idx],
            "channels_bad": qual["bad_channels"],
            "faa_pairs_available": [pk for pk, _, _ in faa_avail_pairs],
            "frontal_theta_channels": [channels[i] for i in good_frontal_idx],
            "engagement_channels": [channels[i] for i in good_fp_idx],
            "window_s": window_s,
            "step_s": step_s,
            "spectral_resolution_hz": spectral_res_hz,
            "has_baseline": baseline_stats is not None,
            "baseline": baseline_stats,
            "has_ring_eda": ring_eda is not None,
            "ring_stream": ring_eda["stream_name"] if ring_eda is not None else None,
            "n_commercials": len(commercials_out),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        },
        "commercials": commercials_out,
    }


def _timeline_to_dataframe(result: dict) -> pd.DataFrame:
    fname = result["meta"]["file_name"]
    records = []
    for comm in result.get("commercials") or []:
        cid = comm["commercial_id"]
        for r in comm.get("rows") or []:
            records.append({
                "file_name": fname,
                "commercial_id": cid,
                "t_start_s": r["t_start_s"],
                "t_center_s": r["t_center_s"],
                "t_end_s": r["t_end_s"],
                "faa_F4_F3": r["faa_F4_F3"],
                "faa_Fp2_Fp1": r["faa_Fp2_Fp1"],
                "faa_AF8_AF7": r["faa_AF8_AF7"],
                "faa_primary": r["faa_primary"],
                "engagement_beta_alpha_theta": r["engagement"],
                "frontal_theta_abs_uV2": r["frontal_theta_abs_uV2"],
                "frontal_theta_rel_pct": r["frontal_theta_rel_pct"],
                "scr_phasic_uS": r["scr_phasic_uS"],
                "scl_tonic_uS": r["scl_tonic_uS"],
                "faa_F4_F3_norm_base": r.get("faa_F4_F3_norm_base"),
                "faa_Fp2_Fp1_norm_base": r.get("faa_Fp2_Fp1_norm_base"),
                "faa_AF8_AF7_norm_base": r.get("faa_AF8_AF7_norm_base"),
                "faa_primary_norm_base": r.get("faa_primary_norm_base"),
                "engagement_norm_base_pct": r.get("engagement_norm_base_pct"),
                "frontal_theta_abs_norm_base_pct": r.get("frontal_theta_abs_norm_base_pct"),
                "frontal_theta_rel_norm_base_diff": r.get("frontal_theta_rel_norm_base_diff"),
                "scr_phasic_norm_base_uS": r.get("scr_phasic_norm_base_uS"),
                "artifact_flag": int(bool(r["artifact_flag"])),
                "nearest_event": r["nearest_event"],
                "in_scr_window_1_5s": int(bool(r["in_scr_window_1_5s"])),
            })
    return pd.DataFrame(records)


def exportar_timeline_csv(result: dict, out_dir: str | Path) -> Path:
    """Exporta la evolución temporal multimodal a CSV limpio (tidy) para R / SPSS / JASP."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = _safe_slug(Path(result["meta"]["file_name"]).stem)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out / f"BELAP_Timeline_{stem}_{stamp}.csv"
    df = _timeline_to_dataframe(result)
    df.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def exportar_timeline_excel(result: dict, out_dir: str | Path) -> Path:
    """Exporta la evolución temporal multimodal a Excel (.xlsx) multi-hoja."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    stem = _safe_slug(Path(result["meta"]["file_name"]).stem)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out / f"BELAP_Timeline_{stem}_{stamp}.xlsx"

    df_rows = _timeline_to_dataframe(result)
    resumen_rows = []
    event_rows = []
    for comm in result.get("commercials") or []:
        s = comm["summary"]
        resumen_rows.append({
            "Comercial": comm["commercial_id"],
            "Inicio_abs_s": comm["t_start_abs_s"],
            "Fin_abs_s": comm["t_end_abs_s"],
            "Duración_s": comm["duration_s"],
            "Ventanas": comm["n_windows"],
            "Ventanas_Artefacto": comm["artifact_windows"],
            "FAA_media": s["faa_primary_mean"],
            "Engagement_medio": s["engagement_mean"],
            "Theta_Frontal_abs_uV2": s["frontal_theta_abs_mean"],
            "Theta_Frontal_rel_pct": s["frontal_theta_rel_mean"],
            "SCR_fásica_media_uS": s["scr_phasic_mean_uS"],
        })
        for ev in comm.get("sub_events") or []:
            event_rows.append({
                "Comercial": comm["commercial_id"],
                "t_rel_s": ev["t_rel_s"],
                "t_abs_s": ev["t_abs_s"],
                "Evento": ev["label"],
                "Ventana_SCR_ini_s": ev["scr_win_start_s"],
                "Ventana_SCR_fin_s": ev["scr_win_end_s"],
            })

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        pd.DataFrame(resumen_rows).to_excel(writer, sheet_name="Resumen_Comerciales", index=False)
        df_rows.to_excel(writer, sheet_name="Serie_Temporal", index=False)
        pd.DataFrame(event_rows).to_excel(writer, sheet_name="Sub_Eventos", index=False)
        pd.DataFrame([
            {
                "Parámetro": k,
                "Valor": ", ".join(v) if isinstance(v, list) else (str(v) if isinstance(v, dict) else v),
            }
            for k, v in result["meta"].items()
        ]).to_excel(writer, sheet_name="Metadatos", index=False)
    return path

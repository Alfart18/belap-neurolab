"""Métricas fisiológicas objetivas e índices exploratorios multimodales (BELAP).

Principio de rigor científico:
1. NUNCA se inventan valores por defecto (ej. 50.0) ni se estiman variables psicológicas
   desde modalidades sin respaldo cuando falta el sensor correspondiente.
2. La Asimetría Alpha Frontal (FAA) se calcula EXCLUSIVAMENTE sobre pares bilaterales
   con nombre real (F4-F3, Fp2-Fp1 o AF8-AF7), nunca por índices genéricos 0/1.
3. Se separan explícitamente:
   - `metricas_objetivas`: variables fisiológicas reproducibles con unidades físicas.
   - `resumen` / `temporal`: índices normalizados EXPLORATORIOS claramente etiquetados
     como no validados clínicamente, calculados únicamente cuando existe señal real.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

FAA_PAIRS = [("F4", "F3"), ("Fp2", "Fp1"), ("AF8", "AF7")]


def _sigmoid_0_100(z: float | np.ndarray, scale: float = 1.0) -> float | np.ndarray:
    arr = np.asarray(z, dtype=np.float64)
    val = 100.0 / (1.0 + np.exp(-np.clip(arr * scale, -8.0, 8.0)))
    return float(val) if np.ndim(z) == 0 else val


def _zscore(arr: np.ndarray, ref: np.ndarray | None = None) -> np.ndarray:
    base = ref if (ref is not None and len(ref) >= 3) else arr
    valid = base[np.isfinite(base)]
    if len(valid) < 2:
        return np.zeros_like(arr, dtype=np.float64)
    mu = float(np.mean(valid))
    sd = float(np.std(valid))
    if sd < 1e-8:
        return np.zeros_like(arr, dtype=np.float64)
    return (arr - mu) / sd


def _find_bilateral_frontal_indices(labels: list[str]) -> tuple[int, int, str] | None:
    """Devuelve (idx_der, idx_izq, 'F4-F3') solo si existen etiquetas frontales reales."""
    clean_map = {}
    for i, lbl in enumerate(labels or []):
        c = str(lbl).replace("eeg_", "").replace("EEG_", "").strip().lower()
        clean_map[c] = i
    for right, left in FAA_PAIRS:
        ir = clean_map.get(right.lower())
        il = clean_map.get(left.lower())
        if ir is not None and il is not None:
            return ir, il, f"{right}-{left}"
    return None


def _band_powers_sliding(
    ts: np.ndarray,
    data: np.ndarray,
    srate: float,
    labels: list[str],
    win_s: float = 2.0,
    step_s: float = 0.5,
) -> dict | None:
    """Calcula potencia espectral Theta (4-8 Hz), Alpha (8-13 Hz), Beta (13-30 Hz) y FAA real."""
    if len(ts) < 16 or srate < 32.0:
        return None
    n_win = max(16, int(round(win_s * srate)))
    n_step = max(4, int(round(step_s * srate)))
    if len(ts) < n_win:
        n_win = len(ts)
        n_step = max(1, n_win // 2)

    hann = np.hanning(n_win)[:, None]
    freqs = np.fft.rfftfreq(n_win, d=1.0 / srate)
    m_theta = (freqs >= 4.0) & (freqs < 8.0)
    m_alpha = (freqs >= 8.0) & (freqs < 13.0)
    m_beta = (freqs >= 13.0) & (freqs <= 30.0)
    if not (m_theta.any() and m_alpha.any() and m_beta.any()):
        return None

    faa_pair = _find_bilateral_frontal_indices(labels)
    t_out, theta_l, alpha_l, beta_l, asym_l = [], [], [], [], []

    for start in range(0, len(ts) - n_win + 1, n_step):
        seg = data[start : start + n_win]
        seg = np.nan_to_num(seg - np.nanmean(seg, axis=0, keepdims=True), nan=0.0)
        psd = np.abs(np.fft.rfft(seg * hann, axis=0)) ** 2

        t_out.append(float(ts[start + n_win // 2]))
        theta_l.append(float(np.mean(psd[m_theta])))
        alpha_l.append(float(np.mean(psd[m_alpha])))
        beta_l.append(float(np.mean(psd[m_beta])))

        if faa_pair is not None and faa_pair[0] < psd.shape[1] and faa_pair[1] < psd.shape[1]:
            ir, il, _ = faa_pair
            al_r = float(np.mean(psd[m_alpha, ir])) + 1e-12
            al_l = float(np.mean(psd[m_alpha, il])) + 1e-12
            asym_l.append(float(np.log(al_r) - np.log(al_l)))

    if not t_out:
        return None
    return {
        "t": np.asarray(t_out, dtype=np.float64),
        "theta": np.asarray(theta_l, dtype=np.float64),
        "alpha": np.asarray(alpha_l, dtype=np.float64),
        "beta": np.asarray(beta_l, dtype=np.float64),
        "asym": np.asarray(asym_l, dtype=np.float64) if asym_l else None,
        "faa_pair": faa_pair[2] if faa_pair else None,
    }


def _find_stream(xdf_data: dict | None, keywords: tuple[str, ...]):
    if not xdf_data:
        return None
    for st in xdf_data.get("streams", []):
        if st["info"]["channel_format"] == "string" or st["sample_count"] < 4:
            continue
        t_low = (st["info"]["type"] or "").lower()
        n_low = (st["info"]["name"] or "").lower()
        if any(k in t_low or k in n_low for k in keywords):
            return st
    return None


def calcular_sennsmetrics_bloque(
    g: pd.DataFrame,
    a_df: pd.DataFrame,
    resumen: dict,
    b: dict,
    xdf_data: dict | None = None,
    xdf_offset_s: float = 0.0,
) -> dict:
    """Calcula métricas fisiológicas objetivas e índices exploratorios (sin inventar datos)."""
    inicio, fin = float(b["t_ini"]), float(b["t_fin"])
    dur = max(0.2, fin - inicio)
    t0_xdf = float(xdf_data.get("t_min") or 0.0) if xdf_data else 0.0

    n_pts = int(np.clip(round(dur / 0.4), 8, 160))
    t_grid = np.linspace(0.0, dur, n_pts)
    fuentes = []
    metricas_objetivas = {}

    # ---- 1. EEG real desde XDF ----
    eeg_st = _find_stream(xdf_data, ("eeg", "brain", "diadem", "versatile"))
    eeg_eng = None
    eeg_wkl = None
    eeg_val = None
    eeg_mem = None
    if eeg_st is not None:
        ts_e = eeg_st["time_stamps"] - t0_xdf - xdf_offset_s
        mask = (ts_e >= inicio) & (ts_e < fin)
        if mask.sum() >= 16:
            sr = float(eeg_st["info"].get("nominal_srate") or 0.0)
            if sr <= 0:
                diffs = np.diff(ts_e[mask])
                pos = diffs[diffs > 0]
                sr = float(1.0 / np.median(pos)) if len(pos) else 128.0
            labels = list(eeg_st["info"].get("channel_labels") or [])
            bp = _band_powers_sliding(ts_e[mask] - inicio, eeg_st["time_series"][mask], sr, labels)
            if bp is not None:
                fuentes.append(f"EEG ({eeg_st['info']['name']})")
                eps = 1e-12
                tot = bp["theta"] + bp["alpha"] + bp["beta"] + eps
                ratio_eng = bp["beta"] / (bp["alpha"] + bp["theta"] + eps)
                ratio_wkl = bp["theta"] / (bp["alpha"] + eps)
                ratio_mem = bp["theta"] / (bp["beta"] + bp["alpha"] + eps)

                metricas_objetivas["eeg_theta_rel_pct"] = round(float(np.mean(bp["theta"] / tot) * 100.0), 2)
                metricas_objetivas["eeg_alpha_rel_pct"] = round(float(np.mean(bp["alpha"] / tot) * 100.0), 2)
                metricas_objetivas["eeg_beta_rel_pct"] = round(float(np.mean(bp["beta"] / tot) * 100.0), 2)
                metricas_objetivas["eeg_ratio_beta_alpha_theta"] = round(float(np.mean(ratio_eng)), 3)
                metricas_objetivas["eeg_ratio_theta_alpha"] = round(float(np.mean(ratio_wkl)), 3)

                eeg_eng = np.interp(t_grid, bp["t"], _sigmoid_0_100(_zscore(ratio_eng)))
                eeg_wkl = np.interp(t_grid, bp["t"], _sigmoid_0_100(_zscore(ratio_wkl)))
                eeg_mem = np.interp(t_grid, bp["t"], _sigmoid_0_100(_zscore(ratio_mem)))

                if bp["asym"] is not None and len(bp["asym"]) > 0:
                    metricas_objetivas["eeg_faa_pair"] = bp["faa_pair"]
                    metricas_objetivas["eeg_faa_log"] = round(float(np.mean(bp["asym"])), 4)
                    val_raw = 100.0 * np.tanh(_zscore(bp["asym"]) * 0.75)
                    eeg_val = np.interp(t_grid, bp["t"], val_raw)

    # ---- 2. Bitbrain Ring / EDA (GSR) real desde XDF ----
    gsr_st = _find_stream(xdf_data, ("gsr", "eda", "galvanic", "ring"))
    gsr_arousal = None
    if gsr_st is not None:
        ts_g = gsr_st["time_stamps"] - t0_xdf - xdf_offset_s
        mask = (ts_g >= inicio) & (ts_g < fin)
        if mask.sum() >= 4:
            fuentes.append(f"EDA/Ring ({gsr_st['info']['name']})")
            labels_g = [str(l).lower() for l in gsr_st["info"].get("channel_labels", [])]
            eda_idx = next((i for i, l in enumerate(labels_g) if "eda" in l or "gsr" in l or "cond" in l), 0)
            eda = gsr_st["time_series"][mask, eda_idx]
            valid_eda = eda[np.isfinite(eda)]
            if len(valid_eda) >= 4:
                metricas_objetivas["eda_mean_uS"] = round(float(np.mean(valid_eda)), 3)
                metricas_objetivas["eda_std_uS"] = round(float(np.std(valid_eda)), 3)
                eda_z = _zscore(eda)
                gsr_arousal = np.interp(t_grid, ts_g[mask] - inicio, _sigmoid_0_100(eda_z))

    # ---- 3. Señal Ocular (Pupila, Cobertura, Parpadeos) ----
    eye_arousal = None
    eye_wkl = None
    if g is not None and not g.empty:
        fuentes.append("Eye-Tracking")
        s_g = g["s"].to_numpy(dtype=np.float64)
        pup = g["Pupila_mm"].to_numpy(dtype=np.float64)
        valid_p = np.isfinite(pup) & (pup > 0)
        if valid_p.sum() >= 4:
            metricas_objetivas["pupil_mean_mm"] = round(float(np.mean(pup[valid_p])), 3)
            metricas_objetivas["pupil_std_mm"] = round(float(np.std(pup[valid_p])), 3)
            pup_interp = np.interp(t_grid, s_g[valid_p], pup[valid_p])
            pup_z = _zscore(pup_interp)
            eye_arousal = _sigmoid_0_100(pup_z)
            eye_wkl = _sigmoid_0_100(pup_z)
        if resumen:
            if resumen.get("Dur_media_fij_ms") is not None:
                metricas_objetivas["fixation_dur_mean_ms"] = round(float(resumen["Dur_media_fij_ms"]), 1)
            if resumen.get("Parpadeos_por_min") is not None:
                metricas_objetivas["blink_rate_per_min"] = round(float(resumen["Parpadeos_por_min"]), 1)
            if resumen.get("Cobertura_válida_pct") is not None:
                metricas_objetivas["gaze_valid_pct"] = round(float(resumen["Cobertura_válida_pct"]), 1)

    # ---- 4. Combinación solo cuando existen señales reales (SIN inventar fallbacks) ----
    def blend_real(arrays, weights):
        valid_pairs = [(a, w) for a, w in zip(arrays, weights) if a is not None]
        if not valid_pairs:
            return None
        w_sum = sum(w for _, w in valid_pairs)
        out = np.zeros(n_pts, dtype=np.float64)
        for a, w in valid_pairs:
            out += a * (w / w_sum)
        return np.clip(out, 0.0, 100.0)

    arousal_s = blend_real([gsr_arousal, eye_arousal], [0.70, 0.30])
    engagement_s = blend_real([eeg_eng], [1.0])
    workload_s = blend_real([eeg_wkl, eye_wkl], [0.65, 0.35])
    memorization_s = blend_real([eeg_mem], [1.0])
    valence_s = np.clip(eeg_val, -100.0, 100.0) if eeg_val is not None else None

    impact_score = None
    if arousal_s is not None and len(arousal_s):
        a_diff = np.maximum(0.0, arousal_s - np.median(arousal_s))
        impact_score = round(
            float(np.clip(np.mean(a_diff) * 2.2 + float(np.max(a_diff)) * 1.0, 0.0, 100.0)), 1
        )

    resumen_metrics = {
        "arousal": round(float(np.mean(arousal_s)), 1) if arousal_s is not None else None,
        "valence": round(float(np.mean(valence_s)), 1) if valence_s is not None else None,
        "engagement": round(float(np.mean(engagement_s)), 1) if engagement_s is not None else None,
        "workload": round(float(np.mean(workload_s)), 1) if workload_s is not None else None,
        "memorization": round(float(np.mean(memorization_s)), 1) if memorization_s is not None else None,
        "impact": impact_score,
        "fuentes": fuentes or ["Sin sensores fisiológicos en este bloque"],
        "es_exploratorio": True,
        "aviso_cientifico": (
            "Índices normalizados intra-bloque de carácter exploratorio (no constituyen biomarcadores "
            "clínicos validados). Para inferencia científica, utiliza las métricas fisiológicas objetivas "
            "(potencia espectral por banda, FAA con electrodos reales, SCL/SCR de EDA, HR/IBI y pupilometría)."
        ),
    }

    # ---- 5. Agregación por AOI (solo modalidades realmente disponibles) ----
    por_aoi = []
    if g is not None and not g.empty and a_df is not None and not a_df.empty:
        s_g = g["s"].to_numpy(dtype=np.float64)
        g_ar = np.interp(s_g, t_grid, arousal_s) if arousal_s is not None else None
        g_va = np.interp(s_g, t_grid, valence_s) if valence_s is not None else None
        g_en = np.interp(s_g, t_grid, engagement_s) if engagement_s is not None else None
        g_wk = np.interp(s_g, t_grid, workload_s) if workload_s is not None else None
        g_me = np.interp(s_g, t_grid, memorization_s) if memorization_s is not None else None
        for row in a_df.itertuples(index=False):
            en = g["Área"].eq(row.Área).to_numpy()
            if en.any():
                por_aoi.append({
                    "Área": str(row.Área),
                    "Mirada_s": round(float(row.Mirada_s), 2),
                    "Arousal": round(float(np.mean(g_ar[en])), 1) if g_ar is not None else None,
                    "Valence": round(float(np.mean(g_va[en])), 1) if g_va is not None else None,
                    "Engagement": round(float(np.mean(g_en[en])), 1) if g_en is not None else None,
                    "Workload": round(float(np.mean(g_wk[en])), 1) if g_wk is not None else None,
                    "Memorization": round(float(np.mean(g_me[en])), 1) if g_me is not None else None,
                })

    return {
        "resumen": resumen_metrics,
        "metricas_objetivas": metricas_objetivas,
        "temporal": {
            "s": [round(float(v), 2) for v in t_grid],
            "arousal": [round(float(v), 1) for v in arousal_s] if arousal_s is not None else [],
            "valence": [round(float(v), 1) for v in valence_s] if valence_s is not None else [],
            "engagement": [round(float(v), 1) for v in engagement_s] if engagement_s is not None else [],
            "workload": [round(float(v), 1) for v in workload_s] if workload_s is not None else [],
            "memorization": [round(float(v), 1) for v in memorization_s] if memorization_s is not None else [],
        },
        "por_aoi": por_aoi,
    }

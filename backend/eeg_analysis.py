"""Pipeline científico de EEG para BELAP (Preprocesamiento, Calidad, PSD y ERP N200/P300).

Soporta oficialmente:
- Bitbrain Diadem (12 canales secos 10-10: AF7, Fp1, Fp2, AF8, F3, F4, P3, P4, PO7, O1, O2, PO8)
- Bitbrain Versatile EEG (32 canales 10-10: Fp1..O2)
- Cualquier archivo .xdf / .xdfz con stream EEG estándar LSL.

Mejoras de rigor científico:
- Reflection padding en filtrado pasa-banda/notch para evitar artefactos de borde.
- Detección automática de canales malos (planos/saturados/ruidosos) excluidos ANTES de CAR.
- Detección de segmentos temporales contaminados por artefactos.
- ROIs ERP adaptados por montaje (sin mezclar prefrontales Fp1/Fp2 en P300 de Diadem).
- Asimetría Alpha Frontal (FAA) exclusivamente sobre pares bilaterales reales (F4/F3, Fp2/Fp1, AF8/AF7).
- PSD global y PSD comparativo por condición / evento experimental.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd

from .edf_io import read_edf_as_xdf
from .hardware import BITBRAIN_12_CH, BITBRAIN_32_CH
from .xdf_io import read_xdf

BANDAS_EEG = [
    ("Delta", 0.5, 4.0),
    ("Theta", 4.0, 8.0),
    ("Alpha", 8.0, 13.0),
    ("Beta", 13.0, 30.0),
]

# ROIs preferentes para montajes con línea media (32 ch) y fallback anatómico para Diadem (12 ch)
ROI_N200_MIDLINE = ["Fz", "FC1", "FC2", "Cz"]
ROI_P300_MIDLINE = ["Cz", "CP1", "CP2", "Pz"]
ROI_N200_DIADEM = ["F3", "F4"]
ROI_P300_DIADEM = ["P3", "P4", "PO7", "PO8"]

FAA_PAIRS = [("F4", "F3"), ("Fp2", "Fp1"), ("AF8", "AF7")]

# Coordenadas 2D normalizadas (sistema 10-10, radio cabeza = 1.0, nariz en y = +1.0)
ELECTRODE_2D_COORDS: dict[str, tuple[float, float]] = {
    "Fp1": (-0.31, 0.90), "Fpz": (0.00, 0.95), "Fp2": (0.31, 0.90),
    "AF7": (-0.59, 0.74), "AF3": (-0.34, 0.72), "AFz": (0.00, 0.74), "AF4": (0.34, 0.72), "AF8": (0.59, 0.74),
    "F7": (-0.81, 0.53), "F5": (-0.62, 0.51), "F3": (-0.42, 0.48), "F1": (-0.21, 0.48), "Fz": (0.00, 0.49),
    "F2": (0.21, 0.48), "F4": (0.42, 0.48), "F6": (0.62, 0.51), "F8": (0.81, 0.53),
    "FC5": (-0.68, 0.27), "FC3": (-0.47, 0.25), "FC1": (-0.24, 0.24), "FCz": (0.00, 0.24),
    "FC2": (0.24, 0.24), "FC4": (0.47, 0.25), "FC6": (0.68, 0.27),
    "T7": (-0.95, 0.00), "C5": (-0.71, 0.00), "C3": (-0.48, 0.00), "C1": (-0.24, 0.00), "Cz": (0.00, 0.00),
    "C2": (0.24, 0.00), "C4": (0.48, 0.00), "C6": (0.71, 0.00), "T8": (0.95, 0.00),
    "CP5": (-0.68, -0.27), "CP3": (-0.47, -0.25), "CP1": (-0.24, -0.24), "CPz": (0.00, -0.24),
    "CP2": (0.24, -0.24), "CP4": (0.47, -0.25), "CP6": (0.68, -0.27),
    "P7": (-0.81, -0.53), "P5": (-0.62, -0.51), "P3": (-0.42, -0.48), "P1": (-0.21, -0.48), "Pz": (0.00, -0.49),
    "P2": (0.21, -0.48), "P4": (0.42, -0.48), "P6": (0.62, -0.51), "P8": (0.81, -0.53),
    "PO7": (-0.59, -0.74), "PO3": (-0.34, -0.72), "POz": (0.00, -0.74), "PO4": (0.34, -0.72), "PO8": (0.59, -0.74),
    "O1": (-0.31, -0.90), "Oz": (0.00, -0.95), "O2": (0.31, -0.90),
}

def _classify_lobe(ch_name: str) -> str:
    c = ch_name.strip().upper()
    if c.startswith(("FP", "AF", "F")) and not c.startswith("FC"):
        return "Frontal"
    if c.startswith(("FC", "C", "T")) and not c.startswith("CP"):
        return "Central / Temporal"
    if c.startswith(("CP", "P")) and not c.startswith("PO"):
        return "Parietal"
    if c.startswith(("PO", "O")):
        return "Occipital"
    return "Otro"


def _compute_advanced_neuro_views(
    data_r: np.ndarray,
    sfreq: float,
    channels: list[str],
    good_idx: list[int],
    bandas_por_canal: list[dict],
    eventos: list[dict] | None = None,
) -> dict:
    """Calcula visualizaciones cerebrales avanzadas: Espectrograma STFT, Evolución de Bandas,
    Carga Cognitiva/Relajación, Mapa Topográfico 2D y Diferencial (Estímulo−Baseline),
    ERD/ERS ligado a eventos, Perfil por Lóbulos y Matriz de Conectividad Inter-Canal."""
    n_ch, n_t = data_r.shape
    g_idx = good_idx if good_idx else list(range(n_ch))

    # 1. Espectrograma Tiempo-Frecuencia (STFT) + Evolución temporal de bandas (%)
    n_win = min(n_t, max(32, int(round(2.0 * sfreq))))
    max_frames = 120
    raw_step = max(8, int(round(0.25 * sfreq)))
    if n_t > n_win:
        step = max(raw_step, int(np.ceil((n_t - n_win) / max_frames)))
    else:
        step = max(8, n_win // 2)

    hann = np.hanning(n_win)
    scale = 1.0 / (sfreq * float(np.sum(hann ** 2)))
    freqs_all = np.fft.rfftfreq(n_win, d=1.0 / sfreq)
    f_mask = (freqs_all >= 0.5) & (freqs_all <= 30.0)
    f_stft = freqs_all[f_mask]

    # Agrupación por regiones para espectrograma seleccionable
    lobe_indices: dict[str, list[int]] = {"Global": g_idx}
    for ci in g_idx:
        lb = _classify_lobe(channels[ci])
        lobe_indices.setdefault(lb, []).append(ci)

    stft_times: list[float] = []
    stft_z_by_region: dict[str, list[list[float]]] = {k: [] for k in lobe_indices}
    band_evo: dict[str, list[float]] = {b[0]: [] for b in BANDAS_EEG}
    cog_load_series: list[float] = []
    relax_series: list[float] = []

    frontal_idx = lobe_indices.get("Frontal") or g_idx
    parietal_idx = lobe_indices.get("Parietal") or lobe_indices.get("Occipital") or g_idx

    if n_t >= n_win and len(f_stft):
        m_th = (f_stft >= 4.0) & (f_stft < 8.0)
        m_al = (f_stft >= 8.0) & (f_stft < 13.0)
        m_be = (f_stft >= 13.0) & (f_stft < 30.0)
        starts = list(range(0, n_t - n_win + 1, step))
        for st in starts:
            seg = data_r[:, st : st + n_win]
            seg = seg - np.mean(seg, axis=1, keepdims=True)
            fft_v = np.fft.rfft(seg * hann[None, :], axis=1)
            p = (np.abs(fft_v) ** 2) * scale
            if len(freqs_all) > 2:
                p[:, 1:-1] *= 2.0
            p_sub = p[:, f_mask]
            stft_times.append(round((st + n_win * 0.5) / sfreq, 2))

            for reg, idxs in lobe_indices.items():
                reg_p = np.mean(p_sub[idxs], axis=0)
                reg_db = 10.0 * np.log10(np.maximum(reg_p, 1e-6))
                stft_z_by_region[reg].append([round(float(v), 2) for v in reg_db])

            glob_p = np.mean(p_sub[g_idx], axis=0)
            tot_p = float(np.sum(glob_p)) or 1e-12
            for bname, f0, f1 in BANDAS_EEG:
                bm = (f_stft >= f0) & (f_stft < f1)
                band_evo[bname].append(round(float(np.sum(glob_p[bm]) / tot_p * 100.0), 2) if bm.any() else 0.0)

            # Carga cognitiva (Theta Frontal / Alpha Parietal) y Relajación (Alpha / Beta)
            fr_p = np.mean(p_sub[frontal_idx], axis=0)
            pa_p = np.mean(p_sub[parietal_idx], axis=0)
            th_fr = float(np.sum(fr_p[m_th])) if m_th.any() else 0.0
            al_pa = float(np.sum(pa_p[m_al])) if m_al.any() else 1e-6
            al_gl = float(np.sum(glob_p[m_al])) if m_al.any() else 0.0
            be_gl = float(np.sum(glob_p[m_be])) if m_be.any() else 1e-6
            cog_load_series.append(round(th_fr / max(al_pa, 1e-6), 3))
            relax_series.append(round(al_gl / max(be_gl, 1e-6), 3))

        # Transponer matrices a [n_freqs][n_times] para Plotly Heatmap
        stft_z_t = {}
        for reg, rows_t in stft_z_by_region.items():
            arr = np.asarray(rows_t, dtype=np.float64).T
            stft_z_t[reg] = [[round(float(v), 2) for v in r] for r in arr]
    else:
        stft_z_t = {"Global": []}

    # 2. Mapa Topográfico 2D (interpolación IDW sobre grilla 35x35 dentro de círculo unitario)
    ch_coord_map = {k.lower(): v for k, v in ELECTRODE_2D_COORDS.items()}
    topo_electrodes = []
    for row in bandas_por_canal:
        cname = row["Canal"]
        xy = ch_coord_map.get(cname.lower())
        if xy is None:
            continue
        alpha_v = float(row.get("Alpha_rel_pct", 0.0))
        theta_v = float(row.get("Theta_rel_pct", 0.0))
        beta_v = float(row.get("Beta_rel_pct", 0.0))
        eng_v = round(beta_v / max(alpha_v + theta_v, 1e-3), 3)
        topo_electrodes.append({
            "label": cname,
            "x": xy[0],
            "y": xy[1],
            "Delta": float(row.get("Delta_rel_pct", 0.0)),
            "Theta": theta_v,
            "Alpha": alpha_v,
            "Beta": beta_v,
            "Engagement": eng_v,
            "status": row.get("Estado", "OK"),
        })

    grid_n = 35
    gx = np.linspace(-1.02, 1.02, grid_n)
    gy = np.linspace(-1.02, 1.02, grid_n)
    GX, GY = np.meshgrid(gx, gy)
    inside = (GX ** 2 + GY ** 2) <= 1.02
    topo_grids: dict[str, list[list[float | None]]] = {}
    if len(topo_electrodes) >= 3:
        ex = np.array([e["x"] for e in topo_electrodes], dtype=np.float64)
        ey = np.array([e["y"] for e in topo_electrodes], dtype=np.float64)
        # Distancia cuadrática suavizada (IDW p=2.5 con regularización)
        dx = GX[:, :, None] - ex[None, None, :]
        dy = GY[:, :, None] - ey[None, None, :]
        dist2 = dx * dx + dy * dy + 0.018
        w = 1.0 / (dist2 ** 1.35)
        w_sum = np.sum(w, axis=2)
        for metric in ("Delta", "Theta", "Alpha", "Beta", "Engagement"):
            vals = np.array([e[metric] for e in topo_electrodes], dtype=np.float64)
            z = np.sum(w * vals[None, None, :], axis=2) / w_sum
            topo_grids[metric] = [
                [round(float(z[yi, xi]), 2) if inside[yi, xi] else None for xi in range(grid_n)]
                for yi in range(grid_n)
            ]

    # 3. Perfil Espectral por Lóbulos (Radar)
    lobe_rows = {}
    for row in bandas_por_canal:
        lb = _classify_lobe(row["Canal"])
        lobe_rows.setdefault(lb, []).append(row)
    lobe_profile = []
    for lb in ("Frontal", "Central / Temporal", "Parietal", "Occipital", "Otro"):
        rlist = lobe_rows.get(lb)
        if not rlist:
            continue
        lobe_profile.append({
            "lobe": lb,
            "channels": [r["Canal"] for r in rlist],
            "Delta": round(float(np.mean([r["Delta_rel_pct"] for r in rlist])), 2),
            "Theta": round(float(np.mean([r["Theta_rel_pct"] for r in rlist])), 2),
            "Alpha": round(float(np.mean([r["Alpha_rel_pct"] for r in rlist])), 2),
            "Beta": round(float(np.mean([r["Beta_rel_pct"] for r in rlist])), 2),
        })

    # 4. Matriz de Conectividad Funcional (Correlación Pearson: Global, Alpha 8-13 Hz, Theta 4-8 Hz)
    def _corr_matrix(sig: np.ndarray) -> list[list[float]]:
        if sig.shape[0] < 2 or sig.shape[1] < 16:
            return []
        std = np.std(sig, axis=1)
        safe = sig.copy()
        zero_m = std < 1e-12
        if np.any(zero_m):
            safe[zero_m] = 0.0
        c = np.corrcoef(safe)
        c = np.nan_to_num(c, nan=0.0, posinf=0.0, neginf=0.0)
        np.fill_diagonal(c, 1.0)
        return [[round(float(v), 3) for v in row] for row in c]

    # Submuestreo ligero para conectividad rápida en grabaciones largas
    n_conn = min(n_t, int(round(60.0 * sfreq)))
    seg_conn = data_r[:, :n_conn]
    conn_global = _corr_matrix(seg_conn)
    conn_alpha = _corr_matrix(_zero_phase_bandpass_notch(seg_conn, sfreq, 8.0, 13.0, 0.0))
    conn_theta = _corr_matrix(_zero_phase_bandpass_notch(seg_conn, sfreq, 4.0, 8.0, 0.0))

    # 5. Mapa Topográfico Diferencial (Estímulo − Baseline, o 2ª Mitad − 1ª Mitad si no hay marcadores)
    evs = eventos or []
    dur_total_s = n_t / max(sfreq, 1.0)
    base_evs = [e for e in evs if any(k in e["label"].upper() for k in ("WASH", "BASE", "REST", "NEUT"))]
    stim_evs = [e for e in evs if "STIM_START" in e["label"].upper() or "BRAND" in e["label"].upper()]
    diff_label = "2ª Mitad − 1ª Mitad (sin marcador Baseline)"
    seg_a = data_r[:, : max(16, n_t // 2)]
    seg_b = data_r[:, max(16, n_t // 2) :]
    if base_evs and stim_evs:
        b0 = int(round(base_evs[0]["onset_s"] * sfreq))
        b1 = min(n_t, b0 + int(round(6.0 * sfreq)))
        s0 = int(round(stim_evs[0]["onset_s"] * sfreq))
        s1 = min(n_t, s0 + int(round(10.0 * sfreq)))
        if (b1 - b0) >= int(round(1.5 * sfreq)) and (s1 - s0) >= int(round(1.5 * sfreq)):
            seg_a = data_r[:, b0:b1]
            seg_b = data_r[:, s0:s1]
            diff_label = f"Estímulo ({stim_evs[0]['label'][:20]}) − Baseline ({base_evs[0]['label'][:18]})"

    diff_grids: dict[str, list[list[float | None]]] = {}
    diff_elecs: list[dict] = []
    if len(topo_electrodes) >= 3 and seg_a.shape[1] >= 32 and seg_b.shape[1] >= 32:
        fa, pa = _welch_psd(seg_a, sfreq, 0.5, 30.0)
        fb, pb = _welch_psd(seg_b, sfreq, 0.5, 30.0)
        if fa.size and fb.size:
            ch_idx_map = {c.lower(): idx for idx, c in enumerate(channels)}
            pa_rel = pa / np.maximum(np.sum(pa, axis=1, keepdims=True), 1e-12) * 100.0
            pb_rel = pb / np.maximum(np.sum(pb, axis=1, keepdims=True), 1e-12) * 100.0
            for e in topo_electrodes:
                ci = ch_idx_map.get(e["label"].lower())
                if ci is None:
                    continue
                d_row = {"label": e["label"], "x": e["x"], "y": e["y"], "status": e["status"]}
                vals_a = {}
                vals_b = {}
                for bname, f0, f1 in BANDAS_EEG:
                    ma = (fa >= f0) & (fa < f1)
                    mb = (fb >= f0) & (fb < f1)
                    va = float(np.sum(pa_rel[ci, ma])) if ma.any() else 0.0
                    vb = float(np.sum(pb_rel[ci, mb])) if mb.any() else 0.0
                    vals_a[bname] = va
                    vals_b[bname] = vb
                    d_row[bname] = round(vb - va, 2)
                eng_a = vals_a["Beta"] / max(vals_a["Alpha"] + vals_a["Theta"], 1e-3)
                eng_b = vals_b["Beta"] / max(vals_b["Alpha"] + vals_b["Theta"], 1e-3)
                d_row["Engagement"] = round(eng_b - eng_a, 3)
                diff_elecs.append(d_row)

            if len(diff_elecs) >= 3:
                ex_d = np.array([e["x"] for e in diff_elecs], dtype=np.float64)
                ey_d = np.array([e["y"] for e in diff_elecs], dtype=np.float64)
                dx_d = GX[:, :, None] - ex_d[None, None, :]
                dy_d = GY[:, :, None] - ey_d[None, None, :]
                w_d = 1.0 / ((dx_d * dx_d + dy_d * dy_d + 0.018) ** 1.35)
                w_d_sum = np.sum(w_d, axis=2)
                for metric in ("Delta", "Theta", "Alpha", "Beta", "Engagement"):
                    v_d = np.array([e[metric] for e in diff_elecs], dtype=np.float64)
                    z_d = np.sum(w_d * v_d[None, None, :], axis=2) / w_d_sum
                    diff_grids[metric] = [
                        [round(float(z_d[yi, xi]), 2) if inside[yi, xi] else None for xi in range(grid_n)]
                        for yi in range(grid_n)
                    ]

    # 6. ERD / ERS (%) ligado a eventos (Alpha 8-13 Hz y Theta 4-8 Hz, ventana [-1.0 s, +4.0 s])
    erd_times = [round(-1.0 + 0.25 * k, 2) for k in range(21)]  # -1.00 a +4.00 s
    erd_alpha: list[float] = []
    erd_theta: list[float] = []
    erd_event_count = 0
    erd_target_evs = [e for e in evs if any(k in e["label"].upper() for k in ("BRAND", "LOGO", "CTA", "STIM_START"))] or evs
    if erd_target_evs and dur_total_s >= 3.0:
        sig_al = _zero_phase_bandpass_notch(data_r[g_idx], sfreq, 8.0, 13.0, 0.0) ** 2
        sig_th = _zero_phase_bandpass_notch(data_r[g_idx], sfreq, 4.0, 8.0, 0.0) ** 2
        env_al = np.mean(sig_al, axis=0)
        env_th = np.mean(sig_th, axis=0)
        ep_al = []
        ep_th = []
        win_half = max(4, int(round(0.25 * sfreq)))
        for ev in erd_target_evs[:30]:
            c_idx = int(round(ev["onset_s"] * sfreq))
            b_start = c_idx - int(round(1.0 * sfreq))
            b_end = c_idx
            e_end = c_idx + int(round(4.0 * sfreq))
            if b_start < 0 or e_end >= n_t:
                continue
            ref_al = float(np.mean(env_al[b_start:b_end])) or 1e-9
            ref_th = float(np.mean(env_th[b_start:b_end])) or 1e-9
            row_a = []
            row_t = []
            for dt_s in erd_times:
                ci = c_idx + int(round(dt_s * sfreq))
                i0 = max(0, ci - win_half)
                i1 = min(n_t, ci + win_half)
                val_a = float(np.mean(env_al[i0:i1]))
                val_t = float(np.mean(env_th[i0:i1]))
                row_a.append((val_a - ref_al) / ref_al * 100.0)
                row_t.append((val_t - ref_th) / ref_th * 100.0)
            ep_al.append(row_a)
            ep_th.append(row_t)
        if ep_al:
            erd_event_count = len(ep_al)
            erd_alpha = [round(float(v), 2) for v in np.mean(np.asarray(ep_al), axis=0)]
            erd_theta = [round(float(v), 2) for v in np.mean(np.asarray(ep_th), axis=0)]

    return {
        "spectrogram": {
            "times_s": stft_times,
            "freqs_hz": [round(float(f), 2) for f in f_stft],
            "regions": list(stft_z_t.keys()),
            "z_db": stft_z_t,
        },
        "band_evolution": {
            "times_s": stft_times,
            "series": band_evo,
            "cognitive_load": cog_load_series,
            "relaxation_ratio": relax_series,
        },
        "topomap": {
            "gx": [round(float(v), 3) for v in gx],
            "gy": [round(float(v), 3) for v in gy],
            "electrodes": topo_electrodes,
            "grids": topo_grids,
        },
        "diff_topomap": {
            "label": diff_label,
            "gx": [round(float(v), 3) for v in gx],
            "gy": [round(float(v), 3) for v in gy],
            "electrodes": diff_elecs,
            "grids": diff_grids,
        },
        "erd_ers": {
            "times_s": erd_times,
            "alpha_pct": erd_alpha,
            "theta_pct": erd_theta,
            "n_events": erd_event_count,
        },
        "lobe_profile": lobe_profile,
        "connectivity": {
            "channels": channels,
            "global": conn_global,
            "alpha": conn_alpha,
            "theta": conn_theta,
        },
    }


def _zero_phase_bandpass_notch(
    data_ch_t: np.ndarray,
    sfreq: float,
    l_freq: float = 0.1,
    h_freq: float = 30.0,
    notch_hz: float = 60.0,
) -> np.ndarray:
    """Filtro pasa-banda + notch de fase cero mediante FFT con reflection padding anti-borde."""
    n_ch, n_t = data_ch_t.shape
    if n_t < 16 or sfreq <= 0:
        return data_ch_t.copy()

    x0 = np.nan_to_num(data_ch_t - np.nanmean(data_ch_t, axis=1, keepdims=True), nan=0.0)
    pad = min(n_t - 1, max(16, int(round(min(2.0 * sfreq, n_t * 0.25)))))
    x = np.pad(x0, ((0, 0), (pad, pad)), mode="reflect")
    n_pad = x.shape[1]

    freqs = np.fft.rfftfreq(n_pad, d=1.0 / sfreq)
    spec = np.fft.rfft(x, axis=1)

    gain = np.ones_like(freqs)
    if l_freq > 0:
        with np.errstate(divide="ignore", invalid="ignore"):
            hp = 1.0 / (1.0 + (l_freq / np.maximum(freqs, 1e-9)) ** 8)
        hp[freqs == 0] = 0.0
        gain *= hp
    if h_freq > 0 and h_freq < sfreq * 0.5:
        lp = 1.0 / (1.0 + (freqs / h_freq) ** 8)
        gain *= lp
    if notch_hz and 45.0 <= notch_hz <= 65.0 and notch_hz < sfreq * 0.5:
        bw = 1.5
        notch = 1.0 - np.exp(-0.5 * ((freqs - notch_hz) / bw) ** 2)
        gain *= notch

    spec *= gain[None, :]
    filtered = np.fft.irfft(spec, n=n_pad, axis=1)
    return filtered[:, pad : pad + n_t]


def _resample_linear(data_ch_t: np.ndarray, sfreq_in: float, sfreq_out: float) -> tuple[np.ndarray, float]:
    if sfreq_out <= 0 or abs(sfreq_in - sfreq_out) < 0.5 or data_ch_t.shape[1] < 8:
        return data_ch_t, sfreq_in
    n_in = data_ch_t.shape[1]
    dur = (n_in - 1) / sfreq_in
    n_out = max(8, int(round(dur * sfreq_out)) + 1)
    t_in = np.linspace(0.0, dur, n_in)
    t_out = np.linspace(0.0, dur, n_out)
    out = np.empty((data_ch_t.shape[0], n_out), dtype=np.float64)
    for ci in range(data_ch_t.shape[0]):
        out[ci] = np.interp(t_out, t_in, data_ch_t[ci])
    return out, float(sfreq_out)


def _welch_psd(data_ch_t: np.ndarray, sfreq: float, fmin: float = 0.5, fmax: float = 30.0):
    """Calcula PSD Welch (ventana Hann de 2 s, 50% solapamiento) en uV²/Hz."""
    n_ch, n_t = data_ch_t.shape
    n_win = min(n_t, max(32, int(round(2.0 * sfreq))))
    step = max(8, n_win // 2)
    hann = np.hanning(n_win)
    scale = 1.0 / (sfreq * float(np.sum(hann ** 2)))
    freqs = np.fft.rfftfreq(n_win, d=1.0 / sfreq)

    acc = np.zeros((n_ch, len(freqs)), dtype=np.float64)
    n_seg = 0
    for start in range(0, n_t - n_win + 1, step):
        seg = data_ch_t[:, start : start + n_win]
        seg = seg - np.mean(seg, axis=1, keepdims=True)
        fft_v = np.fft.rfft(seg * hann[None, :], axis=1)
        p = (np.abs(fft_v) ** 2) * scale
        if len(freqs) > 2:
            p[:, 1:-1] *= 2.0
        acc += p
        n_seg += 1

    if n_seg == 0:
        return np.array([]), np.empty((n_ch, 0))
    psd = acc / n_seg
    mask = (freqs >= fmin) & (freqs <= min(fmax, sfreq * 0.49))
    return freqs[mask], psd[:, mask]


def detectar_canales_y_segmentos_malos(
    data_ch_t: np.ndarray,
    channels: list[str],
    sfreq: float,
    amp_thresh_uv: float = 200.0,
) -> dict:
    """Identifica canales planos/saturados (para excluirlos de CAR) y ventanas contaminadas."""
    n_ch, n_t = data_ch_t.shape
    bad_idx = []
    ch_quality = []
    for ci, ch in enumerate(channels):
        sig = data_ch_t[ci]
        finite_ratio = float(np.isfinite(sig).mean()) if len(sig) else 0.0
        clean = sig[np.isfinite(sig)]
        rms = float(np.std(clean)) if len(clean) >= 4 else 0.0
        ptp = float(np.ptp(clean)) if len(clean) >= 4 else 0.0
        if finite_ratio < 0.95 or rms < 0.25:
            status, reason = "bad", "Señal plana / sin contacto"
            bad_idx.append(ci)
        elif rms > 280.0:
            status, reason = "bad", "Saturación / ruido extremo"
            bad_idx.append(ci)
        elif rms > 110.0:
            status, reason = "warn", "Ruido elevado"
        else:
            status, reason = "ok", "Válido"
        ch_quality.append({
            "Canal": ch,
            "RMS_uV": round(rms, 2),
            "Pico_a_Pico_uV": round(ptp, 1),
            "Estado": status,
            "Observacion": reason,
        })

    # Detección de segmentos contaminados en ventanas de 1 s sobre canales buenos
    good_idx = [i for i in range(n_ch) if i not in bad_idx] or list(range(n_ch))
    win = max(16, int(round(sfreq)))
    n_wins = max(1, n_t // win)
    bad_segments = []
    for w in range(n_wins):
        a, b = w * win, min(n_t, (w + 1) * win)
        seg = data_ch_t[good_idx, a:b]
        if seg.size == 0:
            continue
        max_amp = float(np.nanmax(np.abs(seg)))
        if max_amp > amp_thresh_uv:
            bad_segments.append({
                "t_ini_s": round(a / sfreq, 2),
                "t_fin_s": round(b / sfreq, 2),
                "max_uV": round(max_amp, 1),
            })

    pct_bad = round(100.0 * len(bad_segments) / n_wins, 1) if n_wins else 0.0
    return {
        "bad_indices": bad_idx,
        "bad_channels": [channels[i] for i in bad_idx],
        "good_indices": good_idx,
        "channel_quality": ch_quality,
        "bad_segments": bad_segments[:60],
        "bad_segments_count": len(bad_segments),
        "total_segments_1s": n_wins,
        "artifact_segments_pct": pct_bad,
    }


def _calcular_faa(channels: list[str], freqs: np.ndarray, psd_abs: np.ndarray) -> dict | None:
    """Calcula Asimetría Alpha Frontal ln(P_alpha_der) - ln(P_alpha_izq) usando pares reales."""
    if not len(freqs) or psd_abs.size == 0:
        return None
    m_alpha = (freqs >= 8.0) & (freqs < 13.0)
    if not m_alpha.any():
        return None
    ch_map = {c.lower(): i for i, c in enumerate(channels)}
    for right, left in FAA_PAIRS:
        ir = ch_map.get(right.lower())
        il = ch_map.get(left.lower())
        if ir is not None and il is not None:
            pr = float(np.mean(psd_abs[ir, m_alpha]))
            pl = float(np.mean(psd_abs[il, m_alpha]))
            if pr > 0 and pl > 0:
                return {
                    "pair": f"{right}-{left}",
                    "faa_log": round(float(np.log(pr) - np.log(pl)), 4),
                    "alpha_right_uV2_Hz": round(pr, 4),
                    "alpha_left_uV2_Hz": round(pl, 4),
                }
    return None


def extraer_eeg_y_eventos_xdf(xdf_path: str | Path) -> dict:
    """Extrae el stream EEG (limpiando canales '33'/misc), marcadores y pupila desde XDF o EDF/EDF+."""
    p = Path(xdf_path)
    if p.suffix.lower() == ".edf":
        xdf = read_edf_as_xdf(p)
    else:
        xdf = read_xdf(p, synchronize_clocks=True)
    eeg_stream = None
    for st in xdf["streams"]:
        n_low = (st["info"]["name"] or "").lower()
        t_low = (st["info"]["type"] or "").lower()
        if st["info"]["channel_format"] != "string" and st["sample_count"] >= 16:
            if "eeg" in n_low or "eeg" in t_low:
                eeg_stream = st
                break
    if eeg_stream is None:
        raise ValueError("No se encontró ningún stream EEG válido dentro del archivo XDF.")

    ts = eeg_stream["time_stamps"]
    t_start = float(ts[0])
    dur = float(ts[-1] - t_start) if len(ts) >= 2 else 0.0
    sfreq = float(eeg_stream["info"].get("nominal_srate") or 0.0)
    if sfreq <= 0 and len(ts) >= 2:
        diffs = np.diff(ts)
        pos = diffs[diffs > 0]
        sfreq = float(1.0 / np.median(pos)) if len(pos) else 256.0

    raw_mat = eeg_stream["time_series"].T.astype(np.float64)
    raw_labels = list(eeg_stream["info"].get("channel_labels") or [])
    n_raw_ch = raw_mat.shape[0]

    # Asignar montaje oficial Bitbrain 32 o Diadem 12 si el stream no trae etiquetas estándar
    if not raw_labels or all(l.startswith("Ch") for l in raw_labels):
        if n_raw_ch >= 32:
            raw_labels = BITBRAIN_32_CH + [str(i + 1) for i in range(32, n_raw_ch)]
        elif n_raw_ch == 12:
            raw_labels = list(BITBRAIN_12_CH)
        else:
            raw_labels = [f"Ch{i + 1}" for i in range(n_raw_ch)]

    clean_idx, clean_names, dropped = [], [], []
    for i, lbl in enumerate(raw_labels[:n_raw_ch]):
        cl = lbl.replace("eeg_", "").replace("EEG_", "").strip()
        low = cl.lower()
        if any(k in low for k in ("imu", "mask", "seq", "acc", "gyro", "mag")) or cl == "33":
            dropped.append(cl)
        else:
            clean_idx.append(i)
            clean_names.append(cl)

    if not clean_idx:
        raise ValueError("No quedaron canales EEG válidos tras filtrar canales auxiliares.")

    eeg_uv = raw_mat[clean_idx, :].copy()
    max_abs = float(np.nanmax(np.abs(eeg_uv))) if eeg_uv.size else 0.0
    if 0 < max_abs < 0.02:
        eeg_uv *= 1e6

    # Extraer y alinear marcadores desde cualquier stream de eventos/markers del XDF
    eventos = []
    for st in xdf["streams"]:
        sname = (st["info"]["name"] or "").lower()
        stype = (st["info"]["type"] or "").lower()
        if st["info"]["channel_format"] == "string" or stype == "markers" or any(
            k in sname for k in ("marker", "psychopy", "start_stop", "sync", "event")
        ):
            for t_v, row in zip(st["time_stamps"], st["time_series"]):
                onset = float(t_v - t_start)
                if 0.0 <= onset <= dur + 0.05:
                    desc = str(row[0] if isinstance(row, list) and row else row).strip()
                    if desc:
                        eventos.append({"onset_s": round(onset, 4), "label": desc, "stream": st["info"]["name"]})
    eventos.sort(key=lambda e: e["onset_s"])

    # Extraer pupilometría si existe stream pupil
    pupil_info = None
    for st in xdf["streams"]:
        if "pupil" in (st["info"]["name"] or "").lower() and st["info"]["channel_format"] != "string" and st["sample_count"] >= 10:
            p_arr = st["time_series"].astype(np.float64)
            p_ts = st["time_stamps"] - t_start
            p_sr = float(st["info"].get("nominal_srate") or 50.0)
            pad_n = max(1, int(round(0.1 * p_sr)))

            def clean_col(col):
                s = pd.Series(col)
                is_zero = s.eq(0) | s.isna()
                padded = is_zero.rolling(window=2 * pad_n + 1, center=True, min_periods=1).max() > 0
                sc = s.where(~padded, np.nan).interpolate(method="linear").bfill().ffill().to_numpy(dtype=np.float64)
                return _zero_phase_bandpass_notch(sc[None, :], p_sr, l_freq=0.0, h_freq=4.0, notch_hz=0.0)[0]

            p_l = clean_col(p_arr[:, 0])
            p_r = clean_col(p_arr[:, 1]) if p_arr.shape[1] >= 2 else p_l
            p_m = 0.5 * (p_l + p_r)
            pupil_info = {
                "samples": int(len(p_m)),
                "srate": p_sr,
                "mean_mm": round(float(np.nanmean(p_m)), 3),
                "std_mm": round(float(np.nanstd(p_m)), 3),
                "t": [round(float(v), 3) for v in p_ts[::max(1, len(p_ts) // 800)]],
                "mean_series": [round(float(v), 3) for v in p_m[::max(1, len(p_m) // 800)]],
            }
            break

    montaje_detectado = (
        "Bitbrain Versatile 32 canales (10-10)"
        if len(clean_names) >= 28
        else ("Bitbrain Diadem 12 canales (10-10)" if len(clean_names) == 12 else f"EEG {len(clean_names)} canales")
    )

    return {
        "file_name": Path(xdf_path).name,
        "stream_name": eeg_stream["info"]["name"],
        "montaje": montaje_detectado,
        "sfreq_raw": sfreq,
        "t_start": t_start,
        "duration_s": round(dur, 3),
        "channels": clean_names,
        "dropped_channels": dropped,
        "eeg_uv": eeg_uv,
        "eventos": eventos,
        "pupil": pupil_info,
    }


def ejecutar_pipeline_eeg(
    xdf_path: str | Path,
    l_freq: float = 0.1,
    h_freq: float = 30.0,
    notch_hz: float = 60.0,
    resample_hz: float = 128.0,
    avg_ref: bool = True,
    erp_patterns: list[str] | None = None,
    erp_reject_uv: float = 100.0,
) -> dict:
    """Ejecuta el pipeline completo: Filtrado -> Detección calidad -> CAR limpio -> PSD (Global + Condición) -> ERP N200/P300."""
    ext = extraer_eeg_y_eventos_xdf(xdf_path)
    data = ext["eeg_uv"]
    sfreq = ext["sfreq_raw"]
    channels = ext["channels"]

    # 1. Filtrado pasa-banda + notch con reflection padding + remuestreo
    data_f = _zero_phase_bandpass_notch(data, sfreq, l_freq=l_freq, h_freq=h_freq, notch_hz=notch_hz)
    data_r, sfreq_eff = _resample_linear(data_f, sfreq, resample_hz if resample_hz > 0 else sfreq)

    # 2. Detección de canales malos y segmentos contaminados ANTES de CAR
    calidad = detectar_canales_y_segmentos_malos(
        data_r, channels, sfreq_eff, amp_thresh_uv=max(150.0, erp_reject_uv * 2.0)
    )
    good_idx = calidad["good_indices"]

    # 3. Referencia promedio (CAR) calculada únicamente con canales válidos
    if avg_ref and len(good_idx) >= 2:
        car_ref = np.mean(data_r[good_idx, :], axis=0, keepdims=True)
        data_r = data_r - car_ref

    # 4. PSD Absoluto (uV^2/Hz) y Relativo (%)
    freqs, psd_abs = _welch_psd(data_r, sfreq_eff, fmin=0.5, fmax=min(30.0, h_freq))
    psd_sum = np.sum(psd_abs, axis=1, keepdims=True)
    psd_rel = np.where(psd_sum > 0, (psd_abs / np.maximum(psd_sum, 1e-12)) * 100.0, 0.0)

    faa_info = _calcular_faa(channels, freqs, psd_abs)

    bandas_por_canal = []
    for ci, ch in enumerate(channels):
        row = {
            "Canal": ch,
            "Estado": calidad["channel_quality"][ci]["Estado"],
            "RMS_uV": round(float(np.std(data_r[ci])), 2),
        }
        for bname, f0, f1 in BANDAS_EEG:
            m = (freqs >= f0) & (freqs < f1)
            row[f"{bname}_abs"] = round(float(np.mean(psd_abs[ci, m])), 3) if m.any() else 0.0
            row[f"{bname}_rel_pct"] = round(float(np.sum(psd_rel[ci, m])), 2) if m.any() else 0.0
        bandas_por_canal.append(row)

    # 5. Patrones de eventos (ERP y PSD por condición)
    eventos = ext["eventos"]
    unique_labels = sorted({e["label"] for e in eventos})
    if not erp_patterns:
        counts = {}
        for e in eventos:
            if e["label"] in ("REC_START", "REC_STOP"):
                continue
            counts[e["label"]] = counts.get(e["label"], 0) + 1
        erp_patterns = [k for k, _ in sorted(counts.items(), key=lambda x: -x[1])[:6]]

    # 5b. PSD por condición (ventana [0, +2.0 s] post-marcador en canales válidos)
    psd_by_condition = []
    win_cond_n = int(round(2.0 * sfreq_eff))
    for pat in erp_patterns:
        pat_clean = str(pat).strip()
        if not pat_clean:
            continue
        matched = [e for e in eventos if pat_clean.lower() in e["label"].lower()]
        segs = []
        for ev in matched:
            a = int(round(ev["onset_s"] * sfreq_eff))
            b = a + win_cond_n
            if a >= 0 and b <= data_r.shape[1] and (b - a) >= 32:
                segs.append(data_r[good_idx, a:b])
        if not segs:
            continue
        cond_psds = []
        f_c = np.array([])
        for sg in segs:
            f_c, p_c = _welch_psd(sg, sfreq_eff, fmin=0.5, fmax=min(30.0, h_freq))
            if p_c.size:
                cond_psds.append(np.mean(p_c, axis=0))
        if not cond_psds or not len(f_c):
            continue
        mean_p = np.mean(np.stack(cond_psds, axis=0), axis=0)
        tot_p = float(np.sum(mean_p)) or 1e-12
        row_c = {"Condicion": pat_clean, "Ventanas": len(cond_psds)}
        for bname, f0, f1 in BANDAS_EEG:
            m = (f_c >= f0) & (f_c < f1)
            row_c[f"{bname}_rel_pct"] = round(float(np.sum(mean_p[m]) / tot_p * 100.0), 2) if m.any() else 0.0
            row_c[f"{bname}_abs"] = round(float(np.mean(mean_p[m])), 3) if m.any() else 0.0
        psd_by_condition.append(row_c)

    # 6. ERP (N200 y P300) con selección anatómica segura por montaje
    n_pre = int(round(0.2 * sfreq_eff))
    n_post = int(round(0.8 * sfreq_eff))
    n_ep = n_pre + n_post + 1
    times_ms = np.linspace(-200.0, 800.0, n_ep)

    ch_low_map = {c.lower(): i for i, c in enumerate(channels)}

    def pick_roi_anatomical(midline_list, diadem_list):
        mid = [ch_low_map[c.lower()] for c in midline_list if c.lower() in ch_low_map and ch_low_map[c.lower()] in good_idx]
        if mid:
            return mid, False
        dia = [ch_low_map[c.lower()] for c in diadem_list if c.lower() in ch_low_map and ch_low_map[c.lower()] in good_idx]
        if dia:
            return dia, True
        return good_idx[: min(4, len(good_idx))], True

    idx_n2, n2_no_mid = pick_roi_anatomical(ROI_N200_MIDLINE, ROI_N200_DIADEM)
    idx_p3, p3_no_mid = pick_roi_anatomical(ROI_P300_MIDLINE, ROI_P300_DIADEM)
    roi_n2_names = [channels[i] for i in idx_n2]
    roi_p3_names = [channels[i] for i in idx_p3]
    roi_warning = (
        "Este montaje (ej. Bitbrain Diadem 12 ch) no dispone de electrodos de línea media (Fz, Cz, Pz); "
        f"se usaron electrodos laterales anatómicamente equivalentes (N200: {', '.join(roi_n2_names)}; "
        f"P300: {', '.join(roi_p3_names)})."
        if (n2_no_mid or p3_no_mid)
        else ""
    )

    m_n2 = (times_ms >= 200.0) & (times_ms <= 350.0)
    m_p3 = (times_ms >= 300.0) & (times_ms <= 600.0)
    m_lpp = (times_ms >= 400.0) & (times_ms <= 800.0)

    erp_conditions = []
    for pat in erp_patterns:
        pat_clean = str(pat).strip()
        if not pat_clean:
            continue
        matched = [e for e in eventos if pat_clean.lower() in e["label"].lower()]
        epochs = []
        rejected = 0
        for ev in matched:
            center = int(round(ev["onset_s"] * sfreq_eff))
            a, b = center - n_pre, center + n_post + 1
            if a < 0 or b > data_r.shape[1]:
                continue
            ep = data_r[:, a:b].copy()
            ep -= np.mean(ep[:, : n_pre + 1], axis=1, keepdims=True)
            # Evaluar rechazo solo sobre canales buenos
            if erp_reject_uv > 0 and float(np.max(np.abs(ep[good_idx, :]))) > erp_reject_uv:
                rejected += 1
                continue
            epochs.append(ep)

        if not epochs:
            continue
        evoked = np.mean(np.stack(epochs, axis=0), axis=0)
        curve_n2 = np.mean(evoked[idx_n2, :], axis=0)
        curve_p3 = np.mean(evoked[idx_p3, :], axis=0)

        n2_seg = curve_n2[m_n2]
        p3_seg = curve_p3[m_p3]
        lpp_seg = curve_p3[m_lpp]
        n2_lat = float(times_ms[m_n2][int(np.argmin(n2_seg))])
        p3_lat = float(times_ms[m_p3][int(np.argmax(p3_seg))])

        erp_conditions.append({
            "condicion": pat_clean,
            "n_ensayos": len(epochs),
            "rechazados": rejected,
            "N200_Amp_uV": round(float(np.mean(n2_seg)), 2),
            "N200_Lat_ms": round(n2_lat, 1),
            "P300_Amp_uV": round(float(np.mean(p3_seg)), 2),
            "P300_Lat_ms": round(p3_lat, 1),
            "LPP_Amp_uV": round(float(np.mean(lpp_seg)), 2) if lpp_seg.size else 0.0,
            "curve_n200": [round(float(v), 3) for v in curve_n2],
            "curve_p300": [round(float(v), 3) for v in curve_p3],
        })

    # Muestra corta de señal limpia (primeros 10 s, hasta 12 canales)
    n_prev_t = min(data_r.shape[1], int(round(10.0 * sfreq_eff)))
    step_t = max(1, n_prev_t // 600)
    t_prev = np.arange(0, n_prev_t, step_t) / sfreq_eff
    signal_preview = {
        "t": [round(float(v), 3) for v in t_prev],
        "channels": [
            {"label": channels[ci], "y": [round(float(v), 2) for v in data_r[ci, :n_prev_t:step_t]]}
            for ci in range(min(12, len(channels)))
        ],
    }

    advanced_views = _compute_advanced_neuro_views(data_r, sfreq_eff, channels, good_idx, bandas_por_canal, eventos=eventos)

    return {
        "meta": {
            "file_name": ext["file_name"],
            "stream_name": ext["stream_name"],
            "montaje": ext["montaje"],
            "n_channels": len(channels),
            "channels": channels,
            "dropped_channels": ext["dropped_channels"],
            "bad_channels": calidad["bad_channels"],
            "artifact_segments_pct": calidad["artifact_segments_pct"],
            "bad_segments_count": calidad["bad_segments_count"],
            "total_segments_1s": calidad["total_segments_1s"],
            "sfreq_raw": sfreq,
            "sfreq_proc": sfreq_eff,
            "duration_s": ext["duration_s"],
            "n_events": len(eventos),
            "unique_events": unique_labels[:60],
            "faa": faa_info,
            "params": {
                "l_freq": l_freq, "h_freq": h_freq, "notch_hz": notch_hz,
                "resample_hz": sfreq_eff, "avg_ref": avg_ref, "erp_reject_uv": erp_reject_uv,
            },
        },
        "quality": {
            "channels": calidad["channel_quality"],
            "bad_segments": calidad["bad_segments"],
        },
        "psd": {
            "freqs": [round(float(f), 3) for f in freqs],
            "mean_abs": [round(float(v), 4) for v in np.mean(psd_abs[good_idx], axis=0)] if psd_abs.size else [],
            "mean_rel": [round(float(v), 4) for v in np.mean(psd_rel[good_idx], axis=0)] if psd_rel.size else [],
            "per_channel_abs": [[round(float(v), 4) for v in row] for row in psd_abs],
            "per_channel_rel": [[round(float(v), 4) for v in row] for row in psd_rel],
            "bandas": bandas_por_canal,
            "by_condition": psd_by_condition,
        },
        "erp": {
            "times_ms": [round(float(t), 1) for t in times_ms],
            "roi_n200": roi_n2_names,
            "roi_p300": roi_p3_names,
            "roi_warning": roi_warning,
            "conditions": erp_conditions,
        },
        "signal_preview": signal_preview,
        "advanced": advanced_views,
        "pupil": ext["pupil"],
        "eventos": eventos[:250],
    }


def exportar_eeg_excel(resultado: dict, destino_dir: Path) -> Path:
    """Exporta resultados EEG (Bandas PSD, PSD por Condición, Calidad, ERP N200/P300, Eventos y Pupila) a Excel."""
    from .exporter import estilizar_excel

    destino_dir = Path(destino_dir)
    destino_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(resultado["meta"]["file_name"]).stem
    ruta = destino_dir / f"eeg_{stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    with pd.ExcelWriter(ruta, engine="openpyxl") as w:
        pd.DataFrame(resultado["psd"]["bandas"]).to_excel(w, sheet_name="PSD_Bandas_Canales", index=False)
        if resultado["psd"].get("by_condition"):
            pd.DataFrame(resultado["psd"]["by_condition"]).to_excel(w, sheet_name="PSD_Por_Condicion", index=False)
        if resultado.get("quality", {}).get("channels"):
            pd.DataFrame(resultado["quality"]["channels"]).to_excel(w, sheet_name="Calidad_Canales", index=False)
        erp_rows = [
            {k: v for k, v in c.items() if not k.startswith("curve_")}
            for c in resultado["erp"]["conditions"]
        ]
        if erp_rows:
            pd.DataFrame(erp_rows).to_excel(w, sheet_name="ERP_N200_P300", index=False)
        if resultado["eventos"]:
            pd.DataFrame(resultado["eventos"]).to_excel(w, sheet_name="Eventos", index=False)
        if resultado.get("pupil"):
            p = resultado["pupil"]
            pd.DataFrame({"t_s": p["t"], "pupil_mean_clean_mm": p["mean_series"]}).to_excel(
                w, sheet_name="Pupilometria_Limpia", index=False
            )
        estilizar_excel(w)
    return ruta

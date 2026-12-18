"""Pipeline científico dedicado para Bitbrain Ring (BELAP).

Especificaciones oficiales respaldadas por Bitbrain Ring:
- EDA / GSR: 2 sensores secos (0.1 – 100 µS)
- BVP / PPG: 1 sensor fotopletismográfico (0 – 250 bpm)
- Acelerómetro (ACC): 3 ejes (±4G) para detección de artefactos de movimiento
- Frecuencia nominal: 32 SPS (16 bits, ancho de banda DC – 16 Hz)
- Sin sensor de temperatura cutánea en la ficha estándar oficial.

Algoritmos implementados en NumPy/Pandas puro:
- EDA: filtrado pasa-bajos fase cero (1.5 Hz), separación tónica (SCL) y fásica (SCR),
  detección de picos SCR (amplitud, latencia, tasa/min) y respuestas SCR ligadas a eventos
  en ventana fisiológica estándar [+1.0 s, +5.0 s].
- BVP/PPG: pasa-banda 0.5–4.0 Hz, detección de picos sistólicos con interpolación parabólica
  de sub-muestra, IBI (ms), HR (bpm), SDNN y RMSSD con aviso metodológico explícito sobre
  la resolución temporal de 32 Hz (31.25 ms).
- ACC: magnitud vectorial y marcado de segmentos contaminados por movimiento de mano.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd

from .xdf_io import read_xdf


def _fft_filter(sig: np.ndarray, sfreq: float, l_freq: float = 0.0, h_freq: float = 0.0) -> np.ndarray:
    """Filtro fase cero por FFT con reflection padding."""
    x0 = np.asarray(sig, dtype=np.float64)
    if len(x0) < 16 or sfreq <= 0:
        return x0.copy()
    mean_v = float(np.nanmean(x0)) if np.isfinite(x0).any() else 0.0
    x_clean = np.nan_to_num(x0 - mean_v, nan=0.0)
    pad = min(len(x_clean) - 1, max(16, int(round(min(3.0 * sfreq, len(x_clean) * 0.25)))))
    xp = np.pad(x_clean, (pad, pad), mode="reflect")
    freqs = np.fft.rfftfreq(len(xp), d=1.0 / sfreq)
    spec = np.fft.rfft(xp)
    gain = np.ones_like(freqs)
    if l_freq > 0:
        with np.errstate(divide="ignore", invalid="ignore"):
            hp = 1.0 / (1.0 + (l_freq / np.maximum(freqs, 1e-9)) ** 6)
        hp[freqs == 0] = 0.0
        gain *= hp
    if h_freq > 0 and h_freq < sfreq * 0.49:
        lp = 1.0 / (1.0 + (freqs / h_freq) ** 6)
        gain *= lp
    y = np.fft.irfft(spec * gain, n=len(xp))[pad : pad + len(x_clean)]
    return y + (mean_v if l_freq <= 0 else 0.0)


def _find_ring_stream(xdf: dict):
    """Localiza el stream correspondiente a Bitbrain Ring / EDA / BVP dentro de un XDF."""
    candidates = []
    for st in xdf.get("streams", []):
        if st["info"]["channel_format"] == "string" or st["sample_count"] < 16:
            continue
        name = (st["info"]["name"] or "").lower()
        stype = (st["info"]["type"] or "").lower()
        labels = " ".join(st["info"].get("channel_labels") or []).lower()
        score = 0
        if "ring" in name or "ring" in stype:
            score += 5
        if any(k in name or k in stype or k in labels for k in ("eda", "gsr", "galvanic")):
            score += 3
        if any(k in name or k in stype or k in labels for k in ("bvp", "ppg", "pulse")):
            score += 3
        if score > 0:
            candidates.append((score, st))
    if not candidates:
        return None
    candidates.sort(key=lambda x: -x[0])
    return candidates[0][1]


def _extract_ring_channels(st: dict) -> dict:
    """Identifica canales reales de EDA, BVP y ACC (3 ejes) a partir de etiquetas o orden oficial Ring."""
    arr = np.asarray(st["time_series"], dtype=np.float64)
    n_t, n_ch = arr.shape
    labels = [str(l).strip() for l in (st["info"].get("channel_labels") or [])]
    while len(labels) < n_ch:
        labels.append(f"Ch{len(labels) + 1}")
    low = [l.lower() for l in labels]

    eda_i = next((i for i, l in enumerate(low) if any(k in l for k in ("eda", "gsr", "cond", "skin"))), None)
    bvp_i = next((i for i, l in enumerate(low) if any(k in l for k in ("bvp", "ppg", "pulse", "heart"))), None)
    acc_idx = [i for i, l in enumerate(low) if any(k in l for k in ("acc", "ax", "ay", "az", "accel"))]

    # Si el stream viene sin etiquetas descriptivas (Ch1..Ch5), seguir orden oficial Ring: EDA, BVP, ACC_X/Y/Z
    if eda_i is None and bvp_i is None:
        eda_i = 0 if n_ch >= 1 else None
        bvp_i = 1 if n_ch >= 2 else None
        if not acc_idx and n_ch >= 5:
            acc_idx = [2, 3, 4]

    return {
        "eda": arr[:, eda_i] if eda_i is not None else None,
        "eda_label": labels[eda_i] if eda_i is not None else None,
        "bvp": arr[:, bvp_i] if bvp_i is not None else None,
        "bvp_label": labels[bvp_i] if bvp_i is not None else None,
        "acc": arr[:, acc_idx[:3]] if len(acc_idx) >= 3 else None,
        "acc_labels": [labels[i] for i in acc_idx[:3]] if len(acc_idx) >= 3 else [],
        "all_labels": labels,
    }


def analizar_eda(
    t: np.ndarray,
    eda_raw: np.ndarray,
    sfreq: float,
    scr_thresh_uS: float = 0.03,
    motion_mask: np.ndarray | None = None,
) -> dict:
    """Descompone EDA en SCL (tónico) y SCR (fásico) y detecta picos SCR fisiológicos."""
    eda_clean = _fft_filter(eda_raw, sfreq, l_freq=0.0, h_freq=min(1.5, sfreq * 0.45))
    # Nivel tónico (SCL) por filtro pasa-bajos 0.05 Hz + suavizado
    scl = _fft_filter(eda_clean, sfreq, l_freq=0.0, h_freq=0.05)
    scr = eda_clean - scl

    # Detección de picos SCR locales con separación mínima de 1.0 s
    min_dist = max(2, int(round(1.0 * sfreq)))
    peaks = []
    n = len(scr)
    i = 1
    while i < n - 1:
        if scr[i] >= scr_thresh_uS and scr[i] >= scr[i - 1] and scr[i] > scr[i + 1]:
            # Buscar máximo real en la vecindad min_dist
            end_w = min(n - 1, i + min_dist)
            best = i + int(np.argmax(scr[i:end_w]))
            # Buscar inicio (valle previo en hasta 3 s atrás)
            back = max(0, best - int(round(3.0 * sfreq)))
            onset_idx = back + int(np.argmin(scr[back : best + 1]))
            amp = float(scr[best] - scr[onset_idx])
            in_motion = bool(motion_mask[best]) if (motion_mask is not None and best < len(motion_mask)) else False
            if amp >= scr_thresh_uS:
                peaks.append({
                    "onset_s": round(float(t[onset_idx]), 3),
                    "peak_s": round(float(t[best]), 3),
                    "rise_time_s": round(float(t[best] - t[onset_idx]), 3),
                    "amplitude_uS": round(amp, 4),
                    "scl_at_peak_uS": round(float(scl[best]), 3),
                    "artefacto_movimiento": in_motion,
                })
            i = best + min_dist
        else:
            i += 1

    valid_peaks = [p for p in peaks if not p["artefacto_movimiento"]]
    dur_min = max(1e-6, float(t[-1] - t[0]) / 60.0) if len(t) >= 2 else 1.0

    return {
        "eda_clean": eda_clean,
        "scl": scl,
        "scr": scr,
        "peaks": peaks,
        "summary": {
            "scl_mean_uS": round(float(np.nanmean(scl)), 3),
            "scl_std_uS": round(float(np.nanstd(scl)), 3),
            "eda_min_uS": round(float(np.nanmin(eda_clean)), 3),
            "eda_max_uS": round(float(np.nanmax(eda_clean)), 3),
            "scr_peaks_total": len(peaks),
            "scr_peaks_valid": len(valid_peaks),
            "scr_rate_per_min": round(len(valid_peaks) / dur_min, 2),
            "scr_mean_amp_uS": round(float(np.mean([p["amplitude_uS"] for p in valid_peaks])), 4) if valid_peaks else 0.0,
        },
    }


def analizar_bvp(
    t: np.ndarray,
    bvp_raw: np.ndarray,
    sfreq: float,
    motion_mask: np.ndarray | None = None,
) -> dict:
    """Extrae señal BVP filtrada, picos sistólicos con interpolación parabólica, IBI, HR y HRV."""
    bvp_f = _fft_filter(bvp_raw, sfreq, l_freq=0.5, h_freq=min(4.0, sfreq * 0.45))
    sd = float(np.std(bvp_f))
    if sd < 1e-8 or len(bvp_f) < 16:
        return {
            "bvp_clean": bvp_f,
            "beats": [],
            "summary": {
                "beats_detected": 0, "hr_mean_bpm": None, "hr_std_bpm": None,
                "ibi_mean_ms": None, "sdnn_ms": None, "rmssd_ms": None,
                "hrv_warning": "Sin señal pulsátil BVP suficiente.",
            },
        }

    # Umbral adaptativo para picos sistólicos y separación mínima ~0.35 s (~170 bpm máx sostenido)
    thresh = 0.35 * sd
    min_dist = max(2, int(round(0.35 * sfreq)))
    peak_times = []
    n = len(bvp_f)
    i = 1
    while i < n - 1:
        if bvp_f[i] > thresh and bvp_f[i] >= bvp_f[i - 1] and bvp_f[i] > bvp_f[i + 1]:
            end_w = min(n - 1, i + min_dist)
            best = i + int(np.argmax(bvp_f[i:end_w]))
            if motion_mask is None or not motion_mask[best]:
                # Refinamiento parabólico de sub-muestra para mitigar cuantización a 32 Hz
                t_pk = float(t[best])
                if 0 < best < n - 1:
                    y0, y1, y2 = float(bvp_f[best - 1]), float(bvp_f[best]), float(bvp_f[best + 1])
                    denom = (y0 - 2.0 * y1 + y2)
                    if abs(denom) > 1e-12:
                        delta = np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5)
                        dt_local = float(t[best + 1] - t[best - 1]) * 0.5
                        t_pk += delta * dt_local
                peak_times.append(t_pk)
            i = best + min_dist
        else:
            i += 1

    beats = []
    ibis_ms = []
    for k in range(1, len(peak_times)):
        ibi = (peak_times[k] - peak_times[k - 1]) * 1000.0
        if 300.0 <= ibi <= 1500.0:  # 40 - 200 bpm rango fisiológico
            hr_inst = 60000.0 / ibi
            ibis_ms.append(ibi)
            beats.append({
                "t_s": round(peak_times[k], 3),
                "ibi_ms": round(ibi, 1),
                "hr_bpm": round(hr_inst, 1),
            })

    ibis_arr = np.asarray(ibis_ms, dtype=np.float64)
    if len(ibis_arr) >= 3:
        hrs = 60000.0 / ibis_arr
        sdnn = float(np.std(ibis_arr, ddof=1))
        rmssd = float(np.sqrt(np.mean(np.diff(ibis_arr) ** 2)))
        summary = {
            "beats_detected": len(beats),
            "hr_mean_bpm": round(float(np.mean(hrs)), 1),
            "hr_std_bpm": round(float(np.std(hrs)), 1),
            "ibi_mean_ms": round(float(np.mean(ibis_arr)), 1),
            "sdnn_ms": round(sdnn, 1),
            "rmssd_ms": round(rmssd, 1),
            "hrv_warning": (
                f"Frecuencia de muestreo {sfreq:.0f} Hz (periodo {1000.0 / sfreq:.1f} ms): "
                "HR media es confiable; las métricas HRV (RMSSD/SDNN) usan refinamiento parabólico "
                "pero deben interpretarse con cautela metodológica frente a ECG >= 250 Hz."
                if sfreq <= 40.0
                else ""
            ),
        }
    else:
        summary = {
            "beats_detected": len(beats), "hr_mean_bpm": None, "hr_std_bpm": None,
            "ibi_mean_ms": None, "sdnn_ms": None, "rmssd_ms": None,
            "hrv_warning": "Insuficientes latidos válidos detectados para calcular HR/HRV.",
        }

    return {"bvp_clean": bvp_f, "beats": beats, "summary": summary}


def analizar_acelerometro(
    t: np.ndarray,
    acc_xyz: np.ndarray | None,
    sfreq: float,
    motion_thresh_g: float = 0.25,
) -> dict:
    """Evalúa artefactos de movimiento de mano desde el acelerómetro de 3 ejes (±4G)."""
    if acc_xyz is None or len(acc_xyz) < 4:
        return {
            "available": False,
            "mag": None,
            "motion_mask": np.zeros(len(t), dtype=bool),
            "segments": [],
            "motion_pct": 0.0,
        }
    mag = np.linalg.norm(np.nan_to_num(acc_xyz, nan=0.0), axis=1)
    baseline_g = float(np.median(mag))
    # Auto-detectar si viene en m/s^2 (~9.81) en vez de G (~1.0)
    scale = 9.81 if baseline_g > 5.0 else 1.0
    dyn_g = np.abs(mag - baseline_g) / scale
    motion_mask = dyn_g > motion_thresh_g

    # Dilatar ligeramente ±0.3 s alrededor de sacudidas
    pad = max(1, int(round(0.3 * sfreq)))
    if motion_mask.any():
        kernel = np.ones(2 * pad + 1, dtype=int)
        motion_mask = np.convolve(motion_mask.astype(int), kernel, mode="same") > 0

    segments = []
    in_seg = False
    seg_s = 0
    for idx, flag in enumerate(motion_mask):
        if flag and not in_seg:
            in_seg = True
            seg_s = idx
        elif not flag and in_seg:
            in_seg = False
            segments.append({
                "t_ini_s": round(float(t[seg_s]), 2),
                "t_fin_s": round(float(t[idx - 1]), 2),
                "pico_dinamico_G": round(float(np.max(dyn_g[seg_s:idx])), 2),
            })
    if in_seg:
        segments.append({
            "t_ini_s": round(float(t[seg_s]), 2),
            "t_fin_s": round(float(t[-1]), 2),
            "pico_dinamico_G": round(float(np.max(dyn_g[seg_s:])), 2),
        })

    return {
        "available": True,
        "mag": dyn_g,
        "motion_mask": motion_mask,
        "segments": segments[:80],
        "motion_pct": round(100.0 * float(np.mean(motion_mask)), 1),
    }


def ejecutar_pipeline_ring(
    xdf_path: str | Path,
    scr_thresh_uS: float = 0.03,
    motion_thresh_g: float = 0.25,
) -> dict:
    """Ejecuta el análisis completo de Bitbrain Ring (EDA + BVP + ACC + eventos) desde un XDF."""
    xdf = read_xdf(xdf_path, synchronize_clocks=True)
    ring_st = _find_ring_stream(xdf)
    if ring_st is None:
        raise ValueError(
            "No se encontró ningún stream de Bitbrain Ring / EDA / BVP en el archivo XDF."
        )

    ts = ring_st["time_stamps"]
    t0 = float(ts[0])
    t_rel = ts - t0
    dur = float(t_rel[-1]) if len(t_rel) >= 2 else 0.0
    sfreq = float(ring_st["info"].get("nominal_srate") or 0.0)
    if sfreq <= 0 and len(t_rel) >= 2:
        diffs = np.diff(t_rel)
        pos = diffs[diffs > 0]
        sfreq = float(1.0 / np.median(pos)) if len(pos) else 32.0

    chs = _extract_ring_channels(ring_st)
    acc_res = analizar_acelerometro(t_rel, chs["acc"], sfreq, motion_thresh_g=motion_thresh_g)
    eda_res = analizar_eda(t_rel, chs["eda"], sfreq, scr_thresh_uS=scr_thresh_uS, motion_mask=acc_res["motion_mask"]) if chs["eda"] is not None else None
    bvp_res = analizar_bvp(t_rel, chs["bvp"], sfreq, motion_mask=acc_res["motion_mask"]) if chs["bvp"] is not None else None

    # Extraer marcadores de eventos y calcular respuestas SCR ligadas a eventos (+1.0 s a +5.0 s)
    eventos = []
    for st in xdf.get("streams", []):
        if st["info"]["channel_format"] == "string" or (st["info"]["type"] or "").lower() == "markers":
            for tv, row in zip(st["time_stamps"], st["time_series"]):
                onset = float(tv - t0)
                if 0.0 <= onset <= dur + 0.05:
                    lbl = str(row[0] if isinstance(row, list) and row else row).strip()
                    if lbl and lbl not in ("REC_START", "REC_STOP"):
                        eventos.append({"onset_s": round(onset, 3), "label": lbl, "stream": st["info"]["name"]})
    eventos.sort(key=lambda e: e["onset_s"])

    event_responses = []
    if eda_res is not None and eventos:
        for ev in eventos[:100]:
            on = ev["onset_s"]
            w_pks = [
                p for p in eda_res["peaks"]
                if (on + 1.0) <= p["onset_s"] <= (on + 5.0) and not p["artefacto_movimiento"]
            ]
            mask_w = (t_rel >= on + 1.0) & (t_rel <= on + 5.0)
            max_scr = float(np.max(eda_res["scr"][mask_w])) if mask_w.any() else 0.0
            hr_w = [b["hr_bpm"] for b in (bvp_res["beats"] if bvp_res else []) if on <= b["t_s"] <= on + 5.0]
            event_responses.append({
                "Evento": ev["label"],
                "Inicio_s": on,
                "SCR_detectado": "Sí" if w_pks else "No",
                "SCR_amp_max_uS": round(max((p["amplitude_uS"] for p in w_pks), default=max(0.0, max_scr)), 4),
                "SCR_latencia_s": round(w_pks[0]["onset_s"] - on, 2) if w_pks else None,
                "HR_media_0_5s_bpm": round(float(np.mean(hr_w)), 1) if hr_w else None,
            })

    # Respuesta Cardíaca Fásica post-estímulo (Δ HR en bpm de -2 s a +6 s respecto a eventos)
    phasic_hr_times = [round(-2.0 + 0.5 * k, 1) for k in range(17)]
    phasic_hr_delta: list[float] = []
    phasic_hr_n = 0
    if bvp_res is not None and bvp_res.get("beats") and eventos:
        bt_t = np.array([b["t_s"] for b in bvp_res["beats"]], dtype=np.float64)
        bt_hr = np.array([b["hr_bpm"] for b in bvp_res["beats"]], dtype=np.float64)
        if len(bt_t) >= 4:
            curves = []
            for ev in eventos[:30]:
                on = ev["onset_s"]
                if on - 2.0 < bt_t[0] or on + 6.0 > bt_t[-1]:
                    continue
                grid_t = on + np.array(phasic_hr_times, dtype=np.float64)
                interp_hr = np.interp(grid_t, bt_t, bt_hr)
                base_hr = float(np.mean(interp_hr[:5]))  # [-2.0 .. 0.0 s]
                curves.append(interp_hr - base_hr)
            if curves:
                phasic_hr_n = len(curves)
                phasic_hr_delta = [round(float(v), 2) for v in np.mean(np.asarray(curves), axis=0)]

    # Densidad de picos SCR válidos por ventana de 5 s
    scr_density = {"bins_s": [], "counts": [], "amp_sum_uS": []}
    if eda_res is not None and dur > 0:
        bin_w = 5.0
        n_bins = max(1, int(np.ceil(dur / bin_w)))
        valid_pks = [p for p in eda_res["peaks"] if not p["artefacto_movimiento"]]
        for bi in range(n_bins):
            t0_b = bi * bin_w
            t1_b = (bi + 1) * bin_w
            in_b = [p for p in valid_pks if t0_b <= p["peak_s"] < t1_b]
            scr_density["bins_s"].append(f"{int(t0_b)}–{int(t1_b)} s")
            scr_density["counts"].append(len(in_b))
            scr_density["amp_sum_uS"].append(round(sum(p["amplitude_uS"] for p in in_b), 4))

    # Submuestreo ligero para gráficos interactivos
    step = max(1, len(t_rel) // 1600)
    t_plot = [round(float(v), 3) for v in t_rel[::step]]

    return {
        "meta": {
            "file_name": Path(xdf_path).name,
            "stream_name": ring_st["info"]["name"],
            "device": "Bitbrain Ring (EDA · BVP · ACC)",
            "srate_hz": round(sfreq, 2),
            "duration_s": round(dur, 2),
            "samples": int(len(t_rel)),
            "channels": chs["all_labels"],
            "has_eda": eda_res is not None,
            "has_bvp": bvp_res is not None,
            "has_acc": acc_res["available"],
            "n_events": len(eventos),
        },
        "eda": {
            "summary": eda_res["summary"],
            "peaks": eda_res["peaks"][:200],
            "t": t_plot,
            "eda_clean": [round(float(v), 4) for v in eda_res["eda_clean"][::step]],
            "scl": [round(float(v), 4) for v in eda_res["scl"][::step]],
            "scr": [round(float(v), 4) for v in eda_res["scr"][::step]],
            "density": scr_density,
        } if eda_res is not None else None,
        "bvp": {
            "summary": bvp_res["summary"],
            "beats": bvp_res["beats"][:400],
            "t": t_plot,
            "bvp_clean": [round(float(v), 4) for v in bvp_res["bvp_clean"][::step]],
            "phasic_hr": {
                "times_s": phasic_hr_times,
                "delta_bpm": phasic_hr_delta,
                "n_events": phasic_hr_n,
            },
        } if bvp_res is not None else None,
        "acc": {
            "available": acc_res["available"],
            "motion_pct": acc_res["motion_pct"],
            "segments": acc_res["segments"],
            "t": t_plot if acc_res["available"] else [],
            "dyn_g": [round(float(v), 3) for v in acc_res["mag"][::step]] if acc_res["available"] else [],
        },
        "event_responses": event_responses,
    }


def exportar_ring_excel(resultado: dict, destino_dir: Path) -> Path:
    """Exporta resultados de Bitbrain Ring (EDA, SCR, BVP/HR, ACC y respuestas por evento) a Excel."""
    from .exporter import estilizar_excel

    destino_dir = Path(destino_dir)
    destino_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(resultado["meta"]["file_name"]).stem
    ruta = destino_dir / f"ring_{stem}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"

    resumen_rows = []
    for k, v in resultado["meta"].items():
        if not isinstance(v, list):
            resumen_rows.append({"Seccion": "Meta", "Parametro": k, "Valor": v})
    if resultado.get("eda"):
        for k, v in resultado["eda"]["summary"].items():
            resumen_rows.append({"Seccion": "EDA", "Parametro": k, "Valor": v})
    if resultado.get("bvp"):
        for k, v in resultado["bvp"]["summary"].items():
            resumen_rows.append({"Seccion": "BVP", "Parametro": k, "Valor": v})
    if resultado.get("acc"):
        resumen_rows.append({"Seccion": "ACC", "Parametro": "motion_pct", "Valor": resultado["acc"]["motion_pct"]})

    with pd.ExcelWriter(ruta, engine="openpyxl") as w:
        pd.DataFrame(resumen_rows).to_excel(w, sheet_name="Resumen_Ring", index=False)
        if resultado.get("eda") and resultado["eda"]["peaks"]:
            pd.DataFrame(resultado["eda"]["peaks"]).to_excel(w, sheet_name="Picos_SCR", index=False)
        if resultado.get("event_responses"):
            pd.DataFrame(resultado["event_responses"]).to_excel(w, sheet_name="Eventos_SCR_1_5s", index=False)
        if resultado.get("bvp") and resultado["bvp"]["beats"]:
            pd.DataFrame(resultado["bvp"]["beats"]).to_excel(w, sheet_name="Latidos_IBI_HR", index=False)
        if resultado.get("acc") and resultado["acc"]["segments"]:
            pd.DataFrame(resultado["acc"]["segments"]).to_excel(w, sheet_name="Artefactos_Movimiento", index=False)
        estilizar_excel(w)
    return ruta

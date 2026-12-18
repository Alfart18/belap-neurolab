"""Consolidador Multi-Participante (Grand Average) y Estadística Inferencial A vs B (BELAP v3.3).

Permite cargar N archivos .xdf/.xdfz de un estudio (ej. 30–60 participantes viendo comerciales),
alinear cada comercial en t = 0 s, calcular curvas promedio grupales (Media ± SEM / IC 95%),
ejecutar comparaciones estadísticas pareadas/Welch (t-test, p-valor exacto, Cohen's d)
sin dependencias externas (sin SciPy) y exportar una Tabla Maestra lista para R / SPSS / JASP.
"""

from __future__ import annotations

from datetime import datetime
import math
from pathlib import Path
import re
import numpy as np
import pandas as pd

from .multimodal_timeline import calcular_evolucion_temporal_multimodal


def _betacf(a: float, b: float, x: float) -> float:
    """Fracción continua de Lentz para la función beta incompleta regularizada."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betainc_reg(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log(1.0 - x)
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_pvalue_two_sided(t_stat: float, df: float) -> float:
    """P-valor bilateral exacto de la distribución t de Student (sin SciPy)."""
    if df <= 0 or not math.isfinite(t_stat):
        return 1.0
    x = df / (df + t_stat * t_stat)
    p = _betainc_reg(0.5 * df, 0.5, x)
    return float(min(1.0, max(0.0, p)))


def _sig_label(p: float) -> str:
    if p < 0.001:
        return "***"
    if p < 0.01:
        return "**"
    if p < 0.05:
        return "*"
    return "ns"


def _extract_participant_code(file_name: str) -> str:
    m = re.search(r"sub-([A-Za-z0-9]+)", file_name, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    return Path(file_name).stem[:24]


def _paired_or_welch_test(vals_a: list[float], vals_b: list[float], paired: bool) -> dict:
    a = np.asarray(vals_a, dtype=np.float64)
    b = np.asarray(vals_b, dtype=np.float64)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if len(a) < 2 or len(b) < 2:
        return {
            "test": "insuficiente",
            "n_a": int(len(a)),
            "n_b": int(len(b)),
            "mean_a": round(float(np.mean(a)), 4) if len(a) else None,
            "mean_b": round(float(np.mean(b)), 4) if len(b) else None,
            "diff_a_minus_b": None,
            "t_stat": None,
            "df": None,
            "p_value": None,
            "cohens_d": None,
            "sig": "n<2",
        }

    if paired and len(a) == len(b):
        diff = a - b
        n = len(diff)
        md = float(np.mean(diff))
        sd = float(np.std(diff, ddof=1))
        if sd < 1e-12:
            t_stat = 0.0
            p_val = 1.0
            d_val = 0.0
        else:
            t_stat = md / (sd / math.sqrt(n))
            p_val = student_t_pvalue_two_sided(t_stat, float(n - 1))
            d_val = md / sd
        return {
            "test": "t-pareada",
            "n_a": int(n),
            "n_b": int(n),
            "mean_a": round(float(np.mean(a)), 4),
            "mean_b": round(float(np.mean(b)), 4),
            "diff_a_minus_b": round(md, 4),
            "t_stat": round(t_stat, 3),
            "df": int(n - 1),
            "p_value": round(p_val, 5),
            "cohens_d": round(d_val, 3),
            "sig": _sig_label(p_val),
        }

    # Welch t-test independiente
    na, nb = len(a), len(b)
    ma, mb = float(np.mean(a)), float(np.mean(b))
    va, vb = float(np.var(a, ddof=1)), float(np.var(b, ddof=1))
    se2 = va / na + vb / nb
    if se2 < 1e-15:
        t_stat = 0.0
        df = float(na + nb - 2)
        p_val = 1.0
        d_val = 0.0
    else:
        t_stat = (ma - mb) / math.sqrt(se2)
        df = (se2 * se2) / ((va / na) ** 2 / max(1, na - 1) + (vb / nb) ** 2 / max(1, nb - 1))
        p_val = student_t_pvalue_two_sided(t_stat, df)
        sp = math.sqrt(((na - 1) * va + (nb - 1) * vb) / max(1, na + nb - 2))
        d_val = (ma - mb) / sp if sp > 1e-12 else 0.0
    return {
        "test": "Welch t",
        "n_a": int(na),
        "n_b": int(nb),
        "mean_a": round(ma, 4),
        "mean_b": round(mb, 4),
        "diff_a_minus_b": round(ma - mb, 4),
        "t_stat": round(t_stat, 3),
        "df": round(df, 1),
        "p_value": round(p_val, 5),
        "cohens_d": round(d_val, 3),
        "sig": _sig_label(p_val),
    }


def analizar_grupo_xdf(
    xdf_paths: list[str | Path],
    repo=None,
    window_s: float = 2.0,
    step_s: float = 0.5,
    l_freq: float = 0.1,
    h_freq: float = 30.0,
    notch_hz: float = 60.0,
    resample_hz: float = 128.0,
    avg_ref: bool = True,
) -> dict:
    """Consolida N grabaciones XDF en curvas Grand Average (Media ± SEM), estadística A vs B y Tabla Maestra."""
    if not xdf_paths:
        raise ValueError("Selecciona al menos una grabación .xdf para el análisis grupal.")

    # Mapa opcional de demográficos desde SQLite
    demo_map: dict[str, dict] = {}
    if repo is not None:
        try:
            for p in repo.list_participants():
                demo_map[str(p.get("code") or "").upper()] = p
        except Exception:
            pass

    master_rows: list[dict] = []
    participant_summary: list[dict] = []
    processed_files: list[dict] = []
    errors: list[str] = []

    for xp in xdf_paths:
        p = Path(xp)
        pid = _extract_participant_code(p.name)
        demo = demo_map.get(pid, {})
        try:
            tl = calcular_evolucion_temporal_multimodal(
                p,
                window_s=window_s,
                step_s=step_s,
                l_freq=l_freq,
                h_freq=h_freq,
                notch_hz=notch_hz,
                resample_hz=resample_hz,
                avg_ref=avg_ref,
            )
            comms = tl.get("commercials") or []
            processed_files.append({
                "file_name": p.name,
                "participant_id": pid,
                "n_commercials": len(comms),
                "has_baseline": bool(tl.get("meta", {}).get("has_baseline")),
                "has_ring_eda": bool(tl.get("meta", {}).get("has_ring_eda")),
            })
            for comm in comms:
                cid = str(comm.get("commercial_id") or "Sesion_Completa")
                rows = comm.get("rows") or []
                if not rows:
                    continue
                for r in rows:
                    master_rows.append({
                        "participant_id": pid,
                        "file_name": p.name,
                        "age": demo.get("age"),
                        "sex": demo.get("sex") or "",
                        "handedness": demo.get("handedness") or "",
                        "commercial_id": cid,
                        "t_center_s": round(float(r.get("t_center_s", 0.0)), 2),
                        "faa_F4_F3": r.get("faa_F4_F3"),
                        "faa_F4_F3_norm_base": r.get("faa_F4_F3_norm_base"),
                        "engagement": r.get("engagement"),
                        "engagement_norm_base_pct": r.get("engagement_norm_base_pct"),
                        "frontal_theta_rel_pct": r.get("frontal_theta_rel_pct"),
                        "scr_phasic_uS": r.get("scr_phasic_uS"),
                    })

                def _mean_col(key: str):
                    vs = [float(r[key]) for r in rows if r.get(key) is not None and math.isfinite(float(r[key]))]
                    return round(float(np.mean(vs)), 4) if vs else None

                participant_summary.append({
                    "participant_id": pid,
                    "file_name": p.name,
                    "age": demo.get("age"),
                    "sex": demo.get("sex") or "",
                    "commercial_id": cid,
                    "n_windows": len(rows),
                    "faa_mean": _mean_col("faa_F4_F3"),
                    "faa_norm_mean": _mean_col("faa_F4_F3_norm_base"),
                    "engagement_mean": _mean_col("engagement"),
                    "engagement_norm_pct": _mean_col("engagement_norm_base_pct"),
                    "theta_frontal_mean": _mean_col("frontal_theta_rel_pct"),
                    "scr_phasic_mean_uS": _mean_col("scr_phasic_uS"),
                })
        except Exception as exc:
            errors.append(f"{p.name}: {exc}")

    if not master_rows:
        raise ValueError(
            "No se pudieron extraer ventanas multimodales de los archivos seleccionados. "
            + ("; ".join(errors[:3]) if errors else "")
        )

    df_master = pd.DataFrame(master_rows)
    df_sum = pd.DataFrame(participant_summary)
    commercial_ids = sorted(df_master["commercial_id"].dropna().unique().tolist())

    # Grand Average por comercial y tiempo t_center_s (Media ± SEM)
    metrics_cfg = [
        ("faa_F4_F3", "FAA (F4-F3)"),
        ("engagement", "Engagement β/(α+θ)"),
        ("frontal_theta_rel_pct", "Theta Frontal (%)"),
        ("scr_phasic_uS", "Ring SCR fásica (µS)"),
    ]
    grand_average: dict[str, dict] = {}
    for cid in commercial_ids:
        sub = df_master[df_master["commercial_id"] == cid]
        t_vals = sorted(sub["t_center_s"].unique().tolist())
        ga_entry = {
            "commercial_id": cid,
            "n_participants": int(sub["participant_id"].nunique()),
            "times_s": t_vals,
            "metrics": {},
        }
        for col, lbl in metrics_cfg:
            means, sems, ns = [], [], []
            for tv in t_vals:
                arr = pd.to_numeric(sub.loc[sub["t_center_s"] == tv, col], errors="coerce").dropna().to_numpy(dtype=np.float64)
                if len(arr) >= 1:
                    means.append(round(float(np.mean(arr)), 4))
                    sems.append(round(float(np.std(arr, ddof=1) / math.sqrt(len(arr))), 4) if len(arr) >= 2 else 0.0)
                    ns.append(int(len(arr)))
                else:
                    means.append(None)
                    sems.append(None)
                    ns.append(0)
            ga_entry["metrics"][col] = {"label": lbl, "mean": means, "sem": sems, "n": ns}
        grand_average[cid] = ga_entry

    # Comparaciones estadísticas A vs B entre comerciales
    stat_metrics = [
        ("faa_mean", "FAA (F4-F3)"),
        ("engagement_mean", "Engagement β/(α+θ)"),
        ("theta_frontal_mean", "Theta Frontal (%)"),
        ("scr_phasic_mean_uS", "Ring SCR (µS)"),
    ]
    comparisons: list[dict] = []
    for i in range(len(commercial_ids)):
        for j in range(i + 1, len(commercial_ids)):
            ca, cb = commercial_ids[i], commercial_ids[j]
            da = df_sum[df_sum["commercial_id"] == ca].set_index("participant_id")
            db = df_sum[df_sum["commercial_id"] == cb].set_index("participant_id")
            common_pids = sorted(set(da.index).intersection(set(db.index)))
            for col, lbl in stat_metrics:
                if len(common_pids) >= 2:
                    va = pd.to_numeric(da.loc[common_pids, col], errors="coerce").to_list()
                    vb = pd.to_numeric(db.loc[common_pids, col], errors="coerce").to_list()
                    pairs = [(x, y) for x, y in zip(va, vb) if pd.notna(x) and pd.notna(y)]
                    res_t = _paired_or_welch_test([p[0] for p in pairs], [p[1] for p in pairs], paired=True)
                else:
                    va = pd.to_numeric(da[col], errors="coerce").dropna().to_list()
                    vb = pd.to_numeric(db[col], errors="coerce").dropna().to_list()
                    res_t = _paired_or_welch_test(va, vb, paired=False)
                comparisons.append({
                    "comercial_a": ca,
                    "comercial_b": cb,
                    "metrica": lbl,
                    **res_t,
                })

    return {
        "meta": {
            "n_files_requested": len(xdf_paths),
            "n_files_processed": len(processed_files),
            "n_participants": int(df_master["participant_id"].nunique()),
            "commercial_ids": commercial_ids,
            "window_s": window_s,
            "step_s": step_s,
            "errors": errors,
        },
        "files": processed_files,
        "grand_average": grand_average,
        "participant_summary": participant_summary,
        "comparisons": comparisons,
        "master_rows_count": len(master_rows),
        "_master_rows": master_rows,
    }


def exportar_grupo_r_spss(resultado: dict, destino_dir: Path) -> tuple[Path, Path]:
    """Exporta la Tabla Maestra grupal (.csv y .xlsx multi-hoja) lista para R / SPSS / JASP."""
    from .exporter import estilizar_excel

    destino_dir = Path(destino_dir)
    destino_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = destino_dir / f"belap_grupo_maestra_{ts}.csv"
    xlsx_path = destino_dir / f"belap_grupo_maestra_{ts}.xlsx"

    df_m = pd.DataFrame(resultado.get("_master_rows") or [])
    df_s = pd.DataFrame(resultado.get("participant_summary") or [])
    df_c = pd.DataFrame(resultado.get("comparisons") or [])

    df_m.to_csv(csv_path, index=False, encoding="utf-8-sig")
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as w:
        df_m.to_excel(w, sheet_name="Serie_Maestra_R_SPSS", index=False)
        if not df_s.empty:
            df_s.to_excel(w, sheet_name="Resumen_Participantes", index=False)
        if not df_c.empty:
            df_c.to_excel(w, sheet_name="Estadistica_A_vs_B", index=False)
        estilizar_excel(w)
    return csv_path, xlsx_path

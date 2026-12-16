"""Motor científico de análisis multimodal Tobii Pro Glasses 3."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .geometry import (
    normalizar_aoi,
    puntos_en_aoi_temporal,
    resolver_bbox_recorte,
    trasladar_aoi_a_vista,
)
from .parser import FUERA, NOMBRES_RESERVADOS, PARPADEO, SIN, detectar_parpadeos_df


def calcular_velocidad_angular(g: pd.DataFrame, continuo: pd.Series) -> pd.Series:
    vel_deg = pd.Series(np.nan, index=g.index, dtype=float)
    if len(g) < 2:
        return vel_deg
    xyz = g[["X_mm", "Y_mm", "Z_mm"]].to_numpy(dtype=float)
    normas = np.linalg.norm(xyz, axis=1)
    validos = np.isfinite(normas) & (normas > 0)
    u = np.full_like(xyz, np.nan)
    u[validos] = xyz[validos] / normas[validos, None]
    dot = np.sum(u[:-1] * u[1:], axis=1)
    ang_deg = np.degrees(np.arccos(np.clip(dot, -1.0, 1.0)))
    ang_full = np.concatenate(([np.nan], ang_deg))
    dt_cont = g["t"].diff().where(continuo).to_numpy(dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        vel_deg = pd.Series(ang_full / dt_cont, index=g.index, dtype=float)
    return vel_deg


def suavizar_gaussiano(matriz: np.ndarray, sigma: float = 11.0) -> np.ndarray:
    radio = max(1, int(3.0 * sigma))
    x = np.arange(-radio, radio + 1, dtype=np.float32)
    k = np.exp(-(x ** 2) / (2.0 * sigma ** 2))
    k /= k.sum()
    tmp = np.apply_along_axis(lambda r: np.convolve(r, k, mode="same"), 1, matriz)
    return np.apply_along_axis(lambda c: np.convolve(c, k, mode="same"), 0, tmp)


def analizar(
    datos,
    b: dict,
    ancho: int,
    alto: int,
    velocidad: float = 30.0,
    minimo_ms: float = 100.0,
    salto_ms: float = 75.0,
    modo_ivt: str = "angular",
):
    inicio, fin = float(b["t_ini"]), float(b["t_fin"])
    fps = float(b.get("fps") or 25.0)
    f_ini = int(b["frame_inicio"]) if b.get("frame_inicio") is not None else int(round(inicio * fps))
    f_fin = int(b["frame_fin"]) if b.get("frame_fin") is not None else max(f_ini, int(round(fin * fps)) - 1)

    if fin <= inicio or min(ancho, alto, velocidad, minimo_ms, salto_ms) <= 0:
        raise ValueError("Revisa las dimensiones, los umbrales y la duración del bloque.")

    def cortar(df):
        return df.loc[df["t"].ge(inicio) & df["t"].lt(fin)].copy().reset_index(drop=True)

    original, mov, ev = datos
    g, m, e = map(cortar, datos)
    dur_bloque = fin - inicio

    # Línea base pupilar global (primeros 2 s de toda la grabación)
    pup_orig = original[["Izq_mm", "Der_mm"]].where(original[["Izq_mm", "Der_mm"]].gt(0)).mean(axis=1)
    t0_orig = float(original["t"].min())
    base_glob_s = pup_orig.loc[original["t"] <= t0_orig + 2.0].dropna()
    ref_global = (
        float(base_glob_s.median())
        if len(base_glob_s)
        else (float(pup_orig.median()) if pup_orig.notna().any() else np.nan)
    )

    apartados_norm = []
    nombres = []
    for a in b.get("apartados", []):
        an = normalizar_aoi(a)
        nombre = an["nombre"]
        if not nombre or nombre in [*nombres, *NOMBRES_RESERVADOS]:
            raise ValueError(f"Nombre de área repetido o reservado: {nombre}")
        nombres.append(nombre)
        apartados_norm.append(an)

    (cx1, cy1, cx2, cy2), recortado = resolver_bbox_recorte(b, ancho, alto)
    filtrar_recorte = bool(b.get("filtrar_metricas_recorte", False)) and recortado

    cols_areas = [
        "Área", "Mirada_s", "Bloque_pct", "TTFF_mirada_s", "TTFF_fijación_s",
        "Fijaciones", "Dur_media_fij_ms", "Visitas", "Revisitas", "Parpadeos",
        "Pupila_mm", "Dilatación_Bloque_pct", "Dilatación_Global_pct",
        "Profundidad_3D_mm", "Vel_Cabeza_deg_s",
    ]
    cols_fij = ["Orden", "Inicio_s", "Duración_s", "X_px", "Y_px", "Área", "Pupila_mm", "Profundidad_3D_mm"]
    cols_parp = ["ID_Parpadeo", "Inicio_s", "Fin_s", "Duración_ms", "Área_asociada"]

    if g.empty:
        f = pd.DataFrame(columns=cols_fij)
        p = pd.DataFrame(columns=cols_parp)
        trans = pd.DataFrame()
        a_df = pd.DataFrame(
            [[n, 0.0, 0.0, np.nan, np.nan, 0, np.nan, 0, 0, 0, np.nan, np.nan, np.nan, np.nan, np.nan]
             for n in [*nombres, FUERA]],
            columns=cols_areas,
        )
        res_parp = {
            "Bloque": b["nombre"], "Frame_Inicio": f_ini, "Frame_Fin": f_fin, "Duración_s": dur_bloque,
            "Hubo_Parpadeos": "No", "Total_Parpadeos": 0, "Tasa_Parpadeos_min": 0.0,
            "Duración_Media_Parpadeo_ms": 0.0, "Tiempo_Total_Ojos_Cerrados_s": 0.0,
        }
        resumen = {
            "Bloque": b["nombre"], "Frame_Inicio": f_ini, "Frame_Fin": f_fin, "FPS": fps,
            "Duración_s": dur_bloque, "Muestras": 0, "Mirada_válida_pct": 0.0, "Cobertura_válida_pct": 0.0,
            "Cobertura_recorte_pct": 0.0, "Recorte_activo": "Sí" if recortado else "No",
            "Filtro_métricas_recorte": "Sí" if filtrar_recorte else "No",
            "Huecos": 0, "Tiempos_duplicados": 0, "Frecuencia_mediana_Hz": np.nan, "Modo_IVT": modo_ivt,
            "Fijaciones": 0, "Dur_media_fij_ms": np.nan, "Sacadas": 0, "Recorrido_visual_px": 0.0,
            "Hubo_Parpadeos": "No", "Parpadeos": 0, "Parpadeos_por_min": 0.0, "Dur_media_parp_ms": 0.0,
            "Pupila_base_bloque_mm": np.nan, "Pupila_base_global_mm": ref_global, "Pupila_media_mm": np.nan,
            "Giro_medio_deg_s": float(m["Giro_deg_s"].mean()) if len(m) else np.nan,
            "Acel_media_m_s2": float(m["Acel_m_s2"].mean()) if len(m) else np.nan,
            "Eventos": len(e),
        }
        return resumen, res_parp, {
            "Mirada": g, "IMU": m, "Eventos": e, "Áreas": a_df,
            "Fijaciones": f, "Detalle_Parpadeos": p, "Transiciones_AOI": trans,
        }

    g["s"] = g["t"] - inicio
    g["Frame"] = np.floor(g["t"] * fps).astype(int)
    sig = original["t"].shift(-1).loc[original["t"].ge(inicio) & original["t"].lt(fin)].reset_index(drop=True)
    delta = sig - g["t"]
    g["dt"] = (sig.clip(upper=fin) - g["t"]).where(delta.between(0, salto_ms / 1000.0), 0.0)

    valido_escena = g["x"].between(0, 1) & g["y"].between(0, 1)
    g["px"] = (g["x"] * (ancho - 1)).where(valido_escena)
    g["py"] = (g["y"] * (alto - 1)).where(valido_escena)

    en_recorte = valido_escena & g["px"].between(cx1, cx2) & g["py"].between(cy1, cy2)
    g["En_recorte"] = en_recorte

    valido = en_recorte if filtrar_recorte else valido_escena
    g["Área"] = np.where(valido, FUERA, SIN)

    px_arr = g["px"].to_numpy(dtype=float)
    py_arr = g["py"].to_numpy(dtype=float)
    frames_arr = float(f_ini) + g["s"].to_numpy(dtype=float) * float(fps)
    for an in apartados_norm:
        dentro = puntos_en_aoi_temporal(px_arr, py_arr, frames_arr, an)
        g.loc[dentro & g["Área"].eq(FUERA), "Área"] = an["nombre"]

    # Parpadeos y pupilometría dual
    es_parp, _, _, cierres, pup, continuo = detectar_parpadeos_df(g, salto_ms=salto_ms)
    g["Es_parpadeo"] = es_parp
    g["Pupila_mm"] = pup.mean(axis=1)

    base = g.loc[g["s"].lt(0.5), "Pupila_mm"].dropna()
    ref_bloque = (
        float(base.median())
        if len(base)
        else (float(g["Pupila_mm"].median()) if g["Pupila_mm"].notna().any() else np.nan)
    )
    g["Dilatación_Bloque_pct"] = (
        100.0 * (g["Pupila_mm"] / ref_bloque - 1.0)
        if np.isfinite(ref_bloque) and ref_bloque > 0
        else np.nan
    )
    g["Dilatación_Global_pct"] = (
        100.0 * (g["Pupila_mm"] / ref_global - 1.0)
        if np.isfinite(ref_global) and ref_global > 0
        else np.nan
    )

    # Marcar explícitamente parpadeos y conservar contexto del área previa
    g.loc[es_parp, "Área"] = PARPADEO
    g["Área_contexto"] = g["Área"].replace([PARPADEO, SIN], np.nan).ffill().bfill().fillna(FUERA)

    # Sincronizar IMU con cada muestra de mirada
    if not m.empty:
        g_imu = pd.merge_asof(
            g[["t"]],
            m[["t", "Giro_deg_s", "Acel_m_s2"]].sort_values("t"),
            on="t",
            direction="nearest",
            tolerance=0.1,
        )
        g["Vel_Cabeza_deg_s"] = g_imu["Giro_deg_s"].to_numpy()
    else:
        g["Vel_Cabeza_deg_s"] = np.nan

    # Detalle de parpadeos del bloque
    filas_parp = []
    for pid, k, j, dur_ms in cierres:
        filas_parp.append([
            pid,
            round(float(g["s"].iloc[k]), 3),
            round(float(g["s"].iloc[j]), 3),
            round(dur_ms, 1),
            str(g["Área_contexto"].iloc[k]),
        ])
    p = pd.DataFrame(filas_parp, columns=cols_parp)
    n_parp = len(p)
    dur_media_parp = round(float(p["Duración_ms"].mean()), 1) if n_parp else 0.0
    total_cerrados_s = round(float(p["Duración_ms"].sum()) / 1000.0, 3) if n_parp else 0.0
    tasa_parp = round(60.0 * n_parp / dur_bloque, 2) if dur_bloque > 0 else 0.0

    res_parp = {
        "Bloque": b["nombre"], "Frame_Inicio": f_ini, "Frame_Fin": f_fin,
        "Duración_s": round(dur_bloque, 3), "Hubo_Parpadeos": "Sí" if n_parp > 0 else "No",
        "Total_Parpadeos": n_parp, "Tasa_Parpadeos_min": tasa_parp,
        "Duración_Media_Parpadeo_ms": dur_media_parp,
        "Tiempo_Total_Ojos_Cerrados_s": total_cerrados_s,
    }

    # Algoritmo I-VT (Angular 3D °/s o Plano 2D px/s)
    g["Vel_px_s"] = np.hypot(g["px"].diff(), g["py"].diff()) / g["t"].diff().where(continuo)
    g["Vel_deg_s"] = calcular_velocidad_angular(g, continuo)
    tiene_3d = bool(g["Vel_deg_s"].notna().any())
    modo_efectivo = "angular (°/s)" if (modo_ivt == "angular" and tiene_3d) else "píxeles (px/s)"
    col_vel = "Vel_deg_s" if (modo_ivt == "angular" and tiene_3d) else "Vel_px_s"

    lento = g[col_vel].lt(velocidad) & valido
    fij = []
    if lento.any():
        orden = 0
        for _, tramo in g[lento].groupby((~lento).cumsum()):
            k, j = tramo.index[[0, -1]]
            k_ini = max(0, k - 1) if valido.iloc[max(0, k - 1)] else k
            puntos = g.loc[k_ini:j]
            dur = float(puntos["t"].iloc[-1] - puntos["t"].iloc[0])
            if dur + 1e-10 >= minimo_ms / 1000.0:
                orden += 1
                modos = puntos["Área"].mode()
                area_fij = modos.iloc[0] if len(modos) else FUERA
                fij.append([
                    orden,
                    float(puntos["s"].iloc[0]),
                    dur,
                    float(puntos["px"].mean()),
                    float(puntos["py"].mean()),
                    area_fij,
                    float(puntos["Pupila_mm"].mean()) if puntos["Pupila_mm"].notna().any() else np.nan,
                    float(puntos["Z_mm"].mean()) if puntos["Z_mm"].notna().any() else np.nan,
                ])
    f = pd.DataFrame(fij, columns=cols_fij)

    # Sacadas y Matriz de Transiciones AOI
    if len(f) >= 2:
        dx = f["X_px"].diff().dropna()
        dy = f["Y_px"].diff().dropna()
        amp = np.hypot(dx, dy)
        recorrido_px = float(amp.sum())
        n_sacadas = int(len(amp))
        pares = pd.DataFrame({
            "Origen": f["Área"].iloc[:-1].to_numpy(),
            "Destino": f["Área"].iloc[1:].to_numpy(),
        })
        pares = pares[pares["Origen"] != pares["Destino"]]
        if not pares.empty:
            trans = pd.crosstab(pares["Origen"], pares["Destino"]).reset_index()
        else:
            trans = pd.DataFrame()
    else:
        recorrido_px, n_sacadas = 0.0, 0
        trans = pd.DataFrame()

    # Denominador de % por AOI (si filtra por recorte, usamos el tiempo válido dentro del recorte o el bloque si está vacío)
    tiempo_recorte = float(g["dt"][en_recorte].sum())
    denom_pct = tiempo_recorte if (filtrar_recorte and tiempo_recorte > 0) else dur_bloque

    # Métricas completas por AOI
    areas = []
    for nombre in [*nombres, FUERA]:
        en = g["Área"].eq(nombre)
        a_sub, fa = g[en], f[f["Área"].eq(nombre)]
        visitas = int((en & (~en.shift(fill_value=False) | ~continuo)).sum())
        mirada_s = float(a_sub["dt"].sum())
        parp_ap = int(p["Área_asociada"].eq(nombre).sum()) if n_parp else 0
        areas.append([
            nombre,
            mirada_s,
            100.0 * mirada_s / denom_pct if denom_pct > 0 else 0.0,
            a_sub["s"].min() if len(a_sub) else np.nan,
            fa["Inicio_s"].min() if len(fa) else np.nan,
            len(fa),
            float(fa["Duración_s"].mean() * 1000.0) if len(fa) else np.nan,
            visitas,
            max(0, visitas - 1),
            parp_ap,
            a_sub["Pupila_mm"].mean(),
            a_sub["Dilatación_Bloque_pct"].mean(),
            a_sub["Dilatación_Global_pct"].mean(),
            a_sub["Z_mm"].mean(),
            a_sub["Vel_Cabeza_deg_s"].mean(),
        ])
    a_df = pd.DataFrame(areas, columns=cols_areas)

    dt = g["t"].diff()
    positivas = dt[dt.gt(0)]
    resumen = {
        "Bloque": b["nombre"], "Frame_Inicio": f_ini, "Frame_Fin": f_fin, "FPS": fps,
        "Duración_s": dur_bloque, "Muestras": len(g),
        "Mirada_válida_pct": 100.0 * float(valido_escena.mean()),
        "Cobertura_válida_pct": 100.0 * float(g["dt"][valido_escena].sum()) / dur_bloque,
        "Cobertura_recorte_pct": 100.0 * tiempo_recorte / dur_bloque,
        "Recorte_activo": "Sí" if recortado else "No",
        "Filtro_métricas_recorte": "Sí" if filtrar_recorte else "No",
        "Huecos": int((dt > salto_ms / 1000.0).sum()),
        "Tiempos_duplicados": int(dt.eq(0).sum()),
        "Frecuencia_mediana_Hz": float(1.0 / positivas.median()) if len(positivas) else np.nan,
        "Modo_IVT": modo_efectivo,
        "Fijaciones": len(f),
        "Dur_media_fij_ms": float(f["Duración_s"].mean() * 1000.0) if len(f) else np.nan,
        "Sacadas": n_sacadas,
        "Recorrido_visual_px": round(recorrido_px, 1),
        "Hubo_Parpadeos": "Sí" if n_parp > 0 else "No",
        "Parpadeos": n_parp,
        "Parpadeos_por_min": tasa_parp,
        "Dur_media_parp_ms": dur_media_parp,
        "Pupila_base_bloque_mm": ref_bloque,
        "Pupila_base_global_mm": ref_global,
        "Pupila_media_mm": float(g["Pupila_mm"].mean()) if g["Pupila_mm"].notna().any() else np.nan,
        "Giro_medio_deg_s": float(m["Giro_deg_s"].mean()) if len(m) else np.nan,
        "Acel_media_m_s2": float(m["Acel_m_s2"].mean()) if len(m) else np.nan,
        "Eventos": len(e),
    }
    return resumen, res_parp, {
        "Mirada": g, "IMU": m, "Eventos": e, "Áreas": a_df,
        "Fijaciones": f, "Detalle_Parpadeos": p, "Transiciones_AOI": trans,
    }


def recortar_escena_aoi(b: dict, tablas: dict, ancho: int, alto: int) -> dict:
    """Recorta físicamente la escena, mapa de calor, fijaciones y AOIs al marco capturado (ROI o AOIs)."""
    (cx1, cy1, cx2, cy2), recortar = resolver_bbox_recorte(b, ancho, alto)
    apartados = b.get("apartados") or []
    g = tablas["Mirada"]
    f = tablas["Fijaciones"]
    frame = b.get("frame_base")

    vis_w, vis_h = cx2 - cx1, cy2 - cy1
    frame_vis = frame[cy1:cy2, cx1:cx2].copy() if frame is not None else None

    if len(g):
        mask_g = g["px"].between(cx1, cx2) & g["py"].between(cy1, cy2)
        g_vis = g.loc[mask_g, ["px", "py", "dt"]].copy()
        g_vis["px"] = g_vis["px"] - cx1
        g_vis["py"] = g_vis["py"] - cy1
    else:
        g_vis = pd.DataFrame(columns=["px", "py", "dt"])

    if len(f):
        mask_f = f["X_px"].between(cx1, cx2) & f["Y_px"].between(cy1, cy2)
        f_vis = f.loc[mask_f].copy()
        f_vis["X_px"] = f_vis["X_px"] - cx1
        f_vis["Y_px"] = f_vis["Y_px"] - cy1
    else:
        f_vis = f.copy()

    f_ini_b = int(b.get("frame_inicio", 0) or 0)
    fps_b = float(b.get("fps", 25.0) or 25.0)
    ap_vis = [
        trasladar_aoi_a_vista(a, cx1, cy1, vis_w, vis_h, block_f_ini=f_ini_b, block_fps=fps_b)
        for a in apartados
    ]

    # Matriz de calor base (para PNG/PDF) + matriz cruda ligera para suavizado interactivo en tiempo real en JS
    escala = max(1, int(round(max(vis_w, vis_h) / 300)))
    w_hm = max(20, vis_w // escala)
    h_hm = max(20, vis_h // escala)
    matriz_hm = np.zeros((h_hm, w_hm), dtype=np.float32)

    # Grilla interactiva compacta (~160px lado mayor) para suavizado en vivo en Canvas JS
    lado_js = 160
    if vis_w >= vis_h:
        w_js = lado_js
        h_js = max(16, int(round(lado_js * vis_h / max(1, vis_w))))
    else:
        h_js = lado_js
        w_js = max(16, int(round(lado_js * vis_w / max(1, vis_h))))
    grid_raw = np.zeros((h_js, w_js), dtype=np.float32)

    if len(g_vis):
        px_v = g_vis["px"].to_numpy(dtype=np.float32)
        py_v = g_vis["py"].to_numpy(dtype=np.float32)
        dt_v = g_vis["dt"].to_numpy(dtype=np.float32)

        ix = np.clip((px_v / escala).astype(int), 0, w_hm - 1)
        iy = np.clip((py_v / escala).astype(int), 0, h_hm - 1)
        np.add.at(matriz_hm, (iy, ix), dt_v)
        matriz_hm = suavizar_gaussiano(matriz_hm, sigma=max(4.5, max(w_hm, h_hm) / 28.0))
        max_v = float(matriz_hm.max())
        matriz_norm = (matriz_hm / max_v) if max_v > 0 else matriz_hm

        jx = np.clip((px_v * (w_js - 1) / max(1.0, float(vis_w))).astype(int), 0, w_js - 1)
        jy = np.clip((py_v * (h_js - 1) / max(1.0, float(vis_h))).astype(int), 0, h_js - 1)
        np.add.at(grid_raw, (jy, jx), dt_v)
    else:
        matriz_norm = matriz_hm

    return {
        "recortado": recortar,
        "bbox": (cx1, cy1, cx2, cy2),
        "vis_w": vis_w,
        "vis_h": vis_h,
        "frame_vis": frame_vis,
        "g_vis": g_vis,
        "f_vis": f_vis,
        "apartados_vis": ap_vis,
        "matriz_norm": matriz_norm,
        "w_hm": w_hm,
        "h_hm": h_hm,
        "grid_raw": grid_raw,
        "w_js": w_js,
        "h_js": h_js,
    }

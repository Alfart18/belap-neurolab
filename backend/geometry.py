"""Geometría de AOIs estáticas y dinámicas (keyframes con interpolación lineal) y recorte de escena (ROI)."""

from __future__ import annotations

import numpy as np


def _opt_float(val) -> float | None:
    if val is None or val == "":
        return None
    try:
        v = float(val)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _normalizar_keyframes(raw_kfs, tipo: str, expected_vertices: int | None = None) -> list[dict]:
    """Valida, normaliza y ordena keyframes por `frame` (deduplicando frame exacto).

    Para AOIs poligonales (`tipo == 'poly'`), bloquea estrictamente la cantidad y el orden
    de vértices (0..N-1) entre todos los keyframes para garantizar interpolación lineal
    sin deformaciones ni fallos.
    """
    if not isinstance(raw_kfs, list) or not raw_kfs:
        return []
    by_frame: dict[float, dict] = {}
    locked_n = expected_vertices if (expected_vertices is not None and expected_vertices >= 3) else None
    for kf in raw_kfs:
        if not isinstance(kf, dict):
            continue
        f_val = _opt_float(kf.get("frame"))
        if f_val is None:
            continue
        if tipo == "poly":
            pts = kf.get("puntos")
            if not isinstance(pts, list) or len(pts) < 3:
                raise ValueError(
                    f"Keyframe poligonal en frame {f_val} requiere al menos 3 vértices."
                )
            if locked_n is None:
                locked_n = len(pts)
            elif len(pts) != locked_n:
                raise ValueError(
                    f"Cantidad de vértices bloqueada en AOI poligonal dinámica: se esperaban {locked_n} "
                    f"vértices en el mismo orden, pero el frame {f_val} contiene {len(pts)}."
                )
            pts_c = [[float(p[0]), float(p[1])] for p in pts]
            xs = [p[0] for p in pts_c]
            ys = [p[1] for p in pts_c]
            by_frame[f_val] = {
                "frame": f_val,
                "puntos": pts_c,
                "x1": min(xs),
                "y1": min(ys),
                "x2": max(xs),
                "y2": max(ys),
            }
        else:
            try:
                x1, x2 = float(kf["x1"]), float(kf["x2"])
                y1, y2 = float(kf["y1"]), float(kf["y2"])
            except (KeyError, TypeError, ValueError):
                continue
            x1, x2 = min(x1, x2), max(x1, x2)
            y1, y2 = min(y1, y2), max(y1, y2)
            by_frame[f_val] = {
                "frame": f_val,
                "x1": x1,
                "y1": y1,
                "x2": x2,
                "y2": y2,
            }
    return [by_frame[f] for f in sorted(by_frame.keys())]


def normalizar_aoi(area: dict) -> dict:
    """Devuelve un diccionario AOI normalizado (tipo 'rect' o 'poly'), retrocompatible con
    AOIs estáticas y extendido con `start_frame`, `end_frame` y `keyframes`.
    """
    nombre = str(area.get("nombre", "")).strip()
    tipo = str(area.get("tipo") or "").lower().strip()
    puntos = area.get("puntos")

    start_frame = _opt_float(area.get("start_frame"))
    end_frame = _opt_float(area.get("end_frame"))
    if start_frame is not None and end_frame is not None and end_frame < start_frame:
        start_frame, end_frame = end_frame, start_frame

    is_poly = tipo == "poly" or (isinstance(puntos, list) and len(puntos) >= 3)
    tipo_norm = "poly" if is_poly else "rect"
    expected_v = len(puntos) if (is_poly and isinstance(puntos, list) and len(puntos) >= 3) else None
    keyframes = _normalizar_keyframes(area.get("keyframes"), tipo_norm, expected_vertices=expected_v)

    if is_poly:
        if isinstance(puntos, list) and len(puntos) >= 3:
            pts = [[float(p[0]), float(p[1])] for p in puntos]
        elif keyframes:
            pts = [list(p) for p in keyframes[0]["puntos"]]
        else:
            pts = [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        for kf in keyframes:
            xs.extend([kf["x1"], kf["x2"]])
            ys.extend([kf["y1"], kf["y2"]])
        out = {
            "nombre": nombre,
            "tipo": "poly",
            "puntos": pts,
            "x1": min(xs),
            "y1": min(ys),
            "x2": max(xs),
            "y2": max(ys),
        }
        if keyframes:
            out["vertex_count"] = len(pts)
            out["vertex_order_locked"] = True
    else:
        if keyframes and all(area.get(k) is None for k in ("x1", "y1", "x2", "y2")):
            x1, y1, x2, y2 = keyframes[0]["x1"], keyframes[0]["y1"], keyframes[0]["x2"], keyframes[0]["y2"]
        else:
            x1 = float(area.get("x1", 0.0))
            y1 = float(area.get("y1", 0.0))
            x2 = float(area.get("x2", 0.0))
            y2 = float(area.get("y2", 0.0))
            x1, x2 = min(x1, x2), max(x1, x2)
            y1, y2 = min(y1, y2), max(y1, y2)
        env_x1 = min([x1] + [kf["x1"] for kf in keyframes])
        env_y1 = min([y1] + [kf["y1"] for kf in keyframes])
        env_x2 = max([x2] + [kf["x2"] for kf in keyframes])
        env_y2 = max([y2] + [kf["y2"] for kf in keyframes])
        out = {
            "nombre": nombre,
            "tipo": "rect",
            "x1": env_x1,
            "y1": env_y1,
            "x2": env_x2,
            "y2": env_y2,
        }

    if start_frame is not None:
        out["start_frame"] = start_frame
    if end_frame is not None:
        out["end_frame"] = end_frame
    if keyframes:
        out["keyframes"] = keyframes
    return out


def es_aoi_dinamica(area: dict) -> bool:
    """Indica si una AOI tiene rango temporal activo o keyframes."""
    if not isinstance(area, dict):
        return False
    if _opt_float(area.get("start_frame")) is not None:
        return True
    if _opt_float(area.get("end_frame")) is not None:
        return True
    kfs = area.get("keyframes")
    return isinstance(kfs, list) and len(kfs) > 0


def interpolar_aoi_en_frame(area: dict, frame: float) -> dict | None:
    """Devuelve la geometría de una AOI interpolada linealmente en `frame`, o None si está inactiva."""
    a = normalizar_aoi(area)
    f = float(frame)
    sf = a.get("start_frame")
    ef = a.get("end_frame")
    if sf is not None and f < sf:
        return None
    if ef is not None and f > ef:
        return None

    kfs = a.get("keyframes") or []
    if not kfs:
        return a

    if len(kfs) == 1 or f <= kfs[0]["frame"]:
        k = kfs[0]
        res = {"nombre": a["nombre"], "tipo": a["tipo"], "x1": k["x1"], "y1": k["y1"], "x2": k["x2"], "y2": k["y2"]}
        if a["tipo"] == "poly":
            res["puntos"] = [list(p) for p in k["puntos"]]
        return res

    if f >= kfs[-1]["frame"]:
        k = kfs[-1]
        res = {"nombre": a["nombre"], "tipo": a["tipo"], "x1": k["x1"], "y1": k["y1"], "x2": k["x2"], "y2": k["y2"]}
        if a["tipo"] == "poly":
            res["puntos"] = [list(p) for p in k["puntos"]]
        return res

    # Buscar segmento [k0, k1]
    k0, k1 = kfs[0], kfs[-1]
    for i in range(len(kfs) - 1):
        if kfs[i]["frame"] <= f <= kfs[i + 1]["frame"]:
            k0, k1 = kfs[i], kfs[i + 1]
            break

    denom = k1["frame"] - k0["frame"]
    alpha = (f - k0["frame"]) / denom if denom > 1e-12 else 0.0

    if a["tipo"] == "poly":
        p0, p1 = k0["puntos"], k1["puntos"]
        if len(p0) == len(p1):
            pts = [
                [
                    (1.0 - alpha) * p0[idx][0] + alpha * p1[idx][0],
                    (1.0 - alpha) * p0[idx][1] + alpha * p1[idx][1],
                ]
                for idx in range(len(p0))
            ]
        else:
            pts = [list(p) for p in (p0 if alpha < 0.5 else p1)]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return {
            "nombre": a["nombre"],
            "tipo": "poly",
            "puntos": pts,
            "x1": min(xs),
            "y1": min(ys),
            "x2": max(xs),
            "y2": max(ys),
        }

    x1 = (1.0 - alpha) * k0["x1"] + alpha * k1["x1"]
    y1 = (1.0 - alpha) * k0["y1"] + alpha * k1["y1"]
    x2 = (1.0 - alpha) * k0["x2"] + alpha * k1["x2"]
    y2 = (1.0 - alpha) * k0["y2"] + alpha * k1["y2"]
    return {
        "nombre": a["nombre"],
        "tipo": "rect",
        "x1": min(x1, x2),
        "y1": min(y1, y2),
        "x2": max(x1, x2),
        "y2": max(y1, y2),
    }


def normalizar_recorte(recorte: dict | None, ancho: int, alto: int) -> dict | None:
    """Valida y acota un rectángulo explícito de recorte ROI."""
    if not isinstance(recorte, dict):
        return None
    try:
        x1 = max(0, min(ancho, int(round(float(recorte["x1"])))))
        y1 = max(0, min(alto, int(round(float(recorte["y1"])))))
        x2 = max(0, min(ancho, int(round(float(recorte["x2"])))))
        y2 = max(0, min(alto, int(round(float(recorte["y2"])))))
    except (KeyError, TypeError, ValueError):
        return None
    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)
    if x2 - x1 < 10 or y2 - y1 < 10:
        return None
    return {"x1": x1, "y1": y1, "x2": x2, "y2": y2}


def puntos_en_poligono(px: np.ndarray, py: np.ndarray, puntos: list[list[float]]) -> np.ndarray:
    """Algoritmo ray-casting vectorizado en NumPy para puntos 2D dentro de un polígono."""
    n = len(puntos)
    dentro = np.zeros(len(px), dtype=bool)
    if n < 3 or len(px) == 0:
        return dentro

    valido = np.isfinite(px) & np.isfinite(py)
    if not valido.any():
        return dentro

    xv = px[valido]
    yv = py[valido]
    res = np.zeros(len(xv), dtype=bool)

    j = n - 1
    for i in range(n):
        xi, yi = puntos[i]
        xj, yj = puntos[j]
        denom = (yj - yi) if (yj != yi) else 1e-12
        cruza_y = (yi > yv) != (yj > yv)
        x_inter = (xj - xi) * (yv - yi) / denom + xi
        res ^= cruza_y & (xv < x_inter)
        j = i

    dentro[valido] = res
    return dentro


def puntos_en_aoi(px: np.ndarray, py: np.ndarray, area: dict) -> np.ndarray:
    """Evalúa qué coordenadas (px, py) caen dentro de un AOI estático (rectángulo o polígono)."""
    a = normalizar_aoi(area)
    en_bbox = (
        np.isfinite(px)
        & np.isfinite(py)
        & (px >= a["x1"])
        & (px <= a["x2"])
        & (py >= a["y1"])
        & (py <= a["y2"])
    )
    if a["tipo"] == "poly":
        mask = np.zeros(len(px), dtype=bool)
        if en_bbox.any():
            mask[en_bbox] = puntos_en_poligono(px[en_bbox], py[en_bbox], a["puntos"])
        return mask
    return en_bbox


def puntos_en_aoi_temporal(
    px: np.ndarray,
    py: np.ndarray,
    frames: np.ndarray,
    area: dict,
) -> np.ndarray:
    """Evalúa qué puntos de mirada (px, py, frame) caen dentro de un AOI estático o dinámico.
    Para AOIs con keyframes, interpola linealmente la geometría en el instante exacto de cada muestra.
    """
    a = normalizar_aoi(area)
    n = len(px)
    if n == 0:
        return np.zeros(0, dtype=bool)
    if not es_aoi_dinamica(a):
        return puntos_en_aoi(px, py, a)

    fr = np.asarray(frames, dtype=float)
    activo = np.isfinite(px) & np.isfinite(py) & np.isfinite(fr)
    if a.get("start_frame") is not None:
        activo &= fr >= float(a["start_frame"])
    if a.get("end_frame") is not None:
        activo &= fr <= float(a["end_frame"])

    res = np.zeros(n, dtype=bool)
    if not activo.any():
        return res

    kfs = a.get("keyframes") or []
    if len(kfs) == 0:
        res[activo] = puntos_en_aoi(px[activo], py[activo], a)
        return res
    if len(kfs) == 1:
        k0 = kfs[0]
        static_k = {"nombre": a["nombre"], "tipo": a["tipo"], "x1": k0["x1"], "y1": k0["y1"], "x2": k0["x2"], "y2": k0["y2"]}
        if a["tipo"] == "poly":
            static_k["puntos"] = k0["puntos"]
        res[activo] = puntos_en_aoi(px[activo], py[activo], static_k)
        return res

    idx_act = np.flatnonzero(activo)
    fa = fr[idx_act]
    xa = px[idx_act]
    ya = py[idx_act]
    kf_f = np.array([k["frame"] for k in kfs], dtype=float)

    if a["tipo"] == "rect":
        x1_i = np.interp(fa, kf_f, [k["x1"] for k in kfs])
        y1_i = np.interp(fa, kf_f, [k["y1"] for k in kfs])
        x2_i = np.interp(fa, kf_f, [k["x2"] for k in kfs])
        y2_i = np.interp(fa, kf_f, [k["y2"] for k in kfs])
        in_rect = (xa >= np.minimum(x1_i, x2_i)) & (xa <= np.maximum(x1_i, x2_i)) & (ya >= np.minimum(y1_i, y2_i)) & (ya <= np.maximum(y1_i, y2_i))
        res[idx_act] = in_rect
        return res

    # Polígono dinámico: ray-casting vectorizado si todos los keyframes comparten número de vértices
    v_counts = {len(k["puntos"]) for k in kfs}
    if len(v_counts) == 1:
        nv = next(iter(v_counts))
        vx = np.empty((nv, len(idx_act)), dtype=float)
        vy = np.empty((nv, len(idx_act)), dtype=float)
        for v in range(nv):
            vx[v] = np.interp(fa, kf_f, [k["puntos"][v][0] for k in kfs])
            vy[v] = np.interp(fa, kf_f, [k["puntos"][v][1] for k in kfs])
        inside = np.zeros(len(idx_act), dtype=bool)
        j = nv - 1
        for i in range(nv):
            xi, yi = vx[i], vy[i]
            xj, yj = vx[j], vy[j]
            dy = yj - yi
            denom = np.where(dy != 0.0, dy, 1e-12)
            cruza_y = (yi > ya) != (yj > ya)
            x_inter = (xj - xi) * (ya - yi) / denom + xi
            inside ^= cruza_y & (xa < x_inter)
            j = i
        res[idx_act] = inside
        return res

    # Fallback si el usuario cambió número de vértices entre keyframes
    out_act = np.zeros(len(idx_act), dtype=bool)
    for k_i, (xv, yv, fv) in enumerate(zip(xa, ya, fa)):
        geom = interpolar_aoi_en_frame(a, float(fv))
        if geom is not None:
            out_act[k_i] = bool(puntos_en_poligono(np.array([xv]), np.array([yv]), geom["puntos"])[0])
    res[idx_act] = out_act
    return res


def resolver_bbox_recorte(
    bloque: dict, ancho: int, alto: int
) -> tuple[tuple[int, int, int, int], bool]:
    """Determina la caja de recorte (cx1, cy1, cx2, cy2) y si está recortado.

    Prioridad:
    1. Si `recortar_aoi` es False -> escena completa.
    2. Si existe un `recorte` explícito válido (ROI dedicado) -> usar ese marco exacto.
    3. Si hay AOIs definidos -> usar la envolvente exacta de todos los AOIs (incluyendo keyframes).
    4. En caso contrario -> escena completa.
    """
    recortar = bool(bloque.get("recortar_aoi", True))
    if not recortar:
        return (0, 0, ancho, alto), False

    roi = normalizar_recorte(bloque.get("recorte"), ancho, alto)
    if roi is not None:
        return (roi["x1"], roi["y1"], roi["x2"], roi["y2"]), True

    apartados = [normalizar_aoi(a) for a in (bloque.get("apartados") or [])]
    if apartados:
        cx1 = max(0, min(int(round(a["x1"])) for a in apartados))
        cy1 = max(0, min(int(round(a["y1"])) for a in apartados))
        cx2 = min(ancho, max(int(round(a["x2"])) for a in apartados))
        cy2 = min(alto, max(int(round(a["y2"])) for a in apartados))
        if cx2 - cx1 >= 10 and cy2 - cy1 >= 10:
            return (cx1, cy1, cx2, cy2), True

    return (0, 0, ancho, alto), False


def trasladar_aoi_a_vista(
    area: dict,
    cx1: int,
    cy1: int,
    vis_w: int,
    vis_h: int,
    block_f_ini: int | None = None,
    block_fps: float | None = None,
) -> dict:
    """Traslada las coordenadas de un AOI (y todos sus keyframes) al sistema local del recorte."""
    a = normalizar_aoi(area)
    out = {
        "nombre": a["nombre"],
        "tipo": a["tipo"],
        "x1": max(0.0, min(float(vis_w), a["x1"] - cx1)),
        "y1": max(0.0, min(float(vis_h), a["y1"] - cy1)),
        "x2": max(0.0, min(float(vis_w), a["x2"] - cx1)),
        "y2": max(0.0, min(float(vis_h), a["y2"] - cy1)),
    }
    if a["tipo"] == "poly":
        out["puntos"] = [
            [
                round(max(0.0, min(float(vis_w), p[0] - cx1)), 1),
                round(max(0.0, min(float(vis_h), p[1] - cy1)), 1),
            ]
            for p in a["puntos"]
        ]
    if a.get("start_frame") is not None:
        out["start_frame"] = a["start_frame"]
    if a.get("end_frame") is not None:
        out["end_frame"] = a["end_frame"]
    if block_f_ini is not None:
        out["block_f_ini"] = int(block_f_ini)
    if block_fps is not None and block_fps > 0:
        out["block_fps"] = float(block_fps)
    if a.get("keyframes"):
        kfs_vis = []
        for kf in a["keyframes"]:
            k_out = {
                "frame": kf["frame"],
                "x1": round(max(0.0, min(float(vis_w), kf["x1"] - cx1)), 1),
                "y1": round(max(0.0, min(float(vis_h), kf["y1"] - cy1)), 1),
                "x2": round(max(0.0, min(float(vis_w), kf["x2"] - cx1)), 1),
                "y2": round(max(0.0, min(float(vis_h), kf["y2"] - cy1)), 1),
            }
            if a["tipo"] == "poly":
                k_out["puntos"] = [
                    [
                        round(max(0.0, min(float(vis_w), p[0] - cx1)), 1),
                        round(max(0.0, min(float(vis_h), p[1] - cy1)), 1),
                    ]
                    for p in kf["puntos"]
                ]
            kfs_vis.append(k_out)
        out["keyframes"] = kfs_vis
    return out

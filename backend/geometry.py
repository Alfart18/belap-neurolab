"""Geometría de AOIs (rectángulos y polígonos) y recorte de escena (ROI)."""

from __future__ import annotations

import numpy as np


def normalizar_aoi(area: dict) -> dict:
    """Devuelve un diccionario AOI normalizado (tipo 'rect' o 'poly')."""
    nombre = str(area.get("nombre", "")).strip()
    tipo = str(area.get("tipo") or "").lower().strip()
    puntos = area.get("puntos")

    if tipo == "poly" or (isinstance(puntos, list) and len(puntos) >= 3):
        pts = [[float(p[0]), float(p[1])] for p in puntos]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return {
            "nombre": nombre,
            "tipo": "poly",
            "puntos": pts,
            "x1": min(xs),
            "y1": min(ys),
            "x2": max(xs),
            "y2": max(ys),
        }

    x1 = float(area.get("x1", 0.0))
    y1 = float(area.get("y1", 0.0))
    x2 = float(area.get("x2", 0.0))
    y2 = float(area.get("y2", 0.0))
    x1, x2 = min(x1, x2), max(x1, x2)
    y1, y2 = min(y1, y2), max(y1, y2)
    return {
        "nombre": nombre,
        "tipo": "rect",
        "x1": x1,
        "y1": y1,
        "x2": x2,
        "y2": y2,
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
    """Evalúa qué coordenadas (px, py) caen dentro de un AOI (rectángulo o polígono)."""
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


def resolver_bbox_recorte(
    bloque: dict, ancho: int, alto: int
) -> tuple[tuple[int, int, int, int], bool]:
    """Determina la caja de recorte (cx1, cy1, cx2, cy2) y si está recortado.

    Prioridad:
    1. Si `recortar_aoi` es False -> escena completa.
    2. Si existe un `recorte` explícito válido (ROI dedicado) -> usar ese marco exacto.
    3. Si hay AOIs definidos -> usar la envolvente exacta de todos los AOIs.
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


def trasladar_aoi_a_vista(area: dict, cx1: int, cy1: int, vis_w: int, vis_h: int) -> dict:
    """Traslada las coordenadas de un AOI al sistema local del recorte."""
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
    return out

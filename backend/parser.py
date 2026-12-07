"""Lectura y previsualización de sesiones Tobii Pro Glasses 3 (JSONL / GZIP)."""

from __future__ import annotations

import gzip
import json
from pathlib import Path
import numpy as np
import pandas as pd

FUERA = "Fuera de apartados"
SIN = "Sin mirada válida"
PARPADEO = "Parpadeo"
NOMBRES_RESERVADOS = {FUERA, SIN, PARPADEO}


def abrir_texto_auto(ruta: Path):
    with ruta.open("rb") as f:
        comprimido = f.read(2) == b"\x1f\x8b"
    return (gzip.open if comprimido else open)(ruta, "rt", encoding="utf-8-sig")


def registros(carpeta: Path | str, nombre: str, requerido: bool = False):
    carpeta = Path(carpeta)
    rutas = [carpeta / (nombre + ext) for ext in ("", ".gz", ".jsonl", ".jsonl.gz")]
    ruta = next((p for p in rutas if p.is_file()), None)
    if ruta is None:
        if requerido:
            raise ValueError(f"Falta {nombre} en {carpeta}")
        return
    with abrir_texto_auto(ruta) as f:
        for i, linea in enumerate(f, 1):
            if linea.strip():
                try:
                    r = json.loads(linea)
                    if not isinstance(r, dict):
                        raise ValueError()
                except ValueError as e:
                    raise ValueError(f"{ruta.name}, línea {i}: registro JSON inválido.") from e
                yield r


def leer_json_opcional(carpeta: Path | str, nombres: list[str]) -> dict:
    carpeta = Path(carpeta)
    for n in nombres:
        p = carpeta / n
        if p.is_file():
            try:
                with abrir_texto_auto(p) as f:
                    data = json.load(f)
                    if isinstance(data, dict):
                        return data
            except Exception:
                return {}
    return {}


def leer_metadatos(carpeta: Path | str) -> dict:
    carpeta = Path(carpeta)
    part = leer_json_opcional(carpeta, ["participant", "participant.json"])
    rec = leer_json_opcional(carpeta, ["recording.g3", "recording.json"])

    participante = part.get("name") or part.get("id") or ""
    grabacion = rec.get("name") or ""
    fecha = rec.get("created") or ""

    hz = None
    gaze_meta = rec.get("gaze")
    if isinstance(gaze_meta, dict):
        hz = gaze_meta.get("frequency") or gaze_meta.get("samplerate")

    ancho_meta, alto_meta, fps_meta = None, None, None
    sc = rec.get("scenecamera")
    if isinstance(sc, dict):
        res = sc.get("resolution") or sc.get("size")
        if isinstance(res, (list, tuple)) and len(res) >= 2:
            ancho_meta, alto_meta = res[0], res[1]
        fps_meta = sc.get("framerate") or sc.get("fps")

    return {
        "participante": str(participante).strip(),
        "grabacion": str(grabacion).strip(),
        "fecha": str(fecha).strip(),
        "hz_meta": hz,
        "ancho_meta": ancho_meta,
        "alto_meta": alto_meta,
        "fps_meta": float(fps_meta) if fps_meta else 25.0,
    }


def clasificar_evento(data) -> tuple[str, str]:
    """Separa eventos experimentales, triggers TTL (ej. Bitbrain) y eventos internos Tobii."""
    if isinstance(data, dict):
        tag = str(data.get("tag") or "").strip()
        if tag in ("G3TimeSync", "audio", "zoom", "calibrate", "recording"):
            return "sistema", tag
        if "direction" in data and "value" in data:
            return "ttl", f"TTL {data.get('direction')}={data.get('value')}"
        for k in ("tag", "label", "name", "type", "message", "object"):
            if data.get(k):
                val = data.get(k)
                return (
                    "experimento",
                    str(val)[:60]
                    if not isinstance(val, dict)
                    else (tag or json.dumps(val, ensure_ascii=False)[:60]),
                )
        return "experimento", json.dumps(data, ensure_ascii=False)[:60]
    if data is None:
        return "experimento", "Evento"
    return "experimento", str(data)[:60]


def vector(d: dict, clave: str, n: int) -> list:
    v = d.get(clave)
    return v[:n] if isinstance(v, list) and len(v) >= n else [None] * n


def _es_tobii_screen_tsv(carpeta: Path) -> Path | None:
    """Detecta si el archivo de mirada cargado corresponde a un TSV/CSV de Tobii Pro (Spark/Fusion/Spectrum)."""
    for cand in (carpeta / "tobiiscreen.tsv", carpeta / "tobiiscreen.csv"):
        if cand.is_file():
            return cand
    gd = carpeta / "gazedata"
    if gd.is_file():
        try:
            with gd.open("rb") as f:
                head = f.read(64)
            if not head.startswith(b"\x1f\x8b"):
                txt = head.decode("utf-8-sig", errors="ignore").lstrip()
                if txt and not txt.startswith("{"):
                    return gd
        except Exception:
            pass
    return None


def cargar(carpeta: Path | str, origen: float = 0.0):
    carpeta = Path(carpeta)
    tsv_path = _es_tobii_screen_tsv(carpeta)
    if tsv_path is not None:
        from .adapters.tobii_screen import cargar_tobii_screen_tsv

        g, m, ev, _ = cargar_tobii_screen_tsv(tsv_path)
        if origen:
            g["t"] = g["t"] - origen
            if not ev.empty:
                ev["t"] = ev["t"] - origen
        return g, m, ev

    gaze, imu, eventos = [], [], []
    for r in registros(carpeta, "gazedata", True):
        if r.get("type") not in (None, "gaze"):
            continue
        d = r.get("data") or {}
        der = d.get("eyeright") or d.get("eyedright") or {}
        gaze.append([
            r.get("timestamp"),
            *vector(d, "gaze2d", 2),
            *vector(d, "gaze3d", 3),
            (d.get("eyeleft") or {}).get("pupildiameter"),
            der.get("pupildiameter"),
        ])
    for r in registros(carpeta, "imudata"):
        d = r.get("data") or {}
        imu.append([r.get("timestamp"), *vector(d, "gyroscope", 3), *vector(d, "accelerometer", 3)])
    for r in registros(carpeta, "eventdata"):
        d = r.get("data")
        cat, etiq = clasificar_evento(d)
        eventos.append([r.get("timestamp"), cat, etiq, json.dumps(d, ensure_ascii=False)])

    def ordenar(filas, columnas, texto_cols=("Categoría", "Evento", "Detalle")):
        df = pd.DataFrame(filas, columns=columnas)
        for c in columnas:
            if c not in texto_cols:
                df[c] = pd.to_numeric(df[c], errors="coerce").replace([np.inf, -np.inf], np.nan)
        df["t"] = df["t"] - origen
        return df.dropna(subset=["t"]).sort_values("t", kind="stable").reset_index(drop=True)

    g = ordenar(gaze, ["t", "x", "y", "X_mm", "Y_mm", "Z_mm", "Izq_mm", "Der_mm"])
    if g.empty:
        raise ValueError("No hay muestras de mirada con tiempo válido.")
    m = ordenar(imu, ["t", "gx", "gy", "gz", "ax", "ay", "az"])
    for pref, col in [("g", "Giro_deg_s"), ("a", "Acel_m_s2")]:
        if len(m):
            m[col] = np.linalg.norm(m[[pref + c for c in "xyz"]].to_numpy(dtype=float), axis=1)
        else:
            m[col] = pd.Series(dtype=float)
    ev = ordenar(eventos, ["t", "Categoría", "Evento", "Detalle"])
    return g, m, ev


def detectar_parpadeos_df(g: pd.DataFrame, salto_ms: float = 75.0):
    """Detecta pérdidas bilaterales pupilares entre 70 ms y 500 ms delimitadas por muestras válidas."""
    pup = g[["Izq_mm", "Der_mm"]].where(g[["Izq_mm", "Der_mm"]].gt(0))
    ausente = pup.isna().all(axis=1)
    continuo = g["t"].diff().gt(0) & g["t"].diff().le(salto_ms / 1000.0)
    es_parp = pd.Series(False, index=g.index)
    id_parp = pd.Series(np.nan, index=g.index)
    dur_parp = pd.Series(np.nan, index=g.index)
    cierres = []

    if ausente.any():
        pid = 0
        for _, tramo in g[ausente].groupby((~ausente | ~continuo).cumsum()):
            k, j = tramo.index[[0, -1]]
            if k == 0 or j + 1 >= len(g) or not continuo.loc[k : j + 1].all():
                continue
            if ausente.iloc[k - 1] or ausente.iloc[j + 1]:
                continue
            dur = float(g["t"].iloc[j + 1] - g["t"].iloc[k])
            if 0.07 - 1e-10 <= dur <= 0.50 + 1e-10:
                pid += 1
                es_parp.loc[k:j] = True
                id_parp.loc[k:j] = pid
                dur_parp.loc[k:j] = round(dur * 1000.0, 1)
                cierres.append((pid, k, j, dur * 1000.0))
    return es_parp, id_parp, dur_parp, cierres, pup, continuo


def extraer_preview(carpeta: Path | str, max_puntos: int = 18000) -> dict:
    meta = leer_metadatos(carpeta)
    g, m, ev = cargar(carpeta, origen=0.0)
    dt = g["t"].diff()
    pos = dt[dt.gt(0)]
    hz_est = round(float(1.0 / pos.median()), 1) if len(pos) else meta.get("hz_meta")
    tiene_3d = bool(g[["X_mm", "Y_mm", "Z_mm"]].notna().all(axis=1).sum() >= 2)
    t_min = float(g["t"].min())
    t_max = float(g["t"].max())
    origen_sugerido = round(t_min, 3) if t_min > 10.0 else 0.0

    _, _, _, cierres_glob, pup, _ = detectar_parpadeos_df(g)
    dur_glob = max(t_max - t_min, 0.1)
    tasa_parp_glob = round(len(cierres_glob) / (dur_glob / 60.0), 1) if dur_glob > 0 else 0.0
    pup_media = pup.mean(axis=1)
    val_glob = g["x"].between(0, 1) & g["y"].between(0, 1)
    calidad_glob = round(100.0 * float(val_glob.mean()), 1) if len(g) else 0.0

    conteo_ev = ev["Categoría"].value_counts().to_dict() if not ev.empty else {}

    meta.update({
        "hz": hz_est,
        "muestras": int(len(g)),
        "calidad_global_pct": calidad_glob,
        "tiene_imu": bool(len(m) > 0),
        "tiene_eventos": bool(len(ev) > 0),
        "tiene_3d": tiene_3d,
        "t_min": round(t_min, 3),
        "t_max": round(t_max, 3),
        "duracion_gaze": round(max(t_max - origen_sugerido, 0.1), 3),
        "origen_sugerido": origen_sugerido,
        "parpadeos_globales": int(len(cierres_glob)),
        "tasa_parpadeos_global": tasa_parp_glob,
        "conteo_eventos": {
            "experimento": int(conteo_ev.get("experimento", 0)),
            "ttl": int(conteo_ev.get("ttl", 0)),
            "sistema": int(conteo_ev.get("sistema", 0)),
        },
    })

    if len(g) > max_puntos:
        idx = np.linspace(0, len(g) - 1, max_puntos, dtype=int)
        gs = g.iloc[idx]
        ps = pup_media.iloc[idx]
    else:
        gs = g
        ps = pup_media

    val = gs["x"].between(0, 1) & gs["y"].between(0, 1)
    t_list = [round(float(v), 3) for v in gs["t"].to_numpy()]
    x_list = [round(float(v), 4) if ok else None for v, ok in zip(gs["x"].to_numpy(), val.to_numpy())]
    y_list = [round(float(v), 4) if ok else None for v, ok in zip(gs["y"].to_numpy(), val.to_numpy())]
    p_list = [round(float(v), 2) if np.isfinite(v) else None for v in ps.to_numpy()]
    z_list = [round(float(v), 0) if np.isfinite(v) else None for v in gs["Z_mm"].to_numpy()]

    eventos_list = [
        {"t": round(float(row.t), 3), "cat": str(row.Categoría), "label": str(row.Evento)[:60]}
        for row in ev.itertuples(index=False)
    ]

    return {
        "meta": meta,
        "gaze": {"t": t_list, "x": x_list, "y": y_list, "pup": p_list, "z": z_list},
        "eventos": eventos_list,
    }


def bloques_desde_eventos_df(
    ev_df: pd.DataFrame,
    duracion_total: float,
    apartados_base=None,
    categorias=("experimento",),
    fps: float = 25.0,
    recorte=None,
    recortar_aoi: bool = True,
    filtrar_metricas_recorte: bool = False,
) -> list[dict]:
    apartados_base = apartados_base or []
    extra = {
        "recorte": recorte,
        "recortar_aoi": recortar_aoi,
        "filtrar_metricas_recorte": filtrar_metricas_recorte,
    }
    if ev_df.empty:
        return [{
            "nombre": "Grabación completa",
            "t_ini": 0.0,
            "t_fin": float(duracion_total),
            "frame_inicio": 0,
            "frame_fin": max(0, int(round(duracion_total * fps)) - 1),
            "fps": fps,
            "apartados": apartados_base,
            **extra,
        }]
    sub = ev_df[ev_df["Categoría"].isin(categorias)] if categorias else ev_df
    if sub.empty and "ttl" not in categorias:
        sub = ev_df[ev_df["Categoría"].isin(["experimento", "ttl"])]
    validos = sub[(sub["t"] >= 0) & (sub["t"] < duracion_total)].sort_values("t")
    if validos.empty:
        return [{
            "nombre": "Grabación completa",
            "t_ini": 0.0,
            "t_fin": float(duracion_total),
            "frame_inicio": 0,
            "frame_fin": max(0, int(round(duracion_total * fps)) - 1),
            "fps": fps,
            "apartados": apartados_base,
            **extra,
        }]

    puntos = []
    for row in validos.itertuples(index=False):
        if not puntos or abs(float(row.t) - puntos[-1][0]) >= 0.08:
            puntos.append((float(row.t), str(row.Evento)[:50]))

    bloques = []
    if puntos[0][0] > 0.5:
        t1 = puntos[0][0]
        bloques.append({
            "nombre": "Pre-evento",
            "t_ini": 0.0,
            "t_fin": t1,
            "frame_inicio": 0,
            "frame_fin": max(0, int(round(t1 * fps)) - 1),
            "fps": fps,
            "apartados": apartados_base,
            **extra,
        })
    for i, (t_ini, label) in enumerate(puntos):
        t_fin = puntos[i + 1][0] if i + 1 < len(puntos) else float(duracion_total)
        if t_fin - t_ini >= 0.1:
            bloques.append({
                "nombre": f"{i + 1}. {label}",
                "t_ini": t_ini,
                "t_fin": t_fin,
                "frame_inicio": int(round(t_ini * fps)),
                "frame_fin": max(int(round(t_ini * fps)), int(round(t_fin * fps)) - 1),
                "fps": fps,
                "apartados": apartados_base,
                **extra,
            })
    return bloques

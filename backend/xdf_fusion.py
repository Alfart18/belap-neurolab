"""Fusión multimodal entre Tobii Pro Glasses 3 y archivos XDF de LabRecorder."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import tempfile
import numpy as np
import pandas as pd

from .xdf_io import read_xdf, summarize_xdf


def estimar_offset_xdf(ev_tobii: pd.DataFrame | None, xdf_data: dict | None) -> dict:
    """Estima el desfase temporal (segundos) entre Tobii G3 y el reloj relativo del XDF."""
    if not xdf_data:
        return {"offset_s": 0.0, "metodo": "sin_xdf", "detalle": "Sin archivo XDF."}

    t0_xdf = float(xdf_data.get("t_min") or 0.0)
    xdf_markers = []
    for st in xdf_data.get("streams", []):
        if st["info"]["channel_format"] == "string" or st["info"]["type"] == "Markers":
            for ts, row in zip(st["time_stamps"], st["time_series"]):
                lbl = str(row[0] if isinstance(row, list) and row else row).strip()
                if lbl and lbl not in ("REC_START", "REC_STOP"):
                    xdf_markers.append((float(ts - t0_xdf), lbl))

    if ev_tobii is not None and not ev_tobii.empty and xdf_markers:
        sub = ev_tobii[ev_tobii["Categoría"].isin(["experimento", "ttl"])]
        if not sub.empty:
            t_tobii_0 = float(sub["t"].iloc[0])
            t_xdf_0 = float(xdf_markers[0][0])
            offset = round(t_xdf_0 - t_tobii_0, 3)
            return {
                "offset_s": offset,
                "metodo": "marcador_comun",
                "detalle": f"Alineado por primer evento: Tobii ({t_tobii_0:.2f}s) ↔ XDF '{xdf_markers[0][1]}' ({t_xdf_0:.2f}s).",
            }

    return {
        "offset_s": 0.0,
        "metodo": "inicio_comun",
        "detalle": "Alineación por inicio común (t=0). Puedes ajustar el offset manualmente si hubo desfase.",
    }


def _seleccionar_canales_clave(xdf_data: dict, max_total_cols: int = 6) -> list[dict]:
    """Selecciona canales representativos de streams numéricos XDF (EEG, GSR, HR, etc.)."""
    sel = []
    for st in xdf_data.get("streams", []):
        info = st["info"]
        if info["channel_format"] == "string":
            continue
        arr = st["time_series"]
        if not isinstance(arr, np.ndarray) or arr.ndim != 2 or len(arr) == 0:
            continue
        sname = info["name"]
        stype = info["type"]
        # Para streams con muchos canales (ej. EEG), añadir promedio RMS/medio + hasta 2 canales
        n_ch = arr.shape[1]
        if stype.upper() == "EEG" and n_ch >= 2:
            sel.append({
                "stream": st,
                "col_name": f"{sname}_RMS",
                "label": f"{sname} (RMS)",
                "unit": info["channel_units"][0] if info["channel_units"] else "uV",
                "mode": "rms",
                "ch_idx": 0,
            })
        else:
            take = min(n_ch, 2)
            for ci in range(take):
                lbl = info["channel_labels"][ci] if ci < len(info["channel_labels"]) else f"Ch{ci + 1}"
                unit = info["channel_units"][ci] if ci < len(info["channel_units"]) else ""
                sel.append({
                    "stream": st,
                    "col_name": f"{sname}_{lbl}",
                    "label": f"{lbl} ({unit})" if unit else lbl,
                    "unit": unit,
                    "mode": "ch",
                    "ch_idx": ci,
                })
        if len(sel) >= max_total_cols:
            break
    return sel[:max_total_cols]


def fusionar_xdf_en_bloque(
    g: pd.DataFrame,
    a_df: pd.DataFrame,
    resumen: dict,
    b: dict,
    xdf_data: dict | None,
    xdf_offset_s: float = 0.0,
) -> dict:
    """Sincroniza streams XDF con un bloque Tobii G3: enriquece `a_df`, `resumen` y series temporales."""
    if not xdf_data or not xdf_data.get("streams"):
        return {"streams_temporal": [], "xdf_markers": [], "xdf_resumen_df": pd.DataFrame()}

    t0_xdf = float(xdf_data.get("t_min") or 0.0)
    inicio, fin = float(b["t_ini"]), float(b["t_fin"])
    canales = _seleccionar_canales_clave(xdf_data, max_total_cols=6)

    streams_temporal = []
    resumen_rows = []
    xdf_markers = []

    # 1. Extraer marcadores XDF dentro del bloque
    for st in xdf_data["streams"]:
        if st["info"]["channel_format"] == "string":
            ts_al = st["time_stamps"] - t0_xdf - xdf_offset_s
            for t_v, row in zip(ts_al, st["time_series"]):
                if inicio <= t_v < fin:
                    lbl = str(row[0] if isinstance(row, list) and row else row)
                    xdf_markers.append({"s": round(float(t_v - inicio), 3), "stream": st["info"]["name"], "label": lbl})

    # 2. Sincronizar cada canal clave con el bloque y con las muestras de mirada (AOI)
    for item in canales:
        st = item["stream"]
        ts_al = st["time_stamps"] - t0_xdf - xdf_offset_s
        mask = (ts_al >= inicio) & (ts_al < fin)
        if not mask.any():
            continue
        ts_sub = ts_al[mask]
        arr_sub = st["time_series"][mask]
        if item["mode"] == "rms":
            vals = np.sqrt(np.nanmean(np.square(arr_sub), axis=1))
        else:
            vals = arr_sub[:, item["ch_idx"]]

        valid = vals[np.isfinite(vals)]
        if len(valid) == 0:
            continue

        col_key = item["col_name"]
        resumen[f"XDF_{col_key}_media"] = round(float(np.mean(valid)), 3)
        resumen_rows.append({
            "Stream": st["info"]["name"],
            "Tipo": st["info"]["type"],
            "Canal": item["label"],
            "Muestras": int(len(valid)),
            "Media": round(float(np.mean(valid)), 3),
            "DE": round(float(np.std(valid)), 3),
            "Min": round(float(np.min(valid)), 3),
            "Max": round(float(np.max(valid)), 3),
        })

        # Submuestrear curva para gráfico temporal multimodal
        s_rel = ts_sub - inicio
        if len(s_rel) > 1600:
            idx = np.linspace(0, len(s_rel) - 1, 1600, dtype=int)
            s_rel, vals_p = s_rel[idx], vals[idx]
        else:
            vals_p = vals
        streams_temporal.append({
            "name": f"{st['info']['name']} · {item['label']}",
            "type": st["info"]["type"],
            "unit": item["unit"],
            "s": [round(float(x), 3) for x in s_rel],
            "y": [round(float(y), 4) if np.isfinite(y) else None for y in vals_p],
        })

        # Alinear con cada muestra de mirada para calcular promedio por AOI
        if len(g):
            df_sig = pd.DataFrame({"t": ts_sub, "v": vals}).sort_values("t")
            merged = pd.merge_asof(
                g[["t"]].sort_values("t"),
                df_sig,
                on="t",
                direction="nearest",
                tolerance=0.2,
            )
            g_col = merged["v"].to_numpy()
            aoi_means = []
            for area_name in a_df["Área"]:
                en = g["Área"].eq(area_name).to_numpy()
                sub_v = g_col[en]
                sub_v = sub_v[np.isfinite(sub_v)]
                aoi_means.append(round(float(np.mean(sub_v)), 3) if len(sub_v) else np.nan)
            a_df[f"XDF_{col_key}"] = aoi_means

    return {
        "streams_temporal": streams_temporal,
        "xdf_markers": xdf_markers,
        "xdf_resumen_df": pd.DataFrame(resumen_rows),
    }


def extraer_datos_tobii_desde_xdf(xdf_data: dict):
    """Si un archivo XDF contiene un stream de tipo Gaze, lo adapta al formato (g, m, ev) del motor Tobii."""
    t0 = float(xdf_data.get("t_min") or 0.0)
    gaze_st = None
    for st in xdf_data.get("streams", []):
        t_low = (st["info"]["type"] or "").lower()
        n_low = (st["info"]["name"] or "").lower()
        if "gaze" in t_low or "eyetrack" in t_low or "tobii" in n_low:
            if st["info"]["channel_format"] != "string" and st["sample_count"] >= 2:
                gaze_st = st
                break
    if gaze_st is None:
        return None

    ts = gaze_st["time_stamps"] - t0
    arr = gaze_st["time_series"]
    n, nch = arr.shape
    labels = [str(l).lower() for l in gaze_st["info"].get("channel_labels", [])]

    def find_col(patterns, default_idx=None, exclude=()):
        for i, l in enumerate(labels):
            if exclude and any(ex in l for ex in exclude):
                continue
            if any(p in l for p in patterns):
                return arr[:, i].astype(np.float64, copy=False)
        if default_idx is not None and default_idx < nch:
            return arr[:, default_idx].astype(np.float64, copy=False)
        return np.full(n, np.nan, dtype=np.float64)

    # Soporte nativo binocular para Tobii Pro Spark (9 canales: gaze_x_left/right, gaze_y_left/right, validity_left/right)
    has_binoc = ("gaze_x_left" in labels) and ("gaze_x_right" in labels)
    if has_binoc:
        xl = find_col(["gaze_x_left"])
        yl = find_col(["gaze_y_left"])
        xr = find_col(["gaze_x_right"])
        yr = find_col(["gaze_y_right"])
        vl = find_col(["validity_left"])
        vr = find_col(["validity_right"])
        if np.isfinite(vl).any():
            xl = np.where(vl >= 0.5, xl, np.nan)
            yl = np.where(vl >= 0.5, yl, np.nan)
        if np.isfinite(vr).any():
            xr = np.where(vr >= 0.5, xr, np.nan)
            yr = np.where(vr >= 0.5, yr, np.nan)
        cnt_x = np.isfinite(xl).astype(np.float64) + np.isfinite(xr).astype(np.float64)
        cnt_y = np.isfinite(yl).astype(np.float64) + np.isfinite(yr).astype(np.float64)
        gx = np.where(cnt_x > 0, (np.nan_to_num(xl, nan=0.0) + np.nan_to_num(xr, nan=0.0)) / np.maximum(cnt_x, 1.0), np.nan)
        gy = np.where(cnt_y > 0, (np.nan_to_num(yl, nan=0.0) + np.nan_to_num(yr, nan=0.0)) / np.maximum(cnt_y, 1.0), np.nan)
        # Mantener convención estricta normalizada [0.0, 1.0] (igual que importación TSV/CSV)
        gx = np.where((gx >= 0.0) & (gx <= 1.0), gx, np.nan)
        gy = np.where((gy >= 0.0) & (gy <= 1.0), gy, np.nan)
        pup_l = find_col(["pupil_left", "pupil_l", "pup_l"])
        pup_r = find_col(["pupil_right", "pupil_r", "pup_r"])
        z_mm = find_col(["gaze_z", "z_mm", "depth"])
    else:
        gx = find_col(["gaze_x", "gazex", "x"], 0, exclude=("validity", "pupil", "device"))
        gy = find_col(["gaze_y", "gazey", "y"], 1, exclude=("validity", "pupil", "device"))
        gx = np.where((gx >= 0.0) & (gx <= 1.0), gx, np.nan)
        gy = np.where((gy >= 0.0) & (gy <= 1.0), gy, np.nan)
        pup_l = find_col(["pupil_left", "pupil_l", "pup_l"], 2 if nch >= 3 else None, exclude=("gaze", "validity"))
        pup_r = find_col(["pupil_right", "pupil_r", "pup_r"], 3 if nch >= 4 else None, exclude=("gaze", "validity"))
        z_mm = find_col(["gaze_z", "z_mm", "depth"], 4 if (nch >= 5 and "pupil_left" not in labels) else None)

    g = pd.DataFrame({
        "t": ts,
        "x": gx,
        "y": gy,
        "X_mm": np.full(n, np.nan),
        "Y_mm": np.full(n, np.nan),
        "Z_mm": z_mm,
        "Izq_mm": pup_l,
        "Der_mm": pup_r,
    }).sort_values("t", kind="stable").reset_index(drop=True)

    m = pd.DataFrame(columns=["t", "gx", "gy", "gz", "ax", "ay", "az", "Giro_deg_s", "Acel_m_s2"])

    ev_rows = []
    for st in xdf_data.get("streams", []):
        if st["info"]["channel_format"] == "string" or st["info"]["type"] == "Markers":
            for t_v, row in zip(st["time_stamps"] - t0, st["time_series"]):
                lbl = str(row[0] if isinstance(row, list) and row else row).strip()
                if lbl:
                    ev_rows.append([float(t_v), "experimento", lbl[:60], json.dumps({"stream": st["info"]["name"], "marker": lbl}, ensure_ascii=False)])
    ev = pd.DataFrame(ev_rows, columns=["t", "Categoría", "Evento", "Detalle"]).sort_values("t", kind="stable").reset_index(drop=True)
    return g, m, ev


def exportar_xdf_solo(xdf_path: Path, destino: Path) -> dict:
    """Exporta un informe de Estudio para un archivo `.xdf` puro (sin stream Gaze)."""
    from .biometrics import calcular_sennsmetrics_bloque
    from .exporter import _limpiar_json, estilizar_excel, pagina, tabla_html

    xdf_data = read_xdf(xdf_path, synchronize_clocks=True)
    resumen_xdf = summarize_xdf(xdf_data, max_preview_pts=1800)
    b_stub = {"nombre": xdf_path.stem, "t_ini": 0.0, "t_fin": max(0.2, float(resumen_xdf["duration_s"]))}
    sm_xdf = calcular_sennsmetrics_bloque(pd.DataFrame(), pd.DataFrame(), {}, b_stub, xdf_data=xdf_data, xdf_offset_s=0.0)

    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destino) as temp:
        raiz = Path(temp) / "informe"
        raiz.mkdir()

        # Tabla resumen de streams y canales
        rows_st = []
        for s in resumen_xdf["streams"]:
            if s["channel_stats"]:
                for ch in s["channel_stats"]:
                    rows_st.append({
                        "Stream": s["name"], "Tipo": s["type"], "Hz_ef": s["effective_srate"],
                        "Muestras": s["sample_count"], "Canal": ch["label"], "Unidad": ch["unit"],
                        "Media": ch["mean"], "DE": ch["std"], "Min": ch["min"], "Max": ch["max"],
                    })
            else:
                rows_st.append({
                    "Stream": s["name"], "Tipo": s["type"], "Hz_ef": s["effective_srate"],
                    "Muestras": s["sample_count"], "Canal": "Eventos", "Unidad": "",
                    "Media": None, "DE": None, "Min": None, "Max": None,
                })
        df_streams = pd.DataFrame(rows_st)
        df_markers = pd.DataFrame(resumen_xdf["markers"])

        with pd.ExcelWriter(raiz / "resumen_xdf.xlsx", engine="openpyxl") as w:
            df_streams.to_excel(w, sheet_name="Streams_XDF", index=False)
            if not df_markers.empty:
                df_markers.to_excel(w, sheet_name="Marcadores", index=False)
            estilizar_excel(w)

        # Construir bloque único multimodal para abrir nativamente en el Estudio
        xdf_curves = []
        for s in resumen_xdf["streams"]:
            prev = s.get("preview")
            if prev and prev.get("channels"):
                for ch in prev["channels"][:3]:
                    xdf_curves.append({
                        "name": f"{s['name']} · {ch['label']}",
                        "type": s["type"],
                        "unit": ch["unit"],
                        "s": prev["t"],
                        "y": ch["y"],
                    })

        bloque_xdf = {
            "index": 1,
            "slug": "bloque_01",
            "nombre": f"Sesión XDF · {xdf_path.stem}",
            "t_ini": 0.0,
            "t_fin": resumen_xdf["duration_s"],
            "resumen": {
                "Bloque": xdf_path.stem,
                "Frame_Inicio": 0, "Frame_Fin": 0, "FPS": 0,
                "Duración_s": resumen_xdf["duration_s"],
                "Cobertura_válida_pct": 100.0,
                "Fijaciones": 0, "Parpadeos": 0, "Parpadeos_por_min": 0.0,
                "Pupila_media_mm": None, "Giro_medio_deg_s": None,
                "Streams_XDF": len(resumen_xdf["streams"]),
                "Marcadores_XDF": len(resumen_xdf["markers"]),
            },
            "resumen_parpadeos": {},
            "vista": {
                "recortado": False, "bbox": [0, 0, 1280, 720],
                "vis_w": 1280, "vis_h": 720,
                "escena_url": None, "mapa_png_url": None,
                "apartados": [], "fijaciones_vis": [],
                "w_js": 0, "h_js": 0, "grid_raw": [],
            },
            "areas": [],
            "fijaciones": [],
            "parpadeos": [],
            "eventos": [
                {"t": m["t_rel"], "Categoría": "xdf", "Evento": m["label"], "Detalle": m["stream"]}
                for m in resumen_xdf["markers"]
            ],
            "transiciones": {"columns": [], "rows": []},
            "temporal": {
                "gaze_s": [], "pup_izq": [], "pup_der": [], "pup_med": [], "area": [], "z_mm": [],
                "imu_s": [], "giro": [],
                "ev_s": [m["t_rel"] for m in resumen_xdf["markers"]],
                "ev_lbl": [f"[{m['stream']}] {m['label']}" for m in resumen_xdf["markers"]],
                "xdf_streams": xdf_curves,
                "total_muestras": sum(s["sample_count"] for s in resumen_xdf["streams"]),
            },
            "xdf_resumen": rows_st,
            "sennsmetrics": sm_xdf,
        }

        studio_data = _limpiar_json({
            "tipo": "xdf",
            "creado": datetime.now().isoformat(timespec="seconds"),
            "titulo": f"XDF · {xdf_path.stem}",
            "subtitulo": f"{len(resumen_xdf['streams'])} streams LSL · {resumen_xdf['duration_s']:.1f} s · {len(resumen_xdf['markers'])} marcadores",
            "meta": {"participante": xdf_path.stem, "grabacion": xdf_path.name},
            "parametros": {},
            "interpretacion": [
                f"Archivo XDF '{xdf_path.name}' cargado con {len(resumen_xdf['streams'])} stream(s) LSL sincronizados ({resumen_xdf['duration_s']:.2f} s).",
                f"Se registraron {len(resumen_xdf['markers'])} marcadores temporales.",
                "Puedes inspeccionar todas las señales sincronizadas en la pestaña 'Series Temporales' o combinar este XDF con una carpeta de Tobii G3 en '1. Preparación'.",
            ],
            "totales": rows_st,
            "parpadeos_totales": [],
            "bloques": [bloque_xdf],
            "archivos": {"html": "index.html", "excel": "resumen_xdf.xlsx", "pdf": None, "parametros": None},
        })
        (raiz / "data.json").write_text(json.dumps(studio_data, ensure_ascii=False), encoding="utf-8")

        cuerpo = (
            '<div style="margin-bottom:14px"><a class="btn-link" href="resumen_xdf.xlsx" download>⬇ Descargar Excel XDF (.xlsx)</a></div>'
            "<section><h2>Streams LSL grabados</h2>" + tabla_html(df_streams) + "</section>"
            '<section style="margin-top:16px"><h2>Marcadores</h2>' + tabla_html(df_markers) + "</section>"
        )
        (raiz / "index.html").write_text(pagina(f"Informe XDF · {xdf_path.name}", cuerpo), encoding="utf-8")

        final = destino / datetime.now().strftime("xdf_%Y%m%d_%H%M%S_%f")
        raiz.rename(final)

    rep_id = final.name
    return {
        "report_id": rep_id,
        "url": f"informes/{rep_id}/index.html",
        "data_url": f"informes/{rep_id}/data.json",
        "excel": f"informes/{rep_id}/resumen_xdf.xlsx",
        "pdf": None,
        "has_gaze": False,
    }

"""Procesamiento por lotes (Batch) de sesiones Tobii para BELAP."""

from __future__ import annotations

from html import escape
from pathlib import Path
import shutil

import numpy as np
import pandas as pd
from PIL import Image

from .analysis import analizar, recortar_escena_aoi
from .biometrics import calcular_sennsmetrics_bloque
from .exporter import (
    construir_payload_bloque,
    informe_bloque,
    pagina,
    tabla_html,
)
from .parser import bloques_desde_eventos_df, cargar, leer_metadatos
from .rendering import (
    generar_pdf_detallado,
    render_barras_aoi_png,
    render_mapa_png,
    render_temporal_png,
)


def procesar_item_lote(
    idx: int,
    idx_dir: Path,
    out_dir: Path,
    req: dict,
    frame_base,
) -> tuple[dict, dict]:
    """Ejecuta el pipeline completo de una sesión dentro de un lote."""
    vel, minimo, salto, origen = map(float, req["params"])
    modo_ivt = req.get("modo_ivt", "angular")
    fps = float(req.get("fps") or 25.0)
    ancho, alto = int(req["ancho"]), int(req["alto"])
    etiqueta = str(req.get("etiqueta") or f"Sesión_{idx + 1}")
    recorte = req.get("recorte")
    recortar_aoi = bool(req.get("recortar_aoi", True))
    filtrar_metricas = bool(req.get("filtrar_metricas_recorte", False))

    meta = leer_metadatos(idx_dir)
    if not meta.get("participante"):
        meta["participante"] = etiqueta
    if meta.get("fps_meta"):
        fps = float(meta["fps_meta"])
    datos = cargar(idx_dir, origen)
    g_df, _, ev_df = datos
    dur_total = float(req["duracion"]) if req.get("duracion") else float(max(g_df["t"].max(), 0.1))
    apartados = req.get("apartados") or []
    cats = tuple(req.get("categorias") or ["experimento"])

    if req.get("usar_eventos") and not ev_df.empty:
        bloques = bloques_desde_eventos_df(
            ev_df, dur_total, apartados, categorias=cats, fps=fps,
            recorte=recorte, recortar_aoi=recortar_aoi,
            filtrar_metricas_recorte=filtrar_metricas,
        )
    else:
        bloques = [{
            "nombre": "Grabación completa", "t_ini": 0.0, "t_fin": dur_total,
            "frame_inicio": 0, "frame_fin": max(0, int(round(dur_total * fps)) - 1),
            "fps": fps, "apartados": apartados, "recorte": recorte,
            "recortar_aoi": recortar_aoi, "filtrar_metricas_recorte": filtrar_metricas,
        }]

    for b in bloques:
        b["frame_base"] = frame_base

    ses_slug = f"sesion_{idx + 1:03d}"
    ses_out = out_dir / ses_slug
    ses_out.mkdir(exist_ok=True)
    totales, parp_totales, hojas_ses, enlaces_ses, detalles_pdf, bloques_payload = [], [], {}, [], [], []

    for bi, b in enumerate(bloques, 1):
        r, rp, tablas = analizar(datos, b, ancho, alto, vel, minimo, salto, modo_ivt=modo_ivt)
        r["N_bloque"], r["Participante"] = bi, meta["participante"]
        rp["N_bloque"], rp["Participante"] = bi, meta["participante"]
        totales.append(r)
        parp_totales.append(rp)
        slug = f"bloque_{bi:02d}"
        sub = ses_out / slug
        sub.mkdir()
        for k, df in tablas.items():
            if df is not None:
                df.to_csv(sub / (k + ".csv"), index=False, encoding="utf-8-sig")
                if k not in ("IMU", "Mirada", "Transiciones_AOI") and not df.empty:
                    hojas_ses.setdefault(k, []).append(
                        df.assign(N_bloque=bi, Bloque=b["nombre"], Participante=meta["participante"])
                    )
        vista = recortar_escena_aoi(b, tablas, ancho, alto)
        tiene_jpg = False
        if vista["frame_vis"] is not None:
            Image.fromarray(vista["frame_vis"][:, :, ::-1]).save(sub / "escena_recortada.jpg", format="JPEG", quality=90)
            tiene_jpg = True
        ruta_mapa, ruta_bar, ruta_tmp = sub / "mapa_recortado.png", sub / "grafico_aoi.png", sub / "grafico_temporal.png"
        render_mapa_png(vista, tablas).save(ruta_mapa, format="PNG")
        render_barras_aoi_png(tablas["Áreas"]).save(ruta_bar, format="PNG")
        render_temporal_png(tablas["Mirada"], tablas["IMU"], tablas["Detalle_Parpadeos"], b).save(ruta_tmp, format="PNG")
        detalles_pdf.append({
            "bloque": b, "resumen": r, "tablas": tablas, "vista": vista,
            "ruta_mapa_png": ruta_mapa, "ruta_barras_png": ruta_bar, "ruta_temp_png": ruta_tmp,
        })
        sm_b = calcular_sennsmetrics_bloque(tablas["Mirada"], tablas["Áreas"], r, b)
        bloques_payload.append(construir_payload_bloque(bi, slug, b, r, rp, tablas, vista, tiene_jpg, sennsmetrics=sm_b))
        (sub / "panel.html").write_text(
            informe_bloque(
                b, r, rp, tablas, ancho, alto, enlace_volver="../index.html",
                subtitulo=f"Participante: {meta['participante']}", vista=vista,
            ).replace("../plotly.min.js", "../../plotly.min.js"),
            encoding="utf-8",
        )
        enlaces_ses.append(f'<li><a class="btn-link" href="{slug}/panel.html">{bi}. {escape(b["nombre"])}</a></li>')

    params_ses = dict(
        modo_ivt=modo_ivt, velocidad_umbral=vel, duracion_minima_ms=minimo,
        hueco_max_ms=salto, origen_video_s=origen, ancho_px=ancho, alto_px=alto,
    )
    generar_pdf_detallado(ses_out / "informe_detallado.pdf", totales, parp_totales, detalles_pdf, meta, params_ses)
    res_df = pd.DataFrame(totales)
    cuerpo_ses = (
        '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px">'
        '<a class="btn-link" href="../index.html">Volver al lote consolidado</a>'
        '<a class="btn-link pdf" href="informe_detallado.pdf" download>Descargar PDF de esta sesión</a></div>'
        '<section><h2>Bloques</h2><ul style="list-style:none;padding:0;display:flex;flex-direction:column;gap:8px">'
        + "".join(enlaces_ses) + "</ul></section>"
        '<section style="margin-top:16px"><h2>Resumen</h2>' + tabla_html(res_df) + "</section>"
    )
    (ses_out / "index.html").write_text(pagina(f"Sesión · {etiqueta}", cuerpo_ses), encoding="utf-8")
    hojas_concat = {k: pd.concat(v, ignore_index=True) for k, v in hojas_ses.items() if v}
    cov_media = float(np.nanmean([x["Cobertura_válida_pct"] for x in totales])) if totales else 0.0

    shutil.rmtree(idx_dir, ignore_errors=True)
    item_record = {
        "sesion_dir": ses_slug, "etiqueta": etiqueta, "totales": totales,
        "parpadeos": parp_totales, "hojas": hojas_concat,
        "cobertura_media": cov_media, "bloques_payload": bloques_payload,
    }
    resp_json = {"ok": True, "bloques": len(totales), "cobertura": round(cov_media, 1)}
    return item_record, resp_json

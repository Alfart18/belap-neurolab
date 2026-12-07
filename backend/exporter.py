"""Exportación de informes (Studio JSON + HTML offline + Excel + PDF + Lotes + Historial)."""

from __future__ import annotations

import base64
from datetime import datetime
from html import escape
from io import BytesIO
import json
from pathlib import Path
import tempfile
import numpy as np
import pandas as pd
from PIL import Image
import plotly.graph_objects as go
import plotly.io as pio
from plotly.offline import get_plotlyjs
from plotly.subplots import make_subplots

from .analysis import analizar, recortar_escena_aoi
from .biometrics import calcular_sennsmetrics_bloque
from .xdf_fusion import fusionar_xdf_en_bloque
from .rendering import (
    fmt_num,
    generar_interpretacion,
    generar_pdf_detallado,
    render_barras_aoi_png,
    render_mapa_png,
    render_temporal_png,
)

ESTILO_INFORME = """
*{box-sizing:border-box}
body{margin:0;background:#0b1116;color:#e6eff4;font:14.5px/1.48 system-ui,-apple-system,Segoe UI,sans-serif}
.topbar{background:linear-gradient(135deg,#0f1d26,#132f3a);color:#fff;padding:16px 26px;display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap;border-bottom:1px solid #1f3944}
.topbar h1{margin:0;font-size:21px;letter-spacing:-.01em}
.topbar p{margin:3px 0 0;color:#9cc9c7;font-size:.86em}
.topbar .back-btn{background:rgba(255,255,255,.1);color:#fff;border:1px solid rgba(255,255,255,.22);border-radius:8px;padding:7px 14px;text-decoration:none;font-weight:600;font-size:.86em;white-space:nowrap}
.topbar .back-btn:hover{background:rgba(255,255,255,.2)}
main{max-width:1760px;width:100%;margin:0 auto;padding:18px 24px 36px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:0 0 16px}
.card{background:#121c24;border:1px solid #1f3340;border-top:3px solid #14b8a6;border-radius:10px;padding:12px 15px}
.card span{display:block;font-size:.72em;font-weight:700;color:#8aa8b4;text-transform:uppercase;letter-spacing:.06em}
.card strong{display:block;font-size:1.3em;color:#f1f7fa;margin-top:4px;white-space:nowrap;font-variant-numeric:tabular-nums}
nav.subtabs{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 14px;background:#121c24;padding:5px;border-radius:11px;border:1px solid #1f3340}
nav.subtabs button{border:none;border-radius:8px;background:transparent;padding:8px 14px;font:inherit;font-weight:600;font-size:.86em;cursor:pointer;color:#9cb7c2;transition:.14s}
nav.subtabs button:hover{background:#1a2b36;color:#fff}
nav.subtabs button[aria-pressed=true]{background:#0d9488;color:#fff}
.btn-link{border:1px solid #264250;border-radius:8px;background:#15232d;padding:8px 14px;font:inherit;font-weight:600;font-size:.88em;cursor:pointer;color:#dff2f6;text-decoration:none;display:inline-flex;align-items:center;gap:6px}
.btn-link:hover{background:#1c3240;border-color:#2dd4bf}
.btn-link.pdf{background:#d97706;border-color:#d97706;color:#fff}
.btn-link.pdf:hover{background:#b86204}
section{background:#111b22;border:1px solid #1f3340;border-radius:12px;padding:18px 20px}
section h2{margin:0 0 12px;font-size:1.1em;color:#e6f4f7}
.map-toolbar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;background:#0c141a;color:#dff4f0;padding:10px 14px;border-radius:10px 10px 0 0;border:1px solid #1e3440;border-bottom:none}
.map-title{font-weight:600;font-size:.88em;color:#bce6e0}
.map-controls{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
.map-btn{border:1px solid #284754;background:#142630;color:#d6f0eb;border-radius:7px;padding:6px 12px;font:600 13px system-ui,sans-serif;cursor:pointer;transition:.14s}
.map-btn:hover{background:#1d3947}
.map-btn.active{background:#0d9488;border-color:#2dd4bf;color:#fff}
.map-btn.reset{background:#1c2f3a;border-color:#3a5c6b;color:#9ff3e4}
.map-stage{background:#080e12;border:1px solid #1e3440;border-radius:0 0 10px 10px;overflow:hidden;padding:4px}
.scroll{overflow:auto;max-height:560px;border:1px solid #1f3340;border-radius:8px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;font-size:.88em}
td,th{padding:8px 12px;text-align:left;border-bottom:1px solid #1a2c36;white-space:nowrap}
th{background:#162630;position:sticky;top:0;z-index:1;color:#bce4e1}
tr:hover td{background:#16252f}
.pill{display:inline-block;padding:2px 9px;border-radius:99px;background:#133836;color:#5eead4;font-size:.8em;font-weight:600}
.note{color:#8aa7b3;font-size:.86em;margin-top:10px}
"""


def _limpiar_json(obj):
    if isinstance(obj, dict):
        return {str(k): _limpiar_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_limpiar_json(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        return None if (np.isnan(obj) or np.isinf(obj)) else round(float(obj), 4)
    if isinstance(obj, (np.bool_,)):
        return bool(obj)
    if pd.isna(obj):
        return None
    return obj


def _df_records(df: pd.DataFrame | None) -> list[dict]:
    if df is None or df.empty:
        return []
    return _limpiar_json(df.to_dict(orient="records"))


def submuestrear(df: pd.DataFrame, max_pts: int = 3500) -> pd.DataFrame:
    if len(df) <= max_pts:
        return df
    idx = np.linspace(0, len(df) - 1, max_pts, dtype=int)
    return df.iloc[idx]


def construir_payload_bloque(
    idx: int,
    slug: str,
    b: dict,
    resumen: dict,
    res_parp: dict,
    tablas: dict,
    vista: dict,
    tiene_escena_jpg: bool,
    xdf_fusion: dict | None = None,
    sennsmetrics: dict | None = None,
) -> dict:
    """Construye los datos estructurados para el Estudio interactivo sin iframe."""
    g, m, e = tablas["Mirada"], tablas["IMU"], tablas["Eventos"]
    gs, ms = submuestrear(g, 3000), submuestrear(m, 3000)

    t_ini = float(b["t_ini"])
    xdf_streams = (xdf_fusion or {}).get("streams_temporal", [])
    xdf_res_df = (xdf_fusion or {}).get("xdf_resumen_df")
    temporal = {
        "gaze_s": _limpiar_json([round(float(v), 3) for v in gs["s"].to_numpy()]) if len(gs) else [],
        "pup_izq": _limpiar_json(gs["Izq_mm"].where(gs["Izq_mm"] > 0).to_list()) if len(gs) else [],
        "pup_der": _limpiar_json(gs["Der_mm"].where(gs["Der_mm"] > 0).to_list()) if len(gs) else [],
        "pup_med": _limpiar_json(gs["Pupila_mm"].to_list()) if len(gs) else [],
        "area": [str(x) for x in gs["Área"].to_list()] if len(gs) else [],
        "z_mm": _limpiar_json(gs["Z_mm"].to_list()) if len(gs) else [],
        "imu_s": _limpiar_json([round(float(v - t_ini), 3) for v in ms["t"].to_numpy()]) if len(ms) else [],
        "giro": _limpiar_json(ms["Giro_deg_s"].to_list()) if len(ms) else [],
        "ev_s": _limpiar_json([round(float(v - t_ini), 3) for v in e["t"].to_numpy()]) if len(e) else [],
        "ev_lbl": [f"[{c}] {ev}" for c, ev in zip(e["Categoría"], e["Evento"])] if len(e) else [],
        "xdf_streams": xdf_streams,
        "total_muestras": int(len(g)),
    }

    trans = tablas["Transiciones_AOI"]
    trans_data = {
        "columns": [str(c) for c in trans.columns] if (trans is not None and not trans.empty) else [],
        "rows": _df_records(trans),
    }

    grid_raw = vista["grid_raw"]
    grid_max = float(grid_raw.max()) if grid_raw.size else 0.0
    if grid_max > 0:
        grid_norm_list = np.round(grid_raw / grid_max, 4).tolist()
    else:
        grid_norm_list = []

    return _limpiar_json({
        "index": idx,
        "slug": slug,
        "nombre": b["nombre"],
        "t_ini": float(b["t_ini"]),
        "t_fin": float(b["t_fin"]),
        "resumen": resumen,
        "resumen_parpadeos": res_parp,
        "vista": {
            "recortado": vista["recortado"],
            "bbox": list(vista["bbox"]),
            "vis_w": vista["vis_w"],
            "vis_h": vista["vis_h"],
            "escena_url": f"{slug}/escena_recortada.jpg" if tiene_escena_jpg else None,
            "mapa_png_url": f"{slug}/mapa_recortado.png",
            "apartados": vista["apartados_vis"],
            "fijaciones_vis": _df_records(vista["f_vis"]),
            "w_js": vista["w_js"],
            "h_js": vista["h_js"],
            "grid_raw": grid_norm_list,
        },
        "areas": _df_records(tablas["Áreas"]),
        "fijaciones": _df_records(tablas["Fijaciones"]),
        "parpadeos": _df_records(tablas["Detalle_Parpadeos"]),
        "eventos": _df_records(tablas["Eventos"]),
        "transiciones": trans_data,
        "temporal": temporal,
        "xdf_resumen": _df_records(xdf_res_df),
        "sennsmetrics": sennsmetrics,
    })


def pagina(titulo: str, cuerpo: str, subtitulo: str = "", accion_der: str = "", script: str = "") -> str:
    sub_html = f"<p>{escape(subtitulo)}</p>" if subtitulo else ""
    return (
        f'<!doctype html><html lang="es"><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(titulo)}</title><style>{ESTILO_INFORME}</style>{script}"
        f'<div class="topbar"><div><h1>{escape(titulo)}</h1>{sub_html}</div>{accion_der}</div>'
        f"<main>{cuerpo}</main></html>"
    )


def tabla_html(df: pd.DataFrame | None) -> str:
    if df is None or df.empty:
        return "<p class='note'>Sin registros en este bloque.</p>"
    return '<div class="scroll">' + df.to_html(
        index=False, border=0, na_rep="—", float_format=lambda x: f"{x:.3f}"
    ) + "</div>"


def grafico_html(fig, oscuro: bool = True, div_id: str | None = None) -> str:
    if not oscuro:
        fig.update_layout(
            template="plotly_dark",
            paper_bgcolor="#111b22",
            plot_bgcolor="#142029",
            font=dict(family="system-ui, Arial, sans-serif", color="#dff0f5"),
            margin=dict(t=42, b=42, l=64, r=30),
            hovermode="closest",
            colorway=["#14b8a6", "#f59e0b", "#60a5fa", "#f472b6"],
        )
    return pio.to_html(
        fig,
        full_html=False,
        include_plotlyjs=False,
        div_id=div_id,
        config=dict(
            responsive=True,
            displaylogo=False,
            scrollZoom=False,
            modeBarButtonsToRemove=["lasso2d", "select2d", "autoScale2d"],
        ),
    )


def informe_bloque(
    b: dict,
    resumen: dict,
    res_parp: dict,
    tablas: dict,
    ancho: int,
    alto: int,
    enlace_volver: str = "../index.html",
    subtitulo: str = "",
    vista: dict | None = None,
) -> str:
    """Genera panel.html offline autocontenido (soporta rectángulos y polígonos AOI)."""
    g, m, e = tablas["Mirada"], tablas["IMU"], tablas["Eventos"]
    a, f, p, trans = tablas["Áreas"], tablas["Fijaciones"], tablas["Detalle_Parpadeos"], tablas["Transiciones_AOI"]
    if vista is None:
        vista = recortar_escena_aoi(b, tablas, ancho, alto)

    vis_w, vis_h = vista["vis_w"], vista["vis_h"]
    f_vis = vista["f_vis"]
    dur_s = float(b["t_fin"]) - float(b["t_ini"])
    f_ini, f_fin = resumen.get("Frame_Inicio", 0), resumen.get("Frame_Fin", 0)

    mapa = go.Figure()
    if vista["frame_vis"] is not None:
        buf = BytesIO()
        Image.fromarray(vista["frame_vis"][:, :, ::-1]).save(buf, format="JPEG", quality=90)
        url = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        mapa.add_layout_image(dict(
            source=url, xref="x", yref="y", x=0, y=0,
            sizex=vis_w, sizey=vis_h, xanchor="left", yanchor="top",
            sizing="stretch", layer="below",
        ))

    escala_termica = [
        [0.00, "rgba(0, 0, 0, 0.00)"],
        [0.10, "rgba(0, 125, 255, 0.28)"],
        [0.35, "rgba(0, 230, 130, 0.48)"],
        [0.65, "rgba(255, 225, 0, 0.66)"],
        [1.00, "rgba(255, 25, 0, 0.84)"],
    ]
    mapa.add_trace(go.Heatmap(
        z=vista["matriz_norm"],
        x=np.linspace(0, vis_w, vista["w_hm"]),
        y=np.linspace(0, vis_h, vista["h_hm"]),
        colorscale=escala_termica, zmin=0.0, zmax=1.0,
        colorbar=dict(
            title=dict(text="Atención", font=dict(size=12, color="#d8f0ec")),
            thickness=15, len=0.88, x=1.01, tickfont=dict(size=11, color="#b8d8d3"),
        ),
        name="Mapa de Calor",
        hovertemplate="X: %{x:.0f} px<br>Y: %{y:.0f} px<br>Densidad: %{z:.2f}<extra>Mapa de Calor</extra>",
    ))

    mapa.add_trace(go.Scatter(
        x=f_vis["X_px"] if len(f_vis) else [],
        y=f_vis["Y_px"] if len(f_vis) else [],
        mode="lines", line=dict(color="rgba(255, 255, 255, 0.82)", width=2.2, dash="dot"),
        name="Sacadas", hoverinfo="skip",
    ))

    tamanos = np.clip(f_vis["Duración_s"] * 42, 16, 48) if len(f_vis) else []
    hover_fij = [
        f"<b>Fijación #{int(r.Orden)}</b><br>"
        f"Área: <b>{escape(str(r.Área))}</b><br>"
        f"Inicio: {r.Inicio_s:.2f} s | Duración: <b>{r.Duración_s:.3f} s</b><br>"
        f"Pupila media: <b>{fmt_num(r.Pupila_mm, 2, ' mm')}</b><br>"
        f"Profundidad 3D: {fmt_num(r.Profundidad_3D_mm, 0, ' mm')}"
        for r in f_vis.itertuples(index=False)
    ]
    mapa.add_trace(go.Scatter(
        x=f_vis["X_px"] if len(f_vis) else [],
        y=f_vis["Y_px"] if len(f_vis) else [],
        mode="markers+text", text=f_vis["Orden"].astype(str) if len(f_vis) else [],
        textposition="middle center", textfont=dict(color="white", size=11, family="Arial Black"),
        marker=dict(
            size=tamanos, color=f_vis["Inicio_s"] if len(f_vis) else [],
            colorscale="Plasma", line=dict(color="white", width=2), opacity=0.92,
        ),
        name="Fijaciones", hovertext=hover_fij, hoverinfo="text",
    ))

    aoi_x, aoi_y, aoi_txt, aoi_hover = [], [], [], []
    for area in vista["apartados_vis"]:
        if area.get("tipo") == "poly" and area.get("puntos"):
            pts = area["puntos"]
            path_str = "M " + " L ".join(f"{p[0]},{p[1]}" for p in pts) + " Z"
            mapa.add_shape(
                type="path", path=path_str,
                line=dict(color="#00FF88", width=3), fillcolor="rgba(0, 255, 136, 0.06)",
            )
            lx, ly = pts[0][0] + 6, pts[0][1] + 14
        else:
            mapa.add_shape(
                type="rect", x0=area["x1"], x1=area["x2"], y0=area["y1"], y1=area["y2"],
                line=dict(color="#00FF88", width=3), fillcolor="rgba(0, 255, 136, 0.06)",
            )
            lx = area["x1"] + 8
            ly = area["y1"] + 16 if area["y1"] < 24 else area["y1"] - 10

        filas_m = a[a["Área"] == area["nombre"]]
        if not filas_m.empty:
            r = filas_m.iloc[0]
            aoi_x.append(lx)
            aoi_y.append(ly)
            aoi_txt.append(f"<b>{escape(str(area['nombre']))}</b> ({r['Mirada_s']:.2f}s)")
            aoi_hover.append(
                f"<b>AOI: {escape(str(area['nombre']))}</b><br>"
                f"Tiempo mirado: <b>{r['Mirada_s']:.2f} s</b> ({r['Bloque_pct']:.1f}%)<br>"
                f"Primera mirada (TTFF): {fmt_num(r['TTFF_mirada_s'], 3, ' s')}<br>"
                f"Fijaciones: <b>{int(r['Fijaciones'])}</b> | Visitas: {int(r['Visitas'])} | Revisitas: <b>{int(r['Revisitas'])}</b><br>"
                f"Parpadeos asociados: <b>{int(r['Parpadeos'])}</b><br>"
                f"Pupila media: <b>{fmt_num(r['Pupila_mm'], 2, ' mm')}</b> ({fmt_num(r['Dilatación_Bloque_pct'], 1, '% blq')})<br>"
                f"Vel. cabeza: {fmt_num(r['Vel_Cabeza_deg_s'], 1, ' °/s')}"
            )
    mapa.add_trace(go.Scatter(
        x=aoi_x, y=aoi_y, mode="text", text=aoi_txt, textposition="bottom right",
        textfont=dict(color="#00FF88", size=14), name="AOI",
        hovertext=aoi_hover, hoverinfo="text",
    ))

    mapa.update_xaxes(range=[0, vis_w], autorange=False, constrain="domain", showgrid=False, zeroline=False, visible=False)
    mapa.update_yaxes(range=[vis_h, 0], autorange=False, scaleanchor="x", scaleratio=1, constrain="domain", showgrid=False, zeroline=False, visible=False)
    mapa.update_layout(
        height=640, showlegend=False, template="plotly_dark",
        paper_bgcolor="#080e12", plot_bgcolor="#080e12",
        margin=dict(l=8, r=78, t=10, b=10), dragmode="zoom",
    )

    etiqueta_rec = f"✂ Recorte exacto ({vis_w}×{vis_h} px)" if vista["recortado"] else f"Escena completa ({vis_w}×{vis_h} px)"
    bloque_mapa_html = (
        f'<div class="map-toolbar">'
        f'<div class="map-title">{etiqueta_rec} · Frames {f_ini}–{f_fin} ({dur_s:.2f} s) · Fijaciones: {len(f_vis)} · Parpadeos: {len(p)}</div>'
        f'<div class="map-controls">'
        f'<button type="button" class="map-btn active" onclick="modoMapa(0,this)">Calor + Ruta</button>'
        f'<button type="button" class="map-btn" onclick="modoMapa(1,this)">Solo Calor</button>'
        f'<button type="button" class="map-btn" onclick="modoMapa(2,this)">Solo Ruta</button>'
        f'<button type="button" class="map-btn" onclick="modoMapa(3,this)">Solo Captura y AOI</button>'
        f'<button type="button" class="map-btn reset" onclick="centrarMapa()">⟲ Centrar</button>'
        f'<a class="map-btn reset" href="mapa_recortado.png" download style="text-decoration:none">⬇ PNG</a>'
        f"</div></div>"
        f'<div class="map-stage">{grafico_html(mapa, oscuro=True, div_id="mapaPlot")}</div>'
    )

    gs, ms = submuestrear(g, 4500), submuestrear(m, 4500)
    nota_ds = (
        f"<p class='note'>Vista optimizada a 4,500 muestras (de {len(g):,} totales). Cálculos, CSV, Excel y PDF usan el 100%.</p>"
        if len(g) > 4500
        else ""
    )
    temporal = make_subplots(
        rows=5, cols=1, shared_xaxes=True, vertical_spacing=0.055,
        subplot_titles=[
            f"Diámetro Pupilar (mm) y Parpadeos ({len(p)})", "Área Observada / Parpadeos en el Tiempo",
            "Profundidad de Mirada 3D Z (mm)", "Movimiento de Cabeza (Giroscopio °/s)", "Marcadores y Triggers Registrados",
        ],
    )
    if len(gs):
        for col, color in [("Izq_mm", "#58a6ff"), ("Der_mm", "#f0883e"), ("Pupila_mm", "#00e5ff")]:
            temporal.add_scattergl(x=gs["s"], y=gs[col].where(gs[col] > 0), mode="lines", line=dict(width=1.6, color=color), name=col, row=1, col=1)
        temporal.add_scattergl(x=gs["s"], y=gs["Área"], mode="markers", marker=dict(size=3.5, color="#3fb950"), name="Área", row=2, col=1)
        temporal.add_scattergl(x=gs["s"], y=gs["Z_mm"], mode="markers", marker=dict(size=2.5, color="#a371f7"), name="Z_mm", row=3, col=1)
    if len(p):
        y_ref = float(g["Pupila_mm"].median()) if g["Pupila_mm"].notna().any() else 3.0
        temporal.add_scatter(
            x=p["Inicio_s"], y=[y_ref] * len(p), mode="markers",
            marker=dict(color="#ff5252", size=10, symbol="x"), name="Parpadeo",
            hovertext=[
                f"<b>Parpadeo #{int(r.ID_Parpadeo)}</b><br>Tiempo: {r.Inicio_s:.2f} s<br>"
                f"Duración: <b>{r.Duración_ms:.0f} ms</b><br>Área asociada: {escape(str(r.Área_asociada))}"
                for r in p.itertuples(index=False)
            ],
            hoverinfo="text", row=1, col=1,
        )
    if len(ms):
        temporal.add_scattergl(x=ms["t"] - b["t_ini"], y=ms["Giro_deg_s"], mode="lines", line=dict(color="#ffd740", width=1.6), name="Giro_deg_s", row=4, col=1)
    if len(e):
        temporal.add_scatter(
            x=e["t"] - b["t_ini"], y=[1] * len(e),
            text=[f"[{c}] {escape(str(ev))}" for c, ev in zip(e["Categoría"], e["Evento"])],
            mode="markers", marker=dict(size=9, symbol="diamond", color="#ff9f1c"), name="Evento",
            hovertemplate="%{x:.3f} s · %{text}<extra></extra>", row=5, col=1,
        )
    temporal.update_xaxes(title_text="Segundos desde el inicio del bloque", row=5, col=1)
    temporal.update_layout(height=1020, template="plotly_dark", paper_bgcolor="#080e12", plot_bgcolor="#0f1b22", margin=dict(t=45, b=45, l=65, r=30))

    barras = go.Figure(go.Bar(
        x=a["Mirada_s"], y=a["Área"].map(escape), orientation="h",
        marker_color="#14b8a6", text=a["Bloque_pct"].map(lambda v: f"{v:.1f}%"), textposition="auto",
    ))
    barras.update_xaxes(title="Tiempo de mirada (s)")
    barras.update_layout(height=max(280, 52 * len(a) + 110))

    bloque_trans = (
        tabla_html(trans) + "<p class='note'>Cada celda indica cuántas veces una fijación en el área de la fila saltó directamente al área de la columna.</p>"
        if not trans.empty
        else "<p class='note'>Se requieren al menos dos áreas con fijaciones consecutivas distintas para generar la matriz de transiciones.</p>"
    )

    panels = {
        "Mapa de calor y ruta": bloque_mapa_html,
        "Áreas (AOI)": grafico_html(barras, oscuro=False) + tabla_html(a),
        "Transiciones AOI": bloque_trans,
        "Series temporales": grafico_html(temporal, oscuro=True) + nota_ds,
        "Parpadeos": tabla_html(pd.DataFrame([res_parp])) + "<h3 style='margin:14px 0 8px'>Detalle de cada parpadeo</h3>" + tabla_html(p),
        "Fijaciones": tabla_html(f),
        "Calidad e indicadores": tabla_html(pd.DataFrame(resumen.items(), columns=["Indicador", "Valor"])),
        "Eventos": tabla_html(e),
    }

    nav = "".join(f'<button type="button" aria-pressed="{str(i == 0).lower()}" onclick="ver({i})">{k}</button>' for i, k in enumerate(panels))
    contenido = "".join(f'<section {"hidden" if i else ""}><h2>{k}</h2>{v}</section>' for i, (k, v) in enumerate(panels.items()))
    tarjetas = "".join(
        f'<div class="card"><span>{k}</span><strong>{v}</strong></div>'
        for k, v in [
            ("Fotogramas", f"{f_ini} – {f_fin}"),
            ("Duración", fmt_num(dur_s, 2, " s")),
            ("Cobertura válida", fmt_num(resumen.get("Cobertura_válida_pct"), 1, " %")),
            ("Fijaciones", f"{len(f):,}"),
            ("Parpadeos", f"{len(p)} ({fmt_num(resumen.get('Parpadeos_por_min'), 1)}/m)"),
            ("Pupila media", fmt_num(resumen.get("Pupila_media_mm"), 2, " mm")),
            ("Método I-VT", resumen.get("Modo_IVT", "—")),
        ]
    )
    js = f"""<script>
    const ANCHO_IMG = {vis_w}, ALTO_IMG = {vis_h};
    const MODOS_MAPA = [[true,true,true,true],[true,false,false,true],[false,true,true,true],[false,false,false,true]];
    function ajustarAltoMapa(){{
      const el = document.getElementById('mapaPlot');
      if(!el || !el.parentElement) return;
      const w = Math.max(320, el.parentElement.clientWidth - 90);
      const h = Math.max(420, Math.min(760, Math.round(w * (ALTO_IMG / ANCHO_IMG)) + 24));
      Plotly.relayout(el, {{height: h, 'xaxis.range': [0, ANCHO_IMG], 'yaxis.range': [ALTO_IMG, 0]}});
    }}
    function modoMapa(m, btn){{
      const el = document.getElementById('mapaPlot');
      if(!el) return;
      document.querySelectorAll('.map-btn:not(.reset)').forEach(b => b.classList.remove('active'));
      if(btn) btn.classList.add('active');
      Plotly.restyle(el, {{visible: MODOS_MAPA[m]}}, [0, 1, 2, 3]);
    }}
    function centrarMapa(){{
      const el = document.getElementById('mapaPlot');
      if(!el) return;
      Plotly.relayout(el, {{'xaxis.range': [0, ANCHO_IMG], 'yaxis.range': [ALTO_IMG, 0]}});
    }}
    function ver(i){{
      document.querySelectorAll('section').forEach((s,j)=>{{s.hidden=j!==i}});
      document.querySelectorAll('nav.subtabs button').forEach((b,j)=>b.setAttribute('aria-pressed',j===i));
      document.querySelectorAll('section:not([hidden]) .plotly-graph-div').forEach(g=>Plotly.Plots.resize(g));
      if(i===0) setTimeout(ajustarAltoMapa, 40);
    }}
    window.addEventListener('load', () => setTimeout(ajustarAltoMapa, 60));
    window.addEventListener('resize', () => {{ if(document.querySelector('section:not([hidden]) #mapaPlot')) ajustarAltoMapa(); }});
    </script>"""

    return pagina(
        b["nombre"],
        f'<div class="cards">{tarjetas}</div><nav class="subtabs">{nav}</nav>{contenido}{js}',
        subtitulo=subtitulo,
        accion_der=f'<a class="back-btn" href="{enlace_volver}">← Volver al resumen</a>',
        script='<script src="../plotly.min.js"></script>',
    )


def estilizar_excel(writer):
    for ws in writer.book.worksheets:
        ws.freeze_panes = "B2"
        if ws.max_row >= 1 and ws.max_column >= 1:
            ws.auto_filter.ref = ws.dimensions
        for col in ws.columns:
            max_len = max([len(str(c.value or "")) for c in col[:200]], default=10)
            ws.column_dimensions[col[0].column_letter].width = min(48, max(12, max_len + 3))
            for c in col:
                if c.data_type == "f":
                    c.data_type = "s"


def exportar(
    datos,
    bloques: list[dict],
    ancho: int,
    alto: int,
    destino: Path | str,
    velocidad: float,
    minimo_ms: float,
    salto_ms: float,
    origen: float,
    modo_ivt: str = "angular",
    meta: dict | None = None,
    xdf_data: dict | None = None,
    xdf_offset_s: float = 0.0,
) -> Path:
    destino = Path(destino)
    destino.mkdir(exist_ok=True, parents=True)
    meta = meta or {}
    subtitulo = " · ".join(x for x in [
        f"Participante: {meta['participante']}" if meta.get("participante") else "",
        f"Grabación: {meta['grabacion']}" if meta.get("grabacion") else "",
        f"I-VT: {velocidad:g} {'°/s' if modo_ivt == 'angular' else 'px/s'}",
        f"+ XDF ({xdf_data['file_name']})" if xdf_data else "",
    ] if x)

    with tempfile.TemporaryDirectory(dir=destino) as temp:
        raiz = Path(temp) / "informe"
        raiz.mkdir()
        (raiz / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf8")
        totales, parp_totales, hojas, enlaces, detalles_pdf, bloques_payload = [], [], {}, [], [], []

        for i, b in enumerate(bloques, 1):
            r, rp, tablas = analizar(datos, b, ancho, alto, velocidad, minimo_ms, salto_ms, modo_ivt=modo_ivt)
            xdf_fusion = fusionar_xdf_en_bloque(tablas["Mirada"], tablas["Áreas"], r, b, xdf_data, xdf_offset_s=xdf_offset_s)
            if xdf_fusion["xdf_resumen_df"] is not None and not xdf_fusion["xdf_resumen_df"].empty:
                tablas["XDF_Biosensores"] = xdf_fusion["xdf_resumen_df"]
            sm = calcular_sennsmetrics_bloque(tablas["Mirada"], tablas["Áreas"], r, b, xdf_data=xdf_data, xdf_offset_s=xdf_offset_s)
            sm_r = sm["resumen"]
            r["Arousal_0_100"] = sm_r["arousal"]
            r["Valence_m100_100"] = sm_r["valence"]
            r["Engagement_0_100"] = sm_r["engagement"]
            r["Workload_0_100"] = sm_r["workload"]
            r["Memorization_0_100"] = sm_r["memorization"]
            r["Impact_0_100"] = sm_r["impact"]
            tablas["SennsMetrics"] = pd.DataFrame([{
                "Arousal": sm_r["arousal"], "Valence": sm_r["valence"],
                "Engagement": sm_r["engagement"], "Workload": sm_r["workload"],
                "Memorization": sm_r["memorization"], "Impact": sm_r["impact"],
                "Fuentes": ", ".join(sm_r["fuentes"]),
            }])
            r["N_bloque"] = i
            rp["N_bloque"] = i
            if meta.get("participante"):
                r["Participante"] = meta["participante"]
                rp["Participante"] = meta["participante"]
            totales.append(r)
            parp_totales.append(rp)

            slug = f"bloque_{i:02d}"
            sub = raiz / slug
            sub.mkdir()
            for k, df in tablas.items():
                if df is not None:
                    df.to_csv(sub / (k + ".csv"), index=False, encoding="utf-8-sig")
                    if k not in ("IMU", "Mirada", "Transiciones_AOI") and not df.empty:
                        hojas.setdefault(k, []).append(df.assign(N_bloque=i, Bloque=b["nombre"]))

            vista = recortar_escena_aoi(b, tablas, ancho, alto)
            tiene_escena_jpg = False
            if vista["frame_vis"] is not None:
                Image.fromarray(vista["frame_vis"][:, :, ::-1]).save(
                    sub / "escena_recortada.jpg", format="JPEG", quality=92
                )
                tiene_escena_jpg = True

            ruta_mapa_png = sub / "mapa_recortado.png"
            ruta_barras_png = sub / "grafico_aoi.png"
            ruta_temp_png = sub / "grafico_temporal.png"
            render_mapa_png(vista, tablas).save(ruta_mapa_png, format="PNG")
            render_barras_aoi_png(tablas["Áreas"]).save(ruta_barras_png, format="PNG")
            render_temporal_png(tablas["Mirada"], tablas["IMU"], tablas["Detalle_Parpadeos"], b).save(ruta_temp_png, format="PNG")

            detalles_pdf.append({
                "bloque": b, "resumen": r, "tablas": tablas, "vista": vista,
                "ruta_mapa_png": ruta_mapa_png, "ruta_barras_png": ruta_barras_png, "ruta_temp_png": ruta_temp_png,
            })

            bloques_payload.append(
                construir_payload_bloque(i, slug, b, r, rp, tablas, vista, tiene_escena_jpg, xdf_fusion=xdf_fusion, sennsmetrics=sm)
            )

            (sub / "panel.html").write_text(
                informe_bloque(b, r, rp, tablas, ancho, alto, subtitulo=subtitulo, vista=vista), encoding="utf8"
            )
            enlaces.append(
                f'<li><a class="btn-link" href="{slug}/panel.html"><strong>{i}. {escape(b["nombre"])}</strong> '
                f'<span class="pill">F: {r["Frame_Inicio"]}–{r["Frame_Fin"]}</span> '
                f'<span class="pill">{fmt_num(r["Duración_s"], 2, " s")}</span> '
                f'<span class="pill">{fmt_num(r["Cobertura_válida_pct"], 1, "% cov.")}</span> '
                f'<span class="pill">{r["Fijaciones"]} fij. · {r["Parpadeos"]} parp.</span></a></li>'
            )

        resumen = pd.DataFrame(totales)
        resumen_parp = pd.DataFrame(parp_totales)
        parametros = dict(
            modo_ivt=modo_ivt, velocidad_umbral=velocidad, duracion_minima_ms=minimo_ms,
            hueco_max_ms=salto_ms, origen_video_s=origen, ancho_px=ancho, alto_px=alto,
            metadatos=meta,
            bloques=[{k: v for k, v in b.items() if k != "frame_base"} for b in bloques],
        )
        (raiz / "parametros.json").write_text(json.dumps(parametros, ensure_ascii=False, indent=2), encoding="utf8")

        with pd.ExcelWriter(raiz / "resumen.xlsx", engine="openpyxl") as w:
            resumen.to_excel(w, sheet_name="Bloques", index=False)
            resumen_parp.to_excel(w, sheet_name="Resumen_Parpadeos", index=False)
            for k, dfs in hojas.items():
                if dfs:
                    pd.concat(dfs, ignore_index=True).to_excel(w, sheet_name=k[:31], index=False)
            estilizar_excel(w)

        generar_pdf_detallado(raiz / "informe_detallado.pdf", totales, parp_totales, detalles_pdf, meta, parametros)
        interpretacion = generar_interpretacion(totales, detalles_pdf, meta)

        studio_data = _limpiar_json({
            "tipo": "individual",
            "creado": datetime.now().isoformat(timespec="seconds"),
            "titulo": meta.get("participante") or meta.get("grabacion") or "Análisis Tobii G3",
            "subtitulo": subtitulo,
            "meta": meta,
            "parametros": {k: v for k, v in parametros.items() if k != "bloques"},
            "interpretacion": interpretacion,
            "totales": totales,
            "parpadeos_totales": parp_totales,
            "bloques": bloques_payload,
            "archivos": {
                "html": "index.html",
                "excel": "resumen.xlsx",
                "pdf": "informe_detallado.pdf",
                "parametros": "parametros.json",
            },
        })
        (raiz / "data.json").write_text(json.dumps(studio_data, ensure_ascii=False), encoding="utf8")

        cuerpo_index = (
            '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px">'
            '<a class="btn-link pdf" href="informe_detallado.pdf" download>📄 Descargar PDF detallado (.pdf)</a>'
            '<a class="btn-link" href="resumen.xlsx" download>⬇ Descargar resumen en Excel (.xlsx)</a>'
            '<a class="btn-link" href="parametros.json" target="_blank">⚙ Ver parámetros y áreas (.json)</a>'
            "</div>"
            "<section><h2>Explorar bloques (Mapa de calor recortado, ruta y gráficos)</h2>"
            '<ul style="list-style:none;padding:0;display:flex;flex-direction:column;gap:8px">'
            + "".join(enlaces) + "</ul></section>"
            '<section style="margin-top:16px"><h2>Comparación de bloques</h2>' + tabla_html(resumen) + "</section>"
            '<section style="margin-top:16px"><h2>Resumen de parpadeos</h2>' + tabla_html(resumen_parp) + "</section>"
        )
        (raiz / "index.html").write_text(
            pagina("Informe de análisis · Tobii G3", cuerpo_index, subtitulo=subtitulo), encoding="utf8"
        )
        final = destino / datetime.now().strftime("analisis_%Y%m%d_%H%M%S_%f")
        raiz.rename(final)
    return final / "index.html"


def consolidar_lote(destino: Path | str, resultados_lote: list[dict], raiz_temp: Path | str) -> Path:
    destino = Path(destino)
    destino.mkdir(exist_ok=True, parents=True)
    raiz_temp = Path(raiz_temp)
    (raiz_temp / "plotly.min.js").write_text(get_plotlyjs(), encoding="utf8")

    filas_bloques, filas_parp, hojas_global, enlaces = [], [], {}, []
    bloques_consolidados = []
    idx_global = 0
    for item in resultados_lote:
        ses_id = item["sesion_dir"]
        etiqueta = item["etiqueta"]
        for r in item["totales"]:
            filas_bloques.append({"Sesión": etiqueta, **r})
        for rp in item["parpadeos"]:
            filas_parp.append({"Sesión": etiqueta, **rp})
        for k, df in item["hojas"].items():
            if not df.empty:
                hojas_global.setdefault(k, []).append(df.assign(Sesión=etiqueta))
        for bp in item.get("bloques_payload", []):
            idx_global += 1
            bp_copy = dict(bp)
            bp_copy["index"] = idx_global
            bp_copy["nombre"] = f"{etiqueta} · {bp['nombre']}"
            bp_copy["sesion"] = etiqueta
            bp_copy["slug"] = f"{ses_id}/{bp['slug']}"
            if bp_copy.get("vista"):
                v = dict(bp_copy["vista"])
                if v.get("escena_url"):
                    v["escena_url"] = f"{ses_id}/{v['escena_url']}"
                if v.get("mapa_png_url"):
                    v["mapa_png_url"] = f"{ses_id}/{v['mapa_png_url']}"
                bp_copy["vista"] = v
            bloques_consolidados.append(bp_copy)
        enlaces.append(
            f'<li><a class="btn-link" href="{ses_id}/index.html"><strong>{escape(etiqueta)}</strong> '
            f'<span class="pill">{len(item["totales"])} bloque(s)</span> '
            f'<span class="pill">{fmt_num(item["cobertura_media"], 1, "% cov. media")}</span></a></li>'
        )

    df_maestro = pd.DataFrame(filas_bloques)
    df_parp_m = pd.DataFrame(filas_parp)
    with pd.ExcelWriter(raiz_temp / "consolidado_lote.xlsx", engine="openpyxl") as w:
        df_maestro.to_excel(w, sheet_name="Bloques_Consolidado", index=False)
        df_parp_m.to_excel(w, sheet_name="Resumen_Parpadeos", index=False)
        for k, dfs in hojas_global.items():
            if dfs:
                pd.concat(dfs, ignore_index=True).to_excel(w, sheet_name=k[:31], index=False)
        estilizar_excel(w)

    studio_data = _limpiar_json({
        "tipo": "lote",
        "creado": datetime.now().isoformat(timespec="seconds"),
        "titulo": f"Lote consolidado ({len(resultados_lote)} sesiones)",
        "subtitulo": f"{len(resultados_lote)} grabaciones procesadas · {len(bloques_consolidados)} bloques totales",
        "meta": {"participante": f"{len(resultados_lote)} participantes"},
        "parametros": {},
        "interpretacion": [
            f"Se consolidaron {len(resultados_lote)} sesiones con un total de {len(bloques_consolidados)} bloque(s).",
            "Puedes explorar cualquier sesión y bloque en la barra lateral o comparar dos sesiones/bloques lado a lado en la pestaña Comparar A/B.",
        ],
        "totales": filas_bloques,
        "parpadeos_totales": filas_parp,
        "bloques": bloques_consolidados,
        "archivos": {
            "html": "index.html",
            "excel": "consolidado_lote.xlsx",
            "pdf": None,
            "parametros": None,
        },
    })
    (raiz_temp / "data.json").write_text(json.dumps(studio_data, ensure_ascii=False), encoding="utf8")

    cuerpo = (
        '<div style="display:flex;gap:10px;flex-wrap:wrap;margin-bottom:16px">'
        '<a class="btn-link" href="consolidado_lote.xlsx" download>⬇ Descargar Excel Maestro Consolidado (.xlsx)</a>'
        "</div>"
        f"<section><h2>Sesiones procesadas ({len(resultados_lote)})</h2>"
        '<ul style="list-style:none;padding:0;display:flex;flex-direction:column;gap:8px">'
        + "".join(enlaces) + "</ul></section>"
        '<section style="margin-top:16px"><h2>Tabla consolidada de bloques</h2>' + tabla_html(df_maestro) + "</section>"
    )
    (raiz_temp / "index.html").write_text(
        pagina("Informe consolidado por lotes · Tobii G3", cuerpo, subtitulo=f"{len(resultados_lote)} grabaciones procesadas"),
        encoding="utf8",
    )
    final = destino / datetime.now().strftime("lote_%Y%m%d_%H%M%S_%f")
    raiz_temp.rename(final)
    return final / "index.html"


def listar_historial(destino: Path | str) -> list[dict]:
    """Escanea `resultados_eye_tracking` para listar informes previos cargables en el Estudio."""
    destino = Path(destino)
    if not destino.is_dir():
        return []
    items = []
    for p in sorted(destino.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_dir() or p.name.startswith("tmp_"):
            continue
        if not (p / "index.html").is_file():
            continue
        info = {
            "id": p.name,
            "tipo": "lote" if p.name.startswith("lote_") else ("xdf" if p.name.startswith("xdf_") else "individual"),
            "titulo": p.name,
            "subtitulo": "",
            "creado": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M"),
            "bloques": 0,
            "tiene_studio": (p / "data.json").is_file(),
            "html": f"informes/{p.name}/index.html",
            "excel": (
                f"informes/{p.name}/resumen.xlsx"
                if (p / "resumen.xlsx").is_file()
                else (
                    f"informes/{p.name}/consolidado_lote.xlsx"
                    if (p / "consolidado_lote.xlsx").is_file()
                    else (f"informes/{p.name}/resumen_xdf.xlsx" if (p / "resumen_xdf.xlsx").is_file() else None)
                )
            ),
            "pdf": f"informes/{p.name}/informe_detallado.pdf" if (p / "informe_detallado.pdf").is_file() else None,
            "data_url": f"informes/{p.name}/data.json" if (p / "data.json").is_file() else None,
        }
        if (p / "data.json").is_file():
            try:
                d = json.loads((p / "data.json").read_text(encoding="utf8"))
                info["titulo"] = d.get("titulo") or p.name
                info["subtitulo"] = d.get("subtitulo") or ""
                info["tipo"] = d.get("tipo") or info["tipo"]
                info["bloques"] = len(d.get("bloques") or [])
            except Exception:
                pass
        elif (p / "parametros.json").is_file():
            try:
                pr = json.loads((p / "parametros.json").read_text(encoding="utf8"))
                meta = pr.get("metadatos") or {}
                info["titulo"] = meta.get("participante") or meta.get("grabacion") or p.name
                info["bloques"] = len(pr.get("bloques") or [])
            except Exception:
                pass
        items.append(info)
    return items

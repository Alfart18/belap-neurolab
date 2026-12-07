"""Renderizado de imágenes de alta resolución (PNG) e informes PDF (fpdf2 / Pillow)."""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import numpy as np
import pandas as pd
from PIL import Image, ImageDraw, ImageFont

from .parser import FUERA


def fmt_num(v, dec: int = 1, suf: str = "") -> str:
    if v is None or pd.isna(v):
        return "—"
    return f"{float(v):.{dec}f}{suf}"


def buscar_fuente_ttf(negrita: bool = False) -> str | None:
    candidatos = (
        [
            r"C:\Windows\Fonts\segoeuib.ttf", r"C:\Windows\Fonts\arialbd.ttf",
            r"C:\Windows\Fonts\calibrib.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        ]
        if negrita
        else [
            r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\arial.ttf",
            r"C:\Windows\Fonts\calibri.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    )
    return next((p for p in candidatos if os.path.isfile(p)), None)


def cargar_fuente_pil(tamano: int = 14, negrita: bool = False):
    ruta = buscar_fuente_ttf(negrita)
    if ruta:
        try:
            return ImageFont.truetype(ruta, tamano)
        except Exception:
            pass
    return ImageFont.load_default()


def render_mapa_png(vista: dict, tablas: dict) -> Image.Image:
    """Genera imagen PNG en alta resolución del mapa de calor + fijaciones + AOI (rectángulos y polígonos)."""
    vis_w, vis_h = vista["vis_w"], vista["vis_h"]
    target_w = 1080
    scale = target_w / max(1, vis_w)
    target_h = max(260, min(900, int(round(vis_h * scale))))
    sx, sy = target_w / max(1, vis_w), target_h / max(1, vis_h)

    if vista["frame_vis"] is not None:
        base = Image.fromarray(vista["frame_vis"][:, :, ::-1]).convert("RGBA").resize(
            (target_w, target_h), Image.Resampling.LANCZOS
        )
    else:
        base = Image.new("RGBA", (target_w, target_h), (18, 34, 40, 255))

    z = np.clip(vista["matriz_norm"], 0.0, 1.0)
    stops = np.array([0.00, 0.10, 0.35, 0.65, 1.00], dtype=np.float32)
    r = np.interp(z, stops, [0, 0, 0, 255, 255]).astype(np.uint8)
    g = np.interp(z, stops, [0, 125, 230, 225, 25]).astype(np.uint8)
    b = np.interp(z, stops, [0, 255, 130, 0, 0]).astype(np.uint8)
    a = np.interp(z, stops, [0, 72, 122, 168, 214]).astype(np.uint8)
    hm_rgba = np.stack([r, g, b, a], axis=-1)
    hm_img = Image.fromarray(hm_rgba, mode="RGBA").resize((target_w, target_h), Image.Resampling.BILINEAR)
    comp = Image.alpha_composite(base, hm_img)

    draw = ImageDraw.Draw(comp, "RGBA")
    font_lbl = cargar_fuente_pil(18, negrita=True)
    font_num = cargar_fuente_pil(14, negrita=True)
    a_df = tablas["Áreas"]

    for ap in vista["apartados_vis"]:
        if ap.get("tipo") == "poly" and ap.get("puntos"):
            pts_poly = [(int(round(p[0] * sx)), int(round(p[1] * sy))) for p in ap["puntos"]]
            if len(pts_poly) >= 3:
                draw.polygon(pts_poly, fill=(0, 255, 150, 22), outline=(0, 255, 150, 240))
                for pi in range(len(pts_poly)):
                    p0 = pts_poly[pi]
                    p1 = pts_poly[(pi + 1) % len(pts_poly)]
                    draw.line([p0, p1], fill=(0, 255, 150, 240), width=3)
            lx_ref, ly_ref = pts_poly[0] if pts_poly else (4, 4)
        else:
            x1, y1 = int(round(ap["x1"] * sx)), int(round(ap["y1"] * sy))
            x2, y2 = int(round(ap["x2"] * sx)), int(round(ap["y2"] * sy))
            draw.rectangle(
                [x1, y1, max(x1 + 2, x2 - 1), max(y1 + 2, y2 - 1)],
                fill=(0, 255, 150, 18),
                outline=(0, 255, 150, 240),
                width=3,
            )
            lx_ref, ly_ref = x1, y1

        fila = a_df[a_df["Área"] == ap["nombre"]]
        suf = f" ({fila.iloc[0]['Mirada_s']:.2f}s · {fila.iloc[0]['Bloque_pct']:.1f}%)" if not fila.empty else ""
        etiq = f"{ap['nombre']}{suf}"
        tb = draw.textbbox((0, 0), etiq, font=font_lbl)
        tw, th = tb[2] - tb[0] + 14, tb[3] - tb[1] + 10
        lx = min(max(4, lx_ref + 4), max(4, target_w - tw - 4))
        ly = min(max(4, ly_ref + 4), max(4, target_h - th - 4))
        draw.rectangle([lx, ly, lx + tw, ly + th], fill=(10, 42, 46, 215))
        draw.text((lx + 7, ly + 4), etiq, fill=(0, 255, 150, 255), font=font_lbl)

    f_vis = vista["f_vis"]
    if len(f_vis):
        pts = [(r.X_px * sx, r.Y_px * sy) for r in f_vis.itertuples(index=False)]
        for i in range(len(pts) - 1):
            draw.line([pts[i], pts[i + 1]], fill=(255, 255, 255, 200), width=2)
        t_max = max(float(f_vis["Inicio_s"].max()), 0.001)
        for idx_p, r in enumerate(f_vis.itertuples(index=False)):
            px, py = pts[idx_p]
            rad = float(np.clip(r.Duración_s * 24, 11, 28))
            frac = float(r.Inicio_s) / t_max
            cr = int(np.interp(frac, [0, 0.5, 1], [65, 205, 248]))
            cg = int(np.interp(frac, [0, 0.5, 1], [20, 65, 215]))
            cb = int(np.interp(frac, [0, 0.5, 1], [150, 140, 45]))
            draw.ellipse(
                [px - rad, py - rad, px + rad, py + rad],
                fill=(cr, cg, cb, 225),
                outline=(255, 255, 255, 255),
                width=2,
            )
            num = str(int(r.Orden))
            nb = draw.textbbox((0, 0), num, font=font_num)
            draw.text(
                (px - (nb[2] - nb[0]) / 2, py - (nb[3] - nb[1]) / 2 - 1),
                num,
                fill=(255, 255, 255, 255),
                font=font_num,
            )

    cbar_w = 64
    out = Image.new("RGB", (target_w + cbar_w, target_h), (12, 24, 29))
    out.paste(comp.convert("RGB"), (0, 0))
    od = ImageDraw.Draw(out)
    f_sm = cargar_fuente_pil(12, negrita=False)
    od.text((target_w + 8, 8), "Calor", fill=(210, 238, 234), font=f_sm)
    top_c, bot_c = 30, target_h - 24
    for y in range(top_c, max(top_c + 1, bot_c)):
        v = 1.0 - (y - top_c) / max(1, bot_c - top_c)
        cr = int(np.interp(v, stops, [18, 0, 0, 255, 255]))
        cg = int(np.interp(v, stops, [34, 125, 230, 225, 25]))
        cb = int(np.interp(v, stops, [40, 255, 130, 0, 0]))
        od.line([(target_w + 14, y), (target_w + 30, y)], fill=(cr, cg, cb))
    od.text((target_w + 35, top_c - 4), "1.0", fill=(190, 220, 216), font=f_sm)
    od.text((target_w + 35, (top_c + bot_c) // 2 - 6), "0.5", fill=(190, 220, 216), font=f_sm)
    od.text((target_w + 35, bot_c - 10), "0.0", fill=(190, 220, 216), font=f_sm)
    return out


def render_barras_aoi_png(a_df: pd.DataFrame) -> Image.Image:
    n = max(1, len(a_df))
    w, h = 960, max(190, 56 + n * 42)
    img = Image.new("RGB", (w, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    f_tit = cargar_fuente_pil(16, negrita=True)
    f_lbl = cargar_fuente_pil(14, negrita=False)
    f_val = cargar_fuente_pil(13, negrita=True)
    d.text((16, 12), "Distribución del tiempo de mirada por Área de Interés (AOI)", fill=(15, 52, 60), font=f_tit)

    max_s = max(float(a_df["Mirada_s"].max()) if len(a_df) else 1.0, 0.001)
    x0, x1 = 230, w - 130
    for i, r in enumerate(a_df.itertuples(index=False)):
        y = 50 + i * 40
        nom = str(r.Área)[:26]
        d.text((16, y + 6), nom, fill=(24, 52, 58), font=f_lbl)
        d.rectangle([x0, y + 4, x1, y + 28], fill=(235, 243, 242))
        bw = int((float(r.Mirada_s) / max_s) * (x1 - x0))
        color = (12, 125, 110) if r.Área != FUERA else (140, 165, 170)
        if bw > 0:
            d.rectangle([x0, y + 4, x0 + bw, y + 28], fill=color)
        d.text((x1 + 10, y + 7), f"{r.Mirada_s:.2f} s ({r.Bloque_pct:.1f}%)", fill=(15, 52, 60), font=f_val)
    return img


def render_temporal_png(g: pd.DataFrame, m: pd.DataFrame, p: pd.DataFrame, b: dict) -> Image.Image:
    w, h = 980, 380
    img = Image.new("RGB", (w, h), (250, 252, 252))
    d = ImageDraw.Draw(img)
    f_tit = cargar_fuente_pil(14, negrita=True)
    f_sm = cargar_fuente_pil(11, negrita=False)
    dur = max(float(b["t_fin"]) - float(b["t_ini"]), 0.001)
    x0, x1 = 68, w - 24

    def dibujar_serie(y_top, y_bot, titulo, xs, ys, color, unidad, marcas_x=None):
        d.text((x0, y_top - 20), titulo, fill=(15, 52, 60), font=f_tit)
        d.rectangle([x0, y_top, x1, y_bot], fill=(255, 255, 255), outline=(205, 222, 220), width=1)
        valid = np.isfinite(xs) & np.isfinite(ys)
        if valid.sum() < 2:
            d.text((x0 + 16, (y_top + y_bot) // 2 - 6), "Sin datos suficientes en este bloque.", fill=(110, 135, 140), font=f_sm)
            return
        xv, yv = xs[valid], ys[valid]
        if len(xv) > 600:
            idx = np.linspace(0, len(xv) - 1, 600, dtype=int)
            xv, yv = xv[idx], yv[idx]
        ymin, ymax = float(np.nanmin(yv)), float(np.nanmax(yv))
        if ymax - ymin < 0.05:
            ymin -= 0.5
            ymax += 0.5
        pad = (ymax - ymin) * 0.1
        ymin -= pad
        ymax += pad
        for frac in (0.0, 0.5, 1.0):
            yy = int(y_bot - frac * (y_bot - y_top))
            val = ymin + frac * (ymax - ymin)
            d.line([(x0, yy), (x1, yy)], fill=(236, 243, 242))
            d.text((8, yy - 6), f"{val:.1f} {unidad}", fill=(80, 105, 110), font=f_sm)
        pts = [
            (
                int(x0 + np.clip(tx / dur, 0, 1) * (x1 - x0)),
                int(y_bot - ((ty - ymin) / (ymax - ymin)) * (y_bot - y_top)),
            )
            for tx, ty in zip(xv, yv)
        ]
        d.line(pts, fill=color, width=2)
        if marcas_x is not None and len(marcas_x):
            for mx in marcas_x:
                px = int(x0 + np.clip(float(mx) / dur, 0, 1) * (x1 - x0))
                d.line([(px, y_top), (px, y_bot)], fill=(225, 65, 65), width=1)

    dibujar_serie(
        32, 165, f"Diámetro Pupilar (mm) y Parpadeos detectados ({len(p)})",
        g["s"].to_numpy(dtype=float) if len(g) else np.array([]),
        g["Pupila_mm"].to_numpy(dtype=float) if len(g) else np.array([]),
        (0, 130, 165), "mm",
        marcas_x=p["Inicio_s"].to_numpy(dtype=float) if len(p) else None,
    )
    dibujar_serie(
        210, 345, "Movimiento de Cabeza (Giroscopio IMU °/s)",
        (m["t"] - float(b["t_ini"])).to_numpy(dtype=float) if len(m) else np.array([]),
        m["Giro_deg_s"].to_numpy(dtype=float) if len(m) else np.array([]),
        (215, 130, 20), "°/s",
    )
    d.text((x0, 354), "0.0 s", fill=(80, 105, 110), font=f_sm)
    d.text(((x0 + x1) // 2 - 20, 354), f"{dur / 2:.1f} s", fill=(80, 105, 110), font=f_sm)
    d.text((x1 - 45, 354), f"{dur:.1f} s", fill=(80, 105, 110), font=f_sm)
    return img


def generar_interpretacion(totales: list[dict], detalles_bloques: list[dict], meta: dict) -> list[str]:
    lineas = []
    part = meta.get("participante") or meta.get("grabacion") or "el participante"
    dur_tot = sum(float(r["Duración_s"]) for r in totales)
    cov_med = float(np.nanmean([r["Cobertura_válida_pct"] for r in totales])) if totales else 0.0
    calidad = (
        "excelente"
        if cov_med >= 85
        else ("aceptable" if cov_med >= 65 else "baja (revisar calibración o pérdidas de seguimiento)")
    )
    lineas.append(
        f"Se analizaron {len(totales)} bloque(s) de {part} con una duración acumulada de {dur_tot:.2f} s. "
        f"La cobertura media de mirada válida fue de {cov_med:.1f}%, lo cual indica una calidad de registro {calidad}."
    )
    tot_fij = sum(int(r["Fijaciones"]) for r in totales)
    tot_parp = sum(int(r["Parpadeos"]) for r in totales)
    pup_vals = [r["Pupila_media_mm"] for r in totales if pd.notna(r.get("Pupila_media_mm"))]
    pup_txt = (
        f"con un diámetro pupilar medio de {np.mean(pup_vals):.2f} mm"
        if pup_vals
        else "sin señal pupilar válida"
    )
    lineas.append(
        f"En total se identificaron {tot_fij} fijaciones oculares y {tot_parp} parpadeos bilaterales, {pup_txt}."
    )
    for item in detalles_bloques:
        a_df = item["tablas"]["Áreas"]
        solo_aoi = a_df[a_df["Área"] != FUERA]
        if not solo_aoi.empty and solo_aoi["Mirada_s"].sum() > 0:
            top = solo_aoi.sort_values("Mirada_s", ascending=False).iloc[0]
            ttff = fmt_num(top["TTFF_mirada_s"], 2, " s")
            lineas.append(
                f"En '{item['bloque']['nombre']}', el área dominante fue '{top['Área']}' "
                f"({top['Mirada_s']:.2f} s · {top['Bloque_pct']:.1f}%, primera mirada a los {ttff}, "
                f"{int(top['Fijaciones'])} fijaciones y {int(top['Revisitas'])} revisitas)."
            )
    return lineas


def generar_pdf_detallado(
    ruta_pdf: Path,
    totales: list[dict],
    parp_totales: list[dict],
    detalles_bloques: list[dict],
    meta: dict,
    parametros: dict,
) -> bool:
    interpretacion = generar_interpretacion(totales, detalles_bloques, meta)

    try:
        from fpdf import FPDF
        usar_fpdf = True
    except ImportError:
        usar_fpdf = False

    if usar_fpdf:
        ttf_reg = buscar_fuente_ttf(False)
        ttf_bld = buscar_fuente_ttf(True)
        tiene_uni = bool(ttf_reg and ttf_bld)

        def clean(txt):
            s = str(txt)
            return s if tiene_uni else s.encode("latin-1", "replace").decode("latin-1")

        class ReportePDF(FPDF):
            def header(self):
                if self.page_no() == 1:
                    return
                self.set_font(fam, "B", 8.5)
                self.set_text_color(75, 108, 114)
                self.cell(0, 6, clean("Eye-Tracking Studio Pro · Tobii G3  |  Informe Detallado"), align="R")
                self.ln(7)
                self.set_draw_color(205, 224, 220)
                self.line(10, self.get_y(), 200, self.get_y())
                self.ln(3)

            def footer(self):
                self.set_y(-13)
                self.set_font(fam, "", 8)
                self.set_text_color(105, 125, 130)
                self.cell(
                    0, 6,
                    clean(f"Generado el {datetime.now().strftime('%d/%m/%Y %H:%M')}  ·  Página {self.page_no()}/{{nb}}"),
                    align="C",
                )

        pdf = ReportePDF("P", "mm", "A4")
        pdf.set_auto_page_break(auto=True, margin=16)
        pdf.alias_nb_pages()

        if tiene_uni:
            fam = "UI"
            pdf.add_font(fam, "", ttf_reg)
            pdf.add_font(fam, "B", ttf_bld)
        else:
            fam = "Helvetica"

        def titulo_sec(txt):
            pdf.set_font(fam, "B", 12)
            pdf.set_text_color(14, 58, 66)
            pdf.set_fill_color(233, 245, 243)
            pdf.cell(0, 8, clean("  " + txt), fill=True)
            pdf.ln(10)

        def dibujar_tabla(headers, rows, widths):
            pdf.set_font(fam, "B", 7.8)
            pdf.set_fill_color(15, 58, 65)
            pdf.set_text_color(255, 255, 255)
            for h, w in zip(headers, widths):
                pdf.cell(w, 6.5, clean(h), border=1, fill=True, align="C")
            pdf.ln()
            pdf.set_font(fam, "", 7.6)
            pdf.set_text_color(22, 48, 54)
            for ri, row in enumerate(rows):
                if pdf.get_y() > 268:
                    pdf.add_page()
                    pdf.set_font(fam, "B", 7.8)
                    pdf.set_fill_color(15, 58, 65)
                    pdf.set_text_color(255, 255, 255)
                    for h, w in zip(headers, widths):
                        pdf.cell(w, 6.5, clean(h), border=1, fill=True, align="C")
                    pdf.ln()
                    pdf.set_font(fam, "", 7.6)
                    pdf.set_text_color(22, 48, 54)
                pdf.set_fill_color(246, 250, 249) if ri % 2 else pdf.set_fill_color(255, 255, 255)
                for ci, (val, w) in enumerate(zip(row, widths)):
                    al = "L" if ci == 0 else "R"
                    pdf.cell(w, 6, clean(str(val)[:26]), border=1, fill=True, align=al)
                pdf.ln()
            pdf.ln(3)

        pdf.add_page()
        pdf.set_fill_color(15, 54, 62)
        pdf.rect(0, 0, 210, 38, style="F")
        pdf.set_xy(12, 9)
        pdf.set_font(fam, "B", 18)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(0, 9, clean("INFORME DETALLADO DE EYE-TRACKING"))
        pdf.ln(9)
        pdf.set_x(12)
        pdf.set_font(fam, "", 10.5)
        pdf.set_text_color(188, 232, 225)
        sub_p = f"Tobii Pro Glasses 3  ·  Participante: {meta.get('participante') or 'No especificado'}  ·  Grabación: {meta.get('grabacion') or '—'}"
        pdf.cell(0, 6, clean(sub_p))
        pdf.set_y(44)

        titulo_sec("1. Ficha técnica y parámetros del análisis")
        modo_lbl = f"{parametros['velocidad_umbral']:g} {'°/s (Angular 3D)' if parametros['modo_ivt'] == 'angular' else 'px/s (Plano 2D)'}"
        ficha = [
            ("Participante", meta.get("participante") or "—", "Grabación", meta.get("grabacion") or "—"),
            ("Fecha grabación", meta.get("fecha") or "—", "Resolución video", f"{parametros['ancho_px']} × {parametros['alto_px']} px"),
            ("Umbral I-VT", modo_lbl, "Duración mín. fijación", f"{parametros['duracion_minima_ms']:g} ms"),
            ("Hueco máx. señal", f"{parametros['hueco_max_ms']:g} ms", "Bloques analizados", str(len(totales))),
        ]
        dibujar_tabla(["Parámetro", "Valor", "Parámetro", "Valor"], ficha, [38, 57, 42, 53])

        titulo_sec("2. Síntesis analítica automática")
        pdf.set_font(fam, "", 9.5)
        pdf.set_text_color(25, 50, 56)
        for par in interpretacion:
            pdf.multi_cell(0, 5.5, clean("• " + par))
            pdf.ln(1.5)
        pdf.ln(2)

        titulo_sec("3. Resumen comparativo por bloques")
        h_blq = ["Bloque", "Frames", "Dur(s)", "Cob(%)", "Fijac.", "Sacad.", "Parp.", "Pup(mm)", "Giro(°/s)"]
        w_blq = [38, 25, 16, 17, 15, 16, 15, 22, 26]
        r_blq = [
            [
                r["Bloque"][:20], f"{r['Frame_Inicio']}-{r['Frame_Fin']}",
                fmt_num(r["Duración_s"], 2), fmt_num(r["Cobertura_válida_pct"], 1),
                str(r["Fijaciones"]), str(r["Sacadas"]), str(r["Parpadeos"]),
                fmt_num(r["Pupila_media_mm"], 2), fmt_num(r["Giro_medio_deg_s"], 1),
            ]
            for r in totales
        ]
        dibujar_tabla(h_blq, r_blq, w_blq)

        titulo_sec("4. Resumen global de parpadeos")
        h_prp = ["Bloque", "Hubo", "Total", "Tasa (/min)", "Dur. media (ms)", "Ojos cerrados (s)"]
        w_prp = [48, 18, 20, 32, 36, 36]
        r_prp = [
            [
                rp["Bloque"][:24], rp["Hubo_Parpadeos"], str(rp["Total_Parpadeos"]),
                fmt_num(rp["Tasa_Parpadeos_min"], 2), fmt_num(rp["Duración_Media_Parpadeo_ms"], 1),
                fmt_num(rp["Tiempo_Total_Ojos_Cerrados_s"], 3),
            ]
            for rp in parp_totales
        ]
        dibujar_tabla(h_prp, r_prp, w_prp)

        for idx_d, item in enumerate(detalles_bloques, 1):
            b, r, tablas, vista = item["bloque"], item["resumen"], item["tablas"], item["vista"]
            pdf.add_page()
            rec_txt = " (Recortado a la captura)" if vista["recortado"] else " (Escena completa)"
            titulo_sec(f"Bloque {idx_d}: {b['nombre']}{rec_txt}")

            kpis = [
                ("Frames", f"{r['Frame_Inicio']}–{r['Frame_Fin']}"),
                ("Duración", fmt_num(r["Duración_s"], 2, " s")),
                ("Cobertura", fmt_num(r["Cobertura_válida_pct"], 1, "%")),
                ("Fijaciones", str(r["Fijaciones"])),
                ("Parpadeos", f"{r['Parpadeos']} ({fmt_num(r['Parpadeos_por_min'], 1)}/m)"),
                ("Pupila", fmt_num(r["Pupila_media_mm"], 2, " mm")),
            ]
            kw = 190 / len(kpis)
            y_kpi = pdf.get_y()
            for ki, (kl, kv) in enumerate(kpis):
                xk = 10 + ki * kw
                pdf.set_fill_color(242, 249, 247)
                pdf.set_draw_color(198, 222, 218)
                pdf.rect(xk, y_kpi, kw - 1.5, 14, style="DF")
                pdf.set_xy(xk + 1.5, y_kpi + 1.5)
                pdf.set_font(fam, "", 7)
                pdf.set_text_color(80, 108, 114)
                pdf.cell(kw - 4, 4, clean(kl.upper()))
                pdf.set_xy(xk + 1.5, y_kpi + 6.5)
                pdf.set_font(fam, "B", 9.5)
                pdf.set_text_color(14, 56, 62)
                pdf.cell(kw - 4, 5, clean(kv))
            pdf.set_y(y_kpi + 18)

            ruta_img_mapa = item["ruta_mapa_png"]
            with Image.open(ruta_img_mapa) as im_m:
                iw, ih = im_m.size
            ratio = min(190.0 / iw, 112.0 / ih)
            dw, dh = iw * ratio, ih * ratio
            pdf.image(str(ruta_img_mapa), x=10 + (190.0 - dw) / 2.0, w=dw, h=dh)
            pdf.ln(3)

            a_df = tablas["Áreas"]
            h_aoi = ["Área (AOI)", "Mirada(s)", "% Blq", "TTFF(s)", "Fij.", "DurF(ms)", "Vis/Rev", "Parp", "Pup(mm)", "Dil(%)", "Cabeza"]
            w_aoi = [31, 16, 14, 15, 11, 17, 16, 12, 18, 18, 22]
            r_aoi = [
                [
                    str(row.Área)[:18], fmt_num(row.Mirada_s, 2), fmt_num(row.Bloque_pct, 1),
                    fmt_num(row.TTFF_mirada_s, 2), str(int(row.Fijaciones)),
                    fmt_num(row.Dur_media_fij_ms, 0), f"{int(row.Visitas)}/{int(row.Revisitas)}",
                    str(int(row.Parpadeos)), fmt_num(row.Pupila_mm, 2),
                    fmt_num(row.Dilatación_Bloque_pct, 1), fmt_num(row.Vel_Cabeza_deg_s, 1),
                ]
                for row in a_df.itertuples(index=False)
            ]
            dibujar_tabla(h_aoi, r_aoi, w_aoi)

            pdf.add_page()
            titulo_sec(f"Bloque {idx_d} ({b['nombre']}) · Gráficos de distribución y señales")
            with Image.open(item["ruta_barras_png"]) as im_b:
                bw, bh = im_b.size
            bh_mm = min(72.0, 186.0 * (bh / max(1, bw)))
            pdf.image(str(item["ruta_barras_png"]), x=12, w=186.0, h=bh_mm)
            pdf.ln(4)
            pdf.image(str(item["ruta_temp_png"]), x=12, w=186.0)
            pdf.ln(4)

            trans = tablas["Transiciones_AOI"]
            if trans is not None and not trans.empty:
                titulo_sec("Matriz de transiciones entre Áreas de Interés")
                cols_t = list(trans.columns)[:8]
                wt = [190.0 / len(cols_t)] * len(cols_t)
                rt = [[str(v) for v in row[: len(cols_t)]] for row in trans.itertuples(index=False)]
                dibujar_tabla([str(c)[:16] for c in cols_t], rt, wt)

            f_df = tablas["Fijaciones"]
            if not f_df.empty:
                titulo_sec(f"Detalle de fijaciones (mostrando hasta 15 de {len(f_df)})")
                hf = ["#", "Inicio (s)", "Duración (s)", "X (px)", "Y (px)", "Área", "Pupila (mm)", "Z 3D (mm)"]
                wf = [12, 22, 24, 20, 20, 42, 24, 26]
                rf = [
                    [
                        int(row.Orden), fmt_num(row.Inicio_s, 2), fmt_num(row.Duración_s, 3),
                        fmt_num(row.X_px, 0), fmt_num(row.Y_px, 0), str(row.Área)[:22],
                        fmt_num(row.Pupila_mm, 2), fmt_num(row.Profundidad_3D_mm, 0),
                    ]
                    for row in f_df.head(15).itertuples(index=False)
                ]
                dibujar_tabla(hf, rf, wf)

        pdf.output(str(ruta_pdf))
        return True

    # Respaldo Pillow si fpdf2 no está instalado
    PW, PH = 1240, 1754
    f_h1 = cargar_fuente_pil(32, True)
    f_h2 = cargar_fuente_pil(22, True)
    f_txt = cargar_fuente_pil(17, False)
    f_sm = cargar_fuente_pil(15, False)
    paginas = []

    p1 = Image.new("RGB", (PW, PH), (255, 255, 255))
    d1 = ImageDraw.Draw(p1)
    d1.rectangle([0, 0, PW, 140], fill=(15, 54, 62))
    d1.text((48, 34), "INFORME DETALLADO DE EYE-TRACKING · TOBII G3", fill=(255, 255, 255), font=f_h1)
    d1.text((48, 86), f"Participante: {meta.get('participante') or '—'}  |  Bloques: {len(totales)}", fill=(188, 232, 225), font=f_txt)
    y = 175
    d1.text((48, y), "Síntesis analítica automática", fill=(14, 58, 66), font=f_h2)
    y += 42
    for par in interpretacion:
        palabras, linea = par.split(), "•"
        for pal in palabras:
            if len(linea) + len(pal) + 1 > 92:
                d1.text((54, y), linea, fill=(25, 50, 56), font=f_txt)
                y += 28
                linea = "  " + pal
            else:
                linea += " " + pal
        d1.text((54, y), linea, fill=(25, 50, 56), font=f_txt)
        y += 38
    paginas.append(p1)

    for idx_d, item in enumerate(detalles_bloques, 1):
        pg = Image.new("RGB", (PW, PH), (255, 255, 255))
        dp = ImageDraw.Draw(pg)
        b, r = item["bloque"], item["resumen"]
        dp.rectangle([0, 0, PW, 92], fill=(15, 54, 62))
        dp.text((48, 28), f"Bloque {idx_d}: {b['nombre']}  (Frames {r['Frame_Inicio']}–{r['Frame_Fin']} · {r['Duración_s']:.2f} s)", fill=(255, 255, 255), font=f_h2)
        y = 115
        for key, max_h in [("ruta_mapa_png", 620), ("ruta_barras_png", 320), ("ruta_temp_png", 430)]:
            with Image.open(item[key]) as im_k:
                ratio = min(1140 / im_k.width, max_h / im_k.height)
                im_r = im_k.resize((int(im_k.width * ratio), int(im_k.height * ratio)), Image.Resampling.LANCZOS)
                pg.paste(im_r, ((PW - im_r.width) // 2, y))
                y += im_r.height + 22
        paginas.append(pg)

    paginas[0].save(str(ruta_pdf), "PDF", resolution=150.0, save_all=True, append_images=paginas[1:])
    return False

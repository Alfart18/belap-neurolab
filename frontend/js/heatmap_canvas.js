/* ==========================================================================
   heatmap_canvas.js — Motor interactivo HiDPI de Mapa de Calor, Scanpath Replay,
   AOIs (rectángulos + polígonos), paletas en vivo y tooltips
   ========================================================================== */
(() => {
  const PALETTES = {
    thermal: [
      [0.00, 0, 0, 0, 0],
      [0.10, 0, 125, 255, 85],
      [0.35, 0, 230, 130, 155],
      [0.65, 255, 225, 0, 210],
      [1.00, 255, 25, 0, 245],
    ],
    inferno: [
      [0.00, 0, 0, 4, 0],
      [0.15, 66, 10, 104, 115],
      [0.45, 187, 55, 84, 175],
      [0.75, 249, 142, 9, 220],
      [1.00, 252, 255, 164, 248],
    ],
    turbo: [
      [0.00, 48, 18, 59, 0],
      [0.18, 62, 118, 238, 115],
      [0.42, 40, 214, 152, 165],
      [0.70, 248, 196, 36, 215],
      [1.00, 180, 18, 22, 248],
    ],
    gray: [
      [0.00, 20, 20, 20, 0],
      [0.20, 110, 110, 110, 100],
      [0.55, 195, 195, 195, 170],
      [1.00, 255, 255, 255, 240],
    ],
  };

  function samplePalette(name, v) {
    const stops = PALETTES[name] || PALETTES.thermal;
    const clamped = Math.max(0, Math.min(1, v));
    for (let i = 0; i < stops.length - 1; i++) {
      const a = stops[i], b = stops[i + 1];
      if (clamped >= a[0] && clamped <= b[0]) {
        const t = (clamped - a[0]) / Math.max(1e-6, b[0] - a[0]);
        return [
          Math.round(a[1] + (b[1] - a[1]) * t),
          Math.round(a[2] + (b[2] - a[2]) * t),
          Math.round(a[3] + (b[3] - a[3]) * t),
          Math.round(a[4] + (b[4] - a[4]) * t),
        ];
      }
    }
    const last = stops[stops.length - 1];
    return [last[1], last[2], last[3], last[4]];
  }

  function gaussianBlur2D(grid, h, w, sigma) {
    const radius = Math.max(1, Math.min(36, Math.round(sigma * 3)));
    const kernel = new Float32Array(radius * 2 + 1);
    let sum = 0;
    const inv2s2 = 1 / (2 * sigma * sigma);
    for (let i = -radius; i <= radius; i++) {
      const val = Math.exp(-(i * i) * inv2s2);
      kernel[i + radius] = val;
      sum += val;
    }
    for (let i = 0; i < kernel.length; i++) kernel[i] /= sum;

    const tmp = new Float32Array(h * w);
    for (let y = 0; y < h; y++) {
      const rowOff = y * w;
      for (let x = 0; x < w; x++) {
        let acc = 0;
        for (let k = -radius; k <= radius; k++) {
          const xx = Math.min(w - 1, Math.max(0, x + k));
          acc += grid[rowOff + xx] * kernel[k + radius];
        }
        tmp[rowOff + x] = acc;
      }
    }

    const out = new Float32Array(h * w);
    let maxVal = 0;
    for (let x = 0; x < w; x++) {
      for (let y = 0; y < h; y++) {
        let acc = 0;
        for (let k = -radius; k <= radius; k++) {
          const yy = Math.min(h - 1, Math.max(0, y + k));
          acc += tmp[yy * w + x] * kernel[k + radius];
        }
        out[y * w + x] = acc;
        if (acc > maxVal) maxVal = acc;
      }
    }
    if (maxVal > 0) {
      for (let i = 0; i < out.length; i++) out[i] /= maxVal;
    }
    return out;
  }

  function puntoEnPoligono(x, y, pts) {
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const xi = pts[i][0], yi = pts[i][1], xj = pts[j][0], yj = pts[j][1];
      if (((yi > y) !== (yj > y)) && (x < (xj - xi) * (y - yi) / ((yj - yi) || 1e-9) + xi)) inside = !inside;
    }
    return inside;
  }

  function esAoiDinamica(ap) {
    if (!ap) return false;
    return ap.start_frame != null || ap.end_frame != null || (Array.isArray(ap.keyframes) && ap.keyframes.length > 0);
  }

  function interpolarAoiEnFrame(ap, frame) {
    if (!ap) return null;
    if (ap.start_frame != null && frame < Number(ap.start_frame)) return null;
    if (ap.end_frame != null && frame > Number(ap.end_frame)) return null;
    const kfs = Array.isArray(ap.keyframes) ? ap.keyframes : [];
    if (!kfs.length) return ap;
    if (kfs.length === 1 || frame <= kfs[0].frame) return { ...ap, ...kfs[0] };
    if (frame >= kfs[kfs.length - 1].frame) return { ...ap, ...kfs[kfs.length - 1] };

    let k0 = kfs[0], k1 = kfs[kfs.length - 1];
    for (let i = 0; i < kfs.length - 1; i++) {
      if (kfs[i].frame <= frame && frame <= kfs[i + 1].frame) {
        k0 = kfs[i]; k1 = kfs[i + 1];
        break;
      }
    }
    const denom = k1.frame - k0.frame;
    const alpha = denom > 1e-9 ? (frame - k0.frame) / denom : 0;
    if (ap.tipo === 'poly' && Array.isArray(k0.puntos) && Array.isArray(k1.puntos)) {
      const pts = k0.puntos.length === k1.puntos.length
        ? k0.puntos.map((p, idx) => [
            (1 - alpha) * p[0] + alpha * k1.puntos[idx][0],
            (1 - alpha) * p[1] + alpha * k1.puntos[idx][1],
          ])
        : (alpha < 0.5 ? k0.puntos : k1.puntos);
      const xs = pts.map(p => p[0]), ys = pts.map(p => p[1]);
      return { ...ap, puntos: pts, x1: Math.min(...xs), y1: Math.min(...ys), x2: Math.max(...xs), y2: Math.max(...ys) };
    }
    const x1 = (1 - alpha) * k0.x1 + alpha * k1.x1;
    const y1 = (1 - alpha) * k0.y1 + alpha * k1.y1;
    const x2 = (1 - alpha) * k0.x2 + alpha * k1.x2;
    const y2 = (1 - alpha) * k0.y2 + alpha * k1.y2;
    return { ...ap, x1: Math.min(x1, x2), y1: Math.min(y1, y2), x2: Math.max(x1, x2), y2: Math.max(y1, y2) };
  }

  class HeatmapRenderer {
    constructor(canvas, opts = {}) {
      this.canvas = canvas;
      this.ctx = canvas.getContext('2d');
      this.tooltipEl = opts.tooltipEl || null;
      this.onSelectFixation = opts.onSelectFixation || null;
      this.block = null;
      this.baseUrl = '';
      this.bgImg = null;
      this.rawFlat = null;
      this.cachedSigma = -1;
      this.cachedPalette = '';
      this.heatCanvas = document.createElement('canvas');
      this.selectedFixOrden = null;
      this.replayTime = null;

      this.config = {
        opacity: 0.75,
        sigma: 5.5,
        palette: 'thermal',
        showHeat: true,
        showPath: true,
        showFix: true,
        showNums: true,
        showAoi: true,
        showLabels: true,
      };

      this._bindPointer();
    }

    setBlock(block, reportBaseUrl) {
      this.block = block;
      this.baseUrl = reportBaseUrl;
      this.bgImg = null;
      this.cachedSigma = -1;
      this.cachedPalette = '';
      this.selectedFixOrden = null;
      this.replayTime = null;

      const v = block.vista;
      const maxDim = 1180;
      const scale = Math.min(1.6, maxDim / Math.max(1, v.vis_w, v.vis_h));
      this.canvas.width = Math.max(240, Math.round(v.vis_w * scale));
      this.canvas.height = Math.max(180, Math.round(v.vis_h * scale));
      this.sx = this.canvas.width / Math.max(1, v.vis_w);
      this.sy = this.canvas.height / Math.max(1, v.vis_h);

      const w = v.w_js || 0, h = v.h_js || 0;
      if (w > 0 && h > 0 && Array.isArray(v.grid_raw) && v.grid_raw.length === h) {
        const flat = new Float32Array(w * h);
        for (let y = 0; y < h; y++) {
          const row = v.grid_raw[y];
          for (let x = 0; x < w; x++) flat[y * w + x] = row[x] || 0;
        }
        this.rawFlat = flat;
      } else {
        this.rawFlat = null;
      }

      this.render();
      if (v.escena_url) {
        const img = new Image();
        img.onload = () => {
          if (this.block === block) {
            this.bgImg = img;
            this.render();
          }
        };
        img.src = reportBaseUrl + v.escena_url;
      }
    }

    updateConfig(partial) {
      Object.assign(this.config, partial);
      this.render();
    }

    setReplayTime(tSec) {
      this.replayTime = tSec;
      this.render();
    }

    selectFixation(orden) {
      this.selectedFixOrden = orden;
      this.render();
    }

    _rebuildHeatTexture() {
      const v = this.block.vista;
      const w = v.w_js || 0, h = v.h_js || 0;
      if (!this.rawFlat || !w || !h) return;
      if (this.cachedSigma === this.config.sigma && this.cachedPalette === this.config.palette) return;

      const blurred = gaussianBlur2D(this.rawFlat, h, w, this.config.sigma);
      this.heatCanvas.width = w;
      this.heatCanvas.height = h;
      const hctx = this.heatCanvas.getContext('2d');
      const imgData = hctx.createImageData(w, h);
      const data = imgData.data;

      for (let i = 0; i < blurred.length; i++) {
        const [r, g, b, a] = samplePalette(this.config.palette, blurred[i]);
        const o = i * 4;
        data[o] = r; data[o + 1] = g; data[o + 2] = b; data[o + 3] = a;
      }
      hctx.putImageData(imgData, 0, 0);
      this.cachedSigma = this.config.sigma;
      this.cachedPalette = this.config.palette;
    }

    render() {
      if (!this.block) return;
      const ctx = this.ctx;
      const W = this.canvas.width, H = this.canvas.height;
      const v = this.block.vista;
      const sx = this.sx, sy = this.sy;

      ctx.clearRect(0, 0, W, H);
      if (this.bgImg) {
        ctx.drawImage(this.bgImg, 0, 0, W, H);
      } else {
        ctx.fillStyle = '#0f172a';
        ctx.fillRect(0, 0, W, H);
      }

      if (this.config.showHeat && this.rawFlat && this.config.opacity > 0.01) {
        this._rebuildHeatTexture();
        ctx.save();
        ctx.globalAlpha = this.config.opacity;
        ctx.imageSmoothingEnabled = true;
        ctx.drawImage(this.heatCanvas, 0, 0, W, H);
        ctx.restore();
      }

      const areaMap = new Map((this.block.areas || []).map(a => [a.Área, a]));
      if (this.config.showAoi && v.apartados?.length) {
        ctx.save();
        const fs = Math.max(12, Math.round(W / 72));
        ctx.font = `700 ${fs}px "Segoe UI", system-ui, sans-serif`;

        v.apartados.forEach(rawAp => {
          let ap = rawAp;
          if (this.replayTime != null && esAoiDinamica(rawAp)) {
            const fIni = Number(rawAp.block_f_ini ?? this.block.resumen?.Frame_Inicio ?? 0);
            const fps = Number(rawAp.block_fps ?? this.block.resumen?.FPS ?? 25);
            const curFrame = fIni + this.replayTime * fps;
            ap = interpolarAoiEnFrame(rawAp, curFrame);
            if (!ap) return; // Inactiva en este instante del replay
          } else if (this.replayTime == null && Array.isArray(rawAp.keyframes) && rawAp.keyframes.length >= 2) {
            // En vista completa, trazar trayectoria sutil entre centros de keyframes
            ctx.save();
            ctx.strokeStyle = 'rgba(45, 212, 191, 0.55)';
            ctx.lineWidth = Math.max(1.5, W / 580);
            ctx.setLineDash([5, 5]);
            ctx.beginPath();
            rawAp.keyframes.forEach((kf, ki) => {
              const cx = ((kf.x1 + kf.x2) * 0.5) * sx;
              const cy = ((kf.y1 + kf.y2) * 0.5) * sy;
              if (ki === 0) ctx.moveTo(cx, cy);
              else ctx.lineTo(cx, cy);
            });
            ctx.stroke();
            ctx.restore();
            ap = { ...rawAp, ...rawAp.keyframes[0] };
          }

          ctx.strokeStyle = esAoiDinamica(rawAp) ? '#38bdf8' : '#2dd4bf';
          ctx.fillStyle = esAoiDinamica(rawAp) ? 'rgba(56, 189, 248, 0.10)' : 'rgba(45, 212, 191, 0.08)';
          ctx.lineWidth = Math.max(2, W / 420);

          let lx = ap.x1 * sx, ly = ap.y1 * sy;
          if (ap.tipo === 'poly' && ap.puntos?.length >= 3) {
            ctx.beginPath();
            ctx.moveTo(ap.puntos[0][0] * sx, ap.puntos[0][1] * sy);
            for (let i = 1; i < ap.puntos.length; i++) ctx.lineTo(ap.puntos[i][0] * sx, ap.puntos[i][1] * sy);
            ctx.closePath();
            ctx.fill();
            ctx.stroke();
            lx = ap.puntos[0][0] * sx; ly = ap.puntos[0][1] * sy;
          } else {
            ctx.fillRect(ap.x1 * sx, ap.y1 * sy, (ap.x2 - ap.x1) * sx, (ap.y2 - ap.y1) * sy);
            ctx.strokeRect(ap.x1 * sx, ap.y1 * sy, (ap.x2 - ap.x1) * sx, (ap.y2 - ap.y1) * sy);
          }

          if (this.config.showLabels) {
            const m = areaMap.get(rawAp.nombre);
            const dynTag = esAoiDinamica(rawAp) ? ' · DYN' : '';
            const txt = m ? `${rawAp.nombre}${dynTag} (${Number(m.Mirada_s).toFixed(2)}s · ${Number(m.Bloque_pct).toFixed(1)}%)` : rawAp.nombre;
            const tw = ctx.measureText(txt).width + 12, th = fs + 8;
            const bx = Math.min(Math.max(4, lx + 4), Math.max(4, W - tw - 4));
            const by = Math.min(Math.max(4, ly + 4), Math.max(4, H - th - 4));
            ctx.fillStyle = 'rgba(15, 23, 42, 0.86)';
            ctx.fillRect(bx, by, tw, th);
            ctx.fillStyle = esAoiDinamica(rawAp) ? '#7dd3fc' : '#5eead4';
            ctx.fillText(txt, bx + 6, by + fs);
          }
        });
        ctx.restore();
      }

      const allFix = v.fijaciones_vis || [];
      const fix = this.replayTime == null
        ? allFix
        : allFix.filter(f => Number(f.Inicio_s) <= this.replayTime);

      if (fix.length) {
        if (this.config.showPath && fix.length >= 2) {
          ctx.save();
          ctx.strokeStyle = 'rgba(255, 255, 255, 0.80)';
          ctx.lineWidth = Math.max(1.8, W / 520);
          ctx.setLineDash([6, 4]);
          ctx.beginPath();
          ctx.moveTo(fix[0].X_px * sx, fix[0].Y_px * sy);
          for (let i = 1; i < fix.length; i++) ctx.lineTo(fix[i].X_px * sx, fix[i].Y_px * sy);
          ctx.stroke();
          ctx.restore();
        }

        if (this.config.showFix) {
          const tMax = Math.max(0.001, ...allFix.map(f => Number(f.Inicio_s) || 0));
          const fsNum = Math.max(11, Math.round(W / 86));
          ctx.font = `700 ${fsNum}px "Segoe UI", system-ui, sans-serif`;
          ctx.textAlign = 'center';
          ctx.textBaseline = 'middle';

          fix.forEach((f, idx) => {
            const px = f.X_px * sx, py = f.Y_px * sy;
            const rad = Math.max(9, Math.min(28, Number(f.Duración_s) * 26 * (W / 900)));
            const frac = (Number(f.Inicio_s) || 0) / tMax;
            const cr = Math.round(65 + frac * 185);
            const cg = Math.round(30 + frac * 175);
            const cb = Math.round(170 - frac * 125);
            const isSel = (this.selectedFixOrden === f.Orden);
            const isHead = (this.replayTime != null && idx === fix.length - 1);

            if (isSel || isHead) {
              ctx.beginPath();
              ctx.arc(px, py, rad + 7, 0, Math.PI * 2);
              ctx.fillStyle = isSel ? 'rgba(245, 158, 11, 0.35)' : 'rgba(56, 189, 248, 0.35)';
              ctx.fill();
              ctx.strokeStyle = isSel ? '#f59e0b' : '#38bdf8';
              ctx.lineWidth = 3;
              ctx.stroke();
            }

            ctx.beginPath();
            ctx.arc(px, py, rad, 0, Math.PI * 2);
            ctx.fillStyle = isSel ? 'rgba(245, 158, 11, 0.94)' : `rgba(${cr},${cg},${cb},0.88)`;
            ctx.fill();
            ctx.lineWidth = 2;
            ctx.strokeStyle = '#ffffff';
            ctx.stroke();

            if (this.config.showNums) {
              ctx.fillStyle = '#ffffff';
              ctx.fillText(String(f.Orden), px, py + 0.5);
            }
          });
          ctx.textAlign = 'left';
          ctx.textBaseline = 'alphabetic';
        }
      }
    }

    _canvasToVis(e) {
      const r = this.canvas.getBoundingClientRect();
      const cx = (e.clientX - r.left) * (this.canvas.width / r.width);
      const cy = (e.clientY - r.top) * (this.canvas.height / r.height);
      return [cx / this.sx, cy / this.sy];
    }

    _hitFixation(vx, vy) {
      if (!this.block || !this.config.showFix) return null;
      const allFix = this.block.vista.fijaciones_vis || [];
      const fix = this.replayTime == null ? allFix : allFix.filter(f => Number(f.Inicio_s) <= this.replayTime);
      for (let i = fix.length - 1; i >= 0; i--) {
        const f = fix[i];
        const radVis = Math.max(12, Math.min(34, Number(f.Duración_s) * 28)) / Math.max(0.2, this.sx);
        if (Math.hypot(vx - f.X_px, vy - f.Y_px) <= radVis) return f;
      }
      return null;
    }

    _hitAoi(vx, vy) {
      if (!this.block || !this.config.showAoi) return null;
      const aps = this.block.vista.apartados || [];
      for (let i = 0; i < aps.length; i++) {
        const rawAp = aps[i];
        let a = rawAp;
        if (this.replayTime != null && esAoiDinamica(rawAp)) {
          const fIni = Number(rawAp.block_f_ini ?? this.block.resumen?.Frame_Inicio ?? 0);
          const fps = Number(rawAp.block_fps ?? this.block.resumen?.FPS ?? 25);
          a = interpolarAoiEnFrame(rawAp, fIni + this.replayTime * fps);
          if (!a) continue;
        }
        if (a.tipo === 'poly' && a.puntos?.length >= 3) {
          if (puntoEnPoligono(vx, vy, a.puntos)) return rawAp;
        } else if (vx >= a.x1 && vx <= a.x2 && vy >= a.y1 && vy <= a.y2) {
          return rawAp;
        }
      }
      return null;
    }

    _bindPointer() {
      const tip = this.tooltipEl;
      const esc = window.Studio.escapeHtml;
      this.canvas.addEventListener('pointermove', e => {
        if (!this.block || !tip) return;
        const [vx, vy] = this._canvasToVis(e);
        const f = this._hitFixation(vx, vy);
        if (f) {
          tip.hidden = false;
          tip.style.left = Math.min(window.innerWidth - 295, e.clientX + 14) + 'px';
          tip.style.top = Math.min(window.innerHeight - 150, e.clientY + 14) + 'px';
          tip.innerHTML = `
            <strong style="color:#fbbf24">Fijación #${f.Orden}</strong><br>
            Área: <b>${esc(f.Área)}</b><br>
            Inicio: ${Number(f.Inicio_s).toFixed(2)} s · Duración: <b>${(Number(f.Duración_s) * 1000).toFixed(0)} ms</b><br>
            Pupila: <b>${f.Pupila_mm != null ? Number(f.Pupila_mm).toFixed(2) + ' mm' : '—'}</b> · Z: ${f.Profundidad_3D_mm != null ? Math.round(f.Profundidad_3D_mm) + ' mm' : '—'}
          `;
          this.canvas.style.cursor = 'pointer';
          return;
        }
        const ap = this._hitAoi(vx, vy);
        if (ap) {
          const m = (this.block.areas || []).find(a => a.Área === ap.nombre);
          tip.hidden = false;
          tip.style.left = Math.min(window.innerWidth - 295, e.clientX + 14) + 'px';
          tip.style.top = Math.min(window.innerHeight - 170, e.clientY + 14) + 'px';
          tip.innerHTML = m
            ? `<strong style="color:#5eead4">AOI: ${esc(ap.nombre)}</strong><br>
               Mirada: <b>${Number(m.Mirada_s).toFixed(2)} s</b> (${Number(m.Bloque_pct).toFixed(1)}%)<br>
               TTFF: ${m.TTFF_mirada_s != null ? Number(m.TTFF_mirada_s).toFixed(2) + ' s' : '—'} · Fijaciones: <b>${m.Fijaciones}</b><br>
               Visitas: ${m.Visitas} · Revisitas: <b>${m.Revisitas}</b> · Parpadeos: ${m.Parpadeos}<br>
               Pupila: ${m.Pupila_mm != null ? Number(m.Pupila_mm).toFixed(2) + ' mm' : '—'}`
            : `<strong>AOI: ${esc(ap.nombre)}</strong>`;
          this.canvas.style.cursor = 'crosshair';
          return;
        }
        tip.hidden = true;
        this.canvas.style.cursor = 'crosshair';
      });

      this.canvas.addEventListener('pointerleave', () => { if (tip) tip.hidden = true; });
      this.canvas.addEventListener('click', e => {
        if (!this.block) return;
        const [vx, vy] = this._canvasToVis(e);
        const f = this._hitFixation(vx, vy);
        if (f) {
          this.selectFixation(f.Orden);
          if (this.onSelectFixation) this.onSelectFixation(f);
        } else if (this.selectedFixOrden != null) {
          this.selectFixation(null);
          if (this.onSelectFixation) this.onSelectFixation(null);
        }
      });
    }

    exportPng(filename = 'mapa_neurolab.png') {
      const a = document.createElement('a');
      a.href = this.canvas.toDataURL('image/png');
      a.download = filename;
      a.click();
    }
  }

  window.Studio.HeatmapRenderer = HeatmapRenderer;
})();

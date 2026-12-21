"""Gestor de Experimentos estilo Bitbrain SennsLab:
protocolos modulares (instrucciones, línea base, imagen, video, web, cuestionario SAM),
almacenamiento de estímulos locales y registro de respuestas del participante.
"""

from __future__ import annotations

from datetime import datetime
import csv
import io
import json
from pathlib import Path
import random
import re
import secrets


def _safe_id(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip()).strip("_")
    return s[:48] or f"exp_{secrets.token_hex(4)}"


def parse_timestamp_to_seconds(val) -> float:
    """Convierte segundos numéricos o cadenas 'MM:SS.mmm' / 'HH:MM:SS.mmm' a float (segundos)."""
    if isinstance(val, (int, float)):
        return max(0.0, float(val))
    txt = str(val or "").strip().lower().rstrip("s").strip()
    if not txt:
        raise ValueError("Marca de tiempo vacía.")
    if ":" in txt:
        parts = txt.split(":")
        if len(parts) == 2:
            mm, ss = float(parts[0]), float(parts[1])
            return max(0.0, mm * 60.0 + ss)
        if len(parts) == 3:
            hh, mm, ss = float(parts[0]), float(parts[1]), float(parts[2])
            return max(0.0, hh * 3600.0 + mm * 60.0 + ss)
        raise ValueError(f"Formato de tiempo inválido: {val}")
    return max(0.0, float(txt.replace(",", ".")))


def format_seconds_to_timestamp(t_s: float) -> str:
    """Formatea segundos como 'MM:SS.mmm'."""
    t = max(0.0, float(t_s))
    mins = int(t // 60)
    secs = t - mins * 60.0
    return f"{mins:02d}:{secs:06.3f}"


def normalizar_sub_eventos(raw) -> list[dict]:
    """Normaliza sub-eventos temporales de un video desde lista JSON o texto línea por línea."""
    items: list[dict] = []
    if not raw:
        return items
    if isinstance(raw, str):
        txt = raw.strip()
        if not txt:
            return items
        if txt.startswith("[") or txt.startswith("{"):
            parsed = json.loads(txt)
            if isinstance(parsed, dict):
                parsed = [parsed]
            raw = parsed
        else:
            parsed_lines = []
            for line in txt.splitlines():
                line = line.strip()
                if not line:
                    continue
                m = re.split(r"\s*(?:->|→|=>|,|;|\t|\|)\s*", line, maxsplit=1)
                if len(m) == 2:
                    parsed_lines.append({"t": m[0].strip(), "marker": m[1].strip()})
            raw = parsed_lines

    if isinstance(raw, list):
        for ev in raw:
            if not isinstance(ev, dict):
                continue
            t_raw = ev.get("t_s")
            if t_raw is None:
                t_raw = ev.get("t", ev.get("time", ev.get("timestamp")))
            marker = str(ev.get("marker") or ev.get("label") or ev.get("evento") or "").strip()
            if t_raw is None or not marker:
                continue
            t_s = round(parse_timestamp_to_seconds(t_raw), 4)
            clean_marker = re.sub(r"\s+", "_", marker).upper()[:64]
            items.append({
                "t_s": t_s,
                "t_label": format_seconds_to_timestamp(t_s),
                "marker": clean_marker,
            })
    items.sort(key=lambda x: (x["t_s"], x["marker"]))
    return items


def _participant_seed_index(participant_id: str | int) -> int:
    if isinstance(participant_id, int):
        return max(0, participant_id - 1) if participant_id > 0 else 0
    s = str(participant_id or "P001").strip()
    digits = re.findall(r"\d+", s)
    if digits:
        val = int(digits[-1])
        return max(0, val - 1) if val > 0 else 0
    return sum(ord(c) * (i + 1) for i, c in enumerate(s))


def generar_orden_contrabalanceado(n_items: int, participant_id: str | int = "P001") -> list[int]:
    """Genera una permutación contrabalanceada usando Cuadrado Latino Balanceado de Williams.
    Garantiza que cada estímulo aparezca en cada posición y preceda/siga equilibradamente a los demás.
    """
    n = int(n_items)
    if n <= 1:
        return list(range(max(0, n)))
    idx = _participant_seed_index(participant_id)
    row_shift = idx % n
    # Fila base de Williams: [0, 1, n-1, 2, n-2, ...]
    base = []
    lo, hi = 1, n - 1
    base.append(0)
    while len(base) < n:
        if len(base) < n:
            base.append(lo)
            lo += 1
        if len(base) < n:
            base.append(hi)
            hi -= 1
    row = [(v + row_shift) % n for v in base]
    # Para n impar se requieren 2n filas (las segundas n son la inversión de las primeras)
    if n % 2 == 1 and ((idx // n) % 2 == 1):
        row.reverse()
    return row


def construir_cola_ejecucion(
    exp: dict,
    participant_id: str = "P001",
    rng_seed: int | None = None,
) -> list[dict]:
    """Construye la secuencia final de ejecución para un participante:
    1. Ordena bloques de estímulos (secuencial, aleatorio o contrabalanceado Williams).
    2. Inserta pausas neutras de lavado (washout / cruz de fijación) entre estímulos consecutivos si está activo.
    """
    blks = [dict(b) for b in (exp.get("bloques") or [])]
    if not blks:
        return []

    orden = str(exp.get("orden_estimulos") or "").strip().lower()
    if not orden:
        orden = "aleatorio" if exp.get("aleatorizar_estimulos") else "secuencial"

    stim_types = {"video", "imagen", "estimulo_texto", "choice_2afc"}
    stim_positions = [i for i, b in enumerate(blks) if b.get("tipo") in stim_types]
    rng = random.Random(rng_seed) if rng_seed is not None else random.Random()

    if len(stim_positions) > 1 and orden in ("aleatorio", "contrabalanceado"):
        stims = [blks[i] for i in stim_positions]
        if orden == "contrabalanceado":
            perm = generar_orden_contrabalanceado(len(stims), participant_id)
        else:
            perm = list(range(len(stims)))
            rng.shuffle(perm)
        for pos, p_idx in zip(stim_positions, perm):
            blks[pos] = dict(stims[p_idx])

    # Resolver Jitter aleatorio (estilo PsychoPy) y contrabalanceo Izq/Der en 2AFC
    p_idx_seed = _participant_seed_index(participant_id)
    for t_i, b in enumerate(blks):
        j_min = float(b.get("jitter_min_s") or 0.0)
        j_max = float(b.get("jitter_max_s") or 0.0)
        if j_max > j_min and j_min >= 0.0:
            drawn = round(rng.uniform(j_min, j_max), 3)
            b["duracion_s"] = drawn
            b["jitter_applied_s"] = drawn
        if b.get("tipo") == "choice_2afc" and b.get("swap_sides", True):
            swapped = ((p_idx_seed + t_i) % 2) == 1
            b["sides_swapped"] = swapped

    washout_enabled = bool(exp.get("washout_enabled", False))
    washout_dur = max(1.0, float(exp.get("washout_duracion_s") or 7.0))
    washout_txt = str(exp.get("washout_texto") or "Descanso breve · Mantén la mirada en la cruz central.").strip()

    if not washout_enabled:
        return blks

    queue: list[dict] = []
    seen_stim = 0
    for b in blks:
        if b.get("tipo") in stim_types:
            if seen_stim > 0 and (not queue or queue[-1].get("tipo") not in ("baseline", "washout")):
                stim_id = _safe_id(b.get("video_id") or b.get("marker") or b.get("nombre") or f"STIM_{seen_stim + 1}")
                queue.append({
                    "id": f"washout_{seen_stim}",
                    "tipo": "washout",
                    "nombre": f"Lavado neutro ({washout_dur:.0f} s)",
                    "duracion_s": washout_dur,
                    "avanzar_tecla": False,
                    "titulo": "Lavado fisiológico",
                    "texto": washout_txt,
                    "marker": f"WASHOUT|{stim_id}",
                    "auto_inserted": True,
                })
            seen_stim += 1
        queue.append(b)
    return queue


def importar_condiciones_csv(csv_text: str) -> list[dict]:
    """Importa un archivo de condiciones estilo PsychoPy (.csv) y genera bloques de estímulo."""
    text = str(csv_text or "").lstrip("\ufeff").strip()
    if not text:
        raise ValueError("El archivo CSV de condiciones está vacío.")
    # Detectar delimitador (coma o punto y coma)
    first_line = text.splitlines()[0]
    delim = ";" if (first_line.count(";") > first_line.count(",")) else ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delim)
    if not reader.fieldnames:
        raise ValueError("El CSV debe incluir fila de encabezados (ej. nombre, tipo, duracion_s, marker).")

    blocks: list[dict] = []
    for idx, raw_row in enumerate(reader, start=1):
        row = {str(k or "").strip().lower(): str(v or "").strip() for k, v in raw_row.items()}
        if not any(row.values()):
            continue
        tipo = row.get("tipo") or row.get("type") or "estimulo_texto"
        if tipo not in ("instrucciones", "baseline", "imagen", "video", "estimulo_texto", "cuestionario", "choice_2afc", "recall_form"):
            tipo = "estimulo_texto"
        nombre = row.get("nombre") or row.get("name") or f"Ensayo {idx}"
        dur = float(row.get("duracion_s") or row.get("duration") or (0 if tipo in ("cuestionario", "recall_form", "choice_2afc") else 5))
        base_mk = row.get("marker") or row.get("id") or _safe_id(nombre).upper()
        # Inyectar metadatos de condiciones estilo PsychoPy (marca, condicion, categoria) en el marcador
        meta_parts = []
        for mk_col in ("marca", "brand", "condicion", "condition", "categoria", "category"):
            if row.get(mk_col):
                meta_parts.append(f"{mk_col}={_safe_id(row[mk_col])}")
        full_marker = f"{base_mk}|{'|'.join(meta_parts)}" if meta_parts else base_mk

        blk: dict = {
            "id": f"csv_{idx}_{secrets.token_hex(2)}",
            "tipo": tipo,
            "nombre": nombre,
            "duracion_s": dur,
            "avanzar_tecla": row.get("avanzar_tecla", "true").lower() not in ("0", "false", "no"),
            "titulo": row.get("titulo") or row.get("title") or nombre,
            "texto": row.get("texto") or row.get("text") or "",
            "marker": full_marker[:96],
        }
        if row.get("jitter_min_s") and row.get("jitter_max_s"):
            blk["jitter_min_s"] = float(row["jitter_min_s"])
            blk["jitter_max_s"] = float(row["jitter_max_s"])
        if row.get("allowed_keys") or row.get("teclas"):
            blk["allowed_keys"] = row.get("allowed_keys") or row.get("teclas")
        if row.get("correct_key") or row.get("correcta"):
            blk["correct_key"] = row.get("correct_key") or row.get("correcta")
        if tipo == "choice_2afc":
            blk["option_a"] = row.get("option_a") or row.get("opcion_a") or "Opción A"
            blk["option_b"] = row.get("option_b") or row.get("opcion_b") or "Opción B"
            blk["swap_sides"] = True
        if tipo == "video":
            blk["video_id"] = _safe_id(row.get("video_id") or base_mk)
            blk["sub_eventos"] = normalizar_sub_eventos(row.get("sub_eventos") or "")
        blocks.append(blk)

    if not blocks:
        raise ValueError("No se encontraron filas válidas en el CSV de condiciones.")
    return blocks


DEFAULT_EXPERIMENT = {
    "id": "plantilla_neuroux_demo",
    "nombre": "Estudio NeuroUX · Plantilla SennsLab",
    "descripcion": "Protocolo estándar con bienvenida, línea base fisiológica, estímulo de prueba y evaluación emocional SAM.",
    "aleatorizar_estimulos": False,
    "grabar_lsl_auto": True,
    "bloques": [
        {
            "id": "blk_1",
            "tipo": "instrucciones",
            "nombre": "Bienvenida e instrucciones",
            "duracion_s": 0,
            "avanzar_tecla": True,
            "titulo": "Bienvenido al estudio",
            "texto": "Mantén una postura cómoda y observa la pantalla con naturalidad. Pulsa ESPACIO o haz clic en Continuar cuando estés listo.",
            "marker": "INSTRUCCIONES",
        },
        {
            "id": "blk_2",
            "tipo": "baseline",
            "nombre": "Línea base (ojos abiertos)",
            "duracion_s": 5,
            "avanzar_tecla": False,
            "titulo": "Línea Base Fisiológica",
            "texto": "Fija la mirada en la cruz central y relájate durante unos segundos.",
            "marker": "BASELINE_START",
        },
        {
            "id": "blk_3",
            "tipo": "estimulo_texto",
            "nombre": "Estímulo Visual A",
            "duracion_s": 6,
            "avanzar_tecla": True,
            "titulo": "Estímulo A · Evaluación de Diseño",
            "texto": "Observa los elementos presentados en pantalla. (Puedes subir tus propias imágenes o videos en cada bloque).",
            "marker": "STIM_A",
        },
        {
            "id": "blk_4",
            "tipo": "cuestionario",
            "nombre": "Evaluación Emocional (SAM)",
            "duracion_s": 0,
            "avanzar_tecla": False,
            "titulo": "¿Cómo te hizo sentir el estímulo anterior?",
            "preguntas": [
                {"id": "valencia", "texto": "Valencia (1 = Muy desagradable · 9 = Muy agradable)", "min": 1, "max": 9},
                {"id": "activacion", "texto": "Activación / Emoción (1 = Muy calmado · 9 = Muy excitado)", "min": 1, "max": 9},
                {"id": "claridad", "texto": "Claridad percibida (1 = Confuso · 9 = Muy claro)", "min": 1, "max": 9},
            ],
            "marker": "SURVEY_SAM",
        },
    ],
}


class ExperimentManager:
    """Almacena diseños de experimentos, medios de estímulos y resultados de ejecución."""

    def __init__(self, base_dir: str | Path):
        self.base_dir = Path(base_dir).resolve()
        self.exp_dir = self.base_dir / "experimentos"
        self.media_dir = self.exp_dir / "media"
        self.runs_dir = self.exp_dir / "ejecuciones"
        for d in (self.exp_dir, self.media_dir, self.runs_dir):
            d.mkdir(parents=True, exist_ok=True)
        # Crear plantilla inicial si no existe ningún experimento
        if not list(self.exp_dir.glob("*.json")):
            self.save_experiment(DEFAULT_EXPERIMENT)

    def list_experiments(self) -> list[dict]:
        items = []
        for p in sorted(self.exp_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                items.append({
                    "id": d.get("id") or p.stem,
                    "nombre": d.get("nombre") or p.stem,
                    "descripcion": d.get("descripcion") or "",
                    "bloques": len(d.get("bloques") or []),
                    "actualizado": datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M"),
                })
            except Exception:
                continue
        return items

    def get_experiment(self, exp_id: str) -> dict:
        p = (self.exp_dir / f"{_safe_id(exp_id)}.json").resolve()
        if self.exp_dir not in p.parents or not p.is_file():
            raise FileNotFoundError(f"Experimento no encontrado: {exp_id}")
        return json.loads(p.read_text(encoding="utf-8"))

    def save_experiment(self, exp: dict) -> dict:
        exp_id = _safe_id(exp.get("id") or exp.get("nombre") or "experimento")
        orden = str(exp.get("orden_estimulos") or "").strip().lower()
        if orden not in ("secuencial", "aleatorio", "contrabalanceado"):
            orden = "aleatorio" if exp.get("aleatorizar_estimulos") else "secuencial"
        clean_blocks = []
        for idx, raw_b in enumerate(exp.get("bloques") or []):
            if not isinstance(raw_b, dict):
                continue
            b = dict(raw_b)
            if b.get("tipo") == "video":
                vid_id = _safe_id(b.get("video_id") or b.get("marker") or b.get("nombre") or f"VID_{idx + 1}")
                b["video_id"] = vid_id
                b["sub_eventos"] = normalizar_sub_eventos(b.get("sub_eventos"))
            clean_blocks.append(b)

        corner = str(exp.get("photodiode_corner") or "top-right").strip().lower()
        if corner not in ("top-left", "top-right", "bottom-left", "bottom-right"):
            corner = "top-right"

        payload = {
            "id": exp_id,
            "nombre": str(exp.get("nombre") or "Experimento sin título").strip(),
            "descripcion": str(exp.get("descripcion") or "").strip(),
            "orden_estimulos": orden,
            "aleatorizar_estimulos": orden == "aleatorio",
            "washout_enabled": bool(exp.get("washout_enabled", False)),
            "washout_duracion_s": max(1.0, float(exp.get("washout_duracion_s") or 7.0)),
            "washout_texto": str(exp.get("washout_texto") or "Descanso breve · Mantén la mirada en la cruz central.").strip(),
            "photodiode_enabled": bool(exp.get("photodiode_enabled", False)),
            "photodiode_corner": corner,
            "photodiode_size_px": max(28, min(140, int(exp.get("photodiode_size_px") or 64))),
            "grabar_lsl_auto": bool(exp.get("grabar_lsl_auto", True)),
            "bloques": clean_blocks,
            "actualizado": datetime.now().isoformat(timespec="seconds"),
        }
        target = self.exp_dir / f"{exp_id}.json"
        target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return payload

    def delete_experiment(self, exp_id: str) -> bool:
        p = (self.exp_dir / f"{_safe_id(exp_id)}.json").resolve()
        if self.exp_dir in p.parents and p.is_file():
            p.unlink()
            return True
        return False

    def save_media(self, filename: str, raw_bytes: bytes) -> dict:
        ext = Path(filename).suffix.lower() or ".bin"
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".mp4", ".webm", ".mov"):
            ext = ".bin"
        safe_name = f"stim_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(4)}{ext}"
        target = self.media_dir / safe_name
        target.write_bytes(raw_bytes)
        return {"file_name": safe_name, "url": f"api/experiments/media/{safe_name}", "size_bytes": len(raw_bytes)}

    def save_run_log(self, run_data: dict) -> dict:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        part = _safe_id(run_data.get("participant") or "P001")
        exp_id = _safe_id(run_data.get("experiment_id") or "exp")
        stem = f"run_{part}_{exp_id}_{stamp}"
        fname = f"{stem}.json"
        csv_name = f"{stem}_trials.csv"
        target = self.runs_dir / fname
        csv_target = self.runs_dir / csv_name

        run_data["saved_at"] = datetime.now().isoformat(timespec="seconds")
        run_data["trials_csv"] = csv_name

        # Exportar log Trial-by-Trial estilo PsychoPy listo para R / SPSS / JASP
        trials = run_data.get("trials") or []
        cols = [
            "participant", "experiment_id", "xdf_file", "trial_idx", "block_id", "block_type",
            "nombre", "marker", "duration_planned_s", "jitter_s", "key_pressed", "rt_ms",
            "correct", "choice_selected", "sides_swapped", "answers_json", "started_at",
        ]
        with csv_target.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for idx, tr in enumerate(trials, start=1):
                w.writerow({
                    "participant": run_data.get("participant", ""),
                    "experiment_id": run_data.get("experiment_id", ""),
                    "xdf_file": run_data.get("xdf_file", ""),
                    "trial_idx": tr.get("trial_idx", idx),
                    "block_id": tr.get("block_id", ""),
                    "block_type": tr.get("block_type", ""),
                    "nombre": tr.get("nombre", ""),
                    "marker": tr.get("marker", ""),
                    "duration_planned_s": tr.get("duration_planned_s", ""),
                    "jitter_s": tr.get("jitter_s", ""),
                    "key_pressed": tr.get("key_pressed", ""),
                    "rt_ms": tr.get("rt_ms", ""),
                    "correct": tr.get("correct", ""),
                    "choice_selected": tr.get("choice_selected", ""),
                    "sides_swapped": tr.get("sides_swapped", ""),
                    "answers_json": json.dumps(tr.get("answers"), ensure_ascii=False) if tr.get("answers") is not None else "",
                    "started_at": tr.get("started_at", ""),
                })

        target.write_text(json.dumps(run_data, ensure_ascii=False, indent=2), encoding="utf-8")
        return {
            "file_name": fname,
            "path": str(target),
            "trials_csv": csv_name,
            "trials_csv_url": f"api/experiments/runs/{csv_name}",
        }

    def list_runs(self) -> list[dict]:
        items = []
        for p in sorted(self.runs_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                tcsv = d.get("trials_csv") or ""
                items.append({
                    "file_name": p.name,
                    "participant": d.get("participant", "—"),
                    "experiment_name": d.get("experiment_name", "—"),
                    "xdf_file": d.get("xdf_file") or "",
                    "surveys": len(d.get("surveys") or []),
                    "trials": len(d.get("trials") or []),
                    "trials_csv_url": f"api/experiments/runs/{tcsv}" if tcsv else "",
                    "saved_at": d.get("saved_at", ""),
                })
            except Exception:
                continue
        return items

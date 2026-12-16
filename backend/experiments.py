"""Gestor de Experimentos estilo Bitbrain SennsLab:
protocolos modulares (instrucciones, línea base, imagen, video, web, cuestionario SAM),
almacenamiento de estímulos locales y registro de respuestas del participante.
"""

from __future__ import annotations

from datetime import datetime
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

    stim_types = {"video", "imagen", "estimulo_texto"}
    stim_positions = [i for i, b in enumerate(blks) if b.get("tipo") in stim_types]

    if len(stim_positions) > 1 and orden in ("aleatorio", "contrabalanceado"):
        stims = [blks[i] for i in stim_positions]
        if orden == "contrabalanceado":
            perm = generar_orden_contrabalanceado(len(stims), participant_id)
        else:
            perm = list(range(len(stims)))
            rng = random.Random(rng_seed) if rng_seed is not None else random.Random()
            rng.shuffle(perm)
        for pos, p_idx in zip(stim_positions, perm):
            blks[pos] = dict(stims[p_idx])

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

        payload = {
            "id": exp_id,
            "nombre": str(exp.get("nombre") or "Experimento sin título").strip(),
            "descripcion": str(exp.get("descripcion") or "").strip(),
            "orden_estimulos": orden,
            "aleatorizar_estimulos": orden == "aleatorio",
            "washout_enabled": bool(exp.get("washout_enabled", False)),
            "washout_duracion_s": max(1.0, float(exp.get("washout_duracion_s") or 7.0)),
            "washout_texto": str(exp.get("washout_texto") or "Descanso breve · Mantén la mirada en la cruz central.").strip(),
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
        fname = f"run_{part}_{exp_id}_{stamp}.json"
        target = self.runs_dir / fname
        run_data["saved_at"] = datetime.now().isoformat(timespec="seconds")
        target.write_text(json.dumps(run_data, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"file_name": fname, "path": str(target)}

    def list_runs(self) -> list[dict]:
        items = []
        for p in sorted(self.runs_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                items.append({
                    "file_name": p.name,
                    "participant": d.get("participant", "—"),
                    "experiment_name": d.get("experiment_name", "—"),
                    "xdf_file": d.get("xdf_file") or "",
                    "surveys": len(d.get("surveys") or []),
                    "saved_at": d.get("saved_at", ""),
                })
            except Exception:
                continue
        return items

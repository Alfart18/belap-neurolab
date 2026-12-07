"""Gestor de Experimentos estilo Bitbrain SennsLab:
protocolos modulares (instrucciones, línea base, imagen, video, web, cuestionario SAM),
almacenamiento de estímulos locales y registro de respuestas del participante.
"""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import re
import secrets


def _safe_id(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_-]+", "_", str(name or "").strip()).strip("_")
    return s[:48] or f"exp_{secrets.token_hex(4)}"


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
        payload = {
            "id": exp_id,
            "nombre": str(exp.get("nombre") or "Experimento sin título").strip(),
            "descripcion": str(exp.get("descripcion") or "").strip(),
            "aleatorizar_estimulos": bool(exp.get("aleatorizar_estimulos", False)),
            "grabar_lsl_auto": bool(exp.get("grabar_lsl_auto", True)),
            "bloques": list(exp.get("bloques") or []),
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

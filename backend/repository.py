"""Repositorio persistente SQLite de Estudios, Participantes y Sesiones BELAP.

Sin dependencias externas (usa `sqlite3` estándar de Python).
Permite trazabilidad científica completa: vincula cada participante anónimo con
su estudio, protocolo experimental, equipos utilizados, archivo XDF, registros
oculares, estado de sincronización y exportación CSV tidy para R / SPSS / JASP.
"""

from __future__ import annotations

from contextlib import contextmanager
import csv
from datetime import datetime
from io import StringIO
import json
from pathlib import Path
import sqlite3
from threading import Lock


class ResearchRepository:
    def __init__(self, base_dir: str | Path):
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.base_dir / "belap_research.db"
        self._lock = Lock()
        self._init_schema()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self):
        with self._lock, self._connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS studies (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    description TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS participants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_id INTEGER,
                    code TEXT NOT NULL,
                    age INTEGER,
                    sex TEXT DEFAULT '',
                    handedness TEXT DEFAULT '',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    UNIQUE(study_id, code),
                    FOREIGN KEY (study_id) REFERENCES studies(id) ON DELETE SET NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    study_id INTEGER,
                    participant_code TEXT NOT NULL,
                    session_code TEXT NOT NULL DEFAULT 'S001',
                    task_name TEXT NOT NULL DEFAULT 'Default',
                    protocol_id TEXT DEFAULT '',
                    devices_json TEXT DEFAULT '[]',
                    xdf_file TEXT DEFAULT '',
                    eyetracking_file TEXT DEFAULT '',
                    sync_status TEXT DEFAULT 'pending',
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (study_id) REFERENCES studies(id) ON DELETE SET NULL
                );
            """)
            cur = conn.execute("SELECT COUNT(*) AS n FROM studies")
            if cur.fetchone()["n"] == 0:
                conn.execute(
                    "INSERT INTO studies (code, title, description, created_at) VALUES (?, ?, ?, ?)",
                    (
                        "BELAP-01",
                        "Estudio Base BELAP",
                        "Estudio multimodal de investigación neurofisiológica y comportamental (UAC).",
                        datetime.now().isoformat(timespec="seconds"),
                    ),
                )

    # ---- Estudios ----
    def list_studies(self) -> list[dict]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT s.*,
                       (SELECT COUNT(*) FROM participants p WHERE p.study_id = s.id) AS n_participants,
                       (SELECT COUNT(*) FROM sessions se WHERE se.study_id = s.id) AS n_sessions
                FROM studies s
                ORDER BY s.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def create_study(self, code: str, title: str, description: str = "") -> dict:
        code_c = str(code or "").strip().upper()[:32]
        title_c = str(title or "").strip()[:140]
        if not code_c or not title_c:
            raise ValueError("El código y el título del estudio son obligatorios.")
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "INSERT INTO studies (code, title, description, created_at) VALUES (?, ?, ?, ?)",
                (code_c, title_c, str(description or "").strip(), now),
            )
            row = conn.execute("SELECT * FROM studies WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    # ---- Participantes ----
    def list_participants(self, study_id: int | None = None) -> list[dict]:
        with self._lock, self._connect() as conn:
            if study_id is not None:
                rows = conn.execute(
                    "SELECT * FROM participants WHERE study_id = ? ORDER BY id DESC", (int(study_id),)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM participants ORDER BY id DESC").fetchall()
            return [dict(r) for r in rows]

    def create_participant(
        self,
        code: str,
        study_id: int | None = None,
        age: int | None = None,
        sex: str = "",
        handedness: str = "",
        notes: str = "",
    ) -> dict:
        code_c = str(code or "").strip().upper()[:32]
        if not code_c:
            raise ValueError("El código anónimo del participante es obligatorio (ej. P001).")
        now = datetime.now().isoformat(timespec="seconds")
        age_val = int(age) if (age is not None and str(age).strip() != "") else None
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO participants (study_id, code, age, sex, handedness, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (study_id, code_c, age_val, str(sex or "").strip(), str(handedness or "").strip(), str(notes or "").strip(), now),
            )
            row = conn.execute("SELECT * FROM participants WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def upsert_participant(
        self,
        code: str,
        study_id: int | None = None,
        study_code: str = "",
        age: int | None = None,
        sex: str = "",
        handedness: str = "",
        notes: str = "",
    ) -> dict:
        """Inserta o actualiza un participante (incluyendo datos demográficos opcionales) sin error de duplicado."""
        code_c = str(code or "").strip().upper()[:32]
        if not code_c:
            raise ValueError("El código anónimo del participante es obligatorio (ej. P001).")
        now = datetime.now().isoformat(timespec="seconds")
        age_val = int(age) if (age is not None and str(age).strip() != "") else None
        sex_c = str(sex or "").strip()
        hand_c = str(handedness or "").strip()
        notes_c = str(notes or "").strip()

        with self._lock, self._connect() as conn:
            resolved_study_id = study_id
            if resolved_study_id is None and study_code:
                sc = str(study_code).strip().upper()[:32]
                srow = conn.execute("SELECT id FROM studies WHERE UPPER(code) = ?", (sc,)).fetchone()
                if srow:
                    resolved_study_id = int(srow["id"])
                else:
                    cur_s = conn.execute(
                        "INSERT INTO studies (code, title, description, created_at) VALUES (?, ?, ?, ?)",
                        (sc, str(study_code).strip()[:140], "Creado automáticamente desde sesión.", now),
                    )
                    resolved_study_id = int(cur_s.lastrowid)
            if resolved_study_id is None:
                srow = conn.execute("SELECT id FROM studies ORDER BY id ASC LIMIT 1").fetchone()
                if srow:
                    resolved_study_id = int(srow["id"])

            existing = conn.execute(
                "SELECT * FROM participants WHERE study_id IS ? AND UPPER(code) = ?",
                (resolved_study_id, code_c),
            ).fetchone()
            if existing:
                conn.execute(
                    """
                    UPDATE participants
                    SET age = COALESCE(?, age),
                        sex = CASE WHEN ? != '' THEN ? ELSE sex END,
                        handedness = CASE WHEN ? != '' THEN ? ELSE handedness END,
                        notes = CASE WHEN ? != '' THEN ? ELSE notes END
                    WHERE id = ?
                    """,
                    (age_val, sex_c, sex_c, hand_c, hand_c, notes_c, notes_c, int(existing["id"])),
                )
                row = conn.execute("SELECT * FROM participants WHERE id = ?", (int(existing["id"]),)).fetchone()
                return dict(row)

            cur = conn.execute(
                """
                INSERT INTO participants (study_id, code, age, sex, handedness, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (resolved_study_id, code_c, age_val, sex_c, hand_c, notes_c, now),
            )
            row = conn.execute("SELECT * FROM participants WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    # ---- Sesiones ----
    def list_sessions(self, study_id: int | None = None) -> list[dict]:
        with self._lock, self._connect() as conn:
            if study_id is not None:
                rows = conn.execute(
                    "SELECT * FROM sessions WHERE study_id = ? ORDER BY id DESC LIMIT 200", (int(study_id),)
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT 200").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["devices"] = json.loads(d.get("devices_json") or "[]")
                except Exception:
                    d["devices"] = []
                out.append(d)
            return out

    def create_session(
        self,
        participant_code: str,
        study_id: int | None = None,
        session_code: str = "S001",
        task_name: str = "Default",
        protocol_id: str = "",
        devices: list[str] | None = None,
        xdf_file: str = "",
        eyetracking_file: str = "",
        sync_status: str = "pending",
        notes: str = "",
    ) -> dict:
        part_c = str(participant_code or "P001").strip()[:32]
        now = datetime.now().isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            if study_id is None:
                row_st = conn.execute("SELECT id FROM studies ORDER BY id ASC LIMIT 1").fetchone()
                study_id = row_st["id"] if row_st else None
            cur = conn.execute(
                """
                INSERT INTO sessions
                  (study_id, participant_code, session_code, task_name, protocol_id,
                   devices_json, xdf_file, eyetracking_file, sync_status, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    study_id,
                    part_c,
                    str(session_code or "S001").strip(),
                    str(task_name or "Default").strip(),
                    str(protocol_id or "").strip(),
                    json.dumps(devices or [], ensure_ascii=False),
                    str(xdf_file or "").strip(),
                    str(eyetracking_file or "").strip(),
                    str(sync_status or "pending").strip(),
                    str(notes or "").strip(),
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM sessions WHERE id = ?", (cur.lastrowid,)).fetchone()
            d = dict(row)
            d["devices"] = devices or []
            return d

    def update_session_sync(self, xdf_file: str, sync_status: str):
        if not xdf_file:
            return
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE sessions SET sync_status = ? WHERE xdf_file = ?",
                (str(sync_status), str(xdf_file)),
            )

    def export_sessions_csv(self) -> str:
        """Exporta tabla tidy de sesiones y metadatos de participantes en CSV (UTF-8 BOM) para R/SPSS/JASP."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT se.id AS session_id, st.code AS study_code, st.title AS study_title,
                       se.participant_code, p.age, p.sex, p.handedness,
                       se.session_code, se.task_name, se.protocol_id,
                       se.devices_json, se.xdf_file, se.eyetracking_file,
                       se.sync_status, se.notes, se.created_at
                FROM sessions se
                LEFT JOIN studies st ON se.study_id = st.id
                LEFT JOIN participants p ON p.study_id = se.study_id AND UPPER(p.code) = UPPER(se.participant_code)
                ORDER BY se.id DESC
                """
            ).fetchall()
        buf = StringIO()
        cols = [
            "session_id", "study_code", "study_title", "participant_code", "age", "sex", "handedness",
            "session_code", "task_name", "protocol_id", "devices", "xdf_file", "eyetracking_file",
            "sync_status", "notes", "created_at",
        ]
        writer = csv.DictWriter(buf, fieldnames=cols)
        writer.writeheader()
        for r in rows:
            d = dict(r)
            try:
                d["devices"] = "; ".join(json.loads(d.pop("devices_json", "[]") or "[]"))
            except Exception:
                d["devices"] = ""
            writer.writerow(d)
        return "\ufeff" + buf.getvalue()

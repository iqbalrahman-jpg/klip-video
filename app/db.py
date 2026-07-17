from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_key TEXT,
    source_url TEXT,
    source_filename TEXT,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    duration REAL,
    error TEXT,
    estimated_cost REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcript_segments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    start REAL NOT NULL,
    end REAL NOT NULL,
    transcript TEXT NOT NULL,
    local_score REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    candidate_id INTEGER NOT NULL,
    start REAL NOT NULL,
    end REAL NOT NULL,
    title TEXT NOT NULL,
    transcript TEXT NOT NULL,
    score REAL NOT NULL,
    reason TEXT NOT NULL,
    hook TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'candidate',
    output_key TEXT,
    render_settings TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT REFERENCES projects(id) ON DELETE SET NULL,
    kind TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    audio_minutes REAL NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_segments_project ON transcript_segments(project_id);
CREATE INDEX IF NOT EXISTS idx_clips_project ON clips(project_id);
CREATE INDEX IF NOT EXISTS idx_usage_created ON ai_usage(created_at);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.init()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        with self.connect() as conn:
            cursor = conn.execute(sql, tuple(params))
            return int(cursor.lastrowid or 0)

    def one(self, sql: str, params: Iterable[Any] = ()) -> Optional[Dict[str, Any]]:
        with self.connect() as conn:
            row = conn.execute(sql, tuple(params)).fetchone()
            return dict(row) if row else None

    def all(self, sql: str, params: Iterable[Any] = ()) -> List[Dict[str, Any]]:
        with self.connect() as conn:
            return [dict(row) for row in conn.execute(sql, tuple(params)).fetchall()]

    def create_project(
        self,
        project_id: str,
        title: str,
        source_type: str,
        source_filename: str = "",
        source_url: str = "",
    ) -> Dict[str, Any]:
        now = utc_now()
        self.execute(
            """INSERT INTO projects
            (id, title, source_type, source_filename, source_url, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'uploading', ?, ?)""",
            (project_id, title, source_type, source_filename, source_url, now, now),
        )
        return self.get_project(project_id) or {}

    def update_project(self, project_id: str, **values: Any) -> None:
        allowed = {
            "title",
            "source_key",
            "source_url",
            "status",
            "progress",
            "duration",
            "error",
            "estimated_cost",
        }
        clean = {key: value for key, value in values.items() if key in allowed}
        if not clean:
            return
        clean["updated_at"] = utc_now()
        assignments = ", ".join(f"{key} = ?" for key in clean)
        self.execute(
            f"UPDATE projects SET {assignments} WHERE id = ?",
            (*clean.values(), project_id),
        )

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        return self.one("SELECT * FROM projects WHERE id = ?", (project_id,))

    def list_projects(self) -> List[Dict[str, Any]]:
        return self.all("SELECT * FROM projects ORDER BY created_at DESC")

    def replace_segments(self, project_id: str, segments: List[Dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM transcript_segments WHERE project_id = ?", (project_id,))
            conn.executemany(
                """INSERT INTO transcript_segments
                (project_id, start, end, transcript, local_score) VALUES (?, ?, ?, ?, ?)""",
                [
                    (
                        project_id,
                        item["start"],
                        item["end"],
                        item["transcript"],
                        item.get("local_score", 0),
                    )
                    for item in segments
                ],
            )

    def get_segments(self, project_id: str) -> List[Dict[str, Any]]:
        return self.all(
            "SELECT * FROM transcript_segments WHERE project_id = ? ORDER BY start", (project_id,)
        )

    def replace_clips(self, project_id: str, clips: List[Dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM clips WHERE project_id = ?", (project_id,))
            conn.executemany(
                """INSERT INTO clips
                (project_id, candidate_id, start, end, title, transcript, score, reason, hook,
                 created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        project_id,
                        item["candidate_id"],
                        item["start"],
                        item["end"],
                        item["title"],
                        item["transcript"],
                        item["score"],
                        item["reason"],
                        item.get("hook", ""),
                        utc_now(),
                    )
                    for item in clips
                ],
            )

    def get_clips(self, project_id: str) -> List[Dict[str, Any]]:
        rows = self.all(
            "SELECT * FROM clips WHERE project_id = ? ORDER BY score DESC", (project_id,)
        )
        for row in rows:
            row["render_settings"] = json.loads(row.get("render_settings") or "{}")
        return rows

    def get_clip(self, clip_id: int) -> Optional[Dict[str, Any]]:
        row = self.one("SELECT * FROM clips WHERE id = ?", (clip_id,))
        if row:
            row["render_settings"] = json.loads(row.get("render_settings") or "{}")
        return row

    def update_clip(self, clip_id: int, **values: Any) -> None:
        allowed = {"start", "end", "title", "status", "output_key", "render_settings"}
        clean = {key: value for key, value in values.items() if key in allowed}
        if "render_settings" in clean and not isinstance(clean["render_settings"], str):
            clean["render_settings"] = json.dumps(clean["render_settings"])
        if not clean:
            return
        assignments = ", ".join(f"{key} = ?" for key in clean)
        self.execute(f"UPDATE clips SET {assignments} WHERE id = ?", (*clean.values(), clip_id))

    def merge_project_clip_render_settings(
        self, project_id: str, values: Dict[str, Any]
    ) -> int:
        updated = 0
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT id, status, output_key, render_settings FROM clips WHERE project_id = ?",
                (project_id,),
            ).fetchall()
            for row in rows:
                settings = json.loads(row["render_settings"] or "{}")
                changed = any(settings.get(key) != value for key, value in values.items())
                if not changed:
                    continue
                settings.update(values)
                status = "needs_render" if row["output_key"] else row["status"]
                conn.execute(
                    "UPDATE clips SET render_settings = ?, status = ? WHERE id = ?",
                    (json.dumps(settings), status, row["id"]),
                )
                updated += 1
        return updated

    def add_usage(
        self,
        project_id: str,
        kind: str,
        model: str,
        cost_usd: float,
        input_tokens: int = 0,
        output_tokens: int = 0,
        audio_minutes: float = 0,
    ) -> None:
        self.execute(
            """INSERT INTO ai_usage
            (project_id, kind, model, input_tokens, output_tokens, audio_minutes, cost_usd,
             created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                project_id,
                kind,
                model,
                input_tokens,
                output_tokens,
                audio_minutes,
                cost_usd,
                utc_now(),
            ),
        )

    def monthly_spend(self) -> float:
        row = self.one(
            """SELECT COALESCE(SUM(cost_usd), 0) AS spend FROM ai_usage
            WHERE strftime('%Y-%m', created_at) = strftime('%Y-%m', 'now')"""
        )
        return float((row or {}).get("spend", 0))

    def delete_project(self, project_id: str) -> None:
        self.execute("DELETE FROM projects WHERE id = ?", (project_id,))

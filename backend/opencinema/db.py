"""
SQLite Persistent World & Production Memory for OpenCinema v0.1.
Tables:
  projects, characters, assets, render_jobs, agent_runs, memory_entries, visual_inspections
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _uid(prefix: str = "") -> str:
    s = uuid.uuid4().hex[:12]
    return f"{prefix}_{s}" if prefix else s


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    logline TEXT DEFAULT '',
    schema_version TEXT DEFAULT 'opencinema/v1',
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    name TEXT NOT NULL,
    role TEXT DEFAULT 'Lead',
    voice TEXT DEFAULT 'Microsoft David Desktop',
    data_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    kind TEXT NOT NULL,
    filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    url TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    metadata_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS render_jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    engine TEXT NOT NULL,
    status TEXT NOT NULL,
    output_path TEXT DEFAULT '',
    download_url TEXT DEFAULT '',
    duration_s REAL DEFAULT 0.0,
    width INTEGER DEFAULT 0,
    height INTEGER DEFAULT 0,
    fps INTEGER DEFAULT 24,
    size_bytes INTEGER DEFAULT 0,
    details_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    agent_name TEXT NOT NULL,
    status TEXT NOT NULL,
    model_used TEXT DEFAULT 'deterministic',
    summary TEXT DEFAULT '',
    payload_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_entries (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    category TEXT NOT NULL,
    key TEXT NOT NULL,
    value_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS visual_inspections (
    id TEXT PRIMARY KEY,
    project_id TEXT,
    scene_id TEXT NOT NULL,
    score REAL NOT NULL,
    metrics_json TEXT NOT NULL,
    issues_json TEXT NOT NULL,
    corrections_json TEXT NOT NULL,
    auto_corrected INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
"""


class Database:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(SCHEMA_SQL)
            conn.commit()

    # ── Projects ──────────────────────────────────────────────────────────────
    def save_project(self, project_dict: dict[str, Any]) -> dict[str, Any]:
        pid = project_dict.get("project_id") or _uid("proj")
        project_dict["project_id"] = pid
        now = _now()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM projects WHERE id = ?", (pid,)).fetchone()
            created = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO projects (id, title, logline, schema_version, data_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    title=excluded.title,
                    logline=excluded.logline,
                    data_json=excluded.data_json,
                    updated_at=excluded.updated_at
                """,
                (
                    pid,
                    project_dict.get("title", "Untitled Movie"),
                    project_dict.get("logline", ""),
                    project_dict.get("schema_version", "opencinema/v1"),
                    json.dumps(project_dict),
                    created,
                    now,
                ),
            )
            conn.commit()
        return project_dict

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT data_json FROM projects WHERE id = ?", (project_id,)).fetchone()
            return json.loads(row["data_json"]) if row else None

    def list_projects(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT id, title, logline, schema_version, created_at, updated_at FROM projects ORDER BY updated_at DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_project(self, project_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
            conn.commit()
            return cur.rowcount > 0

    # ── Characters ────────────────────────────────────────────────────────────
    def upsert_character(self, char_dict: dict[str, Any], project_id: str | None = None) -> dict[str, Any]:
        cid = char_dict.get("id") or _uid("char")
        char_dict["id"] = cid
        now = _now()
        with self._lock, self._connect() as conn:
            existing = conn.execute("SELECT created_at FROM characters WHERE id = ?", (cid,)).fetchone()
            created = existing["created_at"] if existing else now
            conn.execute(
                """
                INSERT INTO characters (id, project_id, name, role, voice, data_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    project_id=excluded.project_id,
                    name=excluded.name,
                    role=excluded.role,
                    voice=excluded.voice,
                    data_json=excluded.data_json,
                    updated_at=excluded.updated_at
                """,
                (
                    cid,
                    project_id,
                    char_dict.get("name", cid),
                    char_dict.get("role", "Lead"),
                    char_dict.get("voice", "Microsoft David Desktop"),
                    json.dumps(char_dict),
                    created,
                    now,
                ),
            )
            conn.commit()
        return char_dict

    def list_characters(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT data_json FROM characters WHERE project_id = ? OR project_id IS NULL ORDER BY updated_at DESC",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT data_json FROM characters ORDER BY updated_at DESC").fetchall()
            return [json.loads(r["data_json"]) for r in rows]

    # ── Assets ────────────────────────────────────────────────────────────────
    def record_asset(
        self,
        *,
        asset_id: str,
        project_id: str | None,
        kind: str,
        filename: str,
        stored_path: str,
        url: str,
        sha256: str,
        size_bytes: int,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO assets
                (id, project_id, kind, filename, stored_path, url, sha256, size_bytes, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (asset_id, project_id, kind, filename, stored_path, url, sha256, size_bytes, json.dumps(metadata or {}), now),
            )
            conn.commit()
        return {
            "id": asset_id,
            "project_id": project_id,
            "kind": kind,
            "filename": filename,
            "stored_path": stored_path,
            "url": url,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "created_at": now,
        }

    def list_assets(self, project_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            if project_id:
                rows = conn.execute(
                    "SELECT * FROM assets WHERE project_id = ? OR project_id IS NULL ORDER BY created_at DESC",
                    (project_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM assets ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    # ── Render Jobs ───────────────────────────────────────────────────────────
    def record_render_job(self, *, project_id: str | None, engine: str, status: str, **kwargs: Any) -> dict[str, Any]:
        jid = kwargs.pop("id", _uid("rnd"))
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO render_jobs
                (id, project_id, engine, status, output_path, download_url, duration_s, width, height, fps, size_bytes, details_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    jid,
                    project_id,
                    engine,
                    status,
                    kwargs.get("output_path", ""),
                    kwargs.get("download_url", ""),
                    float(kwargs.get("duration_s", 0.0)),
                    int(kwargs.get("width", 0)),
                    int(kwargs.get("height", 0)),
                    int(kwargs.get("fps", 24)),
                    int(kwargs.get("size_bytes", 0)),
                    json.dumps(kwargs.get("details", {})),
                    now,
                ),
            )
            conn.commit()
        return {"id": jid, "project_id": project_id, "engine": engine, "status": status, "created_at": now, **kwargs}

    # ── Agent Runs ────────────────────────────────────────────────────────────
    def log_agent_run(
        self,
        *,
        project_id: str | None,
        agent_name: str,
        status: str,
        model_used: str = "deterministic",
        summary: str = "",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        aid = _uid("agt")
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO agent_runs (id, project_id, agent_name, status, model_used, summary, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (aid, project_id, agent_name, status, model_used, summary, json.dumps(payload or {}), now),
            )
            conn.commit()
        return {"id": aid, "project_id": project_id, "agent_name": agent_name, "status": status, "summary": summary, "created_at": now}

    # ── Memory Entries ────────────────────────────────────────────────────────
    def add_memory(self, project_id: str | None, category: str, key: str, value: Any) -> dict[str, Any]:
        mid = _uid("mem")
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                "INSERT INTO memory_entries (id, project_id, category, key, value_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (mid, project_id, category, key, json.dumps(value), now),
            )
            conn.commit()
        return {"id": mid, "project_id": project_id, "category": category, "key": key, "value": value, "created_at": now}

    # ── Visual Inspections ────────────────────────────────────────────────────
    def log_inspection(
        self,
        *,
        project_id: str | None,
        scene_id: str,
        score: float,
        metrics: dict[str, Any],
        issues: list[dict[str, Any]],
        corrections: list[dict[str, Any]],
        auto_corrected: bool = False,
    ) -> dict[str, Any]:
        vid = _uid("vis")
        now = _now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO visual_inspections
                (id, project_id, scene_id, score, metrics_json, issues_json, corrections_json, auto_corrected, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    project_id,
                    scene_id,
                    float(score),
                    json.dumps(metrics),
                    json.dumps(issues),
                    json.dumps(corrections),
                    1 if auto_corrected else 0,
                    now,
                ),
            )
            conn.commit()
        return {
            "id": vid,
            "project_id": project_id,
            "scene_id": scene_id,
            "score": score,
            "metrics": metrics,
            "issues": issues,
            "corrections": corrections,
            "auto_corrected": auto_corrected,
            "created_at": now,
        }

    def get_project_history(self, project_id: str) -> dict[str, list[dict[str, Any]]]:
        with self._lock, self._connect() as conn:
            def fetch(sql: str) -> list[dict[str, Any]]:
                return [dict(r) for r in conn.execute(sql, (project_id,)).fetchall()]
            return {
                "agent_runs": fetch("SELECT * FROM agent_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT 100"),
                "render_jobs": fetch("SELECT * FROM render_jobs WHERE project_id = ? ORDER BY created_at DESC LIMIT 50"),
                "visual_inspections": fetch("SELECT * FROM visual_inspections WHERE project_id = ? ORDER BY created_at DESC LIMIT 50"),
                "memory_entries": fetch("SELECT * FROM memory_entries WHERE project_id = ? ORDER BY created_at DESC LIMIT 50"),
            }

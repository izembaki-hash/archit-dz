"""Thread-safe SQLite store for Telegram users, architectural jobs, and shared history."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DB_PATH = WORKSPACE_ROOT / "runtime" / "telegram_history.db"
PROJECTS_ROOT = WORKSPACE_ROOT / "projects"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


class TelegramHistoryDB:
    """Thread-safe SQLite manager for multi-user Telegram history & job queue."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = db_path or DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS kv_store (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS users (
                telegram_user_id INTEGER PRIMARY KEY,
                username TEXT DEFAULT '',
                first_name TEXT DEFAULT '',
                last_name TEXT DEFAULT '',
                is_admin INTEGER NOT NULL DEFAULT 0,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                request_text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                project_slug TEXT DEFAULT '',
                project_dir TEXT DEFAULT '',
                summary_json TEXT DEFAULT '{}',
                reply_text TEXT DEFAULT '',
                error_text TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER,
                telegram_user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                direction TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def get_kv(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM kv_store WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_kv(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO kv_store(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self._conn.commit()

    def upsert_user(
        self,
        user_id: int,
        username: str = "",
        first_name: str = "",
        last_name: str = "",
    ) -> dict[str, Any]:
        now = _utc_now()
        env_admins = {
            int(x.strip())
            for x in os.getenv("ADMIN_TELEGRAM_IDS", "").split(",")
            if x.strip().isdigit()
        }
        is_env_admin = 1 if user_id in env_admins else 0
        with self._lock:
            existing = self._conn.execute(
                "SELECT is_admin FROM users WHERE telegram_user_id = ?", (user_id,)
            ).fetchone()
            if existing is None:
                self._conn.execute(
                    """
                    INSERT INTO users(telegram_user_id, username, first_name, last_name, is_admin, first_seen_at, last_seen_at)
                    VALUES(?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, username or "", first_name or "", last_name or "", is_env_admin, now, now),
                )
            else:
                new_admin = max(int(existing["is_admin"]), is_env_admin)
                self._conn.execute(
                    """
                    UPDATE users
                    SET username = ?, first_name = ?, last_name = ?, is_admin = ?, last_seen_at = ?
                    WHERE telegram_user_id = ?
                    """,
                    (username or "", first_name or "", last_name or "", new_admin, now, user_id),
                )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM users WHERE telegram_user_id = ?", (user_id,)
            ).fetchone()
            return dict(row)

    def is_admin(self, user_id: int) -> bool:
        env_admins = {
            int(x.strip())
            for x in os.getenv("ADMIN_TELEGRAM_IDS", "").split(",")
            if x.strip().isdigit()
        }
        if user_id in env_admins:
            return True
        with self._lock:
            row = self._conn.execute(
                "SELECT is_admin FROM users WHERE telegram_user_id = ?", (user_id,)
            ).fetchone()
            return bool(row and row["is_admin"])

    def set_admin(self, user_id: int, is_admin: bool = True) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE users SET is_admin = ? WHERE telegram_user_id = ?",
                (1 if is_admin else 0, user_id),
            )
            self._conn.commit()

    def log_message(
        self,
        user_id: int,
        chat_id: int,
        direction: str,
        text: str,
        job_id: int | None = None,
    ) -> int:
        now = _utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO messages(job_id, telegram_user_id, chat_id, direction, text, created_at)
                VALUES(?, ?, ?, ?, ?, ?)
                """,
                (job_id, user_id, chat_id, direction, text, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def create_job(self, user_id: int, chat_id: int, request_text: str) -> dict[str, Any]:
        now = _utc_now()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO jobs(telegram_user_id, chat_id, request_text, status, created_at, updated_at)
                VALUES(?, ?, ?, 'pending', ?, ?)
                """,
                (user_id, chat_id, request_text, now, now),
            )
            job_id = int(cur.lastrowid)
            slug = f"tg_{job_id:04d}"
            pdir = str(PROJECTS_ROOT / slug)
            self._conn.execute(
                "UPDATE jobs SET project_slug = ?, project_dir = ? WHERE id = ?",
                (slug, pdir, job_id),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return dict(row)

    def claim_next_pending_job(self) -> dict[str, Any] | None:
        now = _utc_now()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT j.*, u.username, u.first_name, u.last_name
                FROM jobs j
                LEFT JOIN users u ON j.telegram_user_id = u.telegram_user_id
                WHERE j.status = 'pending'
                ORDER BY j.id ASC
                LIMIT 1
                """
            ).fetchone()
            if row is None:
                return None
            job = dict(row)
            self._conn.execute(
                "UPDATE jobs SET status = 'processing', updated_at = ? WHERE id = ?",
                (now, job["id"]),
            )
            # Fetch recent conversation context for this user
            msgs = self._conn.execute(
                """
                SELECT direction, text, created_at, job_id
                FROM messages
                WHERE telegram_user_id = ?
                ORDER BY id DESC
                LIMIT 8
                """,
                (job["telegram_user_id"],),
            ).fetchall()
            self._conn.commit()
            job["status"] = "processing"
            job["recent_messages"] = [dict(m) for m in reversed(msgs)]
            return job

    def mark_job_completed(
        self,
        job_id: int,
        summary: dict[str, Any] | None = None,
        reply_text: str = "",
    ) -> None:
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                """
                UPDATE jobs
                SET status = 'completed', summary_json = ?, reply_text = ?, updated_at = ?, completed_at = ?
                WHERE id = ?
                """,
                (json.dumps(summary or {}, ensure_ascii=False), reply_text, now, now, job_id),
            )
            self._conn.commit()

    def mark_job_failed(self, job_id: int, error_text: str) -> None:
        now = _utc_now()
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET status = 'failed', error_text = ?, updated_at = ? WHERE id = ?",
                (error_text, now, job_id),
            )
            self._conn.commit()

    def list_jobs(
        self,
        limit: int = 50,
        user_id: int | None = None,
        status: str | None = None,
        search: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if user_id is not None:
            clauses.append("j.telegram_user_id = ?")
            params.append(user_id)
        if status:
            clauses.append("j.status = ?")
            params.append(status)
        if search:
            clauses.append("(j.request_text LIKE ? OR u.username LIKE ? OR u.first_name LIKE ? OR j.project_slug LIKE ?)")
            like = f"%{search}%"
            params.extend([like, like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT j.*, u.username, u.first_name, u.last_name
            FROM jobs j
            LEFT JOIN users u ON j.telegram_user_id = u.telegram_user_id
            {where_sql}
            ORDER BY j.id DESC
            LIMIT ?
        """
        params.append(limit)
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["summary"] = json.loads(d.get("summary_json") or "{}")
                except json.JSONDecodeError:
                    d["summary"] = {}
                out.append(d)
            return out

    def get_job(self, job_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT j.*, u.username, u.first_name, u.last_name
                FROM jobs j
                LEFT JOIN users u ON j.telegram_user_id = u.telegram_user_id
                WHERE j.id = ?
                """,
                (job_id,),
            ).fetchone()
            if row is None:
                return None
            d = dict(row)
            try:
                d["summary"] = json.loads(d.get("summary_json") or "{}")
            except json.JSONDecodeError:
                d["summary"] = {}
            msgs = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE job_id = ? OR (job_id IS NULL AND telegram_user_id = ?)
                ORDER BY id ASC
                """,
                (job_id, d["telegram_user_id"]),
            ).fetchall()
            d["messages"] = [dict(m) for m in msgs]
            return d

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT u.*, COUNT(j.id) AS total_jobs
                FROM users u
                LEFT JOIN jobs j ON u.telegram_user_id = j.telegram_user_id
                GROUP BY u.telegram_user_id
                ORDER BY u.last_seen_at DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

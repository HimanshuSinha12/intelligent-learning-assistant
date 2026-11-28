"""SQLite connection handling and a tiny migration runner.

Each operation opens a short-lived connection, which is safe with Streamlit's
threaded script runs. Migrations are plain `.sql` files applied in name order
and recorded in `schema_migrations`.
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.migrate()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def migrate(self) -> list:
        """Apply any migration files that have not run yet. Returns the names applied."""
        applied = []
        with self.connect() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
            )
            done = {row["name"] for row in conn.execute("SELECT name FROM schema_migrations")}
            for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if sql_file.name in done:
                    continue
                conn.executescript(sql_file.read_text())
                conn.execute(
                    "INSERT INTO schema_migrations(name, applied_at) VALUES (?, ?)", (sql_file.name, utc_now())
                )
                applied.append(sql_file.name)
        return applied

    def health_check(self) -> dict:
        try:
            with self.connect() as conn:
                tables = [r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                migrations = [r["name"] for r in conn.execute("SELECT name FROM schema_migrations")]
            return {"ok": True, "tables": len(tables), "migrations": migrations, "path": self.path}
        except Exception as exc:  # pragma: no cover - surfaced in the UI
            return {"ok": False, "error": str(exc), "path": self.path}

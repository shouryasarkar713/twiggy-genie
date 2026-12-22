"""SQLite access: one short-lived connection per unit of work, explicit transactions.

`write()` issues BEGIN IMMEDIATE, so a check-then-act sequence (for example consuming a
confirmation id) holds the database write lock from the first read to the commit. This is safe
across threads and across processes."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import settings

MIGRATIONS = Path(__file__).parent / "migrations"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def read():
    conn = connect()
    try:
        conn.execute("BEGIN")
        yield conn
    finally:
        conn.close()


@contextmanager
def write():
    conn = connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()


def migrate() -> list[str]:
    """Apply any unapplied SQL files in app/migrations, in name order."""
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
        done = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
        applied = []
        for path in sorted(MIGRATIONS.glob("*.sql")):
            if path.name in done:
                continue
            script = path.read_text(encoding="utf-8")
            conn.executescript(f"BEGIN;\n{script}\nINSERT INTO schema_migrations VALUES ('{path.name}');\nCOMMIT;")
            applied.append(path.name)
        return applied
    finally:
        conn.close()

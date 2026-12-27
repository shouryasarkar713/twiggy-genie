"""SQLite access: one short-lived connection per unit of work, explicit transactions.

`write()` issues BEGIN IMMEDIATE, so a check-then-act sequence (for example consuming a
confirmation id) holds the database write lock from the first read to the commit. This is safe
across threads and across processes."""
from __future__ import annotations

import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from .config import settings

MIGRATIONS = Path(__file__).parent / "migrations"


def _split_sql_statements(script: str) -> list[str]:
    """Split a SQL script into executable statements, preserving trigger bodies."""
    statements: list[str] = []
    buffer: list[str] = []
    for line in script.splitlines(keepends=True):
        buffer.append(line)
        chunk = "".join(buffer)
        if sqlite3.complete_statement(chunk):
            stripped = chunk.strip()
            # Skip chunks containing only SQL comments/whitespace.
            has_sql = any(
                ln.strip() and not ln.strip().startswith("--")
                for ln in stripped.splitlines()
            )
            if has_sql:
                statements.append(stripped)
            buffer = []
    tail = "".join(buffer).strip()
    if tail and any(ln.strip() and not ln.strip().startswith("--") for ln in tail.splitlines()):
        statements.append(tail)
    return statements


def _run_busy_retry(fn, *, timeout: float = 15.0):
    deadline = time.monotonic() + timeout
    delay = 0.01
    while True:
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and time.monotonic() < deadline:
                time.sleep(delay)
                delay = min(delay * 2, 0.25)
                continue
            raise


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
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
    """Apply any unapplied SQL files in app/migrations, in name order.

    Concurrency-safe across simultaneous process startups: acquires `BEGIN IMMEDIATE`,
    re-reads `schema_migrations` inside the write lock, and executes each migration's DDL
    atomically with its tracking insert.
    """
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        _run_busy_retry(lambda: conn.execute("PRAGMA journal_mode = WAL"))
        applied: list[str] = []

        def _ensure_table():
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY)")
                conn.execute("COMMIT")
            except BaseException:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        _run_busy_retry(_ensure_table)

        for path in sorted(MIGRATIONS.glob("*.sql")):
            def _apply_one(p: Path = path) -> bool:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM schema_migrations WHERE name = ?", (p.name,)
                    ).fetchone()
                    if exists:
                        conn.execute("COMMIT")
                        return False
                    script = p.read_text(encoding="utf-8")
                    for stmt in _split_sql_statements(script):
                        conn.execute(stmt)
                    conn.execute("INSERT INTO schema_migrations (name) VALUES (?)", (p.name,))
                    conn.execute("COMMIT")
                    return True
                except BaseException:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise

            if _run_busy_retry(_apply_one):
                applied.append(path.name)
        return applied
    finally:
        conn.close()

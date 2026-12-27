"""SQLite access: one short-lived connection per unit of work, explicit transactions.

`write()` issues BEGIN IMMEDIATE, so a check-then-act sequence (for example consuming a
confirmation id) holds the database write lock from the first read to the commit. This is safe
across threads and across processes."""
from __future__ import annotations

import importlib.util
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from .config import settings

MIGRATIONS = Path(__file__).parent / "migrations"
# the open transaction of `unit()`, which read() and write() inside it join
_joined: ContextVar[sqlite3.Connection | None] = ContextVar("joined_transaction", default=None)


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
    if (outer := _joined.get()) is not None:
        yield outer
        return
    conn = connect()
    try:
        conn.execute("BEGIN")
        yield conn
    finally:
        conn.close()


@contextmanager
def _savepoint(conn):
    conn.execute("SAVEPOINT nested")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK TO nested")
        conn.execute("RELEASE nested")
        raise
    conn.execute("RELEASE nested")


@contextmanager
def unit():
    """One write transaction around code that opens its own: every read() and write() inside becomes part of it, and
    nothing is committed until this block ends. Not for use across threads or awaits."""
    with write() as conn:
        token = _joined.set(conn)
        try:
            yield conn
        finally:
            _joined.reset(token)


@contextmanager
def write():
    if (outer := _joined.get()) is not None:
        with _savepoint(outer):
            yield outer
        return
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


def _load_python_migration(path: Path):
    spec = importlib.util.spec_from_file_location(f"twiggy_migration_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load Python migration: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "apply", None)):
        raise RuntimeError(f"Python migration {path.name} must define callable apply(conn)")
    return module.apply


def migration_names() -> list[str]:
    return sorted(p.name for p in MIGRATIONS.iterdir() if p.is_file() and p.suffix in (".sql", ".py") and not p.name.startswith("_"))


def migrate() -> list[str]:
    """Apply any unapplied SQL or Python migrations in app/migrations, in name order.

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

        for path in (MIGRATIONS / name for name in migration_names()):
            def _apply_one(p: Path = path) -> bool:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    exists = conn.execute(
                        "SELECT 1 FROM schema_migrations WHERE name = ?", (p.name,)
                    ).fetchone()
                    if exists:
                        conn.execute("COMMIT")
                        return False
                    if p.suffix == ".sql":
                        script = p.read_text(encoding="utf-8")
                        for stmt in _split_sql_statements(script):
                            conn.execute(stmt)
                    else:
                        apply_fn = _load_python_migration(p)
                        apply_fn(conn)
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

"""Copy the database while the server runs, and put a copy back.

    python -m app.backup create  backups/2026-01-31.db
    python -m app.backup check   backups/2026-01-31.db
    python -m app.backup restore backups/2026-01-31.db    # into DATABASE_PATH; stop the server first

A backup holds accounts, addresses and orders: keep it as safe as the database. It does not hold JWT_SECRET (without the
same one everybody signs in again) or TWIGGY_SECRETS_KEY (without the same one stored API keys cannot be read)."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from . import db, preflight
from .config import settings

COUNTED = ("users", "carts", "cart_items", "confirmations", "orders", "conversations", "schema_migrations")


def _copy(source: Path, target: Path) -> None:
    """SQLite's own online copy: one consistent state, including what is still in the write-ahead log."""
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True, timeout=30)) as a, closing(sqlite3.connect(target)) as b:
        a.backup(b)
        b.execute("PRAGMA journal_mode = DELETE")  # one file, nothing beside it


def _sum(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _sum_file(path: Path) -> Path:
    return path.with_name(path.name + ".sha256")


def check(path: Path) -> dict[str, int]:
    """Rows per table. Raises if the file is damaged, is not Twiggy's, or comes from a newer version of the code."""
    if not path.is_file():
        raise ValueError(f"{path} does not exist.")
    if _sum_file(path).exists() and _sum_file(path).read_text(encoding="ascii").split()[0] != _sum(path):
        raise ValueError("The backup does not match its checksum.")
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("The backup is damaged.")
            applied = {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}
            if unknown := applied - set(db.migration_names()):
                raise ValueError(f"The backup comes from a newer version ({', '.join(sorted(unknown))}).")
            return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in COUNTED}
    except sqlite3.DatabaseError as exc:
        raise ValueError(f"The backup cannot be read ({exc}).") from None


def create(target: Path) -> dict[str, int]:
    if target.exists():
        raise ValueError(f"{target} already exists. Backups are never overwritten.")
    if not settings.db_path.is_file():
        raise ValueError("There is no database to back up.")
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    _copy(settings.db_path, part)
    counts = check(part)
    _sum_file(target).write_text(f"{_sum(part)}  {target.name}\n", encoding="ascii")
    os.replace(part, target)
    return counts


def restore(source: Path) -> dict[str, int]:
    """Into an empty place only: move the old database away yourself, so nothing is lost by a mistyped name."""
    counts = check(source)
    target = settings.db_path
    if left := [p.name for p in (target, *(target.with_name(target.name + end) for end in ("-wal", "-shm"))) if p.exists()]:
        raise ValueError(f"Move {', '.join(left)} away first. Restore never overwrites a database.")
    preflight.hold_the_database(wait=0)
    try:
        part = target.with_name(target.name + ".part")
        part.unlink(missing_ok=True)
        _copy(source, part)
        os.replace(part, target)
        db.migrate()  # a backup from older code gets the newer tables now, not at the next request
    finally:
        preflight.let_go()
    return counts


def main(args: list[str]) -> int:
    if len(args) != 2 or args[0] not in ("create", "check", "restore"):
        print(__doc__, file=sys.stderr)
        return 2
    try:
        counts = {"create": create, "check": check, "restore": restore}[args[0]](Path(args[1]))
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"{args[0]} failed: {exc}", file=sys.stderr)
        return 1
    print(f"{args[0]} done: " + ", ".join(f"{n} {t}" for t, n in counts.items()))
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main(sys.argv[1:]))

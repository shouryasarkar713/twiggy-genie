"""Migration upgrade, rollback compatibility (P1-6, P1-7), and concurrent startup (P2-1) tests."""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ALL_MIGRATIONS = [
    "001_init.sql",
    "002_group_sessions.sql",
    "003_ai_connections.sql",
    "004_intent_shadow.sql",
    "005_conversation_version.sql",
    "006_turn_traces.sql",
    "007_fsm_effects.sql",
    "008_conversation_version_repair.py",
    "009_idempotency.sql",
    "010_fsm_effect_claims.sql",
]


def _migrate_worker(database_path: str, gate, out) -> None:
    sys.path.insert(0, str(ROOT))
    os.environ["TWIGGY_SKIP_DOTENV"] = "1"
    os.environ["DATABASE_PATH"] = database_path
    from app import db

    gate.wait()
    try:
        out.put(("ok", db.migrate()))
    except Exception as exc:
        out.put(("err", f"{type(exc).__name__}: {exc}"))


def _copy_migrations(target: Path, names: list[str], source: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copy(source / name, target / name)


def test_fresh_database_migration_and_idempotency(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "fresh.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    assert db.migrate() == ALL_MIGRATIONS
    assert db.migrate() == []
    with db.read() as conn:
        assert [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")] == ALL_MIGRATIONS
        conv_cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert conv_cols == ["id", "user_id", "state", "updated_at"]
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_upgrade_from_001_to_003_preserves_group_and_conversation_data(tmp_path, monkeypatch):
    from app import db, seed
    from app.genie import agent

    base_dir = tmp_path / "base_001_003"
    database = tmp_path / "stage0.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    monkeypatch.setenv("TWIGGY_NOW", "2026-01-15T13:00:00")
    real_migs = db.MIGRATIONS
    _copy_migrations(base_dir, ALL_MIGRATIONS[:3], real_migs)

    with monkeypatch.context() as prev:
        prev.setattr(db, "MIGRATIONS", base_dir)
        seed.seed()
        with db.write() as conn:
            conn.execute(
                "INSERT INTO users VALUES ('u_s0','s0@example.com',NULL,'S0','veg','[]',1000,'Bengaluru','BLR',12.9,77.6,'2026-01-01')"
            )
            rest_id = conn.execute("SELECT id FROM restaurants WHERE city='Bengaluru' LIMIT 1").fetchone()[0]
            conn.execute(
                "INSERT INTO group_sessions (id, invite_hash, host_id, restaurant_id, status, expires_at, created_at) "
                "VALUES ('grp_1', 'hash_1', 'u_s0', ?, 'OPEN', 9999999999.0, 100.0)",
                (rest_id,),
            )
            conn.execute(
                "INSERT INTO conversations VALUES (?,?,?,?)",
                ("conv_s0", "u_s0", json.dumps({"history": [{"role": "user", "content": "hi"}], "k": 1}), 50.0),
            )

    with db.read() as conn:
        groups_before = [tuple(r) for r in conn.execute("SELECT * FROM group_sessions ORDER BY id")]
        convs_before = [tuple(r) for r in conn.execute("SELECT * FROM conversations ORDER BY id")]

    assert db.migrate() == ALL_MIGRATIONS[3:]
    assert db.migrate() == []

    with db.read() as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM group_sessions ORDER BY id")] == groups_before
        assert [tuple(r) for r in conn.execute("SELECT * FROM conversations ORDER BY id")] == convs_before
        assert [r[1] for r in conn.execute("PRAGMA table_info(conversations)")] == ["id", "user_id", "state", "updated_at"]
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_s0'").fetchone()[0] == 0
        assert [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")] == ALL_MIGRATIONS
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()

    loaded = agent.load_state("u_s0", "conv_s0")
    assert loaded["k"] == 1
    agent.save_state("u_s0", "conv_s0", loaded)
    with db.read() as conn:
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_s0'").fetchone()[0] == 1


def test_legacy_unmodified_677611d_writer_works_and_preserves_versioning(tmp_path, monkeypatch):
    """Exact SQL statement used by unmodified 677611d and a1d62a3 writers."""
    from app import db

    database = tmp_path / "rollback.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    db.migrate()
    with db.write() as conn:
        conn.execute(
            "INSERT INTO users VALUES ('u_a','a@example.com',NULL,'A','veg','[]',500,'Bengaluru','BLR',12.9,77.6,'2026-01-01')"
        )
        conn.execute(
            "INSERT INTO users VALUES ('u_b','b@example.com',NULL,'B','veg','[]',500,'Bengaluru','BLR',12.9,77.6,'2026-01-01')"
        )

    legacy_sql = (
        "INSERT INTO conversations VALUES (?,?,?,?) "
        "ON CONFLICT (id) DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at "
        "WHERE conversations.user_id = excluded.user_id"
    )
    with sqlite3.connect(database) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(legacy_sql, ("conv_1", "u_a", json.dumps({"step": 1}), 10.0))
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_1'").fetchone()[0] == 1
        conn.execute(legacy_sql, ("conv_1", "u_a", json.dumps({"step": 2}), 11.0))
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_1'").fetchone()[0] == 2
        # Cross-user write skipped by WHERE clause must not bump version or alter owner data
        conn.execute(legacy_sql, ("conv_1", "u_b", json.dumps({"evil": True}), 12.0))
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_1'").fetchone()[0] == 2
        assert json.loads(conn.execute("SELECT state FROM conversations WHERE id='conv_1'").fetchone()[0]) == {"step": 2}
        # Deleting conversation cascades version row
        conn.execute("DELETE FROM conversations WHERE id='conv_1'")
        assert conn.execute("SELECT * FROM conversation_versions WHERE conversation_id='conv_1'").fetchone() is None


def test_interrupted_migration_rolls_back_atomically(tmp_path, monkeypatch):
    """P2-1 / M4: A failing migration rolls back its DDL and tracking entry cleanly."""
    from app import db

    real_migs = db.MIGRATIONS
    broken = tmp_path / "broken_migs"
    _copy_migrations(broken, ALL_MIGRATIONS, real_migs)
    with open(broken / "005_conversation_version.sql", "a", encoding="utf-8") as fh:
        fh.write("\nINSERT INTO no_such_table VALUES (1);\n")

    database = tmp_path / "broken.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    with monkeypatch.context() as ctx:
        ctx.setattr(db, "MIGRATIONS", broken)
        try:
            db.migrate()
            raise AssertionError("Expected sqlite3.Error")
        except sqlite3.OperationalError:
            pass

    with db.read() as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "conversation_versions" not in tables
        recorded = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
        assert recorded == ALL_MIGRATIONS[:4]

    # Rerunning with valid migrations succeeds cleanly
    assert db.migrate() == ALL_MIGRATIONS[4:]


def test_concurrent_multiprocess_migration_fresh_and_existing(tmp_path, monkeypatch):
    """P2-1 / M5: 4 simultaneous processes migrating a fresh or 001-003 DB all succeed without error."""
    from app import db

    real_migs = db.MIGRATIONS
    ctx = mp.get_context("spawn")

    for label, pre_apply in (("fresh", []), ("001-003", ALL_MIGRATIONS[:3])):
        database = str(tmp_path / f"concurrent_{label}.db")
        if pre_apply:
            base_dir = tmp_path / f"base_{label}"
            _copy_migrations(base_dir, pre_apply, real_migs)
            monkeypatch.setenv("DATABASE_PATH", database)
            with monkeypatch.context() as m:
                m.setattr(db, "MIGRATIONS", base_dir)
                db.migrate()
        gate, out = ctx.Barrier(4), ctx.Queue()
        procs = [ctx.Process(target=_migrate_worker, args=(database, gate, out)) for _ in range(4)]
        for p in procs:
            p.start()
        results = [out.get(timeout=60) for _ in procs]
        for p in procs:
            p.join(timeout=30)
        errors = [r[1] for r in results if r[0] == "err"]
        assert not errors, f"{label}: concurrent migration failures: {errors}"
        with sqlite3.connect(database) as conn:
            recorded = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
        assert recorded == ALL_MIGRATIONS

"""R2 forward migration 008 tests: repairing historical `3401e55` conversation version schema."""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REAL_MIGRATIONS = ROOT / "app" / "migrations"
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
LATER = ALL_MIGRATIONS[8:]  # added since 008; they follow it in every upgrade
OLD_3401E55_005_SQL = (
    "-- Original 3401e55 migration\n"
    "ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0;\n"
)


def _setup_3401e55_db(
    db_path: Path,
    monkeypatch,
    *,
    include_006: bool = True,
    include_007: bool = False,
    with_group_data: bool = False,
    with_fsm_effect: bool = False,
) -> Path:
    """Create a real SQLite DB matching original `3401e55` (old 005 recorded, conversations.version present)."""
    old_dir = db_path.parent / f"migs_3401e55_{db_path.stem}"
    old_dir.mkdir(parents=True, exist_ok=True)
    for name in ALL_MIGRATIONS[:4]:
        shutil.copy(REAL_MIGRATIONS / name, old_dir / name)
    (old_dir / "005_conversation_version.sql").write_text(OLD_3401E55_005_SQL, encoding="utf-8")
    if include_006:
        shutil.copy(REAL_MIGRATIONS / "006_turn_traces.sql", old_dir / "006_turn_traces.sql")
    if include_007:
        shutil.copy(REAL_MIGRATIONS / "007_fsm_effects.sql", old_dir / "007_fsm_effects.sql")

    from app import db

    monkeypatch.setenv("DATABASE_PATH", str(db_path))
    monkeypatch.setattr(db, "MIGRATIONS", old_dir)
    db.migrate()
    monkeypatch.setattr(db, "MIGRATIONS", REAL_MIGRATIONS)

    # Seed user, conversation rows with non-zero versions, optional group-order and fsm_effects rows
    with db.write() as conn:
        conn.execute(
            "INSERT INTO users (id, email, name, diet, allergens, default_budget, city, address, lat, lng, created_at) "
            "VALUES ('u_r2', 'r2@example.test', 'R2 User', 'veg', '[]', 1000, 'Hyderabad', '1 Road', 17.4, 78.5, '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO conversations (id, user_id, state, updated_at, version) VALUES (?,?,?,?,?)",
            ("conv_v0", "u_r2", json.dumps({"history": [], "mark": "a"}), 101.0, 0),
        )
        conn.execute(
            "INSERT INTO conversations (id, user_id, state, updated_at, version) VALUES (?,?,?,?,?)",
            ("conv_v7", "u_r2", json.dumps({"history": [{"role": "user", "text": "hi"}], "mark": "b"}), 202.0, 7),
        )
        conn.execute(
            "INSERT INTO conversations (id, user_id, state, updated_at, version) VALUES (?,?,?,?,?)",
            ("conv_v42", "u_r2", json.dumps({"history": [], "pending": None, "mark": "c"}), 303.0, 42),
        )
        if with_group_data:
            conn.execute(
                "INSERT INTO restaurants (id, name, city, cuisine, description, lat, lng, rating, open_time, close_time, is_open, price_band) "
                "VALUES ('R_R2', 'R2 Kitchen', 'Hyderabad', 'North Indian', 'desc', 17.4, 78.5, 4.5, '00:00', '23:59', 1, 2)"
            )
            conn.execute(
                "INSERT INTO group_sessions (id, host_id, restaurant_id, status, invite_hash, version, created_at, expires_at) "
                "VALUES ('grp_r2', 'u_r2', 'R_R2', 'OPEN', 'hash_r2', 3, 100.0, 9999999999.0)"
            )
            conn.execute(
                "INSERT INTO group_members (id, group_id, user_id, name, is_host, diet, allergens, active, joined_at) "
                "VALUES ('mem_r2', 'grp_r2', 'u_r2', 'R2 User', 1, 'veg', '[]', 1, 100.0)"
            )
        if with_fsm_effect:
            conn.execute(
                "INSERT INTO fsm_effects (effect_id, event_id, conversation_id, user_id, effect_type, arguments, status, created_at, updated_at) "
                "VALUES ('eff_1', 'ev_1', 'conv_v7', 'u_r2', 'apply_cart_changes', '{}', 'completed', 200.0, 201.0)"
            )
    return db_path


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


def test_r2_fresh_database_and_repeated_startup(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "fresh.db"
    monkeypatch.setenv("DATABASE_PATH", str(database))
    assert db.migrate() == ALL_MIGRATIONS
    assert db.migrate() == []
    with db.read() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert cols == ["id", "user_id", "state", "updated_at"]
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='conversation_versions'").fetchone()
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert {"trg_conversations_version_insert", "trg_conversations_version_update"} <= triggers
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_r2_upgrades_3401e55_schema_with_group_orders_and_preserves_versions(tmp_path, monkeypatch):
    from app import db
    from app.genie import agent
    from app.genie.fsm_store import OptimisticConcurrencyError

    database = tmp_path / "old_3401e55.db"
    _setup_3401e55_db(database, monkeypatch, include_006=True, include_007=False, with_group_data=True)

    # Confirm pre-upgrade shape matches 3401e55
    with db.read() as conn:
        assert "version" in [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='conversation_versions'").fetchone() is None

    applied = db.migrate()
    assert applied == ["007_fsm_effects.sql", "008_conversation_version_repair.py", *LATER]
    # Repeated execution is a no-op
    assert db.migrate() == []

    with db.read() as conn:
        # Restored exact 4-column legacy shape
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert cols == ["id", "user_id", "state", "updated_at"]
        # All conversation rows & exact version values survived without increment
        versions = dict(conn.execute("SELECT conversation_id, version FROM conversation_versions").fetchall())
        assert versions == {"conv_v0": 0, "conv_v7": 7, "conv_v42": 42}
        marks = {r[0]: json.loads(r[1])["mark"] for r in conn.execute("SELECT id, state FROM conversations")}
        assert marks == {"conv_v0": "a", "conv_v7": "b", "conv_v42": "c"}
        # Group-order rows survived intact
        grp = conn.execute("SELECT id, status, version FROM group_sessions WHERE id='grp_r2'").fetchone()
        assert tuple(grp) == ("grp_r2", "OPEN", 3)
        mem = conn.execute("SELECT id, group_id, name FROM group_members WHERE id='mem_r2'").fetchone()
        assert tuple(mem) == ("mem_r2", "grp_r2", "R2 User")
        # Triggers installed
        triggers = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert {"trg_conversations_version_insert", "trg_conversations_version_update"} <= triggers
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        # Migration tracking accurate
        migs = [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
        assert migs == ALL_MIGRATIONS

    # Legacy 4-column positional INSERT still works and bumps version exactly once (to 1)
    with db.write() as conn:
        conn.execute("INSERT INTO conversations VALUES (?,?,?,?)", ("conv_legacy", "u_r2", json.dumps({"mark": "leg"}), 500.0))
        v_ins = conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_legacy'").fetchone()[0]
        assert v_ins == 1

    # CAS write succeeds at expected version and increments version exactly once (7 -> 8)
    state, ver = agent.load_state_with_version("u_r2", "conv_v7")
    assert ver == 7
    new_ver = agent.save_state("u_r2", "conv_v7", {**state, "mark": "b2"}, expected_version=7)
    assert new_ver == 8
    # Stale CAS write rejected
    with pytest.raises(OptimisticConcurrencyError):
        agent.save_state("u_r2", "conv_v7", {**state, "mark": "stale"}, expected_version=7)
    assert agent.load_state_with_version("u_r2", "conv_v7")[1] == 8


def test_r2_upgrades_3401e55_schema_with_007_already_applied_and_preserves_fsm_effects(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "old_3401e55_with_007.db"
    _setup_3401e55_db(database, monkeypatch, include_006=True, include_007=True, with_fsm_effect=True)

    applied = db.migrate()
    assert applied == ["008_conversation_version_repair.py", *LATER]
    assert db.migrate() == []

    with db.read() as conn:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert cols == ["id", "user_id", "state", "updated_at"]
        # fsm_effects row MUST survive (no ON DELETE CASCADE wipe!)
        eff = conn.execute("SELECT effect_id, conversation_id, status FROM fsm_effects").fetchall()
        assert [tuple(r) for r in eff] == [("eff_1", "conv_v7", "completed")]
        versions = dict(conn.execute("SELECT conversation_id, version FROM conversation_versions").fetchall())
        assert versions == {"conv_v0": 0, "conv_v7": 7, "conv_v42": 42}
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_r2_existing_remediated_007_schema_runs_008_cleanly(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "remediated_007.db"
    pre_dir = tmp_path / "migs_001_007"
    pre_dir.mkdir()
    for name in ALL_MIGRATIONS[:7]:
        shutil.copy(REAL_MIGRATIONS / name, pre_dir / name)

    monkeypatch.setenv("DATABASE_PATH", str(database))
    monkeypatch.setattr(db, "MIGRATIONS", pre_dir)
    assert db.migrate() == ALL_MIGRATIONS[:7]

    with db.write() as conn:
        conn.execute(
            "INSERT INTO users (id, email, name, diet, allergens, default_budget, city, address, lat, lng, created_at) "
            "VALUES ('u_rem', 'rem@example.test', 'Rem User', 'nonveg', '[]', 1000, 'Hyderabad', '2 Road', 17.4, 78.5, '2026-01-01')"
        )
        conn.execute("INSERT INTO conversations VALUES ('c_rem', 'u_rem', '{}', 1.0)")
        conn.execute("UPDATE conversations SET state='{\"x\":1}' WHERE id='c_rem'")
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='c_rem'").fetchone()[0] == 2

    monkeypatch.setattr(db, "MIGRATIONS", REAL_MIGRATIONS)
    assert db.migrate() == ["008_conversation_version_repair.py", *LATER]
    assert db.migrate() == []
    with db.read() as conn:
        # Existing version preserved (not reset or bumped)
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='c_rem'").fetchone()[0] == 2
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_r2_interrupted_migration_008_rolls_back_atomically(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "interrupted_008.db"
    _setup_3401e55_db(database, monkeypatch, include_006=True, include_007=True, with_fsm_effect=True)

    broken_dir = tmp_path / "broken_migs"
    broken_dir.mkdir()
    for name in ALL_MIGRATIONS[:7]:
        shutil.copy(REAL_MIGRATIONS / name, broken_dir / name)
    orig_008 = (REAL_MIGRATIONS / "008_conversation_version_repair.py").read_text(encoding="utf-8")
    # Inject a crash right after DROP COLUMN, before triggers & tracking insert
    broken_008 = orig_008.replace(
        "conn.execute(_CREATE_INSERT_TRIGGER_SQL)",
        "raise RuntimeError('simulated crash mid-008')",
    )
    (broken_dir / "008_conversation_version_repair.py").write_text(broken_008, encoding="utf-8")

    monkeypatch.setattr(db, "MIGRATIONS", broken_dir)
    with pytest.raises(RuntimeError, match="simulated crash mid-008"):
        db.migrate()

    # Everything rolled back cleanly: conversations.version still present, no conversation_versions, 008 not recorded
    with db.read() as conn:
        assert "version" in [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert conn.execute("SELECT 1 FROM sqlite_master WHERE name='conversation_versions'").fetchone() is None
        assert conn.execute("SELECT 1 FROM schema_migrations WHERE name='008_conversation_version_repair.py'").fetchone() is None
        assert conn.execute("SELECT version FROM conversations WHERE id='conv_v42'").fetchone()[0] == 42
        assert conn.execute("SELECT COUNT(*) FROM fsm_effects").fetchone()[0] == 1

    # Retrying with intact 008 succeeds completely
    monkeypatch.setattr(db, "MIGRATIONS", REAL_MIGRATIONS)
    assert db.migrate() == ["008_conversation_version_repair.py", *LATER]
    with db.read() as conn:
        assert conn.execute("SELECT version FROM conversation_versions WHERE conversation_id='conv_v42'").fetchone()[0] == 42
        assert conn.execute("SELECT COUNT(*) FROM fsm_effects").fetchone()[0] == 1


def test_r2_concurrent_migration_008_on_3401e55_db(tmp_path, monkeypatch):
    database = tmp_path / "concurrent_008.db"
    _setup_3401e55_db(database, monkeypatch, include_006=True, include_007=False, with_group_data=True)

    ctx = mp.get_context("spawn")
    gate = ctx.Barrier(4)
    out = ctx.Queue()
    procs = [ctx.Process(target=_migrate_worker, args=(str(database), gate, out)) for _ in range(4)]
    for p in procs:
        p.start()
    results = [out.get(timeout=30) for _ in procs]
    for p in procs:
        p.join(timeout=15)
        assert p.exitcode == 0

    assert all(status == "ok" for status, _ in results), results
    # Each migration is its own transaction, so several workers may share the work between them. What must hold is that
    # every missing one was applied by exactly one worker, in order, and none was applied twice.
    applied = [name for _, names in results for name in names]
    assert sorted(applied) == ["007_fsm_effects.sql", "008_conversation_version_repair.py", *LATER]
    assert all(names == sorted(names) for _, names in results)

    conn = sqlite3.connect(database)
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(conversations)")]
        assert cols == ["id", "user_id", "state", "updated_at"]
        versions = dict(conn.execute("SELECT conversation_id, version FROM conversation_versions").fetchall())
        assert versions == {"conv_v0": 0, "conv_v7": 7, "conv_v42": 42}
        assert [r[0] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")] == ALL_MIGRATIONS
    finally:
        conn.close()


def test_r2_migration_008_preserves_newer_timestamp_when_existing_version_is_higher(tmp_path, monkeypatch):
    from app import db

    database = tmp_path / "dual_version_ts.db"
    _setup_3401e55_db(database, monkeypatch, include_006=True, include_007=False)

    # Simulate partial state where conversation_versions already has a newer higher version for conv_v7
    with db.write() as conn:
        conn.execute(
            """
            CREATE TABLE conversation_versions (
              conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
              version         INTEGER NOT NULL DEFAULT 0,
              updated_at      REAL NOT NULL
            )
            """
        )
        conn.execute(
            "INSERT INTO conversation_versions (conversation_id, version, updated_at) VALUES ('conv_v7', 10, 999.0)"
        )
        conn.execute(
            "INSERT INTO conversation_versions (conversation_id, version, updated_at) VALUES ('conv_v42', 40, 250.0)"
        )

    assert db.migrate() == ["007_fsm_effects.sql", "008_conversation_version_repair.py", *LATER]
    with db.read() as conn:
        rows = {
            r[0]: (r[1], r[2])
            for r in conn.execute("SELECT conversation_id, version, updated_at FROM conversation_versions").fetchall()
        }
        # conv_v7 kept higher version 10 and its newer timestamp 999.0 (did NOT regress to 202.0)
        assert rows["conv_v7"] == (10, 999.0)
        # conv_v42 took higher legacy version 42 and its newer timestamp 303.0
        assert rows["conv_v42"] == (42, 303.0)
        assert rows["conv_v0"] == (0, 101.0)

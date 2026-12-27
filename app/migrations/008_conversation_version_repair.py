"""Forward migration 008: repair historical `3401e55` conversation version schema (R2).

The original Stage 1-4 branch (`3401e55`) recorded `005_conversation_version.sql` with
`ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0`.
The remediated `005_conversation_version.sql` replaced that design with a separate
`conversation_versions` table and insert/update triggers while keeping the same filename.

This forward migration runs inside `db.migrate()`'s `BEGIN IMMEDIATE` transaction and:
- Ensures `conversation_versions` exists.
- If `conversations.version` exists (historical `3401e55` schema):
  1. Preserves every conversation's version value into `conversation_versions` (using MAX on conflict).
  2. Restores the exact 4-column `conversations` shape `(id, user_id, state, updated_at)` via
     atomic `ALTER TABLE conversations DROP COLUMN version` (SQLite >= 3.35.0), which preserves
     all rows, indexes, and foreign-key children (including `fsm_effects` ON DELETE CASCADE)
     without triggering version increments or cascading deletes.
  3. Verifies the restored column list and foreign-key integrity.
- If `conversations.version` does not exist: backfills any missing rows with version 0.
- Ensures `trg_conversations_version_insert` and `trg_conversations_version_update` exist.
"""
from __future__ import annotations

import sqlite3

_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS conversation_versions (
  conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
  version         INTEGER NOT NULL DEFAULT 0,
  updated_at      REAL NOT NULL
)
"""

_CREATE_INSERT_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_conversations_version_insert
AFTER INSERT ON conversations
BEGIN
  INSERT INTO conversation_versions (conversation_id, version, updated_at)
  VALUES (NEW.id, 1, NEW.updated_at)
  ON CONFLICT (conversation_id) DO UPDATE SET
    version = conversation_versions.version + 1,
    updated_at = excluded.updated_at;
END
"""

_CREATE_UPDATE_TRIGGER_SQL = """
CREATE TRIGGER IF NOT EXISTS trg_conversations_version_update
AFTER UPDATE ON conversations
BEGIN
  INSERT INTO conversation_versions (conversation_id, version, updated_at)
  VALUES (NEW.id, 1, NEW.updated_at)
  ON CONFLICT (conversation_id) DO UPDATE SET
    version = conversation_versions.version + 1,
    updated_at = excluded.updated_at;
END
"""

_EXPECTED_CONV_COLS = ["id", "user_id", "state", "updated_at"]


def apply(conn: sqlite3.Connection) -> None:
    conn.execute(_CREATE_TABLE_SQL)

    conv_cols = [row[1] for row in conn.execute("PRAGMA table_info(conversations)").fetchall()]
    if "version" in conv_cols:
        if sqlite3.sqlite_version_info < (3, 35, 0):
            raise RuntimeError(
                f"SQLite {sqlite3.sqlite_version} does not support ALTER TABLE DROP COLUMN; "
                "cannot safely repair conversations.version in place."
            )
        # Preserve every conversation's version before removing the legacy column.
        conn.execute(
            """
            INSERT INTO conversation_versions (conversation_id, version, updated_at)
            SELECT id, COALESCE(version, 0), updated_at FROM conversations WHERE 1
            ON CONFLICT (conversation_id) DO UPDATE SET
              version = MAX(conversation_versions.version, excluded.version),
              updated_at = CASE
                WHEN excluded.version > conversation_versions.version THEN excluded.updated_at
                WHEN excluded.version = conversation_versions.version THEN MAX(conversation_versions.updated_at, excluded.updated_at)
                ELSE conversation_versions.updated_at
              END
            """
        )
        # SQLite refuses DROP COLUMN if an index or trigger references the column.
        # On 3401e55 no index or trigger references `version`; fail loudly inside the transaction if one does.
        conn.execute("ALTER TABLE conversations DROP COLUMN version")

        after_cols = [row[1] for row in conn.execute("PRAGMA table_info(conversations)").fetchall()]
        if after_cols != _EXPECTED_CONV_COLS:
            raise RuntimeError(
                f"Expected conversations columns {_EXPECTED_CONV_COLS} after repair, got {after_cols}"
            )
        fk_errors = conn.execute("PRAGMA foreign_key_check").fetchall()
        if fk_errors:
            raise RuntimeError(f"Foreign key violations after migration 008 repair: {fk_errors[:5]}")
    else:
        conn.execute(
            """
            INSERT OR IGNORE INTO conversation_versions (conversation_id, version, updated_at)
            SELECT id, 0, updated_at FROM conversations
            """
        )

    conn.execute(_CREATE_INSERT_TRIGGER_SQL)
    conn.execute(_CREATE_UPDATE_TRIGGER_SQL)

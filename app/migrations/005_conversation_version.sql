-- Stage 2 optimistic concurrency version table for conversations.
-- Additive only: preserves the exact 4-column positional shape of `conversations`
-- (id, user_id, state, updated_at) so unmodified legacy rollback writers (677611d, a1d62a3)
-- using `INSERT INTO conversations VALUES (?,?,?,?)` continue to work without error.
CREATE TABLE IF NOT EXISTS conversation_versions (
  conversation_id TEXT PRIMARY KEY REFERENCES conversations(id) ON DELETE CASCADE,
  version         INTEGER NOT NULL DEFAULT 0,
  updated_at      REAL NOT NULL
);

INSERT OR IGNORE INTO conversation_versions (conversation_id, version, updated_at)
SELECT id, 0, updated_at FROM conversations;

CREATE TRIGGER IF NOT EXISTS trg_conversations_version_insert
AFTER INSERT ON conversations
BEGIN
  INSERT INTO conversation_versions (conversation_id, version, updated_at)
  VALUES (NEW.id, 1, NEW.updated_at)
  ON CONFLICT (conversation_id) DO UPDATE SET
    version = conversation_versions.version + 1,
    updated_at = excluded.updated_at;
END;

CREATE TRIGGER IF NOT EXISTS trg_conversations_version_update
AFTER UPDATE ON conversations
BEGIN
  INSERT INTO conversation_versions (conversation_id, version, updated_at)
  VALUES (NEW.id, 1, NEW.updated_at)
  ON CONFLICT (conversation_id) DO UPDATE SET
    version = conversation_versions.version + 1,
    updated_at = excluded.updated_at;
END;

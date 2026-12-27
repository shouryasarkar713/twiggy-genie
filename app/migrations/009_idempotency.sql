-- One row per keyed write. It is inserted in the same transaction as the change it describes, so a row marked
-- succeeded exists if, and only if, that change was committed.
CREATE TABLE idempotency_records (
  actor_id     TEXT NOT NULL,             -- the authenticated user, or a hashed group participant
  operation    TEXT NOT NULL,
  key          TEXT NOT NULL,
  request_hash TEXT,                      -- SHA-256 of the canonical arguments; NULL until a request arrives
  -- reserved: Genie saved the key before sending. abandoned: settled as never applied; a late arrival is refused.
  status       TEXT NOT NULL CHECK (status IN ('reserved', 'succeeded', 'continuation', 'abandoned')),
  response     TEXT,                      -- JSON: the original result
  conversation_id TEXT,                   -- set for Genie's own writes
  created_at   REAL NOT NULL,
  completed_at REAL,
  PRIMARY KEY (actor_id, operation, key),
  CHECK (status NOT IN ('succeeded', 'continuation') OR (response IS NOT NULL AND request_hash IS NOT NULL))
);
CREATE INDEX idx_idempotency_created ON idempotency_records(created_at);
CREATE INDEX idx_idempotency_reserved ON idempotency_records(conversation_id) WHERE status = 'reserved';

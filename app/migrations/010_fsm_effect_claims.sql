-- An effect belongs to one user's conversation, and one worker at a time holds the claim to carry it out.
-- idempotency_key is the key its write was sent with, so what became of it can be read from idempotency_records.
CREATE TABLE fsm_effects_scoped (
  effect_id             TEXT NOT NULL,
  event_id              TEXT NOT NULL,
  conversation_id       TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
  user_id               TEXT NOT NULL REFERENCES users(id),
  effect_type           TEXT NOT NULL,
  arguments             TEXT NOT NULL,
  confirmation_id       TEXT,
  expected_cart_version INTEGER,
  status                TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'continuation', 'failed', 'unknown')),
  result_summary        TEXT,
  reconciliation_note   TEXT,
  owner                 TEXT,
  lease_expires_at      REAL,
  idempotency_key       TEXT,
  created_at            REAL NOT NULL,
  updated_at            REAL NOT NULL,
  PRIMARY KEY (user_id, conversation_id, effect_id),
  UNIQUE (conversation_id, event_id)
);
INSERT INTO fsm_effects_scoped (effect_id, event_id, conversation_id, user_id, effect_type, arguments, confirmation_id,
                                expected_cart_version, status, result_summary, reconciliation_note, created_at, updated_at)
  SELECT effect_id, event_id, conversation_id, user_id, effect_type, arguments, confirmation_id,
         expected_cart_version, status, result_summary, reconciliation_note, created_at, updated_at FROM fsm_effects;
DROP TABLE fsm_effects;
ALTER TABLE fsm_effects_scoped RENAME TO fsm_effects;
CREATE INDEX idx_fsm_effects_conv_status ON fsm_effects(conversation_id, status);
CREATE INDEX idx_fsm_effects_conf ON fsm_effects(confirmation_id) WHERE confirmation_id IS NOT NULL;

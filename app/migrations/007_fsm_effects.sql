-- Stage 2 durable FSM effect ledger (additive only).
-- Persisted in the same BEGIN IMMEDIATE transaction as the conversation CAS transition
-- so pending effects survive crashes, prevent blind replay after 32+ events, and retain
-- confirmation_id / expected_cart_version for authoritative reconciliation.
CREATE TABLE IF NOT EXISTS fsm_effects (
  effect_id             TEXT PRIMARY KEY,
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
  created_at            REAL NOT NULL,
  updated_at            REAL NOT NULL,
  UNIQUE (conversation_id, event_id)
);
CREATE INDEX IF NOT EXISTS idx_fsm_effects_conv_status ON fsm_effects(conversation_id, status);
CREATE INDEX IF NOT EXISTS idx_fsm_effects_conf ON fsm_effects(confirmation_id) WHERE confirmation_id IS NOT NULL;

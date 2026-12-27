-- Stage 1 shadow-mode IntentFrame comparison logs.
-- Additive only; never stores raw API keys, bearer tokens, passwords, or full raw prompts by default.
CREATE TABLE IF NOT EXISTS intent_shadow_logs (
  id                   TEXT PRIMARY KEY,
  conversation_id      TEXT NOT NULL,
  user_ref             TEXT NOT NULL,           -- privacy-preserving hash prefix, not raw PII
  schema_version       TEXT NOT NULL,
  intent_category      TEXT NOT NULL,
  language             TEXT NOT NULL,
  confidence           REAL NOT NULL,
  needs_clarification  INTEGER NOT NULL CHECK (needs_clarification IN (0, 1)),
  has_error            INTEGER NOT NULL CHECK (has_error IN (0, 1)),
  error_code           TEXT,
  provider             TEXT,
  model                TEXT,
  structured_mode      TEXT,
  repair_attempted     INTEGER NOT NULL DEFAULT 0 CHECK (repair_attempted IN (0, 1)),
  latency_ms           INTEGER,
  legacy_planner       TEXT,
  comparison           TEXT NOT NULL,           -- JSON: compact parity metrics (no raw secrets/prompts)
  created_at           REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_intent_shadow_conv ON intent_shadow_logs(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_intent_shadow_created ON intent_shadow_logs(created_at);

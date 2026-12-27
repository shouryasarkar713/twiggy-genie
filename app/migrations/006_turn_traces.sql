-- Stage 3 lightweight SQLite telemetry for Genie turns.
-- Additive only; telemetry failures never affect cart or order execution.
-- Never stores API keys, bearer tokens, passwords, authorization headers, raw prompts, or raw PII.
CREATE TABLE IF NOT EXISTS turn_traces (
  trace_id               TEXT NOT NULL,
  turn_id                TEXT PRIMARY KEY,
  conversation_id        TEXT NOT NULL,
  user_ref               TEXT NOT NULL,           -- privacy-preserving hash prefix (uh_...)
  created_at             REAL NOT NULL,
  intent_schema_version  TEXT,
  intent_category        TEXT,
  fsm_phase_before       TEXT,
  fsm_phase_after        TEXT,
  event_kind             TEXT,
  tools_invoked          TEXT NOT NULL,           -- JSON list of {name, ok, code} (no raw args/secrets)
  tool_status            TEXT NOT NULL,           -- none | ok | partial_error | error
  provider               TEXT,
  model                  TEXT,
  planner                TEXT,
  latency_ms             INTEGER,
  error_category         TEXT,
  eval_case_id           TEXT,
  awaiting_confirmation  INTEGER NOT NULL DEFAULT 0 CHECK (awaiting_confirmation IN (0, 1))
);
CREATE INDEX IF NOT EXISTS idx_turn_traces_conv ON turn_traces(conversation_id, created_at);
CREATE INDEX IF NOT EXISTS idx_turn_traces_user ON turn_traces(user_ref, created_at);
CREATE INDEX IF NOT EXISTS idx_turn_traces_created ON turn_traces(created_at);
CREATE INDEX IF NOT EXISTS idx_turn_traces_eval ON turn_traces(eval_case_id) WHERE eval_case_id IS NOT NULL;

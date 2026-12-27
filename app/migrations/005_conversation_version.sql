-- Stage 2 optimistic concurrency version column for conversations.
-- Additive only: existing rows start at version 0; legacy save_state uses explicit column names.
ALTER TABLE conversations ADD COLUMN version INTEGER NOT NULL DEFAULT 0;

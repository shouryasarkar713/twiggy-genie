# Database migrations

SQL and Python files in `app/migrations/`, applied in name order at startup (and by `python -m app.seed`), each in one transaction under the write lock (so several starters are safe), recorded in `schema_migrations`.

| File | Adds |
|---|---|
| `001_init.sql` | restaurants, dishes, users, carts, confirmations, orders, conversations, code-based groups |
| `002_group_sessions.sql` | `group_sessions`, `group_members`, `group_lines`, `group_order_lines`, with their indexes |
| `003_ai_connections.sql` | users' own model connections, keys encrypted |
| `004_intent_shadow.sql` | results of comparing readings of a message |
| `005_conversation_version.sql`, `008_conversation_version_repair.py` | a version per conversation, so two writers cannot overwrite each other; 008 repairs databases made by an earlier form of 005 |
| `006_turn_traces.sql` | telemetry rows (off by default) |
| `007_fsm_effects.sql`, `010_fsm_effect_claims.sql` | what the state machine set out to do, who is doing it and until when; 010 rebuilds the table with keys per conversation |
| `009_idempotency.sql` | the first answer to each write key, saved in the same transaction as the write |

`002` only creates tables. No existing table is altered or dropped, so an existing database keeps its users, carts and orders (`tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data`, run by CI's `pytest`: it builds a previous-schema database with a user, a cart and a placed order, migrates it with the real code twice and compares every row). To go back to the previous code, the new tables can be left in place; the old code ignores them.

`/ready` answers 503 while a migration is waiting. Back up before upgrading: `python -m app.backup create FILE` ([deployment/DEPLOYMENT.md](deployment/DEPLOYMENT.md)).

Note: chat state gained two keys (`provisional`, `grounded`). Old conversations load without them.

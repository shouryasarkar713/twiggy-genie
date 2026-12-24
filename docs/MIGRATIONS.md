# Database migrations

SQL files in `app/migrations/`, applied in name order at startup (and by `python -m app.seed`), each in one transaction, recorded in `schema_migrations`.

| File | Adds |
|---|---|
| `001_init.sql` | restaurants, dishes, users, carts, confirmations, orders, conversations, code-based groups |
| `002_group_sessions.sql` | `group_sessions`, `group_members`, `group_lines`, `group_order_lines`, with their indexes |

`002` only creates tables. No existing table is altered or dropped, so an existing database keeps its users, carts and orders (`tests/test_group_orders.py::test_upgrading_an_existing_database_keeps_its_data`, run by CI's `pytest`: it builds a previous-schema database with a user, a cart and a placed order, migrates it with the real code twice and compares every row). To go back to the previous code, the new tables can be left in place; the old code ignores them.

Back up `var/twiggy.db` before upgrading anything you care about.

Note: chat state gained two keys (`provisional`, `grounded`). Old conversations load without them.

-- Shared-link group orders. The older code-based tables (group_orders, group_items) are left as they are.

CREATE TABLE group_sessions (
  id               TEXT PRIMARY KEY,
  host_id          TEXT NOT NULL REFERENCES users(id),
  restaurant_id    TEXT NOT NULL REFERENCES restaurants(id),
  status           TEXT NOT NULL CHECK (status IN ('OPEN', 'CLOSED', 'PLACED', 'CANCELLED', 'EXPIRED')),
  invite_hash      TEXT UNIQUE,             -- SHA-256 of the invitation token; NULL once revoked
  max_total        INTEGER CHECK (max_total IS NULL OR max_total > 0),          -- whole bill, fees included
  per_person_limit INTEGER CHECK (per_person_limit IS NULL OR per_person_limit > 0),  -- food subtotal per person
  version          INTEGER NOT NULL DEFAULT 0,
  order_id         TEXT REFERENCES orders(id),
  created_at       REAL NOT NULL,
  expires_at       REAL NOT NULL
);
CREATE INDEX idx_group_sessions_host ON group_sessions(host_id, created_at);

CREATE TABLE group_members (
  id           TEXT PRIMARY KEY,
  group_id     TEXT NOT NULL REFERENCES group_sessions(id),
  user_id      TEXT REFERENCES users(id),   -- set for the host only; guests have no account
  name         TEXT NOT NULL,
  is_host      INTEGER NOT NULL CHECK (is_host IN (0, 1)),
  diet         TEXT NOT NULL CHECK (diet IN ('veg', 'jain', 'eggetarian', 'nonveg')),
  allergens    TEXT NOT NULL,               -- JSON array; private to this member
  budget_limit INTEGER CHECK (budget_limit IS NULL OR budget_limit > 0),
  token_hash   TEXT UNIQUE,                 -- SHA-256 of the guest's session token
  active       INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
  joined_at    REAL NOT NULL
);
CREATE INDEX idx_group_members_group ON group_members(group_id);

CREATE TABLE group_lines (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  group_id    TEXT NOT NULL REFERENCES group_sessions(id),
  member_id   TEXT NOT NULL REFERENCES group_members(id),   -- who added it
  dish_id     TEXT NOT NULL REFERENCES dishes(id),
  quantity    INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  shared_with TEXT NOT NULL,                -- JSON array of other member ids who will eat it
  created_at  REAL NOT NULL,
  UNIQUE (group_id, member_id, dish_id)
);

-- Who ordered what, kept with the order after the group is gone.
CREATE TABLE group_order_lines (
  order_id     TEXT NOT NULL REFERENCES orders(id),
  group_id     TEXT NOT NULL REFERENCES group_sessions(id),
  member_id    TEXT NOT NULL REFERENCES group_members(id),
  member_name  TEXT NOT NULL,
  shared_with  TEXT NOT NULL,               -- JSON array of names
  dish_id      TEXT NOT NULL REFERENCES dishes(id),
  name         TEXT NOT NULL,
  quantity     INTEGER NOT NULL,
  unit_price   INTEGER NOT NULL
);
CREATE INDEX idx_group_order_lines ON group_order_lines(order_id);

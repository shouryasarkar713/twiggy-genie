CREATE TABLE restaurants (
  id          TEXT PRIMARY KEY,
  name        TEXT NOT NULL,
  city        TEXT NOT NULL,
  cuisine     TEXT NOT NULL,
  description TEXT NOT NULL,              -- untrusted third-party text
  lat         REAL NOT NULL CHECK (lat BETWEEN -90 AND 90),
  lng         REAL NOT NULL CHECK (lng BETWEEN -180 AND 180),
  rating      REAL NOT NULL CHECK (rating BETWEEN 0 AND 5),
  open_time   TEXT NOT NULL,
  close_time  TEXT NOT NULL,
  is_open     INTEGER NOT NULL CHECK (is_open IN (0, 1)),
  price_band  INTEGER NOT NULL CHECK (price_band BETWEEN 1 AND 4)
);
CREATE INDEX idx_restaurants_city ON restaurants(city);

CREATE TABLE dishes (
  id            TEXT PRIMARY KEY,
  restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
  name          TEXT NOT NULL,
  veg_type      TEXT NOT NULL CHECK (veg_type IN ('veg', 'egg', 'nonveg')),
  jain_friendly INTEGER NOT NULL CHECK (jain_friendly IN (0, 1)),
  spice_level   INTEGER NOT NULL CHECK (spice_level BETWEEN 0 AND 5),
  price         INTEGER NOT NULL CHECK (price > 0),
  prep_minutes  INTEGER NOT NULL CHECK (prep_minutes > 0),
  rating        REAL NOT NULL CHECK (rating BETWEEN 0 AND 5)
);
CREATE INDEX idx_dishes_restaurant ON dishes(restaurant_id);

CREATE TABLE dish_allergens (
  dish_id  TEXT NOT NULL REFERENCES dishes(id),
  allergen TEXT NOT NULL,
  PRIMARY KEY (dish_id, allergen)
);

CREATE TABLE users (
  id             TEXT PRIMARY KEY,
  email          TEXT NOT NULL UNIQUE,
  password_hash  TEXT,                    -- NULL for evaluation users, who cannot log in
  name           TEXT NOT NULL,
  diet           TEXT NOT NULL CHECK (diet IN ('veg', 'jain', 'eggetarian', 'nonveg')),
  allergens      TEXT NOT NULL,           -- JSON array
  default_budget INTEGER NOT NULL CHECK (default_budget >= 0),
  city           TEXT NOT NULL,
  address        TEXT NOT NULL,
  lat            REAL NOT NULL,
  lng            REAL NOT NULL,
  created_at     TEXT NOT NULL
);

-- One cart row per user. It is never deleted, so "version" only ever increases.
CREATE TABLE carts (
  user_id       TEXT PRIMARY KEY REFERENCES users(id),
  restaurant_id TEXT REFERENCES restaurants(id),
  version       INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE cart_items (
  user_id  TEXT NOT NULL REFERENCES carts(user_id),
  dish_id  TEXT NOT NULL REFERENCES dishes(id),
  quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  seq      INTEGER NOT NULL,              -- order of addition ("remove the last item")
  PRIMARY KEY (user_id, dish_id)
);

CREATE TABLE confirmations (
  id           TEXT PRIMARY KEY,
  user_id      TEXT NOT NULL REFERENCES users(id),
  kind         TEXT NOT NULL CHECK (kind IN ('preview', 'reconfirm')),
  parent_id    TEXT REFERENCES confirmations(id),
  cart_version INTEGER NOT NULL,
  snapshot     TEXT NOT NULL,             -- hash of items, prices, fees, address and profile
  total        INTEGER NOT NULL,
  constraints  TEXT NOT NULL,             -- JSON: restrictions the preview was made under
  expires_at   REAL NOT NULL,
  used_at      REAL
);
CREATE INDEX idx_confirmations_user ON confirmations(user_id);

CREATE TABLE orders (
  id              TEXT PRIMARY KEY,
  user_id         TEXT NOT NULL REFERENCES users(id),
  restaurant_id   TEXT NOT NULL REFERENCES restaurants(id),
  confirmation_id TEXT NOT NULL UNIQUE REFERENCES confirmations(id),
  status          TEXT NOT NULL CHECK (status IN ('PLACED','ACCEPTED','PREPARING','OUT_FOR_DELIVERY','DELIVERED','CANCELLED')),
  items           TEXT NOT NULL,          -- JSON snapshot
  subtotal        INTEGER NOT NULL,
  delivery_fee    INTEGER NOT NULL,
  platform_fee    INTEGER NOT NULL,
  gst             INTEGER NOT NULL,
  total           INTEGER NOT NULL,
  prep_minutes    INTEGER NOT NULL,
  eta_minutes     INTEGER NOT NULL,
  address         TEXT NOT NULL,
  placed_at       REAL NOT NULL,
  cancel_reason   TEXT
);
CREATE INDEX idx_orders_user ON orders(user_id, placed_at);
CREATE INDEX idx_orders_active ON orders(status);

CREATE TABLE order_events (
  order_id TEXT NOT NULL REFERENCES orders(id),
  status   TEXT NOT NULL,
  at       REAL NOT NULL,
  PRIMARY KEY (order_id, status)
);

CREATE TABLE conversations (
  id         TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES users(id),
  state      TEXT NOT NULL,               -- JSON: agent memory between turns
  updated_at REAL NOT NULL
);

CREATE TABLE group_orders (
  code          TEXT PRIMARY KEY,
  host_id       TEXT NOT NULL REFERENCES users(id),
  restaurant_id TEXT NOT NULL REFERENCES restaurants(id),
  status        TEXT NOT NULL CHECK (status IN ('OPEN', 'CLOSED')),
  created_at    REAL NOT NULL
);
CREATE TABLE group_items (
  code     TEXT NOT NULL REFERENCES group_orders(code),
  user_id  TEXT NOT NULL REFERENCES users(id),
  dish_id  TEXT NOT NULL REFERENCES dishes(id),
  quantity INTEGER NOT NULL CHECK (quantity BETWEEN 1 AND 20),
  PRIMARY KEY (code, user_id, dish_id)
);

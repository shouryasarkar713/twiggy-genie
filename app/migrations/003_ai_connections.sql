-- A user's own model providers. Keys are encrypted by the application; the key to them is not in this database.
CREATE TABLE ai_connections (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    secret BLOB,                 -- nonce + AES-GCM ciphertext; NULL for the local Claude CLI, which has no key here
    hint TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_id, provider)
);
-- one person's Claude subscription serves one account
CREATE UNIQUE INDEX ai_one_claude_owner ON ai_connections(provider) WHERE provider = 'claude_cli';
CREATE UNIQUE INDEX ai_one_active ON ai_connections(user_id) WHERE active = 1;

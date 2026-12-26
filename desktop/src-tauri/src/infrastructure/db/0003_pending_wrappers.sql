CREATE TABLE IF NOT EXISTS pending_wrapper_ops (
  game_name TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL,
  requested_at TEXT NOT NULL
);

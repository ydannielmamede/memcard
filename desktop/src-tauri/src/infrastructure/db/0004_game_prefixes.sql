CREATE TABLE IF NOT EXISTS game_prefix_bindings (
  game_key TEXT PRIMARY KEY,
  game_name TEXT NOT NULL,
  launcher TEXT NOT NULL,
  app_id TEXT,
  mode TEXT NOT NULL,
  prefix_path TEXT,
  library_id TEXT,
  proton_tool TEXT,
  pending_apply INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_game_prefix_bindings_pending
  ON game_prefix_bindings(pending_apply);

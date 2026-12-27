CREATE TABLE IF NOT EXISTS detected_library_games (
  id TEXT PRIMARY KEY,
  library_id TEXT NOT NULL,
  library_label TEXT NOT NULL,
  subdir TEXT NOT NULL,
  folder_name TEXT NOT NULL,
  folder_path TEXT NOT NULL UNIQUE,
  game_kind TEXT NOT NULL,
  candidate_exe TEXT,
  candidate_score INTEGER NOT NULL DEFAULT 0,
  ignored_aux_count INTEGER NOT NULL DEFAULT 0,
  ludusavi_title TEXT,
  status TEXT NOT NULL DEFAULT 'detected',
  folder_mtime_secs INTEGER NOT NULL DEFAULT 0,
  folder_size_bytes INTEGER NOT NULL DEFAULT 0,
  detected_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_detected_library_games_status
  ON detected_library_games(status);

CREATE TABLE IF NOT EXISTS pending_steam_shortcuts (
  id TEXT PRIMARY KEY,
  game_key TEXT NOT NULL UNIQUE,
  game_name TEXT NOT NULL,
  app_id TEXT NOT NULL,
  game_kind TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pending_steam_shortcuts_status
  ON pending_steam_shortcuts(status);

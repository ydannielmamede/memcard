CREATE TABLE IF NOT EXISTS app_settings (
  key TEXT PRIMARY KEY,
  value_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS server_profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  base_url TEXT NOT NULL,
  credential_ref TEXT NOT NULL,
  allow_insecure_local_http INTEGER NOT NULL DEFAULT 0,
  api_version TEXT,
  user_name TEXT,
  user_role TEXT,
  scopes_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL,
  last_tested_at TEXT,
  last_synced_at TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webdav_profile (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  base_url TEXT NOT NULL,
  username TEXT NOT NULL,
  credential_ref TEXT NOT NULL,
  allow_insecure_local_http INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL,
  last_checked_at TEXT,
  last_message TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS local_automations (
  key TEXT PRIMARY KEY,
  enabled INTEGER NOT NULL DEFAULT 0,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cache_entries (
  cache_key TEXT PRIMARY KEY,
  payload_json TEXT NOT NULL,
  fetched_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS operation_records (
  operation_id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  status TEXT NOT NULL,
  progress_pct INTEGER,
  stage TEXT NOT NULL,
  message TEXT,
  error_code TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_operation_records_created_at
  ON operation_records (created_at DESC);

CREATE TABLE IF NOT EXISTS authorized_roots (
  path TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  created_at TEXT NOT NULL
);

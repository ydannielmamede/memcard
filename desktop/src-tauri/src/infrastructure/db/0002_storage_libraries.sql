CREATE TABLE IF NOT EXISTS storage_libraries (
  id TEXT PRIMARY KEY,
  label TEXT NOT NULL,
  root_path TEXT NOT NULL UNIQUE,
  mount_point TEXT,
  filesystem TEXT,
  disk_kind TEXT NOT NULL DEFAULT 'unknown'
    CHECK (disk_kind IN ('ssd', 'hdd', 'removable', 'unknown')),
  is_default INTEGER NOT NULL DEFAULT 0 CHECK (is_default IN (0, 1)),
  enable_pc_games INTEGER NOT NULL DEFAULT 1 CHECK (enable_pc_games IN (0, 1)),
  enable_recomps INTEGER NOT NULL DEFAULT 1 CHECK (enable_recomps IN (0, 1)),
  enable_prefixes INTEGER NOT NULL DEFAULT 1 CHECK (enable_prefixes IN (0, 1)),
  enable_roms INTEGER NOT NULL DEFAULT 0 CHECK (enable_roms IN (0, 1)),
  enable_staging INTEGER NOT NULL DEFAULT 0 CHECK (enable_staging IN (0, 1)),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_scanned_at TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_storage_libraries_single_default
  ON storage_libraries (is_default)
  WHERE is_default = 1;

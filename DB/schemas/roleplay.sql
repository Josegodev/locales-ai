PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS roleplay_schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

INSERT OR IGNORE INTO roleplay_schema_meta (key, value)
VALUES ('schema_version', '2');

UPDATE roleplay_schema_meta SET value = '2' WHERE key = 'schema_version';

CREATE TABLE IF NOT EXISTS roleplay_characters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    image_folder TEXT,
    tagline TEXT NOT NULL DEFAULT '',
    personality TEXT NOT NULL DEFAULT '',
    speech_style TEXT NOT NULL DEFAULT '',
    behavior_rules_json TEXT NOT NULL DEFAULT '[]',
    scenario TEXT NOT NULL DEFAULT '',
    greeting TEXT NOT NULL DEFAULT '',
    visual_identity TEXT NOT NULL DEFAULT '',
    default_clothing TEXT NOT NULL DEFAULT '',
    image_style TEXT NOT NULL DEFAULT '',
    negative_prompt TEXT NOT NULL DEFAULT '',
    avatar_path TEXT,
    default_seed INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS character_images (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    character_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    relative_path TEXT NOT NULL,
    image_type TEXT NOT NULL DEFAULT 'reference'
        CHECK (image_type IN ('reference', 'generated', 'avatar')),
    is_primary INTEGER NOT NULL DEFAULT 0 CHECK (is_primary IN (0, 1)),
    mime_type TEXT,
    width INTEGER,
    height INTEGER,
    file_size INTEGER,
    sha256 TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(character_id) REFERENCES roleplay_characters(id) ON DELETE CASCADE,
    UNIQUE(character_id, filename),
    UNIQUE(character_id, relative_path)
);

CREATE TABLE IF NOT EXISTS roleplay_sessions (
    id TEXT PRIMARY KEY,
    character_id TEXT NOT NULL REFERENCES roleplay_characters(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    scene_state_json TEXT NOT NULL DEFAULT '{}',
    turn_count INTEGER NOT NULL DEFAULT 0 CHECK (turn_count >= 0),
    auto_image_enabled INTEGER NOT NULL DEFAULT 1 CHECK (auto_image_enabled IN (0, 1)),
    image_frequency TEXT NOT NULL DEFAULT 'medium' CHECK (image_frequency IN ('low', 'medium', 'high')),
    active_reference_image_id INTEGER REFERENCES character_images(id) ON DELETE SET NULL,
    last_auto_image_turn INTEGER,
    generation_token INTEGER NOT NULL DEFAULT 0,
    is_generating INTEGER NOT NULL DEFAULT 0 CHECK (is_generating IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roleplay_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES roleplay_sessions(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK (ordinal >= 1),
    status TEXT NOT NULL CHECK (status IN ('generating', 'completed', 'failed', 'superseded')),
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (session_id, ordinal)
);

CREATE TABLE IF NOT EXISTS roleplay_memories (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES roleplay_sessions(id) ON DELETE CASCADE,
    character_id TEXT REFERENCES roleplay_characters(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('user_fact', 'character_fact', 'relationship', 'world', 'event', 'preference')),
    content TEXT NOT NULL,
    normalized_content TEXT NOT NULL,
    importance REAL NOT NULL CHECK (importance BETWEEN 0 AND 1),
    confidence REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    source_message_ids_json TEXT NOT NULL DEFAULT '[]',
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roleplay_images (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES roleplay_sessions(id) ON DELETE CASCADE,
    source_message_id TEXT NOT NULL REFERENCES roleplay_messages(id) ON DELETE CASCADE,
    job_id TEXT,
    prompt TEXT NOT NULL,
    negative_prompt TEXT NOT NULL DEFAULT '',
    workflow TEXT NOT NULL,
    model TEXT NOT NULL CHECK (model IN ('flux', 'sdxl', 'anime')),
    seed INTEGER NOT NULL,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    steps INTEGER NOT NULL,
    output_filename TEXT,
    reference_image_id INTEGER REFERENCES character_images(id) ON DELETE SET NULL,
    character_image_id INTEGER REFERENCES character_images(id) ON DELETE SET NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'generating', 'completed', 'failed', 'cancelled')),
    error_code TEXT,
    error_message TEXT,
    automatic INTEGER NOT NULL DEFAULT 0 CHECK (automatic IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_roleplay_sessions_character_updated
ON roleplay_sessions(character_id, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_roleplay_messages_session_ordinal
ON roleplay_messages(session_id, ordinal);

CREATE INDEX IF NOT EXISTS idx_roleplay_memories_session_active
ON roleplay_memories(session_id, active, pinned, importance DESC, updated_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS idx_roleplay_memories_active_dedup
ON roleplay_memories(session_id, type, normalized_content)
WHERE active = 1;

CREATE INDEX IF NOT EXISTS idx_roleplay_images_session_created
ON roleplay_images(session_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_roleplay_images_status_updated
ON roleplay_images(status, updated_at);

CREATE INDEX IF NOT EXISTS idx_character_images_character_type_created
ON character_images(character_id, image_type, created_at, id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_character_image_sha256
ON character_images(character_id, sha256)
WHERE sha256 IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_character_images_one_primary
ON character_images(character_id)
WHERE is_primary = 1 AND image_type = 'reference';

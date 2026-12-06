PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'creator' CHECK (role IN ('creator','moderator','operator','admin')),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','deleted')),
    created_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS creator_profiles (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    bio TEXT NOT NULL DEFAULT '',
    avatar_key TEXT,
    verified_status TEXT NOT NULL DEFAULT 'unverified',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS viewer_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    token_hash TEXT NOT NULL UNIQUE,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    parent_id TEXT REFERENCES categories(id),
    enabled INTEGER NOT NULL DEFAULT 1,
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tags (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY,
    creator_id TEXT NOT NULL REFERENCES creator_profiles(user_id),
    platform TEXT NOT NULL,
    original_url TEXT NOT NULL,
    canonical_url TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_key TEXT,
    category_id TEXT NOT NULL REFERENCES categories(id),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','taken_down')),
    published_at TEXT,
    approved_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    is_demo INTEGER NOT NULL DEFAULT 0,
    UNIQUE(creator_id, platform, canonical_url)
);
CREATE INDEX IF NOT EXISTS ix_posts_feed ON posts(category_id, status, approved_at DESC);
CREATE INDEX IF NOT EXISTS ix_posts_creator ON posts(creator_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS post_tags (
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(post_id, tag_id)
);

CREATE TABLE IF NOT EXISTS user_interests (
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    weight REAL NOT NULL DEFAULT 1.0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id, category_id)
);

CREATE TABLE IF NOT EXISTS rule_versions (
    id TEXT PRIMARY KEY,
    version_key TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL CHECK (status IN ('draft','published','retired')),
    config_json TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    created_by TEXT NOT NULL REFERENCES users(id),
    published_at TEXT,
    effective_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS feed_requests (
    id TEXT PRIMARY KEY,
    feed_key TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    viewer_session_id TEXT NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    category_id TEXT REFERENCES categories(id) ON DELETE SET NULL,
    rule_version_id TEXT NOT NULL REFERENCES rule_versions(id),
    seed INTEGER NOT NULL,
    page_size INTEGER NOT NULL,
    query_text TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL DEFAULT 'recommended',
    created_at TEXT NOT NULL,
    UNIQUE(feed_key, page_index)
);
CREATE INDEX IF NOT EXISTS ix_feed_requests_viewer ON feed_requests(viewer_session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS feed_items (
    id TEXT PRIMARY KEY,
    feed_request_id TEXT NOT NULL REFERENCES feed_requests(id) ON DELETE CASCADE,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    pool TEXT NOT NULL CHECK (pool IN ('main','explore')),
    score_total REAL NOT NULL,
    score_breakdown_json TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(feed_request_id, post_id),
    UNIQUE(feed_request_id, position)
);
CREATE INDEX IF NOT EXISTS ix_feed_items_post ON feed_items(post_id, created_at DESC);

CREATE TABLE IF NOT EXISTS impression_events (
    id TEXT PRIMARY KEY,
    feed_item_id TEXT NOT NULL REFERENCES feed_items(id) ON DELETE CASCADE,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    viewer_session_id TEXT NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    client_event_id TEXT NOT NULL,
    visible_ms INTEGER NOT NULL,
    occurred_at TEXT NOT NULL,
    received_at TEXT NOT NULL,
    is_valid INTEGER NOT NULL,
    reason_code TEXT NOT NULL,
    UNIQUE(viewer_session_id, client_event_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_valid_impression_item ON impression_events(feed_item_id) WHERE is_valid = 1;
CREATE INDEX IF NOT EXISTS ix_impressions_post ON impression_events(post_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS outbound_clicks (
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    feed_item_id TEXT REFERENCES feed_items(id) ON DELETE SET NULL,
    viewer_session_id TEXT NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    occurred_at TEXT NOT NULL,
    is_valid INTEGER NOT NULL,
    reason_code TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_clicks_post ON outbound_clicks(post_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS post_stats_daily (
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    date TEXT NOT NULL,
    impressions INTEGER NOT NULL DEFAULT 0,
    unique_impressions INTEGER NOT NULL DEFAULT 0,
    outbound_clicks INTEGER NOT NULL DEFAULT 0,
    valid_outbound_clicks INTEGER NOT NULL DEFAULT 0,
    aggregated_at TEXT NOT NULL,
    PRIMARY KEY(post_id, date)
);

CREATE TABLE IF NOT EXISTS moderation_records (
    id TEXT PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reviewer_id TEXT NOT NULL REFERENCES users(id),
    from_status TEXT NOT NULL,
    to_status TEXT NOT NULL,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    reporter_id TEXT NOT NULL REFERENCES users(id),
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TEXT NOT NULL,
    handled_at TEXT
);

CREATE TABLE IF NOT EXISTS appeals (
    id TEXT PRIMARY KEY,
    creator_id TEXT NOT NULL REFERENCES creator_profiles(user_id),
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    moderation_record_id TEXT REFERENCES moderation_records(id),
    content TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    resolution TEXT,
    handled_by TEXT REFERENCES users(id),
    handled_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id TEXT PRIMARY KEY,
    actor_id TEXT REFERENCES users(id) ON DELETE SET NULL,
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_id TEXT,
    request_id TEXT,
    metadata_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_logs(created_at DESC);

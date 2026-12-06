CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY,
    email text NOT NULL,
    password_hash text NOT NULL,
    role text NOT NULL DEFAULT 'creator' CHECK (role IN ('creator','moderator','operator','admin')),
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','deleted')),
    created_at timestamptz NOT NULL,
    deleted_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_users_email ON users (lower(email));

CREATE TABLE IF NOT EXISTS creator_profiles (
    user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    display_name varchar(80) NOT NULL,
    bio varchar(1000) NOT NULL DEFAULT '',
    avatar_key text,
    verified_status text NOT NULL DEFAULT 'unverified',
    updated_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS viewer_sessions (
    id uuid PRIMARY KEY,
    user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    token_hash text NOT NULL UNIQUE,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_viewer_sessions_expiry ON viewer_sessions(expires_at);

CREATE TABLE IF NOT EXISTS categories (
    id uuid PRIMARY KEY,
    name varchar(80) NOT NULL,
    slug varchar(80) NOT NULL UNIQUE,
    parent_id uuid REFERENCES categories(id) ON DELETE RESTRICT,
    enabled boolean NOT NULL DEFAULT true,
    sort_order integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_categories_enabled_sort ON categories(enabled, sort_order);

CREATE TABLE IF NOT EXISTS tags (
    id uuid PRIMARY KEY,
    name varchar(80) NOT NULL,
    slug varchar(80) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS posts (
    id uuid PRIMARY KEY,
    creator_id uuid NOT NULL REFERENCES creator_profiles(user_id) ON DELETE RESTRICT,
    platform varchar(40) NOT NULL,
    original_url text NOT NULL,
    canonical_url text NOT NULL,
    title varchar(160) NOT NULL,
    description varchar(3000) NOT NULL DEFAULT '',
    cover_key text,
    category_id uuid NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','taken_down')),
    published_at timestamptz,
    approved_at timestamptz,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL,
    is_demo boolean NOT NULL DEFAULT false,
    UNIQUE(creator_id, platform, canonical_url)
);
CREATE INDEX IF NOT EXISTS ix_posts_feed ON posts(category_id, status, approved_at DESC);
CREATE INDEX IF NOT EXISTS ix_posts_creator ON posts(creator_id, status, created_at DESC);

CREATE TABLE IF NOT EXISTS post_tags (
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    tag_id uuid NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY(post_id, tag_id)
);
CREATE INDEX IF NOT EXISTS ix_post_tags_tag_post ON post_tags(tag_id, post_id);

CREATE TABLE IF NOT EXISTS user_interests (
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category_id uuid NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    weight numeric(6,3) NOT NULL DEFAULT 1.0 CHECK (weight >= 0 AND weight <= 1),
    updated_at timestamptz NOT NULL,
    PRIMARY KEY(user_id, category_id)
);

CREATE TABLE IF NOT EXISTS rule_versions (
    id uuid PRIMARY KEY,
    version_key varchar(80) NOT NULL UNIQUE,
    status text NOT NULL CHECK (status IN ('draft','published','retired')),
    config_json jsonb NOT NULL,
    config_hash varchar(64) NOT NULL CHECK (char_length(config_hash) = 64),
    created_by uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    published_at timestamptz,
    effective_at timestamptz,
    created_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_rule_versions_effective ON rule_versions(status, effective_at DESC);

CREATE TABLE IF NOT EXISTS feed_requests (
    id uuid PRIMARY KEY,
    feed_key uuid NOT NULL,
    page_index integer NOT NULL CHECK (page_index >= 0),
    viewer_session_id uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    user_id uuid REFERENCES users(id) ON DELETE SET NULL,
    category_id uuid REFERENCES categories(id) ON DELETE SET NULL,
    rule_version_id uuid NOT NULL REFERENCES rule_versions(id) ON DELETE RESTRICT,
    seed bigint NOT NULL,
    page_size integer NOT NULL CHECK (page_size BETWEEN 1 AND 50),
    query_text text NOT NULL DEFAULT '',
    mode text NOT NULL DEFAULT 'recommended',
    created_at timestamptz NOT NULL,
    UNIQUE(feed_key, page_index)
);
CREATE INDEX IF NOT EXISTS ix_feed_requests_viewer ON feed_requests(viewer_session_id, created_at DESC);

CREATE TABLE IF NOT EXISTS feed_items (
    id uuid PRIMARY KEY,
    feed_request_id uuid NOT NULL REFERENCES feed_requests(id) ON DELETE CASCADE,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    pool text NOT NULL CHECK (pool IN ('main','explore')),
    score_total numeric(12,6) NOT NULL,
    score_breakdown_json jsonb NOT NULL,
    reason_code varchar(80) NOT NULL,
    created_at timestamptz NOT NULL,
    UNIQUE(feed_request_id, post_id),
    UNIQUE(feed_request_id, position)
);
CREATE INDEX IF NOT EXISTS ix_feed_items_post ON feed_items(post_id, created_at DESC);

CREATE TABLE IF NOT EXISTS impression_events (
    id uuid PRIMARY KEY,
    feed_item_id uuid NOT NULL REFERENCES feed_items(id) ON DELETE CASCADE,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    viewer_session_id uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    client_event_id uuid NOT NULL,
    visible_ms integer NOT NULL CHECK (visible_ms >= 0),
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL,
    is_valid boolean NOT NULL,
    reason_code varchar(80) NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_impression_client_event ON impression_events(viewer_session_id, client_event_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_valid_impression_item ON impression_events(feed_item_id) WHERE is_valid = true;
CREATE INDEX IF NOT EXISTS ix_impressions_post ON impression_events(post_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS outbound_clicks (
    id uuid PRIMARY KEY,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    feed_item_id uuid REFERENCES feed_items(id) ON DELETE SET NULL,
    viewer_session_id uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    occurred_at timestamptz NOT NULL,
    is_valid boolean NOT NULL,
    reason_code varchar(80) NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_clicks_post ON outbound_clicks(post_id, occurred_at DESC);

CREATE TABLE IF NOT EXISTS post_stats_daily (
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    date date NOT NULL,
    impressions bigint NOT NULL DEFAULT 0 CHECK (impressions >= 0),
    unique_impressions bigint NOT NULL DEFAULT 0 CHECK (unique_impressions >= 0),
    outbound_clicks bigint NOT NULL DEFAULT 0 CHECK (outbound_clicks >= 0),
    valid_outbound_clicks bigint NOT NULL DEFAULT 0 CHECK (valid_outbound_clicks >= 0),
    aggregated_at timestamptz NOT NULL,
    PRIMARY KEY(post_id, date)
);

CREATE TABLE IF NOT EXISTS moderation_records (
    id uuid PRIMARY KEY,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reviewer_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    from_status text NOT NULL,
    to_status text NOT NULL,
    decision varchar(80) NOT NULL,
    reason varchar(2000) NOT NULL,
    created_at timestamptz NOT NULL,
    CHECK(from_status <> to_status)
);

CREATE TABLE IF NOT EXISTS reports (
    id uuid PRIMARY KEY,
    reporter_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reason varchar(2000) NOT NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','reviewing','resolved','dismissed')),
    created_at timestamptz NOT NULL,
    handled_at timestamptz
);

CREATE TABLE IF NOT EXISTS appeals (
    id uuid PRIMARY KEY,
    creator_id uuid NOT NULL REFERENCES creator_profiles(user_id) ON DELETE RESTRICT,
    post_id uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    moderation_record_id uuid REFERENCES moderation_records(id) ON DELETE SET NULL,
    content varchar(3000) NOT NULL,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open','reviewing','resolved','rejected')),
    resolution varchar(3000),
    handled_by uuid REFERENCES users(id) ON DELETE RESTRICT,
    handled_at timestamptz,
    created_at timestamptz NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id uuid PRIMARY KEY,
    actor_id uuid REFERENCES users(id) ON DELETE SET NULL,
    action varchar(120) NOT NULL,
    entity_type varchar(80) NOT NULL,
    entity_id text,
    request_id varchar(120),
    metadata_json jsonb NOT NULL,
    created_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_logs(created_at DESC);

CREATE OR REPLACE FUNCTION protect_audit_log() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Audit logs are append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trg_protect_audit_update ON audit_logs;
CREATE TRIGGER trg_protect_audit_update BEFORE UPDATE ON audit_logs FOR EACH ROW EXECUTE FUNCTION protect_audit_log();
DROP TRIGGER IF EXISTS trg_protect_audit_delete ON audit_logs;
CREATE TRIGGER trg_protect_audit_delete BEFORE DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION protect_audit_log();

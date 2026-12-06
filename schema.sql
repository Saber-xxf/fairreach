-- FairReach / 共荐 PostgreSQL 16 核心表结构
-- 执行：psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f schema.sql
-- 说明：本文件只建结构，不写入演示数据；所有时间使用 timestamptz。

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE users (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    email           text NOT NULL,
    password_hash   text NOT NULL,
    role            text NOT NULL DEFAULT 'creator'
                    CHECK (role IN ('creator', 'moderator', 'operator', 'admin')),
    status          text NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'suspended', 'deleted')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    deleted_at      timestamptz
);

CREATE UNIQUE INDEX uq_users_email ON users (lower(email));
CREATE INDEX ix_users_role_status ON users (role, status);

CREATE TABLE auth_sessions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash      text NOT NULL UNIQUE,
    expires_at      timestamptz NOT NULL,
    revoked_at      timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_auth_sessions_user ON auth_sessions (user_id, expires_at DESC);

CREATE TABLE email_tokens (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose         text NOT NULL CHECK (purpose IN ('verify_email', 'password_reset')),
    token_hash      text NOT NULL UNIQUE,
    expires_at      timestamptz NOT NULL,
    used_at         timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_email_tokens_user_purpose ON email_tokens (user_id, purpose, created_at DESC);

CREATE TABLE creator_profiles (
    user_id         uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    display_name    varchar(80) NOT NULL,
    bio             varchar(1000) NOT NULL DEFAULT '',
    avatar_key      text,
    verified_status text NOT NULL DEFAULT 'unverified'
                    CHECK (verified_status IN ('unverified', 'pending', 'verified', 'rejected')),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE social_accounts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id      uuid NOT NULL REFERENCES creator_profiles(user_id) ON DELETE CASCADE,
    platform        varchar(40) NOT NULL,
    profile_url     text NOT NULL,
    handle          varchar(120),
    verify_status   text NOT NULL DEFAULT 'unverified'
                    CHECK (verify_status IN ('unverified', 'pending', 'verified', 'rejected')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (creator_id, platform, profile_url)
);

CREATE TABLE viewer_sessions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id         uuid REFERENCES users(id) ON DELETE SET NULL,
    token_hash      text NOT NULL UNIQUE,
    first_seen_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at    timestamptz NOT NULL DEFAULT now(),
    expires_at      timestamptz NOT NULL
);

CREATE INDEX ix_viewer_sessions_expiry ON viewer_sessions (expires_at);

CREATE TABLE categories (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            varchar(80) NOT NULL,
    slug            varchar(80) NOT NULL UNIQUE,
    parent_id       uuid REFERENCES categories(id) ON DELETE RESTRICT,
    enabled         boolean NOT NULL DEFAULT true,
    sort_order      integer NOT NULL DEFAULT 0,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_categories_enabled_sort ON categories (enabled, sort_order);

CREATE TABLE tags (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name            varchar(80) NOT NULL,
    slug            varchar(80) NOT NULL UNIQUE
);

CREATE TABLE posts (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id      uuid NOT NULL REFERENCES creator_profiles(user_id) ON DELETE RESTRICT,
    platform        varchar(40) NOT NULL,
    original_url    text NOT NULL,
    canonical_url   text NOT NULL,
    title           varchar(160) NOT NULL,
    description     varchar(3000) NOT NULL DEFAULT '',
    cover_key       text,
    category_id     uuid NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
    status          text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected', 'taken_down')),
    published_at    timestamptz,
    approved_at     timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_posts_creator_platform_url
    ON posts (creator_id, platform, canonical_url);
CREATE INDEX ix_posts_feed
    ON posts (category_id, status, approved_at DESC);
CREATE INDEX ix_posts_creator_status
    ON posts (creator_id, status, created_at DESC);
CREATE INDEX ix_posts_platform_url
    ON posts (platform, canonical_url);

CREATE TABLE post_tags (
    post_id         uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    tag_id          uuid NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (post_id, tag_id)
);

CREATE INDEX ix_post_tags_tag_post ON post_tags (tag_id, post_id);

CREATE TABLE user_interests (
    user_id         uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category_id     uuid NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    weight          numeric(6,3) NOT NULL DEFAULT 1.0 CHECK (weight >= 0 AND weight <= 1),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, category_id)
);

CREATE TABLE rule_versions (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    version_key     varchar(80) NOT NULL UNIQUE,
    status          text NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'published', 'retired')),
    config_json     jsonb NOT NULL,
    config_hash     varchar(64) NOT NULL,
    created_by      uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    published_at    timestamptz,
    effective_at    timestamptz,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (char_length(config_hash) = 64)
);

CREATE INDEX ix_rule_versions_effective
    ON rule_versions (status, effective_at DESC);

CREATE TABLE feed_requests (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    feed_key        uuid NOT NULL,
    page_index      integer NOT NULL CHECK (page_index >= 0),
    viewer_session_id uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    user_id         uuid REFERENCES users(id) ON DELETE SET NULL,
    category_id     uuid REFERENCES categories(id) ON DELETE SET NULL,
    rule_version_id uuid NOT NULL REFERENCES rule_versions(id) ON DELETE RESTRICT,
    seed            bigint NOT NULL,
    page_size       integer NOT NULL CHECK (page_size BETWEEN 1 AND 50),
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (feed_key, page_index)
);

CREATE INDEX ix_feed_requests_viewer_time
    ON feed_requests (viewer_session_id, created_at DESC);
CREATE INDEX ix_feed_requests_rule_time
    ON feed_requests (rule_version_id, created_at DESC);

CREATE TABLE feed_items (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    feed_request_id     uuid NOT NULL REFERENCES feed_requests(id) ON DELETE CASCADE,
    post_id             uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    position            integer NOT NULL CHECK (position >= 0),
    pool                text NOT NULL CHECK (pool IN ('main', 'explore')),
    score_total         numeric(12,6) NOT NULL,
    score_breakdown_json jsonb NOT NULL DEFAULT '{}'::jsonb,
    reason_code         varchar(80) NOT NULL,
    created_at          timestamptz NOT NULL DEFAULT now(),
    UNIQUE (feed_request_id, post_id),
    UNIQUE (feed_request_id, position)
);

CREATE INDEX ix_feed_items_post_time ON feed_items (post_id, created_at DESC);
CREATE INDEX ix_feed_items_pool_time ON feed_items (pool, created_at DESC);

CREATE TABLE impression_events (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    feed_item_id        uuid NOT NULL REFERENCES feed_items(id) ON DELETE CASCADE,
    post_id             uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    viewer_session_id   uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    client_event_id     uuid NOT NULL,
    visible_ms          integer NOT NULL CHECK (visible_ms >= 0),
    occurred_at         timestamptz NOT NULL,
    received_at         timestamptz NOT NULL DEFAULT now(),
    is_valid            boolean NOT NULL,
    reason_code         varchar(80) NOT NULL DEFAULT 'valid'
);

CREATE UNIQUE INDEX uq_impression_client_event
    ON impression_events (viewer_session_id, client_event_id);
CREATE UNIQUE INDEX uq_valid_impression_feed_item
    ON impression_events (feed_item_id) WHERE is_valid = true;
CREATE INDEX ix_impressions_post_time
    ON impression_events (post_id, occurred_at DESC);
CREATE INDEX ix_impressions_valid_time
    ON impression_events (is_valid, received_at DESC);

CREATE TABLE outbound_clicks (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    post_id             uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    feed_item_id        uuid REFERENCES feed_items(id) ON DELETE SET NULL,
    viewer_session_id   uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    occurred_at         timestamptz NOT NULL DEFAULT now(),
    is_valid            boolean NOT NULL,
    reason_code         varchar(80) NOT NULL DEFAULT 'valid'
);

CREATE INDEX ix_clicks_post_time ON outbound_clicks (post_id, occurred_at DESC);
CREATE INDEX ix_clicks_viewer_time ON outbound_clicks (viewer_session_id, occurred_at DESC);

CREATE TABLE post_stats_daily (
    post_id             uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    date                date NOT NULL,
    impressions         bigint NOT NULL DEFAULT 0 CHECK (impressions >= 0),
    unique_impressions  bigint NOT NULL DEFAULT 0 CHECK (unique_impressions >= 0),
    outbound_clicks     bigint NOT NULL DEFAULT 0 CHECK (outbound_clicks >= 0),
    valid_outbound_clicks bigint NOT NULL DEFAULT 0 CHECK (valid_outbound_clicks >= 0),
    aggregated_at       timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (post_id, date)
);

CREATE INDEX ix_post_stats_date ON post_stats_daily (date DESC);

CREATE TABLE fairness_metrics_daily (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    date                date NOT NULL,
    category_id         uuid NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
    rule_version_id     uuid NOT NULL REFERENCES rule_versions(id) ON DELETE RESTRICT,
    eligible_posts      integer NOT NULL DEFAULT 0 CHECK (eligible_posts >= 0),
    eligible_creators   integer NOT NULL DEFAULT 0 CHECK (eligible_creators >= 0),
    explore_impressions bigint NOT NULL DEFAULT 0 CHECK (explore_impressions >= 0),
    covered_creators    integer NOT NULL DEFAULT 0 CHECK (covered_creators >= 0),
    metrics_json        jsonb NOT NULL DEFAULT '{}'::jsonb,
    aggregated_at       timestamptz NOT NULL DEFAULT now(),
    UNIQUE (date, category_id, rule_version_id)
);

CREATE TABLE moderation_records (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    post_id         uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reviewer_id     uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    from_status     text NOT NULL,
    to_status       text NOT NULL,
    decision        varchar(80) NOT NULL,
    reason          varchar(2000) NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    CHECK (from_status <> to_status)
);

CREATE INDEX ix_moderation_post_time ON moderation_records (post_id, created_at DESC);
CREATE INDEX ix_moderation_reviewer_time ON moderation_records (reviewer_id, created_at DESC);

CREATE TABLE reports (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    reporter_id     uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    post_id         uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    reason          varchar(2000) NOT NULL,
    status          text NOT NULL DEFAULT 'open'
                    CHECK (status IN ('open', 'reviewing', 'resolved', 'dismissed')),
    created_at      timestamptz NOT NULL DEFAULT now(),
    handled_at      timestamptz
);

CREATE INDEX ix_reports_status_time ON reports (status, created_at DESC);

CREATE TABLE appeals (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creator_id              uuid NOT NULL REFERENCES creator_profiles(user_id) ON DELETE RESTRICT,
    post_id                 uuid NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    moderation_record_id    uuid REFERENCES moderation_records(id) ON DELETE SET NULL,
    content                 varchar(3000) NOT NULL,
    status                  text NOT NULL DEFAULT 'open'
                            CHECK (status IN ('open', 'reviewing', 'resolved', 'rejected')),
    resolution              varchar(3000),
    handled_by              uuid REFERENCES users(id) ON DELETE RESTRICT,
    handled_at              timestamptz,
    created_at              timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_appeals_status_time ON appeals (status, created_at DESC);
CREATE INDEX ix_appeals_creator_time ON appeals (creator_id, created_at DESC);

CREATE TABLE audit_logs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    actor_id        uuid REFERENCES users(id) ON DELETE SET NULL,
    action          varchar(120) NOT NULL,
    entity_type     varchar(80) NOT NULL,
    entity_id       text,
    request_id      varchar(120),
    metadata_json   jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ix_audit_logs_entity ON audit_logs (entity_type, entity_id, created_at DESC);
CREATE INDEX ix_audit_logs_actor_time ON audit_logs (actor_id, created_at DESC);

CREATE TABLE jobs (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    job_type        varchar(80) NOT NULL,
    payload_json    jsonb NOT NULL DEFAULT '{}'::jsonb,
    status          text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'running', 'done', 'retry', 'dead')),
    run_at          timestamptz NOT NULL DEFAULT now(),
    attempts        integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    locked_at       timestamptz,
    idempotency_key text,
    last_error      text,
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_jobs_idempotency
    ON jobs (job_type, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
CREATE INDEX ix_jobs_claim ON jobs (status, run_at) WHERE status IN ('pending', 'retry');

CREATE TABLE feed_experiments (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    experiment_key      varchar(120) NOT NULL,
    variant             varchar(80) NOT NULL,
    viewer_session_id   uuid NOT NULL REFERENCES viewer_sessions(id) ON DELETE CASCADE,
    rule_version_id     uuid NOT NULL REFERENCES rule_versions(id) ON DELETE RESTRICT,
    assigned_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (experiment_key, viewer_session_id)
);

-- 已发布规则的关键配置不可原地修改；状态可正常 retired。
CREATE OR REPLACE FUNCTION protect_published_rule() RETURNS trigger AS $$
BEGIN
    IF OLD.status = 'published' AND (
        NEW.version_key IS DISTINCT FROM OLD.version_key OR
        NEW.config_json IS DISTINCT FROM OLD.config_json OR
        NEW.config_hash IS DISTINCT FROM OLD.config_hash OR
        NEW.created_by IS DISTINCT FROM OLD.created_by OR
        NEW.published_at IS DISTINCT FROM OLD.published_at OR
        NEW.effective_at IS DISTINCT FROM OLD.effective_at
    ) THEN
        RAISE EXCEPTION 'Published rule configuration is immutable';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_protect_published_rule
BEFORE UPDATE ON rule_versions
FOR EACH ROW EXECUTE FUNCTION protect_published_rule();

-- 普通应用连接不得修改审计历史；保留策略清理由受控迁移单独处理。
CREATE OR REPLACE FUNCTION protect_audit_log() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'Audit logs are append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_protect_audit_update
BEFORE UPDATE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION protect_audit_log();

CREATE TRIGGER trg_protect_audit_delete
BEFORE DELETE ON audit_logs
FOR EACH ROW EXECUTE FUNCTION protect_audit_log();

COMMENT ON TABLE feed_items IS '推荐返回结果与决策摘要；公开 API 不暴露内部风控因子。';
COMMENT ON TABLE impression_events IS '客户端展示候选事件；is_valid=true 才进入有效展示统计。';
COMMENT ON TABLE outbound_clicks IS '仅表示本站安全跳转请求，不代表第三方平台有效播放。';
COMMENT ON TABLE audit_logs IS '追加式管理操作日志，每日导出摘要到独立对象存储。';

COMMIT;

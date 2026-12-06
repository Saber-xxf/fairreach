ALTER TABLE users ADD COLUMN auth_version integer NOT NULL DEFAULT 0;

CREATE TABLE email_tokens (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose text NOT NULL CHECK (purpose IN ('password_reset')),
    token_hash varchar(64) NOT NULL UNIQUE CHECK (char_length(token_hash) = 64),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    created_at timestamptz NOT NULL
);
CREATE INDEX ix_email_tokens_user_purpose ON email_tokens(user_id, purpose, created_at DESC);
CREATE INDEX ix_email_tokens_expiry ON email_tokens(expires_at) WHERE used_at IS NULL;

CREATE TABLE account_deletion_requests (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    reason varchar(1000) NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','cancelled')),
    created_at timestamptz NOT NULL,
    handled_at timestamptz,
    handled_by uuid REFERENCES users(id) ON DELETE RESTRICT
);
CREATE UNIQUE INDEX uq_pending_deletion_user ON account_deletion_requests(user_id) WHERE status = 'pending';
CREATE INDEX ix_deletion_requests_queue ON account_deletion_requests(status, created_at);

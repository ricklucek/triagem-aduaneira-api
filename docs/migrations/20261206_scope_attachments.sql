-- Aplicar antes de publicar a API. Não altera os dados ou versões dos escopos.
BEGIN;
CREATE TABLE IF NOT EXISTS scope_attachments (
    id UUID PRIMARY KEY,
    organization_id UUID NOT NULL REFERENCES organizations(id),
    scope_id UUID REFERENCES scopes(id) ON DELETE SET NULL,
    uploaded_by_id UUID REFERENCES users(id) ON DELETE SET NULL,
    uploaded_by_name VARCHAR(255) NOT NULL,
    original_name VARCHAR(255) NOT NULL,
    content_type VARCHAR(128) NOT NULL,
    size_bytes BIGINT NOT NULL CHECK (size_bytes > 0),
    bucket VARCHAR(255) NOT NULL,
    upload_key VARCHAR(1024) NOT NULL UNIQUE,
    object_key VARCHAR(1024) NOT NULL UNIQUE,
    generation VARCHAR(32),
    status VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'ready', 'deleted')),
    created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    expires_at TIMESTAMP WITHOUT TIME ZONE NOT NULL,
    uploaded_at TIMESTAMP WITHOUT TIME ZONE,
    deleted_at TIMESTAMP WITHOUT TIME ZONE,
    purged_at TIMESTAMP WITHOUT TIME ZONE
);
CREATE INDEX IF NOT EXISTS ix_scope_attachments_scope_status ON scope_attachments(scope_id, status);
CREATE INDEX IF NOT EXISTS ix_scope_attachments_cleanup ON scope_attachments(status, expires_at, purged_at);
COMMIT;

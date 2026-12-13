-- Aplicar antes de publicar a API. Não altera escopos, clientes ou usuários existentes.
BEGIN;
CREATE TABLE IF NOT EXISTS directory_preferences (
    organization_id UUID NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(32) NOT NULL,
    area VARCHAR(16) NOT NULL CHECK (area IN ('scopes', 'mine', 'clients')),
    settings JSON NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (organization_id, user_id, role, area)
);
REVOKE ALL ON TABLE directory_preferences FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'triagem_app') THEN
        GRANT SELECT, INSERT, UPDATE ON TABLE directory_preferences TO triagem_app;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN
        REVOKE ALL ON TABLE directory_preferences FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN
        REVOKE ALL ON TABLE directory_preferences FROM authenticated;
    END IF;
END $$;
COMMIT;

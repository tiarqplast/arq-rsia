-- Integração da Agenda de Entrevistas com o Outlook (Microsoft Graph).
-- Aplicar uma única vez em bases existentes, com backup (pg_dump) antes.
BEGIN;

ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_status VARCHAR NOT NULL DEFAULT 'nao_enviado';
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_event_id VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_organizador VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_participantes TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_link_teams VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_erro TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS outlook_sincronizado_em TIMESTAMP;

COMMIT;

-- Parecer padronizado da entrevista gerado pela IAAP (MELHORIAS item 61).
-- O status serve também como fila persistente do trabalhador da API.
BEGIN;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_iaap TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_anotacoes TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_status VARCHAR NOT NULL DEFAULT 'nao_gerado';
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_erro TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_solicitado_por VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_gerado_em TIMESTAMP;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_modo_llm VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_provedor VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS parecer_modelo VARCHAR;
CREATE INDEX IF NOT EXISTS ix_entrevistas_parecer_status ON entrevistas (parecer_status);
COMMIT;

-- Roteiro de entrevista gerado pela IAAP (MELHORIAS item 60). O roteiro é
-- guardado por entrevista; roteiro_status também serve de fila para o
-- trabalhador da API. Entrevistas existentes ficam como "nao_gerado".
BEGIN;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_iaap TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_status VARCHAR NOT NULL DEFAULT 'nao_gerado';
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_erro TEXT;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_solicitado_por VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_gerado_em TIMESTAMP;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_modo_llm VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_provedor VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_modelo VARCHAR;
ALTER TABLE entrevistas ADD COLUMN IF NOT EXISTS roteiro_analise_em TIMESTAMP;
CREATE INDEX IF NOT EXISTS ix_entrevistas_roteiro_status ON entrevistas (roteiro_status);
COMMIT;

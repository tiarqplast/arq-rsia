-- Hash do código que monta o prompt de cada execução da IAAP
-- (llm_gateway.hash_prompt), para comparar a qualidade antes e depois de uma
-- mudança de prompt. Execuções anteriores ficam com NULL.
BEGIN;
ALTER TABLE execucoes_llm ADD COLUMN IF NOT EXISTS prompt_hash VARCHAR(12);
CREATE INDEX IF NOT EXISTS ix_execucoes_llm_prompt_hash ON execucoes_llm (prompt_hash);
COMMIT;

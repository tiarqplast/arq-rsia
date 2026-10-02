BEGIN;

CREATE TABLE IF NOT EXISTS alertas (
    id SERIAL PRIMARY KEY,
    tipo VARCHAR NOT NULL,
    titulo VARCHAR NOT NULL,
    mensagem TEXT NOT NULL,
    candidato_id INTEGER REFERENCES candidatos(id) ON DELETE SET NULL,
    dados TEXT,
    chave VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'pendente',
    criado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
    resolvido_em TIMESTAMP WITHOUT TIME ZONE,
    resolvido_por VARCHAR
);
-- Tabela criada antes da coluna chave (produção em 02/10/2026).
ALTER TABLE alertas ADD COLUMN IF NOT EXISTS chave VARCHAR;
CREATE INDEX IF NOT EXISTS ix_alertas_id ON alertas (id);
CREATE INDEX IF NOT EXISTS ix_alertas_chave ON alertas (chave);
CREATE INDEX IF NOT EXISTS ix_alertas_tipo ON alertas (tipo);
CREATE INDEX IF NOT EXISTS ix_alertas_candidato_id ON alertas (candidato_id);
CREATE INDEX IF NOT EXISTS ix_alertas_status ON alertas (status);
CREATE INDEX IF NOT EXISTS ix_alertas_criado_em ON alertas (criado_em);

COMMIT;

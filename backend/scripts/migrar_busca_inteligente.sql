BEGIN;

ALTER TABLE candidatos
    ADD COLUMN IF NOT EXISTS curriculo_texto TEXT,
    ADD COLUMN IF NOT EXISTS perfil_indexado_em TIMESTAMP WITHOUT TIME ZONE;

CREATE TABLE IF NOT EXISTS candidato_experiencias (
    id SERIAL PRIMARY KEY,
    candidato_id INTEGER NOT NULL REFERENCES candidatos(id) ON DELETE CASCADE,
    empresa VARCHAR NOT NULL,
    empresa_normalizada VARCHAR NOT NULL,
    cargo VARCHAR,
    cidade VARCHAR,
    inicio VARCHAR,
    fim VARCHAR,
    ordem INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_candidato_experiencias_id ON candidato_experiencias (id);
CREATE INDEX IF NOT EXISTS ix_candidato_experiencias_candidato_id ON candidato_experiencias (candidato_id);
CREATE INDEX IF NOT EXISTS ix_candidato_experiencias_empresa_normalizada ON candidato_experiencias (empresa_normalizada);

COMMIT;

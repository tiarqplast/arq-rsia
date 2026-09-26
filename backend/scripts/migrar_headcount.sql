CREATE TABLE IF NOT EXISTS headcount_organogramas (
    id SERIAL PRIMARY KEY,
    nome VARCHAR NOT NULL,
    unidade VARCHAR NOT NULL DEFAULT 'TODAS',
    descricao TEXT,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_headcount_organogramas_unidade ON headcount_organogramas (unidade);

CREATE TABLE IF NOT EXISTS headcount_nos (
    id SERIAL PRIMARY KEY,
    organograma_id INTEGER NOT NULL REFERENCES headcount_organogramas(id) ON DELETE CASCADE,
    parent_id INTEGER REFERENCES headcount_nos(id) ON DELETE SET NULL,
    tipo VARCHAR NOT NULL,
    nome VARCHAR NOT NULL,
    email VARCHAR,
    matricula VARCHAR,
    observacoes TEXT,
    cor VARCHAR NOT NULL DEFAULT 'branco',
    posicao_x DOUBLE PRECISION NOT NULL DEFAULT 40,
    posicao_y DOUBLE PRECISION NOT NULL DEFAULT 40,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMP
);
ALTER TABLE headcount_nos ADD COLUMN IF NOT EXISTS cor VARCHAR NOT NULL DEFAULT 'branco';
CREATE INDEX IF NOT EXISTS ix_headcount_nos_organograma_id ON headcount_nos (organograma_id);
CREATE INDEX IF NOT EXISTS ix_headcount_nos_parent_id ON headcount_nos (parent_id);
CREATE INDEX IF NOT EXISTS ix_headcount_nos_tipo ON headcount_nos (tipo);
CREATE INDEX IF NOT EXISTS ix_headcount_nos_nome ON headcount_nos (nome);
CREATE INDEX IF NOT EXISTS ix_headcount_nos_email ON headcount_nos (email);
CREATE INDEX IF NOT EXISTS ix_headcount_nos_matricula ON headcount_nos (matricula);

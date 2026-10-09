-- Talent IAAP: histórico de buscas externas (custo, critérios e perfis
-- encontrados, expurgados após TALENT_RETENCAO_DIAS) e LinkedIn do
-- candidato para reconhecer quem já está no Banco de Talentos.
BEGIN;
ALTER TABLE candidatos ADD COLUMN IF NOT EXISTS linkedin_url VARCHAR;
CREATE INDEX IF NOT EXISTS ix_candidatos_linkedin_url ON candidatos (linkedin_url);
CREATE TABLE IF NOT EXISTS talent_buscas (
    id SERIAL PRIMARY KEY,
    recrutador_id INTEGER REFERENCES recrutadores(id),
    recrutador_nome VARCHAR,
    consulta TEXT,
    filtros TEXT NOT NULL,
    descricao_usada TEXT NOT NULL,
    fontes VARCHAR NOT NULL,
    resultados TEXT,
    total_perfis INTEGER NOT NULL DEFAULT 0,
    custo_micro INTEGER NOT NULL DEFAULT 0,
    chamadas INTEGER NOT NULL DEFAULT 0,
    pagina_icypeas TEXT,
    total_estimado_icypeas INTEGER,
    resultados_expurgados_em TIMESTAMP,
    criado_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    atualizado_em TIMESTAMP NOT NULL DEFAULT (now() AT TIME ZONE 'utc')
);
CREATE INDEX IF NOT EXISTS ix_talent_buscas_id ON talent_buscas (id);
CREATE INDEX IF NOT EXISTS ix_talent_buscas_recrutador_id ON talent_buscas (recrutador_id);
CREATE INDEX IF NOT EXISTS ix_talent_buscas_criado_em ON talent_buscas (criado_em);
-- Perfil externo importado pela Talent IAAP pode não ter e-mail até o
-- primeiro contato (continua único quando preenchido).
ALTER TABLE candidatos ALTER COLUMN email DROP NOT NULL;
COMMIT;

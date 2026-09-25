-- Execute no PostgreSQL antes de publicar esta versão. Faça backup primeiro.
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS peso_indispensaveis DOUBLE PRECISION NOT NULL DEFAULT 40;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS peso_desejaveis DOUBLE PRECISION NOT NULL DEFAULT 20;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS peso_formacao DOUBLE PRECISION NOT NULL DEFAULT 15;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS peso_experiencia DOUBLE PRECISION NOT NULL DEFAULT 15;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS peso_localizacao DOUBLE PRECISION NOT NULL DEFAULT 10;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS nota_minima_iaap INTEGER NOT NULL DEFAULT 55;
ALTER TABLE perfis_vaga ADD COLUMN IF NOT EXISTS requisitos_eliminatorios TEXT;

ALTER TABLE vagas ADD COLUMN IF NOT EXISTS peso_indispensaveis DOUBLE PRECISION NOT NULL DEFAULT 40;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS peso_desejaveis DOUBLE PRECISION NOT NULL DEFAULT 20;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS peso_formacao DOUBLE PRECISION NOT NULL DEFAULT 15;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS peso_experiencia DOUBLE PRECISION NOT NULL DEFAULT 15;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS peso_localizacao DOUBLE PRECISION NOT NULL DEFAULT 10;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS nota_minima_iaap INTEGER NOT NULL DEFAULT 55;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS pesos_iaap_personalizados BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS requisitos_eliminatorios TEXT;
ALTER TABLE vagas ADD COLUMN IF NOT EXISTS avaliacao_iaap_versao INTEGER NOT NULL DEFAULT 1;

ALTER TABLE candidaturas ADD COLUMN IF NOT EXISTS analise_aderencia_configuracao TEXT;
ALTER TABLE candidaturas ADD COLUMN IF NOT EXISTS analise_aderencia_versao INTEGER;

ALTER TABLE sugestoes_vagas_iaap ADD COLUMN IF NOT EXISTS criterios_pontuacoes TEXT;
ALTER TABLE sugestoes_vagas_iaap ADD COLUMN IF NOT EXISTS configuracao_pesos TEXT;
ALTER TABLE sugestoes_vagas_iaap ADD COLUMN IF NOT EXISTS avaliacao_versao INTEGER;
ALTER TABLE sugestoes_vagas_iaap ADD COLUMN IF NOT EXISTS elegivel BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE sugestoes_vagas_iaap ADD COLUMN IF NOT EXISTS motivos_eliminacao TEXT;

CREATE TABLE IF NOT EXISTS analises_compatibilidade_historico (
    id SERIAL PRIMARY KEY,
    candidato_id INTEGER NOT NULL REFERENCES candidatos(id),
    vaga_id INTEGER NOT NULL REFERENCES vagas(id),
    candidatura_id INTEGER REFERENCES candidaturas(id),
    origem VARCHAR NOT NULL,
    configuracao TEXT NOT NULL,
    criterios_pontuacoes TEXT NOT NULL,
    pontuacao INTEGER NOT NULL,
    elegivel BOOLEAN NOT NULL,
    veredito VARCHAR,
    detalhes TEXT,
    criado_em TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_analises_compatibilidade_historico_candidato_id ON analises_compatibilidade_historico (candidato_id);
CREATE INDEX IF NOT EXISTS ix_analises_compatibilidade_historico_vaga_id ON analises_compatibilidade_historico (vaga_id);
CREATE INDEX IF NOT EXISTS ix_analises_compatibilidade_historico_candidatura_id ON analises_compatibilidade_historico (candidatura_id);
CREATE INDEX IF NOT EXISTS ix_analises_compatibilidade_historico_origem ON analises_compatibilidade_historico (origem);
CREATE INDEX IF NOT EXISTS ix_analises_compatibilidade_historico_criado_em ON analises_compatibilidade_historico (criado_em);

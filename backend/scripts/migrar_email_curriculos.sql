BEGIN;

ALTER TABLE candidatos
    ADD COLUMN IF NOT EXISTS origem VARCHAR,
    ADD COLUMN IF NOT EXISTS revisao_pendente BOOLEAN NOT NULL DEFAULT FALSE;

CREATE TABLE IF NOT EXISTS email_importacoes (
    id SERIAL PRIMARY KEY,
    message_id VARCHAR NOT NULL,
    recebido_em TIMESTAMP WITHOUT TIME ZONE,
    remetente VARCHAR,
    assunto VARCHAR,
    anexo_nome VARCHAR NOT NULL DEFAULT '',
    status VARCHAR NOT NULL,
    candidato_id INTEGER REFERENCES candidatos(id) ON DELETE SET NULL,
    erro TEXT,
    tentativas INTEGER NOT NULL DEFAULT 1,
    processado_em TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT now(),
    CONSTRAINT uq_email_importacao_mensagem_anexo UNIQUE (message_id, anexo_nome)
);
CREATE INDEX IF NOT EXISTS ix_email_importacoes_id ON email_importacoes (id);
CREATE INDEX IF NOT EXISTS ix_email_importacoes_message_id ON email_importacoes (message_id);
CREATE INDEX IF NOT EXISTS ix_email_importacoes_candidato_id ON email_importacoes (candidato_id);

COMMIT;

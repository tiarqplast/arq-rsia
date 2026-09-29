BEGIN;

ALTER TABLE candidaturas
    ADD COLUMN IF NOT EXISTS tipo_reprovacao VARCHAR;

COMMIT;

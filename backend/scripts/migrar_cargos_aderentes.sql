BEGIN;

ALTER TABLE candidatos
    ADD COLUMN IF NOT EXISTS cargos_aderentes TEXT;

COMMIT;

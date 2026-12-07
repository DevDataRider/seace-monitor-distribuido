-- Reemplaza seace_vistos.json: el UNIQUE sobre id_contrato es la idempotencia real del sistema.
CREATE TABLE IF NOT EXISTS contrataciones (
    id_contrato  TEXT PRIMARY KEY,
    descripcion  TEXT,
    entidad      TEXT,
    estado       TEXT,
    cotizar      BOOLEAN,
    etapas       JSONB,
    documentos   JSONB,
    ts           TIMESTAMPTZ,
    creado_en    TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Reemplaza seace_vistos.json: el UNIQUE sobre id_contrato es la idempotencia real del sistema.
CREATE TABLE IF NOT EXISTS contrataciones (
    id_contrato  TEXT PRIMARY KEY,
    descripcion  TEXT,
    entidad      TEXT,
    tipo         TEXT,      -- Obra/Servicio/...: columna del correo resumen
    estado       TEXT,
    cierre       TEXT,      -- fecha de cierre de cotizacion tal como la da SEACE
    cotizar      BOOLEAN,
    etapas       JSONB,
    documentos   JSONB,
    ts           TIMESTAMPTZ,
    -- false hasta que el servicio 'resumen' envia el correo; solo pasa a true DESPUES de enviar bien
    notificado   BOOLEAN NOT NULL DEFAULT FALSE,
    creado_en    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS contrataciones_pendientes ON contrataciones (creado_en) WHERE NOT notificado;

-- Una sola fila: cuando se envio (o se reviso) el ultimo resumen. Sobrevive a que la PC este apagada.
-- Parte de now(): una BD nueva no considera "vencidos" los horarios anteriores a su creacion.
CREATE TABLE IF NOT EXISTS resumen_estado (
    id            INT PRIMARY KEY CHECK (id = 1),
    ultimo_envio  TIMESTAMPTZ NOT NULL
);
INSERT INTO resumen_estado VALUES (1, now()) ON CONFLICT DO NOTHING;

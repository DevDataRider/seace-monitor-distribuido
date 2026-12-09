import json
import time
import logging

import psycopg2

logging.basicConfig(level=logging.INFO, format="%(asctime)s [db] %(message)s")
log = logging.getLogger("db")


def abrir(cfg, autocommit=True):
    """Un solo intento de conexion (la API lo usa por peticion: debe fallar rapido)."""
    conexion = psycopg2.connect(
        host=cfg.postgres_host, port=cfg.postgres_port,
        dbname=cfg.postgres_db, user=cfg.postgres_user,
        password=cfg.postgres_password, connect_timeout=5,
    )
    conexion.autocommit = autocommit
    return conexion


def conectar(cfg, autocommit=True):
    """Conecta a Postgres con backoff exponencial (misma razon que mq.conectar).
    El notificador pide autocommit=False para decidir el commit tras enviar el correo."""
    intento = 0
    while True:
        try:
            conexion = abrir(cfg, autocommit)
            log.info("Conectado a Postgres")
            return conexion
        except Exception as e:
            intento += 1
            espera = min(2 ** intento, 60)
            log.warning(f"Postgres no disponible ({e}); reintento en {espera}s")
            time.sleep(espera)


def insertar_contratacion(conexion, mensaje: dict) -> bool:
    """INSERT ... ON CONFLICT DO NOTHING: reemplaza seace_vistos.json.
    Devuelve True solo si se inserto una fila NUEVA, para que el notificador
    sepa si debe enviar correo (no se notifica dos veces la misma contratacion)."""
    sql = """
        INSERT INTO contrataciones
            (id_contrato, descripcion, entidad, estado, cotizar, etapas, documentos, ts)
        VALUES (%(id_contrato)s, %(descripcion)s, %(entidad)s, %(estado)s,
                %(cotizar)s, %(etapas)s, %(documentos)s, %(ts)s)
        ON CONFLICT (id_contrato) DO NOTHING
        RETURNING id_contrato;
    """
    datos = {
        **mensaje,
        "etapas": json.dumps(mensaje.get("etapas", [])),
        "documentos": json.dumps(mensaje.get("documentos", [])),
    }
    with conexion.cursor() as cur:
        cur.execute(sql, datos)
        return cur.fetchone() is not None

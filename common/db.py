import json
import time
import logging

import psycopg2
from psycopg2.extras import RealDictCursor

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
    Devuelve True solo si se inserto una fila NUEVA (queda con notificado=false:
    el correo lo envia el servicio 'resumen', no el notificador)."""
    sql = """
        INSERT INTO contrataciones
            (id_contrato, descripcion, entidad, tipo, estado, cierre, cotizar, etapas, documentos, ts)
        VALUES (%(id_contrato)s, %(descripcion)s, %(entidad)s, %(tipo)s, %(estado)s, %(cierre)s,
                %(cotizar)s, %(etapas)s, %(documentos)s, %(ts)s)
        ON CONFLICT (id_contrato) DO NOTHING
        RETURNING id_contrato;
    """
    datos = {
        "tipo": "", "cierre": "",  # mensajes sin estos campos (p. ej. lotes de prueba) igual se guardan
        **mensaje,
        "etapas": json.dumps(mensaje.get("etapas", [])),
        "documentos": json.dumps(mensaje.get("documentos", [])),
    }
    with conexion.cursor() as cur:
        cur.execute(sql, datos)
        return cur.fetchone() is not None


def tomar_candado(conexion):
    """Candado de la transaccion: el ciclo automatico y 'resumen.py --ahora' no envian a la vez
    (si no, ambos leerian los mismos pendientes y saldria el correo dos veces)."""
    with conexion.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(7)")
        return cur.fetchone()[0]


def pendientes(conexion):
    """Contrataciones aun no enviadas por correo; FOR UPDATE las bloquea hasta el commit."""
    with conexion.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SELECT * FROM contrataciones WHERE NOT notificado "
                    "ORDER BY creado_en, id_contrato FOR UPDATE")
        return cur.fetchall()


def marcar_notificados(conexion, ids):
    with conexion.cursor() as cur:
        cur.execute("UPDATE contrataciones SET notificado = TRUE WHERE id_contrato = ANY(%s)", (ids,))


def ultimo_envio(conexion):
    with conexion.cursor() as cur:
        cur.execute("SELECT ultimo_envio FROM resumen_estado WHERE id = 1")
        return cur.fetchone()[0]


def registrar_envio(conexion):
    with conexion.cursor() as cur:
        cur.execute("UPDATE resumen_estado SET ultimo_envio = clock_timestamp() WHERE id = 1")

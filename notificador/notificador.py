import time
import logging

import pika.exceptions

from common.config import cfg
from common import db
from common.mq import conectar, declarar_cola, consumir

logging.basicConfig(level=logging.INFO, format="%(asctime)s [notificador] %(message)s")
log = logging.getLogger("notificador")


def main():
    pg = None
    while True:
        try:
            conexion, canal = conectar(cfg, heartbeat=cfg.mq_heartbeat)
            declarar_cola(canal, cfg.cola_filtradas)

            def procesar(msg, intento):
                """Orden: INSERT (notificado=false) -> COMMIT -> ACK (lo hace consumir()).
                Ya no se envia correo aqui: el servicio 'resumen' junta los pendientes en UN
                solo correo. Si muere entre COMMIT y ACK, el mensaje vuelve y ON CONFLICT lo ignora."""
                nonlocal pg
                if pg is None or pg.closed:
                    pg = db.conectar(cfg, autocommit=False)
                try:
                    if not db.insertar_contratacion(pg, msg):
                        log.info(f"{msg['id_contrato']} ya existia: ignorado (idempotencia)")
                    pg.commit()
                except Exception:
                    if not pg.closed:
                        pg.rollback()
                    raise
                return True

            log.info(f"Esperando mensajes en '{cfg.cola_filtradas}'")
            consumir(canal, cfg.cola_filtradas, procesar)
        except pika.exceptions.AMQPError as e:
            log.error(f"Conexion con RabbitMQ perdida ({e}); reconectando")
            time.sleep(2)


if __name__ == "__main__":
    main()

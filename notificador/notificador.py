import time
import logging

import pika.exceptions

from common.config import cfg
from common import db
from common.mq import conectar, declarar_cola, consumir
from correo import enviar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [notificador] %(message)s")
log = logging.getLogger("notificador")


def main():
    pg = None
    while True:
        try:
            conexion, canal = conectar(cfg, heartbeat=cfg.mq_heartbeat)
            declarar_cola(canal, cfg.cola_filtradas)

            def procesar(msg, intento):
                """Orden: INSERT (sin commit) -> correo -> COMMIT -> ACK (lo hace consumir()).
                Si el correo falla, el rollback deshace la fila y el reintento volvera a
                insertar y a enviar: el correo no se pierde. Si el proceso muere tras el
                correo y antes del commit, el correo puede repetirse (al menos una vez)."""
                nonlocal pg
                if pg is None or pg.closed:
                    pg = db.conectar(cfg, autocommit=False)
                try:
                    if db.insertar_contratacion(pg, msg):
                        enviar(msg)
                    else:
                        log.info(f"{msg['id_contrato']} ya existia: sin correo (idempotencia)")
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

import sys
import time
import logging
from datetime import datetime, timezone

from common.config import cfg
from common import db
from common.horario import horario_vencido, parsear_horas
from correo import enviar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [resumen] %(message)s")
log = logging.getLogger("resumen")


def enviar_pendientes(pg):
    """Un solo correo con todo lo pendiente. Devuelve cuantas contrataciones envio.
    notificado=true y ultimo_envio se guardan en la MISMA transaccion y solo si enviar() no fallo:
    si el SMTP falla, el rollback deja los pendientes intactos para el siguiente intento.
    Peor caso: el correo sale y el COMMIT falla -> se repite (al menos una vez, nunca se pierde)."""
    try:
        if not db.tomar_candado(pg):
            log.info("Otro envio del resumen esta en curso: se omite")
            pg.rollback()
            return 0
        filas = db.pendientes(pg)
        if filas:
            enviar(filas)
            db.marcar_notificados(pg, [f["id_contrato"] for f in filas])
        # tambien sin pendientes: si no, una contratacion que llegue a las 10:00 saldria de inmediato
        # (por el horario de las 8:00 "no consumido") en vez de esperar al horario de las 16:00
        db.registrar_envio(pg)
        pg.commit()
        return len(filas)
    except Exception:
        if not pg.closed:
            pg.rollback()
        raise


def main():
    horas = parsear_horas(cfg.resumen_horas)
    pg = db.conectar(cfg, autocommit=False)
    if "--ahora" in sys.argv:  # disparo manual (demo): ignora el horario
        try:
            n = enviar_pendientes(pg)
        except Exception as e:
            log.error(f"No se pudo enviar el resumen: {e}")
            sys.exit(1)
        log.info(f"Resumen manual: {n} contrataciones enviadas" if n else "Sin pendientes: no se envia nada")
        return
    log.info(f"Revisando cada {cfg.resumen_chequeo} s; horarios (hora de Lima): {cfg.resumen_horas}")
    while True:
        try:
            if pg.closed:
                pg = db.conectar(cfg, autocommit=False)
            ultimo = db.ultimo_envio(pg)
            pg.rollback()  # cierra la transaccion de lectura
            if horario_vencido(ultimo, datetime.now(timezone.utc), horas):
                n = enviar_pendientes(pg)
                log.info(f"Horario vencido: {n} contrataciones enviadas" if n else "Horario vencido sin pendientes")
        except Exception as e:
            # SMTP caido o Postgres reiniciando: se registra y se reintenta en el siguiente ciclo
            log.error(f"Fallo en el ciclo del resumen (se reintenta): {e}")
        time.sleep(cfg.resumen_chequeo)


if __name__ == "__main__":
    main()

import json
import time
import logging

import pika.exceptions

from common.config import cfg
from common.mq import conectar, declarar_cola, publicar, consumir
from common.seace import obtener_detalle, obtener_documentos

logging.basicConfig(level=logging.INFO, format="%(asctime)s [filtro] %(message)s")
log = logging.getLogger("filtro")

# Copia de FILTROS de referencia/config.py (sin el correo personal, que no aplica aqui)
PALABRAS_CLAVE = [
    "metalic", "estructura", "acero", "mantenimiento", "consultoria", "consultoría",
    "contratista", "obra", "instalacion", "instalación", "techado", "cobertura",
    "soldadura", "fierro", "construccion", "construcción", "refaccion", "refacción",
    "remodelacion", "remodelación",
]
ESTADOS = ["Vigente"]


def motivo_descarte(msg):
    """Devuelve por que no pasa el filtro, o None si pasa."""
    desc = msg["descripcion"].lower()
    if not any(p in desc for p in PALABRAS_CLAVE):
        return "sin palabra clave"
    if not any(e.lower() in msg["estado"].lower() for e in ESTADOS):
        return f"estado '{msg['estado']}'"
    if not msg["cotizar"]:
        return "no cotizable"
    return None


def cargar_demo():
    """Detalle de muestra indexado por id: en demo no se llama a SEACE."""
    with open("datos_demo/contrataciones.json", encoding="utf-8") as f:
        return {str(r["idContrato"]): r for r in json.load(f)}


DEMO = cargar_demo() if cfg.modo_demo else {}


def enriquecer(msg):
    idc = msg["id_contrato"]
    if cfg.modo_demo:
        time.sleep(cfg.filtro_pausa_demo)  # simula el costo de las llamadas HTTP
        muestra = DEMO.get(idc, {})
        msg["etapas"] = muestra.get("_etapas", [])
        msg["documentos"] = muestra.get("_documentos", [])
    else:
        msg["etapas"] = obtener_detalle(idc)
        msg["documentos"] = obtener_documentos(idc)
    return msg


def main():
    while True:
        try:
            # RABBITMQ_HEARTBEAT (60 s): mayor que lo que dura el callback (2 llamadas a SEACE de SEACE_TIMEOUT cada una);
            # pika no atiende heartbeats mientras el callback corre
            conexion, canal = conectar(cfg, heartbeat=cfg.mq_heartbeat)
            declarar_cola(canal, cfg.cola_nuevas)
            declarar_cola(canal, cfg.cola_filtradas)

            def procesar(msg, intento):
                # KeyError si falta un campo: la excepcion cuenta como fallo y el mensaje se reintenta
                motivo = motivo_descarte(msg)
                if motivo:
                    log.info(f"{msg['id_contrato']} descartado: {motivo}")
                    return True  # ACK: descartar no es un error
                # el ACK lo hace consumir() solo cuando esta funcion vuelve, o sea despues de publicar
                publicar(canal, cfg.cola_filtradas, enriquecer(msg))
                log.info(f"{msg['id_contrato']} publicado en '{cfg.cola_filtradas}'")
                return True

            log.info(f"Esperando mensajes en '{cfg.cola_nuevas}'")
            consumir(canal, cfg.cola_nuevas, procesar)
        except pika.exceptions.AMQPError as e:
            log.error(f"Conexion con RabbitMQ perdida ({e}); reconectando")
            time.sleep(2)


if __name__ == "__main__":
    main()

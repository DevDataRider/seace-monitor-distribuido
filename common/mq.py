import json
import time
import logging

import pika

logging.basicConfig(level=logging.INFO, format="%(asctime)s [mq] %(message)s")
log = logging.getLogger("mq")

EXCHANGE_DLX = "seace.dlx"
MAX_REINTENTOS = 3


def conectar(cfg, heartbeat=30):
    """Conecta a RabbitMQ con backoff exponencial: depends_on de Compose solo
    espera a que el contenedor arranque, no a que el broker acepte conexiones.
    Un consumidor lento (llamadas HTTP dentro del callback) pasa un heartbeat
    alto para que el broker no cierre la conexion mientras pika esta ocupado."""
    intento = 0
    while True:
        try:
            credenciales = pika.PlainCredentials(cfg.rabbitmq_user, cfg.rabbitmq_password)
            parametros = pika.ConnectionParameters(
                host=cfg.rabbitmq_host, port=cfg.rabbitmq_port,
                credentials=credenciales, heartbeat=heartbeat,
            )
            conexion = pika.BlockingConnection(parametros)
            canal = conexion.channel()
            canal.exchange_declare(exchange=EXCHANGE_DLX, exchange_type="direct", durable=True)
            log.info("Conectado a RabbitMQ")
            return conexion, canal
        except Exception as e:
            intento += 1
            espera = min(2 ** intento, 60)
            log.warning(f"RabbitMQ no disponible ({e}); reintento en {espera}s")
            time.sleep(espera)


def declarar_cola(canal, nombre):
    """Declara la cola principal (durable) y su DLQ. Un mensaje rechazado sin
    requeue cae automaticamente a '<nombre>.dlq' via el exchange DLX."""
    cola_dlq = f"{nombre}.dlq"
    canal.queue_declare(queue=cola_dlq, durable=True)
    canal.queue_bind(queue=cola_dlq, exchange=EXCHANGE_DLX, routing_key=cola_dlq)

    canal.queue_declare(
        queue=nombre, durable=True,
        arguments={
            "x-dead-letter-exchange": EXCHANGE_DLX,
            "x-dead-letter-routing-key": cola_dlq,
        },
    )


def publicar(canal, cola, mensaje: dict):
    """Publica con delivery_mode=2 (persistente) para sobrevivir un reinicio de RabbitMQ."""
    canal.basic_publish(
        exchange="",
        routing_key=cola,
        body=json.dumps(mensaje, ensure_ascii=False).encode("utf-8"),
        properties=pika.BasicProperties(delivery_mode=2, content_type="application/json"),
    )


def consumir(canal, cola, callback, prefetch=1):
    """ACK manual + prefetch bajo (reparto justo entre replicas con --scale).
    'callback(mensaje, intento)' devuelve True/False; tras MAX_REINTENTOS fallos
    el mensaje se rechaza sin requeue y termina en la DLQ."""
    canal.basic_qos(prefetch_count=prefetch)

    def _on_message(ch, method, properties, body):
        intentos_previos = (properties.headers or {}).get("x-reintentos", 0)
        try:
            ok = callback(json.loads(body), intentos_previos + 1)
        except Exception as e:
            log.error(f"Error procesando mensaje: {e}")
            ok = False

        if ok:
            ch.basic_ack(delivery_tag=method.delivery_tag)
        elif intentos_previos + 1 >= MAX_REINTENTOS:
            log.warning(f"Mensaje agoto reintentos ({MAX_REINTENTOS}), va a {cola}.dlq")
            ch.basic_nack(delivery_tag=method.delivery_tag, requeue=False)
        else:
            # se reencola a mano (no con requeue=True) para poder llevar la cuenta de intentos.
            # Primero se publica el reintento y DESPUES se hace ACK: si el proceso muere entre
            # ambos pasos el mensaje original se reentrega (peor caso: duplicado, nunca perdida).
            nuevas_props = pika.BasicProperties(
                delivery_mode=2, headers={"x-reintentos": intentos_previos + 1},
            )
            ch.basic_publish(exchange="", routing_key=cola, body=body, properties=nuevas_props)
            ch.basic_ack(delivery_tag=method.delivery_tag)

    canal.basic_consume(queue=cola, on_message_callback=_on_message)
    canal.start_consuming()

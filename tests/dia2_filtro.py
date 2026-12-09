"""Prueba del Dia 2: el filtro (2 replicas) consume 'nuevas' y publica en
'filtradas' solo lo que pasa los filtros. Todo se verifica desde fuera: API HTTP
de RabbitMQ y logs de Docker, sin tocar el codigo de los servicios."""
import json
import subprocess
import sys
import time

import requests

# De los 15 registros de datos_demo/ pasan 8 filtros. Ese 8 INCLUYE el DEMO-011
# duplicado a proposito: el filtro no deduplica (eso lo hacen el notificador y
# PostgreSQL con ON CONFLICT DO NOTHING), solo decide si un mensaje pasa o no.
PASAN_DEMO = 8
SINTETICOS = 40


def cargar_env():
    """Lee .env (o .env.example) a mano, sin librerias nuevas."""
    try:
        f = open(".env", encoding="utf-8")
    except FileNotFoundError:
        f = open(".env.example", encoding="utf-8")
    env = {}
    with f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def esperar(condicion, segundos, que):
    for _ in range(segundos // 2):
        try:
            if condicion():
                return
        except requests.exceptions.RequestException:
            pass  # la API de gestion aun no esta lista
        time.sleep(2)
    raise AssertionError(f"tiempo agotado esperando: {que}")


def logs_filtro():
    return subprocess.run(["docker", "compose", "logs", "filtro"], capture_output=True,
                          text=True, encoding="utf-8").stdout


def main():
    env = cargar_env()
    api = f"http://localhost:{env.get('RABBITMQ_MGMT_PORT', '15672')}/api"
    auth = (env.get("RABBITMQ_USER", "guest"), env.get("RABBITMQ_PASSWORD", "guest"))
    nuevas, filtradas = env.get("COLA_NUEVAS", "nuevas"), env.get("COLA_FILTRADAS", "filtradas")

    def mensajes(cola):
        r = requests.get(f"{api}/queues/%2f/{cola}", auth=auth, timeout=5)
        return r.json().get("messages", 0) if r.status_code == 200 else -1

    def publicar(cola, payload):
        for intento in range(5):  # la API de gestion puede cortar las primeras conexiones al arrancar
            try:
                r = requests.post(f"{api}/exchanges/%2f/amq.default/publish", auth=auth, timeout=5, json={
                    "routing_key": cola, "payload": payload, "payload_encoding": "string",
                    "properties": {"delivery_mode": 2}})
                break
            except requests.exceptions.ConnectionError:
                time.sleep(2)
        else:
            raise AssertionError("la API de RabbitMQ no acepta publicaciones")
        assert r.json().get("routed"), f"no se pudo publicar en '{cola}'"

    print("Levantando rabbitmq + 2 replicas de filtro...")
    subprocess.run(["docker", "compose", "up", "-d", "--build", "--scale", "filtro=2",
                    "rabbitmq", "filtro"], check=True)
    try:
        # Esperar a que AMBAS replicas esten escuchando antes de publicar nada;
        # si no, la primera en conectar podria llevarse todos los mensajes.
        esperar(lambda: logs_filtro().count("Esperando mensajes") >= 2, 120, "2 replicas conectadas")
        print("OK: ambas replicas estan conectadas.")

        # colector (15 mensajes de demo) + 40 sinteticos validos + 1 invalido
        subprocess.run(["docker", "compose", "up", "-d", "colector"], check=True)
        for i in range(SINTETICOS):
            publicar(nuevas, json.dumps({
                "id_contrato": f"SINT-{i:03d}", "descripcion": f"Mantenimiento de estructura metalica {i}",
                "entidad": "Entidad de prueba", "estado": "Vigente", "cotizar": True,
                "etapas": [], "documentos": [], "ts": "2026-01-01T00:00:00+00:00"}))
        publicar(nuevas, "esto no es JSON {")

        esperado = PASAN_DEMO + SINTETICOS
        esperar(lambda: mensajes(filtradas) >= esperado and mensajes(f"{nuevas}.dlq") >= 1,
                120, "resultados en 'filtradas' y en la DLQ")

        assert mensajes(filtradas) == esperado, (
            f"'{filtradas}' tiene {mensajes(filtradas)} mensajes, se esperaban {esperado}")
        print(f"OK: '{filtradas}' recibio {esperado} mensajes ({PASAN_DEMO} de demo + {SINTETICOS} sinteticos).")

        assert mensajes(f"{nuevas}.dlq") == 1, f"'{nuevas}.dlq' tiene {mensajes(f'{nuevas}.dlq')}, se esperaba 1"
        assert logs_filtro().count("agoto reintentos") == 1, "el invalido no se reintento 3 veces"
        print(f"OK: el mensaje invalido llego a '{nuevas}.dlq' tras 3 intentos.")

        logs = logs_filtro()
        for replica in ("filtro-1", "filtro-2"):
            n = sum(1 for l in logs.splitlines() if l.startswith(replica) and "publicado en" in l)
            assert n >= 1, f"la replica {replica} no proceso ningun mensaje"
            print(f"OK: {replica} publico {n} mensajes.")
        print("PRUEBA DIA 2: OK")
    except AssertionError as e:
        print(f"FALLO: {e}")
        sys.exit(1)
    finally:
        print("Apagando contenedores (docker compose down)...")
        subprocess.run(["docker", "compose", "down"])


if __name__ == "__main__":
    main()

"""Prueba del Dia 1: el colector debe publicar los 15 registros de
datos_demo/contrataciones.json en la cola 'nuevas'. Se verifica contra la
API HTTP de administracion de RabbitMQ (puerto 15672), sin tocar el codigo
de los servicios."""
import subprocess
import sys
import time

import requests

ESPERADO = 15


def cargar_env():
    """Lee .env (o .env.example si no existe) a mano, sin librerias nuevas."""
    ruta = ".env"
    try:
        f = open(ruta, encoding="utf-8")
    except FileNotFoundError:
        ruta = ".env.example"
        f = open(ruta, encoding="utf-8")

    env = {}
    with f:
        for linea in f:
            linea = linea.strip()
            if not linea or linea.startswith("#") or "=" not in linea:
                continue
            clave, valor = linea.split("=", 1)
            env[clave.strip()] = valor.strip()
    return env


def main():
    env = cargar_env()
    usuario = env.get("RABBITMQ_USER", "guest")
    clave = env.get("RABBITMQ_PASSWORD", "guest")
    puerto_mgmt = env.get("RABBITMQ_MGMT_PORT", "15672")
    cola = env.get("COLA_NUEVAS", "nuevas")
    url = f"http://localhost:{puerto_mgmt}/api/queues/%2f/{cola}"

    print("Levantando rabbitmq + colector (docker compose up -d --build)...")
    subprocess.run(["docker", "compose", "up", "-d", "--build", "rabbitmq", "colector"], check=True)

    try:
        print("Esperando a que el colector publique (hasta 120s)...")
        total = -1
        for _ in range(60):
            time.sleep(2)
            try:
                r = requests.get(url, auth=(usuario, clave), timeout=5)
                if r.status_code == 200:
                    total = r.json().get("messages", 0)
                    if total >= ESPERADO:
                        break
            except requests.exceptions.RequestException:
                continue  # RabbitMQ (o su API de gestion) todavia no esta lista

        try:
            assert total == ESPERADO, (
                f"la cola '{cola}' tiene {total} mensajes, se esperaban {ESPERADO}"
            )
            print(f"OK: la cola '{cola}' recibio los {ESPERADO} mensajes de demo.")
        except AssertionError as e:
            print(f"FALLO: {e}")
            # diagnostico: si vuelve a fallar, queda a la vista por que el colector no publico
            subprocess.run(["docker", "compose", "ps", "-a"])
            subprocess.run(["docker", "compose", "logs", "--tail", "20", "colector", "postgres"])
            sys.exit(1)
    finally:
        print("Apagando contenedores (docker compose down)...")
        subprocess.run(["docker", "compose", "down"], check=True)


if __name__ == "__main__":
    main()

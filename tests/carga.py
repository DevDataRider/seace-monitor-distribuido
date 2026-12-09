"""Prueba de carga/escalabilidad del filtro: 500 mensajes con 1 y con 2 replicas
(3 corridas cada una) frente a una linea base secuencial. Solo corren rabbitmq y
filtro: sin notificador ni API, para medir unicamente el filtro."""
import csv
import json
import statistics
import subprocess
import sys
import time

import requests

MENSAJES = 500
PAUSA = 0.2        # debe coincidir con FILTRO_PAUSA_DEMO de compose.yml (latencia simulada de SEACE)
REPETICIONES = 3
ESPERA = 120       # segundos para los pasos que dependen del arranque (carrera del healthcheck)
MAX_CORRIDA = 400  # tope de una corrida; la mas lenta (1 replica) deberia rondar los 100 s


def cargar_env():
    env = {}
    with open(".env", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def compose(*args):
    return subprocess.run(["docker", "compose", *args], capture_output=True, text=True, encoding="utf-8")


def esperar(condicion, que, segundos=ESPERA, pausa=2):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if condicion():
                return
        except (requests.exceptions.RequestException, ValueError):
            pass  # la API de gestion aun no esta lista
        time.sleep(pausa)
    raise AssertionError(f"tiempo agotado ({segundos}s) esperando: {que}")


def publicados():
    """Mensajes ya publicados en 'filtradas', contados en los logs del filtro (tiempo real,
    a diferencia de las estadisticas de la API de RabbitMQ, que se refrescan cada 5 s)."""
    return compose("logs", "filtro").stdout.count("publicado en")


def corrida(n, env):
    api = f"http://localhost:{env.get('RABBITMQ_MGMT_PORT', '15672')}/api"
    auth = (env["RABBITMQ_USER"], env["RABBITMQ_PASSWORD"])

    def mensajes_en(cola):
        r = requests.get(f"{api}/queues/%2f/{cola}", auth=auth, timeout=5)
        return r.json()["messages"] if r.status_code == 200 else -1

    compose("down", "-v")
    subprocess.run(["docker", "compose", "up", "-d", "--build", "--scale", f"filtro={n}",
                    "rabbitmq", "filtro"], check=True, capture_output=True)
    try:
        # Todas las replicas deben estar escuchando antes de arrancar el cronometro
        esperar(lambda: compose("logs", "filtro").stdout.count("Esperando mensajes") >= n,
                f"{n} replicas conectadas")
        esperar(lambda: requests.get(f"{api}/overview", auth=auth, timeout=5).status_code == 200,
                "API de gestion")
        sesion = requests.Session()  # conexion reutilizada: publicar por HTTP no debe dominar el tiempo
        t0 = time.perf_counter()
        for i in range(MENSAJES):
            cuerpo = json.dumps({
                "id_contrato": f"CARGA-{i:04d}", "descripcion": f"Mantenimiento de estructura metalica {i}",
                "entidad": "Entidad de prueba", "estado": "Vigente", "cotizar": True,
                "etapas": [], "documentos": [], "ts": "2026-01-01T00:00:00+00:00"})
            r = sesion.post(f"{api}/exchanges/%2f/amq.default/publish", auth=auth, timeout=10, json={
                "routing_key": env.get("COLA_NUEVAS", "nuevas"), "payload": cuerpo,
                "payload_encoding": "string", "properties": {"delivery_mode": 2}})
            assert r.json().get("routed"), "no se pudo publicar en 'nuevas'"
        esperar(lambda: publicados() >= MENSAJES, f"{MENSAJES} mensajes procesados", MAX_CORRIDA, 0.5)
        segundos = time.perf_counter() - t0

        # Verificacion final contra RabbitMQ (sus contadores tardan hasta ~5 s en actualizarse)
        esperar(lambda: mensajes_en("filtradas") == MENSAJES, f"'filtradas' con {MENSAJES}", 30)
        assert mensajes_en("nuevas") == 0 and mensajes_en("nuevas.dlq") == 0, "quedaron mensajes en nuevas/DLQ"
        return segundos
    finally:
        compose("down", "-v")


def linea_base():
    """Script secuencial original: un mensaje tras otro, cada uno con la misma pausa simulada.
    Espera de verdad (time.sleep), no multiplica: asi incluye el sobrecosto real del sleep."""
    t0 = time.perf_counter()
    for _ in range(MENSAJES):
        time.sleep(PAUSA)
    return time.perf_counter() - t0


def main():
    env = cargar_env()
    medidas = {}
    try:
        for n in (1, 2):
            medidas[n] = []
            for i in range(1, REPETICIONES + 1):
                s = corrida(n, env)
                medidas[n].append(s)
                print(f"OK: {n} replica(s), corrida {i}: {s:.2f} s ({MENSAJES / s:.2f} msg/s)", flush=True)
        base = linea_base()
        print(f"OK: linea base secuencial: {base:.2f} s ({MENSAJES / base:.2f} msg/s)", flush=True)
    except (AssertionError, subprocess.CalledProcessError) as e:
        print(f"FALLO: {e}")
        sys.exit(1)

    med = {n: statistics.median(v) for n, v in medidas.items()}
    filas = [("configuracion", "corrida", "mensajes", "segundos", "mensajes_por_segundo")]
    for n, v in medidas.items():
        filas += [(f"{n} replica(s)", i, MENSAJES, f"{s:.2f}", f"{MENSAJES / s:.2f}") for i, s in enumerate(v, 1)]
        filas.append((f"{n} replica(s)", "mediana", MENSAJES, f"{med[n]:.2f}", f"{MENSAJES / med[n]:.2f}"))
    filas.append(("linea base secuencial", 1, MENSAJES, f"{base:.2f}", f"{MENSAJES / base:.2f}"))
    with open("tests/resultados/carga.csv", "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(filas)

    def fila_md(nombre, s, ref):
        return f"| {nombre} | {s:.2f} | {MENSAJES / s:.2f} | {ref / s:.2f}x |"
    md = [f"# Prueba de carga del filtro ({MENSAJES} mensajes, pausa simulada {PAUSA} s por mensaje)", "",
          "Mediana de 3 corridas por configuracion. Mejora = tiempo de la linea base / tiempo.", "",
          "| Configuracion | Segundos | Mensajes/s | Mejora vs linea base |", "|---|---|---|---|",
          fila_md("Linea base secuencial", base, base), fila_md("Filtro, 1 replica", med[1], base),
          fila_md("Filtro, 2 replicas", med[2], base), "",
          f"2 replicas vs 1 replica: {med[1] / med[2]:.2f}x.", "", "## Corridas individuales", "",
          "| Configuracion | Corrida | Segundos | Mensajes/s |", "|---|---|---|---|"]
    md += [f"| {n} replica(s) | {i} | {s:.2f} | {MENSAJES / s:.2f} |"
           for n, v in medidas.items() for i, s in enumerate(v, 1)]
    with open("tests/resultados/carga.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    print("PRUEBA DE CARGA: OK (resultados en tests/resultados/)")


if __name__ == "__main__":
    main()

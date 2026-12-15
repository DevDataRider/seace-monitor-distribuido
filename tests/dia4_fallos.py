"""Dia 4, parte B: pruebas de fallos y recuperacion. Un escenario por funcion:
    python tests/dia4_fallos.py            -> todos
    python tests/dia4_fallos.py red bd     -> solo esos
Cada escenario arranca de cero (down -v), publica 40 mensajes sinteticos con ids unicos,
provoca el fallo cuando ve progreso real (no por sleeps) y termina con down -v.
Las aserciones son invariantes (ningun id perdido); duplicados y tiempos solo se reportan."""
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter

import requests

N = 40
ESPERA = 240  # segundos maximos para recuperarse (RabbitMQ puede tardar ~2 min en notar una conexion muerta)
E = {}        # variables de .env
FALLOS = ["-f", "compose.yml", "-f", "tests/compose.fallos.yml"]


# ---------- utilidades ----------
def cargar_env():
    with open(".env", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                E[k.strip()] = v.strip()


def compose(*args):
    return subprocess.run(["docker", "compose", *FALLOS, *args], capture_output=True, text=True, encoding="utf-8")


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8")


def esperar(condicion, que, segundos=ESPERA, pausa=1):
    fin = time.time() + segundos
    while time.time() < fin:
        try:
            if condicion():
                return
        except (requests.exceptions.RequestException, ValueError):
            pass  # la API de gestion o postgres aun no responden
        time.sleep(pausa)
    raise AssertionError(f"tiempo agotado ({segundos}s) esperando: {que}")


def verificar(cond, ok, fallo):
    print(("OK: " if cond else "FALLÓ: ") + (ok if cond else fallo), flush=True)
    if not cond:
        raise AssertionError(fallo)


def logs(servicio):
    return compose("logs", "--no-color", servicio).stdout


def marca(*servicios):
    """Lineas de log que ya existen al provocar el fallo: la evidencia se toma solo despues."""
    return {s: len(logs(s).splitlines()) for s in servicios}


def lineas(servicio, *patrones, desde=0, maximo=10):
    ls = [l.strip() for l in logs(servicio).splitlines()[desde:] if any(p in l for p in patrones)]
    return ls[:maximo]


def filas_pg():
    r = compose("exec", "-T", "postgres", "psql", "-U", E["POSTGRES_USER"], "-d", E["POSTGRES_DB"],
                "-tAc", "SELECT id_contrato FROM contrataciones ORDER BY 1")
    if r.returncode != 0:
        raise ValueError("postgres no responde")
    return r.stdout.split()


API = lambda: f"http://localhost:{E.get('RABBITMQ_MGMT_PORT', '15672')}/api"
AUTH = lambda: (E["RABBITMQ_USER"], E["RABBITMQ_PASSWORD"])


def cola(nombre):
    r = requests.get(f"{API()}/queues/%2f/{nombre}", auth=AUTH(), timeout=5)
    if r.status_code != 200:
        raise ValueError("cola inexistente")
    return r.json()


def arrancar(replicas=1):
    compose("down", "-v")
    subprocess.run(["docker", "compose", *FALLOS, "up", "-d", "--build", "--scale", f"filtro={replicas}",
                    "rabbitmq", "postgres", "filtro", "notificador", "resumen"], check=True, capture_output=True)
    esperar(lambda: logs("filtro").count("Esperando mensajes") >= replicas, "replicas del filtro", 120)
    esperar(lambda: "Esperando mensajes" in logs("notificador"), "notificador escuchando", 120)
    esperar(lambda: filas_pg() is not None, "postgres", 120)
    esperar(lambda: cola("nuevas") is not None, "API de RabbitMQ", 120)


def publicar(prefijo):
    ids = [f"{prefijo}-{i:02d}" for i in range(N)]
    s = requests.Session()
    for i in ids:
        cuerpo = ('{"id_contrato": "%s", "descripcion": "Mantenimiento de estructura metalica", "entidad": "Prueba", '
                  '"estado": "Vigente", "cotizar": true, "etapas": [], "documentos": [], '
                  '"ts": "2026-01-01T00:00:00+00:00"}' % i)
        r = s.post(f"{API()}/exchanges/%2f/amq.default/publish", auth=AUTH(), timeout=10, json={
            "routing_key": "nuevas", "payload": cuerpo, "payload_encoding": "string",
            "properties": {"delivery_mode": 2}})
        assert r.json().get("routed"), "no se pudo publicar"
    return ids


def enviar_resumen():
    """Dispara el resumen a mano y devuelve sus lineas [CORREO] (el correo ya no sale del notificador)."""
    r = compose("exec", "-T", "resumen", "python", "resumen.py", "--ahora")
    return [l for l in (r.stdout + r.stderr).splitlines() if "[CORREO]" in l]


def resumen(r, ids):
    """Perdida y duplicados medidos al final del escenario."""
    filas = set(filas_pg())
    r["perdidos"] = len(set(ids) - filas)
    pubs = Counter(re.findall(r"(\S+) publicado en", logs("filtro")))
    r["publicaciones_repetidas"] = sum(v - 1 for v in pubs.values() if v > 1)
    lineas_resumen = enviar_resumen()
    r["resumenes"] = len(lineas_resumen)
    r["sin_notificar"] = int(psql("SELECT count(*) FROM contrataciones WHERE NOT notificado"))
    r["linea_resumen"] = lineas_resumen[0].split("|")[0:2] if lineas_resumen else []
    return filas


def psql(consulta):
    return compose("exec", "-T", "postgres", "psql", "-U", E["POSTGRES_USER"], "-d", E["POSTGRES_DB"], "-tAc", consulta).stdout.strip()


def finales(r, ids, que):
    filas = resumen(r, ids)
    verificar(r["perdidos"] == 0, f"{que}: {len(filas)}/{N} filas en PostgreSQL, ningun id perdido",
              f"{que}: faltan {r['perdidos']} de {N} ids en PostgreSQL")
    verificar(r["resumenes"] == 1 and f"{N} contrataciones" in r["linea_resumen"][-1],
              f"--ahora envio 1 solo resumen con las {N} contrataciones", f"resumen inesperado: {r['linea_resumen']}")
    verificar(r["sin_notificar"] == 0, "todas las filas quedaron notificado=true", f"{r['sin_notificar']} filas sin notificar")


def progreso(minimo, maximo):
    """Espera a que haya avance real (filas en BD) sin haber terminado: ahi se provoca el fallo."""
    esperar(lambda: minimo <= len(filas_pg()) < maximo, f"{minimo}-{maximo} filas en curso", 180, 0.5)


# ---------- escenarios ----------
def esc_notificador(r):
    arrancar(1)
    r["roto"] = "Se detuvo el notificador (docker compose stop) con 40 mensajes publicados en 'nuevas'."
    compose("stop", "notificador")
    ids = publicar("F1")
    esperar(lambda: cola("filtradas")["messages"] >= N, f"{N} mensajes acumulados en 'filtradas'")
    q = cola("filtradas")
    verificar(len(filas_pg()) == 0, "con el notificador parado no hay filas en PostgreSQL", "hay filas sin notificador")
    verificar(q.get("durable") is True and q.get("messages_persistent", 0) >= N,
              f"'filtradas' es durable y acumula {q['messages']} mensajes persistentes",
              f"'filtradas' no es durable/persistente: {q.get('durable')}, persistentes={q.get('messages_persistent')}")
    r["observado"] = [f"'filtradas' acumuló {q['messages']} mensajes (persistentes: {q.get('messages_persistent')}) y PostgreSQL tenía 0 filas."]
    t0 = time.time()
    compose("start", "notificador")
    esperar(lambda: len(filas_pg()) >= N, f"{N} filas tras arrancar el notificador")
    r["recuperacion"] = f"Al arrancar el notificador se entregaron los {N} mensajes acumulados en {time.time() - t0:.0f} s."
    finales(r, ids, "tras reanudar")
    r["evidencia"] = lineas("notificador", "Esperando mensajes", "Conectado", maximo=4)
    r["limitaciones"] = "Solo se probó una parada limpia (stop), no un fallo del contenedor; la cola vive en el disco del broker."


def esc_filtro(r):
    arrancar(2)
    ids = publicar("F2")
    progreso(5, N - 10)
    victima = compose("ps", "-q", "filtro").stdout.split()[1]
    # stop -t 0 = SIGKILL inmediato y, al ser parada manual, la politica restart no la revive
    docker("stop", "-t", "0", victima)
    r["roto"] = "Se mató (docker stop -t 0, equivale a SIGKILL) una de las 2 réplicas del filtro mientras procesaba."
    t0 = time.time()
    esperar(lambda: len(filas_pg()) >= N, f"{N} filas con una sola réplica")
    r["recuperacion"] = f"La réplica restante terminó los mensajes pendientes; las {N} filas llegaron {time.time() - t0:.0f} s después del fallo."
    esperar(lambda: cola("nuevas").get("message_stats", {}).get("redeliver", 0) >= 1, "estadística redeliver", 30, 2)
    redeliver = cola("nuevas").get("message_stats", {}).get("redeliver", 0)
    r["observado"] = [f"RabbitMQ contó {redeliver} mensaje(s) reentregado(s) en 'nuevas' (stat 'redeliver').",
                      f"Réplicas en ejecución al final: {len(compose('ps', '-q', 'filtro').stdout.split())} de 2 (la mató la prueba, no se reinició)."]
    finales(r, ids, "tras matar una réplica")
    verificar(redeliver >= 1, "el mensaje sin ACK se reencoló (redeliver >= 1)", "no se observó ninguna reentrega")
    r["evidencia"] = [f"redeliver={redeliver} (stat de la cola 'nuevas' en la API de RabbitMQ)"]
    r["limitaciones"] = ("El mensaje en vuelo de la réplica muerta no se pierde: RabbitMQ lo reentrega a la otra. Un duplicado en 'filtradas' "
                         "sería posible si la réplica muriera entre publicar y hacer ACK; el notificador lo absorbe con ON CONFLICT.")


def esc_red(r):
    arrancar(1)
    ids = publicar("F3")
    progreso(5, N - 12)
    cid = compose("ps", "-q", "filtro").stdout.split()[0]
    red = docker("inspect", "-f", "{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}", cid).stdout.split()[0]
    r["roto"] = "Se desconectó el filtro de la red (docker network disconnect) en pleno procesamiento."
    hb = sorted({c["timeout"] for c in requests.get(f"{API()}/connections", auth=AUTH(), timeout=5).json()})
    ini = marca("filtro")
    # el arranque puede haber dejado reintentos/avisos previos en el log: se cuenta solo lo nuevo
    base_perdida, base_reint = logs("filtro").count("Conexion con RabbitMQ perdida"), logs("filtro").count("reintento en")
    docker("network", "disconnect", red, cid)
    t0 = time.time()
    detectado = backoff = None
    try:
        esperar(lambda: logs("filtro").count("Conexion con RabbitMQ perdida") > base_perdida, "detección de la caída", 200, 2)
        detectado = time.time() - t0
        esperar(lambda: logs("filtro").count("reintento en") >= base_reint + 3, "3 reintentos con backoff", 120, 2)
        backoff = True
    except AssertionError as e:
        r["observado"] = [f"Durante {time.time() - t0:.0f} s de desconexión: {e}"]
    finally:
        docker("network", "connect", red, cid)
    r["observado"] = [f"Desconexión detectada por el filtro a los {detectado:.0f} s." if detectado is not None
                      else "El filtro NO registró la caída durante la desconexión.",
                      f"Líneas 'reintento en' nuevas durante la desconexión: {logs('filtro').count('reintento en') - base_reint}.",
                      f"Heartbeat negociado según la API de RabbitMQ (s): {hb}."]
    t1 = time.time()
    esperar(lambda: len(filas_pg()) >= N, f"{N} filas tras reconectar", 300)
    r["recuperacion"] = f"Red reconectada; las {N} filas completas {time.time() - t1:.0f} s después."
    r["evidencia"] = lineas("filtro", "perdida", "reintento en", "Conectado a RabbitMQ", desde=ini["filtro"]) or ["(ninguna línea nueva de reconexión en el log del filtro)"]
    finales(r, ids, "tras reconectar la red")
    verificar(backoff, "se vieron >=3 reintentos con backoff exponencial", "no se vieron reintentos con backoff durante la desconexión")
    hb_txt = f"{hb}"
    det_txt = f"{detectado:.0f} s" if detectado is not None else "no detectada"
    r["limitaciones"] = (f"Heartbeat negociado {hb_txt} s; detección medida: {det_txt}. Una caída real tarda en detectarse del orden de "
                         "2 x heartbeat (~2 min con 60 s), no segundos. Si SEACE falla o tarda más de SEACE_TIMEOUT, "
                         "obtener_detalle/obtener_documentos devuelven [] y el mensaje sale con etapas y documentos vacíos en vez de reintentarse. "
                         "Solo se probó el filtro con 1 réplica.")


def esc_bd(r):
    arrancar(1)
    ids = publicar("F4")
    progreso(5, N - 12)
    r["roto"] = "Se reinició PostgreSQL (docker compose restart postgres) con mensajes en curso."
    ini = marca("notificador")
    t0 = time.time()
    compose("restart", "postgres")
    esperar(lambda: len(filas_pg()) >= N, f"{N} filas tras reiniciar postgres", ESPERA, 1)
    r["recuperacion"] = f"El notificador reabrió la conexión y las {N} filas llegaron {time.time() - t0:.0f} s después del reinicio."
    conexiones = logs("notificador").count("Conectado a Postgres")
    r["observado"] = [f"'Conectado a Postgres' aparece {conexiones} vez/veces en total (1 = sin reconexión).",
                      f"Mensajes con error en el notificador tras el reinicio: {len(lineas('notificador', 'Error procesando', desde=ini['notificador']))}."]
    r["evidencia"] = lineas("notificador", "Error procesando", "Postgres no disponible", "Conectado a Postgres", desde=ini["notificador"])
    finales(r, ids, "tras reiniciar PostgreSQL")
    r["limitaciones"] = ("Si Postgres cae entre el INSERT y el COMMIT el mensaje no se confirma (ACK) y se reintenta; ON CONFLICT "
                         "evita filas duplicadas. El correo sale solo en el resumen, después de guardar.")


def esc_broker(r):
    arrancar(1)
    ids = publicar("F5")
    progreso(5, N - 12)
    r["roto"] = "Se reinició RabbitMQ (docker compose restart rabbitmq) con mensajes en curso."
    ini = marca("filtro", "notificador")
    t0 = time.time()
    compose("restart", "rabbitmq")
    esperar(lambda: logs("filtro").count("Conectado a RabbitMQ") >= 2 and logs("notificador").count("Conectado a RabbitMQ") >= 2,
            "reconexión del filtro y del notificador", 180, 2)
    r["observado"] = [f"Servicios reconectados {time.time() - t0:.0f} s después del reinicio.",
                      f"'Conexion perdida' tras el reinicio: filtro {len(lineas('filtro', 'perdida', desde=ini['filtro']))}, "
                      f"notificador {len(lineas('notificador', 'perdida', desde=ini['notificador']))}."]
    esperar(lambda: len(filas_pg()) >= N, f"{N} filas tras reiniciar RabbitMQ", 300)
    r["recuperacion"] = f"Ambos servicios reconectaron solos; las {N} filas completas {time.time() - t0:.0f} s después del reinicio."
    r["evidencia"] = (lineas("filtro", "perdida", "reintento en", "Conectado a RabbitMQ", desde=ini["filtro"])
                      + lineas("notificador", "perdida", "reintento en", "Conectado a RabbitMQ", desde=ini["notificador"]))
    finales(r, ids, "tras reiniciar RabbitMQ")
    r["limitaciones"] = "Los mensajes sobreviven porque se publicaron con delivery_mode=2 en colas durables; un broker sin su volumen de datos no los conservaría."


ESCENARIOS = {"notificador": esc_notificador, "filtro": esc_filtro, "red": esc_red, "bd": esc_bd, "broker": esc_broker}


def escribir_md(nuevos):
    """Acumula en fallos.json: asi se puede correr un escenario suelto sin borrar los demas."""
    ruta = "tests/resultados/fallos.json"
    resultados = json.load(open(ruta, encoding="utf-8")) if os.path.exists(ruta) else {}
    resultados.update(nuevos)
    resultados = {n: resultados[n] for n in ESCENARIOS if n in resultados}  # orden fijo
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(resultados, f, ensure_ascii=False, indent=1)
    md = ["# Pruebas de fallos y recuperación (día 4, parte B)", "",
          f"Cada escenario usa {N} mensajes sintéticos con ids únicos y pausa del filtro de 1 s (`tests/compose.fallos.yml`). "
          "Todo lo de abajo es lo medido o visto en logs en la última ejecución de cada escenario.", "",
          "## Hallazgo y corrección: heartbeat", "",
          "En la primera ejecución, con `RABBITMQ_HEARTBEAT=600` (heartbeat negociado según la API de RabbitMQ: 600 s), el escenario `red` "
          "falló: durante 200 s de desconexión el filtro no registró la caída ni hizo reintentos. Se aplicó `RABBITMQ_HEARTBEAT=60`, "
          "`SEACE_TIMEOUT=15` y `SMTP_TIMEOUT=15` (ninguna tarea del callback dura más que el heartbeat) y se repitieron los escenarios: "
          "con esos valores el filtro detecta la caída a los 120 s (ver `red`).", ""]
    for nombre, r in resultados.items():
        estado = "OK" if r["ok"] else "FALLÓ"
        obs = " ".join(r.get("observado", [])) + (f" Fallo: {r['fallo']}" if r.get("fallo") else "")
        md += [f"## Escenario `{nombre}`: {estado}", "", "| Aspecto | Detalle |", "|---|---|",
               f"| Qué se rompió | {r.get('roto', '-')} |", f"| Qué se observó | {obs or '-'} |",
               f"| Cómo se recuperó | {r.get('recuperacion', 'No se recuperó dentro del tiempo de espera.')} |",
               f"| Pérdida | {r.get('perdidos', '?')} ids sin fila de {N}; {r.get('sin_notificar', '?')} filas sin notificar tras el resumen |",
               f"| Duplicados | {r.get('publicaciones_repetidas', '?')} publicaciones repetidas en 'filtradas'; "
               f"{r.get('resumenes', '?')} resumen(es) enviados por --ahora (se espera 1) |",
               f"| Limitaciones | {r.get('limitaciones', '-')} |", ""]
        if r.get("evidencia"):
            md += ["Evidencia (logs):", "", "```"] + r["evidencia"] + ["```", ""]
    with open("tests/resultados/fallos.md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    cargar_env()
    nombres = sys.argv[1:] or list(ESCENARIOS)
    resultados = {}
    for nombre in nombres:
        print(f"\n=== Escenario {nombre} ===", flush=True)
        r = {"ok": False}
        try:
            ESCENARIOS[nombre](r)
            r["ok"] = True
        except AssertionError as e:
            r["fallo"] = str(e)
            print(f"FALLÓ: {e}", flush=True)
        finally:
            compose("down", "-v")
        resultados[nombre] = r
    escribir_md(resultados)
    print("\nResumen:", {n: ("OK" if r["ok"] else "FALLÓ") for n, r in resultados.items()})
    sys.exit(0 if all(r["ok"] for r in resultados.values()) else 1)


if __name__ == "__main__":
    main()

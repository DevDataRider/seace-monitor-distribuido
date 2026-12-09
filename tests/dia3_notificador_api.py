"""Prueba del Dia 3: cadena completa colector -> filtro -> notificador -> PostgreSQL
y la API (login, JWT, contrataciones, estado). Se verifica desde fuera: psql dentro
del contenedor, logs de Docker y peticiones HTTP, sin tocar el codigo de los servicios."""
import json
import subprocess
import sys
import time

import requests

# De los 15 registros de datos_demo/, 8 pasan el filtro y llegan al notificador. Ese 8
# INCLUYE el DEMO-011 duplicado a proposito: la deduplicacion es del notificador y de
# PostgreSQL (ON CONFLICT DO NOTHING), no del filtro. Por eso quedan 7 filas unicas.
IDS_ESPERADOS = {"DEMO-001", "DEMO-003", "DEMO-006", "DEMO-008", "DEMO-010", "DEMO-011", "DEMO-012"}
ESPERA = 120  # segundos: cubre la carrera entre el healthcheck y el arranque real


def cargar_env():
    """Lee .env a mano (sin librerias nuevas)."""
    env = {}
    with open(".env", encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if linea and not linea.startswith("#") and "=" in linea:
                k, v = linea.split("=", 1)
                env[k.strip()] = v.strip()
    return env


def esperar(condicion, que):
    """Reintenta hasta ESPERA segundos; los errores de red/docker cuentan como 'aun no'."""
    fin = time.time() + ESPERA
    while time.time() < fin:
        try:
            if condicion():
                return
        except (requests.exceptions.RequestException, subprocess.SubprocessError, ValueError):
            pass
        time.sleep(2)
    raise AssertionError(f"tiempo agotado ({ESPERA}s) esperando: {que}")


def compose(*args, **kw):
    return subprocess.run(["docker", "compose", *args], capture_output=True, text=True,
                          encoding="utf-8", **kw)


def main():
    env = cargar_env()
    base = f"http://localhost:{env.get('API_PORT', '8000')}"
    usuario, clave = env["API_USUARIO"], env["API_PASSWORD"]
    db_usuario, db_nombre = env.get("POSTGRES_USER", "seace"), env.get("POSTGRES_DB", "seace")

    def ids_en_tabla():
        r = compose("exec", "-T", "postgres", "psql", "-U", db_usuario, "-d", db_nombre,
                    "-tAc", "SELECT id_contrato FROM contrataciones ORDER BY 1")
        if r.returncode != 0:
            raise ValueError("postgres aun no responde")
        return r.stdout.split()

    with open("datos_demo/contrataciones.json", encoding="utf-8") as f:
        demo = [r["idContrato"] for r in json.load(f)]
    assert len(demo) == 15 and demo.count("DEMO-011") == 2, "datos_demo/ no es el esperado"

    print("Limpiando estado previo (docker compose down -v: la tabla debe empezar vacia)...")
    compose("down", "-v")
    print("Levantando toda la cadena...")
    subprocess.run(["docker", "compose", "up", "-d", "--build", "--scale", "filtro=2"], check=True)
    try:
        # (1) filas en PostgreSQL
        esperar(lambda: len(ids_en_tabla()) >= len(IDS_ESPERADOS), "filas en PostgreSQL")
        time.sleep(5)  # margen: si el duplicado se insertara de mas, aparecería aquí
        ids = ids_en_tabla()
        assert sorted(ids) == sorted(IDS_ESPERADOS), f"filas inesperadas: {ids}"
        print(f"OK: la tabla tiene {len(ids)} filas unicas (DEMO-011 duplicado dio 1 sola fila).")

        # (2) un solo correo por contratacion
        logs = compose("logs", "notificador").stdout.splitlines()
        correos = [l for l in logs if "[CORREO]" in l]
        for id_c in IDS_ESPERADOS:
            n = sum(1 for l in correos if f"[CORREO] {id_c} " in l)
            assert n == 1, f"{id_c} tiene {n} correos en el log, se esperaba 1"
        assert len(correos) == len(IDS_ESPERADOS), f"{len(correos)} correos en total"
        assert sum("ya existia" in l for l in logs) == 1, "no se vio el duplicado descartado"
        print(f"OK: {len(correos)} correos, uno por contratacion; el duplicado no envio otro.")

        # (4) /estado (primero: es lo que indica que la API ya arranco)
        esperar(lambda: requests.get(f"{base}/estado", timeout=5).status_code == 200, "/estado 200")
        print(f"OK: /estado responde {requests.get(f'{base}/estado', timeout=5).json()}.")

        # (3) login y JWT
        mala = requests.post(f"{base}/login", json={"usuario": usuario, "password": clave + "x"}, timeout=5)
        assert mala.status_code == 401, f"login con clave incorrecta dio {mala.status_code}"
        buena = requests.post(f"{base}/login", json={"usuario": usuario, "password": clave}, timeout=5)
        assert buena.status_code == 200 and buena.json().get("access_token"), "login correcto sin token"
        token = buena.json()["access_token"]
        print("OK: /login correcto devuelve token; clave incorrecta -> 401.")

        sin = requests.get(f"{base}/contrataciones", timeout=5)
        falso = requests.get(f"{base}/contrataciones", headers={"Authorization": "Bearer falso"}, timeout=5)
        assert sin.status_code == 401 and falso.status_code == 401, (sin.status_code, falso.status_code)
        con = requests.get(f"{base}/contrataciones", headers={"Authorization": f"Bearer {token}"}, timeout=5)
        assert con.status_code == 200 and len(con.json()) == len(IDS_ESPERADOS), con.text[:200]
        pag = requests.get(f"{base}/contrataciones?limite=3", headers={"Authorization": f"Bearer {token}"}, timeout=5)
        assert len(pag.json()) == 3, "el limite no se aplico"
        print(f"OK: /contrataciones sin token o con token falso -> 401; con token -> 200 con {len(con.json())} filas.")
        print("PRUEBA DIA 3: OK")
    except AssertionError as e:
        print(f"FALLO: {e}")
        sys.exit(1)
    finally:
        print("Apagando contenedores (docker compose down -v)...")
        compose("down", "-v")


if __name__ == "__main__":
    main()

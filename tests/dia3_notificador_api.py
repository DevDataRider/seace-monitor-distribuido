"""Prueba del Dia 3: cadena completa colector -> filtro -> notificador -> PostgreSQL -> resumen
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

    def sql(consulta):
        r = compose("exec", "-T", "postgres", "psql", "-U", db_usuario, "-d", db_nombre, "-tAc", consulta)
        if r.returncode != 0:
            raise ValueError("postgres aun no responde")
        return r.stdout.strip()

    def ids_en_tabla():
        return sql("SELECT id_contrato FROM contrataciones ORDER BY 1").split()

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

        # (2) el notificador ya no envia correo: las 7 filas quedan pendientes y no hay ningun [CORREO]
        pendientes = lambda: sql("SELECT count(*) FROM contrataciones WHERE NOT notificado")
        assert pendientes() == "7", f"se esperaban 7 filas con notificado=false, hay {pendientes()}"
        for servicio in ("notificador", "resumen"):
            n = sum("[CORREO]" in l for l in compose("logs", servicio).stdout.splitlines())
            assert n == 0, f"{n} lineas [CORREO] en {servicio} antes del resumen, se esperaban 0"
        assert sum("ya existia" in l for l in compose("logs", "notificador").stdout.splitlines()) == 1, \
            "no se vio el duplicado descartado"
        print("OK: 7 filas con notificado=false, 0 correos antes del resumen; el duplicado no genero fila.")

        # (2b) disparo manual: UN solo correo con las 7; un segundo disparo no envia nada
        def ahora():
            r = compose("exec", "-T", "resumen", "python", "resumen.py", "--ahora")
            assert r.returncode == 0, f"--ahora fallo: {r.stderr[-300:]}"
            return [l for l in (r.stdout + r.stderr).splitlines() if "[CORREO]" in l]
        lineas = ahora()
        assert len(lineas) == 1 and "[CORREO] resumen | 7 contrataciones" in lineas[0], f"resumen inesperado: {lineas}"
        assert all(i in lineas[0] for i in IDS_ESPERADOS), "el resumen no lista las 7 contrataciones"
        assert pendientes() == "0" and sql("SELECT count(*) FROM contrataciones WHERE notificado") == "7", \
            "las 7 filas no quedaron notificado=true"
        assert ahora() == [], "un segundo --ahora no debia enviar nada"
        print("OK: --ahora envio 1 solo resumen con 7 contrataciones, las marco notificado=true y el segundo no envio nada.")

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

"""Prueba del Dia 5: servicio 'resumen'. Parte A sin Docker (horarios y HTML); parte B con Docker
(solo postgres + resumen): un fallo de SMTP deja los pendientes y el servicio no se cae.
    python tests/dia5_resumen.py"""
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path[:0] = [".", "resumen"]
from common.horario import LIMA, horario_vencido, parsear_horas  # noqa: E402
import correo  # noqa: E402

HORAS = parsear_horas("08:00,16:00")


def verificar(cond, ok):
    print(("OK: " if cond else "FALLÓ: ") + ok, flush=True)
    assert cond, ok


def lima(dia, h, m=0):
    return datetime(2026, 12, dia, h, m, tzinfo=LIMA)


def parte_a():
    verificar(horario_vencido(lima(14, 7), lima(14, 8, 1), HORAS), "vencido: paso el horario de las 8:00")
    verificar(not horario_vencido(lima(14, 8, 5), lima(14, 12), HORAS), "no vencido: ya se envio tras las 8:00 y falta el de las 16:00")
    verificar(horario_vencido(lima(14, 8, 5), lima(14, 16), HORAS), "vencido justo a las 16:00 (el limite cuenta)")
    verificar(not horario_vencido(lima(14, 16, 5), lima(14, 16, 5), HORAS), "no vencido: ultimo envio = ahora")
    verificar(horario_vencido(lima(14, 16, 5), lima(16, 10), HORAS), "PC apagada 2 dias: al encender hay horarios vencidos")
    verificar(horario_vencido(lima(14, 16, 5).astimezone(timezone.utc), lima(15, 8, 30).astimezone(timezone.utc), HORAS),
              "UTC se interpreta en hora de Lima (16:05 -> 8:30 del dia siguiente)")
    verificar(not horario_vencido(lima(14, 0, 30), lima(14, 7, 59), HORAS), "no vencido a las 7:59")
    filas = [{"id_contrato": f"X-{i}", "descripcion": f"Obra <{i}>", "entidad": "E", "tipo": "Obra", "estado": "Vigente",
              "cierre": "15/12/2026", "etapas": [{"nomEtapaContrato": "Convocatoria", "fecIni": "a", "fecFin": "b"}],
              "documentos": [{"idContratoArchivo": "9", "nombre": "TDR.pdf"}]} for i in range(5)]
    html = correo.construir_email(filas)
    verificar(html.count("Ver anuncio") == 5 and html.count("TDR.pdf") == 5, "el HTML tiene 5 filas con enlace y documentos")
    verificar("<b>5</b> contratacion(es) nueva(s)" in html and "Filtros aplicados" in html, "el HTML tiene encabezado, conteo y filtros")
    verificar("Obra &lt;1&gt;" in html, "el texto de las filas se escapa (sin HTML inyectado)")


def compose(*args, **entorno):
    env = {**os.environ, **entorno}
    return subprocess.run(["docker", "compose", *args], capture_output=True, text=True, encoding="utf-8", env=env)


def sql(consulta):
    r = compose("exec", "-T", "postgres", "sh", "-c", f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{consulta}"')
    return r.stdout.strip()


def esperar(cond, que, segundos=90):
    fin = time.time() + segundos
    while time.time() < fin:
        if cond():
            return
        time.sleep(2)
    raise AssertionError(f"tiempo agotado esperando: {que}")


def parte_b():
    hace_1min = (datetime.now(LIMA) - timedelta(minutes=1)).strftime("%H:%M")
    rapido = {"RESUMEN_HORAS": hace_1min, "RESUMEN_CHEQUEO_SEGUNDOS": "2"}
    compose("down", "-v")
    try:
        compose("up", "-d", "--build", "postgres")
        esperar(lambda: sql("SELECT count(*) FROM resumen_estado") == "1", "postgres con el esquema")
        sql("INSERT INTO contrataciones (id_contrato, descripcion, etapas, documentos) SELECT 'R-'||g, 'Obra', '[]', '[]' FROM generate_series(1,3) g")
        sql("UPDATE resumen_estado SET ultimo_envio = now() - interval '1 day'")  # hay un horario vencido
        # SMTP inexistente solo en esta corrida (variables de entorno, sin tocar .env)
        compose("up", "-d", "--build", "resumen", CORREO_REAL="1", SMTP_HOST="smtp.no-existe.invalid", **rapido)
        esperar(lambda: "Fallo en el ciclo del resumen" in compose("logs", "resumen").stdout, "error de SMTP en el log")
        time.sleep(5)  # varios ciclos fallidos: sigue vivo y sin marcar nada
        estado = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}} {{.RestartCount}}",
                                 compose("ps", "-q", "resumen").stdout.strip()], capture_output=True, text=True).stdout.split()
        verificar(estado == ["true", "0"], "el SMTP fallo y el servicio sigue en marcha sin reiniciarse")
        verificar(sql("SELECT count(*) FROM contrataciones WHERE NOT notificado") == "3", "los 3 pendientes siguen pendientes")
        compose("up", "-d", "resumen", CORREO_REAL="0", **rapido)  # recrea con CORREO_REAL=0
        esperar(lambda: sql("SELECT count(*) FROM contrataciones WHERE notificado") == "3", "envio automatico tras volver a CORREO_REAL=0")
        verificar("[CORREO] resumen | 3 contrataciones" in compose("logs", "resumen").stdout, "salio 1 resumen con las 3 contrataciones")
    finally:
        compose("down", "-v")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        parte_a()
        parte_b()
        print("PRUEBA DIA 5: OK")
    except AssertionError as e:
        print(f"FALLÓ: {e}")
        sys.exit(1)

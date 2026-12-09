"""Prueba rapida (sin Docker): en cada ciclo el colector debe descargar de SEACE ANTES de abrir
la conexion AMQP, y cerrarla antes de dormir. Se simulan pika, SEACE y RabbitMQ."""
import sys
import types

sys.modules.setdefault("pika", types.ModuleType("pika"))  # el host puede no tenerlo; no se usa de verdad
sys.path.insert(0, "colector")
sys.path.insert(0, ".")
import colector  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
eventos = []


class ConexionFalsa:
    def close(self):
        eventos.append("cerrar")


class CicloTerminado(Exception):
    pass


def dormir(_segundos):
    eventos.append("dormir")
    raise CicloTerminado  # corta el while True tras un ciclo


colector.recolectar = lambda: (eventos.append("descargar") or [{"idContrato": "X-1"}])
colector.conectar = lambda cfg: (eventos.append("conectar") or (ConexionFalsa(), object()))
colector.declarar_cola = lambda canal, nombre: eventos.append("declarar")
colector.publicar = lambda canal, cola, msg: eventos.append("publicar")
colector.time.sleep = dormir

try:
    colector.main()
except CicloTerminado:
    pass

esperado = ["descargar", "conectar", "declarar", "publicar", "cerrar", "dormir"]
if eventos == esperado:
    print(f"OK: orden del ciclo {' -> '.join(eventos)}")
else:
    print(f"FALLÓ: orden {eventos}, se esperaba {esperado}")
    sys.exit(1)

"""Prueba del Dia 6 (sin Docker y SIN red): el colector salta lo ya visto, el cliente de SEACE reintenta
ante 403/429 y el filtro pausa solo en modo real. Todo se simula: base de datos, requests.get y time.sleep.
    python tests/dia6_seace_mock.py"""
import os
import sys
import types

sys.stdout.reconfigure(encoding="utf-8")
# el host puede no tener pika ni psycopg2: se reemplazan por modulos vacios (no se usan de verdad)
sys.modules.setdefault("pika", types.ModuleType("pika"))
sys.modules.setdefault("pika.exceptions", types.ModuleType("pika.exceptions"))
sys.path[:0] = [".", "colector", "filtro"]
os.environ["MODO_DEMO"] = "1"

from common.config import Config  # noqa: E402
from common import seace  # noqa: E402
import colector  # noqa: E402
import filtro  # noqa: E402


def verificar(cond, ok):
    print(("OK: " if cond else "FALLÓ: ") + ok, flush=True)
    assert cond, ok


# ---------- intervalo y pausa por defecto ----------
def config_con(**env):
    previo = dict(os.environ)
    for k in ("MODO_DEMO", "COLECTOR_INTERVALO_SEGUNDOS", "SEACE_PAUSA_SEGUNDOS"):
        os.environ.pop(k, None)
    os.environ.update(env)
    try:
        return Config()
    finally:
        os.environ.clear()
        os.environ.update(previo)


verificar(config_con(MODO_DEMO="1").intervalo_colector == 300, "intervalo por defecto en demo: 300 s")
verificar(config_con(MODO_DEMO="0").intervalo_colector == 1800, "intervalo por defecto en modo real: 1800 s")
verificar(config_con(MODO_DEMO="0", COLECTOR_INTERVALO_SEGUNDOS="60").intervalo_colector == 60, "la variable de entorno manda sobre el defecto")
verificar(config_con().seace_pausa == 1.0, "SEACE_PAUSA_SEGUNDOS vale 1.0 por defecto")


# ---------- colector: solo las nuevas ----------
consultas = []


class CursorFalso:
    def __init__(self, vistos): self.vistos = vistos
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def execute(self, sql, params): consultas.append((sql, params))
    def fetchall(self): return [(i,) for i in self.vistos]


class ConexionFalsa:
    def __init__(self, vistos): self.vistos, self.cerrada = vistos, False
    def cursor(self): return CursorFalso(self.vistos)
    def close(self): self.cerrada = True


def base_falsa(abrir):
    modulo = types.ModuleType("common.db")
    modulo.abrir = abrir
    sys.modules["common.db"] = modulo
    sys.modules["common"].db = modulo


registros = [{"idContrato": f"R-{i}"} for i in range(5)]
conexiones = []
base_falsa(lambda cfg: conexiones.append(ConexionFalsa({"R-1", "R-3"})) or conexiones[-1])
nuevas = colector.solo_nuevas(registros)
verificar([r["idContrato"] for r in nuevas] == ["R-0", "R-2", "R-4"], "solo se publican las 3 contrataciones nuevas")
verificar(len(consultas) == 1 and "ANY(%s)" in consultas[0][0] and consultas[0][1] == (["R-0", "R-1", "R-2", "R-3", "R-4"],),
          "una sola consulta con ANY(%s) para todos los ids")
verificar(conexiones[0].cerrada, "la conexion a la base se cierra")


def base_caida(cfg):
    raise RuntimeError("base caida")


base_falsa(base_caida)
verificar(colector.solo_nuevas(registros) == registros, "si la base falla se publica todo igual (no se pierden datos)")

# modo demo: recolectar() no toca la base; modo real: filtra con solo_nuevas
usada = []
base_falsa(lambda cfg: usada.append(1) or ConexionFalsa(set()))
colector.obtener_demo = lambda: registros
colector.cfg.modo_demo = True
verificar(colector.recolectar() == registros and not usada, "modo demo: publica todo y no consulta la base")
colector.cfg.modo_demo = False
colector.obtener_todos_real = lambda: registros
base_falsa(lambda cfg: usada.append(1) or ConexionFalsa({"R-0"}))
verificar(len(colector.recolectar()) == 4 and usada, "modo real: recolectar() descarta las ya vistas")


# ---------- seace: reintentos ante 403/429 ----------
class Respuesta:
    def __init__(self, codigo, datos=None): self.status_code, self.datos = codigo, datos
    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")
    def json(self): return self.datos


def simular(codigos):
    llamadas, esperas = [], []
    pendientes = list(codigos)
    seace.requests.get = lambda url, **kw: llamadas.append(url) or Respuesta(pendientes.pop(0), {"uitContratoEtapaProjectionList": ["E"]})
    seace.time.sleep = esperas.append
    return llamadas, esperas


llamadas, esperas = simular([403, 403, 200])
verificar(seace.obtener_detalle("X") == ["E"] and len(llamadas) == 3 and esperas == [2, 4], "403, 403, 200: devuelve los datos tras esperar 2 y 4 s")
for codigo in (403, 429):
    llamadas, esperas = simular([codigo] * 4)
    verificar(seace.obtener_detalle("X") == [] and len(llamadas) == 4 and esperas == [2, 4, 8],
              f"{codigo} persistente: 4 intentos, esperas 2/4/8 s y devuelve [] (sin detalle, como antes)")
llamadas, esperas = simular([500])
verificar(seace.obtener_documentos("X") == [] and len(llamadas) == 1 and esperas == [], "un 500 no se reintenta")


# ---------- filtro: pausas solo en modo real ----------
filtro.obtener_detalle = lambda idc: ["E"]
filtro.obtener_documentos = lambda idc: ["D"]
for demo, esperado in ((False, [1.0, 1.0]), (True, [filtro.cfg.filtro_pausa_demo])):
    pausas = []
    filtro.time.sleep = pausas.append
    filtro.cfg.modo_demo, filtro.cfg.seace_pausa = demo, 1.0
    filtro.DEMO = {}
    filtro.enriquecer({"id_contrato": "X"})
    modo = "demo" if demo else "real"
    verificar(pausas == esperado, f"modo {modo}: pausas {pausas} (real = tras detalle y tras documentos; demo = solo la pausa simulada de siempre)")
print("PRUEBA DIA 6: OK")

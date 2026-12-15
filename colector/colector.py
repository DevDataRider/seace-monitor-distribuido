import json
import time
import logging
from datetime import datetime, timezone

import requests

from common.config import cfg
from common.mq import conectar, declarar_cola, publicar
from common.seace import HEADERS

logging.basicConfig(level=logging.INFO, format="%(asctime)s [colector] %(message)s")
log = logging.getLogger("colector")


def obtener_todos_real():
    """Misma llamada que el scraper.py original: las 100 publicaciones mas recientes."""
    params = {"anio": datetime.now().year, "palabra_clave": "", "orden": 2, "page": 1, "page_size": 100}
    try:
        r = requests.get(cfg.seace_base + cfg.seace_path, headers=HEADERS, params=params, timeout=30)
        r.raise_for_status()
        return r.json().get("data", [])
    except Exception as e:
        log.error(f"No se pudo conectar al SEACE: {e}")
        return []


def obtener_demo():
    with open("datos_demo/contrataciones.json", encoding="utf-8") as f:
        return json.load(f)


def construir_mensaje(r):
    """Normaliza un registro del SEACE al contrato de mensaje acordado para todo el pipeline."""
    return {
        "id_contrato": str(r.get("idContrato", "")),
        "descripcion": r.get("desObjetoContrato", "") or "",
        "entidad": r.get("nomEntidad", "") or "",
        "estado": r.get("nomEstadoContrato", "") or "",
        "tipo": r.get("nomObjetoContrato", "") or "",   # columnas que usa el correo resumen
        "cierre": r.get("fecFinCotizacion", "") or "",
        "cotizar": bool(r.get("cotizar", False)),
        # etapas y documentos los agrega el 'filtro' solo a lo que pasa los filtros
        "etapas": [],
        "documentos": [],
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def solo_nuevas(registros):
    """Modo real: deja solo las contrataciones que aun no estan en PostgreSQL (UNA consulta para las 100).
    Si la base falla se publica todo igual: es mejor repetir trabajo que perder datos."""
    ids = [str(r.get("idContrato", "")) for r in registros]
    try:
        from common import db  # import aqui: en modo demo no se usa la base
        conexion = db.abrir(cfg)
        try:
            with conexion.cursor() as cur:
                cur.execute("SELECT id_contrato FROM contrataciones WHERE id_contrato = ANY(%s)", (ids,))
                vistos = {fila[0] for fila in cur.fetchall()}
        finally:
            conexion.close()
    except Exception as e:
        log.error(f"No se pudo consultar PostgreSQL ({e}); se publican todas las contrataciones")
        return registros
    nuevas = [r for r, i in zip(registros, ids) if i not in vistos]
    log.info(f"{len(nuevas)} nuevas de {len(registros)} ({len(vistos)} ya vistas)")
    return nuevas


def recolectar():
    # El filtrado por palabras clave lo hace el servicio 'filtro' (etapa siguiente del pipeline);
    # el colector solo recolecta y normaliza.
    if cfg.modo_demo:
        registros = obtener_demo()
        log.info(f"[DEMO] {len(registros)} registros cargados de datos_demo/")
        return registros

    registros = obtener_todos_real()
    log.info(f"Descargados {len(registros)} registros del SEACE")
    return solo_nuevas(registros)  # el modo demo no llega aqui: su comportamiento no cambia


def main():
    # Orden: primero se descarga de SEACE (puede tardar decenas de segundos) y SOLO despues se abre
    # la conexion AMQP, se publica y se cierra. Asi la conexion nunca queda abierta durante una
    # llamada lenta ni durante time.sleep(): pika no procesa heartbeats mientras el hilo esta
    # ocupado y RabbitMQ la cerraria por "missed heartbeats".
    while True:
        try:
            registros = recolectar()
            conexion, canal = conectar(cfg)
            declarar_cola(canal, cfg.cola_nuevas)
            for r in registros:
                publicar(canal, cfg.cola_nuevas, construir_mensaje(r))
            log.info(f"Publicados {len(registros)} mensajes en '{cfg.cola_nuevas}'")
            conexion.close()
        except Exception as e:
            log.error(f"Error en ciclo de recoleccion: {e}")
        time.sleep(cfg.intervalo_colector)


if __name__ == "__main__":
    main()

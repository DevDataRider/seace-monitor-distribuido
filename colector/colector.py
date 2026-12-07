import json
import time
import logging
from datetime import datetime, timezone

import requests

from common.config import cfg
from common.mq import conectar, declarar_cola, publicar

logging.basicConfig(level=logging.INFO, format="%(asctime)s [colector] %(message)s")
log = logging.getLogger("colector")

HEADERS = {
    "Accept": "application/json",
    "Accept-Language": "es,en-US;q=0.9,en;q=0.8",
    "Referer": f"{cfg.seace_base}/buscador-publico/contrataciones",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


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


def obtener_detalle_real(id_contrato):
    url = f"{cfg.seace_base}/v1/s8uit-services/buscadorpublico/contrataciones/listar-completo"
    try:
        r = requests.get(url, headers=HEADERS, params={"id_contrato": id_contrato}, timeout=30)
        r.raise_for_status()
        return r.json().get("uitContratoEtapaProjectionList", [])
    except Exception as e:
        log.warning(f"Sin detalle de {id_contrato}: {e}")
        return []


def obtener_documentos_real(id_contrato):
    url = (f"{cfg.seace_base}/v1/s8uit-services/archivo/archivos-publico/"
           f"listar-archivos-contrato/{id_contrato}/1")
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        docs = r.json()
        return docs if isinstance(docs, list) else []
    except Exception as e:
        log.warning(f"Sin documentos de {id_contrato}: {e}")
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
        "cotizar": bool(r.get("cotizar", False)),
        "etapas": r.get("_etapas", []),
        "documentos": r.get("_documentos", []),
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def recolectar():
    # El filtrado por palabras clave lo hace el servicio 'filtro' (etapa siguiente del pipeline);
    # el colector solo recolecta y normaliza.
    if cfg.modo_demo:
        registros = obtener_demo()
        log.info(f"[DEMO] {len(registros)} registros cargados de datos_demo/")
        return registros

    registros = obtener_todos_real()
    for r in registros:
        idc = r.get("idContrato")
        r["_etapas"] = obtener_detalle_real(idc)
        r["_documentos"] = obtener_documentos_real(idc)
    log.info(f"Descargados {len(registros)} registros del SEACE")
    return registros


def main():
    # Conexion de corta duracion: se abre, publica y se cierra en cada ciclo.
    # Si se mantuviera abierta durante los minutos de time.sleep(), pika no
    # procesa el heartbeat y RabbitMQ cierra el socket por "missed heartbeats".
    while True:
        try:
            conexion, canal = conectar(cfg)
            declarar_cola(canal, cfg.cola_nuevas)
            registros = recolectar()
            for r in registros:
                publicar(canal, cfg.cola_nuevas, construir_mensaje(r))
            log.info(f"Publicados {len(registros)} mensajes en '{cfg.cola_nuevas}'")
            conexion.close()
        except Exception as e:
            log.error(f"Error en ciclo de recoleccion: {e}")
        time.sleep(cfg.intervalo_colector)


if __name__ == "__main__":
    main()

import logging

import requests

from common.config import cfg

log = logging.getLogger("seace")

HEADERS = {
    "Accept": "application/json",
    "Accept-Language": "es,en-US;q=0.9,en;q=0.8",
    "Referer": f"{cfg.seace_base}/buscador-publico/contrataciones",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
}


def obtener_detalle(id_contrato):
    """Etapas del contrato (mismo endpoint que obtener_detalle del scraper original)."""
    url = f"{cfg.seace_base}/v1/s8uit-services/buscadorpublico/contrataciones/listar-completo"
    try:
        r = requests.get(url, headers=HEADERS, params={"id_contrato": id_contrato}, timeout=cfg.seace_timeout)
        r.raise_for_status()
        return r.json().get("uitContratoEtapaProjectionList", [])
    except Exception as e:
        log.warning(f"Sin detalle de {id_contrato}: {e}")
        return []


def obtener_documentos(id_contrato):
    url = (f"{cfg.seace_base}/v1/s8uit-services/archivo/archivos-publico/"
           f"listar-archivos-contrato/{id_contrato}/1")
    try:
        r = requests.get(url, headers=HEADERS, timeout=cfg.seace_timeout)
        r.raise_for_status()
        docs = r.json()
        return docs if isinstance(docs, list) else []
    except Exception as e:
        log.warning(f"Sin documentos de {id_contrato}: {e}")
        return []

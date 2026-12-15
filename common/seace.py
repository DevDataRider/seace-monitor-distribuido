import logging
import time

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


def _pedir(url, **kw):
    """GET con reintentos SOLO ante 403 o 429 (SEACE bloquea temporalmente por exceso de consultas).
    Espera 2, 4 y 8 s entre reintentos; si sigue igual, devuelve la respuesta para que el llamador falle como antes.
    Peor caso de una llamada: 4 respuestas 403/429 lentas (~15 s cada una) + 14 s de esperas = 74 s, mas que el heartbeat (60 s)."""
    for espera in (2, 4, 8, None):
        r = requests.get(url, headers=HEADERS, timeout=cfg.seace_timeout, **kw)
        if r.status_code not in (403, 429) or espera is None:
            return r
        log.warning(f"SEACE respondio {r.status_code}; reintento en {espera}s")
        time.sleep(espera)


def obtener_detalle(id_contrato):
    """Etapas del contrato (mismo endpoint que obtener_detalle del scraper original)."""
    url = f"{cfg.seace_base}/v1/s8uit-services/buscadorpublico/contrataciones/listar-completo"
    try:
        r = _pedir(url, params={"id_contrato": id_contrato})
        r.raise_for_status()
        return r.json().get("uitContratoEtapaProjectionList", [])
    except Exception as e:
        log.warning(f"Sin detalle de {id_contrato}: {e}")
        return []


def obtener_documentos(id_contrato):
    url = (f"{cfg.seace_base}/v1/s8uit-services/archivo/archivos-publico/"
           f"listar-archivos-contrato/{id_contrato}/1")
    try:
        r = _pedir(url)
        r.raise_for_status()
        docs = r.json()
        return docs if isinstance(docs, list) else []
    except Exception as e:
        log.warning(f"Sin documentos de {id_contrato}: {e}")
        return []

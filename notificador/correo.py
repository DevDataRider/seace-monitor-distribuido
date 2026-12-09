import logging
import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

from common.config import cfg

log = logging.getLogger("correo")

URL_DESCARGA = f"{cfg.seace_base}/v1/s8uit-services/archivo/archivos-publico/descargar-archivo-contrato"
LIMA = timezone(timedelta(hours=-5))  # zona fija: evita depender de pytz/tzdata


def construir_cronograma(etapas):
    """Filas HTML del cronograma (misma logica que referencia/email_sender.py)."""
    if not etapas:
        return "<tr><td colspan='3'>Sin cronograma disponible</td></tr>"
    return "".join(
        f"<tr><td>{escape(str(e.get('nomEtapaContrato', '-')))}</td>"
        f"<td>{escape(str(e.get('fecIni', '-')))}</td><td>{escape(str(e.get('fecFin', '-')))}</td></tr>"
        for e in etapas)


def construir_documentos(docs):
    """Links HTML a los documentos adjuntos de SEACE."""
    if not docs:
        return "<p>Sin documentos adjuntos</p>"
    return " ".join(
        f"<a href=\"{URL_DESCARGA}/{escape(str(d.get('idContratoArchivo', '')))}\">"
        f"{escape(str(d.get('nombre', 'Documento')))}</a>" for d in docs)


def construir_email(msg):
    ahora = datetime.now(LIMA).strftime("%d/%m/%Y %H:%M")
    return f"""<html><body>
      <h3>Nueva contratacion SEACE ({ahora})</h3>
      <p><b>{escape(msg['descripcion'])}</b><br>{escape(msg['entidad'])} - {escape(msg['estado'])}</p>
      <p><a href="{cfg.seace_base}/buscador-publico/contrataciones/{escape(msg['id_contrato'])}">Ver anuncio</a></p>
      <table border="1" cellpadding="4"><tr><th>Etapa</th><th>Inicio</th><th>Fin</th></tr>
      {construir_cronograma(msg['etapas'])}</table>
      <p>{construir_documentos(msg['documentos'])}</p></body></html>"""


def enviar(msg):
    """En demo el 'correo' va al log (una linea por contratacion: la prueba cuenta estas lineas).
    Si el envio real falla lanza excepcion: el notificador hace rollback y el mensaje se reintenta."""
    asunto = f"SEACE: nueva contratacion {msg['id_contrato']}"
    if cfg.modo_demo:
        log.info(f"[CORREO] {msg['id_contrato']} | {asunto} | {msg['entidad']} | "
                 f"{len(msg['etapas'])} etapas, {len(msg['documentos'])} documentos")
        return
    correo = MIMEMultipart("alternative")
    correo["Subject"], correo["From"], correo["To"] = asunto, cfg.email_remitente, cfg.email_destino
    correo.attach(MIMEText(construir_email(msg), "html"))
    with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=cfg.smtp_timeout) as srv:
        srv.login(cfg.email_remitente, cfg.email_password)
        srv.sendmail(cfg.email_remitente, cfg.email_destino, correo.as_string())
    log.info(f"[CORREO] {msg['id_contrato']} enviado a {cfg.email_destino}")

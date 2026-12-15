import logging
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape as e

from common.config import cfg
from common.filtros import PALABRAS_CLAVE, TIPOS, ESTADOS, SOLO_COTIZABLES
from common.horario import LIMA

log = logging.getLogger("correo")

URL_DESCARGA = f"{cfg.seace_base}/v1/s8uit-services/archivo/archivos-publico/descargar-archivo-contrato"
# Estilos inline: los clientes de correo ignoran <style>. Diseno copiado de referencia/email_sender.py
TD = "padding:6px 12px;font-size:11px;color:#333333"
TH = "padding:10px 12px;font-size:11px;color:#555555;border-bottom:2px solid #d4e0f0;text-align:"
CELDA = "padding:10px 12px;font-size:12px;color:#222222"
TITULO = "margin:8px 0 4px;font-size:11px;font-weight:bold;color:#1a3c6e"


def cronograma(etapas):
    if not etapas:
        return f"<tr><td colspan='3' style='{TD};color:#888888'>Sin cronograma disponible</td></tr>"
    return "".join(f"<tr><td style='{TD}'>{e(str(x.get('nomEtapaContrato', '-')))}</td>"
                   f"<td style='{TD};text-align:center'>{e(str(x.get('fecIni', '-')))}</td>"
                   f"<td style='{TD};text-align:center'>{e(str(x.get('fecFin', '-')))}</td></tr>" for x in etapas)


def documentos(docs):
    if not docs:
        return "<p style='margin:4px 0;font-size:11px;color:#888888'>Sin documentos adjuntos</p>"
    return "".join(f"<a href='{URL_DESCARGA}/{e(str(d.get('idContratoArchivo', '')))}' style='display:inline-block;"
                   "margin:3px 4px 3px 0;padding:4px 10px;background-color:#f0f4fa;border:1px solid #d4e0f0;"
                   f"border-radius:4px;font-size:11px;color:#2563a8;text-decoration:none'>{e(str(d.get('nombre', 'Documento')))}</a>"
                   for d in docs)


ANCHOS = [34, 22, 9, 9, 12, 14]  # % por columna: los mismos en <colgroup> para encabezado y filas
BORDE = "border-bottom:3px solid #d4e0f0"


def fila(r):
    """Dos <tr> de la MISMA tabla: la fila de datos (6 celdas) y debajo cronograma + documentos (colspan=6)."""
    color = "#1a7a1a" if "vigente" in (r["estado"] or "").lower() else "#888888"
    enlace = f"{cfg.seace_base}/buscador-publico/contrataciones/{e(r['id_contrato'])}"
    return f"""<tr style="background-color:#ffffff">
<td width="34%" style="width:34%;{CELDA};word-wrap:break-word">{e(r['descripcion'] or '-')}</td><td width="22%" style="width:22%;{CELDA};word-wrap:break-word">{e(r['entidad'] or '-')}</td>
<td width="9%" style="width:9%;{CELDA};text-align:center">{e(r['tipo'] or '-')}</td>
<td width="9%" style="width:9%;{CELDA};text-align:center;font-weight:bold;color:{color}">{e(r['estado'] or '-')}</td>
<td width="12%" style="width:12%;{CELDA};text-align:center">{e(r['cierre'] or '-')}</td>
<td width="14%" style="width:14%;{CELDA};text-align:center;white-space:nowrap"><a href="{enlace}" style="color:#c0392b;font-weight:bold;text-decoration:none;white-space:nowrap">Ver anuncio</a></td></tr>
<tr><td colspan="6" style="padding:0 12px 10px;background-color:#f9fbff;{BORDE}"><p style="{TITULO}">Cronograma</p>
<table width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed;width:100%"><colgroup><col width="50%"><col width="25%"><col width="25%"></colgroup><tr style="background-color:#eef3fb"><th style="font-size:10px;color:#555555;text-align:left;padding:5px 12px">ETAPA</th><th style="font-size:10px;color:#555555">INICIO</th><th style="font-size:10px;color:#555555">FIN</th></tr>{cronograma(r['etapas'])}</table>
<p style="{TITULO}">Documentos adjuntos</p>{documentos(r['documentos'])}</td></tr>"""


def construir_email(filas):
    """UN solo HTML con todas las contrataciones pendientes (mismo diseno que el monolito original)."""
    ahora = datetime.now(LIMA).strftime("%d/%m/%Y %H:%M")
    cabeceras = "".join(f"<th width='{w}%' style='width:{w}%;{TH}{a}'>{t}</th>" for (t, a), w in zip([
        ("DESCRIPCION", "left"), ("ENTIDAD", "left"), ("TIPO", "center"), ("ESTADO", "center"), ("CIERRA", "center"), ("ENLACE", "center")], ANCHOS))
    colgroup = "".join(f'<col width="{a}%" style="width:{a}%">' for a in ANCHOS)
    return f"""<!DOCTYPE html><html><head><meta charset="UTF-8"></head>
<body style="margin:0;padding:0;background-color:#f0f2f5;font-family:Arial,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="padding:24px"><tr><td align="center">
<table width="960" cellpadding="0" cellspacing="0" style="background-color:#ffffff;border:1px solid #dddddd">
<tr><td style="background-color:#1a3c6e;padding:28px 32px"><h1 style="margin:0;font-size:22px;color:#ffffff">Nuevas Contrataciones SEACE</h1>
<p style="margin:8px 0 0;font-size:13px;color:#ccddee">{ahora} &middot; <b>{len(filas)}</b> contratacion(es) nueva(s) encontrada(s)</p></td></tr>
<tr><td style="background-color:#eef3fb;padding:14px 32px;border-bottom:2px solid #d4e0f0;font-size:12px;color:#444444;line-height:1.8">
<b>Filtros aplicados:</b><br>Palabras clave: <b>{e(', '.join(PALABRAS_CLAVE) or 'Todas')}</b><br>
Tipo: <b>{e(', '.join(TIPOS) or 'Todos')}</b> &middot; Estado: <b>{e(', '.join(ESTADOS) or 'Todos')}</b> &middot; Solo cotizables: <b>{'Si' if SOLO_COTIZABLES else 'No'}</b></td></tr>
<tr><td style="padding:20px 32px"><table width="100%" cellpadding="0" cellspacing="0" style="table-layout:fixed;width:100%"><colgroup>{colgroup}</colgroup><thead><tr style="background-color:#f0f4fa">{cabeceras}</tr></thead>
<tbody>{''.join(fila(r) for r in filas)}</tbody></table></td></tr>
<tr><td style="background-color:#f9f9f9;padding:16px 32px;border-top:1px solid #eeeeee;font-size:11px;color:#888888">
Fuente: <a href="{cfg.seace_base}/buscador-publico/contrataciones" style="color:#2563a8">SEACE - Buscador Publico de Contrataciones</a> &middot; Generado automaticamente</td></tr>
</table></td></tr></table></body></html>"""


def enviar(filas):
    """CORREO_REAL=0: una sola linea en el log (la prueba la cuenta). CORREO_REAL=1: SMTP.
    Si el SMTP falla lanza excepcion: quien llama NO marca nada como notificado y reintenta despues."""
    if not cfg.correo_real:
        log.info(f"[CORREO] resumen | {len(filas)} contrataciones | {','.join(r['id_contrato'] for r in filas)}")
        return
    correo = MIMEMultipart("alternative")
    correo["Subject"] = f"[SEACE] {len(filas)} contratacion(es) nueva(s) - {datetime.now(LIMA).strftime('%d/%m/%Y')}"
    correo["From"], correo["To"] = cfg.email_remitente, cfg.email_destino
    correo.attach(MIMEText(construir_email(filas), "html", "utf-8"))
    with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port, timeout=cfg.smtp_timeout) as srv:
        srv.login(cfg.email_remitente, cfg.email_password)
        srv.sendmail(cfg.email_remitente, cfg.email_destino, correo.as_string())
    log.info(f"[CORREO] resumen enviado a {cfg.email_destino} | {len(filas)} contrataciones")

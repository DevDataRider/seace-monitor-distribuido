"""Publica un lote de mensajes sinteticos validos en la cola 'nuevas' (para la demo).
Uso: python docs/publicar_lote_demo.py [cantidad]      (por defecto 200)
Usa la API HTTP de RabbitMQ, igual que las pruebas de tests/; lee .env."""
import sys

import requests

cantidad = int(sys.argv[1]) if len(sys.argv) > 1 else 200
env = {}
with open(".env", encoding="utf-8") as f:
    for linea in f:
        linea = linea.strip()
        if linea and not linea.startswith("#") and "=" in linea:
            k, v = linea.split("=", 1)
            env[k.strip()] = v.strip()

api = f"http://localhost:{env.get('RABBITMQ_MGMT_PORT', '15672')}/api"
auth = (env["RABBITMQ_USER"], env["RABBITMQ_PASSWORD"])
sesion = requests.Session()
for i in range(cantidad):
    cuerpo = ('{"id_contrato": "LOTE-%04d", "descripcion": "Mantenimiento de estructura metalica %d", '
              '"entidad": "Entidad de demostracion", "estado": "Vigente", "cotizar": true, "etapas": [], '
              '"documentos": [], "ts": "2026-01-01T00:00:00+00:00"}' % (i, i))
    r = sesion.post(f"{api}/exchanges/%2f/amq.default/publish", auth=auth, timeout=10, json={
        "routing_key": env.get("COLA_NUEVAS", "nuevas"), "payload": cuerpo,
        "payload_encoding": "string", "properties": {"delivery_mode": 2}})
    assert r.json().get("routed"), "no se pudo publicar en 'nuevas'"
print(f"Publicados {cantidad} mensajes en 'nuevas'")

import hmac
import logging
from datetime import datetime, timedelta, timezone

import jwt
import pika
from psycopg2.extras import RealDictCursor
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from common.config import cfg
from common import db

logging.basicConfig(level=logging.INFO, format="%(asctime)s [api] %(message)s")
log = logging.getLogger("api")

# Sin secreto o sin contrasena la API no arranca: asi nunca corre con credenciales vacias.
if not (cfg.jwt_secret and cfg.api_usuario and cfg.api_password):
    raise RuntimeError("Faltan JWT_SECRET, API_USUARIO o API_PASSWORD en el entorno")

app = FastAPI(title="SEACE monitor")
# auto_error=False: asi el 401 lo decidimos nosotros (por defecto FastAPI puede responder 403)
esquema = HTTPBearer(auto_error=False)


class Credenciales(BaseModel):
    usuario: str
    password: str


def usuario_actual(cred: HTTPAuthorizationCredentials = Depends(esquema)):
    """Valida firma y expiracion del JWT; cualquier problema es 401."""
    if cred is None:
        raise HTTPException(401, "Token ausente")
    try:
        return jwt.decode(cred.credentials, cfg.jwt_secret, algorithms=["HS256"])["sub"]
    except jwt.PyJWTError:
        raise HTTPException(401, "Token invalido o expirado")


@app.post("/login")
def login(c: Credenciales):
    # compare_digest: comparacion en tiempo constante (no revela cuantos caracteres coinciden)
    ok_usuario = hmac.compare_digest(c.usuario.encode(), cfg.api_usuario.encode())
    ok_clave = hmac.compare_digest(c.password.encode(), cfg.api_password.encode())
    if not (ok_usuario and ok_clave):
        log.warning("Login fallido")
        raise HTTPException(401, "Usuario o contrasena incorrectos")
    expira = datetime.now(timezone.utc) + timedelta(minutes=cfg.jwt_expira_minutos)
    token = jwt.encode({"sub": c.usuario, "exp": expira}, cfg.jwt_secret, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer"}


@app.get("/contrataciones")
def listar(limite: int = Query(20, ge=1, le=100), desplazamiento: int = Query(0, ge=0),
           _usuario: str = Depends(usuario_actual)):
    conexion = db.abrir(cfg)
    try:
        with conexion.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("SELECT * FROM contrataciones ORDER BY creado_en DESC, id_contrato "
                        "LIMIT %s OFFSET %s", (limite, desplazamiento))
            return cur.fetchall()
    finally:
        conexion.close()


def revisar_postgres():
    db.abrir(cfg).close()


def revisar_rabbitmq():
    # conexion de un solo uso: falla rapido, sin el backoff infinito de mq.conectar
    pika.BlockingConnection(pika.ConnectionParameters(
        host=cfg.rabbitmq_host, port=cfg.rabbitmq_port, socket_timeout=3, connection_attempts=1,
        credentials=pika.PlainCredentials(cfg.rabbitmq_user, cfg.rabbitmq_password))).close()


@app.get("/estado")
def estado():
    resultado = {}
    for nombre, revisar in (("postgres", revisar_postgres), ("rabbitmq", revisar_rabbitmq)):
        try:
            revisar()
            resultado[nombre] = "ok"
        except Exception as e:
            log.error(f"{nombre} no responde: {e}")
            resultado[nombre] = "error"
    return JSONResponse(resultado, status_code=200 if "error" not in resultado.values() else 503)

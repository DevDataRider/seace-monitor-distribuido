import os


class Config:
    """Centraliza la lectura de variables de entorno: nada de hosts/puertos
    ni credenciales escritos a mano en los servicios."""

    def __init__(self):
        self.modo_demo = os.environ.get("MODO_DEMO", "0") == "1"

        # RabbitMQ
        self.rabbitmq_host = os.environ.get("RABBITMQ_HOST", "rabbitmq")
        self.rabbitmq_port = int(os.environ.get("RABBITMQ_PORT", "5672"))
        self.rabbitmq_user = os.environ.get("RABBITMQ_USER", "guest")
        self.rabbitmq_password = os.environ.get("RABBITMQ_PASSWORD", "guest")
        # Ninguna tarea de un consumidor debe durar mas que el heartbeat: pika no atiende heartbeats
        # dentro del callback. Por eso los timeouts de abajo suman (2 llamadas) menos que el heartbeat.
        self.seace_timeout = int(os.environ.get("SEACE_TIMEOUT", "15"))
        self.smtp_timeout = int(os.environ.get("SMTP_TIMEOUT", "15"))
        self.mq_heartbeat = int(os.environ.get("RABBITMQ_HEARTBEAT", "60"))
        self.cola_nuevas = os.environ.get("COLA_NUEVAS", "nuevas")
        self.cola_filtradas = os.environ.get("COLA_FILTRADAS", "filtradas")

        # Postgres
        self.postgres_host = os.environ.get("POSTGRES_HOST", "postgres")
        self.postgres_port = int(os.environ.get("POSTGRES_PORT", "5432"))
        self.postgres_db = os.environ.get("POSTGRES_DB", "seace")
        self.postgres_user = os.environ.get("POSTGRES_USER", "seace")
        self.postgres_password = os.environ.get("POSTGRES_PASSWORD", "seace")

        # SEACE (solo se usa si MODO_DEMO=0)
        self.seace_base = os.environ.get("SEACE_BASE", "https://prod6.seace.gob.pe")
        self.seace_path = os.environ.get(
            "SEACE_PATH", "/v1/s8uit-services/buscadorpublico/contrataciones/buscador"
        )

        # pausa simulada por mensaje en MODO_DEMO (permite ver el reparto entre replicas)
        self.filtro_pausa_demo = float(os.environ.get("FILTRO_PAUSA_DEMO", "0"))

        # Correo (solo modo real); sin valores por defecto personales
        self.smtp_host = os.environ.get("SMTP_HOST", "")
        self.smtp_port = int(os.environ.get("SMTP_PORT", "465"))
        self.email_destino = os.environ.get("EMAIL_DESTINO", "")
        self.email_remitente = os.environ.get("EMAIL_REMITENTE", "")
        self.email_password = os.environ.get("EMAIL_PASSWORD", "")

        # API: sin valores por defecto para que nunca haya credenciales "de fabrica"
        self.api_usuario = os.environ.get("API_USUARIO", "")
        self.api_password = os.environ.get("API_PASSWORD", "")
        self.jwt_secret = os.environ.get("JWT_SECRET", "")
        self.jwt_expira_minutos = int(os.environ.get("JWT_EXPIRA_MINUTOS", "60"))

        # Resumen por correo: CORREO_REAL es independiente de MODO_DEMO (0 = solo log, 1 = SMTP)
        self.correo_real = os.environ.get("CORREO_REAL", "0") == "1"
        self.resumen_horas = os.environ.get("RESUMEN_HORAS", "08:00,16:00")  # hora de Lima
        self.resumen_chequeo = int(os.environ.get("RESUMEN_CHEQUEO_SEGUNDOS", "30"))

        # 300 s en demo (se ve el ciclo repetirse); 1800 s en real para no saturar a SEACE
        self.intervalo_colector = int(os.environ.get("COLECTOR_INTERVALO_SEGUNDOS", "300" if self.modo_demo else "1800"))
        # pausa (s) entre consultas a SEACE del filtro, solo en modo real
        self.seace_pausa = float(os.environ.get("SEACE_PAUSA_SEGUNDOS", "1.0"))


cfg = Config()

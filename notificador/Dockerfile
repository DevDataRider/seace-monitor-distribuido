FROM python:3.11-slim
WORKDIR /app

# requirements primero para aprovechar la cache de capas de Docker
COPY notificador/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# common/ se copia DENTRO de la imagen (nada de volumenes compartidos entre servicios)
COPY common/ ./common/
COPY notificador/notificador.py notificador/correo.py ./

CMD ["python", "notificador.py"]

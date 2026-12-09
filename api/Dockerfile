FROM python:3.11-slim
WORKDIR /app

COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# common/ se copia DENTRO de la imagen (nada de volumenes compartidos entre servicios)
COPY common/ ./common/
COPY api/api.py .

# el puerto sale de API_PORT (variable de entorno), no escrito a mano
CMD ["sh", "-c", "uvicorn api:app --host 0.0.0.0 --port ${API_PORT:-8000}"]

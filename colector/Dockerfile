FROM python:3.11-slim
WORKDIR /app

# requirements primero para aprovechar la cache de capas de Docker
COPY colector/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# common/ se copia DENTRO de la imagen (nada de volumenes compartidos entre servicios)
COPY common/ ./common/
COPY datos_demo/ ./datos_demo/
COPY colector/colector.py .

CMD ["python", "colector.py"]

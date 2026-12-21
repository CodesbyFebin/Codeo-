FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt
COPY . .
RUN useradd -m codeo && mkdir -p /app/data && chown -R codeo /app/data
USER codeo
ENV CODEO_HOST=0.0.0.0 PORT=8765 CODEO_DATA_DIR=/app/data
EXPOSE 8765
CMD ["python","server/server.py"]

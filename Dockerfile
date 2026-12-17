FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VICTORIA_ENV=demo \
    VICTORIA_DATA_DIR=/data \
    VICTORIA_VAULT_ROOT=/data/vault-demo \
    VICTORIA_WEATHER_CITY=Linköping \
    VICTORIA_WEATHER_LAT=58.41 \
    VICTORIA_WEATHER_LON=15.62 \
    VICTORIA_REFRESCO_PRECIOS=0 \
    VICTORIA_TELEGRAM_BOT=0 \
    VICTORIA_HOSTS=localhost,127.0.0.1

WORKDIR /app

COPY requirements-server.txt .
RUN pip install --no-cache-dir -r requirements-server.txt

COPY . .

EXPOSE 8000

CMD ["sh", "-c", "if [ \"$VICTORIA_ENV\" = \"demo\" ] && [ ! -f \"$VICTORIA_DATA_DIR/victoria.db\" ]; then python scripts/datos_de_ejemplo.py --dir \"$VICTORIA_DATA_DIR\"; fi && exec uvicorn app:app --host 0.0.0.0 --port 8000"]

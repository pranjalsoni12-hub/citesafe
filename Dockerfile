# CiteSafe API (FastAPI) for Google Cloud Run.
# Build:  docker build -t citesafe-api .
# Run:    docker run --rm -p 8080:8080 --env-file .env citesafe-api
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    # Configuration comes from Cloud Run env vars / Secret Manager, never a baked-in .env.
    CITESAFE_NO_DOTENV=1 \
    # Cloud Run's filesystem is in-memory and per instance: this database is lost on every new instance.
    # Override with a durable path (mounted volume) when one exists.
    CITESAFE_DB_PATH=/tmp/citesafe.db \
    PORT=8080

WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Only what the API imports at runtime: the app, the engine and the PDF logo.
COPY api.py ./
COPY src ./src
COPY assets ./assets

RUN useradd --create-home --uid 10001 citesafe
USER citesafe

EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn api:app --host 0.0.0.0 --port ${PORT:-8080}"]

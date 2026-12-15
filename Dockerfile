# Reproducible MLOps Container Image for E-Healthcare Platform
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MLFLOW_DISABLE_AGENT_HINT=1

WORKDIR /app

# Install system dependencies for psycopg2 and healthcheck probing
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install pinned Python dependencies first to leverage Docker layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Copy project codebase
COPY . .

# Ensure runtime directories exist
RUN mkdir -p /app/uploads /app/logs /app/artifacts /app/data

EXPOSE 8000

# Container healthcheck against FastAPI /api/health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -fsS http://localhost:8000/api/health || exit 1

# Initialize seed database if absent and start Uvicorn ASGI server
CMD ["sh", "-c", "python seed_data.py && uvicorn backend.app.main:app --host 0.0.0.0 --port 8000"]

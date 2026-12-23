# Production container image for Kitchen Concierge running Google ADK API Server / Web UI.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080

WORKDIR /app

# Create non-root user for Cloud Run least-privilege execution
RUN addgroup --system appgroup && adduser --system --ingroup appgroup appuser

COPY pyproject.toml README.md ./
COPY kitchen_concierge ./kitchen_concierge

RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir . && \
    mkdir -p /app/data && chown -R appuser:appgroup /app

USER appuser

EXPOSE 8080

# Serves the ADK FastAPI server and Web UI on Cloud Run ($PORT)
CMD ["sh", "-c", "adk web --host 0.0.0.0 --port ${PORT:-8080} ."]

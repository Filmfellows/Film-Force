FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FILMFORCE_DB_PATH=/app/data/filmforce.db

WORKDIR /app

RUN adduser --disabled-password --gecos "" appuser

COPY pyproject.toml README.md ./
COPY filmforce/ ./filmforce/
COPY workflows/ ./workflows/
COPY prompts/ ./prompts/
COPY samples/ ./samples/
COPY config/ ./config/

RUN pip install --no-cache-dir -e ".[app,ortools,pdf,postgres]" && \
    mkdir -p /app/output /app/data && \
    chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

CMD ["python", "-m", "workflows.run_app", "--host", "0.0.0.0"]

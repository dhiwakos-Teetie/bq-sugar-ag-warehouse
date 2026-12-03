# Lightweight Python 3.12 container for Google Cloud Run Jobs + Cloud Scheduler
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY ingestion/ ./ingestion/
COPY sql/ ./sql/
COPY tests/dq_assertions.sql ./tests/dq_assertions.sql

# Default entrypoint runs the daily incremental pipeline (skips DDL)
ENTRYPOINT ["python", "-m", "ingestion.run_pipeline"]
CMD ["--days", "7", "--skip-ddl"]

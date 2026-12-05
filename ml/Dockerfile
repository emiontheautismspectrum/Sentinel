FROM python:3.11-slim
# Layout /app/ml -> pipeline.config derives REPO_ROOT=/app; data lives in the shared volume.
WORKDIR /app/ml
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/app/ml SENTINEL_DATA_DIR=/data
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["python", "worker.py"]

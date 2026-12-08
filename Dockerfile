# The hosted demo (Fly.io). Build context: the repo, plus deploy/seed/ made on the machine that holds the data
# (python -m deploy.make_seed). See docs/HOSTING.md.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DOCINTEL_DATA_DIR=/data DOCINTEL_HOSTED=1 FASTEMBED_CACHE_PATH=/opt/fastembed

# tesseract: the independent second read of scanned pages (docintel/ocr.py)
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt cryptography
# the open embedding model for passage search, baked in so the first search does not download 200 MB
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-base-en-v1.5')"

COPY . .
EXPOSE 8080
CMD ["sh", "-c", "python -m deploy.boot && exec uvicorn api.server:app --host 0.0.0.0 --port 8080 --proxy-headers --forwarded-allow-ips '*'"]

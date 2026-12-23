# The assistant's read-only tools. Build from the repo root: docker build -f assistant/reader/Dockerfile .
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY assistant/reader/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY assistant/reader/reader reader
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1000
CMD ["uvicorn", "--factory", "reader.app:from_env", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]

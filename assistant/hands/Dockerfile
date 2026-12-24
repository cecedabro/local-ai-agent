# What the assistant may change, after the owner's button. Build from the repo root: docker build -f assistant/hands/Dockerfile .
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
WORKDIR /app
COPY assistant/hands/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY assistant/reader/reader reader
COPY assistant/hands/hands hands
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1000
CMD ["python", "-m", "hands.app"]

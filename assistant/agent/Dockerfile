# The assistant itself: model loop and conversations. Build from the repo root: docker build -f assistant/agent/Dockerfile .
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
WORKDIR /app
COPY assistant/agent/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY assistant/agent/agent agent
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1000
CMD ["uvicorn", "--factory", "agent.app:from_env", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]

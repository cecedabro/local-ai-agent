# Dewdrop's browser (browser/README.md). Build from the repo root: docker build -f browser/Dockerfile .
# Chromium and its libraries come with the image; the version must be the same as playwright's in requirements.txt.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble
WORKDIR /app
COPY browser/requirements.txt .
RUN pip install --no-cache-dir --break-system-packages -r requirements.txt
COPY browser/browserd browserd
COPY tools/webtools webtools
USER 1001
# Only /tmp has to be writable: Chromium keeps its profile there, and the pod gives it memory, not disk.
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
# Chromium's own sandbox needs rights that a locked-down pod does not have. The pod is the wall instead: see "Safety" in browser/README.md.
ENV CHROMIUM_SANDBOX=0
EXPOSE 8080
CMD ["uvicorn", "--factory", "browserd.app:create_app", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]

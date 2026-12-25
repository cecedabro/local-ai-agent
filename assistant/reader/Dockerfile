# The assistant's read-only tools, with the documentation inside. Build from the repo root: docker build -f assistant/reader/Dockerfile .
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS docs
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates man-db groff-base
WORKDIR /src
# To update: new commits here, and the Kubernetes branch of the cluster's own version (release-1.35).
ARG K8S=6c86b2a747d46c2d036fae011b0c7402a2133196
ARG K3S=b152b7d253f1fa1e65de7d2d015ede39ba40b3c2
ARG TLDR=ea011027f3cd4d4b2068889bb7ffc6ae17482d2a
RUN get() { git init -q "$1" && cd "$1" && git remote add origin "https://github.com/$2" && git sparse-checkout set --no-cone "/$4/" \
      && git fetch -q --depth 1 --filter=blob:none origin "$3" && git checkout -q FETCH_HEAD && cd ..; } \
 && get k8s kubernetes/website "$K8S" content/en/docs && get k3s k3s-io/docs "$K3S" docs && get tldr tldr-pages/tldr "$TLDR" pages
# the manual pages of the commands that are used on a server, as plain text
RUN mkdir -p debs/x man && cd debs \
 && apt-get download coreutils findutils grep sed gawk tar gzip util-linux procps psmisc iproute2 iputils-ping openssh-client openssh-server \
      systemd lvm2 e2fsprogs nfs-common open-iscsi multipath-tools curl rsync cron sudo passwd login mount fdisk parted smartmontools ethtool \
      bind9-dnsutils tcpdump lsof apt dpkg hdparm nftables iptables \
 && for d in *.deb; do p=${d%%_*}; dpkg-deb -x "$d" "x/$p"; mkdir -p "../man/$p"; [ -d "x/$p/usr/share/man" ] || continue; \
      find "x/$p/usr/share/man" -path '*/man[1578]/*' \( -type f -o -type l \) 2>/dev/null | while read -r f; do \
        n=$(basename "$f" .gz); [ -e "$f" ] || continue; \
        MANWIDTH=110 MAN_KEEP_FORMATTING= man --no-hyphenation --no-justification -P cat -l "$f" 2>/dev/null | col -bx > "../man/$p/$n.txt" || true; done; done
COPY assistant/reader/build_docs.py .
RUN python build_docs.py docs.db k8s/content/en/docs k3s/docs tldr/pages man && ls -l docs.db

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY assistant/reader/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY assistant/reader/reader reader
COPY tools/webtools webtools
COPY --from=docs /src/docs.db /docs/docs.db
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 1000
CMD ["uvicorn", "--factory", "reader.app:from_env", "--host", "0.0.0.0", "--port", "8080", "--no-access-log"]

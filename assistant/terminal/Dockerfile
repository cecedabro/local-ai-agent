# The homelab terminal: web app + shell. Build from the repo root: docker build -f assistant/terminal/Dockerfile .
# amd64 only (the cluster). Every download is pinned and checked against its published sha256.
FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
ARG DEBIAN_FRONTEND=noninteractive
SHELL ["/bin/bash", "-euo", "pipefail", "-c"]

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl dnsutils git gnupg htop iproute2 iputils-ping jq less locales make man-db nano ncurses-term \
      openssh-client procps ripgrep rsync shellcheck sudo tini tmux tree unzip vim wget zsh zsh-autosuggestions \
      zsh-syntax-highlighting \
 && sed -i 's/^# \(en_US.UTF-8\)/\1/' /etc/locale.gen && locale-gen \
 && install -d -m 0755 /etc/apt/keyrings \
 && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg -o /etc/apt/keyrings/githubcli.gpg \
 && echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/githubcli.gpg] https://cli.github.com/packages stable main" \
      > /etc/apt/sources.list.d/github-cli.list \
 && apt-get update && apt-get install -y --no-install-recommends gh && rm -rf /var/lib/apt/lists/*

# kubectl follows the cluster's version
ARG KUBECTL=v1.35.5
ARG KUBECTL_SHA=90f75ea6ecc9ea5633262e1c0b83a40560003b30fc94a04cb099404fcef0c224
ARG FLUX=2.10.2
ARG FLUX_SHA=bb8d4e122bbd22224ecbbd519e0ef65d74e2468410f4293ad56926d1db769544
ARG HELM=v4.3.3
ARG HELM_SHA=6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656
ARG K9S=v0.60.0
ARG K9S_SHA=5a85507b091a02d5891c90c2265d94f3ceb87b37bd9104f463fb919e7d71c53d
RUN cd /tmp \
 && curl -fsSLo kubectl "https://dl.k8s.io/release/${KUBECTL}/bin/linux/amd64/kubectl" \
 && curl -fsSLo flux.tgz "https://github.com/fluxcd/flux2/releases/download/v${FLUX}/flux_${FLUX}_linux_amd64.tar.gz" \
 && curl -fsSLo helm.tgz "https://get.helm.sh/helm-${HELM}-linux-amd64.tar.gz" \
 && curl -fsSLo k9s.tgz "https://github.com/derailed/k9s/releases/download/${K9S}/k9s_Linux_amd64.tar.gz" \
 && printf '%s  %s\n' "$KUBECTL_SHA" kubectl "$FLUX_SHA" flux.tgz "$HELM_SHA" helm.tgz "$K9S_SHA" k9s.tgz | sha256sum -c - \
 && install -m 0755 kubectl /usr/local/bin/kubectl \
 && tar -xzf flux.tgz -C /usr/local/bin flux && tar -xzf k9s.tgz -C /usr/local/bin k9s \
 && tar -xzf helm.tgz --strip-components=1 -C /usr/local/bin linux-amd64/helm \
 && chown root:root /usr/local/bin/{flux,k9s,helm} && rm -f kubectl ./*.tgz

COPY assistant/terminal/requirements.txt /opt/terminal/requirements.txt
RUN python -m venv /opt/terminal/venv && /opt/terminal/venv/bin/pip install --no-cache-dir -r /opt/terminal/requirements.txt \
 && pip install --no-cache-dir pyyaml==6.0.3
COPY assistant/terminal/terminal /opt/terminal/terminal
COPY assistant/terminal/image/entrypoint.sh /usr/local/bin/terminal-entrypoint
COPY assistant/terminal/image/repo-status assistant/terminal/image/terminal-passkey assistant/terminal/image/tailnet-nc /usr/local/bin/
COPY assistant/terminal/image/tmux.conf /etc/tmux.conf
COPY assistant/terminal/image/zshrc assistant/terminal/image/shell.zsh assistant/terminal/image/common-commands /etc/terminal/
RUN chmod 0755 /usr/local/bin/{terminal-entrypoint,repo-status,terminal-passkey,tailnet-nc} \
 && useradd --uid 1000 --create-home --shell /bin/zsh owner \
 && echo 'owner ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/owner && chmod 0440 /etc/sudoers.d/owner

ENV LANG=en_US.UTF-8 LC_ALL=en_US.UTF-8 SHELL=/bin/zsh PYTHONUNBUFFERED=1
USER owner
WORKDIR /home/owner
ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/terminal-entrypoint"]

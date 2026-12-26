# TLS in front of llama-server

Prompts and answers used to cross the home network readable. This small program takes over llama-server's port (8080) and speaks
TLS there. llama-server itself moves to `127.0.0.1:8081`.

```
Dewdrop ─► gateway (status service) ═ TLS ═► Windows :8080 ─► WSL :8080 front.py ─► 127.0.0.1:8081 llama-server
devbox, scrum agent ───────────────── plain ─────────────────────┘ (as long as PLAIN=all)
```

- Same port, so no change to Windows' portproxy or firewall.
- One port for both: a connection that starts with a TLS handshake is decrypted, any other is passed on as it is. `PLAIN=local` in
  `/etc/llama/tls-front.env` refuses plain connections from outside this PC; do that once every client uses https.
- The certificate is made here and signed by nobody. The gateway accepts only this one (`LLAMA_CA_FILE`, `status/SPEC.md` §18). It is
  not a secret; the key is, and never leaves the PC.
- The same file runs in the cluster next to every service Dewdrop talks to (homelab repo, `apps/platform/tls-front`, a copy). `MAX_OPEN`: connections at once (64).
- While llama-server is off, the front hangs up, so clients see "unreachable" as before.

## Install (in WSL, as root, from the repo)

This restarts llama-server once (about a minute). Do it while nobody uses the model.

```bash
install -d -m 0755 /opt/llama-tls-front && install -m 0644 pc/tls-front/front.py /opt/llama-tls-front/front.py
install -d -m 0700 /etc/llama/tls
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 3650 -subj "/CN=llama-server" \
  -addext "subjectAltName=IP:<pc-ip>,IP:127.0.0.1" -keyout /etc/llama/tls/key.pem -out /etc/llama/tls/cert.pem
chmod 0600 /etc/llama/tls/key.pem
cp -a /etc/systemd/system/llama-server.service /etc/llama/llama-server.env /root/     # for the undo
sed "s/REPLACE_ME/<user>/g" pc/llama/llama-server.service > /etc/systemd/system/llama-server.service
install -m 0644 pc/tls-front/llama-tls-front.service /etc/systemd/system/
sed -i 's/^PORT=.*/PORT=8081/' /etc/llama/llama-server.env && echo 'HOST=127.0.0.1' >> /etc/llama/llama-server.env
systemctl daemon-reload && systemctl restart llama-server && systemctl enable --now llama-tls-front
```

Then put `/etc/llama/tls/cert.pem` in the cluster (a ConfigMap) and give the status service `LLAMA_CA_FILE` and the https address.

## Undo

First set the status service back to `http://` without `LLAMA_CA_FILE`. Then:

```bash
systemctl disable --now llama-tls-front
cp -a /root/llama-server.service /etc/systemd/system/ && cp -a /root/llama-server.env /etc/llama/
systemctl daemon-reload && systemctl restart llama-server
rm -rf /opt/llama-tls-front /etc/llama/tls /etc/systemd/system/llama-tls-front.service
```

#!/usr/bin/env bash
# Start of the terminal pod: first-time files, then the web app. Restarting the web app never ends the tmux session.
set -euo pipefail

SA=/var/run/secrets/kubernetes.io/serviceaccount
TS_SOCKET="${TS_SOCKET:-/run/tailscale/tailscaled.sock}"
mkdir -p "$HOME/.kube" "$HOME/.ssh" "$HOME/.terminal" "$HOME/repos"
chmod 700 "$HOME/.ssh" "$HOME/.terminal" "$HOME/.kube"
# Also when it is still the first version, which held all settings itself; a file the owner changed is left alone.
if [[ ! -f "$HOME/.zshrc" ]] || echo "82de2a9bb284ace473b3de0b2655d36e9bd4347038f638dd2f936b335e7dd1c1  $HOME/.zshrc" | sha256sum -c --status; then
  cp /etc/terminal/zshrc "$HOME/.zshrc"
fi

# kubectl, flux, helm and k9s use the pod's own account; the token file is renewed by Kubernetes.
if [[ -f "$SA/token" && ! -f "$HOME/.kube/config" ]]; then
  cat > "$HOME/.kube/config" <<CONF
apiVersion: v1
kind: Config
current-context: homelab
clusters:
  - name: homelab
    cluster: {server: "https://kubernetes.default.svc", certificate-authority: $SA/ca.crt}
users:
  - name: terminal
    user: {tokenFile: $SA/token}
contexts:
  - name: homelab
    context: {cluster: homelab, user: terminal, namespace: default}
CONF
  chmod 600 "$HOME/.kube/config"
fi

# Its own key for the nodes. The public half has to be added on each node by the owner.
[[ -f "$HOME/.ssh/id_ed25519" ]] || ssh-keygen -q -t ed25519 -N '' -C homelab-terminal -f "$HOME/.ssh/id_ed25519"

# The app answers to one address only: this device's name on the tailnet. Ask the Tailscale container for it.
if [[ -z "${ORIGIN:-}" ]]; then
  echo "waiting for Tailscale (first start: open the login link in the tailscale container's log)"
  until name="$(curl -fsS --max-time 5 --unix-socket "$TS_SOCKET" http://local-tailscaled.sock/localapi/v0/status 2>/dev/null \
      | jq -er 'select(.BackendState == "Running") | .Self.DNSName | rtrimstr(".") | select(length > 0)')"; do sleep 3; done
  ORIGIN="https://$name"
fi
export ORIGIN

tmux has-session -t main 2>/dev/null || tmux new-session -d -s main -c "$HOME/repos"

cd /opt/terminal
trap 'kill "${APP:-}" 2>/dev/null; exit 0' TERM INT
while true; do
  # its own local address; the serve settings in the homelab repo must name the same one
  /opt/terminal/venv/bin/uvicorn --factory terminal.app:create_app --host 127.0.0.2 --port 8080 \
    --no-proxy-headers --no-access-log --ws-max-size 1048576 --log-level info &
  APP=$!
  wait "$APP" || true
  echo "web app stopped; starting it again" >&2
  sleep 2
done

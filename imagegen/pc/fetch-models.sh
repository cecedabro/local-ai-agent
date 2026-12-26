#!/usr/bin/env bash
# Download the models in models.txt into ~/models/image and check every byte. Files that are there already are only checked.
# Usage: fetch-models.sh [models.txt]
set -euo pipefail

LIST="${1:-$(dirname "$0")/models.txt}"
DIR="${MODELS_DIR:-${HOME}/models/image}"
mkdir -p "${DIR}"/{diffusion_models,text_encoders,vae,loras}      # the engine finds files by these folder names

while read -r sum size name url; do
  [[ -z "${sum}" || "${sum}" == \#* ]] && continue
  file="${DIR}/${name}"
  if [[ ! -e "${file}" ]]; then
    echo "downloading ${name} ($((size / 1000000)) MB)"
    curl -fsSL --retry 5 --retry-delay 5 -C - -o "${file}.part" "${url}"
    echo "${sum}  ${file}.part" | sha256sum --check --quiet || { echo "wrong checksum: ${name}" >&2; rm -f "${file}.part"; exit 1; }
    mv "${file}.part" "${file}"
  else
    echo "${sum}  ${file}" | sha256sum --check --quiet || { echo "wrong checksum: ${name}" >&2; exit 1; }
  fi
  echo "ok ${name}"
done < "${LIST}"

# A running engine knows only the files that were there when it started: let it look again. The key goes in over stdin, so no process list shows it.
if [[ -r /etc/llama/api-key ]] && systemctl is-active --quiet image-server; then
  printf 'Authorization: Bearer %s\n' "$(head -n1 /etc/llama/api-key)" |
    curl -fsS -m 30 -o /dev/null -X POST -H @- http://127.0.0.1:8081/sdcpp/v1/models/refresh && echo "the engine knows the new files" ||
    echo "restart image-server so it finds the new files" >&2
fi

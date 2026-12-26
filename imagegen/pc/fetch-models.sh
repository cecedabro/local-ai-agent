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

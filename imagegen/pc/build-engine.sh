#!/usr/bin/env bash
# Build stable-diffusion.cpp (the image engine) with CUDA into ~/src/stable-diffusion.cpp/build-<commit>, then point `current` at it.
# Older builds stay, for going back. Usage: build-engine.sh [commit]
# The commit is pinned: this is the version whose source was read for filters, logs and routes (imagegen/FINDINGS.md §6).
set -euo pipefail

REF="${1:-0d314ccedb0f4c05f18da657f0955bdf84e03c80}"
SRC="${HOME}/src/stable-diffusion.cpp"
JOBS="${JOBS:-8}"

if [[ ! -d "${SRC}/.git" ]]; then
  git clone --filter=blob:none https://github.com/leejet/stable-diffusion.cpp "${SRC}"
fi
git -C "${SRC}" cat-file -e "${REF}^{commit}" 2>/dev/null || git -C "${SRC}" fetch --tags origin
HTTPLIB="${SRC}/thirdparty/httplib.h"
git -C "${SRC}" checkout --quiet -- "${HTTPLIB}"
git -C "${SRC}" checkout --quiet --detach "${REF}"
git -C "${SRC}" submodule update --init --recursive --quiet
# Our only change to the source. The engine takes over llama-server's port; without SO_REUSEADDR Linux refuses that for a minute
# after llama-server stopped ("failed to listen"), because of its last closed connections.
sed -i 's|^#ifdef SO_REUSEPORT$|#if 0  // build-engine.sh: use SO_REUSEADDR|' "${HTTPLIB}"
grep -q 'build-engine.sh: use SO_REUSEADDR' "${HTTPLIB}" || { echo "httplib.h changed: look at the port option again" >&2; exit 1; }
SHA="$(git -C "${SRC}" rev-parse --short HEAD)"
BUILD="${SRC}/build-${SHA}"

if ! command -v nvcc >/dev/null 2>&1 && [[ -x /usr/local/cuda/bin/nvcc ]]; then
  export PATH="/usr/local/cuda/bin:${PATH}"
fi
command -v nvcc >/dev/null || { echo "nvcc not found: install the CUDA toolkit" >&2; exit 1; }

# No web page in the server: Dewdrop is the page. Only this GPU's architecture (86 = RTX 30xx).
# "-include algorithm": conv-transpose-1d.cu of this version forgets it, which GCC 15 no longer forgives.
cmake -S "${SRC}" -B "${BUILD}" -DSD_CUDA=ON -DSD_SERVER_BUILD_FRONTEND=OFF -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CUDA_ARCHITECTURES="${CUDA_ARCH:-86}" -DCMAKE_CUDA_FLAGS="-include algorithm"
nice -n 10 cmake --build "${BUILD}" --config Release -j "${JOBS}" --target sd-server

"${BUILD}/bin/sd-server" --help >/dev/null
ln -sfn "${BUILD}" "${SRC}/current"
echo "Active build: ${BUILD}"

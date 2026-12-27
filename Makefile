SHELL := bash
SH_FILES := $(shell git ls-files '*.sh') pc/power/ai-power-remote pc/power/ai-ctl pc/gpu-gate/cv-gpu-swap pc/model-switch/ai-model-swap mac/ai harness/tests/fakebin/gh \
  assistant/terminal/image/terminal-passkey assistant/terminal/image/repo-status
PY_FILES := $(shell git ls-files '*.py')
YAML_FILES := $(shell git ls-files '*.yaml' '*.yml')

# The homelab assistant and the shared tools have their own: assistant/Makefile and tools/Makefile. Changes there do not touch Dewdrop.
.PHONY: lint test check status-test chat-test image-test chat-browser-test clearsource-eval
lint:
	shellcheck $(SH_FILES)
	python3 -m py_compile $(PY_FILES)
	python3 -c 'import sys, yaml; [list(yaml.safe_load_all(open(f))) for f in sys.argv[1:]]' $(YAML_FILES)
	python3 tools/check_boundaries.py
	python3 -c 'import json, sys; [json.load(open(f)) for f in sys.argv[1:]]' devbox/opencode.json renovate.json

test:
	python3 -m unittest discover -q -s harness/tests -p 'test_*.py'
	python3 -m unittest discover -q -s pc/gpu-gate/tests
	python3 -m unittest discover -q -s pc/power/tests
	python3 -m unittest discover -q -s pc/model-switch/tests
	python3 -m unittest discover -q -s pc/tls-front/tests
	python3 -m unittest discover -q -s evals/clearsource
	harness/tests/selftest.sh

# The agent loop's project check (CHECK_CMD=make check): fast, and no packages the devbox lacks.
# The contract tests (status/tests/test_contract.py) are each task's accept command instead,
# because they are built up group by group.
check:
	python3 -m py_compile $(PY_FILES)
	python3 -m unittest discover -q -s status/tests -p 'test_unit_*.py' || [ $$? -eq 5 ]

status-test:
	python3 -m unittest -q status/tests/test_contract.py status/tests/test_accept_history.py status/tests/test_accept_pause.py

# The chat app (chat/SPEC.md): its own venv with chat/requirements.txt, rebuilt when that changes.
# One group of the judge: make chat-test K=Auth
CHAT_VENV := chat/.venv
$(CHAT_VENV)/.stamp: chat/requirements.txt
	python3 -m venv $(CHAT_VENV)
	$(CHAT_VENV)/bin/pip install -q -r chat/requirements.txt
	touch $@

chat-test: $(CHAT_VENV)/.stamp
	cd chat && PYTHONPATH=.:../tools:../imagegen .venv/bin/python -m pytest -q -p no:cacheprovider tests $(if $(K),-k "$(K)")

# The rules on images, the presets and the encrypted files (imagegen/studio).
image-test: $(CHAT_VENV)/.stamp
	$(CHAT_VENV)/bin/python -m unittest discover -q -s imagegen/tests

# Clear Source on the real model: 30 questions with known answers (evals/clearsource/README.md). Takes 1 to 2 hours.
clearsource-eval:
	python3 evals/clearsource/run.py --against evals/clearsource/baseline.json

# Dewdrop in a real headless Chromium: sign in, send a message, add and use a passkey (chat/tests/browser/).
chat-browser-test: $(CHAT_VENV)/.stamp
	node chat/tests/browser/run.mjs

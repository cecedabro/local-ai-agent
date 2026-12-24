SHELL := bash
SH_FILES := $(shell git ls-files '*.sh') pc/power/ai-power-remote pc/power/ai-ctl pc/gpu-gate/cv-gpu-swap pc/model-switch/ai-model-swap mac/ai harness/tests/fakebin/gh \
  assistant/terminal/image/terminal-passkey assistant/terminal/image/repo-status
PY_FILES := $(shell git ls-files '*.py')
YAML_FILES := $(shell git ls-files '*.yaml' '*.yml')

.PHONY: lint test check status-test chat-test chat-browser-test terminal-test terminal-browser-test reader-test agent-test hands-test scopeo-test
lint:
	shellcheck $(SH_FILES)
	python3 -m py_compile $(PY_FILES)
	python3 -c 'import sys, yaml; [list(yaml.safe_load_all(open(f))) for f in sys.argv[1:]]' $(YAML_FILES)
	python3 -c 'import json, sys; [json.load(open(f)) for f in sys.argv[1:]]' devbox/opencode.json renovate.json

test:
	python3 -m unittest discover -q -s harness/tests -p 'test_*.py'
	python3 -m unittest discover -q -s pc/gpu-gate/tests
	python3 -m unittest discover -q -s pc/power/tests
	python3 -m unittest discover -q -s pc/model-switch/tests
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
	cd chat && PYTHONPATH=. .venv/bin/python -m pytest -q -p no:cacheprovider tests $(if $(K),-k "$(K)")

# Dewdrop in a real headless Chromium: sign in, send a message, add and use a passkey (chat/tests/browser/).
chat-browser-test: $(CHAT_VENV)/.stamp
	node chat/tests/browser/run.mjs

# The homelab terminal web app (assistant/terminal/README.md): its own venv, a real shell on a real port.
TERM_DIR := assistant/terminal
$(TERM_DIR)/.venv/.stamp: $(TERM_DIR)/requirements.txt
	python3 -m venv $(TERM_DIR)/.venv
	$(TERM_DIR)/.venv/bin/pip install -q -r $(TERM_DIR)/requirements.txt pytest==9.2.0 httpx==0.29.0
	touch $@

terminal-test: $(TERM_DIR)/.venv/.stamp
	cd $(TERM_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

terminal-browser-test: $(TERM_DIR)/.venv/.stamp
	node $(TERM_DIR)/tests/browser.mjs

# The assistant's read-only tools (assistant/reader/README.md), against pretend servers.
READER_DIR := assistant/reader
$(READER_DIR)/.venv/.stamp: $(READER_DIR)/requirements.txt
	python3 -m venv $(READER_DIR)/.venv
	$(READER_DIR)/.venv/bin/pip install -q -r $(READER_DIR)/requirements.txt pytest==9.2.0
	touch $@

reader-test: $(READER_DIR)/.venv/.stamp
	cd $(READER_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

# The assistant itself (assistant/agent/README.md), against a pretend model.
AGENT_DIR := assistant/agent
$(AGENT_DIR)/.venv/.stamp: $(AGENT_DIR)/requirements.txt
	python3 -m venv $(AGENT_DIR)/.venv
	$(AGENT_DIR)/.venv/bin/pip install -q -r $(AGENT_DIR)/requirements.txt pytest==9.2.0
	touch $@

agent-test: $(AGENT_DIR)/.venv/.stamp
	cd $(AGENT_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

# The film helper inside Scopeo (assistant/scopeo/README.md). Uses the code of the reader and the agent, and the reader's packages.
scopeo-test: $(READER_DIR)/.venv/.stamp
	cd assistant/scopeo && ../reader/.venv/bin/python -m pytest -q -p no:cacheprovider tests

# What the assistant may change, and the approve button (assistant/hands/README.md). Uses the reader's code and packages.
hands-test: $(READER_DIR)/.venv/.stamp
	cd assistant/hands && ../reader/.venv/bin/python -m pytest -q -p no:cacheprovider tests

# Tests of the homelab assistant. From the repo root: make -C assistant reader-test (or cd here first).
# Every part has its own Python packages in <part>/.venv; the hands and Scopeo's helper use those of the reader.
SHELL := bash
.PHONY: test terminal-test terminal-browser-test reader-test agent-test hands-test scopeo-test

test: terminal-test reader-test agent-test hands-test scopeo-test

# The homelab terminal web app (terminal/README.md): its own venv, a real shell on a real port.
TERM_DIR := terminal
$(TERM_DIR)/.venv/.stamp: $(TERM_DIR)/requirements.txt
	python3 -m venv $(TERM_DIR)/.venv
	$(TERM_DIR)/.venv/bin/pip install -q -r $(TERM_DIR)/requirements.txt pytest==9.2.0 httpx==0.29.0
	touch $@

terminal-test: $(TERM_DIR)/.venv/.stamp
	cd $(TERM_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

terminal-browser-test: $(TERM_DIR)/.venv/.stamp
	node $(TERM_DIR)/tests/browser.mjs

# The assistant's read-only tools (reader/README.md), against pretend servers.
READER_DIR := reader
$(READER_DIR)/.venv/.stamp: $(READER_DIR)/requirements.txt
	python3 -m venv $(READER_DIR)/.venv
	$(READER_DIR)/.venv/bin/pip install -q -r $(READER_DIR)/requirements.txt pytest==9.2.0
	touch $@

reader-test: $(READER_DIR)/.venv/.stamp
	cd $(READER_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

# The assistant itself (agent/README.md), against a pretend model.
AGENT_DIR := agent
$(AGENT_DIR)/.venv/.stamp: $(AGENT_DIR)/requirements.txt
	python3 -m venv $(AGENT_DIR)/.venv
	$(AGENT_DIR)/.venv/bin/pip install -q -r $(AGENT_DIR)/requirements.txt pytest==9.2.0
	touch $@

agent-test: $(AGENT_DIR)/.venv/.stamp
	cd $(AGENT_DIR) && .venv/bin/python -m pytest -q -p no:cacheprovider tests

# The film helper inside Scopeo (scopeo/README.md). Uses the code of the reader and the agent, and the reader's packages.
scopeo-test: $(READER_DIR)/.venv/.stamp
	cd scopeo && ../reader/.venv/bin/python -m pytest -q -p no:cacheprovider tests

# What the assistant may change, and the approve button (hands/README.md). Uses the reader's code and packages.
hands-test: $(READER_DIR)/.venv/.stamp
	cd hands && ../reader/.venv/bin/python -m pytest -q -p no:cacheprovider tests

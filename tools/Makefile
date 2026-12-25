# Tests of the shared tools. From the repo root: make -C tools test
SHELL := bash
.PHONY: test
.venv/.stamp: requirements-test.txt
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements-test.txt
	touch $@

test: .venv/.stamp
	.venv/bin/python -m pytest -q -p no:cacheprovider tests

# Tests with a real Chromium: make -C browser test   (CHROME_BIN picks another one than Playwright's own)
.PHONY: test
.venv/.stamp: requirements.txt
	python3 -m venv .venv
	.venv/bin/pip install -q -r requirements.txt pytest==8.3.4 pillow==13.0.0
	touch $@
test: .venv/.stamp
	PYTHONPATH=.:../tools .venv/bin/python -m pytest -q -p no:cacheprovider tests

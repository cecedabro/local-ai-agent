"""Shared test setup. The suites written before the gate (SPEC §18) drive the app without device cookies and use the
web admin to make invites, so for them the gate is off and the web admin on. test_gate.py turns both back to the
production defaults in its own settings."""
import os

os.environ.setdefault("DEVICE_GATE", "0")
os.environ.setdefault("WEB_ADMIN", "1")

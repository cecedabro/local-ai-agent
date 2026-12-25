"""Tools that look something up on the internet and return text. Shared by Dewdrop (chat/) and the homelab assistant.

Everything here is stateless: a function gets an HTTP client and a question, and returns what it found. No accounts, no keys
of ours, no database, and no knowledge of the app that calls it. See tools/README.md for the rules.
"""

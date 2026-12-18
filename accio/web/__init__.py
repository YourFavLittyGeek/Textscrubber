"""Accio Web: the local-first browser interface (1.10).

A FastAPI server bound to 127.0.0.1 serves a prebuilt React frontend and a JSON API. Every research, analysis and
export operation goes through accio.services (the same functions the desktop window uses); nothing here classifies,
samples, verifies or computes statistics itself. See docs/WEB_ARCHITECTURE.md and docs/WEB_SECURITY.md.
"""

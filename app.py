"""Entry point for hosting platforms that look for `app` in app.py (e.g. Vercel). Locally, run
`.venv/bin/uvicorn sosync.server:app --port 8000` instead (same app)."""
from sosync.server import app  # noqa: F401

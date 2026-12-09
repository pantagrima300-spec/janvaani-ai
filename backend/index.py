"""Vercel entry point: exposes the FastAPI application as `app` for the Python runtime.

Vercel project settings: Root Directory = backend. All routes already live under /api (see app/main.py),
so no rewrite is needed. Local development and Docker use `uvicorn app.main:app` and ignore this file.
"""
from app.main import app  # noqa: F401  (re-exported for the Vercel runtime)

"""Deployment entrypoint (Vercel `backend` service). The API lives in the `app` package, whose modules use
package-relative imports, so it is imported as `app.main` here rather than loaded as a file.
Locally you can keep using:  uvicorn app.main:app --port 8000
"""
from app.main import app

__all__ = ["app"]

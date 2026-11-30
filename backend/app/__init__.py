"""Green Home Score API package. Loads backend/.env (if present) before any module reads the environment."""
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env", override=False)
except ImportError:  # python-dotenv is optional; plain environment variables still work
    pass

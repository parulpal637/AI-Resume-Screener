"""Central configuration. Secrets are read from the environment / .env only."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY") or os.urandom(24).hex()

    # --- Claude / Anthropic -------------------------------------------------
    ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "").strip()
    CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-5-5").strip()
    MAX_RESUME_CHARS_TO_CLAUDE = int(os.getenv("MAX_RESUME_CHARS_TO_CLAUDE", "12000"))
    MAX_JD_CHARS = int(os.getenv("MAX_JD_CHARS", "15000"))

    # --- Storage ------------------------------------------------------------
    DATABASE = os.getenv("DATABASE_PATH", str(BASE_DIR / "database" / "screener.db"))
    UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", str(BASE_DIR / "uploads"))
    # Privacy: delete the original resume file once text has been extracted.
    KEEP_UPLOADED_FILES = _bool("KEEP_UPLOADED_FILES", False)

    # --- Upload limits ------------------------------------------------------
    ALLOWED_EXTENSIONS = {"pdf", "docx"}
    MAX_FILE_BYTES = int(os.getenv("MAX_FILE_MB", "5")) * 1024 * 1024
    MAX_FILES_PER_REQUEST = int(os.getenv("MAX_FILES_PER_REQUEST", "10"))
    MAX_CONTENT_LENGTH = 60 * 1024 * 1024  # hard cap for a whole request
    MAX_PDF_PAGES = 30

    # --- Access control (set APP_PASSWORD before exposing the app to a network) ---
    APP_USERNAME = os.getenv("APP_USERNAME", "admin").strip()
    APP_PASSWORD = os.getenv("APP_PASSWORD", "")
    REQUIRE_AUTH = _bool("REQUIRE_AUTH", False)   # True => refuse to start without APP_PASSWORD
    TRUST_PROXY = _bool("TRUST_PROXY", False)     # True when behind a hosting proxy (Render etc.)

    # --- Server -------------------------------------------------------------
    HOST = os.getenv("HOST", "127.0.0.1")  # local only by default (PII!)
    PORT = int(os.getenv("PORT", "5000"))
    DEBUG = _bool("FLASK_DEBUG", False)

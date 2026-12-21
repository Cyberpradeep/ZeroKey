"""
Application configuration loaded from environment variables and .env file.
"""

import os
from pathlib import Path
from typing import List
from dotenv import load_dotenv

# Load .env from project root
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _parse_bool(value: str, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in ("true", "1", "yes", "on")


def _parse_csv(value: str) -> List[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


class Settings:
    HOST: str = os.getenv("HOST", "127.0.0.1")
    PORT: int = int(os.getenv("PORT", "8088"))
    PROVIDER: str = os.getenv("PROVIDER", "chatgpt").strip().lower()
    CONVERSATION_MODE: str = os.getenv("CONVERSATION_MODE", "auto").strip().lower()
    HEADLESS: bool = _parse_bool(os.getenv("HEADLESS", "false"))
    BROWSER_CHANNEL: str = os.getenv("BROWSER_CHANNEL", "chrome")
    TIMEOUT_SECONDS: int = int(os.getenv("TIMEOUT_SECONDS", "180"))
    USER_DATA_DIR: str = os.getenv("USER_DATA_DIR", str(BASE_DIR / "user_data"))
    TEMP_UPLOADS_DIR: str = os.getenv("TEMP_UPLOADS_DIR", str(BASE_DIR / "temp_uploads"))
    LOGS_DIR: str = os.getenv("LOGS_DIR", str(BASE_DIR / "logs"))
    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO").upper()

    # Security settings
    CORS_ORIGINS: List[str] = _parse_csv(
        os.getenv("CORS_ORIGINS", f"http://{os.getenv('HOST', '127.0.0.1')}:{os.getenv('PORT', '8088')},http://localhost:{os.getenv('PORT', '8088')}")
    )
    ZEROKEY_API_KEY: str = os.getenv("ZEROKEY_API_KEY", "").strip()
    ALLOW_LOCAL_FILE_PATHS: bool = _parse_bool(os.getenv("ALLOW_LOCAL_FILE_PATHS", "false"))
    ALLOWED_UPLOAD_DIRS: List[str] = _parse_csv(os.getenv("ALLOWED_UPLOAD_DIRS", ""))


settings = Settings()

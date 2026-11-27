"""Settings read from the environment (.env)."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
except ImportError:
    pass

REQUIRED_KEYS = ("ELEVENLABS_API_KEY", "GOOGLE_API_KEY")


def setting(name, default=""):
    return os.getenv(name, "").strip() or default


def missing_keys():
    return [key for key in REQUIRED_KEYS if not setting(key)]

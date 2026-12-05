"""Settings, read from the environment or from a .env file next to this project."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
KNOWLEDGE_DIR = DATA_DIR / "knowledge"
STATIC_DIR = ROOT / "static"


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()

PROJECT = os.environ.get("GOOGLE_CLOUD_PROJECT", "").strip()
LOCATION = os.environ.get("GOOGLE_CLOUD_LOCATION", "us-central1").strip()
API_KEY = os.environ.get("GOOGLE_API_KEY", "").strip()
USE_VERTEX = bool(PROJECT) and PROJECT != "your-project-id"

_DEFAULT_MODEL = (
    "gemini-live-2.5-flash-native-audio"
    if USE_VERTEX
    else "gemini-2.5-flash-native-audio-preview-12-2025"
)
LIVE_MODEL = os.environ.get("LIVE_MODEL", "").strip() or _DEFAULT_MODEL
VOICE_NAME = os.environ.get("VOICE_NAME", "Aoede").strip()
PROACTIVE_AUDIO = os.environ.get("PROACTIVE_AUDIO", "0").strip() == "1"
DB_PATH = Path(os.environ.get("LINE_AWAAZ_DB", str(DATA_DIR / "line_awaaz.db")))


def credentials_problem() -> str | None:
    """Return a human-readable reason if no Gemini credentials are configured."""
    if USE_VERTEX or API_KEY:
        return None
    return (
        "No Gemini credentials found. Copy .env.example to .env and set "
        "GOOGLE_CLOUD_PROJECT (and run 'gcloud auth application-default login'), "
        "or set GOOGLE_API_KEY."
    )

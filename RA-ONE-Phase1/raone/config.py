from pathlib import Path
import os
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
# A lighter backup model to try if the primary model is temporarily overloaded.
GEMINI_FALLBACK_MODEL = os.getenv(
    "GEMINI_FALLBACK_MODEL", "gemini-3.5-flash-lite"
).strip()
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN", "").strip()
DISCORD_GENERAL_CHAT_MODE = os.getenv("DISCORD_GENERAL_CHAT_MODE", "addressed").strip().lower()
DISCORD_CHANNEL_IDS = {
    int(x.strip()) for x in os.getenv("DISCORD_CHANNEL_IDS", "").split(",")
    if x.strip().isdigit()
}
try:
    DISCORD_CHANNEL_COOLDOWN = max(10, int(os.getenv("DISCORD_CHANNEL_COOLDOWN", "45")))
except ValueError:
    DISCORD_CHANNEL_COOLDOWN = 45

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "raone_memory.sqlite3"

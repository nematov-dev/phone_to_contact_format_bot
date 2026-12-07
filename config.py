import os
from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "8000000000:AAH_xxxxxxxxxxxxxxxxxxxxxxxxxxx")
API_ID = int(os.getenv("API_ID", "12345678"))
API_HASH = os.getenv("API_HASH", "0123456789abcdef0123456789abcdef")

_raw_admins = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = (
    {int(x.strip()) for x in _raw_admins.split(",") if x.strip().isdigit()}
    if _raw_admins.strip()
    else {123456789}
)

# Bitta akkaunt uchun xavfsiz kunlik maksimal tekshiruv soni
DAILY_CHECK_LIMIT = int(os.getenv("DAILY_CHECK_LIMIT", "150"))

SESSIONS_DIR = os.getenv("SESSIONS_DIR", "sessions")
DB_PATH = os.getenv("DB_PATH", "bot_data.db")
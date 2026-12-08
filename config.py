import os
from dotenv import load_dotenv

load_dotenv()

# --- API KEYS ---
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DATABASE_URL = os.getenv("DATABASE_URL")

# ✅ TAMBAHAN: ID Admin & Webhook Secret
ADMIN_ID = int(os.getenv("ADMIN_ID", 0))
WEBHOOK_SECRET = os.getenv("WEBHOOK_SECRET", "rahasia_gymmate_super_aman_123")

# Midtrans credentials (sandbox) – set in .env
MIDTRANS_SERVER_KEY = os.getenv("MIDTRANS_SERVER_KEY", "")
MIDTRANS_IS_PRODUCTION = os.getenv("MIDTRANS_IS_PRODUCTION", "false").lower() == "true"
MIDTRANS_VIP_PRICE = int(os.getenv("MIDTRANS_VIP_PRICE", "50000"))
PAYMENT_CALLBACK_URL = os.getenv(
    "PAYMENT_CALLBACK_URL", "https://202.155.143.185:23054/webhook/qris"
)
# Xendit optional – not used currently
XENDIT_API_KEY = os.getenv("XENDIT_API_KEY", "")

# Validasi
if not TELEGRAM_TOKEN:
    raise ValueError("❌ TELEGRAM_TOKEN belum diisi di file .env!")
if not GROQ_API_KEY:
    raise ValueError("❌ GROQ_API_KEY belum diisi di file .env!")

# --- KONFIGURASI LAINNYA ---
COOKIES_FILE = "cookies.txt"
DB_PATH = "bot_history.db"
BATAS_UKURAN_VIDEO = 49 * 1024 * 1024

RATE_LIMIT_MAX = 15
RATE_LIMIT_WINDOW = 60
CHAT_HISTORY_LIMIT = 20
CHAT_MAX_MESSAGES = 40

# Prioritas model Groq (Dari yang paling pinter ke paling cepet)
PRIORITAS_MODEL = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
]

BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
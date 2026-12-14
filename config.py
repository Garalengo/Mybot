import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_BASE_URL = os.getenv("OPENAI_BASE_URL", "https://gen.pollinations.ai/v1")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "openai/gpt-5.4-nano")
PAYMENT_CARD = os.getenv("PAYMENT_CARD", "ЮMoney: (укажи карту/кошелёк в Render Environment → PAYMENT_CARD)")

POLLINATIONS_API_KEY = os.getenv("POLLINATIONS_API_KEY", "")
POLLINATIONS_BASE_URL = os.getenv("POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")
POLLINATIONS_MODEL = os.getenv("POLLINATIONS_MODEL", "openai/gpt-5.4-nano")

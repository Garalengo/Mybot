import logging
import re

from tools_lib import run_tool

logger = logging.getLogger(__name__)

_MATH_RE = re.compile(r"^[\d\s\+\-\*/\.\(\)\^%]+$")

_WEATHER_TRIGGERS = ("погод", "температур", "дожд", "снег", "ветер")
_CRYPTO_TRIGGERS = ("биткоин", "битк", "bitcoin", "btc", "эфир", "ethereum", "eth", "солана", "solana", "dogecoin", "доги", "doge", "крипт", "ripple", "xrp", "binance")
_SEARCH_TRIGGERS = ("найди", "поищи", "погугли", "загугли", "новости", "что нового", "что случилось")

_COIN_ALIASES = [
    ("биткоин", "bitcoin"), ("битк", "bitcoin"), ("bitcoin", "bitcoin"), ("btc", "bitcoin"),
    ("эфир", "ethereum"), ("ethereum", "ethereum"), ("eth", "ethereum"),
    ("солана", "solana"), ("solana", "solana"),
    ("доги", "dogecoin"), ("dogecoin", "dogecoin"), ("doge", "dogecoin"),
    ("рипл", "ripple"), ("xrp", "ripple"),
    ("bnb", "binancecoin"), ("бнб", "binancecoin"),
]


def needs_tools(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t or len(t) > 400:
        return False
    stripped = t.replace("сколько будет", "").replace("посчитай", "").replace("вычисли", "").strip()
    if _MATH_RE.match(stripped) and any(ch.isdigit() for ch in stripped):
        return True
    if any(k in t for k in _WEATHER_TRIGGERS):
        return True
    if any(k in t for k in _CRYPTO_TRIGGERS):
        return True
    if any(t.startswith(w) for w in ("найди", "поищи", "погугли", "загугли")) or "новости" in t or "что нового" in t:
        return True
    return False


def _normalize_city(city: str) -> str:
    city = (city or "").strip(" ?!.,")
    if len(city) > 4 and city.endswith(("е", "и", "ы", "у", "ю")):
        return city[:-1]
    return city


def _extract_city_weather(text: str) -> str:
    t = (text or "").strip()
    stop = {"завтра", "сегодня", "вечером", "утром", "днем", "ночью", "сейчас", "пожалуйста", "какая", "какой", "будет"}
    matches = re.findall(r"(?:в|во)\s+([A-Za-zА-Яа-яЁё][A-Za-zА-Яа-яЁё\-]{1,40})", t, re.IGNORECASE)
    for m in matches:
        low = m.lower()
        if low in stop:
            continue
        return _normalize_city(m)
    return ""

def _extract_coin(low: str) -> str:
    for alias, cid in _COIN_ALIASES:
        if alias in low:
            return cid
    return ""


def _extract_search_query(text: str) -> str:
    t = text.strip()
    low = t.lower()
    for p in ("найди", "поищи", "погугли", "загугли"):
        if low.startswith(p):
            q = t[len(p):].strip(" :,-?!")
            return q[:200] if q else ""
    m = re.search(r"новости\s+(?:про|о|по)?\s*(.+)", t, re.IGNORECASE)
    if m:
        return ("новости " + m.group(1).strip())[:200]
    if "что нового" in low or "что случилось" in low:
        return t[:200]
    return ""


async def get_tool_context(text: str) -> str:
    t = (text or "").strip()
    if not t or len(t) > 400:
        return ""
    low = t.lower()
    parts = []

    stripped = t.replace("сколько будет", "").replace("посчитай", "").replace("вычисли", "").strip()
    if _MATH_RE.match(stripped) and any(ch.isdigit() for ch in stripped):
        try:
            res = await run_tool("calculate", {"expression": stripped})
            if res and "ошибка" not in str(res).lower():
                return f"Калькулятор: {res}"
        except Exception as e:
            logger.warning(f"calc err: {e}")

    if any(k in low for k in _WEATHER_TRIGGERS):
        city = _extract_city_weather(t)
        if city:
            try:
                res = await run_tool("get_weather", {"city": city})
                if res:
                    parts.append(f"Погода ({city}): {res}")
            except Exception as e:
                logger.warning(f"weather err: {e}")

    if any(k in low for k in _CRYPTO_TRIGGERS):
        coin = _extract_coin(low)
        if coin:
            try:
                res = await run_tool("get_crypto_price", {"coin": coin})
                if res:
                    parts.append(f"Криптовалюта: {res}")
            except Exception as e:
                logger.warning(f"crypto err: {e}")

    if any(low.startswith(w) for w in ("найди", "поищи", "погугли", "загугли")) or "новости" in low or "что нового" in low:
        q = _extract_search_query(t)
        if q:
            try:
                res = await run_tool("web_search", {"query": q})
                if res:
                    parts.append(f"Веб-поиск «{q}»:" + chr(10) + str(res)[:1200])
            except Exception as e:
                logger.warning(f"search err: {e}")

    return (chr(10) + chr(10)).join(parts)


async def ask_with_tools(messages, max_tokens=800):
    # Совместимость со старым вызовом: Gemini tools API больше не используется (давал 400).
    return None

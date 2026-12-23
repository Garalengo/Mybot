import logging
import re
import urllib.parse
from datetime import datetime, timezone, timedelta

import aiohttp
from bs4 import BeautifulSoup
from aiogram import types
from aiogram.filters import Command

logger = logging.getLogger(__name__)


def _minsk_now():
    return datetime.now(timezone(timedelta(hours=3)))


def get_time_text():
    now = _minsk_now()
    days = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    return (
        f"🕒 Сейчас <b>{now.strftime('%d.%m.%Y')} ({days[now.weekday()]}), "
        f"{now.strftime('%H:%M')}</b> по Минску (UTC+3)"
    )


async def get_nbrb_rates():
    headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36",
               "Accept": "application/json"}
    # 1) официальный НБРБ
    try:
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get("https://api.nbrb.by/exrates/rates?periodicity=0", timeout=15) as r:
                if r.status == 200:
                    data = await r.json()
                    usd = next((x for x in data if x.get("Cur_Abbreviation") == "USD"), None)
                    eur = next((x for x in data if x.get("Cur_Abbreviation") == "EUR"), None)
                    rub = next((x for x in data if x.get("Cur_Abbreviation") == "RUB"), None)
                    lines = []
                    if usd: lines.append(f"USD: {usd['Cur_OfficialRate']:.4f} BYN")
                    if eur: lines.append(f"EUR: {eur['Cur_OfficialRate']:.4f} BYN")
                    if rub:
                        scale = rub.get("Cur_Scale") or 100
                        lines.append(f"{scale} RUB: {rub['Cur_OfficialRate']:.4f} BYN")
                    if lines:
                        logger.info("nbrb ok: " + "; ".join(lines))
                        return "💵 Курс НБРБ (Беларусь): " + "; ".join(lines)
                else:
                    logger.warning(f"nbrb HTTP {r.status}")
    except Exception as e:
        logger.warning(f"nbrb fail: {e}")

    # 2) запасной: open.er-api.com (USD -> BYN)
    try:
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get("https://open.er-api.com/v6/latest/USD", timeout=15) as r:
                if r.status == 200:
                    data = await r.json()
                    rates = data.get("rates") or {}
                    byn = rates.get("BYN")
                    eur = rates.get("EUR")
                    if byn:
                        parts = [f"USD: {byn:.4f} BYN"]
                        if eur:
                            eur_byn = byn / eur
                            parts.append(f"EUR: {eur_byn:.4f} BYN")
                        logger.info("er-api ok: " + "; ".join(parts))
                        return "💵 Курс валют (Беларусь, рыночный): " + "; ".join(parts)
    except Exception as e:
        logger.warning(f"er-api fail: {e}")

    return None


async def get_cbr_rates():
    headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36"}
    # 1) официальный ЦБ РФ (зеркало)
    try:
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get("https://www.cbr-xml-daily.ru/daily_json.js", timeout=15) as r:
                if r.status == 200:
                    data = await r.json()
                    usd = data["Valute"]["USD"]["Value"]
                    eur = data["Valute"]["EUR"]["Value"]
                    logger.info(f"cbr ok: USD {usd:.2f} RUB, EUR {eur:.2f} RUB")
                    return f"💵 Курс ЦБ РФ: доллар {usd:.2f} ₽, евро {eur:.2f} ₽"
                else:
                    logger.warning(f"cbr HTTP {r.status}")
    except Exception as e:
        logger.warning(f"cbr fail: {e}")

    # 2) fallback: open.er-api.com (USD -> RUB)
    try:
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get("https://open.er-api.com/v6/latest/USD", timeout=15) as r:
                if r.status == 200:
                    data = await r.json()
                    rub = (data.get("rates") or {}).get("RUB")
                    eur = (data.get("rates") or {}).get("EUR")
                    if rub:
                        parts = [f"доллар {rub:.2f} ₽"]
                        if eur:
                            parts.append(f"евро {rub/eur:.2f} ₽")
                        logger.info("cbr fallback (er-api) ok: " + "; ".join(parts))
                        return "💵 Курс валют (РФ, рыночный): " + ", ".join(parts)
    except Exception as e:
        logger.warning(f"er-api RUB fail: {e}")

    return None


async def get_weather(city: str):
    try:
        async with aiohttp.ClientSession() as s:
            geo_url = (
                "https://geocoding-api.open-meteo.com/v1/search?"
                f"name={urllib.parse.quote(city)}&count=1&language=ru"
            )
            async with s.get(geo_url, timeout=10) as r:
                geo = await r.json()
            if not geo.get("results"):
                return None
            lat = geo["results"][0]["latitude"]
            lon = geo["results"][0]["longitude"]
            name = geo["results"][0]["name"]
            w_url = (
                f"https://api.open-meteo.com/v1/forecast?"
                f"latitude={lat}&longitude={lon}&current_weather=true"
            )
            async with s.get(w_url, timeout=10) as r:
                w = await r.json()
            cw = w.get("current_weather", {})
            return (
                f"🌤 Погода в {name}: температура {cw.get('temperature')}°C, "
                f"ветер {cw.get('windspeed')} км/ч"
            )
    except Exception as e:
        logger.error(f"weather: {e}")
        return None


async def wiki_search(query: str, lang: str = "ru"):
    """Поиск в Википедии + выдержки из статей."""
    headers = {"User-Agent": "DonbryiBot/1.0 (https://t.me/DonbryiBot; contact: @idobrynia)"}
    try:
        # 1) поиск статей
        s_url = (
            f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search"
            f"&srsearch={urllib.parse.quote(query)}&format=json&srlimit=3"
        )
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get(s_url, timeout=10) as r:
                data = await r.json()
        hits = data.get("query", {}).get("search", [])
        if not hits:
            return None

        lines = []
        for h in hits:
            title = h.get("title")
            # 2) получаем краткое содержание (intro)
            e_url = (
                f"https://{lang}.wikipedia.org/w/api.php?action=query&prop=extracts"
                f"&exintro&explaintext&titles={urllib.parse.quote(title)}&format=json"
            )
            async with aiohttp.ClientSession(headers=headers) as s:
                async with s.get(e_url, timeout=10) as r:
                    ed = await r.json()
            pages = ed.get("query", {}).get("pages", {})
            extract = ""
            for p in pages.values():
                extract = p.get("extract", "")[:300]
                break
            if extract:
                lines.append(f"• <b>{title}</b>: {extract}")
            else:
                snippet = re.sub(r"<[^>]+>", "", h.get("snippet", ""))[:150]
                lines.append(f"• <b>{title}</b>: {snippet}")
        return "📚 Из Википедии:\n" + "\n".join(lines)
    except Exception as e:
        logger.error(f"wiki_search: {e}")
        return None


async def web_search(query: str):
    # 1) сначала Википедия (для вопросов "кто такой", "что такое", "найди")
    wiki = await wiki_search(query)
    if wiki:
        return wiki

    # 2) fallback: DuckDuckGo HTML
    try:
        url = "https://html.duckduckgo.com/html/?q=" + urllib.parse.quote(query)
        headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36"}
        async with aiohttp.ClientSession(headers=headers) as s:
            async with s.get(url, timeout=15) as r:
                html_text = await r.text()
        soup = BeautifulSoup(html_text, "html.parser")
        links = []
        for a in soup.select("a.result__a")[:4]:
            title = a.get_text(" ", strip=True)
            href = a.get("href")
            if href and title:
                links.append(f"• {title[:120]} — {href}")
        if links:
            return "🔍 Результаты поиска:\n" + "\n".join(links)
    except Exception as e:
        logger.warning(f"ddg html: {e}")
    return None


async def get_context_for_query(user_message: str) -> str:
    """Определяет интент и возвращает блок актуальных данных для LLM."""
    u = (user_message or "").lower().strip()
    parts = []

    # время
    _time_match = (
        any(w in u for w in ("который час", "текущее время", "время сейчас",
                             "сколько времени", "какое сейчас время"))
        or (("час" in u or "врем" in u) and any(w in u for w in ("сколько", "котор", "щас", "сейчас", "какое")))
    )
    if _time_match:
        parts.append(get_time_text())

    # курсы валют
    if any(w in u for w in ("курс", "доллар", "евро", "валют", "рубл", "цб", "нбрб", "бакс", "usd", "eur")):
        nbrb = await get_nbrb_rates()
        if nbrb:
            parts.append(nbrb + " (официальный НБРБ, Беларусь; в банках может отличаться на 1-3%)")
        cbr = await get_cbr_rates()
        if cbr:
            parts.append(cbr + " (ЦБ РФ, Россия)")

    # погода
    if "погод" in u:
        m = re.search(r'погод\w*\s+(?:в|во|на)?\s*([А-Яа-яA-Za-z\-]+)', user_message)
        city = m.group(1).strip() if m else "Минск"
        w = await get_weather(city)
        if w:
            parts.append(w)

    # поиск
    if (u.startswith("найди ") or u.startswith("поиск ") or u.startswith("что такое ")
            or u.startswith("кто такой ") or u.startswith("кто такая ") or "новости" in u):
        q = user_message
        for p in ("найди ", "поиск ", "что такое ", "кто такой ", "кто такая "):
            if u.startswith(p):
                q = user_message[len(p):].strip()
                break
        s = await web_search(q)
        if s:
            parts.append(s)

    return "\n\n".join(parts)


def register_world_info(dp, bot):
    @dp.message(Command("time"))
    async def cmd_time(message: types.Message):
        await message.answer(get_time_text(), parse_mode="HTML")

    @dp.message(Command("currency"))
    async def cmd_currency(message: types.Message):
        nbrb = await get_nbrb_rates()
        await message.answer(nbrb or "❌ Не удалось получить курс.", parse_mode="HTML")

    @dp.message(Command("weather"))
    async def cmd_weather(message: types.Message):
        parts = (message.text or "").split(maxsplit=1)
        city = parts[1].strip() if len(parts) > 1 else "Минск"
        w = await get_weather(city)
        await message.answer(w or "❌ Не удалось получить погоду.", parse_mode="HTML")

    @dp.message(Command("search"))
    async def cmd_search(message: types.Message):
        q = (message.text or "").replace("/search", "", 1).strip()
        if not q:
            await message.answer("Использование: <code>/search запрос</code>", parse_mode="HTML")
            return
        s = await web_search(q)
        await message.answer(s or "❌ Ничего не нашёл.", parse_mode="HTML")

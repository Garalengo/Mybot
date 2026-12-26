import logging
import time
import urllib.parse
import aiohttp
from aiogram import types
from aiogram.filters import Command, StateFilter

logger = logging.getLogger(__name__)
NL = chr(10)
_WIKI_MEM = {}
_WIKI_TTL = 6 * 3600

SKIP_WORDS = {
    "привет", "хай", "здарова", "ку", "ок", "окей", "да", "нет", "спасибо",
    "тест", "пока", "добрый", "бот", "меню", "э", "а", "у", "хм"
}


def _norm_query(q: str) -> str:
    return " ".join((q or "").strip().lower().split())


def _should_lookup(text: str) -> bool:
    t = _norm_query(text)
    if len(t) < 3:
        return False
    if t in SKIP_WORDS:
        return False
    if all(not ch.isalnum() for ch in t):
        return False
    return True


async def _fetch_wiki(lang: str, query: str, timeout: float = 1.2):
    url = f"https://{lang}.wikipedia.org/w/api.php"
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrlimit": "1",
        "prop": "extracts|info",
        "exintro": "1",
        "explaintext": "1",
        "inprop": "url",
        "redirects": "1",
    }
    headers = {
        "User-Agent": "DonbryiBot/3.0 (https://t.me/DonbryiBot; contact: @idobrynia)"
    }
    try:
        timeout_cfg = aiohttp.ClientTimeout(total=timeout)
        async with aiohttp.ClientSession(timeout=timeout_cfg) as session:
            async with session.get(url, params=params, headers=headers) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json(content_type=None)
        pages = (data.get("query") or {}).get("pages") or {}
        for _, page in pages.items():
            title = (page.get("title") or "").strip()
            extract = (page.get("extract") or "").strip()
            fullurl = page.get("fullurl") or (
                f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
            )
            if extract and len(extract) >= 25:
                extract = " ".join(extract.split())
                if len(extract) > 900:
                    extract = extract[:900].rsplit(" ", 1)[0] + "…"
                return title, extract, fullurl
    except Exception as e:
        logger.warning(f"wiki {lang} err: {e}")
    return None


async def wiki_lookup(query: str, mm=None):
    q = _norm_query(query)
    if not q:
        return None
    now = time.time()
    mem = _WIKI_MEM.get(q)
    if mem and now - mem["ts"] < _WIKI_TTL:
        return mem["data"]
    if mm:
        try:
            cached = mm.cache_get(f"wiki:v2:{q}")
            if cached:
                return cached
        except Exception:
            pass
    res = await _fetch_wiki("ru", query, timeout=1.3)
    if not res:
        res = await _fetch_wiki("en", query, timeout=1.3)
    if res:
        title, extract, url = res
        block = f"Статья: {title}{NL}{extract}{NL}Ссылка: {url}"
        _WIKI_MEM[q] = {"ts": now, "data": block}
        if mm:
            try:
                mm.cache_set(f"wiki:v2:{q}", block, ttl=_WIKI_TTL)
            except Exception:
                pass
        return block
    return None


async def get_wiki_context(query: str, mm=None) -> str:
    if not _should_lookup(query):
        return ""
    try:
        block = await wiki_lookup(query, mm=mm)
        return block or ""
    except Exception as e:
        logger.warning(f"get_wiki_context err: {e}")
        return ""


def register_wiki(dp, bot, mm):
    @dp.message(Command("wiki"), StateFilter("*"))
    async def cmd_wiki(message: types.Message):
        parts = (message.text or "").split(maxsplit=1)
        query = parts[1].strip() if len(parts) > 1 else ""
        if not query:
            await message.answer("Использование: <code>/wiki Альберт Эйнштейн</code>", parse_mode="HTML")
            return
        status = await message.answer("🔎 Ищу в Википедии...")
        block = await wiki_lookup(query, mm=mm)
        if not block:
            await status.edit_text("❌ Ничего не нашёл в Википедии.")
            return
        lines = block.splitlines()
        title = lines[0].replace("Статья: ", "") if lines else query
        url = lines[-1].replace("Ссылка: ", "") if lines else ""
        text = NL.join(lines[1:-1])
        msg = f"📚 <b>{title}</b>{NL}{NL}<blockquote>{text}</blockquote>{NL}<a href='{url}'>Читать в Википедии</a>"
        await status.edit_text(msg, parse_mode="HTML", disable_web_page_preview=False)

    logger.info("✅ Wiki module loaded: /wiki + auto-enrichment")

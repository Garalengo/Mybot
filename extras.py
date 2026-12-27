import asyncio
import html
import logging
import os
import random
import re
import time
import urllib.parse
from datetime import datetime

import aiohttp
from aiogram import types, F
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile
)
from openai import AsyncOpenAI

import config
from fmt import safe_format, format_text, repair_html, to_plain
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147
ADMIN_USERNAME = "idobrynia"
BOT_LINK = "https://t.me/DonbryiBot"

NL = chr(10)


async def _translate_pic_prompt(mm, prompt: str) -> str:
    if not prompt:
        return prompt
    non_ascii = sum(1 for c in prompt if ord(c) > 127)
    if non_ascii == 0:
        return prompt
    try:
        import hashlib
        tr_key = f"tr_v2:{hashlib.md5(prompt.lower().encode()).hexdigest()}"
        cached = mm.cache_get(tr_key) if mm else None
        if cached and sum(1 for c in cached if ord(c) > 127) == 0:
            return cached
        ans = ""
        try:
            ans, _ = await asyncio.wait_for(
                llm_router.chat([
                    {"role": "system", "content": "Translate the user's image prompt to English for an AI image generator. Keep names and places in English transliteration. Output ONLY the English prompt, no quotes, no explanations."},
                    {"role": "user", "content": prompt}
                ], max_tokens=200),
                timeout=15,
            )
        except Exception:
            ans = ""
        ans = (ans or "").strip().strip('"').strip("'")
        if not ans or sum(1 for c in ans if ord(c) > 127) > 0:
            try:
                ans2, _ = await llm_router.chat([
                    {"role": "user", "content": "Translate to English only, no extra words: " + prompt}
                ], max_tokens=200, prefer="gemini")
                ans = (ans2 or ans).strip().strip('"').strip("'")
            except Exception:
                pass
        if ans and sum(1 for c in ans if ord(c) > 127) == 0:
            if mm:
                try:
                    mm.cache_set(tr_key, ans, ttl=86400 * 7)
                except Exception:
                    pass
            return ans
        return prompt
    except Exception:
        return prompt


_feed = {}
_warn = {}
_pic_cache = {}

poll_ai = AsyncOpenAI(
    api_key=getattr(config, "POLLINATIONS_API_KEY", "") or "empty",
    base_url=getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1"),
    timeout=60.0,
)


def _pic_caption(prompt: str, provider: str, elapsed: float, footer: str = "") -> str:
    elapsed_txt = f"{elapsed:.1f}с" if elapsed < 10 else f"{elapsed:.0f}с"
    lines = [
        f"🎨 <b>{html.escape(prompt[:250])}</b>",
        "",
        f"<blockquote>✨ <b>{html.escape(str(provider))}</b> · ⏱ <b>{elapsed_txt}</b></blockquote>",
    ]
    if footer:
        lines.append(footer)
    return NL.join(lines)


def pic_kb(prompt: str):
    import hashlib
    h = hashlib.md5(prompt.encode("utf-8")).hexdigest()[:14]
    _pic_cache[h] = prompt
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 Другой вариант", callback_data=f"picre:{h}"),
         InlineKeyboardButton(text="📤 Поделиться", callback_data=f"picsh:{h}")],
    ])


def share_kb(text=""):
    share = "https://t.me/share/url?url=" + urllib.parse.quote(BOT_LINK) + "&text=" + urllib.parse.quote((text or "Глянь, какой бот!")[:120])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📤 Поделиться", url=share)]
    ])


def _think_label(think_ms, action="chat"):
    if not think_ms or think_ms <= 0:
        return ""
    s = think_ms / 1000.0
    if action == "pic":
        return f"🎨 <i>Рисовал {s:.1f}с</i>" if s < 10 else f"🎨 <i>Рисовал {s:.0f}с</i>"
    if s < 0.5:
        return "⚡ <i>Мгновенно</i>"
    if s < 2:
        return f"🧠 <i>Думал {s:.1f}с</i>"
    if s < 10:
        return f"🤔 <i>Размышлял {s:.1f}с</i>"
    return f"🐢 <i>Тупил {s:.0f}с</i>"


def build_footer(mm, uid, xp_gain=0, provider=None, think_ms=0, action="chat"):
    left = mm.get_requests_left(uid)
    left_daily, extra, total = left
    vip = mm.is_premium(uid)
    lines = []
    lines.append("━━━━━━━━━━━━━━━━━")
    tag = "💎 <b>VIP</b>" if vip else "🎫"
    if extra:
        lines.append(f"{tag} · <b>{total}</b> ⚡ <i>({left_daily} дн. + {extra} доп.)</i>")
    else:
        lines.append(f"{tag} · <b>{total}</b> ⚡ <i>(дневных: {left_daily})</i>")
    if xp_gain:
        u = mm.get_user_data(uid)
        lines.append(f"⭐ <b>+{xp_gain} XP</b> · <i>всего {u.get('xp', 0)}</i>")
    label = _think_label(think_ms, action=action)
    if label:
        lines.append(label)
    if provider:
        if provider == "groq":
            emoji = "⚡"
        elif provider == "gemini":
            emoji = "🧠"
        else:
            emoji = "🌸"
        lines.append(f"{emoji} <i>{provider.title()}</i>")
    lines.append("━━━━━━━━━━━━━━━━━")
    return "<blockquote>" + NL.join(lines) + "</blockquote>"

async def broadcast_all(bot, mm, text, exclude_id=None):
    for uid in list(mm.memory.keys()):
        if exclude_id and uid == exclude_id:
            continue
        try:
            await bot.send_message(uid, text, parse_mode="HTML")
            await asyncio.sleep(0.05)
        except Exception:
            pass


def _discount_active(mm):
    if not mm:
        return 0
    e = mm.get_economy()
    d = int(e.get("discount", 0) or 0)
    if d <= 0:
        return 0
    until = e.get("discount_until", "")
    if until:
        try:
            if datetime.strptime(until, "%Y-%m-%d").date() < datetime.now().date():
                return 0
        except Exception:
            pass
    return d


async def send_shop_premium(message: types.Message, mm=None):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📩 Написать создателю @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}")]
    ])
    card = html.escape(getattr(config, "PAYMENT_CARD", "—"))
    disc = _discount_active(mm)
    base_prices = [(3, 50), (7, 100), (14, 180), (30, 300)]
    price_lines = []
    for days, price in base_prices:
        new_price = round(price * (100 - disc) / 100) if disc else price
        if disc and new_price != price:
            price_lines.append(f"• {days} дн. — <s>{price} ₽</s> <b>{new_price} ₽</b>")
        else:
            price_lines.append(f"• {days} дн. — <b>{price} ₽</b>")
    prices_text = NL.join(price_lines)
    disc_text = f"{NL}🔥 <b>Скидка {disc}%</b> активна!" if disc else ""
    text = NL.join([
        "💎 <b>VIP подписка</b>",
        "",
        "<blockquote>",
        "♾ <b>x2 лимит запросов</b>",
        "⭐ <b>XP x2</b>",
        "⚡ <b>Антифлуд 0.3с</b> и 30% шанс не тратить запрос",
        "</blockquote>",
        "",
        "📅 <b>Тарифы:</b>",
        f"<blockquote>{prices_text}</blockquote>{disc_text}",
        "",
        f"💳 <b>Реквизиты:</b>{NL}<blockquote><code>{card}</code></blockquote>",
        "🔔 <b>Как купить:</b>",
        "<blockquote>1. Переведи сумму" + NL + "2. Напиши в ЛС @idobrynia: чек + свой ID из /profile" + NL + "3. Создатель активирует VIP</blockquote>",
    ])
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def send_shop_requests(message: types.Message, mm=None):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📩 Написать создателю @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}")]
    ])
    card = html.escape(getattr(config, "PAYMENT_CARD", "—"))
    req_price = 0.50
    if mm:
        try:
            req_price = float(mm.get_economy().get("req_price", "0.50") or "0.50")
        except Exception:
            req_price = 0.50
    packs = [5, 10, 30, 50, 100]
    lines = []
    for qty in packs:
        cost = qty * req_price
        cost_str = f"{int(cost)} ₽" if cost == int(cost) else f"{cost:.2f} ₽"
        lines.append(f"• {qty} — <b>{cost_str}</b>")
    packs_text = NL.join(lines)
    text = NL.join([
        "⚡ <b>Покупка запросов</b>",
        "",
        f"<blockquote>Цена: <b>{req_price:g} ₽ за 1 запрос</b>{NL}Сохраняются навсегда, тратятся при исчерпании дневного лимита.</blockquote>",
        "",
        "📦 <b>Пакеты:</b>",
        f"<blockquote>{packs_text}{NL}• или любое количество по цене за 1 шт.</blockquote>",
        "",
        f"💳 <b>Реквизиты:</b>{NL}<blockquote><code>{card}</code></blockquote>",
        "🔔 <b>Как купить:</b>",
        "<blockquote>1. Переведи сумму" + NL + "2. Напиши @idobrynia: чек + ID + сколько запросов" + NL + "3. Создатель начислит</blockquote>",
    ])
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def start_pic_flow(message: types.Message, state: FSMContext = None):
    if state is not None:
        try:
            await state.set_state(ExtrasStates.pic_wait)
        except Exception:
            pass
    text = NL.join([
        "🎨 <b>Напиши, что нарисовать</b>",
        "<blockquote>Опиши сцену, стиль, свет или настроение — я всё сделаю сам.</blockquote>",
    ])
    await message.answer(text, parse_mode="HTML")


async def send_animated(message, html_text, reply_markup=None, delay=0.4, steps=5):
    plain = re.sub(r'<[^>]+>', '', html_text or '')
    plain = html.unescape(plain)
    if not plain.strip():
        return await message.answer(html_text, parse_mode="HTML", reply_markup=reply_markup)
    if len(plain) <= 90:
        try:
            return await message.answer(html_text, parse_mode="HTML", reply_markup=reply_markup)
        except Exception:
            return await message.answer(plain, reply_markup=reply_markup)
    steps = max(2, min(steps, 7))
    first_len = max(1, len(plain) // (steps + 1))
    sent = await message.answer(plain[:first_len])
    shown = first_len
    step = max(1, (len(plain) - first_len) // steps)
    for _ in range(steps):
        if shown >= len(plain):
            break
        shown = min(len(plain), shown + step)
        await asyncio.sleep(delay)
        try:
            await sent.edit_text(plain[:shown])
        except Exception:
            pass
    await asyncio.sleep(delay * 0.6)
    _safe_html = repair_html(html_text)
    try:
        await sent.edit_text(_safe_html, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:
        try:
            await sent.edit_text(to_plain(re.sub(r"<[^>]+>", "", html_text)), reply_markup=reply_markup)
        except Exception:
            pass
    return sent


class ExtrasStates(StatesGroup):
    pic_wait = State()


def register_extras(dp, bot, mm, ai):

    class FloodMiddleware(BaseMiddleware):
        async def __call__(self, handler, event, data):
            if isinstance(event, types.Message) and event.from_user:
                uid = event.from_user.id
                if uid != ADMIN_ID:
                    now = time.time()
                    interval = 0.3 if mm.is_premium_peek(uid) else 1.5
                    if now - _feed.get(uid, 0) < interval:
                        if now - _warn.get(uid, 0) > 10:
                            _warn[uid] = now
                            try:
                                await event.answer("⏳ Не так быстро, дай подумать пару секунд.")
                            except Exception:
                                pass
                        return
                    _feed[uid] = now
            return await handler(event, data)

    dp.message.outer_middleware(FloodMiddleware())

    @dp.errors()
    async def errors_handler(event: types.ErrorEvent):
        try:
            exc = event.exception
            _s = str(exc).lower()
            if "no text in the message to edit" in _s or "message to edit not found" in _s or "message can't be edited" in _s:
                logger.debug(f"edit_text skipped: {exc}")
                return
            logger.error(f"Global error: {exc}")
            _update = getattr(event, "update", None)
            _msg = getattr(_update, "message", None) if _update else None
            _cb = getattr(_update, "callback_query", None) if _update else None
            if _msg:
                try:
                    await _msg.answer("⚠️ Произошла ошибка. Попробуй ещё раз.")
                except Exception:
                    pass
            elif _cb:
                try:
                    await _cb.answer("⚠️ Произошла ошибка", show_alert=True)
                except Exception:
                    pass
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"⚠️ <b>Ошибка в боте</b>{NL}<blockquote><code>{type(exc).__name__}: {html.escape(str(exc)[:300])}</code></blockquote>",
                    parse_mode="HTML"
                )
            except Exception:
                pass
        except Exception:
            pass

    @dp.message(Command("premium"))
    async def cmd_premium(message: types.Message):
        await send_shop_premium(message, mm)

    @dp.message(Command("buy"))
    async def cmd_buy(message: types.Message):
        await send_shop_requests(message, mm)

    @dp.message(Command("read"))
    async def cmd_read(message: types.Message):
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid):
            text = NL.join([
                "⚠️ <b>Лимит исчерпан!</b>",
                "<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
            ])
            await message.answer(text, parse_mode="HTML")
            return
        m = re.search(r"https?://\S+", message.text or "")
        if not m:
            await message.answer("Формат: <code>/read https://example.com</code>", parse_mode="HTML")
            return
        url = m.group(0)
        status = await message.answer("🔎 Читаю ссылку...")
        try:
            from bs4 import BeautifulSoup
            async with aiohttp.ClientSession() as s:
                async with s.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"}) as r:
                    html_doc = await r.text()
            soup = BeautifulSoup(html_doc, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            text = " ".join(soup.get_text(" ").split())[:3000]
            if not text:
                raise Exception("на странице нет текста")
            _t0 = time.time()
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый. Перескажи статью ОЧЕНЬ кратко (2-3 пункта, до 4 предложений), с сарказмом, выделяй **важное**. Без ### и длинных списков."},
                {"role": "user", "content": f"Ссылка: {url}{NL}{NL}Текст:{NL}{text}"}
            ], max_tokens=800, prefer=(mm.get_setting("preferred_provider") or None))
            _think_ms = int((time.time() - _t0) * 1000)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider, think_ms=_think_ms)
            try:
                await status.delete()
            except Exception:
                pass
            await send_animated(message, f"📄 <b>Кратко о ссылке:</b>{NL}{safe_format(answer)}{NL}{footer}", reply_markup=share_kb(url))
        except Exception as e:
            await status.edit_text(f"😔 Не смог прочитать: {e}")

    @dp.callback_query(F.data.startswith("picsz:") | F.data.startswith("picst:"))
    async def on_old_pic_cb(cb: CallbackQuery, state: FSMContext):
        await cb.answer()
        await start_pic_flow(cb.message, state)

    async def _run_pic_generation(chat_id, uid, prompt, reply_to=None, status_msg=None):
        if not mm.check_and_increment_limit(uid, amount=2):
            text = NL.join([
                "⚠️ <b>Нужно 2 запроса на картинку!</b>",
                "<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
            ])
            if status_msg:
                try:
                    await status_msg.edit_text(text, parse_mode="HTML")
                except Exception:
                    pass
            elif reply_to:
                await reply_to.answer(text, parse_mode="HTML")
            return

        if status_msg is None:
            status_msg = await bot.send_message(chat_id, "🎨 <i>Рисую...</i>", parse_mode="HTML")

        english_prompt = await _translate_pic_prompt(mm, prompt)

        try:
            from image_gen import generate_image_meta
        except Exception:
            generate_image_meta = None

        if generate_image_meta:
            img_bytes, provider, elapsed = await generate_image_meta(english_prompt, width=1024, height=1024)
        else:
            from image_gen import generate_image
            t0 = time.time()
            img_bytes = await generate_image(english_prompt, width=1024, height=1024)
            provider = "AI"
            elapsed = time.time() - t0

        if not img_bytes:
            await status_msg.edit_text("😔 <i>Не получилось сгенерировать картинку. Попробуй ещё раз чуть позже.</i>", parse_mode="HTML")
            return

        d = mm.get_user_data(uid)
        d["xp"] = d.get("xp", 0) + 1
        mm.save_memory()

        footer = build_footer(mm, uid, 1)
        caption = _pic_caption(prompt, provider or "AI", elapsed, footer)
        photo = BufferedInputFile(img_bytes, filename="pic.jpg")
        try:
            await status_msg.delete()
        except Exception:
            pass
        await bot.send_photo(
            chat_id=chat_id,
            photo=photo,
            caption=caption,
            reply_markup=pic_kb(prompt),
            parse_mode="HTML",
        )
        try:
            mm.add_my_image(uid, prompt)
            import hashlib
            h = hashlib.md5(prompt.encode("utf-8")).hexdigest()[:14]
            mm.cache_set(f"picp:{h}", prompt, ttl=86400 * 7)
        except Exception:
            pass

    @dp.message(Command("pic"), StateFilter("*"))
    @dp.message(Command("image"), StateFilter("*"))
    async def cmd_pic_start(message: types.Message, state: FSMContext):
        await start_pic_flow(message, state)

    @dp.message(ExtrasStates.pic_wait, F.text)
    async def on_pic_prompt(message: types.Message, state: FSMContext):
        await state.clear()
        uid = message.from_user.id
        prompt = (message.text or "").strip()
        if not prompt:
            return
        status = await message.answer("🎨 <i>Рисую...</i>", parse_mode="HTML")
        await _run_pic_generation(message.chat.id, uid, prompt, reply_to=message, status_msg=status)

    @dp.callback_query(F.data.startswith("picre:"))
    async def cb_picre(cb: CallbackQuery, state: FSMContext):
        raw = cb.data.split(":", 1)[1]
        prompt = _pic_cache.get(raw) or mm.cache_get(f"picp:{raw}") or urllib.parse.unquote(raw)
        await cb.answer("🔁 Рисую другой вариант...")
        status = await cb.message.answer("🎨 <i>Рисую другой вариант...</i>", parse_mode="HTML")
        await _run_pic_generation(cb.message.chat.id, cb.from_user.id, prompt, reply_to=cb.message, status_msg=status)

    @dp.callback_query(F.data.startswith("picsh:"))
    async def cb_picsh(cb: CallbackQuery):
        raw = cb.data.split(":", 1)[1]
        prompt = _pic_cache.get(raw) or mm.cache_get(f"picp:{raw}") or urllib.parse.unquote(raw)
        share = "https://t.me/share/url?url=https://t.me/DonbryiBot&text=" + urllib.parse.quote("Глянь, какую картинку сделал: " + prompt[:100])
        await cb.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📤 Поделиться", url=share)]
        ]))
        await cb.answer("Открыл меню шаринга")

    @dp.message(F.voice)
    async def on_voice(message: types.Message):
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid):
            text = NL.join([
                "⚠️ <b>Лимит исчерпан!</b>",
                "<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
            ])
            await message.answer(text, parse_mode="HTML")
            return
        status = await message.answer("🎤 Слушаю...")
        try:
            file = await bot.get_file(message.voice.file_id)
            fb = await bot.download_file(file.file_path)
            data = fb.read()
            from voice_utils import gemini_transcribe
            text = await gemini_transcribe(data, mime="audio/ogg")
            if not text:
                token = os.environ.get("HF_TOKEN")
                if token:
                    try:
                        async with aiohttp.ClientSession() as s:
                            async with s.post(
                                "https://api-inference.huggingface.co/models/openai/whisper-large-v3",
                                headers={"Authorization": f"Bearer {token}", "Content-Type": "audio/ogg"},
                                data=data, timeout=60
                            ) as r:
                                res = await r.json()
                        text = res.get("text") if isinstance(res, dict) else None
                    except Exception:
                        text = None
            if not text:
                await status.edit_text("😔 Не смог разобрать голос. Попробуй ещё раз.")
                return
            _t0 = time.time()
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый, токсичный и дерзкий. Ответь ОЧЕНЬ коротко (1-2 предложения), с юмором, строго по теме."},
                {"role": "user", "content": text}
            ], max_tokens=500, prefer=(mm.get_setting("preferred_provider") or "gemini_fast"))
            _think_ms = int((time.time() - _t0) * 1000)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider, think_ms=_think_ms)
            try:
                await status.delete()
            except Exception:
                pass
            await send_animated(
                message,
                f"🎤 <i>«{html.escape(text[:200])}»</i>{NL}{safe_format(answer)}{NL}{footer}"
            )
        except Exception as e:
            try:
                await status.edit_text(f"😔 Не смог разобрать голос: {e}")
            except Exception:
                await message.answer(f"😔 Не смог разобрать голос: {e}")


    logger.info("✅ Extras загружены: магазин, антифлуд, XP 25%, /pic, /read, голосовые")

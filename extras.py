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
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile
)
from openai import AsyncOpenAI

import config
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147
ADMIN_USERNAME = "idobrynia"
BOT_LINK = "https://t.me/DonbryiBot"

_feed = {}
_warn = {}
_pic_key_dead_until = 0

poll_ai = AsyncOpenAI(
    api_key=getattr(config, "POLLINATIONS_API_KEY", "") or "empty",
    base_url=getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1"),
    timeout=60.0,
)


def share_kb(text=""):
    share = f"https://t.me/share/url?url={urllib.parse.quote(BOT_LINK)}&text={urllib.parse.quote((text or 'Глянь, какой бот!')[:120])}"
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
    tag = "💎 <b>VIP</b> (x2)" if vip else "📊"
    extra_txt = f", доп.: {extra}" if extra else ""
    lines.append(f"{tag} <b>Осталось запросов:</b> {total} <i>(дневных: {left_daily}{extra_txt})</i>")
    if xp_gain:
        u = mm.get_user_data(uid)
        lines.append(f"⭐ <b>+{xp_gain} XP!</b> <i>(всего {u.get('xp', 0)} XP)</i>")
    label = _think_label(think_ms, action=action)
    if label:
        lines.append(label)
    if provider:
        if provider == "groq":
            emoji = "⚡"
        elif provider == "gemini":
            emoji = "♊"
        else:
            emoji = "🌸"
        lines.append(f"{emoji} <i>Ответ: {provider.title()}</i>")
    return "<blockquote>" + "\n".join(lines) + "</blockquote>"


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
    prices_text = "\n".join(price_lines)
    disc_text = f"\n🔥 <b>Скидка {disc}%</b> активна!" if disc else ""
    text = (
        "💎 <b>VIP подписка</b>\n\n"
        "<blockquote>"
        "♾ <b>x2 лимит запросов</b>\n"
        "⭐ <b>XP x2</b>\n"
        "⚡ <b>Антифлуд 0.3с</b> и 30% шанс не тратить запрос"
        "</blockquote>\n\n"
        "📅 <b>Тарифы:</b>\n"
        f"<blockquote>{prices_text}</blockquote>{disc_text}\n\n"
        f"💳 <b>Реквизиты:</b>\n<blockquote><code>{card}</code></blockquote>\n"
        "🔔 <b>Как купить:</b>\n"
        "<blockquote>1. Переведи сумму\n2. Напиши в ЛС @idobrynia: чек + свой ID из /profile\n3. Создатель активирует VIP</blockquote>"
    )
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
        if cost == int(cost):
            cost_str = f"{int(cost)} ₽"
        else:
            cost_str = f"{cost:.2f} ₽"
        lines.append(f"• {qty} — <b>{cost_str}</b>")
    packs_text = "\n".join(lines)
    text = (
        "⚡ <b>Покупка запросов</b>\n\n"
        f"<blockquote>Цена: <b>{req_price:g} ₽ за 1 запрос</b>\n"
        "Сохраняются навсегда, тратятся при исчерпании дневного лимита.</blockquote>\n\n"
        "📦 <b>Пакеты:</b>\n"
        f"<blockquote>{packs_text}\n"
        "• или любое количество по цене за 1 шт.</blockquote>\n\n"
        f"💳 <b>Реквизиты:</b>\n<blockquote><code>{card}</code></blockquote>\n"
        "🔔 <b>Как купить:</b>\n"
        "<blockquote>1. Переведи сумму\n2. Напиши @idobrynia: чек + ID + сколько запросов\n3. Создатель начислит</blockquote>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def start_pic_flow(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬛ Квадрат 1024×1024", callback_data="picsz:1024x1024")],
        [InlineKeyboardButton(text="📱 Вертикаль 1024×1792", callback_data="picsz:1024x1792")],
        [InlineKeyboardButton(text="🖥 Горизонт 1792×1024", callback_data="picsz:1792x1024")],
    ])
    await message.answer("🎨 <b>Выбери размер картинки:</b>", reply_markup=kb, parse_mode="HTML")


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
    try:
        await sent.edit_text(html_text, parse_mode="HTML", reply_markup=reply_markup)
    except Exception:
        try:
            await sent.edit_text(plain, reply_markup=reply_markup)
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
            logger.error(f"Global error: {exc}")
            await bot.send_message(
                ADMIN_ID,
                f"⚠️ <b>Ошибка в боте</b>\n<blockquote><code>{type(exc).__name__}: {html.escape(str(exc)[:300])}</code></blockquote>",
                parse_mode="HTML"
            )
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
            await message.answer(
                "⚠️ <b>Лимит исчерпан!</b>\n<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
                parse_mode="HTML"
            )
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
                {"role": "user", "content": f"Ссылка: {url}\n\nТекст:\n{text}"}
            ], max_tokens=800, prefer=(mm.get_setting("preferred_provider") or None))
            _think_ms = int((time.time() - _t0) * 1000)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider, think_ms=_think_ms)
            try:
                await status.delete()
            except Exception:
                pass
            await send_animated(message, f"📄 <b>Кратко о ссылке:</b>\n<blockquote>{answer}</blockquote>\n{footer}", reply_markup=share_kb(url))
        except Exception as e:
            await status.edit_text(f"😔 Не смог прочитать: {e}")

    @dp.callback_query(F.data.startswith("picsz:"))
    async def on_picsz(cb: CallbackQuery, state: FSMContext):
        d = mm.get_user_data(cb.from_user.id)
        d["pic_size"] = cb.data.split(":")[1]
        mm.save_memory()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📷 Фото", callback_data="picst:photo"),
             InlineKeyboardButton(text="🎌 Аниме", callback_data="picst:anime")],
            [InlineKeyboardButton(text="🌆 Киберпанк", callback_data="picst:cyberpunk"),
             InlineKeyboardButton(text="🎨 Арт", callback_data="picst:art")],
            [InlineKeyboardButton(text="⚡ Быстро", callback_data="picst:fast")],
        ])
        await cb.message.edit_text(
            f"📐 Размер: <b>{d['pic_size']}</b>\nВыбери стиль:",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("picst:"))
    async def on_picst(cb: CallbackQuery, state: FSMContext):
        d = mm.get_user_data(cb.from_user.id)
        d["pic_style"] = cb.data.split(":")[1]
        mm.save_memory()
        await cb.message.edit_text(
            f"🎨 Готово!\n<blockquote>Размер: <b>{d['pic_size']}</b>\nСтиль: <b>{d['pic_style']}</b></blockquote>\nТеперь напиши, что нарисовать.",
            reply_markup=None, parse_mode="HTML"
        )
        await state.set_state(ExtrasStates.pic_wait)
        await cb.answer()

    @dp.message(ExtrasStates.pic_wait, F.text)
    async def on_pic_prompt(message: types.Message, state: FSMContext):
        global _pic_key_dead_until
        await state.clear()
        uid = message.from_user.id
        left_daily, extra, total = mm.get_requests_left(uid)
        if total < 2:
            await message.answer(
                "⚠️ <b>Нужно 2 запроса на картинку!</b>\n<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
                parse_mode="HTML"
            )
            return
        u = mm.get_user_data(uid)
        need = 2
        if left_daily >= need:
            u["daily_requests"] += need
        else:
            u["daily_requests"] += left_daily
            u["extra_requests"] -= (need - left_daily)
        mm.save_memory()

        d = u
        prompt = message.text
        _pic_t0 = time.time()
        status = await message.answer("🎨 Рисую...")

        import hashlib as _hl
        _tr_key = f"tr:{_hl.md5(prompt.lower().encode()).hexdigest()}"
        _cached_tr = mm.cache_get(_tr_key)
        if _cached_tr:
            english_prompt = _cached_tr
        else:
            try:
                trans = await poll_ai.chat.completions.create(
                    model=config.POLLINATIONS_MODEL,
                    messages=[{"role": "user", "content": (
                        "Translate to English ONLY. Keep proper names, anime titles and character names "
                        "(e.g. Escanor, Attack on Titan, Colossal Titan) in original. "
                        "Return ONLY the translated text, no quotes, no explanations. Text: " + prompt
                    )}],
                    max_completion_tokens=150
                )
                english_prompt = trans.choices[0].message.content.strip()
            except Exception:
                english_prompt = prompt
            try:
                mm.cache_set(_tr_key, english_prompt, ttl=86400 * 7)
            except Exception:
                pass

        try:
            w, h = d.get("pic_size", "1024x1024").split("x")
        except Exception:
            w, h = "1024", "1024"

        style_model = {
            "photo": "flux-realism",
            "anime": "flux-anime",
            "cyberpunk": "flux",
            "art": "flux-anime",
            "fast": "turbo"
        }.get(d.get("pic_style", "photo"), "flux")

        async def fetch(use_key: bool, model: str):
            params = {
                "width": w, "height": h,
                "model": model,
                "seed": str(random.randint(1, 999999)),
            }
            if use_key:
                params["nologo"] = "true"
            qs = "&".join([f"{k}={v}" for k, v in params.items()])
            url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(english_prompt)}?{qs}"
            headers = {}
            if use_key:
                api_key = getattr(config, "POLLINATIONS_API_KEY", "")
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"
            async with aiohttp.ClientSession() as s:
                async with s.get(url, headers=headers, timeout=90) as r:
                    if r.status != 200:
                        raise Exception(f"HTTP {r.status}")
                    return await r.read()

        data = None
        used_key = False
        actual_model = style_model

        if time.time() >= _pic_key_dead_until:
            try:
                data = await fetch(True, style_model)
                used_key = True
            except Exception as e:
                if any(x in str(e) for x in ("402", "429", "401")):
                    _pic_key_dead_until = time.time() + 600
                    used_key = False
                else:
                    await status.edit_text(f"😔 Не вышло: {e}")
                    return

        if data is None:
            try:
                actual_model = "flux"
                data = await fetch(False, actual_model)
                used_key = False
            except Exception as e2:
                await status.edit_text("😔 Лимит картинок. Подожди 45 сек и попробуй снова.")
                return

        photo = BufferedInputFile(data, filename="pic.jpg")
        await status.edit_text("📥 Готово!" if used_key else "📥 Готово! (анонимный доступ)")
        d["xp"] = d.get("xp", 0) + 1
        mm.save_memory()
        _think_ms = int((time.time() - _pic_t0) * 1000)
        footer = build_footer(mm, uid, 1, think_ms=_think_ms, action="pic")
        await message.answer_photo(
            photo=photo,
            caption=f"🎨 <b>{html.escape(prompt[:150])}</b>\n<blockquote>Размер: {w}×{h} | Стиль: {d.get('pic_style')} | Модель: {actual_model}</blockquote>\n{footer}",
            reply_markup=share_kb(prompt),
            parse_mode="HTML"
        )

    @dp.message(F.voice)
    async def on_voice(message: types.Message):
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid):
            await message.answer(
                "⚠️ <b>Лимит исчерпан!</b>\n<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>",
                parse_mode="HTML"
            )
            return
        token = os.environ.get("HF_TOKEN")
        if not token:
            await message.answer(
                "🎤 <b>Голосовые сейчас на паузе</b>\n<blockquote>Функция временно отключена создателем.</blockquote>",
                parse_mode="HTML"
            )
            return
        try:
            file = await bot.get_file(message.voice.file_id)
            fb = await bot.download_file(file.file_path)
            data = fb.read()
            async with aiohttp.ClientSession() as s:
                async with s.post(
                    "https://api-inference.huggingface.co/models/openai/whisper-large-v3",
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "audio/ogg"},
                    data=data, timeout=60
                ) as r:
                    res = await r.json()
            text = res.get("text") if isinstance(res, dict) else None
            if not text:
                raise Exception(str(res)[:200])
            _t0 = time.time()
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый, токсичный и дерзкий. Ответь ОЧЕНЬ коротко (1-2 предложения), с юмором, строго по теме."},
                {"role": "user", "content": text}
            ], max_tokens=500, prefer=(mm.get_setting("preferred_provider") or None))
            _think_ms = int((time.time() - _t0) * 1000)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider, think_ms=_think_ms)
            await send_animated(
                message,
                f"🎤 <i>«{html.escape(text[:200])}»</i>\n<blockquote>{answer}</blockquote>\n{footer}"
            )
        except Exception as e:
            await message.answer(f"😔 Не смог разобрать голос: {e}")

    logger.info("✅ Extras загружены: магазин, антифлуд, XP 25%, /pic, /read, голосовые")

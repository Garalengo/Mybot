import asyncio
import html
import logging
import os
import random
import re
import time
import urllib.parse

import aiohttp
from aiogram import types, F
from aiogram.dispatcher.middlewares.base import BaseMiddleware
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile
)

import config
from llm_router import router as llm_router
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)
poll_ai = AsyncOpenAI(api_key=config.POLLINATIONS_API_KEY or "empty", base_url=config.POLLINATIONS_BASE_URL, timeout=60.0)
ADMIN_ID = 7516994147
ADMIN_USERNAME = "idobrynia"
BOT_LINK = "https://t.me/DonbryiBot"

_feed = {}
_warn = {}


def share_kb(text=""):
    share = f"https://t.me/share/url?url={urllib.parse.quote(BOT_LINK)}&text={urllib.parse.quote((text or 'Глянь, какой бот!')[:120])}"
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📤 Поделиться", url=share)]])


def build_footer(mm, uid, xp_gain=0, provider=None):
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
    if provider:
        emoji = "♊" if provider == "gemini" else "🌸"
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


async def send_shop_premium(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📩 Написать создателю @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}")]
    ])
    card = html.escape(config.PAYMENT_CARD)
    text = (
        "💎 <b>VIP подписка</b>\n\n"
        "<blockquote>"
        "♾ <b>x2 лимит запросов</b> — вдвое больше дневных\n"
        "⭐ <b>XP x2</b> — опыт капает в два раза чаще\n"
        "⚡ <b>Быстрый антифлуд</b> — 0.3 сек вместо 1.5 сек"
        "</blockquote>\n\n"
        "📅 <b>Тарифы:</b>\n"
        "<blockquote>"
        "• 3 дня — <b>50 ₽</b>\n"
        "• 7 дней — <b>100 ₽</b>\n"
        "• 14 дней — <b>180 ₽</b>\n"
        "• 30 дней — <b>300 ₽</b>"
        "</blockquote>\n\n"
        f"💳 <b>Реквизиты для оплаты:</b>\n<blockquote><code>{card}</code></blockquote>\n"
        "🔔 <b>Как купить:</b>\n"
        "<blockquote>"
        "1. Переведи нужную сумму по реквизитам выше\n"
        "2. Напиши в ЛС создателю: чек + свой ID (узнать: /profile)\n"
        "3. Создатель активирует VIP в течение пары минут"
        "</blockquote>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def send_shop_requests(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"📩 Написать создателю @{ADMIN_USERNAME}", url=f"https://t.me/{ADMIN_USERNAME}")]
    ])
    card = html.escape(config.PAYMENT_CARD)
    text = (
        "⚡ <b>Покупка запросов</b>\n\n"
        "<blockquote>"
        "Цена: <b>0.50 ₽ за 1 запрос</b>\n"
        "Запросы сохраняются навсегда и тратятся, когда заканчивается дневной лимит"
        "</blockquote>\n\n"
        "📦 <b>Готовые пакеты:</b>\n"
        "<blockquote>"
        "• 5 запросов — <b>2.50 ₽</b>\n"
        "• 10 запросов — <b>5 ₽</b>\n"
        "• 30 запросов — <b>15 ₽</b>\n"
        "• 50 запросов — <b>25 ₽</b>\n"
        "• 100 запросов — <b>50 ₽</b>\n"
        "• Или <b>любое своё количество</b> по 0.50 ₽/шт."
        "</blockquote>\n\n"
        f"💳 <b>Реквизиты для оплаты:</b>\n<blockquote><code>{card}</code></blockquote>\n"
        "🔔 <b>Как купить:</b>\n"
        "<blockquote>"
        "1. Переведи сумму по реквизитам\n"
        "2. Напиши в ЛС создателю: чек + свой ID и сколько запросов нужно\n"
        "3. Создатель начислит запросы в пару кликов"
        "</blockquote>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def start_pic_flow(message: types.Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬛ Квадрат 1024×1024", callback_data="picsz:1024x1024")],
        [InlineKeyboardButton(text="📱 Вертикаль 1024×1792", callback_data="picsz:1024x1792")],
        [InlineKeyboardButton(text="🖥 Горизонт 1792×1024", callback_data="picsz:1792x1024")],
    ])
    lib = mm.get_prompt_library() if hasattr(mm, 'get_prompt_library') else []
    if lib:
        rows = [[InlineKeyboardButton(text=p["title"][:25], callback_data=f"piclib:{p['prompt'][:80]}")] for p in lib[:5]]
        kb2 = InlineKeyboardMarkup(inline_keyboard=kb.inline_keyboard + rows)
        await message.answer("🎨 <b>Выбери размер или готовый промпт:</b>", reply_markup=kb2, parse_mode="HTML")
    else:
        await message.answer("🎨 <b>Выбери размер картинки:</b>", reply_markup=kb, parse_mode="HTML")


class ExtrasStates(StatesGroup):
    pic_wait = State()


import html as html_lib


def strip_tags(html_text: str) -> str:
    plain = re.sub(r'<[^>]+>', '', html_text or '')
    return html_lib.unescape(plain)


async def send_animated(message, html_text: str, reply_markup=None, delay: float = 0.4, steps: int = 5):
    """Отправляет сообщение с эффектом печати букв."""
    plain = strip_tags(html_text)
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
        await send_shop_premium(message)

    @dp.message(Command("buy"))
    async def cmd_buy(message: types.Message):
        await send_shop_requests(message)

    @dp.message(Command("read"))
    async def cmd_read(message: types.Message):
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid):
            await message.answer(
                "⚠️ <b>Лимит исчерпан!</b>\n<blockquote>Крути рулетку 🎰, купи запросы ⚡ или позови друзей (/profile).</blockquote>",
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
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый. Перескажи статью ОЧЕНЬ кратко (2-3 пункта, до 4 предложений), с сарказмом, выделяй **важное**. Без ### и длинных списков."},
                {"role": "user", "content": f"Ссылка: {url}\n\nТекст:\n{text}"}
            ], max_tokens=800)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider)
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
        ])
        await cb.message.edit_text(f"📐 Размер: <b>{d['pic_size']}</b>\nВыбери стиль:", reply_markup=kb, parse_mode="HTML")
        await cb.answer()


    @dp.callback_query(F.data.startswith("piclib:"))
    async def on_piclib(cb: CallbackQuery, state: FSMContext):
        prompt = cb.data.split(":", 1)[1]
        d = mm.get_user_data(cb.from_user.id)
        d["pic_prompt_hint"] = prompt
        await cb.message.edit_text(f"🎨 Промпт: <b>{html.escape(prompt)}</b>\n<blockquote>Напиши, что дополнить, или отправь это же.</blockquote>", parse_mode="HTML")
        await state.set_state(ExtrasStates.pic_wait)
        await cb.answer()
    @dp.callback_query(F.data.startswith("picst:"))
    async def on_picst(cb: CallbackQuery, state: FSMContext):
        d = mm.get_user_data(cb.from_user.id)
        d["pic_style"] = cb.data.split(":")[1]
        mm.save_memory()
        await cb.message.edit_text(
            f"🎨 Готово!\n<blockquote>Размер: <b>{d['pic_size']}</b>\nСтиль: <b>{d['pic_style']}</b></blockquote>\nТеперь напиши, что нарисовать.",
            reply_markup=None,
            parse_mode="HTML"
        )
        await state.set_state(ExtrasStates.pic_wait)
        await cb.answer()

    @dp.message(ExtrasStates.pic_wait, F.text)
async def on_pic_prompt(message: types.Message, state: FSMContext):
    await state.clear()
    uid = message.from_user.id
    if not mm.check_and_increment_limit(uid):
        await message.answer(
            "⚠️ <b>Лимит исчерпан!</b>\n<blockquote>Крути рулетку 🎰, купи запросы ⚡ или позови друзей (/profile).</blockquote>",
            parse_mode="HTML"
        )
        return
    d = mm.get_user_data(uid)
    prompt = message.text
    status = await message.answer("🎨 Рисую, улучшаю промпт...")

    # 1. Перевод + обогащение промпта
    try:
        trans = await poll_ai.chat.completions.create(
            model=config.POLLINATIONS_MODEL,
            messages=[{"role": "user", "content": (
                "Translate to English and enrich for an image generator. "
                "Add technical tags: photorealistic, high detail, sharp focus, cinematic lighting, 8k. "
                "Return ONLY the final prompt, no quotes, no explanations. "
                f"Prompt: {prompt}"
            )}],
            max_completion_tokens=120
        )
        english_prompt = trans.choices[0].message.content.strip()
    except Exception:
        english_prompt = prompt

    style = {
        "photo": "photorealistic, high detail, 8k",
        "anime": "anime style, vibrant colors, studio quality",
        "cyberpunk": "cyberpunk, neon lights, futuristic city",
        "art": "digital art, illustration, detailed"
    }.get(d.get("pic_style", "photo"), "")
    full = f"{english_prompt}, {style}" if style else english_prompt

    # 2. Параметры качества
    try:
        w, h = d.get("pic_size", "1024x1024").split("x")
    except Exception:
        w, h = "1024", "1024"

    base_params = {
        "width": w,
        "height": h,
        "model": "flux",
        "nologo": "true",
        "enhance": "true",
        "quality": "hd",
        "negative_prompt": "blurry, deformed hands, extra fingers, text, watermark, low quality",
        "guidance_scale": "7.5",
        "safe": "false"
    }

    # 3. Генерируем 2 варианта с разными seed
    import random as _rnd
    variants = []
    for _ in range(2):
        params = dict(base_params)
        params["seed"] = str(_rnd.randint(1, 999999))
        variants.append(params)

    best_photo = None
    best_err = None
    for params in variants:
        try:
            qs = "&".join([f"{k}={v}" for k, v in params.items()])
            url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(full)}?{qs}"
            async with aiohttp.ClientSession() as s:
                async with s.get(url, timeout=90) as r:
                    if r.status != 200:
                        raise Exception(f"HTTP {r.status}")
                    data = await r.read()
            photo = BufferedInputFile(data, filename="pic.jpg")
            best_photo = photo
            break  # первый успешный — отдаём
        except Exception as e:
            best_err = e

    if best_photo:
        await status.edit_text("📥 Готово!")
        d["xp"] = d.get("xp", 0) + 5
        mm.save_memory()
        footer = build_footer(mm, uid, 5)
        await message.answer_photo(
            photo=best_photo,
            caption=f"🎨 <b>{html.escape(prompt[:150])}</b>\n<blockquote>Размер: {w}×{h} | Стиль: {d.get('pic_style')}</blockquote>\n{footer}",
            reply_markup=share_kb(prompt),
            parse_mode="HTML"
        )
    else:
        await status.edit_text(f"😔 Не вышло: {best_err}")
@dp.message(F.voice)
    async def on_voice(message: types.Message):
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid):
            await message.answer(
                "⚠️ <b>Лимит исчерпан!</b>\n<blockquote>Крути рулетку 🎰, купи запросы ⚡ или позови друзей (/profile).</blockquote>",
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
                    data=data,
                    timeout=60
                ) as r:
                    res = await r.json()
            text = res.get("text") if isinstance(res, dict) else None
            if not text:
                raise Exception(str(res)[:200])
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый, токсичный и дерзкий. Ответь ОЧЕНЬ коротко (1-2 предложения), с юмором, строго по теме."},
                {"role": "user", "content": text}
            ], max_tokens=500)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider)
            await send_animated(message, f"🎤 <i>«{html.escape(text[:200])}»</i>\n<blockquote>{answer}</blockquote>\n{footer}")
        except Exception as e:
            await message.answer(f"😔 Не смог разобрать голос: {e}")

    logger.info("✅ Extras загружены: магазин, антифлуд, XP 25%, /pic, /read, голосовые")

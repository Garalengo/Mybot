import asyncio
import hashlib
import html
import io
import logging
import os
import re
import tempfile
import time
import urllib.parse

import aiohttp
from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery,
    InlineQueryResultArticle, InputTextMessageContent, BufferedInputFile
)

import config
from fmt import safe_format, format_text, safe_format
from llm_router import router as llm_router
from extras import send_animated, share_kb, build_footer

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147
BOT_LINK = "https://t.me/DonbryiBot"
_HEARTBEAT_START = time.time()


def action_kb(user_id: int):
    rows = [
        [InlineKeyboardButton(text="🔁 Ещё", callback_data=f"act:more:{user_id}"),
         InlineKeyboardButton(text="✂️ Короче", callback_data=f"act:short:{user_id}")],
        [InlineKeyboardButton(text="🌐 Перевести", callback_data=f"act:tr:{user_id}"),
         InlineKeyboardButton(text="📤 Поделиться", callback_data=f"act:share:{user_id}")],
    ]
    if user_id == ADMIN_ID:
        rows.append([InlineKeyboardButton(text="📝 В канал", callback_data=f"act:tochan:{user_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _feature_prompt_mod(base_prompt, user_id, user_text, reply_msg, bot, mm):
    prompt = base_prompt
    s = mm.get_user_settings(user_id)
    if s.get("style") == "neutral":
        prompt = prompt.replace("самый токсичный, дерзкий и злой", "дружелюбный")
        prompt = prompt.replace("Ненавидишь вежливость", "Будь вежливым")
    if not s.get("mat", True):
        prompt += "\nНе используй маты и оскорбления."
    if s.get("length") == "long":
        prompt += "\nМожно отвечать подробнее: 5–10 предложений."
    facts = mm.get_user_facts(user_id)
    if facts:
        prompt += "\n\nЧто ты знаешь о пользователе: " + "; ".join(facts)
    if reply_msg:
        try:
            if reply_msg.from_user and reply_msg.from_user.id == bot.id:
                prompt += f"\n\nПользователь отвечает на твоё сообщение: «{(reply_msg.text or '')[:300]}»"
        except Exception:
            pass
    return prompt


def register_features(dp, bot, mm, ai):

    # ===== INLINE =====
    @dp.inline_query()
    async def inline_handler(query: types.InlineQuery):
        text = (query.query or "").strip()
        if not text:
            await query.answer([], cache_time=5)
            return
        key = f"inline:{hashlib.md5(text.lower().encode()).hexdigest()}"
        cached = mm.cache_get(key)
        if cached:
            answer = cached
        else:
            try:
                answer, _ = await llm_router.chat([
                    {"role": "system", "content": "Отвечай кратко (1-2 предложения), с юмором."},
                    {"role": "user", "content": text}
                ], max_tokens=200)
                mm.cache_set(key, answer, ttl=86400)
            except Exception:
                answer = "Не могу ответить сейчас."
        results = [InlineQueryResultArticle(
            id="1",
            title=answer[:64] or "…",
            description=answer[:100],
            input_message_content=InputTextMessageContent(message_text=safe_format(answer[:3500]), parse_mode="HTML"),
        )]
        try:
            await query.answer(results, cache_time=30)
        except Exception:
            pass

    # ===== КНОПКИ ПОД ОТВЕТОМ =====
    async def _regen(cb, mode):
        uid = cb.from_user.id
        last = mm.get_last_response(uid)
        if not last:
            await cb.answer("Нет предыдущего ответа", show_alert=True)
            return
        prev = last.get("a", "")
        if mode == "more":
            sys_msg = "Ты — Добрый. Дай другой вариант ответа, короче и смешнее. Без ###."
            user_msg = f"Предыдущий ответ: {prev[:1500]}\n\nДай альтернативный вариант."
        elif mode == "short":
            sys_msg = "Сократи до одного короткого предложения. Без ###."
            user_msg = prev[:1500]
        elif mode == "tr":
            sys_msg = "Translate to English. Only translation, no comments."
            user_msg = prev[:1500]
        else:
            return
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        try:
            _t0 = time.time()
            answer, provider = await llm_router.chat([
                {"role": "system", "content": sys_msg},
                {"role": "user", "content": user_msg}
            ], max_tokens=800)
            _ms = int((time.time() - _t0) * 1000)
            mm.set_last_response(uid, last.get("p", ""), answer)
            xp_gain = mm.maybe_add_xp(uid)
            footer = build_footer(mm, uid, xp_gain, provider, think_ms=_ms)
            await send_animated(cb.message, safe_format(answer) + "\n" + footer, reply_markup=action_kb(uid))
        except Exception as e:
            await cb.message.answer(f"😔 {e}")
        await cb.answer()


    @dp.callback_query(F.data.startswith("act:tochan:"))
    async def cb_tochan(cb: CallbackQuery):
        uid = cb.from_user.id
        if uid != ADMIN_ID:
            await cb.answer("Только для создателя", show_alert=True)
            return
        last = mm.get_last_response(uid)
        if not last:
            await cb.answer("Нет последнего ответа", show_alert=True)
            return
        # Отправляем в канал через channel
        try:
            from channel import _cid, _publish
            cid = _cid(mm)
            if not cid:
                await cb.answer("Канал не привязан", show_alert=True)
                return
            txt = last.get("a", "")
            await _publish(bot, mm, cid, txt)
            await cb.answer("✅ Опубликовано в канал")
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)

    @dp.callback_query(F.data.startswith("act:"))
    async def cb_act(cb: CallbackQuery):
        parts = cb.data.split(":")
        mode = parts[1]
        if mode == "share":
            await cb.answer()
            try:
                await cb.message.answer(
                    f"📤 Поделиться ботом: {BOT_LINK}",
                    reply_markup=share_kb("Глянь, какой бот!")
                )
            except Exception:
                pass
            return
        await _regen(cb, mode)

    # ===== НАСТРОЙКИ =====
    def _settings_kb_orig(s):
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(
                text=("✅ " if s.get("style") == "toxic" else "") + "Токсичный",
                callback_data="set:style:toxic"),
             InlineKeyboardButton(
                text=("✅ " if s.get("style") == "neutral" else "") + "Нейтральный",
                callback_data="set:style:neutral")],
            [InlineKeyboardButton(
                text=("✅ " if s.get("mat", True) else "") + "Мат вкл",
                callback_data="set:mat:on"),
             InlineKeyboardButton(
                text=("✅ " if not s.get("mat", True) else "") + "Мат выкл",
                callback_data="set:mat:off")],
            [InlineKeyboardButton(
                text=("✅ " if s.get("length") == "short" else "") + "Коротко",
                callback_data="set:len:short"),
             InlineKeyboardButton(
                text=("✅ " if s.get("length") == "long" else "") + "Подробно",
                callback_data="set:len:long")],
        ])

    @dp.message(Command("settings"))
    async def cmd_settings(message: types.Message):
        s = mm.get_user_settings(message.from_user.id)
        await message.answer(
            "⚙️ <b>Настройки стиля</b>\n<blockquote>Выбери, как бот будет общаться с тобой.</blockquote>",
            reply_markup=_settings_kb(s), parse_mode="HTML"
        )

    @dp.callback_query(F.data.startswith("set:"))
    async def cb_set(cb: CallbackQuery):
        parts = cb.data.split(":")
        key, val = parts[1], parts[2]
        uid = cb.from_user.id
        if key == "style":
            mm.set_user_setting(uid, "style", val)
        elif key == "mat":
            mm.set_user_setting(uid, "mat", val == "on")
        elif key == "len":
            mm.set_user_setting(uid, "length", val)
        elif key == "voice":
            mm.set_user_setting(uid, "voice_reply", val == "on")
        s = mm.get_user_settings(uid)
        try:
            await cb.message.edit_reply_markup(reply_markup=_settings_kb(s))
        except Exception:
            pass
        await cb.answer("Сохранено")

    # ===== ФАКТЫ О ПОЛЬЗОВАТЕЛЕ =====
    @dp.message(Command("remember"))
    async def cmd_remember(message: types.Message):
        text = (message.text or "").replace("/remember", "", 1).strip()
        if not text:
            await message.answer("Использование: <code>/remember меня зовут Артём</code>", parse_mode="HTML")
            return
        ok = mm.add_user_fact(message.from_user.id, text)
        await message.answer("✅ Запомнил." if ok else "ℹ️ Уже знал.")

    @dp.message(Command("forget"))
    async def cmd_forget(message: types.Message):
        u = mm.get_user_data(message.from_user.id)
        u["facts"] = []
        mm.save_memory()
        await message.answer("🧹 Забыл все факты о тебе.")

    @dp.message(Command("facts"))
    async def cmd_facts(message: types.Message):
        facts = mm.get_user_facts(message.from_user.id)
        if not facts:
            await message.answer("Я пока ничего о тебе не знаю. Запомни через /remember")
            return
        body = "\n".join(f"• {html.escape(f)}" for f in facts)
        await message.answer(f"📝 <b>Что я помню:</b>\n<blockquote>{body}</blockquote>", parse_mode="HTML")

    # ===== TTS =====
    @dp.message(Command("tts"))
    async def cmd_tts(message: types.Message):
        text = (message.text or "").replace("/tts", "", 1).strip()
        if not text and message.reply_to_message:
            text = message.reply_to_message.text or ""
        if not text:
            await message.answer("Использование: <code>/tts текст</code> или ответь на сообщение с /tts", parse_mode="HTML")
            return
        await message.answer("🎤 Озвучиваю...")
        try:
            import edge_tts
            path = tempfile.mktemp(suffix=".mp3")
            communicate = edge_tts.Communicate(text[:800], voice="ru-RU-DmitryNeural")
            await communicate.save(path)
            with open(path, "rb") as f:
                data = f.read()
            os.remove(path)
            voice = BufferedInputFile(data, filename="voice.mp3")
            await message.answer_voice(voice=voice, caption="🎤")
        except Exception as e:
            logger.error(f"TTS error: {e}")
            await message.answer(f"😔 Ошибка TTS: {e}")

    # ===== ВИДЕО =====
    async def _gen_video_task(chat_id, uid, prompt):
        try:
            safe = urllib.parse.quote(prompt)
            url = f"https://gen.pollinations.ai/video/{safe}?model=wan"
            api_key = getattr(config, "POLLINATIONS_API_KEY", "")
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            async with aiohttp.ClientSession() as s:
                async with s.get(url, headers=headers, timeout=300) as r:
                    if r.status != 200:
                        raise Exception(f"HTTP {r.status}")
                    data = await r.read()
            await bot.send_video(chat_id=chat_id, video=BufferedInputFile(data, filename="video.mp4"),
                                 caption=f"🎬 {html.escape(prompt[:200])}")
        except Exception as e:
            await bot.send_message(chat_id, f"😔 Видео не удалось: {e}")

    @dp.message(Command("video"))
    async def cmd_video(message: types.Message):
        prompt = (message.text or "").replace("/video", "", 1).strip()
        if not prompt:
            await message.answer("Использование: <code>/video описание</code>", parse_mode="HTML")
            return
        uid = message.from_user.id
        if not mm.check_and_increment_limit(uid, amount=2):
            await message.answer("⚠️ Нужно 2 запроса.")
            return
        await message.answer("🎬 Запускаю генерацию видео. Это может занять 2–5 минут — пришлю сюда.")
        asyncio.create_task(_gen_video_task(message.chat.id, uid, prompt))

    # ===== ДОКУМЕНТЫ =====
    @dp.message(F.document)
    async def handle_document(message: types.Message):
        uid = message.from_user.id
        doc = message.document
        fname = (doc.file_name or "").lower()
        if not (fname.endswith(".pdf") or fname.endswith(".txt")):
            await message.answer("Поддерживаются только .pdf и .txt")
            return
        if (doc.file_size or 0) > 10 * 1024 * 1024:
            await message.answer("Файл слишком большой (>10 МБ)")
            return
        if not mm.check_and_increment_limit(uid):
            await message.answer("⚠️ Лимит исчерпан.")
            return
        await message.answer("📄 Читаю файл...")
        try:
            file = await bot.get_file(doc.file_id)
            fb = await bot.download_file(file.file_path)
            data = fb.read()
            text = ""
            if fname.endswith(".pdf"):
                from pypdf import PdfReader
                reader = PdfReader(io.BytesIO(data))
                for page in reader.pages:
                    text += (page.extract_text() or "") + "\n"
            else:
                text = data.decode("utf-8", errors="ignore")
            text = re.sub(r"\s+", " ", text).strip()[:5000]
            if not text:
                await message.answer("❌ Не удалось извлечь текст.")
                return
            answer, provider = await llm_router.chat([
                {"role": "system", "content": "Ты — Добрый. Кратко резюмируй документ (3-5 пунктов, до 5 предложений), выделяй **важное**."},
                {"role": "user", "content": text}
            ], max_tokens=800)
            await message.answer(f"📄 <b>Краткое содержание:</b>\n<blockquote>{answer[:3500]}</blockquote>", parse_mode="HTML")
        except Exception as e:
            logger.error(f"Doc error: {e}")
            await message.answer(f"😔 Ошибка: {e}")

    # ===== HEARTBEAT =====
    async def _heartbeat():
        while True:
            try:
                await asyncio.sleep(1800)
                uptime_sec = int(time.time() - _HEARTBEAT_START)
                hours, minutes = uptime_sec // 3600, (uptime_sec % 3600) // 60
                await bot.send_message(
                    ADMIN_ID,
                    f"💚 Бот жив. Аптайм: {hours}ч {minutes}м. Юзеров: {mm.get_user_count()}"
                )
            except Exception as e:
                logger.error(f"heartbeat: {e}")

    asyncio.create_task(_heartbeat())
    logger.info("✅ Features загружены: inline, кнопки, кэш, факты, /settings, /tts, /video, документы, heartbeat")


def _settings_kb(s):
    voice_on = bool(s.get("voice_reply"))
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=("✅ " if s.get("style") == "toxic" else "") + "Токсичный", callback_data="set:style:toxic"),
         InlineKeyboardButton(text=("✅ " if s.get("style") == "neutral" else "") + "Нейтральный", callback_data="set:style:neutral")],
        [InlineKeyboardButton(text=("✅ " if s.get("mat", True) else "") + "Мат вкл", callback_data="set:mat:on"),
         InlineKeyboardButton(text=("✅ " if not s.get("mat", True) else "") + "Мат выкл", callback_data="set:mat:off")],
        [InlineKeyboardButton(text=("✅ " if s.get("length") == "short" else "") + "Коротко", callback_data="set:len:short"),
         InlineKeyboardButton(text=("✅ " if s.get("length") == "long" else "") + "Подробно", callback_data="set:len:long")],
        [InlineKeyboardButton(text=("✅ " if voice_on else "") + "🔊 Голосовые ответы", callback_data=("set:voice:off" if voice_on else "set:voice:on"))],
        [InlineKeyboardButton(text="🎩 VIP-режим (Эксперт)", callback_data="settings:vipmode")],
    ])

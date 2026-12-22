import asyncio
import html
import json
import logging
import os
import random
import re
import time
import urllib.parse
from datetime import datetime

import aiohttp
from aiogram import types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile
)

import config
from fmt import safe_format, format_text, repair_html, to_plain
from image_gen import generate_image
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


class ChStates(StatesGroup):
    waiting_id = State()
    waiting_text = State()
    waiting_topic = State()
    waiting_schedule = State()


def _cid(mm):
    v = mm.get_setting("channel_id") or os.getenv("CHANNEL_ID")
    if not v:
        return None
    s = str(v).strip()
    if s.lstrip("-").isdigit():
        return int(s)
    return s


def _kb_main():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📌 Канал / ID", callback_data="ch:set"),
         InlineKeyboardButton(text="📊 Статистика", callback_data="ch:stats")],
        [InlineKeyboardButton(text="📝 Пост текстом", callback_data="ch:posttext"),
         InlineKeyboardButton(text="🤖 AI-пост (текст + картинка)", callback_data="ch:aipost")],
        [InlineKeyboardButton(text="📅 Автопосты", callback_data="ch:sched"),
         InlineKeyboardButton(text="📋 Список автопостов", callback_data="ch:schedlist")],
        [InlineKeyboardButton(text="🗑 Удалить последний пост", callback_data="ch:dellast"),
         InlineKeyboardButton(text="✏️ Подпись под постами", callback_data="ch:sign")],
    ])


def _kb_confirm(draft_id):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Опубликовать", callback_data=f"ch:pub:{draft_id}"),
         InlineKeyboardButton(text="❌ Отмена", callback_data=f"ch:drop:{draft_id}")],
    ])


async def _translate_for_image(text: str) -> str:
    try:
        t, _ = await llm_router.chat([
            {"role": "user", "content": "Translate to English for image generator. Keep proper names. Only translation: " + text}
        ], max_tokens=120)
        return (t or text).strip()
    except Exception:
        return text


async def _make_image(prompt: str):
    en = await _translate_for_image(prompt)
    try:
        img = await generate_image(en)
        return img
    except Exception as e:
        logger.error(f"ch image: {e}")
        return None


async def _make_ai_post(mm, topic: str) -> str:
    sys_prompt = (
        "Ты — редактор Telegram-канала. Напиши цепляющий пост: "
        "заголовок с эмодзи, 3–5 коротких абзацев, эмодзи в тексте, "
        "одна цитата как > ..., в конце вопрос к аудитории. "
        "Используй Markdown: **жирный**, *курсив*, а цитату начинай с "> ". Без HTML-тегов и без ###. "
        "Тон — дерзкий, с юмором, как у Доброго."
    )
    text, _ = await llm_router.chat([
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": f"Тема: {topic}"}
    ], max_tokens=1500)
    return text


async def _publish(bot, mm, cid, text: str, image_bytes=None):
    sig = mm.get_setting("channel_signature") or ""
    safe_text = safe_format((text or "")[:3500])
    safe_sig = safe_format(sig) if sig else ""
    full = repair_html(safe_text + ("\n\n" + safe_sig if safe_sig else ""))
    msg = None
    if image_bytes:
        photo = BufferedInputFile(image_bytes, filename="p.jpg")
        if len(full) <= 1024:
            msg = await bot.send_photo(cid, photo=photo, caption=full, parse_mode="HTML")
        else:
            await bot.send_photo(cid, photo=photo, caption="📸", parse_mode="HTML")
            msg = await bot.send_message(cid, full, parse_mode="HTML")
    else:
        msg = await bot.send_message(cid, full, parse_mode="HTML")
    try:
        if msg:
            mm.set_setting(f"channel_last_msg_{cid}", f"{msg.chat.id}:{msg.message_id}")
    except Exception:
        pass
    return msg


def register_channel(dp, bot, mm, ai):

    # ===== меню /channel =====
    @dp.message(Command("channel"))
    async def cmd_channel(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        status = f"<code>{cid}</code>" if cid else "❌ не задан"
        from datetime import datetime as _dt
        status += f"\n🕒 UTC-время: <b>{_dt.utcnow().strftime('%H:%M')}</b> (местное = UTC+3 для Минска)"
        await message.answer(
            f"📢 <b>Управление каналом</b>\n<blockquote>Канал: {status}</blockquote>",
            reply_markup=_kb_main(), parse_mode="HTML"
        )

    # ===== задать канал =====
    @dp.callback_query(F.data == "ch:set")
    async def cb_set(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID:
            return
        await state.set_state(ChStates.waiting_id)
        await cb.message.edit_text(
            "Отправь <b>ID канала</b> (например <code>-1001234567890</code>) или <b>@username</b> публичного канала.",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(ChStates.waiting_id)
    async def ch_set_in(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        raw = (message.text or "").strip()
        cid = int(raw) if raw.lstrip("-").isdigit() else raw
        try:
            chat = await bot.get_chat(cid)
        except Exception as e:
            await message.answer(f"❌ Не вижу канал: <code>{e}</code>\n<blockquote>Проверь, что бот добавлен админом с правом публикации.</blockquote>", parse_mode="HTML")
            return
        mm.set_setting("channel_id", str(cid))
        await state.clear()
        await message.answer(
            f"✅ Канал привязан: <b>{html.escape(chat.title or '')}</b>\n<blockquote>ID: <code>{cid}</code></blockquote>",
            parse_mode="HTML"
        )

    # ===== статистика =====
    @dp.callback_query(F.data == "ch:stats")
    async def cb_stats(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        if not cid:
            await cb.answer("Сначала привяжи канал", show_alert=True)
            return
        try:
            chat = await bot.get_chat(cid)
            subs = await bot.get_chat_member_count(cid)
            text = (
                f"📊 <b>Канал</b> {html.escape(chat.title or '')}\n"
                f"<blockquote>"
                f"👥 Подписчиков: <b>{subs}</b>\n"
                f"🆔 ID: <code>{cid}</code>\n"
                f"🔗 Username: @{chat.username or '—'}\n"
                f"💬 Обсуждение: <code>{chat.linked_chat_id or '—'}</code>"
                f"</blockquote>"
            )
        except Exception as e:
            text = f"❌ {e}"
        await cb.message.edit_text(text, parse_mode="HTML")
        await cb.answer()

    # ===== пост текстом =====
    @dp.callback_query(F.data == "ch:posttext")
    async def cb_posttext(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID:
            return
        await state.set_state(ChStates.waiting_text)
        await cb.message.edit_text("✏️ Отправь текст поста (можно HTML: <b>, <i>, <blockquote>).")
        await cb.answer()

    @dp.message(ChStates.waiting_text)
    async def ch_text_in(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        await state.clear()
        draft_id = str(int(time.time() * 1000))
        draft = {"text": message.text, "image": False, "cid": str(_cid(mm))}
        try:
            mm.redis.set(f"ch_draft:{draft_id}", json.dumps(draft, ensure_ascii=False), ex=3600)
        except Exception:
            pass
        await message.answer(
            f"📝 <b>Превью поста</b>\n\n{html.escape(message.text)}",
            reply_markup=_kb_confirm(draft_id), parse_mode="HTML"
        )

    # ===== AI-пост =====
    @dp.callback_query(F.data == "ch:aipost")
    async def cb_aipost(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID:
            return
        await state.set_state(ChStates.waiting_topic)
        await cb.message.edit_text(
            "🤖 Напиши <b>тему</b> для поста, например: «мотивация утром» или «новые функции бота».\n"
            "<blockquote>Бот сгенерирует текст + картинку и покажет превью.</blockquote>",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(ChStates.waiting_topic)
    async def ch_topic_in(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        await state.clear()
        topic = message.text or ""
        status = await message.answer("🎨 Генерирую пост и картинку...")
        try:
            text = await _make_ai_post(mm, topic)
        except Exception as e:
            await status.edit_text(f"❌ Ошибка LLM: {e}")
            return
        img = await _make_image(topic)
        draft_id = str(int(time.time() * 1000))
        draft = {"text": text, "image": True, "cid": str(_cid(mm))}
        try:
            mm.redis.set(f"ch_draft:{draft_id}", json.dumps(draft, ensure_ascii=False), ex=3600)
        except Exception:
            pass
        if img:
            try:
                await status.delete()
            except Exception:
                pass
            await message.answer_photo(
                photo=BufferedInputFile(img, filename="prev.jpg"),
                caption=f"📝 <b>Превью AI-поста</b>\n\n{html.escape(text[:900])}",
                reply_markup=_kb_confirm(draft_id), parse_mode="HTML"
            )
        else:
            await status.edit_text(
                f"📝 <b>Превью AI-поста (без картинки)</b>\n\n{html.escape(text[:3000])}",
                reply_markup=_kb_confirm(draft_id), parse_mode="HTML"
            )

    # ===== публикация / отмена =====
    @dp.callback_query(F.data.startswith("ch:pub:"))
    async def cb_pub(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        draft_id = cb.data.split(":")[2]
        try:
            raw = mm.redis.get(f"ch_draft:{draft_id}")
            draft = json.loads(raw if isinstance(raw, str) else raw.decode())
        except Exception:
            await cb.answer("Черновик устарел", show_alert=True)
            return
        cid = _cid(mm)
        if not cid:
            await cb.answer("Канал не привязан", show_alert=True)
            return
        try:
            img = await _make_image(draft["text"][:200]) if draft.get("image") else None
            msg = await _publish(bot, mm, cid, draft["text"], img)
            try:
                mm.redis.delete(f"ch_draft:{draft_id}")
            except Exception:
                pass
            link = f"https://t.me/c/{str(cid).replace('-100', '')}/{msg.message_id}" if str(cid).startswith("-100") else None
            text = "✅ <b>Опубликовано в канале.</b>"
            if link:
                text += f"\n<blockquote>🔗 <a href='{link}'>Открыть пост</a></blockquote>"
            await cb.message.edit_text(text, parse_mode="HTML", disable_web_page_preview=True)
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)
        await cb.answer()

    @dp.callback_query(F.data.startswith("ch:drop:"))
    async def cb_drop(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        draft_id = cb.data.split(":")[2]
        try:
            mm.redis.delete(f"ch_draft:{draft_id}")
        except Exception:
            pass
        await cb.message.edit_text("❌ Черновик удалён.")
        await cb.answer()

    # ===== автопосты =====
    @dp.callback_query(F.data == "ch:sched")
    async def cb_sched(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID:
            return
        await state.set_state(ChStates.waiting_schedule)
        await cb.message.edit_text(
            "📅 Формат: <code>ЧЧ:ММ | ai|text | тема или текст</code>\n"
            "<blockquote>Примеры:\n"
            "• <code>09:00 | ai | мотивация утром</code>\n"
            "• <code>18:30 | text | Пост-напоминание о боте</blockquote>",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(ChStates.waiting_schedule)
    async def ch_sched_in(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        raw = (message.text or "").strip()
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 3 or ":" not in parts[0]:
            await message.answer("❌ Формат: <code>ЧЧ:ММ | ai|text | текст</code>", parse_mode="HTML")
            return
        try:
            hh, mmn = parts[0].split(":")
            hh, mmn = int(hh), int(mmn)
            if not (0 <= hh <= 23 and 0 <= mmn <= 59):
                raise ValueError()
        except Exception:
            await message.answer("❌ Время в формате ЧЧ:ММ")
            return
        mode = parts[1].strip().lower()
        if mode not in ("ai", "text"):
            await message.answer(
                "❌ Второй параметр должен быть <b>ai</b> или <b>text</b>.\n"
                f"<blockquote>Ты прислал: <code>{html.escape(parts[1])}</code>\n\n"
                "Правильно:\n"
                "<code>09:00 | ai | что такое ИИ</code>\n"
                "<code>18:30 | text | Привет всем!</code>\n\n"
                "⚠️ Время в <b>UTC</b> (сервер). Для 09:00 по Минску пиши 06:00.</blockquote>",
                parse_mode="HTML"
            )
            return
        payload = parts[2]
        sched = mm.get_setting("channel_schedule") or []
        sched.append({
            "id": str(int(time.time() * 1000)),
            "hh": hh, "mm": mmn, "mode": mode,
            "text": payload, "with_image": mode == "ai"
        })
        mm.set_setting("channel_schedule", sched)
        await state.clear()
        await message.answer(f"✅ Автопост добавлен: <b>{hh:02d}:{mmn:02d}</b> ({mode})", parse_mode="HTML")

    @dp.callback_query(F.data == "ch:schedlist")
    async def cb_schedlist(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        sched = mm.get_setting("channel_schedule") or []
        if not sched:
            await cb.message.edit_text("Автопостов пока нет.", reply_markup=_kb_main())
            await cb.answer()
            return
        rows = []
        for it in sched:
            rows.append([InlineKeyboardButton(
                text=f"🗑 {it['hh']:02d}:{it['mm']:02d} — {it['text'][:30]}",
                callback_data=f"ch:scheddel:{it['id']}"
            )])
        rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="ch:back")])
        await cb.message.edit_text("📋 <b>Автопосты</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data.startswith("ch:scheddel:"))
    async def cb_scheddel(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        sid = cb.data.split(":")[2]
        sched = [x for x in (mm.get_setting("channel_schedule") or []) if x.get("id") != sid]
        mm.set_setting("channel_schedule", sched)
        await cb.answer("Удалено")
        await cb.message.edit_text("✅ Автопост удалён.", reply_markup=_kb_main())

    # ===== удалить последний пост =====
    @dp.callback_query(F.data == "ch:dellast")
    async def cb_dellast(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        if not cid:
            await cb.answer("Канал не привязан", show_alert=True)
            return
        val = mm.get_setting(f"channel_last_msg_{cid}")
        if not val:
            await cb.answer("Нет сохранённого последнего поста", show_alert=True)
            return
        try:
            chat_id, msg_id = val.split(":")
            await bot.delete_message(chat_id=int(chat_id), message_id=int(msg_id))
            await cb.answer("Удалено")
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)

    # ===== подпись =====
    @dp.callback_query(F.data == "ch:sign")
    async def cb_sign(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID:
            return
        cur = mm.get_setting("channel_signature") or ""
        await state.set_state(ChStates.waiting_text)
        await state.update_data(sign_mode=True)
        await cb.message.edit_text(
            f"✏️ Текущая подпись:\n<code>{html.escape(cur) or '(пусто)'}</code>\n\nОтправь новую подпись или слово «-» чтобы убрать.",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data == "ch:back")
    async def cb_back(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        await cb.message.edit_text(
            "📢 <b>Управление каналом</b>",
            reply_markup=_kb_main(), parse_mode="HTML"
        )
        await cb.answer()

    # ===== лог новых постов в канале =====
    @dp.channel_post()
    async def on_channel_post(message: types.Message):
        cid = _cid(mm)
        if not cid:
            return
        try:
            if str(message.chat.id) != str(cid) and str(message.chat.username or "") != str(cid).lstrip("@"):
                return
        except Exception:
            return
        try:
            mm.set_setting(f"channel_last_msg_{cid}", f"{message.chat.id}:{message.message_id}")
            text = message.text or message.caption or "[медиа]"
            await bot.send_message(
                ADMIN_ID,
                f"📢 <b>Новый пост в канале</b>\n<blockquote>{html.escape(text[:500])}</blockquote>",
                parse_mode="HTML"
            )
        except Exception:
            pass

    @dp.callback_query(F.data == "menu:channel")
    async def cb_menu_channel(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        status = f"<code>{cid}</code>" if cid else "❌ не задан"
        from datetime import datetime as _dt
        status += f"\n🕒 UTC-время: <b>{_dt.utcnow().strftime('%H:%M')}</b> (местное = UTC+3 для Минска)"
        await cb.message.edit_text(
            f"📢 <b>Управление каналом</b>\n<blockquote>Канал: {status}</blockquote>",
            reply_markup=_kb_main(), parse_mode="HTML"
        )
        await cb.answer()


    @dp.message(Command("sched_run"))
    async def cmd_sched_run(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        sched = mm.get_setting("channel_schedule") or []
        if not cid:
            await message.answer("❌ Канал не привязан. /channel → 📌 Канал / ID")
            return
        if not sched:
            await message.answer("❌ Автопостов нет. /channel → 📅 Автопосты")
            return
        item = sched[0]
        await message.answer(f"🚀 Форсированный запуск: <b>{item.get('hh'):02d}:{item.get('mm'):02d} ({item.get('mode')})</b>", parse_mode="HTML")
        text = item.get("text") or ""
        if item.get("mode") == "ai":
            try:
                text = await _make_ai_post(mm, text)
            except Exception as e:
                await message.answer(f"❌ LLM: {e}")
                return
        img = None
        try:
            if item.get("with_image"):
                img = await _make_image(text[:200])
        except Exception as e:
            await message.answer(f"⚠️ Картинка не сгенерирована: {e}")
        try:
            msg = await _publish(bot, mm, cid, text, img)
            await message.answer(f"✅ Опубликовано в канал (msg {msg.message_id if msg else '—'}).")
        except Exception as e:
            await message.answer(f"❌ Публикация: {e}")

    @dp.message(Command("sched_reset"))
    async def cmd_sched_reset(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        from datetime import datetime as _dt
        today = _dt.now().strftime("%Y-%m-%d")
        sched = mm.get_setting("channel_schedule") or []
        cleared = 0
        for item in sched:
            key = f"ch_sent:{item.get('id')}:{today}"
            if mm.cache_get(key):
                try:
                    mm.redis.delete(f"cache:{key}")
                    cleared += 1
                except Exception:
                    pass
        await message.answer(f"♻️ Сброшено кэшей отправки: <b>{cleared}</b>\n<blockquote>Теперь автопост может сработать ещё раз сегодня.</blockquote>", parse_mode="HTML")

    # ===== фоновый планировщик =====
    @dp.message(Command("sched_test"))
    async def cmd_sched_test(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        cid = _cid(mm)
        sched = mm.get_setting("channel_schedule") or []
        await message.answer(
            f"🧪 <b>Диагностика автопостов</b>\n<blockquote>"
            f"Канал: <code>{cid or 'НЕ ПРИВЯЗАН'}</code>\n"
            f"Админ в канале: <b>проверь через /channel → 📊 Статистика</b>\n"
            f"Задач в расписании: <b>{len(sched)}</b>\n"
            f"{chr(10).join(f'• {x.get(chr(104)+chr(104),0):02d}:{x.get(chr(109)+chr(109),0):02d} — {x.get(chr(116)+chr(101)+chr(120)+chr(116),str())[:40]}' for x in sched) or 'пусто'}"
            f"</blockquote>",
            parse_mode="HTML"
        )

    async def _sched_loop():
        while True:
            try:
                cid = _cid(mm)
                sched = mm.get_setting("channel_schedule") or []
                if cid and sched:
                    now = datetime.now()
                    today = now.strftime("%Y-%m-%d")
                    for item in list(sched):
                        key = f"ch_sent:{item.get('id')}:{today}"
                        if mm.cache_get(key):
                            continue
                        if now.hour == int(item.get("hh", 0)) and now.minute == int(item.get("mm", 0)):
                            text = item.get("text") or ""
                            if item.get("mode") == "ai":
                                try:
                                    text = await _make_ai_post(mm, text)
                                except Exception as e:
                                    logger.error(f"sched ai: {e}")
                                    continue
                            img = await _make_image(text[:200]) if item.get("with_image") else None
                            logger.info(f"sched debug: триггер {item.get('hh')}:{item.get('mm')} в канал {cid}")
                            try:
                                await _publish(bot, mm, cid, text, img)
                                logger.info("sched debug: пост отправлен")
                                mm.cache_set(key, "1", ttl=86400 * 2)
                            except Exception as e:
                                logger.error(f"sched publish: {e}")
            except Exception as e:
                logger.error(f"sched loop: {e}")
            await asyncio.sleep(30)

    asyncio.create_task(_sched_loop())
    logger.info("✅ Channel module loaded: post, ai-post, schedule, stats, delete-last")

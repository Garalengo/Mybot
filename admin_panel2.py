import asyncio
import html
import json
import logging
import os
import time
from datetime import datetime

from aiogram import types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, FSInputFile
)

import config
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


class AP2(StatesGroup):
    ai_prompt = State()
    ai_model = State()
    ai_limit = State()
    find_q = State()
    role_id = State()


def _back():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")]])


def register_admin2(dp, bot, mm, ai):

    # ============ 🧠 AI: промпт / модель / лимит ============
    @dp.callback_query(F.data == "adm:ai")
    async def cb_ai(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        cur_prompt = mm.get_setting("system_prompt") or "(по умолчанию из кода)"
        model_now = llm_router.models.get("gemini", config.OPENAI_MODEL)
        limit_now = mm.get_setting("default_limit", 10)
        short_prompt = (cur_prompt[:200] + "…") if len(cur_prompt) > 200 else cur_prompt
        text = (
            "🧠 <b>AI настройки</b>\n\n"
            "<blockquote>"
            f"🤖 Модель: <code>{html.escape(str(model_now))}</code>\n"
            f"📊 Дневной лимит: <b>{limit_now}</b>\n"
            f"📝 Промпт:\n<code>{html.escape(short_prompt)}</code>"
            "</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Изменить промпт", callback_data="adm:ai:prompt"),
             InlineKeyboardButton(text="🤖 Изменить модель", callback_data="adm:ai:model")],
            [InlineKeyboardButton(text="📊 Изменить лимит", callback_data="adm:ai:limit")],
            [InlineKeyboardButton(text="♻️ Сбросить промпт", callback_data="adm:ai:resetprompt")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:ai:prompt")
    async def cb_ai_prompt(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP2.ai_prompt)
        await cb.message.edit_text(
            "✏️ <b>Новый системный промпт</b>\n<blockquote>Отправь текст. Он заменит базовый характер бота (правила про VIP и создателя останутся).</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP2.ai_prompt, ~F.text.startswith("/"))
    async def ai_prompt_set(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        mm.set_setting("system_prompt", message.text)
        mm.admin_log("Изменён системный промпт")
        await state.clear()
        await message.answer("✅ Промпт сохранён. Он применится к следующим сообщениям.")

    @dp.callback_query(F.data == "adm:ai:resetprompt")
    async def cb_ai_resetprompt(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        mm.set_setting("system_prompt", "")
        mm.admin_log("Сброшен системный промпт")
        await cb.answer("Сброшено")
        await cb.message.edit_text("♻️ Промпт сброшен к стандартному.", reply_markup=_back())

    @dp.callback_query(F.data == "adm:ai:model")
    async def cb_ai_model(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP2.ai_model)
        cur = llm_router.models.get("gemini", config.OPENAI_MODEL)
        await cb.message.edit_text(
            f"🤖 <b>Смена модели</b>\n<blockquote>Текущая: <code>{html.escape(str(cur))}</code>\n\n"
            f"Отправь новое название, например:\n<code>gemini-2.5-flash</code>\n<code>gemini-2.0-flash</code></blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP2.ai_model, ~F.text.startswith("/"))
    async def ai_model_set(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        new_model = (message.text or "").strip()
        if not new_model:
            await message.answer("❌ Пустое название.")
            return
        llm_router.models["gemini"] = new_model
        mm.set_setting("model_override", new_model)
        mm.admin_log(f"Модель изменена на {new_model}")
        await state.clear()
        await message.answer(f"✅ Модель теперь <code>{html.escape(new_model)}</code> (до перезапуска Render).", parse_mode="HTML")

    @dp.callback_query(F.data == "adm:ai:limit")
    async def cb_ai_limit(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP2.ai_limit)
        cur = mm.get_setting("default_limit", 10)
        await cb.message.edit_text(
            f"📊 <b>Дневной лимит</b>\n<blockquote>Сейчас: <b>{cur}</b>\nОтправь новое число (для обычных пользователей).</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP2.ai_limit, ~F.text.startswith("/"))
    async def ai_limit_set(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        try:
            val = int(message.text.strip())
            if val < 1 or val > 1000: raise Exception()
        except Exception:
            await message.answer("❌ Число от 1 до 1000.")
            return
        mm.set_setting("default_limit", val)
        mm.admin_log(f"Лимит изменён на {val}")
        await state.clear()
        await message.answer(f"✅ Дневной лимит теперь <b>{val}</b>.", parse_mode="HTML")

    # ============ 💾 БЭКАПЫ ============
    @dp.callback_query(F.data == "adm:backups")
    async def cb_backups(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        backups = mm.list_backups()[:10]
        kb_rows = []
        if backups:
            for ts in backups:
                kb_rows.append([InlineKeyboardButton(text=f"♻️ Восстановить {ts}", callback_data=f"adm:bk:restore:{ts}")])
        kb_rows.append([InlineKeyboardButton(text="💾 Создать бэкап", callback_data="adm:bk:create")])
        kb_rows.append([InlineKeyboardButton(text="📤 Скачать базу", callback_data="adm:bk:download")])
        kb_rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")])
        kb = InlineKeyboardMarkup(inline_keyboard=kb_rows)
        text = (
            "💾 <b>Бэкапы</b>\n"
            f"<blockquote>Сохранённых: <b>{len(backups)}</b>\n"
            "Хранятся 30 дней.</blockquote>"
        )
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:bk:create")
    async def cb_bk_create(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        ts = mm.create_backup()
        if ts:
            mm.admin_log(f"Создан бэкап {ts}")
            await cb.answer("Создан", show_alert=True)
            await cb.message.edit_text(f"✅ Бэкап создан: <code>{ts}</code>", reply_markup=_back(), parse_mode="HTML")
        else:
            await cb.answer("Ошибка", show_alert=True)

    @dp.callback_query(F.data == "adm:bk:download")
    async def cb_bk_download(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        try:
            data = json.dumps(mm.memory, ensure_ascii=False, indent=2).encode("utf-8")
            from aiogram.types import BufferedInputFile
            await cb.message.answer_document(BufferedInputFile(data, filename="users_backup.json"), caption="📤 Текущая база")
            await cb.answer()
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)

    @dp.callback_query(F.data.startswith("adm:bk:restore:"))
    async def cb_bk_restore(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        ts = cb.data.split(":", 3)[3]
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, восстановить", callback_data=f"adm:bk:ok:{ts}"),
             InlineKeyboardButton(text="❌ Отмена", callback_data="adm:backups")]
        ])
        await cb.message.edit_text(
            f"♻️ <b>Восстановить бэкап?</b>\n<blockquote><code>{ts}</code>\nТекущая база будет заменена.</blockquote>",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("adm:bk:ok:"))
    async def cb_bk_ok(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        ts = cb.data.split(":", 3)[3]
        ok = mm.restore_backup(ts)
        if ok:
            mm.admin_log(f"Восстановлен бэкап {ts}")
            await cb.answer("Восстановлено")
            await cb.message.edit_text(f"✅ База восстановлена из <code>{ts}</code>.", reply_markup=_back(), parse_mode="HTML")
        else:
            await cb.answer("Не найден", show_alert=True)

    # ============ 🔍 ПОИСК / МОДЕРАЦИЯ ============
    @dp.callback_query(F.data == "adm:search")
    async def cb_search(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        banned = [uid for uid, u in mm.memory.items() if u.get("banned")]
        muted = [uid for uid, u in mm.memory.items() if mm.is_muted(uid)]
        today = datetime.now().strftime("%Y-%m-%d")
        online = [uid for uid, u in mm.memory.items() if u.get("last_request_date") == today]
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔎 Найти юзера", callback_data="adm:find")],
            [InlineKeyboardButton(text=f"🚫 Забаненные ({len(banned)})", callback_data="adm:banned"),
             InlineKeyboardButton(text=f"🔇 Муты ({len(muted)})", callback_data="adm:muted")],
            [InlineKeyboardButton(text=f"🟢 Онлайн сегодня ({len(online)})", callback_data="adm:online")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text("🔍 <b>Поиск и модерация</b>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:find")
    async def cb_find(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP2.find_q)
        await cb.message.edit_text(
            "🔎 Введи ID или @username.",
            reply_markup=_back()
        )
        await cb.answer()

    @dp.message(AP2.find_q, ~F.text.startswith("/"))
    async def find_q_input(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        q = (message.text or "").strip()
        uid = None
        if q.isdigit():
            uid = int(q)
        else:
            u = q.lstrip("@").lower()
            for k, v in mm.memory.items():
                un = (v.get("username") or "").lstrip("@").lower()
                if un and un == u:
                    uid = k; break
        await state.clear()
        if not uid or uid not in mm.memory:
            await message.answer("❌ Не нашёл.")
            return
        u = mm.memory[uid]
        await message.answer(
            f"👤 <code>{uid}</code> — XP <b>{u.get('xp',0)}</b>, VIP: <b>{'ДА' if mm.is_premium(uid) else 'нет'}</b>, "
            f"бан: <b>{'ДА' if u.get('banned') else 'нет'}</b>, мут: <b>{'ДА' if mm.is_muted(uid) else 'нет'}</b>",
            parse_mode="HTML"
        )

    @dp.callback_query(F.data == "adm:banned")
    async def cb_banned(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        banned = [(uid, u.get("ban_reason", "")) for uid, u in mm.memory.items() if u.get("banned")]
        if not banned:
            body = "<i>Никто не забанен.</i>"
        else:
            body = "\n".join([f"<code>{uid}</code> — {html.escape(r or '—')}" for uid, r in banned[:50]])
        await cb.message.edit_text(f"🚫 <b>Забаненные</b>\n<blockquote>{body}</blockquote>", reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:muted")
    async def cb_muted(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        muted = [(uid, u.get("muted_until", "")) for uid, u in mm.memory.items() if mm.is_muted(uid)]
        if not muted:
            body = "<i>Никто не в муте.</i>"
        else:
            body = "\n".join([f"<code>{uid}</code> — до {until}" for uid, until in muted[:50]])
        await cb.message.edit_text(f"🔇 <b>Муты</b>\n<blockquote>{body}</blockquote>", reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:online")
    async def cb_online(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        today = datetime.now().strftime("%Y-%m-%d")
        online = [uid for uid, u in mm.memory.items() if u.get("last_request_date") == today]
        if not online:
            body = "<i>Сегодня никого.</i>"
        else:
            body = "\n".join([f"• <code>{uid}</code>" for uid in online[:60]])
        await cb.message.edit_text(f"🟢 <b>Онлайн сегодня</b> ({len(online)})\n<blockquote>{body}</blockquote>", reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    # ============ 👮 РОЛИ ============
    @dp.callback_query(F.data == "adm:roles")
    async def cb_roles(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        mods = mm.list_moderators()
        body = "\n".join([f"• <code>{uid}</code>" for uid in mods]) if mods else "<i>Модераторов нет.</i>"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить модера", callback_data="adm:role:add"),
             InlineKeyboardButton(text="🗑 Убрать модера", callback_data="adm:role:del")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(f"👮 <b>Модераторы</b>\n<blockquote>{body}</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data.in_(["adm:role:add", "adm:role:del"]))
    async def cb_role_action(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        mode = cb.data.split(":")[2]
        await state.update_data(role_mode=mode)
        await state.set_state(AP2.role_id)
        await cb.message.edit_text("Введи ID пользователя:", reply_markup=_back())
        await cb.answer()

    @dp.message(AP2.role_id, ~F.text.startswith("/"))
    async def role_id_input(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        try:
            uid = int(message.text.strip())
        except Exception:
            await message.answer("❌ Введи числовой ID.")
            return
        data = await state.get_data()
        mode = data.get("role_mode", "add")
        mm.set_moderator(uid, mode == "add")
        mm.admin_log(f"{'Добавлен' if mode == 'add' else 'Убран'} модер {uid}")
        await state.clear()
        await message.answer(f"✅ {'Добавлен' if mode == 'add' else 'Убран'} модератор <code>{uid}</code>.", parse_mode="HTML")

    # ============ ⚙️ НАСТРОЙКИ ============
    @dp.callback_query(F.data == "adm:settings")
    async def cb_settings(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        s = mm.get_settings()
        text = (
            "⚙️ <b>Настройки</b>\n"
            "<blockquote>"
            f"📊 Дневной лимит: <b>{s.get('default_limit', 10)}</b>\n"
            f"🤖 Модель: <code>{html.escape(str(llm_router.models.get('gemini', config.OPENAI_MODEL)))}</code>\n"
            f"📝 Промпт: <b>{'кастомный' if s.get('system_prompt') else 'стандартный'}</b>"
            "</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Изменить лимит", callback_data="adm:ai:limit")],
            [InlineKeyboardButton(text="✏️ Промпт", callback_data="adm:ai:prompt")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    # ============ 📋 ЛОГИ ============
    @dp.callback_query(F.data == "adm:logs")
    async def cb_logs(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        logs = mm.get_admin_log(30)
        if not logs:
            body = "<i>Логов действий админа пока нет.</i>"
        else:
            lines = []
            for it in logs:
                ts = datetime.fromtimestamp(it.get("ts", 0)).strftime("%d.%m %H:%M")
                lines.append(f"• <i>{ts}</i> — {html.escape(it.get('text',''))}")
            body = "\n".join(lines)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📄 Полный bot.log", callback_data="adm:logfile")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(f"📋 <b>Последние действия</b>\n<blockquote>{body}</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:logfile")
    async def cb_logfile(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        try:
            await cb.message.answer_document(FSInputFile('bot.log'), caption='Полный bot.log')
            await cb.answer()
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)

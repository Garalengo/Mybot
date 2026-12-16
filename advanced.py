import asyncio
import html
import logging
import os
import time
from datetime import datetime

from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery

import config
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


class AdvStates(StatesGroup):
    stopword_add = State()
    stopword_del = State()
    tag_set = State()
    economy_set = State()
    banner_set = State()
    quote_set = State()
    prompt_add = State()
    mod_find = State()


_msg_times = {}


def adv_contains_stopword(mm, text):
    if not text:
        return False
    words = mm.get_stopwords()
    if not words:
        return False
    low = text.lower()
    return any(w in low for w in words)


def adv_check_automute(mm, uid):
    now = time.time()
    arr = [t for t in _msg_times.get(uid, []) if now - t < 10]
    arr.append(now)
    _msg_times[uid] = arr
    if len(arr) >= 8:
        mm.mute_user(uid, 5)
        _msg_times[uid] = []
        return True
    return False


def adv_track_event(mm, uid, event):
    try:
        mm.track_event(uid, event)
    except Exception:
        pass


def _is_staff(uid):
    return uid == ADMIN_ID


def _back(cb_data="adv:menu"):
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data=cb_data)]]
    )


def register_advanced(dp, bot, mm, ai):

    # ===== меню "Дополнительно" =====
    @dp.callback_query(F.data == "adv:menu")
    async def adv_menu(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚫 Стоп-слова", callback_data="adv:stopwords"),
             InlineKeyboardButton(text="🚨 Жалобы", callback_data="adv:reports")],
            [InlineKeyboardButton(text="🏷 Теги", callback_data="adv:tags"),
             InlineKeyboardButton(text="💰 Экономика", callback_data="adv:economy")],
            [InlineKeyboardButton(text="📈 Отчёты", callback_data="adv:stats"),
             InlineKeyboardButton(text="🎨 Контент", callback_data="adv:content")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(
            "🧩 <b>Дополнительно</b>\n<blockquote>Выбери раздел.</blockquote>",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    # ===== стоп-слова =====
    @dp.callback_query(F.data == "adv:stopwords")
    async def adv_sw(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        words = mm.get_stopwords()
        body = html.escape(", ".join(words[:50])) if words else "<i>Список пуст.</i>"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить", callback_data="adv:sw:add"),
             InlineKeyboardButton(text="🗑 Удалить", callback_data="adv:sw:del")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await cb.message.edit_text(
            f"🚫 <b>Стоп-слова</b>\n<blockquote>{body}</blockquote>",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data == "adv:sw:add")
    async def adv_sw_add(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.stopword_add)
        await cb.message.edit_text("✏️ Введи слово для добавления:", reply_markup=_back("adv:stopwords"))
        await cb.answer()

    @dp.message(AdvStates.stopword_add, ~F.text.startswith("/"))
    async def adv_sw_add_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        ok = mm.add_stopword(message.text)
        await state.clear()
        await message.answer("✅ Добавлено." if ok else "ℹ️ Уже есть.")

    @dp.callback_query(F.data == "adv:sw:del")
    async def adv_sw_del(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.stopword_del)
        await cb.message.edit_text("🗑 Введи слово для удаления:", reply_markup=_back("adv:stopwords"))
        await cb.answer()

    @dp.message(AdvStates.stopword_del, ~F.text.startswith("/"))
    async def adv_sw_del_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        ok = mm.remove_stopword(message.text)
        await state.clear()
        await message.answer("✅ Удалено." if ok else "ℹ️ Не найдено.")

    # ===== жалобы =====
    @dp.callback_query(F.data == "adv:reports")
    async def adv_reports(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        reps = mm.get_reports(20)
        if not reps:
            body = "<i>Жалоб нет.</i>"
        else:
            lines = []
            for r in reps:
                lines.append(
                    f"• <code>{r['from']}</code> → <code>{r['target']}</code>: "
                    f"{html.escape((r.get('text') or '')[:100])}"
                )
            body = "\n".join(lines)
        await cb.message.edit_text(
            f"🚨 <b>Жалобы</b>\n<blockquote>{body}</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    # ===== теги =====
    @dp.callback_query(F.data == "adv:tags")
    async def adv_tags(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.tag_set)
        await cb.message.edit_text(
            "🏷 Введи <b>ID</b> и <b>тег</b> через пробел.\n"
            "<blockquote>Например: <code>7516994147 друг</code></blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AdvStates.tag_set, ~F.text.startswith("/"))
    async def adv_tag_set_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        parts = message.text.split(maxsplit=1)
        if len(parts) < 2 or not parts[0].isdigit():
            await message.answer("❌ Формат: <code>ID тег</code>", parse_mode="HTML")
            return
        uid, tag = int(parts[0]), parts[1].strip()
        ok = mm.add_tag(uid, tag)
        await state.clear()
        await message.answer("✅ Тег добавлен." if ok else "ℹ️ Уже есть.")

    # ===== экономика =====
    @dp.callback_query(F.data == "adv:economy")
    async def adv_econ(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        e = mm.get_economy()
        text = (
            "💰 <b>Экономика</b>\n<blockquote>"
            f"Скидка VIP: <b>{e.get('discount', 0)}%</b> до <b>{e.get('discount_until', '—')}</b>\n"
            f"Партнёрка: <b>{e.get('partner_percent', 0)}%</b>\n"
            f"Цена запроса: <b>{e.get('req_price', '0.50')} ₽</b>"
            "</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Скидка %", callback_data="adv:econ:disc"),
             InlineKeyboardButton(text="✏️ Срок скидки", callback_data="adv:econ:until")],
            [InlineKeyboardButton(text="✏️ Партнёрка %", callback_data="adv:econ:partner"),
             InlineKeyboardButton(text="✏️ Цена запроса", callback_data="adv:econ:price")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.message(Command("economy"), StateFilter("*"))
    async def cmd_economy(message: types.Message):
        if not _is_staff(message.from_user.id):
            return
        e = mm.get_economy()
        text = (
            "💰 <b>Экономика</b>\n<blockquote>"
            f"Скидка VIP: <b>{e.get('discount', 0)}%</b> до <b>{e.get('discount_until', '—')}</b>\n"
            f"Партнёрка: <b>{e.get('partner_percent', 0)}%</b>\n"
            f"Цена запроса: <b>{e.get('req_price', '0.50')} ₽</b>"
            "</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Скидка %", callback_data="adv:econ:disc"),
             InlineKeyboardButton(text="✏️ Срок скидки", callback_data="adv:econ:until")],
            [InlineKeyboardButton(text="✏️ Партнёрка %", callback_data="adv:econ:partner"),
             InlineKeyboardButton(text="✏️ Цена запроса", callback_data="adv:econ:price")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    @dp.callback_query(F.data.startswith("adv:econ:"))
    async def adv_econ_set(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        key = cb.data.split(":")[2]
        await state.update_data(econ_key=key)
        await state.set_state(AdvStates.economy_set)
        await cb.message.edit_text(f"✏️ Введи значение для <b>{key}</b>:", reply_markup=_back("adv:economy"), parse_mode="HTML")
        await cb.answer()

    @dp.message(AdvStates.economy_set, ~F.text.startswith("/"))
    async def adv_econ_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        data = await state.get_data()
        key = data.get("econ_key")
        val = (message.text or "").strip()
        if key in ("disc", "partner"):
            try:
                val = int(val)
            except Exception:
                await message.answer("❌ Введи число.")
                return
        map_key = {"disc": "discount", "until": "discount_until",
                   "partner": "partner_percent", "price": "req_price"}.get(key, key)
        mm.set_economy(map_key, val)
        await state.clear()
        await message.answer("✅ Сохранено.")

    # ===== отчёты =====
    @dp.callback_query(F.data == "adv:stats")
    async def adv_stats(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        funnel = mm.get_funnel()
        ret = mm.get_retention()
        hours = mm.get_hourly_activity()
        top_ref = mm.get_top_referrers(5)
        vip_today = mm.get_vip_grants()
        top_hours = sorted(hours.items(), key=lambda x: x[1], reverse=True)[:5]
        funnel_txt = ", ".join([f"{k}:{v}" for k, v in funnel.items()]) or "—"
        hours_txt = ", ".join([f"{h}:{c}" for h, c in top_hours]) or "—"
        ref_txt = ", ".join([f"{uid}:{c}" for c, uid in top_ref]) or "—"
        text = (
            "📈 <b>Отчёты</b>\n<blockquote>"
            f"🔥 Воронка сегодня: {funnel_txt}\n"
            f"💎 VIP выдано сегодня: <b>{vip_today}</b>\n"
            f"👥 Retention: D1=<b>{ret.get('d1', 0)}</b>, D7=<b>{ret.get('d7', 0)}</b>, всего <b>{ret.get('total', 0)}</b>\n"
            f"🕒 Топ часов: {hours_txt}\n"
            f"🏆 Топ рефереров: {ref_txt}"
            "</blockquote>"
        )
        await cb.message.edit_text(text, reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    # ===== контент =====
    @dp.callback_query(F.data == "adv:content")
    async def adv_content(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        b = mm.get_banner()
        q = mm.get_daily_quote()
        lib = mm.get_prompt_library()
        text = (
            "🎨 <b>Контент</b>\n<blockquote>"
            f"Баннер: <b>{'да' if b.get('url') else 'нет'}</b>\n"
            f"Цитата: <b>{'да' if q.get('text') else 'нет'}</b> (час {q.get('hour', 10)})\n"
            f"Библиотека промптов: <b>{len(lib)}</b>"
            "</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🖼 Баннер", callback_data="adv:content:banner"),
             InlineKeyboardButton(text="📝 Цитата", callback_data="adv:content:quote")],
            [InlineKeyboardButton(text="📚 Промпты", callback_data="adv:content:prompts")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adv:content:banner")
    async def adv_banner(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.banner_set)
        await cb.message.edit_text(
            "🖼 Введи <b>URL картинки</b> и текст через пробел, либо только текст:",
            reply_markup=_back("adv:content"), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AdvStates.banner_set, ~F.text.startswith("/"))
    async def adv_banner_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        parts = (message.text or "").split(maxsplit=1)
        url = parts[0] if parts[0].startswith("http") else ""
        text = parts[1] if len(parts) > 1 else ("" if url else message.text)
        mm.set_banner(url, text)
        await state.clear()
        await message.answer("✅ Баннер сохранён.")

    @dp.callback_query(F.data == "adv:content:quote")
    async def adv_quote(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.quote_set)
        await cb.message.edit_text(
            "📝 Введи <b>час</b> (0–23) и <b>текст</b> через пробел.\n"
            "<blockquote>Например: <code>10 Доброе утро, погнали!</code></blockquote>",
            reply_markup=_back("adv:content"), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AdvStates.quote_set, ~F.text.startswith("/"))
    async def adv_quote_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        try:
            parts = (message.text or "").split(maxsplit=1)
            hour = int(parts[0])
            text = parts[1]
            if not (0 <= hour <= 23):
                raise Exception()
        except Exception:
            await message.answer("❌ Формат: <час> <текст>", parse_mode="HTML")
            return
        mm.set_daily_quote(text, hour)
        await state.clear()
        await message.answer("✅ Цитата сохранена.")

    @dp.callback_query(F.data == "adv:content:prompts")
    async def adv_prompts(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id):
            return
        lib = mm.get_prompt_library()
        body = "\n".join(
            [f"• <b>{html.escape(p['title'])}</b>: {html.escape(p['prompt'][:60])}" for p in lib[-15:]]
        ) or "<i>Пусто.</i>"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить", callback_data="adv:content:prompts:add")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:content")],
        ])
        await cb.message.edit_text(
            f"📚 <b>Промпты</b>\n<blockquote>{body}</blockquote>",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data == "adv:content:prompts:add")
    async def adv_prompts_add(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.prompt_add)
        await cb.message.edit_text(
            "➕ Введи <b>Название</b> и <b>промпт</b> через <code>|</code>.\n"
            "<blockquote>Например: <code>Космос | космонавт на Марсе, фотореализм</code></blockquote>",
            reply_markup=_back("adv:content:prompts"), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AdvStates.prompt_add, ~F.text.startswith("/"))
    async def adv_prompts_add_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        parts = (message.text or "").split("|", 1)
        if len(parts) < 2:
            await message.answer("❌ Формат: Название | промпт")
            return
        mm.add_prompt_example(parts[0].strip(), parts[1].strip())
        await state.clear()
        await message.answer("✅ Промпт добавлен в библиотеку.")

    # ===== /status и /reload =====
    @dp.message(Command("status"), StateFilter("*"))
    async def cmd_status(message: types.Message):
        if not _is_staff(message.from_user.id):
            return
        now = time.time()
        lines = []
        for k in llm_router.cooldown_until:
            left = int(llm_router.cooldown_until[k] - now)
            st = "🟢" if left <= 0 else f"🟡 кулдаун {left}с"
            lines.append(f"• <b>{k}</b> — {st} (fails: {llm_router.fail_count.get(k, 0)})")
        await message.answer(
            "🧪 <b>Статус</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>",
            parse_mode="HTML"
        )

    @dp.message(Command("reload"), StateFilter("*"))
    async def cmd_reload(message: types.Message):
        if not _is_staff(message.from_user.id):
            return
        await message.answer("♻️ Настройки перечитаны из Redis (применяются автоматически).")

    # ===== /poll =====
    @dp.message(Command("poll"), StateFilter("*"))
    async def cmd_poll(message: types.Message):
        if not _is_staff(message.from_user.id):
            return
        parts = (message.text or "").split("|")
        if len(parts) < 3:
            await message.answer(
                "Формат: <code>/poll Вопрос | Вариант1 | Вариант2</code>",
                parse_mode="HTML"
            )
            return
        q = parts[0].replace("/poll", "").strip()
        opts = [p.strip() for p in parts[1:] if p.strip()]
        ok = 0
        for uid in list(mm.memory.keys()):
            try:
                await bot.send_poll(uid, q, opts, is_anonymous=False)
                ok += 1
                await asyncio.sleep(0.05)
            except Exception:
                pass
        await message.answer(f"✅ Опрос отправлен {ok} юзерам.")

    # ===== /report =====
    @dp.message(Command("report"), StateFilter("*"))
    async def cmd_report(message: types.Message):
        uid = message.from_user.id
        parts = (message.text or "").split(maxsplit=2)
        target = None
        reason = "без описания"

        if message.reply_to_message and message.reply_to_message.from_user:
            target = message.reply_to_message.from_user.id
            reason = parts[1] if len(parts) > 1 else "без описания"
        elif len(parts) >= 2:
            q = parts[1].strip()
            if q.isdigit():
                target = int(q)
            else:
                ql = q.lstrip("@").lower()
                for k, v in mm.memory.items():
                    if (v.get("username") or "").lstrip("@").lower() == ql:
                        target = k
                        break
            if len(parts) == 3:
                reason = parts[2]

        if not target:
            await message.answer(
                "🚨 <b>Как пожаловаться</b>\n<blockquote>"
                "В группе: ответь на сообщение нарушителя и напиши <code>/report причина</code>\n"
                "В личке: <code>/report ID причина</code> или <code>/report @username причина</code>"
                "</blockquote>", parse_mode="HTML"
            )
            return
        if target == uid:
            await message.answer("🙃 На себя жаловаться нельзя.")
            return

        mm.add_report(uid, target, reason)
        mm.track_event(uid, "report")
        await message.answer("🚨 Жалоба отправлена. Спасибо!")

        text = (
            f"🚨 <b>Жалоба</b>\n<blockquote>От: <code>{uid}</code>\n"
            f"На: <code>{target}</code>\nПричина: {html.escape(reason)}</blockquote>"
        )
        try:
            await bot.send_message(ADMIN_ID, text, parse_mode="HTML")
        except Exception:
            pass
        for mid in mm.list_moderators():
            if mid != ADMIN_ID:
                try:
                    await bot.send_message(mid, text, parse_mode="HTML")
                except Exception:
                    pass

    # ===== /mod =====
    @dp.message(Command("mod"), StateFilter("*"))
    async def cmd_mod(message: types.Message):
        if not _is_staff(message.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔎 Найти юзера", callback_data="mod:find"),
             InlineKeyboardButton(text="🚫 Забаненные", callback_data="adm:banned")],
            [InlineKeyboardButton(text="🔇 Муты", callback_data="adm:muted"),
             InlineKeyboardButton(text="🟢 Онлайн", callback_data="adm:online")],
            [InlineKeyboardButton(text="🚨 Жалобы", callback_data="adv:reports")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await message.answer("👮 <b>Меню модера</b>", reply_markup=kb, parse_mode="HTML")

    @dp.callback_query(F.data == "mod:find")
    async def mod_find(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id):
            return
        await state.set_state(AdvStates.mod_find)
        await cb.message.edit_text(
            "🔎 Введи ID или @username:",
            reply_markup=_back("adm:home")
        )
        await cb.answer()

    @dp.message(AdvStates.mod_find, ~F.text.startswith("/"))
    async def mod_find_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id):
            return
        q = (message.text or "").strip()
        uid = int(q) if q.isdigit() else None
        if not uid:
            ql = q.lstrip("@").lower()
            for k, v in mm.memory.items():
                if (v.get("username") or "").lstrip("@").lower() == ql:
                    uid = k
                    break
        await state.clear()
        if not uid or uid not in mm.memory:
            await message.answer("❌ Не нашёл.")
            return
        u = mm.memory[uid]
        hist = mm.get_ban_history(uid)
        hist_txt = "\n".join(
            [f"• {h['ts']} — {html.escape(h.get('reason', ''))} ({h.get('hours') or '∞'}ч)"
             for h in hist[-5:]]
        ) or "нет"
        tags = mm.get_tags(uid)
        await message.answer(
            f"👤 <code>{uid}</code>\n<blockquote>"
            f"⭐ XP: <b>{u.get('xp', 0)}</b>, VIP: <b>{'да' if mm.is_premium(uid) else 'нет'}</b>\n"
            f"🏷 Теги: {', '.join(tags) or '—'}\n"
            f"🚫 Баны:\n{hist_txt}"
            "</blockquote>", parse_mode="HTML"
        )

    # ===== фоновые задачи =====
    async def _backup_task():
        while True:
            try:
                now = datetime.now()
                if now.hour == 3 and now.minute == 0:
                    ts = mm.create_backup()
                    if ts:
                        log_chat = os.environ.get("LOG_CHAT_ID")
                        if log_chat:
                            try:
                                await bot.send_message(
                                    int(log_chat),
                                    f"💾 Автобэкап создан: <code>{ts}</code>",
                                    parse_mode="HTML"
                                )
                            except Exception:
                                pass
                        logger.info(f"Автобэкап: {ts}")
            except Exception as e:
                logger.error(f"backup task: {e}")
            await asyncio.sleep(60)

    async def _quote_task():
        while True:
            try:
                q = mm.get_daily_quote()
                if q.get("text"):
                    now = datetime.now()
                    today = now.strftime("%Y-%m-%d")
                    if now.hour == int(q.get("hour", 10)) and now.minute < 2:
                        key = f"quote_sent:{today}"
                        sent_already = False
                        try:
                            if mm.redis:
                                sent_already = bool(mm.redis.get(key))
                        except Exception:
                            pass
                        if not sent_already:
                            for uid in list(mm.memory.keys()):
                                try:
                                    await bot.send_message(
                                        uid,
                                        f"📝 <b>Цитата дня:</b>\n"
                                        f"<blockquote>{html.escape(q['text'])}</blockquote>",
                                        parse_mode="HTML"
                                    )
                                    await asyncio.sleep(0.05)
                                except Exception:
                                    pass
                            try:
                                if mm.redis:
                                    mm.redis.set(key, "1", ex=86400)
                            except Exception:
                                pass
            except Exception as e:
                logger.error(f"quote task: {e}")
            await asyncio.sleep(60)

    asyncio.create_task(_backup_task())
    asyncio.create_task(_quote_task())

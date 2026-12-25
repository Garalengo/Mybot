from fmt import safe_truncate_html
import asyncio
import html
import json
import logging
import os
import time
from datetime import datetime

from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile
)

import config
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


class AP(StatesGroup):
    user_input = State()
    user_action = State()
    promo_code = State()
    promo_pack = State()
    broadcast_target = State()
    broadcast_text = State()
    broadcast_btn = State()
    ai_prompt = State()
    ai_model = State()
    ai_limit = State()
    find_q = State()
    backup_import = State()


def _home_kb():
    kb = [
        [InlineKeyboardButton(text="👥 Пользователи", callback_data="adm:users"),
         InlineKeyboardButton(text="🎟️ Промокоды", callback_data="adm:promos")],
        [InlineKeyboardButton(text="📊 Аналитика", callback_data="adm:stats"),
         InlineKeyboardButton(text="📢 Рассылки", callback_data="adm:broadcast")],
        [InlineKeyboardButton(text="🧪 Диагностика", callback_data="adm:diag"),
         InlineKeyboardButton(text="🧠 Промпт / Модель", callback_data="adm:ai")],
        [InlineKeyboardButton(text="🎛 Провайдер", callback_data="adm:provider")],
        [InlineKeyboardButton(text="💾 Бэкапы", callback_data="adm:backups"),
         InlineKeyboardButton(text="🔍 Поиск / Модерация", callback_data="adm:search")],
        [InlineKeyboardButton(text="👮 Роли", callback_data="adm:roles"),
         InlineKeyboardButton(text="⚙️ Настройки", callback_data="adm:settings")],
        [InlineKeyboardButton(text="🧠 Темы пользователя", callback_data="adm:topics"),
         InlineKeyboardButton(text="📋 Логи", callback_data="adm:logs")],
        [InlineKeyboardButton(text="🧩 Дополнительно", callback_data="adv:menu")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)


def _back():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")]])


def _home_text(mm):
    users = len(mm.memory)
    return (
        f"👑 <b>Админ-панель</b>\n"
        f"<blockquote>Пользователей в базе: <b>{users}</b>\n"
        f"Модель: <code>{config.OPENAI_MODEL}</code></blockquote>\n"
        f"Выбери раздел кнопкой ниже."
    )


def register_admin(dp, bot, mm, ai):
    # ============ HOME ============
    @dp.message(Command("admin"), StateFilter("*"))
    async def cmd_admin(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        await state.clear()
        await message.answer(_home_text(mm), reply_markup=_home_kb(), parse_mode="HTML")


    @dp.message(Command("cancel"), StateFilter("*"))
    async def cmd_cancel_admin(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID:
            return
        await state.clear()
        await message.answer("✅ Действие отменено.", reply_markup=_home_kb())

    _topic_admin_handlers(dp, bot, mm)

    @dp.callback_query(F.data == "adm:home")
    async def cb_home(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.clear()
        await cb.message.edit_text(_home_text(mm), reply_markup=_home_kb(), parse_mode="HTML")
        await cb.answer()

    # ============ ПОЛЬЗОВАТЕЛИ ============
    @dp.callback_query(F.data == "adm:users")
    async def cb_users(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP.user_input)
        await cb.message.edit_text(
            "👥 <b>Пользователи</b>\n<blockquote>Введи ID или @username (если был сохранён).</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP.user_input, ~F.text.startswith("/"))
    async def user_lookup(message: types.Message, state: FSMContext):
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
        if not uid:
            await message.answer("❌ Не нашёл. Введи числовой ID.")
            return
        await state.clear()
        u = mm.peek_user(uid) or {}
        if not u:
            await message.answer(f"❌ ID <code>{uid}</code> не в базе.", parse_mode="HTML")
            return
        xp = u.get("xp", 0); lvl = xp // 10 + 1
        vip = mm.is_premium(uid)
        banned = mm.is_banned(uid)
        muted = mm.is_muted(uid)
        topics = len(u.get("topics", []))
        text = (
            f"👤 <b>Карточка пользователя</b> <code>{uid}</code>\n"
            f"<blockquote>"
            f"⭐ XP: <b>{xp}</b> (ур. {lvl})\n"
            f"💎 VIP: <b>{'ДА до ' + str(u.get('premium_until')) if vip else 'нет'}</b>\n"
            f"📈 Сегодня: <b>{u.get('daily_requests', 0)}</b>\n"
            f"🎁 Бонус рулетки: <b>{u.get('bonus_requests', 0)}</b>\n"
            f"⚡ Доп. запросы: <b>{u.get('extra_requests', 0)}</b>\n"
            f"👥 Рефералов: <b>{u.get('referrals', 0)}</b>\n"
            f"🧠 Тем: <b>{topics}</b>\n"
            f"🚫 Бан: <b>{'ДА — ' + u.get('ban_reason', '') if banned else 'нет'}</b>\n"
            f"🔇 Мут: <b>{'ДА до ' + u.get('muted_until', '') if muted else 'нет'}</b>\n"
            f"📅 Последняя активность: <b>{u.get('last_request_date') or '—'}</b>"
            f"</blockquote>"
        )
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💎 +VIP", callback_data=f"adm:u:vip:{uid}"),
             InlineKeyboardButton(text="💎 -VIP", callback_data=f"adm:u:delvip:{uid}")],
            [InlineKeyboardButton(text="⚡ +Запросы", callback_data=f"adm:u:req:{uid}"),
             InlineKeyboardButton(text="🔄 Сброс лимитов", callback_data=f"adm:u:reset:{uid}")],
            [InlineKeyboardButton(text="⭐ Сброс XP", callback_data=f"adm:u:resetxp:{uid}"),
             InlineKeyboardButton(text="🚫 Бан/Разбан", callback_data=f"adm:u:ban:{uid}")],
            [InlineKeyboardButton(text="🔇 Мут", callback_data=f"adm:u:mute:{uid}"),
             InlineKeyboardButton(text="🗑 Удалить", callback_data=f"adm:u:del:{uid}")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")

    @dp.callback_query(F.data.startswith("adm:u:"))
    async def user_action(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        parts = cb.data.split(":")
        action, uid = parts[2], int(parts[3])
        if action == "delvip":
            mm.remove_vip(uid); mm.admin_log(f"Снят VIP с {uid}")
            await cb.answer("VIP снят"); await cb.message.edit_text(f"✅ VIP снят с <code>{uid}</code>.", parse_mode="HTML", reply_markup=_back())
        elif action == "reset":
            mm.reset_limits(uid); mm.admin_log(f"Сброс лимитов {uid}")
            await cb.answer("Лимиты сброшены"); await cb.message.edit_text(f"✅ Лимиты <code>{uid}</code> сброшены.", parse_mode="HTML", reply_markup=_back())
        elif action == "resetxp":
            mm.reset_xp(uid); mm.admin_log(f"Сброс XP {uid}")
            await cb.answer("XP сброшен"); await cb.message.edit_text(f"✅ XP <code>{uid}</code> сброшен.", parse_mode="HTML", reply_markup=_back())
        elif action == "ban":
            if mm.is_banned(uid):
                mm.unban_user(uid); mm.admin_log(f"Разбан {uid}")
                await cb.answer("Разбанен"); await cb.message.edit_text(f"✅ <code>{uid}</code> разбанен.", parse_mode="HTML", reply_markup=_back())
            else:
                mm.ban_user(uid, "по решению админа"); mm.admin_log(f"Бан {uid}")
                await cb.answer("Забанен"); await cb.message.edit_text(f"🚫 <code>{uid}</code> забанен.", parse_mode="HTML", reply_markup=_back())
        elif action == "del":
            mm.delete_user(uid); mm.admin_log(f"Удалён {uid}")
            await cb.answer("Удалён"); await cb.message.edit_text(f"🗑 <code>{uid}</code> удалён из базы.", parse_mode="HTML", reply_markup=_back())
        elif action in ("vip", "req", "mute"):
            await state.update_data(target_uid=uid, u_action=action)
            await state.set_state(AP.user_action)
            prompt = {"vip": "Сколько дней VIP?", "req": "Сколько запросов начислить?", "mute": "На сколько минут мут?"}[action]
            await cb.message.edit_text(f"✍️ <b>{action.upper()}</b> для <code>{uid}</code>\n<blockquote>{prompt}</blockquote>", parse_mode="HTML", reply_markup=_back())
        await cb.answer()

    @dp.message(AP.user_action, ~F.text.startswith("/"))
    async def user_action_value(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        data = await state.get_data()
        uid = data.get("target_uid"); act = data.get("u_action")
        try: val = int(message.text.strip())
        except Exception:
            await message.answer("❌ Введи число."); return
        _sd = await state.get_data() if state else {}
        _sm = _sd.get("setting_mode")
        if _sm == "log_chat":
            mm.set_setting("log_chat_id", (message.text or "").strip())
            await state.clear()
            await message.answer(f"✅ Лог-чат установлен: <code>{message.text}</code>", parse_mode="HTML")
            return
        if act == "vip":
            mm.set_premium(uid, val); mm.admin_log(f"VIP {uid} на {val} дн")
            await message.answer(f"✅ VIP <code>{uid}</code> на {val} дн.", parse_mode="HTML")
        elif act == "req":
            total = mm.add_extra_requests(uid, val); mm.admin_log(f"+{val} запросов {uid}")
            await message.answer(f"✅ +{val} запросов <code>{uid}</code> (всего: {total}).", parse_mode="HTML")
        elif act == "mute":
            mm.mute_user(uid, val); mm.admin_log(f"Мут {uid} {val} мин")
            await message.answer(f"🔇 <code>{uid}</code> в муте {val} мин.", parse_mode="HTML")
        await state.clear()

    # ============ ПРОМОКОДЫ ============
    @dp.callback_query(F.data == "adm:promos")
    async def cb_promos(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        promos = mm.get_promos()
        if not promos:
            body = "<i>Промокодов пока нет.</i>"
        else:
            lines = []
            for code, it in promos.items():
                t = "VIP" if it["type"] == "vip" else "Запросы"
                lines.append(f"<code>{code}</code> — {t} {it['value']} (осталось {it['uses_left']}/{it['total_uses']})")
            body = "\n".join(lines)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Создать", callback_data="adm:promo:add"),
             InlineKeyboardButton(text="🗑 Удалить", callback_data="adm:promo:del")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text(f"🎟️ <b>Промокоды</b>\n<blockquote>{body}</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:promo:add")
    async def cb_promo_add(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP.promo_code)
        await cb.message.edit_text(
            "➕ <b>Новый промокод</b>\n<blockquote>Введи в формате:\n"
            "<code>CODE vip 30 10</code> — VIP на 30 дней, 10 использований\n"
            "<code>CODE req 50 5</code> — 50 запросов, 5 использований</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP.promo_code, ~F.text.startswith("/"))
    async def promo_add_input(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        try:
            parts = message.text.split()
            code, ptype, value, uses = parts[0].upper(), parts[1], int(parts[2]), int(parts[3])
            if ptype not in ("vip", "req"): raise Exception("type")
            ok = mm.add_promo(code, ptype, value, uses, channel=(parts[4] if len(parts) > 4 else None))
            if not ok:
                await message.answer("❌ Такой код уже есть.")
                return
            mm.admin_log(f"Создан промокод {code} ({ptype} {value} x{uses})")
            await state.clear()
            await message.answer(f"✅ Промокод <code>{code}</code> создан.", parse_mode="HTML")
        except Exception:
            await message.answer("❌ Формат: <code>CODE vip|req value uses [@channel]</code>", parse_mode="HTML")

    @dp.callback_query(F.data == "adm:promo:del")
    async def cb_promo_del(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(AP.promo_pack)
        await cb.message.edit_text("🗑 Введи код для удаления:", reply_markup=_back())
        await cb.answer()

    @dp.message(AP.promo_pack, ~F.text.startswith("/"))
    async def promo_del_input(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        code = message.text.strip().upper()
        ok = mm.delete_promo(code)
        await state.clear()
        if ok:
            mm.admin_log(f"Удалён промокод {code}")
            await message.answer(f"✅ Промокод <code>{code}</code> удалён.", parse_mode="HTML")
        else:
            await message.answer("❌ Такого кода нет.")

    # ============ АНАЛИТИКА ============
    @dp.callback_query(F.data == "adm:stats")
    async def cb_stats(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        today = datetime.now().strftime("%Y-%m-%d")
        users = mm.memory
        total = len(users)
        active_today = 0; req_today = 0; vip_active = 0; refs_total = 0
        banned = 0; muted = 0; mods = 0
        for uid, d in users.items():
            if d.get("last_request_date") == today:
                active_today += 1; req_today += d.get("daily_requests", 0)
            if mm.is_premium(uid): vip_active += 1
            refs_total += d.get("referrals", 0)
            if d.get("banned"): banned += 1
            if mm.is_muted(uid): muted += 1
            if d.get("moderator"): mods += 1
        text = (
            "📊 <b>Аналитика</b>\n\n"
            "<blockquote>"
            f"👥 Всего: <b>{total}</b>\n"
            f"🔥 Активных сегодня: <b>{active_today}</b>\n"
            f"📈 Запросов сегодня: <b>{req_today}</b>\n"
            f"💎 VIP: <b>{vip_active}</b>\n"
            f"👥 Рефералов: <b>{refs_total}</b>\n"
            f"🚫 Бан: <b>{banned}</b> · 🔇 Мут: <b>{muted}</b> · 👮 Модеры: <b>{mods}</b>"
            "</blockquote>"
        )
        await cb.message.edit_text(text, reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    # ============ РАССЫЛКИ ============
    @dp.callback_query(F.data == "adm:broadcast")
    async def cb_broadcast(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📣 Всем", callback_data="adm:bc:all"),
             InlineKeyboardButton(text="💎 VIP", callback_data="adm:bc:vip")],
            [InlineKeyboardButton(text="🔥 Активные 7д", callback_data="adm:bc:active"),
             InlineKeyboardButton(text="😴 Спящие 7д", callback_data="adm:bc:sleep")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text("📢 <b>Рассылка</b>\n<blockquote>Выбери сегмент:</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data.startswith("adm:bc:"))
    async def cb_bc_seg(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        seg = cb.data.split(":")[2]
        await state.update_data(seg=seg)
        await state.set_state(AP.broadcast_text)
        await cb.message.edit_text(
            f"📢 Сегмент: <b>{seg}</b>\n<blockquote>Отправь текст рассылки (HTML можно).</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(AP.broadcast_text, ~F.text.startswith("/"))
    async def bc_text(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        data = await state.get_data()
        seg = data.get("seg", "all")
        text = message.text
        await state.clear()
        today = datetime.now().strftime("%Y-%m-%d")
        targets = []
        for uid, d in mm.memory.items():
            if uid == ADMIN_ID: continue
            if mm.is_banned(uid): continue
            if seg == "vip" and not mm.is_premium(uid): continue
            if seg == "active" and d.get("last_request_date") != today: continue
            if seg == "sleep" and d.get("last_request_date") == today: continue
            targets.append(uid)
        await message.answer(f"⏳ Рассылка на {len(targets)} юзеров...")
        ok = 0
        for uid in targets:
            try:
                await bot.send_message(uid, text, parse_mode="HTML")
                ok += 1; await asyncio.sleep(0.05)
            except Exception: pass
        mm.admin_log(f"Рассылка ({seg}) — {ok}/{len(targets)}")
        await message.answer(f"✅ Отправлено: {ok} из {len(targets)}")

    # ============ ДИАГНОСТИКА ============
    @dp.callback_query(F.data == "adm:diag")
    async def cb_diag(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🤖 Тест LLM", callback_data="adm:diag:llm"),
             InlineKeyboardButton(text="🗄 Тест БД", callback_data="adm:diag:db")],
            [InlineKeyboardButton(text="🔄 Сброс кулдаунов", callback_data="adm:diag:reset"),
             InlineKeyboardButton(text="📈 Статус провайдеров", callback_data="adm:diag:status")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text("🧪 <b>Диагностика</b>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:diag:llm")
    async def cb_diag_llm(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        await cb.message.edit_text("⏳ Проверяю LLM...")
        t0 = time.time()
        try:
            pref = mm.get_setting("preferred_provider") or None
            text, prov = await llm_router.chat(
                [{"role": "user", "content": "Ответь одним словом: OK"}],
                max_tokens=500,
                prefer=pref
            )
            ms = int((time.time() - t0) * 1000)
            res = f"✅ Ответ через <b>{prov}</b> за {ms} мс:\n<blockquote>{html.escape((text or '')[:200])}</blockquote>"
        except Exception as e:
            res = f"❌ Ошибка: <code>{html.escape(str(e)[:300])}</code>"
        await cb.message.edit_text(res, reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:diag:db")
    async def cb_diag_db(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        try:
            ok = mm.redis is not None
            if ok:
                mm.redis.set("bot_diag_test", "ping", ex=60)
                val = mm.redis.get("bot_diag_test")
                ok = val in ("ping", b"ping")
            res = f"✅ БД работает ({'Upstash' if ok else 'ошибка'})"
        except Exception as e:
            res = f"❌ БД: <code>{html.escape(str(e)[:200])}</code>"
        await cb.message.edit_text(res, reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:diag:reset")
    async def cb_diag_reset(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        try:
            for k in list(llm_router.cooldown_until.keys()):
                llm_router.cooldown_until[k] = 0
                llm_router.fail_count[k] = 0
            res = "✅ Кулдауны сброшены."
        except Exception as e:
            res = f"❌ {html.escape(str(e))}"
        await cb.message.edit_text(res, reply_markup=_back(), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adm:diag:status")
    async def cb_diag_status(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        lines = []
        now = time.time()
        for k in llm_router.cooldown_until:
            left = int(llm_router.cooldown_until[k] - now)
            st = "🟢 ок" if left <= 0 else f"🟡 кулдаун {left}с"
            fails = llm_router.fail_count.get(k, 0)
            lines.append(f"• <b>{k}</b> — {st} (fails: {fails})")
        pref = mm.get_setting("preferred_provider") or "auto"
        lines.append(f"🎛 Выбор: <b>{pref}</b>")
        await cb.message.edit_text("📡 <b>Статус провайдеров</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>", reply_markup=_back(), parse_mode="HTML")
        await cb.answer()


class _TopicAdminStates(StatesGroup):
    waiting_user = State()
    waiting_reply = State()


def _topic_admin_handlers(dp, bot, mm):
    @dp.callback_query(F.data == "adm:topics")
    async def cb_adm_topics(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        await state.set_state(_TopicAdminStates.waiting_user)
        await cb.message.edit_text(
            "🧠 <b>Темы пользователя</b>\n<blockquote>Введи ID пользователя, чьи темы посмотреть.</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(_TopicAdminStates.waiting_user, ~F.text.startswith("/"))
    async def adm_topics_user_in(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        try:
            uid = int(message.text.strip())
        except Exception:
            await message.answer("❌ Введи числовой ID.")
            return
        await state.clear()
        u = mm.peek_user(uid) or {}
        un = u.get("username", "")
        name = u.get("name", "") or un or f"ID {uid}"
        topics = mm.admin_get_topics(uid)
        if not topics:
            await message.answer(f"🧠 У пользователя <code>{uid}</code> тем нет.", parse_mode="HTML")
            return
        rows = []
        for t in topics[:10]:
            rows.append([InlineKeyboardButton(
                text=f"🧠 {t['title'][:30]} ({t['count']})",
                callback_data=f"adm:tv:{uid}:{t['id']}"
            )])
        rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")])
        await message.answer(
            f"🧠 <b>Темы</b> пользователя <code>{uid}</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data.startswith("adm:tv:"))
    async def adm_topic_view(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        p = cb.data.split(":", 3)
        uid = int(p[2]); tid = p[3]
        msgs = mm.admin_get_topic_messages(uid, tid, limit=30)
        topic = mm.admin_get_topic(uid, tid)
        title = html.escape(topic["title"]) if topic else "Тема"
        if not msgs:
            body = "<i>Сообщений нет.</i>"
        else:
            parts_txt = []
            for m in msgs:
                role = m.get("role")
                if role == "user": who = "👤 Пользователь"
                elif m.get("admin"): who = "👑 Создатель"
                else: who = "🤖 Бот"
                content = html.escape((m.get("content") or "")[:600])
                parts_txt.append(f"<b>{who}:</b>\n<blockquote>{content}</blockquote>")
            body = "\n".join(parts_txt)
            if len(body) > 3500: body = safe_truncate_html(body, 3500)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✍️ Ответить", callback_data=f"adm:tr:{uid}:{tid}")],
            [InlineKeyboardButton(text="🔙 К темам", callback_data=f"adm:tl:{uid}")],
            [InlineKeyboardButton(text="🏠 В админку", callback_data="adm:home")],
        ])
        await cb.message.edit_text(
            f"🧠 <b>Тема:</b> {title}\n<code>ID юзера: {uid}</code>\n\n{body}",
            reply_markup=kb, parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("adm:tl:"))
    async def adm_topic_list(cb: CallbackQuery):
        if cb.from_user.id != ADMIN_ID: return
        uid = int(cb.data.split(":")[2])
        topics = mm.admin_get_topics(uid)
        rows = []
        for t in topics[:10]:
            rows.append([InlineKeyboardButton(
                text=f"🧠 {t['title'][:30]} ({t['count']})",
                callback_data=f"adm:tv:{uid}:{t['id']}"
            )])
        rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")])
        await cb.message.edit_text(
            f"🧠 <b>Темы</b> пользователя <code>{uid}</code>",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("adm:tr:"))
    async def adm_topic_reply_start(cb: CallbackQuery, state: FSMContext):
        if cb.from_user.id != ADMIN_ID: return
        p = cb.data.split(":", 3)
        await state.update_data(target_user_id=int(p[2]), topic_id=p[3])
        await state.set_state(_TopicAdminStates.waiting_reply)
        await cb.message.edit_text(
            "✍️ <b>Ответ в тему</b>\n<blockquote>Напиши текст ответа. Он появится у пользователя как ответ бота.</blockquote>",
            reply_markup=_back(), parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(_TopicAdminStates.waiting_reply, ~F.text.startswith("/"))
    async def adm_topic_reply_send(message: types.Message, state: FSMContext):
        if message.from_user.id != ADMIN_ID: return
        data = await state.get_data()
        uid = data.get("target_user_id"); tid = data.get("topic_id")
        text = (message.text or "").strip()
        if not uid or not tid or not text:
            await message.answer("❌ Пустой ответ.")
            await state.clear()
            return
        topic = mm.admin_get_topic(uid, tid)
        title = topic["title"] if topic else "Тема"
        ok = mm.admin_add_message(uid, tid, "assistant", text, by_admin=True)
        await state.clear()
        if not ok:
            await message.answer("❌ Не удалось сохранить.")
            return
        mm.set_active_topic(uid, tid)
        try:
            await bot.send_message(
                uid,
                f"👑 <b>Создатель ответил в теме «{html.escape(title)}»:</b>\n<blockquote>{html.escape(safe_truncate_html(text, 1500))}</blockquote>",
                parse_mode="HTML"
            )
        except Exception:
            pass
        await message.answer("✅ Ответ отправлен и сохранён в теме.")

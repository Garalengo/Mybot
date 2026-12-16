import asyncio, html, json, logging, os, random, re, time
from datetime import datetime, timedelta
from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, FSInputFile, BufferedInputFile
import config
from llm_router import router as llm_router

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147

class AdvStates(StatesGroup):
    stopword_add = State()
    tag_set = State()
    economy_set = State()
    banner_set = State()
    quote_set = State()
    poll_text = State()
    sched_text = State()
    ban_reason = State()
    mod_find = State()
    mod_ban_id = State()

_msg_times = {}

def adv_contains_stopword(mm, text):
    if not text: return False
    words = mm.get_stopwords()
    low = text.lower()
    return any(w in low for w in words)

def adv_check_automute(mm, uid):
    now = time.time()
    arr = [t for t in _msg_times.get(uid, []) if now - t < 10]
    arr.append(now); _msg_times[uid] = arr
    if len(arr) >= 8:
        mm.mute_user(uid, 5); _msg_times[uid] = []
        return True
    return False

def _is_staff(uid):
    return uid == ADMIN_ID



def adv_track_event(mm, uid, event):
    try:
        mm.track_event(uid, event)
    except Exception:
        pass


def register_advanced(dp, bot, mm, ai):

    @dp.message(Command("economy"), StateFilter("*"))
    async def cmd_economy_fallback(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        e = mm.get_economy()
        text = ("💰 <b>Экономика</b>\n<blockquote>"
                f"Скидка VIP: <b>{e.get('discount',0)}%</b> до <b>{e.get('discount_until','—')}</b>\n"
                f"Партнёрка: <b>{e.get('partner_percent',0)}%</b>\n"
                f"Цена запроса: <b>{e.get('req_price','0.50')} ₽</b>"
                "</blockquote>")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Скидка %", callback_data="adv:econ:disc"),
             InlineKeyboardButton(text="✏️ Срок скидки", callback_data="adv:econ:until")],
            [InlineKeyboardButton(text="✏️ Партнёрка %", callback_data="adv:econ:partner"),
             InlineKeyboardButton(text="✏️ Цена запроса", callback_data="adv:econ:price")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await message.answer(text, reply_markup=kb, parse_mode="HTML")


    # ===== меню "Дополнительно" =====
    @dp.callback_query(F.data == "adv:menu")
    async def adv_menu(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚫 Стоп-слова", callback_data="adv:stopwords"),
             InlineKeyboardButton(text="🚨 Жалобы", callback_data="adv:reports")],
            [InlineKeyboardButton(text="🏷 Теги", callback_data="adv:tags"),
             InlineKeyboardButton(text="💰 Экономика", callback_data="adv:economy")],
            [InlineKeyboardButton(text="📈 Отчёты", callback_data="adv:stats"),
             InlineKeyboardButton(text="🎨 Контент", callback_data="adv:content")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
        ])
        await cb.message.edit_text("🧩 <b>Дополнительно</b>\n<blockquote>Выбери раздел.</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    # ===== стоп-слова =====
    @dp.callback_query(F.data == "adv:stopwords")
    async def adv_sw(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        words = mm.get_stopwords()
        body = "\n".join(words[:50]) if words else "<i>Список пуст.</i>"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить", callback_data="adv:sw:add"),
             InlineKeyboardButton(text="🗑 Удалить", callback_data="adv:sw:del")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await cb.message.edit_text(f"🚫 <b>Стоп-слова</b>\n<blockquote>{html.escape(body)}</blockquote>", reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "adv:sw:add")
    async def adv_sw_add(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id): return
        await state.set_state(AdvStates.stopword_add)
        await cb.message.edit_text("Введи слово для добавления:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adv:stopwords")]]))
        await cb.answer()

    @dp.message(AdvStates.stopword_add, ~F.text.startswith("/"))
    async def adv_sw_add_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id): return
        ok = mm.add_stopword(message.text)
        await state.clear()
        await message.answer("✅ Добавлено." if ok else "ℹ️ Уже есть.")

    @dp.callback_query(F.data == "adv:sw:del")
    async def adv_sw_del(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        words = mm.get_stopwords()
        if not words:
            await cb.answer("Список пуст", show_alert=True); return
        kb_rows = [[InlineKeyboardButton(text=w[:20], callback_data=f"adv:sw:del:{w[:20]}")] for w in words[:10]]
        kb_rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="adv:stopwords")])
        await cb.message.edit_text("Выбери слово для удаления:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows))
        await cb.answer()

    @dp.callback_query(F.data.startswith("adv:sw:del:"))
    async def adv_sw_del_do(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        w = cb.data.split(":",3)[3]
        ok = mm.remove_stopword(w)
        await cb.answer("Удалено" if ok else "Не найдено", show_alert=True)

    # ===== жалобы =====
    @dp.callback_query(F.data == "adv:reports")
    async def adv_reports(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        reps = mm.get_reports(20)
        if not reps:
            body = "<i>Жалоб нет.</i>"
        else:
            body = "\n".join([f"• <code>{r['from']}</code> → <code>{r['target']}</code>: {html.escape(r.get('text','')[:100])}" for r in reps])
        await cb.message.edit_text(f"🚨 <b>Жалобы</b>\n<blockquote>{body}</blockquote>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")]]), parse_mode="HTML")
        await cb.answer()

    # ===== теги =====
    @dp.callback_query(F.data == "adv:tags")
    async def adv_tags(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        await cb.message.edit_text("🏷 Введи ID и тег через пробел (например: <code>7516994147 друг</code>):", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")]]))
        await cb.answer()

    # ===== экономика =====
    @dp.callback_query(F.data == "adv:economy")
    async def adv_econ(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        e = mm.get_economy()
        text = ("💰 <b>Экономика</b>\n<blockquote>"
                f"Скидка VIP: <b>{e.get('discount',0)}%</b> до <b>{e.get('discount_until','—')}</b>\n"
                f"Партнёрка: <b>{e.get('partner_percent',0)}%</b>\n"
                f"Цена запроса: <b>{e.get('req_price','0.50')} ₽</b>"
                "</blockquote>")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Скидка %", callback_data="adv:econ:disc"),
             InlineKeyboardButton(text="✏️ Срок скидки", callback_data="adv:econ:until")],
            [InlineKeyboardButton(text="✏️ Партнёрка %", callback_data="adv:econ:partner"),
             InlineKeyboardButton(text="✏️ Цена запроса", callback_data="adv:econ:price")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")],
        ])
        await cb.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data.startswith("adv:econ:"))
    async def adv_econ_set(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id): return
        key = cb.data.split(":")[2]
        await state.update_data(econ_key=key)
        await state.set_state(AdvStates.economy_set)
        await cb.message.edit_text(f"Введи значение для <b>{key}</b>:", parse_mode="HTML")
        await cb.answer()

    @dp.message(AdvStates.economy_set, ~F.text.startswith("/"))
    async def adv_econ_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id): return
        data = await state.get_data(); key = data.get("econ_key")
        val = message.text.strip()
        if key in ("disc","partner"):
            try: val = int(val)
            except: await message.answer("❌ Число."); return
        mm.set_economy(key, val)
        await state.clear()
        await message.answer("✅ Сохранено.")

    # ===== отчёты =====
    @dp.callback_query(F.data == "adv:stats")
    async def adv_stats(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        funnel = mm.get_funnel()
        ret = mm.get_retention()
        hours = mm.get_hourly_activity()
        top_ref = mm.get_top_referrers(5)
        vip_today = mm.get_vip_grants()
        top_hours = sorted(hours.items(), key=lambda x: x[1], reverse=True)[:5]
        text = (
            "📈 <b>Отчёты</b>\n\n"
            "<blockquote>"
            f"🔥 Воронка сегодня: {funnel}\n"
            f"💎 VIP выдано сегодня: <b>{vip_today}</b>\n"
            f"👥 Retention: D1=<b>{ret.get('d1',0)}</b>, D7=<b>{ret.get('d7',0)}</b>, всего <b>{ret.get('total',0)}</b>\n"
            f"🕒 Топ часов: {', '.join([f'{h}:{c}' for h,c in top_hours]) or '—'}\n"
            f"🏆 Топ рефереров: {', '.join([f'{uid}:{c}' for c,uid in top_ref]) or '—'}"
            "</blockquote>"
        )
        await cb.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adv:menu")]]), parse_mode="HTML")
        await cb.answer()

    # ===== контент =====
    @dp.callback_query(F.data == "adv:content")
    async def adv_content(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        b = mm.get_banner(); q = mm.get_daily_quote()
        text = ("🎨 <b>Контент</b>\n<blockquote>"
                f"Баннер: <b>{'да' if b.get('url') else 'нет'}</b>\n"
                f"Цитата: <b>{'да' if q.get('text') else 'нет'}</b> (час {q.get('hour',10)})\n"
                f"Библиотека промптов: <b>{len(mm.get_prompt_library())}</b>"
                "</blockquote>")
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
        if not _is_staff(cb.from_user.id): return
        await state.set_state(AdvStates.banner_set)
        await cb.message.edit_text("Введи URL картинки и текст через пробел (или только текст):", parse_mode="HTML")
        await cb.answer()

    @dp.message(AdvStates.banner_set, ~F.text.startswith("/"))
    async def adv_banner_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id): return
        parts = message.text.split(maxsplit=1)
        url = parts[0] if parts[0].startswith("http") else ""
        text = parts[1] if len(parts) > 1 else ("" if url else message.text)
        mm.set_banner(url, text)
        await state.clear()
        await message.answer("✅ Баннер сохранён.")

    @dp.callback_query(F.data == "adv:content:quote")
    async def adv_quote(cb: CallbackQuery, state: FSMContext):
        if not _is_staff(cb.from_user.id): return
        await state.set_state(AdvStates.quote_set)
        await cb.message.edit_text("Введи час (0-23) и текст через пробел:", parse_mode="HTML")
        await cb.answer()

    @dp.message(AdvStates.quote_set, ~F.text.startswith("/"))
    async def adv_quote_save(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id): return
        try:
            parts = message.text.split(maxsplit=1); hour = int(parts[0]); text = parts[1]
        except: await message.answer("❌ Формат: <час> <текст>"); return
        mm.set_daily_quote(text, hour)
        await state.clear()
        await message.answer("✅ Цитата сохранена.")

    @dp.callback_query(F.data == "adv:content:prompts")
    async def adv_prompts(cb: CallbackQuery):
        if not _is_staff(cb.from_user.id): return
        lib = mm.get_prompt_library()
        body = "\n".join([f"• <b>{html.escape(p['title'])}</b>: {html.escape(p['prompt'][:60])}" for p in lib[-10:]]) or "<i>Пусто.</i>"
        await cb.message.edit_text(f"📚 <b>Промпты</b>\n<blockquote>{body}</blockquote>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adv:content")]]), parse_mode="HTML")
        await cb.answer()

    # ===== /status /reload =====
    @dp.message(Command("status"))
    async def cmd_status(message: types.Message):
        if not _is_staff(message.from_user.id): return
        now = time.time()
        lines = [f"• <b>{k}</b> — {'🟢' if llm_router.cooldown_until[k]<=now else '🟡 кулдаун'}" for k in llm_router.cooldown_until]
        await message.answer("🧪 <b>Статус</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>", parse_mode="HTML")

    @dp.message(Command("reload"))
    async def cmd_reload(message: types.Message):
        if not _is_staff(message.from_user.id): return
        await message.answer("♻️ Настройки перечитаны из Redis (применяются автоматически).")

    # ===== /poll =====
    @dp.message(Command("poll"))
    async def cmd_poll(message: types.Message):
        if not _is_staff(message.from_user.id): return
        parts = message.text.split("|")
        if len(parts) < 3:
            await message.answer("Формат: <code>/poll Вопрос | Вариант1 | Вариант2</code>", parse_mode="HTML"); return
        q = parts[0].replace("/poll","").strip(); opts = [p.strip() for p in parts[1:]]
        ok = 0
        for uid in mm.memory:
            try:
                await bot.send_poll(uid, q, opts, is_anonymous=False); ok += 1; await asyncio.sleep(0.05)
            except: pass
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
                    target = k; break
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

    rid = mm.add_report(uid, target, reason)
    mm.track_event(uid, "report")
    await message.answer("🚨 Жалоба отправлена. Спасибо!")

    text = f"🚨 <b>Жалоба</b>\n<blockquote>От: <code>{uid}</code>\nНа: <code>{target}</code>\nПричина: {html.escape(reason)}</blockquote>"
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


@dp.message(Command("mod"))
    async def cmd_mod(message: types.Message):
        if not _is_staff(message.from_user.id): return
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
        if not _is_staff(cb.from_user.id): return
        await state.set_state(AdvStates.mod_find)
        await cb.message.edit_text("Введи ID или @username:", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")]]))
        await cb.answer()

    @dp.message(AdvStates.mod_find, ~F.text.startswith("/"))
    async def mod_find_in(message: types.Message, state: FSMContext):
        if not _is_staff(message.from_user.id): return
        q = message.text.strip()
        uid = int(q) if q.isdigit() else None
        if not uid:
            for k,v in mm.memory.items():
                if (v.get("username") or "").lstrip("@").lower() == q.lstrip("@").lower():
                    uid = k; break
        await state.clear()
        if not uid or uid not in mm.memory:
            await message.answer("❌ Не нашёл."); return
        u = mm.memory[uid]
        hist = mm.get_ban_history(uid)
        hist_txt = "\n".join([f"• {h['ts']} — {html.escape(h['reason'])} ({h.get('hours') or '∞'}ч)" for h in hist[-5:]]) or "нет"
        tags = mm.get_tags(uid)
        await message.answer(
            f"👤 <code>{uid}</code>\n<blockquote>"
            f"⭐ XP: <b>{u.get('xp',0)}</b>, VIP: <b>{'да' if mm.is_premium(uid) else 'нет'}</b>\n"
            f"🏷 Теги: {', '.join(tags) or '—'}\n"
            f"🚫 Баны:\n{hist_txt}"
            "</blockquote>",
            parse_mode="HTML"
        )

    # ===== задачи =====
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
                                await bot.send_message(int(log_chat), f"💾 Автобэкап создан: <code>{ts}</code>", parse_mode="HTML")
                            except: pass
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
                    if now.hour == int(q.get("hour",10)) and now.minute < 2:
                        key = f"quote_sent:{today}"
                        if not (mm.redis and mm.redis.get(key)):
                            for uid in list(mm.memory.keys()):
                                try:
                                    await bot.send_message(uid, f"📝 <b>Цитата дня:</b>\n<blockquote>{html.escape(q['text'])}</blockquote>", parse_mode="HTML")
                                    await asyncio.sleep(0.05)
                                except: pass
                            if mm.redis: mm.redis.set(key, "1", ex=86400)
            except Exception as e:
                logger.error(f"quote task: {e}")
            await asyncio.sleep(60)

    asyncio.create_task(_backup_task())
    asyncio.create_task(_quote_task())

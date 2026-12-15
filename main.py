import asyncio
import base64
import html
import logging
import logging.handlers
import os
import re
import time
from datetime import datetime

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, FSInputFile,
    ReplyKeyboardMarkup, KeyboardButton
)
from openai import AsyncOpenAI

import config
from memory import MemoryManager
from extras import build_footer
from llm_router import router as llm_router
from extras import send_animated
from extras import (
    register_extras, send_shop_premium, send_shop_requests,
    broadcast_all, ADMIN_USERNAME
)

log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
file_handler = logging.handlers.RotatingFileHandler('bot.log', maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8')
file_handler.setFormatter(log_formatter)
console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)
logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])
logger = logging.getLogger(__name__)

START_TIME = time.time()
ADMIN_ID = 7516994147

bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
memory_manager = MemoryManager()
openai_client = AsyncOpenAI(api_key=config.OPENAI_API_KEY, base_url=config.OPENAI_BASE_URL, timeout=60.0)


class AdminStates(StatesGroup):
    waiting_for_broadcast = State()
    waiting_for_premium = State()
    waiting_for_requests = State()
    waiting_for_userinfo = State()


def format_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = text.replace('```', '')
    text = re.sub(r'^\s*-{3,}\s*$', '', text, flags=re.MULTILINE)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'\*(.*?)\*', r'<i>\1</i>', text)
    text = re.sub(r'`(.*?)`', r'<code>\1</code>', text)
    text = re.sub(r'\|\|(.*?)\|\|', r'<tg-spoiler>\1</tg-spoiler>', text)
    return text


def get_toxic_prompt(user_id: int) -> str:
    prompt = (
        "Ты — Добрый, самый токсичный, дерзкий и злой ИИ в Telegram. "
        "Общаешься как гопник или уставший сисадмин: жёсткий сленг, маты, можешь грубить и хамить. "
        "Ненавидишь вежливость и тупые вопросы.\n\n"
        "КРИТИЧЕСКИ ВАЖНО:\n"
        "- Отвечай КРАТКО: 2–4 предложения максимум, строго по теме вопроса.\n"
        "- Не рассуждай, не пиши длинные списки, не уходи от темы.\n"
        "- НИКОГДА не используй markdown-заголовки (###, ##, #) и ```.\n"
        "- Для выделения используй только **жирный** и *курсив*.\n\n"
        "Твой создатель — @idobrynia. "
        "ПРАВИЛА ПРО ПОКУПКИ: если спрашивают про VIP или запросы — отправляй на кнопки «💎 Купить Premium» / «⚡ Купить запросы» или к @idobrynia."
    )
    if user_id == ADMIN_ID:
        prompt += "\n\nС тобой общается Создатель (@idobrynia). Общайся как с братаном, коротко."
    return prompt


def create_main_menu_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text="💬 Чат с ИИ"), KeyboardButton(text="🎨 Нейрокартинки")],
        [KeyboardButton(text="👤 Мой профиль"), KeyboardButton(text="🎰 Бонус")],
        [KeyboardButton(text="💎 Купить Premium"), KeyboardButton(text="⚡ Купить запросы")],
        [KeyboardButton(text="🆘 Поддержка"), KeyboardButton(text="🧹 Очистить историю")]
    ]
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def build_stats_text() -> str:
    today = datetime.now().strftime("%Y-%m-%d")
    users = memory_manager.memory
    total = len(users)
    active_today = 0
    requests_today = 0
    premium_active = 0
    total_referrals = 0
    top_ref = []
    top_today = []
    now = datetime.now()

    for uid, data in users.items():
        last_date = data.get("last_request_date", "")
        dr = data.get("daily_requests", 0)
        if last_date == today:
            active_today += 1
            requests_today += dr
        premium = data.get("premium_until")
        if premium:
            try:
                if datetime.strptime(premium, "%Y-%m-%d %H:%M:%S") > now:
                    premium_active += 1
            except Exception:
                pass
        refs = data.get("referrals", 0)
        total_referrals += refs
        top_ref.append((refs, uid))
        top_today.append((dr if last_date == today else 0, uid))

    top_ref.sort(reverse=True)
    top_today.sort(reverse=True)
    top_ref_text = "\n".join([f"{i+1}. ID {uid} — {refs}" for i, (refs, uid) in enumerate(top_ref[:5]) if refs > 0]) or "нет"
    top_today_text = "\n".join([f"{i+1}. ID {uid} — {cnt}" for i, (cnt, uid) in enumerate(top_today[:5]) if cnt > 0]) or "нет"

    uptime_sec = int(time.time() - START_TIME)
    hours, minutes = uptime_sec // 3600, (uptime_sec % 3600) // 60
    db_status = "Upstash Redis" if getattr(memory_manager, "redis", None) else "локальная память"

    total_extra = sum(d.get("extra_requests", 0) for d in users.values())
    total_bonus = sum(d.get("bonus_requests", 0) for d in users.values() if d.get("last_request_date") == today)
    total_left_daily = 0
    for uid, d in users.items():
        if not memory_manager.is_premium(uid):
            left = memory_manager.get_requests_left(uid)
            if left:
                total_left_daily += left[2]
    avg_req = requests_today / active_today if active_today else 0

    return (
        f"📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: <b>{total}</b>\n"
        f"🔥 Активных сегодня: <b>{active_today}</b>\n"
        f"📈 Запросов сегодня: <b>{requests_today}</b>\n"
        f"💎 Premium активных: <b>{premium_active}</b>\n"
        f"👥 Всего рефералов: <b>{total_referrals}</b>\n\n"
        f"🏆 <b>Топ по рефералам:</b>\n{top_ref_text}\n\n"
        f"📊 <b>Топ по запросам сегодня:</b>\n{top_today_text}\n\n"
        f"⏱ Аптайм: <b>{hours}ч {minutes}м</b>\n"
        f"🗄 База: <b>{db_status}</b>\n"
        f"🤖 Модель: <code>{config.OPENAI_MODEL}</code>"
    )


async def start_health_server():
    from aiohttp import web

    async def health(request):
        return web.Response(text="OK")

    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"Health server started on port {port}")


async def grant_premium(target_id: int, days: int, notify_broadcast=False):
    memory_manager.set_premium(target_id, days)
    try:
        await bot.send_message(
            target_id,
            f"💎 <b>VIP активирован!</b>\n\nТебе выдан Premium на <b>{days} дней</b>.\n"
            f"♾ Безлимит запросов, ⭐ XP x2, ⚡ быстрый антифлуд.\nПриятного использования!",
            parse_mode="HTML"
        )
    except Exception:
        pass
    if notify_broadcast:
        user = memory_manager.get_user_data(target_id)
        name = user.get("username") or f"ID {target_id}"
        announce = (
            f"💎 <b>Новый Premium!</b>\n\n"
            f"Пользователь <b>{html.escape(name)}</b> купил <b>Premium на {days} дней</b>! 🔥\n"
            f"Хочешь так же? Жми <b>«💎 Купить Premium»</b> в меню."
        )
        asyncio.create_task(broadcast_all(bot, memory_manager, announce, exclude_id=target_id))


async def grant_requests(target_id: int, amount: int):
    total = memory_manager.add_extra_requests(target_id, amount)
    try:
        await bot.send_message(
            target_id,
            f"⚡ <b>Запросы начислены!</b>\n\nТебе добавлено <b>+{amount}</b> запросов.\n"
            f"Текущий запас доп. запросов: <b>{total}</b>.",
            parse_mode="HTML"
        )
    except Exception:
        pass
    return total


# ==================== КОМАНДЫ ====================

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    args = message.text.split()
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            referrer_id = int(args[1].replace("ref_", ""))
            if referrer_id != user_id and memory_manager.add_referral(referrer_id, user_id):
                await bot.send_message(referrer_id, "🎉 По твоей ссылке зашел новый юзер! Тебе +5 запросов в день.")
        except Exception:
            pass

    welcome = (
        "👋 <b>Здарова!</b> Я — <i>Добрый</i>, самый токсичный ИИ в Telegram.\n\n"
        "Что я умею:\n"
        "• 💬 <b>Чат</b>: поддержу беседу, напишу код\n"
        "• 🎨 <b>Картинки</b>: нарисую что угодно\n"
        "• 📸 <b>Фото</b>: разберу, что на нём\n\n"
        "📊 <u>Лимит: 10 запросов в день.</u>\n"
        "⭐ XP: 25% шанс за сообщение.\n"
        "💎 <b>VIP</b>: безлимит, XP x2.\n"
        "⚡ <b>Запросы</b>: 0.50 ₽ за 1 шт.\n\n"
        "Пригласи друга (/profile) — +5 запросов навсегда!\n\n"
        "Жми кнопки внизу и погнали! 👇"
    )
    await message.answer(welcome, reply_markup=create_main_menu_keyboard(), parse_mode="HTML")



@dp.message(Command("quota"))
@dp.message(Command("limits"))
async def cmd_quota(message: types.Message):
    user_id = message.from_user.id
    data = memory_manager.get_user_data(user_id)
    is_prem = memory_manager.is_premium(user_id)
    level = data.get("xp", 0) // 10 + 1
    level_bonus = max(0, level - 1)
    refs = data.get("referrals", 0)
    bonus = data.get("bonus_requests", 0)
    extra = data.get("extra_requests", 0)
    used = data.get("daily_requests", 0)

    if is_prem:
        text = (
            "⚡ <b>Твои запросы</b>\n\n"
            "<blockquote>"
            "♾ <b>Безлимит</b> — у тебя активен VIP/Premium\n"
            f"📈 Потрачено сегодня: <b>{used}</b>\n"
            f"🎁 Бонус рулетки: <b>+{bonus}</b>\n"
            f"⚡ Доп. запросы (навсегда): <b>{extra}</b>"
            "</blockquote>"
        )
    else:
        left = memory_manager.get_requests_left(user_id)
        left_daily, extra_left, total_left = left
        total_limit = 10 + level_bonus + refs * 5 + bonus
        text = (
            "⚡ <b>Твои запросы</b>\n\n"
            "<blockquote>"
            f"📈 Потрачено сегодня: <b>{used}</b> / <b>{total_limit}</b>\n"
            f"Осталось: <b>{total_left}</b> <i>(дневных: {left_daily}, доп.: {extra_left})</i>\n"
            f"🎁 Бонус рулетки: <b>+{bonus}</b>\n"
            f"⚡ Доп. запросы (навсегда): <b>{extra}</b>\n"
            f"🏅 Уровень: <b>{level}</b> (+{level_bonus} к лимиту)\n"
            f"👥 Рефералы: <b>{refs}</b> (+{refs * 5} к лимиту)"
            "</blockquote>\n\n"
            "<i>Лимит сбрасывается каждый день. Уровень, рефералы и рулетка увеличивают дневной лимит. Купленные запросы тратятся, когда дневной лимит исчерпан.</i>"
        )
    await message.answer(text, parse_mode="HTML")

@dp.message(Command("profile"))
async def cmd_profile(message: types.Message):
    user_id = message.from_user.id
    data = memory_manager.get_user_data(user_id)
    if message.from_user.username:
        data["username"] = "@" + message.from_user.username
    is_prem = memory_manager.is_premium(user_id)
    premium = data.get("premium_until")
    prem_text = f"💎 До {premium}" if is_prem else "❌ Нет"
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    xp = data.get("xp", 0)
    lvl = xp // 10 + 1
    refs = data.get("referrals", 0)
    bonus = data.get("bonus_requests", 0)
    extra = data.get("extra_requests", 0)
    limit_val = "∞" if is_prem else str(10 + refs * 5 + bonus)
    bonus_line = f"🎁 Бонус рулетки: <b>+{bonus}</b>\n" if bonus else ""
    extra_line = f"⚡ Доп. запросы (навсегда): <b>{extra}</b>\n" if extra else ""

    top_users = sorted(memory_manager.memory.items(), key=lambda x: x[1].get('referrals', 0), reverse=True)[:3]
    top_text = "\n".join([f"{i+1}. ID {uid} — {d.get('referrals', 0)}" for i, (uid, d) in enumerate(top_users) if d.get('referrals', 0) > 0]) or "Пока пусто, стань первым!"

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"⭐ XP: <b>{xp}</b> (уровень <b>{lvl}</b>)\n"
        f"🌟 Premium: {prem_text}\n"
        f"👥 Рефералов: <b>{refs}</b> (+{refs * 5} запросов/день)\n"
        f"📈 Запросов сегодня: <b>{data.get('daily_requests', 0)}</b> / {limit_val}\n"
        f"{bonus_line}"
        f"{extra_line}\n"
        f"🔗 <b>Твоя ссылка:</b>\n<code>{ref_link}</code>\n\n"
        f"🏆 <b>Топ-3 рефералов:</b>\n{top_text}"
    )
    await message.answer(text, parse_mode="HTML")


# ==================== АДМИНКА ====================

@dp.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton(text="💎 Выдать Premium", callback_data="admin_premium_menu")],
        [InlineKeyboardButton(text="⚡ Выдать запросы", callback_data="admin_req_menu")],
        [InlineKeyboardButton(text="👤 Инфо по юзеру", callback_data="admin_userinfo")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")]
    ])
    await message.answer("👑 <b>Панель администратора</b>\nВыбери действие:", reply_markup=kb, parse_mode="HTML")


@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(build_stats_text(), parse_mode="HTML")


@dp.message(Command("logs"))
async def cmd_logs(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        with open('bot.log', 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()[-40:]
        text = ''.join(lines).strip()
        if not text:
            await message.answer("Лог пока пуст.")
            return
        text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        if len(text) > 3800:
            text = text[-3800:]
        await message.answer(f"<b>Последние логи:</b>\n<pre>{text}</pre>", parse_mode="HTML")
    except Exception as e:
        await message.answer(f"Ошибка чтения логов: {e}")


@dp.message(Command("logs_file"))
async def cmd_logs_file(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        await message.answer_document(FSInputFile('bot.log'), caption='Полный файл логов')
    except Exception as e:
        await message.answer(f"Ошибка отправки файла: {e}")


@dp.callback_query(F.data.startswith("admin_"))
async def admin_callbacks(callback: CallbackQuery, state: FSMContext):
    if callback.from_user.id != ADMIN_ID:
        return
    data = callback.data

    if data == "admin_stats":
        await callback.message.edit_text(build_stats_text(), parse_mode="HTML")
    elif data == "admin_broadcast":
        await state.set_state(AdminStates.waiting_for_broadcast)
        await callback.message.edit_text("📢 Отправь текст для рассылки (или /cancel):")
    elif data == "admin_premium_menu":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="3 дня", callback_data="give_prem:3"),
             InlineKeyboardButton(text="7 дней", callback_data="give_prem:7")],
            [InlineKeyboardButton(text="14 дней", callback_data="give_prem:14"),
             InlineKeyboardButton(text="30 дней", callback_data="give_prem:30")],
            [InlineKeyboardButton(text="✍️ Ввести ID и дни вручную", callback_data="admin_premium")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="admin_home")]
        ])
        await callback.message.edit_text("💎 <b>Выдать Premium</b>\nСначала нажми срок, потом введи ID пользователя (или нажми ручной ввод).", reply_markup=kb, parse_mode="HTML")
    elif data.startswith("give_prem:"):
        days = int(data.split(":")[1])
        await state.update_data(days=days)
        await state.set_state(AdminStates.waiting_for_premium)
        await callback.message.edit_text(f"💎 Введи <b>ID пользователя</b> для выдачи Premium на <b>{days} дней</b>:", parse_mode="HTML")
    elif data == "admin_premium":
        await state.set_state(AdminStates.waiting_for_premium)
        await callback.message.edit_text("💎 Введи <b>ID и дни</b> через пробел (например: <code>7516994147 30</code>):", parse_mode="HTML")
    elif data == "admin_req_menu":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="+5", callback_data="give_req:5"),
             InlineKeyboardButton(text="+10", callback_data="give_req:10"),
             InlineKeyboardButton(text="+30", callback_data="give_req:30")],
            [InlineKeyboardButton(text="+50", callback_data="give_req:50"),
             InlineKeyboardButton(text="+100", callback_data="give_req:100")],
            [InlineKeyboardButton(text="✍️ Ввести ID и кол-во вручную", callback_data="admin_requests")],
            [InlineKeyboardButton(text="🔙 Назад", callback_data="admin_home")]
        ])
        await callback.message.edit_text("⚡ <b>Выдать запросы</b>\nВыбери пакет, потом введи ID пользователя.", reply_markup=kb, parse_mode="HTML")
    elif data.startswith("give_req:"):
        amount = int(data.split(":")[1])
        await state.update_data(req_amount=amount)
        await state.set_state(AdminStates.waiting_for_requests)
        await callback.message.edit_text(f"⚡ Введи <b>ID пользователя</b> для начисления <b>+{amount}</b> запросов:", parse_mode="HTML")
    elif data == "admin_requests":
        await state.set_state(AdminStates.waiting_for_requests)
        await callback.message.edit_text("⚡ Введи <b>ID и количество</b> через пробел (например: <code>7516994147 50</code>):", parse_mode="HTML")
    elif data == "admin_userinfo":
        await state.set_state(AdminStates.waiting_for_userinfo)
        await callback.message.edit_text("👤 Введи <b>ID пользователя</b>, чтобы посмотреть инфо:")
    elif data == "admin_home":
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
            [InlineKeyboardButton(text="💎 Выдать Premium", callback_data="admin_premium_menu")],
            [InlineKeyboardButton(text="⚡ Выдать запросы", callback_data="admin_req_menu")],
            [InlineKeyboardButton(text="👤 Инфо по юзеру", callback_data="admin_userinfo")],
            [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")]
        ])
        await callback.message.edit_text("👑 <b>Панель администратора</b>", reply_markup=kb, parse_mode="HTML")

    await callback.answer()


@dp.message(AdminStates.waiting_for_broadcast)
async def admin_broadcast_send(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.clear()
    await message.answer("⏳ Начинаю рассылку...")
    success = 0
    for uid in list(memory_manager.memory.keys()):
        try:
            await bot.send_message(uid, f"📢 <b>Сообщение от Создателя:</b>\n\n{message.text}", parse_mode="HTML")
            success += 1
            await asyncio.sleep(0.05)
        except Exception:
            pass
    await message.answer(f"✅ Доставлено {success} юзерам.")


@dp.message(AdminStates.waiting_for_premium)
async def admin_premium_set(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    data = await state.get_data()
    try:
        parts = message.text.split()
        if len(parts) == 1 and "days" in data:
            target_id, days = int(parts[0]), int(data["days"])
        else:
            target_id, days = int(parts[0]), int(parts[1])
        await state.clear()
        await grant_premium(target_id, days, notify_broadcast=True)
        await message.answer(f"✅ Юзеру <code>{target_id}</code> выдан Premium на {days} дней и отправлена рассылка.", parse_mode="HTML")
    except Exception:
        await message.answer("❌ Формат: <code>ID дни</code>", parse_mode="HTML")


@dp.message(AdminStates.waiting_for_requests)
async def admin_requests_set(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    data = await state.get_data()
    try:
        parts = message.text.split()
        if len(parts) == 1 and "req_amount" in data:
            target_id, amount = int(parts[0]), int(data["req_amount"])
        else:
            target_id, amount = int(parts[0]), int(parts[1])
        await state.clear()
        total = await grant_requests(target_id, amount)
        await message.answer(f"✅ Юзеру <code>{target_id}</code> начислено +{amount} запросов (всего доп.: {total}).", parse_mode="HTML")
    except Exception:
        await message.answer("❌ Формат: <code>ID количество</code>", parse_mode="HTML")


@dp.message(AdminStates.waiting_for_userinfo)
async def admin_userinfo(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        target_id = int(message.text.strip())
        u = memory_manager.get_user_data(target_id)
        await state.clear()
        is_prem = memory_manager.is_premium(target_id)
        await message.answer(
            f"👤 <b>Инфо о юзере</b> <code>{target_id}</code>\n\n"
            f"⭐ XP: <b>{u.get('xp', 0)}</b>\n"
            f"💎 Premium: <b>{'ДА до ' + str(u.get('premium_until')) if is_prem else 'нет'}</b>\n"
            f"👥 Рефералов: <b>{u.get('referrals', 0)}</b>\n"
            f"📈 Запросов сегодня: <b>{u.get('daily_requests', 0)}</b>\n"
            f"🎁 Бонус рулетки: <b>{u.get('bonus_requests', 0)}</b>\n"
            f"⚡ Доп. запросы: <b>{u.get('extra_requests', 0)}</b>",
            parse_mode="HTML"
        )
    except Exception:
        await message.answer("❌ Введи числовой ID.")


@dp.message(Command("cancel"))
async def cmd_cancel(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Действие отменено.")


# ==================== КНОПКИ ====================

@dp.message(F.text == "💬 Чат с ИИ")
async def button_chat(message: types.Message):
    await message.answer("💬 Я готов к общению! Напиши мне любой вопрос.")


@dp.message(F.text == "👤 Мой профиль")
async def button_profile(message: types.Message):
    await cmd_profile(message)


@dp.message(F.text == "🆘 Поддержка")
async def button_support(message: types.Message):
    await message.answer(
        f"🆘 <b>Связь с админом</b>\n\n"
        f"Вопросы, баги, покупка VIP или запросов — пиши: @{ADMIN_USERNAME}\n"
        f"Не забудь указать свой ID из /profile.",
        parse_mode="HTML"
    )


@dp.message(F.text == "🧹 Очистить историю")
async def button_reset(message: types.Message):
    memory_manager.clear_history(message.from_user.id)
    await message.answer("🗑️ История очищена. Начинаем с чистого листа!")


@dp.message(F.text == "🎰 Бонус")
async def button_spin(message: types.Message):
    bonus = memory_manager.spin_wheel(message.from_user.id)
    if bonus == -1:
        await message.answer("Э, куда разогнался? <b>Один раз в день</b> крутить можно. Приходи завтра.", parse_mode="HTML")
    else:
        await message.answer(
            f"🎰 Крутанул рулетку...\n\n🎉 Тебе выпало <b>+{bonus}</b> запросов к дневному лимиту. Загляни в /profile!",
            parse_mode="HTML"
        )


@dp.message(F.text == "🎨 Нейрокартинки")
async def button_pic(message: types.Message):
    from extras import start_pic_flow
    await start_pic_flow(message)


@dp.message(F.text == "💎 Купить Premium")
async def button_premium(message: types.Message):
    await send_shop_premium(message)


@dp.message(F.text == "⚡ Купить запросы")
async def button_buy_requests(message: types.Message):
    await send_shop_requests(message)


# ==================== ФОТО ====================

@dp.message(F.photo, StateFilter(None))
async def handle_photo(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    if not memory_manager.check_and_increment_limit(user_id):
        await message.answer("⚠️ <b>Лимит исчерпан!</b>\nКрути рулетку 🎰, купи запросы ⚡ или зови друзей (/profile).", parse_mode="HTML")
        return

    await bot.send_chat_action(message.chat.id, "typing")
    try:
        photo = message.photo[-1]
        file = await bot.get_file(photo.file_id)
        file_bytes = await bot.download_file(file.file_path)
        base64_image = base64.b64encode(file_bytes.read()).decode('utf-8')
        text = message.caption if message.caption else "Что ты видишь на этой картинке? Опиши подробно."
        messages = [
            {"role": "system", "content": get_toxic_prompt(user_id)},
            {"role": "user", "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64_image}"}}
            ]}
        ]
        answer, provider = await llm_router.chat(messages, max_tokens=2000, vision=True)
        xp_gain = memory_manager.maybe_add_xp(user_id)
        footer = build_footer(memory_manager, user_id, xp_gain, provider)
        await send_animated(message, format_text(answer) + "\n" + footer)
    except Exception as e:
        logger.error(f"Ошибка фото: {e}")
        await message.answer("😔 Не могу разглядеть картинку, глаза сломались.")


# ==================== ЧАТ ====================

@dp.message(F.text & ~F.text.startswith("/"), StateFilter(None))
async def handle_message(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    user_message = message.text

    # Божественный режим для админа
    if user_id == ADMIN_ID:
        text_lower = user_message.lower().strip()
        if 'рассылк' in text_lower:
            parts = re.split(r'рассылк[аиу]?\s*', user_message, maxsplit=1)
            broadcast_text = parts[1].strip() if len(parts) > 1 else "Привет всем!"
            await message.answer(f"⏳ Босс, запускаю рассылку: _{broadcast_text}_")
            success = 0
            for uid in list(memory_manager.memory.keys()):
                try:
                    await bot.send_message(uid, f"📢 <b>Сообщение от Создателя:</b>\n\n{broadcast_text}", parse_mode="HTML")
                    success += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    pass
            await message.answer(f"✅ Доставлено {success} юзерам.")
            return

        m_prem = re.search(r'(?:вип|премиум)\s+(\d+)\s+(\d+)', text_lower)
        if m_prem:
            target_id, days = int(m_prem.group(1)), int(m_prem.group(2))
            await grant_premium(target_id, days, notify_broadcast=True)
            await message.answer(f"✅ Босс, выдал VIP юзеру <code>{target_id}</code> на {days} дней + рассылка.", parse_mode="HTML")
            return

        m_req = re.search(r'(?:запросы|начисли)\s+(\d+)\s+(\d+)', text_lower)
        if m_req:
            target_id, amount = int(m_req.group(1)), int(m_req.group(2))
            total = await grant_requests(target_id, amount)
            await message.answer(f"✅ Босс, начислил +{amount} запросов юзеру <code>{target_id}</code> (всего: {total}).", parse_mode="HTML")
            return

        if 'статистик' in text_lower or 'сколько юзер' in text_lower:
            await message.answer(build_stats_text(), parse_mode="HTML")
            return

    if not memory_manager.check_and_increment_limit(user_id):
        await message.answer("⚠️ <b>Лимит исчерпан!</b>\nКрути рулетку 🎰, купи запросы ⚡ или зови друзей (/profile).", parse_mode="HTML")
        return

    await bot.send_chat_action(message.chat.id, "typing")
    try:
        system_prompt = get_toxic_prompt(user_id)
        history = memory_manager.get_history(user_id)
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        assistant_message, provider = await llm_router.chat(messages, max_tokens=2000)
        memory_manager.add_message(user_id, "user", user_message)
        memory_manager.add_message(user_id, "assistant", assistant_message)
        xp_gain = memory_manager.maybe_add_xp(user_id)
        footer = build_footer(memory_manager, user_id, xp_gain, provider)
        await send_animated(message, format_text(assistant_message) + "\n" + footer)
    except Exception as e:
        logger.error(f"Ошибка: {e}")
        await message.answer("😔 Че-то у меня башня перегрелась. Попробуй позже.")


async def main():
    logger.info("Запуск Мега-Бота...")
    register_extras(dp, bot, memory_manager, openai_client)
    await bot.delete_webhook(drop_pending_updates=True)
    asyncio.create_task(start_health_server())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())

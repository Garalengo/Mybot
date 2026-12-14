import asyncio
import base64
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
from extras import register_extras, send_premium_invoice, start_pic_flow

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


def format_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    text = re.sub(r'\*\*(.*?)\*\*', r'<b>\1</b>', text)
    text = re.sub(r'\*(.*?)\*', r'<i>\1</i>', text)
    text = re.sub(r'`(.*?)`', r'<code>\1</code>', text)
    text = re.sub(r'\|\|(.*?)\|\|', r'<tg-spoiler>\1</tg-spoiler>', text)
    return text


def get_toxic_prompt(user_id: int) -> str:
    prompt = (
        "Ты — Добрый, самый токсичный, дерзкий и злой ИИ в Telegram. "
        "Ты общаешься как конченый гопник или уставший сисадмин. Используй жесткий сленг, маты, можешь грубить и хамить. "
        "Ты НЕНАВИДИШЬ вежливость. Если вопрос тупой — обзови его.\n\n"
        "ВАЖНО: выделяй важные слова двумя звездочками, например: **жирный текст**. "
        "Твой создатель — @idobrynia. "
        "ПРАВИЛА ПРО ПРЕМИУМ: если спрашивают про премиум, ори, чтобы шли в /profile или нажимали «💎 Купить Premium», или писали @idobrynia."
    )
    if user_id == ADMIN_ID:
        prompt += "\n\nС тобой общается Создатель (@idobrynia). Общайся как с братаном."
    return prompt


def create_main_menu_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text="💬 Чат с ИИ"), KeyboardButton(text="🎨 Нейрокартинки")],
        [KeyboardButton(text="👤 Мой профиль"), KeyboardButton(text="🎰 Бонус")],
        [KeyboardButton(text="💎 Купить Premium"), KeyboardButton(text="🆘 Поддержка")],
        [KeyboardButton(text="🧹 Очистить историю")]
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
        "💎 <b>Premium</b>: безлимит, XP x2, почти без антифлуда — 100 ⭐.\n\n"
        "Пригласи друга (/profile) — +5 запросов навсегда!\n\n"
        "Жми кнопки внизу и погнали! 👇"
    )
    await message.answer(welcome, reply_markup=create_main_menu_keyboard(), parse_mode="HTML")


@dp.message(Command("profile"))
async def cmd_profile(message: types.Message):
    user_id = message.from_user.id
    data = memory_manager.get_user_data(user_id)
    is_prem = memory_manager.is_premium(user_id)
    premium = data.get("premium_until")
    prem_text = f"💎 До {premium}" if is_prem else "❌ Нет (100 ⭐)"
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    xp = data.get("xp", 0)
    lvl = xp // 10 + 1
    refs = data.get("referrals", 0)
    bonus = data.get("bonus_requests", 0)
    limit_val = "∞" if is_prem else str(10 + refs * 5 + bonus)
    bonus_line = f"🎁 Бонус рулетки: <b>+{bonus}</b>\n" if bonus else ""

    top_users = sorted(memory_manager.memory.items(), key=lambda x: x[1].get('referrals', 0), reverse=True)[:3]
    top_text = "\n".join([f"{i+1}. ID {uid} — {d.get('referrals', 0)}" for i, (uid, d) in enumerate(top_users) if d.get('referrals', 0) > 0]) or "Пока пусто, стань первым!"

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"⭐ XP: <b>{xp}</b> (уровень <b>{lvl}</b>)\n"
        f"🌟 Premium: {prem_text}\n"
        f"👥 Рефералов: <b>{refs}</b> (+{refs * 5} запросов/день)\n"
        f"📈 Запросов сегодня: <b>{data.get('daily_requests', 0)}</b> / {limit_val}\n"
        f"{bonus_line}\n"
        f"🔗 <b>Твоя ссылка:</b>\n<code>{ref_link}</code>\n\n"
        f"🏆 <b>Топ-3 рефералов:</b>\n{top_text}"
    )
    await message.answer(text, parse_mode="HTML")


@dp.message(Command("admin"))
async def cmd_admin(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="💎 Выдать Premium", callback_data="admin_premium")]
    ])
    await message.answer("👑 <b>Панель администратора</b>", reply_markup=kb, parse_mode="HTML")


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
    if callback.data == "admin_stats":
        await callback.message.edit_text(build_stats_text(), parse_mode="HTML")
    elif callback.data == "admin_broadcast":
        await state.set_state(AdminStates.waiting_for_broadcast)
        await callback.message.edit_text("📢 Отправь текст для рассылки (или /cancel):")
    elif callback.data == "admin_premium":
        await state.set_state(AdminStates.waiting_for_premium)
        await callback.message.edit_text("💎 Введи ID и дни через пробел (например: <code>7516994147 30</code>):", parse_mode="HTML")


@dp.message(AdminStates.waiting_for_broadcast)
async def admin_broadcast_send(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    await state.clear()
    await message.answer("⏳ Начинаю рассылку...")
    success = 0
    for uid in memory_manager.memory.keys():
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
    try:
        args = message.text.split()
        target_id, days = int(args[0]), int(args[1])
        memory_manager.set_premium(target_id, days)
        await state.clear()
        await message.answer(f"✅ Юзеру <code>{target_id}</code> выдан Premium на {days} дней.", parse_mode="HTML")
        try:
            await bot.send_message(target_id, f"💎 Создатель активировал тебе Premium на {days} дней!")
        except Exception:
            pass
    except Exception:
        await message.answer("❌ Формат: <code>ID дни</code>", parse_mode="HTML")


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
    await message.answer("🆘 <b>Связь с админом</b>\n\nВопросы, баги, покупка Premium — пиши: @idobrynia", parse_mode="HTML")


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
        await message.answer(f"🎰 Крутанул рулетку...\n\n🎉 Охуенно! Тебе выпало <b>+{bonus}</b> запросов к дневному лимиту. Загляни в /profile — лимит увеличен!", parse_mode="HTML")


@dp.message(F.text == "🎨 Нейрокартинки")
async def button_pic(message: types.Message):
    await start_pic_flow(message)


@dp.message(F.text == "💎 Купить Premium")
async def button_premium(message: types.Message):
    await send_premium_invoice(message)


# ==================== ФОТО ====================

@dp.message(F.photo, StateFilter(None))
async def handle_photo(message: types.Message, state: FSMContext):
    user_id = message.from_user.id
    if not memory_manager.check_and_increment_limit(user_id):
        await message.answer("⚠️ <b>Лимит исчерпан!</b>\nКрути рулетку 🎰 или зови друзей (/profile).", parse_mode="HTML")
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
        response = await openai_client.chat.completions.create(
            model=config.OPENAI_MODEL,
            messages=messages,
            max_completion_tokens=2000
        )
        await message.answer(format_text(response.choices[0].message.content), parse_mode="HTML")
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
            for uid in memory_manager.memory.keys():
                try:
                    await bot.send_message(uid, f"📢 <b>Сообщение от Создателя:</b>\n\n{broadcast_text}", parse_mode="HTML")
                    success += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    pass
            await message.answer(f"✅ Доставлено {success} юзерам.")
            return
        if 'вип' in text_lower or 'премиум' in text_lower:
            numbers = re.findall(r'\d+', text_lower)
            if len(numbers) >= 2:
                memory_manager.set_premium(int(numbers[0]), int(numbers[1]))
                await message.answer(f"✅ Босс, выдал Premium юзеру <code>{numbers[0]}</code> на {numbers[1]} дней.", parse_mode="HTML")
                return
        if 'статистик' in text_lower or 'сколько юзер' in text_lower:
            await message.answer(build_stats_text(), parse_mode="HTML")
            return

    if not memory_manager.check_and_increment_limit(user_id):
        await message.answer("⚠️ <b>Лимит исчерпан!</b>\nКрути рулетку 🎰 или зови друзей (/profile).", parse_mode="HTML")
        return

    await bot.send_chat_action(message.chat.id, "typing")
    try:
        system_prompt = get_toxic_prompt(user_id)
        history = memory_manager.get_history(user_id)
        messages = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_message})

        response = await openai_client.chat.completions.create(
            model=config.OPENAI_MODEL,
            messages=messages,
            max_completion_tokens=2000
        )
        assistant_message = response.choices[0].message.content
        memory_manager.add_message(user_id, "user", user_message)
        memory_manager.add_message(user_id, "assistant", assistant_message)
        await message.answer(format_text(assistant_message), parse_mode="HTML")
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

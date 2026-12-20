import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

from llm_router import router as llm_router
from fmt import safe_format

logger = logging.getLogger(__name__)

ACHIEVEMENTS = {
    "first_msg": ("🎯 Первое сообщение", "Ты написал боту"),
    "first_pic": ("🎨 Первая картинка", "Ты сгенерировал картинку"),
    "first_vip": ("💎 VIP", "Ты купил VIP"),
    "ref_5": ("👥 5 рефералов", "Ты пригласил 5 друзей"),
    "lvl_10": ("🏅 Уровень 10", "Ты достиг 10 уровня"),
    "streak_7": ("🔥 7 дней подряд", "Ты заходил 7 дней подряд"),
}


def update_streak(mm, uid):
    u = mm.get_user_data(uid)
    today = datetime.now().strftime("%Y-%m-%d")
    last = u.get("last_streak_date", "")
    if last == today:
        return u.get("streak", 0)
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    if last == yesterday:
        u["streak"] = u.get("streak", 0) + 1
    else:
        u["streak"] = 1
    u["last_streak_date"] = today
    mm.save_memory()
    return u["streak"]


def check_achievements(mm, uid, bot=None):
    u = mm.get_user_data(uid)
    achs = u.get("achievements") or []
    new = []

    def add(key):
        if key not in achs:
            achs.append(key)
            new.append(key)

    if u.get("daily_requests", 0) > 0:
        add("first_msg")
    if u.get("premium_until"):
        add("first_vip")
    if u.get("referrals", 0) >= 5:
        add("ref_5")
    if (u.get("xp", 0) // 10 + 1) >= 10:
        add("lvl_10")
    if u.get("streak", 0) >= 7:
        add("streak_7")

    if new:
        u["achievements"] = achs
        mm.save_memory()
    return new


def register_game(dp, bot, mm, ai):

    @dp.message(Command("battle"))
    async def cmd_battle(message: types.Message):
        question = (message.text or "").replace("/battle", "", 1).strip()
        if not question:
            await message.answer("Использование: <code>/battle вопрос</code>", parse_mode="HTML")
            return
        await message.answer("⚔️ <b>Батл:</b> Groq vs Gemini\n<blockquote>Спрашиваю обоих...</blockquote>", parse_mode="HTML")

        async def ask(name):
            try:
                txt, _ = await llm_router.chat([
                    {"role": "system", "content": "Отвечай кратко (2-4 предложения), по теме. Без ###."},
                    {"role": "user", "content": question}
                ], max_tokens=600, prefer=name)
                return txt
            except Exception as e:
                return f"❌ {e}"

        g1, g2 = await asyncio.gather(ask("groq"), ask("gemini"))
        await message.answer(f"⚡ <b>Groq:</b>\n<blockquote>{safe_format(g1)}</blockquote>", parse_mode="HTML")
        await message.answer(f"♊ <b>Gemini:</b>\n<blockquote>{safe_format(g2)}</blockquote>", parse_mode="HTML")

    @dp.message(Command("achievements"))
    async def cmd_achievements(message: types.Message):
        uid = message.from_user.id
        u = mm.get_user_data(uid)
        achs = u.get("achievements") or []
        lines = []
        for key, (title, desc) in ACHIEVEMENTS.items():
            if key in achs:
                lines.append(f"✅ <b>{title}</b> — {desc}")
            else:
                lines.append(f"🔒 {title}")
        await message.answer(
            f"🎖 <b>Достижения</b>\n<blockquote>{chr(10).join(lines)}</blockquote>",
            parse_mode="HTML"
        )

    logger.info("✅ Game module loaded: battle, achievements, streak")

import asyncio
import logging
from datetime import datetime, timedelta

from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


def register_gamification(dp, bot, mm):
    @dp.message(Command("gift"))
    async def cmd_gift(message: types.Message):
        parts = (message.text or "").split()
        if len(parts) < 3:
            await message.answer(
                "Использование: <code>/gift ID_или_@username дней</code>\n"
                "<blockquote>Например: <code>/gift 7516994147 7</code></blockquote>",
                parse_mode="HTML"
            )
            return
        target_raw, days_raw = parts[1], parts[2]
        try:
            days = int(days_raw)
            if days < 1 or days > 365:
                raise ValueError()
        except Exception:
            await message.answer("❌ Дней от 1 до 365.")
            return
        target_id = None
        if target_raw.isdigit():
            target_id = int(target_raw)
        else:
            ql = target_raw.lstrip("@").lower()
            for k, v in mm.memory.items():
                if (v.get("username") or "").lstrip("@").lower() == ql:
                    target_id = k
                    break
        if not target_id or target_id == message.from_user.id:
            await message.answer("❌ Не нашёл пользователя или это ты сам.")
            return

        cost = days * 15  # 15 запросов за день подарка
        sender = mm.get_user_data(message.from_user.id)
        if sender.get("extra_requests", 0) < cost:
            await message.answer(
                f"❌ Нужно <b>{cost}</b> доп. запросов для подарка (у тебя {sender.get('extra_requests', 0)}).",
                parse_mode="HTML"
            )
            return
        sender["extra_requests"] -= cost
        mm.set_premium(target_id, days)
        mm.save_memory()
        await message.answer(
            f"🎁 <b>Подарок отправлен!</b>\n<blockquote>Юзеру <code>{target_id}</code> — VIP на <b>{days}</b> дней.\n"
            f"Списано {cost} доп. запросов.</blockquote>",
            parse_mode="HTML"
        )
        try:
            await bot.send_message(
                target_id,
                f"🎁 <b>Тебе подарок!</b>\n<blockquote>Пользователь @{message.from_user.username or message.from_user.id} "
                f"подарил тебе VIP на <b>{days}</b> дней!</blockquote>",
                parse_mode="HTML"
            )
        except Exception:
            pass

    @dp.message(Command("streak"))
    async def cmd_streak(message: types.Message):
        uid = message.from_user.id
        u = mm.get_user_data(uid)
        streak = u.get("streak", 0)
        last = u.get("last_streak_date", "")
        today = datetime.now().strftime("%Y-%m-%d")
        alive = last == today or last == (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        msg = f"🔥 <b>Стрик:</b> {streak} дней подряд\n"
        if not alive:
            msg += "<blockquote>⚠️ Стрик прервался. Напиши любое сообщение — начнётся заново.</blockquote>"
        elif streak >= 7:
            msg += "<blockquote>🎁 Бонус за 7 дней: +5 запросов в день. Продолжай!</blockquote>"
        await message.answer(msg, parse_mode="HTML")

    @dp.message(Command("topstreak"))
    async def cmd_topstreak(message: types.Message):
        top = sorted(
            [(u.get("streak", 0), uid) for uid, u in mm.memory.items() if u.get("streak", 0) > 0],
            reverse=True
        )[:10]
        if not top:
            await message.answer("Пока ни у кого нет стрика.")
            return
        lines = [f"{i+1}. <code>{uid}</code> — 🔥 {s}" for i, (s, uid) in enumerate(top)]
        await message.answer("🏆 <b>Топ стриков</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>", parse_mode="HTML")

    logger.info("✅ Gamification loaded: /gift, /streak, /topstreak")

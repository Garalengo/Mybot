import logging
from aiogram import types, F
from aiogram.filters import Command

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


def register_promo_ext(dp, bot, mm):
    @dp.message(Command("promo"))
    async def cmd_promo_channel(message: types.Message):
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2:
            await message.answer("🎟️ <b>Промокод</b>\n<blockquote>Введи: <code>/promo КОД</code></blockquote>", parse_mode="HTML")
            return
        code = parts[1].strip().upper()
        promos = mm.get_promos()
        item = promos.get(code)
        if not item:
            await message.answer("❌ Такого промокода нет.")
            return
        # проверка: если у промокода указан канал — проверить подписку
        channel = (item.get("channel") or "").strip()
        if channel:
            try:
                ch_id = int(channel) if channel.lstrip("-").isdigit() else channel
                member = await bot.get_chat_member(ch_id, message.from_user.id)
                if member.status not in ("member", "administrator", "creator"):
                    await message.answer(
                        f"🔒 <b>Промокод только для подписчиков</b>\n<blockquote>"
                        f"Подпишись на {channel} и попробуй снова.</blockquote>",
                        parse_mode="HTML"
                    )
                    return
            except Exception as e:
                logger.warning(f"promo channel check: {e}")
                await message.answer("⚠️ Не могу проверить подписку на канал. Попробуй позже.")
                return
        # списываем
        result, msg = mm.use_promo(message.from_user.id, code)
        if result:
            await message.answer(f"✅ <b>{msg}</b>", parse_mode="HTML")
        else:
            await message.answer(f"❌ {msg}")

    logger.info("✅ PromoExt loaded: /promo с проверкой канала")

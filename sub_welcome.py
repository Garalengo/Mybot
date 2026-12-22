import logging
from aiogram import types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

logger = logging.getLogger(__name__)


def register_sub_welcome(dp, bot, mm):
    @dp.chat_member()
    async def on_chat_member(update: types.ChatMemberUpdated):
        try:
            cid = mm.get_setting("channel_id")
            if not cid:
                return
            if str(update.chat.id) != str(cid) and str(update.chat.username or "") != str(cid).lstrip("@"):
                return
            new_m = update.new_chat_member
            old_m = update.old_chat_member
            if new_m.status != "member":
                return
            if old_m.status not in ("left", "kicked"):
                return
            user = new_m.user
            if user.is_bot:
                return
            # создаём юзера в базе и записываем факт подписки
            mm.get_user_data(user.id)
            try:
                mm.add_user_fact(user.id, "Подписан на канал")
            except Exception:
                pass
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="💬 Открыть бота", url="https://t.me/DonbryiBot?start=from_channel")]
            ])
            await bot.send_message(
                user.id,
                "👋 <b>Привет, новый подписчик!</b>\n<blockquote>"
                "Спасибо, что зашёл в канал Доброго.\n"
                "В ЛС я умею: отвечать на вопросы, генерить картинки, искать информацию в интернете, "
                "и даже прожарить тебя по фото.</blockquote>\n\n"
                "👇 Жми — и попробуй бесплатно (10 запросов в день).",
                parse_mode="HTML",
                reply_markup=kb,
            )
            logger.info(f"sub_welcome: {user.id} подписался на канал")
        except Exception as e:
            logger.error(f"sub_welcome: {e}")

    logger.info("✅ SubWelcome loaded: автоприветствие новых подписчиков")

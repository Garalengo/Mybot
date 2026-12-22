import logging
from aiogram import types, F
from aiogram.filters import Command

logger = logging.getLogger(__name__)

MAX_INPUT_LEN = 4000


def is_too_long(text: str) -> bool:
    return len(text or "") > MAX_INPUT_LEN


def register_security(dp, bot, mm):
    @dp.message(Command("delete_me"))
    async def cmd_delete_me(message: types.Message):
        uid = message.from_user.id
        if uid in mm.memory:
            del mm.memory[uid]
            mm.save_memory()
        await message.answer(
            "🗑 <b>Данные удалены.</b>\n<blockquote>Все твои темы, история и факты стёрты.\n"
            "Напиши /start, чтобы начать заново.</blockquote>",
            parse_mode="HTML"
        )

    logger.info("✅ Security loaded: /delete_me, лимит 4000 символов")

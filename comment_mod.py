import logging
import re
from aiogram import types, F

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147

_URL_RE = re.compile(r'https?://\S+|t\.me/\S+', re.IGNORECASE)


def _is_staff(uid):
    return uid == ADMIN_ID


def register_comment_mod(dp, bot, mm):
    @dp.message(F.chat.type != "private")
    async def on_group_message(message: types.Message):
        try:
            # только если это дискуссионная группа канала из настроек
            cid = mm.get_setting("channel_id")
            if not cid:
                return
            # проверим, что чат связан с каналом (linked_chat_id)
            try:
                chat = await bot.get_chat(cid)
                linked = getattr(chat, "linked_chat_id", None)
                if not linked or int(linked) != int(message.chat.id):
                    return
            except Exception:
                return

            text = (message.text or message.caption or "").strip()
            if not text:
                return

            # 1) стоп-слова
            words = mm.get_stopwords()
            low = text.lower()
            if any(w in low for w in words):
                try:
                    await message.delete()
                    await bot.send_message(message.chat.id, f"🚫 {message.from_user.first_name}, стоп-слово — сообщение удалено.")
                except Exception:
                    pass
                return

            # 2) спам-ссылки (если не админ)
            if not _is_staff(message.from_user.id):
                urls = _URL_RE.findall(text)
                if len(urls) >= 2 or (len(urls) == 1 and len(text) < 60):
                    try:
                        await message.delete()
                        logger.info(f"comment_mod: спам удалён от {message.from_user.id}")
                    except Exception:
                        pass
                    return
        except Exception as e:
            logger.error(f"comment_mod: {e}")

    logger.info("✅ CommentMod loaded: стоп-слова + антиспам в комментариях")

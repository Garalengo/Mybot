import html
import logging
import os

from aiogram import types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

import config
from channel import _cid, _publish
from fmt import safe_format, repair_html, to_plain

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


def _read_changelog(max_lines: int = 20):
    try:
        with open("CHANGELOG.md", "r", encoding="utf-8") as f:
            content = f.read()
        lines = [l for l in content.split("\n") if l.strip()][:max_lines]
        return "\n".join(lines)
    except Exception:
        return ""


def register_channel_autopost(dp, bot, mm):
    @dp.message(Command("announce_patch"))
    async def cmd_announce_patch(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        text = (message.text or "").replace("/announce_patch", "", 1).strip()
        if not text:
            text = _read_changelog() or "🆕 Обновление бота! Что-то новое, заходи проверь."
        cid = _cid(mm)
        if not cid:
            await message.answer("❌ Канал не привязан. Сначала /channel → 📌 Канал / ID")
            return
        try:
            post_text = (
                "🆕 <b>Обновление бота!</b>\n\n"
                f"<blockquote>{safe_format(text)}</blockquote>\n\n"
                "🚀 <b>Попробуй новое:</b> нажми кнопку ниже"
            )
            msg = await _publish(bot, mm, cid, post_text)
            # Добавляем inline-кнопку «Открыть бота»
            if msg:
                try:
                    await bot.edit_message_reply_markup(
                        chat_id=cid,
                        message_id=msg.message_id,
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(
                                text="💬 Открыть бота",
                                url="https://t.me/DonbryiBot"
                            )]
                        ])
                    )
                except Exception:
                    pass
            await message.answer("✅ Пост-анонс опубликован в канал.")
        except Exception as e:
            await message.answer(f"❌ Ошибка: {e}")

    @dp.message(Command("post_to_channel"))
    async def cmd_post_to_channel(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        text = (message.text or "").replace("/post_to_channel", "", 1).strip()
        if not text:
            await message.answer("Использование: <code>/post_to_channel текст поста</code>", parse_mode="HTML")
            return
        cid = _cid(mm)
        if not cid:
            await message.answer("❌ Канал не привязан.")
            return
        try:
            await _publish(bot, mm, cid, text)
            await message.answer("✅ Опубликовано.")
        except Exception as e:
            await message.answer(f"❌ {e}")

    logger.info("✅ Channel autopost loaded: /announce_patch, /post_to_channel")


async def auto_announce_on_deploy(bot, mm):
    """При старте проверяет, изменился ли commit → постит в канал."""
    try:
        cid = _cid(mm)
        if not cid:
            return
        commit = os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("GIT_COMMIT") or ""
        if not commit:
            return
        last = mm.get_setting("last_deployed_commit") or ""
        if commit == last:
            return
        mm.set_setting("last_deployed_commit", commit)
        changelog = _read_changelog(15)
        text = f"🆕 <b>Новый деплой!</b>\n<blockquote>Commit: <code>{commit[:7]}</code></blockquote>"
        if changelog:
            text += f"\n\n<blockquote>{safe_format(changelog)}</blockquote>"
        await _publish(bot, mm, cid, text)
        logger.info(f"✅ Auto-announce: {commit[:7]}")
    except Exception as e:
        logger.error(f"auto_announce: {e}")

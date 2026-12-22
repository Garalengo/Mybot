import html
import logging
import os
import re

from aiogram import types
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

import config
from channel import _cid, _publish
from fmt import safe_format, repair_html

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


def _latest_changelog_block(max_chars: int = 1400) -> str:
    try:
        with open("CHANGELOG.md", "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return ""
    # берём первый блок от ## ... до следующего ##
    parts = re.split(r'(?m)^##\s+', text)
    if len(parts) < 2:
        return text.strip()[:max_chars]
    block = "## " + parts[1]
    block = block.split("\n## ")[0].strip()
    return block[:max_chars]


def _beautify(block: str) -> str:
    if not block:
        return ""
    lines = block.splitlines()
    if lines and lines[0].startswith("##"):
        lines = lines[1:]
    out = []
    for ln in lines:
        s = ln.strip()
        if not s:
            out.append("")
            continue
        if s.startswith("- ") or s.startswith("* "):
            out.append(f"• {s[2:].strip()}")
        elif s.startswith("### "):
            out.append(f"<b>{s[4:].strip()}</b>")
        else:
            out.append(s)
    return "\n".join(out).strip()


def register_channel_autopost(dp, bot, mm):
    @dp.message(Command("announce_patch"))
    async def cmd_announce_patch(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        text = (message.text or "").replace("/announce_patch", "", 1).strip()
        if not text:
            text = _beautify(_latest_changelog_block()) or "🆕 Обновление бота! Что-то новое, заходи проверь."
        cid = _cid(mm)
        if not cid:
            await message.answer("❌ Канал не привязан. Сначала /channel → 📌 Канал / ID")
            return
        try:
            post = (
                "🚀 <b>Новый апдейт Доброго!</b>\n\n"
                f"<blockquote>{safe_format(text)}</blockquote>\n\n"
                "💡 <b>Что нового:</b> жми кнопку ниже и пробуй."
            )
            msg = await _publish(bot, mm, cid, post)
            if msg:
                try:
                    await bot.edit_message_reply_markup(
                        chat_id=cid, message_id=msg.message_id,
                        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                            [InlineKeyboardButton(text="💬 Открыть бота", url="https://t.me/DonbryiBot")]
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
            await message.answer("Использование: <code>/post_to_channel текст</code>", parse_mode="HTML")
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
        block = _beautify(_latest_changelog_block())
        text = f"🚀 <b>Новый деплой!</b> <code>{commit[:7]}</code>"
        if block:
            text += f"\n\n<blockquote>{safe_format(block)}</blockquote>"
        text += "\n\n👇 Жми и пробуй!"
        msg = await _publish(bot, mm, cid, text)
        if msg:
            try:
                await bot.edit_message_reply_markup(
                    chat_id=cid, message_id=msg.message_id,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                        [InlineKeyboardButton(text="💬 Открыть бота", url="https://t.me/DonbryiBot")]
                    ])
                )
            except Exception:
                pass
        logger.info(f"✅ Auto-announce: {commit[:7]}")
    except Exception as e:
        logger.error(f"auto_announce: {e}")

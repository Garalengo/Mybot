import logging
from aiogram import types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery

logger = logging.getLogger(__name__)


def _kb(current: bool):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text=("✅ " if current else "") + "Эксперт (без матов, подробно)",
            callback_data="vipmode:on")],
        [InlineKeyboardButton(
            text=("✅ " if not current else "") + "Обычный Добрый",
            callback_data="vipmode:off")],
    ])


def register_vip_ext(dp, bot, mm):
    @dp.callback_query(F.data == "settings:vipmode")
    async def cb_vipmode(cb: CallbackQuery):
        uid = cb.from_user.id
        if not mm.is_premium(uid):
            await cb.answer("Только для VIP", show_alert=True)
            return
        cur = bool(mm.get_user_setting_safe(uid, "vip_mode", False)) if hasattr(mm, "get_user_setting_safe") else bool(
            (mm.get_user_data(uid).get("user_settings") or {}).get("vip_mode")
        )
        await cb.message.edit_text(
            "🎩 <b>VIP-режим</b>\n<blockquote>"
            "Эксперт — отвечает подробно, без матов, как консультант.\n"
            "Обычный — с характером Доброго (маты, юмор).</blockquote>",
            reply_markup=_kb(cur), parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("vipmode:"))
    async def cb_vipmode_set(cb: CallbackQuery):
        uid = cb.from_user.id
        if not mm.is_premium(uid):
            await cb.answer("Только для VIP", show_alert=True)
            return
        val = cb.data.split(":", 1)[1] == "on"
        u = mm.get_user_data(uid)
        s = u.get("user_settings") or {"style": "toxic", "mat": True, "length": "short"}
        s["vip_mode"] = val
        u["user_settings"] = s
        mm.save_memory()
        await cb.message.edit_reply_markup(reply_markup=_kb(val))
        await cb.answer("Сохранено")

    logger.info("✅ VIPExt loaded: VIP-режим Эксперт")

from aiogram import types, F
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery


def _kb(current):
    def mark(v):
        return "✅ " if current == v else ""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{mark('auto')}Авто (Groq → Gemini → Pollinations)", callback_data="adm:setprov:auto")],
        [InlineKeyboardButton(text=f"{mark('groq')}Groq", callback_data="adm:setprov:groq"),
         InlineKeyboardButton(text=f"{mark('gemini')}Gemini", callback_data="adm:setprov:gemini")],
        [InlineKeyboardButton(text=f"{mark('pollinations')}Pollinations (резерв)", callback_data="adm:setprov:pollinations")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="adm:home")],
    ])


def register_provider_admin(dp, mm):
    @dp.callback_query(F.data == "adm:provider")
    async def cb_provider(cb: CallbackQuery):
        if cb.from_user.id != 7516994147:
            return
        cur = mm.get_setting("preferred_provider") or "auto"
        await cb.message.edit_text(
            "🎛 <b>Выбор провайдера</b>\n<blockquote>"
            "Авто: сначала Groq, потом Gemini, в крайнем случае Pollinations.\n"
            "Можно закрепить одного вручную.</blockquote>",
            reply_markup=_kb(cur), parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("adm:setprov:"))
    async def cb_setprov(cb: CallbackQuery):
        if cb.from_user.id != 7516994147:
            return
        val = cb.data.split(":")[2]
        if val == "auto":
            mm.set_setting("preferred_provider", "")
            cur = "auto"
        else:
            mm.set_setting("preferred_provider", val)
            cur = val
        await cb.message.edit_text(
            f"✅ Провайдер: <b>{cur}</b>",
            reply_markup=_kb(cur), parse_mode="HTML"
        )
        await cb.answer("Сохранено")

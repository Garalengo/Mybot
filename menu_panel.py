import logging
from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from extras import send_shop_premium, send_shop_requests

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147


def _menu_kb(is_admin: bool):
    rows = [
        [InlineKeyboardButton(text="💎 Купить VIP", callback_data="menu:vip"),
         InlineKeyboardButton(text="⚡ Купить запросы", callback_data="menu:req")],
        [InlineKeyboardButton(text="⚙️ Настройки", callback_data="menu:settings"),
         InlineKeyboardButton(text="🧠 Темы", callback_data="menu:topics")],
        [InlineKeyboardButton(text="🧹 Очистить историю", callback_data="menu:reset")],
    ]
    if is_admin:
        rows.append([
            InlineKeyboardButton(text="📢 Канал", callback_data="menu:channel"),
            InlineKeyboardButton(text="🛠 Админка", callback_data="adm:home"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _settings_kb_orig(s):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=("✅ " if s.get("style") == "toxic" else "") + "Токсичный", callback_data="set:style:toxic"),
         InlineKeyboardButton(text=("✅ " if s.get("style") == "neutral" else "") + "Нейтральный", callback_data="set:style:neutral")],
        [InlineKeyboardButton(text=("✅ " if s.get("mat", True) else "") + "Мат вкл", callback_data="set:mat:on"),
         InlineKeyboardButton(text=("✅ " if not s.get("mat", True) else "") + "Мат выкл", callback_data="set:mat:off")],
        [InlineKeyboardButton(text=("✅ " if s.get("length") == "short" else "") + "Коротко", callback_data="set:len:short"),
         InlineKeyboardButton(text=("✅ " if s.get("length") == "long" else "") + "Подробно", callback_data="set:len:long")],
    ])



def _settings_kb(s):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=("✅ " if s.get("style") == "toxic" else "") + "Токсичный", callback_data="set:style:toxic"),
         InlineKeyboardButton(text=("✅ " if s.get("style") == "neutral" else "") + "Нейтральный", callback_data="set:style:neutral")],
        [InlineKeyboardButton(text=("✅ " if s.get("mat", True) else "") + "Мат вкл", callback_data="set:mat:on"),
         InlineKeyboardButton(text=("✅ " if not s.get("mat", True) else "") + "Мат выкл", callback_data="set:mat:off")],
        [InlineKeyboardButton(text=("✅ " if s.get("length") == "short" else "") + "Коротко", callback_data="set:len:short"),
         InlineKeyboardButton(text=("✅ " if s.get("length") == "long" else "") + "Подробно", callback_data="set:len:long")],
        [InlineKeyboardButton(text="🎩 VIP-режим (Эксперт)", callback_data="settings:vipmode")],
    ])

def register_menu(dp, bot, mm, ai):

    @dp.message(Command("myimages"))
    async def cmd_myimages(message: types.Message):
        imgs = mm.get_my_images(message.from_user.id)
        if not imgs:
            await message.answer("📷 Ты пока не генерировал картинок.")
            return
        lines = [f"🖼 {i+1}. {p['p'][:60]}" for i, p in enumerate(imgs[:10])]
        await message.answer(
            "📷 <b>Твои последние картинки</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>",
            parse_mode="HTML"
        )

    @dp.message(F.text == "📋 Меню")
    async def button_menu(message: types.Message):
        await message.answer(
            "📋 <b>Меню</b>\n<blockquote>Выбери действие:</blockquote>",
            reply_markup=_menu_kb(message.from_user.id == ADMIN_ID),
            parse_mode="HTML",
        )

    @dp.callback_query(F.data.startswith("menu:"))
    async def cb_menu(cb: CallbackQuery):
        action = cb.data.split(":", 1)[1]
        uid = cb.from_user.id
        if action == "vip":
            await send_shop_premium(cb.message, mm)
        elif action == "req":
            await send_shop_requests(cb.message, mm)
        elif action == "support":
            await cb.message.answer("🆘 <b>Связь с создателем</b>\n<blockquote>@idobrynia</blockquote>", parse_mode="HTML")
        elif action == "settings":
            s = mm.get_user_settings(uid)
            await cb.message.answer("⚙️ <b>Настройки</b>", reply_markup=_settings_kb(s), parse_mode="HTML")
        elif action == "topics":
            topics = mm.get_topics(uid)
            if not topics:
                await cb.message.answer("🧠 Тем пока нет. Напиши сообщение — создам.")
            else:
                rows = []
                for t in topics[:5]:
                    mark = "🟢 " if t.get("active") else "🧠 "
                    rows.append([InlineKeyboardButton(
                        text=f"{mark}{t['title'][:30]} ({t['count']})",
                        callback_data=f"topic:{t['id']}"
                    )])
                rows.append([InlineKeyboardButton(text="➕ Новая тема", callback_data="topic:new")])
                await cb.message.answer(
                    "🧠 <b>Твои темы</b>",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                    parse_mode="HTML",
                )
        elif action == "reset":
            mm.clear_active_topic(uid)
            await cb.message.answer("🧹 История активной темы очищена.")
        await cb.answer()

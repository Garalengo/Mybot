import logging
from aiogram import types, F
from aiogram.filters import Command
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147

ADMIN_ID_OWNER = 7516994147


def _user_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Чат", callback_data="qmenu:chat"),
         InlineKeyboardButton(text="🎨 Картинки", callback_data="qmenu:pic")],
        [InlineKeyboardButton(text="👤 Профиль", callback_data="qmenu:profile"),
         InlineKeyboardButton(text="⚙️ Настройки", callback_data="qmenu:settings")],
        [InlineKeyboardButton(text="🧠 Темы", callback_data="qmenu:topics"),
         InlineKeyboardButton(text="🏆 Ачивки", callback_data="qmenu:ach")],
        [InlineKeyboardButton(text="⚔️ Батл", callback_data="qmenu:battle"),
         InlineKeyboardButton(text="🔥 Стрик", callback_data="qmenu:streak")],
        [InlineKeyboardButton(text="🎁 Подарить VIP", callback_data="qmenu:gift"),
         InlineKeyboardButton(text="📷 Мои картинки", callback_data="qmenu:myimg")],
        [InlineKeyboardButton(text="💎 Купить VIP", callback_data="menu:vip"),
         InlineKeyboardButton(text="⚡ Купить запросы", callback_data="menu:req")],
        [InlineKeyboardButton(text="❓ Все команды", callback_data="qmenu:help"),
         InlineKeyboardButton(text="🗑 Удалить мои данные", callback_data="qmenu:delme")],
    ])


def _admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🛠 Админка", callback_data="adm:home"),
         InlineKeyboardButton(text="📢 Канал", callback_data="menu:channel")],
        [InlineKeyboardButton(text="📋 Лог-чат", callback_data="qmenu:logchat"),
         InlineKeyboardButton(text="📅 Автопосты", callback_data="qmenu:sched")],
        [InlineKeyboardButton(text="🧪 Диагностика", callback_data="adm:diag"),
         InlineKeyboardButton(text="📊 Статистика", callback_data="adm:stats")],
        [InlineKeyboardButton(text="🧠 AI настройки", callback_data="adm:ai"),
         InlineKeyboardButton(text="👥 Пользователи", callback_data="adm:users")],
    ])


HELP_TEXT = (
    "📖 <b>Все команды</b>\n"
    "<blockquote>"
    "💬 /start — приветствие\n"
    "📋 /menu — это меню\n"
    "👤 /profile — профиль\n"
    "🧠 /topics — темы диалогов\n"
    "🆕 /newtopic — новая тема\n"
    "⚙️ /settings — стиль, мат, длина\n"
    "📊 /stats — статистика (админ)\n"
    "🎰 /quota — остаток запросов\n"
    "🎁 /gift — подарить VIP\n"
    "🔥 /streak — твой стрик\n"
    "🏆 /topstreak — топ стриков\n"
    "⚔️ /battle — батл Groq vs Gemini\n"
    "🎖 /achievements — ачивки\n"
    "📷 /myimages — мои картинки\n"
    "📝 /remember — запомнить факт\n"
    "❓ /facts — что я помню\n"
    "🗑 /forget — забыть всё\n"
    "🎤 /tts — озвучить текст\n"
    "🎬 /video — сгенерить видео\n"
    "📄 /read — краткое по ссылке\n"
    "🆘 /delete_me — удалить мои данные\n"
    "👑 /channel — управление каналом (админ)\n"
    "🔎 /sched_test — диагностика автопостов (админ)\n"
    "🚀 /sched_run — форсированный запуск автопоста (админ)\n"
    "♻️ /sched_reset — сброс кэша отправки (админ)\n"
    "📣 /announce_patch — анонс обновления (админ)\n"
    "✏️ /post_to_channel — пост в канал (админ)\n"
    "</blockquote>"
)


def register_quickmenu(dp, bot, mm, ai):

    @dp.message(Command("menu"))
    async def cmd_menu(message: types.Message):
        uid = message.from_user.id
        is_admin = (uid == ADMIN_ID)
        text = "📋 <b>Быстрое меню</b>\n<blockquote>Все действия в один клик.</blockquote>"
        kb = _user_kb()
        if is_admin:
            text += "\n\n👑 <b>Админ-раздел</b>\n<blockquote>Ты — создатель. Ниже — управление.</blockquote>"
            await message.answer(text, reply_markup=kb, parse_mode="HTML")
            await message.answer("👑 <b>Админ-меню</b>", reply_markup=_admin_kb(), parse_mode="HTML")
        else:
            await message.answer(text, reply_markup=kb, parse_mode="HTML")

    @dp.callback_query(F.data.startswith("qmenu:"))
    async def cb_qmenu(cb: CallbackQuery):
        act = cb.data.split(":", 1)[1]
        uid = cb.from_user.id

        if act == "help":
            await cb.message.answer(HELP_TEXT, parse_mode="HTML")
        elif act == "chat":
            await cb.message.answer("💬 Просто напиши сообщение — я отвечу.")
        elif act == "pic":
            from extras import start_pic_flow
            await start_pic_flow(cb.message)
        elif act == "profile":
            from aiogram import types as _t
            class _M:  # мини-обёртка, чтобы не плодить дубли
                pass
            # вызвать /profile через хендлер
            fake = _t.Message(
                message_id=cb.message.message_id,
                date=cb.message.date,
                chat=cb.message.chat,
                from_user=cb.from_user,
                text="/profile",
                # тип Message требует многие поля, но у нас уже есть cb.from_user
            )
            # проще — не заморачиваться, отправим подсказку
            await cb.message.answer("👤 Открой /profile — там вся инфа.")
        elif act == "settings":
            s = mm.get_user_settings(uid)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=("✅ " if s.get("style")=="toxic" else "")+"Токсичный", callback_data="set:style:toxic"),
                 InlineKeyboardButton(text=("✅ " if s.get("style")=="neutral" else "")+"Нейтральный", callback_data="set:style:neutral")],
                [InlineKeyboardButton(text=("✅ " if s.get("mat", True) else "")+"Мат вкл", callback_data="set:mat:on"),
                 InlineKeyboardButton(text=("✅ " if not s.get("mat", True) else "")+"Мат выкл", callback_data="set:mat:off")],
                [InlineKeyboardButton(text=("✅ " if s.get("length")=="short" else "")+"Коротко", callback_data="set:len:short"),
                 InlineKeyboardButton(text=("✅ " if s.get("length")=="long" else "")+"Подробно", callback_data="set:len:long")],
            ])
            await cb.message.answer("⚙️ <b>Настройки</b>", reply_markup=kb, parse_mode="HTML")
        elif act == "topics":
            topics = mm.get_topics(uid)
            if not topics:
                await cb.message.answer("🧠 Тем пока нет. Напиши сообщение — создам.")
            else:
                rows = []
                for t in topics[:8]:
                    mark = "🟢 " if t.get("active") else "🧠 "
                    rows.append([InlineKeyboardButton(
                        text=f"{mark}{t['title'][:30]} ({t['count']})",
                        callback_data=f"topic:{t['id']}"
                    )])
                await cb.message.answer(
                    "🧠 <b>Твои темы</b>",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
                    parse_mode="HTML"
                )
        elif act == "ach":
            await cb.message.answer("🎖 Открой /achievements — список достижений.")
        elif act == "battle":
            await cb.message.answer("⚔️ Отправь: <code>/battle твой вопрос</code>", parse_mode="HTML")
        elif act == "streak":
            await cb.message.answer("🔥 Открой /streak — твой стрик.")
        elif act == "gift":
            await cb.message.answer("🎁 Отправь: <code>/gift ID_или_@username дней</code>", parse_mode="HTML")
        elif act == "myimg":
            imgs = mm.get_my_images(uid)
            if not imgs:
                await cb.message.answer("📷 Ты пока не генерировал картинок.")
            else:
                lines = [f"🖼 {i+1}. {p['p'][:60]}" for i, p in enumerate(imgs[:10])]
                await cb.message.answer("📷 <b>Последние картинки</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>", parse_mode="HTML")
        elif act == "delme":
            await cb.message.answer("🗑 Отправь /delete_me — удалю твои данные из базы.")
        elif act == "logchat":
            if uid != ADMIN_ID:
                await cb.answer("Только для создателя", show_alert=True)
                return
            await cb.message.answer(
                "📋 <b>Лог-чат</b>\n"
                "<blockquote>Отправь <code>/set_log_chat ID_чата</code>\n"
                "Например: <code>/set_log_chat -1001234567890</code>\n"
                "или <code>@my_logs</code></blockquote>\n"
                "Проверить текущий: /get_log_chat",
                parse_mode="HTML"
            )
        elif act == "sched":
            await cb.message.answer("📅 Открой /channel → 📅 Автопосты.")
        await cb.answer()

    # ========== /set_log_chat и /get_log_chat ==========
    @dp.message(Command("set_log_chat"))
    async def cmd_set_log_chat(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        raw = (message.text or "").replace("/set_log_chat", "", 1).strip()
        if not raw:
            await message.answer("Использование: <code>/set_log_chat -1001234567890</code> или <code>@my_logs</code>", parse_mode="HTML")
            return
        mm.set_setting("log_chat_id", raw)
        try:
            chat_id = int(raw) if raw.lstrip("-").isdigit() else raw
            chat = await bot.get_chat(chat_id)
            await message.answer(
                f"✅ <b>Лог-чат установлен</b>\n<blockquote>{chat.title} (<code>{raw}</code>)</blockquote>",
                parse_mode="HTML"
            )
        except Exception as e:
            await message.answer(
                f"⚠️ Сохранил, но проверить не смог: <code>{e}</code>\n"
                "<blockquote>Убедись, что бот — админ в этом чате с правом публикации.</blockquote>",
                parse_mode="HTML"
            )

    @dp.message(Command("get_log_chat"))
    async def cmd_get_log_chat(message: types.Message):
        if message.from_user.id != ADMIN_ID:
            return
        v = mm.get_setting("log_chat_id")
        await message.answer(
            f"📋 Лог-чат: <code>{v or 'не задан'}</code>\n"
            f"<blockquote>Задать: <code>/set_log_chat -100…</code></blockquote>",
            parse_mode="HTML"
        )

    logger.info("✅ QuickMenu loaded: /menu, /set_log_chat, /get_log_chat")

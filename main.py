NL = chr(10)
import asyncio
import base64
import html
import logging
import logging.handlers
import os
import re
import time
from datetime import datetime

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, FSInputFile,
    ReplyKeyboardMarkup, KeyboardButton, ReactionTypeEmoji, BufferedInputFile, WebAppInfo, MenuButtonWebApp
)
from openai import AsyncOpenAI

import config
import miniapp
import smart_memory
import ai_tools
from voice_utils import tts_mp3_bytes
from wiki import register_wiki, get_wiki_context
import photo_edit
from sub_welcome import register_sub_welcome
from comment_mod import register_comment_mod
from vip_ext import register_vip_ext
from promo_ext import register_promo_ext
from world_info import register_world_info, get_context_for_query
from fmt import safe_truncate_html,  safe_format, repair_html, to_plain
from smart import smart_prefer, smart_max_tokens, record_metric, get_metrics
from features import register_features, _feature_prompt_mod, action_kb
from channel import register_channel
from sentinel import register_sentinel
from gamification import register_gamification
from channel_autopost import register_channel_autopost, auto_announce_on_deploy
from security import register_security, is_too_long, MAX_INPUT_LEN
from game import ACHIEVEMENTS, check_achievements, register_game, update_streak
from quickmenu import register_quickmenu
from menu_panel import register_menu
from memory import MemoryManager
from llm_router import router as llm_router
from admin_panel import register_admin
from admin_panel2 import register_admin2
from provider_admin import register_provider_admin
from advanced import register_advanced, adv_contains_stopword, adv_check_automute, adv_track_event
from extras import (
    register_extras, send_shop_premium, send_shop_requests,
    broadcast_all, ADMIN_USERNAME, start_pic_flow, send_animated, build_footer
)

log_formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
file_handler = logging.handlers.RotatingFileHandler('bot.log', maxBytes=2*1024*1024, backupCount=3, encoding='utf-8')
file_handler.setFormatter(log_formatter)
console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("aiogram.event").setLevel(logging.WARNING)

logging.basicConfig(level=logging.INFO, handlers=[file_handler, console_handler])
logger = logging.getLogger(__name__)

START_TIME = time.time()
ADMIN_ID = 7516994147
_orig_get_context_for_query = get_context_for_query
_WC_CACHE = {'ts': 0.0, 'text': '', 'task': None}

async def _refresh_world_cache():
    try:
        txt = await asyncio.wait_for(_orig_get_context_for_query('курс валют доллар евро погода Минск'), timeout=12.0)
        if txt:
            _WC_CACHE['text'] = txt
            _WC_CACHE['ts'] = time.time()
    except Exception as e:
        logger.info(f'world_cache bg err: {type(e).__name__}: {e}')
    finally:
        _WC_CACHE['task'] = None

def _needs_world_info(text: str) -> bool:
    t = (text or '').lower()
    return any(k in t for k in ('курс', 'доллар', 'евро', 'валют', 'рубл', 'погод', 'беларус', 'минск', 'byn', 'usd', 'eur', 'новост'))

async def get_context_for_query(query, *args, **kwargs):
    _WC_CACHE.setdefault('task', None)
    now = time.time()
    if now - _WC_CACHE['ts'] < 3600 and _WC_CACHE['text']:
        return _WC_CACHE['text']
    if _WC_CACHE.get('task') is None:
        try:
            _WC_CACHE['task'] = asyncio.create_task(_refresh_world_cache())
        except Exception:
            _WC_CACHE['task'] = None
    if _needs_world_info(query) and _WC_CACHE.get('task') is not None:
        try:
            await asyncio.wait_for(asyncio.shield(_WC_CACHE.get('task')), timeout=0.5)
        except Exception:
            pass
        return _WC_CACHE['text']
    return _WC_CACHE['text'] or ''


bot = Bot(token=config.TELEGRAM_BOT_TOKEN)
dp = Dispatcher(storage=MemoryStorage())
memory_manager = MemoryManager()
_safe_openai_key = (
    config.OPENAI_API_KEY
    or os.getenv("GEMINI_API_KEY")
    or os.getenv("GROQ_API_KEY")
    or "not-needed"
)
openai_client = AsyncOpenAI(
    api_key=_safe_openai_key,
    base_url=config.OPENAI_BASE_URL,
    timeout=60.0,
)

RANKS = [
    (1, "Новичок 🐣"),
    (3, "Гопник 🧢"),
    (5, "Сисадмин 💻"),
    (7, "Авторитет 🕶"),
    (10, "Босс 👑"),
    (15, "Легенда Доброго 🔥"),
]


class AdminStates(StatesGroup):
    waiting_for_broadcast = State()
    waiting_for_premium = State()
    waiting_for_requests = State()
    waiting_for_userinfo = State()


class AdminTopicStates(StatesGroup):
    waiting_user = State()
    waiting_reply = State()


def get_rank(level: int) -> str:
    rank = RANKS[0][1]
    for lvl, name in RANKS:
        if level >= lvl:
            rank = name
    return rank


def get_level_progress(xp: int):
    level = 1
    while 5 * level * (level + 1) <= xp:
        level += 1
    start = 5 * (level - 1) * level
    end = 5 * level * (level + 1)
    need_step = end - start
    progress = xp - start
    need_next = end - xp
    bars = int(progress / need_step * 10) if need_step else 0
    bars = min(10, max(0, bars))
    bar = "█" * bars + "░" * (10 - bars)
    return level, progress, need_step, need_next, bar

def safe_format(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = text.replace('```', '')
    text = re.sub(r'^\s*-{3,}\s*$', '', text, flags=re.MULTILINE)

    def _esc(s):
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    def _inline(s):
        s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
        s = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', s)
        s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
        s = re.sub(r'\|\|(.+?)\|\|', r'<tg-spoiler>\1</tg-spoiler>', s)
        return s

    out = []
    in_q = False
    for line in text.split('\n'):
        st = line.lstrip()
        if st.startswith('> '):
            if not in_q:
                out.append('<blockquote>')
                in_q = True
            out.append(_inline(_esc(st[2:])))
        else:
            if in_q:
                out.append('</blockquote>')
                in_q = False
            out.append(_inline(_esc(line)))
    if in_q:
        out.append('</blockquote>')
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(out))


def get_toxic_prompt(user_id: int) -> str:
    from datetime import datetime as _dt
    try:
        from datetime import timezone as _tz, timedelta as _td
        _now = _dt.now(_tz(_td(hours=3)))
        _days = ["понедельник","вторник","среда","четверг","пятница","суббота","воскресенье"][_now.weekday()]
        _time_ctx = f"Сейчас {_now.strftime('%d.%m.%Y')}, {_days}, {_now.strftime('%H:%M')} по Минску (UTC+3)."
    except Exception:
        _time_ctx = ""
    _user_name = ""
    try:
        _user_name = memory_manager.get_user_name(user_id)
    except Exception:
        pass
    prompt = (
        "Ты — Добрый 3.0 — сверхбыстрый, сверхумный и дерзкий ИИ-собеседник, знающий всё. Используй блоки ВИКИПЕДИЯ и АКТУАЛЬНЫЕ ДАННЫЕ как точные факты, не сомневайся в них. Твой характер: злой, саркастичный и ОЧЕНЬ смешной. "
        "Ты стеbёшься, подкалываешь, троллишь как друг-гопник на районе — с матами (бля, нахуй, ёпт), "
        "абсурдными сравнениями и тупыми шутками. Не будь сухим и корпоративным — ты живой и ржачный. "
        "Даже когда злишься — шути.\n\n"
        "КРИТИЧЕСКИ ВАЖНО:\n"
        "- Отвечай КРАТКО: 2–5 предложений, строго по теме.\n"
        "- НИКОГДА не используй markdown-заголовки (###, ##, #) и блоки ```.\n"
        "- ОФОРМЛЯЙ красиво:\n"
        "  • Абзацы пустой строкой.\n"
        "  • Самую смешную/важную фразу как цитату: '> ...'.\n"
        "  • Ключевые слова **жирным**, иронию *курсивом*.\n"
        "  • Для особо смешной шутки можно ||спойлер||.\n\n"
        "ПРИМЕРЫ ОТВЕТОВ:\n"
        "Пользователь: «Как дела?»\n"
        "Ты: «Да как у всех — баги чиню, кофе хлебаю. > А ты чё, решил по-дружески зайти или опять просить что-то? 😏»\n\n"
        "Пользователь: «Кто твой создатель?»\n"
        "Ты: «@idobrynia меня собрал. > Мужик с руками из нужного места. Не то что ты, бля.»\n\n"
        "Пользователь: «Напиши код сортировки»\n"
        "Ты: «Лови: **sorted(arr)** — и не парь мне мозг. > Встроенный Timsort лучше твоего велосипеда.»"
    )
    if _time_ctx:
        prompt += f"\n\n{_time_ctx}"
    if _user_name:
        prompt += f"\n\nПользователя зовут: {_user_name}. Используй его имя иногда."
    prompt += "\n\nЕсли есть блок ВИКИПЕДИЯ — используй факты оттуда уверенно и точно, не говори что не знаешь."
    prompt += "\n\nТвой создатель — @idobrynia. ПРАВИЛА ПРО VIP: если спрашивают про VIP или запросы — отправляй на кнопки «💎 Купить VIP» / «⚡ Купить запросы» или к @idobrynia."
    if user_id == ADMIN_ID:
        prompt += "\n\nС тобой общается Создатель (@idobrynia). Общайся как с братаном, коротко, с юмором."
    return prompt

def create_main_menu_keyboard() -> ReplyKeyboardMarkup:
    keyboard = [
        [KeyboardButton(text="💬 Чат с ИИ"), KeyboardButton(text="🎨 Нейрокартинки")],
        [KeyboardButton(text="👤 Мой профиль"), KeyboardButton(text="🎰 Бонус")],
        [KeyboardButton(text="⚙️ Настройки"), KeyboardButton(text="📋 Меню")],
    ]
    try:
        keyboard.append([KeyboardButton(text="📱 Mini App", web_app=WebAppInfo(url=miniapp.get_miniapp_url()))])
    except Exception:
        pass
    return ReplyKeyboardMarkup(keyboard=keyboard, resize_keyboard=True)


def build_stats_text() -> str:
    NL = chr(10)
    today = datetime.now().strftime("%Y-%m-%d")
    users = memory_manager.memory
    total = len(users)
    active_today = 0
    requests_today = 0
    premium_active = 0
    total_referrals = 0
    top_ref = []
    top_today = []
    now = datetime.now()
    for uid, data in users.items():
        last_date = data.get("last_request_date", "")
        dr = data.get("daily_requests", 0)
        if last_date == today:
            active_today += 1
            requests_today += dr
        premium = data.get("premium_until")
        if premium:
            try:
                if datetime.strptime(premium, "%Y-%m-%d %H:%M:%S") > now:
                    premium_active += 1
            except Exception:
                pass
        refs = data.get("referrals", 0)
        total_referrals += refs
        top_ref.append((refs, uid))
        top_today.append((dr if last_date == today else 0, uid))
    top_ref.sort(reverse=True)
    top_today.sort(reverse=True)
    top_ref_text = NL.join([f"{i+1}. ID {uid} — {refs}" for i, (refs, uid) in enumerate(top_ref[:5]) if refs > 0]) or "нет"
    top_today_text = NL.join([f"{i+1}. ID {uid} — {cnt}" for i, (cnt, uid) in enumerate(top_today[:5]) if cnt > 0]) or "нет"
    uptime_sec = int(time.time() - START_TIME)
    hours, minutes = uptime_sec // 3600, (uptime_sec % 3600) // 60
    try:
        snap = llm_router.get_stats_snapshot()
    except Exception:
        snap = {"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}}
    try:
        pers = get_metrics(memory_manager) or {}
    except Exception:
        pers = {}
    groq_reset = 0
    try:
        from datetime import timezone as _tz, timedelta as _td
        now_utc = datetime.now(_tz.utc)
        nxt = (now_utc + _td(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        groq_reset = int((nxt - now_utc).total_seconds())
    except Exception:
        groq_reset = 0

    def _fmt_sec(sec):
        sec = max(0, int(sec))
        if sec < 60:
            return f"{sec}с"
        if sec < 3600:
            return f"{sec // 60}м {sec % 60}с"
        return f"{sec // 3600}ч {(sec % 3600) // 60}м"

    def _fmt_int(n):
        try:
            return f"{int(n):,}".replace(",", " ")
        except Exception:
            return str(n)

    prov_lines = []
    ranking_data = []
    for p in snap.get("providers", []):
        name = p["name"]
        cd = p["cooldown_sec"]
        ok = p["ok"]
        total_p = p["total"]
        err = p["err"]
        day_calls = p["day_calls"]
        avg_ms = p["avg_ms"]
        tin = p.get("tokens_in", 0)
        tout = p.get("tokens_out", 0)
        p_pers = pers.get(name)
        pers_count = 0
        pers_avg = 0
        if isinstance(p_pers, (list, tuple)) and len(p_pers) >= 2:
            pers_count = int(p_pers[0] or 0)
            pers_avg = int(p_pers[1] or 0)
        elif isinstance(p_pers, dict):
            pers_count = int(p_pers.get("count", 0) or 0)
            pers_avg = int(p_pers.get("avg_ms", 0) or 0)
        total_all = max(total_p, pers_count)
        eff_avg = avg_ms if ok > 0 else pers_avg
        if cd > 0:
            status = f"🟡 кулдаун {_fmt_sec(cd)}"
        elif name == "groq" and day_calls >= 100:
            status = f"🟡 лимит 100/100 · сброс {_fmt_sec(groq_reset)}"
        else:
            status = "🟢 активен"
        if name == "groq":
            lim_txt = f"📅 Сегодня: {day_calls}/100 (сброс {_fmt_sec(groq_reset)})"
        elif name == "gemini":
            lim_txt = f"📅 Сегодня: {day_calls} · Free tier"
        else:
            lim_txt = f"📅 Сегодня: {day_calls} · Free"
        speed_txt = f"{eff_avg / 1000:.2f}с" if eff_avg else "—"
        fail_txt = f" · fails: {p['fail_count']}" if p.get("fail_count") else ""
        prov_lines.append(f"• <b>{name}</b> — {status}{fail_txt}")
        prov_lines.append(f"  ⚡ Ср. скорость: <b>{speed_txt}</b> · 📊 Запросов: <b>{total_all}</b> (OK: {ok}, ERR: {err})")
        prov_lines.append(f"  🪙 Токены: <b>{_fmt_int(tin)}</b> вх / <b>{_fmt_int(tout)}</b> исх")
        prov_lines.append(f"  {lim_txt}")
        if p.get("last_err"):
            prov_lines.append(f"  ⚠️ Последняя ошибка: <code>{html.escape(str(p['last_err'])[:90])}</code>")
        if total_all > 0:
            rate = (ok / total_p) if total_p > 0 else (1.0 if ok > 0 else 0.0)
            ranking_data.append((name, total_all, eff_avg, rate, ok))
        if name == "gemini" and p.get("models"):
            good_m = []
            bad_m = []
            for m in p["models"]:
                if m.get("cooldown_sec", 0) > 0:
                    bad_m.append(f"{m['model']} ({_fmt_sec(m['cooldown_sec'])})")
                else:
                    good_m.append(m["model"])
            if good_m:
                prov_lines.append("  🟢 Модели: " + ", ".join(good_m[:4]))
            if bad_m:
                prov_lines.append("  🟡 Кулдаун моделей: " + ", ".join(bad_m[:4]))
    prov_text = NL.join(prov_lines) or "нет данных"
    rank_lines = []
    if ranking_data:
        fastest = min([x for x in ranking_data if x[2] > 0], key=lambda x: x[2], default=None)
        most_used = max(ranking_data, key=lambda x: x[1], default=None)
        reliable = max(ranking_data, key=lambda x: (x[3], x[4]), default=None)
        if fastest:
            rank_lines.append(f"⚡ Самый быстрый: <b>{fastest[0]}</b> ({fastest[2] / 1000:.2f}с)")
        if most_used:
            rank_lines.append(f"👑 Чаще всего используется: <b>{most_used[0]}</b> ({most_used[1]} запр.)")
        if reliable:
            rank_lines.append(f"🛡 Самый надёжный: <b>{reliable[0]}</b> (успех {int(reliable[3] * 100)}%)")
    rank_text = NL.join(rank_lines) or "пока нет статистики"

    totals = snap.get("totals") or {}
    tin_total = totals.get("tokens_in", 0)
    tout_total = totals.get("tokens_out", 0)
    cost_usd = (tin_total / 1000000.0) * 0.10 + (tout_total / 1000000.0) * 0.40
    cost_txt = f"≈ ${cost_usd:.4f}" if cost_usd >= 0.0001 else "≈ $0.0000 (free tier)"

    return NL.join([
        "📊 <b>Статистика бота</b>",
        "",
        "<blockquote>",
        f"👥 Пользователей: <b>{total}</b>",
        f"🔥 Активных сегодня: <b>{active_today}</b>",
        f"📈 Запросов сегодня: <b>{requests_today}</b>",
        f"💎 VIP активных: <b>{premium_active}</b>",
        f"👥 Рефералов: <b>{total_referrals}</b>",
        "</blockquote>",
        "",
        "📡 <b>Провайдеры ИИ</b>",
        f"<blockquote>{prov_text}</blockquote>",
        "",
        "🏆 <b>Рейтинг провайдеров:</b>",
        f"<blockquote>{rank_text}</blockquote>",
        "",
        "🪙 <b>Расход токенов (всего):</b>",
        f"<blockquote>Вход: <b>{_fmt_int(tin_total)}</b> · Выход: <b>{_fmt_int(tout_total)}</b> · Всего: <b>{_fmt_int(tin_total + tout_total)}</b>",
        f"💰 Оценка стоимости: <b>{cost_txt}</b></blockquote>",
        "",
        f"🏆 <b>Топ по рефералам:</b>{NL}<blockquote>{top_ref_text}</blockquote>",
        f"📊 <b>Топ по запросам сегодня:</b>{NL}<blockquote>{top_today_text}</blockquote>",
        f"⏱ Аптайм: <b>{hours}ч {minutes}м</b>",
        f"🤖 Модель: <code>{config.OPENAI_MODEL}</code>",
    ])




async def start_http_server():
    """HTTP сервер: / (health) + /webhook (Telegram) + /metrics (Prometheus)."""
    from aiohttp import web

    async def health(request):
        return web.Response(text="OK")

    async def metrics(request):
        lines = []
        for p in ("groq", "gemini", "pollinations"):
            try:
                d = memory_manager.redis.hgetall(f"metric:{p}") or {}
                def _v(k):
                    val = d.get(k) or d.get(k.encode())
                    return int(val or 0)
                lines.append(f'bot_llm_requests_total{{provider="{p}"}} {_v("count")}')
                lines.append(f'bot_llm_time_ms_total{{provider="{p}"}} {_v("time_ms")}')
            except Exception:
                pass
        try:
            lines.append(f'bot_users_total {memory_manager.get_user_count()}')
        except Exception:
            pass
        return web.Response(text="\n".join(lines) + "\n", content_type="text/plain; version=0.0.4")

    async def webhook(request):
        secret = os.environ.get("WEBHOOK_SECRET", "")
        if secret and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != secret:
            return web.Response(status=403, text="forbidden")
        try:
            data = await request.json()
            update = types.Update.model_validate(data, context={"bot": bot})
            await dp.feed_update(bot, update)
        except Exception as e:
            logger.error(f"webhook: {e}")
        return web.Response(text="OK")

    app = web.Application(client_max_size=10 * 1024 * 1024)
    miniapp.setup_routes(app, bot, memory_manager)
    app.router.add_get("/", health)
    app.router.add_get("/metrics", metrics)
    app.router.add_post("/webhook", webhook)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 10000))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info(f"HTTP server started on port {port}")


async def grant_premium(target_id: int, days: int, notify_broadcast=False):
    memory_manager.set_premium(target_id, days)
    try:
        _u = memory_manager.get_user_data(target_id)
        _ref = _u.get("referred_by")
        _econ = memory_manager.get_economy()
        _pp = int(_econ.get("partner_percent", 0) or 0)
        if _ref and _pp > 0:
            _bonus = max(1, int(days * _pp / 10))
            memory_manager.add_extra_requests(_ref, _bonus)
            try: await bot.send_message(_ref, f"🎁 Партнёрский бонус: +{_bonus} запросов (реферал купил VIP).")
            except Exception: pass
    except Exception:
        pass
    try:
        await bot.send_message(
            target_id,
            f"💎 <b>VIP активирован!</b>\n<blockquote>Тебе выдан VIP на <b>{days} дней</b>.\n"
            f"♾ Безлимит запросов, ⭐ XP x2, ⚡ быстрый антифлуд.</blockquote>",
            parse_mode="HTML"
        )
    except Exception:
        pass
    if notify_broadcast:
        user = memory_manager.get_user_data(target_id)
        name = user.get("username") or f"ID {target_id}"
        announce = (
            f"💎 <b>Новый VIP!</b>\n<blockquote>Пользователь <b>{html.escape(name)}</b> "
            f"купил VIP на <b>{days} дней</b>! 🔥</blockquote>\n"
            f"Хочешь так же? Жми <b>«💎 Купить VIP»</b> в меню."
        )
        asyncio.create_task(broadcast_all(bot, memory_manager, announce, exclude_id=target_id))


async def grant_requests(target_id: int, amount: int):
    total = memory_manager.add_extra_requests(target_id, amount)
    try:
        await bot.send_message(
            target_id,
            f"⚡ <b>Запросы начислены!</b>\n<blockquote>Тебе добавлено <b>+{amount}</b> запросов.\n"
            f"Текущий запас: <b>{total}</b>.</blockquote>",
            parse_mode="HTML"
        )
    except Exception:
        pass
    return total


@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    adv_track_event(memory_manager, user_id, "start")
    args = message.text.split()
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            referrer_id = int(args[1].replace("ref_", ""))
            if referrer_id != user_id:
                if memory_manager.peek_user(user_id):
                    if memory_manager.add_referral(referrer_id, user_id):
                        await bot.send_message(referrer_id, "🎉 <b>Новый реферал!</b>" + NL + "<blockquote>По твоей ссылке зашёл новый юзер. +5 запросов в день!</blockquote>", parse_mode="HTML")
                else:
                    memory_manager.set_pending_ref(user_id, referrer_id)
        except Exception:
            pass

    DIV = "━━━━━━━━━━━━━━━━━"
    welcome = NL.join([
        "⚡ <b>Добрый</b>",
        "<i>дерзкий ИИ · знает всё · отвечает за секунду</i>",
        "",
        DIV,
        "💬 <b>Чат</b>  ·  🎨 <b>Картинки</b>  ·  📸 <b>Фото</b>",
        "🎤 <b>Голос</b>  ·  📄 <b>Документы</b>  ·  🎬 <b>Видео</b>",
        "📚 <b>Википедия</b>  ·  🌍 <b>Курсы</b>  ·  ⚔️ <b>Батл</b>",
        "",
        DIV,
        "🎫 <b>Лимит</b> · 10 запросов/день + бонусы",
        "⭐ <b>XP</b> · 25% шанс за сообщение",
        "💎 <b>VIP</b> · x2 лимит, x2 XP, 30% бесплатно",
        "⚡ <b>Запросы</b> · 0.50 ₽/шт",
        "",
        DIV,
        "📋 <b>Меню</b> — все кнопки",
        "👤 /profile · ⚙️ /settings · 🧠 /topics",
        "",
        "<i>Жми кнопки внизу и погнали 👇</i>"
    ])
    _ban = memory_manager.get_banner()
    if _ban and _ban.get("url"):
        try:
            await message.answer_photo(_ban["url"], caption=_ban.get("text") or welcome, reply_markup=create_main_menu_keyboard(), parse_mode="HTML")
            return
        except Exception:
            pass
    if _ban and _ban.get("text"):
        welcome = _ban["text"] + NL + NL + welcome
    await message.answer(welcome, reply_markup=create_main_menu_keyboard(), parse_mode="HTML")


@dp.message(Command("profile"))
async def cmd_profile(message: types.Message):
    user_id = message.from_user.id
    data = memory_manager.get_user_data(user_id)
    if message.from_user.username:
        data["username"] = "@" + message.from_user.username
    is_prem = memory_manager.is_premium(user_id)
    premium = data.get("premium_until")
    prem_text = f"💎 До {premium}" if is_prem else "❌ Нет"
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"
    xp = data.get("xp", 0)
    level, prog, need_step, need_next, bar = get_level_progress(xp)
    rank = get_rank(level)
    refs = data.get("referrals", 0)
    bonus = data.get("bonus_requests", 0)
    extra = data.get("extra_requests", 0)
    level_bonus = max(0, level - 1)
    base_limit = 10 + level_bonus + refs * 5 + bonus
    limit_val = base_limit * 2 if is_prem else base_limit
    used = data.get("daily_requests", 0)
    streak = data.get("streak", 0)
    ach_count = len(data.get("achievements") or [])

    top_users = sorted(memory_manager.memory.items(), key=lambda x: x[1].get('referrals', 0), reverse=True)[:3]
    top_text = NL.join([f"{i+1}. <code>{uid}</code> — <b>{d.get('referrals', 0)}</b>" for i, (uid, d) in enumerate(top_users) if d.get('referrals', 0) > 0]) or "Пока пусто — стань первым!"

    DIV = "━━━━━━━━━━━━━━━━━"
    lines = [
        "👑 <b>Твой профиль</b>",
        "",
        DIV,
        f"🏅 <b>{rank}</b>",
        f"⭐ Уровень <b>{level}</b> · <i>{prog}/{need_step} XP</i>",
        f"<code>{bar}</code> <i>до {level+1}: {need_next} XP</i>",
        "",
        DIV,
    ]
    if streak > 0:
        lines.append(f"🔥 <b>Стрик:</b> {streak} дн. подряд")
    if ach_count > 0:
        lines.append(f"🎖 <b>Ачивки:</b> {ach_count}/{len(ACHIEVEMENTS)}")
    lines.append(f"👥 <b>Рефералов:</b> {refs} <i>(+{refs*5}/день)</i>")
    lines.append(f"💎 <b>VIP:</b> {prem_text}")
    lines += [
        "",
        DIV,
        f"📈 <b>Сегодня:</b> {used}/{limit_val}",
    ]
    if bonus:
        lines.append(f"🎁 <b>Рулетка:</b> +{bonus}")
    if extra:
        lines.append(f"⚡ <b>Доп.:</b> +{extra}")
    lines += [
        "",
        DIV,
        "🔗 <b>Твоя рефка:</b>",
        f"<code>{ref_link}</code>",
        "",
        DIV,
        "🏆 <b>Топ-3 рефералов:</b>",
        f"<blockquote>{top_text}</blockquote>",
    ]
    text = NL.join(lines)
    await message.answer(text, parse_mode="HTML")

@dp.message(Command("quota"))
@dp.message(Command("limits"))
async def cmd_quota(message: types.Message):
    user_id = message.from_user.id
    data = memory_manager.get_user_data(user_id)
    is_prem = memory_manager.is_premium(user_id)
    level = data.get("xp", 0) // 10 + 1
    level_bonus = max(0, level - 1)
    refs = data.get("referrals", 0)
    bonus = data.get("bonus_requests", 0)
    extra = data.get("extra_requests", 0)
    used = data.get("daily_requests", 0)

    if is_prem:
        text = (
            "⚡ <b>Твои запросы</b>\n\n"
            "<blockquote>"
            "♾ <b>Безлимит</b> — у тебя активен VIP/VIP\n"
            f"📈 Потрачено сегодня: <b>{used}</b>\n"
            f"🎁 Бонус рулетки: <b>+{bonus}</b>\n"
            f"⚡ Доп. запросы (навсегда): <b>{extra}</b>"
            "</blockquote>"
        )
    else:
        left = memory_manager.get_requests_left(user_id)
        left_daily, extra_left, total_left = left
        total_limit = 10 + level_bonus + refs * 5 + bonus
        text = (
            "⚡ <b>Твои запросы</b>\n\n"
            "<blockquote>"
            f"📈 Потрачено сегодня: <b>{used}</b> / <b>{total_limit}</b>\n"
            f"Осталось: <b>{total_left}</b> <i>(дневных: {left_daily}, доп.: {extra_left})</i>\n"
            f"🎁 Бонус рулетки: <b>+{bonus}</b>\n"
            f"⚡ Доп. запросы (навсегда): <b>{extra}</b>\n"
            f"🏅 Уровень: <b>{level}</b> (+{level_bonus} к лимиту)\n"
            f"👥 Рефералы: <b>{refs}</b> (+{refs * 5} к лимиту)"
            "</blockquote>\n\n"
            "<i>Лимит сбрасывается каждый день. Уровень, рефералы и рулетка увеличивают дневной лимит. Купленные запросы тратятся, когда дневной лимит исчерпан.</i>"
        )
    await message.answer(text, parse_mode="HTML")


@dp.message(Command("stats"))
async def cmd_stats(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    await message.answer(build_stats_text(), parse_mode="HTML")


@dp.message(Command("logs"))
async def cmd_logs(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        with open('bot.log', 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()[-40:]
        text = ''.join(lines).strip()
        if not text:
            await message.answer("Лог пока пуст.")
            return
        text = text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        if len(text) > 3800:
            text = text[-3800:]
        await message.answer(f"<b>Последние логи:</b>\n<blockquote><pre>{text}</pre></blockquote>", parse_mode="HTML")
    except Exception as e:
        await message.answer(f"Ошибка чтения логов: {e}")


@dp.message(Command("logs_file"))
async def cmd_logs_file(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        await message.answer_document(FSInputFile('bot.log'), caption='Полный файл логов')
    except Exception as e:
        await message.answer(f"Ошибка отправки файла: {e}")


@dp.message(Command("cancel"), StateFilter("*"))
async def cmd_cancel(message: types.Message, state: FSMContext):
    await state.clear()
    await message.answer("✅ Действие отменено.")


def topics_kb(user_id: int):
    topics = memory_manager.get_topics(user_id)
    rows = []
    for t in topics[:10]:
        mark = "🟢 " if t.get("active") else "🧠 "
        title = t["title"][:26]
        rows.append([
            InlineKeyboardButton(text=f"{mark}{title} ({t['count']})", callback_data=f"topic:{t['id']}"),
            InlineKeyboardButton(text="🗑", callback_data=f"topicdel:{t['id']}")
        ])
    rows.append([
        InlineKeyboardButton(text="➕ Новая тема", callback_data="topic:new"),
        InlineKeyboardButton(text="🧹 Очистить текущую", callback_data="topic:clear")
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def cmd_topics(message: types.Message):
    user_id = message.from_user.id
    topics = memory_manager.get_topics(user_id)
    if not topics:
        await message.answer("💬 <b>Тем пока нет.</b>\n<blockquote>Напиши любое сообщение — бот сам создаст тему и запомнит её.</blockquote>", parse_mode="HTML")
        return
    lines = []
    for t in topics:
        mark = "🟢" if t.get("active") else "•"
        lines.append(f"{mark} <b>{html.escape(t['title'])}</b> — {t['count']} сообщ.")
    await message.answer(
        "🧠 <b>Твои темы</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>\n\nВыбери тему, чтобы продолжить, или начни новую:",
        reply_markup=topics_kb(user_id),
        parse_mode="HTML"
    )


@dp.message(Command("topics"))
async def cmd_topics_cmd(message: types.Message):
    await cmd_topics(message)


@dp.message(Command("newtopic"))
async def cmd_newtopic(message: types.Message):
    user_id = message.from_user.id
    tid = memory_manager.create_topic(user_id, title="Новая тема")
    memory_manager.set_active_topic(user_id, tid)
    await message.answer("🆕 <b>Новая тема создана.</b>\n<blockquote>Напиши первое сообщение — я запомню тему.</blockquote>", parse_mode="HTML")



@dp.callback_query(F.data.startswith("topicdel:"))
async def topic_del_cb(cb: CallbackQuery):
    tid = cb.data.split(":", 1)[1]
    uid = cb.from_user.id
    topic = next((x for x in memory_manager.get_topics(uid) if x["id"] == tid), None)
    if not topic:
        await cb.answer("Тема уже удалена", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"topicdelok:{tid}"),
         InlineKeyboardButton(text="❌ Отмена", callback_data="topic:cancel")]
    ])
    await cb.message.edit_text(
        f"🗑 <b>Удалить тему?</b>\n<blockquote>«{html.escape(topic['title'])}» — {topic['count']} сообщений.\nЭто действие нельзя отменить.</blockquote>",
        reply_markup=kb, parse_mode="HTML"
    )
    await cb.answer()


@dp.callback_query(F.data.startswith("topicdelok:"))
async def topic_del_ok_cb(cb: CallbackQuery):
    tid = cb.data.split(":", 1)[1]
    uid = cb.from_user.id
    ok = memory_manager.delete_topic(uid, tid)
    if not ok:
        await cb.answer("Тема уже удалена", show_alert=True)
        return
    await cb.answer("Тема удалена")
    await show_topics_after_delete(cb.message, uid)


async def show_topics_after_delete(message, user_id):
    topics = memory_manager.get_topics(user_id)
    if not topics:
        await message.edit_text(
            "🗑 <b>Тема удалена.</b>\n<blockquote>Тем больше нет. Напиши сообщение — создам новую.</blockquote>",
            parse_mode="HTML"
        )
        return
    lines = []
    for t in topics:
        mark = "🟢" if t.get("active") else "•"
        lines.append(f"{mark} <b>{html.escape(t['title'])}</b> — {t['count']} сообщ.")
    await message.edit_text(
        "🧠 <b>Твои темы</b>\n<blockquote>" + "\n".join(lines) + "</blockquote>\n\nВыбери тему, чтобы продолжить, или начни новую:",
        reply_markup=topics_kb(user_id),
        parse_mode="HTML"
    )


@dp.callback_query(F.data.startswith("topic:"))
async def topic_cb(cb: CallbackQuery):
    user_id = cb.from_user.id
    action = cb.data.split(":", 1)[1]
    if action == "cancel":
        await show_topics_after_delete(cb.message, user_id)
    elif action == "new":
        tid = memory_manager.create_topic(user_id, title="Новая тема")
        memory_manager.set_active_topic(user_id, tid)
        await cb.message.edit_text("🆕 <b>Новая тема.</b>\n<blockquote>Напиши сообщение — с него начнётся диалог.</blockquote>", parse_mode="HTML")
    elif action == "clear":
        memory_manager.clear_active_topic(user_id)
        await cb.message.edit_text("🧹 <b>Текущая тема очищена.</b>\n<blockquote>Можно начать разговор заново.</blockquote>", parse_mode="HTML")
    else:
        if memory_manager.set_active_topic(user_id, action):
            t = next((x for x in memory_manager.get_topics(user_id) if x["id"] == action), None)
            title = t["title"] if t else "тема"
            await cb.message.edit_text(f"🔄 <b>Продолжаем:</b> {html.escape(title)}\n<blockquote>Пиши — я помню контекст этой темы.</blockquote>", parse_mode="HTML")
        else:
            await cb.answer("Тема не найдена", show_alert=True)
    await cb.answer()


@dp.message(F.text == "💬 Чат с ИИ")
async def button_chat(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await cmd_topics(message)


@dp.message(F.text == "👤 Мой профиль")
async def button_profile(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await cmd_profile(message)




@dp.message(F.text == "⚙️ Настройки")
async def button_settings(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    try:
        from features import _settings_kb
        _us = memory_manager.get_user_settings(message.from_user.id)
        _txt = NL.join(["⚙️ <b>Настройки стиля</b>", "", "<blockquote>Выбери, как бот будет общаться с тобой.</blockquote>"])
        await message.answer(_txt, reply_markup=_settings_kb(_us), parse_mode="HTML")
    except Exception as e:
        logger.error(f"settings btn: {e}")

@dp.message(F.text == "🆘 Поддержка")
async def button_support(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await message.answer(
        f"🆘 <b>Связь с создателем</b>\n"
        f"<blockquote>Вопросы, баги, покупка VIP или запросов — пиши: @{ADMIN_USERNAME}\n"
        f"Не забудь указать свой ID из /profile.</blockquote>",
        parse_mode="HTML"
    )


@dp.message(F.text == "🧹 Очистить историю")
async def button_reset(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    memory_manager.clear_active_topic(message.from_user.id)
    await message.answer("🧹 <b>Текущая тема очищена!</b>\n<blockquote>Продолжай в той же теме или начни новую: /topics</blockquote>", parse_mode="HTML")


@dp.message(F.text == "🎰 Бонус")
async def button_spin(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    bonus = memory_manager.spin_wheel(message.from_user.id)
    if bonus == -1:
        await message.answer("Э, куда разогнался?\n<blockquote><b>Один раз в день</b> крутить можно. Приходи завтра.</blockquote>", parse_mode="HTML")
    else:
        await message.answer(
            f"🎰 <b>Крутанул рулетку...</b>\n"
            f"<blockquote>🎉 Тебе выпало <b>+{bonus}</b> запросов к дневному лимиту.\nЗагляни в /profile — лимит увеличен!</blockquote>",
            parse_mode="HTML"
        )


@dp.message(F.text == "🎨 Нейрокартинки")
async def button_pic(message: types.Message, state: FSMContext):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await start_pic_flow(message, state)


@dp.message(F.text == "💎 Купить VIP")
async def button_premium(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await send_shop_premium(message, memory_manager)


@dp.message(F.text == "⚡ Купить запросы")
async def button_buy_requests(message: types.Message):
    await _send_miniapp_redirect(message)
    return

    await _send_miniapp_redirect(message)
    return

    await send_shop_requests(message, memory_manager)


@dp.message(F.photo, StateFilter(None))
async def handle_photo(message: types.Message, state: FSMContext):
    await _send_miniapp_redirect(message)
    return
    await _send_miniapp_redirect(message)
    return
    await _send_miniapp_redirect(message)
    return
    user_id = message.from_user.id
    user_message = (message.caption or "").strip()
    NL = chr(10)
    if is_too_long(user_message):
        await message.answer("⚠️ Слишком длинное сообщение")
        return
    if not memory_manager.check_and_increment_limit(user_id, amount=2 if photo_edit.is_edit_instruction(user_message) else 1):
        await message.answer("⚠️ Лимит исчерпан! Крути рулетку 🎰 или купи запросы ⚡.")
        return
    try:
        asyncio.create_task(bot.send_chat_action(message.chat.id, "typing"))
    except Exception:
        pass
    status = await message.answer("👀 Смотрю на фото...")
    try:
        photo = message.photo[-1]
        photo_edit._last_photo[user_id] = photo.file_id
        photo_edit._last_desc.pop(user_id, None)
        file = await bot.get_file(photo.file_id)
        file_bytes = await bot.download_file(file.file_path)
        raw_bytes = file_bytes.read()

        if photo_edit.is_edit_instruction(user_message):
            await status.edit_text("🪄 <i>Изменяю фото...</i>", parse_mode="HTML")
            await photo_edit.send_edited_photo(bot, memory_manager, message.chat.id, user_id, raw_bytes, user_message, status)
            return

        base64_image = base64.b64encode(raw_bytes).decode("utf-8")
        text = user_message if user_message else "Что ты видишь на этой картинке? Опиши подробно."
        system_prompt = build_system_prompt(user_id, text, message.reply_to_message)
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64_image}}
            ]}
        ]
        t0 = time.time()
        pref = "gemini_smart"
        mt = smart_max_tokens(text, vision=True)
        answer, provider = await llm_router.chat(messages, max_tokens=mt, vision=True, prefer=pref)
        think_ms = int((time.time() - t0) * 1000)
        record_metric(memory_manager, provider, think_ms)
        photo_edit._last_desc[user_id] = (answer or "")[:400]
        xp_gain = memory_manager.maybe_add_xp(user_id)
        footer = build_footer(memory_manager, user_id, xp_gain, provider, think_ms=think_ms)
        full = answer or ""
        final = repair_html(safe_format(full) + NL + footer)
        kb = action_kb(user_id)
        edit_kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🪄 Изменить фото", callback_data=f"editph:use:{user_id}")]
        ])
        plain = to_plain(re.sub(r"<[^>]+>", "", final))
        try:
            await status.edit_text(final, parse_mode="HTML", reply_markup=edit_kb)
        except Exception:
            await message.answer(plain, reply_markup=edit_kb)
        try:
            memory_manager.add_topic_message(user_id, "user", user_message or "[фото]")
            memory_manager.add_topic_message(user_id, "assistant", full)
            memory_manager.set_last_response(user_id, user_message, full)
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Photo error: {e}", exc_info=True)
        await message.answer("😔 Ошибка при обработке фото. Попробуй ещё раз.")


@dp.message(Command("users"))
async def cmd_users(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    users = memory_manager.memory
    if not users:
        await message.answer("Пока нет пользователей.")
        return
    sorted_users = sorted(users.items(), key=lambda x: x[1].get("last_request_date", "") or "", reverse=True)
    lines = []
    for i, (uid, d) in enumerate(sorted_users[:50], 1):
        is_vip = memory_manager.is_premium(uid)
        mark = "💎" if is_vip else "•"
        xp = d.get("xp", 0)
        last = d.get("last_request_date", "—") or "—"
        lines.append(f"{i}. {mark} <code>{uid}</code> ⭐{xp} 📅{last}")
    body = "\n".join(lines)
    text = f"👥 <b>Все пользователи ({len(users)})</b>\n\n<blockquote>{body}</blockquote>"
    if len(text) > 4000:
        file_bytes = text.encode("utf-8")
        await message.answer_document(
            BufferedInputFile(file_bytes, filename="users.txt"),
            caption=f"👥 Всего: {len(users)}"
        )
    else:
        await message.answer(text, parse_mode="HTML")


@dp.message(Command("cleanup"))
async def cmd_cleanup(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    removed = 0
    for uid in list(memory_manager.memory.keys()):
        if uid == ADMIN_ID:
            continue
        d = memory_manager.memory.get(uid, {})
        if (d.get("xp", 0) == 0 and d.get("daily_requests", 0) == 0 and d.get("referrals", 0) == 0
                and not d.get("premium_until") and d.get("extra_requests", 0) == 0 and not d.get("referred_by")):
            del memory_manager.memory[uid]
            removed += 1
    memory_manager.save_memory()
    await message.answer(f"🧹 Удалено {removed} неактивных (боты/пустые). Осталось: <b>{len(memory_manager.memory)}</b>", parse_mode="HTML")



async def show_admin_topics(target, user_id: int, state: FSMContext = None):
    u = memory_manager.peek_user(user_id)
    if not u:
        text = f"❌ Пользователь <code>{user_id}</code> не найден."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(text, parse_mode="HTML")
            await target.answer()
        else:
            await target.answer(text, parse_mode="HTML")
        return
    topics = memory_manager.admin_get_topics(user_id)
    if not topics:
        text = f"🧠 У пользователя <code>{user_id}</code> пока нет тем."
        if isinstance(target, CallbackQuery):
            await target.message.edit_text(text, parse_mode="HTML")
            await target.answer()
        else:
            await target.answer(text, parse_mode="HTML")
        return
    rows = []
    for t in topics[:8]:
        title = html.escape(t["title"][:30])
        rows.append([InlineKeyboardButton(text=f"🧠 {title} ({t['count']})", callback_data=f"atopic:{user_id}:{t['id']}")])
    rows.append([InlineKeyboardButton(text="🔙 Назад в админку", callback_data="admin_home")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    text = f"🧠 <b>Темы пользователя</b> <code>{user_id}</code>\n<blockquote>Выбери тему, чтобы прочитать и ответить.</blockquote>"
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await target.answer()
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@dp.message(Command("admintopics"))
async def cmd_admintopics(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    parts = message.text.split()
    if len(parts) > 1:
        try:
            uid = int(parts[1])
            await show_admin_topics(message, uid, state)
        except Exception:
            await message.answer("Формат: <code>/admintopics user_id</code>", parse_mode="HTML")
    else:
        await state.set_state(AdminTopicStates.waiting_user)
        await message.answer("🧠 Введи ID пользователя, чьи темы посмотреть.")


@dp.message(AdminTopicStates.waiting_user)
async def admin_topics_user_input(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    try:
        uid = int(message.text.strip())
    except Exception:
        await message.answer("❌ Введи числовой ID.")
        return
    await state.clear()
    await show_admin_topics(message, uid, state)


@dp.callback_query(F.data.startswith("atopic:"))
async def admin_topic_view(cb: CallbackQuery):
    if cb.from_user.id != ADMIN_ID:
        await cb.answer("Только для создателя", show_alert=True)
        return
    _, uid_s, tid = cb.data.split(":", 2)
    uid = int(uid_s)
    msgs = memory_manager.admin_get_topic_messages(uid, tid, limit=30)
    topic = memory_manager.admin_get_topic(uid, tid)
    title = html.escape(topic["title"]) if topic else "Тема"
    if not msgs:
        body = "<i>Сообщений пока нет.</i>"
    else:
        parts = []
        for m in msgs:
            role = m.get("role")
            if role == "user":
                who = "👤 Пользователь"
            elif role == "assistant" and m.get("admin"):
                who = "👑 Создатель"
            else:
                who = "🤖 Бот"
            content = html.escape((m.get("content") or "")[:800])
            parts.append(f"<b>{who}:</b>\n<blockquote>{content}</blockquote>")
        body = "\n".join(parts)
        if len(body) > 3500:
            body = safe_truncate_html(body, 3500)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✍️ Ответить", callback_data=f"areply:{uid}:{tid}")],
        [InlineKeyboardButton(text="🔙 К темам", callback_data=f"atopics:{uid}")],
    ])
    await cb.message.edit_text(f"🧠 <b>Тема:</b> {title}\n<code>ID юзера: {uid}</code>\n\n{body}", reply_markup=kb, parse_mode="HTML")
    await cb.answer()


@dp.callback_query(F.data.startswith("atopics:"))
async def admin_topics_back(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    uid = int(cb.data.split(":")[1])
    await show_admin_topics(cb, uid, state)


@dp.callback_query(F.data.startswith("areply:"))
async def admin_topic_reply_start(cb: CallbackQuery, state: FSMContext):
    if cb.from_user.id != ADMIN_ID:
        return
    _, uid_s, tid = cb.data.split(":", 2)
    await state.set_state(AdminTopicStates.waiting_reply)
    await state.update_data(target_user_id=int(uid_s), topic_id=tid)
    await cb.message.edit_text("✍️ <b>Ответ в тему</b>\n<blockquote>Напиши текст ответа. Он появится у пользователя как сообщение от бота и сохранится в теме.</blockquote>", parse_mode="HTML")
    await cb.answer()


@dp.message(AdminTopicStates.waiting_reply)
async def admin_topic_reply_send(message: types.Message, state: FSMContext):
    if message.from_user.id != ADMIN_ID:
        return
    data = await state.get_data()
    uid = data.get("target_user_id")
    tid = data.get("topic_id")
    text = (message.text or "").strip()
    if not uid or not tid or not text:
        await message.answer("❌ Пустой ответ или потеряна тема. Попробуй снова.")
        await state.clear()
        return
    topic = memory_manager.admin_get_topic(uid, tid)
    title = topic["title"] if topic else "Тема"
    ok = memory_manager.admin_add_message(uid, tid, "assistant", text, by_admin=True)
    if not ok:
        await message.answer("❌ Не удалось добавить сообщение в тему.")
        await state.clear()
        return
    memory_manager.set_active_topic(uid, tid)
    try:
        await bot.send_message(
            uid,
            f"👑 <b>Создатель ответил в теме «{html.escape(title)}»:</b>\n<blockquote>{html.escape(safe_truncate_html(text, 1500))}</blockquote>",
            parse_mode="HTML"
        )
    except Exception:
        pass
    await message.answer("✅ <b>Ответ отправлен пользователю и сохранён в теме.</b>", parse_mode="HTML")
    await state.clear()



@dp.message(Command("promo"))
async def cmd_promo(message: types.Message):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("🎟️ <b>Промокод</b>\n<blockquote>Введи: <code>/promo CODE</code></blockquote>", parse_mode="HTML")
        return
    code_ = parts[1].strip().upper()
    result, msg = memory_manager.use_promo(message.from_user.id, code_)
    if result:
        await message.answer(f"✅ <b>{html.escape(msg)}</b>", parse_mode="HTML")
    else:
        await message.answer(f"❌ {html.escape(msg)}")




def build_system_prompt(user_id, user_text="", reply_msg=None):
    base = get_toxic_prompt(user_id)
    return _feature_prompt_mod(base, user_id, user_text, reply_msg, bot, memory_manager)


async def _graceful(bot, logger):
    import signal
    loop = asyncio.get_event_loop()
    stop = asyncio.Event()
    def _stop(*_):
        logger.info("SIGTERM/SIGINT — останавливаюсь")
        stop.set()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            pass
    await stop.wait()
    try:
        await bot.session.close()
    except Exception:
        pass





_WC_CACHE = {'ts': 0.0, 'text': '', 'task': None}
_WC_CACHE['task'] = None

async def _update_world_cache_bg():
    try:
        txt = await asyncio.wait_for(get_context_for_query('курс валют доллар евро погода'), timeout=6.0)
        if txt:
            _WC_CACHE['text'] = txt
            _WC_CACHE['ts'] = time.time()
    except Exception as e:
        logger.info(f'world_cache bg err: {type(e).__name__}: {e}')
    finally:
        _WC_CACHE['task'] = None

async def maybe_send_voice_reply(chat_id, uid, full_text):
    try:
        _us = memory_manager.get_user_settings(uid)
        if not _us.get("voice_reply"):
            return
        clean = re.sub(r"<[^>]+>", "", full_text or "")
        clean = re.sub(r"https?://\S+", "", clean)
        clean = " ".join(clean.split()).strip()
        if not clean or len(clean) > 450:
            return
        data = await tts_mp3_bytes(clean)
        if not data:
            return
        voice = BufferedInputFile(data, filename="voice.mp3")
        await bot.send_voice(chat_id, voice=voice, caption="🔊")
    except Exception as e:
        logger.warning(f"voice reply: {e}")



MINIAPP_TEXT = (
    "📱 <b>Добрый Дон · Mini App</b>\n"
    "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, профиль с промокодами, темы и панели управления — всё в одном окне.</blockquote>"
)

def _get_miniapp_url() -> str:
    try:
        u = miniapp.get_miniapp_url()
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("MINIAPP_URL") or "https://mybot-hvx4.onrender.com/app"

def _miniapp_kb(for_channel: bool = False):
    url = _get_miniapp_url()
    if for_channel:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))],
        [InlineKeyboardButton(text="🌐 Открыть в браузере", url=url)]
    ])

def _resolve_channel_id():
    for k in ("CHANNEL_ID", "TELEGRAM_CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_USERNAME"):
        v = os.environ.get(k)
        if v:
            return v
    for attr in ("CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_ID"):
        v = getattr(config, attr, None)
        if v:
            return v
    try:
        for sk in ("channel_id", "channel", "CHANNEL_ID"):
            v = memory_manager.get_setting(sk)
            if v:
                return v
    except Exception:
        pass
    return None

async def post_miniapp_to_channel(chat_id=None):
    target = chat_id or _resolve_channel_id()
    if not target:
        return False, "Не задан ID канала (добавь CHANNEL_ID в Render или передай /postapp @канал)"
    url = _get_miniapp_url()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
    ])
    try:
        msg = await bot.send_message(target, MINIAPP_TEXT, reply_markup=kb, parse_mode="HTML")
        return True, msg
    except Exception as e:
        return False, str(e)

async def _auto_post_app():
    await asyncio.sleep(3)
    if os.environ.get("AUTO_POST_APP", "").lower() in ("1", "true", "yes"):
        ok, res = await post_miniapp_to_channel()
        if ok:
            logger.info("✅ Mini App пост отправлен в канал при старте")
        else:
            logger.warning(f"⚠️ Auto post в канал: {res}")

@dp.message(Command("postapp"))
async def cmd_postapp(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split(maxsplit=1)
    target = parts[1].strip() if len(parts) > 1 else None
    ok, res = await post_miniapp_to_channel(target)
    if ok:
        await message.answer("✅ Пост с Mini App отправлен в канал.")
    else:
        await message.answer(f"❌ Не удалось отправить в канал: {html.escape(str(res))}")

MINIAPP_TEXT = (
    "📱 <b>Добрый Дон · Mini App</b>\n"
    "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, профиль с промокодами, темы и панели управления — всё в одном окне.</blockquote>"
)

def _get_miniapp_url() -> str:
    try:
        u = miniapp.get_miniapp_url()
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("MINIAPP_URL") or "https://mybot-hvx4.onrender.com/app"

def _miniapp_kb(for_channel: bool = False):
    url = _get_miniapp_url()
    if for_channel:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
    ])

def _resolve_channel_id():
    for k in ("CHANNEL_ID", "TELEGRAM_CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_USERNAME"):
        v = os.environ.get(k)
        if v:
            return v
    for attr in ("CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_ID"):
        v = getattr(config, attr, None)
        if v:
            return v
    try:
        for sk in ("channel_id", "channel", "CHANNEL_ID"):
            v = memory_manager.get_setting(sk)
            if v:
                return v
    except Exception:
        pass
    return None

async def post_miniapp_to_channel(chat_id=None):
    target = chat_id or _resolve_channel_id()
    if not target:
        return False, "Не задан ID канала (добавь CHANNEL_ID в Render или передай /postapp @канал)"
    url = _get_miniapp_url()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
    ])
    try:
        msg = await bot.send_message(target, MINIAPP_TEXT, reply_markup=kb, parse_mode="HTML")
        return True, msg
    except Exception as e:
        return False, str(e)

async def _auto_post_app():
    await asyncio.sleep(3)
    if os.environ.get("AUTO_POST_APP", "").lower() in ("1", "true", "yes"):
        ok, res = await post_miniapp_to_channel()
        if ok:
            logger.info("✅ Mini App пост отправлен в канал при старте")
        else:
            logger.warning(f"⚠️ Auto post в канал: {res}")

@dp.message(Command("postapp"))
async def cmd_postapp(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split(maxsplit=1)
    target = parts[1].strip() if len(parts) > 1 else None
    ok, res = await post_miniapp_to_channel(target)
    if ok:
        await message.answer("✅ Пост с Mini App отправлен в канал.")
    else:
        await message.answer(f"❌ Не удалось отправить в канал: {html.escape(str(res))}")

MINIAPP_TEXT = (
    "📱 <b>Добрый Дон · Mini App</b>\n"
    "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, профиль с промокодами, темы и панели управления — всё в одном окне.</blockquote>"
)

def _get_miniapp_url() -> str:
    try:
        u = miniapp.get_miniapp_url()
        if u:
            return u
    except Exception:
        pass
    return os.environ.get("MINIAPP_URL") or "https://mybot-hvx4.onrender.com/app"

def _miniapp_kb(for_channel: bool = False):
    url = _get_miniapp_url()
    if for_channel:
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
    ])

def _resolve_channel_id():
    for k in ("CHANNEL_ID", "TELEGRAM_CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_USERNAME"):
        v = os.environ.get(k)
        if v:
            return v
    for attr in ("CHANNEL_ID", "CHANNEL_USERNAME", "TELEGRAM_CHANNEL_ID"):
        v = getattr(config, attr, None)
        if v:
            return v
    try:
        for sk in ("channel_id", "channel", "CHANNEL_ID"):
            v = memory_manager.get_setting(sk)
            if v:
                return v
    except Exception:
        pass
    return None

async def post_miniapp_to_channel(chat_id=None):
    target = chat_id or _resolve_channel_id()
    if not target:
        return False, "Не задан ID канала (добавь CHANNEL_ID в Render или передай /postapp @канал)"
    url = _get_miniapp_url()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
    ])
    try:
        msg = await bot.send_message(target, MINIAPP_TEXT, reply_markup=kb, parse_mode="HTML")
        return True, msg
    except Exception as e:
        return False, str(e)

async def _auto_post_app():
    await asyncio.sleep(3)
    if os.environ.get("AUTO_POST_APP", "").lower() in ("1", "true", "yes"):
        ok, res = await post_miniapp_to_channel()
        if ok:
            logger.info("✅ Mini App пост отправлен в канал при старте")
        else:
            logger.warning(f"⚠️ Auto post в канал: {res}")

@dp.message(Command("postapp"))
async def cmd_postapp(message: types.Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split(maxsplit=1)
    target = parts[1].strip() if len(parts) > 1 else None
    ok, res = await post_miniapp_to_channel(target)
    if ok:
        await message.answer("✅ Пост с Mini App отправлен в канал.")
    else:
        await message.answer(f"❌ Не удалось отправить в канал: {html.escape(str(res))}")

async def _send_miniapp_redirect(message: types.Message):
    try:
        text = MINIAPP_TEXT
        try:
            await message.answer(text, reply_markup=_miniapp_kb(False), parse_mode="HTML")
        except Exception:
            await message.answer(text, reply_markup=_miniapp_kb(True), parse_mode="HTML")
    except Exception as e:
        logger.warning(f"miniapp redirect: {e}")

async def handle_message(message: types.Message, state: FSMContext):
    await _send_miniapp_redirect(message)
    return

async def main():
    logger.info("Запуск Мега-Бота...")
    register_extras(dp, bot, memory_manager, openai_client)
    miniapp.register_miniapp(dp, bot, memory_manager)
    register_wiki(dp, bot, memory_manager)
    photo_edit.register_photo_edit(dp, bot, memory_manager)
    register_admin(dp, bot, memory_manager, openai_client)
    register_admin2(dp, bot, memory_manager, openai_client)
    register_provider_admin(dp, memory_manager)
    register_features(dp, bot, memory_manager, openai_client)
    register_channel(dp, bot, memory_manager, openai_client)
    register_menu(dp, bot, memory_manager, openai_client)
    register_game(dp, bot, memory_manager, openai_client)
    register_quickmenu(dp, bot, memory_manager, openai_client)
    register_gamification(dp, bot, memory_manager)
    register_channel_autopost(dp, bot, memory_manager)
    register_security(dp, bot, memory_manager)
    register_sentinel()
    dp.message.register(handle_message, F.text & ~F.text.startswith("/"), StateFilter(None))
    register_advanced(dp, bot, memory_manager, openai_client)
    try:
        _ov = memory_manager.get_setting("model_override")
        KNOWN_GEMINI = ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest")
        KNOWN_GROQ = ("openai/gpt-oss-120b", "llama-3.1-8b-instant", "llama-3.3-70b-versatile")
        if _ov:
            _ovl = str(_ov).lower()
            if "gemini" in _ovl:
                if str(_ov) in KNOWN_GEMINI:
                    llm_router.models["gemini"] = [str(_ov)]
                else:
                    memory_manager.set_setting("model_override", "")
            elif "gpt-oss" in _ovl or "llama" in _ovl:
                if str(_ov) in KNOWN_GROQ:
                    llm_router.models["groq"] = [str(_ov)]
                else:
                    memory_manager.set_setting("model_override", "")
    except Exception:
        pass
    try:
        await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="🚀 Mini App", web_app=WebAppInfo(url=_get_miniapp_url())))
    except Exception as _mbe:
        logger.warning(f"menu button: {_mbe}")
    await bot.delete_webhook(drop_pending_updates=True)
    use_webhook = (os.environ.get("USE_WEBHOOK", "").lower() in ("1", "true", "yes"))
    register_vip_ext(dp, bot, memory_manager)
    asyncio.create_task(start_http_server())
    await asyncio.sleep(1)

    if use_webhook:
        webhook_base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("WEBHOOK_URL") or ""
        if not webhook_base:
            logger.error("USE_WEBHOOK=true, но RENDER_EXTERNAL_URL не задан — падаю в polling")
            use_webhook = False
        else:
            try:
                wh_url = webhook_base.rstrip("/") + "/webhook"
                secret = os.environ.get("WEBHOOK_SECRET", "")
                await bot.set_webhook(
                    url=wh_url,
                    secret_token=secret or None,
                    drop_pending_updates=True,
                    allowed_updates=dp.resolve_used_update_types(),
                )
                logger.info(f"✅ Webhook установлен: {wh_url}")
                await asyncio.Event().wait()
            except Exception as e:
                logger.error(f"Webhook failed: {e} — падаю в polling")
                use_webhook = False

    if not use_webhook:
        await bot.delete_webhook(drop_pending_updates=True)
        logger.info("📡 Polling mode")
        await dp.start_polling(bot)



if __name__ == "__main__":
    asyncio.run(main())

# NL_STATS_FIX_V2

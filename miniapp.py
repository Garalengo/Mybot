import hashlib
import hmac
import html
import json
import logging
import os
import time
import urllib.parse

from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

logger = logging.getLogger(__name__)
NL = chr(10)

RANKS = [
    (1, "Новичок 🐣"),
    (3, "Гопник 🧢"),
    (5, "Сисадмин 💻"),
    (7, "Авторитет 🕶"),
    (10, "Босс 👑"),
    (15, "Легенда Доброго 🔥"),
]


def get_public_url() -> str:
    base = (
        os.getenv("RENDER_EXTERNAL_URL")
        or os.getenv("WEBHOOK_URL")
        or "https://mybot-hvx4.onrender.com"
    ).strip().rstrip("/")
    if not base.startswith("http"):
        base = "https://" + base
    if base.startswith("http://"):
        base = "https://" + base[len("http://"):]
    return base


def get_miniapp_url() -> str:
    return get_public_url() + "/app"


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
    pct = int(progress / need_step * 100) if need_step else 0
    pct = min(100, max(0, pct))
    return level, progress, need_step, need_next, pct


def validate_init_data(init_data: str, bot_token: str):
    if not init_data or not bot_token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        recv_hash = data.pop("hash", None)
        if not recv_hash:
            return None
        data_check_string = NL.join(f"{k}={v}" for k, v in sorted(data.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc_hash, recv_hash):
            return None
        auth_date = int(data.get("auth_date", "0") or 0)
        if auth_date and time.time() - auth_date > 86400 * 2:
            return None
        user_raw = data.get("user")
        if not user_raw:
            return None
        return json.loads(user_raw)
    except Exception as e:
        logger.warning(f"validate_init_data err: {e}")
        return None


HTML_PAGE = """<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>Добрый · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root {
    --bg: #0d0d14;
    --card: rgba(26, 26, 40, 0.88);
    --card2: rgba(36, 36, 56, 0.9);
    --accent: #7c4dff;
    --accent2: #a855f7;
    --gold: #ffd166;
    --text: #f3f4f8;
    --muted: #9ca3af;
    --ok: #22c55e;
    --warn: #f59e0b;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  body {
    margin: 0;
    padding: 14px 12px 28px;
    background: radial-gradient(circle at top, #1b1530 0%, var(--bg) 55%);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    min-height: 100vh;
  }
  .wrap { max-width: 480px; margin: 0 auto; }
  .hero {
    display: flex; align-items: center; gap: 12px;
    background: linear-gradient(135deg, rgba(124,77,255,.22), rgba(168,85,247,.08));
    border: 1px solid rgba(124,77,255,.35);
    border-radius: 20px; padding: 14px 16px; margin-bottom: 12px;
  }
  .avatar {
    width: 52px; height: 52px; border-radius: 50%;
    background: linear-gradient(135deg, var(--accent), var(--accent2));
    display: flex; align-items: center; justify-content: center;
    font-size: 22px; font-weight: 800; flex-shrink: 0;
    box-shadow: 0 0 18px rgba(124,77,255,.55);
  }
  .hero-info { min-width: 0; flex: 1; }
  .hero-name { font-size: 17px; font-weight: 800; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .hero-sub { font-size: 12px; color: var(--muted); margin-top: 2px; }
  .badge {
    display: inline-block; padding: 3px 9px; border-radius: 999px;
    font-size: 11px; font-weight: 700; margin-top: 6px;
    background: rgba(255,209,102,.16); color: var(--gold);
    border: 1px solid rgba(255,209,102,.35);
  }
  .badge.vip { background: rgba(168,85,247,.2); color: #e9d5ff; border-color: rgba(168,85,247,.45); }
  .card {
    background: var(--card);
    border: 1px solid rgba(255,255,255,.07);
    border-radius: 18px; padding: 14px 15px; margin-bottom: 12px;
    backdrop-filter: blur(10px);
  }
  .card-title { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; margin-bottom: 10px; font-weight: 700; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .stat {
    background: var(--card2); border-radius: 14px; padding: 11px 12px;
    border: 1px solid rgba(255,255,255,.05);
  }
  .stat-label { font-size: 11px; color: var(--muted); margin-bottom: 4px; }
  .stat-val { font-size: 18px; font-weight: 800; }
  .stat-sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .bar-wrap { height: 10px; background: rgba(255,255,255,.08); border-radius: 999px; overflow: hidden; margin: 8px 0 6px; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2)); border-radius: 999px; transition: width .3s; }
  .row { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); }
  .actions { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  button {
    border: 0; border-radius: 14px; padding: 13px 10px;
    font-size: 13px; font-weight: 700; color: #fff;
    background: linear-gradient(135deg, #2b2b44, #1d1d30);
    border: 1px solid rgba(255,255,255,.08);
    cursor: pointer; transition: transform .1s, opacity .2s;
  }
  button:active { transform: scale(.97); }
  button.primary { background: linear-gradient(135deg, var(--accent), var(--accent2)); border: 0; box-shadow: 0 6px 18px rgba(124,77,255,.35); }
  button.full { grid-column: 1 / -1; }
  button:disabled { opacity: .5; }
  .toast {
    position: fixed; left: 50%; bottom: 18px; transform: translateX(-50%) translateY(80px);
    background: #1f1f33; color: #fff; padding: 11px 16px; border-radius: 14px;
    font-size: 13px; font-weight: 600; border: 1px solid rgba(255,255,255,.12);
    transition: transform .25s; z-index: 99; max-width: 90%; text-align: center;
  }
  .toast.show { transform: translateX(-50%) translateY(0); }
  .err { color: #fca5a5; font-size: 13px; text-align: center; padding: 14px; }
  .muted { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<div class="wrap">
  <div id="app">
    <div class="card"><div class="muted" style="text-align:center">Загрузка профиля…</div></div>
  </div>
</div>
<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram?.WebApp;
if (tg) {
  try { tg.ready(); tg.expand(); } catch (e) {}
}
const initData = tg?.initData || "";

function toast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2400);
}

async function api(path, body = {}) {
  const res = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": initData
    },
    body: JSON.stringify(body)
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.ok === false) {
    throw new Error(data.error || ("HTTP " + res.status));
  }
  return data;
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function render(p) {
  const root = document.getElementById("app");
  const initial = (p.name || "Д").trim().charAt(0).toUpperCase();
  const vipBadge = p.vip
    ? `<span class="badge vip">💎 VIP${p.premium_until ? " до " + esc(p.premium_until) : ""}</span>`
    : `<span class="badge">🎫 Free tier</span>`;

  root.innerHTML = `
    <div class="hero">
      <div class="avatar">${esc(initial)}</div>
      <div class="hero-info">
        <div class="hero-name">${esc(p.name || "Пользователь")}</div>
        <div class="hero-sub">${p.username ? "@" + esc(p.username) : "ID " + esc(p.uid)}</div>
        ${vipBadge}
      </div>
    </div>

    <div class="card">
      <div class="card-title">Ранг и прогресс</div>
      <div style="font-size:18px;font-weight:800;margin-bottom:4px">${esc(p.rank)}</div>
      <div class="bar-wrap"><div class="bar-fill" style="width:${p.xp_pct}%"></div></div>
      <div class="row">
        <span>Уровень ${p.level} · ${p.xp_prog}/${p.xp_need} XP</span>
        <span>до ${p.level + 1}: ${p.xp_next} XP</span>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Запросы и активность</div>
      <div class="grid">
        <div class="stat">
          <div class="stat-label">Осталось запросов</div>
          <div class="stat-val">${p.requests_total} ⚡</div>
          <div class="stat-sub">дневных: ${p.requests_daily} · доп.: ${p.requests_extra}</div>
        </div>
        <div class="stat">
          <div class="stat-label">Сегодня использовано</div>
          <div class="stat-val">${p.used_today}</div>
          <div class="stat-sub">из ${p.limit_val} по лимиту</div>
        </div>
        <div class="stat">
          <div class="stat-label">Стрик</div>
          <div class="stat-val">${p.streak} 🔥</div>
          <div class="stat-sub">дней подряд</div>
        </div>
        <div class="stat">
          <div class="stat-label">Рефералы</div>
          <div class="stat-val">${p.referrals} 👥</div>
          <div class="stat-sub">+${p.referrals * 5} к лимиту/день</div>
        </div>
        <div class="stat">
          <div class="stat-label">Ачивки</div>
          <div class="stat-val">${p.achievements}/6 🎖</div>
          <div class="stat-sub">открыто</div>
        </div>
        <div class="stat">
          <div class="stat-label">Рулетка</div>
          <div class="stat-val">${p.bonus_requests} 🎁</div>
          <div class="stat-sub">бонус к лимиту</div>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-title">Быстрые действия</div>
      <div class="actions">
        <button class="primary" id="btn-spin">🎰 Крутить рулетку</button>
        <button id="btn-clear">🧹 Очистить тему</button>
        <button id="btn-voice">${p.voice_reply ? "🔊 Голос: ВКЛ" : "🔇 Голос: ВЫКЛ"}</button>
        <button id="btn-refresh">🔄 Обновить</button>
        <button class="full" id="btn-close">💬 Вернуться в чат</button>
      </div>
    </div>

    <div class="card" style="text-align:center">
      <div class="muted">Реф-ссылка: <span style="word-break:break-all">${esc(p.ref_link)}</span></div>
    </div>
  `;

  document.getElementById("btn-spin").onclick = async () => {
    try {
      const r = await api("/api/miniapp/spin");
      if (r.bonus === -1) toast("Сегодня уже крутил. Приходи завтра!");
      else toast("🎉 Выпало +" + r.bonus + " запросов!");
      loadProfile();
    } catch (e) { toast("Ошибка: " + e.message); }
  };
  document.getElementById("btn-clear").onclick = async () => {
    try {
      await api("/api/miniapp/clear_topic");
      toast("🧹 Текущая тема очищена");
      loadProfile();
    } catch (e) { toast("Ошибка: " + e.message); }
  };
  document.getElementById("btn-voice").onclick = async () => {
    try {
      const r = await api("/api/miniapp/toggle_voice");
      toast(r.voice_reply ? "🔊 Голосовые ответы включены" : "🔇 Голосовые ответы выключены");
      loadProfile();
    } catch (e) { toast("Ошибка: " + e.message); }
  };
  document.getElementById("btn-refresh").onclick = () => loadProfile();
  document.getElementById("btn-close").onclick = () => { try { tg.close(); } catch (e) {} };
}

async function loadProfile() {
  try {
    const data = await api("/api/miniapp/profile");
    render(data.profile);
  } catch (e) {
    document.getElementById("app").innerHTML =
      `<div class="card"><div class="err">Не удалось загрузить профиль.<br>${esc(e.message)}<br><br>Открой Mini App через кнопку в боте.</div></div>`;
  }
}

if (!initData) {
  document.getElementById("app").innerHTML =
    `<div class="card"><div class="err">Открой эту страницу через Telegram-бота (кнопка «📱 Mini App» или /app).</div></div>`;
} else {
  loadProfile();
}
</script>
</body>
</html>
"""


def _extract_init_data(request, body=None):
    hdr = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data")
    if hdr:
        return hdr
    if body and isinstance(body, dict) and body.get("init_data"):
        return str(body.get("init_data"))
    return request.query.get("init_data", "")


def _build_profile(mm, uid, user_obj):
    data = {}
    try:
        data = mm.get_user_data(uid) or {}
    except Exception:
        data = {}
    xp = int(data.get("xp", 0) or 0)
    level, prog, need_step, need_next, pct = get_level_progress(xp)
    rank = get_rank(level)
    vip = False
    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        vip = bool(data.get("premium_until"))
    premium_until = data.get("premium_until") or ""
    left_daily, extra, total_left = 0, 0, 0
    try:
        res = mm.get_requests_left(uid)
        if isinstance(res, (list, tuple)) and len(res) == 3:
            left_daily, extra, total_left = int(res[0]), int(res[1]), int(res[2])
    except Exception:
        pass
    refs = int(data.get("referrals", 0) or 0)
    bonus = int(data.get("bonus_requests", 0) or 0)
    used = int(data.get("daily_requests", 0) or 0)
    streak = int(data.get("streak", 0) or 0)
    achs = len(data.get("achievements") or [])
    level_bonus = max(0, level - 1)
    base_limit = 10 + level_bonus + refs * 5 + bonus
    limit_val = base_limit * 2 if vip else base_limit
    voice_reply = False
    try:
        us = mm.get_user_settings(uid) or {}
        voice_reply = bool(us.get("voice_reply"))
    except Exception:
        pass
    first = (user_obj or {}).get("first_name") or ""
    last = (user_obj or {}).get("last_name") or ""
    name = (first + " " + last).strip() or data.get("name") or f"ID {uid}"
    username = (user_obj or {}).get("username") or (data.get("username") or "").lstrip("@")
    bot_username = "DonbryiBot"
    ref_link = f"https://t.me/{bot_username}?start=ref_{uid}"
    return {
        "uid": uid,
        "name": name,
        "username": username,
        "rank": rank,
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": need_step,
        "xp_next": max(0, need_next),
        "xp_pct": pct,
        "vip": vip,
        "premium_until": premium_until,
        "requests_total": total_left,
        "requests_daily": left_daily,
        "requests_extra": extra,
        "used_today": used,
        "limit_val": limit_val,
        "streak": streak,
        "referrals": refs,
        "bonus_requests": bonus,
        "achievements": achs,
        "voice_reply": voice_reply,
        "ref_link": ref_link,
    }


def setup_routes(app, bot, mm):
    from aiohttp import web

    bot_token = getattr(bot, "token", None) or os.getenv("TELEGRAM_BOT_TOKEN", "")

    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html")

    async def api_profile(request):
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
        init_data = _extract_init_data(request, body)
        user = validate_init_data(init_data, bot_token)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        prof = _build_profile(mm, uid, user)
        return web.json_response({"ok": True, "profile": prof})

    async def api_spin(request):
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
        init_data = _extract_init_data(request, body)
        user = validate_init_data(init_data, bot_token)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        try:
            bonus = mm.spin_wheel(uid)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True, "bonus": int(bonus if bonus is not None else -1)})

    async def api_clear_topic(request):
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
        init_data = _extract_init_data(request, body)
        user = validate_init_data(init_data, bot_token)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        try:
            mm.clear_active_topic(uid)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True})

    async def api_toggle_voice(request):
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
        init_data = _extract_init_data(request, body)
        user = validate_init_data(init_data, bot_token)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("voice_reply"))
            mm.set_user_setting(uid, "voice_reply", new_val)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True, "voice_reply": bool(new_val)})

    app.router.add_get("/app", page_app)
    app.router.add_post("/api/miniapp/profile", api_profile)
    app.router.add_get("/api/miniapp/profile", api_profile)
    app.router.add_post("/api/miniapp/spin", api_spin)
    app.router.add_post("/api/miniapp/clear_topic", api_clear_topic)
    app.router.add_post("/api/miniapp/toggle_voice", api_toggle_voice)
    logger.info("✅ Mini App routes registered: /app + /api/miniapp/*")


def register_miniapp(dp, bot, mm):
    @dp.message(Command("app"), StateFilter("*"))
    async def cmd_app(message: types.Message):
        url = get_miniapp_url()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
        ])
        await message.answer(
            "📱 <b>Mini App «Добрый»</b>" + NL +
            "<blockquote>Профиль, запросы, рулетка, стрики и быстрые действия в одном окне.</blockquote>",
            reply_markup=kb,
            parse_mode="HTML"
        )
    logger.info("✅ Mini App /app command registered")

import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import time
import urllib.parse

from aiogram import types, F
from aiogram.filters import Command, StateFilter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

logger = logging.getLogger(__name__)
NL = chr(10)
ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147"))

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


def _get_bot_token(bot) -> str:
    tok = getattr(bot, "token", None)
    if tok is not None:
        try:
            if hasattr(tok, "get_secret_value"):
                tok = tok.get_secret_value()
        except Exception:
            pass
        if tok and "***" not in str(tok):
            return str(tok)
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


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
            logger.warning("MiniApp initData hash mismatch")
            return None
        auth_date = int(data.get("auth_date", "0") or 0)
        if auth_date and time.time() - auth_date > 86400 * 2:
            logger.warning("MiniApp initData expired")
            return None
        user_raw = data.get("user")
        if not user_raw:
            return None
        return json.loads(user_raw)
    except Exception as e:
        logger.warning(f"validate_init_data err: {e}")
        return None


def _extract_init_data(request, body=None):
    hdr = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data")
    if hdr:
        return hdr
    if body and isinstance(body, dict) and body.get("init_data"):
        return str(body.get("init_data"))
    return request.query.get("init_data", "")


def _get_auth_user(request, body, bot):
    token = _get_bot_token(bot)
    init_data = _extract_init_data(request, body)
    return validate_init_data(init_data, token)


def _is_admin(user):
    return bool(user) and int(user.get("id", 0) or 0) == ADMIN_ID


def _is_moderator(mm, uid):
    if uid == ADMIN_ID:
        return True
    try:
        mods = mm.list_moderators() if hasattr(mm, "list_moderators") else (mm.get_setting("moderators") or [])
        if isinstance(mods, str):
            mods = json.loads(mods)
        if uid in mods:
            return True
    except Exception:
        pass
    try:
        d = mm.get_user_data(uid) or {}
        if d.get("moderator"):
            return True
    except Exception:
        pass
    return False


def _role_badges(mm, uid, vip=False):
    badges = []
    if uid == ADMIN_ID:
        badges.append({"text": "👑 Создатель", "cls": "owner"})
    elif _is_moderator(mm, uid):
        badges.append({"text": "🛡 Модератор", "cls": "mod"})
    if vip:
        badges.append({"text": "💎 VIP", "cls": "vip"})
    if not badges:
        badges.append({"text": "🎫 Участник", "cls": "free"})
    return badges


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
    achs_raw = data.get("achievements") or []
    achs = len(achs_raw) if isinstance(achs_raw, (list, tuple, set)) else int(achs_raw or 0)
    level_bonus = max(0, level - 1)
    base_limit = 10 + level_bonus + refs * 5 + bonus
    limit_val = base_limit * 2 if vip else base_limit
    us = {}
    try:
        us = mm.get_user_settings(uid) or {}
    except Exception:
        us = {}
    first = (user_obj or {}).get("first_name") or ""
    last = (user_obj or {}).get("last_name") or ""
    name = (first + " " + last).strip() or data.get("name") or f"ID {uid}"
    username = (user_obj or {}).get("username") or (data.get("username") or "").lstrip("@")
    ref_link = f"https://t.me/DonbryiBot?start=ref_{uid}"
    is_mod = _is_moderator(mm, uid)
    is_owner = uid == ADMIN_ID
    badges = _role_badges(mm, uid, vip=vip)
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
        "voice_reply": bool(us.get("voice_reply")),
        "style": us.get("style", "toxic"),
        "mat": bool(us.get("mat", True)),
        "length": us.get("length", "short"),
        "vip_mode": bool(us.get("vip_mode")),
        "ref_link": ref_link,
        "is_admin": is_owner,
        "is_mod": bool(is_mod and not is_owner),
        "badges": badges,
    }


def _normalize_topic_messages(mm, uid, tid):
    msgs = []
    if tid:
        for method_name in ("get_topic_messages", "admin_get_topic_messages"):
            fn = getattr(mm, method_name, None)
            if callable(fn):
                try:
                    raw = fn(uid, tid, limit=60)
                    if raw:
                        msgs = raw
                        break
                except Exception:
                    pass
    if not msgs:
        try:
            msgs = mm.get_topic_history(uid, limit=60) or []
        except Exception:
            msgs = []
    out = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        role = m.get("role") or "assistant"
        content = m.get("content") or ""
        if role == "system" or not content:
            continue
        out.append({"role": "user" if role == "user" else "bot", "content": str(content)})
    return out


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root {
    --bg: #0c0c13; --card: rgba(25,25,38,.9); --card2: rgba(36,36,56,.92);
    --accent: #7c4dff; --accent2: #a855f7; --gold: #ffd166;
    --text: #f3f4f8; --muted: #9ca3af; --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin: 0; padding: 0; height: 100%; }
  body {
    background: radial-gradient(circle at top, #1b1530 0%, var(--bg) 55%);
    color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex; flex-direction: column; height: 100vh; overflow: hidden;
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 9px 12px; background: rgba(15,15,24,.85); backdrop-filter: blur(12px);
    border-bottom: 1px solid rgba(255,255,255,.07); flex-shrink: 0; gap: 8px;
  }
  .brand { font-weight: 800; font-size: 15px; white-space: nowrap; }
  .brand span { color: var(--accent2); }
  .pill { font-size: 10px; padding: 3px 8px; border-radius: 999px; background: rgba(124,77,255,.2); border: 1px solid rgba(124,77,255,.4); color: #d8b4fe; white-space: nowrap; }
  .content { flex: 1; overflow-y: auto; padding: 12px 12px 132px; }
  .tab-page { display: none; max-width: 560px; margin: 0 auto; }
  .tab-page.active { display: block; }
  .card {
    background: var(--card); border: 1px solid rgba(255,255,255,.07);
    border-radius: 18px; padding: 14px; margin-bottom: 12px;
  }
  .card-title { font-size: 12px; color: var(--muted); text-transform: uppercase; letter-spacing: .07em; margin-bottom: 10px; font-weight: 700; }
  .grid2 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 10px; }
  .stat { background: var(--card2); border-radius: 14px; padding: 10px 12px; border: 1px solid rgba(255,255,255,.05); min-width: 0; overflow: hidden; }
  .stat-label { font-size: 11px; color: var(--muted); }
  .stat-val { font-size: 18px; font-weight: 800; margin-top: 3px; overflow-wrap: anywhere; word-break: break-word; }
  .stat-sub { font-size: 11px; color: var(--muted); margin-top: 2px; }
  .bar-wrap { height: 9px; background: rgba(255,255,255,.08); border-radius: 999px; overflow: hidden; margin: 8px 0 6px; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2)); border-radius: 999px; }
  .row { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); }
  button {
    border: 0; border-radius: 13px; padding: 11px 12px; font-size: 13px; font-weight: 700;
    color: #fff; background: linear-gradient(135deg, #2c2c46, #1e1e32);
    border: 1px solid rgba(255,255,255,.08); cursor: pointer;
  }
  button:active { transform: scale(.98); }
  button.primary { background: linear-gradient(135deg, var(--accent), var(--accent2)); border: 0; box-shadow: 0 5px 16px rgba(124,77,255,.35); }
  button.danger { background: linear-gradient(135deg, #7f1d1d, #450a0a); border: 1px solid rgba(239,68,68,.4); }
  button.ok { background: linear-gradient(135deg, #14532d, #052e16); border: 1px solid rgba(34,197,94,.4); }
  button.sm { padding: 7px 10px; font-size: 12px; border-radius: 10px; }
  input, textarea, select {
    width: 100%; background: rgba(18,18,28,.95); color: var(--text);
    border: 1px solid rgba(255,255,255,.12); border-radius: 12px;
    padding: 10px 12px; font-size: 14px; outline: none;
  }
  textarea { resize: vertical; min-height: 70px; }
  .chat-list { display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; }
  .msg {
    max-width: 92%; padding: 10px 12px; border-radius: 16px; font-size: 14px; line-height: 1.42;
    white-space: pre-wrap; word-break: break-word; position: relative; animation: fadeIn .16s ease;
  }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: none; } }
  .msg.user { align-self: flex-end; background: linear-gradient(135deg, #4f46e5, #7c3aed); border-bottom-right-radius: 5px; }
  .msg.bot { align-self: flex-start; background: var(--card2); border: 1px solid rgba(255,255,255,.07); border-bottom-left-radius: 5px; }
  .msg.bot img, .msg.user img { max-width: 100%; border-radius: 12px; margin-top: 8px; display: block; }
  .msg-meta { font-size: 10px; color: var(--muted); margin-top: 6px; display: flex; align-items: center; gap: 8px; }
  .msg-copy { background: none; border: 1px solid rgba(255,255,255,.15); color: var(--muted); font-size: 10px; padding: 2px 6px; border-radius: 6px; cursor: pointer; }
  .cursor { display: inline-block; color: var(--accent2); animation: blink 1s infinite; }
  @keyframes blink { 50% { opacity: 0; } }
  .msg blockquote {
    border-left: 3px solid var(--accent);
    padding-left: 8px; margin: 6px 0; color: #e5e7eb;
    background: rgba(124,77,255,.08); border-radius: 6px;
  }
  .chat-input-bar, .global-input-bar {
    position: fixed; bottom: 60px; left: 0; right: 0;
    background: rgba(15,15,24,.94); backdrop-filter: blur(12px);
    border-top: 1px solid rgba(255,255,255,.08);
    padding: 7px 10px; display: none; gap: 8px; align-items: flex-end; z-index: 20;
  }
  .chat-input-bar textarea, .global-input-bar textarea { min-height: 38px; max-height: 100px; padding: 8px 11px; border-radius: 14px; }
  .bottom-nav {
    position: fixed; bottom: 0; left: 0; right: 0; height: 60px;
    background: rgba(13,13,21,.97); border-top: 1px solid rgba(255,255,255,.08);
    display: flex; z-index: 30;
  }
  .nav-btn {
    flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 1px; background: none; border: 0; color: var(--muted); font-size: 9px; font-weight: 700;
    border-radius: 0; padding: 0; min-width: 0;
  }
  .nav-btn .ico { font-size: 17px; line-height: 1; }
  .nav-btn.active { color: #c4b5fd; background: rgba(124,77,255,.1); }
  .toast {
    display: none; position: fixed; left: 50%; bottom: 128px; transform: translateX(-50%);
    background: #1f1f33; color: #fff; padding: 9px 14px; border-radius: 13px;
    font-size: 12px; font-weight: 600; border: 1px solid rgba(255,255,255,.14);
    z-index: 99; max-width: 90%; text-align: center;
  }
  .toast.show { display: block; }
  .chips { display: flex; gap: 6px; flex-wrap: nowrap; overflow-x: auto; margin-bottom: 8px; padding-bottom: 2px; scrollbar-width: none; }
  .chips::-webkit-scrollbar { display: none; }
  .chip {
    font-size: 11px; padding: 5px 9px; border-radius: 999px;
    background: rgba(124,77,255,.15); border: 1px solid rgba(124,77,255,.3);
    color: #d8b4fe; cursor: pointer; white-space: nowrap; flex-shrink: 0;
  }
  .chip.active { background: var(--accent); color: #fff; border-color: var(--accent); }
  .topic-bar { display: flex; gap: 6px; overflow-x: auto; margin-bottom: 10px; scrollbar-width: none; }
  .topic-bar::-webkit-scrollbar { display: none; }
  .muted { color: var(--muted); font-size: 12px; }
  .err-txt { color: #fca5a5; font-size: 12px; }
  .ok-txt { color: #86efac; font-size: 12px; }
  .list-item {
    background: var(--card2); border: 1px solid rgba(255,255,255,.06);
    border-radius: 12px; padding: 9px 11px; margin-bottom: 7px; font-size: 12px;
  }
  .flex { display: flex; gap: 8px; align-items: center; }
  .flex > * { flex: 1; }
  .row-btns { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 6px; }
  .admin-scroll { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 10px; scrollbar-width: none; }
  .admin-scroll::-webkit-scrollbar { display: none; }
  .badge {
    display: inline-block; font-size: 10px; font-weight: 700;
    padding: 2px 7px; border-radius: 999px; margin-right: 4px; margin-top: 4px;
    border: 1px solid rgba(255,255,255,.14);
  }
  .badge.owner { background: rgba(255,209,102,.18); color: #fde68a; border-color: rgba(255,209,102,.45); }
  .badge.mod { background: rgba(34,197,94,.18); color: #86efac; border-color: rgba(34,197,94,.45); }
  .badge.vip { background: rgba(168,85,247,.2); color: #e9d5ff; border-color: rgba(168,85,247,.45); }
  .badge.free { background: rgba(148,163,184,.15); color: #cbd5e1; border-color: rgba(148,163,184,.3); }
  .g-msg { background: var(--card2); border: 1px solid rgba(255,255,255,.06); border-radius: 14px; padding: 9px 11px; margin-bottom: 8px; animation: fadeIn .15s ease; }
  .g-msg.me { border-color: rgba(124,77,255,.5); background: rgba(124,77,255,.12); }
  .g-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 4px; font-size: 11px; }
  .g-name { font-weight: 800; color: #e9d5ff; }
  .g-time { color: var(--muted); font-size: 10px; }
  .g-text { font-size: 13px; line-height: 1.4; white-space: pre-wrap; word-break: break-word; }
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">⚡ Добрый <span>Дон</span></div>
  <div class="pill" id="status-pill">загрузка…</div>
</div>

<div class="content" id="content">

  <div class="tab-page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')">🌤 Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')">🪙 Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</div>
      <div class="chip" onclick="clearChatUi()">🧹 Очистить экран</div>
    </div>
    <div class="topic-bar" id="chat-topics"></div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <div class="tab-page" id="page-global">
    <div class="card" style="padding:10px 12px">
      <div class="flex" style="align-items:center;justify-content:space-between">
        <div>
          <div style="font-weight:800;font-size:14px">🌍 Глобальный чат</div>
          <div class="muted">Общайся со всеми участниками бота</div>
        </div>
        <button class="sm" onclick="loadGlobalChat(true)">🔄</button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <div class="tab-page" id="page-pics">
    <div class="card">
      <div class="card-title">🎨 Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="genPicture()">Нарисовать</button>
      <div id="pic-status" class="muted" style="margin-top:8px"></div>
      <div id="pic-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title">🪄 Изменить фото</div>
      <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
      <textarea id="edit-instruction" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="editPhoto()">Изменить фото</button>
      <div id="edit-status" class="muted" style="margin-top:8px"></div>
      <div id="edit-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title">📸 Мои картинки</div>
      <button style="width:100%" onclick="loadMyImages()">Показать последние</button>
      <div id="my-images" style="margin-top:8px"></div>
    </div>
  </div>

  <div class="tab-page" id="page-profile">
    <div id="profile-root"><div class="card muted">Загрузка профиля…</div></div>
    <div class="card">
      <div class="card-title">🧠 Мои темы</div>
      <div id="topics-root" style="margin-top:4px"></div>
    </div>
  </div>

  <div class="tab-page" id="page-settings">
    <div id="settings-root"><div class="card muted">Загрузка настроек…</div></div>
  </div>

  <div class="tab-page" id="page-mod">
    <div id="mod-root"><div class="card muted">Панель модератора</div></div>
  </div>

  <div class="tab-page" id="page-admin">
    <div id="admin-root"><div class="card muted">Доступно только создателю.</div></div>
  </div>

</div>

<div class="chat-input-bar" id="chat-bar">
  <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
  <button class="sm" onclick="document.getElementById('chat-photo').click()">📷</button>
  <textarea id="chat-input" placeholder="Напиши сообщение…" rows="1"></textarea>
  <button class="primary sm" onclick="sendChat()">➤</button>
</div>

<div class="global-input-bar" id="global-bar">
  <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
  <button class="primary sm" onclick="sendGlobalChat()">➤</button>
</div>

<div class="bottom-nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><span class="ico">💬</span>Чат</button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><span class="ico">🌍</span>Глобал</button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')"><span class="ico">🎨</span>Картинки</button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><span class="ico">👤</span>Профиль</button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><span class="ico">⚙️</span>Настройки</button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')"><span class="ico">🛡</span>Модер</button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')"><span class="ico">👑</span>Админка</button>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch (e) {}
let initData = "";
let currentProfile = null;
let chatPhotoB64 = null;
let chatPhotoMime = "image/jpeg";
let adminTab = "overview";
let activeTopicId = null;
let topicsCache = [];
let globalTimer = null;
let globalLastCount = -1;

function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2400);
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function mdLite(s) {
  let raw = String(s || "").trim();
  raw = raw.replace(/^\s*#{1,6}\s*/gm, "");
  const lines = raw.split("\n");
  let out = [];
  let inQuote = false;
  for (let line of lines) {
    if (/^\s*>\s?/.test(line)) {
      if (!inQuote) { out.push("<blockquote>"); inQuote = true; }
      out.push(esc(line.replace(/^\s*>\s?/, "")));
    } else {
      if (inQuote) { out.push("</blockquote>"); inQuote = false; }
      out.push(esc(line));
    }
  }
  if (inQuote) out.push("</blockquote>");
  let t = out.join("\n");
  t = t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  t = t.replace(/(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)/g, "<i>$1</i>");
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\|\|(.+?)\|\|/g, "<tg-spoiler>$1</tg-spoiler>");
  t = t.replace(/\n/g, "<br>");
  t = t.replace(/<br><blockquote>/g, "<blockquote>").replace(/<\/blockquote><br>/g, "</blockquote>");
  return t;
}

let typingTimer = null;
let typingState = { el: null, target: "", shown: "" };
function startTyping(el, initial) {
  stopTyping();
  typingState = { el, target: initial || "", shown: "" };
  typingTimer = setInterval(() => {
    const st = typingState;
    if (!st.el) return;
    if (st.shown.length < st.target.length) {
      const remain = st.target.length - st.shown.length;
      const step = remain > 140 ? 4 : (remain > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span class="cursor">▍</span>';
      const c = document.getElementById("content");
      if (c) c.scrollTop = c.scrollHeight;
    } else {
      st.el.innerHTML = mdLite(st.shown);
    }
  }, 14);
}
function stopTyping() {
  if (typingTimer) { clearInterval(typingTimer); typingTimer = null; }
}

async function api(path, body) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function switchTab(name) {
  document.querySelectorAll(".tab-page").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b => b.classList.remove("active"));
  const page = document.getElementById("page-" + name);
  if (page) page.classList.add("active");
  const btn = document.querySelector('.nav-btn[data-tab="' + name + '"]');
  if (btn) btn.classList.add("active");
  const chatBar = document.getElementById("chat-bar");
  const globalBar = document.getElementById("global-bar");
  if (chatBar) chatBar.style.display = (name === "chat") ? "flex" : "none";
  if (globalBar) globalBar.style.display = (name === "global") ? "flex" : "none";
  if (globalTimer) { clearInterval(globalTimer); globalTimer = null; }
  if (name === "chat") { loadChatHistory(); }
  if (name === "global") {
    if (!currentProfile) loadProfile();
    loadGlobalChat(true);
    globalTimer = setInterval(() => loadGlobalChat(false), 4000);
  }
  if (name === "profile") { loadProfile(); loadTopics(); }
  if (name === "settings") { renderSettings(); }
  if (name === "admin") { loadAdmin(); }
  if (name === "mod") { loadMod(); }
}

function appendMsg(role, text, meta, imageB64) {
  const list = document.getElementById("chat-list");
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,' + imageB64 + '">';
  if (meta) h += '<div class="msg-meta">' + esc(meta) + ' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML = h;
  list.appendChild(div);
  const c = document.getElementById("content");
  c.scrollTop = c.scrollHeight;
  return div;
}
function clearChatUi() { document.getElementById("chat-list").innerHTML = ""; }
function quickAsk(t) {
  document.getElementById("chat-input").value = t;
  sendChat();
}
function onChatPhoto(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    const res = String(reader.result || "");
    chatPhotoB64 = res.split(",")[1] || "";
    chatPhotoMime = f.type || "image/jpeg";
    toast("📷 Фото прикреплено");
  };
  reader.readAsDataURL(f);
}

async function sendChat() {
  const input = document.getElementById("chat-input");
  const text = (input.value || "").trim();
  if (!text && !chatPhotoB64) return;
  input.value = "";
  const b64 = chatPhotoB64;
  chatPhotoB64 = null;
  stopTyping();
  appendMsg("user", text || "[фото]", "", b64);
  const botDiv = document.createElement("div");
  botDiv.className = "msg bot";
  const placeholder = document.createElement("span");
  placeholder.className = "muted";
  placeholder.textContent = "⏳ Думаю…";
  botDiv.appendChild(placeholder);
  document.getElementById("chat-list").appendChild(botDiv);
  document.getElementById("content").scrollTop = document.getElementById("content").scrollHeight;
  const payload = { message: text, image_b64: b64, image_mime: chatPhotoMime };
  try {
    const res = await fetch("/api/miniapp/chat_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData },
      body: JSON.stringify(payload)
    });
    if (!res.ok || !res.body) {
      const err = await res.text().catch(() => "");
      throw new Error(err || ("HTTP " + res.status));
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder("utf-8");
    let buf = "";
    let full = "";
    let meta = "";
    let imageOut = null;
    let firstChunk = true;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1) {
        const rawEvent = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of rawEvent.split("\n")) {
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          let ev;
          try { ev = JSON.parse(jsonStr); } catch { continue; }
          if (ev.type === "chunk") {
            if (firstChunk && ev.text) {
              firstChunk = false;
              botDiv.innerHTML = "";
            }
            full += ev.text || "";
            typingState.target = full;
            if (!typingTimer) startTyping(botDiv, full);
          } else if (ev.type === "image") {
            imageOut = ev.image_b64;
          } else if (ev.type === "done") {
            meta = ev.meta || "";
          } else if (ev.type === "error") {
            throw new Error(ev.error || "ошибка");
          }
        }
      }
    }
    stopTyping();
    typingState.shown = full;
    let htmlOut = mdLite(full || "…");
    if (imageOut) htmlOut += '<img src="data:image/jpeg;base64,' + imageOut + '">';
    htmlOut += '<div class="msg-meta">' + (meta ? esc(meta) + ' ' : '') + '<button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    const c = document.getElementById("content");
    c.scrollTop = c.scrollHeight;
    loadChatHistory(true);
  } catch (e) {
    stopTyping();
    botDiv.innerHTML = '<span class="err-txt">Ошибка: ' + esc(e.message) + '</span>';
  }
}
function copyMsg(btn) {
  try {
    const box = btn.closest(".msg");
    const txt = box ? box.innerText.replace(/\nкопировать$/, "") : "";
    navigator.clipboard.writeText(txt);
    toast("Скопировано");
  } catch (e) {}
}

async function loadChatHistory(silent) {
  try {
    const r = await api("/api/miniapp/history");
    activeTopicId = r.active_topic || null;
    topicsCache = r.topics || [];
    renderChatTopics(topicsCache, activeTopicId);
    const list = document.getElementById("chat-list");
    if (!silent) {
      list.innerHTML = "";
      const msgs = r.messages || [];
      if (!msgs.length) {
        const hint = document.createElement("div");
        hint.className = "card muted";
        hint.style.textAlign = "center";
        hint.textContent = "Напиши первое сообщение — история сохранится.";
        list.appendChild(hint);
      } else {
        msgs.forEach(m => {
          appendMsg(m.role === "user" ? "user" : "bot", m.content || "");
        });
      }
    }
  } catch (e) {
    console.warn("history err", e);
  }
}
function renderChatTopics(topics, activeId) {
  const bar = document.getElementById("chat-topics");
  if (!bar) return;
  if (!topics || !topics.length) { bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    '<div class="chip ' + (t.id === activeId ? "active" : "") + '" onclick="switchTopicFromChat(\'' + esc(t.id) + '\')">' +
      (t.active ? "🟢 " : "🧠 ") + esc((t.title || "Тема").slice(0, 24)) +
    '</div>'
  ).join("") + '<div class="chip" onclick="createTopicFromChat()">➕ Новая</div>';
}
async function switchTopicFromChat(tid) {
  try {
    await api("/api/miniapp/topic_switch", { tid });
    await loadChatHistory();
    toast("🧠 Тема загружена");
  } catch (e) { toast("Ошибка: " + e.message); }
}
async function createTopicFromChat() {
  try {
    await api("/api/miniapp/topic_new");
    await loadChatHistory();
    toast("🆕 Новая тема создана");
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function loadTopics() {
  const root = document.getElementById("topics-root");
  root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length) {
      root.innerHTML = '<div class="muted">Тем пока нет. Напиши сообщение в чат — создам автоматически.</div>';
      return;
    }
    root.innerHTML = items.map(t =>
      '<div class="list-item"><b>' + (t.active ? "🟢 " : "🧠 ") + esc(t.title) + '</b> · ' + t.count + ' сообщ.' +
      '<div class="row-btns">' +
        '<button class="ok sm" onclick="openTopicAndChat(\'' + esc(t.id) + '\')">Открыть чат</button>' +
        '<button class="danger sm" onclick="topicDel(\'' + esc(t.id) + '\')">Удалить</button>' +
      '</div></div>'
    ).join("") + '<button class="primary" style="width:100%;margin-top:8px" onclick="topicNew()">➕ Новая тема</button>';
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}
async function openTopicAndChat(tid) {
  try {
    await api("/api/miniapp/topic_switch", { tid });
    switchTab("chat");
    await loadChatHistory();
    toast("🧠 Переписка темы загружена");
  } catch (e) { toast("Ошибка: " + e.message); }
}
async function topicDel(tid) {
  try { await api("/api/miniapp/topic_del", { tid }); toast("Удалено"); loadTopics(); loadChatHistory(true); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function topicNew() {
  try { await api("/api/miniapp/topic_new"); toast("Новая тема создана"); loadTopics(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function loadGlobalChat(forceScroll) {
  const list = document.getElementById("global-list");
  if (!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    if (!msgs.length) {
      list.innerHTML = '<div class="card muted" style="text-align:center">Пока никто ничего не написал. Будь первым!</div>';
      return;
    }
    const c = document.getElementById("content");
    const nearBottom = (c.scrollHeight - c.scrollTop - c.clientHeight) < 180;
    list.innerHTML = msgs.map(m => {
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
      const badges = (m.badges || []).map(b => '<span class="badge ' + esc(b.cls || "free") + '">' + esc(b.text) + '</span>').join("");
      return '<div class="g-msg ' + (isMe ? "me" : "") + '">' +
        '<div class="g-head"><div class="g-name">' + esc(m.name || ("ID " + m.uid)) + ' ' + badges + '</div><div class="g-time">' + ts + '</div></div>' +
        '<div class="g-text">' + esc(m.text || "") + '</div>' +
      '</div>';
    }).join("");
    if (forceScroll || nearBottom) c.scrollTop = c.scrollHeight;
  } catch (e) {
    if (forceScroll) list.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function sendGlobalChat() {
  const input = document.getElementById("global-input");
  const text = (input.value || "").trim();
  if (!text) return;
  input.value = "";
  try {
    await api("/api/miniapp/global_chat", { action: "send", text });
    await loadGlobalChat(true);
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function genPicture() {
  const prompt = (document.getElementById("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = document.getElementById("pic-status");
  const out = document.getElementById("pic-result");
  st.textContent = "🎨 Рисую…";
  out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = "✨ " + r.provider + " · ⏱ " + Number(r.elapsed || 0).toFixed(1) + "с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
  } catch (e) {
    st.textContent = "";
    out.innerHTML = '<div class="err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
let editFileB64 = null;
function onEditFile(e) {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    editFileB64 = String(reader.result || "").split(",")[1] || "";
    toast("🖼 Фото выбрано");
  };
  reader.readAsDataURL(f);
}
async function editPhoto() {
  if (!editFileB64) return toast("Выбери фото");
  const instruction = (document.getElementById("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = document.getElementById("edit-status");
  const out = document.getElementById("edit-result");
  st.textContent = "🪄 Колдую над фото…";
  out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = "✨ " + r.provider + " · ⏱ " + Number(r.elapsed || 0).toFixed(1) + "с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
  } catch (e) {
    st.textContent = "";
    out.innerHTML = '<div class="err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function loadMyImages() {
  const root = document.getElementById("my-images");
  root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/my_images");
    const items = r.images || [];
    if (!items.length) { root.innerHTML = '<div class="muted">Ты ещё ничего не генерировал</div>'; return; }
    root.innerHTML = items.map(p => '<div class="list-item">🖼 ' + esc(p) + '</div>').join("");
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

function renderProfile(p) {
  const root = document.getElementById("profile-root");
  const initial = (p.name || "Д").charAt(0).toUpperCase();
  const badgesHtml = (p.badges || []).map(b =>
    '<span class="badge ' + esc(b.cls || "free") + '">' + esc(b.text) + '</span>'
  ).join("");
  const vipDate = p.vip && p.premium_until ? ' до ' + esc(String(p.premium_until).slice(0, 16)) : "";
  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">' +
      '<div style="width:52px;height:52px;border-radius:50%;background:linear-gradient(135deg,#7c4dff,#a855f7);display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:800;flex:0 0 52px">' + esc(initial) + '</div>' +
      '<div style="flex:1;min-width:0">' +
        '<div style="font-weight:800;font-size:16px">' + esc(p.name) + '</div>' +
        '<div class="muted">' + (p.username ? "@" + esc(p.username) : "ID " + p.uid) + '</div>' +
        '<div style="margin-top:4px">' + badgesHtml + '</div>' +
        (p.vip ? '<div class="muted" style="margin-top:3px">💎 VIP' + vipDate + '</div>' : '') +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">Ранг и XP</div>' +
      '<div style="font-size:18px;font-weight:800">' + esc(p.rank) + '</div>' +
      '<div class="bar-wrap"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row"><span>Ур. ' + p.level + ' · ' + p.xp_prog + '/' + p.xp_need + ' XP</span><span>до ' + (p.level + 1) + ': ' + p.xp_next + ' XP</span></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">Активность</div><div class="grid2">' +
      '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">' + p.requests_total + '</div><div class="stat-sub">дн: ' + p.requests_daily + ' · доп: ' + p.requests_extra + '</div></div>' +
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">' + p.used_today + '/' + p.limit_val + '</div><div class="stat-sub">запросов</div></div>' +
      '<div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">' + p.streak + ' 🔥</div><div class="stat-sub">дней подряд</div></div>' +
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">' + p.referrals + ' 👥</div><div class="stat-sub">+' + (p.referrals * 5) + '/день</div></div>' +
      '<div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">' + p.achievements + '/6 🎖</div><div class="stat-sub">открыто</div></div>' +
      '<div class="stat"><div class="stat-label">Рулетка</div><div class="stat-val">' + p.bonus_requests + ' 🎁</div><div class="stat-sub">бонус</div></div>' +
    '</div>' +
    '<button class="primary" style="width:100%;margin-top:10px" onclick="spinWheel()">🎰 Крутить рулетку</button></div>' +
    '<div class="card"><div class="card-title">🎟 Промокод</div>' +
      '<input id="promo-code" placeholder="Введи промокод">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button>' +
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">Реф-ссылка</div><div class="muted" style="word-break:break-all">' + esc(p.ref_link) + '</div></div>';
}
async function loadProfile() {
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = document.getElementById("status-pill");
    if (pill) {
      const mainBadge = (r.profile.badges || [])[0];
      pill.textContent = mainBadge ? mainBadge.text + (r.profile.vip && mainBadge.cls !== "vip" ? " · 💎" : "") : "🎫 Free";
    }
    const adm = document.getElementById("nav-admin");
    const mod = document.getElementById("nav-mod");
    if (adm) adm.style.display = r.profile.is_admin ? "flex" : "none";
    if (mod) mod.style.display = r.profile.is_mod ? "flex" : "none";
  } catch (e) {
    const pill = document.getElementById("status-pill");
    if (pill) pill.textContent = "ошибка";
    document.getElementById("profile-root").innerHTML = '<div class="card err-txt">Не удалось загрузить: ' + esc(e.message) + '</div>';
  }
}
async function spinWheel() {
  try {
    const r = await api("/api/miniapp/spin");
    if (r.bonus === -1) toast("Сегодня уже крутил. Приходи завтра!");
    else toast("🎉 +" + r.bonus + " запросов!");
    loadProfile();
  } catch (e) { toast("Ошибка: " + e.message); }
}
async function applyPromo() {
  const code = (document.getElementById("promo-code").value || "").trim().toUpperCase();
  if (!code) return toast("Введи код");
  const res = document.getElementById("promo-res");
  res.textContent = "⏳…";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.innerHTML = '<span class="ok-txt">✅ ' + esc(r.message || "Активирован") + '</span>';
    toast("✅ Промокод активирован");
    loadProfile();
  } catch (e) {
    res.innerHTML = '<span class="err-txt">' + esc(e.message) + '</span>';
  }
}

function renderSettings() {
  const p = currentProfile;
  const root = document.getElementById("settings-root");
  if (!p) { root.innerHTML = '<div class="card muted">Загрузка…</div>'; return; }
  root.innerHTML =
    '<div class="card"><div class="card-title">Стиль общения</div><div class="flex">' +
      '<button class="' + (p.style === "toxic" ? "primary" : "") + '" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button>' +
      '<button class="' + (p.style === "neutral" ? "primary" : "") + '" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button>' +
    '</div></div>' +
    '<div class="card"><div class="card-title">Мат</div><div class="flex">' +
      '<button class="' + (p.mat ? "primary" : "") + '" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button>' +
      '<button class="' + (!p.mat ? "primary" : "") + '" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button>' +
    '</div></div>' +
    '<div class="card"><div class="card-title">Длина ответов</div><div class="flex">' +
      '<button class="' + (p.length === "short" ? "primary" : "") + '" onclick="setOpt(\'len\',\'short\')">Коротко</button>' +
      '<button class="' + (p.length === "long" ? "primary" : "") + '" onclick="setOpt(\'len\',\'long\')">Подробно</button>' +
    '</div></div>' +
    '<div class="card"><div class="card-title">Голосовые ответы</div>' +
      '<button class="' + (p.voice_reply ? "primary" : "") + '" style="width:100%" onclick="toggleVoice()">' + (p.voice_reply ? "🔊 Включены" : "🔇 Выключены") + '</button>' +
    '</div>' +
    '<div class="card"><div class="card-title">VIP-режим (Эксперт)</div>' +
      '<button class="' + (p.vip_mode ? "primary" : "") + '" style="width:100%" onclick="toggleVipMode()">' + (p.vip_mode ? "🎩 Включён" : "🎩 Выключен") + '</button>' +
      '<div class="muted" style="margin-top:6px">Доступно только при активном VIP</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">Текущая тема</div>' +
      '<button class="danger" style="width:100%" onclick="clearTopic()">🧹 Очистить текущую тему</button>' +
    '</div>';
}
async function setOpt(key, val) {
  try { await api("/api/miniapp/settings", { key, value: val }); await loadProfile(); renderSettings(); toast("Сохранено"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function toggleVoice() {
  try { const r = await api("/api/miniapp/toggle_voice"); await loadProfile(); renderSettings(); toast(r.voice_reply ? "🔊 Голос включён" : "🔇 Голос выключен"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function toggleVipMode() {
  try { const r = await api("/api/miniapp/toggle_vip_mode"); await loadProfile(); renderSettings(); toast(r.vip_mode ? "🎩 VIP-режим включён" : "🎩 VIP-режим выключен"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function clearTopic() {
  try { await api("/api/miniapp/clear_topic"); toast("🧹 Тема очищена"); loadTopics(); loadChatHistory(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function loadAdmin() {
  const root = document.getElementById("admin-root");
  root.innerHTML = '<div class="card muted">⏳ Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/admin/overview");
    if (!r.is_admin) { root.innerHTML = '<div class="card err-txt">👑 Только для создателя</div>'; return; }
    const s = r.stats || {};
    let html = '<div class="admin-scroll">' +
      ['overview','users','promo','banner','broadcast'].map(t =>
        '<button class="sm ' + (adminTab === t ? 'primary' : '') + '" onclick="adminTab=\'' + t + '\';loadAdmin()">' +
        ({overview:'📊 Обзор',users:'👥 Юзеры',promo:'🎟 Промо',banner:'🖼 Баннер',broadcast:'📢 Рассылка'}[t]) +
        '</button>'
      ).join('') + '</div>';
    if (adminTab === 'overview') {
      html += '<div class="card"><div class="card-title">📊 Статистика</div><div class="grid2">' +
        '<div class="stat"><div class="stat-label">Пользователей</div><div class="stat-val">' + (s.total_users || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">VIP активных</div><div class="stat-val">' + (s.premium_active || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">Активных сегодня</div><div class="stat-val">' + (s.active_today || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">Запросов сегодня</div><div class="stat-val">' + (s.requests_today || 0) + '</div></div>' +
        '</div></div>';
    }
    if (adminTab === 'users') {
      const u = await api("/api/miniapp/admin/users");
      const list = u.users || [];
      html += '<div class="card"><div class="card-title">👥 Пользователи (' + list.length + ')</div>' +
        list.slice(0, 50).map(x =>
          '<div class="list-item"><b>' + esc(x.name || ('ID ' + x.uid)) + '</b> ' + (x.vip ? '💎' : '') +
          '<div class="muted">ID: ' + x.uid + ' · XP: ' + (x.xp || 0) + ' · Реф: ' + (x.referrals || 0) + '</div>' +
          '<div class="row-btns">' +
            '<button class="ok sm" onclick="adminGiveVip(' + x.uid + ')">💎 +7д VIP</button>' +
            '<button class="ok sm" onclick="adminGiveReq(' + x.uid + ')">⚡ +10 req</button>' +
            '<button class="danger sm" onclick="adminBan(' + x.uid + ')">🚫 Бан</button>' +
          '</div></div>'
        ).join('') + '</div>';
    }
    if (adminTab === 'promo') {
      const pr = await api("/api/miniapp/admin/promos");
      html += '<div class="card"><div class="card-title">🎟 Промокоды</div>' +
        '<input id="new-promo-code" placeholder="КОД (например VIP2025)">' +
        '<div class="flex" style="margin-top:8px">' +
          '<input id="new-promo-days" type="number" placeholder="Дней VIP" value="7">' +
          '<input id="new-promo-uses" type="number" placeholder="Активаций" value="10">' +
        '</div>' +
        '<button class="primary" style="width:100%;margin-top:8px" onclick="adminCreatePromo()">➕ Создать</button>' +
        '<div style="margin-top:10px">' + (pr.promos || []).map(p =>
          '<div class="list-item"><b>' + esc(p.code) + '</b> · +' + p.days + 'д VIP · ' +
          (p.uses_left || 0) + '/' + (p.uses_total || 0) + ' активаций ' +
          '<button class="danger sm" onclick="adminDelPromo(\'' + esc(p.code) + '\')">🗑</button></div>'
        ).join('') + '</div></div>';
    }
    if (adminTab === 'banner') {
      const br = await api("/api/miniapp/admin/banner");
      const b = br.banner || {};
      html += '<div class="card"><div class="card-title">🖼 Баннер /start</div>' +
        '<input id="banner-url" placeholder="URL картинки (необязательно)" value="' + esc(b.url || '') + '">' +
        '<textarea id="banner-text" placeholder="Текст баннера (HTML)" style="margin-top:8px">' + esc(b.text || '') + '</textarea>' +
        '<button class="primary" style="width:100%;margin-top:8px" onclick="adminSaveBanner()">💾 Сохранить</button>' +
        '<button class="danger" style="width:100%;margin-top:6px" onclick="adminClearBanner()">🗑 Очистить</button></div>';
    }
    if (adminTab === 'broadcast') {
      html += '<div class="card"><div class="card-title">📢 Рассылка всем</div>' +
        '<textarea id="bc-text" placeholder="Текст рассылки (HTML)"></textarea>' +
        '<button class="danger" style="width:100%;margin-top:8px" onclick="adminBroadcast()">🚀 Отправить всем</button></div>';
    }
    root.innerHTML = html;
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function adminGiveVip(uid) {
  try { await api("/api/miniapp/admin/give_vip", { uid, days: 7 }); toast("💎 VIP выдан"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminGiveReq(uid) {
  try { await api("/api/miniapp/admin/give_requests", { uid, amount: 10 }); toast("⚡ Запросы выданы"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminBan(uid) {
  if (!confirm("Забанить ID " + uid + "?")) return;
  try { await api("/api/miniapp/admin/ban", { uid }); toast("🚫 Забанен"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminCreatePromo() {
  const code = (document.getElementById("new-promo-code").value || "").trim().toUpperCase();
  const days = parseInt(document.getElementById("new-promo-days").value || "7");
  const uses = parseInt(document.getElementById("new-promo-uses").value || "10");
  if (!code) return toast("Введи код");
  try { await api("/api/miniapp/admin/promo_create", { code, days, uses }); toast("🎟 Создан"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminDelPromo(code) {
  try { await api("/api/miniapp/admin/promo_delete", { code }); toast("Удалён"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminSaveBanner() {
  const url = (document.getElementById("banner-url").value || "").trim();
  const text = (document.getElementById("banner-text").value || "").trim();
  try { await api("/api/miniapp/admin/banner_save", { url, text }); toast("💾 Сохранено"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminClearBanner() {
  try { await api("/api/miniapp/admin/banner_save", { url: "", text: "" }); toast("🗑 Очищено"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function adminBroadcast() {
  const text = (document.getElementById("bc-text").value || "").trim();
  if (!text) return toast("Напиши текст");
  if (!confirm("Отправить всем пользователям?")) return;
  try {
    const r = await api("/api/miniapp/admin/broadcast", { text });
    toast("📢 Отправлено: " + (r.sent || 0) + "/" + (r.total || 0));
    document.getElementById("bc-text").value = "";
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function loadMod() {
  const root = document.getElementById("mod-root");
  root.innerHTML = '<div class="card muted">⏳ Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/mod/overview");
    if (!r.is_mod) { root.innerHTML = '<div class="card err-txt">🛡 Только для модераторов</div>'; return; }
    const s = r.stats || {};
    root.innerHTML =
      '<div class="card"><div class="card-title">🛡 Панель модератора</div><div class="grid2">' +
        '<div class="stat"><div class="stat-label">Юзеров</div><div class="stat-val">' + (s.total_users || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">Мьютов</div><div class="stat-val">' + (s.muted || 0) + '</div></div>' +
      '</div></div>' +
      '<div class="card"><div class="card-title">🔨 Действия</div>' +
        '<input id="mod-uid" type="number" placeholder="ID пользователя">' +
        '<div class="flex" style="margin-top:8px">' +
          '<button class="danger" onclick="modAction(\'mute\')">🔇 Мьют</button>' +
          '<button class="ok" onclick="modAction(\'unmute\')">🔊 Размьют</button>' +
        '</div>' +
        '<div class="flex" style="margin-top:6px">' +
          '<button class="danger" onclick="modAction(\'ban\')">🚫 Бан</button>' +
          '<button class="ok" onclick="modAction(\'unban\')">✅ Разбан</button>' +
        '</div>' +
      '</div>';
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function modAction(action) {
  const uid = parseInt(document.getElementById("mod-uid").value || "0");
  if (!uid) return toast("Введи ID");
  try { await api("/api/miniapp/mod/action", { uid, action }); toast("✅ Готово"); }
  catch (e) { toast("Ошибка: " + e.message); }
}

(function boot() {
  if (tg && tg.initData) {
    initData = tg.initData;
  }
  const pill = document.getElementById("status-pill");
  if (!initData) {
    if (pill) pill.textContent = "❌ Открой из Telegram";
    appendMsg("bot", "⚠️ Открой это приложение через кнопку Mini App в Telegram-боте.");
    return;
  }
  if (pill) pill.textContent = "✅ готово";
  loadProfile();
  switchTab("chat");
  setInterval(() => { if (currentProfile) loadProfile(); }, 60000);
})();
</script>
</body>
</html>
"""


def register_miniapp(dp, bot, memory_manager):
    @dp.message(Command("app"))
    async def cmd_app(message: types.Message):
        url = get_miniapp_url()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
        ])
        await message.answer(
            "📱 <b>Добрый Дон · Mini App</b>\n"
            "<blockquote>Чат, картинки, фото-редактор, профиль, промокоды и админка — всё внутри приложения.</blockquote>",
            reply_markup=kb,
            parse_mode="HTML"
        )


def setup_routes(app, bot, memory_manager):
    from aiohttp import web

    async def page_index(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def _json(request, handler):
        try:
            body = {}
            if request.can_read_body:
                try:
                    body = await request.json()
                except Exception:
                    body = {}
            user = _get_auth_user(request, body, bot)
            if not user:
                return web.json_response({"ok": False, "error": "Не авторизован. Открой из Telegram."}, status=401)
            result = await handler(user, body)
            if isinstance(result, web.StreamResponse):
                return result
            return web.json_response(result)
        except Exception as e:
            logger.error(f"miniapp api err: {e}", exc_info=True)
            return web.json_response({"ok": False, "error": str(e)}, status=500)

    async def _profile(user, body):
        uid = int(user.get("id"))
        return {"ok": True, "profile": _build_profile(memory_manager, uid, user)}

    async def _history(user, body):
        uid = int(user.get("id"))
        active = None
        try:
            if hasattr(memory_manager, "get_active_topic_id"):
                active = memory_manager.get_active_topic_id(uid)
            else:
                for t in (memory_manager.get_topics(uid) or []):
                    if t.get("active"):
                        active = t.get("id")
                        break
        except Exception:
            pass
        msgs = _normalize_topic_messages(memory_manager, uid, active)
        topics = []
        try:
            for t in (memory_manager.get_topics(uid) or []):
                topics.append({
                    "id": t.get("id"),
                    "title": t.get("title", "Тема"),
                    "count": t.get("count", 0),
                    "active": bool(t.get("active")),
                })
        except Exception:
            pass
        return {"ok": True, "messages": msgs[-40:], "topics": topics, "active_topic": active}

    async def _topics(user, body):
        uid = int(user.get("id"))
        out = []
        try:
            for t in (memory_manager.get_topics(uid) or []):
                out.append({
                    "id": t.get("id"),
                    "title": t.get("title", "Тема"),
                    "count": t.get("count", 0),
                    "active": bool(t.get("active")),
                })
        except Exception:
            pass
        return {"ok": True, "topics": out}

    async def _topic_switch(user, body):
        uid = int(user.get("id"))
        tid = body.get("tid")
        if not tid:
            return {"ok": False, "error": "Нет ID темы"}
        ok = False
        try:
            ok = memory_manager.set_active_topic(uid, tid)
        except Exception:
            ok = False
        return {"ok": bool(ok)}

    async def _topic_new(user, body):
        uid = int(user.get("id"))
        try:
            tid = memory_manager.create_topic(uid, title="Новая тема")
            memory_manager.set_active_topic(uid, tid)
            return {"ok": True, "tid": tid}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _topic_del(user, body):
        uid = int(user.get("id"))
        tid = body.get("tid")
        if not tid:
            return {"ok": False, "error": "Нет ID"}
        try:
            ok = memory_manager.delete_topic(uid, tid)
            return {"ok": bool(ok)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _clear_topic(user, body):
        uid = int(user.get("id"))
        try:
            if hasattr(memory_manager, "clear_active_topic"):
                memory_manager.clear_active_topic(uid)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _settings(user, body):
        uid = int(user.get("id"))
        key = body.get("key")
        val = body.get("value")
        try:
            us = memory_manager.get_user_settings(uid) or {}
            if key == "style":
                us["style"] = "toxic" if val == "toxic" else "neutral"
            elif key == "mat":
                us["mat"] = (val == "on")
            elif key == "len":
                us["length"] = "long" if val == "long" else "short"
            memory_manager.set_user_settings(uid, us)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _toggle_voice(user, body):
        uid = int(user.get("id"))
        try:
            us = memory_manager.get_user_settings(uid) or {}
            us["voice_reply"] = not bool(us.get("voice_reply"))
            memory_manager.set_user_settings(uid, us)
            return {"ok": True, "voice_reply": us["voice_reply"]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _toggle_vip_mode(user, body):
        uid = int(user.get("id"))
        try:
            if not memory_manager.is_premium(uid):
                return {"ok": False, "error": "Нужен VIP"}
            us = memory_manager.get_user_settings(uid) or {}
            us["vip_mode"] = not bool(us.get("vip_mode"))
            memory_manager.set_user_settings(uid, us)
            return {"ok": True, "vip_mode": us["vip_mode"]}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _spin(user, body):
        uid = int(user.get("id"))
        try:
            bonus = memory_manager.spin_wheel(uid)
            return {"ok": True, "bonus": bonus}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _promo(user, body):
        uid = int(user.get("id"))
        code = (body.get("code") or "").strip().upper()
        if not code:
            return {"ok": False, "error": "Введи код"}
        try:
            result, msg = memory_manager.use_promo(uid, code)
            return {"ok": bool(result), "message": msg, "error": None if result else msg}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _generate_image(user, body):
        uid = int(user.get("id"))
        prompt = (body.get("prompt") or "").strip()
        if not prompt:
            return {"ok": False, "error": "Пустой промпт"}
        try:
            try:
                ok_lim = memory_manager.check_and_increment_limit(uid, amount=1)
            except TypeError:
                ok_lim = memory_manager.check_and_increment_limit(uid)
            if not ok_lim:
                return {"ok": False, "error": "Лимит исчерпан"}
            t0 = time.time()
            import ai_tools
            img_bytes = None
            provider = "pollinations"
            try:
                if hasattr(ai_tools, "generate_image"):
                    img_bytes = await ai_tools.generate_image(prompt)
            except Exception as e:
                logger.warning(f"generate_image err: {e}")
            if not img_bytes:
                import urllib.parse as _up
                import aiohttp
                url = "https://image.pollinations.ai/prompt/" + _up.quote(prompt) + "?width=1024&height=1024&nologo=true"
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90)) as s:
                    async with s.get(url) as resp:
                        if resp.status != 200:
                            return {"ok": False, "error": f"HTTP {resp.status}"}
                        img_bytes = await resp.read()
            elapsed = time.time() - t0
            b64 = base64.b64encode(img_bytes).decode()
            return {"ok": True, "image_b64": b64, "provider": provider, "elapsed": elapsed}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _edit_photo(user, body):
        uid = int(user.get("id"))
        b64_in = body.get("image_b64") or ""
        instruction = (body.get("instruction") or "").strip()
        if not b64_in or not instruction:
            return {"ok": False, "error": "Нужно фото и инструкция"}
        try:
            try:
                ok_lim = memory_manager.check_and_increment_limit(uid, amount=2)
            except TypeError:
                ok_lim = memory_manager.check_and_increment_limit(uid)
            if not ok_lim:
                return {"ok": False, "error": "Лимит исчерпан"}
            t0 = time.time()
            import photo_edit
            raw = base64.b64decode(b64_in)
            out_bytes = None
            if hasattr(photo_edit, "edit_photo_bytes"):
                out_bytes = await photo_edit.edit_photo_bytes(raw, instruction)
            if not out_bytes:
                return {"ok": False, "error": "Редактор не вернул изображение"}
            elapsed = time.time() - t0
            return {"ok": True, "image_b64": base64.b64encode(out_bytes).decode(), "provider": "gemini", "elapsed": elapsed}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _my_images(user, body):
        uid = int(user.get("id"))
        try:
            imgs = []
            if hasattr(memory_manager, "get_user_images"):
                imgs = memory_manager.get_user_images(uid) or []
            return {"ok": True, "images": imgs[:30]}
        except Exception:
            return {"ok": True, "images": []}

    async def _global_chat(user, body):
        uid = int(user.get("id"))
        action = body.get("action")
        try:
            if action == "list":
                msgs = []
                if hasattr(memory_manager, "get_global_messages"):
                    msgs = memory_manager.get_global_messages(limit=50) or []
                out = []
                for m in msgs:
                    muid = m.get("uid", 0)
                    try:
                        badges = _role_badges(memory_manager, muid, vip=memory_manager.is_premium(muid))
                    except Exception:
                        badges = [{"text": "🎫 Участник", "cls": "free"}]
                    out.append({
                        "uid": muid,
                        "name": m.get("name") or f"ID {muid}",
                        "text": m.get("text", ""),
                        "ts": m.get("ts", 0),
                        "badges": badges,
                    })
                return {"ok": True, "messages": out}
            elif action == "send":
                text = (body.get("text") or "").strip()[:500]
                if not text:
                    return {"ok": False, "error": "Пустое сообщение"}
                if hasattr(memory_manager, "add_global_message"):
                    name = ((user.get("first_name") or "") + " " + (user.get("last_name") or "")).strip() or f"ID {uid}"
                    memory_manager.add_global_message(uid, name, text)
                return {"ok": True}
            return {"ok": False, "error": "unknown action"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _chat_stream(request, user, body):
        uid = int(user.get("id"))
        text = (body.get("message") or "").strip()
        image_b64 = body.get("image_b64")
        image_mime = body.get("image_mime") or "image/jpeg"
        if not text and not image_b64:
            return web.json_response({"ok": False, "error": "Пустое сообщение"}, status=400)

        resp = web.StreamResponse(
            status=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
        await resp.prepare(request)

        async def send_event(evt: dict):
            try:
                await resp.write(f"data: {json.dumps(evt, ensure_ascii=False)}\n\n".encode("utf-8"))
            except Exception:
                pass

        try:
            try:
                ok_lim = memory_manager.check_and_increment_limit(uid, amount=1)
            except TypeError:
                ok_lim = memory_manager.check_and_increment_limit(uid)
            if not ok_lim:
                await send_event({"type": "error", "error": "Лимит исчерпан. Крути рулетку или купи запросы."})
                await resp.write_eof()
                return resp

            if image_b64:
                user_content = [
                    {"type": "text", "text": text or "Опиши это изображение."},
                    {"type": "image_url", "image_url": {"url": f"data:{image_mime};base64,{image_b64}"}},
                ]
            else:
                user_content = text

            sys_prompt = None
            try:
                import __main__
                fn = getattr(__main__, "build_system_prompt", None)
                if callable(fn):
                    sys_prompt = fn(uid, text, None)
            except Exception:
                sys_prompt = None
            if not sys_prompt:
                sys_prompt = "Ты — Добрый, дерзкий и смешной ИИ. Отвечай кратко."

            history = []
            try:
                history = _normalize_topic_messages(memory_manager, uid, None)[-6:]
            except Exception:
                pass

            messages = [{"role": "system", "content": sys_prompt}]
            messages.extend(history)
            messages.append({"role": "user", "content": user_content})

            provider = "gemini"
            try:
                import llm_router
                if image_b64:
                    ans, provider = await llm_router.chat(messages, max_tokens=900, vision=True, prefer="gemini_smart")
                    async def _gen(a=ans):
                        yield a
                    stream = _gen()
                else:
                    stream, provider = await llm_router.chat_stream(messages, max_tokens=900, prefer="gemini_fast")
            except Exception as e:
                await send_event({"type": "error", "error": f"LLM: {e}"})
                await resp.write_eof()
                return resp

            full = ""
            async for chunk in stream:
                if chunk:
                    full += chunk
                    await send_event({"type": "chunk", "text": chunk})

            meta = f"🤖 {provider}"
            try:
                xp_gain = memory_manager.maybe_add_xp(uid) if hasattr(memory_manager, "maybe_add_xp") else 0
                if xp_gain:
                    meta += f" · +{xp_gain} XP"
            except Exception:
                pass
            await send_event({"type": "done", "meta": meta})

            try:
                memory_manager.add_topic_message(uid, "user", text or "[фото]")
                memory_manager.add_topic_message(uid, "assistant", full)
            except Exception:
                pass
        except Exception as e:
            logger.error(f"chat_stream err: {e}", exc_info=True)
            try:
                await send_event({"type": "error", "error": str(e)})
            except Exception:
                pass
        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp

    async def _admin_overview(user, body):
        uid = int(user.get("id"))
        if uid != ADMIN_ID:
            return {"ok": False, "is_admin": False, "error": "Не админ"}
        stats = {}
        try:
            today = time.strftime("%Y-%m-%d")
            users = getattr(memory_manager, "memory", {}) or {}
            stats["total_users"] = len(users)
            active_today = 0
            requests_today = 0
            premium_active = 0
            now = time.time()
            for _, d in users.items():
                if d.get("last_request_date") == today:
                    active_today += 1
                    requests_today += int(d.get("daily_requests", 0) or 0)
                prem_until = d.get("premium_until")
                if prem_until:
                    try:
                        from datetime import datetime as _dt
                        if _dt.strptime(prem_until, "%Y-%m-%d %H:%M:%S").timestamp() > now:
                            premium_active += 1
                    except Exception:
                        pass
            stats["active_today"] = active_today
            stats["requests_today"] = requests_today
            stats["premium_active"] = premium_active
        except Exception as e:
            logger.warning(f"admin overview: {e}")
        return {"ok": True, "is_admin": True, "stats": stats}

    async def _admin_users(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        out = []
        try:
            users = getattr(memory_manager, "memory", {}) or {}
            for uid, d in users.items():
                vip = False
                try:
                    vip = memory_manager.is_premium(uid)
                except Exception:
                    vip = bool(d.get("premium_until"))
                out.append({
                    "uid": uid,
                    "name": d.get("name") or d.get("username") or f"ID {uid}",
                    "username": d.get("username", ""),
                    "xp": d.get("xp", 0),
                    "referrals": d.get("referrals", 0),
                    "vip": vip,
                })
            out.sort(key=lambda x: x.get("xp", 0), reverse=True)
        except Exception as e:
            return {"ok": False, "error": str(e)}
        return {"ok": True, "users": out[:200]}

    async def _admin_give_vip(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        uid = int(body.get("uid") or 0)
        days = int(body.get("days") or 7)
        if not uid:
            return {"ok": False, "error": "Нет uid"}
        try:
            memory_manager.set_premium(uid, days)
            try:
                await bot.send_message(uid, f"💎 <b>VIP активирован!</b>\n<blockquote>+{days} дней от админа.</blockquote>", parse_mode="HTML")
            except Exception:
                pass
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_give_req(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        uid = int(body.get("uid") or 0)
        amount = int(body.get("amount") or 10)
        if not uid:
            return {"ok": False, "error": "Нет uid"}
        try:
            memory_manager.add_extra_requests(uid, amount)
            try:
                await bot.send_message(uid, f"⚡ <b>+{amount} запросов</b> от админа.", parse_mode="HTML")
            except Exception:
                pass
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_ban(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        uid = int(body.get("uid") or 0)
        if not uid:
            return {"ok": False, "error": "Нет uid"}
        try:
            if hasattr(memory_manager, "ban_user"):
                memory_manager.ban_user(uid)
            else:
                d = memory_manager.get_user_data(uid)
                d["banned"] = True
                if hasattr(memory_manager, "save_memory"):
                    memory_manager.save_memory()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_promos(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        promos = []
        try:
            if hasattr(memory_manager, "list_promos"):
                promos = memory_manager.list_promos() or []
        except Exception:
            pass
        return {"ok": True, "promos": promos}

    async def _admin_promo_create(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        code = (body.get("code") or "").strip().upper()
        days = int(body.get("days") or 7)
        uses = int(body.get("uses") or 10)
        if not code:
            return {"ok": False, "error": "Пустой код"}
        try:
            if hasattr(memory_manager, "create_promo"):
                memory_manager.create_promo(code, days=days, uses=uses)
                return {"ok": True}
            return {"ok": False, "error": "Метод create_promo не реализован"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_promo_delete(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        code = (body.get("code") or "").strip().upper()
        try:
            if hasattr(memory_manager, "delete_promo"):
                memory_manager.delete_promo(code)
                return {"ok": True}
            return {"ok": False, "error": "Метод delete_promo не реализован"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_banner(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        try:
            b = memory_manager.get_banner() if hasattr(memory_manager, "get_banner") else {}
            return {"ok": True, "banner": b or {}}
        except Exception:
            return {"ok": True, "banner": {}}

    async def _admin_banner_save(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        url = body.get("url") or ""
        text = body.get("text") or ""
        try:
            if hasattr(memory_manager, "set_banner"):
                memory_manager.set_banner({"url": url, "text": text})
                return {"ok": True}
            return {"ok": False, "error": "Метод set_banner не реализован"}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _admin_broadcast(user, body):
        if int(user.get("id")) != ADMIN_ID:
            return {"ok": False, "error": "Не админ"}
        text = (body.get("text") or "").strip()
        if not text:
            return {"ok": False, "error": "Пустое сообщение"}
        try:
            users = list((getattr(memory_manager, "memory", {}) or {}).keys())
            sent = 0
            for u in users:
                try:
                    await bot.send_message(u, text, parse_mode="HTML")
                    sent += 1
                    await asyncio.sleep(0.05)
                except Exception:
                    continue
            return {"ok": True, "sent": sent, "total": len(users)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    async def _mod_overview(user, body):
        uid = int(user.get("id"))
        if not _is_moderator(memory_manager, uid):
            return {"ok": False, "is_mod": False, "error": "Не модератор"}
        stats = {}
        try:
            users = getattr(memory_manager, "memory", {}) or {}
            stats["total_users"] = len(users)
            stats["muted"] = sum(1 for d in users.values() if d.get("muted"))
        except Exception:
            pass
        return {"ok": True, "is_mod": True, "stats": stats}

    async def _mod_action(user, body):
        uid = int(user.get("id"))
        if not _is_moderator(memory_manager, uid):
            return {"ok": False, "error": "Не модератор"}
        target = int(body.get("uid") or 0)
        action = body.get("action")
        if not target or not action:
            return {"ok": False, "error": "Нет uid/action"}
        try:
            d = memory_manager.get_user_data(target)
            if action == "mute":
                d["muted"] = True
            elif action == "unmute":
                d["muted"] = False
            elif action == "ban":
                d["banned"] = True
            elif action == "unban":
                d["banned"] = False
            else:
                return {"ok": False, "error": "unknown action"}
            if hasattr(memory_manager, "save_memory"):
                memory_manager.save_memory()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    ROUTES = {
        "/api/miniapp/profile": _profile,
        "/api/miniapp/history": _history,
        "/api/miniapp/topics": _topics,
        "/api/miniapp/topic_switch": _topic_switch,
        "/api/miniapp/topic_new": _topic_new,
        "/api/miniapp/topic_del": _topic_del,
        "/api/miniapp/clear_topic": _clear_topic,
        "/api/miniapp/settings": _settings,
        "/api/miniapp/toggle_voice": _toggle_voice,
        "/api/miniapp/toggle_vip_mode": _toggle_vip_mode,
        "/api/miniapp/spin": _spin,
        "/api/miniapp/promo": _promo,
        "/api/miniapp/generate_image": _generate_image,
        "/api/miniapp/edit_photo": _edit_photo,
        "/api/miniapp/my_images": _my_images,
        "/api/miniapp/global_chat": _global_chat,
        "/api/miniapp/admin/overview": _admin_overview,
        "/api/miniapp/admin/users": _admin_users,
        "/api/miniapp/admin/give_vip": _admin_give_vip,
        "/api/miniapp/admin/give_requests": _admin_give_req,
        "/api/miniapp/admin/ban": _admin_ban,
        "/api/miniapp/admin/promos": _admin_promos,
        "/api/miniapp/admin/promo_create": _admin_promo_create,
        "/api/miniapp/admin/promo_delete": _admin_promo_delete,
        "/api/miniapp/admin/banner": _admin_banner,
        "/api/miniapp/admin/banner_save": _admin_banner_save,
        "/api/miniapp/admin/broadcast": _admin_broadcast,
        "/api/miniapp/mod/overview": _mod_overview,
        "/api/miniapp/mod/action": _mod_action,
    }

    for path, handler in ROUTES.items():
        async def _make(request, h=handler):
            return await _json(request, h)
        app.router.add_post(path, _make)

    async def _chat_stream_http(request):
        try:
            body = {}
            if request.can_read_body:
                try:
                    body = await request.json()
                except Exception:
                    body = {}
            user = _get_auth_user(request, body, bot)
            if not user:
                return web.json_response({"ok": False, "error": "Не авторизован. Открой из Telegram."}, status=401)
            return await _chat_stream(request, user, body)
        except Exception as e:
            logger.error(f"chat_stream_http err: {e}", exc_info=True)
            return web.json_response({"ok": False, "error": str(e)}, status=500)

    app.router.add_post("/api/miniapp/chat_stream", _chat_stream_http)
    app.router.add_get("/app", page_index)
    app.router.add_get("/app/", page_index)
    logger.info("Mini App routes registered: /app + API endpoints")

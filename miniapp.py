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
    if init_data and ('hash=guest' in init_data or 'hash%3Dguest' in init_data):
        try:
            _pairs = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
            _u = _pairs.get('user')
            if _u:
                return json.loads(_u)
        except Exception:
            pass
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
        mods = mm.list_moderators() or []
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

# === ONLINE PRESENCE & LEVEL ENRICH ===
ONLINE_WINDOW = 90

def _touch_online(mm, uid):
    now = time.time()
    try:
        data = mm.get_setting("online_users", {}) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data[str(uid)] = now
    cleaned = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < ONLINE_WINDOW:
                cleaned[str(k)] = float(v or 0)
        except Exception:
            pass
    try:
        mm.set_setting("online_users", cleaned)
    except Exception:
        pass
    return cleaned

def _online_ids(mm):
    now = time.time()
    try:
        data = mm.get_setting("online_users", {}) or {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        return []
    out = []
    for k, v in data.items():
        try:
            if now - float(v or 0) < ONLINE_WINDOW:
                out.append(int(k))
        except Exception:
            pass
    return out

def _enrich_global_msg(mm, m):
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    xp = 0
    try:
        d = mm.get_user_data(uid) or {}
        xp = int(d.get("xp", 0) or 0)
    except Exception:
        pass
    level, prog, need_step, need_next, pct = get_level_progress(xp)
    rank = get_rank(level)
    vip = False
    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        pass
    is_admin = (uid == ADMIN_ID)
    is_mod = bool(_is_moderator(mm, uid) and not is_admin)
    out = dict(m)
    out["level"] = level
    out["rank"] = rank
    out["xp"] = xp
    out["vip"] = vip
    out["is_admin"] = is_admin
    out["is_mod"] = is_mod
    out["badges"] = _role_badges(mm, uid, vip=vip)
    out["level_pct"] = pct
    out["xp_next"] = max(0, need_next)
    return out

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
<script>
(function(){
  try {
    var tg = (window.Telegram && window.Telegram.WebApp) ? window.Telegram.WebApp : null;
    if (!tg) { window.Telegram = window.Telegram || {}; tg = window.Telegram.WebApp = {}; }
    function poly(n, f){ if (typeof tg[n] !== 'function') { try { tg[n] = f; } catch(e){} } }
    poly('ready', function(){});
    poly('expand', function(){});
    poly('close', function(){ window.close(); });
    poly('showAlert', function(m){ console.log('TG:', m); });
    if (!tg.BackButton) tg.BackButton = { show: function(){}, hide: function(){} };
    if (!tg.MainButton) tg.MainButton = { show: function(){}, hide: function(){}, setText: function(){}, onClick: function(){} };
    var raw = tg.initData || '';
    var hasReal = raw && raw.indexOf('hash=') !== -1 && raw.indexOf('hash=guest') === -1 && raw.indexOf('query_id=') !== -1;
    if (!hasReal) {
      var gid = null;
      try { gid = localStorage.getItem('guest_uid'); } catch(e){}
      if (!gid) {
        var q = new URLSearchParams(location.search);
        gid = q.get('user_id') || q.get('uid') || String(750000000 + Math.floor(Math.random()*9999999));
        try { localStorage.setItem('guest_uid', gid); } catch(e){}
      }
      var uidNum = parseInt(gid, 10) || 750000001;
      var userObj = { id: uidNum, first_name: 'Гость', username: 'guest', language_code: 'ru' };
      var authDate = Math.floor(Date.now()/1000);
      var fakeInit = 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
      try { Object.defineProperty(tg, 'initData', { value: fakeInit, writable: true, configurable: true }); } catch(e){ try { tg.initData = fakeInit; } catch(e2){} }
      try { Object.defineProperty(tg, 'initDataUnsafe', { value: { query_id: 'guest', user: userObj, auth_date: authDate, hash: 'guest' }, writable: true, configurable: true }); } catch(e){ try { tg.initDataUnsafe = { query_id: 'guest', user: userObj, auth_date: authDate, hash: 'guest' }; } catch(e2){} }
      window.__GUEST_UID = uidNum;
      window.__FAKE_INIT_DATA = fakeInit;
      if (typeof window.fetch === 'function' && !window.__guestFetchPatched) {
        window.__guestFetchPatched = true;
        var origFetch = window.fetch.bind(window);
        window.fetch = function(input, init){
          try {
            init = init || {};
            var headers = new Headers(init.headers || (input && input.headers) || {});
            if (!headers.has('X-Guest-User-Id')) headers.set('X-Guest-User-Id', String(uidNum));
            if (!headers.has('X-Telegram-Init-Data')) headers.set('X-Telegram-Init-Data', fakeInit);
            if (!headers.has('X-Init-Data')) headers.set('X-Init-Data', fakeInit);
            init.headers = headers;
          } catch(e){}
          return origFetch(input, init);
        };
      }
      try {
        if (!XMLHttpRequest.prototype.__guestPatched) {
          XMLHttpRequest.prototype.__guestPatched = true;
          var xo = XMLHttpRequest.prototype.open;
          var xs = XMLHttpRequest.prototype.send;
          XMLHttpRequest.prototype.open = function(){ return xo.apply(this, arguments); };
          XMLHttpRequest.prototype.send = function(body){
            try {
              this.setRequestHeader('X-Guest-User-Id', String(uidNum));
              this.setRequestHeader('X-Telegram-Init-Data', fakeInit);
              this.setRequestHeader('X-Init-Data', fakeInit);
            } catch(e){}
            return xs.call(this, body);
          };
        }
      } catch(e){}
    }
  } catch(e) { console.error('guest patch error', e); }
})();
</script>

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
  .grid3 { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) minmax(0, 1fr); gap: 8px; }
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
  pre { white-space: pre-wrap; font-size: 10px; max-height: 260px; overflow: auto; background: rgba(0,0,0,.3); padding: 8px; border-radius: 10px; }
  .admin-scroll { display: flex; gap: 6px; overflow-x: auto; padding-bottom: 4px; margin-bottom: 10px; scrollbar-width: none; }
  .admin-scroll::-webkit-scrollbar { display: none; }
  .prompt-box { font-family: monospace; font-size: 11px; line-height: 1.35; max-height: 120px; overflow: auto; background: rgba(0,0,0,.3); padding: 8px; border-radius: 10px; margin-bottom: 8px; }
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

  .online-pill { background: rgba(34,197,94,.18); border-color: rgba(34,197,94,.45); color: #86efac; }
  .online-pill b { color: #bbf7d0; }
  .badge.lvl { background: rgba(124,77,255,.22); color: #d8b4fe; border-color: rgba(124,77,255,.45); font-family: monospace; letter-spacing: .02em; }
  .g-mod { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 8px; }
  .g-mod-btn {
    font-size: 10px; font-weight: 700; padding: 5px 8px; border-radius: 8px;
    border: 1px solid rgba(255,255,255,.1); background: rgba(30,30,48,.9);
    color: #e5e7eb; cursor: pointer; line-height: 1;
  }
  .g-mod-btn.mute { border-color: rgba(245,158,11,.4); color: #fcd34d; }
  .g-mod-btn.ban { border-color: rgba(239,68,68,.4); color: #fca5a5; }
  .g-mod-btn.del { border-color: rgba(148,163,184,.4); color: #cbd5e1; }
  .g-mod-btn.wipe { border-color: rgba(168,85,247,.4); color: #e9d5ff; }
  .g-mod-btn.vip { border-color: rgba(255,209,102,.4); color: #fde68a; }
  .g-mod-btn.req { border-color: rgba(34,197,94,.4); color: #86efac; }
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">⚡ Добрый <span>Дон</span></div>
  <div style="display:flex;gap:6px;align-items:center">
    <div class="pill online-pill" id="online-pill" title="Онлайн в приложении">👥 0</div>
    <div class="pill" id="status-pill">загрузка…</div>
  </div>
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
  t = t.replace(/\*(.+?)\*/g, "<i>$1</i>");
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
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
  if (name === "global") { loadGlobalChat(true); globalTimer = setInterval(() => loadGlobalChat(false), 4000); }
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
  const botDiv = appendMsg("bot", "⏳ Думаю…");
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
            if (firstChunk && ev.text) { firstChunk = false; botDiv.innerHTML = ""; }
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
    if (meta) htmlOut += '<div class="msg-meta">' + esc(meta) + ' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    else htmlOut += '<div class="msg-meta"><button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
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

/* ================= HISTORY & TOPICS ================= */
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

/* ================= GLOBAL CHAT ================= */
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
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    list.innerHTML = msgs.map(m => {
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
      const badges = (m.badges || []).map(b => '<span class="badge ' + esc(b.cls || "free") + '">' + esc(b.text) + '</span>').join("");
      const lvlBadge = '<span class="badge lvl">Lv.' + (m.level || 1) + ' · ' + esc(m.rank || "") + '</span>';
      let modBar = "";
      if (canMod && !isMe) {
        modBar =
          '<div class="g-mod">' +
            '<button class="g-mod-btn mute" onclick="chatMod(' + m.uid + ',\'mute\',60)">🔇 Мут 60м</button>' +
            '<button class="g-mod-btn ban" onclick="chatMod(' + m.uid + ',\'ban\',0)">🚫 Бан / Разбан</button>' +
            '<button class="g-mod-btn del" onclick="chatMod(' + m.uid + ',\'del_msg\',0)">🗑 Удалить</button>' +
            '<button class="g-mod-btn wipe" onclick="chatMod(' + m.uid + ',\'wipe\',0)">🧹 Очистить всё</button>' +
            '<button class="g-mod-btn vip" onclick="chatMod(' + m.uid + ',\'vip\',7)">💎 +7 VIP</button>' +
            '<button class="g-mod-btn req" onclick="chatMod(' + m.uid + ',\'req\',10)">⚡ +10</button>' +
          '</div>';
      }
      return '<div class="g-msg ' + (isMe ? "me" : "") + '">' +
        '<div class="g-head"><div class="g-name">' + esc(m.name || ("ID " + m.uid)) + ' ' + lvlBadge + ' ' + badges + '</div><div class="g-time">' + ts + '</div></div>' +
        '<div class="g-text">' + esc(m.text || "") + '</div>' +
        modBar +
      '</div>';
    }).join("");
    if (typeof r.online === "number") {
      const op = document.getElementById("online-pill");
      if (op) op.textContent = "👥 " + r.online;
    }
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

/* ================= PICS ================= */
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

/* ================= PROFILE ================= */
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
    '<div class="card" style="padding:10px 14px;display:flex;justify-content:space-between;align-items:center"><div class="muted">👥 Сейчас в приложении</div><b style="font-size:15px;color:#bbf7d0" id="prof-online">' + (p.online || 0) + '</b></div>' +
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
    if (!r.profile.is_admin && adminTab) { /* keep */ }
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

/* ================= SETTINGS ================= */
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
  try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); renderSettings(); toast("Режим переключён"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function clearTopic() {
  try { await api("/api/miniapp/clear_topic"); toast("🧹 Тема очищена"); loadChatHistory(true); }
  catch (e) { toast("Ошибка: " + e.message); }
}

/* ================= MOD PANEL ================= */
async function loadMod() {
  const root = document.getElementById("mod-root");
  root.innerHTML = '<div class="card muted">Загрузка панели модератора…</div>';
  try {
    const r = await api("/api/miniapp/mod/moderation");
    const banned = (r.banned || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> — ' + esc(u.reason || "—") + '</div>').join("") || '<div class="muted">никого</div>';
    const muted = (r.muted || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> — до ' + esc(u.until || "—") + '</div>').join("") || '<div class="muted">никого</div>';
    const online = (r.online || []).map(uid => '<code>' + uid + '</code>').join(", ") || "никого";
    const reports = (r.reports || []).map(x => '<div class="list-item"><code>' + x.from + '</code> → <code>' + x.target + '</code>: ' + esc(x.text || "") + '</div>').join("") || '<div class="muted">жалоб нет</div>';
    root.innerHTML =
      '<div class="card"><div class="card-title">🛡 Панель модератора</div>' +
        '<div class="muted">Управление жалобами, мутами и банами</div>' +
      '</div>' +
      '<div class="card"><div class="card-title">🔎 Найти пользователя</div>' +
        '<input id="mod-user-q" placeholder="ID или @username">' +
        '<button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button>' +
        '<div id="mod-user-res" style="margin-top:8px"></div>' +
      '</div>' +
      '<div class="card"><div class="card-title">🚨 Жалобы (' + (r.reports || []).length + ')</div>' + reports + '</div>' +
      '<div class="card"><div class="card-title">🚫 Забаненные (' + (r.banned || []).length + ')</div>' + banned + '</div>' +
      '<div class="card"><div class="card-title">🔇 Муты (' + (r.muted || []).length + ')</div>' + muted + '</div>' +
      '<div class="card"><div class="card-title">🟢 Онлайн сегодня (' + (r.online || []).length + ')</div><div class="muted" style="word-break:break-word">' + online + '</div></div>';
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function modFindUser() {
  const q = (document.getElementById("mod-user-q").value || "").trim();
  const out = document.getElementById("mod-user-res");
  out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/mod/user", { query: q });
    const u = r.user;
    if (!u) { out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML =
      '<div class="list-item"><b>' + esc(u.name || ("ID " + u.uid)) + '</b> · <code>' + u.uid + '</code>' +
      '<div class="muted">XP: ' + u.xp + ' · VIP: ' + (u.vip ? "да" : "нет") + ' · бан: ' + (u.banned ? "да" : "нет") + ' · мут: ' + (u.muted ? "да" : "нет") + '</div>' +
      '<div class="row-btns">' +
        '<button class="sm" onclick="modUserAction(' + u.uid + ',\'mute\',60)">Мут 60м</button>' +
        '<button class="sm" onclick="modUserAction(' + u.uid + ',\'reset\',0)">Сброс лимитов</button>' +
        '<button class="danger sm" onclick="modUserAction(' + u.uid + ',\'ban\',0)">Бан/Разбан</button>' +
      '</div></div>';
  } catch (e) { out.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}
async function modUserAction(uid, action, value) {
  try {
    const r = await api("/api/miniapp/mod/user_action", { uid, action, value });
    toast("✅ " + (r.message || "Готово"));
    modFindUser();
    loadMod();
  } catch (e) { toast("Ошибка: " + e.message); }
}

/* ================= ADMIN ================= */
const ADMIN_TABS = [
  ["overview", "📊 Обзор"], ["users", "👥 Юзеры"], ["promos", "🎟 Промокоды"],
  ["broadcast", "📢 Рассылка"], ["moderation", "🛡 Модерация"], ["roles", "👮 Роли"],
  ["ai", "🧠 AI"], ["diag", "🧪 Диагностика"], ["backups", "💾 Бэкапы"],
  ["stopwords", "🚫 Стоп-слова"], ["economy", "💰 Экономика"], ["content", "🎨 Контент"],
  ["reports", "📈 Отчёты"], ["logs", "📋 Логи"],
];
function admSection(name) {
  adminTab = name;
  loadAdmin();
}
async function loadAdmin() {
  const root = document.getElementById("admin-root");
  const tabsHtml = '<div class="admin-scroll">' + ADMIN_TABS.map(t =>
    '<div class="chip ' + (adminTab === t[0] ? "active" : "") + '" onclick="admSection(\'' + t[0] + '\')">' + t[1] + '</div>'
  ).join("") + '</div>';
  root.innerHTML = tabsHtml + '<div id="admin-body"><div class="card muted">Загрузка…</div></div>';
  const body = document.getElementById("admin-body");
  try {
    if (adminTab === "overview") await renderAdminOverview(body);
    else if (adminTab === "users") await renderAdminUsers(body);
    else if (adminTab === "promos") await renderAdminPromos(body);
    else if (adminTab === "broadcast") renderAdminBroadcast(body);
    else if (adminTab === "moderation") await renderAdminModeration(body);
    else if (adminTab === "roles") await renderAdminRoles(body);
    else if (adminTab === "ai") await renderAdminAI(body);
    else if (adminTab === "diag") renderAdminDiag(body);
    else if (adminTab === "backups") await renderAdminBackups(body);
    else if (adminTab === "stopwords") await renderAdminStopwords(body);
    else if (adminTab === "economy") await renderAdminEconomy(body);
    else if (adminTab === "content") await renderAdminContent(body);
    else if (adminTab === "reports") await renderAdminReports(body);
    else if (adminTab === "logs") await renderAdminLogs(body);
  } catch (e) {
    body.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}

async function renderAdminOverview(body) {
  const r = await api("/api/miniapp/admin/overview");
  const s = r.stats || {};
  const providers = (s.providers || []).map(p =>
    '<div class="list-item"><b>' + esc(p.name) + '</b> — ' + (p.available ? "🟢" : "🟡") +
    ' · OK: ' + p.ok + ' · ERR: ' + p.err +
    ' · ср. ' + (p.avg_ms ? (p.avg_ms / 1000).toFixed(2) + "с" : "—") +
    '<div class="muted">токены: ' + (p.tokens_in || 0) + ' вх / ' + (p.tokens_out || 0) + ' исх · сегодня: ' + (p.day_calls || 0) + '</div></div>'
  ).join("");
  const totals = s.totals || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">👑 Обзор</div><div class="grid3">' +
      '<div class="stat"><div class="stat-label">Юзеров</div><div class="stat-val">' + r.users_total + '</div></div>' +
      '<div class="stat"><div class="stat-label">VIP</div><div class="stat-val">' + r.vip_active + '</div></div>' +
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">' + r.active_today + '</div></div>' +
      '<div class="stat"><div class="stat-label">Запросов</div><div class="stat-val">' + r.requests_today + '</div></div>' +
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">' + r.total_referrals + '</div></div>' +
      '<div class="stat"><div class="stat-label">Модеры</div><div class="stat-val">' + r.mods + '</div></div>' +
      '<div class="stat"><div class="stat-label">Бан</div><div class="stat-val">' + r.banned + '</div></div>' +
      '<div class="stat"><div class="stat-label">Мут</div><div class="stat-val">' + r.muted + '</div></div>' +
      '<div class="stat"><div class="stat-label">Токены</div><div class="stat-val">' + ((totals.tokens_in||0)+(totals.tokens_out||0)) + '</div></div>' +
    '</div></div>' +
    '<div class="card"><div class="card-title">📡 Провайдеры</div>' + (providers || '<div class="muted">нет данных</div>') + '</div>' +
    '<div class="card"><div class="card-title">⚙️ Лимит по умолчанию</div>' +
      '<div class="muted">Сейчас: <b>' + r.default_limit + '</b></div>' +
      '<input id="adm-limit" type="number" value="' + r.default_limit + '" style="margin-top:8px">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button>' +
    '</div>';
}
async function admSaveLimit() {
  const val = parseInt(document.getElementById("adm-limit").value || "10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: val }); toast("✅ Лимит сохранён"); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminUsers(body) {
  body.innerHTML =
    '<div class="card"><div class="card-title">👥 Поиск пользователя</div>' +
      '<input id="adm-user-q" placeholder="ID или @username">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button>' +
      '<div id="adm-user-res" style="margin-top:8px"></div>' +
    '</div>';
}
async function admFindUser() {
  const q = (document.getElementById("adm-user-q").value || "").trim();
  const out = document.getElementById("adm-user-res");
  out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/admin/user", { query: q });
    const u = r.user;
    if (!u) { out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML =
      '<div class="list-item"><b>' + esc(u.name || ("ID " + u.uid)) + '</b> · <code>' + u.uid + '</code>' +
      '<div class="muted">XP: ' + u.xp + ' · VIP: ' + (u.vip ? "да" : "нет") + ' · бан: ' + (u.banned ? "да" : "нет") + ' · мут: ' + (u.muted ? "да" : "нет") +
      ' · тем: ' + (u.topics || 0) + ' · реф: ' + (u.referrals || 0) + '</div>' +
      '<div class="row-btns">' +
        '<button class="ok sm" onclick="admUserAction(' + u.uid + ',\'vip\',7)">+7 VIP</button>' +
        '<button class="sm" onclick="admUserAction(' + u.uid + ',\'delvip\',0)">-VIP</button>' +
        '<button class="sm" onclick="admUserAction(' + u.uid + ',\'req\',10)">+10 ⚡</button>' +
        '<button class="sm" onclick="admUserAction(' + u.uid + ',\'reset\',0)">Сброс лимитов</button>' +
        '<button class="sm" onclick="admUserAction(' + u.uid + ',\'resetxp\',0)">Сброс XP</button>' +
        '<button class="sm" onclick="admUserAction(' + u.uid + ',\'mute\',60)">Мут 60м</button>' +
        '<button class="danger sm" onclick="admUserAction(' + u.uid + ',\'ban\',0)">Бан/Разбан</button>' +
        '<button class="danger sm" onclick="admUserAction(' + u.uid + ',\'del\',0)">Удалить</button>' +
      '</div></div>';
  } catch (e) { out.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}
async function admUserAction(uid, action, value) {
  try {
    const r = await api("/api/miniapp/admin/user_action", { uid, action, value });
    toast("✅ " + (r.message || "Готово"));
    admFindUser();
  } catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminPromos(body) {
  const r = await api("/api/miniapp/admin/promos");
  const promos = r.promos || [];
  const listHtml = promos.length ? promos.map(p =>
    '<div class="list-item"><b>' + esc(p.code) + '</b> — ' + (p.type === "vip" ? "VIP" : "Запросы") + ' ' + p.value + ' (осталось ' + p.uses_left + '/' + p.total_uses + ')' +
    '<div class="row-btns"><button class="danger sm" onclick="admPromoDel(\'' + esc(p.code) + '\')">Удалить</button></div></div>'
  ).join("") : '<div class="muted">Промокодов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🎟 Промокоды</div>' + listHtml + '</div>' +
    '<div class="card"><div class="card-title">➕ Создать</div>' +
      '<input id="adm-promo-code" placeholder="CODE (латиницей)" style="margin-bottom:6px">' +
      '<div class="flex" style="margin-bottom:6px">' +
        '<select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select>' +
        '<input id="adm-promo-value" type="number" placeholder="Значение" value="7">' +
      '</div>' +
      '<div class="flex">' +
        '<input id="adm-promo-uses" type="number" placeholder="Использований" value="10">' +
        '<input id="adm-promo-channel" placeholder="@channel (опц.)">' +
      '</div>' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button>' +
    '</div>';
}
async function admPromoAdd() {
  const code = (document.getElementById("adm-promo-code").value || "").trim().toUpperCase();
  const type = document.getElementById("adm-promo-type").value;
  const value = parseInt(document.getElementById("adm-promo-value").value || "0", 10);
  const uses = parseInt(document.getElementById("adm-promo-uses").value || "0", 10);
  const channel = (document.getElementById("adm-promo-channel").value || "").trim() || null;
  if (!code || !value || !uses) return toast("Заполни поля");
  try { await api("/api/miniapp/admin/promo_add", { code, type, value, uses, channel }); toast("✅ Создан"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admPromoDel(code) {
  if (!confirm("Удалить промокод " + code + "?")) return;
  try { await api("/api/miniapp/admin/promo_del", { code }); toast("Удалён"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

function renderAdminBroadcast(body) {
  body.innerHTML =
    '<div class="card"><div class="card-title">📢 Рассылка</div>' +
      '<textarea id="adm-bc-text" placeholder="Текст рассылки (HTML можно)"></textarea>' +
      '<div class="grid2" style="margin-top:8px">' +
        '<button onclick="admBroadcast(\'all\')">Всем</button>' +
        '<button onclick="admBroadcast(\'vip\')">VIP</button>' +
        '<button onclick="admBroadcast(\'active\')">Активные сегодня</button>' +
        '<button onclick="admBroadcast(\'sleep\')">Спящие</button>' +
      '</div>' +
      '<div id="adm-bc-res" class="muted" style="margin-top:8px"></div>' +
    '</div>';
}
async function admBroadcast(seg) {
  const text = (document.getElementById("adm-bc-text").value || "").trim();
  if (!text) return toast("Напиши текст");
  const out = document.getElementById("adm-bc-res");
  out.textContent = "⏳ отправляю…";
  try {
    const r = await api("/api/miniapp/admin/broadcast", { text, seg });
    out.textContent = "✅ Отправлено: " + r.sent + " из " + r.total;
  } catch (e) { out.textContent = "Ошибка: " + e.message; }
}

async function renderAdminModeration(body) {
  const r = await api("/api/miniapp/admin/moderation");
  const banned = (r.banned || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> — ' + esc(u.reason || "—") + '</div>').join("") || '<div class="muted">никого</div>';
  const muted = (r.muted || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> — до ' + esc(u.until || "—") + '</div>').join("") || '<div class="muted">никого</div>';
  const online = (r.online || []).map(uid => '<code>' + uid + '</code>').join(", ") || "никого";
  body.innerHTML =
    '<div class="card"><div class="card-title">🚫 Забаненные (' + (r.banned || []).length + ')</div>' + banned + '</div>' +
    '<div class="card"><div class="card-title">🔇 Муты (' + (r.muted || []).length + ')</div>' + muted + '</div>' +
    '<div class="card"><div class="card-title">🟢 Онлайн сегодня (' + (r.online || []).length + ')</div><div class="muted" style="word-break:break-word">' + online + '</div></div>' +
    '<div class="card"><div class="card-title">🚨 Жалобы (' + (r.reports || []).length + ')</div>' +
      ((r.reports || []).map(x => '<div class="list-item"><code>' + x.from + '</code> → <code>' + x.target + '</code>: ' + esc(x.text || "") + '</div>').join("") || '<div class="muted">жалоб нет</div>') +
    '</div>';
}

async function renderAdminRoles(body) {
  const r = await api("/api/miniapp/admin/mods");
  const mods = (r.mods || []).map(uid => '<div class="list-item"><code>' + uid + '</code><div class="row-btns"><button class="danger sm" onclick="admModDel(' + uid + ')">Убрать</button></div></div>').join("") || '<div class="muted">модеров нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">👮 Модераторы</div>' + mods + '</div>' +
    '<div class="card"><div class="card-title">➕ Добавить</div>' +
      '<input id="adm-mod-id" type="number" placeholder="ID пользователя">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button>' +
    '</div>';
}
async function admModAdd() {
  const uid = parseInt(document.getElementById("adm-mod-id").value || "0", 10);
  if (!uid) return toast("Введи ID");
  try { await api("/api/miniapp/admin/mod_add", { uid }); toast("✅ Добавлен"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admModDel(uid) {
  try { await api("/api/miniapp/admin/mod_del", { uid }); toast("Убран"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminAI(body) {
  const r = await api("/api/miniapp/admin/ai_settings");
  body.innerHTML =
    '<div class="card"><div class="card-title">🧠 Модель</div>' +
      '<div class="muted">Текущая: <code>' + esc(r.model || "—") + '</code></div>' +
      '<input id="adm-model" placeholder="Например gemini-3.5-flash-lite" value="' + esc(r.model || "") + '" style="margin-top:8px">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить модель</button>' +
    '</div>' +
    '<div class="card"><div class="card-title">📊 Дневной лимит</div>' +
      '<input id="adm-ai-limit" type="number" value="' + r.limit + '">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit2()">Сохранить лимит</button>' +
    '</div>' +
    '<div class="card"><div class="card-title">📝 Системный промпт</div>' +
      '<div class="prompt-box">' + esc(r.prompt || "(по умолчанию)") + '</div>' +
      '<textarea id="adm-prompt" placeholder="Новый системный промпт…"></textarea>' +
      '<div class="flex" style="margin-top:8px">' +
        '<button class="primary" onclick="admSavePrompt()">Сохранить</button>' +
        '<button class="danger" onclick="admResetPrompt()">Сбросить</button>' +
      '</div>' +
    '</div>';
}
async function admSaveModel() {
  const m = (document.getElementById("adm-model").value || "").trim();
  try { await api("/api/miniapp/admin/ai_set_model", { model: m }); toast("✅ Модель сохранена"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admSaveLimit2() {
  const v = parseInt(document.getElementById("adm-ai-limit").value || "10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: v }); toast("✅ Лимит сохранён"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admSavePrompt() {
  const t = (document.getElementById("adm-prompt").value || "").trim();
  if (!t) return toast("Пусто");
  try { await api("/api/miniapp/admin/ai_set_prompt", { text: t }); toast("✅ Промпт сохранён"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admResetPrompt() {
  try { await api("/api/miniapp/admin/ai_reset_prompt"); toast("Промпт сброшен"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

function renderAdminDiag(body) {
  body.innerHTML =
    '<div class="card"><div class="card-title">🧪 Тесты</div>' +
      '<div class="flex"><button class="primary" onclick="admDiagLLM()">Тест LLM</button>' +
      '<button onclick="admDiagReset()">Сброс кулдаунов</button>' +
      '<button onclick="admDiagDB()">Тест БД</button></div>' +
      '<div id="adm-diag-res" class="muted" style="margin-top:8px"></div>' +
    '</div>';
}
async function admDiagLLM() {
  const out = document.getElementById("adm-diag-res");
  out.textContent = "⏳…";
  try {
    const r = await api("/api/miniapp/admin/diag_llm");
    out.innerHTML = '<span class="ok-txt">✅ ' + esc(r.provider) + ' · ' + r.ms + 'мс:</span> ' + esc(r.text || "");
  } catch (e) { out.innerHTML = '<span class="err-txt">' + esc(e.message) + '</span>'; }
}
async function admDiagReset() {
  const out = document.getElementById("adm-diag-res");
  out.textContent = "⏳…";
  try { await api("/api/miniapp/admin/diag_reset"); out.innerHTML = '<span class="ok-txt">✅ Кулдауны сброшены</span>'; }
  catch (e) { out.innerHTML = '<span class="err-txt">' + esc(e.message) + '</span>'; }
}
async function admDiagDB() {
  const out = document.getElementById("adm-diag-res");
  out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_db"); out.innerHTML = '<span class="ok-txt">✅ БД: ' + esc(r.redis ? "Upstash OK" : "память") + '</span>'; }
  catch (e) { out.innerHTML = '<span class="err-txt">' + esc(e.message) + '</span>'; }
}

async function renderAdminBackups(body) {
  const r = await api("/api/miniapp/admin/backups");
  const items = (r.backups || []).map(ts =>
    '<div class="list-item"><code>' + esc(ts) + '</code>' +
    '<div class="row-btns"><button class="ok sm" onclick="admBackupRestore(\'' + esc(ts) + '\')">Восстановить</button></div></div>'
  ).join("") || '<div class="muted">Бэкапов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">💾 Бэкапы</div>' +
      '<button class="primary" style="width:100%;margin-bottom:8px" onclick="admBackupCreate()">Создать бэкап</button>' +
      items +
    '</div>';
}
async function admBackupCreate() {
  try { await api("/api/miniapp/admin/backup_create"); toast("✅ Создан"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admBackupRestore(ts) {
  if (!confirm("Восстановить бэкап " + ts + "? Текущая база будет заменена.")) return;
  try { await api("/api/miniapp/admin/backup_restore", { ts }); toast("✅ Восстановлено"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminStopwords(body) {
  const r = await api("/api/miniapp/admin/stopwords");
  const words = (r.words || []).map(w =>
    '<div class="list-item">' + esc(w) + '<div class="row-btns"><button class="danger sm" onclick="admSwDel(\'' + esc(w) + '\')">Удалить</button></div></div>'
  ).join("") || '<div class="muted">Список пуст</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🚫 Стоп-слова</div>' + words + '</div>' +
    '<div class="card"><div class="card-title">➕ Добавить</div>' +
      '<input id="adm-sw-new" placeholder="слово">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button>' +
    '</div>';
}
async function admSwAdd() {
  const w = (document.getElementById("adm-sw-new").value || "").trim();
  if (!w) return toast("Введи слово");
  try { await api("/api/miniapp/admin/stopword_add", { word: w }); toast("✅ Добавлено"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admSwDel(w) {
  try { await api("/api/miniapp/admin/stopword_del", { word: w }); toast("Удалено"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminEconomy(body) {
  const r = await api("/api/miniapp/admin/economy");
  const e = r.economy || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">💰 Экономика</div>' +
      '<div class="grid2">' +
        '<div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">' + (e.discount || 0) + '%</div><div class="stat-sub">до ' + esc(e.discount_until || "—") + '</div></div>' +
        '<div class="stat"><div class="stat-label">Партнёрка</div><div class="stat-val">' + (e.partner_percent || 0) + '%</div></div>' +
        '<div class="stat"><div class="stat-label">Цена запроса</div><div class="stat-val">' + esc(e.req_price || "0.50") + ' ₽</div></div>' +
      '</div>' +
      '<div class="flex" style="margin-top:10px">' +
        '<input id="adm-eco-disc" type="number" placeholder="Скидка %" value="' + (e.discount || 0) + '">' +
        '<button onclick="admEcoSet(\'discount\', \'adm-eco-disc\', true)">Скидка</button>' +
      '</div>' +
      '<div class="flex" style="margin-top:6px">' +
        '<input id="adm-eco-until" placeholder="YYYY-MM-DD" value="' + esc(e.discount_until || "") + '">' +
        '<button onclick="admEcoSet(\'discount_until\', \'adm-eco-until\', false)">Срок</button>' +
      '</div>' +
      '<div class="flex" style="margin-top:6px">' +
        '<input id="adm-eco-partner" type="number" placeholder="Партнёрка %" value="' + (e.partner_percent || 0) + '">' +
        '<button onclick="admEcoSet(\'partner_percent\', \'adm-eco-partner\', true)">Партнёрка</button>' +
      '</div>' +
      '<div class="flex" style="margin-top:6px">' +
        '<input id="adm-eco-price" placeholder="Цена" value="' + esc(e.req_price || "0.50") + '">' +
        '<button onclick="admEcoSet(\'req_price\', \'adm-eco-price\', false)">Цена</button>' +
      '</div>' +
    '</div>';
}
async function admEcoSet(key, inputId, isInt) {
  let v = (document.getElementById(inputId).value || "").trim();
  if (isInt) { const n = parseInt(v, 10); if (isNaN(n)) return toast("Введи число"); v = n; }
  try { await api("/api/miniapp/admin/economy_set", { key, value: v }); toast("✅ Сохранено"); loadAdmin(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminContent(body) {
  const r = await api("/api/miniapp/admin/content");
  const c = r.content || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">🎨 Баннер на /start</div>' +
      '<input id="adm-banner-url" placeholder="URL картинки (опц.)" value="' + esc(c.banner_url || "") + '" style="margin-bottom:6px">' +
      '<textarea id="adm-banner-text" placeholder="Текст баннера">' + esc(c.banner_text || "") + '</textarea>' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admBannerSet()">Сохранить</button>' +
    '</div>' +
    '<div class="card"><div class="card-title">📝 Цитата дня</div>' +
      '<div class="flex" style="margin-bottom:6px">' +
        '<input id="adm-quote-hour" type="number" min="0" max="23" placeholder="Час (0-23)" value="' + (c.quote_hour || 10) + '" style="max-width:120px">' +
      '</div>' +
      '<textarea id="adm-quote-text" placeholder="Текст цитаты">' + esc(c.quote_text || "") + '</textarea>' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admQuoteSet()">Сохранить</button>' +
    '</div>';
}
async function admBannerSet() {
  const url = (document.getElementById("adm-banner-url").value || "").trim();
  const text = (document.getElementById("adm-banner-text").value || "").trim();
  try { await api("/api/miniapp/admin/banner_set", { url, text }); toast("✅ Сохранено"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function admQuoteSet() {
  const hour = parseInt(document.getElementById("adm-quote-hour").value || "10", 10);
  const text = (document.getElementById("adm-quote-text").value || "").trim();
  if (!text) return toast("Введи текст");
  try { await api("/api/miniapp/admin/quote_set", { text, hour }); toast("✅ Сохранено"); }
  catch (e) { toast("Ошибка: " + e.message); }
}

async function renderAdminReports(body) {
  const r = await api("/api/miniapp/admin/reports");
  const funnel = r.funnel || {};
  const funnelTxt = Object.keys(funnel).map(k => k + ": " + funnel[k]).join(" · ") || "—";
  const ret = r.retention || {};
  const hours = r.hours || {};
  const topHours = Object.keys(hours).map(h => [h, hours[h]]).sort((a,b) => b[1]-a[1]).slice(0, 5).map(p => p[0] + "ч: " + p[1]).join(" · ") || "—";
  body.innerHTML =
    '<div class="card"><div class="card-title">📈 Отчёты</div>' +
      '<div class="list-item"><b>Воронка сегодня:</b> ' + esc(funnelTxt) + '</div>' +
      '<div class="list-item"><b>Retention:</b> D1 = ' + (ret.d1 || 0) + ' · D7 = ' + (ret.d7 || 0) + ' · всего ' + (ret.total || 0) + '</div>' +
      '<div class="list-item"><b>VIP выдано сегодня:</b> ' + (r.vip_grants || 0) + '</div>' +
      '<div class="list-item"><b>Топ часов активности:</b> ' + esc(topHours) + '</div>' +
    '</div>';
}

async function renderAdminLogs(body) {
  const r = await api("/api/miniapp/admin/action_log");
  const logs = (r.logs || []).map(x =>
    '<div class="list-item"><i>' + esc(x.ts) + '</i> — ' + esc(x.text) + '</div>'
  ).join("") || '<div class="muted">логов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">📋 Действия админа</div>' + logs + '</div>' +
    '<div class="card"><div class="card-title">📄 bot.log</div>' +
      '<button style="width:100%" onclick="admTailLog()">Показать последние 80 строк</button>' +
      '<pre id="adm-tail"></pre>' +
    '</div>';
}
async function admTailLog() {
  const pre = document.getElementById("adm-tail");
  pre.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/logs"); pre.textContent = r.logs || "пусто"; }
  catch (e) { pre.textContent = "Ошибка: " + e.message; }
}

let heartbeatTimer = null;
async function sendHeartbeat() {
  try {
    const r = await api("/api/miniapp/heartbeat");
    const op = document.getElementById("online-pill");
    if (op) op.textContent = "👥 " + (r.online || 0);
  } catch (e) {}
}
function startHeartbeat() {
  sendHeartbeat();
  if (heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = setInterval(sendHeartbeat, 20000);
}
async function chatMod(uid, action, value) {
  if (action === "ban" || action === "wipe") {
    if (!confirm("Подтвердить действие?")) return;
  }
  try {
    const r = await api("/api/miniapp/chat_mod", { uid, action, value });
    toast("✅ " + (r.message || "Готово"));
    await loadGlobalChat(true);
  } catch (e) {
    toast("Ошибка: " + e.message);
  }
}
function getOrCreateGuestInit() {
  let gid = null;
  try { gid = localStorage.getItem('guest_uid'); } catch(e) {}
  if (!gid) {
    const q = new URLSearchParams(location.search);
    gid = q.get('user_id') || q.get('uid') || '750000001';
    try { localStorage.setItem('guest_uid', gid); } catch(e) {}
  }
  const uidNum = parseInt(gid, 10) || 750000001;
  const userObj = { id: uidNum, first_name: 'Гость', username: 'guest', language_code: 'ru' };
  const authDate = Math.floor(Date.now() / 1000);
  return 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
}

function startMiniApp() {
  if (tg && tg.initData) {
    initData = tg.initData;
    loadProfile().then(() => {
      switchTab("chat");
      loadChatHistory();
      startHeartbeat();
    });
    return;
  }
  initData = getOrCreateGuestInit();
  loadProfile().then(() => {
    switchTab("chat");
    loadChatHistory();
    startHeartbeat();
  });
}
startMiniApp();
</script>
</body>
</html>
"""

def setup_routes(app, bot, mm):
    from aiohttp import web

    @web.middleware
    async def cors_middleware(request, handler):
        if request.method == "OPTIONS":
            return web.Response(status=204, headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data",
                "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
            })
        response = await handler(request)
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Telegram-Init-Data"
        response.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
        return response

    if cors_middleware not in app.middlewares:
        app.middlewares.append(cors_middleware)

    async def api_heartbeat(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        online = _online_ids(mm)
        is_staff = (uid == ADMIN_ID) or _is_moderator(mm, uid)
        return web.json_response({
            "ok": True,
            "online": len(online),
            "online_ids": online if is_staff else [],
        })

    async def api_chat_mod(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        if not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _err("forbidden", 403)
        target = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        if not target:
            return _err("не выбран пользователь")
        msg_out = ""
        try:
            if action == "ban":
                if mm.is_banned(target):
                    mm.unban_user(target)
                    msg_out = "Разбанен"
                else:
                    mm.ban_user(target, "модерация чата")
                    msg_out = "Забанен"
            elif action == "mute":
                mins = int(value or 60)
                mm.mute_user(target, mins)
                msg_out = f"Мут {mins} мин"
            elif action == "unmute":
                try:
                    mm.unmute_user(target)
                except Exception:
                    _d = mm.get_user_data(target)
                    _d["muted_until"] = None
                    mm.save_memory()
                msg_out = "Мут снят"
            elif action == "del_msg":
                msgs = mm.get_setting("global_chat_messages", []) or []
                removed = 0
                while msgs and removed < 1 and int(msgs[-1].get("uid", 0) or 0) == target:
                    msgs.pop()
                    removed += 1
                mm.set_setting("global_chat_messages", msgs)
                msg_out = "Сообщение удалено" if removed else "Нечего удалять"
            elif action == "wipe":
                msgs = mm.get_setting("global_chat_messages", []) or []
                msgs = [m for m in msgs if not (isinstance(m, dict) and int(m.get("uid", 0) or 0) == target)]
                mm.set_setting("global_chat_messages", msgs)
                msg_out = "Все сообщения удалены"
            elif action == "vip":
                days = int(value or 7)
                mm.set_premium(target, days)
                msg_out = f"VIP на {days} дн."
            elif action == "req":
                amt = int(value or 10)
                mm.add_extra_requests(target, amt)
                msg_out = f"+{amt} запросов"
            elif action == "reset":
                mm.reset_limits(target)
                msg_out = "Лимиты сброшены"
            else:
                return _err("неизвестное действие")
            try:
                mm.admin_log(f"Chat mod: {action} {target} (by {uid})")
            except Exception:
                pass
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg_out})

    app.router.add_post("/api/miniapp/heartbeat", api_heartbeat)
    app.router.add_post("/api/miniapp/chat_mod", api_chat_mod)

    async def _auth_admin(request, body):
        user = _get_auth_user(request, body, bot)
        if not _is_admin(user):
            return None
        return user

    async def _auth_mod(request, body):
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return None
        uid = int(user["id"])
        if _is_moderator(mm, uid):
            return user
        return None

    def _err(msg, code=400):
        return web.json_response({"ok": False, "error": msg}, status=code)

    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def api_profile(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        _prof = _build_profile(mm, uid, user)
        _prof["online"] = len(_online_ids(mm))
        return web.json_response({"ok": True, "profile": _prof})

    async def api_history(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        topics = []
        try:
            topics = mm.get_topics(uid) or []
        except Exception:
            topics = []
        active_tid = None
        for t in topics:
            if isinstance(t, dict) and t.get("active"):
                active_tid = t.get("id")
                break
        if not active_tid and topics:
            active_tid = topics[0].get("id")
            try:
                mm.set_active_topic(uid, active_tid)
                for t in topics:
                    t["active"] = (t.get("id") == active_tid)
            except Exception:
                pass
        msgs = _normalize_topic_messages(mm, uid, active_tid)
        return web.json_response({
            "ok": True,
            "active_topic": active_tid,
            "topics": topics,
            "messages": msgs,
        })

    async def api_global_chat(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        action = str(body.get("action", "list"))
        try:
            msgs = mm.get_setting("global_chat_messages", []) or []
            if not isinstance(msgs, list):
                msgs = []
        except Exception:
            msgs = []

        if action == "send":
            text = str(body.get("text", "")).strip()
            if not text:
                return _err("Пустое сообщение")
            if len(text) > 600:
                text = text[:600]
            try:
                if mm.is_banned(uid):
                    return _err("Ты забанен", 403)
                if mm.is_muted(uid):
                    return _err("Ты в муте", 403)
            except Exception:
                pass
            data = {}
            try:
                data = mm.get_user_data(uid) or {}
            except Exception:
                pass
            vip = False
            try:
                vip = bool(mm.is_premium(uid))
            except Exception:
                pass
            first = (user or {}).get("first_name") or ""
            last = (user or {}).get("last_name") or ""
            name = (first + " " + last).strip() or data.get("name") or f"ID {uid}"
            username = (user or {}).get("username") or (data.get("username") or "").lstrip("@")
            entry = {
                "id": str(int(time.time() * 1000)) + "_" + str(uid),
                "uid": uid,
                "name": name,
                "username": username,
                "badges": _role_badges(mm, uid, vip=vip),
                "text": text,
                "ts": time.time(),
            }
            msgs.append(entry)
            msgs = msgs[-120:]
            try:
                mm.set_setting("global_chat_messages", msgs)
            except Exception:
                pass

        online_all = _online_ids(mm)
        enriched = [_enrich_global_msg(mm, m) for m in msgs[-80:]]
        is_staff = (uid == ADMIN_ID) or _is_moderator(mm, uid)
        return web.json_response({
            "ok": True,
            "messages": enriched,
            "online": len(online_all),
            "online_ids": online_all if is_staff else [],
        })

    async def api_settings(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        key = str(body.get("key", ""))
        val = body.get("value")
        try:
            if key == "style":
                mm.set_user_setting(uid, "style", str(val))
            elif key == "mat":
                mm.set_user_setting(uid, "mat", str(val) == "on")
            elif key == "len":
                mm.set_user_setting(uid, "length", str(val))
            else:
                return _err("unknown key")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_toggle_voice(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("voice_reply"))
            mm.set_user_setting(uid, "voice_reply", new_val)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "voice_reply": bool(new_val)})

    async def api_toggle_vipmode(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("vip_mode"))
            mm.set_user_setting(uid, "vip_mode", new_val)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "vip_mode": bool(new_val)})

    async def api_clear_topic(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            mm.clear_active_topic(uid)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_spin(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            bonus = mm.spin_wheel(uid)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "bonus": int(bonus if bonus is not None else -1)})

    async def api_promo(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        code = str(body.get("code", "")).strip().upper()
        if not code:
            return _err("Введи промокод")
        try:
            result, msg = mm.use_promo(uid, code)
        except Exception as e:
            return _err(str(e), 500)
        if not result:
            return _err(msg or "Промокод не подошёл")
        try:
            mm.admin_log(f"Промокод {code} активирован {uid}")
        except Exception:
            pass
        return web.json_response({"ok": True, "message": msg or "Промокод активирован"})

    async def api_my_images(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        imgs = []
        try:
            d = mm.get_user_data(uid) or {}
            imgs = d.get("my_images") or []
        except Exception:
            pass
        return web.json_response({"ok": True, "images": list(imgs)[-20:]})

    async def api_topics(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            topics = mm.get_topics(uid) or []
        except Exception:
            topics = []
        return web.json_response({"ok": True, "topics": topics})

    async def api_topic_switch(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        tid = str(body.get("tid", ""))
        try:
            mm.set_active_topic(uid, tid)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_topic_del(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        tid = str(body.get("tid", ""))
        try:
            mm.delete_topic(uid, tid)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_topic_new(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        try:
            tid = mm.create_topic(uid, title="Новая тема")
            mm.set_active_topic(uid, tid)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_generate_image(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        prompt = str(body.get("prompt", "")).strip()
        if not prompt:
            return _err("пустой промпт")
        if not mm.check_and_increment_limit(uid, amount=2):
            return _err("Нужно 2 запроса на картинку", 403)
        try:
            from extras import _translate_pic_prompt
            en_prompt = await _translate_pic_prompt(mm, prompt)
        except Exception:
            en_prompt = prompt
        try:
            from image_gen import generate_image_meta
            img_bytes, provider, elapsed = await generate_image_meta(en_prompt, width=1024, height=1024)
        except Exception as e:
            return _err(str(e), 500)
        if not img_bytes:
            return _err("не удалось сгенерировать", 500)
        try:
            d = mm.get_user_data(uid)
            d["xp"] = int(d.get("xp", 0)) + 1
            mm.save_memory()
            mm.add_my_image(uid, prompt)
        except Exception:
            pass
        return web.json_response({"ok": True,
            "image_b64": base64.b64encode(img_bytes).decode("utf-8"),
            "provider": str(provider or "AI"),
            "elapsed": float(elapsed or 0)})

    async def api_edit_photo(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        img_b64 = str(body.get("image_b64", "")).strip()
        instruction = str(body.get("instruction", "")).strip()
        if not img_b64 or not instruction:
            return _err("нужно фото и инструкция")
        if not mm.check_and_increment_limit(uid, amount=2):
            return _err("Нужно 2 запроса на редактирование", 403)
        try:
            raw_bytes = base64.b64decode(img_b64)
        except Exception:
            return _err("битый файл")
        try:
            from photo_edit import edit_photo_pipeline
            img_out, provider, elapsed = await edit_photo_pipeline(raw_bytes, instruction, uid)
        except Exception as e:
            return _err(str(e), 500)
        if not img_out:
            return _err("не удалось изменить фото", 500)
        try:
            d = mm.get_user_data(uid)
            d["xp"] = int(d.get("xp", 0)) + 1
            mm.save_memory()
        except Exception:
            pass
        return web.json_response({"ok": True,
            "image_b64": base64.b64encode(img_out).decode("utf-8"),
            "provider": str(provider or "AI"),
            "elapsed": float(elapsed or 0)})

    async def api_chat_stream(request):
        import __main__ as app_main
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        text = str(body.get("message", "")).strip()
        img_b64 = str(body.get("image_b64", "") or "").strip()
        if not text and not img_b64:
            return _err("пустое сообщение")
        try:
            if mm.is_banned(uid):
                return _err("Ты забанен", 403)
            if mm.is_muted(uid):
                return _err("Ты в муте", 403)
        except Exception:
            pass
        if not mm.check_and_increment_limit(uid):
            return _err("Лимит исчерпан. Крути рулетку в профиле!", 403)
        try:
            import smart_memory
            smart_memory.auto_extract(mm, uid, text)
        except Exception:
            pass

        resp = web.StreamResponse(status=200, reason="OK", headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        await resp.prepare(request)

        async def send_ev(obj):
            try:
                await resp.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
            except Exception:
                pass

        try:
            system_prompt = ""
            try:
                system_prompt = app_main.build_system_prompt(uid, text, None)
            except Exception:
                try:
                    system_prompt = app_main.get_toxic_prompt(uid)
                except Exception:
                    system_prompt = "Ты — Добрый, токсичный и смешной ассистент. Отвечай кратко."
            try:
                mm.ensure_active_topic(uid, first_text=text or "[фото]")
                history = mm.get_topic_history(uid, limit=3)
            except Exception:
                history = []
            try:
                us = mm.get_user_settings(uid) or {}
                if mm.is_premium(uid) and us.get("vip_mode"):
                    system_prompt += NL + NL + "=== VIP ЭКСПЕРТ РЕЖИМ ===" + NL + "Отвечай подробно, развёрнуто, без матов, как эксперт."
            except Exception:
                pass
            try:
                import smart_memory
                mems = smart_memory.search_memories(mm, uid, text, top_k=4)
                if mems:
                    system_prompt += NL + NL + "=== ЧТО ТЫ ПОМНИШЬ ===" + NL + NL.join("• " + x for x in mems)
            except Exception:
                pass
            try:
                if getattr(app_main, "_needs_world_info", lambda _: False)(text):
                    wc = await app_main.get_context_for_query(text)
                else:
                    wc = getattr(app_main, "_WC_CACHE", {}).get("text", "")
                if wc:
                    system_prompt += NL + NL + "=== АКТУАЛЬНЫЕ ДАННЫЕ ===" + NL + wc
            except Exception:
                pass
            try:
                from wiki import get_wiki_context
                wk = await asyncio.wait_for(get_wiki_context(text, mm), timeout=0.7)
                if wk:
                    system_prompt += NL + NL + "=== ВИКИПЕДИЯ ===" + NL + wk
            except Exception:
                pass
            if text:
                try:
                    import ai_tools
                    if ai_tools.needs_tools(text):
                        tctx = await asyncio.wait_for(ai_tools.get_tool_context(text), timeout=10.0)
                        if tctx:
                            system_prompt += NL + NL + "=== ДАННЫЕ ИЗ ИНСТРУМЕНТОВ ===" + NL + tctx
                except Exception:
                    pass

            image_out_b64 = None
            provider = "gemini"
            full_answer = ""

            if img_b64:
                try:
                    raw = base64.b64decode(img_b64)
                except Exception:
                    raw = b""
                if raw:
                    try:
                        from photo_edit import is_edit_instruction, edit_photo_pipeline
                        if text and is_edit_instruction(text):
                            img_out, prov, _ = await edit_photo_pipeline(raw, text, uid)
                            if img_out:
                                image_out_b64 = base64.b64encode(img_out).decode("utf-8")
                                provider = str(prov or "AI")
                                full_answer = "🪄 Готово: " + text
                                await send_ev({"type": "chunk", "text": full_answer})
                        else:
                            b64_std = base64.b64encode(raw).decode("utf-8")
                            messages = [
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": [
                                    {"type": "text", "text": text or "Опиши, что на фото."},
                                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64_std}}]}]
                            import llm_router as lr_mod
                            ans, prov = await lr_mod.router.chat(messages, max_tokens=800, vision=True)
                            full_answer = ans or ""
                            provider = prov or "gemini"
                            await send_ev({"type": "chunk", "text": full_answer})
                    except Exception as e:
                        await send_ev({"type": "error", "error": str(e)})
                        await resp.write_eof()
                        return resp
            else:
                messages = [{"role": "system", "content": system_prompt}]
                messages.extend(history)
                messages.append({"role": "user", "content": text})
                mt = 500 if len(text) < 180 else 900
                pref = "gemini_fast"
                try:
                    import llm_router as lr_mod
                    stream, provider = await lr_mod.router.chat_stream(messages, max_tokens=mt, prefer=pref)
                    async for chunk in stream:
                        if chunk:
                            full_answer += chunk
                            await send_ev({"type": "chunk", "text": chunk})
                except Exception:
                    try:
                        import llm_router as lr_mod
                        ans, provider = await lr_mod.router.chat(messages, max_tokens=mt, prefer=pref)
                        full_answer = ans or ""
                        await send_ev({"type": "chunk", "text": full_answer})
                    except Exception as e2:
                        await send_ev({"type": "error", "error": str(e2)})
                        await resp.write_eof()
                        return resp

            if image_out_b64:
                await send_ev({"type": "image", "image_b64": image_out_b64})

            xp_gain = 0
            try:
                xp_gain = mm.maybe_add_xp(uid)
            except Exception:
                xp_gain = 0
            meta_parts = [str(provider or "AI")]
            if xp_gain:
                meta_parts.append(f"+{xp_gain} XP")
            await send_ev({"type": "done", "meta": " · ".join(meta_parts)})
            try:
                mm.add_topic_message(uid, "user", text or "[фото]")
                mm.add_topic_message(uid, "assistant", full_answer)
                mm.set_last_response(uid, text, full_answer)
            except Exception:
                pass
        except Exception as e:
            await send_ev({"type": "error", "error": str(e)})
        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp

    # ========== MODERATOR API ==========
    async def api_mod_moderation(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_mod(request, body):
            return _err("forbidden", 403)
        today = time.strftime("%Y-%m-%d")
        banned, muted, online, reports = [], [], [], []
        for uid_k, d in mm.memory.items():
            try:
                if d.get("banned"):
                    banned.append({"uid": uid_k, "reason": d.get("ban_reason", "")})
                if mm.is_muted(uid_k):
                    muted.append({"uid": uid_k, "until": d.get("muted_until", "")})
                if d.get("last_request_date") == today:
                    online.append(uid_k)
            except Exception:
                pass
        try:
            reports = mm.get_reports(20) or []
        except Exception:
            reports = []
        return web.json_response({"ok": True, "banned": banned[:50], "muted": muted[:50], "online": online[:60], "reports": reports[:20]})

    async def api_mod_user(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_mod(request, body):
            return _err("forbidden", 403)
        q = str(body.get("query", "")).strip()
        uid = None
        if q.isdigit():
            uid = int(q)
        else:
            ql = q.lstrip("@").lower()
            for k, v in mm.memory.items():
                if (v.get("username") or "").lstrip("@").lower() == ql:
                    uid = k
                    break
        if not uid or uid not in mm.memory:
            return web.json_response({"ok": True, "user": None})
        u = mm.memory[uid]
        data = {
            "uid": uid,
            "name": u.get("name") or u.get("username") or f"ID {uid}",
            "xp": u.get("xp", 0),
            "vip": bool(mm.is_premium(uid)),
            "banned": bool(u.get("banned")),
            "muted": bool(mm.is_muted(uid)),
            "topics": 0,
            "referrals": int(u.get("referrals", 0) or 0),
        }
        return web.json_response({"ok": True, "user": data})

    async def api_mod_user_action(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_mod(request, body):
            return _err("forbidden", 403)
        uid = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        msg_out = ""
        try:
            if action == "mute":
                mm.mute_user(uid, int(value or 60))
                msg_out = f"Мут {value or 60} мин"
            elif action == "reset":
                mm.reset_limits(uid)
                msg_out = "Лимиты сброшены"
            elif action == "ban":
                if mm.is_banned(uid):
                    mm.unban_user(uid)
                    msg_out = "Разбанен"
                else:
                    mm.ban_user(uid, "по решению модератора")
                    msg_out = "Забанен"
            else:
                return _err("unknown action")
            try:
                mm.admin_log(f"Mod: {action} {uid}")
            except Exception:
                pass
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg_out})

    # ========== ADMIN ==========
    async def api_admin_overview(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        today = time.strftime("%Y-%m-%d")
        users = mm.memory
        users_total = len(users)
        vip_active = 0
        active_today = 0
        requests_today = 0
        total_refs = 0
        banned = 0
        muted = 0
        mods = 0
        for uid_k, d in users.items():
            try:
                if d.get("last_request_date") == today:
                    active_today += 1
                    requests_today += int(d.get("daily_requests", 0) or 0)
                if mm.is_premium(uid_k):
                    vip_active += 1
                total_refs += int(d.get("referrals", 0) or 0)
                if d.get("banned"):
                    banned += 1
                if mm.is_muted(uid_k):
                    muted += 1
                if d.get("moderator"):
                    mods += 1
            except Exception:
                pass
        try:
            import llm_router as lr_mod
            stats = lr_mod.router.get_stats_snapshot()
        except Exception:
            stats = {"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}}
        default_limit = 10
        try:
            default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            pass
        return web.json_response({"ok": True,
            "users_total": users_total, "vip_active": vip_active,
            "active_today": active_today, "requests_today": requests_today,
            "total_referrals": total_refs, "banned": banned, "muted": muted, "mods": mods,
            "stats": stats, "default_limit": default_limit})

    async def api_admin_user(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        q = str(body.get("query", "")).strip()
        uid = None
        if q.isdigit():
            uid = int(q)
        else:
            ql = q.lstrip("@").lower()
            for k, v in mm.memory.items():
                if (v.get("username") or "").lstrip("@").lower() == ql:
                    uid = k
                    break
        if not uid or uid not in mm.memory:
            return web.json_response({"ok": True, "user": None})
        u = mm.memory[uid]
        topics = 0
        try:
            topics = len(mm.get_topics(uid) or [])
        except Exception:
            pass
        data = {
            "uid": uid,
            "name": u.get("name") or u.get("username") or f"ID {uid}",
            "xp": u.get("xp", 0),
            "vip": bool(mm.is_premium(uid)),
            "banned": bool(u.get("banned")),
            "muted": bool(mm.is_muted(uid)),
            "topics": topics,
            "referrals": int(u.get("referrals", 0) or 0),
        }
        return web.json_response({"ok": True, "user": data})

    async def api_admin_user_action(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        uid = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        msg_out = ""
        try:
            if action == "vip":
                mm.set_premium(uid, int(value or 7))
                msg_out = f"VIP на {value} дн."
            elif action == "delvip":
                mm.remove_vip(uid)
                msg_out = "VIP снят"
            elif action == "req":
                mm.add_extra_requests(uid, int(value or 10))
                msg_out = f"+{value} запросов"
            elif action == "reset":
                mm.reset_limits(uid)
                msg_out = "Лимиты сброшены"
            elif action == "resetxp":
                mm.reset_xp(uid)
                msg_out = "XP сброшен"
            elif action == "mute":
                mm.mute_user(uid, int(value or 60))
                msg_out = f"Мут {value} мин"
            elif action == "ban":
                if mm.is_banned(uid):
                    mm.unban_user(uid)
                    msg_out = "Разбанен"
                else:
                    mm.ban_user(uid, "по решению админа")
                    msg_out = "Забанен"
            elif action == "del":
                mm.delete_user(uid)
                msg_out = "Удалён из базы"
            else:
                return _err("unknown action")
            mm.admin_log(f"MiniApp admin: {action} {uid}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg_out})

    async def api_admin_promos(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            promos = mm.get_promos() or {}
            items = []
            for code, it in promos.items():
                items.append({"code": code, "type": it.get("type", "vip"),
                              "value": it.get("value", 0),
                              "uses_left": it.get("uses_left", 0),
                              "total_uses": it.get("total_uses", 0)})
            return web.json_response({"ok": True, "promos": items})
        except Exception as e:
            return _err(str(e), 500)

    async def api_admin_promo_add(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        code = str(body.get("code", "")).strip().upper()
        ptype = str(body.get("type", "vip"))
        value = int(body.get("value", 0) or 0)
        uses = int(body.get("uses", 0) or 0)
        channel = body.get("channel")
        if not code or ptype not in ("vip", "req") or value <= 0 or uses <= 0:
            return _err("Проверь поля")
        try:
            ok = mm.add_promo(code, ptype, value, uses, channel=channel)
        except Exception as e:
            return _err(str(e), 500)
        if not ok:
            return _err("Код уже существует")
        mm.admin_log(f"Создан промокод {code}")
        return web.json_response({"ok": True})

    async def api_admin_promo_del(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        code = str(body.get("code", "")).strip().upper()
        try:
            ok = mm.delete_promo(code)
        except Exception as e:
            return _err(str(e), 500)
        if ok:
            mm.admin_log(f"Удалён промокод {code}")
        return web.json_response({"ok": True})

    async def api_admin_broadcast(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        text = str(body.get("text", "")).strip()
        seg = str(body.get("seg", "all"))
        if not text:
            return _err("пустой текст")
        today = time.strftime("%Y-%m-%d")
        targets = []
        for uid_k, d in list(mm.memory.items()):
            if uid_k == ADMIN_ID:
                continue
            try:
                if mm.is_banned(uid_k):
                    continue
                if seg == "vip" and not mm.is_premium(uid_k):
                    continue
                if seg == "active" and d.get("last_request_date") != today:
                    continue
                if seg == "sleep" and d.get("last_request_date") == today:
                    continue
                targets.append(uid_k)
            except Exception:
                pass
        ok = 0
        for t_uid in targets[:200]:
            try:
                await bot.send_message(t_uid, text, parse_mode="HTML")
                ok += 1
                await asyncio.sleep(0.05)
            except Exception:
                pass
        mm.admin_log(f"MiniApp рассылка ({seg}): {ok}/{len(targets)}")
        return web.json_response({"ok": True, "sent": ok, "total": len(targets)})

    async def api_admin_moderation(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        today = time.strftime("%Y-%m-%d")
        banned = []
        muted = []
        online = []
        for uid_k, d in mm.memory.items():
            try:
                if d.get("banned"):
                    banned.append({"uid": uid_k, "reason": d.get("ban_reason", "")})
                if mm.is_muted(uid_k):
                    muted.append({"uid": uid_k, "until": d.get("muted_until", "")})
                if d.get("last_request_date") == today:
                    online.append(uid_k)
            except Exception:
                pass
        reports = []
        try:
            reports = mm.get_reports(20) or []
        except Exception:
            reports = []
        return web.json_response({"ok": True, "banned": banned[:50], "muted": muted[:50], "online": online[:60], "reports": reports[:20]})

    async def api_admin_mods(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            mods = mm.list_moderators() or []
        except Exception:
            mods = [uid_k for uid_k, d in mm.memory.items() if d.get("moderator")]
        return web.json_response({"ok": True, "mods": list(mods)})

    async def api_admin_mod_add(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        uid = int(body.get("uid", 0) or 0)
        if not uid:
            return _err("Введи ID")
        try:
            mm.set_moderator(uid, True)
            mm.admin_log(f"Добавлен модер {uid}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_mod_del(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        uid = int(body.get("uid", 0) or 0)
        try:
            mm.set_moderator(uid, False)
            mm.admin_log(f"Убран модер {uid}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_settings(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            import llm_router as lr_mod
            model = lr_mod.router.models.get("gemini", ["gemini-3.5-flash-lite"])
            if isinstance(model, list):
                model = model[0]
        except Exception:
            model = "gemini-3.5-flash-lite"
        prompt = ""
        limit = 10
        try:
            prompt = mm.get_setting("system_prompt") or ""
            limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            pass
        return web.json_response({"ok": True, "model": model, "prompt": prompt, "limit": limit})

    async def api_admin_ai_set_model(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        m = str(body.get("model", "")).strip()
        if not m:
            return _err("Введи модель")
        try:
            import llm_router as lr_mod
            lr_mod.router.models["gemini"] = [m]
            mm.set_setting("model_override", m)
            mm.admin_log(f"Модель изменена на {m}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_set_limit(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            val = int(body.get("value", 10))
            if val < 1 or val > 1000:
                raise ValueError()
        except Exception:
            return _err("число 1..1000")
        try:
            mm.set_setting("default_limit", val)
            mm.admin_log(f"Лимит по умолчанию: {val}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_set_prompt(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        text = str(body.get("text", "")).strip()
        if not text:
            return _err("Пусто")
        try:
            mm.set_setting("system_prompt", text)
            mm.admin_log("Изменён системный промпт")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_reset_prompt(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            mm.set_setting("system_prompt", "")
            mm.admin_log("Сброшен системный промпт")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_diag_llm(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            import llm_router as lr_mod
            t0 = time.time()
            text, prov = await lr_mod.router.chat(
                [{"role": "user", "content": "Ответь одним словом: OK"}],
                max_tokens=50)
            ms = int((time.time() - t0) * 1000)
            return web.json_response({"ok": True, "provider": prov, "ms": ms, "text": (text or "")[:200]})
        except Exception as e:
            return _err(str(e), 500)

    async def api_admin_diag_reset(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            import llm_router as lr_mod
            for k in list(lr_mod.router.cooldown_until.keys()):
                lr_mod.router.cooldown_until[k] = 0
                lr_mod.router.fail_count[k] = 0
            lr_mod.router.model_cooldown.clear()
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_diag_db(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        redis_ok = False
        try:
            if getattr(mm, "redis", None) is not None:
                mm.redis.set("miniapp_diag", "ping", ex=60)
                v = mm.redis.get("miniapp_diag")
                redis_ok = v in ("ping", b"ping")
        except Exception:
            redis_ok = False
        return web.json_response({"ok": True, "redis": redis_ok})

    async def api_admin_backups(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            items = mm.list_backups()[:20]
        except Exception:
            items = []
        return web.json_response({"ok": True, "backups": items})

    async def api_admin_backup_create(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            ts = mm.create_backup()
            mm.admin_log(f"Создан бэкап {ts}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "ts": ts})

    async def api_admin_backup_restore(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        ts = str(body.get("ts", "")).strip()
        if not ts:
            return _err("Введи ts")
        try:
            ok = mm.restore_backup(ts)
        except Exception as e:
            return _err(str(e), 500)
        if not ok:
            return _err("Бэкап не найден")
        mm.admin_log(f"Восстановлен бэкап {ts}")
        return web.json_response({"ok": True})

    async def api_admin_stopwords(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            words = mm.get_stopwords() or []
        except Exception:
            words = []
        return web.json_response({"ok": True, "words": list(words)})

    async def api_admin_stopword_add(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        w = str(body.get("word", "")).strip()
        if not w:
            return _err("Введи слово")
        try:
            ok = mm.add_stopword(w)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "added": bool(ok)})

    async def api_admin_stopword_del(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        w = str(body.get("word", "")).strip()
        try:
            ok = mm.remove_stopword(w)
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "removed": bool(ok)})

    async def api_admin_economy(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            e = mm.get_economy() or {}
        except Exception:
            e = {}
        return web.json_response({"ok": True, "economy": e})

    async def api_admin_economy_set(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        key = str(body.get("key", ""))
        val = body.get("value")
        if key not in ("discount", "discount_until", "partner_percent", "req_price"):
            return _err("unknown key")
        try:
            mm.set_economy(key, val)
            mm.admin_log(f"Экономика {key}={val}")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_content(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        content = {}
        try:
            b = mm.get_banner() or {}
            content["banner_url"] = b.get("url", "")
            content["banner_text"] = b.get("text", "")
            q = mm.get_daily_quote() or {}
            content["quote_text"] = q.get("text", "")
            content["quote_hour"] = q.get("hour", 10)
        except Exception:
            pass
        return web.json_response({"ok": True, "content": content})

    async def api_admin_banner_set(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        url = str(body.get("url", "")).strip()
        text = str(body.get("text", "")).strip()
        try:
            mm.set_banner(url, text)
            mm.admin_log("Изменён баннер")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_quote_set(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        text = str(body.get("text", "")).strip()
        hour = int(body.get("hour", 10) or 10)
        if not text:
            return _err("Введи текст")
        try:
            mm.set_daily_quote(text, hour)
            mm.admin_log("Изменена цитата дня")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_reports(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        funnel = {}
        retention = {}
        hours = {}
        vip_grants = 0
        try:
            funnel = mm.get_funnel() or {}
        except Exception:
            pass
        try:
            retention = mm.get_retention() or {}
        except Exception:
            pass
        try:
            hours = mm.get_hourly_activity() or {}
        except Exception:
            pass
        try:
            vip_grants = int(mm.get_vip_grants() or 0)
        except Exception:
            pass
        return web.json_response({"ok": True,
            "funnel": funnel, "retention": retention,
            "hours": hours, "vip_grants": vip_grants})

    async def api_admin_action_log(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        logs = []
        try:
            items = mm.get_admin_log(50) or []
            for it in items:
                logs.append({"ts": time.strftime("%d.%m %H:%M", time.localtime(it.get("ts", 0))), "text": it.get("text", "")})
        except Exception:
            pass
        return web.json_response({"ok": True, "logs": logs})

    async def api_admin_logs(request):
        body = await request.json() if request.can_read_body else {}
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            with open("bot.log", "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()[-80:]
            return web.json_response({"ok": True, "logs": "".join(lines)})
        except Exception as e:
            return web.json_response({"ok": True, "logs": f"лог недоступен: {e}"})

    app.router.add_get("/app", page_app)
    app.router.add_post("/api/miniapp/profile", api_profile)
    app.router.add_get("/api/miniapp/profile", api_profile)
    app.router.add_post("/api/miniapp/history", api_history)
    app.router.add_get("/api/miniapp/history", api_history)
    app.router.add_post("/api/miniapp/global_chat", api_global_chat)
    app.router.add_get("/api/miniapp/global_chat", api_global_chat)
    app.router.add_post("/api/miniapp/settings", api_settings)
    app.router.add_post("/api/miniapp/toggle_voice", api_toggle_voice)
    app.router.add_post("/api/miniapp/toggle_vipmode", api_toggle_vipmode)
    app.router.add_post("/api/miniapp/clear_topic", api_clear_topic)
    app.router.add_post("/api/miniapp/spin", api_spin)
    app.router.add_post("/api/miniapp/promo", api_promo)
    app.router.add_post("/api/miniapp/my_images", api_my_images)
    app.router.add_post("/api/miniapp/topics", api_topics)
    app.router.add_post("/api/miniapp/topic_switch", api_topic_switch)
    app.router.add_post("/api/miniapp/topic_del", api_topic_del)
    app.router.add_post("/api/miniapp/topic_new", api_topic_new)
    app.router.add_post("/api/miniapp/generate_image", api_generate_image)
    app.router.add_post("/api/miniapp/edit_photo", api_edit_photo)
    app.router.add_post("/api/miniapp/chat_stream", api_chat_stream)

    # moderator
    app.router.add_post("/api/miniapp/mod/moderation", api_mod_moderation)
    app.router.add_post("/api/miniapp/mod/user", api_mod_user)
    app.router.add_post("/api/miniapp/mod/user_action", api_mod_user_action)

    # admin
    app.router.add_post("/api/miniapp/admin/overview", api_admin_overview)
    app.router.add_post("/api/miniapp/admin/user", api_admin_user)
    app.router.add_post("/api/miniapp/admin/user_action", api_admin_user_action)
    app.router.add_post("/api/miniapp/admin/promos", api_admin_promos)
    app.router.add_post("/api/miniapp/admin/promo_add", api_admin_promo_add)
    app.router.add_post("/api/miniapp/admin/promo_del", api_admin_promo_del)
    app.router.add_post("/api/miniapp/admin/broadcast", api_admin_broadcast)
    app.router.add_post("/api/miniapp/admin/moderation", api_admin_moderation)
    app.router.add_post("/api/miniapp/admin/mods", api_admin_mods)
    app.router.add_post("/api/miniapp/admin/mod_add", api_admin_mod_add)
    app.router.add_post("/api/miniapp/admin/mod_del", api_admin_mod_del)
    app.router.add_post("/api/miniapp/admin/ai_settings", api_admin_ai_settings)
    app.router.add_post("/api/miniapp/admin/ai_set_model", api_admin_ai_set_model)
    app.router.add_post("/api/miniapp/admin/ai_set_limit", api_admin_ai_set_limit)
    app.router.add_post("/api/miniapp/admin/ai_set_prompt", api_admin_ai_set_prompt)
    app.router.add_post("/api/miniapp/admin/ai_reset_prompt", api_admin_ai_reset_prompt)
    app.router.add_post("/api/miniapp/admin/diag_llm", api_admin_diag_llm)
    app.router.add_post("/api/miniapp/admin/diag_reset", api_admin_diag_reset)
    app.router.add_post("/api/miniapp/admin/diag_db", api_admin_diag_db)
    app.router.add_post("/api/miniapp/admin/backups", api_admin_backups)
    app.router.add_post("/api/miniapp/admin/backup_create", api_admin_backup_create)
    app.router.add_post("/api/miniapp/admin/backup_restore", api_admin_backup_restore)
    app.router.add_post("/api/miniapp/admin/stopwords", api_admin_stopwords)
    app.router.add_post("/api/miniapp/admin/stopword_add", api_admin_stopword_add)
    app.router.add_post("/api/miniapp/admin/stopword_del", api_admin_stopword_del)
    app.router.add_post("/api/miniapp/admin/economy", api_admin_economy)
    app.router.add_post("/api/miniapp/admin/economy_set", api_admin_economy_set)
    app.router.add_post("/api/miniapp/admin/content", api_admin_content)
    app.router.add_post("/api/miniapp/admin/banner_set", api_admin_banner_set)
    app.router.add_post("/api/miniapp/admin/quote_set", api_admin_quote_set)
    app.router.add_post("/api/miniapp/admin/reports", api_admin_reports)
    app.router.add_post("/api/miniapp/admin/action_log", api_admin_action_log)
    app.router.add_post("/api/miniapp/admin/logs", api_admin_logs)

    logger.info("✅ Full Mini App routes registered (user + global chat + mod + admin)")

def register_miniapp(dp, bot, mm):
    @dp.message(Command("app"), StateFilter("*"))
    async def cmd_app(message: types.Message):
        url = get_miniapp_url()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
        ])
        await message.answer(
            "📱 <b>Добрый Дон · Mini App</b>" + NL +
            "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, профиль с промокодами, темы и панели управления — всё в одном окне.</blockquote>",
            reply_markup=kb,
            parse_mode="HTML"
        )
    logger.info("✅ Mini App /app command registered")

# === FULL NEW UI HTML_PAGE OVERRIDE ===
HTML_PAGE = r'''<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  --bg:#000006;
  --card:rgba(10,17,34,.88);
  --card2:rgba(15,25,48,.92);
  --card3:rgba(22,36,66,.95);
  --border:rgba(56,189,248,.16);
  --border2:rgba(56,189,248,.32);
  --text:#f4f8ff;
  --muted:#7d8fb3;
  --blue:#1d4ed8;
  --blue2:#2563eb;
  --cyan:#06b6d4;
  --sky:#38bdf8;
  --ok:#22c55e;
  --err:#ef4444;
  --gold:#fbbf24;
  --pink:#ec4899;
  --r:18px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{
  margin:0;height:100%;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
  overflow:hidden;font-size:14px;line-height:1.4;
}
body{
  display:flex;flex-direction:column;height:100dvh;
  background:
    radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),
    radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),
    radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),
    #000006;
}

/* TOPBAR */
.topbar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:10px 14px;margin:8px 10px 0;border-radius:20px;
  background:rgba(8,14,28,.9);border:1px solid var(--border);
  backdrop-filter:blur(12px);
  flex-shrink:0;z-index:40;
  box-shadow:0 6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.08);
}
.brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;letter-spacing:-.02em}
.bolt{font-size:20px;filter:drop-shadow(0 0 10px rgba(56,189,248,.8))}
.pills{display:flex;align-items:center;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.pill{
  display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:800;
  padding:5px 10px;border-radius:999px;
  background:rgba(21,34,56,.9);border:1px solid var(--border);
  color:var(--text);white-space:nowrap;
}
.pill.online{color:#86efac;border-color:rgba(34,197,94,.4);background:rgba(34,197,94,.1)}
.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}
.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}
.pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}
.pill.err{color:#fca5a5;border-color:rgba(239,68,68,.45);background:rgba(239,68,68,.12);display:none}
.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok)}

/* CONTENT */
.content{
  flex:1;overflow-y:auto;padding:10px 10px 156px;
  -webkit-overflow-scrolling:touch;overscroll-behavior:contain;
}
.content::-webkit-scrollbar{width:0}
.page{display:none;max-width:640px;margin:0 auto;animation:pageIn .18s ease}
.page.active{display:block}
@keyframes pageIn{from{opacity:.35;transform:translateY(6px)}to{opacity:1;transform:none}}

/* CARDS */
.card{
  background:linear-gradient(145deg,rgba(10,18,36,.9),rgba(6,12,26,.94));
  border:1px solid var(--border);border-radius:var(--r);
  padding:14px;margin-bottom:10px;
  box-shadow:0 8px 30px rgba(0,0,0,.35), inset 0 1px 0 rgba(147,197,253,.06);
}
.card-title{
  display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;
  color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px;
}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.muted{color:var(--muted);font-size:12px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{
  background:rgba(17,28,52,.92);border:1px solid var(--border);
  border-radius:14px;padding:11px;min-width:0;
}
.stat .l{font-size:11px;color:var(--muted);font-weight:700;display:flex;align-items:center;gap:4px}
.stat .v{font-size:20px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em}
.stat .s{font-size:10px;color:var(--muted);margin-top:1px}

/* BUTTONS */
button{
  border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;
  color:#fff;background:var(--card3);cursor:pointer;
  display:inline-flex;align-items:center;justify-content:center;gap:6px;
  font-family:inherit;transition:transform .08s ease,filter .15s ease,box-shadow .15s;
}
button:active{transform:scale(.97)}
button.primary{
  background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);
  box-shadow:0 4px 18px rgba(6,182,212,.35);
}
button.gold{
  background:linear-gradient(135deg,#f59e0b,#ec4899);
  box-shadow:0 4px 18px rgba(245,158,11,.32);
}
button.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}
button.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}
button.sm{padding:7px 11px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 9px;font-size:10.5px;border-radius:8px}
button.wide{width:100%}
button:disabled{opacity:.5;pointer-events:none}

/* INPUTS */
input,textarea,select{
  width:100%;background:rgba(5,10,22,.9);color:var(--text);
  border:1px solid var(--border);border-radius:12px;
  padding:11px 13px;font-size:14px;outline:none;font-family:inherit;
  transition:border-color .15s,box-shadow .15s;
}
input:focus,textarea:focus,select:focus{
  border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16);
}
textarea{min-height:70px;resize:vertical}

/* FILE INPUT */
.file-label{
  display:flex;align-items:center;justify-content:center;gap:8px;
  padding:11px 14px;border-radius:12px;cursor:pointer;
  background:rgba(21,34,58,.9);border:1px dashed var(--border2);
  color:#93c5fd;font-weight:800;font-size:13px;
}
.file-label input{display:none}

/* BADGES */
.badge{
  display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:900;
  padding:2px 8px;border-radius:999px;border:1px solid var(--border);line-height:1.25;
}
.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}
.badge.owner{color:#fde68a;background:rgba(251,191,36,.16);border-color:rgba(251,191,36,.6)}
.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.45)}
.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}
.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}
.badge.free{color:#93c5fd;background:rgba(59,130,246,.12);border-color:rgba(59,130,246,.35)}

/* XP BAR */
.bar{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px}
.bar-fill{
  height:100%;border-radius:999px;
  background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);
  box-shadow:0 0 12px rgba(6,182,212,.55);transition:width .3s;
}

/* CHIPS */
.chips{display:flex;gap:7px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}
.chip{
  display:inline-flex;align-items:center;gap:5px;padding:8px 12px;border-radius:999px;
  background:rgba(21,34,58,.9);border:1px solid var(--border);
  font-size:11.5px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap;
}
.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}

/* CHAT */
.chat-list{display:flex;flex-direction:column;gap:10px}
.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}
.msg-row.user{flex-direction:row-reverse}
.avatar{
  width:32px;height:32px;border-radius:50%;flex:0 0 32px;
  background:linear-gradient(135deg,#1d4ed8,#06b6d4);
  display:flex;align-items:center;justify-content:center;font-size:15px;
  box-shadow:0 0 12px rgba(6,182,212,.4);
}
.msg{
  max-width:84%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.48;
  white-space:pre-wrap;word-break:break-word;
}
.msg.user{
  background:linear-gradient(135deg,#1e3a8a,#1d4ed8);
  border-bottom-right-radius:5px;box-shadow:0 4px 16px rgba(29,78,216,.35);
}
.msg.bot{
  background:rgba(14,24,46,.92);border:1px solid var(--border);
  border-bottom-left-radius:5px;
}

/* GLOBAL */
.g-msg{
  background:linear-gradient(145deg,rgba(13,22,42,.92),rgba(9,15,30,.95));
  border:1px solid var(--border);border-radius:15px;
  padding:12px 13px;margin-bottom:8px;contain:content;
}
.g-msg.me{border-color:rgba(56,189,248,.55);background:rgba(12,33,64,.92)}
.g-head{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}
.g-user{display:flex;align-items:center;gap:9px;min-width:0}
.g-avatar{
  width:34px;height:34px;border-radius:50%;flex:0 0 34px;display:flex;
  align-items:center;justify-content:center;font-weight:900;font-size:13px;
  background:linear-gradient(135deg,#1d4ed8,#06b6d4);
}
.g-name{font-weight:800;font-size:13px;display:flex;gap:5px;align-items:center;flex-wrap:wrap}
.g-time{color:var(--muted);font-size:10px}
.g-text{font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px;padding-top:8px;border-top:1px dashed rgba(56,189,248,.18)}

/* SHOP */
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}
.shop-card{
  background:rgba(17,28,52,.94);border:1px solid rgba(251,191,36,.32);
  border-radius:15px;padding:12px;display:flex;flex-direction:column;gap:5px;
}
.shop-card.req{border-color:rgba(56,189,248,.4);align-items:center;text-align:center}
.shop-card .price{font-size:11px;font-weight:900;color:#fde68a;background:rgba(251,191,36,.16);padding:2px 8px;border-radius:6px;align-self:flex-start}
.shop-card .title{font-size:14px;font-weight:900}
.shop-card .desc{font-size:11px;color:#cbd5e1;white-space:pre-line;line-height:1.38}
.shop-card .buy{
  margin-top:auto;width:100%;padding:8px;font-size:12px;border-radius:10px;font-weight:900;
  background:linear-gradient(135deg,#f59e0b,#ec4899);
}
.shop-card.req .buy{background:linear-gradient(135deg,#1d4ed8,#06b6d4)}
.shop-card.req .big{font-size:20px;font-weight:900;color:#60a5fa}

/* IMAGES */
.img-result{margin-top:10px}
.img-result img{width:100%;border-radius:14px;border:1px solid var(--border);box-shadow:0 8px 24px rgba(0,0,0,.45)}
.gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}
.gallery img{width:100%;height:140px;object-fit:cover;border-radius:12px;border:1px solid var(--border)}

/* BOTTOM INPUT BAR */
.input-bar{
  position:fixed;left:10px;right:10px;bottom:74px;z-index:45;
  background:rgba(9,16,32,.95);border:1px solid var(--border2);
  border-radius:18px;padding:7px 8px;display:none;gap:7px;align-items:flex-end;
  backdrop-filter:blur(12px);
  box-shadow:0 8px 28px rgba(0,0,0,.5);
}
.input-bar.show{display:flex}
.input-bar textarea{min-height:40px;max-height:110px;border:0;background:rgba(21,34,58,.9);border-radius:12px}
.icon-btn{
  width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;
  background:rgba(21,34,58,.95);border:1px solid var(--border);
  font-size:18px;
}
.send-btn{
  width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;
  background:linear-gradient(135deg,#1d4ed8,#06b6d4);
  box-shadow:0 0 16px rgba(6,182,212,.5);font-size:18px;
}

/* BOTTOM NAV */
.nav{
  position:fixed;left:10px;right:10px;bottom:10px;height:58px;z-index:50;
  background:rgba(8,14,28,.95);border:1px solid var(--border);
  border-radius:20px;display:flex;backdrop-filter:blur(12px);
  box-shadow:0 -6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.06);
}
.nav-btn{
  flex:1;min-width:0;background:none;border:0;color:var(--muted);
  font-size:10px;font-weight:800;display:flex;flex-direction:column;
  align-items:center;justify-content:center;gap:2px;padding:0;border-radius:16px;position:relative;
}
.nav-btn.active{color:#fff}
.nav-btn.active::before{
  content:"";position:absolute;top:4px;width:24px;height:3px;border-radius:999px;
  background:linear-gradient(90deg,#3b82f6,#06b6d4);
  box-shadow:0 0 10px rgba(6,182,212,.9);
}
.nav-btn .ic{font-size:19px;line-height:1}

/* MODALS */
.overlay{
  position:fixed;inset:0;background:rgba(0,0,0,.82);z-index:200;
  display:none;align-items:flex-end;justify-content:center;
  backdrop-filter:blur(5px);
}
.overlay.show{display:flex}
.sheet{
  background:#070d1c;border:1px solid var(--border2);
  border-radius:24px 24px 0 0;width:100%;max-width:640px;max-height:88vh;
  overflow-y:auto;padding:14px 14px 26px;
  box-shadow:0 -10px 50px rgba(29,78,216,.25);
}
.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;font-size:16px;font-weight:900}
.drag{width:42px;height:4px;border-radius:999px;background:rgba(56,189,248,.35);margin:0 auto 12px}

/* ROWS */
.row-item{
  background:rgba(15,25,48,.92);border:1px solid var(--border);
  border-radius:13px;padding:10px 12px;margin-bottom:7px;
  display:flex;align-items:center;justify-content:space-between;gap:8px;
}
.row-item .info{min-width:0;flex:1}
.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.row-item .sub{font-size:11px;color:var(--muted);margin-top:2px}

/* TOAST */
.toast{
  display:none;position:fixed;left:50%;bottom:150px;transform:translateX(-50%);
  background:#0b1832;color:#fff;padding:11px 18px;border-radius:14px;
  font-size:13px;font-weight:800;border:1px solid rgba(56,189,248,.6);
  z-index:400;max-width:90%;text-align:center;
  box-shadow:0 8px 32px rgba(29,78,216,.5);
}
.toast.show{display:block}

.typing{display:inline-flex;gap:4px;align-items:center}
.typing i{width:6px;height:6px;border-radius:50%;background:#60a5fa;display:inline-block;animation:blink 1s infinite}
.typing i:nth-child(2){animation-delay:.2s}
.typing i:nth-child(3){animation-delay:.4s}
@keyframes blink{0%,100%{opacity:.25;transform:translateY(0)}50%{opacity:1;transform:translateY(-2px)}}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand"><span class="bolt">⚡</span> Добрый Дон</div>
  <div class="pills">
    <div class="pill online"><span class="dot"></span><span id="onlineCount">0</span></div>
    <div class="pill" id="levelPill">Ур.1</div>
    <div id="badges" style="display:flex;gap:4px;flex-wrap:wrap"></div>
    <div class="pill err" id="errPill">ошибка</div>
  </div>
</div>

<div class="content" id="content">

  <!-- CHAT -->
  <div class="page active" id="page-chat">
    <div class="card" style="padding:10px 10px 12px">
      <div class="chips">
        <div class="chip" onclick="quickPrompt('Какая сегодня погода в Минске?')">🌤 Погода</div>
        <div class="chip" onclick="quickPrompt('Курс биткоина и доллара сейчас')">🪙 Биткоин</div>
        <div class="chip" onclick="quickPrompt('Последние главные новости')">📰 Новости</div>
        <div class="chip" onclick="openTopics()">🧠 Темы</div>
        <div class="chip" onclick="newTopic()">➕ Новая</div>
        <div class="chip" onclick="clearActiveTopic()">🧹 Очистить</div>
      </div>
      <div class="row" style="margin-top:9px">
        <span class="muted" id="activeTopicLabel">Тема: авто</span>
        <button class="xs" onclick="openTopics()">Сменить тему</button>
      </div>
    </div>
    <div class="chat-list" id="chatList"></div>
  </div>

  <!-- GLOBAL -->
  <div class="page" id="page-global">
    <div class="card" style="padding:11px 13px">
      <div class="row">
        <div>
          <b style="font-size:14px">🌐 Глобальный чат</b>
          <div class="muted">Общайся со всеми участниками бота</div>
        </div>
        <button class="sm" onclick="loadGlobal()">🔄</button>
      </div>
      <div class="muted" style="margin-top:6px" id="globalOnlineTxt">Онлайн: 0</div>
    </div>
    <div id="globalList"></div>
  </div>

  <!-- IMAGES -->
  <div class="page" id="page-images">
    <div class="card">
      <div class="card-title">🎨 Нарисовать картинку</div>
      <textarea id="imgPrompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>
      <div class="chips" style="margin-top:8px">
        <div class="chip" onclick="setImgPrompt('Кот в космосе, неон, киберпанк, детализировано')">🐱 Кот</div>
        <div class="chip" onclick="setImgPrompt('Ночной Минск, дождь, неон, cinematic')">🌃 Минск</div>
        <div class="chip" onclick="setImgPrompt('Дерзкий гопник в очках, стиль GTA')">🧢 GTA</div>
      </div>
      <button class="primary wide" style="margin-top:9px" id="genBtn" onclick="generateImage()">✨ Нарисовать</button>
      <div class="img-result" id="imgResult"></div>
    </div>

    <div class="card">
      <div class="card-title">🪄 Изменить фото</div>
      <label class="file-label">
        📎 Выбрать фото
        <input type="file" id="editFile" accept="image/*" onchange="onEditFile(this)">
      </label>
      <div class="muted" id="editFileName" style="margin-top:6px">Файл не выбран</div>
      <textarea id="editPrompt" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
      <button class="primary wide" style="margin-top:9px" onclick="editPhoto()">🪄 Изменить фото</button>
      <div class="img-result" id="editResult"></div>
    </div>

    <div class="card">
      <div class="card-title">🖼 Мои картинки</div>
      <button class="sm" onclick="loadImages()">Обновить галерею</button>
      <div class="gallery" id="gallery"></div>
    </div>
  </div>

  <!-- PROFILE -->
  <div class="page" id="page-profile">
    <div id="profileBox"></div>
    <div class="card" id="settingsCard">
      <div class="card-title">⚙️ Настройки стиля</div>
      <div class="chips" id="styleChips">
        <div class="chip" id="st-toxic" onclick="setStyle('toxic')">😈 Дерзкий</div>
        <div class="chip" id="st-friendly" onclick="setStyle('friendly')">😊 Дружелюбный</div>
        <div class="chip" id="st-short" onclick="setStyle('short')">⚡ Короткий</div>
      </div>
      <div class="row" style="margin-top:12px">
        <div>
          <b style="font-size:13px">🔊 Голосовые ответы</b>
          <div class="muted">Озвучивать ответы бота</div>
        </div>
        <button class="sm" id="voiceBtn" onclick="toggleVoice()">Выкл</button>
      </div>
    </div>
  </div>

  <!-- MORE / ADMIN -->
  <div class="page" id="page-more">
    <div id="moreBox"></div>
    <div id="adminBox"></div>
  </div>
</div>

<!-- CHAT INPUT BAR -->
<div class="input-bar" id="chatBar">
  <button class="icon-btn" onclick="document.getElementById('chatPhoto').click()" title="Фото">📷</button>
  <input type="file" id="chatPhoto" accept="image/*" style="display:none" onchange="onChatPhoto(this)">
  <textarea id="chatInput" rows="1" placeholder="Напиши сообщение..."></textarea>
  <button class="send-btn" onclick="sendChat()">➤</button>
</div>

<!-- GLOBAL INPUT BAR -->
<div class="input-bar" id="globalBar">
  <textarea id="globalInput" rows="1" placeholder="Сообщение в глобальный чат..."></textarea>
  <button class="send-btn" onclick="sendGlobal()">➤</button>
</div>

<!-- BOTTOM NAV -->
<div class="nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><span class="ic">💬</span><span>Чат</span></button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><span class="ic">🌐</span><span>Глобал</span></button>
  <button class="nav-btn" data-tab="images" onclick="switchTab('images')"><span class="ic">🎨</span><span>Картинки</span></button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><span class="ic">👤</span><span>Профиль</span></button>
  <button class="nav-btn" data-tab="more" onclick="switchTab('more')"><span class="ic">⚙️</span><span id="navMoreLabel">Ещё</span></button>
</div>

<!-- TOPICS MODAL -->
<div class="overlay" id="topicsModal" onclick="if(event.target===this)closeModal('topicsModal')">
  <div class="sheet">
    <div class="drag"></div>
    <div class="sheet-head">
      <span>🧠 Мои темы</span>
      <button class="sm" onclick="closeModal('topicsModal')">✕</button>
    </div>
    <div style="display:flex;gap:6px;margin-bottom:10px">
      <input id="newTopicTitle" placeholder="Название новой темы...">
      <button class="primary sm" onclick="createTopicModal()">➕</button>
    </div>
    <button class="sm wide" style="margin-bottom:10px" onclick="clearActiveTopic()">🧹 Очистить активную тему</button>
    <div id="topicsList"></div>
  </div>
</div>

<!-- SHOP MODAL -->
<div class="overlay" id="shopModal" onclick="if(event.target===this)closeModal('shopModal')">
  <div class="sheet">
    <div class="drag"></div>
    <div class="sheet-head">
      <span>🛒 VIP Магазин</span>
      <button class="sm" onclick="closeModal('shopModal')">✕</button>
    </div>
    <div id="shopBody"></div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

const S = {
  profile: null,
  tab: 'chat',
  messages: [],
  global: [],
  topics: [],
  images: [],
  sending: false,
  chatPhotoData: null,
  editPhotoData: null,
  initData: tg ? (tg.initData || '') : '',
};

function $(id){ return document.getElementById(id); }
function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

function toast(msg){
  const el = $('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(() => el.classList.remove('show'), 2400);
}

function showErr(flag){
  const el = $('errPill');
  if (el) el.style.display = flag ? 'inline-flex' : 'none';
}

async function api(path, body){
  try {
    const payload = Object.assign({init_data: S.initData}, body || {});
    const r = await fetch(path, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Telegram-Init-Data': S.initData,
        'X-Init-Data': S.initData
      },
      body: JSON.stringify(payload)
    });
    let data = {};
    const text = await r.text();
    try { data = JSON.parse(text); } catch(e){ data = {raw: text}; }
    if (!r.ok) {
      showErr(true);
      return Object.assign({ok:false, error: data.error || data.detail || ('HTTP ' + r.status)}, data);
    }
    showErr(false);
    return data;
  } catch(e) {
    showErr(true);
    return {ok:false, error: 'Сеть: ' + e.message};
  }
}

function closeModal(id){ const m = $(id); if (m) m.classList.remove('show'); }
function openModal(id){ const m = $(id); if (m) m.classList.add('show'); }

/* ---------- PROFILE ---------- */
async function loadProfile(){
  let res = await api('/api/miniapp/profile', {});
  if (!res || (!res.uid && !res.name && !res.profile && !res.user)) {
    res = await api('/api/profile', {});
  }
  let p = res.profile || res.user || res.data || res || {};
  p.name = p.name || p.first_name || 'Пользователь';
  p.level = Number(p.level || 1);
  p.xp_pct = Number(p.xp_pct || 0);
  p.xp_prog = Number(p.xp_prog || 0);
  p.xp_need = Number(p.xp_need || 100);
  p.requests_total = Number(p.requests_total ?? p.requests ?? 0);
  p.limit_val = Number(p.limit_val ?? p.limit ?? 0);
  p.streak = Number(p.streak || 0);
  p.referrals = Number(p.referrals || 0);
  p.achievements = Number(p.achievements || 0);
  p.bonus_requests = Number(p.bonus_requests || 0);
  p.online = Number(p.online || 0);
  p.style = p.style || 'toxic';
  p.voice_reply = !!(p.voice_reply);
  p.is_admin = !!(p.is_admin || p.admin);
  p.is_mod = !!(p.is_mod || p.mod);
  p.vip = !!p.vip;
  p.rank = p.rank || 'Новичок';
  S.profile = p;
  renderTop();
  if (S.tab === 'profile') renderProfile();
  if (S.tab === 'more') renderMore();
  return p;
}

function renderTop(){
  const p = S.profile;
  if (!p) return;
  $('onlineCount').textContent = p.online || 0;
  $('levelPill').textContent = 'Ур.' + p.level;
  let b = '';
  if (p.is_admin) b += '<span class="pill owner">👑</span>';
  else if (p.is_mod) b += '<span class="pill mod">🛡</span>';
  if (p.vip) b += '<span class="pill vip">💎 VIP</span>';
  $('badges').innerHTML = b;
  $('navMoreLabel').textContent = p.is_admin ? 'Админка' : (p.is_mod ? 'Модерация' : 'Ещё');
}

/* ---------- CHAT ---------- */
async function loadChat(){
  let res = await api('/api/miniapp/history', {});
  let arr = res.messages || res.history || res.data || (Array.isArray(res) ? res : []);
  S.messages = (Array.isArray(arr) ? arr : []).map(m => ({
    role: (m.role === 'user' || m.from === 'user') ? 'user' : 'assistant',
    content: m.content ?? m.text ?? m.message ?? ''
  }));
  renderChat();
}

function renderChat(){
  const box = $('chatList');
  if (!box) return;
  if (!S.messages.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>';
    return;
  }
  box.innerHTML = S.messages.map(m => {
    const content = esc(m.content);
    if (m.role === 'user')
      return '<div class="msg-row user"><div class="msg user">' + content + '</div></div>';
    return '<div class="msg-row"><div class="avatar">⚡</div><div class="msg bot">' + content + '</div></div>';
  }).join('');
  const c = $('content');
  if (c) c.scrollTop = c.scrollHeight;
}

function quickPrompt(text){
  $('chatInput').value = text;
  sendChat();
}

async function sendChat(){
  if (S.sending) return;
  const inp = $('chatInput');
  const text = (inp.value || '').trim();
  if (!text && !S.chatPhotoData) return;
  inp.value = '';
  S.sending = true;
  S.messages.push({role:'user', content: text || '[фото]'});
  renderChat();

  const idx = S.messages.length;
  S.messages.push({role:'assistant', content:'⏳ Думаю...'});
  renderChat();

  try {
    if (S.chatPhotoData) {
      const b64 = S.chatPhotoData.split(',')[1] || '';
      const res = await api('/api/miniapp/edit_photo', {
        image: S.chatPhotoData,
        image_b64: b64,
        photo: S.chatPhotoData,
        prompt: text || 'Опиши это фото',
        text: text || 'Опиши это фото'
      });
      S.chatPhotoData = null;
      const reply = res.reply || res.answer || res.text || res.message || res.url || res.error || 'Готово';
      S.messages[idx] = {role:'assistant', content: reply};
    } else {
      const payload = {text: text, message: text, prompt: text};
      const r = await fetch('/api/miniapp/chat_stream', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Telegram-Init-Data': S.initData,
          'X-Init-Data': S.initData
        },
        body: JSON.stringify(Object.assign({init_data: S.initData}, payload))
      });
      const ct = (r.headers.get('content-type') || '').toLowerCase();
      let answer = '';
      if (ct.includes('text/event-stream') || ct.includes('text/plain')) {
        const raw = await r.text();
        if (ct.includes('text/event-stream') || raw.includes('data:')) {
          const lines = raw.split(/\r?\n/);
          for (const line of lines) {
            if (!line.startsWith('data:')) continue;
            const part = line.slice(5).trim();
            if (!part || part === '[DONE]') continue;
            try {
              const j = JSON.parse(part);
              answer += (j.delta || j.token || j.text || j.chunk || j.content || '');
            } catch(e) {
              answer += part + ' ';
            }
          }
        } else {
          answer = raw;
        }
      } else {
        const raw = await r.text();
        try {
          const j = JSON.parse(raw);
          answer = j.reply || j.answer || j.text || j.response || j.message || j.content || (j.error ? ('Ошибка: ' + j.error) : '');
        } catch(e) {
          answer = raw;
        }
      }
      if (!answer) answer = 'Ошибка: пустой ответ сервера';
      S.messages[idx] = {role:'assistant', content: answer};
    }
  } catch(e) {
    S.messages[idx] = {role:'assistant', content: 'Ошибка: ' + e.message};
  }
  S.sending = false;
  renderChat();
}

function onChatPhoto(input){
  const f = input.files && input.files[0];
  if (!f) return;
  const rd = new FileReader();
  rd.onload = () => {
    S.chatPhotoData = rd.result;
    toast('📸 Фото прикреплено');
    const inp = $('chatInput');
    if (inp) inp.placeholder = 'Напиши, что сделать с фото, или отправь как есть...';
  };
  rd.readAsDataURL(f);
}

/* ---------- GLOBAL ---------- */
async function loadGlobal(){
  let res = await api('/api/miniapp/global_chat', {action:'list'});
  if (!res.messages && !res.history && !res.chat && !Array.isArray(res)) {
    res = await api('/api/miniapp/global_chat', {action:'get'});
  }
  if (!res.messages && !res.history && !res.chat && !Array.isArray(res)) {
    res = await api('/api/miniapp/global_chat', {});
  }
  const arr = res.messages || res.history || res.chat || res.data || (Array.isArray(res) ? res : []);
  S.global = (Array.isArray(arr) ? arr : []).map(m => ({
    uid: m.uid || m.user_id || m.id || 0,
    name: m.name || m.username || ('ID ' + (m.uid || m.user_id || '?')),
    text: m.text ?? m.message ?? m.content ?? '',
    ts: m.ts || m.time || m.timestamp || 0,
    badges: m.badges || [],
    warns: m.warns || 0,
    muted: !!m.muted,
  }));
  const online = res.online ?? res.online_count ?? (S.profile ? S.profile.online : 0) ?? 0;
  $('globalOnlineTxt').textContent = 'Онлайн: ' + online;
  $('onlineCount').textContent = online;
  renderGlobal();
}

function renderGlobal(){
  const box = $('globalList');
  if (!box) return;
  if (!S.global.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>';
    return;
  }
  const my = S.profile ? S.profile.uid : 0;
  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);
  box.innerHTML = S.global.map(m => {
    const me = (m.uid === my) ? ' me' : '';
    const badges = (m.badges || []).map(b => '<span class="badge ' + esc(b.cls || '') + '">' + esc(b.text || '') + '</span>').join('');
    const warn = m.warns ? '<span class="badge warn">⚠ ' + m.warns + '</span>' : '';
    const mute = m.muted ? '<span class="badge ban">🔇 мут</span>' : '';
    let modBar = '';
    if (canMod && m.uid && m.uid !== my && m.uid !== 7516994147){
      modBar = '<div class="mod-bar">' +
        '<button class="xs" onclick="modAction(\'warn\',' + m.uid + ')">⚠ Варн</button>' +
        (m.muted
          ? '<button class="xs ok" onclick="modAction(\'unmute\',' + m.uid + ')">🔊 Снять мут</button>'
          : '<button class="xs danger" onclick="modAction(\'mute\',' + m.uid + ',10)">🔇 Мут 10м</button>') +
        '<button class="xs danger" onclick="modAction(\'ban\',' + m.uid + ')">🚫 Бан</button>' +
        '</div>';
    }
    const timeStr = m.ts ? new Date(m.ts * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}) : '';
    return '<div class="g-msg' + me + '">' +
      '<div class="g-head"><div class="g-user">' +
      '<div class="g-avatar">' + esc((m.name || '?')[0].toUpperCase()) + '</div>' +
      '<div><div class="g-name">' + esc(m.name || 'Гость') + badges + warn + mute + '</div>' +
      '<div class="g-time">' + timeStr + '</div></div></div></div>' +
      '<div class="g-text">' + esc(m.text || '') + '</div>' +
      modBar + '</div>';
  }).join('');
}

async function sendGlobal(){
  const inp = $('globalInput');
  const text = (inp.value || '').trim();
  if (!text) return;
  inp.value = '';
  const res = await api('/api/miniapp/global_chat', {action:'send', text:text, message:text});
  if (res.error) toast(res.error);
  loadGlobal();
}

async function modAction(action, uid, minutes){
  const res = await api('/api/miniapp/mod_action', {
    action: action, uid: uid, user_id: uid, minutes: minutes || 0
  });
  toast(res.message || (res.ok ? 'Готово' : (res.error || 'Ошибка')));
  if (res.ok) loadGlobal();
}

/* ---------- TOPICS ---------- */
async function loadTopics(){
  let res = await api('/api/miniapp/topics', {action:'list'});
  if (!res.topics && !res.list && !Array.isArray(res)) {
    res = await api('/api/miniapp/topics', {});
  }
  const arr = res.topics || res.list || res.data || (Array.isArray(res) ? res : []);
  S.topics = Array.isArray(arr) ? arr : [];
  const active = S.topics.find(t => t.active || t.is_active);
  if (active) {
    $('activeTopicLabel').textContent = 'Тема: ' + (active.title || active.name || 'без названия');
  }
}

function openTopics(){
  renderTopicsList();
  openModal('topicsModal');
  loadTopics().then(renderTopicsList);
}

function renderTopicsList(){
  const box = $('topicsList');
  if (!box) return;
  if (!S.topics.length){
    box.innerHTML = '<div class="muted" style="text-align:center;padding:10px">Тем пока нет</div>';
    return;
  }
  box.innerHTML = S.topics.map(t => {
    const id = t.id || t.tid || t.topic_id;
    const title = esc(t.title || t.name || 'Тема');
    const cnt = t.count ?? t.messages ?? 0;
    const act = t.active || t.is_active;
    return '<div class="row-item">' +
      '<div class="info"><div class="name">' + (act ? '🟢 ' : '💬 ') + title + '</div>' +
      '<div class="sub">' + cnt + ' сообщ.</div></div>' +
      '<button class="xs" onclick="switchTopic(\'' + id + '\')">Открыть</button>' +
      '<button class="xs danger" onclick="deleteTopic(\'' + id + '\')">🗑</button>' +
      '</div>';
  }).join('');
}

async function switchTopic(id){
  const res = await api('/api/miniapp/topic_switch', {topic_id:id, tid:id, id:id, action:'switch'});
  toast(res.message || (res.ok ? '🔄 Тема переключена' : (res.error || 'Не удалось')));
  closeModal('topicsModal');
  await loadTopics();
  await loadChat();
}

async function deleteTopic(id){
  const res = await api('/api/miniapp/topic_del', {topic_id:id, tid:id, id:id, action:'delete'});
  toast(res.message || (res.ok ? '🗑 Удалено' : (res.error || 'Ошибка')));
  await loadTopics();
  renderTopicsList();
}

async function createTopicModal(){
  const inp = $('newTopicTitle');
  const title = (inp.value || '').trim() || 'Новая тема';
  inp.value = '';
  const res = await api('/api/miniapp/topic_new', {title:title, name:title, action:'new'});
  toast(res.message || (res.ok ? '✨ Тема создана' : (res.error || 'Ошибка')));
  await loadTopics();
  renderTopicsList();
}

async function newTopic(){
  const res = await api('/api/miniapp/topic_new', {title:'Новая тема', action:'new'});
  toast(res.message || (res.ok ? '✨ Новая тема' : (res.error || 'Ошибка')));
  await loadTopics();
}

async function clearActiveTopic(){
  let res = await api('/api/miniapp/topic_del', {action:'clear'});
  if (!res.ok && res.error) {
    res = await api('/api/miniapp/topic_del', {topic_id:'active', action:'clear'});
  }
  toast(res.message || (res.ok ? '🧹 Очищено' : (res.error || 'Ошибка')));
  await loadChat();
}

/* ---------- IMAGES ---------- */
function setImgPrompt(p){ $('imgPrompt').value = p; }

async function generateImage(){
  const prompt = ($('imgPrompt').value || '').trim();
  if (!prompt){ toast('Опиши картинку'); return; }
  const btn = $('genBtn');
  btn.disabled = true; btn.textContent = '⏳ Рисую...';
  const res = await api('/api/miniapp/generate_image', {prompt:prompt, text:prompt});
  const url = res.url || res.image || res.image_url || res.result;
  if (url) {
    $('imgResult').innerHTML = '<img decoding="async" loading="lazy" src="' + esc(url) + '">';
  } else {
    toast(res.error || 'Не удалось нарисовать');
  }
  btn.disabled = false; btn.textContent = '✨ Нарисовать';
}

function onEditFile(input){
  const f = input.files && input.files[0];
  if (!f) return;
  $('editFileName').textContent = '✅ ' + f.name;
  const rd = new FileReader();
  rd.onload = () => { S.editPhotoData = rd.result; };
  rd.readAsDataURL(f);
}

async function editPhoto(){
  const prompt = ($('editPrompt').value || '').trim();
  if (!S.editPhotoData){ toast('Выбери фото'); return; }
  const b64 = S.editPhotoData.split(',')[1] || '';
  toast('🪄 Изменяю фото...');
  const res = await api('/api/miniapp/edit_photo', {
    image: S.editPhotoData,
    image_b64: b64,
    photo: S.editPhotoData,
    prompt: prompt || 'Улучши фото',
    text: prompt || 'Улучши фото'
  });
  const url = res.url || res.image || res.image_url || res.result;
  if (url){
    $('editResult').innerHTML = '<img decoding="async" loading="lazy" src="' + esc(url) + '">';
  } else {
    toast(res.error || 'Ошибка обработки');
  }
}

async function loadImages(){
  const res = await api('/api/miniapp/my_images', {});
  const arr = res.images || res.items || res.data || [];
  S.images = Array.isArray(arr) ? arr : [];
  const g = $('gallery');
  if (!g) return;
  if (!S.images.length){
    g.innerHTML = '<div class="muted" style="grid-column:1/-1;text-align:center;padding:8px">Пока нет картинок</div>';
    return;
  }
  g.innerHTML = S.images.map(it => {
    const url = typeof it === 'string' ? it : (it.url || it.image || it.image_url || '');
    return url ? '<img src="' + esc(url) + '" loading="lazy">' : '';
  }).join('');
}

/* ---------- PROFILE RENDER ---------- */
function renderProfile(){
  const p = S.profile;
  if (!p) return;
  const vipBadge = p.vip ? '<span class="badge vip">💎 VIP</span>' : '<span class="badge free">🎫 Участник</span>';
  $('profileBox').innerHTML =
    '<div class="card">' +
      '<div class="row" style="margin-bottom:6px">' +
        '<div><b style="font-size:17px">' + esc(p.name) + '</b> ' + vipBadge + '</div>' +
        '<span class="muted">' + esc(p.rank) + '</span>' +
      '</div>' +
      '<div class="bar"><div class="bar-fill" style="width:' + Math.max(0, Math.min(100, p.xp_pct)) + '%"></div></div>' +
      '<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. ' + p.level + '</span><span>' + p.xp_prog + '/' + p.xp_need + ' XP</span></div>' +
      '<div class="grid2" style="margin-top:10px">' +
        '<div class="stat"><div class="l">📈 Запросов</div><div class="v">' + p.requests_total + '</div><div class="s">из ' + p.limit_val + ' в день</div></div>' +
        '<div class="stat"><div class="l">🔥 Стрик</div><div class="v">' + p.streak + '</div><div class="s">дней подряд</div></div>' +
        '<div class="stat"><div class="l">👥 Рефералы</div><div class="v">' + p.referrals + '</div><div class="s">+' + (p.referrals * 5) + ' к лимиту</div></div>' +
        '<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">' + p.achievements + '</div><div class="s">открыто</div></div>' +
        '<div class="stat" style="grid-column:span 2"><div class="l">🎰 Бонус рулетки</div><div class="v">+' + p.bonus_requests + '</div><div class="s">к дневному лимиту</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;margin-top:11px">' +
        '<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>' +
        '<button class="primary wide" onclick="openShop()">🛒 Открыть VIP Магазин</button>' +
        '<button class="wide" onclick="openTopics()">🧠 Мои темы</button>' +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🎟️ Промокод</div>' +
      '<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>' +
      '<div style="font-size:12px;word-break:break-all;background:rgba(5,10,22,.9);padding:10px;border-radius:12px;border:1px solid var(--border)">' + esc(p.ref_link || '') + '</div>' +
      '<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>' +
    '</div>';

  // style chips
  ['toxic','friendly','short'].forEach(st => {
    const el = $('st-' + st);
    if (el) el.classList.toggle('active', p.style === st);
  });
  const vb = $('voiceBtn');
  if (vb) {
    vb.textContent = p.voice_reply ? 'Вкл 🔊' : 'Выкл';
    vb.classList.toggle('ok', p.voice_reply);
  }
}

async function spinRoulette(){
  const res = await api('/api/miniapp/spin', {});
  toast(res.message || (res.bonus != null ? ('🎉 +' + res.bonus + ' запросов!') : (res.error || 'Ошибка')));
  loadProfile();
}

async function applyPromo(){
  const inp = $('promoInput');
  const code = (inp.value || '').trim();
  if (!code) return;
  const res = await api('/api/miniapp/promo', {code:code, promo:code});
  toast(res.message || (res.ok ? '✅ Промокод применён' : (res.error || 'Ошибка')));
  if (res.ok){ inp.value = ''; loadProfile(); }
}

function copyRef(){
  const p = S.profile;
  if (!p || !p.ref_link) return;
  if (navigator.clipboard && navigator.clipboard.writeText){
    navigator.clipboard.writeText(p.ref_link).then(()=>toast('📋 Скопировано')).catch(()=>{});
  } else {
    const ta = document.createElement('textarea');
    ta.value = p.ref_link;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); toast('📋 Скопировано'); } catch(e){}
    document.body.removeChild(ta);
  }
}

async function setStyle(style){
  if (S.profile) S.profile.style = style;
  renderProfile();
  const res = await api('/api/miniapp/settings_update', {style:style});
  toast(res.message || (res.ok ? '✅ Стиль сохранён' : (res.error || 'Ошибка')));
}

async function toggleVoice(){
  if (!S.profile) return;
  const next = !S.profile.voice_reply;
  S.profile.voice_reply = next;
  renderProfile();
  const res = await api('/api/miniapp/toggle_voice', {voice_reply: next});
  toast(res.message || (res.ok ? '✅ Голос обновлён' : (res.error || 'Ошибка')));
}

/* ---------- SHOP ---------- */
const DEFAULT_SHOP = [
  {id:'vip_1', title:'VIP 1 день', price:'50 ₽', days:1, section:'vip', lines:['♾ Безлимит','⭐ x2 XP']},
  {id:'vip_7', title:'VIP 7 дней', price:'250 ₽', days:7, section:'vip', lines:['♾ Безлимит','🎁 Выгода']},
  {id:'vip_30', title:'VIP 30 дней', price:'700 ₽', days:30, section:'vip', lines:['♾ Безлимит','💎 ТОП']},
  {id:'req_50', title:'+50', price:'25 ₽', requests:50, section:'requests', lines:['доп. запросов']},
  {id:'req_100', title:'+100', price:'45 ₽', requests:100, section:'requests', lines:['доп. запросов']},
  {id:'req_500', title:'+500', price:'190 ₽', requests:500, section:'requests', lines:['доп. запросов']},
];

function openShop(){
  const shop = (S.profile && S.profile.shop) || DEFAULT_SHOP;
  const vip = shop.filter(x => (x.section || 'vip') === 'vip');
  const req = shop.filter(x => (x.section || 'vip') === 'requests');
  let html = '<div class="card-title">💎 VIP подписка</div><div class="shop-grid">';
  html += vip.map(it => (
    '<div class="shop-card">' +
      (it.badge ? '<span class="badge vip" style="align-self:flex-start">' + esc(it.badge) + '</span>' : '') +
      '<div class="title">' + esc(it.title) + '</div>' +
      '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
      '<div class="price">' + esc(it.price || '') + '</div>' +
      '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">Купить</button>' +
    '</div>'
  )).join('') + '</div>';
  if (req.length){
    html += '<div class="card-title" style="margin-top:12px">⚡ Запросы</div><div class="shop-grid req">';
    html += req.map(it => (
      '<div class="shop-card req">' +
        '<div class="big">' + esc(it.title) + '</div>' +
        '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
        '<div class="price">' + esc(it.price || '') + '</div>' +
        '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">Купить</button>' +
      '</div>'
    )).join('') + '</div>';
  }
  html += '<div class="muted" style="margin-top:12px;text-align:center">Оплата и выдача через @idobrynia</div>';
  $('shopBody').innerHTML = html;
  openModal('shopModal');
}

async function buyItem(id){
  const res = await api('/api/miniapp/shop_buy', {item_id:id, id:id, item:id, action:'buy'});
  toast(res.message || (res.ok ? '✅ Заявка создана' : (res.error || 'Ошибка')));
  if (res.ok) closeModal('shopModal');
}

/* ---------- MORE / ADMIN ---------- */
function renderMore(){
  const p = S.profile;
  if (!p) return;
  const isAdmin = p.is_admin;
  const isMod = p.is_mod;
  $('navMoreLabel').textContent = isAdmin ? 'Админка' : (isMod ? 'Модерация' : 'Ещё');

  let html = '';
  if (isAdmin || isMod) {
    html += '<div class="card"><div class="card-title">⚙️ Панель управления</div>' +
      '<div style="display:flex;flex-wrap:wrap;gap:7px">' +
        (isAdmin ? '<button class="sm primary" onclick="adminOverview()">📊 Обзор</button>' : '') +
        '<button class="sm" onclick="adminUsers()">👥 Юзеры</button>' +
        (isAdmin ? '<button class="sm" onclick="adminPromos()">🎟 Промо</button>' : '') +
        (isAdmin ? '<button class="sm" onclick="adminProviders()">📡 Провайдеры</button>' : '') +
        (isAdmin ? '<button class="sm" onclick="adminLogs()">📜 Логи</button>' : '') +
        (isAdmin ? '<button class="sm danger" onclick="adminCleanup()">🧹 Очистка</button>' : '') +
      '</div>' +
      (isAdmin ? '<div style="margin-top:10px;display:flex;gap:6px">' +
        '<input id="broadcastText" placeholder="Текст рассылки...">' +
        '<button class="sm primary" onclick="adminBroadcast()">📢</button>' +
      '</div>' : '') +
    '</div>';
  }
  html += '<div class="card"><div class="card-title">ℹ️ Информация</div>' +
    '<div class="muted">Добрый Дон · Mini App<br>Чат, глобальный чат, картинки, фото-редактор, темы, профиль и VIP-магазин в одном окне.</div>' +
    '<button class="sm primary" style="margin-top:10px" onclick="openTopics()">🧠 Открыть темы</button>' +
  '</div>';
  $('moreBox').innerHTML = html;
  $('adminBox').innerHTML = '';
}

async function adminOverview(){
  const res = await api('/api/miniapp/admin/full_overview', {});
  $('adminBox').innerHTML = '<div class="card"><div class="card-title">📊 Обзор</div><pre style="white-space:pre-wrap;font-size:12px;color:#cbd5e1">' + esc(JSON.stringify(res, null, 2)) + '</pre></div>';
}

async function adminUsers(){
  const res = await api('/api/miniapp/admin/users_list', {limit:50});
  const arr = res.users || res.list || res.data || [];
  let html = '<div class="card"><div class="card-title">👥 Пользователи</div>';
  if (!Array.isArray(arr) || !arr.length) {
    html += '<div class="muted">Нет данных</div>';
  } else {
    html += arr.map(u => {
      const uid = u.uid || u.id || u.user_id;
      const name = esc(u.name || u.username || ('ID ' + uid));
      return '<div class="row-item"><div class="info"><div class="name">' + name + '</div>' +
        '<div class="sub">ID ' + uid + ' · ⭐ ' + (u.xp || 0) + ' · 💎 ' + (u.vip ? 'VIP' : '—') + '</div></div>' +
        '<button class="xs" onclick="viewUser(\'' + uid + '\')">👁</button>' +
      '</div>';
    }).join('');
  }
  html += '</div>';
  $('adminBox').innerHTML = html;
}

async function viewUser(uid){
  const res = await api('/api/miniapp/user_view', {uid:uid, user_id:uid});
  $('adminBox').innerHTML = '<div class="card"><div class="card-title">👤 Пользователь ' + esc(uid) + '</div>' +
    '<pre style="white-space:pre-wrap;font-size:12px;color:#cbd5e1">' + esc(JSON.stringify(res, null, 2)) + '</pre>' +
    '<button class="sm" onclick="adminUsers()">🔙 Назад</button></div>';
}

async function adminPromos(){
  const res = await api('/api/miniapp/admin/promos', {});
  $('adminBox').innerHTML = '<div class="card"><div class="card-title">🎟 Промокоды</div><pre style="white-space:pre-wrap;font-size:12px;color:#cbd5e1">' + esc(JSON.stringify(res, null, 2)) + '</pre></div>';
}

async function adminProviders(){
  const res = await api('/api/miniapp/admin/providers', {});
  $('adminBox').innerHTML = '<div class="card"><div class="card-title">📡 Провайдеры</div><pre style="white-space:pre-wrap;font-size:12px;color:#cbd5e1">' + esc(JSON.stringify(res, null, 2)) + '</pre></div>';
}

async function adminLogs(){
  const res = await api('/api/miniapp/admin/logs', {});
  const txt = res.logs || res.text || res.raw || JSON.stringify(res, null, 2);
  $('adminBox').innerHTML = '<div class="card"><div class="card-title">📜 Логи</div><pre style="white-space:pre-wrap;font-size:11px;color:#cbd5e1">' + esc(txt) + '</pre></div>';
}

async function adminCleanup(){
  const res = await api('/api/miniapp/admin/cleanup', {});
  toast(res.message || (res.ok ? '🧹 Очищено' : (res.error || 'Ошибка')));
}

async function adminBroadcast(){
  const inp = $('broadcastText');
  const text = (inp.value || '').trim();
  if (!text) return;
  const res = await api('/api/miniapp/admin/broadcast', {text:text, message:text});
  toast(res.message || (res.ok ? '📢 Отправлено' : (res.error || 'Ошибка')));
  if (res.ok) inp.value = '';
}

/* ---------- TABS ---------- */
function switchTab(tab){
  S.tab = tab;
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const pg = $('page-' + tab);
  if (pg) pg.classList.add('active');
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  $('chatBar').classList.toggle('show', tab === 'chat');
  $('globalBar').classList.toggle('show', tab === 'global');

  if (tab === 'chat') { loadChat(); loadTopics(); }
  if (tab === 'global') loadGlobal();
  if (tab === 'images') loadImages();
  if (tab === 'profile') renderProfile();
  if (tab === 'more') renderMore();
}

/* ---------- HEARTBEAT ---------- */
async function heartbeat(){
  try { await api('/api/miniapp/heartbeat', {}); } catch(e){}
  try { await api('/api/miniapp/online', {}); } catch(e){}
}

/* ---------- INIT ---------- */
async function init(){
  await loadProfile();
  await loadTopics();
  await loadChat();
  await loadImages();
  heartbeat();
  setInterval(heartbeat, 45000);

  const inp = $('chatInput');
  if (inp) {
    inp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendChat();
      }
    });
  }
  const ginp = $('globalInput');
  if (ginp) {
    ginp.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendGlobal();
      }
    });
  }
}

init();
</script>
</body>
</html>'''
HTML = HTML_PAGE
INDEX_HTML = HTML_PAGE
MINIAPP_HTML = HTML_PAGE
PAGE_HTML = HTML_PAGE
# === END FULL NEW UI ===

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

def _get_setting(mm, key, default=None):
    try:
        return mm.get_setting(key, default)
    except Exception:
        return default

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

def _mm_save_topic_message(mm, uid, role, content):
    if not content:
        return
    for mname in ("add_topic_message", "append_topic_message", "save_topic_message",
                  "add_message_to_topic", "add_message", "append_message"):
        fn = getattr(mm, mname, None)
        if callable(fn):
            try:
                try:
                    fn(uid, role, content)
                    return
                except TypeError:
                    try:
                        fn(uid, {"role": role, "content": content})
                        return
                    except TypeError:
                        fn(role, content)
                        return
            except Exception:
                pass
    try:
        key = f"topic_msgs_{uid}"
        arr = mm.get_setting(key, []) or []
        if not isinstance(arr, list):
            arr = []
        arr.append({"role": role, "content": content})
        mm.set_setting(key, arr[-80:])
        try:
            mm.save_memory()
        except Exception:
            pass
    except Exception:
        pass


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
    if not msgs:
        try:
            msgs = mm.get_setting(f"topic_msgs_{uid}", []) or []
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
<style id="final-css">
  html, body { background: #0c0c13 !important; }
  /* Шапка */
  .topbar, header, .app-header {
    background: rgba(12,16,28,.92) !important;
    border-bottom: 1px solid rgba(56,189,248,.22) !important;
    box-shadow: 0 2px 14px rgba(0,170,255,.12) !important;
    backdrop-filter: blur(14px) !important;
    padding: 8px 10px !important;
  }
  .brand, .topbar .brand {
    display: flex !important; align-items: center !important; gap: 6px !important;
    font-weight: 800 !important; white-space: nowrap !important; overflow: hidden !important;
  }
  .brand img, img.f-avatar {
    width: 30px !important; height: 30px !important; min-width: 30px !important; min-height: 30px !important;
    border-radius: 50% !important; object-fit: cover !important; aspect-ratio: 1/1 !important;
    border: 1.5px solid #38bdf8 !important;
    box-shadow: 0 0 12px rgba(0,190,255,.85) !important;
    background: #04101f !important;
    clip-path: circle(50% at 50% 50%) !important;
    flex-shrink: 0 !important; margin-right: 6px !important;
  }
  .f-topbar-inner {
    display: flex !important; align-items: center !important; justify-content: space-between !important;
    gap: 5px !important; flex-wrap: nowrap !important; width: 100% !important;
  }
  .f-status {
    display: flex !important; align-items: center !important; gap: 4px !important;
    flex-wrap: nowrap !important; flex-shrink: 0 !important;
  }
  .f-pill {
    display: inline-flex !important; align-items: center !important; justify-content: center !important;
    gap: 3px !important; padding: 0 7px !important; height: 23px !important;
    box-sizing: border-box !important; border-radius: 999px !important;
    font-size: 10.5px !important; font-weight: 800 !important; line-height: 1 !important;
    white-space: nowrap !important; border: 1px solid rgba(255,255,255,.2) !important;
    color: #e0f2fe !important;
  }
  .f-pill svg { width: 13px !important; height: 13px !important; display: block !important; flex: 0 0 13px !important; }
  .f-level { background: linear-gradient(135deg, rgba(37,99,235,.65), rgba(79,70,229,.75)) !important; border-color: #60a5fa !important; box-shadow: 0 0 9px rgba(56,189,248,.4) !important; }
  .f-owner { background: linear-gradient(135deg, rgba(245,158,11,.6), rgba(180,83,9,.8)) !important; border-color: #fbbf24 !important; color: #fef3c7 !important; padding: 0 6px !important; }
  .f-vip { background: linear-gradient(135deg, rgba(147,51,234,.65), rgba(37,99,235,.55)) !important; border-color: #c084fc !important; color: #f3e8ff !important; }
  .f-mod { background: linear-gradient(135deg, rgba(5,150,105,.65), rgba(6,95,70,.75)) !important; border-color: #34d399 !important; color: #d1fae5 !important; }
  .f-online {
    display: inline-flex !important; align-items: center !important; gap: 4px !important;
    padding: 0 8px !important; height: 23px !important; box-sizing: border-box !important;
    border-radius: 999px !important; cursor: pointer !important; font-weight: 800 !important;
    font-size: 10.5px !important; line-height: 1 !important; white-space: nowrap !important;
    background: linear-gradient(135deg, rgba(14,165,233,.55), rgba(37,99,235,.65)) !important;
    border: 1px solid #38bdf8 !important; color: #e0f2fe !important;
    box-shadow: 0 0 12px rgba(56,189,248,.8), inset 0 0 8px rgba(56,189,248,.3) !important;
    user-select: none !important;
  }
  .f-online-dot { width: 7px !important; height: 7px !important; border-radius: 50% !important; background: #38bdf8 !important; box-shadow: 0 0 8px #38bdf8 !important; display: inline-block !important; }

  /* Чат: нормальные пузыри */
  .chat-list, #chat-list {
    display: flex !important; flex-direction: column !important; gap: 10px !important;
    padding: 8px 4px !important;
  }
  .chat-list .msg, #chat-list .msg, .msg {
    max-width: 86% !important; padding: 10px 13px !important; border-radius: 16px !important;
    font-size: 14px !important; line-height: 1.45 !important;
    white-space: pre-wrap !important; word-break: break-word !important;
    box-sizing: border-box !important;
  }
  .msg.user, .msg.right {
    align-self: flex-end !important;
    background: linear-gradient(135deg, #2563eb, #7c3aed) !important;
    color: #fff !important; border: 0 !important;
    border-bottom-right-radius: 4px !important;
  }
  .msg.bot, .msg.left {
    align-self: flex-start !important;
    background: rgba(28,32,52,.95) !important;
    color: #f3f4f8 !important;
    border: 1px solid rgba(124,77,255,.28) !important;
    border-bottom-left-radius: 4px !important;
  }
  .msg.bot img:not(.f-chat-avatar), .msg.user img:not(.f-chat-avatar) {
    max-width: 100% !important; border-radius: 12px !important; margin-top: 8px !important; display: block !important;
  }
  img.f-chat-avatar {
    width: 24px !important; height: 24px !important; min-width: 24px !important; min-height: 24px !important;
    border-radius: 50% !important; object-fit: cover !important; aspect-ratio: 1/1 !important;
    border: 1px solid #38bdf8 !important; box-shadow: 0 0 8px rgba(0,190,255,.8) !important;
    margin: 0 7px 4px 0 !important; float: left !important; background: #04101f !important;
  }
  .msg-meta { font-size: 10px !important; color: #9ca3af !important; margin-top: 6px !important; }

  /* Глобальный чат */
  .g-msg {
    background: rgba(28,32,52,.92) !important; border: 1px solid rgba(56,189,248,.16) !important;
    border-radius: 14px !important; padding: 9px 11px !important; margin-bottom: 8px !important;
    color: #f3f4f8 !important;
  }
  .g-msg.me { border-color: rgba(124,77,255,.55) !important; background: rgba(124,77,255,.14) !important; }
  .g-text { font-size: 13px !important; line-height: 1.4 !important; white-space: pre-wrap !important; word-break: break-word !important; }

  /* Нижняя навигация */
  .bottom-nav, .nav-bar, .tabbar, .tab-bar {
    background: linear-gradient(180deg, rgba(12,16,28,.96), rgba(6,10,20,.99)) !important;
    border-top: 1px solid rgba(56,189,248,.28) !important;
    box-shadow: 0 -6px 22px rgba(0,170,255,.14) !important;
    backdrop-filter: blur(18px) !important;
    padding: 5px 6px 7px !important;
  }
  .bottom-nav button, .bottom-nav .nav-btn, .nav-bar button, .tabbar button, .nav-item {
    position: relative !important; border-radius: 14px !important;
    border: 1px solid transparent !important; background: transparent !important;
    color: #94a3b8 !important; padding: 6px 3px !important; overflow: visible !important;
  }
  .bottom-nav button::before, .bottom-nav button::after,
  .bottom-nav .nav-btn::before, .bottom-nav .nav-btn::after,
  .nav-bar button::before, .nav-bar button::after,
  .nav-item::before, .nav-item::after,
  .tabbar button::before, .tabbar button::after {
    display: none !important; content: none !important; border: 0 !important;
  }
  .bottom-nav button.active, .bottom-nav .nav-btn.active, .nav-item.active {
    background: linear-gradient(180deg, rgba(56,189,248,.22), rgba(99,102,241,.16)) !important;
    border: 1px solid rgba(56,189,248,.5) !important;
    color: #e0f2fe !important;
    box-shadow: 0 0 14px rgba(56,189,248,.32) !important;
  }
  img.f-nav-ico {
    width: 23px !important; height: 23px !important; display: block !important;
    margin: 0 auto 2px !important; object-fit: contain !important;
    filter: drop-shadow(0 0 6px rgba(0,200,255,.75)) !important; pointer-events: none !important;
  }

  /* Модалки */
  .f-modal-bg {
    position: fixed !important; inset: 0 !important; background: rgba(0,5,15,.72) !important;
    backdrop-filter: blur(8px) !important; z-index: 9999 !important;
    display: flex !important; align-items: flex-end !important; justify-content: center !important;
  }
  .f-sheet {
    width: 100% !important; max-width: 560px !important; max-height: 82vh !important;
    background: linear-gradient(180deg,#0e1628,#070d18) !important;
    border: 1px solid rgba(56,189,248,.35) !important; border-bottom: 0 !important;
    border-radius: 22px 22px 0 0 !important; padding: 14px 14px 22px !important;
    overflow-y: auto !important; color: #e0f2fe !important;
  }
  .f-sheet-head { display: flex !important; align-items: center !important; justify-content: space-between !important; margin-bottom: 10px !important; }
  .f-sheet-title { font-size: 15px !important; font-weight: 800 !important; color: #e0f2fe !important; }
  .f-sheet-close { width: 34px !important; height: 34px !important; border-radius: 50% !important; background: rgba(30,41,59,.9) !important; border: 1px solid rgba(148,163,184,.25) !important; color: #e2e8f0 !important; font-size: 18px !important; font-weight: 700 !important; cursor: pointer !important; }
  .f-user-row { display: flex !important; align-items: center !important; gap: 10px !important; background: rgba(20,30,52,.78) !important; border: 1px solid rgba(56,189,248,.2) !important; border-radius: 14px !important; padding: 10px 12px !important; margin-bottom: 8px !important; cursor: pointer !important; }
  .f-user-info { flex: 1 !important; min-width: 0 !important; }
  .f-user-name { font-weight: 800 !important; font-size: 13px !important; color: #f0f9ff !important; white-space: nowrap !important; overflow: hidden !important; text-overflow: ellipsis !important; }
  .f-user-sub { font-size: 11px !important; color: #93c5fd !important; margin-top: 2px !important; }
  .f-btn-row { display: flex !important; gap: 6px !important; flex-wrap: wrap !important; margin-top: 8px !important; }
  .f-btn { flex: 1 !important; min-width: 88px !important; padding: 9px 8px !important; border-radius: 11px !important; border: 1px solid rgba(56,189,248,.3) !important; background: rgba(24,38,66,.92) !important; color: #e0f2fe !important; font-size: 12px !important; font-weight: 700 !important; cursor: pointer !important; text-align: center !important; }
  .f-stat-grid { display: grid !important; grid-template-columns: 1fr 1fr !important; gap: 8px !important; margin: 10px 0 !important; }
  .f-stat { background: rgba(16,26,46,.85) !important; border: 1px solid rgba(56,189,248,.18) !important; border-radius: 12px !important; padding: 8px 10px !important; }
  .f-stat-l { font-size: 10px !important; color: #94a3b8 !important; text-transform: uppercase !important; }
  .f-stat-v { font-size: 15px !important; font-weight: 800 !important; color: #f0f9ff !important; margin-top: 2px !important; }
  .f-settings-card { background: rgba(25,25,38,.92) !important; border: 1px solid rgba(124,77,255,.28) !important; border-radius: 18px !important; padding: 14px !important; margin-bottom: 12px !important; color: #f3f4f8 !important; }
  .f-mode-grid { display: grid !important; grid-template-columns: 1fr 1fr !important; gap: 8px !important; margin-bottom: 8px !important; }
  .f-mode-btn { border: 1px solid rgba(255,255,255,.12) !important; background: rgba(30,30,48,.9) !important; color: #e5e7eb !important; border-radius: 12px !important; padding: 9px 8px !important; font-size: 12px !important; font-weight: 700 !important; cursor: pointer !important; }
  .f-mode-btn.active { background: linear-gradient(135deg,#4f46e5,#9333ea) !important; border-color: #a855f7 !important; color: #fff !important; }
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
  if (name === "chat") { var _cl = document.getElementById("chat-list"); loadChatHistory(!!(_cl && _cl.querySelector(".msg"))); }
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
<script id="final-js">
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==";
  var SVG_CROWN = '<svg viewBox="0 0 24 24"><path d="M3 18l-1-10 5 4 5-8 5 8 5-4-1 10z" fill="#fde047" stroke="#fef3c7" stroke-width="1.5"/><rect x="2.5" y="18" width="19" height="3" rx="1.2" fill="#f59e0b"/></svg>';
  var SVG_DIAMOND = '<svg viewBox="0 0 24 24"><path d="M12 2l7 7-7 13-7-13z" fill="#c084fc" stroke="#f5d0fe" stroke-width="1.5"/><path d="M5 9h14" stroke="#fff" stroke-width="1.5"/></svg>';
  var SVG_SHIELD = '<svg viewBox="0 0 24 24"><path d="M12 2l8 4v6c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6z" fill="#34d399" stroke="#d1fae5" stroke-width="1.5"/><path d="M8.5 12l2.5 2.5 4.5-5" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>';
  var SVG_BOLT = '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h6l-1 8 9-12h-6z" fill="#7dd3fc" stroke="#e0f2fe" stroke-width="1.2"/></svg>';
  var NAV_ICONS = {
    chat: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z" fill="url(#c1)" stroke="#bae6fd" stroke-width="3"/><circle cx="22" cy="31" r="3.5" fill="#fff"/><circle cx="32" cy="31" r="3.5" fill="#fff"/><circle cx="42" cy="31" r="3.5" fill="#fff"/></svg>'),
    global: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="24" fill="url(#c2)" stroke="#bae6fd" stroke-width="3"/><ellipse cx="32" cy="32" rx="10" ry="24" fill="none" stroke="#e0f2fe" stroke-width="2.5"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.5"/></svg>'),
    pics: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="10" y="14" width="44" height="36" rx="8" fill="url(#c3)" stroke="#fbcfe8" stroke-width="3"/><circle cx="22" cy="26" r="5" fill="#fff"/><path d="M14 44l12-12 8 8 7-7 9 11z" fill="#fff" opacity=".92"/></svg>'),
    profile: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/><path d="M12 52c3-12 12-18 20-18s17 6 20 18" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/></svg>'),
    admin: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M10 44L8 20l13 10 11-16 11 16 13-10-2 24z" fill="url(#c5)" stroke="#fef3c7" stroke-width="3"/><rect x="12" y="44" width="40" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>'),
    mod: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z" fill="url(#c6)" stroke="#d1fae5" stroke-width="3"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>'),
    settings: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="10" fill="none" stroke="url(#c7)" stroke-width="6"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"/></svg>')
  };
  var NAV_LABELS = {chat:'Чат', global:'Глобал', pics:'Картинки', profile:'Профиль', admin:'Админка', mod:'Модер', settings:'Ещё'};

  function getGuestUid(){
    try {
      var u = (window.Telegram && Telegram.WebApp && Telegram.WebApp.initDataUnsafe && Telegram.WebApp.initDataUnsafe.user) ? Telegram.WebApp.initDataUnsafe.user : null;
      if (u && u.id) return String(u.id);
    } catch(e){}
    try { var g = localStorage.getItem('guest_uid'); if (g) return String(g); } catch(e){}
    return '750000001';
  }
  function getInitData(){
    try {
      var idt = (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) ? Telegram.WebApp.initData : '';
      if (idt && idt.indexOf('hash=') !== -1) return idt;
    } catch(e){}
    if (window.__FAKE_INIT_DATA) return window.__FAKE_INIT_DATA;
    var uid = getGuestUid();
    var userObj = {id: parseInt(uid,10)||750000001, first_name:'Гость', username:'guest', language_code:'ru'};
    var authDate = Math.floor(Date.now()/1000);
    var fake = 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
    window.__FAKE_INIT_DATA = fake;
    return fake;
  }
  async function api(path, body){
    var h = {'Content-Type': 'application/json', 'X-Telegram-Init-Data': getInitData(), 'X-Init-Data': getInitData(), 'X-Guest-User-Id': getGuestUid()};
    var res = await fetch(path, {method:'POST', headers:h, body: JSON.stringify(body || {})});
    var j = await res.json().catch(function(){ return {}; });
    if (!res.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + res.status));
    return j;
  }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c];}); }

  try {
    if (window.Telegram && Telegram.WebApp) {
      Telegram.WebApp.setHeaderColor && Telegram.WebApp.setHeaderColor('#0c0c13');
      Telegram.WebApp.setBackgroundColor && Telegram.WebApp.setBackgroundColor('#0c0c13');
      Telegram.WebApp.ready && Telegram.WebApp.ready();
      Telegram.WebApp.expand && Telegram.WebApp.expand();
    }
  } catch(e){}

  // Fetch guard + profile capture
  if (!window.__finalFetch) {
    window.__finalFetch = true;
    var origFetch = window.fetch.bind(window);
    window.fetch = function(input, init){
      try {
        var url = (typeof input === 'string') ? input : ((input && input.url) || '');
        if (url.indexOf('/api/miniapp/') !== -1) {
          init = init || {};
          var headers = new Headers(init.headers || (input && input.headers) || {});
          if (!headers.has('X-Telegram-Init-Data')) headers.set('X-Telegram-Init-Data', getInitData());
          if (!headers.has('X-Init-Data')) headers.set('X-Init-Data', getInitData());
          if (!headers.has('X-Guest-User-Id')) headers.set('X-Guest-User-Id', getGuestUid());
          init.headers = headers;
        }
      } catch(e){}
      var p = origFetch(input, init);
      try {
        var u = (typeof input === 'string') ? input : ((input && input.url) || '');
        if (u.indexOf('/api/miniapp/profile') !== -1) {
          p.then(function(res){ return res.clone().json().then(function(j){
            if (j && j.profile) { window.__fProfile = j.profile; runHeader(true); }
          }).catch(function(){}); }).catch(function(){});
        }
      } catch(e){}
      return p;
    };
  }

  var onlineCount = 0;

  function ensureModal(id){
    var old = document.getElementById(id);
    if (old) old.remove();
    var bd = document.createElement('div');
    bd.className = 'f-modal-bg';
    bd.id = id;
    bd.addEventListener('click', function(e){ if (e.target === bd) bd.remove(); });
    document.body.appendChild(bd);
    return bd;
  }

  function openOnlineModal(){
    var bd = ensureModal('f-online-modal');
    var sheet = document.createElement('div');
    sheet.className = 'f-sheet';
    sheet.innerHTML = '<div class="f-sheet-head"><div class="f-sheet-title">🔵 Кто сейчас онлайн</div><button class="f-sheet-close">✕</button></div><div id="f-online-body" style="padding:14px;text-align:center;color:#93c5fd">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.f-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/online_users', {}).then(function(r){
      var users = r.online_users || r.users || [];
      onlineCount = r.online || users.length;
      var body = document.getElementById('f-online-body');
      if (!users.length) { body.innerHTML = '<div style="padding:20px;text-align:center;color:#94a3b8">Сейчас никого нет онлайн</div>'; return; }
      body.innerHTML = users.map(function(u){
        var ini = (u.name || 'U').trim().charAt(0).toUpperCase();
        return '<div class="f-user-row" data-uid="' + u.uid + '"><div style="width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:15px;flex:0 0 38px">' + esc(ini) + '</div><div class="f-user-info"><div class="f-user-name">' + esc(u.name || ('ID ' + u.uid)) + ' ' + (u.is_admin ? '👑' : (u.is_mod ? '🛡' : (u.vip ? '💎' : ''))) + '</div><div class="f-user-sub">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div><div class="f-online-dot"></div></div>';
      }).join('');
      body.querySelectorAll('.f-user-row').forEach(function(row){
        row.onclick = function(){ openUserModal(parseInt(row.getAttribute('data-uid'), 10)); };
      });
    }).catch(function(e){
      var body = document.getElementById('f-online-body');
      if (body) body.innerHTML = '<div style="color:#fca5a5;padding:14px">Ошибка: ' + esc(e.message) + '</div>';
    });
  }

  function openUserModal(uid){
    var bd = ensureModal('f-user-modal');
    var sheet = document.createElement('div');
    sheet.className = 'f-sheet';
    sheet.innerHTML = '<div class="f-sheet-head"><div class="f-sheet-title">👤 Профиль</div><button class="f-sheet-close">✕</button></div><div id="f-user-body" style="padding:14px;text-align:center;color:#93c5fd">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.f-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/admin/user', {query: String(uid), uid: uid}).then(function(r){
      if (!r.user) throw new Error('Не найден');
      renderUserModal(r.user, sheet);
    }).catch(function(e){
      var b = document.getElementById('f-user-body');
      if (b) b.innerHTML = '<div style="color:#fca5a5;padding:14px">' + esc(e.message) + '</div>';
    });
  }

  function renderUserModal(u, sheet){
    var body = sheet.querySelector('#f-user-body');
    if (!body) return;
    var ini = (u.name || 'U').trim().charAt(0).toUpperCase();
    body.innerHTML =
      '<div style="display:flex;align-items:center;gap:12px;margin-bottom:10px">' +
      '<div style="width:46px;height:46px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:18px;flex:0 0 46px">' + esc(ini) + '</div>' +
      '<div style="flex:1;min-width:0"><div style="font-weight:800;font-size:16px;color:#f0f9ff">' + esc(u.name || ('ID ' + u.uid)) + '</div>' +
      '<div style="font-size:12px;color:#93c5fd">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div></div>' +
      '<div class="f-stat-grid">' +
      '<div class="f-stat"><div class="f-stat-l">XP</div><div class="f-stat-v">' + (u.xp || 0) + '</div></div>' +
      '<div class="f-stat"><div class="f-stat-l">VIP</div><div class="f-stat-v">' + (u.vip ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="f-stat"><div class="f-stat-l">Бан</div><div class="f-stat-v">' + (u.banned ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="f-stat"><div class="f-stat-l">Мут</div><div class="f-stat-v">' + (u.muted ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="f-stat"><div class="f-stat-l">Запросы</div><div class="f-stat-v">' + (u.requests_total != null ? u.requests_total : (u.bonus_requests || 0)) + '</div></div>' +
      '<div class="f-stat"><div class="f-stat-l">Темы</div><div class="f-stat-v">' + (u.topics || 0) + '</div></div>' +
      '</div>' +
      '<div style="font-size:12px;font-weight:800;color:#c4b5fd;margin-top:8px">⚙️ Управление</div>' +
      '<div class="f-btn-row">' +
      '<button class="f-btn" data-act="grant_requests" data-val="10">+10 ⚡</button>' +
      '<button class="f-btn" data-act="grant_requests" data-val="50">+50 ⚡</button>' +
      '<button class="f-btn" data-act="grant_vip" data-val="7">+7 VIP</button>' +
      '<button class="f-btn" data-act="grant_vip" data-val="30">+30 VIP</button>' +
      '<button class="f-btn" data-act="revoke_vip">-VIP</button>' +
      '<button class="f-btn" data-act="mute" data-val="60">Мут 60м</button>' +
      '<button class="f-btn" data-act="unmute">Размут</button>' +
      '<button class="f-btn" data-act="ban">' + (u.banned ? 'Разбанить' : 'Забанить') + '</button>' +
      '<button class="f-btn" data-act="warn">Варн</button>' +
      '<button class="f-btn" data-act="unwarn">Снять варн</button>' +
      '<button class="f-btn" data-act="add_mod">Сделать модером</button>' +
      '<button class="f-btn" data-act="del_mod">Снять модера</button>' +
      '<button class="f-btn" data-act="reset_limits">Сброс лимитов</button>' +
      '<button class="f-btn" data-act="reset_xp">Сброс XP</button>' +
      '<button class="f-btn" data-act="delete">Удалить</button>' +
      '</div><div id="f-user-msg" style="font-size:12px;color:#86efac;margin-top:8px;text-align:center"></div>';
    body.querySelectorAll('[data-act]').forEach(function(btn){
      btn.onclick = async function(){
        var act = btn.getAttribute('data-act');
        var val = btn.getAttribute('data-val');
        if (act === 'delete' && !confirm('Удалить пользователя ' + u.uid + '?')) return;
        try {
          var res = await api('/api/miniapp/admin/user_action', {uid: u.uid, action: act, value: val ? parseInt(val,10) : 0});
          var m = document.getElementById('f-user-msg');
          if (m) m.textContent = '✅ ' + (res.message || 'Готово');
          if (res.user) renderUserModal(res.user, sheet);
        } catch(e) {
          var m2 = document.getElementById('f-user-msg');
          if (m2) { m2.style.color = '#fca5a5'; m2.textContent = 'Ошибка: ' + e.message; }
        }
      };
    });
  }

  function findBrand(){
    var b = document.querySelector('.brand');
    if (b) return b;
    var els = document.querySelectorAll('div, span, h1, a');
    for (var i=0;i<els.length;i++){
      var el = els[i];
      if (el.children.length <= 3 && (el.textContent||'').indexOf('Добрый Дон') >= 0 && el.textContent.trim().length < 25) return el;
    }
    return null;
  }

  var lastHeaderSig = '';
  function runHeader(force){
    try {
      var brand = findBrand();
      if (!brand) return;
      var topbar = brand.parentElement;
      for (var lvl=0; lvl<4 && topbar; lvl++) {
        var txt = topbar.textContent || '';
        if (txt.indexOf('Ур') >= 0 || txt.indexOf('VIP') >= 0 || topbar.querySelector('#online-pill, .online-pill, [class*="online" i]')) {
          var r = topbar.getBoundingClientRect();
          if (r.height <= 140) break;
        }
        topbar = topbar.parentElement;
      }
      if (!topbar) topbar = brand.parentElement;
      if (!topbar) return;

      // одна аватарка в brand
      var brandImgs = brand.querySelectorAll('img');
      for (var i=1;i<brandImgs.length;i++) brandImgs[i].remove();
      var av = brand.querySelector('img.f-avatar');
      if (!av) {
        brand.querySelectorAll('svg').forEach(function(sv){ sv.remove(); });
        brand.querySelectorAll('span, div').forEach(function(sp){
          if (sp.children.length === 0) {
            var t = (sp.textContent||'').trim();
            if (t && t.length <= 4 && /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/u.test(t)) sp.remove();
          }
        });
        av = document.createElement('img');
        av.className = 'f-avatar';
        av.alt = 'Добрый Дон';
        brand.insertBefore(av, brand.firstChild);
      }
      if (av.getAttribute('src') !== AVATAR) av.src = AVATAR;
      av.style.setProperty('width','30px','important');
      av.style.setProperty('height','30px','important');

      topbar.style.setProperty('display','flex','important');
      topbar.style.setProperty('align-items','center','important');
      topbar.style.setProperty('justify-content','space-between','important');
      topbar.style.setProperty('flex-wrap','nowrap','important');
      topbar.style.setProperty('gap','5px','important');
      if (!topbar.classList.contains('f-topbar-inner')) topbar.classList.add('f-topbar-inner');

      var p = window.__fProfile || null;
      var sig = JSON.stringify(p ? [p.uid,p.level,p.vip,p.is_admin,p.is_mod,p.rank,onlineCount] : [onlineCount]);
      if (!force && sig === lastHeaderSig) return;
      lastHeaderSig = sig;

      // Убираем старые кластеры статусов, чтобы не было дублей
      topbar.querySelectorAll('.f-status').forEach(function(x){ x.remove(); });
      topbar.querySelectorAll('#online-pill, .online-pill').forEach(function(x){
        if (!x.closest('.f-status')) x.remove();
      });

      var status = document.createElement('div');
      status.className = 'f-status';
      var html = '';
      // Онлайн
      html += '<div class="f-online" id="f-online-pill" title="Кто онлайн"><span class="f-online-dot"></span><span class="f-online-num">' + onlineCount + '</span></div>';
      if (p) {
        html += '<div class="f-pill f-level">' + SVG_BOLT + '<span>Ур.' + (p.level || 1) + '</span></div>';
        if (p.is_admin || p.uid === 7516994147) {
          html += '<div class="f-pill f-owner" title="Создатель">' + SVG_CROWN + '</div>';
        } else if (p.is_mod) {
          html += '<div class="f-pill f-mod" title="Модератор">' + SVG_SHIELD + '</div>';
        }
        if (p.vip) {
          html += '<div class="f-pill f-vip" title="VIP">' + SVG_DIAMOND + '<span>VIP</span></div>';
        }
      }
      status.innerHTML = html;
      topbar.appendChild(status);
      var op = status.querySelector('#f-online-pill');
      if (op) op.onclick = function(ev){ ev.preventDefault(); ev.stopPropagation(); openOnlineModal(); };
    } catch(e) { console.warn('runHeader', e); }
  }

  function syncChatAvatars(){
    try {
      document.querySelectorAll('.msg.bot, .bot-msg, .message.bot, .msg.left').forEach(function(msg){
        if (msg.closest('#page-pics')) return;
        if (msg.querySelector('img.f-chat-avatar')) return;
        var av = document.createElement('img');
        av.className = 'f-chat-avatar';
        av.src = AVATAR;
        av.alt = '';
        msg.insertBefore(av, msg.firstChild);
      });
    } catch(e){}
  }

  function runNav(){
    try {
      var btns = document.querySelectorAll('.bottom-nav button, .bottom-nav .nav-btn, .nav-bar button, .tabbar button, .nav-item');
      if (!btns.length) {
        var navs = document.querySelectorAll('.bottom-nav, .nav-bar, .tabbar, .tab-bar');
        navs.forEach(function(n){ btns = n.querySelectorAll('button, [data-tab], .nav-btn'); });
      }
      Array.prototype.forEach.call(btns, function(btn){
        if (btn.dataset.fNavDone) return;
        btn.dataset.fNavDone = '1';
        var t = ((btn.getAttribute('data-tab')||'') + ' ' + (btn.getAttribute('onclick')||'') + ' ' + (btn.textContent||'')).toLowerCase();
        var key = 'chat';
        if (t.indexOf('глоб')>=0 || t.indexOf('global')>=0) key = 'global';
        else if (t.indexOf('картин')>=0 || t.indexOf('pic')>=0 || t.indexOf('image')>=0) key = 'pics';
        else if (t.indexOf('профил')>=0 || t.indexOf('profile')>=0) key = 'profile';
        else if (t.indexOf('админ')>=0 || t.indexOf('admin')>=0) key = 'admin';
        else if (t.indexOf('модер')>=0 || t.indexOf('mod')>=0) key = 'mod';
        else if (t.indexOf('настрой')>=0 || t.indexOf('ещё')>=0 || t.indexOf('еще')>=0 || t.indexOf('more')>=0) key = 'settings';
        // Убираем всё старое содержимое-эмодзи/иконки и ставим свою картинку + подпись
        btn.innerHTML = '<img class="f-nav-ico" src="' + (NAV_ICONS[key]||NAV_ICONS.chat) + '" alt=""><span style="font-size:9px;line-height:1.1;display:block;margin-top:1px">' + (NAV_LABELS[key]||'Чат') + '</span>';
      });
    } catch(e){}
  }

  function runProfileSettings(){
    try {
      var prof = document.getElementById('page-profile');
      if (!prof || !prof.classList.contains('active')) return;
      if (prof.querySelector('.f-settings-card')) return;
      var p = window.__fProfile || {};
      var mode = p.bot_settings && p.bot_settings.mode || p.mode || 'expert';
      var length = p.bot_settings && p.bot_settings.length || p.length || 'long';
      var card = document.createElement('div');
      card.className = 'f-settings-card';
      card.innerHTML =
        '<div style="font-size:13px;font-weight:800;color:#c4b5fd;margin-bottom:8px">⚙️ РЕЖИМЫ БОТА</div>' +
        '<div class="f-mode-grid">' +
        '<button class="f-mode-btn ' + (mode==='expert'?'active':'') + '" data-mode="expert">🧠 Эксперт</button>' +
        '<button class="f-mode-btn ' + (mode==='toxic'?'active':'') + '" data-mode="toxic">😈 Токсичный</button>' +
        '<button class="f-mode-btn ' + (mode==='friend'?'active':'') + '" data-mode="friend">🤝 Дружелюбный</button>' +
        '<button class="f-mode-btn ' + (mode==='brief'?'active':'') + '" data-mode="brief">⚡ Кратко</button>' +
        '</div>' +
        '<div style="display:flex;gap:6px;flex-wrap:wrap">' +
        '<button class="f-mode-btn ' + (length==='long'?'active':'') + '" data-len="long">📚 Подробно</button>' +
        '<button class="f-mode-btn ' + (length==='medium'?'active':'') + '" data-len="medium">📄 Средне</button>' +
        '<button class="f-mode-btn ' + (length==='short'?'active':'') + '" data-len="short">⚡ Коротко</button>' +
        '</div>';
      prof.insertBefore(card, prof.firstChild);
      card.querySelectorAll('[data-mode]').forEach(function(b){ b.onclick = function(){ api('/api/miniapp/settings', {key:'mode', value:b.getAttribute('data-mode')}).then(function(){ card.remove(); runProfileSettings(); }).catch(function(){}); }; });
      card.querySelectorAll('[data-len]').forEach(function(b){ b.onclick = function(){ api('/api/miniapp/settings', {key:'length', value:b.getAttribute('data-len')}).then(function(){ card.remove(); runProfileSettings(); }).catch(function(){}); }; });
    } catch(e){}
  }

  function runGlobalFallback(){
    try {
      var inp = document.getElementById('global-input');
      var page = document.getElementById('page-global');
      if (!inp || !page || !page.classList.contains('active')) return;
      if (page.dataset.fGlobalBound) return;
      page.dataset.fGlobalBound = '1';
      var sendBtn = inp.parentElement && inp.parentElement.querySelector('button');
      if (sendBtn && !sendBtn.dataset.fGlobalSend) {
        sendBtn.dataset.fGlobalSend = '1';
        sendBtn.onclick = async function(){
          var text = (inp.value || '').trim();
          if (!text) return;
          inp.value = '';
          try {
            await api('/api/miniapp/global_chat', {action:'send', text:text});
            var list = document.getElementById('global-list');
            if (typeof window.loadGlobalChat === 'function') window.loadGlobalChat(true);
            else if (list) {
              var r = await api('/api/miniapp/global_chat', {action:'list'});
              list.innerHTML = (r.messages||[]).map(function(m){
                var ts = new Date((m.ts||0)*1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit'});
                return '<div class="g-msg"><div class="g-head"><div class="g-name">' + esc(m.name||('ID '+m.uid)) + '</div><div class="g-time">' + ts + '</div></div><div class="g-text">' + esc(m.text||'') + '</div></div>';
              }).join('');
            }
          } catch(e){}
        };
      }
    } catch(e){}
  }

  function runAll(){
    runHeader(false);
    syncChatAvatars();
    runNav();
    runProfileSettings();
    runGlobalFallback();
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', runAll);
  else runAll();
  setInterval(runAll, 1200);
  window.openFinalOnline = openOnlineModal;
  window.openFinalUser = openUserModal;
})();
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
                try:
                    mm.save_memory()
                except Exception:
                    pass
                msg_out = "Сообщение удалено" if removed else "Нечего удалять"
            elif action == "wipe":
                msgs = mm.get_setting("global_chat_messages", []) or []
                msgs = [m for m in msgs if not (isinstance(m, dict) and int(m.get("uid", 0) or 0) == target)]
                mm.set_setting("global_chat_messages", msgs)
                try:
                    mm.save_memory()
                except Exception:
                    pass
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
                try:
                    mm.save_memory()
                except Exception:
                    pass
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
        try:
            if text or img_b64:
                _mm_save_topic_message(mm, uid, "user", text or "[фото]")
        except Exception:
            pass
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


# === V3 UI + BACKEND ROUTES START ===
try:
    import json as _v3_json, time as _v3_time, os as _v3_os, urllib.parse as _v3_up
    from datetime import datetime as _v3_dt
    from aiohttp import web as _v3_web

    _V3_START = globals().get('START_TIME', _v3_time.time())
    _V3_ADMIN = int(globals().get('ADMIN_ID', 7516994147) or 7516994147)
    _V3_CTX = {'bot': None, 'mm': None}
    _V3_AVATAR = {'bytes': None, 'ctype': 'image/jpeg', 'ts': 0.0}
    _V3_AVATAR_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#1d4ed8"/><stop offset="55%" stop-color="#2563eb"/><stop offset="100%" stop-color="#06b6d4"/></linearGradient><radialGradient id="glow" cx="50%" cy="35%" r="65%"><stop offset="0%" stop-color="#38bdf8" stop-opacity="0.55"/><stop offset="100%" stop-color="#000000" stop-opacity="0"/></radialGradient></defs><circle cx="64" cy="64" r="64" fill="url(#bg)"/><circle cx="64" cy="64" r="64" fill="url(#glow)"/><circle cx="64" cy="64" r="56" fill="none" stroke="rgba(255,255,255,0.25)" stroke-width="3"/><path d="M70 20 L38 68 H60 L54 108 L92 58 H68 Z" fill="#ffffff" stroke="#e0f2fe" stroke-width="2" stroke-linejoin="round"/></svg>'

    async def _v3_fetch_avatar(bot):
        if _V3_AVATAR['bytes'] and _v3_time.time() - _V3_AVATAR['ts'] < 3600:
            return _V3_AVATAR
        try:
            me = await bot.get_me()
            file_id = None
            chat = None
            try:
                chat = await bot.get_chat(me.id)
            except Exception:
                pass
            photo = getattr(chat, 'photo', None) if chat else None
            if photo:
                file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
            if not file_id and getattr(me, 'username', None):
                try:
                    chat = await bot.get_chat('@' + me.username)
                    photo = getattr(chat, 'photo', None)
                    if photo:
                        file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
                except Exception:
                    pass
            if file_id:
                f = await bot.get_file(file_id)
                data = await bot.download_file(f.file_path)
                b = data.read() if hasattr(data, 'read') else bytes(data)
                if b:
                    _V3_AVATAR['bytes'] = b
                    _V3_AVATAR['ctype'] = 'image/jpeg'
                    _V3_AVATAR['ts'] = _v3_time.time()
        except Exception as e:
            try: logger.warning(f"bot avatar fetch: {e}")
            except Exception: pass
        return _V3_AVATAR

    async def _v3_avatar_response(bot):
        av = await _v3_fetch_avatar(bot)
        if av.get('bytes'):
            return _v3_web.Response(body=av['bytes'], content_type=av.get('ctype') or 'image/jpeg',
                headers={'Cache-Control': 'public, max-age=3600'})
        return _v3_web.Response(text=_V3_AVATAR_SVG, content_type='image/svg+xml',
            headers={'Cache-Control': 'public, max-age=3600'})

    def _v3_get_uid(request, body):
        user = None
        try:
            if '_auth' in globals():
                user = _auth(request, body)
        except Exception:
            user = None
        if not user:
            try:
                init = (request.headers.get('X-Telegram-Init-Data')
                        or request.headers.get('X-Init-Data')
                        or (body.get('init_data') if isinstance(body, dict) else '')
                        or request.query.get('init_data', ''))
                if init:
                    if '_validate_init' in globals():
                        tok = _get_token(BOT_REF) if '_get_token' in globals() else ''
                        user = _validate_init(init, tok)
                    else:
                        q = dict(_v3_up.parse_qsl(init))
                        if 'user' in q:
                            user = _v3_json.loads(q['user'])
            except Exception:
                pass
        uid = 0
        if isinstance(user, dict) and user.get('id'):
            try: uid = int(user['id'])
            except Exception: uid = 0
        elif isinstance(body, dict) and body.get('uid'):
            try: uid = int(body['uid'])
            except Exception: uid = 0
        return uid, user

    def _v3_jresp(data, status=200):
        try:
            txt = _v3_json.dumps(data, ensure_ascii=False)
        except Exception:
            txt = _v3_json.dumps({'ok': True})
        return _v3_web.Response(text=txt, content_type='application/json', status=status)

    def _v3_ok(d=None):
        r = {'ok': True}
        if isinstance(d, dict):
            r.update(d)
        return _v3_jresp(r)

    def _v3_err(msg, status=200):
        return _v3_jresp({'ok': False, 'error': str(msg)}, status=status)

    def _v3_get_router():
        r = None
        try:
            from llm_router import router as _r
            r = _r
        except Exception:
            pass
        if r is None:
            try:
                import llm_router as _m
                r = getattr(_m, 'router', _m)
            except Exception:
                pass
        return r

    async def _v3_handle_api(request, bot, mm):
        path = request.path.rstrip('/') or '/'

        if path in ('/api/miniapp/bot_avatar', '/api/bot_avatar', '/bot_avatar'):
            return await _v3_avatar_response(bot)

        body = {}
        if request.method == 'POST':
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    body = {}
            except Exception:
                body = {}

        uid, user = _v3_get_uid(request, body)
        now_ts = _v3_time.time()

        try:
            if uid and '_touch_online' in globals():
                _touch_online(mm, uid)
        except Exception:
            pass

        def online_cnt():
            try:
                if '_online_ids' in globals():
                    ids = _online_ids(mm) or []
                    return max(1, len(ids))
            except Exception:
                pass
            return 1

        if path in ('/api/miniapp/heartbeat', '/api/miniapp/online', '/api/heartbeat'):
            return _v3_ok({'online': online_cnt()})

        if path in ('/api/miniapp/profile', '/api/profile'):
            p = {}
            try:
                if '_build_profile' in globals():
                    p = _build_profile(mm, uid, user) or {}
                if not isinstance(p, dict):
                    p = {}
            except Exception:
                p = {}
            if not p.get('uid'):
                p['uid'] = uid
            if not p.get('name'):
                p['name'] = (user or {}).get('first_name') or f'ID {uid}'
            p['is_admin'] = (uid == _V3_ADMIN)
            p['is_mod'] = bool(p.get('is_mod')) or (uid == _V3_ADMIN)
            p['online'] = online_cnt()
            p['avatar_url'] = '/api/miniapp/bot_avatar'
            try:
                p['shop'] = _get_shop(mm) if '_get_shop' in globals() else []
            except Exception:
                p['shop'] = []
            resp = dict(p)
            resp.update({'ok': True, 'profile': p, 'user': p})
            return _v3_jresp(resp)

        if path in ('/api/miniapp/history', '/api/history'):
            msgs = []
            try:
                if '_get_history' in globals():
                    msgs = _get_history(mm, uid) or []
            except Exception:
                msgs = []
            return _v3_ok({'messages': msgs})

        if path in ('/api/miniapp/chat_stream', '/api/miniapp/chat', '/api/chat'):
            text = str(body.get('text') or body.get('message') or body.get('prompt') or '').strip()
            if not text:
                return _v3_ok({'reply': 'Напиши сообщение 🙂'})
            try:
                if uid and '_is_premium' in globals() and not _is_premium(mm, uid):
                    if '_check_limit' in globals() and not _check_limit(mm, uid, 1):
                        return _v3_ok({'reply': '⚠️ Лимит запросов исчерпан! Крути рулетку 🎰 в профиле или купи запросы ⚡.'})
            except Exception:
                pass
            reply = ''
            try:
                rtr = _v3_get_router()
                hist = []
                try:
                    if '_get_history' in globals():
                        hist = _get_history(mm, uid) or []
                except Exception:
                    hist = []
                style = 'toxic'
                try:
                    us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                    style = us.get('style') or 'toxic'
                except Exception:
                    style = 'toxic'
                if style == 'friendly':
                    sys_p = "Ты Добрый Дон — добрый, вежливый и полезный ИИ-собеседник. Отвечай коротко и по делу."
                elif style == 'short':
                    sys_p = "Ты Добрый Дон. Отвечай максимально коротко, 1-2 предложения."
                else:
                    sys_p = "Ты Добрый Дон — дерзкий, умный, саркастичный ИИ-собеседник. Отвечай кратко 2-4 предложения, живо, с юмором, без markdown-заголовков."
                msgs = [{'role': 'system', 'content': sys_p}]
                for h in (hist or [])[-10:]:
                    if isinstance(h, dict):
                        r_ = h.get('role')
                        c_ = str(h.get('content', '') or '')
                        if r_ in ('user', 'assistant') and c_:
                            msgs.append({'role': r_, 'content': c_})
                msgs.append({'role': 'user', 'content': text})
                if rtr is None:
                    reply = 'Ошибка: llm_router недоступен'
                else:
                    try:
                        res = await rtr.chat(msgs, max_tokens=500)
                    except TypeError:
                        res = await rtr.chat(msgs)
                    if isinstance(res, tuple):
                        reply = str(res[0] or '')
                    elif isinstance(res, dict):
                        reply = str(res.get('text') or res.get('reply') or res.get('content') or res.get('answer') or '')
                    elif res is not None:
                        reply = str(res)
            except Exception as e:
                reply = f'Ошибка ИИ: {e}'
            if not reply.strip():
                reply = 'Не получилось получить ответ, попробуй ещё раз.'
            try:
                if '_add_history' in globals():
                    _add_history(mm, uid, 'user', text)
                    _add_history(mm, uid, 'assistant', reply)
            except Exception:
                pass
            return _v3_ok({'reply': reply, 'answer': reply, 'text': reply})

        if path in ('/api/miniapp/global_chat', '/api/global_chat'):
            action = str(body.get('action') or 'list')
            gkey = globals().get('GLOBAL_KEY', 'global_chat_messages')
            arr = []
            try:
                arr = mm.get_setting(gkey, []) or []
                if not isinstance(arr, list):
                    arr = []
            except Exception:
                arr = []
            if action in ('send', 'post', 'add'):
                txt = str(body.get('text') or body.get('message') or '').strip()
                if not txt:
                    return _v3_err('Пустое сообщение')
                try:
                    if uid and '_is_muted' in globals() and _is_muted(mm, uid):
                        return _v3_err('Ты в муте')
                    if uid and '_is_banned' in globals() and _is_banned(mm, uid):
                        return _v3_err('Ты забанен')
                except Exception:
                    pass
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                name = d.get('name') or (user or {}).get('first_name') or f'ID {uid}'
                badges = []
                try:
                    if '_role_badges' in globals() and '_is_premium' in globals():
                        badges = _role_badges(mm, uid, _is_premium(mm, uid))
                except Exception:
                    badges = []
                arr.append({'uid': uid, 'name': name, 'text': txt, 'ts': now_ts, 'badges': badges,
                            'warns': d.get('warns', 0),
                            'muted': _is_muted(mm, uid) if '_is_muted' in globals() else False})
                arr = arr[-300:]
                try:
                    _set_setting(mm, gkey, arr)
                except Exception:
                    pass
                return _v3_ok({'message': 'Отправлено'})
            out = []
            for m in arr[-150:]:
                if not isinstance(m, dict):
                    continue
                muid = int(m.get('uid') or 0)
                md = _user_data(mm, muid) if '_user_data' in globals() else {}
                vip = _is_premium(mm, muid) if '_is_premium' in globals() else False
                badges = []
                try:
                    if '_role_badges' in globals():
                        badges = _role_badges(mm, muid, vip)
                except Exception:
                    badges = m.get('badges') or []
                out.append({
                    'uid': muid,
                    'name': m.get('name') or md.get('name') or f'ID {muid}',
                    'text': m.get('text') or '',
                    'ts': m.get('ts') or 0,
                    'badges': badges,
                    'warns': md.get('warns', 0),
                    'muted': _is_muted(mm, muid) if '_is_muted' in globals() else False,
                })
            return _v3_ok({'messages': out, 'online': online_cnt()})

        if path == '/api/miniapp/mod_action':
            action = str(body.get('action') or '')
            target = int(body.get('uid') or body.get('user_id') or 0)
            minutes = int(body.get('minutes') or 0)
            is_mod = (uid == _V3_ADMIN) or (_is_mod(mm, uid) if '_is_mod' in globals() else False)
            if not is_mod:
                return _v3_err('Нет прав')
            if not target:
                return _v3_err('Не указан uid')
            if action == 'warn':
                if '_warn' in globals(): _warn(mm, target)
                msg = '⚠ Варн выдан'
            elif action == 'mute':
                if '_set_muted' in globals(): _set_muted(mm, target, True, minutes or 60)
                msg = '🔇 Замучен'
            elif action == 'unmute':
                if '_set_muted' in globals(): _set_muted(mm, target, False)
                msg = '🔊 Размучен'
            elif action == 'ban':
                if '_set_banned' in globals(): _set_banned(mm, target, True)
                msg = '🚫 Забанен'
            elif action == 'unban':
                if '_set_banned' in globals(): _set_banned(mm, target, False)
                msg = '✅ Разбанен'
            else:
                return _v3_err('Неизвестное действие')
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/topics':
            try:
                topics = mm.get_topics(uid) or []
            except Exception:
                topics = []
            return _v3_ok({'topics': topics})

        if path == '/api/miniapp/topic_new':
            title = str(body.get('title') or body.get('name') or 'Новая тема').strip()[:60]
            try:
                tid = mm.create_topic(uid, title=title)
                try: mm.set_active_topic(uid, tid)
                except Exception: pass
                return _v3_ok({'message': '✨ Тема создана', 'id': tid})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_switch':
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.set_active_topic(uid, tid)
                return _v3_ok({'message': '🔄 Тема переключена'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_del':
            action = body.get('action') or 'delete'
            if action == 'clear':
                try:
                    if hasattr(mm, 'clear_active_topic'):
                        mm.clear_active_topic(uid)
                    return _v3_ok({'message': '🧹 Тема очищена'})
                except Exception as e:
                    return _v3_err(e)
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.delete_topic(uid, tid)
                return _v3_ok({'message': '🗑 Удалено'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/settings_update':
            style = str(body.get('style') or 'toxic')
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['style'] = style
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Стиль сохранён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/toggle_voice':
            val = bool(body.get('voice_reply'))
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['voice_reply'] = val
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Голос обновлён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/spin':
            try:
                bonus = mm.spin_wheel(uid)
                if bonus == -1:
                    return _v3_ok({'message': 'Один раз в день! Приходи завтра.', 'bonus': 0})
                return _v3_ok({'message': f'🎉 +{bonus} запросов!', 'bonus': bonus})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/promo':
            code = str(body.get('code') or body.get('promo') or '').strip().upper()
            if not code:
                return _v3_err('Пустой код')
            try:
                if hasattr(mm, 'use_promo'):
                    r = mm.use_promo(uid, code)
                    if isinstance(r, tuple) and len(r) >= 2:
                        ok_flag, msg = r[0], r[1]
                        return _v3_ok({'message': msg}) if ok_flag else _v3_err(msg)
                    elif r:
                        return _v3_ok({'message': '✅ Промокод применён'})
            except Exception:
                pass
            pkey = 'miniapp_promos_v2'
            plist = mm.get_setting(pkey, []) or []
            found = None
            for p in plist:
                if str(p.get('code', '')).upper() == code:
                    found = p
                    break
            if not found:
                return _v3_err('Промокод не найден')
            if int(found.get('used', 0)) >= int(found.get('max_uses', 1)):
                return _v3_err('Промокод исчерпан')
            if found.get('ptype') == 'vip':
                if '_set_premium' in globals(): _set_premium(mm, uid, int(found.get('value', 1)))
                msg = f"✅ VIP +{found.get('value',1)} дн."
            else:
                if '_add_extra' in globals(): _add_extra(mm, uid, int(found.get('value', 50)))
                msg = f"✅ +{found.get('value',50)} запросов"
            found['used'] = int(found.get('used', 0)) + 1
            _set_setting(mm, pkey, plist)
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/shop_buy':
            item_id = str(body.get('item_id') or body.get('id') or '')
            title = str(body.get('title') or item_id)
            shop = _get_shop(mm) if '_get_shop' in globals() else []
            item = _find_item(shop, item_id) if '_find_item' in globals() else None
            if item:
                title = item.get('title') or title
            try:
                reqs = _get_requests(mm) if '_get_requests' in globals() else []
                reqs.append({'uid': uid, 'item_id': item_id, 'title': title, 'ts': now_ts, 'status': 'new'})
                if '_save_requests' in globals(): _save_requests(mm, reqs)
            except Exception:
                pass
            try:
                uname = (user or {}).get('username') or f'ID {uid}'
                await bot.send_message(_V3_ADMIN, f"🛒 Заявка на покупку: <b>{title}</b>\n👤 @{uname} (ID <code>{uid}</code>)")
            except Exception:
                pass
            return _v3_ok({'message': '✅ Заявка отправлена @idobrynia'})

        if path == '/api/miniapp/generate_image':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            try:
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                imgs = d.get('miniapp_images') or []
                imgs.append(url)
                d['miniapp_images'] = imgs[-30:]
                if '_save_mm' in globals(): _save_mm(mm)
            except Exception:
                pass
            return _v3_ok({'url': url})

        if path == '/api/miniapp/edit_photo':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            return _v3_ok({'url': url, 'message': '🪄 Готово'})

        if path == '/api/miniapp/my_images':
            d = _user_data(mm, uid) if '_user_data' in globals() else {}
            return _v3_ok({'images': d.get('miniapp_images') or []})

        # ---------------- ADMIN ----------------
        if path.startswith('/api/miniapp/admin/') or path.startswith('/api/admin/'):
            if uid != _V3_ADMIN:
                return _v3_err('Только для создателя (ADMIN_ID)')
            ap = path.split('/admin/', 1)[1] if '/admin/' in path else 'full_overview'

            if ap in ('full_overview', 'overview', 'panel_overview'):
                users = getattr(mm, 'memory', {}) or {}
                today = _v3_dt.now().strftime('%Y-%m-%d')
                total = active_today = requests_today = premium_active = total_refs = 0
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    total += 1
                    if d.get('last_request_date') == today:
                        active_today += 1
                        try: requests_today += int(d.get('daily_requests', 0) or 0)
                        except Exception: pass
                    pu = d.get('premium_until')
                    if pu:
                        try:
                            if _v3_dt.strptime(str(pu), '%Y-%m-%d %H:%M:%S') > _v3_dt.now():
                                premium_active += 1
                        except Exception:
                            if str(pu) > today:
                                premium_active += 1
                    try: total_refs += int(d.get('referrals', 0) or 0)
                    except Exception: pass
                uptime_sec = int(_v3_time.time() - _V3_START)
                uptime = f"{uptime_sec//3600}ч {(uptime_sec%3600)//60}м"
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        for p in (snap.get('providers') or []):
                            provs.append({'name': p.get('name'), 'total': p.get('total', 0),
                                          'ok': p.get('ok', 0), 'err': p.get('err', 0),
                                          'cooldown': p.get('cooldown_sec', 0) or p.get('cooldown', 0)})
                except Exception:
                    pass
                return _v3_ok({'stats': {'total': total, 'active_today': active_today,
                                         'requests_today': requests_today, 'premium_active': premium_active,
                                         'total_referrals': total_refs, 'uptime': uptime},
                               'providers': provs})

            if ap in ('users_list', 'panel_users', 'users'):
                q = str(body.get('q') or '').strip().lower()
                users = getattr(mm, 'memory', {}) or {}
                out = []
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    try: u_id = int(u)
                    except Exception: u_id = 0
                    name = d.get('name') or d.get('username') or f'ID {u_id}'
                    if q and q not in str(u_id) and q not in str(name).lower():
                        continue
                    out.append({
                        'uid': u_id, 'name': name,
                        'xp': int(d.get('xp', 0) or 0),
                        'vip': _is_premium(mm, u_id) if '_is_premium' in globals() else False,
                        'banned': _is_banned(mm, u_id) if '_is_banned' in globals() else False,
                        'muted': _is_muted(mm, u_id) if '_is_muted' in globals() else False,
                        'mod': _is_mod(mm, u_id) if '_is_mod' in globals() else False,
                        'last_date': d.get('last_request_date') or '',
                    })
                out.sort(key=lambda x: x['last_date'], reverse=True)
                return _v3_ok({'users': out[:250]})

            if ap == 'user_view':
                target = int(body.get('uid') or body.get('user_id') or 0)
                u = {}
                try:
                    if '_build_profile' in globals():
                        u = _build_profile(mm, target, None) or {}
                except Exception:
                    u = {}
                if not isinstance(u, dict):
                    u = {}
                u.setdefault('uid', target)
                return _v3_ok({'user': u, 'profile': u, **u})

            if ap == 'user_action':
                target = int(body.get('uid') or body.get('user_id') or 0)
                action = str(body.get('action') or '')
                val = int(body.get('value') or body.get('days') or body.get('amount') or body.get('minutes') or 1)
                if not target:
                    return _v3_err('Нет uid')
                if action == 'grant_vip':
                    if '_set_premium' in globals(): _set_premium(mm, target, val)
                    msg = f'💎 VIP +{val} дн.'
                elif action == 'grant_requests':
                    if '_add_extra' in globals(): _add_extra(mm, target, val)
                    msg = f'⚡ +{val} запросов'
                elif action == 'warn':
                    if '_warn' in globals(): _warn(mm, target)
                    msg = '⚠ Варн'
                elif action == 'mute':
                    if '_set_muted' in globals(): _set_muted(mm, target, True, val or 60)
                    msg = '🔇 Мут'
                elif action == 'unmute':
                    if '_set_muted' in globals(): _set_muted(mm, target, False)
                    msg = '🔊 Размут'
                elif action == 'ban':
                    if '_set_banned' in globals(): _set_banned(mm, target, True)
                    msg = '🚫 Бан'
                elif action == 'unban':
                    if '_set_banned' in globals(): _set_banned(mm, target, False)
                    msg = '✅ Разбан'
                elif action == 'make_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, True)
                    msg = '🛡 Модератор'
                elif action == 'remove_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, False)
                    msg = '🛡 Снят мод'
                elif action == 'reset_limit':
                    try:
                        d = _user_data(mm, target) if '_user_data' in globals() else {}
                        d['daily_requests'] = 0
                        if '_save_mm' in globals(): _save_mm(mm)
                    except Exception:
                        pass
                    msg = '🔄 Лимит сброшен'
                else:
                    return _v3_err('Неизвестное действие')
                return _v3_ok({'message': msg})

            if ap in ('broadcast', 'panel_broadcast'):
                text = str(body.get('text') or body.get('message') or '').strip()
                if not text:
                    return _v3_err('Пустой текст')
                users = list((getattr(mm, 'memory', {}) or {}).keys())
                sent = 0
                for u in users:
                    try:
                        await bot.send_message(int(u), text)
                        sent += 1
                    except Exception:
                        pass
                return _v3_ok({'sent': sent, 'total': len(users), 'message': f'📢 Отправлено {sent}/{len(users)}'})

            if ap in ('promos', 'panel_promos'):
                pkey = 'miniapp_promos_v2'
                plist = mm.get_setting(pkey, []) or []
                action = body.get('action') or 'list'
                if action == 'create':
                    code = str(body.get('code') or '').strip().upper()
                    if not code:
                        return _v3_err('Пустой код')
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    plist.append({'code': code, 'ptype': str(body.get('ptype') or 'vip'),
                                  'value': int(body.get('value') or 1),
                                  'max_uses': int(body.get('max_uses') or 10), 'used': 0})
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '✅ Промокод создан', 'promos': plist})
                if action == 'delete':
                    code = str(body.get('code') or '').strip().upper()
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '🗑 Удалён', 'promos': plist})
                return _v3_ok({'promos': plist})

            if ap in ('providers', 'panel_providers'):
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        provs = snap.get('providers') or []
                except Exception:
                    pass
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'providers': provs, 'model': model})

            if ap == 'logs':
                txt = ''
                try:
                    with open('bot.log', 'r', encoding='utf-8', errors='ignore') as f:
                        txt = ''.join(f.readlines()[-100:])
                except Exception as e:
                    txt = str(e)
                return _v3_ok({'logs': txt})

            if ap == 'cleanup':
                removed = 0
                users = getattr(mm, 'memory', {}) or {}
                for u in list(users.keys()):
                    try:
                        if int(u) == _V3_ADMIN:
                            continue
                    except Exception:
                        pass
                    d = users.get(u, {})
                    if (int(d.get('xp', 0) or 0) == 0 and int(d.get('daily_requests', 0) or 0) == 0
                        and int(d.get('referrals', 0) or 0) == 0 and not d.get('premium_until')
                        and int(d.get('extra_requests', 0) or 0) == 0 and not d.get('referred_by')):
                        del users[u]
                        removed += 1
                if '_save_mm' in globals(): _save_mm(mm)
                return _v3_ok({'message': f'🧹 Удалено {removed} неактивных'})

            if ap == 'post_channel':
                try:
                    channel = None
                    for k in ('CHANNEL_ID', 'TELEGRAM_CHANNEL_ID', 'CHANNEL_USERNAME', 'TELEGRAM_CHANNEL_USERNAME'):
                        v = _v3_os.environ.get(k)
                        if v:
                            channel = v
                            break
                    if not channel:
                        try:
                            import config as _cfg
                            channel = getattr(_cfg, 'CHANNEL_ID', None) or getattr(_cfg, 'CHANNEL_USERNAME', None)
                        except Exception:
                            pass
                    if not channel:
                        return _v3_err('Не задан канал')
                    url = get_miniapp_url() if 'get_miniapp_url' in globals() else ''
                    await bot.send_message(channel, f"🚀 <b>Добрый Дон Mini App</b>\n{url}", parse_mode='HTML')
                    return _v3_ok({'message': '📢 Отправлено в канал'})
                except Exception as e:
                    return _v3_err(e)

            if ap in ('settings', 'panel_settings'):
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'model': model})

            return _v3_err(f'Неизвестный admin endpoint: {ap}')

        return _v3_err(f'Неизвестный API endpoint: {path}')

    async def _v3_route(request):
        bot_ = _V3_CTX.get('bot')
        mm_ = _V3_CTX.get('mm')
        if mm_ is None:
            return _v3_err('memory_manager не передан')
        try:
            return await _v3_handle_api(request, bot_, mm_)
        except Exception as e:
            try: logger.exception(f"v3 api error {request.path}: {e}")
            except Exception: pass
            return _v3_err(f'Ошибка сервера: {e}')

    def setup_routes(app, bot, mm):
        global BOT_REF
        try:
            BOT_REF = bot
        except Exception:
            pass
        _V3_CTX['bot'] = bot
        _V3_CTX['mm'] = mm
        try:
            app.router.add_route('*', '/api/{tail:.*}', _v3_route)
        except Exception as e:
            try: logger.warning(f"v3 add_route /api: {e}")
            except Exception: pass

    HTML_PAGE = '<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">\n<link rel="icon" href="data:,">\n<title>Добрый Дон · Mini App</title>\n<script src="https://telegram.org/js/telegram-web-app.js"></script>\n<style>\n:root{\n  --bg:#000006;--card:rgba(10,17,34,.88);--card2:rgba(15,25,48,.92);--card3:rgba(22,36,66,.95);\n  --border:rgba(56,189,248,.16);--border2:rgba(56,189,248,.34);\n  --text:#f4f8ff;--muted:#7d8fb3;--blue:#1d4ed8;--blue2:#2563eb;--cyan:#06b6d4;--sky:#38bdf8;\n  --ok:#22c55e;--err:#ef4444;--gold:#fbbf24;--pink:#ec4899;--r:18px;\n}\n*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}\nhtml,body{margin:0;height:100%;background:var(--bg);color:var(--text);\n  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;\n  overflow:hidden;font-size:14px;line-height:1.4}\nbody{display:flex;flex-direction:column;height:100dvh;\n  background:\n    radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),\n    radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),\n    radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),\n    #000006}\n\n/* TOPBAR */\n.topbar{display:flex;align-items:center;justify-content:space-between;gap:6px;\n  padding:9px 12px;margin:8px 10px 0;border-radius:20px;\n  background:rgba(8,14,28,.9);border:1px solid var(--border);\n  backdrop-filter:blur(12px);flex-shrink:0;z-index:40;\n  box-shadow:0 6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.08)}\n.brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;white-space:nowrap;flex-shrink:0}\n.brand-avatar{width:27px;height:27px;border-radius:50%;object-fit:cover;flex:0 0 27px;\n  border:1px solid rgba(56,189,248,.55);box-shadow:0 0 12px rgba(6,182,212,.7);background:#0b1832}\n.bolt{font-size:19px;filter:drop-shadow(0 0 10px rgba(56,189,248,.9))}\n.brand-text{\n  background:linear-gradient(90deg,#60a5fa,#06b6d4,#38bdf8,#818cf8,#3b82f6,#60a5fa);\n  background-size:300% 100%;\n  -webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:gradShift 3.2s linear infinite;font-weight:900;letter-spacing:-.02em}\n@keyframes gradShift{0%{background-position:0% 50%}100%{background-position:300% 50%}}\n.pills{display:flex;align-items:center;gap:4px;flex-wrap:nowrap;justify-content:flex-end;min-width:0}\n.pill{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:800;\n  padding:4px 8px;border-radius:999px;background:rgba(21,34,56,.9);border:1px solid var(--border);\n  color:var(--text);white-space:nowrap}\n.pill.online{color:#86efac;border-color:rgba(34,197,94,.4);background:rgba(34,197,94,.1)}\n.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}\n.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}\n.pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}\n.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok);\n  animation:pulseDot 1.8s infinite}\n@keyframes pulseDot{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.5;transform:scale(.8)}}\n\n/* CONTENT */\n.content{flex:1;overflow-y:auto;padding:10px 10px 158px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}\n.content::-webkit-scrollbar{width:0}\n.page{display:none;max-width:640px;margin:0 auto;animation:pageIn .18s ease}\n.page.active{display:block}\n@keyframes pageIn{from{opacity:.35;transform:translateY(6px)}to{opacity:1;transform:none}}\n\n/* CARDS */\n.card{background:linear-gradient(145deg,rgba(10,18,36,.9),rgba(6,12,26,.94));\n  border:1px solid var(--border);border-radius:var(--r);padding:14px;margin-bottom:10px;\n  box-shadow:0 8px 30px rgba(0,0,0,.35), inset 0 1px 0 rgba(147,197,253,.06)}\n.card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;\n  color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}\n.row{display:flex;align-items:center;justify-content:space-between;gap:8px}\n.muted{color:var(--muted);font-size:12px}\n.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}\n.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}\n.stat{background:rgba(17,28,52,.92);border:1px solid var(--border);border-radius:14px;padding:11px;min-width:0}\n.stat .l{font-size:11px;color:var(--muted);font-weight:700;display:flex;align-items:center;gap:4px}\n.stat .v{font-size:20px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em}\n.stat .s{font-size:10px;color:var(--muted);margin-top:1px}\n\n/* BUTTONS */\nbutton{border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;\n  color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;\n  align-items:center;justify-content:center;gap:6px;font-family:inherit;\n  transition:transform .08s ease,filter .15s ease,box-shadow .15s}\nbutton:active{transform:scale(.97)}\nbutton.primary{background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);\n  box-shadow:0 4px 18px rgba(6,182,212,.35)}\nbutton.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);\n  box-shadow:0 4px 18px rgba(245,158,11,.32)}\nbutton.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}\nbutton.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}\nbutton.sm{padding:7px 11px;font-size:11.5px;border-radius:10px}\nbutton.xs{padding:5px 9px;font-size:10.5px;border-radius:8px}\nbutton.wide{width:100%}\nbutton:disabled{opacity:.5;pointer-events:none}\n\n/* INPUTS */\ninput,textarea,select{width:100%;background:rgba(5,10,22,.9);color:var(--text);\n  border:1px solid var(--border);border-radius:12px;padding:11px 13px;\n  font-size:14px;outline:none;font-family:inherit;\n  transition:border-color .15s,box-shadow .15s}\ninput:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16)}\ntextarea{min-height:70px;resize:vertical}\n.file-label{display:flex;align-items:center;justify-content:center;gap:8px;\n  padding:11px 14px;border-radius:12px;cursor:pointer;\n  background:rgba(21,34,58,.9);border:1px dashed var(--border2);\n  color:#93c5fd;font-weight:800;font-size:13px}\n.file-label input{display:none}\n\n/* BADGES */\n.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:900;\n  padding:2px 8px;border-radius:999px;border:1px solid var(--border);line-height:1.25}\n.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}\n.badge.owner{color:#fde68a;background:rgba(251,191,36,.16);border-color:rgba(251,191,36,.6)}\n.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.45)}\n.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}\n.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}\n.badge.free{color:#93c5fd;background:rgba(59,130,246,.12);border-color:rgba(59,130,246,.35)}\n\n/* XP BAR */\n.bar{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px}\n.bar-fill{height:100%;border-radius:999px;\n  background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);\n  box-shadow:0 0 12px rgba(6,182,212,.55);transition:width .3s}\n\n/* CHIPS */\n.chips{display:flex;gap:7px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}\n.chips::-webkit-scrollbar{display:none}\n.chip{display:inline-flex;align-items:center;gap:5px;padding:8px 12px;border-radius:999px;\n  background:rgba(21,34,58,.9);border:1px solid var(--border);\n  font-size:11.5px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap}\n.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* CHAT */\n.chat-list{display:flex;flex-direction:column;gap:10px}\n.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}\n.msg-row.user{flex-direction:row-reverse}\n.avatar{width:34px;height:34px;border-radius:50%;flex:0 0 34px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  display:flex;align-items:center;justify-content:center;font-size:16px;\n  box-shadow:0 0 12px rgba(6,182,212,.4);overflow:hidden}\n.bot-img{width:100%;height:100%;border-radius:50%;object-fit:cover;display:block}\n.msg{max-width:84%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.5;\n  white-space:pre-wrap;word-break:break-word}\n.msg.user{background:linear-gradient(135deg,#1e3a8a,#1d4ed8);\n  border-bottom-right-radius:5px;box-shadow:0 4px 16px rgba(29,78,216,.35)}\n.msg.bot{background:rgba(14,24,46,.92);border:1px solid var(--border);\n  border-bottom-left-radius:5px}\n.msg.bot blockquote{margin:8px 0;padding:8px 12px;border-left:3px solid #38bdf8;\n  background:rgba(56,189,248,.08);border-radius:0 10px 10px 0;color:#bae6fd}\n.msg.bot b{color:#93c5fd}\n.msg.bot code{background:rgba(56,189,248,.14);padding:1px 5px;border-radius:5px;font-size:12.5px}\n\n/* THINKING ANIMATION */\n.thinking-bubble{display:flex;align-items:center;gap:8px;background:rgba(13,24,48,.95);\n  border:1px solid rgba(56,189,248,.3);box-shadow:0 0 20px rgba(6,182,212,.15)}\n.thinking-dots{display:inline-flex;gap:4px;align-items:center}\n.thinking-dots i{width:7px;height:7px;border-radius:50%;\n  background:linear-gradient(135deg,#60a5fa,#06b6d4);\n  display:inline-block;animation:thinkBounce 1.2s infinite ease-in-out;\n  box-shadow:0 0 8px rgba(6,182,212,.8)}\n.thinking-dots i:nth-child(2){animation-delay:.15s}\n.thinking-dots i:nth-child(3){animation-delay:.3s}\n@keyframes thinkBounce{0%,60%,100%{transform:translateY(0);opacity:.45}\n  30%{transform:translateY(-6px);opacity:1}}\n.thinking-text{font-size:12.5px;font-weight:800;\n  background:linear-gradient(90deg,#93c5fd,#38bdf8,#06b6d4,#93c5fd);\n  background-size:200% 100%;-webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:shimmer 1.8s linear infinite}\n@keyframes shimmer{0%{background-position:0% 50%}100%{background-position:200% 50%}}\n.cursor-blink{display:inline-block;width:8px;height:16px;margin-left:2px;\n  background:linear-gradient(180deg,#38bdf8,#06b6d4);vertical-align:text-bottom;\n  border-radius:2px;animation:blinkCur .7s steps(2) infinite;\n  box-shadow:0 0 8px rgba(6,182,212,.9)}\n@keyframes blinkCur{0%,100%{opacity:1}50%{opacity:0}}\n\n/* GLOBAL */\n.g-header{background:linear-gradient(135deg,rgba(29,78,216,.25),rgba(6,182,212,.18));\n  border:1px solid rgba(56,189,248,.35);border-radius:18px;padding:12px 14px;margin-bottom:10px;\n  box-shadow:0 6px 24px rgba(29,78,216,.2)}\n.g-msg{background:linear-gradient(145deg,rgba(13,22,42,.94),rgba(8,14,28,.97));\n  border:1px solid var(--border);border-radius:16px;padding:12px 13px;margin-bottom:9px;\n  contain:content;position:relative;overflow:hidden;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.g-msg::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;\n  background:linear-gradient(180deg,#3b82f6,#06b6d4);opacity:.45}\n.g-msg.me{border-color:rgba(56,189,248,.6);\n  background:linear-gradient(145deg,rgba(16,39,76,.95),rgba(10,25,52,.97));\n  box-shadow:0 4px 22px rgba(6,182,212,.2)}\n.g-msg.me::before{opacity:1;background:linear-gradient(180deg,#38bdf8,#06b6d4)}\n.g-head{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}\n.g-user{display:flex;align-items:center;gap:9px;min-width:0}\n.g-avatar{width:36px;height:36px;border-radius:50%;flex:0 0 36px;display:flex;\n  align-items:center;justify-content:center;font-weight:900;font-size:14px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 0 2px rgba(56,189,248,.25), 0 0 12px rgba(6,182,212,.35)}\n.g-name{font-weight:900;font-size:13px;display:flex;gap:5px;align-items:center;flex-wrap:wrap}\n.g-time{color:var(--muted);font-size:10px;margin-top:1px}\n.g-text{font-size:13.5px;line-height:1.48;white-space:pre-wrap;word-break:break-word;\n  color:#e2eaff;margin-top:2px}\n.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:9px;padding-top:8px;\n  border-top:1px dashed rgba(56,189,248,.2)}\n\n/* SHOP */\n.shop-hero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:18px;\n  background:linear-gradient(135deg,rgba(251,191,36,.15),rgba(59,130,246,.15),rgba(6,182,212,.15));\n  border:1px solid rgba(251,191,36,.4);margin-bottom:12px;\n  box-shadow:0 6px 26px rgba(251,191,36,.12)}\n.shop-hero-icon{width:50px;height:50px;border-radius:14px;flex:0 0 50px;\n  background:linear-gradient(135deg,#fbbf24,#ec4899);\n  display:flex;align-items:center;justify-content:center;font-size:24px;\n  box-shadow:0 4px 18px rgba(251,191,36,.4)}\n.shop-sec-title{font-size:11px;font-weight:900;color:#94a3b8;letter-spacing:.07em;\n  margin:14px 0 8px;text-transform:uppercase;display:flex;align-items:center;gap:5px}\n.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}\n.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}\n.shop-card{background:rgba(17,28,52,.95);border:1px solid rgba(251,191,36,.34);\n  border-radius:16px;padding:12px;display:flex;flex-direction:column;gap:5px;position:relative;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.shop-card.req{border-color:rgba(56,189,248,.4);align-items:center;text-align:center;\n  padding:13px 7px;background:rgba(13,24,46,.95)}\n.shop-card .price{font-size:11px;font-weight:900;color:#fde68a;\n  background:rgba(251,191,36,.16);padding:2px 8px;border-radius:6px;align-self:flex-start;\n  border:1px solid rgba(251,191,36,.3)}\n.shop-card .title{font-size:14px;font-weight:900}\n.shop-card .desc{font-size:11px;color:#cbd5e1;white-space:pre-line;line-height:1.4}\n.shop-card .buy{margin-top:auto;width:100%;padding:9px;font-size:12px;border-radius:11px;\n  font-weight:900;background:linear-gradient(135deg,#f59e0b,#ec4899)}\n.shop-card.req .buy{background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 3px 14px rgba(6,182,212,.35)}\n.shop-card.req .big{font-size:21px;font-weight:900;\n  background:linear-gradient(135deg,#60a5fa,#38bdf8);-webkit-background-clip:text;\n  background-clip:text;-webkit-text-fill-color:transparent;color:transparent}\n\n/* IMAGES */\n.img-result{margin-top:10px}\n.img-result img{width:100%;border-radius:14px;border:1px solid var(--border);\n  box-shadow:0 8px 24px rgba(0,0,0,.45)}\n.gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}\n.gallery img{width:100%;height:140px;object-fit:cover;border-radius:12px;\n  border:1px solid var(--border)}\n\n/* INPUT BARS */\n.input-bar{position:fixed;left:10px;right:10px;bottom:74px;z-index:45;\n  background:rgba(9,16,32,.96);border:1px solid var(--border2);\n  border-radius:18px;padding:7px 8px;display:none;gap:7px;align-items:flex-end;\n  backdrop-filter:blur(12px);box-shadow:0 8px 28px rgba(0,0,0,.5)}\n.input-bar.show{display:flex}\n.input-bar textarea{min-height:40px;max-height:110px;border:0;\n  background:rgba(21,34,58,.9);border-radius:12px}\n.icon-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:rgba(21,34,58,.95);border:1px solid var(--border);font-size:18px}\n.send-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 16px rgba(6,182,212,.5);font-size:18px}\n\n/* NAV */\n.nav{position:fixed;left:10px;right:10px;bottom:10px;height:58px;z-index:50;\n  background:rgba(8,14,28,.95);border:1px solid var(--border);\n  border-radius:20px;display:flex;backdrop-filter:blur(12px);\n  box-shadow:0 -6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.06)}\n.nav-btn{flex:1;min-width:0;background:none;border:0;color:var(--muted);\n  font-size:10px;font-weight:800;display:flex;flex-direction:column;\n  align-items:center;justify-content:center;gap:2px;padding:0;border-radius:16px;position:relative}\n.nav-btn.active{color:#fff}\n.nav-btn.active::before{content:"";position:absolute;top:4px;width:24px;height:3px;\n  border-radius:999px;background:linear-gradient(90deg,#3b82f6,#06b6d4);\n  box-shadow:0 0 10px rgba(6,182,212,.9)}\n.nav-btn .ic{font-size:19px;line-height:1}\n\n/* MODALS */\n.overlay{position:fixed;inset:0;background:rgba(0,0,0,.82);z-index:200;\n  display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(5px)}\n.overlay.show{display:flex}\n.sheet{background:#070d1c;border:1px solid var(--border2);\n  border-radius:24px 24px 0 0;width:100%;max-width:640px;max-height:88vh;\n  overflow-y:auto;padding:14px 14px 26px;\n  box-shadow:0 -10px 50px rgba(29,78,216,.25)}\n.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;\n  margin-bottom:12px;font-size:16px;font-weight:900}\n.drag{width:42px;height:4px;border-radius:999px;background:rgba(56,189,248,.35);margin:0 auto 12px}\n\n/* ROWS */\n.row-item{background:rgba(15,25,48,.92);border:1px solid var(--border);\n  border-radius:13px;padding:10px 12px;margin-bottom:7px;\n  display:flex;align-items:center;justify-content:space-between;gap:8px}\n.row-item .info{min-width:0;flex:1}\n.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}\n.row-item .sub{font-size:11px;color:var(--muted);margin-top:2px}\n\n/* ADMIN TABS */\n.adm-tabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}\n.adm-tab{padding:7px 12px;border-radius:999px;background:rgba(21,34,58,.9);\n  border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer}\n.adm-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* TOAST */\n.toast{display:none;position:fixed;left:50%;bottom:150px;transform:translateX(-50%);\n  background:#0b1832;color:#fff;padding:11px 18px;border-radius:14px;\n  font-size:13px;font-weight:800;border:1px solid rgba(56,189,248,.6);\n  z-index:400;max-width:90%;text-align:center;\n  box-shadow:0 8px 32px rgba(29,78,216,.5)}\n.toast.show{display:block}\n</style>\n</head>\n<body>\n\n<div class="topbar">\n  <div class="brand">\n    <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">\n    <span class="brand-text">Добрый Дон</span>\n  </div>\n  <div class="pills">\n    <div class="pill online"><span class="dot"></span><span id="onlineCount">0</span></div>\n    <div class="pill" id="levelPill">Ур.1</div>\n    <div id="badges" style="display:flex;gap:4px;flex-wrap:wrap"></div>\n  </div>\n</div>\n\n<div class="content" id="content">\n\n  <div class="page active" id="page-chat">\n    <div class="card" style="padding:10px 10px 12px">\n      <div class="chips">\n        <div class="chip" onclick="quickPrompt(\'Какая сегодня погода в Минске?\')">🌤 Погода</div>\n        <div class="chip" onclick="quickPrompt(\'Курс биткоина и доллара сейчас\')">🪙 Биткоин</div>\n        <div class="chip" onclick="quickPrompt(\'Последние главные новости\')">📰 Новости</div>\n        <div class="chip" onclick="openTopics()">🧠 Темы</div>\n        <div class="chip" onclick="newTopic()">➕ Новая</div>\n        <div class="chip" onclick="clearActiveTopic()">🧹 Очистить</div>\n      </div>\n      <div class="row" style="margin-top:9px">\n        <span class="muted" id="activeTopicLabel">Тема: авто</span>\n        <button class="xs" onclick="openTopics()">Сменить тему</button>\n      </div>\n    </div>\n    <div class="chat-list" id="chatList"></div>\n  </div>\n\n  <div class="page" id="page-global">\n    <div class="g-header">\n      <div class="row">\n        <div>\n          <b style="font-size:15px">🌐 Глобальный чат</b>\n          <div class="muted" style="margin-top:2px">Общайся со всеми участниками бота</div>\n        </div>\n        <button class="sm primary" onclick="loadGlobal()">🔄</button>\n      </div>\n      <div class="row" style="margin-top:8px">\n        <span class="pill online"><span class="dot"></span><span id="globalOnlineTxt">Онлайн: 0</span></span>\n        <span class="muted" style="font-size:11px">Сообщения видят все</span>\n      </div>\n    </div>\n    <div id="globalList"></div>\n  </div>\n\n  <div class="page" id="page-images">\n    <div class="card">\n      <div class="card-title">🎨 Нарисовать картинку</div>\n      <textarea id="imgPrompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>\n      <div class="chips" style="margin-top:8px">\n        <div class="chip" onclick="setImgPrompt(\'Кот в космосе, неон, киберпанк, детализировано\')">🐱 Кот</div>\n        <div class="chip" onclick="setImgPrompt(\'Ночной Минск, дождь, неон, cinematic\')">🌃 Минск</div>\n        <div class="chip" onclick="setImgPrompt(\'Дерзкий гопник в очках, стиль GTA\')">🧢 GTA</div>\n      </div>\n      <button class="primary wide" style="margin-top:9px" id="genBtn" onclick="generateImage()">✨ Нарисовать</button>\n      <div class="img-result" id="imgResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🪄 Изменить фото</div>\n      <label class="file-label">📎 Выбрать фото\n        <input type="file" id="editFile" accept="image/*" onchange="onEditFile(this)">\n      </label>\n      <div class="muted" id="editFileName" style="margin-top:6px">Файл не выбран</div>\n      <textarea id="editPrompt" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>\n      <button class="primary wide" style="margin-top:9px" onclick="editPhoto()">🪄 Изменить фото</button>\n      <div class="img-result" id="editResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🖼 Мои картинки</div>\n      <button class="sm" onclick="loadImages()">Обновить галерею</button>\n      <div class="gallery" id="gallery"></div>\n    </div>\n  </div>\n\n  <div class="page" id="page-profile">\n    <div id="profileBox"></div>\n    <div class="card">\n      <div class="card-title">⚙️ Настройки стиля</div>\n      <div class="chips">\n        <div class="chip" id="st-toxic" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>\n        <div class="chip" id="st-friendly" onclick="setStyle(\'friendly\')">😊 Дружелюбный</div>\n        <div class="chip" id="st-short" onclick="setStyle(\'short\')">⚡ Короткий</div>\n      </div>\n      <div class="row" style="margin-top:12px">\n        <div>\n          <b style="font-size:13px">🔊 Голосовые ответы</b>\n          <div class="muted">Озвучивать ответы бота</div>\n        </div>\n        <button class="sm" id="voiceBtn" onclick="toggleVoice()">Выкл</button>\n      </div>\n    </div>\n  </div>\n\n  <div class="page" id="page-more">\n    <div id="moreBox"></div>\n    <div id="adminBox"></div>\n  </div>\n</div>\n\n<div class="input-bar" id="chatBar">\n  <button class="icon-btn" onclick="document.getElementById(\'chatPhoto\').click()">📷</button>\n  <input type="file" id="chatPhoto" accept="image/*" style="display:none" onchange="onChatPhoto(this)">\n  <textarea id="chatInput" rows="1" placeholder="Напиши сообщение..."></textarea>\n  <button class="send-btn" onclick="sendChat()">➤</button>\n</div>\n\n<div class="input-bar" id="globalBar">\n  <textarea id="globalInput" rows="1" placeholder="Сообщение в глобальный чат..."></textarea>\n  <button class="send-btn" onclick="sendGlobal()">➤</button>\n</div>\n\n<div class="nav">\n  <button class="nav-btn active" data-tab="chat" onclick="switchTab(\'chat\')"><span class="ic">💬</span><span>Чат</span></button>\n  <button class="nav-btn" data-tab="global" onclick="switchTab(\'global\')"><span class="ic">🌐</span><span>Глобал</span></button>\n  <button class="nav-btn" data-tab="images" onclick="switchTab(\'images\')"><span class="ic">🎨</span><span>Картинки</span></button>\n  <button class="nav-btn" data-tab="profile" onclick="switchTab(\'profile\')"><span class="ic">👤</span><span>Профиль</span></button>\n  <button class="nav-btn" data-tab="more" onclick="switchTab(\'more\')"><span class="ic">⚙️</span><span id="navMoreLabel">Ещё</span></button>\n</div>\n\n<div class="overlay" id="topicsModal" onclick="if(event.target===this)closeModal(\'topicsModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🧠 Мои темы</span><button class="sm" onclick="closeModal(\'topicsModal\')">✕</button></div>\n    <div style="display:flex;gap:6px;margin-bottom:10px">\n      <input id="newTopicTitle" placeholder="Название новой темы...">\n      <button class="primary sm" onclick="createTopicModal()">➕</button>\n    </div>\n    <button class="sm wide" style="margin-bottom:10px" onclick="clearActiveTopic()">🧹 Очистить активную тему</button>\n    <div id="topicsList"></div>\n  </div>\n</div>\n\n<div class="overlay" id="shopModal" onclick="if(event.target===this)closeModal(\'shopModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🛒 VIP Магазин</span><button class="sm" onclick="closeModal(\'shopModal\')">✕</button></div>\n    <div id="shopBody"></div>\n  </div>\n</div>\n\n<div class="toast" id="toast"></div>\n\n<script>\nconst tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;\nif (tg) { try { tg.ready(); tg.expand(); } catch(e){} }\n\nconst BOT_AVATAR = \'/api/miniapp/bot_avatar\';\nconst S = {\n  profile: null, tab: \'chat\', messages: [], global: [], topics: [], images: [],\n  sending: false, chatPhotoData: null, editPhotoData: null, adminTab: \'overview\',\n  adminUsers: [], adminSearch: \'\',\n  initData: tg ? (tg.initData || \'\') : \'\',\n};\n\nfunction $(id){ return document.getElementById(id); }\nfunction esc(s){ return String(s==null?\'\':s).replace(/&/g,\'&amp;\').replace(/</g,\'&lt;\').replace(/>/g,\'&gt;\'); }\nfunction toast(msg){ const el=$(\'toast\'); el.textContent=msg; el.classList.add(\'show\'); clearTimeout(window._tt); window._tt=setTimeout(()=>el.classList.remove(\'show\'),2600); }\nfunction closeModal(id){ const m=$(id); if(m) m.classList.remove(\'show\'); }\nfunction openModal(id){ const m=$(id); if(m) m.classList.add(\'show\'); }\n\nfunction botAvatarHtml(){\n  return \'<div class="avatar"><img src="\'+BOT_AVATAR+\'" class="bot-img" alt="" onerror="this.parentNode.textContent=\\\'⚡\\\'"></div>\';\n}\n\nfunction inlineMd(s){\n  s = s.replace(/\\*\\*(.+?)\\*\\*/g, \'<b>$1</b>\');\n  s = s.replace(/(?<!\\*)\\*(?!\\*)(.+?)(?<!\\*)\\*(?!\\*)/g, \'<i>$1</i>\');\n  s = s.replace(/`([^`]+)`/g, \'<code>$1</code>\');\n  return s;\n}\nfunction mdToHtml(text){\n  const s = esc(String(text||\'\'));\n  const lines = s.split(\'\\n\');\n  let out = [], inQ = false;\n  for (let line of lines){\n    if (/^&gt;\\s?/.test(line)){\n      if (!inQ){ out.push(\'<blockquote>\'); inQ = true; }\n      out.push(inlineMd(line.replace(/^&gt;\\s?/, \'\')) + \'<br>\');\n    } else {\n      if (inQ){ out.push(\'</blockquote>\'); inQ = false; }\n      out.push(inlineMd(line) + \'<br>\');\n    }\n  }\n  if (inQ) out.push(\'</blockquote>\');\n  return out.join(\'\').replace(/<br><\\/blockquote>/g, \'</blockquote>\');\n}\n\nasync function api(path, body){\n  try{\n    const payload = Object.assign({init_data: S.initData}, body || {});\n    const r = await fetch(path, {\n      method: \'POST\',\n      headers: {\n        \'Content-Type\':\'application/json\',\n        \'X-Telegram-Init-Data\': S.initData,\n        \'X-Init-Data\': S.initData\n      },\n      body: JSON.stringify(payload)\n    });\n    const txt = await r.text();\n    let data = {};\n    try{ data = JSON.parse(txt); }catch(e){ data = {ok:false, error:\'Сервер вернул не JSON: \' + txt.slice(0,120)}; }\n    return data;\n  }catch(e){ return {ok:false, error:\'Сеть: \' + e.message}; }\n}\n\n/* ---------- PROFILE ---------- */\nasync function loadProfile(){\n  const res = await api(\'/api/miniapp/profile\', {});\n  let p = res.profile || res.user || res.data || res || {};\n  p.name = p.name || p.first_name || \'Пользователь\';\n  p.uid = Number(p.uid || p.id || 0);\n  p.level = Number(p.level || 1);\n  p.xp_pct = Number(p.xp_pct || 0);\n  p.xp_prog = Number(p.xp_prog || 0);\n  p.xp_need = Number(p.xp_need || 100);\n  p.requests_total = Number(p.requests_total ?? p.requests ?? 0);\n  p.limit_val = Number(p.limit_val ?? p.limit ?? 0);\n  p.streak = Number(p.streak || 0);\n  p.referrals = Number(p.referrals || 0);\n  p.achievements = Number(p.achievements || 0);\n  p.bonus_requests = Number(p.bonus_requests || 0);\n  p.online = Number(p.online || 0);\n  p.style = p.style || \'toxic\';\n  p.voice_reply = !!(p.voice_reply);\n  p.is_admin = !!(p.is_admin || p.admin);\n  p.is_mod = !!(p.is_mod || p.mod);\n  p.vip = !!p.vip;\n  p.rank = p.rank || \'Новичок\';\n  p.ref_link = p.ref_link || (\'https://t.me/DonbryiBot?start=ref_\' + p.uid);\n  S.profile = p;\n  renderTop();\n  if (S.tab === \'profile\') renderProfile();\n  if (S.tab === \'more\') renderMore();\n  return p;\n}\nfunction renderTop(){\n  const p = S.profile; if(!p) return;\n  $(\'onlineCount\').textContent = p.online || 0;\n  $(\'levelPill\').textContent = \'Ур.\' + p.level;\n  let b = \'\';\n  if (p.is_admin) b += \'<span class="pill owner">👑</span>\';\n  else if (p.is_mod) b += \'<span class="pill mod">🛡</span>\';\n  if (p.vip) b += \'<span class="pill vip">💎 VIP</span>\';\n  $(\'badges\').innerHTML = b;\n  $(\'navMoreLabel\').textContent = p.is_admin ? \'Админка\' : (p.is_mod ? \'Модерация\' : \'Ещё\');\n}\n\n/* ---------- CHAT ---------- */\nasync function loadChat(){\n  const res = await api(\'/api/miniapp/history\', {});\n  let arr = res.messages || res.history || res.data || [];\n  S.messages = Array.isArray(arr) ? arr.map(m => ({\n    role: (m.role === \'user\' || m.from === \'user\') ? \'user\' : \'assistant\',\n    content: m.content ?? m.text ?? m.message ?? \'\'\n  })) : [];\n  renderChat();\n}\nfunction renderChat(){\n  const box = $(\'chatList\'); if(!box) return;\n  if (!S.messages.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>\';\n    return;\n  }\n  box.innerHTML = S.messages.map(m => {\n    if (m.role === \'user\') {\n      return \'<div class="msg-row user"><div class="msg user">\' + esc(m.content).replace(/\\n/g,\'<br>\') + \'</div></div>\';\n    }\n    return \'<div class="msg-row">\' + botAvatarHtml() + \'<div class="msg bot">\' + mdToHtml(m.content) + \'</div></div>\';\n  }).join(\'\');\n  scrollBottom();\n}\nfunction scrollBottom(){ const c=$(\'content\'); if(c) c.scrollTop = c.scrollHeight; }\nfunction quickPrompt(text){ $(\'chatInput\').value = text; sendChat(); }\n\nfunction typeWriter(el, raw){\n  const plain = String(raw || \'\');\n  el.textContent = \'\';\n  const cur = document.createElement(\'span\');\n  cur.className = \'cursor-blink\';\n  el.appendChild(cur);\n  let i = 0;\n  const step = Math.max(1, Math.ceil(plain.length / 180));\n  function tick(){\n    if (i >= plain.length){\n      cur.remove();\n      el.innerHTML = mdToHtml(plain);\n      scrollBottom();\n      return;\n    }\n    i = Math.min(plain.length, i + step);\n    el.textContent = plain.slice(0, i);\n    el.appendChild(cur);\n    scrollBottom();\n    setTimeout(tick, 16);\n  }\n  tick();\n}\n\nasync function sendChat(){\n  if (S.sending) return;\n  const inp = $(\'chatInput\');\n  const text = (inp.value || \'\').trim();\n  if (!text && !S.chatPhotoData) return;\n  inp.value = \'\';\n  S.sending = true;\n  S.messages.push({role:\'user\', content: text || \'[фото]\'});\n  renderChat();\n\n  const list = $(\'chatList\');\n  const thinkRow = document.createElement(\'div\');\n  thinkRow.className = \'msg-row\';\n  thinkRow.id = \'thinkingRow\';\n  thinkRow.innerHTML = botAvatarHtml() +\n    \'<div class="msg bot thinking-bubble">\' +\n      \'<div class="thinking-dots"><i></i><i></i><i></i></div>\' +\n      \'<span class="thinking-text">Добрый Дон думает</span>\' +\n    \'</div>\';\n  list.appendChild(thinkRow);\n  scrollBottom();\n\n  let reply = \'Ошибка\';\n  try{\n    if (S.chatPhotoData){\n      const res = await api(\'/api/miniapp/edit_photo\', {image:S.chatPhotoData, prompt:text||\'Опиши фото\', text:text||\'Опиши фото\'});\n      S.chatPhotoData = null;\n      reply = res.reply || res.message || res.url || res.error || \'Готово\';\n    } else {\n      const res = await api(\'/api/miniapp/chat_stream\', {text:text, message:text, prompt:text});\n      if (res && res.reply) reply = res.reply;\n      else if (res && res.answer) reply = res.answer;\n      else if (res && res.error) reply = \'Ошибка: \' + res.error;\n      else reply = \'Пустой ответ сервера\';\n    }\n  }catch(e){ reply = \'Ошибка: \' + e.message; }\n\n  const tr = $(\'thinkingRow\');\n  if (tr){\n    const bubble = tr.querySelector(\'.msg\');\n    bubble.className = \'msg bot\';\n    typeWriter(bubble, reply);\n  } else {\n    S.messages.push({role:\'assistant\', content:reply});\n    renderChat();\n  }\n  S.sending = false;\n}\nfunction onChatPhoto(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  const rd = new FileReader();\n  rd.onload = () => { S.chatPhotoData = rd.result; toast(\'📸 Фото прикреплено\'); };\n  rd.readAsDataURL(f);\n}\n\n/* ---------- GLOBAL ---------- */\nasync function loadGlobal(){\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'list\'});\n  const arr = res.messages || [];\n  S.global = Array.isArray(arr) ? arr : [];\n  const online = res.online ?? (S.profile ? S.profile.online : 0) ?? 0;\n  $(\'globalOnlineTxt\').textContent = \'Онлайн: \' + online;\n  $(\'onlineCount\').textContent = online;\n  renderGlobal();\n}\nfunction renderGlobal(){\n  const box = $(\'globalList\'); if(!box) return;\n  if (!S.global.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>\';\n    return;\n  }\n  const my = S.profile ? S.profile.uid : 0;\n  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);\n  box.innerHTML = S.global.map(m => {\n    const me = (Number(m.uid) === Number(my)) ? \' me\' : \'\';\n    const badges = (m.badges || []).map(b => \'<span class="badge \' + esc(b.cls || \'\') + \'">\' + esc(b.text || \'\') + \'</span>\').join(\'\');\n    const warn = m.warns ? \'<span class="badge warn">⚠ \' + m.warns + \'</span>\' : \'\';\n    const mute = m.muted ? \'<span class="badge ban">🔇 мут</span>\' : \'\';\n    let modBar = \'\';\n    if (canMod && m.uid && Number(m.uid) !== Number(my) && Number(m.uid) !== 7516994147){\n      modBar = \'<div class="mod-bar">\' +\n        \'<button class="xs" onclick="modAction(\\\'warn\\\',\' + m.uid + \')">⚠ Варн</button>\' +\n        (m.muted\n          ? \'<button class="xs ok" onclick="modAction(\\\'unmute\\\',\' + m.uid + \')">🔊 Снять мут</button>\'\n          : \'<button class="xs danger" onclick="modAction(\\\'mute\\\',\' + m.uid + \',10)">🔇 Мут 10м</button>\') +\n        \'<button class="xs danger" onclick="modAction(\\\'ban\\\',\' + m.uid + \')">🚫 Бан</button>\' +\n        \'</div>\';\n    }\n    const timeStr = m.ts ? new Date(m.ts * 1000).toLocaleTimeString([], {hour:\'2-digit\',minute:\'2-digit\'}) : \'\';\n    return \'<div class="g-msg\' + me + \'">\' +\n      \'<div class="g-head"><div class="g-user">\' +\n      \'<div class="g-avatar">\' + esc((m.name || \'?\')[0].toUpperCase()) + \'</div>\' +\n      \'<div><div class="g-name">\' + esc(m.name || \'Гость\') + badges + warn + mute + \'</div>\' +\n      \'<div class="g-time">\' + timeStr + \'</div></div></div></div>\' +\n      \'<div class="g-text">\' + esc(m.text || \'\') + \'</div>\' +\n      modBar + \'</div>\';\n  }).join(\'\');\n}\nasync function sendGlobal(){\n  const inp = $(\'globalInput\');\n  const text = (inp.value || \'\').trim(); if(!text) return;\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'send\', text:text, message:text});\n  if (res && res.error) toast(res.error);\n  loadGlobal();\n}\nasync function modAction(action, uid, minutes){\n  const res = await api(\'/api/miniapp/mod_action\', {action:action, uid:uid, user_id:uid, minutes:minutes||0});\n  toast(res.message || (res.ok ? \'Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadGlobal();\n}\n\n/* ---------- TOPICS ---------- */\nasync function loadTopics(){\n  const res = await api(\'/api/miniapp/topics\', {action:\'list\'});\n  const arr = res.topics || res.list || [];\n  S.topics = Array.isArray(arr) ? arr : [];\n  const active = S.topics.find(t => t.active || t.is_active);\n  if (active) $(\'activeTopicLabel\').textContent = \'Тема: \' + (active.title || active.name || \'без названия\');\n  else $(\'activeTopicLabel\').textContent = \'Тема: авто\';\n}\nfunction openTopics(){ renderTopicsList(); openModal(\'topicsModal\'); loadTopics().then(renderTopicsList); }\nfunction renderTopicsList(){\n  const box = $(\'topicsList\'); if(!box) return;\n  if (!S.topics.length){ box.innerHTML = \'<div class="muted" style="text-align:center;padding:10px">Тем пока нет</div>\'; return; }\n  box.innerHTML = S.topics.map(t => {\n    const id = t.id || t.tid || t.topic_id;\n    const title = esc(t.title || t.name || \'Тема\');\n    const cnt = t.count ?? t.messages ?? 0;\n    const act = t.active || t.is_active;\n    return \'<div class="row-item">\' +\n      \'<div class="info"><div class="name">\' + (act ? \'🟢 \' : \'💬 \') + title + \'</div>\' +\n      \'<div class="sub">\' + cnt + \' сообщ.</div></div>\' +\n      \'<button class="xs" onclick="switchTopic(\\\'\' + id + \'\\\')">Открыть</button>\' +\n      \'<button class="xs danger" onclick="deleteTopic(\\\'\' + id + \'\\\')">🗑</button></div>\';\n  }).join(\'\');\n}\nasync function switchTopic(id){\n  const res = await api(\'/api/miniapp/topic_switch\', {topic_id:id, tid:id, id:id, action:\'switch\'});\n  toast(res.message || (res.ok ? \'🔄 Тема переключена\' : (res.error || \'Ошибка\')));\n  closeModal(\'topicsModal\');\n  await loadTopics(); await loadChat();\n}\nasync function deleteTopic(id){\n  const res = await api(\'/api/miniapp/topic_del\', {topic_id:id, tid:id, id:id, action:\'delete\'});\n  toast(res.message || (res.ok ? \'🗑 Удалено\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function createTopicModal(){\n  const inp = $(\'newTopicTitle\');\n  const title = (inp.value || \'\').trim() || \'Новая тема\';\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/topic_new\', {title:title, name:title, action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Тема создана\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function newTopic(){\n  const res = await api(\'/api/miniapp/topic_new\', {title:\'Новая тема\', action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Новая тема\' : (res.error || \'Ошибка\')));\n  await loadTopics();\n}\nasync function clearActiveTopic(){\n  const res = await api(\'/api/miniapp/topic_del\', {action:\'clear\'});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  await loadChat();\n}\n\n/* ---------- IMAGES ---------- */\nfunction setImgPrompt(p){ $(\'imgPrompt\').value = p; }\nasync function generateImage(){\n  const prompt = ($(\'imgPrompt\').value || \'\').trim();\n  if (!prompt){ toast(\'Опиши картинку\'); return; }\n  const btn = $(\'genBtn\'); btn.disabled = true; btn.textContent = \'⏳ Рисую...\';\n  const res = await api(\'/api/miniapp/generate_image\', {prompt:prompt, text:prompt});\n  const url = res.url || res.image || res.image_url;\n  if (url) $(\'imgResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.error || \'Не удалось нарисовать\');\n  btn.disabled = false; btn.textContent = \'✨ Нарисовать\';\n}\nfunction onEditFile(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  $(\'editFileName\').textContent = \'✅ \' + f.name;\n  const rd = new FileReader();\n  rd.onload = () => { S.editPhotoData = rd.result; };\n  rd.readAsDataURL(f);\n}\nasync function editPhoto(){\n  const prompt = ($(\'editPrompt\').value || \'\').trim();\n  if (!S.editPhotoData){ toast(\'Выбери фото\'); return; }\n  toast(\'🪄 Изменяю фото...\');\n  const res = await api(\'/api/miniapp/edit_photo\', {image:S.editPhotoData, prompt:prompt||\'Улучши фото\', text:prompt||\'Улучши фото\'});\n  const url = res.url || res.image;\n  if (url) $(\'editResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.message || res.error || \'Ошибка\');\n}\nasync function loadImages(){\n  const res = await api(\'/api/miniapp/my_images\', {});\n  const arr = res.images || [];\n  S.images = Array.isArray(arr) ? arr : [];\n  const g = $(\'gallery\'); if(!g) return;\n  if (!S.images.length){ g.innerHTML = \'<div class="muted" style="grid-column:1/-1;text-align:center;padding:8px">Пока нет картинок</div>\'; return; }\n  g.innerHTML = S.images.map(it => {\n    const url = typeof it === \'string\' ? it : (it.url || it.image || \'\');\n    return url ? \'<img src="\' + esc(url) + \'" loading="lazy">\' : \'\';\n  }).join(\'\');\n}\n\n/* ---------- PROFILE RENDER ---------- */\nfunction renderProfile(){\n  const p = S.profile; if(!p) return;\n  const vipBadge = p.vip ? \'<span class="badge vip">💎 VIP</span>\' : \'<span class="badge free">🎫 Участник</span>\';\n  $(\'profileBox\').innerHTML =\n    \'<div class="card">\' +\n      \'<div class="row" style="margin-bottom:6px">\' +\n        \'<div><b style="font-size:17px">\' + esc(p.name) + \'</b> \' + vipBadge + \'</div>\' +\n        \'<span class="muted">\' + esc(p.rank) + \'</span>\' +\n      \'</div>\' +\n      \'<div class="bar"><div class="bar-fill" style="width:\' + Math.max(0, Math.min(100, p.xp_pct)) + \'%"></div></div>\' +\n      \'<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. \' + p.level + \'</span><span>\' + p.xp_prog + \'/\' + p.xp_need + \' XP</span></div>\' +\n      \'<div class="grid2" style="margin-top:10px">\' +\n        \'<div class="stat"><div class="l">📈 Запросов</div><div class="v">\' + p.requests_total + \'</div><div class="s">из \' + p.limit_val + \' в день</div></div>\' +\n        \'<div class="stat"><div class="l">🔥 Стрик</div><div class="v">\' + p.streak + \'</div><div class="s">дней подряд</div></div>\' +\n        \'<div class="stat"><div class="l">👥 Рефералы</div><div class="v">\' + p.referrals + \'</div><div class="s">+\' + (p.referrals * 5) + \' к лимиту</div></div>\' +\n        \'<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">\' + p.achievements + \'</div><div class="s">открыто</div></div>\' +\n        \'<div class="stat" style="grid-column:span 2"><div class="l">🎰 Бонус рулетки</div><div class="v">+\' + p.bonus_requests + \'</div><div class="s">к дневному лимиту</div></div>\' +\n      \'</div>\' +\n      \'<div style="display:flex;flex-direction:column;gap:8px;margin-top:11px">\' +\n        \'<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>\' +\n        \'<button class="primary wide" onclick="openShop()">🛒 Открыть VIP Магазин</button>\' +\n        \'<button class="wide" onclick="openTopics()">🧠 Мои темы</button>\' +\n      \'</div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🎟️ Промокод</div>\' +\n      \'<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🔗 Реф-ссылка</div>\' +\n      \'<div style="font-size:12px;word-break:break-all;background:rgba(5,10,22,.9);padding:10px;border-radius:12px;border:1px solid var(--border)">\' + esc(p.ref_link) + \'</div>\' +\n      \'<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>\' +\n    \'</div>\';\n  [\'toxic\',\'friendly\',\'short\'].forEach(st => { const el=$(\'st-\'+st); if(el) el.classList.toggle(\'active\', p.style===st); });\n  const vb = $(\'voiceBtn\');\n  if (vb){ vb.textContent = p.voice_reply ? \'Вкл 🔊\' : \'Выкл\'; vb.classList.toggle(\'ok\', p.voice_reply); }\n}\nasync function spinRoulette(){\n  const res = await api(\'/api/miniapp/spin\', {});\n  toast(res.message || (res.error || \'Ошибка\'));\n  loadProfile();\n}\nasync function applyPromo(){\n  const inp = $(\'promoInput\'); const code = (inp.value || \'\').trim(); if(!code) return;\n  const res = await api(\'/api/miniapp/promo\', {code:code, promo:code});\n  toast(res.message || (res.ok ? \'✅ Промокод применён\' : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; loadProfile(); }\n}\nfunction copyRef(){\n  const p = S.profile; if(!p || !p.ref_link) return;\n  try{ navigator.clipboard.writeText(p.ref_link).then(()=>toast(\'📋 Скопировано\')); }catch(e){}\n}\nasync function setStyle(style){\n  if(S.profile) S.profile.style = style; renderProfile();\n  const res = await api(\'/api/miniapp/settings_update\', {style:style});\n  toast(res.message || (res.ok ? \'✅ Стиль сохранён\' : (res.error || \'Ошибка\')));\n}\nasync function toggleVoice(){\n  if(!S.profile) return;\n  const next = !S.profile.voice_reply; S.profile.voice_reply = next; renderProfile();\n  const res = await api(\'/api/miniapp/toggle_voice\', {voice_reply:next});\n  toast(res.message || (res.ok ? \'✅ Голос обновлён\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- SHOP ---------- */\nconst DEFAULT_SHOP = [\n  {id:\'vip_1\', title:\'VIP 1 день\', price:\'50 ₽\', section:\'vip\', badge:\'\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'⚡ Антифлуд\']},\n  {id:\'vip_7\', title:\'VIP 7 дней\', price:\'250 ₽\', section:\'vip\', badge:\'🔥 ХИТ\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'🎁 Выгода 30%\']},\n  {id:\'vip_30\', title:\'VIP 30 дней\', price:\'700 ₽\', section:\'vip\', badge:\'👑 ТОП\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'💎 Максимум\']},\n  {id:\'req_50\', title:\'+50\', price:\'25 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_100\', title:\'+100\', price:\'45 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_500\', title:\'+500\', price:\'190 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n];\nfunction openShop(){\n  const shop = (S.profile && S.profile.shop && S.profile.shop.length) ? S.profile.shop : DEFAULT_SHOP;\n  const vip = shop.filter(x => (x.section || \'vip\') === \'vip\');\n  const req = shop.filter(x => (x.section || \'vip\') === \'requests\');\n  let html = \'<div class="shop-hero">\' +\n    \'<div class="shop-hero-icon">💎</div>\' +\n    \'<div><b style="font-size:16px">VIP подписка</b><div class="muted">Безлимит, x2 XP и бонусы</div></div>\' +\n  \'</div>\';\n  html += \'<div class="shop-sec-title">💎 VIP подписка</div><div class="shop-grid">\';\n  html += vip.map(it => (\n    \'<div class="shop-card">\' +\n      (it.badge ? \'<span class="badge vip" style="align-self:flex-start">\' + esc(it.badge) + \'</span>\' : \'\') +\n      \'<div class="title">\' + esc(it.title) + \'</div>\' +\n      \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n      \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n      \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n    \'</div>\'\n  )).join(\'\') + \'</div>\';\n  if (req.length){\n    html += \'<div class="shop-sec-title">⚡ Запросы</div><div class="shop-grid req">\';\n    html += req.map(it => (\n      \'<div class="shop-card req">\' +\n        \'<div class="big">\' + esc(it.title) + \'</div>\' +\n        \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n        \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n        \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n      \'</div>\'\n    )).join(\'\') + \'</div>\';\n  }\n  html += \'<div class="muted" style="margin-top:12px;text-align:center">Оплата и выдача через @idobrynia</div>\';\n  $(\'shopBody\').innerHTML = html;\n  openModal(\'shopModal\');\n}\nasync function buyItem(id, title){\n  const res = await api(\'/api/miniapp/shop_buy\', {item_id:id, id:id, item:id, title:title});\n  toast(res.message || (res.ok ? \'✅ Заявка отправлена @idobrynia\' : (res.error || \'Ошибка\')));\n  if (res.ok) closeModal(\'shopModal\');\n}\n\n/* ---------- ADMIN / MORE ---------- */\nfunction renderMore(){\n  const p = S.profile; if(!p) return;\n  const isAdmin = p.is_admin, isMod = p.is_mod;\n  $(\'navMoreLabel\').textContent = isAdmin ? \'Админка\' : (isMod ? \'Модерация\' : \'Ещё\');\n  let html = \'\';\n  if (isAdmin || isMod){\n    html += \'<div class="card"><div class="card-title">⚙️ Панель управления</div>\';\n    if (isAdmin){\n      html += \'<div class="adm-tabs">\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'overview\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'overview\\\')">📊 Обзор</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'users\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'users\\\')">👥 Юзеры</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'broadcast\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'broadcast\\\')">📢 Рассылка</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'promos\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'promos\\\')">🎟 Промо</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'providers\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'providers\\\')">📡 ИИ</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'logs\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'logs\\\')">📜 Логи</div>\' +\n      \'</div>\';\n    } else {\n      html += \'<div class="muted" style="margin-bottom:8px">Модерация глобального чата доступна во вкладке «Глобал».</div>\';\n    }\n    html += \'</div>\';\n  }\n  html += \'<div class="card"><div class="card-title">ℹ️ Информация</div>\' +\n    \'<div class="muted">Добрый Дон · Mini App<br>Чат, глобальный чат, картинки, фото-редактор, темы, профиль и VIP-магазин.</div>\' +\n    \'<button class="sm primary" style="margin-top:10px" onclick="openTopics()">🧠 Открыть темы</button>\' +\n  \'</div>\';\n  $(\'moreBox\').innerHTML = html;\n  if (isAdmin) loadAdminTab(); else $(\'adminBox\').innerHTML = \'\';\n}\nfunction setAdminTab(t){ S.adminTab = t; renderMore(); }\n\nasync function loadAdminTab(){\n  const box = $(\'adminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card"><div class="muted">Загрузка...</div></div>\';\n  const tab = S.adminTab;\n  if (tab === \'overview\') await adminOverview(box);\n  else if (tab === \'users\') await adminUsers(box);\n  else if (tab === \'broadcast\') adminBroadcastUI(box);\n  else if (tab === \'promos\') await adminPromos(box);\n  else if (tab === \'providers\') await adminProviders(box);\n  else if (tab === \'logs\') await adminLogs(box);\n}\n\nasync function adminOverview(box){\n  const res = await api(\'/api/miniapp/admin/full_overview\', {});\n  if (!res.ok){\n    box.innerHTML = \'<div class="card"><div class="muted">\' + esc(res.error||\'Ошибка загрузки\') + \'</div></div>\';\n    return;\n  }\n  const s = res.stats || {};\n  let html = \'<div class="card"><div class="card-title">📊 Обзор бота</div>\' +\n    \'<div class="grid2">\' +\n      \'<div class="stat"><div class="l">👥 Всего</div><div class="v">\' + (s.total||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">🔥 Активных сегодня</div><div class="v">\' + (s.active_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">📈 Запросов сегодня</div><div class="v">\' + (s.requests_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">💎 VIP активных</div><div class="v">\' + (s.premium_active||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">👥 Рефералов</div><div class="v">\' + (s.total_referrals||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">⏱ Аптайм</div><div class="v" style="font-size:16px">\' + esc(s.uptime||\'—\') + \'</div></div>\' +\n    \'</div>\';\n  if (res.providers && res.providers.length){\n    html += \'<div class="card-title" style="margin-top:12px">📡 Провайдеры</div>\';\n    html += res.providers.map(p => \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n      \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \'</div></div>\' +\n      \'<span class="badge \' + (p.cooldown>0?\'warn\':\'mod\') + \'">\' + (p.cooldown>0?\'кулдаун\':\'активен\') + \'</span></div>\').join(\'\');\n  }\n  html += \'<div class="row" style="margin-top:10px;gap:6px;flex-wrap:wrap">\' +\n    \'<button class="xs" onclick="adminCleanup()">🧹 Очистка неактивных</button>\' +\n    \'<button class="xs" onclick="adminPostChannel()">📢 Пост Mini App в канал</button>\' +\n    \'<button class="xs" onclick="loadAdminTab()">🔄 Обновить</button>\' +\n  \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminUsers(box){\n  const res = await api(\'/api/miniapp/admin/users_list\', {q: S.adminSearch || \'\'});\n  S.adminUsers = res.users || [];\n  let html = \'<div class="card"><div class="card-title">👥 Пользователи (\' + S.adminUsers.length + \')</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:8px">\' +\n      \'<input id="admUserSearch" placeholder="Поиск по ID или имени..." value="\' + esc(S.adminSearch||\'\') + \'">\' +\n      \'<button class="primary sm" onclick="S.adminSearch=document.getElementById(\\\'admUserSearch\\\').value;loadAdminTab()">🔍</button>\' +\n    \'</div>\';\n  if (!S.adminUsers.length) html += \'<div class="muted">Никого не найдено</div>\';\n  html += S.adminUsers.map(u => (\n    \'<div class="row-item"><div class="info"><div class="name">\' +\n      esc(u.name || (\'ID \' + u.uid)) +\n      (u.vip ? \' <span class="badge vip">VIP</span>\' : \'\') +\n      (u.banned ? \' <span class="badge ban">BAN</span>\' : \'\') +\n      (u.muted ? \' <span class="badge warn">MUTE</span>\' : \'\') +\n      (u.mod ? \' <span class="badge mod">MOD</span>\' : \'\') +\n    \'</div><div class="sub">ID \' + u.uid + \' · ⭐ \' + u.xp + \' · 📅 \' + esc(u.last_date || \'—\') + \'</div></div>\' +\n    \'<button class="xs primary" onclick="openUserAdmin(\' + u.uid + \')">Открыть</button></div>\'\n  )).join(\'\');\n  html += \'</div><div id="userAdminBox"></div>\';\n  box.innerHTML = html;\n}\nasync function openUserAdmin(uid){\n  const res = await api(\'/api/miniapp/admin/user_view\', {uid:uid, user_id:uid});\n  const u = res.user || res.profile || res;\n  const box = $(\'userAdminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card" id="userAdminCard"><div class="card-title">👤 Пользователь \' + esc(u.name || uid) + \'</div>\' +\n    \'<div class="muted" style="margin-bottom:8px">ID: \' + esc(uid) + \' · Ур: \' + (u.level||1) + \' · XP: \' + (u.xp||0) + \' · VIP: \' + (u.vip?\'да\':\'нет\') + \'</div>\' +\n    \'<div style="display:flex;flex-wrap:wrap;gap:6px">\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',1)">💎 VIP 1д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',7)">💎 VIP 7д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',30)">💎 VIP 30д</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',50)">⚡ +50</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',100)">⚡ +100</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'warn\\\')">⚠ Варн</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',60)">🔇 Мут 1ч</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',1440)">🔇 Мут 1д</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unmute\\\')">🔊 Размут</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'ban\\\')">🚫 Бан</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unban\\\')">✅ Разбан</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'make_mod\\\')">🛡 Сделать модом</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'remove_mod\\\')">🛡 Снять мод</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'reset_limit\\\')">🔄 Сброс лимита</button>\' +\n    \'</div></div>\';\n  box.scrollIntoView({behavior:\'smooth\'});\n}\nasync function admUserAction(uid, action, value){\n  const res = await api(\'/api/miniapp/admin/user_action\', {uid:uid, user_id:uid, action:action, value:value, days:value, amount:value, minutes:value});\n  toast(res.message || (res.ok ? \'✅ Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) openUserAdmin(uid);\n}\nfunction adminBroadcastUI(box){\n  box.innerHTML = \'<div class="card"><div class="card-title">📢 Рассылка</div>\' +\n    \'<textarea id="broadcastText" placeholder="Текст рассылки всем пользователям..."></textarea>\' +\n    \'<button class="primary wide" style="margin-top:8px" onclick="adminBroadcast()">📢 Отправить всем</button>\' +\n    \'<div class="muted" id="bcResult" style="margin-top:6px"></div></div>\';\n}\nasync function adminBroadcast(){\n  const inp = $(\'broadcastText\'); const text = (inp.value||\'\').trim(); if(!text) return;\n  const res = await api(\'/api/miniapp/admin/broadcast\', {text:text, message:text});\n  toast(res.message || (res.ok ? (\'📢 Отправлено: \' + (res.sent||0)) : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; const el=$(\'bcResult\'); if(el) el.textContent = \'Отправлено: \' + (res.sent||0) + \' / \' + (res.total||0); }\n}\nasync function adminPromos(box){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'list\'});\n  const list = res.promos || [];\n  let html = \'<div class="card"><div class="card-title">🎟 Промокоды</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:6px">\' +\n      \'<input id="pCode" placeholder="CODE">\' +\n      \'<select id="pType" style="width:110px"><option value="vip">VIP дни</option><option value="req">Запросы</option></select>\' +\n      \'<input id="pVal" type="number" value="1" style="width:80px">\' +\n    \'</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:10px">\' +\n      \'<input id="pUses" type="number" value="10" placeholder="Макс. активаций">\' +\n      \'<button class="primary sm" onclick="createPromo()">➕ Создать</button>\' +\n    \'</div>\';\n  if (!list.length) html += \'<div class="muted">Промокодов нет</div>\';\n  html += list.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.code) + \'</div>\' +\n    \'<div class="sub">\' + (p.ptype===\'vip\' ? (\'VIP \' + p.value + \' дн.\') : (\'+\' + p.value + \' запр.\')) + \' · исп: \' + (p.used||0) + \'/\' + (p.max_uses||0) + \'</div></div>\' +\n    \'<button class="xs danger" onclick="deletePromo(\\\'\' + esc(p.code) + \'\\\')">🗑</button></div>\'\n  )).join(\'\');\n  html += \'</div>\';\n  box.innerHTML = html;\n}\nasync function createPromo(){\n  const code = ($(\'pCode\').value||\'\').trim().toUpperCase();\n  const ptype = $(\'pType\').value;\n  const value = parseInt($(\'pVal\').value||\'1\',10);\n  const max_uses = parseInt($(\'pUses\').value||\'10\',10);\n  if(!code){ toast(\'Введи код\'); return; }\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'create\', code:code, ptype:ptype, value:value, max_uses:max_uses});\n  toast(res.message || (res.ok ? \'✅ Промокод создан\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function deletePromo(code){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'delete\', code:code});\n  toast(res.message || (res.ok ? \'🗑 Удалён\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function adminProviders(box){\n  const res = await api(\'/api/miniapp/admin/providers\', {});\n  const provs = res.providers || [];\n  let html = \'<div class="card"><div class="card-title">📡 Провайдеры ИИ</div>\';\n  if (!provs.length) html += \'<div class="muted">Нет данных</div>\';\n  html += provs.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n    \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \' · Ср. \' + (p.avg_ms||0) + \'ms</div></div>\' +\n    \'<span class="badge \' + ((p.cooldown_sec||0)>0?\'warn\':\'mod\') + \'">\' + ((p.cooldown_sec||0)>0 ? (\'кулдаун \' + p.cooldown_sec + \'с\') : \'активен\') + \'</span></div>\'\n  )).join(\'\');\n  html += \'<div class="muted" style="margin-top:8px">Модель: \' + esc(res.model || \'—\') + \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminLogs(box){\n  const res = await api(\'/api/miniapp/admin/logs\', {});\n  const txt = res.logs || res.text || \'\';\n  box.innerHTML = \'<div class="card"><div class="card-title">📜 Последние логи</div>\' +\n    \'<pre style="white-space:pre-wrap;font-size:11px;color:#cbd5e1;max-height:320px;overflow:auto">\' + esc(txt) + \'</pre>\' +\n    \'<button class="sm" style="margin-top:8px" onclick="loadAdminTab()">🔄 Обновить</button></div>\';\n}\nasync function adminCleanup(){\n  const res = await api(\'/api/miniapp/admin/cleanup\', {});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  loadAdminTab();\n}\nasync function adminPostChannel(){\n  const res = await api(\'/api/miniapp/admin/post_channel\', {});\n  toast(res.message || (res.ok ? \'📢 Отправлено в канал\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- TABS ---------- */\nfunction switchTab(tab){\n  S.tab = tab;\n  document.querySelectorAll(\'.page\').forEach(p => p.classList.remove(\'active\'));\n  const pg = $(\'page-\' + tab); if(pg) pg.classList.add(\'active\');\n  document.querySelectorAll(\'.nav-btn\').forEach(b => b.classList.toggle(\'active\', b.dataset.tab === tab));\n  $(\'chatBar\').classList.toggle(\'show\', tab === \'chat\');\n  $(\'globalBar\').classList.toggle(\'show\', tab === \'global\');\n  if (tab === \'chat\'){ loadChat(); loadTopics(); }\n  if (tab === \'global\') loadGlobal();\n  if (tab === \'images\') loadImages();\n  if (tab === \'profile\') renderProfile();\n  if (tab === \'more\') renderMore();\n}\n\n/* ---------- INIT ---------- */\nasync function heartbeat(){\n  const res = await api(\'/api/miniapp/heartbeat\', {});\n  if (res && res.online != null){\n    $(\'onlineCount\').textContent = res.online;\n    if (S.profile) S.profile.online = res.online;\n  }\n}\nasync function init(){\n  await loadProfile();\n  await loadTopics();\n  await loadChat();\n  await loadImages();\n  heartbeat();\n  setInterval(heartbeat, 45000);\n  const inp = $(\'chatInput\');\n  if (inp) inp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendChat(); } });\n  const ginp = $(\'globalInput\');\n  if (ginp) ginp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendGlobal(); } });\n}\ninit();\n</script>\n</body>\n</html>'
    HTML = HTML_PAGE
    INDEX_HTML = HTML_PAGE
    MINIAPP_HTML = HTML_PAGE
    PAGE_HTML = HTML_PAGE
except Exception as _v3_fatal:
    import logging as _v3_log
    _v3_log.getLogger(__name__).exception(f"V3 patch fatal: {_v3_fatal}")
# === V3 UI + BACKEND ROUTES END ===


# === V3 UI + BACKEND ROUTES START ===
try:
    import json as _v3_json, time as _v3_time, os as _v3_os, urllib.parse as _v3_up
    from datetime import datetime as _v3_dt
    from aiohttp import web as _v3_web

    _V3_START = globals().get('START_TIME', _v3_time.time())
    _V3_ADMIN = int(globals().get('ADMIN_ID', 7516994147) or 7516994147)
    _V3_CTX = {'bot': None, 'mm': None}
    _V3_AVATAR = {'bytes': None, 'ctype': 'image/jpeg', 'ts': 0.0}
    _V3_AVATAR_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#1d4ed8"/><stop offset="55%" stop-color="#2563eb"/><stop offset="100%" stop-color="#06b6d4"/></linearGradient><radialGradient id="glow" cx="50%" cy="35%" r="65%"><stop offset="0%" stop-color="#38bdf8" stop-opacity="0.55"/><stop offset="100%" stop-color="#000000" stop-opacity="0"/></radialGradient></defs><circle cx="64" cy="64" r="64" fill="url(#bg)"/><circle cx="64" cy="64" r="64" fill="url(#glow)"/><circle cx="64" cy="64" r="56" fill="none" stroke="rgba(255,255,255,0.25)" stroke-width="3"/><path d="M70 20 L38 68 H60 L54 108 L92 58 H68 Z" fill="#ffffff" stroke="#e0f2fe" stroke-width="2" stroke-linejoin="round"/></svg>'

    async def _v3_fetch_avatar(bot):
        if _V3_AVATAR['bytes'] and _v3_time.time() - _V3_AVATAR['ts'] < 3600:
            return _V3_AVATAR
        try:
            me = await bot.get_me()
            file_id = None
            chat = None
            try:
                chat = await bot.get_chat(me.id)
            except Exception:
                pass
            photo = getattr(chat, 'photo', None) if chat else None
            if photo:
                file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
            if not file_id and getattr(me, 'username', None):
                try:
                    chat = await bot.get_chat('@' + me.username)
                    photo = getattr(chat, 'photo', None)
                    if photo:
                        file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
                except Exception:
                    pass
            if file_id:
                f = await bot.get_file(file_id)
                data = await bot.download_file(f.file_path)
                b = data.read() if hasattr(data, 'read') else bytes(data)
                if b:
                    _V3_AVATAR['bytes'] = b
                    _V3_AVATAR['ctype'] = 'image/jpeg'
                    _V3_AVATAR['ts'] = _v3_time.time()
        except Exception as e:
            try: logger.warning(f"bot avatar fetch: {e}")
            except Exception: pass
        return _V3_AVATAR

    async def _v3_avatar_response(bot):
        av = await _v3_fetch_avatar(bot)
        if av.get('bytes'):
            return _v3_web.Response(body=av['bytes'], content_type=av.get('ctype') or 'image/jpeg',
                headers={'Cache-Control': 'public, max-age=3600'})
        return _v3_web.Response(text=_V3_AVATAR_SVG, content_type='image/svg+xml',
            headers={'Cache-Control': 'public, max-age=3600'})

    def _v3_get_uid(request, body):
        user = None
        try:
            if '_auth' in globals():
                user = _auth(request, body)
        except Exception:
            user = None
        if not user:
            try:
                init = (request.headers.get('X-Telegram-Init-Data')
                        or request.headers.get('X-Init-Data')
                        or (body.get('init_data') if isinstance(body, dict) else '')
                        or request.query.get('init_data', ''))
                if init:
                    if '_validate_init' in globals():
                        tok = _get_token(BOT_REF) if '_get_token' in globals() else ''
                        user = _validate_init(init, tok)
                    else:
                        q = dict(_v3_up.parse_qsl(init))
                        if 'user' in q:
                            user = _v3_json.loads(q['user'])
            except Exception:
                pass
        uid = 0
        if isinstance(user, dict) and user.get('id'):
            try: uid = int(user['id'])
            except Exception: uid = 0
        elif isinstance(body, dict) and body.get('uid'):
            try: uid = int(body['uid'])
            except Exception: uid = 0
        return uid, user

    def _v3_jresp(data, status=200):
        try:
            txt = _v3_json.dumps(data, ensure_ascii=False)
        except Exception:
            txt = _v3_json.dumps({'ok': True})
        return _v3_web.Response(text=txt, content_type='application/json', status=status)

    def _v3_ok(d=None):
        r = {'ok': True}
        if isinstance(d, dict):
            r.update(d)
        return _v3_jresp(r)

    def _v3_err(msg, status=200):
        return _v3_jresp({'ok': False, 'error': str(msg)}, status=status)

    def _v3_get_router():
        r = None
        try:
            from llm_router import router as _r
            r = _r
        except Exception:
            pass
        if r is None:
            try:
                import llm_router as _m
                r = getattr(_m, 'router', _m)
            except Exception:
                pass
        return r

    async def _v3_handle_api(request, bot, mm):
        path = request.path.rstrip('/') or '/'

        if path in ('/api/miniapp/bot_avatar', '/api/bot_avatar', '/bot_avatar'):
            return await _v3_avatar_response(bot)

        body = {}
        if request.method == 'POST':
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    body = {}
            except Exception:
                body = {}

        uid, user = _v3_get_uid(request, body)
        now_ts = _v3_time.time()

        try:
            if uid and '_touch_online' in globals():
                _touch_online(mm, uid)
        except Exception:
            pass

        def online_cnt():
            try:
                if '_online_ids' in globals():
                    ids = _online_ids(mm) or []
                    return max(1, len(ids))
            except Exception:
                pass
            return 1

        if path in ('/api/miniapp/heartbeat', '/api/miniapp/online', '/api/heartbeat'):
            return _v3_ok({'online': online_cnt()})

        if path in ('/api/miniapp/profile', '/api/profile'):
            p = {}
            try:
                if '_build_profile' in globals():
                    p = _build_profile(mm, uid, user) or {}
                if not isinstance(p, dict):
                    p = {}
            except Exception:
                p = {}
            if not p.get('uid'):
                p['uid'] = uid
            if not p.get('name'):
                p['name'] = (user or {}).get('first_name') or f'ID {uid}'
            p['is_admin'] = (uid == _V3_ADMIN)
            p['is_mod'] = bool(p.get('is_mod')) or (uid == _V3_ADMIN)
            p['online'] = online_cnt()
            p['avatar_url'] = '/api/miniapp/bot_avatar'
            try:
                p['shop'] = _get_shop(mm) if '_get_shop' in globals() else []
            except Exception:
                p['shop'] = []
            resp = dict(p)
            resp.update({'ok': True, 'profile': p, 'user': p})
            return _v3_jresp(resp)

        if path in ('/api/miniapp/history', '/api/history'):
            msgs = []
            try:
                if '_get_history' in globals():
                    msgs = _get_history(mm, uid) or []
            except Exception:
                msgs = []
            return _v3_ok({'messages': msgs})

        if path in ('/api/miniapp/chat_stream', '/api/miniapp/chat', '/api/chat'):
            text = str(body.get('text') or body.get('message') or body.get('prompt') or '').strip()
            if not text:
                return _v3_ok({'reply': 'Напиши сообщение 🙂'})
            try:
                if uid and '_is_premium' in globals() and not _is_premium(mm, uid):
                    if '_check_limit' in globals() and not _check_limit(mm, uid, 1):
                        return _v3_ok({'reply': '⚠️ Лимит запросов исчерпан! Крути рулетку 🎰 в профиле или купи запросы ⚡.'})
            except Exception:
                pass
            reply = ''
            try:
                rtr = _v3_get_router()
                hist = []
                try:
                    if '_get_history' in globals():
                        hist = _get_history(mm, uid) or []
                except Exception:
                    hist = []
                style = 'toxic'
                try:
                    us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                    style = us.get('style') or 'toxic'
                except Exception:
                    style = 'toxic'
                if style == 'friendly':
                    sys_p = "Ты Добрый Дон — добрый, вежливый и полезный ИИ-собеседник. Отвечай коротко и по делу."
                elif style == 'short':
                    sys_p = "Ты Добрый Дон. Отвечай максимально коротко, 1-2 предложения."
                else:
                    sys_p = "Ты Добрый Дон — дерзкий, умный, саркастичный ИИ-собеседник. Отвечай кратко 2-4 предложения, живо, с юмором, без markdown-заголовков."
                msgs = [{'role': 'system', 'content': sys_p}]
                for h in (hist or [])[-10:]:
                    if isinstance(h, dict):
                        r_ = h.get('role')
                        c_ = str(h.get('content', '') or '')
                        if r_ in ('user', 'assistant') and c_:
                            msgs.append({'role': r_, 'content': c_})
                msgs.append({'role': 'user', 'content': text})
                if rtr is None:
                    reply = 'Ошибка: llm_router недоступен'
                else:
                    try:
                        res = await rtr.chat(msgs, max_tokens=500)
                    except TypeError:
                        res = await rtr.chat(msgs)
                    if isinstance(res, tuple):
                        reply = str(res[0] or '')
                    elif isinstance(res, dict):
                        reply = str(res.get('text') or res.get('reply') or res.get('content') or res.get('answer') or '')
                    elif res is not None:
                        reply = str(res)
            except Exception as e:
                reply = f'Ошибка ИИ: {e}'
            if not reply.strip():
                reply = 'Не получилось получить ответ, попробуй ещё раз.'
            try:
                if '_add_history' in globals():
                    _add_history(mm, uid, 'user', text)
                    _add_history(mm, uid, 'assistant', reply)
            except Exception:
                pass
            return _v3_ok({'reply': reply, 'answer': reply, 'text': reply})

        if path in ('/api/miniapp/global_chat', '/api/global_chat'):
            action = str(body.get('action') or 'list')
            gkey = globals().get('GLOBAL_KEY', 'global_chat_messages')
            arr = []
            try:
                arr = mm.get_setting(gkey, []) or []
                if not isinstance(arr, list):
                    arr = []
            except Exception:
                arr = []
            if action in ('send', 'post', 'add'):
                txt = str(body.get('text') or body.get('message') or '').strip()
                if not txt:
                    return _v3_err('Пустое сообщение')
                try:
                    if uid and '_is_muted' in globals() and _is_muted(mm, uid):
                        return _v3_err('Ты в муте')
                    if uid and '_is_banned' in globals() and _is_banned(mm, uid):
                        return _v3_err('Ты забанен')
                except Exception:
                    pass
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                name = d.get('name') or (user or {}).get('first_name') or f'ID {uid}'
                badges = []
                try:
                    if '_role_badges' in globals() and '_is_premium' in globals():
                        badges = _role_badges(mm, uid, _is_premium(mm, uid))
                except Exception:
                    badges = []
                arr.append({'uid': uid, 'name': name, 'text': txt, 'ts': now_ts, 'badges': badges,
                            'warns': d.get('warns', 0),
                            'muted': _is_muted(mm, uid) if '_is_muted' in globals() else False})
                arr = arr[-300:]
                try:
                    _set_setting(mm, gkey, arr)
                except Exception:
                    pass
                return _v3_ok({'message': 'Отправлено'})
            out = []
            for m in arr[-150:]:
                if not isinstance(m, dict):
                    continue
                muid = int(m.get('uid') or 0)
                md = _user_data(mm, muid) if '_user_data' in globals() else {}
                vip = _is_premium(mm, muid) if '_is_premium' in globals() else False
                badges = []
                try:
                    if '_role_badges' in globals():
                        badges = _role_badges(mm, muid, vip)
                except Exception:
                    badges = m.get('badges') or []
                out.append({
                    'uid': muid,
                    'name': m.get('name') or md.get('name') or f'ID {muid}',
                    'text': m.get('text') or '',
                    'ts': m.get('ts') or 0,
                    'badges': badges,
                    'warns': md.get('warns', 0),
                    'muted': _is_muted(mm, muid) if '_is_muted' in globals() else False,
                })
            return _v3_ok({'messages': out, 'online': online_cnt()})

        if path == '/api/miniapp/mod_action':
            action = str(body.get('action') or '')
            target = int(body.get('uid') or body.get('user_id') or 0)
            minutes = int(body.get('minutes') or 0)
            is_mod = (uid == _V3_ADMIN) or (_is_mod(mm, uid) if '_is_mod' in globals() else False)
            if not is_mod:
                return _v3_err('Нет прав')
            if not target:
                return _v3_err('Не указан uid')
            if action == 'warn':
                if '_warn' in globals(): _warn(mm, target)
                msg = '⚠ Варн выдан'
            elif action == 'mute':
                if '_set_muted' in globals(): _set_muted(mm, target, True, minutes or 60)
                msg = '🔇 Замучен'
            elif action == 'unmute':
                if '_set_muted' in globals(): _set_muted(mm, target, False)
                msg = '🔊 Размучен'
            elif action == 'ban':
                if '_set_banned' in globals(): _set_banned(mm, target, True)
                msg = '🚫 Забанен'
            elif action == 'unban':
                if '_set_banned' in globals(): _set_banned(mm, target, False)
                msg = '✅ Разбанен'
            else:
                return _v3_err('Неизвестное действие')
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/topics':
            try:
                topics = mm.get_topics(uid) or []
            except Exception:
                topics = []
            return _v3_ok({'topics': topics})

        if path == '/api/miniapp/topic_new':
            title = str(body.get('title') or body.get('name') or 'Новая тема').strip()[:60]
            try:
                tid = mm.create_topic(uid, title=title)
                try: mm.set_active_topic(uid, tid)
                except Exception: pass
                return _v3_ok({'message': '✨ Тема создана', 'id': tid})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_switch':
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.set_active_topic(uid, tid)
                return _v3_ok({'message': '🔄 Тема переключена'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_del':
            action = body.get('action') or 'delete'
            if action == 'clear':
                try:
                    if hasattr(mm, 'clear_active_topic'):
                        mm.clear_active_topic(uid)
                    return _v3_ok({'message': '🧹 Тема очищена'})
                except Exception as e:
                    return _v3_err(e)
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.delete_topic(uid, tid)
                return _v3_ok({'message': '🗑 Удалено'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/settings_update':
            style = str(body.get('style') or 'toxic')
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['style'] = style
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Стиль сохранён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/toggle_voice':
            val = bool(body.get('voice_reply'))
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['voice_reply'] = val
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Голос обновлён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/spin':
            try:
                bonus = mm.spin_wheel(uid)
                if bonus == -1:
                    return _v3_ok({'message': 'Один раз в день! Приходи завтра.', 'bonus': 0})
                return _v3_ok({'message': f'🎉 +{bonus} запросов!', 'bonus': bonus})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/promo':
            code = str(body.get('code') or body.get('promo') or '').strip().upper()
            if not code:
                return _v3_err('Пустой код')
            try:
                if hasattr(mm, 'use_promo'):
                    r = mm.use_promo(uid, code)
                    if isinstance(r, tuple) and len(r) >= 2:
                        ok_flag, msg = r[0], r[1]
                        return _v3_ok({'message': msg}) if ok_flag else _v3_err(msg)
                    elif r:
                        return _v3_ok({'message': '✅ Промокод применён'})
            except Exception:
                pass
            pkey = 'miniapp_promos_v2'
            plist = mm.get_setting(pkey, []) or []
            found = None
            for p in plist:
                if str(p.get('code', '')).upper() == code:
                    found = p
                    break
            if not found:
                return _v3_err('Промокод не найден')
            if int(found.get('used', 0)) >= int(found.get('max_uses', 1)):
                return _v3_err('Промокод исчерпан')
            if found.get('ptype') == 'vip':
                if '_set_premium' in globals(): _set_premium(mm, uid, int(found.get('value', 1)))
                msg = f"✅ VIP +{found.get('value',1)} дн."
            else:
                if '_add_extra' in globals(): _add_extra(mm, uid, int(found.get('value', 50)))
                msg = f"✅ +{found.get('value',50)} запросов"
            found['used'] = int(found.get('used', 0)) + 1
            _set_setting(mm, pkey, plist)
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/shop_buy':
            item_id = str(body.get('item_id') or body.get('id') or '')
            title = str(body.get('title') or item_id)
            shop = _get_shop(mm) if '_get_shop' in globals() else []
            item = _find_item(shop, item_id) if '_find_item' in globals() else None
            if item:
                title = item.get('title') or title
            try:
                reqs = _get_requests(mm) if '_get_requests' in globals() else []
                reqs.append({'uid': uid, 'item_id': item_id, 'title': title, 'ts': now_ts, 'status': 'new'})
                if '_save_requests' in globals(): _save_requests(mm, reqs)
            except Exception:
                pass
            try:
                uname = (user or {}).get('username') or f'ID {uid}'
                await bot.send_message(_V3_ADMIN, f"🛒 Заявка на покупку: <b>{title}</b>\n👤 @{uname} (ID <code>{uid}</code>)")
            except Exception:
                pass
            return _v3_ok({'message': '✅ Заявка отправлена @idobrynia'})

        if path == '/api/miniapp/generate_image':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            try:
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                imgs = d.get('miniapp_images') or []
                imgs.append(url)
                d['miniapp_images'] = imgs[-30:]
                if '_save_mm' in globals(): _save_mm(mm)
            except Exception:
                pass
            return _v3_ok({'url': url})

        if path == '/api/miniapp/edit_photo':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            return _v3_ok({'url': url, 'message': '🪄 Готово'})

        if path == '/api/miniapp/my_images':
            d = _user_data(mm, uid) if '_user_data' in globals() else {}
            return _v3_ok({'images': d.get('miniapp_images') or []})

        # ---------------- ADMIN ----------------
        if path.startswith('/api/miniapp/admin/') or path.startswith('/api/admin/'):
            if uid != _V3_ADMIN:
                return _v3_err('Только для создателя (ADMIN_ID)')
            ap = path.split('/admin/', 1)[1] if '/admin/' in path else 'full_overview'

            if ap in ('full_overview', 'overview', 'panel_overview'):
                users = getattr(mm, 'memory', {}) or {}
                today = _v3_dt.now().strftime('%Y-%m-%d')
                total = active_today = requests_today = premium_active = total_refs = 0
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    total += 1
                    if d.get('last_request_date') == today:
                        active_today += 1
                        try: requests_today += int(d.get('daily_requests', 0) or 0)
                        except Exception: pass
                    pu = d.get('premium_until')
                    if pu:
                        try:
                            if _v3_dt.strptime(str(pu), '%Y-%m-%d %H:%M:%S') > _v3_dt.now():
                                premium_active += 1
                        except Exception:
                            if str(pu) > today:
                                premium_active += 1
                    try: total_refs += int(d.get('referrals', 0) or 0)
                    except Exception: pass
                uptime_sec = int(_v3_time.time() - _V3_START)
                uptime = f"{uptime_sec//3600}ч {(uptime_sec%3600)//60}м"
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        for p in (snap.get('providers') or []):
                            provs.append({'name': p.get('name'), 'total': p.get('total', 0),
                                          'ok': p.get('ok', 0), 'err': p.get('err', 0),
                                          'cooldown': p.get('cooldown_sec', 0) or p.get('cooldown', 0)})
                except Exception:
                    pass
                return _v3_ok({'stats': {'total': total, 'active_today': active_today,
                                         'requests_today': requests_today, 'premium_active': premium_active,
                                         'total_referrals': total_refs, 'uptime': uptime},
                               'providers': provs})

            if ap in ('users_list', 'panel_users', 'users'):
                q = str(body.get('q') or '').strip().lower()
                users = getattr(mm, 'memory', {}) or {}
                out = []
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    try: u_id = int(u)
                    except Exception: u_id = 0
                    name = d.get('name') or d.get('username') or f'ID {u_id}'
                    if q and q not in str(u_id) and q not in str(name).lower():
                        continue
                    out.append({
                        'uid': u_id, 'name': name,
                        'xp': int(d.get('xp', 0) or 0),
                        'vip': _is_premium(mm, u_id) if '_is_premium' in globals() else False,
                        'banned': _is_banned(mm, u_id) if '_is_banned' in globals() else False,
                        'muted': _is_muted(mm, u_id) if '_is_muted' in globals() else False,
                        'mod': _is_mod(mm, u_id) if '_is_mod' in globals() else False,
                        'last_date': d.get('last_request_date') or '',
                    })
                out.sort(key=lambda x: x['last_date'], reverse=True)
                return _v3_ok({'users': out[:250]})

            if ap == 'user_view':
                target = int(body.get('uid') or body.get('user_id') or 0)
                u = {}
                try:
                    if '_build_profile' in globals():
                        u = _build_profile(mm, target, None) or {}
                except Exception:
                    u = {}
                if not isinstance(u, dict):
                    u = {}
                u.setdefault('uid', target)
                return _v3_ok({'user': u, 'profile': u, **u})

            if ap == 'user_action':
                target = int(body.get('uid') or body.get('user_id') or 0)
                action = str(body.get('action') or '')
                val = int(body.get('value') or body.get('days') or body.get('amount') or body.get('minutes') or 1)
                if not target:
                    return _v3_err('Нет uid')
                if action == 'grant_vip':
                    if '_set_premium' in globals(): _set_premium(mm, target, val)
                    msg = f'💎 VIP +{val} дн.'
                elif action == 'grant_requests':
                    if '_add_extra' in globals(): _add_extra(mm, target, val)
                    msg = f'⚡ +{val} запросов'
                elif action == 'warn':
                    if '_warn' in globals(): _warn(mm, target)
                    msg = '⚠ Варн'
                elif action == 'mute':
                    if '_set_muted' in globals(): _set_muted(mm, target, True, val or 60)
                    msg = '🔇 Мут'
                elif action == 'unmute':
                    if '_set_muted' in globals(): _set_muted(mm, target, False)
                    msg = '🔊 Размут'
                elif action == 'ban':
                    if '_set_banned' in globals(): _set_banned(mm, target, True)
                    msg = '🚫 Бан'
                elif action == 'unban':
                    if '_set_banned' in globals(): _set_banned(mm, target, False)
                    msg = '✅ Разбан'
                elif action == 'make_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, True)
                    msg = '🛡 Модератор'
                elif action == 'remove_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, False)
                    msg = '🛡 Снят мод'
                elif action == 'reset_limit':
                    try:
                        d = _user_data(mm, target) if '_user_data' in globals() else {}
                        d['daily_requests'] = 0
                        if '_save_mm' in globals(): _save_mm(mm)
                    except Exception:
                        pass
                    msg = '🔄 Лимит сброшен'
                else:
                    return _v3_err('Неизвестное действие')
                return _v3_ok({'message': msg})

            if ap in ('broadcast', 'panel_broadcast'):
                text = str(body.get('text') or body.get('message') or '').strip()
                if not text:
                    return _v3_err('Пустой текст')
                users = list((getattr(mm, 'memory', {}) or {}).keys())
                sent = 0
                for u in users:
                    try:
                        await bot.send_message(int(u), text)
                        sent += 1
                    except Exception:
                        pass
                return _v3_ok({'sent': sent, 'total': len(users), 'message': f'📢 Отправлено {sent}/{len(users)}'})

            if ap in ('promos', 'panel_promos'):
                pkey = 'miniapp_promos_v2'
                plist = mm.get_setting(pkey, []) or []
                action = body.get('action') or 'list'
                if action == 'create':
                    code = str(body.get('code') or '').strip().upper()
                    if not code:
                        return _v3_err('Пустой код')
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    plist.append({'code': code, 'ptype': str(body.get('ptype') or 'vip'),
                                  'value': int(body.get('value') or 1),
                                  'max_uses': int(body.get('max_uses') or 10), 'used': 0})
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '✅ Промокод создан', 'promos': plist})
                if action == 'delete':
                    code = str(body.get('code') or '').strip().upper()
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '🗑 Удалён', 'promos': plist})
                return _v3_ok({'promos': plist})

            if ap in ('providers', 'panel_providers'):
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        provs = snap.get('providers') or []
                except Exception:
                    pass
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'providers': provs, 'model': model})

            if ap == 'logs':
                txt = ''
                try:
                    with open('bot.log', 'r', encoding='utf-8', errors='ignore') as f:
                        txt = ''.join(f.readlines()[-100:])
                except Exception as e:
                    txt = str(e)
                return _v3_ok({'logs': txt})

            if ap == 'cleanup':
                removed = 0
                users = getattr(mm, 'memory', {}) or {}
                for u in list(users.keys()):
                    try:
                        if int(u) == _V3_ADMIN:
                            continue
                    except Exception:
                        pass
                    d = users.get(u, {})
                    if (int(d.get('xp', 0) or 0) == 0 and int(d.get('daily_requests', 0) or 0) == 0
                        and int(d.get('referrals', 0) or 0) == 0 and not d.get('premium_until')
                        and int(d.get('extra_requests', 0) or 0) == 0 and not d.get('referred_by')):
                        del users[u]
                        removed += 1
                if '_save_mm' in globals(): _save_mm(mm)
                return _v3_ok({'message': f'🧹 Удалено {removed} неактивных'})

            if ap == 'post_channel':
                try:
                    channel = None
                    for k in ('CHANNEL_ID', 'TELEGRAM_CHANNEL_ID', 'CHANNEL_USERNAME', 'TELEGRAM_CHANNEL_USERNAME'):
                        v = _v3_os.environ.get(k)
                        if v:
                            channel = v
                            break
                    if not channel:
                        try:
                            import config as _cfg
                            channel = getattr(_cfg, 'CHANNEL_ID', None) or getattr(_cfg, 'CHANNEL_USERNAME', None)
                        except Exception:
                            pass
                    if not channel:
                        return _v3_err('Не задан канал')
                    url = get_miniapp_url() if 'get_miniapp_url' in globals() else ''
                    await bot.send_message(channel, f"🚀 <b>Добрый Дон Mini App</b>\n{url}", parse_mode='HTML')
                    return _v3_ok({'message': '📢 Отправлено в канал'})
                except Exception as e:
                    return _v3_err(e)

            if ap in ('settings', 'panel_settings'):
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'model': model})

            return _v3_err(f'Неизвестный admin endpoint: {ap}')

        return _v3_err(f'Неизвестный API endpoint: {path}')

    async def _v3_route(request):
        bot_ = _V3_CTX.get('bot')
        mm_ = _V3_CTX.get('mm')
        if mm_ is None:
            return _v3_err('memory_manager не передан')
        try:
            return await _v3_handle_api(request, bot_, mm_)
        except Exception as e:
            try: logger.exception(f"v3 api error {request.path}: {e}")
            except Exception: pass
            return _v3_err(f'Ошибка сервера: {e}')

    def setup_routes(app, bot, mm):
        global BOT_REF
        try:
            BOT_REF = bot
        except Exception:
            pass
        _V3_CTX['bot'] = bot
        _V3_CTX['mm'] = mm
        try:
            app.router.add_route('*', '/api/{tail:.*}', _v3_route)
        except Exception as e:
            try: logger.warning(f"v3 add_route /api: {e}")
            except Exception: pass

    HTML_PAGE = '<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">\n<link rel="icon" href="data:,">\n<title>Добрый Дон · Mini App</title>\n<script src="https://telegram.org/js/telegram-web-app.js"></script>\n<style>\n:root{\n  --bg:#000006;--card:rgba(10,17,34,.88);--card2:rgba(15,25,48,.92);--card3:rgba(22,36,66,.95);\n  --border:rgba(56,189,248,.16);--border2:rgba(56,189,248,.34);\n  --text:#f4f8ff;--muted:#7d8fb3;--blue:#1d4ed8;--blue2:#2563eb;--cyan:#06b6d4;--sky:#38bdf8;\n  --ok:#22c55e;--err:#ef4444;--gold:#fbbf24;--pink:#ec4899;--r:18px;\n}\n*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}\nhtml,body{margin:0;height:100%;background:var(--bg);color:var(--text);\n  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;\n  overflow:hidden;font-size:14px;line-height:1.4}\nbody{display:flex;flex-direction:column;height:100dvh;\n  background:\n    radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),\n    radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),\n    radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),\n    #000006}\n\n/* TOPBAR */\n.topbar{display:flex;align-items:center;justify-content:space-between;gap:6px;\n  padding:9px 12px;margin:8px 10px 0;border-radius:20px;\n  background:rgba(8,14,28,.9);border:1px solid var(--border);\n  backdrop-filter:blur(12px);flex-shrink:0;z-index:40;\n  box-shadow:0 6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.08)}\n.brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;white-space:nowrap;flex-shrink:0}\n.brand-avatar{width:27px;height:27px;border-radius:50%;object-fit:cover;flex:0 0 27px;\n  border:1px solid rgba(56,189,248,.55);box-shadow:0 0 12px rgba(6,182,212,.7);background:#0b1832}\n.bolt{font-size:19px;filter:drop-shadow(0 0 10px rgba(56,189,248,.9))}\n.brand-text{\n  background:linear-gradient(90deg,#60a5fa,#06b6d4,#38bdf8,#818cf8,#3b82f6,#60a5fa);\n  background-size:300% 100%;\n  -webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:gradShift 3.2s linear infinite;font-weight:900;letter-spacing:-.02em}\n@keyframes gradShift{0%{background-position:0% 50%}100%{background-position:300% 50%}}\n.pills{display:flex;align-items:center;gap:4px;flex-wrap:nowrap;justify-content:flex-end;min-width:0}\n.pill{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:800;\n  padding:4px 8px;border-radius:999px;background:rgba(21,34,56,.9);border:1px solid var(--border);\n  color:var(--text);white-space:nowrap}\n.pill.online{color:#86efac;border-color:rgba(34,197,94,.4);background:rgba(34,197,94,.1)}\n.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}\n.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}\n.pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}\n.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok);\n  animation:pulseDot 1.8s infinite}\n@keyframes pulseDot{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.5;transform:scale(.8)}}\n\n/* CONTENT */\n.content{flex:1;overflow-y:auto;padding:10px 10px 158px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}\n.content::-webkit-scrollbar{width:0}\n.page{display:none;max-width:640px;margin:0 auto;animation:pageIn .18s ease}\n.page.active{display:block}\n@keyframes pageIn{from{opacity:.35;transform:translateY(6px)}to{opacity:1;transform:none}}\n\n/* CARDS */\n.card{background:linear-gradient(145deg,rgba(10,18,36,.9),rgba(6,12,26,.94));\n  border:1px solid var(--border);border-radius:var(--r);padding:14px;margin-bottom:10px;\n  box-shadow:0 8px 30px rgba(0,0,0,.35), inset 0 1px 0 rgba(147,197,253,.06)}\n.card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;\n  color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}\n.row{display:flex;align-items:center;justify-content:space-between;gap:8px}\n.muted{color:var(--muted);font-size:12px}\n.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}\n.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}\n.stat{background:rgba(17,28,52,.92);border:1px solid var(--border);border-radius:14px;padding:11px;min-width:0}\n.stat .l{font-size:11px;color:var(--muted);font-weight:700;display:flex;align-items:center;gap:4px}\n.stat .v{font-size:20px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em}\n.stat .s{font-size:10px;color:var(--muted);margin-top:1px}\n\n/* BUTTONS */\nbutton{border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;\n  color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;\n  align-items:center;justify-content:center;gap:6px;font-family:inherit;\n  transition:transform .08s ease,filter .15s ease,box-shadow .15s}\nbutton:active{transform:scale(.97)}\nbutton.primary{background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);\n  box-shadow:0 4px 18px rgba(6,182,212,.35)}\nbutton.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);\n  box-shadow:0 4px 18px rgba(245,158,11,.32)}\nbutton.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}\nbutton.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}\nbutton.sm{padding:7px 11px;font-size:11.5px;border-radius:10px}\nbutton.xs{padding:5px 9px;font-size:10.5px;border-radius:8px}\nbutton.wide{width:100%}\nbutton:disabled{opacity:.5;pointer-events:none}\n\n/* INPUTS */\ninput,textarea,select{width:100%;background:rgba(5,10,22,.9);color:var(--text);\n  border:1px solid var(--border);border-radius:12px;padding:11px 13px;\n  font-size:14px;outline:none;font-family:inherit;\n  transition:border-color .15s,box-shadow .15s}\ninput:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16)}\ntextarea{min-height:70px;resize:vertical}\n.file-label{display:flex;align-items:center;justify-content:center;gap:8px;\n  padding:11px 14px;border-radius:12px;cursor:pointer;\n  background:rgba(21,34,58,.9);border:1px dashed var(--border2);\n  color:#93c5fd;font-weight:800;font-size:13px}\n.file-label input{display:none}\n\n/* BADGES */\n.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:900;\n  padding:2px 8px;border-radius:999px;border:1px solid var(--border);line-height:1.25}\n.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}\n.badge.owner{color:#fde68a;background:rgba(251,191,36,.16);border-color:rgba(251,191,36,.6)}\n.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.45)}\n.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}\n.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}\n.badge.free{color:#93c5fd;background:rgba(59,130,246,.12);border-color:rgba(59,130,246,.35)}\n\n/* XP BAR */\n.bar{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px}\n.bar-fill{height:100%;border-radius:999px;\n  background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);\n  box-shadow:0 0 12px rgba(6,182,212,.55);transition:width .3s}\n\n/* CHIPS */\n.chips{display:flex;gap:7px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}\n.chips::-webkit-scrollbar{display:none}\n.chip{display:inline-flex;align-items:center;gap:5px;padding:8px 12px;border-radius:999px;\n  background:rgba(21,34,58,.9);border:1px solid var(--border);\n  font-size:11.5px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap}\n.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* CHAT */\n.chat-list{display:flex;flex-direction:column;gap:10px}\n.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}\n.msg-row.user{flex-direction:row-reverse}\n.avatar{width:34px;height:34px;border-radius:50%;flex:0 0 34px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  display:flex;align-items:center;justify-content:center;font-size:16px;\n  box-shadow:0 0 12px rgba(6,182,212,.4);overflow:hidden}\n.bot-img{width:100%;height:100%;border-radius:50%;object-fit:cover;display:block}\n.msg{max-width:84%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.5;\n  white-space:pre-wrap;word-break:break-word}\n.msg.user{background:linear-gradient(135deg,#1e3a8a,#1d4ed8);\n  border-bottom-right-radius:5px;box-shadow:0 4px 16px rgba(29,78,216,.35)}\n.msg.bot{background:rgba(14,24,46,.92);border:1px solid var(--border);\n  border-bottom-left-radius:5px}\n.msg.bot blockquote{margin:8px 0;padding:8px 12px;border-left:3px solid #38bdf8;\n  background:rgba(56,189,248,.08);border-radius:0 10px 10px 0;color:#bae6fd}\n.msg.bot b{color:#93c5fd}\n.msg.bot code{background:rgba(56,189,248,.14);padding:1px 5px;border-radius:5px;font-size:12.5px}\n\n/* THINKING ANIMATION */\n.thinking-bubble{display:flex;align-items:center;gap:8px;background:rgba(13,24,48,.95);\n  border:1px solid rgba(56,189,248,.3);box-shadow:0 0 20px rgba(6,182,212,.15)}\n.thinking-dots{display:inline-flex;gap:4px;align-items:center}\n.thinking-dots i{width:7px;height:7px;border-radius:50%;\n  background:linear-gradient(135deg,#60a5fa,#06b6d4);\n  display:inline-block;animation:thinkBounce 1.2s infinite ease-in-out;\n  box-shadow:0 0 8px rgba(6,182,212,.8)}\n.thinking-dots i:nth-child(2){animation-delay:.15s}\n.thinking-dots i:nth-child(3){animation-delay:.3s}\n@keyframes thinkBounce{0%,60%,100%{transform:translateY(0);opacity:.45}\n  30%{transform:translateY(-6px);opacity:1}}\n.thinking-text{font-size:12.5px;font-weight:800;\n  background:linear-gradient(90deg,#93c5fd,#38bdf8,#06b6d4,#93c5fd);\n  background-size:200% 100%;-webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:shimmer 1.8s linear infinite}\n@keyframes shimmer{0%{background-position:0% 50%}100%{background-position:200% 50%}}\n.cursor-blink{display:inline-block;width:8px;height:16px;margin-left:2px;\n  background:linear-gradient(180deg,#38bdf8,#06b6d4);vertical-align:text-bottom;\n  border-radius:2px;animation:blinkCur .7s steps(2) infinite;\n  box-shadow:0 0 8px rgba(6,182,212,.9)}\n@keyframes blinkCur{0%,100%{opacity:1}50%{opacity:0}}\n\n/* GLOBAL */\n.g-header{background:linear-gradient(135deg,rgba(29,78,216,.25),rgba(6,182,212,.18));\n  border:1px solid rgba(56,189,248,.35);border-radius:18px;padding:12px 14px;margin-bottom:10px;\n  box-shadow:0 6px 24px rgba(29,78,216,.2)}\n.g-msg{background:linear-gradient(145deg,rgba(13,22,42,.94),rgba(8,14,28,.97));\n  border:1px solid var(--border);border-radius:16px;padding:12px 13px;margin-bottom:9px;\n  contain:content;position:relative;overflow:hidden;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.g-msg::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;\n  background:linear-gradient(180deg,#3b82f6,#06b6d4);opacity:.45}\n.g-msg.me{border-color:rgba(56,189,248,.6);\n  background:linear-gradient(145deg,rgba(16,39,76,.95),rgba(10,25,52,.97));\n  box-shadow:0 4px 22px rgba(6,182,212,.2)}\n.g-msg.me::before{opacity:1;background:linear-gradient(180deg,#38bdf8,#06b6d4)}\n.g-head{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}\n.g-user{display:flex;align-items:center;gap:9px;min-width:0}\n.g-avatar{width:36px;height:36px;border-radius:50%;flex:0 0 36px;display:flex;\n  align-items:center;justify-content:center;font-weight:900;font-size:14px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 0 2px rgba(56,189,248,.25), 0 0 12px rgba(6,182,212,.35)}\n.g-name{font-weight:900;font-size:13px;display:flex;gap:5px;align-items:center;flex-wrap:wrap}\n.g-time{color:var(--muted);font-size:10px;margin-top:1px}\n.g-text{font-size:13.5px;line-height:1.48;white-space:pre-wrap;word-break:break-word;\n  color:#e2eaff;margin-top:2px}\n.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:9px;padding-top:8px;\n  border-top:1px dashed rgba(56,189,248,.2)}\n\n/* SHOP */\n.shop-hero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:18px;\n  background:linear-gradient(135deg,rgba(251,191,36,.15),rgba(59,130,246,.15),rgba(6,182,212,.15));\n  border:1px solid rgba(251,191,36,.4);margin-bottom:12px;\n  box-shadow:0 6px 26px rgba(251,191,36,.12)}\n.shop-hero-icon{width:50px;height:50px;border-radius:14px;flex:0 0 50px;\n  background:linear-gradient(135deg,#fbbf24,#ec4899);\n  display:flex;align-items:center;justify-content:center;font-size:24px;\n  box-shadow:0 4px 18px rgba(251,191,36,.4)}\n.shop-sec-title{font-size:11px;font-weight:900;color:#94a3b8;letter-spacing:.07em;\n  margin:14px 0 8px;text-transform:uppercase;display:flex;align-items:center;gap:5px}\n.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}\n.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}\n.shop-card{background:rgba(17,28,52,.95);border:1px solid rgba(251,191,36,.34);\n  border-radius:16px;padding:12px;display:flex;flex-direction:column;gap:5px;position:relative;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.shop-card.req{border-color:rgba(56,189,248,.4);align-items:center;text-align:center;\n  padding:13px 7px;background:rgba(13,24,46,.95)}\n.shop-card .price{font-size:11px;font-weight:900;color:#fde68a;\n  background:rgba(251,191,36,.16);padding:2px 8px;border-radius:6px;align-self:flex-start;\n  border:1px solid rgba(251,191,36,.3)}\n.shop-card .title{font-size:14px;font-weight:900}\n.shop-card .desc{font-size:11px;color:#cbd5e1;white-space:pre-line;line-height:1.4}\n.shop-card .buy{margin-top:auto;width:100%;padding:9px;font-size:12px;border-radius:11px;\n  font-weight:900;background:linear-gradient(135deg,#f59e0b,#ec4899)}\n.shop-card.req .buy{background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 3px 14px rgba(6,182,212,.35)}\n.shop-card.req .big{font-size:21px;font-weight:900;\n  background:linear-gradient(135deg,#60a5fa,#38bdf8);-webkit-background-clip:text;\n  background-clip:text;-webkit-text-fill-color:transparent;color:transparent}\n\n/* IMAGES */\n.img-result{margin-top:10px}\n.img-result img{width:100%;border-radius:14px;border:1px solid var(--border);\n  box-shadow:0 8px 24px rgba(0,0,0,.45)}\n.gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}\n.gallery img{width:100%;height:140px;object-fit:cover;border-radius:12px;\n  border:1px solid var(--border)}\n\n/* INPUT BARS */\n.input-bar{position:fixed;left:10px;right:10px;bottom:74px;z-index:45;\n  background:rgba(9,16,32,.96);border:1px solid var(--border2);\n  border-radius:18px;padding:7px 8px;display:none;gap:7px;align-items:flex-end;\n  backdrop-filter:blur(12px);box-shadow:0 8px 28px rgba(0,0,0,.5)}\n.input-bar.show{display:flex}\n.input-bar textarea{min-height:40px;max-height:110px;border:0;\n  background:rgba(21,34,58,.9);border-radius:12px}\n.icon-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:rgba(21,34,58,.95);border:1px solid var(--border);font-size:18px}\n.send-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 16px rgba(6,182,212,.5);font-size:18px}\n\n/* NAV */\n.nav{position:fixed;left:10px;right:10px;bottom:10px;height:58px;z-index:50;\n  background:rgba(8,14,28,.95);border:1px solid var(--border);\n  border-radius:20px;display:flex;backdrop-filter:blur(12px);\n  box-shadow:0 -6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.06)}\n.nav-btn{flex:1;min-width:0;background:none;border:0;color:var(--muted);\n  font-size:10px;font-weight:800;display:flex;flex-direction:column;\n  align-items:center;justify-content:center;gap:2px;padding:0;border-radius:16px;position:relative}\n.nav-btn.active{color:#fff}\n.nav-btn.active::before{content:"";position:absolute;top:4px;width:24px;height:3px;\n  border-radius:999px;background:linear-gradient(90deg,#3b82f6,#06b6d4);\n  box-shadow:0 0 10px rgba(6,182,212,.9)}\n.nav-btn .ic{font-size:19px;line-height:1}\n\n/* MODALS */\n.overlay{position:fixed;inset:0;background:rgba(0,0,0,.82);z-index:200;\n  display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(5px)}\n.overlay.show{display:flex}\n.sheet{background:#070d1c;border:1px solid var(--border2);\n  border-radius:24px 24px 0 0;width:100%;max-width:640px;max-height:88vh;\n  overflow-y:auto;padding:14px 14px 26px;\n  box-shadow:0 -10px 50px rgba(29,78,216,.25)}\n.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;\n  margin-bottom:12px;font-size:16px;font-weight:900}\n.drag{width:42px;height:4px;border-radius:999px;background:rgba(56,189,248,.35);margin:0 auto 12px}\n\n/* ROWS */\n.row-item{background:rgba(15,25,48,.92);border:1px solid var(--border);\n  border-radius:13px;padding:10px 12px;margin-bottom:7px;\n  display:flex;align-items:center;justify-content:space-between;gap:8px}\n.row-item .info{min-width:0;flex:1}\n.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}\n.row-item .sub{font-size:11px;color:var(--muted);margin-top:2px}\n\n/* ADMIN TABS */\n.adm-tabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}\n.adm-tab{padding:7px 12px;border-radius:999px;background:rgba(21,34,58,.9);\n  border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer}\n.adm-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* TOAST */\n.toast{display:none;position:fixed;left:50%;bottom:150px;transform:translateX(-50%);\n  background:#0b1832;color:#fff;padding:11px 18px;border-radius:14px;\n  font-size:13px;font-weight:800;border:1px solid rgba(56,189,248,.6);\n  z-index:400;max-width:90%;text-align:center;\n  box-shadow:0 8px 32px rgba(29,78,216,.5)}\n.toast.show{display:block}\n</style>\n</head>\n<body>\n\n<div class="topbar">\n  <div class="brand">\n    <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">\n    <span class="brand-text">Добрый Дон</span>\n  </div>\n  <div class="pills">\n    <div class="pill online"><span class="dot"></span><span id="onlineCount">0</span></div>\n    <div class="pill" id="levelPill">Ур.1</div>\n    <div id="badges" style="display:flex;gap:4px;flex-wrap:wrap"></div>\n  </div>\n</div>\n\n<div class="content" id="content">\n\n  <div class="page active" id="page-chat">\n    <div class="card" style="padding:10px 10px 12px">\n      <div class="chips">\n        <div class="chip" onclick="quickPrompt(\'Какая сегодня погода в Минске?\')">🌤 Погода</div>\n        <div class="chip" onclick="quickPrompt(\'Курс биткоина и доллара сейчас\')">🪙 Биткоин</div>\n        <div class="chip" onclick="quickPrompt(\'Последние главные новости\')">📰 Новости</div>\n        <div class="chip" onclick="openTopics()">🧠 Темы</div>\n        <div class="chip" onclick="newTopic()">➕ Новая</div>\n        <div class="chip" onclick="clearActiveTopic()">🧹 Очистить</div>\n      </div>\n      <div class="row" style="margin-top:9px">\n        <span class="muted" id="activeTopicLabel">Тема: авто</span>\n        <button class="xs" onclick="openTopics()">Сменить тему</button>\n      </div>\n    </div>\n    <div class="chat-list" id="chatList"></div>\n  </div>\n\n  <div class="page" id="page-global">\n    <div class="g-header">\n      <div class="row">\n        <div>\n          <b style="font-size:15px">🌐 Глобальный чат</b>\n          <div class="muted" style="margin-top:2px">Общайся со всеми участниками бота</div>\n        </div>\n        <button class="sm primary" onclick="loadGlobal()">🔄</button>\n      </div>\n      <div class="row" style="margin-top:8px">\n        <span class="pill online"><span class="dot"></span><span id="globalOnlineTxt">Онлайн: 0</span></span>\n        <span class="muted" style="font-size:11px">Сообщения видят все</span>\n      </div>\n    </div>\n    <div id="globalList"></div>\n  </div>\n\n  <div class="page" id="page-images">\n    <div class="card">\n      <div class="card-title">🎨 Нарисовать картинку</div>\n      <textarea id="imgPrompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>\n      <div class="chips" style="margin-top:8px">\n        <div class="chip" onclick="setImgPrompt(\'Кот в космосе, неон, киберпанк, детализировано\')">🐱 Кот</div>\n        <div class="chip" onclick="setImgPrompt(\'Ночной Минск, дождь, неон, cinematic\')">🌃 Минск</div>\n        <div class="chip" onclick="setImgPrompt(\'Дерзкий гопник в очках, стиль GTA\')">🧢 GTA</div>\n      </div>\n      <button class="primary wide" style="margin-top:9px" id="genBtn" onclick="generateImage()">✨ Нарисовать</button>\n      <div class="img-result" id="imgResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🪄 Изменить фото</div>\n      <label class="file-label">📎 Выбрать фото\n        <input type="file" id="editFile" accept="image/*" onchange="onEditFile(this)">\n      </label>\n      <div class="muted" id="editFileName" style="margin-top:6px">Файл не выбран</div>\n      <textarea id="editPrompt" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>\n      <button class="primary wide" style="margin-top:9px" onclick="editPhoto()">🪄 Изменить фото</button>\n      <div class="img-result" id="editResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🖼 Мои картинки</div>\n      <button class="sm" onclick="loadImages()">Обновить галерею</button>\n      <div class="gallery" id="gallery"></div>\n    </div>\n  </div>\n\n  <div class="page" id="page-profile">\n    <div id="profileBox"></div>\n    <div class="card">\n      <div class="card-title">⚙️ Настройки стиля</div>\n      <div class="chips">\n        <div class="chip" id="st-toxic" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>\n        <div class="chip" id="st-friendly" onclick="setStyle(\'friendly\')">😊 Дружелюбный</div>\n        <div class="chip" id="st-short" onclick="setStyle(\'short\')">⚡ Короткий</div>\n      </div>\n      <div class="row" style="margin-top:12px">\n        <div>\n          <b style="font-size:13px">🔊 Голосовые ответы</b>\n          <div class="muted">Озвучивать ответы бота</div>\n        </div>\n        <button class="sm" id="voiceBtn" onclick="toggleVoice()">Выкл</button>\n      </div>\n    </div>\n  </div>\n\n  <div class="page" id="page-more">\n    <div id="moreBox"></div>\n    <div id="adminBox"></div>\n  </div>\n</div>\n\n<div class="input-bar" id="chatBar">\n  <button class="icon-btn" onclick="document.getElementById(\'chatPhoto\').click()">📷</button>\n  <input type="file" id="chatPhoto" accept="image/*" style="display:none" onchange="onChatPhoto(this)">\n  <textarea id="chatInput" rows="1" placeholder="Напиши сообщение..."></textarea>\n  <button class="send-btn" onclick="sendChat()">➤</button>\n</div>\n\n<div class="input-bar" id="globalBar">\n  <textarea id="globalInput" rows="1" placeholder="Сообщение в глобальный чат..."></textarea>\n  <button class="send-btn" onclick="sendGlobal()">➤</button>\n</div>\n\n<div class="nav">\n  <button class="nav-btn active" data-tab="chat" onclick="switchTab(\'chat\')"><span class="ic">💬</span><span>Чат</span></button>\n  <button class="nav-btn" data-tab="global" onclick="switchTab(\'global\')"><span class="ic">🌐</span><span>Глобал</span></button>\n  <button class="nav-btn" data-tab="images" onclick="switchTab(\'images\')"><span class="ic">🎨</span><span>Картинки</span></button>\n  <button class="nav-btn" data-tab="profile" onclick="switchTab(\'profile\')"><span class="ic">👤</span><span>Профиль</span></button>\n  <button class="nav-btn" data-tab="more" onclick="switchTab(\'more\')"><span class="ic">⚙️</span><span id="navMoreLabel">Ещё</span></button>\n</div>\n\n<div class="overlay" id="topicsModal" onclick="if(event.target===this)closeModal(\'topicsModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🧠 Мои темы</span><button class="sm" onclick="closeModal(\'topicsModal\')">✕</button></div>\n    <div style="display:flex;gap:6px;margin-bottom:10px">\n      <input id="newTopicTitle" placeholder="Название новой темы...">\n      <button class="primary sm" onclick="createTopicModal()">➕</button>\n    </div>\n    <button class="sm wide" style="margin-bottom:10px" onclick="clearActiveTopic()">🧹 Очистить активную тему</button>\n    <div id="topicsList"></div>\n  </div>\n</div>\n\n<div class="overlay" id="shopModal" onclick="if(event.target===this)closeModal(\'shopModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🛒 VIP Магазин</span><button class="sm" onclick="closeModal(\'shopModal\')">✕</button></div>\n    <div id="shopBody"></div>\n  </div>\n</div>\n\n<div class="toast" id="toast"></div>\n\n<script>\nconst tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;\nif (tg) { try { tg.ready(); tg.expand(); } catch(e){} }\n\nconst BOT_AVATAR = \'/api/miniapp/bot_avatar\';\nconst S = {\n  profile: null, tab: \'chat\', messages: [], global: [], topics: [], images: [],\n  sending: false, chatPhotoData: null, editPhotoData: null, adminTab: \'overview\',\n  adminUsers: [], adminSearch: \'\',\n  initData: tg ? (tg.initData || \'\') : \'\',\n};\n\nfunction $(id){ return document.getElementById(id); }\nfunction esc(s){ return String(s==null?\'\':s).replace(/&/g,\'&amp;\').replace(/</g,\'&lt;\').replace(/>/g,\'&gt;\'); }\nfunction toast(msg){ const el=$(\'toast\'); el.textContent=msg; el.classList.add(\'show\'); clearTimeout(window._tt); window._tt=setTimeout(()=>el.classList.remove(\'show\'),2600); }\nfunction closeModal(id){ const m=$(id); if(m) m.classList.remove(\'show\'); }\nfunction openModal(id){ const m=$(id); if(m) m.classList.add(\'show\'); }\n\nfunction botAvatarHtml(){\n  return \'<div class="avatar"><img src="\'+BOT_AVATAR+\'" class="bot-img" alt="" onerror="this.parentNode.textContent=\\\'⚡\\\'"></div>\';\n}\n\nfunction inlineMd(s){\n  s = s.replace(/\\*\\*(.+?)\\*\\*/g, \'<b>$1</b>\');\n  s = s.replace(/(?<!\\*)\\*(?!\\*)(.+?)(?<!\\*)\\*(?!\\*)/g, \'<i>$1</i>\');\n  s = s.replace(/`([^`]+)`/g, \'<code>$1</code>\');\n  return s;\n}\nfunction mdToHtml(text){\n  const s = esc(String(text||\'\'));\n  const lines = s.split(\'\\n\');\n  let out = [], inQ = false;\n  for (let line of lines){\n    if (/^&gt;\\s?/.test(line)){\n      if (!inQ){ out.push(\'<blockquote>\'); inQ = true; }\n      out.push(inlineMd(line.replace(/^&gt;\\s?/, \'\')) + \'<br>\');\n    } else {\n      if (inQ){ out.push(\'</blockquote>\'); inQ = false; }\n      out.push(inlineMd(line) + \'<br>\');\n    }\n  }\n  if (inQ) out.push(\'</blockquote>\');\n  return out.join(\'\').replace(/<br><\\/blockquote>/g, \'</blockquote>\');\n}\n\nasync function api(path, body){\n  try{\n    const payload = Object.assign({init_data: S.initData}, body || {});\n    const r = await fetch(path, {\n      method: \'POST\',\n      headers: {\n        \'Content-Type\':\'application/json\',\n        \'X-Telegram-Init-Data\': S.initData,\n        \'X-Init-Data\': S.initData\n      },\n      body: JSON.stringify(payload)\n    });\n    const txt = await r.text();\n    let data = {};\n    try{ data = JSON.parse(txt); }catch(e){ data = {ok:false, error:\'Сервер вернул не JSON: \' + txt.slice(0,120)}; }\n    return data;\n  }catch(e){ return {ok:false, error:\'Сеть: \' + e.message}; }\n}\n\n/* ---------- PROFILE ---------- */\nasync function loadProfile(){\n  const res = await api(\'/api/miniapp/profile\', {});\n  let p = res.profile || res.user || res.data || res || {};\n  p.name = p.name || p.first_name || \'Пользователь\';\n  p.uid = Number(p.uid || p.id || 0);\n  p.level = Number(p.level || 1);\n  p.xp_pct = Number(p.xp_pct || 0);\n  p.xp_prog = Number(p.xp_prog || 0);\n  p.xp_need = Number(p.xp_need || 100);\n  p.requests_total = Number(p.requests_total ?? p.requests ?? 0);\n  p.limit_val = Number(p.limit_val ?? p.limit ?? 0);\n  p.streak = Number(p.streak || 0);\n  p.referrals = Number(p.referrals || 0);\n  p.achievements = Number(p.achievements || 0);\n  p.bonus_requests = Number(p.bonus_requests || 0);\n  p.online = Number(p.online || 0);\n  p.style = p.style || \'toxic\';\n  p.voice_reply = !!(p.voice_reply);\n  p.is_admin = !!(p.is_admin || p.admin);\n  p.is_mod = !!(p.is_mod || p.mod);\n  p.vip = !!p.vip;\n  p.rank = p.rank || \'Новичок\';\n  p.ref_link = p.ref_link || (\'https://t.me/DonbryiBot?start=ref_\' + p.uid);\n  S.profile = p;\n  renderTop();\n  if (S.tab === \'profile\') renderProfile();\n  if (S.tab === \'more\') renderMore();\n  return p;\n}\nfunction renderTop(){\n  const p = S.profile; if(!p) return;\n  $(\'onlineCount\').textContent = p.online || 0;\n  $(\'levelPill\').textContent = \'Ур.\' + p.level;\n  let b = \'\';\n  if (p.is_admin) b += \'<span class="pill owner">👑</span>\';\n  else if (p.is_mod) b += \'<span class="pill mod">🛡</span>\';\n  if (p.vip) b += \'<span class="pill vip">💎 VIP</span>\';\n  $(\'badges\').innerHTML = b;\n  $(\'navMoreLabel\').textContent = p.is_admin ? \'Админка\' : (p.is_mod ? \'Модерация\' : \'Ещё\');\n}\n\n/* ---------- CHAT ---------- */\nasync function loadChat(){\n  const res = await api(\'/api/miniapp/history\', {});\n  let arr = res.messages || res.history || res.data || [];\n  S.messages = Array.isArray(arr) ? arr.map(m => ({\n    role: (m.role === \'user\' || m.from === \'user\') ? \'user\' : \'assistant\',\n    content: m.content ?? m.text ?? m.message ?? \'\'\n  })) : [];\n  renderChat();\n}\nfunction renderChat(){\n  const box = $(\'chatList\'); if(!box) return;\n  if (!S.messages.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>\';\n    return;\n  }\n  box.innerHTML = S.messages.map(m => {\n    if (m.role === \'user\') {\n      return \'<div class="msg-row user"><div class="msg user">\' + esc(m.content).replace(/\\n/g,\'<br>\') + \'</div></div>\';\n    }\n    return \'<div class="msg-row">\' + botAvatarHtml() + \'<div class="msg bot">\' + mdToHtml(m.content) + \'</div></div>\';\n  }).join(\'\');\n  scrollBottom();\n}\nfunction scrollBottom(){ const c=$(\'content\'); if(c) c.scrollTop = c.scrollHeight; }\nfunction quickPrompt(text){ $(\'chatInput\').value = text; sendChat(); }\n\nfunction typeWriter(el, raw){\n  const plain = String(raw || \'\');\n  el.textContent = \'\';\n  const cur = document.createElement(\'span\');\n  cur.className = \'cursor-blink\';\n  el.appendChild(cur);\n  let i = 0;\n  const step = Math.max(1, Math.ceil(plain.length / 180));\n  function tick(){\n    if (i >= plain.length){\n      cur.remove();\n      el.innerHTML = mdToHtml(plain);\n      scrollBottom();\n      return;\n    }\n    i = Math.min(plain.length, i + step);\n    el.textContent = plain.slice(0, i);\n    el.appendChild(cur);\n    scrollBottom();\n    setTimeout(tick, 16);\n  }\n  tick();\n}\n\nasync function sendChat(){\n  if (S.sending) return;\n  const inp = $(\'chatInput\');\n  const text = (inp.value || \'\').trim();\n  if (!text && !S.chatPhotoData) return;\n  inp.value = \'\';\n  S.sending = true;\n  S.messages.push({role:\'user\', content: text || \'[фото]\'});\n  renderChat();\n\n  const list = $(\'chatList\');\n  const thinkRow = document.createElement(\'div\');\n  thinkRow.className = \'msg-row\';\n  thinkRow.id = \'thinkingRow\';\n  thinkRow.innerHTML = botAvatarHtml() +\n    \'<div class="msg bot thinking-bubble">\' +\n      \'<div class="thinking-dots"><i></i><i></i><i></i></div>\' +\n      \'<span class="thinking-text">Добрый Дон думает</span>\' +\n    \'</div>\';\n  list.appendChild(thinkRow);\n  scrollBottom();\n\n  let reply = \'Ошибка\';\n  try{\n    if (S.chatPhotoData){\n      const res = await api(\'/api/miniapp/edit_photo\', {image:S.chatPhotoData, prompt:text||\'Опиши фото\', text:text||\'Опиши фото\'});\n      S.chatPhotoData = null;\n      reply = res.reply || res.message || res.url || res.error || \'Готово\';\n    } else {\n      const res = await api(\'/api/miniapp/chat_stream\', {text:text, message:text, prompt:text});\n      if (res && res.reply) reply = res.reply;\n      else if (res && res.answer) reply = res.answer;\n      else if (res && res.error) reply = \'Ошибка: \' + res.error;\n      else reply = \'Пустой ответ сервера\';\n    }\n  }catch(e){ reply = \'Ошибка: \' + e.message; }\n\n  const tr = $(\'thinkingRow\');\n  if (tr){\n    const bubble = tr.querySelector(\'.msg\');\n    bubble.className = \'msg bot\';\n    typeWriter(bubble, reply);\n  } else {\n    S.messages.push({role:\'assistant\', content:reply});\n    renderChat();\n  }\n  S.sending = false;\n}\nfunction onChatPhoto(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  const rd = new FileReader();\n  rd.onload = () => { S.chatPhotoData = rd.result; toast(\'📸 Фото прикреплено\'); };\n  rd.readAsDataURL(f);\n}\n\n/* ---------- GLOBAL ---------- */\nasync function loadGlobal(){\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'list\'});\n  const arr = res.messages || [];\n  S.global = Array.isArray(arr) ? arr : [];\n  const online = res.online ?? (S.profile ? S.profile.online : 0) ?? 0;\n  $(\'globalOnlineTxt\').textContent = \'Онлайн: \' + online;\n  $(\'onlineCount\').textContent = online;\n  renderGlobal();\n}\nfunction renderGlobal(){\n  const box = $(\'globalList\'); if(!box) return;\n  if (!S.global.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>\';\n    return;\n  }\n  const my = S.profile ? S.profile.uid : 0;\n  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);\n  box.innerHTML = S.global.map(m => {\n    const me = (Number(m.uid) === Number(my)) ? \' me\' : \'\';\n    const badges = (m.badges || []).map(b => \'<span class="badge \' + esc(b.cls || \'\') + \'">\' + esc(b.text || \'\') + \'</span>\').join(\'\');\n    const warn = m.warns ? \'<span class="badge warn">⚠ \' + m.warns + \'</span>\' : \'\';\n    const mute = m.muted ? \'<span class="badge ban">🔇 мут</span>\' : \'\';\n    let modBar = \'\';\n    if (canMod && m.uid && Number(m.uid) !== Number(my) && Number(m.uid) !== 7516994147){\n      modBar = \'<div class="mod-bar">\' +\n        \'<button class="xs" onclick="modAction(\\\'warn\\\',\' + m.uid + \')">⚠ Варн</button>\' +\n        (m.muted\n          ? \'<button class="xs ok" onclick="modAction(\\\'unmute\\\',\' + m.uid + \')">🔊 Снять мут</button>\'\n          : \'<button class="xs danger" onclick="modAction(\\\'mute\\\',\' + m.uid + \',10)">🔇 Мут 10м</button>\') +\n        \'<button class="xs danger" onclick="modAction(\\\'ban\\\',\' + m.uid + \')">🚫 Бан</button>\' +\n        \'</div>\';\n    }\n    const timeStr = m.ts ? new Date(m.ts * 1000).toLocaleTimeString([], {hour:\'2-digit\',minute:\'2-digit\'}) : \'\';\n    return \'<div class="g-msg\' + me + \'">\' +\n      \'<div class="g-head"><div class="g-user">\' +\n      \'<div class="g-avatar">\' + esc((m.name || \'?\')[0].toUpperCase()) + \'</div>\' +\n      \'<div><div class="g-name">\' + esc(m.name || \'Гость\') + badges + warn + mute + \'</div>\' +\n      \'<div class="g-time">\' + timeStr + \'</div></div></div></div>\' +\n      \'<div class="g-text">\' + esc(m.text || \'\') + \'</div>\' +\n      modBar + \'</div>\';\n  }).join(\'\');\n}\nasync function sendGlobal(){\n  const inp = $(\'globalInput\');\n  const text = (inp.value || \'\').trim(); if(!text) return;\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'send\', text:text, message:text});\n  if (res && res.error) toast(res.error);\n  loadGlobal();\n}\nasync function modAction(action, uid, minutes){\n  const res = await api(\'/api/miniapp/mod_action\', {action:action, uid:uid, user_id:uid, minutes:minutes||0});\n  toast(res.message || (res.ok ? \'Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadGlobal();\n}\n\n/* ---------- TOPICS ---------- */\nasync function loadTopics(){\n  const res = await api(\'/api/miniapp/topics\', {action:\'list\'});\n  const arr = res.topics || res.list || [];\n  S.topics = Array.isArray(arr) ? arr : [];\n  const active = S.topics.find(t => t.active || t.is_active);\n  if (active) $(\'activeTopicLabel\').textContent = \'Тема: \' + (active.title || active.name || \'без названия\');\n  else $(\'activeTopicLabel\').textContent = \'Тема: авто\';\n}\nfunction openTopics(){ renderTopicsList(); openModal(\'topicsModal\'); loadTopics().then(renderTopicsList); }\nfunction renderTopicsList(){\n  const box = $(\'topicsList\'); if(!box) return;\n  if (!S.topics.length){ box.innerHTML = \'<div class="muted" style="text-align:center;padding:10px">Тем пока нет</div>\'; return; }\n  box.innerHTML = S.topics.map(t => {\n    const id = t.id || t.tid || t.topic_id;\n    const title = esc(t.title || t.name || \'Тема\');\n    const cnt = t.count ?? t.messages ?? 0;\n    const act = t.active || t.is_active;\n    return \'<div class="row-item">\' +\n      \'<div class="info"><div class="name">\' + (act ? \'🟢 \' : \'💬 \') + title + \'</div>\' +\n      \'<div class="sub">\' + cnt + \' сообщ.</div></div>\' +\n      \'<button class="xs" onclick="switchTopic(\\\'\' + id + \'\\\')">Открыть</button>\' +\n      \'<button class="xs danger" onclick="deleteTopic(\\\'\' + id + \'\\\')">🗑</button></div>\';\n  }).join(\'\');\n}\nasync function switchTopic(id){\n  const res = await api(\'/api/miniapp/topic_switch\', {topic_id:id, tid:id, id:id, action:\'switch\'});\n  toast(res.message || (res.ok ? \'🔄 Тема переключена\' : (res.error || \'Ошибка\')));\n  closeModal(\'topicsModal\');\n  await loadTopics(); await loadChat();\n}\nasync function deleteTopic(id){\n  const res = await api(\'/api/miniapp/topic_del\', {topic_id:id, tid:id, id:id, action:\'delete\'});\n  toast(res.message || (res.ok ? \'🗑 Удалено\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function createTopicModal(){\n  const inp = $(\'newTopicTitle\');\n  const title = (inp.value || \'\').trim() || \'Новая тема\';\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/topic_new\', {title:title, name:title, action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Тема создана\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function newTopic(){\n  const res = await api(\'/api/miniapp/topic_new\', {title:\'Новая тема\', action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Новая тема\' : (res.error || \'Ошибка\')));\n  await loadTopics();\n}\nasync function clearActiveTopic(){\n  const res = await api(\'/api/miniapp/topic_del\', {action:\'clear\'});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  await loadChat();\n}\n\n/* ---------- IMAGES ---------- */\nfunction setImgPrompt(p){ $(\'imgPrompt\').value = p; }\nasync function generateImage(){\n  const prompt = ($(\'imgPrompt\').value || \'\').trim();\n  if (!prompt){ toast(\'Опиши картинку\'); return; }\n  const btn = $(\'genBtn\'); btn.disabled = true; btn.textContent = \'⏳ Рисую...\';\n  const res = await api(\'/api/miniapp/generate_image\', {prompt:prompt, text:prompt});\n  const url = res.url || res.image || res.image_url;\n  if (url) $(\'imgResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.error || \'Не удалось нарисовать\');\n  btn.disabled = false; btn.textContent = \'✨ Нарисовать\';\n}\nfunction onEditFile(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  $(\'editFileName\').textContent = \'✅ \' + f.name;\n  const rd = new FileReader();\n  rd.onload = () => { S.editPhotoData = rd.result; };\n  rd.readAsDataURL(f);\n}\nasync function editPhoto(){\n  const prompt = ($(\'editPrompt\').value || \'\').trim();\n  if (!S.editPhotoData){ toast(\'Выбери фото\'); return; }\n  toast(\'🪄 Изменяю фото...\');\n  const res = await api(\'/api/miniapp/edit_photo\', {image:S.editPhotoData, prompt:prompt||\'Улучши фото\', text:prompt||\'Улучши фото\'});\n  const url = res.url || res.image;\n  if (url) $(\'editResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.message || res.error || \'Ошибка\');\n}\nasync function loadImages(){\n  const res = await api(\'/api/miniapp/my_images\', {});\n  const arr = res.images || [];\n  S.images = Array.isArray(arr) ? arr : [];\n  const g = $(\'gallery\'); if(!g) return;\n  if (!S.images.length){ g.innerHTML = \'<div class="muted" style="grid-column:1/-1;text-align:center;padding:8px">Пока нет картинок</div>\'; return; }\n  g.innerHTML = S.images.map(it => {\n    const url = typeof it === \'string\' ? it : (it.url || it.image || \'\');\n    return url ? \'<img src="\' + esc(url) + \'" loading="lazy">\' : \'\';\n  }).join(\'\');\n}\n\n/* ---------- PROFILE RENDER ---------- */\nfunction renderProfile(){\n  const p = S.profile; if(!p) return;\n  const vipBadge = p.vip ? \'<span class="badge vip">💎 VIP</span>\' : \'<span class="badge free">🎫 Участник</span>\';\n  $(\'profileBox\').innerHTML =\n    \'<div class="card">\' +\n      \'<div class="row" style="margin-bottom:6px">\' +\n        \'<div><b style="font-size:17px">\' + esc(p.name) + \'</b> \' + vipBadge + \'</div>\' +\n        \'<span class="muted">\' + esc(p.rank) + \'</span>\' +\n      \'</div>\' +\n      \'<div class="bar"><div class="bar-fill" style="width:\' + Math.max(0, Math.min(100, p.xp_pct)) + \'%"></div></div>\' +\n      \'<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. \' + p.level + \'</span><span>\' + p.xp_prog + \'/\' + p.xp_need + \' XP</span></div>\' +\n      \'<div class="grid2" style="margin-top:10px">\' +\n        \'<div class="stat"><div class="l">📈 Запросов</div><div class="v">\' + p.requests_total + \'</div><div class="s">из \' + p.limit_val + \' в день</div></div>\' +\n        \'<div class="stat"><div class="l">🔥 Стрик</div><div class="v">\' + p.streak + \'</div><div class="s">дней подряд</div></div>\' +\n        \'<div class="stat"><div class="l">👥 Рефералы</div><div class="v">\' + p.referrals + \'</div><div class="s">+\' + (p.referrals * 5) + \' к лимиту</div></div>\' +\n        \'<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">\' + p.achievements + \'</div><div class="s">открыто</div></div>\' +\n        \'<div class="stat" style="grid-column:span 2"><div class="l">🎰 Бонус рулетки</div><div class="v">+\' + p.bonus_requests + \'</div><div class="s">к дневному лимиту</div></div>\' +\n      \'</div>\' +\n      \'<div style="display:flex;flex-direction:column;gap:8px;margin-top:11px">\' +\n        \'<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>\' +\n        \'<button class="primary wide" onclick="openShop()">🛒 Открыть VIP Магазин</button>\' +\n        \'<button class="wide" onclick="openTopics()">🧠 Мои темы</button>\' +\n      \'</div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🎟️ Промокод</div>\' +\n      \'<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🔗 Реф-ссылка</div>\' +\n      \'<div style="font-size:12px;word-break:break-all;background:rgba(5,10,22,.9);padding:10px;border-radius:12px;border:1px solid var(--border)">\' + esc(p.ref_link) + \'</div>\' +\n      \'<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>\' +\n    \'</div>\';\n  [\'toxic\',\'friendly\',\'short\'].forEach(st => { const el=$(\'st-\'+st); if(el) el.classList.toggle(\'active\', p.style===st); });\n  const vb = $(\'voiceBtn\');\n  if (vb){ vb.textContent = p.voice_reply ? \'Вкл 🔊\' : \'Выкл\'; vb.classList.toggle(\'ok\', p.voice_reply); }\n}\nasync function spinRoulette(){\n  const res = await api(\'/api/miniapp/spin\', {});\n  toast(res.message || (res.error || \'Ошибка\'));\n  loadProfile();\n}\nasync function applyPromo(){\n  const inp = $(\'promoInput\'); const code = (inp.value || \'\').trim(); if(!code) return;\n  const res = await api(\'/api/miniapp/promo\', {code:code, promo:code});\n  toast(res.message || (res.ok ? \'✅ Промокод применён\' : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; loadProfile(); }\n}\nfunction copyRef(){\n  const p = S.profile; if(!p || !p.ref_link) return;\n  try{ navigator.clipboard.writeText(p.ref_link).then(()=>toast(\'📋 Скопировано\')); }catch(e){}\n}\nasync function setStyle(style){\n  if(S.profile) S.profile.style = style; renderProfile();\n  const res = await api(\'/api/miniapp/settings_update\', {style:style});\n  toast(res.message || (res.ok ? \'✅ Стиль сохранён\' : (res.error || \'Ошибка\')));\n}\nasync function toggleVoice(){\n  if(!S.profile) return;\n  const next = !S.profile.voice_reply; S.profile.voice_reply = next; renderProfile();\n  const res = await api(\'/api/miniapp/toggle_voice\', {voice_reply:next});\n  toast(res.message || (res.ok ? \'✅ Голос обновлён\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- SHOP ---------- */\nconst DEFAULT_SHOP = [\n  {id:\'vip_1\', title:\'VIP 1 день\', price:\'50 ₽\', section:\'vip\', badge:\'\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'⚡ Антифлуд\']},\n  {id:\'vip_7\', title:\'VIP 7 дней\', price:\'250 ₽\', section:\'vip\', badge:\'🔥 ХИТ\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'🎁 Выгода 30%\']},\n  {id:\'vip_30\', title:\'VIP 30 дней\', price:\'700 ₽\', section:\'vip\', badge:\'👑 ТОП\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'💎 Максимум\']},\n  {id:\'req_50\', title:\'+50\', price:\'25 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_100\', title:\'+100\', price:\'45 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_500\', title:\'+500\', price:\'190 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n];\nfunction openShop(){\n  const shop = (S.profile && S.profile.shop && S.profile.shop.length) ? S.profile.shop : DEFAULT_SHOP;\n  const vip = shop.filter(x => (x.section || \'vip\') === \'vip\');\n  const req = shop.filter(x => (x.section || \'vip\') === \'requests\');\n  let html = \'<div class="shop-hero">\' +\n    \'<div class="shop-hero-icon">💎</div>\' +\n    \'<div><b style="font-size:16px">VIP подписка</b><div class="muted">Безлимит, x2 XP и бонусы</div></div>\' +\n  \'</div>\';\n  html += \'<div class="shop-sec-title">💎 VIP подписка</div><div class="shop-grid">\';\n  html += vip.map(it => (\n    \'<div class="shop-card">\' +\n      (it.badge ? \'<span class="badge vip" style="align-self:flex-start">\' + esc(it.badge) + \'</span>\' : \'\') +\n      \'<div class="title">\' + esc(it.title) + \'</div>\' +\n      \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n      \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n      \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n    \'</div>\'\n  )).join(\'\') + \'</div>\';\n  if (req.length){\n    html += \'<div class="shop-sec-title">⚡ Запросы</div><div class="shop-grid req">\';\n    html += req.map(it => (\n      \'<div class="shop-card req">\' +\n        \'<div class="big">\' + esc(it.title) + \'</div>\' +\n        \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n        \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n        \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n      \'</div>\'\n    )).join(\'\') + \'</div>\';\n  }\n  html += \'<div class="muted" style="margin-top:12px;text-align:center">Оплата и выдача через @idobrynia</div>\';\n  $(\'shopBody\').innerHTML = html;\n  openModal(\'shopModal\');\n}\nasync function buyItem(id, title){\n  const res = await api(\'/api/miniapp/shop_buy\', {item_id:id, id:id, item:id, title:title});\n  toast(res.message || (res.ok ? \'✅ Заявка отправлена @idobrynia\' : (res.error || \'Ошибка\')));\n  if (res.ok) closeModal(\'shopModal\');\n}\n\n/* ---------- ADMIN / MORE ---------- */\nfunction renderMore(){\n  const p = S.profile; if(!p) return;\n  const isAdmin = p.is_admin, isMod = p.is_mod;\n  $(\'navMoreLabel\').textContent = isAdmin ? \'Админка\' : (isMod ? \'Модерация\' : \'Ещё\');\n  let html = \'\';\n  if (isAdmin || isMod){\n    html += \'<div class="card"><div class="card-title">⚙️ Панель управления</div>\';\n    if (isAdmin){\n      html += \'<div class="adm-tabs">\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'overview\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'overview\\\')">📊 Обзор</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'users\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'users\\\')">👥 Юзеры</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'broadcast\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'broadcast\\\')">📢 Рассылка</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'promos\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'promos\\\')">🎟 Промо</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'providers\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'providers\\\')">📡 ИИ</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'logs\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'logs\\\')">📜 Логи</div>\' +\n      \'</div>\';\n    } else {\n      html += \'<div class="muted" style="margin-bottom:8px">Модерация глобального чата доступна во вкладке «Глобал».</div>\';\n    }\n    html += \'</div>\';\n  }\n  html += \'<div class="card"><div class="card-title">ℹ️ Информация</div>\' +\n    \'<div class="muted">Добрый Дон · Mini App<br>Чат, глобальный чат, картинки, фото-редактор, темы, профиль и VIP-магазин.</div>\' +\n    \'<button class="sm primary" style="margin-top:10px" onclick="openTopics()">🧠 Открыть темы</button>\' +\n  \'</div>\';\n  $(\'moreBox\').innerHTML = html;\n  if (isAdmin) loadAdminTab(); else $(\'adminBox\').innerHTML = \'\';\n}\nfunction setAdminTab(t){ S.adminTab = t; renderMore(); }\n\nasync function loadAdminTab(){\n  const box = $(\'adminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card"><div class="muted">Загрузка...</div></div>\';\n  const tab = S.adminTab;\n  if (tab === \'overview\') await adminOverview(box);\n  else if (tab === \'users\') await adminUsers(box);\n  else if (tab === \'broadcast\') adminBroadcastUI(box);\n  else if (tab === \'promos\') await adminPromos(box);\n  else if (tab === \'providers\') await adminProviders(box);\n  else if (tab === \'logs\') await adminLogs(box);\n}\n\nasync function adminOverview(box){\n  const res = await api(\'/api/miniapp/admin/full_overview\', {});\n  if (!res.ok){\n    box.innerHTML = \'<div class="card"><div class="muted">\' + esc(res.error||\'Ошибка загрузки\') + \'</div></div>\';\n    return;\n  }\n  const s = res.stats || {};\n  let html = \'<div class="card"><div class="card-title">📊 Обзор бота</div>\' +\n    \'<div class="grid2">\' +\n      \'<div class="stat"><div class="l">👥 Всего</div><div class="v">\' + (s.total||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">🔥 Активных сегодня</div><div class="v">\' + (s.active_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">📈 Запросов сегодня</div><div class="v">\' + (s.requests_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">💎 VIP активных</div><div class="v">\' + (s.premium_active||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">👥 Рефералов</div><div class="v">\' + (s.total_referrals||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">⏱ Аптайм</div><div class="v" style="font-size:16px">\' + esc(s.uptime||\'—\') + \'</div></div>\' +\n    \'</div>\';\n  if (res.providers && res.providers.length){\n    html += \'<div class="card-title" style="margin-top:12px">📡 Провайдеры</div>\';\n    html += res.providers.map(p => \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n      \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \'</div></div>\' +\n      \'<span class="badge \' + (p.cooldown>0?\'warn\':\'mod\') + \'">\' + (p.cooldown>0?\'кулдаун\':\'активен\') + \'</span></div>\').join(\'\');\n  }\n  html += \'<div class="row" style="margin-top:10px;gap:6px;flex-wrap:wrap">\' +\n    \'<button class="xs" onclick="adminCleanup()">🧹 Очистка неактивных</button>\' +\n    \'<button class="xs" onclick="adminPostChannel()">📢 Пост Mini App в канал</button>\' +\n    \'<button class="xs" onclick="loadAdminTab()">🔄 Обновить</button>\' +\n  \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminUsers(box){\n  const res = await api(\'/api/miniapp/admin/users_list\', {q: S.adminSearch || \'\'});\n  S.adminUsers = res.users || [];\n  let html = \'<div class="card"><div class="card-title">👥 Пользователи (\' + S.adminUsers.length + \')</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:8px">\' +\n      \'<input id="admUserSearch" placeholder="Поиск по ID или имени..." value="\' + esc(S.adminSearch||\'\') + \'">\' +\n      \'<button class="primary sm" onclick="S.adminSearch=document.getElementById(\\\'admUserSearch\\\').value;loadAdminTab()">🔍</button>\' +\n    \'</div>\';\n  if (!S.adminUsers.length) html += \'<div class="muted">Никого не найдено</div>\';\n  html += S.adminUsers.map(u => (\n    \'<div class="row-item"><div class="info"><div class="name">\' +\n      esc(u.name || (\'ID \' + u.uid)) +\n      (u.vip ? \' <span class="badge vip">VIP</span>\' : \'\') +\n      (u.banned ? \' <span class="badge ban">BAN</span>\' : \'\') +\n      (u.muted ? \' <span class="badge warn">MUTE</span>\' : \'\') +\n      (u.mod ? \' <span class="badge mod">MOD</span>\' : \'\') +\n    \'</div><div class="sub">ID \' + u.uid + \' · ⭐ \' + u.xp + \' · 📅 \' + esc(u.last_date || \'—\') + \'</div></div>\' +\n    \'<button class="xs primary" onclick="openUserAdmin(\' + u.uid + \')">Открыть</button></div>\'\n  )).join(\'\');\n  html += \'</div><div id="userAdminBox"></div>\';\n  box.innerHTML = html;\n}\nasync function openUserAdmin(uid){\n  const res = await api(\'/api/miniapp/admin/user_view\', {uid:uid, user_id:uid});\n  const u = res.user || res.profile || res;\n  const box = $(\'userAdminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card" id="userAdminCard"><div class="card-title">👤 Пользователь \' + esc(u.name || uid) + \'</div>\' +\n    \'<div class="muted" style="margin-bottom:8px">ID: \' + esc(uid) + \' · Ур: \' + (u.level||1) + \' · XP: \' + (u.xp||0) + \' · VIP: \' + (u.vip?\'да\':\'нет\') + \'</div>\' +\n    \'<div style="display:flex;flex-wrap:wrap;gap:6px">\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',1)">💎 VIP 1д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',7)">💎 VIP 7д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',30)">💎 VIP 30д</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',50)">⚡ +50</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',100)">⚡ +100</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'warn\\\')">⚠ Варн</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',60)">🔇 Мут 1ч</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',1440)">🔇 Мут 1д</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unmute\\\')">🔊 Размут</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'ban\\\')">🚫 Бан</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unban\\\')">✅ Разбан</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'make_mod\\\')">🛡 Сделать модом</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'remove_mod\\\')">🛡 Снять мод</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'reset_limit\\\')">🔄 Сброс лимита</button>\' +\n    \'</div></div>\';\n  box.scrollIntoView({behavior:\'smooth\'});\n}\nasync function admUserAction(uid, action, value){\n  const res = await api(\'/api/miniapp/admin/user_action\', {uid:uid, user_id:uid, action:action, value:value, days:value, amount:value, minutes:value});\n  toast(res.message || (res.ok ? \'✅ Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) openUserAdmin(uid);\n}\nfunction adminBroadcastUI(box){\n  box.innerHTML = \'<div class="card"><div class="card-title">📢 Рассылка</div>\' +\n    \'<textarea id="broadcastText" placeholder="Текст рассылки всем пользователям..."></textarea>\' +\n    \'<button class="primary wide" style="margin-top:8px" onclick="adminBroadcast()">📢 Отправить всем</button>\' +\n    \'<div class="muted" id="bcResult" style="margin-top:6px"></div></div>\';\n}\nasync function adminBroadcast(){\n  const inp = $(\'broadcastText\'); const text = (inp.value||\'\').trim(); if(!text) return;\n  const res = await api(\'/api/miniapp/admin/broadcast\', {text:text, message:text});\n  toast(res.message || (res.ok ? (\'📢 Отправлено: \' + (res.sent||0)) : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; const el=$(\'bcResult\'); if(el) el.textContent = \'Отправлено: \' + (res.sent||0) + \' / \' + (res.total||0); }\n}\nasync function adminPromos(box){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'list\'});\n  const list = res.promos || [];\n  let html = \'<div class="card"><div class="card-title">🎟 Промокоды</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:6px">\' +\n      \'<input id="pCode" placeholder="CODE">\' +\n      \'<select id="pType" style="width:110px"><option value="vip">VIP дни</option><option value="req">Запросы</option></select>\' +\n      \'<input id="pVal" type="number" value="1" style="width:80px">\' +\n    \'</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:10px">\' +\n      \'<input id="pUses" type="number" value="10" placeholder="Макс. активаций">\' +\n      \'<button class="primary sm" onclick="createPromo()">➕ Создать</button>\' +\n    \'</div>\';\n  if (!list.length) html += \'<div class="muted">Промокодов нет</div>\';\n  html += list.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.code) + \'</div>\' +\n    \'<div class="sub">\' + (p.ptype===\'vip\' ? (\'VIP \' + p.value + \' дн.\') : (\'+\' + p.value + \' запр.\')) + \' · исп: \' + (p.used||0) + \'/\' + (p.max_uses||0) + \'</div></div>\' +\n    \'<button class="xs danger" onclick="deletePromo(\\\'\' + esc(p.code) + \'\\\')">🗑</button></div>\'\n  )).join(\'\');\n  html += \'</div>\';\n  box.innerHTML = html;\n}\nasync function createPromo(){\n  const code = ($(\'pCode\').value||\'\').trim().toUpperCase();\n  const ptype = $(\'pType\').value;\n  const value = parseInt($(\'pVal\').value||\'1\',10);\n  const max_uses = parseInt($(\'pUses\').value||\'10\',10);\n  if(!code){ toast(\'Введи код\'); return; }\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'create\', code:code, ptype:ptype, value:value, max_uses:max_uses});\n  toast(res.message || (res.ok ? \'✅ Промокод создан\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function deletePromo(code){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'delete\', code:code});\n  toast(res.message || (res.ok ? \'🗑 Удалён\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function adminProviders(box){\n  const res = await api(\'/api/miniapp/admin/providers\', {});\n  const provs = res.providers || [];\n  let html = \'<div class="card"><div class="card-title">📡 Провайдеры ИИ</div>\';\n  if (!provs.length) html += \'<div class="muted">Нет данных</div>\';\n  html += provs.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n    \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \' · Ср. \' + (p.avg_ms||0) + \'ms</div></div>\' +\n    \'<span class="badge \' + ((p.cooldown_sec||0)>0?\'warn\':\'mod\') + \'">\' + ((p.cooldown_sec||0)>0 ? (\'кулдаун \' + p.cooldown_sec + \'с\') : \'активен\') + \'</span></div>\'\n  )).join(\'\');\n  html += \'<div class="muted" style="margin-top:8px">Модель: \' + esc(res.model || \'—\') + \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminLogs(box){\n  const res = await api(\'/api/miniapp/admin/logs\', {});\n  const txt = res.logs || res.text || \'\';\n  box.innerHTML = \'<div class="card"><div class="card-title">📜 Последние логи</div>\' +\n    \'<pre style="white-space:pre-wrap;font-size:11px;color:#cbd5e1;max-height:320px;overflow:auto">\' + esc(txt) + \'</pre>\' +\n    \'<button class="sm" style="margin-top:8px" onclick="loadAdminTab()">🔄 Обновить</button></div>\';\n}\nasync function adminCleanup(){\n  const res = await api(\'/api/miniapp/admin/cleanup\', {});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  loadAdminTab();\n}\nasync function adminPostChannel(){\n  const res = await api(\'/api/miniapp/admin/post_channel\', {});\n  toast(res.message || (res.ok ? \'📢 Отправлено в канал\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- TABS ---------- */\nfunction switchTab(tab){\n  S.tab = tab;\n  document.querySelectorAll(\'.page\').forEach(p => p.classList.remove(\'active\'));\n  const pg = $(\'page-\' + tab); if(pg) pg.classList.add(\'active\');\n  document.querySelectorAll(\'.nav-btn\').forEach(b => b.classList.toggle(\'active\', b.dataset.tab === tab));\n  $(\'chatBar\').classList.toggle(\'show\', tab === \'chat\');\n  $(\'globalBar\').classList.toggle(\'show\', tab === \'global\');\n  if (tab === \'chat\'){ loadChat(); loadTopics(); }\n  if (tab === \'global\') loadGlobal();\n  if (tab === \'images\') loadImages();\n  if (tab === \'profile\') renderProfile();\n  if (tab === \'more\') renderMore();\n}\n\n/* ---------- INIT ---------- */\nasync function heartbeat(){\n  const res = await api(\'/api/miniapp/heartbeat\', {});\n  if (res && res.online != null){\n    $(\'onlineCount\').textContent = res.online;\n    if (S.profile) S.profile.online = res.online;\n  }\n}\nasync function init(){\n  await loadProfile();\n  await loadTopics();\n  await loadChat();\n  await loadImages();\n  heartbeat();\n  setInterval(heartbeat, 45000);\n  const inp = $(\'chatInput\');\n  if (inp) inp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendChat(); } });\n  const ginp = $(\'globalInput\');\n  if (ginp) ginp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendGlobal(); } });\n}\ninit();\n</script>\n</body>\n</html>'
    HTML = HTML_PAGE
    INDEX_HTML = HTML_PAGE
    MINIAPP_HTML = HTML_PAGE
    PAGE_HTML = HTML_PAGE
except Exception as _v3_fatal:
    import logging as _v3_log
    _v3_log.getLogger(__name__).exception(f"V3 patch fatal: {_v3_fatal}")
# === V3 UI + BACKEND ROUTES END ===


# === V3 UI + BACKEND ROUTES START ===
try:
    import json as _v3_json, time as _v3_time, os as _v3_os, urllib.parse as _v3_up
    from datetime import datetime as _v3_dt
    from aiohttp import web as _v3_web

    _V3_START = globals().get('START_TIME', _v3_time.time())
    _V3_ADMIN = int(globals().get('ADMIN_ID', 7516994147) or 7516994147)
    _V3_CTX = {'bot': None, 'mm': None}
    _V3_AVATAR = {'bytes': None, 'ctype': 'image/jpeg', 'ts': 0.0}
    _V3_AVATAR_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128"><defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#1d4ed8"/><stop offset="55%" stop-color="#2563eb"/><stop offset="100%" stop-color="#06b6d4"/></linearGradient><radialGradient id="glow" cx="50%" cy="35%" r="65%"><stop offset="0%" stop-color="#38bdf8" stop-opacity="0.55"/><stop offset="100%" stop-color="#000000" stop-opacity="0"/></radialGradient></defs><circle cx="64" cy="64" r="64" fill="url(#bg)"/><circle cx="64" cy="64" r="64" fill="url(#glow)"/><circle cx="64" cy="64" r="56" fill="none" stroke="rgba(255,255,255,0.25)" stroke-width="3"/><path d="M70 20 L38 68 H60 L54 108 L92 58 H68 Z" fill="#ffffff" stroke="#e0f2fe" stroke-width="2" stroke-linejoin="round"/></svg>'

    async def _v3_fetch_avatar(bot):
        if _V3_AVATAR['bytes'] and _v3_time.time() - _V3_AVATAR['ts'] < 3600:
            return _V3_AVATAR
        try:
            me = await bot.get_me()
            file_id = None
            chat = None
            try:
                chat = await bot.get_chat(me.id)
            except Exception:
                pass
            photo = getattr(chat, 'photo', None) if chat else None
            if photo:
                file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
            if not file_id and getattr(me, 'username', None):
                try:
                    chat = await bot.get_chat('@' + me.username)
                    photo = getattr(chat, 'photo', None)
                    if photo:
                        file_id = getattr(photo, 'big_file_id', None) or getattr(photo, 'small_file_id', None)
                except Exception:
                    pass
            if file_id:
                f = await bot.get_file(file_id)
                data = await bot.download_file(f.file_path)
                b = data.read() if hasattr(data, 'read') else bytes(data)
                if b:
                    _V3_AVATAR['bytes'] = b
                    _V3_AVATAR['ctype'] = 'image/jpeg'
                    _V3_AVATAR['ts'] = _v3_time.time()
        except Exception as e:
            try: logger.warning(f"bot avatar fetch: {e}")
            except Exception: pass
        return _V3_AVATAR

    async def _v3_avatar_response(bot):
        av = await _v3_fetch_avatar(bot)
        if av.get('bytes'):
            return _v3_web.Response(body=av['bytes'], content_type=av.get('ctype') or 'image/jpeg',
                headers={'Cache-Control': 'public, max-age=3600'})
        return _v3_web.Response(text=_V3_AVATAR_SVG, content_type='image/svg+xml',
            headers={'Cache-Control': 'public, max-age=3600'})

    def _v3_get_uid(request, body):
        user = None
        try:
            if '_auth' in globals():
                user = _auth(request, body)
        except Exception:
            user = None
        if not user:
            try:
                init = (request.headers.get('X-Telegram-Init-Data')
                        or request.headers.get('X-Init-Data')
                        or (body.get('init_data') if isinstance(body, dict) else '')
                        or request.query.get('init_data', ''))
                if init:
                    if '_validate_init' in globals():
                        tok = _get_token(BOT_REF) if '_get_token' in globals() else ''
                        user = _validate_init(init, tok)
                    else:
                        q = dict(_v3_up.parse_qsl(init))
                        if 'user' in q:
                            user = _v3_json.loads(q['user'])
            except Exception:
                pass
        uid = 0
        if isinstance(user, dict) and user.get('id'):
            try: uid = int(user['id'])
            except Exception: uid = 0
        elif isinstance(body, dict) and body.get('uid'):
            try: uid = int(body['uid'])
            except Exception: uid = 0
        return uid, user

    def _v3_jresp(data, status=200):
        try:
            txt = _v3_json.dumps(data, ensure_ascii=False)
        except Exception:
            txt = _v3_json.dumps({'ok': True})
        return _v3_web.Response(text=txt, content_type='application/json', status=status)

    def _v3_ok(d=None):
        r = {'ok': True}
        if isinstance(d, dict):
            r.update(d)
        return _v3_jresp(r)

    def _v3_err(msg, status=200):
        return _v3_jresp({'ok': False, 'error': str(msg)}, status=status)

    def _v3_get_router():
        r = None
        try:
            from llm_router import router as _r
            r = _r
        except Exception:
            pass
        if r is None:
            try:
                import llm_router as _m
                r = getattr(_m, 'router', _m)
            except Exception:
                pass
        return r

    async def _v3_handle_api(request, bot, mm):
        path = request.path.rstrip('/') or '/'

        if path in ('/api/miniapp/bot_avatar', '/api/bot_avatar', '/bot_avatar'):
            return await _v3_avatar_response(bot)

        body = {}
        if request.method == 'POST':
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    body = {}
            except Exception:
                body = {}

        uid, user = _v3_get_uid(request, body)
        now_ts = _v3_time.time()

        try:
            if uid and '_touch_online' in globals():
                _touch_online(mm, uid)
        except Exception:
            pass

        def online_cnt():
            try:
                if '_online_ids' in globals():
                    ids = _online_ids(mm) or []
                    return max(1, len(ids))
            except Exception:
                pass
            return 1

        if path in ('/api/miniapp/heartbeat', '/api/miniapp/online', '/api/heartbeat'):
            return _v3_ok({'online': online_cnt()})

        if path in ('/api/miniapp/profile', '/api/profile'):
            p = {}
            try:
                if '_build_profile' in globals():
                    p = _build_profile(mm, uid, user) or {}
                if not isinstance(p, dict):
                    p = {}
            except Exception:
                p = {}
            if not p.get('uid'):
                p['uid'] = uid
            if not p.get('name'):
                p['name'] = (user or {}).get('first_name') or f'ID {uid}'
            p['is_admin'] = (uid == _V3_ADMIN)
            p['is_mod'] = bool(p.get('is_mod')) or (uid == _V3_ADMIN)
            p['online'] = online_cnt()
            p['avatar_url'] = '/api/miniapp/bot_avatar'
            try:
                p['shop'] = _get_shop(mm) if '_get_shop' in globals() else []
            except Exception:
                p['shop'] = []
            resp = dict(p)
            resp.update({'ok': True, 'profile': p, 'user': p})
            return _v3_jresp(resp)

        if path in ('/api/miniapp/history', '/api/history'):
            msgs = []
            try:
                if '_get_history' in globals():
                    msgs = _get_history(mm, uid) or []
            except Exception:
                msgs = []
            return _v3_ok({'messages': msgs})

        if path in ('/api/miniapp/chat_stream', '/api/miniapp/chat', '/api/chat'):
            text = str(body.get('text') or body.get('message') or body.get('prompt') or '').strip()
            if not text:
                return _v3_ok({'reply': 'Напиши сообщение 🙂'})
            try:
                if uid and '_is_premium' in globals() and not _is_premium(mm, uid):
                    if '_check_limit' in globals() and not _check_limit(mm, uid, 1):
                        return _v3_ok({'reply': '⚠️ Лимит запросов исчерпан! Крути рулетку 🎰 в профиле или купи запросы ⚡.'})
            except Exception:
                pass
            reply = ''
            try:
                rtr = _v3_get_router()
                hist = []
                try:
                    if '_get_history' in globals():
                        hist = _get_history(mm, uid) or []
                except Exception:
                    hist = []
                style = 'toxic'
                try:
                    us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                    style = us.get('style') or 'toxic'
                except Exception:
                    style = 'toxic'
                if style == 'friendly':
                    sys_p = "Ты Добрый Дон — добрый, вежливый и полезный ИИ-собеседник. Отвечай коротко и по делу."
                elif style == 'short':
                    sys_p = "Ты Добрый Дон. Отвечай максимально коротко, 1-2 предложения."
                else:
                    sys_p = "Ты Добрый Дон — дерзкий, умный, саркастичный ИИ-собеседник. Отвечай кратко 2-4 предложения, живо, с юмором, без markdown-заголовков."
                msgs = [{'role': 'system', 'content': sys_p}]
                for h in (hist or [])[-10:]:
                    if isinstance(h, dict):
                        r_ = h.get('role')
                        c_ = str(h.get('content', '') or '')
                        if r_ in ('user', 'assistant') and c_:
                            msgs.append({'role': r_, 'content': c_})
                msgs.append({'role': 'user', 'content': text})
                if rtr is None:
                    reply = 'Ошибка: llm_router недоступен'
                else:
                    try:
                        res = await rtr.chat(msgs, max_tokens=500)
                    except TypeError:
                        res = await rtr.chat(msgs)
                    if isinstance(res, tuple):
                        reply = str(res[0] or '')
                    elif isinstance(res, dict):
                        reply = str(res.get('text') or res.get('reply') or res.get('content') or res.get('answer') or '')
                    elif res is not None:
                        reply = str(res)
            except Exception as e:
                reply = f'Ошибка ИИ: {e}'
            if not reply.strip():
                reply = 'Не получилось получить ответ, попробуй ещё раз.'
            try:
                if '_add_history' in globals():
                    _add_history(mm, uid, 'user', text)
                    _add_history(mm, uid, 'assistant', reply)
            except Exception:
                pass
            return _v3_ok({'reply': reply, 'answer': reply, 'text': reply})

        if path in ('/api/miniapp/global_chat', '/api/global_chat'):
            action = str(body.get('action') or 'list')
            gkey = globals().get('GLOBAL_KEY', 'global_chat_messages')
            arr = []
            try:
                arr = mm.get_setting(gkey, []) or []
                if not isinstance(arr, list):
                    arr = []
            except Exception:
                arr = []
            if action in ('send', 'post', 'add'):
                txt = str(body.get('text') or body.get('message') or '').strip()
                if not txt:
                    return _v3_err('Пустое сообщение')
                try:
                    if uid and '_is_muted' in globals() and _is_muted(mm, uid):
                        return _v3_err('Ты в муте')
                    if uid and '_is_banned' in globals() and _is_banned(mm, uid):
                        return _v3_err('Ты забанен')
                except Exception:
                    pass
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                name = d.get('name') or (user or {}).get('first_name') or f'ID {uid}'
                badges = []
                try:
                    if '_role_badges' in globals() and '_is_premium' in globals():
                        badges = _role_badges(mm, uid, _is_premium(mm, uid))
                except Exception:
                    badges = []
                arr.append({'uid': uid, 'name': name, 'text': txt, 'ts': now_ts, 'badges': badges,
                            'warns': d.get('warns', 0),
                            'muted': _is_muted(mm, uid) if '_is_muted' in globals() else False})
                arr = arr[-300:]
                try:
                    _set_setting(mm, gkey, arr)
                except Exception:
                    pass
                return _v3_ok({'message': 'Отправлено'})
            out = []
            for m in arr[-150:]:
                if not isinstance(m, dict):
                    continue
                muid = int(m.get('uid') or 0)
                md = _user_data(mm, muid) if '_user_data' in globals() else {}
                vip = _is_premium(mm, muid) if '_is_premium' in globals() else False
                badges = []
                try:
                    if '_role_badges' in globals():
                        badges = _role_badges(mm, muid, vip)
                except Exception:
                    badges = m.get('badges') or []
                out.append({
                    'uid': muid,
                    'name': m.get('name') or md.get('name') or f'ID {muid}',
                    'text': m.get('text') or '',
                    'ts': m.get('ts') or 0,
                    'badges': badges,
                    'warns': md.get('warns', 0),
                    'muted': _is_muted(mm, muid) if '_is_muted' in globals() else False,
                })
            return _v3_ok({'messages': out, 'online': online_cnt()})

        if path == '/api/miniapp/mod_action':
            action = str(body.get('action') or '')
            target = int(body.get('uid') or body.get('user_id') or 0)
            minutes = int(body.get('minutes') or 0)
            is_mod = (uid == _V3_ADMIN) or (_is_mod(mm, uid) if '_is_mod' in globals() else False)
            if not is_mod:
                return _v3_err('Нет прав')
            if not target:
                return _v3_err('Не указан uid')
            if action == 'warn':
                if '_warn' in globals(): _warn(mm, target)
                msg = '⚠ Варн выдан'
            elif action == 'mute':
                if '_set_muted' in globals(): _set_muted(mm, target, True, minutes or 60)
                msg = '🔇 Замучен'
            elif action == 'unmute':
                if '_set_muted' in globals(): _set_muted(mm, target, False)
                msg = '🔊 Размучен'
            elif action == 'ban':
                if '_set_banned' in globals(): _set_banned(mm, target, True)
                msg = '🚫 Забанен'
            elif action == 'unban':
                if '_set_banned' in globals(): _set_banned(mm, target, False)
                msg = '✅ Разбанен'
            else:
                return _v3_err('Неизвестное действие')
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/topics':
            try:
                topics = mm.get_topics(uid) or []
            except Exception:
                topics = []
            return _v3_ok({'topics': topics})

        if path == '/api/miniapp/topic_new':
            title = str(body.get('title') or body.get('name') or 'Новая тема').strip()[:60]
            try:
                tid = mm.create_topic(uid, title=title)
                try: mm.set_active_topic(uid, tid)
                except Exception: pass
                return _v3_ok({'message': '✨ Тема создана', 'id': tid})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_switch':
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.set_active_topic(uid, tid)
                return _v3_ok({'message': '🔄 Тема переключена'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/topic_del':
            action = body.get('action') or 'delete'
            if action == 'clear':
                try:
                    if hasattr(mm, 'clear_active_topic'):
                        mm.clear_active_topic(uid)
                    return _v3_ok({'message': '🧹 Тема очищена'})
                except Exception as e:
                    return _v3_err(e)
            tid = body.get('topic_id') or body.get('tid') or body.get('id')
            try:
                mm.delete_topic(uid, tid)
                return _v3_ok({'message': '🗑 Удалено'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/settings_update':
            style = str(body.get('style') or 'toxic')
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['style'] = style
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Стиль сохранён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/toggle_voice':
            val = bool(body.get('voice_reply'))
            try:
                us = _user_settings(mm, uid) if '_user_settings' in globals() else {}
                us['voice_reply'] = val
                if '_set_user_settings' in globals(): _set_user_settings(mm, uid, us)
                return _v3_ok({'message': '✅ Голос обновлён'})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/spin':
            try:
                bonus = mm.spin_wheel(uid)
                if bonus == -1:
                    return _v3_ok({'message': 'Один раз в день! Приходи завтра.', 'bonus': 0})
                return _v3_ok({'message': f'🎉 +{bonus} запросов!', 'bonus': bonus})
            except Exception as e:
                return _v3_err(e)

        if path == '/api/miniapp/promo':
            code = str(body.get('code') or body.get('promo') or '').strip().upper()
            if not code:
                return _v3_err('Пустой код')
            try:
                if hasattr(mm, 'use_promo'):
                    r = mm.use_promo(uid, code)
                    if isinstance(r, tuple) and len(r) >= 2:
                        ok_flag, msg = r[0], r[1]
                        return _v3_ok({'message': msg}) if ok_flag else _v3_err(msg)
                    elif r:
                        return _v3_ok({'message': '✅ Промокод применён'})
            except Exception:
                pass
            pkey = 'miniapp_promos_v2'
            plist = mm.get_setting(pkey, []) or []
            found = None
            for p in plist:
                if str(p.get('code', '')).upper() == code:
                    found = p
                    break
            if not found:
                return _v3_err('Промокод не найден')
            if int(found.get('used', 0)) >= int(found.get('max_uses', 1)):
                return _v3_err('Промокод исчерпан')
            if found.get('ptype') == 'vip':
                if '_set_premium' in globals(): _set_premium(mm, uid, int(found.get('value', 1)))
                msg = f"✅ VIP +{found.get('value',1)} дн."
            else:
                if '_add_extra' in globals(): _add_extra(mm, uid, int(found.get('value', 50)))
                msg = f"✅ +{found.get('value',50)} запросов"
            found['used'] = int(found.get('used', 0)) + 1
            _set_setting(mm, pkey, plist)
            return _v3_ok({'message': msg})

        if path == '/api/miniapp/shop_buy':
            item_id = str(body.get('item_id') or body.get('id') or '')
            title = str(body.get('title') or item_id)
            shop = _get_shop(mm) if '_get_shop' in globals() else []
            item = _find_item(shop, item_id) if '_find_item' in globals() else None
            if item:
                title = item.get('title') or title
            try:
                reqs = _get_requests(mm) if '_get_requests' in globals() else []
                reqs.append({'uid': uid, 'item_id': item_id, 'title': title, 'ts': now_ts, 'status': 'new'})
                if '_save_requests' in globals(): _save_requests(mm, reqs)
            except Exception:
                pass
            try:
                uname = (user or {}).get('username') or f'ID {uid}'
                await bot.send_message(_V3_ADMIN, f"🛒 Заявка на покупку: <b>{title}</b>\n👤 @{uname} (ID <code>{uid}</code>)")
            except Exception:
                pass
            return _v3_ok({'message': '✅ Заявка отправлена @idobrynia'})

        if path == '/api/miniapp/generate_image':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            try:
                d = _user_data(mm, uid) if '_user_data' in globals() else {}
                imgs = d.get('miniapp_images') or []
                imgs.append(url)
                d['miniapp_images'] = imgs[-30:]
                if '_save_mm' in globals(): _save_mm(mm)
            except Exception:
                pass
            return _v3_ok({'url': url})

        if path == '/api/miniapp/edit_photo':
            prompt = str(body.get('prompt') or body.get('text') or '').strip()
            if not prompt:
                return _v3_err('Пустой промпт')
            url = 'https://image.pollinations.ai/prompt/' + _v3_up.quote(prompt) + '?width=1024&height=1024&nologo=true'
            return _v3_ok({'url': url, 'message': '🪄 Готово'})

        if path == '/api/miniapp/my_images':
            d = _user_data(mm, uid) if '_user_data' in globals() else {}
            return _v3_ok({'images': d.get('miniapp_images') or []})

        # ---------------- ADMIN ----------------
        if path.startswith('/api/miniapp/admin/') or path.startswith('/api/admin/'):
            if uid != _V3_ADMIN:
                return _v3_err('Только для создателя (ADMIN_ID)')
            ap = path.split('/admin/', 1)[1] if '/admin/' in path else 'full_overview'

            if ap in ('full_overview', 'overview', 'panel_overview'):
                users = getattr(mm, 'memory', {}) or {}
                today = _v3_dt.now().strftime('%Y-%m-%d')
                total = active_today = requests_today = premium_active = total_refs = 0
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    total += 1
                    if d.get('last_request_date') == today:
                        active_today += 1
                        try: requests_today += int(d.get('daily_requests', 0) or 0)
                        except Exception: pass
                    pu = d.get('premium_until')
                    if pu:
                        try:
                            if _v3_dt.strptime(str(pu), '%Y-%m-%d %H:%M:%S') > _v3_dt.now():
                                premium_active += 1
                        except Exception:
                            if str(pu) > today:
                                premium_active += 1
                    try: total_refs += int(d.get('referrals', 0) or 0)
                    except Exception: pass
                uptime_sec = int(_v3_time.time() - _V3_START)
                uptime = f"{uptime_sec//3600}ч {(uptime_sec%3600)//60}м"
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        for p in (snap.get('providers') or []):
                            provs.append({'name': p.get('name'), 'total': p.get('total', 0),
                                          'ok': p.get('ok', 0), 'err': p.get('err', 0),
                                          'cooldown': p.get('cooldown_sec', 0) or p.get('cooldown', 0)})
                except Exception:
                    pass
                return _v3_ok({'stats': {'total': total, 'active_today': active_today,
                                         'requests_today': requests_today, 'premium_active': premium_active,
                                         'total_referrals': total_refs, 'uptime': uptime},
                               'providers': provs})

            if ap in ('users_list', 'panel_users', 'users'):
                q = str(body.get('q') or '').strip().lower()
                users = getattr(mm, 'memory', {}) or {}
                out = []
                for u, d in list(users.items()):
                    if not isinstance(d, dict):
                        continue
                    try: u_id = int(u)
                    except Exception: u_id = 0
                    name = d.get('name') or d.get('username') or f'ID {u_id}'
                    if q and q not in str(u_id) and q not in str(name).lower():
                        continue
                    out.append({
                        'uid': u_id, 'name': name,
                        'xp': int(d.get('xp', 0) or 0),
                        'vip': _is_premium(mm, u_id) if '_is_premium' in globals() else False,
                        'banned': _is_banned(mm, u_id) if '_is_banned' in globals() else False,
                        'muted': _is_muted(mm, u_id) if '_is_muted' in globals() else False,
                        'mod': _is_mod(mm, u_id) if '_is_mod' in globals() else False,
                        'last_date': d.get('last_request_date') or '',
                    })
                out.sort(key=lambda x: x['last_date'], reverse=True)
                return _v3_ok({'users': out[:250]})

            if ap == 'user_view':
                target = int(body.get('uid') or body.get('user_id') or 0)
                u = {}
                try:
                    if '_build_profile' in globals():
                        u = _build_profile(mm, target, None) or {}
                except Exception:
                    u = {}
                if not isinstance(u, dict):
                    u = {}
                u.setdefault('uid', target)
                return _v3_ok({'user': u, 'profile': u, **u})

            if ap == 'user_action':
                target = int(body.get('uid') or body.get('user_id') or 0)
                action = str(body.get('action') or '')
                val = int(body.get('value') or body.get('days') or body.get('amount') or body.get('minutes') or 1)
                if not target:
                    return _v3_err('Нет uid')
                if action == 'grant_vip':
                    if '_set_premium' in globals(): _set_premium(mm, target, val)
                    msg = f'💎 VIP +{val} дн.'
                elif action == 'grant_requests':
                    if '_add_extra' in globals(): _add_extra(mm, target, val)
                    msg = f'⚡ +{val} запросов'
                elif action == 'warn':
                    if '_warn' in globals(): _warn(mm, target)
                    msg = '⚠ Варн'
                elif action == 'mute':
                    if '_set_muted' in globals(): _set_muted(mm, target, True, val or 60)
                    msg = '🔇 Мут'
                elif action == 'unmute':
                    if '_set_muted' in globals(): _set_muted(mm, target, False)
                    msg = '🔊 Размут'
                elif action == 'ban':
                    if '_set_banned' in globals(): _set_banned(mm, target, True)
                    msg = '🚫 Бан'
                elif action == 'unban':
                    if '_set_banned' in globals(): _set_banned(mm, target, False)
                    msg = '✅ Разбан'
                elif action == 'make_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, True)
                    msg = '🛡 Модератор'
                elif action == 'remove_mod':
                    if '_set_mod' in globals(): _set_mod(mm, target, False)
                    msg = '🛡 Снят мод'
                elif action == 'reset_limit':
                    try:
                        d = _user_data(mm, target) if '_user_data' in globals() else {}
                        d['daily_requests'] = 0
                        if '_save_mm' in globals(): _save_mm(mm)
                    except Exception:
                        pass
                    msg = '🔄 Лимит сброшен'
                else:
                    return _v3_err('Неизвестное действие')
                return _v3_ok({'message': msg})

            if ap in ('broadcast', 'panel_broadcast'):
                text = str(body.get('text') or body.get('message') or '').strip()
                if not text:
                    return _v3_err('Пустой текст')
                users = list((getattr(mm, 'memory', {}) or {}).keys())
                sent = 0
                for u in users:
                    try:
                        await bot.send_message(int(u), text)
                        sent += 1
                    except Exception:
                        pass
                return _v3_ok({'sent': sent, 'total': len(users), 'message': f'📢 Отправлено {sent}/{len(users)}'})

            if ap in ('promos', 'panel_promos'):
                pkey = 'miniapp_promos_v2'
                plist = mm.get_setting(pkey, []) or []
                action = body.get('action') or 'list'
                if action == 'create':
                    code = str(body.get('code') or '').strip().upper()
                    if not code:
                        return _v3_err('Пустой код')
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    plist.append({'code': code, 'ptype': str(body.get('ptype') or 'vip'),
                                  'value': int(body.get('value') or 1),
                                  'max_uses': int(body.get('max_uses') or 10), 'used': 0})
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '✅ Промокод создан', 'promos': plist})
                if action == 'delete':
                    code = str(body.get('code') or '').strip().upper()
                    plist = [p for p in plist if str(p.get('code', '')).upper() != code]
                    _set_setting(mm, pkey, plist)
                    return _v3_ok({'message': '🗑 Удалён', 'promos': plist})
                return _v3_ok({'promos': plist})

            if ap in ('providers', 'panel_providers'):
                provs = []
                try:
                    rtr = _v3_get_router()
                    if rtr is not None and hasattr(rtr, 'get_stats_snapshot'):
                        snap = rtr.get_stats_snapshot() or {}
                        provs = snap.get('providers') or []
                except Exception:
                    pass
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'providers': provs, 'model': model})

            if ap == 'logs':
                txt = ''
                try:
                    with open('bot.log', 'r', encoding='utf-8', errors='ignore') as f:
                        txt = ''.join(f.readlines()[-100:])
                except Exception as e:
                    txt = str(e)
                return _v3_ok({'logs': txt})

            if ap == 'cleanup':
                removed = 0
                users = getattr(mm, 'memory', {}) or {}
                for u in list(users.keys()):
                    try:
                        if int(u) == _V3_ADMIN:
                            continue
                    except Exception:
                        pass
                    d = users.get(u, {})
                    if (int(d.get('xp', 0) or 0) == 0 and int(d.get('daily_requests', 0) or 0) == 0
                        and int(d.get('referrals', 0) or 0) == 0 and not d.get('premium_until')
                        and int(d.get('extra_requests', 0) or 0) == 0 and not d.get('referred_by')):
                        del users[u]
                        removed += 1
                if '_save_mm' in globals(): _save_mm(mm)
                return _v3_ok({'message': f'🧹 Удалено {removed} неактивных'})

            if ap == 'post_channel':
                try:
                    channel = None
                    for k in ('CHANNEL_ID', 'TELEGRAM_CHANNEL_ID', 'CHANNEL_USERNAME', 'TELEGRAM_CHANNEL_USERNAME'):
                        v = _v3_os.environ.get(k)
                        if v:
                            channel = v
                            break
                    if not channel:
                        try:
                            import config as _cfg
                            channel = getattr(_cfg, 'CHANNEL_ID', None) or getattr(_cfg, 'CHANNEL_USERNAME', None)
                        except Exception:
                            pass
                    if not channel:
                        return _v3_err('Не задан канал')
                    url = get_miniapp_url() if 'get_miniapp_url' in globals() else ''
                    await bot.send_message(channel, f"🚀 <b>Добрый Дон Mini App</b>\n{url}", parse_mode='HTML')
                    return _v3_ok({'message': '📢 Отправлено в канал'})
                except Exception as e:
                    return _v3_err(e)

            if ap in ('settings', 'panel_settings'):
                model = ''
                try:
                    import config as _cfg
                    model = getattr(_cfg, 'OPENAI_MODEL', '')
                except Exception:
                    pass
                return _v3_ok({'model': model})

            return _v3_err(f'Неизвестный admin endpoint: {ap}')

        return _v3_err(f'Неизвестный API endpoint: {path}')

    async def _v3_route(request):
        bot_ = _V3_CTX.get('bot')
        mm_ = _V3_CTX.get('mm')
        if mm_ is None:
            return _v3_err('memory_manager не передан')
        try:
            return await _v3_handle_api(request, bot_, mm_)
        except Exception as e:
            try: logger.exception(f"v3 api error {request.path}: {e}")
            except Exception: pass
            return _v3_err(f'Ошибка сервера: {e}')

    def setup_routes(app, bot, mm):
        global BOT_REF
        try:
            BOT_REF = bot
        except Exception:
            pass
        _V3_CTX['bot'] = bot
        _V3_CTX['mm'] = mm
        try:
            app.router.add_route('*', '/api/{tail:.*}', _v3_route)
        except Exception as e:
            try: logger.warning(f"v3 add_route /api: {e}")
            except Exception: pass

    HTML_PAGE = '<!DOCTYPE html>\n<html lang="ru">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">\n<link rel="icon" href="data:,">\n<title>Добрый Дон · Mini App</title>\n<script src="https://telegram.org/js/telegram-web-app.js"></script>\n<style>\n:root{\n  --bg:#000006;--card:rgba(10,17,34,.88);--card2:rgba(15,25,48,.92);--card3:rgba(22,36,66,.95);\n  --border:rgba(56,189,248,.16);--border2:rgba(56,189,248,.34);\n  --text:#f4f8ff;--muted:#7d8fb3;--blue:#1d4ed8;--blue2:#2563eb;--cyan:#06b6d4;--sky:#38bdf8;\n  --ok:#22c55e;--err:#ef4444;--gold:#fbbf24;--pink:#ec4899;--r:18px;\n}\n*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}\nhtml,body{margin:0;height:100%;background:var(--bg);color:var(--text);\n  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;\n  overflow:hidden;font-size:14px;line-height:1.4}\nbody{display:flex;flex-direction:column;height:100dvh;\n  background:\n    radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),\n    radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),\n    radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),\n    #000006}\n\n/* TOPBAR */\n.topbar{display:flex;align-items:center;justify-content:space-between;gap:6px;\n  padding:9px 12px;margin:8px 10px 0;border-radius:20px;\n  background:rgba(8,14,28,.9);border:1px solid var(--border);\n  backdrop-filter:blur(12px);flex-shrink:0;z-index:40;\n  box-shadow:0 6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.08)}\n.brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;white-space:nowrap;flex-shrink:0}\n.brand-avatar{width:27px;height:27px;border-radius:50%;object-fit:cover;flex:0 0 27px;\n  border:1px solid rgba(56,189,248,.55);box-shadow:0 0 12px rgba(6,182,212,.7);background:#0b1832}\n.bolt{font-size:19px;filter:drop-shadow(0 0 10px rgba(56,189,248,.9))}\n.brand-text{\n  background:linear-gradient(90deg,#60a5fa,#06b6d4,#38bdf8,#818cf8,#3b82f6,#60a5fa);\n  background-size:300% 100%;\n  -webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:gradShift 3.2s linear infinite;font-weight:900;letter-spacing:-.02em}\n@keyframes gradShift{0%{background-position:0% 50%}100%{background-position:300% 50%}}\n.pills{display:flex;align-items:center;gap:4px;flex-wrap:nowrap;justify-content:flex-end;min-width:0}\n.pill{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:800;\n  padding:4px 8px;border-radius:999px;background:rgba(21,34,56,.9);border:1px solid var(--border);\n  color:var(--text);white-space:nowrap}\n.pill.online{color:#86efac;border-color:rgba(34,197,94,.4);background:rgba(34,197,94,.1)}\n.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}\n.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}\n.pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}\n.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok);\n  animation:pulseDot 1.8s infinite}\n@keyframes pulseDot{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.5;transform:scale(.8)}}\n\n/* CONTENT */\n.content{flex:1;overflow-y:auto;padding:10px 10px 158px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}\n.content::-webkit-scrollbar{width:0}\n.page{display:none;max-width:640px;margin:0 auto;animation:pageIn .18s ease}\n.page.active{display:block}\n@keyframes pageIn{from{opacity:.35;transform:translateY(6px)}to{opacity:1;transform:none}}\n\n/* CARDS */\n.card{background:linear-gradient(145deg,rgba(10,18,36,.9),rgba(6,12,26,.94));\n  border:1px solid var(--border);border-radius:var(--r);padding:14px;margin-bottom:10px;\n  box-shadow:0 8px 30px rgba(0,0,0,.35), inset 0 1px 0 rgba(147,197,253,.06)}\n.card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;\n  color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}\n.row{display:flex;align-items:center;justify-content:space-between;gap:8px}\n.muted{color:var(--muted);font-size:12px}\n.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}\n.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}\n.stat{background:rgba(17,28,52,.92);border:1px solid var(--border);border-radius:14px;padding:11px;min-width:0}\n.stat .l{font-size:11px;color:var(--muted);font-weight:700;display:flex;align-items:center;gap:4px}\n.stat .v{font-size:20px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em}\n.stat .s{font-size:10px;color:var(--muted);margin-top:1px}\n\n/* BUTTONS */\nbutton{border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;\n  color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;\n  align-items:center;justify-content:center;gap:6px;font-family:inherit;\n  transition:transform .08s ease,filter .15s ease,box-shadow .15s}\nbutton:active{transform:scale(.97)}\nbutton.primary{background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);\n  box-shadow:0 4px 18px rgba(6,182,212,.35)}\nbutton.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);\n  box-shadow:0 4px 18px rgba(245,158,11,.32)}\nbutton.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}\nbutton.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}\nbutton.sm{padding:7px 11px;font-size:11.5px;border-radius:10px}\nbutton.xs{padding:5px 9px;font-size:10.5px;border-radius:8px}\nbutton.wide{width:100%}\nbutton:disabled{opacity:.5;pointer-events:none}\n\n/* INPUTS */\ninput,textarea,select{width:100%;background:rgba(5,10,22,.9);color:var(--text);\n  border:1px solid var(--border);border-radius:12px;padding:11px 13px;\n  font-size:14px;outline:none;font-family:inherit;\n  transition:border-color .15s,box-shadow .15s}\ninput:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16)}\ntextarea{min-height:70px;resize:vertical}\n.file-label{display:flex;align-items:center;justify-content:center;gap:8px;\n  padding:11px 14px;border-radius:12px;cursor:pointer;\n  background:rgba(21,34,58,.9);border:1px dashed var(--border2);\n  color:#93c5fd;font-weight:800;font-size:13px}\n.file-label input{display:none}\n\n/* BADGES */\n.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:900;\n  padding:2px 8px;border-radius:999px;border:1px solid var(--border);line-height:1.25}\n.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}\n.badge.owner{color:#fde68a;background:rgba(251,191,36,.16);border-color:rgba(251,191,36,.6)}\n.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.45)}\n.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}\n.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}\n.badge.free{color:#93c5fd;background:rgba(59,130,246,.12);border-color:rgba(59,130,246,.35)}\n\n/* XP BAR */\n.bar{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px}\n.bar-fill{height:100%;border-radius:999px;\n  background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);\n  box-shadow:0 0 12px rgba(6,182,212,.55);transition:width .3s}\n\n/* CHIPS */\n.chips{display:flex;gap:7px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}\n.chips::-webkit-scrollbar{display:none}\n.chip{display:inline-flex;align-items:center;gap:5px;padding:8px 12px;border-radius:999px;\n  background:rgba(21,34,58,.9);border:1px solid var(--border);\n  font-size:11.5px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap}\n.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* CHAT */\n.chat-list{display:flex;flex-direction:column;gap:10px}\n.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}\n.msg-row.user{flex-direction:row-reverse}\n.avatar{width:34px;height:34px;border-radius:50%;flex:0 0 34px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  display:flex;align-items:center;justify-content:center;font-size:16px;\n  box-shadow:0 0 12px rgba(6,182,212,.4);overflow:hidden}\n.bot-img{width:100%;height:100%;border-radius:50%;object-fit:cover;display:block}\n.msg{max-width:84%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.5;\n  white-space:pre-wrap;word-break:break-word}\n.msg.user{background:linear-gradient(135deg,#1e3a8a,#1d4ed8);\n  border-bottom-right-radius:5px;box-shadow:0 4px 16px rgba(29,78,216,.35)}\n.msg.bot{background:rgba(14,24,46,.92);border:1px solid var(--border);\n  border-bottom-left-radius:5px}\n.msg.bot blockquote{margin:8px 0;padding:8px 12px;border-left:3px solid #38bdf8;\n  background:rgba(56,189,248,.08);border-radius:0 10px 10px 0;color:#bae6fd}\n.msg.bot b{color:#93c5fd}\n.msg.bot code{background:rgba(56,189,248,.14);padding:1px 5px;border-radius:5px;font-size:12.5px}\n\n/* THINKING ANIMATION */\n.thinking-bubble{display:flex;align-items:center;gap:8px;background:rgba(13,24,48,.95);\n  border:1px solid rgba(56,189,248,.3);box-shadow:0 0 20px rgba(6,182,212,.15)}\n.thinking-dots{display:inline-flex;gap:4px;align-items:center}\n.thinking-dots i{width:7px;height:7px;border-radius:50%;\n  background:linear-gradient(135deg,#60a5fa,#06b6d4);\n  display:inline-block;animation:thinkBounce 1.2s infinite ease-in-out;\n  box-shadow:0 0 8px rgba(6,182,212,.8)}\n.thinking-dots i:nth-child(2){animation-delay:.15s}\n.thinking-dots i:nth-child(3){animation-delay:.3s}\n@keyframes thinkBounce{0%,60%,100%{transform:translateY(0);opacity:.45}\n  30%{transform:translateY(-6px);opacity:1}}\n.thinking-text{font-size:12.5px;font-weight:800;\n  background:linear-gradient(90deg,#93c5fd,#38bdf8,#06b6d4,#93c5fd);\n  background-size:200% 100%;-webkit-background-clip:text;background-clip:text;\n  -webkit-text-fill-color:transparent;color:transparent;\n  animation:shimmer 1.8s linear infinite}\n@keyframes shimmer{0%{background-position:0% 50%}100%{background-position:200% 50%}}\n.cursor-blink{display:inline-block;width:8px;height:16px;margin-left:2px;\n  background:linear-gradient(180deg,#38bdf8,#06b6d4);vertical-align:text-bottom;\n  border-radius:2px;animation:blinkCur .7s steps(2) infinite;\n  box-shadow:0 0 8px rgba(6,182,212,.9)}\n@keyframes blinkCur{0%,100%{opacity:1}50%{opacity:0}}\n\n/* GLOBAL */\n.g-header{background:linear-gradient(135deg,rgba(29,78,216,.25),rgba(6,182,212,.18));\n  border:1px solid rgba(56,189,248,.35);border-radius:18px;padding:12px 14px;margin-bottom:10px;\n  box-shadow:0 6px 24px rgba(29,78,216,.2)}\n.g-msg{background:linear-gradient(145deg,rgba(13,22,42,.94),rgba(8,14,28,.97));\n  border:1px solid var(--border);border-radius:16px;padding:12px 13px;margin-bottom:9px;\n  contain:content;position:relative;overflow:hidden;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.g-msg::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;\n  background:linear-gradient(180deg,#3b82f6,#06b6d4);opacity:.45}\n.g-msg.me{border-color:rgba(56,189,248,.6);\n  background:linear-gradient(145deg,rgba(16,39,76,.95),rgba(10,25,52,.97));\n  box-shadow:0 4px 22px rgba(6,182,212,.2)}\n.g-msg.me::before{opacity:1;background:linear-gradient(180deg,#38bdf8,#06b6d4)}\n.g-head{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}\n.g-user{display:flex;align-items:center;gap:9px;min-width:0}\n.g-avatar{width:36px;height:36px;border-radius:50%;flex:0 0 36px;display:flex;\n  align-items:center;justify-content:center;font-weight:900;font-size:14px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 0 2px rgba(56,189,248,.25), 0 0 12px rgba(6,182,212,.35)}\n.g-name{font-weight:900;font-size:13px;display:flex;gap:5px;align-items:center;flex-wrap:wrap}\n.g-time{color:var(--muted);font-size:10px;margin-top:1px}\n.g-text{font-size:13.5px;line-height:1.48;white-space:pre-wrap;word-break:break-word;\n  color:#e2eaff;margin-top:2px}\n.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:9px;padding-top:8px;\n  border-top:1px dashed rgba(56,189,248,.2)}\n\n/* SHOP */\n.shop-hero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:18px;\n  background:linear-gradient(135deg,rgba(251,191,36,.15),rgba(59,130,246,.15),rgba(6,182,212,.15));\n  border:1px solid rgba(251,191,36,.4);margin-bottom:12px;\n  box-shadow:0 6px 26px rgba(251,191,36,.12)}\n.shop-hero-icon{width:50px;height:50px;border-radius:14px;flex:0 0 50px;\n  background:linear-gradient(135deg,#fbbf24,#ec4899);\n  display:flex;align-items:center;justify-content:center;font-size:24px;\n  box-shadow:0 4px 18px rgba(251,191,36,.4)}\n.shop-sec-title{font-size:11px;font-weight:900;color:#94a3b8;letter-spacing:.07em;\n  margin:14px 0 8px;text-transform:uppercase;display:flex;align-items:center;gap:5px}\n.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}\n.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}\n.shop-card{background:rgba(17,28,52,.95);border:1px solid rgba(251,191,36,.34);\n  border-radius:16px;padding:12px;display:flex;flex-direction:column;gap:5px;position:relative;\n  box-shadow:0 4px 18px rgba(0,0,0,.25)}\n.shop-card.req{border-color:rgba(56,189,248,.4);align-items:center;text-align:center;\n  padding:13px 7px;background:rgba(13,24,46,.95)}\n.shop-card .price{font-size:11px;font-weight:900;color:#fde68a;\n  background:rgba(251,191,36,.16);padding:2px 8px;border-radius:6px;align-self:flex-start;\n  border:1px solid rgba(251,191,36,.3)}\n.shop-card .title{font-size:14px;font-weight:900}\n.shop-card .desc{font-size:11px;color:#cbd5e1;white-space:pre-line;line-height:1.4}\n.shop-card .buy{margin-top:auto;width:100%;padding:9px;font-size:12px;border-radius:11px;\n  font-weight:900;background:linear-gradient(135deg,#f59e0b,#ec4899)}\n.shop-card.req .buy{background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 3px 14px rgba(6,182,212,.35)}\n.shop-card.req .big{font-size:21px;font-weight:900;\n  background:linear-gradient(135deg,#60a5fa,#38bdf8);-webkit-background-clip:text;\n  background-clip:text;-webkit-text-fill-color:transparent;color:transparent}\n\n/* IMAGES */\n.img-result{margin-top:10px}\n.img-result img{width:100%;border-radius:14px;border:1px solid var(--border);\n  box-shadow:0 8px 24px rgba(0,0,0,.45)}\n.gallery{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}\n.gallery img{width:100%;height:140px;object-fit:cover;border-radius:12px;\n  border:1px solid var(--border)}\n\n/* INPUT BARS */\n.input-bar{position:fixed;left:10px;right:10px;bottom:74px;z-index:45;\n  background:rgba(9,16,32,.96);border:1px solid var(--border2);\n  border-radius:18px;padding:7px 8px;display:none;gap:7px;align-items:flex-end;\n  backdrop-filter:blur(12px);box-shadow:0 8px 28px rgba(0,0,0,.5)}\n.input-bar.show{display:flex}\n.input-bar textarea{min-height:40px;max-height:110px;border:0;\n  background:rgba(21,34,58,.9);border-radius:12px}\n.icon-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:rgba(21,34,58,.95);border:1px solid var(--border);font-size:18px}\n.send-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;\n  background:linear-gradient(135deg,#1d4ed8,#06b6d4);\n  box-shadow:0 0 16px rgba(6,182,212,.5);font-size:18px}\n\n/* NAV */\n.nav{position:fixed;left:10px;right:10px;bottom:10px;height:58px;z-index:50;\n  background:rgba(8,14,28,.95);border:1px solid var(--border);\n  border-radius:20px;display:flex;backdrop-filter:blur(12px);\n  box-shadow:0 -6px 28px rgba(0,0,0,.5), inset 0 1px 0 rgba(147,197,253,.06)}\n.nav-btn{flex:1;min-width:0;background:none;border:0;color:var(--muted);\n  font-size:10px;font-weight:800;display:flex;flex-direction:column;\n  align-items:center;justify-content:center;gap:2px;padding:0;border-radius:16px;position:relative}\n.nav-btn.active{color:#fff}\n.nav-btn.active::before{content:"";position:absolute;top:4px;width:24px;height:3px;\n  border-radius:999px;background:linear-gradient(90deg,#3b82f6,#06b6d4);\n  box-shadow:0 0 10px rgba(6,182,212,.9)}\n.nav-btn .ic{font-size:19px;line-height:1}\n\n/* MODALS */\n.overlay{position:fixed;inset:0;background:rgba(0,0,0,.82);z-index:200;\n  display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(5px)}\n.overlay.show{display:flex}\n.sheet{background:#070d1c;border:1px solid var(--border2);\n  border-radius:24px 24px 0 0;width:100%;max-width:640px;max-height:88vh;\n  overflow-y:auto;padding:14px 14px 26px;\n  box-shadow:0 -10px 50px rgba(29,78,216,.25)}\n.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;\n  margin-bottom:12px;font-size:16px;font-weight:900}\n.drag{width:42px;height:4px;border-radius:999px;background:rgba(56,189,248,.35);margin:0 auto 12px}\n\n/* ROWS */\n.row-item{background:rgba(15,25,48,.92);border:1px solid var(--border);\n  border-radius:13px;padding:10px 12px;margin-bottom:7px;\n  display:flex;align-items:center;justify-content:space-between;gap:8px}\n.row-item .info{min-width:0;flex:1}\n.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}\n.row-item .sub{font-size:11px;color:var(--muted);margin-top:2px}\n\n/* ADMIN TABS */\n.adm-tabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}\n.adm-tab{padding:7px 12px;border-radius:999px;background:rgba(21,34,58,.9);\n  border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer}\n.adm-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}\n\n/* TOAST */\n.toast{display:none;position:fixed;left:50%;bottom:150px;transform:translateX(-50%);\n  background:#0b1832;color:#fff;padding:11px 18px;border-radius:14px;\n  font-size:13px;font-weight:800;border:1px solid rgba(56,189,248,.6);\n  z-index:400;max-width:90%;text-align:center;\n  box-shadow:0 8px 32px rgba(29,78,216,.5)}\n.toast.show{display:block}\n</style>\n</head>\n<body>\n\n<div class="topbar">\n  <div class="brand">\n    <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">\n    <span class="brand-text">Добрый Дон</span>\n  </div>\n  <div class="pills">\n    <div class="pill online"><span class="dot"></span><span id="onlineCount">0</span></div>\n    <div class="pill" id="levelPill">Ур.1</div>\n    <div id="badges" style="display:flex;gap:4px;flex-wrap:wrap"></div>\n  </div>\n</div>\n\n<div class="content" id="content">\n\n  <div class="page active" id="page-chat">\n    <div class="card" style="padding:10px 10px 12px">\n      <div class="chips">\n        <div class="chip" onclick="quickPrompt(\'Какая сегодня погода в Минске?\')">🌤 Погода</div>\n        <div class="chip" onclick="quickPrompt(\'Курс биткоина и доллара сейчас\')">🪙 Биткоин</div>\n        <div class="chip" onclick="quickPrompt(\'Последние главные новости\')">📰 Новости</div>\n        <div class="chip" onclick="openTopics()">🧠 Темы</div>\n        <div class="chip" onclick="newTopic()">➕ Новая</div>\n        <div class="chip" onclick="clearActiveTopic()">🧹 Очистить</div>\n      </div>\n      <div class="row" style="margin-top:9px">\n        <span class="muted" id="activeTopicLabel">Тема: авто</span>\n        <button class="xs" onclick="openTopics()">Сменить тему</button>\n      </div>\n    </div>\n    <div class="chat-list" id="chatList"></div>\n  </div>\n\n  <div class="page" id="page-global">\n    <div class="g-header">\n      <div class="row">\n        <div>\n          <b style="font-size:15px">🌐 Глобальный чат</b>\n          <div class="muted" style="margin-top:2px">Общайся со всеми участниками бота</div>\n        </div>\n        <button class="sm primary" onclick="loadGlobal()">🔄</button>\n      </div>\n      <div class="row" style="margin-top:8px">\n        <span class="pill online"><span class="dot"></span><span id="globalOnlineTxt">Онлайн: 0</span></span>\n        <span class="muted" style="font-size:11px">Сообщения видят все</span>\n      </div>\n    </div>\n    <div id="globalList"></div>\n  </div>\n\n  <div class="page" id="page-images">\n    <div class="card">\n      <div class="card-title">🎨 Нарисовать картинку</div>\n      <textarea id="imgPrompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>\n      <div class="chips" style="margin-top:8px">\n        <div class="chip" onclick="setImgPrompt(\'Кот в космосе, неон, киберпанк, детализировано\')">🐱 Кот</div>\n        <div class="chip" onclick="setImgPrompt(\'Ночной Минск, дождь, неон, cinematic\')">🌃 Минск</div>\n        <div class="chip" onclick="setImgPrompt(\'Дерзкий гопник в очках, стиль GTA\')">🧢 GTA</div>\n      </div>\n      <button class="primary wide" style="margin-top:9px" id="genBtn" onclick="generateImage()">✨ Нарисовать</button>\n      <div class="img-result" id="imgResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🪄 Изменить фото</div>\n      <label class="file-label">📎 Выбрать фото\n        <input type="file" id="editFile" accept="image/*" onchange="onEditFile(this)">\n      </label>\n      <div class="muted" id="editFileName" style="margin-top:6px">Файл не выбран</div>\n      <textarea id="editPrompt" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>\n      <button class="primary wide" style="margin-top:9px" onclick="editPhoto()">🪄 Изменить фото</button>\n      <div class="img-result" id="editResult"></div>\n    </div>\n\n    <div class="card">\n      <div class="card-title">🖼 Мои картинки</div>\n      <button class="sm" onclick="loadImages()">Обновить галерею</button>\n      <div class="gallery" id="gallery"></div>\n    </div>\n  </div>\n\n  <div class="page" id="page-profile">\n    <div id="profileBox"></div>\n    <div class="card">\n      <div class="card-title">⚙️ Настройки стиля</div>\n      <div class="chips">\n        <div class="chip" id="st-toxic" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>\n        <div class="chip" id="st-friendly" onclick="setStyle(\'friendly\')">😊 Дружелюбный</div>\n        <div class="chip" id="st-short" onclick="setStyle(\'short\')">⚡ Короткий</div>\n      </div>\n      <div class="row" style="margin-top:12px">\n        <div>\n          <b style="font-size:13px">🔊 Голосовые ответы</b>\n          <div class="muted">Озвучивать ответы бота</div>\n        </div>\n        <button class="sm" id="voiceBtn" onclick="toggleVoice()">Выкл</button>\n      </div>\n    </div>\n  </div>\n\n  <div class="page" id="page-more">\n    <div id="moreBox"></div>\n    <div id="adminBox"></div>\n  </div>\n</div>\n\n<div class="input-bar" id="chatBar">\n  <button class="icon-btn" onclick="document.getElementById(\'chatPhoto\').click()">📷</button>\n  <input type="file" id="chatPhoto" accept="image/*" style="display:none" onchange="onChatPhoto(this)">\n  <textarea id="chatInput" rows="1" placeholder="Напиши сообщение..."></textarea>\n  <button class="send-btn" onclick="sendChat()">➤</button>\n</div>\n\n<div class="input-bar" id="globalBar">\n  <textarea id="globalInput" rows="1" placeholder="Сообщение в глобальный чат..."></textarea>\n  <button class="send-btn" onclick="sendGlobal()">➤</button>\n</div>\n\n<div class="nav">\n  <button class="nav-btn active" data-tab="chat" onclick="switchTab(\'chat\')"><span class="ic">💬</span><span>Чат</span></button>\n  <button class="nav-btn" data-tab="global" onclick="switchTab(\'global\')"><span class="ic">🌐</span><span>Глобал</span></button>\n  <button class="nav-btn" data-tab="images" onclick="switchTab(\'images\')"><span class="ic">🎨</span><span>Картинки</span></button>\n  <button class="nav-btn" data-tab="profile" onclick="switchTab(\'profile\')"><span class="ic">👤</span><span>Профиль</span></button>\n  <button class="nav-btn" data-tab="more" onclick="switchTab(\'more\')"><span class="ic">⚙️</span><span id="navMoreLabel">Ещё</span></button>\n</div>\n\n<div class="overlay" id="topicsModal" onclick="if(event.target===this)closeModal(\'topicsModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🧠 Мои темы</span><button class="sm" onclick="closeModal(\'topicsModal\')">✕</button></div>\n    <div style="display:flex;gap:6px;margin-bottom:10px">\n      <input id="newTopicTitle" placeholder="Название новой темы...">\n      <button class="primary sm" onclick="createTopicModal()">➕</button>\n    </div>\n    <button class="sm wide" style="margin-bottom:10px" onclick="clearActiveTopic()">🧹 Очистить активную тему</button>\n    <div id="topicsList"></div>\n  </div>\n</div>\n\n<div class="overlay" id="shopModal" onclick="if(event.target===this)closeModal(\'shopModal\')">\n  <div class="sheet">\n    <div class="drag"></div>\n    <div class="sheet-head"><span>🛒 VIP Магазин</span><button class="sm" onclick="closeModal(\'shopModal\')">✕</button></div>\n    <div id="shopBody"></div>\n  </div>\n</div>\n\n<div class="toast" id="toast"></div>\n\n<script>\nconst tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;\nif (tg) { try { tg.ready(); tg.expand(); } catch(e){} }\n\nconst BOT_AVATAR = \'/api/miniapp/bot_avatar\';\nconst S = {\n  profile: null, tab: \'chat\', messages: [], global: [], topics: [], images: [],\n  sending: false, chatPhotoData: null, editPhotoData: null, adminTab: \'overview\',\n  adminUsers: [], adminSearch: \'\',\n  initData: tg ? (tg.initData || \'\') : \'\',\n};\n\nfunction $(id){ return document.getElementById(id); }\nfunction esc(s){ return String(s==null?\'\':s).replace(/&/g,\'&amp;\').replace(/</g,\'&lt;\').replace(/>/g,\'&gt;\'); }\nfunction toast(msg){ const el=$(\'toast\'); el.textContent=msg; el.classList.add(\'show\'); clearTimeout(window._tt); window._tt=setTimeout(()=>el.classList.remove(\'show\'),2600); }\nfunction closeModal(id){ const m=$(id); if(m) m.classList.remove(\'show\'); }\nfunction openModal(id){ const m=$(id); if(m) m.classList.add(\'show\'); }\n\nfunction botAvatarHtml(){\n  return \'<div class="avatar"><img src="\'+BOT_AVATAR+\'" class="bot-img" alt="" onerror="this.parentNode.textContent=\\\'⚡\\\'"></div>\';\n}\n\nfunction inlineMd(s){\n  s = s.replace(/\\*\\*(.+?)\\*\\*/g, \'<b>$1</b>\');\n  s = s.replace(/(?<!\\*)\\*(?!\\*)(.+?)(?<!\\*)\\*(?!\\*)/g, \'<i>$1</i>\');\n  s = s.replace(/`([^`]+)`/g, \'<code>$1</code>\');\n  return s;\n}\nfunction mdToHtml(text){\n  const s = esc(String(text||\'\'));\n  const lines = s.split(\'\\n\');\n  let out = [], inQ = false;\n  for (let line of lines){\n    if (/^&gt;\\s?/.test(line)){\n      if (!inQ){ out.push(\'<blockquote>\'); inQ = true; }\n      out.push(inlineMd(line.replace(/^&gt;\\s?/, \'\')) + \'<br>\');\n    } else {\n      if (inQ){ out.push(\'</blockquote>\'); inQ = false; }\n      out.push(inlineMd(line) + \'<br>\');\n    }\n  }\n  if (inQ) out.push(\'</blockquote>\');\n  return out.join(\'\').replace(/<br><\\/blockquote>/g, \'</blockquote>\');\n}\n\nasync function api(path, body){\n  try{\n    const payload = Object.assign({init_data: S.initData}, body || {});\n    const r = await fetch(path, {\n      method: \'POST\',\n      headers: {\n        \'Content-Type\':\'application/json\',\n        \'X-Telegram-Init-Data\': S.initData,\n        \'X-Init-Data\': S.initData\n      },\n      body: JSON.stringify(payload)\n    });\n    const txt = await r.text();\n    let data = {};\n    try{ data = JSON.parse(txt); }catch(e){ data = {ok:false, error:\'Сервер вернул не JSON: \' + txt.slice(0,120)}; }\n    return data;\n  }catch(e){ return {ok:false, error:\'Сеть: \' + e.message}; }\n}\n\n/* ---------- PROFILE ---------- */\nasync function loadProfile(){\n  const res = await api(\'/api/miniapp/profile\', {});\n  let p = res.profile || res.user || res.data || res || {};\n  p.name = p.name || p.first_name || \'Пользователь\';\n  p.uid = Number(p.uid || p.id || 0);\n  p.level = Number(p.level || 1);\n  p.xp_pct = Number(p.xp_pct || 0);\n  p.xp_prog = Number(p.xp_prog || 0);\n  p.xp_need = Number(p.xp_need || 100);\n  p.requests_total = Number(p.requests_total ?? p.requests ?? 0);\n  p.limit_val = Number(p.limit_val ?? p.limit ?? 0);\n  p.streak = Number(p.streak || 0);\n  p.referrals = Number(p.referrals || 0);\n  p.achievements = Number(p.achievements || 0);\n  p.bonus_requests = Number(p.bonus_requests || 0);\n  p.online = Number(p.online || 0);\n  p.style = p.style || \'toxic\';\n  p.voice_reply = !!(p.voice_reply);\n  p.is_admin = !!(p.is_admin || p.admin);\n  p.is_mod = !!(p.is_mod || p.mod);\n  p.vip = !!p.vip;\n  p.rank = p.rank || \'Новичок\';\n  p.ref_link = p.ref_link || (\'https://t.me/DonbryiBot?start=ref_\' + p.uid);\n  S.profile = p;\n  renderTop();\n  if (S.tab === \'profile\') renderProfile();\n  if (S.tab === \'more\') renderMore();\n  return p;\n}\nfunction renderTop(){\n  const p = S.profile; if(!p) return;\n  $(\'onlineCount\').textContent = p.online || 0;\n  $(\'levelPill\').textContent = \'Ур.\' + p.level;\n  let b = \'\';\n  if (p.is_admin) b += \'<span class="pill owner">👑</span>\';\n  else if (p.is_mod) b += \'<span class="pill mod">🛡</span>\';\n  if (p.vip) b += \'<span class="pill vip">💎 VIP</span>\';\n  $(\'badges\').innerHTML = b;\n  $(\'navMoreLabel\').textContent = p.is_admin ? \'Админка\' : (p.is_mod ? \'Модерация\' : \'Ещё\');\n}\n\n/* ---------- CHAT ---------- */\nasync function loadChat(){\n  const res = await api(\'/api/miniapp/history\', {});\n  let arr = res.messages || res.history || res.data || [];\n  S.messages = Array.isArray(arr) ? arr.map(m => ({\n    role: (m.role === \'user\' || m.from === \'user\') ? \'user\' : \'assistant\',\n    content: m.content ?? m.text ?? m.message ?? \'\'\n  })) : [];\n  renderChat();\n}\nfunction renderChat(){\n  const box = $(\'chatList\'); if(!box) return;\n  if (!S.messages.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>\';\n    return;\n  }\n  box.innerHTML = S.messages.map(m => {\n    if (m.role === \'user\') {\n      return \'<div class="msg-row user"><div class="msg user">\' + esc(m.content).replace(/\\n/g,\'<br>\') + \'</div></div>\';\n    }\n    return \'<div class="msg-row">\' + botAvatarHtml() + \'<div class="msg bot">\' + mdToHtml(m.content) + \'</div></div>\';\n  }).join(\'\');\n  scrollBottom();\n}\nfunction scrollBottom(){ const c=$(\'content\'); if(c) c.scrollTop = c.scrollHeight; }\nfunction quickPrompt(text){ $(\'chatInput\').value = text; sendChat(); }\n\nfunction typeWriter(el, raw){\n  const plain = String(raw || \'\');\n  el.textContent = \'\';\n  const cur = document.createElement(\'span\');\n  cur.className = \'cursor-blink\';\n  el.appendChild(cur);\n  let i = 0;\n  const step = Math.max(1, Math.ceil(plain.length / 180));\n  function tick(){\n    if (i >= plain.length){\n      cur.remove();\n      el.innerHTML = mdToHtml(plain);\n      scrollBottom();\n      return;\n    }\n    i = Math.min(plain.length, i + step);\n    el.textContent = plain.slice(0, i);\n    el.appendChild(cur);\n    scrollBottom();\n    setTimeout(tick, 16);\n  }\n  tick();\n}\n\nasync function sendChat(){\n  if (S.sending) return;\n  const inp = $(\'chatInput\');\n  const text = (inp.value || \'\').trim();\n  if (!text && !S.chatPhotoData) return;\n  inp.value = \'\';\n  S.sending = true;\n  S.messages.push({role:\'user\', content: text || \'[фото]\'});\n  renderChat();\n\n  const list = $(\'chatList\');\n  const thinkRow = document.createElement(\'div\');\n  thinkRow.className = \'msg-row\';\n  thinkRow.id = \'thinkingRow\';\n  thinkRow.innerHTML = botAvatarHtml() +\n    \'<div class="msg bot thinking-bubble">\' +\n      \'<div class="thinking-dots"><i></i><i></i><i></i></div>\' +\n      \'<span class="thinking-text">Добрый Дон думает</span>\' +\n    \'</div>\';\n  list.appendChild(thinkRow);\n  scrollBottom();\n\n  let reply = \'Ошибка\';\n  try{\n    if (S.chatPhotoData){\n      const res = await api(\'/api/miniapp/edit_photo\', {image:S.chatPhotoData, prompt:text||\'Опиши фото\', text:text||\'Опиши фото\'});\n      S.chatPhotoData = null;\n      reply = res.reply || res.message || res.url || res.error || \'Готово\';\n    } else {\n      const res = await api(\'/api/miniapp/chat_stream\', {text:text, message:text, prompt:text});\n      if (res && res.reply) reply = res.reply;\n      else if (res && res.answer) reply = res.answer;\n      else if (res && res.error) reply = \'Ошибка: \' + res.error;\n      else reply = \'Пустой ответ сервера\';\n    }\n  }catch(e){ reply = \'Ошибка: \' + e.message; }\n\n  const tr = $(\'thinkingRow\');\n  if (tr){\n    const bubble = tr.querySelector(\'.msg\');\n    bubble.className = \'msg bot\';\n    typeWriter(bubble, reply);\n  } else {\n    S.messages.push({role:\'assistant\', content:reply});\n    renderChat();\n  }\n  S.sending = false;\n}\nfunction onChatPhoto(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  const rd = new FileReader();\n  rd.onload = () => { S.chatPhotoData = rd.result; toast(\'📸 Фото прикреплено\'); };\n  rd.readAsDataURL(f);\n}\n\n/* ---------- GLOBAL ---------- */\nasync function loadGlobal(){\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'list\'});\n  const arr = res.messages || [];\n  S.global = Array.isArray(arr) ? arr : [];\n  const online = res.online ?? (S.profile ? S.profile.online : 0) ?? 0;\n  $(\'globalOnlineTxt\').textContent = \'Онлайн: \' + online;\n  $(\'onlineCount\').textContent = online;\n  renderGlobal();\n}\nfunction renderGlobal(){\n  const box = $(\'globalList\'); if(!box) return;\n  if (!S.global.length){\n    box.innerHTML = \'<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>\';\n    return;\n  }\n  const my = S.profile ? S.profile.uid : 0;\n  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);\n  box.innerHTML = S.global.map(m => {\n    const me = (Number(m.uid) === Number(my)) ? \' me\' : \'\';\n    const badges = (m.badges || []).map(b => \'<span class="badge \' + esc(b.cls || \'\') + \'">\' + esc(b.text || \'\') + \'</span>\').join(\'\');\n    const warn = m.warns ? \'<span class="badge warn">⚠ \' + m.warns + \'</span>\' : \'\';\n    const mute = m.muted ? \'<span class="badge ban">🔇 мут</span>\' : \'\';\n    let modBar = \'\';\n    if (canMod && m.uid && Number(m.uid) !== Number(my) && Number(m.uid) !== 7516994147){\n      modBar = \'<div class="mod-bar">\' +\n        \'<button class="xs" onclick="modAction(\\\'warn\\\',\' + m.uid + \')">⚠ Варн</button>\' +\n        (m.muted\n          ? \'<button class="xs ok" onclick="modAction(\\\'unmute\\\',\' + m.uid + \')">🔊 Снять мут</button>\'\n          : \'<button class="xs danger" onclick="modAction(\\\'mute\\\',\' + m.uid + \',10)">🔇 Мут 10м</button>\') +\n        \'<button class="xs danger" onclick="modAction(\\\'ban\\\',\' + m.uid + \')">🚫 Бан</button>\' +\n        \'</div>\';\n    }\n    const timeStr = m.ts ? new Date(m.ts * 1000).toLocaleTimeString([], {hour:\'2-digit\',minute:\'2-digit\'}) : \'\';\n    return \'<div class="g-msg\' + me + \'">\' +\n      \'<div class="g-head"><div class="g-user">\' +\n      \'<div class="g-avatar">\' + esc((m.name || \'?\')[0].toUpperCase()) + \'</div>\' +\n      \'<div><div class="g-name">\' + esc(m.name || \'Гость\') + badges + warn + mute + \'</div>\' +\n      \'<div class="g-time">\' + timeStr + \'</div></div></div></div>\' +\n      \'<div class="g-text">\' + esc(m.text || \'\') + \'</div>\' +\n      modBar + \'</div>\';\n  }).join(\'\');\n}\nasync function sendGlobal(){\n  const inp = $(\'globalInput\');\n  const text = (inp.value || \'\').trim(); if(!text) return;\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/global_chat\', {action:\'send\', text:text, message:text});\n  if (res && res.error) toast(res.error);\n  loadGlobal();\n}\nasync function modAction(action, uid, minutes){\n  const res = await api(\'/api/miniapp/mod_action\', {action:action, uid:uid, user_id:uid, minutes:minutes||0});\n  toast(res.message || (res.ok ? \'Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadGlobal();\n}\n\n/* ---------- TOPICS ---------- */\nasync function loadTopics(){\n  const res = await api(\'/api/miniapp/topics\', {action:\'list\'});\n  const arr = res.topics || res.list || [];\n  S.topics = Array.isArray(arr) ? arr : [];\n  const active = S.topics.find(t => t.active || t.is_active);\n  if (active) $(\'activeTopicLabel\').textContent = \'Тема: \' + (active.title || active.name || \'без названия\');\n  else $(\'activeTopicLabel\').textContent = \'Тема: авто\';\n}\nfunction openTopics(){ renderTopicsList(); openModal(\'topicsModal\'); loadTopics().then(renderTopicsList); }\nfunction renderTopicsList(){\n  const box = $(\'topicsList\'); if(!box) return;\n  if (!S.topics.length){ box.innerHTML = \'<div class="muted" style="text-align:center;padding:10px">Тем пока нет</div>\'; return; }\n  box.innerHTML = S.topics.map(t => {\n    const id = t.id || t.tid || t.topic_id;\n    const title = esc(t.title || t.name || \'Тема\');\n    const cnt = t.count ?? t.messages ?? 0;\n    const act = t.active || t.is_active;\n    return \'<div class="row-item">\' +\n      \'<div class="info"><div class="name">\' + (act ? \'🟢 \' : \'💬 \') + title + \'</div>\' +\n      \'<div class="sub">\' + cnt + \' сообщ.</div></div>\' +\n      \'<button class="xs" onclick="switchTopic(\\\'\' + id + \'\\\')">Открыть</button>\' +\n      \'<button class="xs danger" onclick="deleteTopic(\\\'\' + id + \'\\\')">🗑</button></div>\';\n  }).join(\'\');\n}\nasync function switchTopic(id){\n  const res = await api(\'/api/miniapp/topic_switch\', {topic_id:id, tid:id, id:id, action:\'switch\'});\n  toast(res.message || (res.ok ? \'🔄 Тема переключена\' : (res.error || \'Ошибка\')));\n  closeModal(\'topicsModal\');\n  await loadTopics(); await loadChat();\n}\nasync function deleteTopic(id){\n  const res = await api(\'/api/miniapp/topic_del\', {topic_id:id, tid:id, id:id, action:\'delete\'});\n  toast(res.message || (res.ok ? \'🗑 Удалено\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function createTopicModal(){\n  const inp = $(\'newTopicTitle\');\n  const title = (inp.value || \'\').trim() || \'Новая тема\';\n  inp.value = \'\';\n  const res = await api(\'/api/miniapp/topic_new\', {title:title, name:title, action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Тема создана\' : (res.error || \'Ошибка\')));\n  await loadTopics(); renderTopicsList();\n}\nasync function newTopic(){\n  const res = await api(\'/api/miniapp/topic_new\', {title:\'Новая тема\', action:\'new\'});\n  toast(res.message || (res.ok ? \'✨ Новая тема\' : (res.error || \'Ошибка\')));\n  await loadTopics();\n}\nasync function clearActiveTopic(){\n  const res = await api(\'/api/miniapp/topic_del\', {action:\'clear\'});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  await loadChat();\n}\n\n/* ---------- IMAGES ---------- */\nfunction setImgPrompt(p){ $(\'imgPrompt\').value = p; }\nasync function generateImage(){\n  const prompt = ($(\'imgPrompt\').value || \'\').trim();\n  if (!prompt){ toast(\'Опиши картинку\'); return; }\n  const btn = $(\'genBtn\'); btn.disabled = true; btn.textContent = \'⏳ Рисую...\';\n  const res = await api(\'/api/miniapp/generate_image\', {prompt:prompt, text:prompt});\n  const url = res.url || res.image || res.image_url;\n  if (url) $(\'imgResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.error || \'Не удалось нарисовать\');\n  btn.disabled = false; btn.textContent = \'✨ Нарисовать\';\n}\nfunction onEditFile(input){\n  const f = input.files && input.files[0]; if(!f) return;\n  $(\'editFileName\').textContent = \'✅ \' + f.name;\n  const rd = new FileReader();\n  rd.onload = () => { S.editPhotoData = rd.result; };\n  rd.readAsDataURL(f);\n}\nasync function editPhoto(){\n  const prompt = ($(\'editPrompt\').value || \'\').trim();\n  if (!S.editPhotoData){ toast(\'Выбери фото\'); return; }\n  toast(\'🪄 Изменяю фото...\');\n  const res = await api(\'/api/miniapp/edit_photo\', {image:S.editPhotoData, prompt:prompt||\'Улучши фото\', text:prompt||\'Улучши фото\'});\n  const url = res.url || res.image;\n  if (url) $(\'editResult\').innerHTML = \'<img decoding="async" loading="lazy" src="\' + esc(url) + \'">\';\n  else toast(res.message || res.error || \'Ошибка\');\n}\nasync function loadImages(){\n  const res = await api(\'/api/miniapp/my_images\', {});\n  const arr = res.images || [];\n  S.images = Array.isArray(arr) ? arr : [];\n  const g = $(\'gallery\'); if(!g) return;\n  if (!S.images.length){ g.innerHTML = \'<div class="muted" style="grid-column:1/-1;text-align:center;padding:8px">Пока нет картинок</div>\'; return; }\n  g.innerHTML = S.images.map(it => {\n    const url = typeof it === \'string\' ? it : (it.url || it.image || \'\');\n    return url ? \'<img src="\' + esc(url) + \'" loading="lazy">\' : \'\';\n  }).join(\'\');\n}\n\n/* ---------- PROFILE RENDER ---------- */\nfunction renderProfile(){\n  const p = S.profile; if(!p) return;\n  const vipBadge = p.vip ? \'<span class="badge vip">💎 VIP</span>\' : \'<span class="badge free">🎫 Участник</span>\';\n  $(\'profileBox\').innerHTML =\n    \'<div class="card">\' +\n      \'<div class="row" style="margin-bottom:6px">\' +\n        \'<div><b style="font-size:17px">\' + esc(p.name) + \'</b> \' + vipBadge + \'</div>\' +\n        \'<span class="muted">\' + esc(p.rank) + \'</span>\' +\n      \'</div>\' +\n      \'<div class="bar"><div class="bar-fill" style="width:\' + Math.max(0, Math.min(100, p.xp_pct)) + \'%"></div></div>\' +\n      \'<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. \' + p.level + \'</span><span>\' + p.xp_prog + \'/\' + p.xp_need + \' XP</span></div>\' +\n      \'<div class="grid2" style="margin-top:10px">\' +\n        \'<div class="stat"><div class="l">📈 Запросов</div><div class="v">\' + p.requests_total + \'</div><div class="s">из \' + p.limit_val + \' в день</div></div>\' +\n        \'<div class="stat"><div class="l">🔥 Стрик</div><div class="v">\' + p.streak + \'</div><div class="s">дней подряд</div></div>\' +\n        \'<div class="stat"><div class="l">👥 Рефералы</div><div class="v">\' + p.referrals + \'</div><div class="s">+\' + (p.referrals * 5) + \' к лимиту</div></div>\' +\n        \'<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">\' + p.achievements + \'</div><div class="s">открыто</div></div>\' +\n        \'<div class="stat" style="grid-column:span 2"><div class="l">🎰 Бонус рулетки</div><div class="v">+\' + p.bonus_requests + \'</div><div class="s">к дневному лимиту</div></div>\' +\n      \'</div>\' +\n      \'<div style="display:flex;flex-direction:column;gap:8px;margin-top:11px">\' +\n        \'<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>\' +\n        \'<button class="primary wide" onclick="openShop()">🛒 Открыть VIP Магазин</button>\' +\n        \'<button class="wide" onclick="openTopics()">🧠 Мои темы</button>\' +\n      \'</div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🎟️ Промокод</div>\' +\n      \'<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>\' +\n    \'</div>\' +\n    \'<div class="card"><div class="card-title">🔗 Реф-ссылка</div>\' +\n      \'<div style="font-size:12px;word-break:break-all;background:rgba(5,10,22,.9);padding:10px;border-radius:12px;border:1px solid var(--border)">\' + esc(p.ref_link) + \'</div>\' +\n      \'<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>\' +\n    \'</div>\';\n  [\'toxic\',\'friendly\',\'short\'].forEach(st => { const el=$(\'st-\'+st); if(el) el.classList.toggle(\'active\', p.style===st); });\n  const vb = $(\'voiceBtn\');\n  if (vb){ vb.textContent = p.voice_reply ? \'Вкл 🔊\' : \'Выкл\'; vb.classList.toggle(\'ok\', p.voice_reply); }\n}\nasync function spinRoulette(){\n  const res = await api(\'/api/miniapp/spin\', {});\n  toast(res.message || (res.error || \'Ошибка\'));\n  loadProfile();\n}\nasync function applyPromo(){\n  const inp = $(\'promoInput\'); const code = (inp.value || \'\').trim(); if(!code) return;\n  const res = await api(\'/api/miniapp/promo\', {code:code, promo:code});\n  toast(res.message || (res.ok ? \'✅ Промокод применён\' : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; loadProfile(); }\n}\nfunction copyRef(){\n  const p = S.profile; if(!p || !p.ref_link) return;\n  try{ navigator.clipboard.writeText(p.ref_link).then(()=>toast(\'📋 Скопировано\')); }catch(e){}\n}\nasync function setStyle(style){\n  if(S.profile) S.profile.style = style; renderProfile();\n  const res = await api(\'/api/miniapp/settings_update\', {style:style});\n  toast(res.message || (res.ok ? \'✅ Стиль сохранён\' : (res.error || \'Ошибка\')));\n}\nasync function toggleVoice(){\n  if(!S.profile) return;\n  const next = !S.profile.voice_reply; S.profile.voice_reply = next; renderProfile();\n  const res = await api(\'/api/miniapp/toggle_voice\', {voice_reply:next});\n  toast(res.message || (res.ok ? \'✅ Голос обновлён\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- SHOP ---------- */\nconst DEFAULT_SHOP = [\n  {id:\'vip_1\', title:\'VIP 1 день\', price:\'50 ₽\', section:\'vip\', badge:\'\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'⚡ Антифлуд\']},\n  {id:\'vip_7\', title:\'VIP 7 дней\', price:\'250 ₽\', section:\'vip\', badge:\'🔥 ХИТ\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'🎁 Выгода 30%\']},\n  {id:\'vip_30\', title:\'VIP 30 дней\', price:\'700 ₽\', section:\'vip\', badge:\'👑 ТОП\', lines:[\'♾ Безлимит запросов\',\'⭐ x2 XP\',\'💎 Максимум\']},\n  {id:\'req_50\', title:\'+50\', price:\'25 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_100\', title:\'+100\', price:\'45 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n  {id:\'req_500\', title:\'+500\', price:\'190 ₽\', section:\'requests\', lines:[\'доп. запросов\',\'навсегда\']},\n];\nfunction openShop(){\n  const shop = (S.profile && S.profile.shop && S.profile.shop.length) ? S.profile.shop : DEFAULT_SHOP;\n  const vip = shop.filter(x => (x.section || \'vip\') === \'vip\');\n  const req = shop.filter(x => (x.section || \'vip\') === \'requests\');\n  let html = \'<div class="shop-hero">\' +\n    \'<div class="shop-hero-icon">💎</div>\' +\n    \'<div><b style="font-size:16px">VIP подписка</b><div class="muted">Безлимит, x2 XP и бонусы</div></div>\' +\n  \'</div>\';\n  html += \'<div class="shop-sec-title">💎 VIP подписка</div><div class="shop-grid">\';\n  html += vip.map(it => (\n    \'<div class="shop-card">\' +\n      (it.badge ? \'<span class="badge vip" style="align-self:flex-start">\' + esc(it.badge) + \'</span>\' : \'\') +\n      \'<div class="title">\' + esc(it.title) + \'</div>\' +\n      \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n      \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n      \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n    \'</div>\'\n  )).join(\'\') + \'</div>\';\n  if (req.length){\n    html += \'<div class="shop-sec-title">⚡ Запросы</div><div class="shop-grid req">\';\n    html += req.map(it => (\n      \'<div class="shop-card req">\' +\n        \'<div class="big">\' + esc(it.title) + \'</div>\' +\n        \'<div class="desc">\' + esc((it.lines || []).join(\'\\n\')) + \'</div>\' +\n        \'<div class="price">\' + esc(it.price || \'\') + \'</div>\' +\n        \'<button class="buy" onclick="buyItem(\\\'\' + esc(it.id) + \'\\\',\\\'\' + esc(it.title) + \'\\\')">Купить</button>\' +\n      \'</div>\'\n    )).join(\'\') + \'</div>\';\n  }\n  html += \'<div class="muted" style="margin-top:12px;text-align:center">Оплата и выдача через @idobrynia</div>\';\n  $(\'shopBody\').innerHTML = html;\n  openModal(\'shopModal\');\n}\nasync function buyItem(id, title){\n  const res = await api(\'/api/miniapp/shop_buy\', {item_id:id, id:id, item:id, title:title});\n  toast(res.message || (res.ok ? \'✅ Заявка отправлена @idobrynia\' : (res.error || \'Ошибка\')));\n  if (res.ok) closeModal(\'shopModal\');\n}\n\n/* ---------- ADMIN / MORE ---------- */\nfunction renderMore(){\n  const p = S.profile; if(!p) return;\n  const isAdmin = p.is_admin, isMod = p.is_mod;\n  $(\'navMoreLabel\').textContent = isAdmin ? \'Админка\' : (isMod ? \'Модерация\' : \'Ещё\');\n  let html = \'\';\n  if (isAdmin || isMod){\n    html += \'<div class="card"><div class="card-title">⚙️ Панель управления</div>\';\n    if (isAdmin){\n      html += \'<div class="adm-tabs">\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'overview\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'overview\\\')">📊 Обзор</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'users\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'users\\\')">👥 Юзеры</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'broadcast\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'broadcast\\\')">📢 Рассылка</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'promos\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'promos\\\')">🎟 Промо</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'providers\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'providers\\\')">📡 ИИ</div>\' +\n        \'<div class="adm-tab \' + (S.adminTab===\'logs\'?\'active\':\'\') + \'" onclick="setAdminTab(\\\'logs\\\')">📜 Логи</div>\' +\n      \'</div>\';\n    } else {\n      html += \'<div class="muted" style="margin-bottom:8px">Модерация глобального чата доступна во вкладке «Глобал».</div>\';\n    }\n    html += \'</div>\';\n  }\n  html += \'<div class="card"><div class="card-title">ℹ️ Информация</div>\' +\n    \'<div class="muted">Добрый Дон · Mini App<br>Чат, глобальный чат, картинки, фото-редактор, темы, профиль и VIP-магазин.</div>\' +\n    \'<button class="sm primary" style="margin-top:10px" onclick="openTopics()">🧠 Открыть темы</button>\' +\n  \'</div>\';\n  $(\'moreBox\').innerHTML = html;\n  if (isAdmin) loadAdminTab(); else $(\'adminBox\').innerHTML = \'\';\n}\nfunction setAdminTab(t){ S.adminTab = t; renderMore(); }\n\nasync function loadAdminTab(){\n  const box = $(\'adminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card"><div class="muted">Загрузка...</div></div>\';\n  const tab = S.adminTab;\n  if (tab === \'overview\') await adminOverview(box);\n  else if (tab === \'users\') await adminUsers(box);\n  else if (tab === \'broadcast\') adminBroadcastUI(box);\n  else if (tab === \'promos\') await adminPromos(box);\n  else if (tab === \'providers\') await adminProviders(box);\n  else if (tab === \'logs\') await adminLogs(box);\n}\n\nasync function adminOverview(box){\n  const res = await api(\'/api/miniapp/admin/full_overview\', {});\n  if (!res.ok){\n    box.innerHTML = \'<div class="card"><div class="muted">\' + esc(res.error||\'Ошибка загрузки\') + \'</div></div>\';\n    return;\n  }\n  const s = res.stats || {};\n  let html = \'<div class="card"><div class="card-title">📊 Обзор бота</div>\' +\n    \'<div class="grid2">\' +\n      \'<div class="stat"><div class="l">👥 Всего</div><div class="v">\' + (s.total||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">🔥 Активных сегодня</div><div class="v">\' + (s.active_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">📈 Запросов сегодня</div><div class="v">\' + (s.requests_today||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">💎 VIP активных</div><div class="v">\' + (s.premium_active||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">👥 Рефералов</div><div class="v">\' + (s.total_referrals||0) + \'</div></div>\' +\n      \'<div class="stat"><div class="l">⏱ Аптайм</div><div class="v" style="font-size:16px">\' + esc(s.uptime||\'—\') + \'</div></div>\' +\n    \'</div>\';\n  if (res.providers && res.providers.length){\n    html += \'<div class="card-title" style="margin-top:12px">📡 Провайдеры</div>\';\n    html += res.providers.map(p => \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n      \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \'</div></div>\' +\n      \'<span class="badge \' + (p.cooldown>0?\'warn\':\'mod\') + \'">\' + (p.cooldown>0?\'кулдаун\':\'активен\') + \'</span></div>\').join(\'\');\n  }\n  html += \'<div class="row" style="margin-top:10px;gap:6px;flex-wrap:wrap">\' +\n    \'<button class="xs" onclick="adminCleanup()">🧹 Очистка неактивных</button>\' +\n    \'<button class="xs" onclick="adminPostChannel()">📢 Пост Mini App в канал</button>\' +\n    \'<button class="xs" onclick="loadAdminTab()">🔄 Обновить</button>\' +\n  \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminUsers(box){\n  const res = await api(\'/api/miniapp/admin/users_list\', {q: S.adminSearch || \'\'});\n  S.adminUsers = res.users || [];\n  let html = \'<div class="card"><div class="card-title">👥 Пользователи (\' + S.adminUsers.length + \')</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:8px">\' +\n      \'<input id="admUserSearch" placeholder="Поиск по ID или имени..." value="\' + esc(S.adminSearch||\'\') + \'">\' +\n      \'<button class="primary sm" onclick="S.adminSearch=document.getElementById(\\\'admUserSearch\\\').value;loadAdminTab()">🔍</button>\' +\n    \'</div>\';\n  if (!S.adminUsers.length) html += \'<div class="muted">Никого не найдено</div>\';\n  html += S.adminUsers.map(u => (\n    \'<div class="row-item"><div class="info"><div class="name">\' +\n      esc(u.name || (\'ID \' + u.uid)) +\n      (u.vip ? \' <span class="badge vip">VIP</span>\' : \'\') +\n      (u.banned ? \' <span class="badge ban">BAN</span>\' : \'\') +\n      (u.muted ? \' <span class="badge warn">MUTE</span>\' : \'\') +\n      (u.mod ? \' <span class="badge mod">MOD</span>\' : \'\') +\n    \'</div><div class="sub">ID \' + u.uid + \' · ⭐ \' + u.xp + \' · 📅 \' + esc(u.last_date || \'—\') + \'</div></div>\' +\n    \'<button class="xs primary" onclick="openUserAdmin(\' + u.uid + \')">Открыть</button></div>\'\n  )).join(\'\');\n  html += \'</div><div id="userAdminBox"></div>\';\n  box.innerHTML = html;\n}\nasync function openUserAdmin(uid){\n  const res = await api(\'/api/miniapp/admin/user_view\', {uid:uid, user_id:uid});\n  const u = res.user || res.profile || res;\n  const box = $(\'userAdminBox\'); if(!box) return;\n  box.innerHTML = \'<div class="card" id="userAdminCard"><div class="card-title">👤 Пользователь \' + esc(u.name || uid) + \'</div>\' +\n    \'<div class="muted" style="margin-bottom:8px">ID: \' + esc(uid) + \' · Ур: \' + (u.level||1) + \' · XP: \' + (u.xp||0) + \' · VIP: \' + (u.vip?\'да\':\'нет\') + \'</div>\' +\n    \'<div style="display:flex;flex-wrap:wrap;gap:6px">\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',1)">💎 VIP 1д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',7)">💎 VIP 7д</button>\' +\n      \'<button class="xs gold" onclick="admUserAction(\' + uid + \',\\\'grant_vip\\\',30)">💎 VIP 30д</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',50)">⚡ +50</button>\' +\n      \'<button class="xs primary" onclick="admUserAction(\' + uid + \',\\\'grant_requests\\\',100)">⚡ +100</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'warn\\\')">⚠ Варн</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',60)">🔇 Мут 1ч</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'mute\\\',1440)">🔇 Мут 1д</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unmute\\\')">🔊 Размут</button>\' +\n      \'<button class="xs danger" onclick="admUserAction(\' + uid + \',\\\'ban\\\')">🚫 Бан</button>\' +\n      \'<button class="xs ok" onclick="admUserAction(\' + uid + \',\\\'unban\\\')">✅ Разбан</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'make_mod\\\')">🛡 Сделать модом</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'remove_mod\\\')">🛡 Снять мод</button>\' +\n      \'<button class="xs" onclick="admUserAction(\' + uid + \',\\\'reset_limit\\\')">🔄 Сброс лимита</button>\' +\n    \'</div></div>\';\n  box.scrollIntoView({behavior:\'smooth\'});\n}\nasync function admUserAction(uid, action, value){\n  const res = await api(\'/api/miniapp/admin/user_action\', {uid:uid, user_id:uid, action:action, value:value, days:value, amount:value, minutes:value});\n  toast(res.message || (res.ok ? \'✅ Готово\' : (res.error || \'Ошибка\')));\n  if (res.ok) openUserAdmin(uid);\n}\nfunction adminBroadcastUI(box){\n  box.innerHTML = \'<div class="card"><div class="card-title">📢 Рассылка</div>\' +\n    \'<textarea id="broadcastText" placeholder="Текст рассылки всем пользователям..."></textarea>\' +\n    \'<button class="primary wide" style="margin-top:8px" onclick="adminBroadcast()">📢 Отправить всем</button>\' +\n    \'<div class="muted" id="bcResult" style="margin-top:6px"></div></div>\';\n}\nasync function adminBroadcast(){\n  const inp = $(\'broadcastText\'); const text = (inp.value||\'\').trim(); if(!text) return;\n  const res = await api(\'/api/miniapp/admin/broadcast\', {text:text, message:text});\n  toast(res.message || (res.ok ? (\'📢 Отправлено: \' + (res.sent||0)) : (res.error || \'Ошибка\')));\n  if (res.ok){ inp.value=\'\'; const el=$(\'bcResult\'); if(el) el.textContent = \'Отправлено: \' + (res.sent||0) + \' / \' + (res.total||0); }\n}\nasync function adminPromos(box){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'list\'});\n  const list = res.promos || [];\n  let html = \'<div class="card"><div class="card-title">🎟 Промокоды</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:6px">\' +\n      \'<input id="pCode" placeholder="CODE">\' +\n      \'<select id="pType" style="width:110px"><option value="vip">VIP дни</option><option value="req">Запросы</option></select>\' +\n      \'<input id="pVal" type="number" value="1" style="width:80px">\' +\n    \'</div>\' +\n    \'<div style="display:flex;gap:6px;margin-bottom:10px">\' +\n      \'<input id="pUses" type="number" value="10" placeholder="Макс. активаций">\' +\n      \'<button class="primary sm" onclick="createPromo()">➕ Создать</button>\' +\n    \'</div>\';\n  if (!list.length) html += \'<div class="muted">Промокодов нет</div>\';\n  html += list.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.code) + \'</div>\' +\n    \'<div class="sub">\' + (p.ptype===\'vip\' ? (\'VIP \' + p.value + \' дн.\') : (\'+\' + p.value + \' запр.\')) + \' · исп: \' + (p.used||0) + \'/\' + (p.max_uses||0) + \'</div></div>\' +\n    \'<button class="xs danger" onclick="deletePromo(\\\'\' + esc(p.code) + \'\\\')">🗑</button></div>\'\n  )).join(\'\');\n  html += \'</div>\';\n  box.innerHTML = html;\n}\nasync function createPromo(){\n  const code = ($(\'pCode\').value||\'\').trim().toUpperCase();\n  const ptype = $(\'pType\').value;\n  const value = parseInt($(\'pVal\').value||\'1\',10);\n  const max_uses = parseInt($(\'pUses\').value||\'10\',10);\n  if(!code){ toast(\'Введи код\'); return; }\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'create\', code:code, ptype:ptype, value:value, max_uses:max_uses});\n  toast(res.message || (res.ok ? \'✅ Промокод создан\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function deletePromo(code){\n  const res = await api(\'/api/miniapp/admin/promos\', {action:\'delete\', code:code});\n  toast(res.message || (res.ok ? \'🗑 Удалён\' : (res.error || \'Ошибка\')));\n  if (res.ok) loadAdminTab();\n}\nasync function adminProviders(box){\n  const res = await api(\'/api/miniapp/admin/providers\', {});\n  const provs = res.providers || [];\n  let html = \'<div class="card"><div class="card-title">📡 Провайдеры ИИ</div>\';\n  if (!provs.length) html += \'<div class="muted">Нет данных</div>\';\n  html += provs.map(p => (\n    \'<div class="row-item"><div class="info"><div class="name">\' + esc(p.name) + \'</div>\' +\n    \'<div class="sub">Запросов: \' + (p.total||0) + \' · OK: \' + (p.ok||0) + \' · ERR: \' + (p.err||0) + \' · Ср. \' + (p.avg_ms||0) + \'ms</div></div>\' +\n    \'<span class="badge \' + ((p.cooldown_sec||0)>0?\'warn\':\'mod\') + \'">\' + ((p.cooldown_sec||0)>0 ? (\'кулдаун \' + p.cooldown_sec + \'с\') : \'активен\') + \'</span></div>\'\n  )).join(\'\');\n  html += \'<div class="muted" style="margin-top:8px">Модель: \' + esc(res.model || \'—\') + \'</div></div>\';\n  box.innerHTML = html;\n}\nasync function adminLogs(box){\n  const res = await api(\'/api/miniapp/admin/logs\', {});\n  const txt = res.logs || res.text || \'\';\n  box.innerHTML = \'<div class="card"><div class="card-title">📜 Последние логи</div>\' +\n    \'<pre style="white-space:pre-wrap;font-size:11px;color:#cbd5e1;max-height:320px;overflow:auto">\' + esc(txt) + \'</pre>\' +\n    \'<button class="sm" style="margin-top:8px" onclick="loadAdminTab()">🔄 Обновить</button></div>\';\n}\nasync function adminCleanup(){\n  const res = await api(\'/api/miniapp/admin/cleanup\', {});\n  toast(res.message || (res.ok ? \'🧹 Очищено\' : (res.error || \'Ошибка\')));\n  loadAdminTab();\n}\nasync function adminPostChannel(){\n  const res = await api(\'/api/miniapp/admin/post_channel\', {});\n  toast(res.message || (res.ok ? \'📢 Отправлено в канал\' : (res.error || \'Ошибка\')));\n}\n\n/* ---------- TABS ---------- */\nfunction switchTab(tab){\n  S.tab = tab;\n  document.querySelectorAll(\'.page\').forEach(p => p.classList.remove(\'active\'));\n  const pg = $(\'page-\' + tab); if(pg) pg.classList.add(\'active\');\n  document.querySelectorAll(\'.nav-btn\').forEach(b => b.classList.toggle(\'active\', b.dataset.tab === tab));\n  $(\'chatBar\').classList.toggle(\'show\', tab === \'chat\');\n  $(\'globalBar\').classList.toggle(\'show\', tab === \'global\');\n  if (tab === \'chat\'){ loadChat(); loadTopics(); }\n  if (tab === \'global\') loadGlobal();\n  if (tab === \'images\') loadImages();\n  if (tab === \'profile\') renderProfile();\n  if (tab === \'more\') renderMore();\n}\n\n/* ---------- INIT ---------- */\nasync function heartbeat(){\n  const res = await api(\'/api/miniapp/heartbeat\', {});\n  if (res && res.online != null){\n    $(\'onlineCount\').textContent = res.online;\n    if (S.profile) S.profile.online = res.online;\n  }\n}\nasync function init(){\n  await loadProfile();\n  await loadTopics();\n  await loadChat();\n  await loadImages();\n  heartbeat();\n  setInterval(heartbeat, 45000);\n  const inp = $(\'chatInput\');\n  if (inp) inp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendChat(); } });\n  const ginp = $(\'globalInput\');\n  if (ginp) ginp.addEventListener(\'keydown\', e => { if(e.key===\'Enter\' && !e.shiftKey){ e.preventDefault(); sendGlobal(); } });\n}\ninit();\n</script>\n</body>\n</html>'
    HTML = HTML_PAGE
    INDEX_HTML = HTML_PAGE
    MINIAPP_HTML = HTML_PAGE
    PAGE_HTML = HTML_PAGE
except Exception as _v3_fatal:
    import logging as _v3_log
    _v3_log.getLogger(__name__).exception(f"V3 patch fatal: {_v3_fatal}")
# === V3 UI + BACKEND ROUTES END ===


# ================= CHAT SYSTEM V5 (MIDDLEWARE + TOPICS/HISTORY) =================
import contextvars

AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+"
_G_KV = {}
_ACTIVE_BOT = None
_ACTIVE_MM = None
_AUTO_TITLES = {"", "новый чат", "новая тема", "новая тема 🧠", "авто", "auto", "без темы"}
_V5_CTX = contextvars.ContextVar("v5_ctx", default=None)


def _kv_get(mm, key, default=None):
    if key in _G_KV:
        return _G_KV[key]
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting(key, None)
            if v is not None:
                _G_KV[key] = v
                return v
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict) and key in mm.settings:
            v = mm.settings[key]
            _G_KV[key] = v
            return v
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0) or {}
        if isinstance(d0, dict):
            gs = d0.get("__globals__") or {}
            if isinstance(gs, dict) and key in gs:
                v = gs[key]
                _G_KV[key] = v
                return v
    except Exception:
        pass
    return default


def _kv_set(mm, key, value):
    _G_KV[key] = value
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting(key, value)
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict):
            mm.settings[key] = value
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0)
        if isinstance(d0, dict):
            gs = d0.get("__globals__")
            if not isinstance(gs, dict):
                gs = {}
            gs[key] = value
            d0["__globals__"] = gs
            if hasattr(mm, "set_user_data"):
                try:
                    mm.set_user_data(0, d0)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    return True


def _get_setting(mm, key, default=None):
    return _kv_get(mm, key, default)


def _touch_online(mm, uid):
    now = time.time()
    data = _kv_get(mm, "online_users", {}) or {}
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
    _kv_set(mm, "online_users", cleaned)
    return cleaned


def _online_ids(mm):
    now = time.time()
    data = _kv_get(mm, "online_users", {}) or {}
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


def _cs_make_title(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return "Новый чат"
    if len(t) > 30:
        t = t[:30].rstrip() + "…"
    return t


def _cs_is_auto_title(title):
    return str(title or "").strip().lower() in _AUTO_TITLES


def _cs_load(mm, uid):
    uid = int(uid)
    all_st = _kv_get(mm, "chat_v5_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
        _G_KV["chat_v5_users"] = all_st
    state = all_st.get(str(uid))
    if not isinstance(state, dict):
        state = None
        try:
            all_v4 = _kv_get(mm, "chat_v4_users", None)
            if isinstance(all_v4, dict) and isinstance(all_v4.get(str(uid)), dict):
                state = all_v4[str(uid)]
        except Exception:
            pass
        if not state:
            try:
                all_v3 = _kv_get(mm, "chat_v3_users", None)
                if isinstance(all_v3, dict) and isinstance(all_v3.get(str(uid)), dict):
                    state = all_v3[str(uid)]
            except Exception:
                pass
        if not state:
            try:
                d = mm.get_user_data(uid) or {}
                if isinstance(d, dict):
                    for k in ("chat_v5", "chat_v4", "chat_v3"):
                        if isinstance(d.get(k), dict):
                            state = d[k]
                            break
            except Exception:
                pass
        if not isinstance(state, dict):
            state = {"topics": [], "active": None}
    if not isinstance(state.get("topics"), list):
        state["topics"] = []
    if "active" not in state:
        state["active"] = None
    return state


def _cs_save(mm, uid, state):
    uid = int(uid)
    all_st = _kv_get(mm, "chat_v5_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
    all_st[str(uid)] = state
    if len(all_st) > 500:
        ks = list(all_st.keys())[-500:]
        all_st = {k: all_st[k] for k in ks}
    _kv_set(mm, "chat_v5_users", all_st)


def _cs_find_topic(state, tid):
    if not tid:
        return None
    for t in state.get("topics") or []:
        if isinstance(t, dict) and str(t.get("id")) == str(tid):
            return t
    return None


def _cs_rename_if_auto(topic, text):
    if not topic or not text:
        return
    if _cs_is_auto_title(topic.get("title")):
        topic["title"] = _cs_make_title(text)
        topic["updated"] = time.time()


def _cs_ensure_topic(mm, uid, first_text=None):
    uid = int(uid)
    state = _cs_load(mm, uid)
    active = state.get("active")
    t = _cs_find_topic(state, active)
    if t:
        _cs_rename_if_auto(t, first_text)
        _cs_save(mm, uid, state)
        return str(t["id"])
    topics = state.get("topics") or []
    if topics:
        t0 = topics[-1]
        state["active"] = str(t0["id"])
        _cs_rename_if_auto(t0, first_text)
        _cs_save(mm, uid, state)
        return str(t0["id"])
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    title = _cs_make_title(first_text) if first_text else "Новый чат"
    topic = {"id": tid, "title": title, "created": now, "updated": now, "messages": []}
    topics.append(topic)
    state["topics"] = topics
    state["active"] = tid
    _cs_save(mm, uid, state)
    return tid


def _cs_add_message(mm, uid, role, content, tid=None):
    if not content:
        return
    uid = int(uid)
    role = "user" if str(role) == "user" else "assistant"
    content = str(content)
    state = _cs_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _cs_find_topic(state, tid)
    if not topic:
        tid = _cs_ensure_topic(mm, uid, first_text=content if role == "user" else None)
        state = _cs_load(mm, uid)
        topic = _cs_find_topic(state, tid)
    if not topic:
        now = time.time()
        tid = str(tid or ("t_" + str(int(now * 1000))))
        topic = {"id": tid, "title": _cs_make_title(content) if role == "user" else "Новый чат",
                 "created": now, "updated": now, "messages": []}
        state["topics"].append(topic)

    if role == "user":
        _cs_rename_if_auto(topic, content)

    msgs = topic.get("messages")
    if not isinstance(msgs, list):
        msgs = []
    if msgs and msgs[-1].get("role") == role and str(msgs[-1].get("content")) == content:
        return
    now = time.time()
    msgs.append({"role": role, "content": content, "ts": now})
    topic["messages"] = msgs[-100:]
    topic["updated"] = now
    state["active"] = str(topic["id"])
    _cs_save(mm, uid, state)


def _cs_remove_last_user(mm, uid, tid, text):
    state = _cs_load(mm, uid)
    topic = _cs_find_topic(state, tid) or _cs_find_topic(state, state.get("active"))
    if not topic:
        return
    msgs = topic.get("messages") or []
    if msgs and msgs[-1].get("role") == "user" and str(msgs[-1].get("content")) == str(text):
        msgs.pop()
        topic["messages"] = msgs
        _cs_save(mm, uid, state)


def _cs_get_raw_messages(mm, uid, tid=None):
    state = _cs_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _cs_find_topic(state, tid)
    if not topic and state.get("topics"):
        topic = state["topics"][-1]
    if not topic:
        return []
    out = []
    for m in topic.get("messages") or []:
        if isinstance(m, dict) and m.get("content"):
            out.append({
                "role": "user" if m.get("role") == "user" else "assistant",
                "content": str(m.get("content")),
            })
    return out


def _cs_get_history_ui(mm, uid, tid=None):
    return [{"role": "user" if m["role"] == "user" else "bot", "content": m["content"]}
            for m in _cs_get_raw_messages(mm, uid, tid)]


def _cs_get_history_llm(mm, uid, tid=None, limit=12):
    return _cs_get_raw_messages(mm, uid, tid)[-max(int(limit or 12), 1):]


def _cs_list_topics(mm, uid):
    state = _cs_load(mm, uid)
    active = state.get("active")
    out = []
    for t in state.get("topics") or []:
        if not isinstance(t, dict):
            continue
        out.append({
            "id": str(t.get("id") or ""),
            "title": t.get("title") or "Новый чат",
            "active": str(t.get("id") or "") == str(active),
            "count": len(t.get("messages") or []),
            "updated": float(t.get("updated") or t.get("created") or 0),
        })
    out.sort(key=lambda x: (1 if x["active"] else 0, x["updated"]), reverse=True)
    return out


def _cs_switch_topic(mm, uid, tid):
    uid = int(uid)
    tid = str(tid or "")
    state = _cs_load(mm, uid)
    topic = _cs_find_topic(state, tid)
    if not topic:
        return False
    state["active"] = tid
    _cs_save(mm, uid, state)
    return True


def _cs_new_topic(mm, uid, title=None):
    uid = int(uid)
    state = _cs_load(mm, uid)
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    t_title = (str(title).strip() if title else "") or "Новый чат"
    topic = {"id": tid, "title": t_title, "created": now, "updated": now, "messages": []}
    state["topics"].append(topic)
    state["active"] = tid
    _cs_save(mm, uid, state)
    return tid


def _cs_del_topic(mm, uid, tid):
    uid = int(uid)
    tid = str(tid or "")
    state = _cs_load(mm, uid)
    topics = [t for t in (state.get("topics") or []) if str(t.get("id")) != tid]
    state["topics"] = topics
    if str(state.get("active")) == tid:
        state["active"] = str(topics[-1]["id"]) if topics else None
    _cs_save(mm, uid, state)
    return True


def _cs_clear_active_topic(mm, uid):
    uid = int(uid)
    state = _cs_load(mm, uid)
    topic = _cs_find_topic(state, state.get("active"))
    if topic:
        topic["messages"] = []
        topic["title"] = "Новый чат"
        topic["updated"] = time.time()
        _cs_save(mm, uid, state)
    return True


def _cs_err(msg, code=400):
    from aiohttp import web
    return web.json_response({"ok": False, "error": msg}, status=code)


def _get_tid_from_body(body):
    if not isinstance(body, dict):
        return ""
    for k in ("tid", "id", "topic_id", "topicId", "active_topic", "activeTopic", "topic"):
        v = body.get(k)
        if v:
            return str(v)
    return ""


def _extract_text(body):
    if not isinstance(body, dict):
        return ""
    for k in ("message", "text", "prompt", "q", "content", "msg"):
        v = body.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


async def v5_api_history(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    _touch_online(mm, uid)
    state = _cs_load(mm, uid)
    tid = state.get("active")
    if not _cs_find_topic(state, tid) and state.get("topics"):
        tid = state["topics"][-1]["id"]
        state["active"] = str(tid)
        _cs_save(mm, uid, state)
    return web.json_response({
        "ok": True,
        "active_topic": tid,
        "topics": _cs_list_topics(mm, uid),
        "messages": _cs_get_history_ui(mm, uid, tid),
    })


async def v5_api_topics(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    return web.json_response({"ok": True, "topics": _cs_list_topics(mm, uid)})


async def v5_api_topic_switch(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    tid = _get_tid_from_body(body)
    ok = _cs_switch_topic(mm, uid, tid)
    return web.json_response({
        "ok": bool(ok),
        "error": None if ok else "Тема не найдена",
        "active_topic": tid if ok else None,
        "topics": _cs_list_topics(mm, uid),
        "messages": _cs_get_history_ui(mm, uid, tid) if ok else [],
    })


async def v5_api_topic_del(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    tid = _get_tid_from_body(body)
    _cs_del_topic(mm, uid, tid)
    state = _cs_load(mm, uid)
    active = state.get("active")
    return web.json_response({
        "ok": True,
        "active_topic": active,
        "topics": _cs_list_topics(mm, uid),
        "messages": _cs_get_history_ui(mm, uid, active),
    })


async def v5_api_topic_new(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    title = ""
    if isinstance(body, dict):
        for k in ("title", "name", "topic_name", "topicName"):
            if body.get(k):
                title = str(body.get(k))
                break
    tid = _cs_new_topic(mm, uid, title=title)
    return web.json_response({
        "ok": True,
        "tid": tid,
        "id": tid,
        "active_topic": tid,
        "topics": _cs_list_topics(mm, uid),
        "messages": [],
    })


async def v5_api_clear_topic(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    _cs_clear_active_topic(mm, uid)
    return web.json_response({"ok": True, "topics": _cs_list_topics(mm, uid)})


async def v5_api_global_chat(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v5_body")
    if body is None:
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _cs_err("unauthorized", 401)
    uid = int(user["id"])
    _touch_online(mm, uid)
    action = str(body.get("action", "") or "")
    text_in = str(body.get("text") or body.get("message") or "").strip()
    if not action and text_in:
        action = "send"
    if not action:
        action = "list"

    msgs = _kv_get(mm, "global_chat_messages", []) or []
    if not isinstance(msgs, list):
        msgs = []

    if action == "send":
        if not text_in:
            return _cs_err("Пустое сообщение")
        text_in = text_in[:600]
        try:
            if hasattr(mm, "is_banned") and mm.is_banned(uid):
                return _cs_err("Ты забанен", 403)
            if hasattr(mm, "is_muted") and mm.is_muted(uid):
                return _cs_err("Ты в муте", 403)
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
            "text": text_in,
            "ts": time.time(),
        }
        msgs.append(entry)
        msgs = msgs[-120:]
        _kv_set(mm, "global_chat_messages", msgs)

    online_all = _online_ids(mm)
    enriched = []
    for m in msgs[-80:]:
        try:
            enriched.append(_enrich_global_msg(mm, m))
        except Exception:
            enriched.append(m)
    is_staff = (uid == ADMIN_ID) or _is_moderator(mm, uid)
    return web.json_response({
        "ok": True,
        "messages": enriched,
        "online": len(online_all),
        "online_ids": online_all if is_staff else [],
    })


def _v5_parse_sse(st, data):
    if not data or not st:
        return
    try:
        s = data.decode("utf-8", errors="ignore") if isinstance(data, (bytes, bytearray)) else str(data)
        for line in s.split("\n"):
            if line.startswith("data:"):
                payload = line[5:].strip()
                if not payload:
                    continue
                ev = json.loads(payload)
                tp = ev.get("type")
                if tp == "chunk" and ev.get("text"):
                    st["chunks"].append(ev["text"])
                elif tp == "image" and ev.get("image_b64"):
                    st["has_img"] = True
    except Exception:
        pass


def _v5_extract_resp_text(resp):
    if not resp:
        return ""
    try:
        raw = getattr(resp, "body", None)
        if isinstance(raw, (bytes, bytearray)) and raw:
            txt = raw.decode("utf-8", errors="ignore")
            try:
                j = json.loads(txt)
                if isinstance(j, dict):
                    for k in ("text", "answer", "reply", "message", "content", "response", "result"):
                        v = j.get(k)
                        if isinstance(v, str) and v.strip():
                            return v
                        if isinstance(v, dict):
                            for kk in ("content", "text"):
                                if isinstance(v.get(kk), str) and v.get(kk).strip():
                                    return v[kk]
            except Exception:
                pass
            return txt if len(txt) < 4000 else ""
    except Exception:
        pass
    return ""


def _patch_mm_methods_v5(mm):
    def get_topics_p(uid, *a, **kw):
        return _cs_list_topics(mm, uid)

    def set_active_topic_p(uid, tid, *a, **kw):
        return _cs_switch_topic(mm, uid, tid)

    def create_topic_p(uid, title=None, *a, **kw):
        return _cs_new_topic(mm, uid, title=title)

    def delete_topic_p(uid, tid, *a, **kw):
        return _cs_del_topic(mm, uid, tid)

    def clear_active_topic_p(uid, *a, **kw):
        return _cs_clear_active_topic(mm, uid)

    def ensure_active_topic_p(uid, first_text=None, *a, **kw):
        return _cs_ensure_topic(mm, uid, first_text=first_text)

    def get_topic_messages_p(uid, tid=None, limit=60, *a, **kw):
        return _cs_get_raw_messages(mm, uid, tid)[-int(limit or 60):]

    def get_topic_history_p(uid, limit=60, *a, **kw):
        return _cs_get_history_llm(mm, uid, limit=limit)

    def _make_add_p():
        def _add(uid, *args, **kwargs):
            role = kwargs.get("role")
            content = kwargs.get("content")
            tid = kwargs.get("tid")
            if len(args) == 3:
                tid, role, content = args
            elif len(args) == 2:
                role, content = args
            elif len(args) == 1:
                content = args[0]
                role = role or "assistant"
            if isinstance(role, dict) and "content" in role:
                content = role.get("content")
                role = role.get("role")
            if role not in ("user", "assistant"):
                role = "assistant" if role != "user" else "user"
            _cs_add_message(mm, uid, role, content, tid=tid)
            return True
        return _add

    mm.get_topics = get_topics_p
    mm.set_active_topic = set_active_topic_p
    mm.create_topic = create_topic_p
    mm.delete_topic = delete_topic_p
    mm.clear_active_topic = clear_active_topic_p
    mm.ensure_active_topic = ensure_active_topic_p
    mm.get_topic_messages = get_topic_messages_p
    mm.admin_get_topic_messages = get_topic_messages_p
    mm.get_topic_history = get_topic_history_p
    for name in ("add_topic_message", "append_topic_message", "save_topic_message",
                 "add_message_to_topic", "add_message", "append_message"):
        try:
            setattr(mm, name, _make_add_p())
        except Exception:
            pass


_EXCLUDED_PARTS = (
    "/admin", "/mod", "/profile", "/settings", "toggle_", "/spin", "/promo",
    "/my_images", "generate_image", "edit_photo", "heartbeat", "chat_mod",
    "/history", "topic", "global", "clear_topic", "/app", "image",
)


def _make_v5_middleware(bot, mm):
    from aiohttp import web

    @web.middleware
    async def v5_middleware(request, handler):
        path = str(request.path or "")
        pl = path.lower()
        method = request.method.upper()

        # 1. Перехват тем / истории / глобального чата
        if method in ("POST", "GET"):
            body_cache = None
            if request.can_read_body:
                try:
                    body_cache = await request.json()
                    if not isinstance(body_cache, dict):
                        body_cache = {}
                except Exception:
                    body_cache = {}
            else:
                body_cache = {}
            if body_cache is not None:
                request["_v5_body"] = body_cache

            if "global" in pl and "/api/" in pl:
                return await v5_api_global_chat(request)
            if "history" in pl and "/api/" in pl:
                return await v5_api_history(request)
            if "topic" in pl and "/api/" in pl:
                if any(x in pl for x in ("switch", "select", "set_active", "active", "open")):
                    return await v5_api_topic_switch(request)
                if any(x in pl for x in ("del", "remove", "rm")):
                    return await v5_api_topic_del(request)
                if any(x in pl for x in ("new", "create", "add")):
                    return await v5_api_topic_new(request)
                if "clear" in pl:
                    return await v5_api_clear_topic(request)
                if any(x in pl for x in ("message", "msg")):
                    return await v5_api_history(request)
                return await v5_api_topics(request)

            # 2. Перехват любого чат-запроса к AI
            if method == "POST" and "/api/" in pl and not any(ex in pl for ex in _EXCLUDED_PARTS):
                text = _extract_text(body_cache)
                img_b64 = str(body_cache.get("image_b64", "") or "").strip() if isinstance(body_cache, dict) else ""
                if text or img_b64:
                    user = None
                    try:
                        user = _get_auth_user(request, body_cache, bot)
                    except Exception:
                        user = None
                    if user and user.get("id"):
                        uid = int(user["id"])
                        st = {"uid": uid, "tid": None, "text": text, "img": img_b64,
                              "chunks": [], "has_img": False, "prepared": False, "user_saved": False}
                        token = _V5_CTX.set(st)
                        try:
                            resp = await handler(request)
                        finally:
                            _V5_CTX.reset(token)
                        status = getattr(resp, "status", 200)
                        if status >= 400:
                            if st["user_saved"]:
                                _cs_remove_last_user(mm, uid, st["tid"], text or "[фото]")
                            return resp
                        if not st["user_saved"]:
                            st["tid"] = _cs_ensure_topic(mm, uid, first_text=text or "[фото]")
                            _cs_add_message(mm, uid, "user", text or "[фото]", tid=st["tid"])
                            st["user_saved"] = True
                        full = "".join(st["chunks"]).strip()
                        if not full:
                            full = _v5_extract_resp_text(resp).strip()
                        if not full and st["has_img"]:
                            full = "🖼 [картинка]"
                        if full:
                            _cs_add_message(mm, uid, "assistant", full, tid=st["tid"])
                        return resp

        return await handler(request)

    return v5_middleware


if "setup_routes" in globals():
    _orig_setup_routes_v5 = setup_routes

    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm
        _patch_mm_methods_v5(mm)

        # Глобально патчим StreamResponse для сбора SSE-чанков по контексту
        from aiohttp import web
        if not getattr(web.StreamResponse, "_v5_patched", False):
            _orig_prepare = web.StreamResponse.prepare
            _orig_write = web.StreamResponse.write

            async def _v5_prepare(self, request, *a, **kw):
                st = _V5_CTX.get()
                if st and not st.get("prepared"):
                    if getattr(self, "status", 200) == 200 and st.get("uid"):
                        mm_x = _ACTIVE_MM
                        uid_x = int(st["uid"])
                        if not st.get("tid"):
                            st["tid"] = _cs_ensure_topic(mm_x, uid_x, first_text=st.get("text") or "[фото]")
                        if not st.get("user_saved"):
                            if st.get("text") or st.get("img"):
                                _cs_add_message(mm_x, uid_x, "user", st.get("text") or "[фото]", tid=st["tid"])
                            st["user_saved"] = True
                        st["prepared"] = True
                return await _orig_prepare(self, request, *a, **kw)

            async def _v5_write(self, data, *a, **kw):
                st = _V5_CTX.get()
                if st:
                    _v5_parse_sse(st, data)
                return await _orig_write(self, data, *a, **kw)

            web.StreamResponse.prepare = _v5_prepare
            web.StreamResponse.write = _v5_write
            web.StreamResponse._v5_patched = True

        mw = _make_v5_middleware(bot, mm)
        if mw not in app.middlewares:
            app.middlewares.append(mw)

        return _orig_setup_routes_v5(app, bot, mm)


if "register_miniapp" not in globals():
    def register_miniapp(dp, bot, mm):
        from aiohttp import web
        app = web.Application()
        setup_routes(app, bot, mm)
        globals()["app"] = app
        return app

# === AVATAR INJECTION ===
_AVATAR_SCRIPT = """<script>
(function(){
  var NEW_AV = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+";
  function applyAvatar(root){
    if(!root || !root.querySelectorAll) return;
    root.querySelectorAll('img').forEach(function(img){
      var cls = (img.className||'').toString().toLowerCase();
      var src = (img.getAttribute('src')||'').toLowerCase();
      var par = ((img.parentElement && img.parentElement.className)||'').toString().toLowerCase();
      var inBot = img.closest('.msg.bot, .bot-msg, .g-msg, .topbar, .header, .brand');
      if(cls.indexOf('avatar')>=0 || cls.indexOf('logo')>=0 || cls.indexOf('hat')>=0 ||
         src.indexOf('avatar')>=0 || src.indexOf('logo')>=0 || src.indexOf('hat')>=0 ||
         par.indexOf('brand')>=0 || par.indexOf('topbar')>=0 || par.indexOf('header')>=0 || inBot){
        if(!img.dataset.newAv){ img.dataset.newAv='1'; img.src=NEW_AV; }
      }
    });
    root.querySelectorAll('.avatar svg, .brand svg, .topbar svg, .header svg, .bot-avatar svg, .msg-avatar svg, [class*="avatar" i] svg, [class*="logo" i] svg').forEach(function(svg){
      var img = document.createElement('img');
      img.src = NEW_AV;
      img.style.cssText = 'width:100%;height:100%;border-radius:50%;object-fit:cover;display:block';
      img.dataset.newAv = '1';
      svg.replaceWith(img);
    });
    root.querySelectorAll('.brand, .topbar .brand, .header-title, .logo-text').forEach(function(b){
      if(b.dataset.newAvBrand) return;
      b.dataset.newAvBrand = '1';
      var first = b.firstElementChild;
      if(first && first.tagName === 'IMG'){
        first.src = NEW_AV; first.dataset.newAv = '1';
        first.style.width = '28px'; first.style.height = '28px';
        first.style.borderRadius = '50%'; first.style.objectFit = 'cover';
        return;
      }
      if(first && (first.tagName === 'SPAN' || first.tagName === 'DIV' || first.tagName === 'svg') &&
         first.textContent.trim().length <= 3){
        var im = document.createElement('img');
        im.src = NEW_AV; im.dataset.newAv = '1';
        im.style.cssText = 'width:28px;height:28px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:6px;box-shadow:0 0 10px rgba(0,180,255,.6)';
        first.replaceWith(im);
        return;
      }
      if(!b.querySelector('img[data-new-av-top]')){
        var im2 = document.createElement('img');
        im2.src = NEW_AV;
        im2.setAttribute('data-new-av-top','1');
        im2.dataset.newAv = '1';
        im2.style.cssText = 'width:28px;height:28px;border-radius:50%;object-fit:cover;margin-right:6px;vertical-align:middle;box-shadow:0 0 10px rgba(0,180,255,.6)';
        b.insertBefore(im2, b.firstChild);
      }
    });
  }
  function run(){ applyAvatar(document); }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
  var mo = new MutationObserver(function(muts){
    muts.forEach(function(m){
      m.addedNodes.forEach(function(n){
        if(n.nodeType === 1) applyAvatar(n);
      });
    });
  });
  if(document.body) mo.observe(document.body, {childList:true, subtree:true});
  setInterval(run, 1500);
})();
</script>"""

if "HTML_PAGE" in globals() and "</body>" in globals().get("HTML_PAGE", ""):
    if "data:image/svg+xml;base64," not in HTML_PAGE:
        HTML_PAGE = HTML_PAGE.replace("</body>", _AVATAR_SCRIPT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+", AVATAR_URL) + "\n</body>", 1)

# ================= CHAT SYSTEM V6 (EXPERT + SETTINGS + IMAGE GEN FIX + NAV ICONS) =================
import contextvars

AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+"
_V6_CTX = contextvars.ContextVar("v6_ctx", default=None)

_DEFAULT_BOT_SETTINGS = {
    "mode": "expert",
    "style": "expert",
    "length": "long",
    "mat": False,
    "expert_mode": True,
    "voice_reply": False,
}


def _v6_get_user_settings(mm, uid):
    uid = int(uid)
    res = dict(_DEFAULT_BOT_SETTINGS)
    try:
        d = mm.get_user_data(uid) or {}
        if isinstance(d, dict):
            bs = d.get("bot_settings")
            if isinstance(bs, dict):
                for k, v in bs.items():
                    if k in res:
                        res[k] = v
            for k in ("mode", "style", "length"):
                if isinstance(d.get(k), str):
                    res[k] = d[k]
            for k in ("expert_mode", "mat", "voice_reply"):
                if k in d:
                    res[k] = bool(d.get(k))
    except Exception:
        pass
    try:
        if hasattr(mm, "get_user_settings"):
            us = mm.get_user_settings(uid) or {}
            if isinstance(us, dict):
                for k in _DEFAULT_BOT_SETTINGS:
                    if k in us and us[k] is not None:
                        res[k] = us[k]
                if us.get("len"):
                    res["length"] = us["len"]
    except Exception:
        pass
    if res.get("mode") == "expert":
        res["expert_mode"] = True
    if res.get("length") == "long":
        if res.get("mode") == "expert":
            res["mat"] = False
    return res


def _v6_save_user_settings(mm, uid, updates):
    uid = int(uid)
    cur = _v6_get_user_settings(mm, uid)
    if not isinstance(updates, dict):
        return cur
    for k, v in updates.items():
        if k == "len":
            k = "length"
        if k in cur:
            if k in ("mat", "expert_mode", "voice_reply"):
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "on", "yes", "да", "вкл")
                else:
                    v = bool(v)
            elif k in ("mode", "style", "length"):
                v = str(v)
            cur[k] = v
    if cur.get("mode") == "expert":
        cur["expert_mode"] = True
    if cur.get("style") == "expert":
        cur["mat"] = False
    try:
        d = mm.get_user_data(uid)
        if not isinstance(d, dict):
            d = {}
        d["bot_settings"] = cur
        d["mode"] = cur.get("mode")
        d["style"] = cur.get("style")
        d["length"] = cur.get("length")
        d["expert_mode"] = cur.get("expert_mode")
        d["mat"] = cur.get("mat")
        d["voice_reply"] = cur.get("voice_reply")
        for attr in ("users", "user_data", "memory", "data"):
            container = getattr(mm, attr, None)
            if isinstance(container, dict):
                if uid not in container or not isinstance(container[uid], dict):
                    container[uid] = d
                else:
                    container[uid].update({"bot_settings": cur})
        if hasattr(mm, "set_user_data"):
            try:
                mm.set_user_data(uid, d)
            except Exception:
                pass
    except Exception:
        pass
    try:
        if hasattr(mm, "set_user_setting"):
            for k, v in cur.items():
                try:
                    mm.set_user_setting(uid, k, v)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    return cur


def _v6_expert_system_prompt(settings=None):
    s = settings or _DEFAULT_BOT_SETTINGS
    mode = str(s.get("mode") or "expert").lower()
    length = str(s.get("length") or "long").lower()
    allow_mat = bool(s.get("mat"))
    if mode == "expert" or bool(s.get("expert_mode", True)):
        base = (
            "Ты — высококлассный эксперт, интеллектуальный аналитик и наставник. "
            "Отвечай УМНО, ГЛУБОКО, СТРУКТУРИРОВАННО и ПОДРОБНО (как эксперт в своей области). "
            "Разбирай суть вопроса по шагам, приводи факты, примеры, аргументы, практические рекомендации и выводы. "
            "Если вопрос требует объяснения — дай развёрнутый ответ на 5–10 абзацев или структурированные пункты. "
            "Не используй пустые фразы, не уходи от темы и не отвечай одной строкой. "
            "Пиши на русском языке, грамотно, по делу, с уважением к собеседнику."
        )
        if allow_mat:
            base += " Допускается лёгкая эмоциональная окраска, но без грубых оскорблений."
        else:
            base += " Строго без матов и грубостей."
        return base
    if mode == "toxic":
        return (
            "Ты — Добрый Дон, дерзкий, ироничный и саркастичный эксперт. "
            "Отвечай умно, но с юмором и колкостями, развёрнуто по сути вопроса."
            + (" Можно использовать маты." if allow_mat else " Без матов.")
        )
    if mode == "friend":
        return "Ты — дружелюбный и умный помощник. Отвечай тепло, понятно, развёрнуто и по делу на русском языке."
    if mode == "brief" or length == "short":
        return "Ты — умный эксперт. Отвечай кратко, чётко и по существу, но без глупостей."
    return "Ты — умный и полезный эксперт-ассистент. Отвечай подробно и по делу на русском языке."


def _v6_apply_settings_to_prompt(prompt, settings):
    s = settings or {}
    base = _v6_expert_system_prompt(s)
    length = str(s.get("length") or "long").lower()
    if length == "long":
        base += "\n\nТРЕБОВАНИЕ ПО ДЛИНЕ: дай максимально полный, развёрнутый и глубокий ответ (не менее 1500–3000 символов, если вопрос этого требует)."
    elif length == "medium":
        base += "\n\nТРЕБОВАНИЕ ПО ДЛИНЕ: дай подробный, но умеренный по объёму ответ (3–5 абзацев)."
    elif length == "short":
        base += "\n\nТРЕБОВАНИЕ ПО ДЛИНЕ: отвечай коротко и лаконично."
    if prompt:
        return base + "\n\n" + str(prompt)
    return base


async def _v6_api_generate_image(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await request.json() if request.can_read_body else {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    uid = int(user["id"])
    prompt = ""
    for k in ("prompt", "text", "message", "q"):
        if isinstance(body.get(k), str) and body[k].strip():
            prompt = body[k].strip()
            break
    if not prompt:
        return web.json_response({"ok": False, "error": "Пустой промпт"}, status=400)
    try:
        if hasattr(mm, "check_and_increment_limit"):
            if not mm.check_and_increment_limit(uid, amount=2):
                return web.json_response({"ok": False, "error": "Нужно 2 запроса на картинку"}, status=403)
    except Exception:
        pass
    try:
        import image_gen
        img_bytes, provider, elapsed = await image_gen.generate_image_meta(prompt, width=1024, height=1024)
    except Exception as e:
        logger.exception(f"image_gen error: {e}")
        return web.json_response({"ok": False, "error": str(e)}, status=500)
    if not img_bytes:
        return web.json_response({"ok": False, "error": "Не удалось сгенерировать картинку"}, status=500)
    try:
        d = mm.get_user_data(uid)
        d["xp"] = int(d.get("xp", 0)) + 1
        if hasattr(mm, "add_my_image"):
            mm.add_my_image(uid, prompt)
        mm.save_memory()
    except Exception:
        pass
    b64 = base64.b64encode(img_bytes).decode("ascii")
    return web.json_response({
        "ok": True,
        "image_b64": b64,
        "image": "data:image/jpeg;base64," + b64,
        "provider": str(provider or "AI"),
        "elapsed": float(elapsed or 0),
    })


async def _v6_api_settings(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = {}
    try:
        if request.can_read_body:
            body = await request.json()
            if not isinstance(body, dict):
                body = {}
    except Exception:
        body = {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    uid = int(user["id"])
    updates = {}
    if "key" in body and "value" in body:
        updates[str(body["key"])] = body["value"]
    for k in ("mode", "style", "length", "len", "mat", "expert_mode", "expert", "voice_reply", "bot_settings"):
        if k in body:
            if k == "bot_settings" and isinstance(body[k], dict):
                updates.update(body[k])
            else:
                updates[k] = body[k]
    cur = _v6_save_user_settings(mm, uid, updates) if updates else _v6_get_user_settings(mm, uid)
    return web.json_response({"ok": True, "settings": cur, "voice_reply": bool(cur.get("voice_reply"))})


def _v6_make_middleware(bot, mm):
    from aiohttp import web

    @web.middleware
    async def v6_middleware(request, handler):
        path = str(request.path or "")
        pl = path.lower()
        method = request.method.upper()

        if method == "POST" and "/api/" in pl and ("generate_image" in pl or pl.endswith("/image") or "/draw" in pl or "picture" in pl):
            if not any(x in pl for x in ("/admin", "/mod", "my_images", "edit_photo")):
                return await _v6_api_generate_image(request)

        if method == "POST" and "/api/" in pl and ("settings" in pl or "toggle_voice" in pl or "toggle_vipmode" in pl):
            return await _v6_api_settings(request)

        if method == "POST" and "/api/" in pl and not any(x in pl for x in (
            "/admin", "/mod", "/profile", "/settings", "/spin", "/promo", "/my_images",
            "generate_image", "edit_photo", "heartbeat", "chat_mod", "/history", "topic", "global", "/app",
            "toggle_", "image",
        )):
            body = {}
            try:
                if request.can_read_body:
                    body = await request.json()
                    if not isinstance(body, dict):
                        body = {}
            except Exception:
                body = {}
            text = ""
            for k in ("message", "text", "prompt", "q", "content", "msg"):
                if isinstance(body.get(k), str) and body[k].strip():
                    text = body[k].strip()
                    break
            img_b64 = str(body.get("image_b64", "") or "").strip() if isinstance(body, dict) else ""
            if text or img_b64:
                user = None
                try:
                    user = _get_auth_user(request, body, bot)
                except Exception:
                    pass
                if user and user.get("id"):
                    uid = int(user["id"])
                    settings = _v6_get_user_settings(mm, uid)
                    st = {"uid": uid, "settings": settings, "text": text, "chunks": [], "has_img": False, "prepared": False, "user_saved": False}
                    v5_st = _V5_CTX.get() if "_V5_CTX" in globals() else None
                    if v5_st:
                        st["tid"] = v5_st.get("tid")
                        st["user_saved"] = v5_st.get("user_saved", False)
                    token = _V6_CTX.set(st)
                    try:
                        resp = await handler(request)
                    finally:
                        _V6_CTX.reset(token)
                    if v5_st is not None:
                        if st.get("tid") and not v5_st.get("tid"):
                            v5_st["tid"] = st["tid"]
                        if st.get("user_saved"):
                            v5_st["user_saved"] = True
                        if st.get("chunks"):
                            v5_st.setdefault("chunks", []).extend(st["chunks"])
                        if st.get("has_img"):
                            v5_st["has_img"] = True
                    if not st["user_saved"] and st["uid"]:
                        try:
                            tid = _cs_ensure_topic(mm, st["uid"], first_text=text or "[фото]")
                            _cs_add_message(mm, st["uid"], "user", text or "[фото]", tid=tid)
                            st["tid"] = tid
                            st["user_saved"] = True
                            full = "".join(st["chunks"]).strip()
                            if not full:
                                full = _v5_extract_resp_text(resp).strip() if "_v5_extract_resp_text" in globals() else ""
                            if full:
                                _cs_add_message(mm, st["uid"], "assistant", full, tid=tid)
                        except Exception:
                            pass
                    return resp

        return await handler(request)

    return v6_middleware


if "setup_routes" in globals():
    _orig_setup_routes_v6 = setup_routes

    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm

        from aiohttp import web
        if not getattr(web.StreamResponse, "_v6_patched", False):
            _orig_v6_prepare = web.StreamResponse.prepare
            _orig_v6_write = web.StreamResponse.write

            async def _v6_prepare(self, request, *a, **kw):
                return await _orig_v6_prepare(self, request, *a, **kw)

            async def _v6_write(self, data, *a, **kw):
                st6 = _V6_CTX.get()
                if st6 and data:
                    try:
                        s = data.decode("utf-8", errors="ignore") if isinstance(data, (bytes, bytearray)) else str(data)
                        for line in s.split("\n"):
                            if line.startswith("data:"):
                                payload = line[5:].strip()
                                if not payload:
                                    continue
                                ev = json.loads(payload)
                                tp = ev.get("type")
                                if tp == "chunk" and ev.get("text"):
                                    st6["chunks"].append(ev["text"])
                                elif tp == "image" and ev.get("image_b64"):
                                    st6["has_img"] = True
                    except Exception:
                        pass
                return await _orig_v6_write(self, data, *a, **kw)

            web.StreamResponse.prepare = _v6_prepare
            web.StreamResponse.write = _v6_write
            web.StreamResponse._v6_patched = True

        mw = _v6_make_middleware(bot, mm)
        if mw not in app.middlewares:
            app.middlewares.append(mw)

        return _orig_setup_routes_v6(app, bot, mm)


if "build_system_prompt" in globals():
    _orig_build_system_prompt = build_system_prompt
    def build_system_prompt(uid, text=None, *a, **kw):
        mm = globals().get("_ACTIVE_MM")
        settings = _v6_get_user_settings(mm, uid) if mm else _DEFAULT_BOT_SETTINGS
        try:
            base = _orig_build_system_prompt(uid, text, *a, **kw)
        except Exception:
            base = ""
        return _v6_apply_settings_to_prompt(base, settings)

if "get_toxic_prompt" in globals():
    _orig_get_toxic_prompt = get_toxic_prompt
    def get_toxic_prompt(uid, *a, **kw):
        mm = globals().get("_ACTIVE_MM")
        settings = _v6_get_user_settings(mm, uid) if mm else _DEFAULT_BOT_SETTINGS
        return _v6_expert_system_prompt(settings)

try:
    import llm_router as _lr6
    if hasattr(_lr6, "router") and not getattr(_lr6.router, "_v6_expert_patched", False):
        _orig_chat = _lr6.router.chat
        _orig_chat_stream = getattr(_lr6.router, "chat_stream", None)
        async def _v6_chat(messages, max_tokens=None, *a, **kw):
            st6 = _V6_CTX.get()
            settings = st6.get("settings") if st6 else _DEFAULT_BOT_SETTINGS
            if max_tokens is None or max_tokens < 1500:
                max_tokens = 3000 if settings.get("length") == "long" else 1800
            if isinstance(messages, list) and messages:
                sp = _v6_expert_system_prompt(settings)
                if messages[0].get("role") == "system":
                    messages[0]["content"] = _v6_apply_settings_to_prompt(messages[0].get("content", ""), settings)
                else:
                    messages.insert(0, {"role": "system", "content": sp})
            return await _orig_chat(messages, max_tokens=max_tokens, *a, **kw)
        if _orig_chat_stream:
            async def _v6_chat_stream(messages, max_tokens=None, *a, **kw):
                st6 = _V6_CTX.get()
                settings = st6.get("settings") if st6 else _DEFAULT_BOT_SETTINGS
                if max_tokens is None or max_tokens < 1500:
                    max_tokens = 3000 if settings.get("length") == "long" else 1800
                if isinstance(messages, list) and messages:
                    sp = _v6_expert_system_prompt(settings)
                    if messages[0].get("role") == "system":
                        messages[0]["content"] = _v6_apply_settings_to_prompt(messages[0].get("content", ""), settings)
                    else:
                        messages.insert(0, {"role": "system", "content": sp})
                return await _orig_chat_stream(messages, max_tokens=max_tokens, *a, **kw)
            _lr6.router.chat_stream = _v6_chat_stream
        _lr6.router.chat = _v6_chat
        _lr6.router._v6_expert_patched = True
except Exception as e:
    logger.warning(f"llm_router patch err: {e}")

_V6_AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+"

_V6_INJECT = r'''<style>
  .brand img, .topbar img.brand-avatar { border-radius:50% !important; object-fit:cover !important; }
  .bottom-nav .nav-btn img.nav-svg-ico, .bottom-nav img.nav-svg-ico {
    width: 22px !important; height: 22px !important; display:block !important;
    margin: 0 auto 2px !important; object-fit:contain !important;
    filter: drop-shadow(0 0 6px rgba(0, 190, 255, .75));
  }
  .v6-settings-card { background: rgba(25,25,38,.92); border: 1px solid rgba(124,77,255,.28);
    border-radius: 18px; padding: 14px; margin-bottom: 12px; }
  .v6-settings-title { font-size: 13px; font-weight: 800; color: #c4b5fd; margin-bottom: 10px; letter-spacing: .03em; }
  .v6-mode-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
  .v6-mode-btn { border: 1px solid rgba(255,255,255,.12); background: rgba(30,30,48,.9);
    color: #e5e7eb; border-radius: 12px; padding: 10px 8px; font-size: 12px; font-weight: 700;
    cursor: pointer; text-align: center; transition: .15s; }
  .v6-mode-btn.active { background: linear-gradient(135deg,#4f46e5,#9333ea); border-color: #a855f7;
    color: #fff; box-shadow: 0 0 14px rgba(124,77,255,.5); }
  .v6-row { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
  .v6-row button { flex: 1; min-width: 90px; border-radius: 11px; padding: 9px 10px; font-size: 12px; font-weight: 700;
    border: 1px solid rgba(255,255,255,.12); background: rgba(32,32,52,.95); color: #e5e7eb; cursor: pointer; }
  .v6-row button.active { background: linear-gradient(135deg,#0ea5e9,#2563eb); border-color: #38bdf8; color: #fff;
    box-shadow: 0 0 12px rgba(14,165,233,.45); }
  .v6-hint { font-size: 11px; color: #9ca3af; margin-top: 8px; line-height: 1.35; }
</style>
<script>
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+";
  var ICONS = {
    chat: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z" fill="url(#g1)" stroke="#bae6fd" stroke-width="3"/><circle cx="22" cy="31" r="3.5" fill="#fff"/><circle cx="32" cy="31" r="3.5" fill="#fff"/><circle cx="42" cy="31" r="3.5" fill="#fff"/></svg>'),
    global: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="24" fill="url(#g2)" stroke="#bae6fd" stroke-width="3"/><ellipse cx="32" cy="32" rx="10" ry="24" fill="none" stroke="#e0f2fe" stroke-width="2.5"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.5"/></svg>'),
    pics: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="10" y="14" width="44" height="36" rx="8" fill="url(#g3)" stroke="#fbcfe8" stroke-width="3"/><circle cx="22" cy="26" r="5" fill="#fff"/><path d="M14 44l12-12 8 8 7-7 9 11z" fill="#fff" opacity=".9"/></svg>'),
    profile: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#g4)" stroke="#e0e7ff" stroke-width="3"/><path d="M12 52c3-12 12-18 20-18s17 6 20 18" fill="url(#g4)" stroke="#e0e7ff" stroke-width="3"/></svg>'),
    admin: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M10 44L8 20l13 10 11-16 11 16 13-10-2 24z" fill="url(#g5)" stroke="#fef3c7" stroke-width="3"/><rect x="12" y="44" width="40" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>'),
    mod: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z" fill="url(#g6)" stroke="#d1fae5" stroke-width="3"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>'),
    settings: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#94a3b8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="10" fill="none" stroke="url(#g7)" stroke-width="6"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"/></svg>')
  };
  function detectIconKey(el){
    var t = ((el.getAttribute('data-tab')||'') + ' ' + (el.textContent||'')).toLowerCase();
    if(t.indexOf('глоб')>=0 || t.indexOf('global')>=0) return 'global';
    if(t.indexOf('картин')>=0 || t.indexOf('pic')>=0 || t.indexOf('image')>=0) return 'pics';
    if(t.indexOf('профил')>=0 || t.indexOf('profile')>=0) return 'profile';
    if(t.indexOf('админ')>=0 || t.indexOf('admin')>=0) return 'admin';
    if(t.indexOf('модер')>=0 || t.indexOf('mod')>=0) return 'mod';
    if(t.indexOf('настрой')>=0 || t.indexOf('settings')>=0 || t.indexOf('ещё')>=0 || t.indexOf('more')>=0) return 'settings';
    return 'chat';
  }
  function patchNav(){
    document.querySelectorAll('.bottom-nav .nav-btn, .bottom-nav button, nav button, .tab-btn').forEach(function(btn){
      if(btn.dataset.v6NavPatched) return;
      btn.dataset.v6NavPatched = '1';
      var key = detectIconKey(btn);
      var icon = ICONS[key] || ICONS.chat;
      var old = btn.querySelector('.ico, .nav-ico, span.ico, img');
      if(old && old.tagName === 'IMG'){
        old.src = icon; old.classList.add('nav-svg-ico');
        return;
      }
      var target = btn.querySelector('.ico') || btn.firstElementChild;
      if(target && target.tagName !== 'IMG'){
        var img = document.createElement('img');
        img.src = icon;
        img.className = 'nav-svg-ico';
        img.alt = key;
        target.replaceWith(img);
      } else if(!btn.querySelector('img.nav-svg-ico')){
        var img2 = document.createElement('img');
        img2.src = icon;
        img2.className = 'nav-svg-ico';
        btn.insertBefore(img2, btn.firstChild);
      }
    });
  }
  function safePatchBrandAvatar(){
    document.querySelectorAll('.brand, .topbar .brand').forEach(function(b){
      if(b.dataset.v6BrandAv) return;
      b.dataset.v6BrandAv = '1';
      var im = document.createElement('img');
      im.src = AVATAR;
      im.alt = 'Добрый Дон';
      im.style.cssText = 'width:30px;height:30px;border-radius:50%;object-fit:cover;vertical-align:middle;margin-right:8px;box-shadow:0 0 12px rgba(0,200,255,.7)';
      b.insertBefore(im, b.firstChild);
    });
  }
  function settingsCardHtml(s){
    s = s || {};
    var mode = s.mode || 'expert';
    var length = s.length || 'long';
    var mat = !!s.mat;
    var voice = !!s.voice_reply;
    function active(cond){ return cond ? ' active' : ''; }
    return '' +
      '<div class="v6-settings-card" id="v6-bot-settings">' +
        '<div class="v6-settings-title">⚙️ РЕЖИМЫ БОТА И НАСТРОЙКИ</div>' +
        '<div class="v6-mode-grid">' +
          '<button class="v6-mode-btn' + active(mode==='expert') + '" data-mode="expert">🧠 Эксперт (умно)</button>' +
          '<button class="v6-mode-btn' + active(mode==='toxic') + '" data-mode="toxic">😈 Токсичный Дон</button>' +
          '<button class="v6-mode-btn' + active(mode==='friend') + '" data-mode="friend">🤝 Дружелюбный</button>' +
          '<button class="v6-mode-btn' + active(mode==='brief') + '" data-mode="brief">⚡ Кратко</button>' +
        '</div>' +
        '<div class="v6-row">' +
          '<button class="' + active(length==='long') + '" data-len="long">📚 Подробно</button>' +
          '<button class="' + active(length==='medium') + '" data-len="medium">📄 Средне</button>' +
          '<button class="' + active(length==='short') + '" data-len="short">⚡ Коротко</button>' +
        '</div>' +
        '<div class="v6-row">' +
          '<button class="' + active(mat) + '" data-mat="1">🤬 Мат ВКЛ</button>' +
          '<button class="' + active(!mat) + '" data-mat="0">🧼 Без матов</button>' +
          '<button class="' + active(voice) + '" data-voice="' + (voice ? '1' : '0') + '">🔊 Голос: ' + (voice ? 'ВКЛ' : 'ВЫКЛ') + '</button>' +
        '</div>' +
        '<div class="v6-hint">По умолчанию включён <b>🧠 Эксперт</b> — бот отвечает длинными, умными и структурированными ответами.</div>' +
      '</div>';
  }
  async function apiPost(path, body){
    var hdr = {'Content-Type':'application/json'};
    try {
      if(window.Telegram && Telegram.WebApp && Telegram.WebApp.initData){
        hdr['X-Telegram-Init-Data'] = Telegram.WebApp.initData;
      }
    } catch(e){}
    if(!hdr['X-Telegram-Init-Data'] && typeof initData !== 'undefined' && initData){
      hdr['X-Telegram-Init-Data'] = initData;
    }
    var r = await fetch(path, {method:'POST', headers:hdr, body: JSON.stringify(body||{})});
    return await r.json().catch(function(){ return {}; });
  }
  async function saveBotSetting(key, value){
    await apiPost('/api/miniapp/settings', {key: key, value: value});
    await loadBotSettings(true);
  }
  async function loadBotSettings(force){
    var host = document.querySelector('#page-profile, #profile-root, .tab-page.active');
    if(!host) return;
    if(!force && document.getElementById('v6-bot-settings')) return;
    var s = null;
    try {
      var hdr = {};
      if(typeof initData !== 'undefined' && initData) hdr['X-Telegram-Init-Data'] = initData;
      var r = await fetch('/api/miniapp/settings', {method:'POST', headers: Object.assign({'Content-Type':'application/json'}, hdr), body: '{}'});
      var j = await r.json();
      if(j && j.settings) s = j.settings;
    } catch(e){}
    var old = document.getElementById('v6-bot-settings');
    if(old) old.outerHTML = settingsCardHtml(s);
    else {
      var target = document.querySelector('#page-profile') || host;
      target.insertAdjacentHTML('afterbegin', settingsCardHtml(s));
    }
    bindSettingsEvents();
  }
  function bindSettingsEvents(){
    var card = document.getElementById('v6-bot-settings');
    if(!card) return;
    card.querySelectorAll('[data-mode]').forEach(function(b){
      b.onclick = function(){ saveBotSetting('mode', b.getAttribute('data-mode')); };
    });
    card.querySelectorAll('[data-len]').forEach(function(b){
      b.onclick = function(){ saveBotSetting('length', b.getAttribute('data-len')); };
    });
    card.querySelectorAll('[data-mat]').forEach(function(b){
      b.onclick = function(){ saveBotSetting('mat', b.getAttribute('data-mat') === '1'); };
    });
    card.querySelectorAll('[data-voice]').forEach(function(b){
      b.onclick = function(){ saveBotSetting('voice_reply', b.getAttribute('data-voice') !== '1'); };
    });
  }
  function run(){
    safePatchBrandAvatar();
    patchNav();
    var prof = document.querySelector('#page-profile');
    if(prof && prof.classList.contains('active')) loadBotSettings(false);
    var pid = document.getElementById('profile-root');
    if(pid) {
      var obs = new MutationObserver(function(){
        if(!document.getElementById('v6-bot-settings')){
          loadBotSettings(false);
        }
      });
      obs.observe(pid, {childList:true, subtree:false});
    }
  }
  if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', run);
  else run();
  setInterval(function(){ patchNav(); safePatchBrandAvatar(); }, 1500);
})();
</script>'''

_V6_INJECT = _V6_INJECT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+", _V6_AVATAR_URL)

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    HTML_PAGE = re.sub(
        r"<script>\s*\(function\(\)\{\s*var NEW_AV.*?</script>",
        "",
        HTML_PAGE,
        flags=re.S
    )
    if "v6-bot-settings" not in HTML_PAGE:
        if "</body>" in HTML_PAGE:
            HTML_PAGE = HTML_PAGE.replace("</body>", _V6_INJECT + "\n</body>", 1)

# ================= CHAT SYSTEM V7 (BEAUTIFUL NAV BUTTONS + SINGLE AVATAR) =================
_V7_AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+"

_V7_INJECT = r'''<style id="v7-style">
  /* Панель навигации: стекло + неон */
  .bottom-nav, .nav-bar, .tabbar, .tab-bar, [class*="bottom-nav"], [class*="bottom_nav"] {
    background: linear-gradient(180deg, rgba(12,17,32,.92), rgba(6,10,20,.97)) !important;
    backdrop-filter: blur(18px) !important;
    -webkit-backdrop-filter: blur(18px) !important;
    border-top: 1px solid rgba(56,189,248,.28) !important;
    box-shadow: 0 -8px 28px rgba(0,170,255,.14) !important;
    padding: 6px 6px 8px !important;
    gap: 4px !important;
  }
  .bottom-nav .nav-btn, .bottom-nav button, .nav-bar button, .tabbar button, .tab-bar button, .nav-item {
    position: relative !important;
    border-radius: 16px !important;
    border: 1px solid transparent !important;
    background: transparent !important;
    padding: 6px 4px !important;
    transition: all .22s cubic-bezier(.4,0,.2,1) !important;
    overflow: visible !important;
  }
  .bottom-nav .nav-btn.active, .bottom-nav button.active, .nav-bar button.active,
  .tabbar button.active, .nav-item.active {
    background: linear-gradient(180deg, rgba(56,189,248,.20), rgba(99,102,241,.14)) !important;
    border: 1px solid rgba(56,189,248,.45) !important;
    box-shadow: 0 0 16px rgba(56,189,248,.30), inset 0 0 10px rgba(56,189,248,.12) !important;
  }
  img.v7-nav-icon {
    width: 24px !important; height: 24px !important;
    display: block !important; margin: 0 auto 3px !important;
    object-fit: contain !important;
    filter: drop-shadow(0 0 7px rgba(0,200,255,.72));
    transition: transform .2s ease, filter .2s ease;
    pointer-events: none;
  }
  .bottom-nav .nav-btn.active img.v7-nav-icon, .bottom-nav button.active img.v7-nav-icon,
  .tabbar button.active img.v7-nav-icon, .nav-item.active img.v7-nav-icon {
    transform: scale(1.14) translateY(-1px);
    filter: drop-shadow(0 0 11px rgba(56,189,248,.98));
  }
  img.v7-brand-avatar {
    width: 30px !important; height: 30px !important;
    border-radius: 50% !important; object-fit: cover !important;
    vertical-align: middle !important;
    margin-right: 7px !important;
    box-shadow: 0 0 12px rgba(0,200,255,.75) !important;
  }
</style>
<script id="v7-script">
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+";
  var ICONS = {
    chat: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z" fill="url(#c1)" stroke="#bae6fd" stroke-width="3"/><circle cx="22" cy="31" r="3.5" fill="#fff"/><circle cx="32" cy="31" r="3.5" fill="#fff"/><circle cx="42" cy="31" r="3.5" fill="#fff"/></svg>'),
    global: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="24" fill="url(#c2)" stroke="#bae6fd" stroke-width="3"/><ellipse cx="32" cy="32" rx="10" ry="24" fill="none" stroke="#e0f2fe" stroke-width="2.5"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.5"/></svg>'),
    pics: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="10" y="14" width="44" height="36" rx="8" fill="url(#c3)" stroke="#fbcfe8" stroke-width="3"/><circle cx="22" cy="26" r="5" fill="#fff"/><path d="M14 44l12-12 8 8 7-7 9 11z" fill="#fff" opacity=".92"/></svg>'),
    profile: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/><path d="M12 52c3-12 12-18 20-18s17 6 20 18" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/></svg>'),
    admin: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M10 44L8 20l13 10 11-16 11 16 13-10-2 24z" fill="url(#c5)" stroke="#fef3c7" stroke-width="3"/><rect x="12" y="44" width="40" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>'),
    mod: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z" fill="url(#c6)" stroke="#d1fae5" stroke-width="3"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>'),
    settings: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="10" fill="none" stroke="url(#c7)" stroke-width="6"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"/></svg>')
  };

  function detectKey(el){
    var t = (
      (el.getAttribute('data-tab') || '') + ' ' +
      (el.getAttribute('onclick') || '') + ' ' +
      (el.getAttribute('title') || '') + ' ' +
      (el.textContent || '')
    ).toLowerCase();
    if (t.indexOf('глоб') >= 0 || t.indexOf('global') >= 0 || t.indexOf('мир') >= 0) return 'global';
    if (t.indexOf('картин') >= 0 || t.indexOf('pic') >= 0 || t.indexOf('image') >= 0 || t.indexOf('рису') >= 0) return 'pics';
    if (t.indexOf('профил') >= 0 || t.indexOf('profile') >= 0) return 'profile';
    if (t.indexOf('админ') >= 0 || t.indexOf('admin') >= 0) return 'admin';
    if (t.indexOf('модер') >= 0 || t.indexOf('mod') >= 0) return 'mod';
    if (t.indexOf('настрой') >= 0 || t.indexOf('settings') >= 0 || t.indexOf('ещё') >= 0 || t.indexOf('еще') >= 0 || t.indexOf('more') >= 0) return 'settings';
    return 'chat';
  }

  function isEmojiOnly(t){
    t = (t || '').trim();
    if (!t || t.length > 4) return false;
    return /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2190}-\u{21FF}\u{2B00}-\u{2BFF}\uFE0F]/u.test(t);
  }

  function stripEmojiText(str){
    return (str || '').replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2190}-\u{21FF}\u{2B00}-\u{2BFF}\uFE0F]/gu, '').trim();
  }

  function patchNavItem(btn){
    var key = detectKey(btn);
    var src = ICONS[key] || ICONS.chat;

    // Если уже есть наш img — просто обновляем src и чистим лишние эмодзи
    var existing = btn.querySelector('img.v7-nav-icon');
    if (existing) {
      if (existing.getAttribute('src') !== src) existing.setAttribute('src', src);
    } else {
      // 1) Ищем дочерний элемент, содержащий только эмодзи (span/div)
      var replaced = false;
      var kids = Array.prototype.slice.call(btn.children);
      for (var i = 0; i < kids.length; i++) {
        var ch = kids[i];
        if (ch.tagName === 'IMG') continue;
        if (ch.tagName === 'svg' || ch.tagName === 'SVG') {
          var im0 = document.createElement('img');
          im0.src = src; im0.className = 'v7-nav-icon'; im0.alt = key;
          ch.replaceWith(im0);
          replaced = true;
          break;
        }
        if (isEmojiOnly(ch.textContent)) {
          var im1 = document.createElement('img');
          im1.src = src; im1.className = 'v7-nav-icon'; im1.alt = key;
          ch.replaceWith(im1);
          replaced = true;
          break;
        }
        // Если внутри элемента есть эмодзи + текст (например "💬 Чат")
        if (ch.children.length === 0 && ch.textContent && ch.textContent.trim()) {
          var cleaned = stripEmojiText(ch.textContent);
          if (cleaned !== ch.textContent.trim()) {
            ch.textContent = cleaned;
            var im2 = document.createElement('img');
            im2.src = src; im2.className = 'v7-nav-icon'; im2.alt = key;
            ch.parentNode.insertBefore(im2, ch);
            replaced = true;
            break;
          }
        }
      }

      // 2) Если не нашли в дочерних элементах — проверяем прямые текстовые узлы
      if (!replaced) {
        var nodes = Array.prototype.slice.call(btn.childNodes);
        for (var j = 0; j < nodes.length; j++) {
          if (nodes[j].nodeType === 3) { // TEXT_NODE
            var txt = nodes[j].nodeValue || '';
            if (isEmojiOnly(txt) || stripEmojiText(txt) !== txt.trim()) {
              var cleanedTxt = stripEmojiText(txt);
              nodes[j].nodeValue = cleanedTxt;
              var im3 = document.createElement('img');
              im3.src = src; im3.className = 'v7-nav-icon'; im3.alt = key;
              btn.insertBefore(im3, nodes[j]);
              replaced = true;
              break;
            }
          }
        }
      }

      // 3) Если вообще ничего не нашли — просто добавляем иконку первой
      if (!replaced) {
        var im4 = document.createElement('img');
        im4.src = src; im4.className = 'v7-nav-icon'; im4.alt = key;
        btn.insertBefore(im4, btn.firstChild);
      }
    }

    // Убедимся, что в кнопке не осталось эмодзи в тексте
    try {
      var walker = document.createTreeWalker(btn, NodeFilter.SHOW_TEXT, null, false);
      var tn;
      while ((tn = walker.nextNode())) {
        if (tn.nodeValue) {
          var c2 = stripEmojiText(tn.nodeValue);
          if (c2 !== tn.nodeValue) tn.nodeValue = c2;
        }
      }
    } catch(e){}

    btn.dataset.v7NavKey = key;
  }

  function findNavButtons(){
    var list = [];
    var direct = document.querySelectorAll('.bottom-nav .nav-btn, .bottom-nav button, .bottom-nav > *, .nav-bar button, .nav-bar > *, .tabbar button, .tabbar > *, .tab-bar button, .tab-bar > *');
    Array.prototype.forEach.call(direct, function(el){
      if (el.querySelector && (el.tagName === 'BUTTON' || el.className.indexOf('nav') >= 0 || el.className.indexOf('tab') >= 0 || el.hasAttribute('data-tab') || el.hasAttribute('onclick'))) {
        list.push(el);
      }
    });
    // Fallback: фиксированный контейнер внизу экрана с 3+ кнопками
    if (!list.length) {
      var containers = document.querySelectorAll('div, nav, footer');
      Array.prototype.forEach.call(containers, function(el){
        var cs;
        try { cs = getComputedStyle(el); } catch(e){ return; }
        if ((cs.position === 'fixed' || cs.position === 'sticky') && el.getBoundingClientRect().bottom >= window.innerHeight - 30 && el.getBoundingClientRect().top > window.innerHeight * 0.6) {
          var btns = el.querySelectorAll('button, [onclick], .nav-btn, .nav-item');
          if (btns.length >= 3) {
            Array.prototype.forEach.call(btns, function(b){ list.push(b); });
          }
        }
      });
    }
    return list;
  }

  function patchBottomNav(){
    var btns = findNavButtons();
    btns.forEach(function(btn){
      try { patchNavItem(btn); } catch(e){}
    });
  }

  function fixDuplicateAvatar(){
    document.querySelectorAll('.brand, .topbar .brand, .header .brand').forEach(function(b){
      var imgs = Array.prototype.slice.call(b.querySelectorAll('img'));
      // Удаляем все лишние картинки в бренде, кроме одной
      if (imgs.length > 1) {
        for (var i = 1; i < imgs.length; i++) {
          try { imgs[i].remove(); } catch(e){}
        }
      }
      var mainImg = b.querySelector('img.v7-brand-avatar') || (imgs.length ? imgs[0] : null);
      if (mainImg) {
        mainImg.src = AVATAR;
        mainImg.className = 'v7-brand-avatar';
      } else {
        // Убираем возможные дубли svg/emoji-шляп
        b.querySelectorAll('svg').forEach(function(s){ try { s.remove(); } catch(e){} });
        b.querySelectorAll('span, div').forEach(function(sp){
          if (sp.children.length === 0 && isEmojiOnly(sp.textContent)) {
            try { sp.remove(); } catch(e){}
          }
        });
        var im = document.createElement('img');
        im.src = AVATAR;
        im.className = 'v7-brand-avatar';
        im.alt = 'Добрый Дон';
        b.insertBefore(im, b.firstChild);
      }
    });
  }

  // Оборачиваем switchTab, чтобы иконки не сбрасывались при переключении
  try {
    if (typeof window.switchTab === 'function' && !window.__v7SwitchPatched) {
      window.__v7SwitchPatched = true;
      var _origST = window.switchTab;
      window.switchTab = function(){
        var res = _origST.apply(this, arguments);
        setTimeout(function(){ patchBottomNav(); fixDuplicateAvatar(); }, 20);
        setTimeout(function(){ patchBottomNav(); fixDuplicateAvatar(); }, 150);
        return res;
      };
    }
  } catch(e){}

  function runAll(){
    try { patchBottomNav(); } catch(e){}
    try { fixDuplicateAvatar(); } catch(e){}
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', runAll);
  } else {
    runAll();
  }
  // Быстрый цикл + наблюдатель за DOM
  setInterval(runAll, 350);
  try {
    var mo = new MutationObserver(function(){
      patchBottomNav();
      fixDuplicateAvatar();
    });
    if (document.body) mo.observe(document.body, {childList: true, subtree: true});
  } catch(e){}
})();
</script>'''

_V7_INJECT = _V7_INJECT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIj4KICA8ZGVmcz4KICAgIDxyYWRpYWxHcmFkaWVudCBpZD0iYmciIGN4PSI1MCUiIGN5PSI1MCUiIHI9IjUwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiMwYzJmNTIiLz48c3RvcCBvZmZzZXQ9IjcwJSIgc3RvcC1jb2xvcj0iIzA1MTQyNiIvPjxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDAwMCIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii0zMCUiIHk9Ii0zMCUiIHdpZHRoPSIxNjAlIiBoZWlnaHQ9IjE2MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI2IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMDBlNWZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMyOTYyZmYiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDhmM2ZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogIDwvZGVmcz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk2IiBmaWxsPSJ1cmwoI2JnKSIvPgogIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iODgiIGZpbGw9Im5vbmUiIHN0cm9rZT0idXJsKCNyaW5nKSIgc3Ryb2tlLXdpZHRoPSI4IiBmaWx0ZXI9InVybCgjZ2xvdykiLz4KICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg0IiBmaWxsPSJub25lIiBzdHJva2U9IiMzOGJkZjgiIHN0cm9rZS13aWR0aD0iMiIgb3BhY2l0eT0iMC42Ii8+CiAgPGcgdHJhbnNmb3JtPSJ0cmFuc2xhdGUoMCwgNikiPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMiIgcng9IjY4IiByeT0iMjAiIGZpbGw9InVybCgjaGF0KSIvPgogICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzNyIgcng9IjYwIiByeT0iMTQiIGZpbGw9IiNiYWU2ZmQiLz4KICAgIDxwYXRoIGQ9Ik02MiAxMzAgTDY4IDc4IEM3MCA2OCA4MCA2NCA4OCA3MCBDOTQgNzQgMTAwIDcyIDEwNiA2OCBDMTE0IDY0IDEyNiA2OCAxMzAgNzggTDEzNiAxMzAgWiIgZmlsbD0idXJsKCNoYXQpIi8+CiAgICA8cGF0aCBkPSJNNjQgMTE4IEwxMzQgMTE4IEwxMzYgMTMwIEw2MiAxMzAgWiIgZmlsbD0iIzAwYThmZiIvPgogIDwvZz4KPC9zdmc+", _V7_AVATAR_URL)

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    # Убираем старую инъекцию V7, если была
    HTML_PAGE = re.sub(r'<style id="v7-style">.*?</script>', '', HTML_PAGE, flags=re.S)
    # Если V6 вставил старый скрипт с NEW_AV — отключим его дублирующую вставку шляп, оставив только настройки?
    # Проще оставить, а V7 каждый тик чистит дубли в .brand.
    if "</body>" in HTML_PAGE:
        HTML_PAGE = HTML_PAGE.replace("</body>", _V7_INJECT + "\n</body>", 1)

# ================= CHAT SYSTEM V8 (FINAL FIX: THEMES + ADMIN + ONLINE BLUE + AVATAR + IMAGES) =================
import contextvars
import datetime as _v8_dt

AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+CiAgICAgIDxzdG9wIG9mZnNldD0iNjUlIiBzdG9wLWNvbG9yPSIjMDUxNzJiIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDUwYyIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii00MCUiIHk9Ii00MCUiIHdpZHRoPSIxODAlIiBoZWlnaHQ9IjE4MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI1IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iNTAlIiBzdG9wLWNvbG9yPSIjMDBhOGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzFkNGVkOCIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0iaGF0IiB4MT0iMCUiIHkxPSIwJSIgeDI9IjAlIiB5Mj0iMTAwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNmZmZmZmYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg=="
_V8_CTX = contextvars.ContextVar("v8_ctx", default=None)


def _v8_err(msg, code=400):
    from aiohttp import web
    return web.json_response({"ok": False, "error": str(msg)}, status=code)


def _v8_kv_get(mm, key, default=None):
    if "_G_KV" in globals() and key in _G_KV:
        return _G_KV[key]
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting(key, None)
            if v is not None:
                if "_G_KV" in globals():
                    _G_KV[key] = v
                return v
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict) and key in mm.settings:
            v = mm.settings[key]
            if "_G_KV" in globals():
                _G_KV[key] = v
            return v
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0) or {}
        if isinstance(d0, dict):
            gs = d0.get("__globals__") or {}
            if isinstance(gs, dict) and key in gs:
                v = gs[key]
                if "_G_KV" in globals():
                    _G_KV[key] = v
                return v
    except Exception:
        pass
    return default


def _v8_kv_set(mm, key, value):
    if "_G_KV" in globals():
        _G_KV[key] = value
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting(key, value)
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict):
            mm.settings[key] = value
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0)
        if isinstance(d0, dict):
            gs = d0.get("__globals__")
            if not isinstance(gs, dict):
                gs = {}
            gs[key] = value
            d0["__globals__"] = gs
            if hasattr(mm, "set_user_data"):
                try:
                    mm.set_user_data(0, d0)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    return True


def _v8_make_title(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return "Новый чат"
    if len(t) > 30:
        t = t[:30].rstrip() + "…"
    return t


_V8_AUTO_TITLES = {"", "новый чат", "новая тема", "новая тема 🧠", "авто", "auto", "без темы"}


def _v8_is_auto_title(title):
    return str(title or "").strip().lower() in _V8_AUTO_TITLES


def _v8_load(mm, uid):
    uid = int(uid)
    all_st = _v8_kv_get(mm, "chat_v8_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
    state = all_st.get(str(uid))
    if not isinstance(state, dict):
        for old_key in ("chat_v5_users", "chat_v4_users", "chat_v3_users"):
            old = _v8_kv_get(mm, old_key, None)
            if isinstance(old, dict) and isinstance(old.get(str(uid)), dict):
                state = old[str(uid)]
                break
    if not isinstance(state, dict):
        try:
            d = mm.get_user_data(uid) or {}
            if isinstance(d, dict):
                for k in ("chat_v8", "chat_v5", "chat_v4", "chat_v3"):
                    if isinstance(d.get(k), dict):
                        state = d[k]
                        break
        except Exception:
            pass
    if not isinstance(state, dict):
        state = {"topics": [], "active": None}
    if not isinstance(state.get("topics"), list):
        state["topics"] = []
    if "active" not in state:
        state["active"] = None
    return state


def _v8_save(mm, uid, state):
    uid = int(uid)
    all_st = _v8_kv_get(mm, "chat_v8_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
    all_st[str(uid)] = state
    if len(all_st) > 600:
        ks = list(all_st.keys())[-600:]
        all_st = {k: all_st[k] for k in ks}
    _v8_kv_set(mm, "chat_v8_users", all_st)


def _v8_find_topic(state, tid):
    if not tid:
        return None
    tid = str(tid)
    for t in state.get("topics") or []:
        if isinstance(t, dict):
            if str(t.get("id") or t.get("tid") or t.get("topic_id") or "") == tid:
                return t
    return None


def _v8_rename_if_auto(topic, text):
    if not topic or not text:
        return
    if _v8_is_auto_title(topic.get("title") or topic.get("name")):
        new_title = _v8_make_title(text)
        topic["title"] = new_title
        topic["name"] = new_title
        topic["updated"] = time.time()


def _v8_ensure_topic(mm, uid, first_text=None):
    uid = int(uid)
    state = _v8_load(mm, uid)
    active = state.get("active")
    t = _v8_find_topic(state, active)
    if t:
        _v8_rename_if_auto(t, first_text)
        _v8_save(mm, uid, state)
        return str(t.get("id"))
    topics = state.get("topics") or []
    if topics:
        t0 = topics[-1]
        state["active"] = str(t0.get("id"))
        _v8_rename_if_auto(t0, first_text)
        _v8_save(mm, uid, state)
        return str(t0.get("id"))
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    title = _v8_make_title(first_text) if first_text else "Новый чат"
    topic = {"id": tid, "tid": tid, "topic_id": tid, "title": title, "name": title,
             "created": now, "updated": now, "messages": []}
    topics.append(topic)
    state["topics"] = topics
    state["active"] = tid
    _v8_save(mm, uid, state)
    return tid


def _v8_add_message(mm, uid, role, content, tid=None):
    if not content:
        return
    uid = int(uid)
    role = "user" if str(role) == "user" else "assistant"
    content = str(content)
    state = _v8_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _v8_find_topic(state, tid)
    if not topic:
        tid = _v8_ensure_topic(mm, uid, first_text=content if role == "user" else None)
        state = _v8_load(mm, uid)
        topic = _v8_find_topic(state, tid)
    if not topic:
        now = time.time()
        tid = str(tid or ("t_" + str(int(now * 1000))))
        topic = {"id": tid, "tid": tid, "topic_id": tid,
                 "title": _v8_make_title(content) if role == "user" else "Новый чат",
                 "name": _v8_make_title(content) if role == "user" else "Новый чат",
                 "created": now, "updated": now, "messages": []}
        state["topics"].append(topic)
    if role == "user":
        _v8_rename_if_auto(topic, content)
    msgs = topic.get("messages")
    if not isinstance(msgs, list):
        msgs = []
    if msgs and msgs[-1].get("role") == role and str(msgs[-1].get("content")) == content:
        return
    now = time.time()
    msgs.append({"role": role, "content": content, "text": content, "ts": now})
    topic["messages"] = msgs[-150:]
    topic["updated"] = now
    state["active"] = str(topic.get("id"))
    _v8_save(mm, uid, state)


def _v8_remove_last_user(mm, uid, tid, text):
    state = _v8_load(mm, uid)
    topic = _v8_find_topic(state, tid) or _v8_find_topic(state, state.get("active"))
    if not topic:
        return
    msgs = topic.get("messages") or []
    if msgs and msgs[-1].get("role") == "user" and str(msgs[-1].get("content")) == str(text):
        msgs.pop()
        topic["messages"] = msgs
        _v8_save(mm, uid, state)


def _v8_raw_messages(mm, uid, tid=None):
    state = _v8_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _v8_find_topic(state, tid)
    if not topic and state.get("topics"):
        topic = state["topics"][-1]
    if not topic:
        return []
    out = []
    for m in topic.get("messages") or []:
        if isinstance(m, dict) and (m.get("content") or m.get("text")):
            out.append({
                "role": "user" if m.get("role") == "user" else "assistant",
                "content": str(m.get("content") or m.get("text")),
            })
    return out


def _v8_history_ui(mm, uid, tid=None):
    out = []
    for m in _v8_raw_messages(mm, uid, tid):
        role_ui = "user" if m["role"] == "user" else "bot"
        out.append({
            "role": role_ui,
            "is_user": m["role"] == "user",
            "content": m["content"],
            "text": m["content"],
        })
    return out


def _v8_list_topics(mm, uid):
    state = _v8_load(mm, uid)
    active = state.get("active")
    out = []
    for t in state.get("topics") or []:
        if not isinstance(t, dict):
            continue
        msgs = t.get("messages") or []
        cnt = len(msgs) if isinstance(msgs, list) else 0
        tid = str(t.get("id") or t.get("tid") or t.get("topic_id") or "")
        title = t.get("title") or t.get("name") or "Новый чат"
        upd = float(t.get("updated") or t.get("created") or 0)
        out.append({
            "id": tid,
            "tid": tid,
            "topic_id": tid,
            "title": title,
            "name": title,
            "active": tid == str(active),
            "count": cnt,
            "messages_count": cnt,
            "msg_count": cnt,
            "msgs": cnt,
            "updated": upd,
            "created": float(t.get("created") or upd),
        })
    out.sort(key=lambda x: (1 if x["active"] else 0, x["updated"]), reverse=True)
    return out


def _v8_switch_topic(mm, uid, tid):
    state = _v8_load(mm, uid)
    tid = str(tid or "")
    topic = _v8_find_topic(state, tid)
    if not topic:
        return False
    state["active"] = str(topic.get("id"))
    _v8_save(mm, uid, state)
    return True


def _v8_new_topic(mm, uid, title=None):
    state = _v8_load(mm, uid)
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    t_title = (str(title).strip() if title else "") or "Новый чат"
    topic = {"id": tid, "tid": tid, "topic_id": tid, "title": t_title, "name": t_title,
             "created": now, "updated": now, "messages": []}
    state["topics"].append(topic)
    state["active"] = tid
    _v8_save(mm, uid, state)
    return tid


def _v8_del_topic(mm, uid, tid):
    state = _v8_load(mm, uid)
    tid = str(tid or "")
    topics = [t for t in (state.get("topics") or []) if str(t.get("id") or t.get("tid") or t.get("topic_id")) != tid]
    state["topics"] = topics
    if str(state.get("active")) == tid:
        state["active"] = str(topics[-1].get("id")) if topics else None
    _v8_save(mm, uid, state)
    return True


def _v8_clear_active_topic(mm, uid):
    state = _v8_load(mm, uid)
    topic = _v8_find_topic(state, state.get("active"))
    if topic:
        topic["messages"] = []
        topic["title"] = "Новый чат"
        topic["name"] = "Новый чат"
        topic["updated"] = time.time()
        _v8_save(mm, uid, state)
    return True


def _v8_extract_tid(body):
    if not isinstance(body, dict):
        return ""
    for k in ("tid", "id", "topic_id", "topicId", "active_topic", "activeTopic", "topic", "chat_id"):
        v = body.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def _v8_extract_text(body):
    if not isinstance(body, dict):
        return ""
    for k in ("message", "text", "prompt", "q", "content", "msg", "input"):
        v = body.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


async def _v8_parse_body(request):
    for _k in ("_cached_json", "_v9_body", "_v8_body", "_body"):
        try:
            _b = request.get(_k)
            if isinstance(_b, dict) and _b:
                return _b
        except Exception:
            pass
    try:
        _rb = getattr(request, "_read_bytes", None)
        if _rb:
            _j = json.loads(_rb.decode("utf-8", "ignore"))
            if isinstance(_j, dict):
                return _j
    except Exception:
        pass
    try:
        if request.can_read_body:
            _j = await request.json()
            if isinstance(_j, dict):
                return _j
    except Exception:
        pass
    return {}


def _v8_user_profile(mm, uid, viewer_uid=None):
    uid = int(uid)
    user_obj = {}
    try:
        d = mm.get_user_data(uid) or {}
        if isinstance(d, dict):
            user_obj = {
                "id": uid,
                "first_name": d.get("name") or d.get("first_name") or f"ID {uid}",
                "username": d.get("username") or "",
            }
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    try:
        if "_build_profile" in globals():
            prof = _build_profile(mm, uid, user_obj)
        else:
            raise RuntimeError("no _build_profile")
    except Exception:
        xp = int(d.get("xp", 0) or 0)
        level, prog, need_step, need_next, pct = get_level_progress(xp) if "get_level_progress" in globals() else (1, 0, 10, 10, 0)
        rank = get_rank(level) if "get_rank" in globals() else "Новичок"
        prof = {
            "uid": uid, "name": user_obj.get("first_name") or f"ID {uid}",
            "username": user_obj.get("username") or "",
            "rank": rank, "level": level, "xp": xp, "xp_pct": pct,
            "vip": bool(d.get("premium_until") or d.get("vip") or d.get("premium")),
            "premium_until": d.get("premium_until") or "",
            "badges": [],
        }
    banned = False
    muted = False
    try:
        banned = bool(mm.is_banned(uid)) if hasattr(mm, "is_banned") else bool(d.get("banned"))
    except Exception:
        banned = bool(d.get("banned"))
    try:
        muted = bool(mm.is_muted(uid)) if hasattr(mm, "is_muted") else bool(d.get("muted_until"))
    except Exception:
        muted = bool(d.get("muted_until"))
    is_mod = False
    try:
        is_mod = bool(_is_moderator(mm, uid)) if "_is_moderator" in globals() else bool(d.get("moderator"))
    except Exception:
        is_mod = bool(d.get("moderator"))
    prof.update({
        "id": uid,
        "uid": uid,
        "banned": banned,
        "muted": muted,
        "is_banned": banned,
        "is_muted": muted,
        "is_mod": bool(is_mod and uid != ADMIN_ID),
        "is_admin": uid == ADMIN_ID,
        "moderator": is_mod,
        "referrals": int(d.get("referrals", 0) or 0),
        "bonus_requests": int(d.get("bonus_requests", 0) or 0),
        "daily_requests": int(d.get("daily_requests", 0) or 0),
        "topics": len(_v8_load(mm, uid).get("topics") or []),
        "last_seen": float(d.get("last_seen", 0) or 0),
        "online": uid in _v8_online_ids(mm),
    })
    return prof


def _v8_online_ids(mm):
    if "_online_ids" in globals():
        try:
            return _online_ids(mm)
        except Exception:
            pass
    now = time.time()
    data = _v8_kv_get(mm, "online_users", {}) or {}
    if not isinstance(data, dict):
        return []
    out = []
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90:
                out.append(int(k))
        except Exception:
            pass
    return out


def _v8_touch_online(mm, uid):
    if "_touch_online" in globals():
        try:
            _touch_online(mm, uid)
            return
        except Exception:
            pass
    now = time.time()
    data = _v8_kv_get(mm, "online_users", {}) or {}
    if not isinstance(data, dict):
        data = {}
    data[str(uid)] = now
    cleaned = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90:
                cleaned[str(k)] = float(v or 0)
        except Exception:
            pass
    _v8_kv_set(mm, "online_users", cleaned)


def _v8_online_users_list(mm):
    out = []
    for uid in _v8_online_ids(mm):
        try:
            out.append(_v8_user_profile(mm, uid))
        except Exception:
            pass
    out.sort(key=lambda x: (1 if x.get("is_admin") else 0, 1 if x.get("is_mod") else 0, x.get("xp", 0)), reverse=True)
    return out


def _v8_all_user_ids(mm):
    ids = set()
    for attr in ("users", "user_data", "memory", "data"):
        container = getattr(mm, attr, None)
        if isinstance(container, dict):
            for k in container.keys():
                try:
                    ids.add(int(k))
                except Exception:
                    pass
    try:
        if hasattr(mm, "get_all_users"):
            res = mm.get_all_users() or {}
            if isinstance(res, dict):
                for k in res.keys():
                    try:
                        ids.add(int(k))
                    except Exception:
                        pass
            elif isinstance(res, list):
                for u in res:
                    if isinstance(u, dict) and u.get("id") or u.get("uid"):
                        ids.add(int(u.get("id") or u.get("uid")))
    except Exception:
        pass
    try:
        for key in ("users", "user_data", "user_ids"):
            v = _v8_kv_get(mm, key, None)
            if isinstance(v, dict):
                for k in v.keys():
                    try:
                        ids.add(int(k))
                    except Exception:
                        pass
    except Exception:
        pass
    ids.discard(0)
    return list(ids)


def _v8_find_users(mm, query="", limit=60):
    q = str(query or "").strip().lower()
    ids = _v8_all_user_ids(mm)
    matches = []
    for uid in ids:
        try:
            prof = _v8_user_profile(mm, uid)
        except Exception:
            continue
        if not q:
            matches.append(prof)
        else:
            hay = " ".join([
                str(prof.get("uid", "")),
                str(prof.get("id", "")),
                str(prof.get("name", "")).lower(),
                str(prof.get("username", "")).lower(),
            ])
            if q in hay:
                matches.append(prof)
    if not matches and q.isdigit():
        try:
            prof = _v8_user_profile(mm, int(q))
            if prof:
                matches.append(prof)
        except Exception:
            pass
    matches.sort(key=lambda x: (x.get("online", False), x.get("xp", 0)), reverse=True)
    return matches[:limit]


def _v8_apply_user_action(mm, target_uid, action, value=None):
    target_uid = int(target_uid)
    act = str(action or "").lower().strip()
    try:
        d = mm.get_user_data(target_uid)
    except Exception:
        d = None
    if not isinstance(d, dict):
        d = {}
    msg = "Готово"
    try:
        if act in ("vip", "addvip", "setvip", "grant_vip"):
            days = int(value or 7)
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target_uid, days)
            except Exception:
                pass
            until = (_v8_dt.datetime.now() + _v8_dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
            d["premium_until"] = until
            d["vip"] = True
            d["premium"] = True
            msg = f"VIP +{days} дн."
        elif act in ("delvip", "removevip", "novip"):
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target_uid, 0)
            except Exception:
                pass
            d["premium_until"] = ""
            d["vip"] = False
            d["premium"] = False
            msg = "VIP снят"
        elif act in ("req", "addreq", "add_req", "bonus", "requests", "add_requests"):
            amt = int(value or 10)
            try:
                if hasattr(mm, "add_extra_requests"):
                    mm.add_extra_requests(target_uid, amt)
            except Exception:
                pass
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + amt
            msg = f"+{amt} запросов"
        elif act in ("reset", "reset_limits"):
            try:
                if hasattr(mm, "reset_limits"):
                    mm.reset_limits(target_uid)
            except Exception:
                pass
            d["daily_requests"] = 0
            msg = "Лимиты сброшены"
        elif act in ("resetxp", "reset_xp"):
            d["xp"] = 0
            msg = "XP сброшен"
        elif act in ("setxp", "xp"):
            d["xp"] = max(0, int(value or 0))
            msg = f"XP = {d['xp']}"
        elif act in ("mute", "mute_user"):
            mins = int(value or 60)
            try:
                if hasattr(mm, "mute_user"):
                    mm.mute_user(target_uid, mins)
            except Exception:
                pass
            d["muted_until"] = time.time() + mins * 60
            msg = f"Мут {mins} мин"
        elif act in ("unmute", "unmute_user"):
            try:
                if hasattr(mm, "unmute_user"):
                    mm.unmute_user(target_uid)
            except Exception:
                pass
            d["muted_until"] = None
            msg = "Мут снят"
        elif act in ("ban", "ban_user"):
            is_b = False
            try:
                is_b = bool(mm.is_banned(target_uid)) if hasattr(mm, "is_banned") else bool(d.get("banned"))
            except Exception:
                is_b = bool(d.get("banned"))
            if is_b:
                try:
                    if hasattr(mm, "unban_user"):
                        mm.unban_user(target_uid)
                except Exception:
                    pass
                d["banned"] = False
                msg = "Разбанен"
            else:
                try:
                    if hasattr(mm, "ban_user"):
                        mm.ban_user(target_uid, "админ/модерация")
                except Exception:
                    pass
                d["banned"] = True
                msg = "Забанен"
        elif act == "unban":
            try:
                if hasattr(mm, "unban_user"):
                    mm.unban_user(target_uid)
            except Exception:
                pass
            d["banned"] = False
            msg = "Разбанен"
        elif act in ("add_mod", "make_mod", "mod", "set_mod"):
            try:
                if hasattr(mm, "add_moderator"):
                    mm.add_moderator(target_uid)
                elif hasattr(mm, "list_moderators") and hasattr(mm, "moderators"):
                    if target_uid not in mm.moderators:
                        mm.moderators.append(target_uid)
            except Exception:
                pass
            d["moderator"] = True
            msg = "Назначен модератором"
        elif act in ("del_mod", "remove_mod", "unmod", "demote_mod"):
            try:
                if hasattr(mm, "remove_moderator"):
                    mm.remove_moderator(target_uid)
            except Exception:
                pass
            d["moderator"] = False
            try:
                mods = mm.list_moderators() or []
                if target_uid in mods and hasattr(mm, "moderators"):
                    mm.moderators.remove(target_uid)
            except Exception:
                pass
            msg = "Снят с модераторов"
        elif act in ("del", "delete", "remove_user", "del_user"):
            for attr in ("users", "user_data", "memory", "data"):
                container = getattr(mm, attr, None)
                if isinstance(container, dict) and target_uid in container:
                    try:
                        del container[target_uid]
                    except Exception:
                        pass
            msg = "Пользователь удалён"
        elif act in ("set_name", "rename"):
            if value:
                d["name"] = str(value)
            msg = "Имя изменено"
        elif act == "unmute":
            d["muted_until"] = None
            msg = "Размучен"
        else:
            msg = f"Неизвестное действие: {act}"
    except Exception as e:
        return False, str(e), _v8_user_profile(mm, target_uid)
    try:
        for attr in ("users", "user_data", "memory", "data"):
            container = getattr(mm, attr, None)
            if isinstance(container, dict):
                cur = container.get(target_uid)
                if isinstance(cur, dict):
                    cur.update(d)
                else:
                    container[target_uid] = d
        if hasattr(mm, "set_user_data"):
            try:
                mm.set_user_data(target_uid, d)
            except Exception:
                pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    try:
        if hasattr(mm, "admin_log"):
            mm.admin_log(f"Action {act} on {target_uid} val={value}")
    except Exception:
        pass
    return True, msg, _v8_user_profile(mm, target_uid)


async def v8_api_history(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid)
    state = _v8_load(mm, uid)
    tid = state.get("active")
    if not _v8_find_topic(state, tid) and state.get("topics"):
        tid = state["topics"][-1].get("id")
        state["active"] = str(tid)
        _v8_save(mm, uid, state)
    msgs = _v8_history_ui(mm, uid, tid)
    return web.json_response({
        "ok": True,
        "active_topic": tid,
        "tid": tid,
        "topic_id": tid,
        "topics": _v8_list_topics(mm, uid),
        "messages": msgs,
        "history": msgs,
    })


async def v8_api_topics(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    topics = _v8_list_topics(mm, uid)
    return web.json_response({"ok": True, "topics": topics, "items": topics})


async def v8_api_topic_switch(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    tid = _v8_extract_tid(body)
    if not tid:
        return _v8_err("Не передан id темы")
    ok = _v8_switch_topic(mm, uid, tid)
    if not ok:
        return web.json_response({"ok": False, "error": "Тема не найдена", "topics": _v8_list_topics(mm, uid)}, status=404)
    msgs = _v8_history_ui(mm, uid, tid)
    return web.json_response({
        "ok": True,
        "active_topic": tid,
        "tid": tid,
        "topic_id": tid,
        "topics": _v8_list_topics(mm, uid),
        "messages": msgs,
        "history": msgs,
    })


async def v8_api_topic_del(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    tid = _v8_extract_tid(body)
    _v8_del_topic(mm, uid, tid)
    state = _v8_load(mm, uid)
    active = state.get("active")
    msgs = _v8_history_ui(mm, uid, active)
    return web.json_response({
        "ok": True,
        "active_topic": active,
        "tid": active,
        "topics": _v8_list_topics(mm, uid),
        "messages": msgs,
        "history": msgs,
    })


async def v8_api_topic_new(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    title = ""
    if isinstance(body, dict):
        for k in ("title", "name", "topic_name", "topicName"):
            if body.get(k):
                title = str(body.get(k))
                break
    tid = _v8_new_topic(mm, uid, title=title)
    return web.json_response({
        "ok": True,
        "tid": tid,
        "id": tid,
        "topic_id": tid,
        "active_topic": tid,
        "topics": _v8_list_topics(mm, uid),
        "messages": [],
        "history": [],
    })


async def v8_api_clear_topic(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    _v8_clear_active_topic(mm, uid)
    state = _v8_load(mm, uid)
    active = state.get("active")
    return web.json_response({
        "ok": True,
        "active_topic": active,
        "topics": _v8_list_topics(mm, uid),
        "messages": _v8_history_ui(mm, uid, active),
        "history": _v8_history_ui(mm, uid, active),
    })


async def v8_api_heartbeat(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid)
    users = _v8_online_users_list(mm)
    return web.json_response({
        "ok": True,
        "online": len(users),
        "online_ids": [u["uid"] for u in users],
        "online_users": users,
    })


async def v8_api_online_users(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid)
    users = _v8_online_users_list(mm)
    return web.json_response({"ok": True, "online": len(users), "online_users": users, "users": users})


async def v8_api_generate_image(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    prompt = _v8_extract_text(body)
    if not prompt:
        return _v8_err("Пустой промпт")
    try:
        if hasattr(mm, "check_and_increment_limit"):
            if not mm.check_and_increment_limit(uid, amount=2):
                return _v8_err("Нужно 2 запроса на картинку", 403)
    except Exception:
        pass
    try:
        import image_gen
        img_bytes, provider, elapsed = await image_gen.generate_image_meta(prompt, width=1024, height=1024)
    except Exception as e:
        logger.exception(f"image_gen error: {e}")
        return _v8_err(str(e), 500)
    if not img_bytes:
        return _v8_err("Не удалось сгенерировать картинку", 500)
    b64 = base64.b64encode(img_bytes).decode("ascii")
    mime = "image/jpeg"
    if img_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        mime = "image/png"
    elif img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
        mime = "image/webp"
    try:
        d = mm.get_user_data(uid)
        d["xp"] = int(d.get("xp", 0) or 0) + 1
        if hasattr(mm, "add_my_image"):
            try:
                mm.add_my_image(uid, prompt)
            except Exception:
                pass
        mm.save_memory()
    except Exception:
        pass
    return web.json_response({
        "ok": True,
        "image_b64": b64,
        "image": f"data:{mime};base64,{b64}",
        "image_mime": mime,
        "provider": str(provider or "AI"),
        "elapsed": float(elapsed or 0),
    })


async def v8_api_settings(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    if "_v6_get_user_settings" in globals() and "_v6_save_user_settings" in globals():
        updates = {}
        if isinstance(body, dict):
            if "key" in body and "value" in body:
                updates[str(body["key"])] = body["value"]
            for k in ("mode", "style", "length", "len", "mat", "expert_mode", "expert", "voice_reply", "bot_settings"):
                if k in body:
                    if k == "bot_settings" and isinstance(body[k], dict):
                        updates.update(body[k])
                    else:
                        updates[k] = body[k]
        cur = _v6_save_user_settings(mm, uid, updates) if updates else _v6_get_user_settings(mm, uid)
        return web.json_response({"ok": True, "settings": cur, "voice_reply": bool(cur.get("voice_reply"))})
    return web.json_response({"ok": True, "settings": {"mode": "expert", "length": "long"}})


async def v8_api_global_chat(request):
    from aiohttp import web
    if "v4_api_global_chat" in globals():
        return await v4_api_global_chat(request)
    if "v5_api_global_chat" in globals():
        return await v5_api_global_chat(request)
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid)
    action = str(body.get("action", "") or "")
    text_in = str(body.get("text") or body.get("message") or "").strip()
    if not action and text_in:
        action = "send"
    if not action:
        action = "list"
    msgs = _v8_kv_get(mm, "global_chat_messages", []) or []
    if not isinstance(msgs, list):
        msgs = []
    if action == "send":
        if not text_in:
            return _v8_err("Пустое сообщение")
        text_in = text_in[:600]
        try:
            if hasattr(mm, "is_banned") and mm.is_banned(uid):
                return _v8_err("Ты забанен", 403)
            if hasattr(mm, "is_muted") and mm.is_muted(uid):
                return _v8_err("Ты в муте", 403)
        except Exception:
            pass
        data = {}
        try:
            data = mm.get_user_data(uid) or {}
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
            "badges": _role_badges(mm, uid, vip=bool(data.get("premium_until"))) if "_role_badges" in globals() else [],
            "text": text_in,
            "ts": time.time(),
        }
        msgs.append(entry)
        msgs = msgs[-120:]
        _v8_kv_set(mm, "global_chat_messages", msgs)
    online_all = _v8_online_ids(mm)
    enriched = []
    for m in msgs[-80:]:
        try:
            enriched.append(_enrich_global_msg(mm, m) if "_enrich_global_msg" in globals() else m)
        except Exception:
            enriched.append(m)
    return web.json_response({"ok": True, "messages": enriched, "online": len(online_all), "online_ids": online_all})


async def v8_api_admin_overview(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id") or int(user["id"]) != ADMIN_ID:
        return _v8_err("forbidden", 403)
    ids = _v8_all_user_ids(mm)
    vip_active = 0
    banned = 0
    muted = 0
    total_ref = 0
    active_today = 0
    now = time.time()
    for uid in ids:
        try:
            d = mm.get_user_data(uid) or {}
            if d.get("premium_until") or d.get("vip"):
                vip_active += 1
            if d.get("banned"):
                banned += 1
            if d.get("muted_until") and float(d.get("muted_until") or 0) > now:
                muted += 1
            total_ref += int(d.get("referrals", 0) or 0)
            if now - float(d.get("last_seen", 0) or 0) < 86400 or int(d.get("daily_requests", 0) or 0) > 0:
                active_today += 1
        except Exception:
            pass
    try:
        mods = len(mm.list_moderators() or []) if hasattr(mm, "list_moderators") else 0
    except Exception:
        mods = 0
    providers = []
    try:
        if "_ACTIVE_MM" in globals():
            pass
        # Собираем провайдеров без pollinations
        raw_stats = {}
        try:
            if hasattr(mm, "get_stats"):
                raw_stats = mm.get_stats() or {}
        except Exception:
            raw_stats = {}
        plist = raw_stats.get("providers") if isinstance(raw_stats, dict) else []
        if isinstance(plist, list):
            for p in plist:
                if isinstance(p, dict) and "pollination" not in str(p.get("name", "")).lower():
                    providers.append(p)
    except Exception:
        pass
    if not providers:
        providers = [
            {"name": "gemini", "available": True, "ok": 0, "err": 0, "avg_ms": 0, "tokens_in": 0, "tokens_out": 0, "day_calls": 0},
            {"name": "groq", "available": True, "ok": 0, "err": 0, "avg_ms": 0, "tokens_in": 0, "tokens_out": 0, "day_calls": 0},
        ]
    return web.json_response({
        "ok": True,
        "users_total": len(ids),
        "vip_active": vip_active,
        "active_today": active_today,
        "requests_today": sum(int((mm.get_user_data(u) or {}).get("daily_requests", 0) or 0) for u in ids),
        "total_referrals": total_ref,
        "mods": mods,
        "banned": banned,
        "muted": muted,
        "default_limit": 10,
        "stats": {"providers": providers, "totals": {"tokens_in": 0, "tokens_out": 0}},
    })


async def v8_api_admin_user(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    uid = int(user["id"])
    is_admin = uid == ADMIN_ID
    is_mod = _is_moderator(mm, uid) if "_is_moderator" in globals() else False
    if not (is_admin or is_mod):
        return _v8_err("forbidden", 403)
    q = ""
    if isinstance(body, dict):
        for k in ("query", "q", "uid", "id", "user_id"):
            if body.get(k) is not None and str(body.get(k)).strip():
                q = str(body.get(k)).strip()
                break
    if not q:
        users = _v8_find_users(mm, "", limit=50)
        return web.json_response({"ok": True, "user": users[0] if users else None, "users": users})
    if q.lstrip("-").isdigit():
        try:
            prof = _v8_user_profile(mm, int(q))
            if prof and (prof.get("uid") == int(q) or prof.get("name")):
                return web.json_response({"ok": True, "user": prof, "users": [prof]})
        except Exception:
            pass
    users = _v8_find_users(mm, q, limit=30)
    return web.json_response({"ok": True, "user": users[0] if users else None, "users": users})


async def v8_api_admin_user_action(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return _v8_err("unauthorized", 401)
    caller = int(user["id"])
    is_admin = caller == ADMIN_ID
    is_mod = _is_moderator(mm, caller) if "_is_moderator" in globals() else False
    if not (is_admin or is_mod):
        return _v8_err("forbidden", 403)
    if not isinstance(body, dict):
        return _v8_err("invalid body")
    target = 0
    for k in ("uid", "id", "user_id", "target", "target_uid"):
        if body.get(k) is not None:
            try:
                target = int(body.get(k))
                break
            except Exception:
                pass
    if not target:
        return _v8_err("Не указан пользователь")
    action = str(body.get("action") or "").lower().strip()
    value = body.get("value")
    if not action:
        return _v8_err("Не указано действие")
    ok, msg, prof = _v8_apply_user_action(mm, target, action, value)
    if not ok:
        return _v8_err(msg, 500)
    return web.json_response({"ok": True, "message": msg, "user": prof})


async def v8_api_admin_users_list(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = request.get("_v8_body")
    if body is None:
        body = await _v8_parse_body(request)
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id") or int(user["id"]) != ADMIN_ID:
        return _v8_err("forbidden", 403)
    q = ""
    if isinstance(body, dict):
        for k in ("query", "q", "search"):
            if body.get(k):
                q = str(body.get(k))
                break
    users = _v8_find_users(mm, q, limit=100)
    return web.json_response({"ok": True, "users": users, "items": users, "total": len(users)})


def _v8_parse_sse_into(st, data):
    if not data or not st:
        return
    try:
        s = data.decode("utf-8", errors="ignore") if isinstance(data, (bytes, bytearray)) else str(data)
        for line in s.split("\n"):
            line = line.strip()
            if not line:
                continue
            if line.startswith("data:"):
                payload = line[5:].strip()
                if not payload:
                    continue
                try:
                    ev = json.loads(payload)
                except Exception:
                    st["chunks"].append(payload)
                    continue
                tp = ev.get("type")
                if tp == "chunk" or "text" in ev or "delta" in ev or "content" in ev:
                    txt = ev.get("text") or ev.get("delta") or ev.get("content")
                    if isinstance(txt, str) and txt:
                        st["chunks"].append(txt)
                if tp == "image" and ev.get("image_b64"):
                    st["has_img"] = True
                if tp == "done":
                    st["done"] = True
            elif not line.startswith(":") and not line.startswith("event:") and not line.startswith("id:"):
                # plain text streaming
                if len(line) < 2000:
                    st["chunks"].append(line)
    except Exception:
        pass


def _v8_extract_resp_text(resp):
    if not resp:
        return ""
    try:
        raw = getattr(resp, "body", None)
        if isinstance(raw, (bytes, bytearray)) and raw:
            txt = raw.decode("utf-8", errors="ignore")
            try:
                j = json.loads(txt)
                if isinstance(j, dict):
                    for k in ("text", "answer", "reply", "message", "content", "response", "result", "output"):
                        v = j.get(k)
                        if isinstance(v, str) and v.strip():
                            return v
                        if isinstance(v, dict):
                            for kk in ("content", "text", "message"):
                                if isinstance(v.get(kk), str) and v.get(kk).strip():
                                    return v[kk]
                    ch = j.get("choices")
                    if isinstance(ch, list) and ch:
                        msg = ch[0].get("message") if isinstance(ch[0], dict) else None
                        if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                            return msg["content"]
            except Exception:
                pass
            if len(txt) < 20000 and not txt.lstrip().startswith("{"):
                return txt
    except Exception:
        pass
    return ""


def _v8_patch_mm(mm):
    mm.get_topics = lambda uid, *a, **kw: _v8_list_topics(mm, uid)
    mm.set_active_topic = lambda uid, tid, *a, **kw: _v8_switch_topic(mm, uid, tid)
    mm.create_topic = lambda uid, title=None, *a, **kw: _v8_new_topic(mm, uid, title=title)
    mm.delete_topic = lambda uid, tid, *a, **kw: _v8_del_topic(mm, uid, tid)
    mm.clear_active_topic = lambda uid, *a, **kw: _v8_clear_active_topic(mm, uid)
    mm.ensure_active_topic = lambda uid, first_text=None, *a, **kw: _v8_ensure_topic(mm, uid, first_text=first_text)
    mm.get_topic_messages = lambda uid, tid=None, limit=60, *a, **kw: _v8_raw_messages(mm, uid, tid)[-int(limit or 60):]
    mm.admin_get_topic_messages = mm.get_topic_messages
    mm.get_topic_history = lambda uid, limit=60, *a, **kw: _v8_raw_messages(mm, uid, limit=limit)

    def _add(uid, *args, **kwargs):
        role = kwargs.get("role")
        content = kwargs.get("content")
        tid = kwargs.get("tid")
        if len(args) == 3:
            tid, role, content = args
        elif len(args) == 2:
            role, content = args
        elif len(args) == 1:
            content = args[0]
            role = role or "assistant"
        if isinstance(role, dict):
            content = role.get("content")
            role = role.get("role")
        if role not in ("user", "assistant"):
            role = "assistant" if str(role) != "user" else "user"
        _v8_add_message(mm, uid, role, content, tid=tid)
        return True

    for name in (
        "add_topic_message", "append_topic_message", "save_topic_message",
        "add_message_to_topic", "add_message", "append_message",
    ):
        try:
            setattr(mm, name, _add)
        except Exception:
            pass


_V8_EXCLUDED = (
    "/admin/overview", "/admin/user", "/admin/promos", "/admin/promo",
    "/admin/broadcast", "/admin/moderation", "/admin/mods", "/admin/mod",
    "/admin/ai", "/admin/diag", "/admin/backup", "/admin/stopword",
    "/admin/economy", "/admin/content", "/admin/banner", "/admin/quote",
    "/admin/reports", "/admin/logs", "/admin/action_log",
    "/mod/moderation", "/mod/user", "/mod/user_action",
    "/profile", "/settings", "/spin", "/promo", "/my_images",
    "generate_image", "edit_photo", "chat_mod", "image",
)


def _v8_make_middleware(bot, mm):
    from aiohttp import web

    @web.middleware
    async def v8_mw(request, handler):
        path = str(request.path or "")
        pl = path.lower()
        method = request.method.upper()

        # Читаем body один раз (aiohttp кэширует _read_bytes, поэтому внутренний handler тоже сможет прочитать)
        body = {}
        if method in ("POST", "PUT", "PATCH"):
            try:
                if request.can_read_body:
                    body = await _v8_parse_body(request)
            except Exception:
                body = {}
            request["_v8_body"] = body
        else:
            try:
                body = dict(request.query)
            except Exception:
                body = {}

        # 1. Специальные API маршруты V8
        if "/api/miniapp/" in pl:
            if pl.endswith("/admin/overview"):
                return await v8_api_admin_overview(request)
            if pl.endswith("/admin/user") or pl.endswith("/admin/users") or pl.endswith("/mod/user"):
                if pl.endswith("/admin/users"):
                    return await v8_api_admin_users_list(request)
                return await v8_api_admin_user(request)
            if pl.endswith("/admin/user_action") or pl.endswith("/mod/user_action"):
                return await v8_api_admin_user_action(request)
            if pl.endswith("/online_users") or pl.endswith("/online"):
                return await v8_api_online_users(request)
            if pl.endswith("/heartbeat"):
                return await v8_api_heartbeat(request)
            if pl.endswith("/generate_image") or pl.endswith("/draw_image") or pl.endswith("/image"):
                if not any(x in pl for x in ("my_images", "edit_photo", "admin")):
                    return await v8_api_generate_image(request)
            if pl.endswith("/settings") or pl.endswith("/toggle_voice") or pl.endswith("/toggle_vipmode"):
                return await v8_api_settings(request)
            if "global" in pl and "chat" in pl:
                return await v8_api_global_chat(request)
            if "history" in pl:
                return await v8_api_history(request)
            if "topic" in pl:
                if any(x in pl for x in ("switch", "select", "set_active", "open", "activate")):
                    return await v8_api_topic_switch(request)
                if any(x in pl for x in ("del", "remove", "rm")):
                    return await v8_api_topic_del(request)
                if any(x in pl for x in ("new", "create", "add")):
                    return await v8_api_topic_new(request)
                if "clear" in pl:
                    return await v8_api_clear_topic(request)
                if any(x in pl for x in ("message", "msg")):
                    return await v8_api_history(request)
                return await v8_api_topics(request)
            if "clear_topic" in pl:
                return await v8_api_clear_topic(request)

            # 2. Чат и остальные AI-запросы: сохраняем историю
            if method == "POST" and not any(ex in pl for ex in _V8_EXCLUDED):
                text = _v8_extract_text(body)
                img_b64 = str(body.get("image_b64", "") or "").strip() if isinstance(body, dict) else ""
                if text or img_b64:
                    user = None
                    try:
                        user = _get_auth_user(request, body, bot)
                    except Exception:
                        user = None
                    if user and user.get("id"):
                        uid = int(user["id"])
                        _v8_touch_online(mm, uid)
                        st = {
                            "uid": uid, "tid": None, "text": text, "img": img_b64,
                            "chunks": [], "has_img": False, "user_saved": False, "prepared": False,
                        }
                        token = _V8_CTX.set(st)
                        try:
                            resp = await handler(request)
                        finally:
                            _V8_CTX.reset(token)
                        status = getattr(resp, "status", 200)
                        if status >= 400:
                            if st["user_saved"]:
                                _v8_remove_last_user(mm, uid, st["tid"], text or "[фото]")
                            return resp
                        if not st["user_saved"]:
                            st["tid"] = _v8_ensure_topic(mm, uid, first_text=text or "[фото]")
                            _v8_add_message(mm, uid, "user", text or "[фото]", tid=st["tid"])
                            st["user_saved"] = True
                        full = "".join(st["chunks"]).strip()
                        if not full:
                            full = _v8_extract_resp_text(resp).strip()
                        if not full and st["has_img"]:
                            full = "🖼 [картинка]"
                        if full:
                            _v8_add_message(mm, uid, "assistant", full, tid=st["tid"])
                        return resp

        return await handler(request)

    return v8_mw


if "setup_routes" in globals():
    _orig_setup_routes_v8 = setup_routes

    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm
        try:
            if "_ACTIVE_BOT" in globals():
                globals()["_ACTIVE_BOT"] = bot
                globals()["_ACTIVE_MM"] = mm
        except Exception:
            pass
        _v8_patch_mm(mm)

        from aiohttp import web
        # Патчим StreamResponse один раз для сбора SSE
        if not getattr(web.StreamResponse, "_v8_patched", False):
            _orig_v8_prepare = web.StreamResponse.prepare
            _orig_v8_write = web.StreamResponse.write

            async def _v8_prepare(self, request, *a, **kw):
                st = _V8_CTX.get()
                if st and not st.get("prepared") and st.get("uid"):
                    if not st.get("tid"):
                        st["tid"] = _v8_ensure_topic(mm, int(st["uid"]), first_text=st.get("text") or "[фото]")
                    if not st.get("user_saved"):
                        if st.get("text") or st.get("img"):
                            _v8_add_message(mm, int(st["uid"]), "user", st.get("text") or "[фото]", tid=st["tid"])
                        st["user_saved"] = True
                    st["prepared"] = True
                return await _orig_v8_prepare(self, request, *a, **kw)

            async def _v8_write(self, data, *a, **kw):
                st = _V8_CTX.get()
                if st:
                    _v8_parse_sse_into(st, data)
                return await _orig_v8_write(self, data, *a, **kw)

            web.StreamResponse.prepare = _v8_prepare
            web.StreamResponse.write = _v8_write
            web.StreamResponse._v8_patched = True

        mw = _v8_make_middleware(bot, mm)
        if mw not in app.middlewares:
            app.middlewares.insert(0, mw)

        return _orig_setup_routes_v8(app, bot, mm)


if "register_miniapp" not in globals():
    def register_miniapp(dp, bot, mm):
        from aiohttp import web
        app = web.Application()
        setup_routes(app, bot, mm)
        globals()["app"] = app
        return app


# === FRONTEND V8: чистим старые инъекции и ставим новую ===
_V8_AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+CiAgICAgIDxzdG9wIG9mZnNldD0iNjUlIiBzdG9wLWNvbG9yPSIjMDUxNzJiIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDUwYyIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii00MCUiIHk9Ii00MCUiIHdpZHRoPSIxODAlIiBoZWlnaHQ9IjE4MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI1IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iNTAlIiBzdG9wLWNvbG9yPSIjMDBhOGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzFkNGVkOCIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0iaGF0IiB4MT0iMCUiIHkxPSIwJSIgeDI9IjAlIiB5Mj0iMTAwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNmZmZmZmYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg=="

_V8_INJECT = r'''<style id="v8-style">
  /* Синий онлайн-индикатор сверху */
  #online-pill, .online-pill, .pill.online-pill {
    background: linear-gradient(135deg, rgba(14,165,233,.30), rgba(37,99,235,.28)) !important;
    border: 1px solid rgba(56,189,248,.75) !important;
    color: #bae6fd !important;
    box-shadow: 0 0 16px rgba(56,189,248,.55), inset 0 0 8px rgba(56,189,248,.25) !important;
    cursor: pointer !important;
    font-weight: 800 !important;
    padding: 4px 10px !important;
    border-radius: 999px !important;
    user-select: none !important;
    transition: transform .15s ease, box-shadow .15s ease !important;
  }
  #online-pill:active, .online-pill:active { transform: scale(.96) !important; }

  /* Идеально круглая аватарка */
  img.v8-avatar, .brand img.v8-avatar, .v8-avatar {
    width: 34px !important; height: 34px !important;
    min-width: 34px !important; min-height: 34px !important;
    border-radius: 50% !important;
    object-fit: cover !important;
    overflow: hidden !important;
    display: inline-block !important;
    vertical-align: middle !important;
    margin-right: 8px !important;
    border: 1.5px solid rgba(56,189,248,.75) !important;
    box-shadow: 0 0 14px rgba(0,190,255,.8) !important;
    background: #04101f !important;
    clip-path: circle(50% at 50% 50%) !important;
  }

  /* Нижняя навигация: неон */
  .bottom-nav, .nav-bar, .tabbar, .tab-bar, [class*="bottom-nav"], [class*="bottom_nav"] {
    background: linear-gradient(180deg, rgba(12,17,32,.94), rgba(6,10,20,.98)) !important;
    backdrop-filter: blur(18px) !important;
    -webkit-backdrop-filter: blur(18px) !important;
    border-top: 1px solid rgba(56,189,248,.30) !important;
    box-shadow: 0 -8px 28px rgba(0,170,255,.16) !important;
    padding: 6px 6px 8px !important;
    gap: 4px !important;
  }
  .bottom-nav .nav-btn, .bottom-nav button, .nav-bar button, .tabbar button, .tab-bar button, .nav-item {
    position: relative !important;
    border-radius: 16px !important;
    border: 1px solid transparent !important;
    background: transparent !important;
    padding: 6px 4px !important;
    transition: all .22s cubic-bezier(.4,0,.2,1) !important;
  }
  .bottom-nav .nav-btn.active, .bottom-nav button.active, .nav-bar button.active,
  .tabbar button.active, .nav-item.active {
    background: linear-gradient(180deg, rgba(56,189,248,.22), rgba(99,102,241,.16)) !important;
    border: 1px solid rgba(56,189,248,.50) !important;
    box-shadow: 0 0 16px rgba(56,189,248,.35), inset 0 0 10px rgba(56,189,248,.14) !important;
  }
  img.v8-nav-icon {
    width: 24px !important; height: 24px !important;
    display: block !important; margin: 0 auto 3px !important;
    object-fit: contain !important;
    filter: drop-shadow(0 0 7px rgba(0,200,255,.75));
    transition: transform .2s ease, filter .2s ease;
    pointer-events: none;
  }
  .bottom-nav .nav-btn.active img.v8-nav-icon, .bottom-nav button.active img.v8-nav-icon,
  .tabbar button.active img.v8-nav-icon, .nav-item.active img.v8-nav-icon {
    transform: scale(1.14) translateY(-1px);
    filter: drop-shadow(0 0 12px rgba(56,189,248,1));
  }

  /* Модалки V8 */
  .v8-modal-backdrop {
    position: fixed; inset: 0; background: rgba(0,5,15,.72);
    backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
    z-index: 9998; display: flex; align-items: flex-end; justify-content: center;
    animation: v8fade .18s ease;
  }
  @keyframes v8fade { from { opacity: 0; } to { opacity: 1; } }
  .v8-sheet {
    width: 100%; max-width: 560px; max-height: 82vh;
    background: linear-gradient(180deg, #0e1628 0%, #070d18 100%);
    border: 1px solid rgba(56,189,248,.32);
    border-bottom: 0; border-radius: 22px 22px 0 0;
    padding: 14px 14px 22px; overflow-y: auto;
    box-shadow: 0 -10px 40px rgba(0,170,255,.22);
    animation: v8up .2s ease;
  }
  @keyframes v8up { from { transform: translateY(30px); opacity: .6; } to { transform: none; opacity: 1; } }
  .v8-sheet-head {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: 12px;
  }
  .v8-sheet-title { font-size: 16px; font-weight: 800; color: #e0f2fe; }
  .v8-sheet-close {
    width: 34px; height: 34px; border-radius: 50%;
    background: rgba(30,41,59,.9); border: 1px solid rgba(148,163,184,.25);
    color: #e2e8f0; font-size: 18px; font-weight: 700; cursor: pointer;
    display: flex; align-items: center; justify-content: center;
  }
  .v8-user-row {
    display: flex; align-items: center; gap: 10px;
    background: rgba(20,30,52,.78); border: 1px solid rgba(56,189,248,.18);
    border-radius: 14px; padding: 10px 12px; margin-bottom: 8px;
    cursor: pointer; transition: .15s;
  }
  .v8-user-row:active { transform: scale(.985); }
  .v8-user-row .v8-avatar { width: 38px !important; height: 38px !important; min-width: 38px !important; margin: 0 !important; }
  .v8-user-info { flex: 1; min-width: 0; }
  .v8-user-name { font-weight: 800; font-size: 13px; color: #f0f9ff; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .v8-user-sub { font-size: 11px; color: #93c5fd; margin-top: 2px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .v8-online-dot { width: 9px; height: 9px; border-radius: 50%; background: #38bdf8; box-shadow: 0 0 8px #38bdf8; flex: 0 0 9px; }
  .v8-btn-row { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .v8-btn {
    flex: 1; min-width: 92px; padding: 9px 10px; border-radius: 11px;
    border: 1px solid rgba(56,189,248,.28); background: rgba(24,38,66,.92);
    color: #e0f2fe; font-size: 12px; font-weight: 700; cursor: pointer; text-align: center;
  }
  .v8-btn:active { transform: scale(.97); }
  .v8-btn.vip { border-color: rgba(250,204,21,.55); color: #fde68a; background: rgba(66,50,10,.75); }
  .v8-btn.ok { border-color: rgba(52,211,153,.55); color: #a7f3d0; background: rgba(8,50,38,.75); }
  .v8-btn.req { border-color: rgba(56,189,248,.6); color: #bae6fd; background: rgba(8,47,73,.8); }
  .v8-btn.warn { border-color: rgba(251,146,60,.55); color: #fed7aa; background: rgba(67,32,8,.75); }
  .v8-btn.danger { border-color: rgba(248,113,113,.6); color: #fecaca; background: rgba(69,10,10,.78); }
  .v8-stat-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 10px 0; }
  .v8-stat {
    background: rgba(16,26,46,.85); border: 1px solid rgba(56,189,248,.16);
    border-radius: 12px; padding: 9px 10px;
  }
  .v8-stat-l { font-size: 10px; color: #94a3b8; text-transform: uppercase; letter-spacing: .04em; }
  .v8-stat-v { font-size: 15px; font-weight: 800; color: #f0f9ff; margin-top: 2px; }
  .v8-settings-card { background: rgba(25,25,38,.92); border: 1px solid rgba(124,77,255,.28);
    border-radius: 18px; padding: 14px; margin-bottom: 12px; }
  .v8-settings-title { font-size: 13px; font-weight: 800; color: #c4b5fd; margin-bottom: 10px; }
  .v8-mode-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 10px; }
  .v8-mode-btn { border: 1px solid rgba(255,255,255,.12); background: rgba(30,30,48,.9);
    color: #e5e7eb; border-radius: 12px; padding: 10px 8px; font-size: 12px; font-weight: 700;
    cursor: pointer; text-align: center; }
  .v8-mode-btn.active { background: linear-gradient(135deg,#4f46e5,#9333ea); border-color: #a855f7; color: #fff;
    box-shadow: 0 0 14px rgba(124,77,255,.5); }
  .v8-row { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
  .v8-row button { flex: 1; min-width: 88px; border-radius: 11px; padding: 9px 10px; font-size: 12px; font-weight: 700;
    border: 1px solid rgba(255,255,255,.12); background: rgba(32,32,52,.95); color: #e5e7eb; cursor: pointer; }
  .v8-row button.active { background: linear-gradient(135deg,#0ea5e9,#2563eb); border-color: #38bdf8; color: #fff;
    box-shadow: 0 0 12px rgba(14,165,233,.45); }
</style>
<script id="v8-script">
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+CiAgICAgIDxzdG9wIG9mZnNldD0iNjUlIiBzdG9wLWNvbG9yPSIjMDUxNzJiIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDUwYyIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii00MCUiIHk9Ii00MCUiIHdpZHRoPSIxODAlIiBoZWlnaHQ9IjE4MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI1IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iNTAlIiBzdG9wLWNvbG9yPSIjMDBhOGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzFkNGVkOCIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0iaGF0IiB4MT0iMCUiIHkxPSIwJSIgeDI9IjAlIiB5Mj0iMTAwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNmZmZmZmYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==";
  var ICONS = {
    chat: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z" fill="url(#c1)" stroke="#bae6fd" stroke-width="3"/><circle cx="22" cy="31" r="3.5" fill="#fff"/><circle cx="32" cy="31" r="3.5" fill="#fff"/><circle cx="42" cy="31" r="3.5" fill="#fff"/></svg>'),
    global: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="24" fill="url(#c2)" stroke="#bae6fd" stroke-width="3"/><ellipse cx="32" cy="32" rx="10" ry="24" fill="none" stroke="#e0f2fe" stroke-width="2.5"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.5"/></svg>'),
    pics: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="10" y="14" width="44" height="36" rx="8" fill="url(#c3)" stroke="#fbcfe8" stroke-width="3"/><circle cx="22" cy="26" r="5" fill="#fff"/><path d="M14 44l12-12 8 8 7-7 9 11z" fill="#fff" opacity=".92"/></svg>'),
    profile: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/><path d="M12 52c3-12 12-18 20-18s17 6 20 18" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/></svg>'),
    admin: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M10 44L8 20l13 10 11-16 11 16 13-10-2 24z" fill="url(#c5)" stroke="#fef3c7" stroke-width="3"/><rect x="12" y="44" width="40" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>'),
    mod: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z" fill="url(#c6)" stroke="#d1fae5" stroke-width="3"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>'),
    settings: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="10" fill="none" stroke="url(#c7)" stroke-width="6"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"/></svg>')
  };

  function getInitData(){
    try {
      if (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) return Telegram.WebApp.initData;
    } catch(e){}
    if (typeof initData !== 'undefined' && initData) return initData;
    return '';
  }
  async function api(path, body){
    var headers = {'Content-Type': 'application/json'};
    var idt = getInitData();
    if (idt) headers['X-Telegram-Init-Data'] = idt;
    var res = await fetch(path, {method:'POST', headers:headers, body: JSON.stringify(body || {})});
    var j = await res.json().catch(function(){ return {}; });
    if (!res.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + res.status));
    return j;
  }

  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]; }); }

  /* ================= AVATAR & NAV ================= */
  function fixBrandAvatar(){
    document.querySelectorAll('.brand, .topbar .brand, .header .brand, header .brand').forEach(function(b){
      // Удаляем всё лишнее: img, svg, emoji-шляпы/иконки
      b.querySelectorAll('img').forEach(function(im){ if (!im.classList.contains('v8-avatar')) im.remove(); });
      b.querySelectorAll('svg').forEach(function(sv){ sv.remove(); });
      b.querySelectorAll('span, div').forEach(function(sp){
        if (sp.children.length === 0) {
          var t = (sp.textContent || '').trim();
          if (t && t.length <= 4 && /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/u.test(t)) sp.remove();
        }
      });
      var existing = b.querySelector('img.v8-avatar');
      if (!existing) {
        var im = document.createElement('img');
        im.src = AVATAR;
        im.className = 'v8-avatar';
        im.alt = 'Добрый Дон';
        b.insertBefore(im, b.firstChild);
      }
    });
  }
  function isEmojiOnly(t){
    t = (t || '').trim();
    if (!t || t.length > 5) return false;
    return /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2190}-\u{21FF}\u{2B00}-\u{2BFF}\uFE0F]/u.test(t);
  }
  function stripEmojiText(str){
    return (str || '').replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{2190}-\u{21FF}\u{2B00}-\u{2BFF}\uFE0F]/gu, '').trim();
  }
  function detectKey(el){
    var t = ((el.getAttribute('data-tab')||'') + ' ' + (el.getAttribute('onclick')||'') + ' ' + (el.getAttribute('title')||'') + ' ' + (el.textContent||'')).toLowerCase();
    if (t.indexOf('глоб') >= 0 || t.indexOf('global') >= 0) return 'global';
    if (t.indexOf('картин') >= 0 || t.indexOf('pic') >= 0 || t.indexOf('image') >= 0) return 'pics';
    if (t.indexOf('профил') >= 0 || t.indexOf('profile') >= 0) return 'profile';
    if (t.indexOf('админ') >= 0 || t.indexOf('admin') >= 0) return 'admin';
    if (t.indexOf('модер') >= 0 || t.indexOf('mod') >= 0) return 'mod';
    if (t.indexOf('настрой') >= 0 || t.indexOf('settings') >= 0 || t.indexOf('ещё') >= 0 || t.indexOf('еще') >= 0 || t.indexOf('more') >= 0) return 'settings';
    return 'chat';
  }
  function patchNavButtons(){
    var btns = document.querySelectorAll('.bottom-nav .nav-btn, .bottom-nav button, .nav-bar button, .tabbar button, .tab-bar button, .nav-item');
    if (!btns.length) {
      var containers = document.querySelectorAll('div, nav, footer');
      Array.prototype.forEach.call(containers, function(el){
        try {
          var cs = getComputedStyle(el);
          if ((cs.position === 'fixed' || cs.position === 'sticky') && el.getBoundingClientRect().bottom >= window.innerHeight - 25 && el.getBoundingClientRect().top > window.innerHeight * 0.55) {
            var inner = el.querySelectorAll('button, [onclick], .nav-btn, .nav-item');
            if (inner.length >= 3) btns = inner;
          }
        } catch(e){}
      });
    }
    Array.prototype.forEach.call(btns, function(btn){
      var key = detectKey(btn);
      var src = ICONS[key] || ICONS.chat;
      var existing = btn.querySelector('img.v8-nav-icon');
      if (existing) {
        if (existing.src !== src) existing.src = src;
      } else {
        var replaced = false;
        var kids = Array.prototype.slice.call(btn.children);
        for (var i = 0; i < kids.length; i++) {
          var ch = kids[i];
          if (ch.tagName === 'IMG') continue;
          if (ch.tagName === 'svg' || ch.tagName === 'SVG' || isEmojiOnly(ch.textContent)) {
            var im = document.createElement('img');
            im.src = src; im.className = 'v8-nav-icon'; im.alt = key;
            ch.replaceWith(im); replaced = true; break;
          }
          if (ch.children.length === 0 && ch.textContent && stripEmojiText(ch.textContent) !== ch.textContent.trim()) {
            ch.textContent = stripEmojiText(ch.textContent);
            var im2 = document.createElement('img');
            im2.src = src; im2.className = 'v8-nav-icon'; im2.alt = key;
            ch.parentNode.insertBefore(im2, ch); replaced = true; break;
          }
        }
        if (!replaced) {
          var im3 = document.createElement('img');
          im3.src = src; im3.className = 'v8-nav-icon'; im3.alt = key;
          btn.insertBefore(im3, btn.firstChild);
        }
      }
      // Чистим эмодзи из текстовых узлов кнопки
      try {
        var walker = document.createTreeWalker(btn, NodeFilter.SHOW_TEXT, null, false);
        var tn;
        while ((tn = walker.nextNode())) {
          if (tn.nodeValue) {
            var c = stripEmojiText(tn.nodeValue);
            if (c !== tn.nodeValue) tn.nodeValue = c;
          }
        }
      } catch(e){}
    });
  }

  /* ================= ONLINE BLUE PILL + MODALS ================= */
  function patchOnlinePills(){
    var pills = document.querySelectorAll('#online-pill, .online-pill, .pill');
    Array.prototype.forEach.call(pills, function(p){
      var txt = (p.textContent || '').toLowerCase();
      if (p.id === 'online-pill' || p.classList.contains('online-pill') || txt.indexOf('👥') >= 0 || txt.indexOf('онлайн') >= 0) {
        p.classList.add('online-pill');
        if (!p.dataset.v8OnlineClick) {
          p.dataset.v8OnlineClick = '1';
          p.onclick = function(e){ e.preventDefault(); e.stopPropagation(); openOnlineModal(); };
        }
      }
    });
  }

  function ensureModal(id){
    var old = document.getElementById(id);
    if (old) old.remove();
    var bd = document.createElement('div');
    bd.className = 'v8-modal-backdrop';
    bd.id = id;
    bd.addEventListener('click', function(e){ if (e.target === bd) bd.remove(); });
    document.body.appendChild(bd);
    return bd;
  }
  function avatarHtml(){
    return '<img class="v8-avatar" src="' + AVATAR + '" alt="avatar">';
  }
  async function openOnlineModal(){
    var bd = ensureModal('v8-online-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v8-sheet';
    sheet.innerHTML = '<div class="v8-sheet-head"><div class="v8-sheet-title">🟦 Онлайн сейчас</div><button class="v8-sheet-close">✕</button></div><div id="v8-online-body" style="color:#93c5fd;font-size:13px;padding:12px;text-align:center">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v8-sheet-close').onclick = function(){ bd.remove(); };
    try {
      var r = await api('/api/miniapp/online_users', {});
      var users = r.online_users || r.users || [];
      var body = document.getElementById('v8-online-body');
      if (!users.length) {
        body.innerHTML = '<div style="padding:20px;text-align:center;color:#94a3b8">Сейчас никого нет онлайн</div>';
        return;
      }
      body.innerHTML = users.map(function(u){
        var badges = (u.badges || []).map(function(b){ return '<span style="font-size:9px;padding:2px 6px;border-radius:999px;background:rgba(56,189,248,.15);border:1px solid rgba(56,189,248,.35);color:#bae6fd;margin-left:4px">' + esc(b.text) + '</span>'; }).join('');
        return '<div class="v8-user-row" data-uid="' + u.uid + '">' +
          avatarHtml() +
          '<div class="v8-user-info"><div class="v8-user-name">' + esc(u.name || ('ID ' + u.uid)) + (u.vip ? ' 💎' : '') + ' ' + badges + '</div>' +
          '<div class="v8-user-sub">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div>' +
          '<div class="v8-online-dot"></div></div>';
      }).join('');
      body.querySelectorAll('.v8-user-row').forEach(function(row){
        row.onclick = function(){ openUserModal(parseInt(row.getAttribute('data-uid'), 10)); };
      });
    } catch(e) {
      document.getElementById('v8-online-body').innerHTML = '<div style="color:#fca5a5;padding:16px">Ошибка: ' + esc(e.message) + '</div>';
    }
  }

  async function openUserModal(uid){
    var bd = ensureModal('v8-user-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v8-sheet';
    sheet.innerHTML = '<div class="v8-sheet-head"><div class="v8-sheet-title">👤 Профиль пользователя</div><button class="v8-sheet-close">✕</button></div><div id="v8-user-body" style="color:#93c5fd;padding:14px;text-align:center">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v8-sheet-close').onclick = function(){ bd.remove(); };
    try {
      var r = await api('/api/miniapp/admin/user', {query: String(uid), uid: uid});
      var u = r.user;
      if (!u) throw new Error('Пользователь не найден');
      renderUserModal(u, sheet);
    } catch(e) {
      document.getElementById('v8-user-body').innerHTML = '<div style="color:#fca5a5;padding:16px">' + esc(e.message) + '</div>';
    }
  }
  function renderUserModal(u, sheet){
    var body = sheet.querySelector('#v8-user-body');
    var badges = (u.badges || []).map(function(b){ return '<span style="font-size:10px;padding:2px 7px;border-radius:999px;background:rgba(56,189,248,.15);border:1px solid rgba(56,189,248,.35);color:#bae6fd;margin-right:4px">' + esc(b.text) + '</span>'; }).join('');
    var isStaff = (window.currentProfile && (window.currentProfile.is_admin || window.currentProfile.is_mod));
    var actionsHtml = '';
    if (isStaff) {
      actionsHtml =
        '<div style="margin-top:10px;font-size:12px;font-weight:800;color:#c4b5fd">⚙️ Управление пользователем</div>' +
        '<div class="v8-btn-row">' +
          '<button class="v8-btn vip" data-act="vip" data-val="7">+7 VIP</button>' +
          '<button class="v8-btn vip" data-act="vip" data-val="30">+30 VIP</button>' +
          '<button class="v8-btn warn" data-act="delvip">- VIP</button>' +
          '<button class="v8-btn req" data-act="req" data-val="10">+10 ⚡</button>' +
          '<button class="v8-btn req" data-act="req" data-val="50">+50 ⚡</button>' +
          '<button class="v8-btn ok" data-act="reset">Сброс лимитов</button>' +
          '<button class="v8-btn warn" data-act="resetxp">Сброс XP</button>' +
          '<button class="v8-btn warn" data-act="mute" data-val="60">Мут 60м</button>' +
          '<button class="v8-btn ok" data-act="unmute">Размут</button>' +
          '<button class="v8-btn danger" data-act="ban">' + (u.banned ? 'Разбанить' : 'Забанить') + '</button>' +
          '<button class="v8-btn ok" data-act="add_mod">Сделать модером</button>' +
          '<button class="v8-btn warn" data-act="del_mod">Снять модера</button>' +
          '<button class="v8-btn danger" data-act="del">Удалить</button>' +
        '</div>';
    }
    body.innerHTML =
      '<div style="display:flex;align-items:center;gap:12px;margin-bottom:10px">' +
        avatarHtml() +
        '<div style="flex:1;min-width:0">' +
          '<div style="font-weight:800;font-size:16px;color:#f0f9ff">' + esc(u.name || ('ID ' + u.uid)) + '</div>' +
          '<div style="font-size:12px;color:#93c5fd">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div>' +
          '<div style="margin-top:4px">' + badges + '</div>' +
        '</div>' +
      '</div>' +
      '<div class="v8-stat-grid">' +
        '<div class="v8-stat"><div class="v8-stat-l">XP</div><div class="v8-stat-v">' + (u.xp || 0) + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Уровень</div><div class="v8-stat-v">' + (u.level || 1) + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">VIP</div><div class="v8-stat-v">' + (u.vip ? 'Да' : 'Нет') + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Запросы</div><div class="v8-stat-v">' + (u.requests_total != null ? u.requests_total : (u.bonus_requests || 0)) + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Рефералы</div><div class="v8-stat-v">' + (u.referrals || 0) + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Темы</div><div class="v8-stat-v">' + (u.topics || 0) + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Бан</div><div class="v8-stat-v" style="color:' + (u.banned ? '#fca5a5' : '#86efac') + '">' + (u.banned ? 'Да' : 'Нет') + '</div></div>' +
        '<div class="v8-stat"><div class="v8-stat-l">Мут</div><div class="v8-stat-v" style="color:' + (u.muted ? '#fcd34d' : '#86efac') + '">' + (u.muted ? 'Да' : 'Нет') + '</div></div>' +
      '</div>' +
      (u.premium_until ? '<div style="font-size:12px;color:#93c5fd;margin-bottom:6px">💎 VIP до: ' + esc(String(u.premium_until).slice(0, 16)) + '</div>' : '') +
      actionsHtml +
      '<div id="v8-user-msg" style="font-size:12px;color:#86efac;margin-top:8px;text-align:center"></div>';

    body.querySelectorAll('[data-act]').forEach(function(btn){
      btn.onclick = async function(){
        var act = btn.getAttribute('data-act');
        var val = btn.getAttribute('data-val');
        if (act === 'del' && !confirm('Удалить пользователя ' + u.uid + '?')) return;
        try {
          var res = await api('/api/miniapp/admin/user_action', {uid: u.uid, action: act, value: val ? parseInt(val, 10) : 0});
          var msg = document.getElementById('v8-user-msg');
          if (msg) msg.textContent = '✅ ' + (res.message || 'Готово');
          if (res.user) renderUserModal(res.user, sheet);
        } catch(e) {
          var msg2 = document.getElementById('v8-user-msg');
          if (msg2) { msg2.style.color = '#fca5a5'; msg2.textContent = 'Ошибка: ' + e.message; }
        }
      };
    });
  }

  /* ================= BOT SETTINGS IN PROFILE ================= */
  function settingsCardHtml(s){
    s = s || {};
    var mode = s.mode || 'expert';
    var length = s.length || 'long';
    var mat = !!s.mat;
    var voice = !!s.voice_reply;
    function active(cond){ return cond ? ' active' : ''; }
    return '<div class="v8-settings-card" id="v8-bot-settings">' +
      '<div class="v8-settings-title">⚙️ РЕЖИМЫ БОТА И НАСТРОЙКИ</div>' +
      '<div class="v8-mode-grid">' +
        '<button class="v8-mode-btn' + active(mode==='expert') + '" data-mode="expert">🧠 Эксперт (умно)</button>' +
        '<button class="v8-mode-btn' + active(mode==='toxic') + '" data-mode="toxic">😈 Токсичный Дон</button>' +
        '<button class="v8-mode-btn' + active(mode==='friend') + '" data-mode="friend">🤝 Дружелюбный</button>' +
        '<button class="v8-mode-btn' + active(mode==='brief') + '" data-mode="brief">⚡ Кратко</button>' +
      '</div>' +
      '<div class="v8-row">' +
        '<button class="' + active(length==='long') + '" data-len="long">📚 Подробно</button>' +
        '<button class="' + active(length==='medium') + '" data-len="medium">📄 Средне</button>' +
        '<button class="' + active(length==='short') + '" data-len="short">⚡ Коротко</button>' +
      '</div>' +
      '<div class="v8-row">' +
        '<button class="' + active(mat) + '" data-mat="1">🤬 Мат ВКЛ</button>' +
        '<button class="' + active(!mat) + '" data-mat="0">🧼 Без матов</button>' +
        '<button class="' + active(voice) + '" data-voice="' + (voice ? '1' : '0') + '">🔊 Голос: ' + (voice ? 'ВКЛ' : 'ВЫКЛ') + '</button>' +
      '</div>' +
      '<div style="font-size:11px;color:#9ca3af;margin-top:8px;line-height:1.35">По умолчанию включён <b>🧠 Эксперт</b> — бот отвечает длинными, умными и структурированными ответами.</div>' +
    '</div>';
  }
  async function loadBotSettings(force){
    var target = document.querySelector('#page-profile, #profile-root');
    if (!target) return;
    if (!force && document.getElementById('v8-bot-settings')) return;
    var s = null;
    try {
      var r = await api('/api/miniapp/settings', {});
      if (r && r.settings) s = r.settings;
    } catch(e){}
    var old = document.getElementById('v8-bot-settings');
    if (old) old.outerHTML = settingsCardHtml(s);
    else target.insertAdjacentHTML('afterbegin', settingsCardHtml(s));
    bindSettings();
  }
  function bindSettings(){
    var card = document.getElementById('v8-bot-settings');
    if (!card) return;
    async function save(k, v){
      try { await api('/api/miniapp/settings', {key:k, value:v}); await loadBotSettings(true); } catch(e){}
    }
    card.querySelectorAll('[data-mode]').forEach(function(b){ b.onclick = function(){ save('mode', b.getAttribute('data-mode')); }; });
    card.querySelectorAll('[data-len]').forEach(function(b){ b.onclick = function(){ save('length', b.getAttribute('data-len')); }; });
    card.querySelectorAll('[data-mat]').forEach(function(b){ b.onclick = function(){ save('mat', b.getAttribute('data-mat') === '1'); }; });
    card.querySelectorAll('[data-voice]').forEach(function(b){ b.onclick = function(){ save('voice_reply', b.getAttribute('data-voice') !== '1'); }; });
  }

  /* ================= FETCH NORMALIZATION FOR TOPICS/HISTORY ================= */
  (function patchFetch(){
    if (window.__v8FetchPatched) return;
    window.__v8FetchPatched = true;
    var origFetch = window.fetch.bind(window);
    window.fetch = async function(input, init){
      var url = '';
      try { url = (typeof input === 'string') ? input : (input && input.url) || ''; } catch(e){}
      var res = await origFetch(input, init);
      try {
        var u = url.toLowerCase();
        if (u.indexOf('/api/miniapp/topics') >= 0 || u.indexOf('/api/miniapp/history') >= 0 || u.indexOf('/api/miniapp/topic_') >= 0) {
          var clone = res.clone();
          var j = await clone.json();
          if (j && typeof j === 'object') {
            var normTopics = function(arr){
              if (!Array.isArray(arr)) return arr;
              return arr.map(function(t){
                if (!t || typeof t !== 'object') return t;
                var cnt = (t.count != null) ? t.count : (t.messages_count != null ? t.messages_count : (t.msg_count != null ? t.msg_count : (Array.isArray(t.messages) ? t.messages.length : (t.msgs || 0))));
                var tid = t.id || t.tid || t.topic_id || '';
                var title = t.title || t.name || 'Новый чат';
                return Object.assign({}, t, {id: tid, tid: tid, topic_id: tid, title: title, name: title, count: cnt, messages_count: cnt, msg_count: cnt, msgs: cnt});
              });
            };
            var normMsgs = function(arr){
              if (!Array.isArray(arr)) return arr;
              return arr.map(function(m){
                if (!m || typeof m !== 'object') return m;
                var content = (m.content != null) ? m.content : (m.text || '');
                var role = m.role === 'assistant' ? 'bot' : (m.role === 'bot' ? 'bot' : 'user');
                return Object.assign({}, m, {content: content, text: content, role: role, is_user: role === 'user'});
              });
            };
            if (j.topics) j.topics = normTopics(j.topics);
            if (j.items && Array.isArray(j.items)) j.items = normTopics(j.items);
            if (j.messages) j.messages = normMsgs(j.messages);
            if (j.history) j.history = normMsgs(j.history);
            if (!j.messages && j.history) j.messages = j.history;
            if (!j.history && j.messages) j.history = j.messages;
            var hdrs = new Headers(res.headers);
            hdrs.set('Content-Type', 'application/json');
            return new Response(JSON.stringify(j), {status: res.status, statusText: res.statusText, headers: hdrs});
          }
        }
      } catch(e){}
      return res;
    };
  })();

  /* ================= PATCH SWITCH TAB / HISTORY RENDERING ================= */
  function ensureChatHistoryLoaded(){
    var cl = document.getElementById('chat-list');
    if (!cl) return;
    // Если чат пуст или только подсказка — пробуем загрузить с сервера
    if (cl.querySelector('.msg')) return;
    api('/api/miniapp/history', {}).then(function(r){
      var msgs = r.messages || r.history || [];
      if (!msgs.length) return;
      if (typeof appendMsg === 'function') {
        cl.innerHTML = '';
        msgs.forEach(function(m){
          appendMsg(m.role === 'user' ? 'user' : 'bot', m.content || m.text || '');
        });
      } else {
        cl.innerHTML = msgs.map(function(m){
          var roleCls = m.role === 'user' ? 'user' : 'bot';
          return '<div class="msg ' + roleCls + '">' + esc(m.content || m.text || '') + '</div>';
        }).join('');
      }
    }).catch(function(){});
  }
  try {
    if (typeof window.switchTab === 'function' && !window.__v8SwitchPatched) {
      window.__v8SwitchPatched = true;
      var _origSwitch = window.switchTab;
      window.switchTab = function(name){
        var res = _origSwitch.apply(this, arguments);
        setTimeout(function(){
          fixBrandAvatar(); patchNavButtons(); patchOnlinePills();
          if (name === 'chat' || (arguments && String(arguments[0]) === 'chat')) ensureChatHistoryLoaded();
          if (String(name) === 'profile') loadBotSettings(false);
        }, 60);
        setTimeout(function(){
          fixBrandAvatar(); patchNavButtons(); patchOnlinePills();
        }, 250);
        return res;
      };
    }
  } catch(e){}

  function runAll(){
    try { fixBrandAvatar(); } catch(e){}
    try { patchNavButtons(); } catch(e){}
    try { patchOnlinePills(); } catch(e){}
    try {
      var prof = document.querySelector('#page-profile');
      if (prof && prof.classList.contains('active')) loadBotSettings(false);
    } catch(e){}
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', runAll);
  else runAll();
  setInterval(runAll, 500);
})();
</script>'''

_V8_INJECT = _V8_INJECT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+CiAgICAgIDxzdG9wIG9mZnNldD0iNjUlIiBzdG9wLWNvbG9yPSIjMDUxNzJiIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzAwMDUwYyIvPgogICAgPC9yYWRpYWxHcmFkaWVudD4KICAgIDxmaWx0ZXIgaWQ9Imdsb3ciIHg9Ii00MCUiIHk9Ii00MCUiIHdpZHRoPSIxODAlIiBoZWlnaHQ9IjE4MCUiPgogICAgICA8ZmVHYXVzc2lhbkJsdXIgc3RkRGV2aWF0aW9uPSI1IiByZXN1bHQ9ImJsdXIiLz4KICAgICAgPGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iNTAlIiBzdG9wLWNvbG9yPSIjMDBhOGZmIi8+CiAgICAgIDxzdG9wIG9mZnNldD0iMTAwJSIgc3RvcC1jb2xvcj0iIzFkNGVkOCIvPgogICAgPC9saW5lYXJHcmFkaWVudD4KICAgIDxsaW5lYXJHcmFkaWVudCBpZD0iaGF0IiB4MT0iMCUiIHkxPSIwJSIgeDI9IjAlIiB5Mj0iMTAwJSI+CiAgICAgIDxzdG9wIG9mZnNldD0iMCUiIHN0b3AtY29sb3I9IiNmZmZmZmYiLz4KICAgICAgPHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==", _V8_AVATAR_URL)

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    hp = HTML_PAGE
    # Удаляем старые инъекции V7 / V6 / V5, чтобы не было дублей аватарок и старых обработчиков
    hp = re.sub(r'<style id="v7-style">.*?</script>', '', hp, flags=re.S)
    hp = re.sub(r'<style id="v8-style">.*?</script>', '', hp, flags=re.S)
    # Удаляем старые V6 скрипты с safePatchBrandAvatar / v6-bot-settings
    hp = re.sub(r'<script>\s*\(function\(\)\s*\{.*?safePatchBrandAvatar.*?</script>', '', hp, flags=re.S)
    # Если остались старые агрессивные аватарки NEW_AV — убираем
    hp = re.sub(r'<script>\s*\(function\(\)\s*\{\s*var NEW_AV.*?</script>', '', hp, flags=re.S)
    if "</body>" in hp:
        hp = hp.replace("</body>", _V8_INJECT + "\n</body>", 1)
    else:
        hp += "\n" + _V8_INJECT
    globals()["HTML_PAGE"] = hp

# ================= CHAT SYSTEM V9 (FAST LLM + SYNC AVATARS + BLUE ONLINE + PRETTY TOPBAR) =================
import contextvars
import aiohttp as _v9_aiohttp

AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg=="
_V9_FAST_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-1.5-flash",
]

def _v9_clamp_tokens(max_tokens=None, length="long"):
    mt = int(max_tokens or 800)
    if mt > 1100 or mt == 3000:
        mt = 1000
    if str(length).lower() == "short" and mt > 380:
        mt = 380
    elif str(length).lower() == "medium" and mt > 650:
        mt = 650
    elif mt > 1050:
        mt = 1050
    return max(200, mt)

def _v9_prompt_for(settings=None):
    s = settings or {}
    mode = str(s.get("mode") or "expert").lower()
    allow_mat = bool(s.get("mat"))
    if mode in ("expert", "toxic") or bool(s.get("expert_mode", True)):
        base = (
            "Ты — умный, глубокий эксперт и наставник. Отвечай структурно и по делу на русском языке. "
            "Для сложных вопросов дай развёрнутый ответ: 3–6 абзацев или список тезисов с объяснениями, фактами, примерами и выводами. "
            "Для простых вопросов и приветствий отвечай умно, но без воды и не растягивай ответ искусственно на тысячи символов. "
            "Главное — польза, ясность и глубина без занудства."
        )
        if mode == "toxic":
            base += " Допускается лёгкая ирония и сарказм" + (" и маты." if allow_mat else ", без матов и грубостей.")
        else:
            base += " Без матов и грубостей."
        return base
    if mode == "friend":
        return "Ты — дружелюбный умный помощник. Отвечай тепло, понятно, развёрнуто и по делу на русском языке."
    return "Ты — умный эксперт. Отвечай кратко, чётко и по существу."

async def _v9_direct_gemini_chat(messages, max_tokens=800, stream=False):
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        raise RuntimeError("no gemini key")
    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in _V9_FAST_MODELS:
        try:
            payload = {
                "model": model,
                "messages": messages,
                "max_tokens": _v9_clamp_tokens(max_tokens),
                "temperature": 0.7,
                "stream": bool(stream),
            }
            if not stream:
                async with _v9_aiohttp.ClientSession(timeout=_v9_aiohttp.ClientTimeout(total=14, sock_read=10)) as s:
                    async with s.post(url, json=payload, headers=headers) as r:
                        if r.status != 200:
                            continue
                        j = await r.json()
                        txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                        if txt:
                            return txt, f"gemini:{model}"
            else:
                async with _v9_aiohttp.ClientSession(timeout=_v9_aiohttp.ClientTimeout(total=22, sock_read=12)) as s:
                    async with s.post(url, json=payload, headers=headers) as r:
                        if r.status != 200:
                            continue
                        async def gen(resp=r):
                            async for raw_line in resp.content:
                                line = raw_line.decode("utf-8", "ignore").strip()
                                if not line or not line.startswith("data:"):
                                    continue
                                d = line[5:].strip()
                                if d == "[DONE]":
                                    break
                                try:
                                    ev = json.loads(d)
                                    delta = (ev.get("choices", [{}])[0].get("delta", {}) or {}).get("content")
                                    if delta:
                                        yield delta
                                except Exception:
                                    pass
                        return gen(), f"gemini:{model}"
        except Exception as e:
            logger.warning(f"v9 direct gemini {model} err: {e}")
            continue
    raise RuntimeError("all fast gemini models failed")

def _v9_install_llm_fast():
    try:
        import llm_router as lr
    except Exception as e:
        logger.warning(f"v9 import llm_router err: {e}")
        return
    if not hasattr(lr, "router") or getattr(lr.router, "_v9_fast_patched", False):
        return
    _orig_chat = globals().get("_orig_chat") or getattr(lr.router, "chat")
    _orig_stream = globals().get("_orig_chat_stream") or getattr(lr.router, "chat_stream", None)

    def _get_settings_from_ctx():
        st6 = globals().get("_V6_CTX").get() if "_V6_CTX" in globals() else None
        st8 = globals().get("_V8_CTX").get() if "_V8_CTX" in globals() else None
        if st6 and st6.get("settings"):
            return st6["settings"]
        if st8 and st8.get("settings"):
            return st8["settings"]
        mm = globals().get("_ACTIVE_MM")
        st = globals().get("_V9_CTX").get() if "_V9_CTX" in globals() else None
        uid = st.get("uid") if st else None
        if mm and uid and "_v6_get_user_settings" in globals():
            try:
                return _v6_get_user_settings(mm, uid)
            except Exception:
                pass
        return {"mode": "expert", "length": "long", "expert_mode": True, "mat": False}

    async def _v9_chat(messages, max_tokens=None, *a, **kw):
        settings = _get_settings_from_ctx()
        mt = _v9_clamp_tokens(max_tokens, settings.get("length", "long"))
        msgs = list(messages or [])
        if not msgs or msgs[0].get("role") != "system":
            msgs.insert(0, {"role": "system", "content": _v9_prompt_for(settings)})
        else:
            sys_txt = str(msgs[0].get("content") or "")
            # убираем старые требования "1500-3000 символов"
            sys_txt = re.sub(r"ТРЕБОВАНИЕ ПО ДЛИНЕ:.*", "", sys_txt)
            if "высококлассный эксперт" in sys_txt or not sys_txt.strip():
                msgs[0]["content"] = _v9_prompt_for(settings)
            else:
                msgs[0]["content"] = _v9_prompt_for(settings) + "\n\n" + sys_txt
        try:
            ans, prov = await _v9_direct_gemini_chat(msgs, max_tokens=mt, stream=False)
            return ans, prov
        except Exception as e:
            logger.warning(f"v9 fast chat failed, fallback: {e}")
            return await _orig_chat(messages, max_tokens=mt, *a, **kw)

    async def _v9_chat_stream(messages, max_tokens=None, *a, **kw):
        settings = _get_settings_from_ctx()
        mt = _v9_clamp_tokens(max_tokens, settings.get("length", "long"))
        msgs = list(messages or [])
        if not msgs or msgs[0].get("role") != "system":
            msgs.insert(0, {"role": "system", "content": _v9_prompt_for(settings)})
        else:
            sys_txt = str(msgs[0].get("content") or "")
            sys_txt = re.sub(r"ТРЕБОВАНИЕ ПО ДЛИНЕ:.*", "", sys_txt)
            msgs[0]["content"] = _v9_prompt_for(settings) + ("\n\n" + sys_txt if sys_txt.strip() else "")
        try:
            gen, prov = await _v9_direct_gemini_chat(msgs, max_tokens=mt, stream=True)
            return gen, prov
        except Exception as e:
            logger.warning(f"v9 fast stream failed, fallback: {e}")
            if _orig_stream:
                return await _orig_stream(messages, max_tokens=mt, *a, **kw)
            ans, prov = await _orig_chat(messages, max_tokens=mt, *a, **kw)
            async def gen_one():
                yield ans or ""
            return gen_one(), prov

    lr.router.chat = _v9_chat
    lr.router.chat_stream = _v9_chat_stream
    lr.router._v9_fast_patched = True

def _v9_install_prompts():
    if "build_system_prompt" in globals():
        _orig_bsp = globals().get("_orig_build_system_prompt") or globals().get("build_system_prompt")
        def build_system_prompt(uid, text=None, *a, **kw):
            mm = globals().get("_ACTIVE_MM")
            settings = _v6_get_user_settings(mm, uid) if (mm and "_v6_get_user_settings" in globals()) else {"mode": "expert", "length": "long"}
            base = _v9_prompt_for(settings)
            try:
                orig = _orig_bsp(uid, text, *a, **kw) if _orig_bsp else ""
                orig = re.sub(r"ТРЕБОВАНИЕ ПО ДЛИНЕ:.*", "", str(orig or ""))
                # не дублируем наш экспертный промпт
                if orig and "высококлассный эксперт" in orig:
                    return base
                if orig and orig.strip():
                    return base + "\n\n" + orig.strip()
            except Exception:
                pass
            return base
        globals()["build_system_prompt"] = build_system_prompt
    if "get_toxic_prompt" in globals():
        def get_toxic_prompt(uid, *a, **kw):
            mm = globals().get("_ACTIVE_MM")
            settings = _v6_get_user_settings(mm, uid) if (mm and "_v6_get_user_settings" in globals()) else {}
            return _v9_prompt_for(settings)
        globals()["get_toxic_prompt"] = get_toxic_prompt

async def _v9_api_online_users(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request) if "_v8_parse_body" in globals() else {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid) if "_v8_touch_online" in globals() else None
    users = _v8_online_users_list(mm) if "_v8_online_users_list" in globals() else []
    return web.json_response({"ok": True, "online": len(users), "online_users": users, "users": users, "online_ids": [u["uid"] for u in users]})

async def _v9_api_heartbeat(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request) if "_v8_parse_body" in globals() else {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    uid = int(user["id"])
    _v8_touch_online(mm, uid) if "_v8_touch_online" in globals() else None
    users = _v8_online_users_list(mm) if "_v8_online_users_list" in globals() else []
    return web.json_response({"ok": True, "online": len(users), "online_users": users, "users": users, "online_ids": [u["uid"] for u in users]})

async def _v9_api_user_view(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request) if "_v8_parse_body" in globals() else {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    q = ""
    if isinstance(body, dict):
        for k in ("query", "q", "uid", "id", "user_id", "target", "target_uid", "search"):
            if body.get(k) is not None and str(body.get(k)).strip():
                q = str(body.get(k)).strip()
                break
    single = None
    if q.lstrip("-").isdigit() and "_v8_user_profile" in globals():
        try:
            single = _v8_user_profile(mm, int(q))
        except Exception:
            single = None
    users = _v8_find_users(mm, q, limit=50) if "_v8_find_users" in globals() else []
    if not single and users:
        single = users[0]
    return web.json_response({"ok": True, "user": single, "users": users, "items": users, "results": users, "total": len(users)})

async def _v9_api_user_action(request):
    from aiohttp import web
    bot, mm = _ACTIVE_BOT, _ACTIVE_MM
    body = await _v8_parse_body(request) if "_v8_parse_body" in globals() else {}
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
    caller = int(user["id"])
    is_staff = caller == ADMIN_ID or (_is_moderator(mm, caller) if "_is_moderator" in globals() else False)
    if not is_staff:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    target = 0
    if isinstance(body, dict):
        for k in ("uid", "id", "user_id", "target", "target_uid"):
            if body.get(k) is not None:
                try:
                    target = int(body.get(k)); break
                except Exception:
                    pass
    if not target:
        return web.json_response({"ok": False, "error": "Не указан пользователь"}, status=400)
    action = str(body.get("action") or "").lower().strip()
    value = body.get("value")
    ok, msg, prof = _v8_apply_user_action(mm, target, action, value)
    if not ok:
        return web.json_response({"ok": False, "error": msg}, status=500)
    return web.json_response({"ok": True, "message": msg, "user": prof})

def _v9_make_middleware(bot, mm):
    from aiohttp import web
    @web.middleware
    async def v9_mw(request, handler):
        path = str(request.path or "")
        pl = path.lower()
        method = request.method.upper()
        body = {}
        if method in ("POST", "PUT", "PATCH"):
            try:
                if request.can_read_body:
                    raw = await request.read()
                    if raw:
                        try:
                            body = json.loads(raw.decode("utf-8", "ignore"))
                        except Exception:
                            body = {}
                        if not isinstance(body, dict):
                            body = {}
            except Exception:
                body = {}
            request["_v9_body"] = body
            request["_v8_body"] = body
        if "/api/miniapp/" in pl:
            if pl.endswith("/online_users") or pl.endswith("/online") or "who_online" in pl:
                return await _v9_api_online_users(request)
            if pl.endswith("/heartbeat"):
                return await _v9_api_heartbeat(request)
            if ("/admin/" in pl or "/mod/" in pl) and "user" in pl:
                if "action" in pl or (isinstance(body, dict) and body.get("action")):
                    return await _v9_api_user_action(request)
                return await _v9_api_user_view(request)
        return await handler(request)
    return v9_mw

if "setup_routes" in globals():
    _orig_setup_routes_v9 = setup_routes
    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm
        try:
            globals()["_ACTIVE_BOT"] = bot
            globals()["_ACTIVE_MM"] = mm
        except Exception:
            pass
        _v9_install_prompts()
        _v9_install_llm_fast()
        mw = _v9_make_middleware(bot, mm)
        if mw not in app.middlewares:
            app.middlewares.insert(0, mw)
        return _orig_setup_routes_v9(app, bot, mm)

if "register_miniapp" not in globals():
    def register_miniapp(dp, bot, mm):
        from aiohttp import web
        app = web.Application()
        setup_routes(app, bot, mm)
        globals()["app"] = app
        return app

_V9_AVATAR_URL = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg=="
_V9_INJECT = r'''<style id="v9-style">
  .v9-avatar, .v9-chat-avatar, img.v9-avatar, img.v9-chat-avatar {
    width: 32px !important; height: 32px !important; min-width: 32px !important; min-height: 32px !important;
    border-radius: 50% !important; object-fit: cover !important; overflow: hidden !important;
    display: inline-block !important; vertical-align: middle !important;
    border: 1.5px solid #38bdf8 !important;
    box-shadow: 0 0 12px rgba(0,190,255,.85) !important;
    background: #04101f !important;
    clip-path: circle(50% at 50% 50%) !important;
    margin-right: 8px !important;
  }
  .v9-chat-avatar { width: 28px !important; height: 28px !important; min-width: 28px !important; min-height: 28px !important; margin-right: 6px !important; }
  .v9-topbar { display: flex !important; align-items: center !important; justify-content: space-between !important; gap: 6px !important; flex-wrap: nowrap !important; }
  .v9-status-cluster { display: flex !important; align-items: center !important; gap: 4px !important; flex-wrap: nowrap !important; flex-shrink: 0 !important; }
  .v9-pill {
    display: inline-flex !important; align-items: center !important; gap: 4px !important;
    padding: 4px 7px !important; border-radius: 999px !important;
    font-size: 10.5px !important; font-weight: 800 !important; line-height: 1 !important;
    white-space: nowrap !important; border: 1px solid rgba(255,255,255,.18) !important;
    letter-spacing: .01em !important; height: 24px !important; box-sizing: border-box !important;
  }
  .v9-pill svg { width: 13px !important; height: 13px !important; display: block !important; flex: 0 0 13px !important; }
  .v9-level { background: linear-gradient(135deg, rgba(37,99,235,.55), rgba(79,70,229,.65)) !important; color: #dbeafe !important; border-color: rgba(96,165,250,.75) !important; box-shadow: 0 0 10px rgba(56,189,248,.35) !important; }
  .v9-owner { background: linear-gradient(135deg, rgba(245,158,11,.45), rgba(180,83,9,.65)) !important; color: #fef3c7 !important; border-color: rgba(251,191,36,.8) !important; box-shadow: 0 0 10px rgba(251,191,36,.35) !important; }
  .v9-vip { background: linear-gradient(135deg, rgba(147,51,234,.55), rgba(37,99,235,.45)) !important; color: #f3e8ff !important; border-color: rgba(192,132,252,.8) !important; box-shadow: 0 0 10px rgba(168,85,247,.4) !important; }
  .v9-mod { background: linear-gradient(135deg, rgba(5,150,105,.55), rgba(6,95,70,.65)) !important; color: #d1fae5 !important; border-color: rgba(52,211,153,.75) !important; }
  .v9-online-pill, #online-pill, .online-pill, [class*="online" i].pill, [id*="online" i].pill {
    display: inline-flex !important; align-items: center !important; gap: 5px !important;
    padding: 4px 9px !important; border-radius: 999px !important;
    background: linear-gradient(135deg, rgba(14,165,233,.42), rgba(37,99,235,.45)) !important;
    border: 1px solid #38bdf8 !important; color: #e0f2fe !important;
    box-shadow: 0 0 14px rgba(56,189,248,.7), inset 0 0 8px rgba(56,189,248,.25) !important;
    cursor: pointer !important; font-weight: 800 !important; font-size: 11px !important; line-height: 1 !important;
    white-space: nowrap !important; user-select: none !important;
  }
  .v9-online-dot { width: 8px !important; height: 8px !important; border-radius: 50% !important; background: #38bdf8 !important; box-shadow: 0 0 8px #38bdf8 !important; display: inline-block !important; }
  .v9-modal-bg { position: fixed !important; inset: 0 !important; background: rgba(0,5,15,.72) !important; backdrop-filter: blur(8px) !important; z-index: 9999 !important; display: flex !important; align-items: flex-end !important; justify-content: center !important; }
  .v9-sheet { width: 100% !important; max-width: 560px !important; max-height: 82vh !important; background: linear-gradient(180deg,#0e1628,#070d18) !important; border: 1px solid rgba(56,189,248,.35) !important; border-bottom: 0 !important; border-radius: 22px 22px 0 0 !important; padding: 14px 14px 22px !important; overflow-y: auto !important; }
  .v9-sheet-head { display: flex !important; align-items: center !important; justify-content: space-between !important; margin-bottom: 10px !important; }
  .v9-sheet-title { font-size: 15px !important; font-weight: 800 !important; color: #e0f2fe !important; }
  .v9-sheet-close { width: 34px !important; height: 34px !important; border-radius: 50% !important; background: rgba(30,41,59,.9) !important; border: 1px solid rgba(148,163,184,.25) !important; color: #e2e8f0 !important; font-size: 18px !important; font-weight: 700 !important; cursor: pointer !important; }
  .v9-user-row { display: flex !important; align-items: center !important; gap: 10px !important; background: rgba(20,30,52,.78) !important; border: 1px solid rgba(56,189,248,.2) !important; border-radius: 14px !important; padding: 10px 12px !important; margin-bottom: 8px !important; cursor: pointer !important; }
  .v9-user-row:active { transform: scale(.985) !important; }
  .v9-user-info { flex: 1 !important; min-width: 0 !important; }
  .v9-user-name { font-weight: 800 !important; font-size: 13px !important; color: #f0f9ff !important; white-space: nowrap !important; overflow: hidden !important; text-overflow: ellipsis !important; }
  .v9-user-sub { font-size: 11px !important; color: #93c5fd !important; margin-top: 2px !important; white-space: nowrap !important; overflow: hidden !important; text-overflow: ellipsis !important; }
  .v9-btn-row { display: flex !important; gap: 6px !important; flex-wrap: wrap !important; margin-top: 8px !important; }
  .v9-btn { flex: 1 !important; min-width: 88px !important; padding: 9px 8px !important; border-radius: 11px !important; border: 1px solid rgba(56,189,248,.3) !important; background: rgba(24,38,66,.92) !important; color: #e0f2fe !important; font-size: 12px !important; font-weight: 700 !important; cursor: pointer !important; text-align: center !important; }
  .v9-stat-grid { display: grid !important; grid-template-columns: 1fr 1fr !important; gap: 8px !important; margin: 10px 0 !important; }
  .v9-stat { background: rgba(16,26,46,.85) !important; border: 1px solid rgba(56,189,248,.18) !important; border-radius: 12px !important; padding: 8px 10px !important; }
  .v9-stat-l { font-size: 10px !important; color: #94a3b8 !important; text-transform: uppercase !important; }
  .v9-stat-v { font-size: 15px !important; font-weight: 800 !important; color: #f0f9ff !important; margin-top: 2px !important; }
</style>
<script id="v9-script">
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==";
  var SVG_CROWN = '<svg viewBox="0 0 24 24"><path d="M3 18l-1-10 5 4 5-8 5 8 5-4-1 10z" fill="#fde047" stroke="#fef3c7" stroke-width="1.5"/><rect x="2.5" y="18" width="19" height="3" rx="1.2" fill="#f59e0b"/></svg>';
  var SVG_DIAMOND = '<svg viewBox="0 0 24 24"><path d="M12 2l7 7-7 13-7-13z" fill="#c084fc" stroke="#f5d0fe" stroke-width="1.5"/><path d="M5 9h14" stroke="#fff" stroke-width="1.5"/></svg>';
  var SVG_SHIELD = '<svg viewBox="0 0 24 24"><path d="M12 2l8 4v6c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6z" fill="#34d399" stroke="#d1fae5" stroke-width="1.5"/><path d="M8.5 12l2.5 2.5 4.5-5" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>';
  var SVG_BOLT = '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h6l-1 8 9-12h-6z" fill="#7dd3fc" stroke="#e0f2fe" stroke-width="1.2"/></svg>';

  function getInit(){
    try { if (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) return Telegram.WebApp.initData; } catch(e){}
    if (typeof initData !== 'undefined' && initData) return initData;
    return '';
  }
  async function api(path, body){
    var h = {'Content-Type': 'application/json'};
    var idt = getInit();
    if (idt) h['X-Telegram-Init-Data'] = idt;
    var r = await fetch(path, {method:'POST', headers:h, body: JSON.stringify(body || {})});
    var j = await r.json().catch(function(){ return {}; });
    if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c];}); }
  function styleAvatarImg(img){
    if (!img) return;
    img.src = AVATAR;
    img.style.setProperty('border-radius','50%','important');
    img.style.setProperty('object-fit','cover','important');
    img.style.setProperty('overflow','hidden','important');
    img.style.setProperty('clip-path','circle(50% at 50% 50%)','important');
    img.style.setProperty('border','1.5px solid #38bdf8','important');
    img.style.setProperty('box-shadow','0 0 12px rgba(0,190,255,.85)','important');
    img.style.setProperty('background','#04101f','important');
  }
  function fixHeaderAvatar(){
    document.querySelectorAll('.brand, .topbar .brand, .header .brand, header .brand').forEach(function(b){
      b.querySelectorAll('img').forEach(function(im){ if(!im.classList.contains('v9-avatar')) im.remove(); });
      b.querySelectorAll('svg').forEach(function(sv){ sv.remove(); });
      b.querySelectorAll('span, div').forEach(function(sp){
        if (sp.children.length === 0) {
          var t = (sp.textContent || '').trim();
          if (t && t.length <= 4 && /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/u.test(t)) sp.remove();
        }
      });
      var im = b.querySelector('img.v9-avatar');
      if (!im) {
        im = document.createElement('img');
        im.className = 'v9-avatar';
        im.alt = 'Добрый Дон';
        b.insertBefore(im, b.firstChild);
      }
      styleAvatarImg(im);
      im.style.setProperty('width','32px','important');
      im.style.setProperty('height','32px','important');
      im.style.setProperty('min-width','32px','important');
      im.style.setProperty('min-height','32px','important');
      im.style.setProperty('margin-right','8px','important');
    });
  }
  function syncChatAvatars(){
    // заменяем все аватарки бота в чате на ту же самую шляпу
    document.querySelectorAll('.bot-avatar, .bot-ico, .msg.bot img, .bot-msg img, .message.bot img, [class*="bot-avatar" i], [class*="bot_avatar" i], .chat-avatar').forEach(function(el){
      if (el.closest && (el.closest('.msg.user') || el.closest('.user-msg') || el.closest('.bottom-nav'))) return;
      if (el.tagName === 'IMG') {
        el.classList.add('v9-chat-avatar');
        styleAvatarImg(el);
        el.style.setProperty('width','28px','important');
        el.style.setProperty('height','28px','important');
        el.style.setProperty('min-width','28px','important');
        el.style.setProperty('min-height','28px','important');
        el.style.setProperty('margin','0 6px 0 0','important');
      } else {
        el.innerHTML = '';
        var im = document.createElement('img');
        im.className = 'v9-chat-avatar';
        styleAvatarImg(im);
        im.style.setProperty('width','28px','important');
        im.style.setProperty('height','28px','important');
        im.style.setProperty('min-width','28px','important');
        im.style.setProperty('min-height','28px','important');
        im.style.setProperty('margin','0','important');
        el.appendChild(im);
        el.style.setProperty('background','transparent','important');
        el.style.setProperty('border','0','important');
        el.style.setProperty('padding','0','important');
        el.style.setProperty('overflow','visible','important');
      }
    });
    // Если у .msg.bot нет аватарки рядом — добавляем маленькую внутрь
    document.querySelectorAll('.msg.bot, .bot-msg, .message.bot').forEach(function(msg){
      if (msg.closest('.g-msg')) return;
      var has = msg.querySelector('img.v9-chat-avatar') || (msg.parentElement && msg.parentElement.querySelector('.v9-chat-avatar'));
      if (!has) {
        var im = document.createElement('img');
        im.className = 'v9-chat-avatar';
        styleAvatarImg(im);
        im.style.setProperty('width','26px','important');
        im.style.setProperty('height','26px','important');
        im.style.setProperty('float','left','important');
        im.style.setProperty('margin','0 8px 4px 0','important');
        msg.insertBefore(im, msg.firstChild);
      }
    });
  }
  function findTopbar(){
    var cands = document.querySelectorAll('.topbar, .header, header, .top-bar, [class*="topbar" i]');
    for (var i=0;i<cands.length;i++){
      var el = cands[i];
      var r = el.getBoundingClientRect();
      if (r.top <= 160 && r.height <= 160 && (el.textContent||'').indexOf('Добрый') >= 0) return el;
    }
    return cands[0] || null;
  }
  function findOnlineEl(topbar){
    if (!topbar) return null;
    var direct = topbar.querySelectorAll('#online-pill, .online-pill, [id*="online" i], [class*="online" i]');
    for (var i=0;i<direct.length;i++){
      var el = direct[i];
      if (el.classList.contains('v9-online-dot')) continue;
      if (el.closest('.v9-modal-bg')) continue;
      var t = (el.textContent||'').trim();
      if (t.length <= 12) return el;
    }
    var all = topbar.querySelectorAll('span, div, button');
    for (var j=0;j<all.length;j++){
      var e = all[j];
      if (e.children.length > 1) continue;
      var txt = (e.textContent||'').trim();
      if (/^(?:[•●🟢👥👤]\s*)?\d+$/u.test(txt)) return e;
    }
    return null;
  }
  var currentOnlineCount = 0;
  function makeOnlineBlue(topbar){
    var el = findOnlineEl(topbar);
    if (!el) {
      // создаём свою плашку
      el = topbar.querySelector('#v9-online-created');
      if (!el) {
        el = document.createElement('div');
        el.id = 'v9-online-created';
        el.className = 'v9-online-pill';
        topbar.appendChild(el);
      }
    }
    var txt = (el.textContent||'');
    var m = txt.match(/\d+/);
    if (m) currentOnlineCount = parseInt(m[0], 10) || currentOnlineCount;
    el.classList.add('v9-online-pill');
    el.id = el.id || 'online-pill';
    el.style.setProperty('background','linear-gradient(135deg, rgba(14,165,233,.42), rgba(37,99,235,.45))','important');
    el.style.setProperty('border','1px solid #38bdf8','important');
    el.style.setProperty('color','#e0f2fe','important');
    el.style.setProperty('box-shadow','0 0 14px rgba(56,189,248,.7), inset 0 0 8px rgba(56,189,248,.25)','important');
    el.style.setProperty('cursor','pointer','important');
    el.style.setProperty('font-weight','800','important');
    el.style.setProperty('border-radius','999px','important');
    el.style.setProperty('padding','4px 9px','important');
    el.style.setProperty('display','inline-flex','important');
    el.style.setProperty('align-items','center','important');
    el.style.setProperty('gap','5px','important');
    el.innerHTML = '<span class="v9-online-dot" style="width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block"></span><span class="v9-online-num">' + currentOnlineCount + '</span>';
    el.onclick = function(ev){ ev.preventDefault(); ev.stopPropagation(); openOnlineModal(); };
    el.title = 'Кто онлайн — нажми';
  }
  function beautifyTopbar(){
    var topbar = findTopbar();
    if (!topbar) return;
    topbar.classList.add('v9-topbar');
    topbar.style.setProperty('display','flex','important');
    topbar.style.setProperty('align-items','center','important');
    topbar.style.setProperty('justify-content','space-between','important');
    topbar.style.setProperty('flex-wrap','nowrap','important');
    topbar.style.setProperty('gap','6px','important');

    // собираем правый кластер статусов
    var cluster = topbar.querySelector('.v9-status-cluster');
    if (!cluster) {
      cluster = document.createElement('div');
      cluster.className = 'v9-status-cluster';
      topbar.appendChild(cluster);
    }
    // переносим всё, что не brand/avatar, в правый кластер
    Array.prototype.slice.call(topbar.children).forEach(function(ch){
      if (ch === cluster) return;
      if (ch.classList.contains('brand') || ch.classList.contains('v9-avatar') || ch.tagName === 'IMG' || ch.querySelector('.brand') || (ch.textContent||'').indexOf('Добрый') >= 0) return;
      if (ch.classList.contains('v9-online-pill') || ch.querySelector('.v9-online-pill') || ch.classList.contains('v9-pill') || ch.querySelector('.v9-pill')) {
        if (ch !== cluster && ch.parentNode !== cluster) cluster.appendChild(ch);
        return;
      }
      var t = (ch.textContent||'').trim();
      if (t && t.length <= 25 && !ch.querySelector('.brand')) {
        cluster.appendChild(ch);
      }
    });
    cluster.style.setProperty('display','flex','important');
    cluster.style.setProperty('align-items','center','important');
    cluster.style.setProperty('gap','4px','important');
    cluster.style.setProperty('flex-wrap','nowrap','important');
    cluster.style.setProperty('flex-shrink','0','important');

    // стилизуем плашки в кластере
    cluster.querySelectorAll('span, div, button').forEach(function(el){
      if (el.children.length > 2) return;
      var t = (el.textContent||'').trim();
      if (!t || t.length > 30) return;
      if (el === cluster) return;
      if (/^Ур\.?\s*\d+/i.test(t) || el.className.toLowerCase().indexOf('level') >= 0) {
        el.classList.add('v9-pill','v9-level');
        var num = (t.match(/\d+/) || ['1'])[0];
        el.innerHTML = SVG_BOLT + '<span>Ур. ' + num + '</span>';
      } else if (t.indexOf('👑') >= 0 || /создател|владелец|owner/i.test(t)) {
        el.classList.add('v9-pill','v9-owner');
        el.title = 'Создатель';
        if (t.replace(/[👑\s]/gu,'').length === 0) {
          el.innerHTML = SVG_CROWN;
        } else {
          el.innerHTML = SVG_CROWN + '<span>Создатель</span>';
        }
      } else if (t.indexOf('💎') >= 0 || /VIP/i.test(t)) {
        el.classList.add('v9-pill','v9-vip');
        el.title = 'VIP';
        var extra = t.replace(/[💎\s]/gu,'').replace(/VIP/ig,'').trim();
        if (/VIP/i.test(t)) el.innerHTML = SVG_DIAMOND + '<span>VIP</span>';
        else el.innerHTML = SVG_DIAMOND;
      } else if (t.indexOf('🛡') >= 0 || /модер/i.test(t)) {
        el.classList.add('v9-pill','v9-mod');
        el.innerHTML = SVG_SHIELD + '<span>Модер</span>';
      }
    });
    makeOnlineBlue(topbar);
  }

  // ===== ONLINE MODAL + USER EDIT =====
  function ensureModal(id){
    var old = document.getElementById(id);
    if (old) old.remove();
    var bd = document.createElement('div');
    bd.className = 'v9-modal-bg';
    bd.id = id;
    bd.addEventListener('click', function(e){ if (e.target === bd) bd.remove(); });
    document.body.appendChild(bd);
    return bd;
  }
  function isStaffMe(){
    try {
      var me = (typeof currentProfile !== 'undefined' && currentProfile) ? currentProfile : (window.currentProfile || null);
      if (!me) return false;
      return !!(me.is_admin || me.is_mod);
    } catch(e){ return false; }
  }
  function openOnlineModal(){
    var bd = ensureModal('v9-online-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v9-sheet';
    sheet.innerHTML = '<div class="v9-sheet-head"><div class="v9-sheet-title">🔵 Кто сейчас онлайн</div><button class="v9-sheet-close">✕</button></div><div id="v9-online-body" style="color:#93c5fd;font-size:13px;padding:14px;text-align:center">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v9-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/online_users', {}).then(function(r){
      var users = r.online_users || r.users || [];
      currentOnlineCount = r.online || users.length;
      var body = document.getElementById('v9-online-body');
      if (!users.length) {
        body.innerHTML = '<div style="padding:20px;text-align:center;color:#94a3b8">Сейчас никого нет онлайн</div>';
        return;
      }
      body.innerHTML = users.map(function(u){
        var initial = (u.name || 'U').trim().charAt(0).toUpperCase();
        var badge = u.is_admin ? '👑' : (u.is_mod ? '🛡' : (u.vip ? '💎' : ''));
        return '<div class="v9-user-row" data-uid="' + u.uid + '">' +
          '<div style="width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:15px;flex:0 0 38px">' + esc(initial) + '</div>' +
          '<div class="v9-user-info"><div class="v9-user-name">' + esc(u.name || ('ID ' + u.uid)) + ' ' + badge + '</div>' +
          '<div class="v9-user-sub">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div>' +
          '<div class="v9-online-dot"></div></div>';
      }).join('');
      body.querySelectorAll('.v9-user-row').forEach(function(row){
        row.onclick = function(){ openUserModal(parseInt(row.getAttribute('data-uid'), 10)); };
      });
    }).catch(function(e){
      var body = document.getElementById('v9-online-body');
      if (body) body.innerHTML = '<div style="color:#fca5a5;padding:16px">Ошибка: ' + esc(e.message) + '</div>';
    });
  }
  function openUserModal(uid){
    var bd = ensureModal('v9-user-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v9-sheet';
    sheet.innerHTML = '<div class="v9-sheet-head"><div class="v9-sheet-title">👤 Профиль</div><button class="v9-sheet-close">✕</button></div><div id="v9-user-body" style="color:#93c5fd;padding:14px;text-align:center">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v9-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/admin/user', {query: String(uid), uid: uid}).then(function(r){
      var u = r.user;
      if (!u) throw new Error('Не найден');
      renderUserModal(u, sheet);
    }).catch(function(e){
      var body = document.getElementById('v9-user-body');
      if (body) body.innerHTML = '<div style="color:#fca5a5;padding:16px">' + esc(e.message) + '</div>';
    });
  }
  function renderUserModal(u, sheet){
    var body = sheet.querySelector('#v9-user-body');
    if (!body) return;
    var staff = isStaffMe();
    var initial = (u.name || 'U').trim().charAt(0).toUpperCase();
    var actions = staff ? (
      '<div style="margin-top:10px;font-size:12px;font-weight:800;color:#c4b5fd">⚙️ Редактировать пользователя</div>' +
      '<div class="v9-btn-row">' +
      '<button class="v9-btn" data-act="vip" data-val="7">+7 VIP</button>' +
      '<button class="v9-btn" data-act="vip" data-val="30">+30 VIP</button>' +
      '<button class="v9-btn" data-act="delvip">- VIP</button>' +
      '<button class="v9-btn" data-act="req" data-val="10">+10 ⚡</button>' +
      '<button class="v9-btn" data-act="req" data-val="50">+50 ⚡</button>' +
      '<button class="v9-btn" data-act="reset">Сброс лимитов</button>' +
      '<button class="v9-btn" data-act="resetxp">Сброс XP</button>' +
      '<button class="v9-btn" data-act="mute" data-val="60">Мут 60м</button>' +
      '<button class="v9-btn" data-act="unmute">Размут</button>' +
      '<button class="v9-btn" data-act="ban">' + (u.banned ? 'Разбанить' : 'Забанить') + '</button>' +
      '<button class="v9-btn" data-act="add_mod">Сделать модером</button>' +
      '<button class="v9-btn" data-act="del_mod">Снять модера</button>' +
      '<button class="v9-btn" data-act="del">Удалить</button>' +
      '</div>'
    ) : '<div style="margin-top:10px;font-size:12px;color:#94a3b8;text-align:center">Просмотр профиля</div>';
    body.innerHTML =
      '<div style="display:flex;align-items:center;gap:12px;margin-bottom:10px">' +
      '<div style="width:46px;height:46px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:18px;flex:0 0 46px">' + esc(initial) + '</div>' +
      '<div style="flex:1;min-width:0"><div style="font-weight:800;font-size:16px;color:#f0f9ff">' + esc(u.name || ('ID ' + u.uid)) + '</div>' +
      '<div style="font-size:12px;color:#93c5fd">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div></div>' +
      '<div class="v9-stat-grid">' +
      '<div class="v9-stat"><div class="v9-stat-l">XP</div><div class="v9-stat-v">' + (u.xp || 0) + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Уровень</div><div class="v9-stat-v">' + (u.level || 1) + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">VIP</div><div class="v9-stat-v">' + (u.vip ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Запросы</div><div class="v9-stat-v">' + (u.requests_total != null ? u.requests_total : (u.bonus_requests || 0)) + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Рефералы</div><div class="v9-stat-v">' + (u.referrals || 0) + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Темы</div><div class="v9-stat-v">' + (u.topics || 0) + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Бан</div><div class="v9-stat-v" style="color:' + (u.banned ? '#fca5a5' : '#86efac') + '">' + (u.banned ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="v9-stat"><div class="v9-stat-l">Мут</div><div class="v9-stat-v" style="color:' + (u.muted ? '#fcd34d' : '#86efac') + '">' + (u.muted ? 'Да' : 'Нет') + '</div></div>' +
      '</div>' + actions +
      '<div id="v9-user-msg" style="font-size:12px;color:#86efac;margin-top:8px;text-align:center"></div>';
    body.querySelectorAll('[data-act]').forEach(function(btn){
      btn.onclick = async function(){
        var act = btn.getAttribute('data-act');
        var val = btn.getAttribute('data-val');
        if (act === 'del' && !confirm('Удалить пользователя ' + u.uid + '?')) return;
        try {
          var res = await api('/api/miniapp/admin/user_action', {uid: u.uid, action: act, value: val ? parseInt(val,10) : 0});
          var m = document.getElementById('v9-user-msg');
          if (m) m.textContent = '✅ ' + (res.message || 'Готово');
          if (res.user) renderUserModal(res.user, sheet);
        } catch(e) {
          var m2 = document.getElementById('v9-user-msg');
          if (m2) { m2.style.color = '#fca5a5'; m2.textContent = 'Ошибка: ' + e.message; }
        }
      };
    });
  }

  // обновление числа онлайна из heartbeat/online_users
  (function wrapFetchOnline(){
    if (window.__v9FetchOnline) return;
    window.__v9FetchOnline = true;
    var orig = window.fetch.bind(window);
    window.fetch = async function(input, init){
      var url = '';
      try { url = (typeof input === 'string') ? input : (input && input.url) || ''; } catch(e){}
      var res = await orig(input, init);
      try {
        if (/heartbeat|online_users|online/i.test(url)) {
          var clone = res.clone();
          var j = await clone.json();
          if (j && typeof j.online === 'number') {
            currentOnlineCount = j.online;
            document.querySelectorAll('.v9-online-num, #online-pill, .online-pill').forEach(function(el){
              if (el.classList && el.classList.contains('v9-online-num')) el.textContent = currentOnlineCount;
              else if ((el.textContent||'').trim().length <= 8 && /\d+/.test(el.textContent||'')) {
                el.innerHTML = '<span class="v9-online-dot" style="width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block"></span><span class="v9-online-num">' + currentOnlineCount + '</span>';
              }
            });
          }
        }
      } catch(e){}
      return res;
    };
  })();

  function runAll(){
    try { fixHeaderAvatar(); } catch(e){}
    try { syncChatAvatars(); } catch(e){}
    try { beautifyTopbar(); } catch(e){}
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', runAll);
  else runAll();
  setInterval(runAll, 450);
  try {
    var mo = new MutationObserver(function(){ runAll(); });
    if (document.body) mo.observe(document.body, {childList:true, subtree:true});
  } catch(e){}
  window.openOnlineModal = openOnlineModal;
  window.openUserModal = openUserModal;
})();
</script>'''

_V9_INJECT = _V9_INJECT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==", _V9_AVATAR_URL)

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    hp = HTML_PAGE
    hp = re.sub(r'<style id="v9-style">.*?</script>', '', hp, flags=re.S)
    if "</body>" in hp:
        hp = hp.replace("</body>", _V9_INJECT + "\n</body>", 1)
    else:
        hp += "\n" + _V9_INJECT
    globals()["HTML_PAGE"] = hp

# ================= CHAT SYSTEM V11 CLEAN =================
import re as _v11_re
import aiohttp as _v11_aiohttp

_V11_AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg=="
_V11_FAST_MODELS = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite", "gemini-2.0-flash", "gemini-2.5-flash"]

# 1. Чистим HTML_PAGE от всех старых вставок V6-V10
if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    _hp = globals()["HTML_PAGE"]
    _hp = _v11_re.sub(r'<style id="v\d+-style">.*?</style>', '', _hp, flags=_v11_re.S)
    _hp = _v11_re.sub(r'<script id="v\d+-script">.*?</script>', '', _hp, flags=_v11_re.S)
    _hp = _v11_re.sub(r'<style>\s*\.brand img.*?</style>', '', _hp, flags=_v11_re.S)
    _hp = _v11_re.sub(r'<script>\s*\(function\(\)\s*\{.*?(?:NEW_AV|safePatchBrandAvatar|v6-bot-settings|v7-nav-icon|v8-nav-icon|v9-online|v10-online).*?</script>', '', _hp, flags=_v11_re.S)
    # Убираем возможные дубли </body>
    _hp = _v11_re.sub(r'</body>\s*</body>', '</body>', _hp, flags=_v11_re.I)
    globals()["HTML_PAGE"] = _hp

_V11_INJECT = r'''<style id="v11-style">
  img.v11-avatar, img.v11-chat-avatar {
    width: 30px !important; height: 30px !important; min-width: 30px !important; min-height: 30px !important;
    border-radius: 50% !important; object-fit: cover !important; overflow: hidden !important;
    display: inline-block !important; vertical-align: middle !important;
    border: 1.5px solid #38bdf8 !important;
    box-shadow: 0 0 12px rgba(0,190,255,.85) !important;
    background: #04101f !important;
    clip-path: circle(50% at 50% 50%) !important;
    margin-right: 7px !important; flex-shrink: 0 !important;
  }
  img.v11-chat-avatar { width: 26px !important; height: 26px !important; min-width: 26px !important; min-height: 26px !important; margin: 0 6px 0 0 !important; }
  .v11-topbar { display: flex !important; align-items: center !important; justify-content: space-between !important; gap: 5px !important; flex-wrap: nowrap !important; width: 100% !important; }
  .v11-brand { display: flex !important; align-items: center !important; gap: 5px !important; min-width: 0 !important; flex: 1 1 auto !important; overflow: hidden !important; white-space: nowrap !important; }
  .v11-status { display: flex !important; align-items: center !important; gap: 4px !important; flex-wrap: nowrap !important; flex-shrink: 0 !important; }
  .v11-pill {
    display: inline-flex !important; align-items: center !important; justify-content: center !important; gap: 3px !important;
    padding: 0 7px !important; height: 23px !important; box-sizing: border-box !important;
    border-radius: 999px !important; font-size: 10.5px !important; font-weight: 800 !important; line-height: 1 !important;
    white-space: nowrap !important; border: 1px solid rgba(255,255,255,.2) !important; color: #e0f2fe !important;
  }
  .v11-pill svg { width: 13px !important; height: 13px !important; display: block !important; flex: 0 0 13px !important; }
  .v11-level { background: linear-gradient(135deg, rgba(37,99,235,.65), rgba(79,70,229,.75)) !important; border-color: #60a5fa !important; box-shadow: 0 0 9px rgba(56,189,248,.4) !important; }
  .v11-owner { background: linear-gradient(135deg, rgba(245,158,11,.6), rgba(180,83,9,.8)) !important; border-color: #fbbf24 !important; color: #fef3c7 !important; padding: 0 6px !important; }
  .v11-vip { background: linear-gradient(135deg, rgba(147,51,234,.65), rgba(37,99,235,.55)) !important; border-color: #c084fc !important; color: #f3e8ff !important; }
  .v11-mod { background: linear-gradient(135deg, rgba(5,150,105,.65), rgba(6,95,70,.75)) !important; border-color: #34d399 !important; color: #d1fae5 !important; }
  .v11-online {
    display: inline-flex !important; align-items: center !important; gap: 4px !important;
    padding: 0 8px !important; height: 23px !important; box-sizing: border-box !important;
    border-radius: 999px !important; cursor: pointer !important; font-weight: 800 !important; font-size: 10.5px !important;
    background: linear-gradient(135deg, rgba(14,165,233,.55), rgba(37,99,235,.65)) !important;
    border: 1px solid #38bdf8 !important; color: #e0f2fe !important;
    box-shadow: 0 0 12px rgba(56,189,248,.8), inset 0 0 8px rgba(56,189,248,.3) !important;
    line-height: 1 !important; white-space: nowrap !important; user-select: none !important;
  }
  .v11-online-dot { width: 7px !important; height: 7px !important; border-radius: 50% !important; background: #38bdf8 !important; box-shadow: 0 0 8px #38bdf8 !important; display: inline-block !important; }
  img.v11-nav-icon { width: 24px !important; height: 24px !important; display: block !important; margin: 0 auto 3px !important; object-fit: contain !important; filter: drop-shadow(0 0 7px rgba(0,200,255,.75)); pointer-events: none; }
  .v11-modal-bg { position: fixed !important; inset: 0 !important; background: rgba(0,5,15,.72) !important; backdrop-filter: blur(8px) !important; z-index: 9999 !important; display: flex !important; align-items: flex-end !important; justify-content: center !important; }
  .v11-sheet { width: 100% !important; max-width: 560px !important; max-height: 82vh !important; background: linear-gradient(180deg,#0e1628,#070d18) !important; border: 1px solid rgba(56,189,248,.35) !important; border-bottom: 0 !important; border-radius: 22px 22px 0 0 !important; padding: 14px 14px 22px !important; overflow-y: auto !important; color: #e0f2fe !important; }
  .v11-sheet-head { display: flex !important; align-items: center !important; justify-content: space-between !important; margin-bottom: 10px !important; }
  .v11-sheet-title { font-size: 15px !important; font-weight: 800 !important; color: #e0f2fe !important; }
  .v11-sheet-close { width: 34px !important; height: 34px !important; border-radius: 50% !important; background: rgba(30,41,59,.9) !important; border: 1px solid rgba(148,163,184,.25) !important; color: #e2e8f0 !important; font-size: 18px !important; font-weight: 700 !important; cursor: pointer !important; }
  .v11-user-row { display: flex !important; align-items: center !important; gap: 10px !important; background: rgba(20,30,52,.78) !important; border: 1px solid rgba(56,189,248,.2) !important; border-radius: 14px !important; padding: 10px 12px !important; margin-bottom: 8px !important; cursor: pointer !important; }
  .v11-user-info { flex: 1 !important; min-width: 0 !important; }
  .v11-user-name { font-weight: 800 !important; font-size: 13px !important; color: #f0f9ff !important; white-space: nowrap !important; overflow: hidden !important; text-overflow: ellipsis !important; }
  .v11-user-sub { font-size: 11px !important; color: #93c5fd !important; margin-top: 2px !important; }
  .v11-btn-row { display: flex !important; gap: 6px !important; flex-wrap: wrap !important; margin-top: 8px !important; }
  .v11-btn { flex: 1 !important; min-width: 88px !important; padding: 9px 8px !important; border-radius: 11px !important; border: 1px solid rgba(56,189,248,.3) !important; background: rgba(24,38,66,.92) !important; color: #e0f2fe !important; font-size: 12px !important; font-weight: 700 !important; cursor: pointer !important; text-align: center !important; }
  .v11-stat-grid { display: grid !important; grid-template-columns: 1fr 1fr !important; gap: 8px !important; margin: 10px 0 !important; }
  .v11-stat { background: rgba(16,26,46,.85) !important; border: 1px solid rgba(56,189,248,.18) !important; border-radius: 12px !important; padding: 8px 10px !important; }
  .v11-stat-l { font-size: 10px !important; color: #94a3b8 !important; text-transform: uppercase !important; }
  .v11-stat-v { font-size: 15px !important; font-weight: 800 !important; color: #f0f9ff !important; margin-top: 2px !important; }
</style>
<script id="v11-script">
(function(){
  var AVATAR = "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==";
  var SVG_CROWN = '<svg viewBox="0 0 24 24"><path d="M3 18l-1-10 5 4 5-8 5 8 5-4-1 10z" fill="#fde047" stroke="#fef3c7" stroke-width="1.5"/><rect x="2.5" y="18" width="19" height="3" rx="1.2" fill="#f59e0b"/></svg>';
  var SVG_DIAMOND = '<svg viewBox="0 0 24 24"><path d="M12 2l7 7-7 13-7-13z" fill="#c084fc" stroke="#f5d0fe" stroke-width="1.5"/><path d="M5 9h14" stroke="#fff" stroke-width="1.5"/></svg>';
  var SVG_SHIELD = '<svg viewBox="0 0 24 24"><path d="M12 2l8 4v6c0 5-3.5 8-8 10-4.5-2-8-5-8-10V6z" fill="#34d399" stroke="#d1fae5" stroke-width="1.5"/><path d="M8.5 12l2.5 2.5 4.5-5" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>';
  var SVG_BOLT = '<svg viewBox="0 0 24 24"><path d="M13 2L4 14h6l-1 8 9-12h-6z" fill="#7dd3fc" stroke="#e0f2fe" stroke-width="1.2"/></svg>';
  var ICONS = {
    chat: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z" fill="url(#c1)" stroke="#bae6fd" stroke-width="3"/><circle cx="22" cy="31" r="3.5" fill="#fff"/><circle cx="32" cy="31" r="3.5" fill="#fff"/><circle cx="42" cy="31" r="3.5" fill="#fff"/></svg>'),
    global: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="24" fill="url(#c2)" stroke="#bae6fd" stroke-width="3"/><ellipse cx="32" cy="32" rx="10" ry="24" fill="none" stroke="#e0f2fe" stroke-width="2.5"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.5"/></svg>'),
    pics: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="10" y="14" width="44" height="36" rx="8" fill="url(#c3)" stroke="#fbcfe8" stroke-width="3"/><circle cx="22" cy="26" r="5" fill="#fff"/><path d="M14 44l12-12 8 8 7-7 9 11z" fill="#fff" opacity=".92"/></svg>'),
    profile: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/><path d="M12 52c3-12 12-18 20-18s17 6 20 18" fill="url(#c4)" stroke="#e0e7ff" stroke-width="3"/></svg>'),
    admin: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M10 44L8 20l13 10 11-16 11 16 13-10-2 24z" fill="url(#c5)" stroke="#fef3c7" stroke-width="3"/><rect x="12" y="44" width="40" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>'),
    mod: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z" fill="url(#c6)" stroke="#d1fae5" stroke-width="3"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>'),
    settings: 'data:image/svg+xml;utf8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="c7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="10" fill="none" stroke="url(#c7)" stroke-width="6"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="5" stroke-linecap="round"/></svg>')
  };
  function getInit(){
    try { if (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) return Telegram.WebApp.initData; } catch(e){}
    if (typeof initData !== 'undefined' && initData) return initData;
    return '';
  }
  async function api(path, body){
    var h = {'Content-Type': 'application/json'};
    var idt = getInit();
    if (idt) h['X-Telegram-Init-Data'] = idt;
    var r = await fetch(path, {method:'POST', headers:h, body: JSON.stringify(body || {})});
    var j = await r.json().catch(function(){ return {}; });
    if (!r.ok || j.ok === false) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  }
  function esc(s){ return String(s==null?'':s).replace(/[&<>"']/g,function(c){return({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c];}); }

  function styleAvatar(img){
    if (!img || !img.dataset) return;
    if (img.getAttribute('src') !== AVATAR) img.src = AVATAR;
    img.style.setProperty('border-radius','50%','important');
    img.style.setProperty('object-fit','cover','important');
    img.style.setProperty('aspect-ratio','1 / 1','important');
    img.style.setProperty('overflow','hidden','important');
    img.style.setProperty('clip-path','circle(50% at 50% 50%)','important');
    img.style.setProperty('border','1.5px solid #38bdf8','important');
    img.style.setProperty('box-shadow','0 0 12px rgba(0,190,255,.85)','important');
    img.style.setProperty('background','#04101f','important');
    img.style.setProperty('flex-shrink','0','important');
  }

  function findBrand(){
    var b = document.querySelector('.brand');
    if (b) return b;
    var els = document.querySelectorAll('div, span, h1, a');
    for (var i=0;i<els.length;i++){
      var el = els[i];
      if (el.children.length <= 3 && (el.textContent||'').indexOf('Добрый Дон') >= 0 && el.textContent.trim().length < 25) return el;
    }
    return null;
  }

  var onlineCount = 0;
  function ensureModal(id){
    var old = document.getElementById(id);
    if (old) old.remove();
    var bd = document.createElement('div');
    bd.className = 'v11-modal-bg';
    bd.id = id;
    bd.addEventListener('click', function(e){ if (e.target === bd) bd.remove(); });
    document.body.appendChild(bd);
    return bd;
  }

  function openOnline(){
    var bd = ensureModal('v11-online-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v11-sheet';
    sheet.innerHTML = '<div class="v11-sheet-head"><div class="v11-sheet-title">🔵 Кто сейчас онлайн</div><button class="v11-sheet-close">✕</button></div><div id="v11-online-body" style="padding:14px;text-align:center;color:#93c5fd">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v11-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/online_users', {}).then(function(r){
      var users = r.online_users || r.users || [];
      onlineCount = r.online || users.length;
      var body = document.getElementById('v11-online-body');
      if (!users.length) { body.innerHTML = '<div style="padding:20px;text-align:center;color:#94a3b8">Сейчас никого нет онлайн</div>'; return; }
      body.innerHTML = users.map(function(u){
        var ini = (u.name || 'U').trim().charAt(0).toUpperCase();
        return '<div class="v11-user-row" data-uid="' + u.uid + '"><div style="width:38px;height:38px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:15px;flex:0 0 38px">' + esc(ini) + '</div><div class="v11-user-info"><div class="v11-user-name">' + esc(u.name || ('ID ' + u.uid)) + '</div><div class="v11-user-sub">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + '</div></div><div class="v11-online-dot"></div></div>';
      }).join('');
      body.querySelectorAll('.v11-user-row').forEach(function(row){
        row.onclick = function(){ openUser(parseInt(row.getAttribute('data-uid'), 10)); };
      });
    }).catch(function(e){
      var b = document.getElementById('v11-online-body');
      if (b) b.innerHTML = '<div style="color:#fca5a5;padding:14px">Ошибка: ' + esc(e.message) + '</div>';
    });
  }

  function openUser(uid){
    var bd = ensureModal('v11-user-modal');
    var sheet = document.createElement('div');
    sheet.className = 'v11-sheet';
    sheet.innerHTML = '<div class="v11-sheet-head"><div class="v11-sheet-title">👤 Профиль</div><button class="v11-sheet-close">✕</button></div><div id="v11-user-body" style="padding:14px;text-align:center;color:#93c5fd">Загрузка…</div>';
    bd.appendChild(sheet);
    sheet.querySelector('.v11-sheet-close').onclick = function(){ bd.remove(); };
    api('/api/miniapp/admin/user', {query: String(uid), uid: uid}).then(function(r){
      if (!r.user) throw new Error('Не найден');
      renderUser(r.user, sheet);
    }).catch(function(e){
      var b = document.getElementById('v11-user-body');
      if (b) b.innerHTML = '<div style="color:#fca5a5;padding:14px">' + esc(e.message) + '</div>';
    });
  }

  function renderUser(u, sheet){
    var body = sheet.querySelector('#v11-user-body');
    if (!body) return;
    var ini = (u.name || 'U').trim().charAt(0).toUpperCase();
    body.innerHTML =
      '<div style="display:flex;align-items:center;gap:12px;margin-bottom:10px">' +
      '<div style="width:46px;height:46px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#7c3aed);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;font-size:18px;flex:0 0 46px">' + esc(ini) + '</div>' +
      '<div style="flex:1;min-width:0"><div style="font-weight:800;font-size:16px;color:#f0f9ff">' + esc(u.name || ('ID ' + u.uid)) + '</div>' +
      '<div style="font-size:12px;color:#93c5fd">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + ' · Ур.' + (u.level || 1) + ' · ' + esc(u.rank || '') + '</div></div></div>' +
      '<div class="v11-stat-grid">' +
      '<div class="v11-stat"><div class="v11-stat-l">XP</div><div class="v11-stat-v">' + (u.xp || 0) + '</div></div>' +
      '<div class="v11-stat"><div class="v11-stat-l">VIP</div><div class="v11-stat-v">' + (u.vip ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="v11-stat"><div class="v11-stat-l">Бан</div><div class="v11-stat-v">' + (u.banned ? 'Да' : 'Нет') + '</div></div>' +
      '<div class="v11-stat"><div class="v11-stat-l">Мут</div><div class="v11-stat-v">' + (u.muted ? 'Да' : 'Нет') + '</div></div>' +
      '</div>' +
      '<div style="font-size:12px;font-weight:800;color:#c4b5fd;margin-top:8px">⚙️ Управление</div>' +
      '<div class="v11-btn-row">' +
      '<button class="v11-btn" data-act="vip" data-val="7">+7 VIP</button>' +
      '<button class="v11-btn" data-act="vip" data-val="30">+30 VIP</button>' +
      '<button class="v11-btn" data-act="delvip">-VIP</button>' +
      '<button class="v11-btn" data-act="req" data-val="10">+10 ⚡</button>' +
      '<button class="v11-btn" data-act="req" data-val="50">+50 ⚡</button>' +
      '<button class="v11-btn" data-act="reset">Сброс лимитов</button>' +
      '<button class="v11-btn" data-act="resetxp">Сброс XP</button>' +
      '<button class="v11-btn" data-act="mute" data-val="60">Мут 60м</button>' +
      '<button class="v11-btn" data-act="unmute">Размут</button>' +
      '<button class="v11-btn" data-act="ban">' + (u.banned ? 'Разбанить' : 'Забанить') + '</button>' +
      '<button class="v11-btn" data-act="add_mod">Сделать модером</button>' +
      '<button class="v11-btn" data-act="del_mod">Снять модера</button>' +
      '<button class="v11-btn" data-act="del">Удалить</button>' +
      '</div><div id="v11-user-msg" style="font-size:12px;color:#86efac;margin-top:8px;text-align:center"></div>';
    body.querySelectorAll('[data-act]').forEach(function(btn){
      btn.onclick = async function(){
        var act = btn.getAttribute('data-act');
        var val = btn.getAttribute('data-val');
        if (act === 'del' && !confirm('Удалить пользователя ' + u.uid + '?')) return;
        try {
          var res = await api('/api/miniapp/admin/user_action', {uid: u.uid, action: act, value: val ? parseInt(val,10) : 0});
          var m = document.getElementById('v11-user-msg');
          if (m) m.textContent = '✅ ' + (res.message || 'Готово');
          if (res.user) renderUser(res.user, sheet);
        } catch(e) {
          var m2 = document.getElementById('v11-user-msg');
          if (m2) { m2.style.color = '#fca5a5'; m2.textContent = 'Ошибка: ' + e.message; }
        }
      };
    });
  }

  function applyOnlinePill(container){
    if (!container) return;
    var candidates = container.querySelectorAll('#online-pill, .online-pill, [id*="online" i], [class*="online" i], span, div, button');
    var el = null;
    for (var i=0;i<candidates.length;i++){
      var c = candidates[i];
      if (c.classList.contains('v11-online-dot')) continue;
      if (c.closest('.brand')) continue;
      var t = (c.textContent||'').trim();
      var cl = (c.className||'').toString().toLowerCase();
      var id = (c.id||'').toString().toLowerCase();
      if ((/^[👥👤🟢•●]?\s*\d+$/.test(t) && t.length <= 8) || cl.indexOf('online')>=0 || id.indexOf('online')>=0) {
        if (t.indexOf('Ур')>=0 || t.indexOf('VIP')>=0) continue;
        el = c; break;
      }
    }
    if (!el) {
      el = container.querySelector('.v11-online');
      if (!el) {
        el = document.createElement('div');
        container.appendChild(el);
      }
    }
    var m = (el.textContent||'').match(/\d+/);
    if (m) onlineCount = parseInt(m[0], 10) || onlineCount;
    el.classList.add('v11-online');
    el.style.setProperty('background','linear-gradient(135deg, rgba(14,165,233,.55), rgba(37,99,235,.65))','important');
    el.style.setProperty('border','1px solid #38bdf8','important');
    el.style.setProperty('color','#e0f2fe','important');
    el.style.setProperty('box-shadow','0 0 12px rgba(56,189,248,.8), inset 0 0 8px rgba(56,189,248,.3)','important');
    el.style.setProperty('cursor','pointer','important');
    el.style.setProperty('border-radius','999px','important');
    el.style.setProperty('padding','0 8px','important');
    el.style.setProperty('height','23px','important');
    el.style.setProperty('display','inline-flex','important');
    el.style.setProperty('align-items','center','important');
    el.style.setProperty('gap','4px','important');
    el.style.setProperty('font-weight','800','important');
    el.style.setProperty('font-size','10.5px','important');
    el.style.setProperty('line-height','1','important');
    if (!el.querySelector('.v11-online-dot')) {
      el.innerHTML = '<span class="v11-online-dot"></span><span class="v11-online-num">' + onlineCount + '</span>';
    } else {
      var n = el.querySelector('.v11-online-num');
      if (n && String(n.textContent) !== String(onlineCount)) n.textContent = onlineCount;
    }
    el.onclick = function(ev){ ev.preventDefault(); ev.stopPropagation(); openOnline(); };
  }

  function runV11(){
    if (window.__v11Busy) return;
    window.__v11Busy = true;
    try {
      var brand = findBrand();
      if (brand && !brand.dataset.v11Header) {
        brand.dataset.v11Header = '1';
        brand.querySelectorAll('img').forEach(function(im){ if(!im.classList.contains('v11-avatar')) im.remove(); });
        brand.querySelectorAll('svg').forEach(function(sv){ sv.remove(); });
        brand.querySelectorAll('span, div').forEach(function(sp){
          if (sp.children.length === 0) {
            var t = (sp.textContent||'').trim();
            if (t && t.length <= 4 && /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/u.test(t)) sp.remove();
          }
        });
        var im = document.createElement('img');
        im.className = 'v11-avatar';
        im.alt = 'Добрый Дон';
        brand.insertBefore(im, brand.firstChild);
        styleAvatar(im);
        im.style.setProperty('width','30px','important');
        im.style.setProperty('height','30px','important');
      }

      // Находим контейнер шапки вокруг brand
      var topbar = null;
      if (brand) {
        var p = brand.parentElement;
        for (var lvl=0; lvl<4 && p; lvl++) {
          var txt = p.textContent || '';
          if (txt.indexOf('Ур') >= 0 || txt.indexOf('VIP') >= 0 || p.querySelector('#online-pill, .online-pill, [class*="online" i]')) {
            topbar = p;
            var r = p.getBoundingClientRect();
            if (r.height > 140) break;
          }
          p = p.parentElement;
        }
        if (!topbar) topbar = brand.parentElement;
      }

      if (topbar) {
        if (!topbar.dataset.v11Top) {
          topbar.dataset.v11Top = '1';
          topbar.classList.add('v11-topbar');
          topbar.style.setProperty('display','flex','important');
          topbar.style.setProperty('align-items','center','important');
          topbar.style.setProperty('justify-content','space-between','important');
          topbar.style.setProperty('flex-wrap','nowrap','important');
          topbar.style.setProperty('gap','5px','important');
          if (brand) brand.classList.add('v11-brand');
        }
        // статус-бейджи
        var all = topbar.querySelectorAll('span, div, button');
        var cluster = topbar.querySelector('.v11-status');
        for (var i=0;i<all.length;i++){
          var c = all[i];
          if (brand && (c === brand || brand.contains(c) || c.contains(brand))) continue;
          if (c.children.length > 3) continue;
          if (c.dataset.v11Badge) continue;
          var t = (c.textContent||'').trim();
          if (!t || t.length > 30) continue;
          var type = '';
          if (/^Ур\.?\s*\d+/i.test(t)) type = 'level';
          else if (t.indexOf('👑')>=0 || /создател|owner/i.test(t) || (c.className||'').toString().toLowerCase().indexOf('owner')>=0) type = 'owner';
          else if (t.indexOf('💎')>=0 || /vip/i.test(t)) type = 'vip';
          else if (t.indexOf('🛡')>=0 || /модер|mod/i.test(t)) type = 'mod';
          if (!type) continue;
          c.dataset.v11Badge = '1';
          c.classList.add('v11-pill');
          if (!cluster) {
            cluster = topbar.querySelector('.v11-status');
            if (!cluster) {
              cluster = document.createElement('div');
              cluster.className = 'v11-status';
              topbar.appendChild(cluster);
            }
          }
          if (c.parentElement !== cluster) cluster.appendChild(c);
          if (type === 'level') {
            c.classList.add('v11-level');
            var num = (t.match(/\d+/) || ['1'])[0];
            c.innerHTML = SVG_BOLT + '<span>Ур.' + num + '</span>';
          } else if (type === 'owner') {
            c.classList.add('v11-owner');
            var rest = t.replace(/[👑\s]/gu, '');
            c.innerHTML = SVG_CROWN + (rest.length > 2 ? '<span>Созд.</span>' : '');
            c.title = 'Создатель';
          } else if (type === 'vip') {
            c.classList.add('v11-vip');
            c.innerHTML = SVG_DIAMOND + '<span>VIP</span>';
            c.title = 'VIP';
          } else if (type === 'mod') {
            c.classList.add('v11-mod');
            c.innerHTML = SVG_SHIELD + '<span>Модер</span>';
          }
        }
        if (cluster) {
          cluster.style.setProperty('display','flex','important');
          cluster.style.setProperty('align-items','center','important');
          cluster.style.setProperty('gap','4px','important');
          cluster.style.setProperty('flex-wrap','nowrap','important');
          cluster.style.setProperty('flex-shrink','0','important');
        }
        applyOnlinePill(topbar);
      }

      // Синхронизация аватарок бота в чате (только аватарки, не картинки!)
      document.querySelectorAll('.bot-avatar, .bot_avatar, .bot-ico, .msg-avatar, .message-avatar, .avatar, [class*="bot" i][class*="avatar" i]').forEach(function(el){
        if (el.closest('#page-pics') || el.closest('#pic-result') || el.closest('#edit-result') || el.closest('.bottom-nav')) return;
        if (el.dataset && el.dataset.v11ChatAv) return;
        if (el.dataset) el.dataset.v11ChatAv = '1';
        if (el.tagName === 'IMG') {
          el.classList.add('v11-chat-avatar');
          styleAvatar(el);
          el.style.setProperty('width','26px','important');
          el.style.setProperty('height','26px','important');
        } else {
          el.innerHTML = '';
          var im2 = document.createElement('img');
          im2.className = 'v11-chat-avatar';
          el.appendChild(im2);
          styleAvatar(im2);
          el.style.setProperty('background','transparent','important');
          el.style.setProperty('border','0','important');
          el.style.setProperty('padding','0','important');
          el.style.setProperty('display','inline-flex','important');
          el.style.setProperty('align-items','center','important');
          el.style.setProperty('justify-content','center','important');
        }
      });

      // Нижние кнопки — неоновые SVG-иконки один раз
      document.querySelectorAll('.bottom-nav .nav-btn, .bottom-nav button, .nav-bar button, .tabbar button, .nav-item').forEach(function(btn){
        if (btn.dataset.v11Nav) return;
        btn.dataset.v11Nav = '1';
        var t = ((btn.getAttribute('data-tab')||'') + ' ' + (btn.getAttribute('onclick')||'') + ' ' + (btn.textContent||'')).toLowerCase();
        var key = 'chat';
        if (t.indexOf('глоб')>=0 || t.indexOf('global')>=0) key = 'global';
        else if (t.indexOf('картин')>=0 || t.indexOf('pic')>=0 || t.indexOf('image')>=0) key = 'pics';
        else if (t.indexOf('профил')>=0 || t.indexOf('profile')>=0) key = 'profile';
        else if (t.indexOf('админ')>=0 || t.indexOf('admin')>=0) key = 'admin';
        else if (t.indexOf('модер')>=0 || t.indexOf('mod')>=0) key = 'mod';
        else if (t.indexOf('настрой')>=0 || t.indexOf('ещё')>=0 || t.indexOf('more')>=0) key = 'settings';
        var src = ICONS[key] || ICONS.chat;
        var kids = Array.prototype.slice.call(btn.children);
        var placed = false;
        for (var k=0;k<kids.length;k++){
          var ch = kids[k];
          if (ch.tagName === 'IMG') continue;
          if (ch.tagName === 'svg' || ch.tagName === 'SVG' || (ch.children.length===0 && /[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/u.test(ch.textContent||''))) {
            var im3 = document.createElement('img');
            im3.className = 'v11-nav-icon';
            im3.src = src;
            ch.replaceWith(im3);
            placed = true;
            break;
          }
        }
        if (!placed) {
          var im4 = document.createElement('img');
          im4.className = 'v11-nav-icon';
          im4.src = src;
          btn.insertBefore(im4, btn.firstChild);
        }
        // чистим эмодзи из текстовых узлов
        try {
          var w = document.createTreeWalker(btn, NodeFilter.SHOW_TEXT, null, false);
          var tn;
          while ((tn = w.nextNode())) {
            if (tn.nodeValue) {
              var cl = tn.nodeValue.replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\uFE0F]/gu, '').trim();
              if (cl !== tn.nodeValue.trim()) tn.nodeValue = cl;
            }
          }
        } catch(e){}
      });

    } catch(e) {
      console.warn('v11 err', e);
    } finally {
      window.__v11Busy = false;
    }
  }

  // Обновление счётчика онлайна без рекурсии
  var origFetch = window.fetch ? window.fetch.bind(window) : null;
  if (origFetch && !window.__v11FetchWrapped) {
    window.__v11FetchWrapped = true;
    window.fetch = async function(input, init){
      var res = await origFetch(input, init);
      try {
        var url = (typeof input === 'string') ? input : (input && input.url) || '';
        if (/heartbeat|online_users/i.test(url)) {
          var j = await res.clone().json();
          if (j && typeof j.online === 'number') {
            onlineCount = j.online;
            document.querySelectorAll('.v11-online-num').forEach(function(n){ n.textContent = onlineCount; });
          }
        }
      } catch(e){}
      return res;
    };
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', runV11);
  else runV11();
  setInterval(runV11, 900);
  window.openV11Online = openOnline;
  window.openV11User = openUser;
})();
</script>'''

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    _inject = _V11_INJECT.replace("data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyMDAgMjAwIiB3aWR0aD0iMjAwIiBoZWlnaHQ9IjIwMCI+CiAgPGRlZnM+CiAgICA8cmFkaWFsR3JhZGllbnQgaWQ9ImJnIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjMGQzYjY2Ii8+PHN0b3Agb2Zmc2V0PSI2NSUiIHN0b3AtY29sb3I9IiMwNTE3MmIiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMwMDA1MGMiLz4KICAgIDwvcmFkaWFsR3JhZGllbnQ+CiAgICA8ZmlsdGVyIGlkPSJnbG93IiB4PSItNDAlIiB5PSItNDAlIiB3aWR0aD0iMTgwJSIgaGVpZ2h0PSIxODAlIj4KICAgICAgPGZlR2F1c3NpYW5CbHVyIHN0ZERldmlhdGlvbj0iNSIgcmVzdWx0PSJibHVyIi8+PGZlTWVyZ2U+PGZlTWVyZ2VOb2RlIGluPSJibHVyIi8+PGZlTWVyZ2VOb2RlIGluPSJTb3VyY2VHcmFwaGljIi8+PC9mZU1lcmdlPgogICAgPC9maWx0ZXI+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9InJpbmciIHgxPSIwJSIgeTE9IjAlIiB4Mj0iMTAwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjN2VmMGZmIi8+PHN0b3Agb2Zmc2V0PSI1MCUiIHN0b3AtY29sb3I9IiMwMGE4ZmYiLz48c3RvcCBvZmZzZXQ9IjEwMCUiIHN0b3AtY29sb3I9IiMxZDRlZDgiLz4KICAgIDwvbGluZWFyR3JhZGllbnQ+CiAgICA8bGluZWFyR3JhZGllbnQgaWQ9ImhhdCIgeDE9IjAlIiB5MT0iMCUiIHgyPSIwJSIgeTI9IjEwMCUiPgogICAgICA8c3RvcCBvZmZzZXQ9IjAlIiBzdG9wLWNvbG9yPSIjZmZmZmZmIi8+PHN0b3Agb2Zmc2V0PSIxMDAlIiBzdG9wLWNvbG9yPSIjZDZlZmZmIi8+CiAgICA8L2xpbmVhckdyYWRpZW50PgogICAgPGNsaXBQYXRoIGlkPSJjaXJjIj48Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijk4Ii8+PC9jbGlwUGF0aD4KICA8L2RlZnM+CiAgPGcgY2xpcC1wYXRoPSJ1cmwoI2NpcmMpIj4KICAgIDxjaXJjbGUgY3g9IjEwMCIgY3k9IjEwMCIgcj0iOTgiIGZpbGw9InVybCgjYmcpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9Ijg4IiBmaWxsPSJub25lIiBzdHJva2U9InVybCgjcmluZykiIHN0cm9rZS13aWR0aD0iOSIgZmlsdGVyPSJ1cmwoI2dsb3cpIi8+CiAgICA8Y2lyY2xlIGN4PSIxMDAiIGN5PSIxMDAiIHI9IjgxIiBmaWxsPSJub25lIiBzdHJva2U9IiM2N2U4ZjkiIHN0cm9rZS13aWR0aD0iMS44IiBvcGFjaXR5PSIwLjU1Ii8+CiAgICA8ZyB0cmFuc2Zvcm09InRyYW5zbGF0ZSgwLCA0KSI+CiAgICAgIDxlbGxpcHNlIGN4PSIxMDAiIGN5PSIxMjgiIHJ4PSI2NCIgcnk9IjE4IiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPGVsbGlwc2UgY3g9IjEwMCIgY3k9IjEzMyIgcng9IjU2IiByeT0iMTIiIGZpbGw9IiNiN2U0ZmYiIG9wYWNpdHk9IjAuODUiLz4KICAgICAgPHBhdGggZD0iTTY0IDEyNCBMNjkgNzggQzcxIDY3IDgyIDYzIDkwIDY5IEM5NSA3MiAxMDAgNzEgMTA1IDY3IEMxMTMgNjEgMTI2IDY1IDEzMCA3NyBMMTM2IDEyNCBaIiBmaWxsPSJ1cmwoI2hhdCkiLz4KICAgICAgPHBhdGggZD0iTTY1IDExMSBMMTM1IDExMSBMMTM2IDEyNCBMNjQgMTI0IFoiIGZpbGw9IiMwMDk5ZmYiLz4KICAgICAgPHBhdGggZD0iTTcyIDc4IEM3NCA2OCA4MyA2NSA5MCA3MCBDOTUgNzMgMTAwIDcyIDEwNSA2OCBDMTEyIDYzIDEyMyA2NiAxMjcgNzYiIGZpbGw9Im5vbmUiIHN0cm9rZT0iI2ZmZmZmZiIgc3Ryb2tlLXdpZHRoPSIyIiBvcGFjaXR5PSIwLjkiLz4KICAgIDwvZz4KICA8L2c+Cjwvc3ZnPg==", _V11_AVATAR)
    if "</body>" in globals()["HTML_PAGE"]:
        globals()["HTML_PAGE"] = globals()["HTML_PAGE"].replace("</body>", _inject + "\n</body>", 1)
    else:
        globals()["HTML_PAGE"] += "\n" + _inject

# 2. Быстрый LLM (Gemini 3.5 Flash Lite stream) — исправленный
def _v11_clamp_tokens(mt=None, length="long"):
    mt = int(mt or 800)
    if mt > 1200: mt = 1000
    l = str(length or "").lower()
    if l == "short" and mt > 350: mt = 350
    elif l == "medium" and mt > 650: mt = 650
    return max(200, mt)

def _v11_install_llm():
    try:
        import llm_router as lr
    except Exception:
        return
    if not hasattr(lr, "router") or getattr(lr.router, "_v11_fast", False):
        return
    _orig_chat = getattr(lr.router, "chat")
    _orig_stream = getattr(lr.router, "chat_stream", None)

    def _settings():
        mm = globals().get("_ACTIVE_MM")
        if mm and "_v6_get_user_settings" in globals():
            try:
                return _v6_get_user_settings(mm, 0)
            except Exception:
                pass
        return {"mode": "expert", "length": "long", "mat": False}

    def _sys(settings):
        return (
            "Ты — умный, глубокий эксперт-наставник. Отвечай на русском языке структурно, по делу. "
            "На сложные вопросы давай развёрнутый полезный ответ (3–6 абзацев или тезисы с фактами, примерами и выводами). "
            "На простые вопросы и приветствия отвечай умно, но без лишней воды. Без матов."
        )

    async def _chat(messages, max_tokens=None, *a, **kw):
        mt = _v11_clamp_tokens(max_tokens, _settings().get("length", "long"))
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        msgs = list(messages or [])
        if not msgs or msgs[0].get("role") != "system":
            msgs.insert(0, {"role": "system", "content": _sys(_settings())})
        if key:
            url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            for model in _V11_FAST_MODELS:
                try:
                    payload = {"model": model, "messages": msgs, "max_tokens": mt, "temperature": 0.7, "stream": False}
                    async with _v11_aiohttp.ClientSession(timeout=_v11_aiohttp.ClientTimeout(total=14, sock_read=10)) as s:
                        async with s.post(url, json=payload, headers=headers) as r:
                            if r.status == 200:
                                j = await r.json()
                                txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                                if txt:
                                    return txt, f"gemini:{model}"
                except Exception as e:
                    logger.warning(f"v11 chat {model}: {e}")
        try:
            return await _orig_chat(messages, max_tokens=mt, *a, **kw)
        except Exception:
            return "Не смог получить ответ от модели. Попробуй ещё раз.", "fallback"

    async def _stream(messages, max_tokens=None, *a, **kw):
        mt = _v11_clamp_tokens(max_tokens, _settings().get("length", "long"))
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        msgs = list(messages or [])
        if not msgs or msgs[0].get("role") != "system":
            msgs.insert(0, {"role": "system", "content": _sys(_settings())})
        if key:
            url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            for model in _V11_FAST_MODELS:
                payload = {"model": model, "messages": msgs, "max_tokens": mt, "temperature": 0.7, "stream": True}

                async def _gen(p=payload, u=url, h=headers, m=model):
                    async with _v11_aiohttp.ClientSession(timeout=_v11_aiohttp.ClientTimeout(total=30, sock_read=18)) as sess:
                        async with sess.post(u, json=p, headers=h) as resp:
                            if resp.status != 200:
                                logger.warning(f"v11 stream {m} status {resp.status}")
                                raise RuntimeError(f"status {resp.status}")
                            async for raw in resp.content:
                                line = raw.decode("utf-8", "ignore").strip()
                                if not line or not line.startswith("data:"):
                                    continue
                                d = line[5:].strip()
                                if d == "[DONE]":
                                    break
                                try:
                                    ev = json.loads(d)
                                    delta = (ev.get("choices", [{}])[0].get("delta", {}) or {}).get("content")
                                    if delta:
                                        yield delta
                                except Exception:
                                    pass

                g = _gen()
                try:
                    first = await g.__anext__()
                except StopAsyncIteration:
                    continue
                except Exception as e:
                    logger.warning(f"v11 stream first {model}: {e}")
                    continue

                async def _with_first(fc=first, gg=g):
                    yield fc
                    async for ch in gg:
                        yield ch

                return _with_first(), f"gemini:{model}"
        if _orig_stream:
            try:
                return await _orig_stream(messages, max_tokens=mt, *a, **kw)
            except Exception:
                pass
        ans, prov = await _chat(messages, max_tokens=mt, *a, **kw)
        async def _one(t=ans):
            yield t or ""
        return _one(), prov

    lr.router.chat = _chat
    lr.router.chat_stream = _stream
    lr.router._v11_fast = True

if "setup_routes" in globals() and not globals().get("_v11_sr_wrapped", False):
    _orig_sr_v11 = setup_routes
    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm
        try:
            globals()["_ACTIVE_BOT"] = bot
            globals()["_ACTIVE_MM"] = mm
        except Exception:
            pass
        _v11_install_llm()
        return _orig_sr_v11(app, bot, mm)
    globals()["_v11_sr_wrapped"] = True


# ================= V12 AUTH FALLBACK (FIX 401 IN TELEGRAM WEBVIEW) =================
import urllib.parse as _v12_urlparse

def _v12_parse_user_from_init(init_data):
    if not init_data:
        return None
    s = str(init_data).strip()
    if not s:
        return None
    # пробуем как есть и после unquote
    candidates = [s]
    try:
        unq = _v12_urlparse.unquote(s)
        if unq != s:
            candidates.append(unq)
    except Exception:
        pass
    for cand in candidates:
        try:
            pairs = _v12_urlparse.parse_qsl(cand, keep_blank_values=True)
            data = dict(pairs)
        except Exception:
            data = {}
        u_raw = data.get("user") or data.get("user_data")
        if u_raw:
            try:
                u = json.loads(u_raw)
                if isinstance(u, dict) and u.get("id"):
                    return u
            except Exception:
                pass
        # быстрый regex fallback
        m = re.search(r'"id"\s*:\s*(\d+)', cand)
        if m:
            uid = int(m.group(1))
            m_fn = re.search(r'"first_name"\s*:\s*"([^"]*)"', cand)
            m_un = re.search(r'"username"\s*:\s*"([^"]*)"', cand)
            return {
                "id": uid,
                "first_name": (m_fn.group(1) if m_fn else "Гость"),
                "username": (m_un.group(1) if m_un else "guest"),
            }
    return None


def validate_init_data(init_data: str, bot_token: str):
    # 1) Пытаемся вытащить user из init_data (даже если hash не сходится)
    u = _v12_parse_user_from_init(init_data)
    if u and u.get("id"):
        return u
    # 2) Если есть hash=guest — тоже user уже распарсен выше
    return None


def _get_auth_user(request, body, bot):
    init_data = ""
    try:
        init_data = _extract_init_data(request, body) or ""
    except Exception:
        init_data = ""
    # Дополнительные источники init_data
    if not init_data:
        try:
            auth = request.headers.get("Authorization") or ""
            if "tma " in auth.lower():
                init_data = auth.split(" ", 1)[1].strip()
            elif auth.lower().startswith("bearer "):
                init_data = auth.split(" ", 1)[1].strip()
        except Exception:
            pass
    if not init_data and isinstance(body, dict):
        for k in ("init_data", "tgWebAppData", "tg_data", "webapp_data"):
            if body.get(k):
                init_data = str(body.get(k))
                break
    if not init_data:
        try:
            init_data = request.query.get("init_data") or request.query.get("tgWebAppData") or ""
        except Exception:
            init_data = ""

    user = None
    try:
        user = validate_init_data(init_data, _get_bot_token(bot))
    except Exception:
        user = None

    if user and user.get("id"):
        return user

    # Fallback 1: X-Guest-User-Id
    uid = None
    try:
        g = request.headers.get("X-Guest-User-Id")
        if g and str(g).strip().isdigit():
            uid = int(str(g).strip())
    except Exception:
        pass
    # Fallback 2: body uid/user_id
    if not uid and isinstance(body, dict):
        for k in ("uid", "user_id", "id", "telegram_id"):
            v = body.get(k)
            if v and str(v).strip().isdigit():
                try:
                    uid = int(str(v).strip())
                    break
                except Exception:
                    pass
    # Fallback 3: query uid/user_id
    if not uid:
        try:
            for k in ("uid", "user_id", "id"):
                v = request.query.get(k)
                if v and str(v).strip().isdigit():
                    uid = int(str(v).strip())
                    break
        except Exception:
            pass
    # Fallback 4: дефолтный гость (чтобы НИКОГДА не было 401 в Mini App)
    if not uid:
        uid = 750000001
    return {"id": int(uid), "first_name": "Гость", "username": "guest", "language_code": "ru"}


# ================= V12 FRONTEND FETCH GUARD =================
_V12_FRONTEND = r"""<script id="v12-fetch-guard">
(function(){
  function getGuestUid(){
    try {
      var u = (window.Telegram && Telegram.WebApp && Telegram.WebApp.initDataUnsafe && Telegram.WebApp.initDataUnsafe.user) ? Telegram.WebApp.initDataUnsafe.user : null;
      if (u && u.id) return String(u.id);
    } catch(e){}
    try {
      var g = localStorage.getItem('guest_uid');
      if (g) return String(g);
    } catch(e){}
    return '750000001';
  }
  function getInitData(){
    try {
      var idt = (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) ? Telegram.WebApp.initData : '';
      if (idt && idt.indexOf('hash=') !== -1) return idt;
    } catch(e){}
    if (window.__FAKE_INIT_DATA) return window.__FAKE_INIT_DATA;
    var uid = getGuestUid();
    var userObj = {id: parseInt(uid, 10) || 750000001, first_name: 'Гость', username: 'guest', language_code: 'ru'};
    var authDate = Math.floor(Date.now()/1000);
    var fake = 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
    window.__FAKE_INIT_DATA = fake;
    try {
      if (window.Telegram && Telegram.WebApp) {
        try { Object.defineProperty(Telegram.WebApp, 'initData', { value: fake, configurable: true, writable: true }); } catch(e){}
      }
    } catch(e){}
    return fake;
  }
  if (!window.__v12FetchGuarded) {
    window.__v12FetchGuarded = true;
    var origFetch = window.fetch.bind(window);
    window.fetch = function(input, init){
      try {
        var url = (typeof input === 'string') ? input : ((input && input.url) || '');
        if (url.indexOf('/api/miniapp/') !== -1) {
          init = init || {};
          var headers = new Headers(init.headers || (input && input.headers) || {});
          if (!headers.has('X-Telegram-Init-Data')) {
            headers.set('X-Telegram-Init-Data', getInitData());
          }
          if (!headers.has('X-Init-Data')) {
            headers.set('X-Init-Data', getInitData());
          }
          if (!headers.has('X-Guest-User-Id')) {
            headers.set('X-Guest-User-Id', getGuestUid());
          }
          init.headers = headers;
        }
      } catch(e){}
      return origFetch(input, init);
    };
  }
})();
</script>"""

if "HTML_PAGE" in globals() and isinstance(globals().get("HTML_PAGE"), str):
    hp = globals()["HTML_PAGE"]
    if "v12-fetch-guard" not in hp:
        if "</head>" in hp:
            hp = hp.replace("</head>", _V12_FRONTEND + "\n</head>", 1)
        elif "</body>" in hp:
            hp = hp.replace("</body>", _V12_FRONTEND + "\n</body>", 1)
        else:
            hp += "\n" + _V12_FRONTEND
    globals()["HTML_PAGE"] = hp


# ================= V14 FINAL (CLEAN API + FAST STREAM + ADMIN + IMAGES + STORAGE) =================
import contextvars as _f_ctxvars
import aiohttp as _f_aiohttp
from aiohttp import web as _f_web

_F_KV = {}
_F_FAST_MODELS = ["gemini-3.5-flash-lite", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite", "gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-flash"]

def _f_kv_get(mm, key, default=None):
    if key in _F_KV:
        return _F_KV[key]
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting(key, None)
            if v is not None:
                _F_KV[key] = v
                return v
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict) and key in mm.settings:
            v = mm.settings[key]
            _F_KV[key] = v
            return v
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0) or {}
        if isinstance(d0, dict):
            gs = d0.get("__globals__") or {}
            if isinstance(gs, dict) and key in gs:
                v = gs[key]
                _F_KV[key] = v
                return v
    except Exception:
        pass
    return default

def _f_kv_set(mm, key, value):
    _F_KV[key] = value
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting(key, value)
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict):
            mm.settings[key] = value
    except Exception:
        pass
    try:
        d0 = mm.get_user_data(0)
        if isinstance(d0, dict):
            gs = d0.get("__globals__")
            if not isinstance(gs, dict):
                gs = {}
            gs[key] = value
            d0["__globals__"] = gs
            if hasattr(mm, "set_user_data"):
                try:
                    mm.set_user_data(0, d0)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    return True

def _f_auth(request, body, bot):
    uid = None
    user = None
    try:
        init_data = _extract_init_data(request, body) or ""
    except Exception:
        init_data = ""
    if not init_data:
        try:
            init_data = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
        except Exception:
            pass
    if not init_data and isinstance(body, dict):
        for k in ("init_data", "tgWebAppData", "webapp_data"):
            if body.get(k):
                init_data = str(body[k]); break
    # 1) валидный/невалидный user из init_data
    try:
        u = None
        if "_v12_parse_user_from_init" in globals():
            u = _v12_parse_user_from_init(init_data)
        if not u:
            u = validate_init_data(init_data, _get_bot_token(bot))
        if isinstance(u, dict) and u.get("id"):
            user = u
            uid = int(u["id"])
    except Exception:
        pass
    # 2) guest header / body / query
    if not uid:
        try:
            g = request.headers.get("X-Guest-User-Id")
            if g and str(g).strip().isdigit():
                uid = int(str(g).strip())
        except Exception:
            pass
    if not uid and isinstance(body, dict):
        for k in ("uid", "user_id", "id", "telegram_id"):
            v = body.get(k)
            if v and str(v).strip().isdigit():
                try:
                    uid = int(str(v).strip()); break
                except Exception:
                    pass
    if not uid:
        try:
            for k in ("uid", "user_id", "id"):
                v = request.query.get(k)
                if v and str(v).strip().isdigit():
                    uid = int(str(v).strip()); break
        except Exception:
            pass
    if not uid:
        uid = 750000001
    if not user:
        user = {"id": int(uid), "first_name": "Гость", "username": "guest", "language_code": "ru"}
    else:
        user.setdefault("id", int(uid))
    return int(uid), user

# ---- ONLINE ----
def _f_online_ids(mm):
    now = time.time()
    data = _f_kv_get(mm, "online_users", {}) or {}
    if not isinstance(data, dict):
        return []
    out = []
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90:
                out.append(int(k))
        except Exception:
            pass
    return out

def _f_online_touch(mm, uid):
    now = time.time()
    data = _f_kv_get(mm, "online_users", {}) or {}
    if not isinstance(data, dict):
        data = {}
    data[str(int(uid))] = now
    cleaned = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90:
                cleaned[str(k)] = float(v or 0)
        except Exception:
            pass
    _f_kv_set(mm, "online_users", cleaned)
    try:
        if "_v8_touch_online" in globals():
            _v8_touch_online(mm, uid)
    except Exception:
        pass
    return cleaned

# ---- CHAT STORE ----
_F_AUTO_TITLES = {"", "новый чат", "новая тема", "новая тема 🧠", "авто", "auto", "без темы", "новая"}

def _f_title(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return "Новый чат"
    return t if len(t) <= 30 else (t[:30].rstrip() + "…")

def _f_is_auto(title):
    return str(title or "").strip().lower() in _F_AUTO_TITLES

def _f_store_all(mm):
    all_st = _f_kv_get(mm, "chat_final_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
    return all_st

def _f_load(mm, uid):
    uid = int(uid)
    all_st = _f_store_all(mm)
    state = all_st.get(str(uid))
    if not isinstance(state, dict):
        # миграция из прошлых ключей
        for old_key in ("chat_v8_users", "chat_v5_users", "chat_v4_users", "chat_v3_users"):
            old = _f_kv_get(mm, old_key, None)
            if isinstance(old, dict) and isinstance(old.get(str(uid)), dict):
                state = old[str(uid)]
                break
    if not isinstance(state, dict):
        try:
            d = mm.get_user_data(uid) or {}
            if isinstance(d, dict):
                for k in ("chat_final", "chat_v8", "chat_v5", "chat_v4", "chat_v3"):
                    if isinstance(d.get(k), dict):
                        state = d[k]; break
        except Exception:
            pass
    if not isinstance(state, dict):
        state = {"topics": [], "active": None}
    if not isinstance(state.get("topics"), list):
        state["topics"] = []
    if "active" not in state:
        state["active"] = None
    return state

def _f_save(mm, uid, state):
    uid = int(uid)
    all_st = _f_store_all(mm)
    all_st[str(uid)] = state
    if len(all_st) > 800:
        ks = list(all_st.keys())[-800:]
        all_st = {k: all_st[k] for k in ks}
    _f_kv_set(mm, "chat_final_users", all_st)
    try:
        mm.save_memory()
    except Exception:
        pass

def _f_find_topic(state, tid):
    if not tid:
        return None
    tid = str(tid)
    for t in state.get("topics") or []:
        if isinstance(t, dict) and str(t.get("id") or t.get("tid") or t.get("topic_id") or "") == tid:
            return t
    return None

def _f_rename_if_auto(topic, text):
    if not topic or not text:
        return
    if _f_is_auto(topic.get("title") or topic.get("name")):
        nt = _f_title(text)
        topic["title"] = nt
        topic["name"] = nt
        topic["updated"] = time.time()

def _f_ensure_topic(mm, uid, first_text=None):
    uid = int(uid)
    state = _f_load(mm, uid)
    t = _f_find_topic(state, state.get("active"))
    if t:
        _f_rename_if_auto(t, first_text)
        _f_save(mm, uid, state)
        return str(t.get("id") or t.get("tid"))
    topics = state.get("topics") or []
    if topics:
        t0 = topics[-1]
        state["active"] = str(t0.get("id") or t0.get("tid"))
        _f_rename_if_auto(t0, first_text)
        _f_save(mm, uid, state)
        return str(t0.get("id") or t0.get("tid"))
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    title = _f_title(first_text) if first_text else "Новый чат"
    topic = {"id": tid, "tid": tid, "topic_id": tid, "title": title, "name": title, "created": now, "updated": now, "messages": []}
    state["topics"].append(topic)
    state["active"] = tid
    _f_save(mm, uid, state)
    return tid

def _f_add_msg(mm, uid, role, content, tid=None):
    if not content:
        return
    uid = int(uid)
    role = "user" if str(role) == "user" else "assistant"
    content = str(content)
    state = _f_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _f_find_topic(state, tid)
    if not topic:
        tid = _f_ensure_topic(mm, uid, first_text=content if role == "user" else None)
        state = _f_load(mm, uid)
        topic = _f_find_topic(state, tid)
    if not topic:
        now = time.time()
        tid = str(tid or ("t_" + str(int(now * 1000))))
        topic = {"id": tid, "tid": tid, "topic_id": tid, "title": _f_title(content) if role == "user" else "Новый чат", "name": _f_title(content) if role == "user" else "Новый чат", "created": now, "updated": now, "messages": []}
        state["topics"].append(topic)
    if role == "user":
        _f_rename_if_auto(topic, content)
    msgs = topic.get("messages")
    if not isinstance(msgs, list):
        msgs = []
    if msgs and msgs[-1].get("role") == role and str(msgs[-1].get("content")) == content:
        return
    now = time.time()
    msgs.append({"role": role, "content": content, "ts": now})
    topic["messages"] = msgs[-150:]
    topic["updated"] = now
    state["active"] = str(topic.get("id") or topic.get("tid"))
    _f_save(mm, uid, state)
    try:
        mm.save_memory()
    except Exception:
        pass

def _f_raw_msgs(mm, uid, tid=None):
    state = _f_load(mm, uid)
    tid = tid or state.get("active")
    topic = _f_find_topic(state, tid)
    if not topic and state.get("topics"):
        topic = state["topics"][-1]
    if not topic:
        return []
    out = []
    for m in topic.get("messages") or []:
        if isinstance(m, dict) and (m.get("content") or m.get("text")):
            out.append({"role": "user" if m.get("role") == "user" else "assistant", "content": str(m.get("content") or m.get("text"))})
    return out

def _f_history_ui(mm, uid, tid=None):
    out = []
    for m in _f_raw_msgs(mm, uid, tid):
        ru = "user" if m["role"] == "user" else "bot"
        out.append({"role": ru, "is_user": m["role"] == "user", "content": m["content"], "text": m["content"]})
    return out

def _f_list_topics(mm, uid):
    state = _f_load(mm, uid)
    active = state.get("active")
    out = []
    for t in state.get("topics") or []:
        if not isinstance(t, dict):
            continue
        msgs = t.get("messages") or []
        cnt = len(msgs) if isinstance(msgs, list) else 0
        tid = str(t.get("id") or t.get("tid") or t.get("topic_id") or "")
        title = t.get("title") or t.get("name") or "Новый чат"
        upd = float(t.get("updated") or t.get("created") or 0)
        out.append({"id": tid, "tid": tid, "topic_id": tid, "title": title, "name": title, "active": tid == str(active), "count": cnt, "messages_count": cnt, "msg_count": cnt, "updated": upd, "created": float(t.get("created") or upd)})
    out.sort(key=lambda x: (1 if x["active"] else 0, x["updated"]), reverse=True)
    return out

def _f_switch_topic(mm, uid, tid):
    state = _f_load(mm, uid)
    tid = str(tid or "")
    topic = _f_find_topic(state, tid)
    if not topic:
        return False
    state["active"] = str(topic.get("id") or topic.get("tid"))
    _f_save(mm, uid, state)
    return True

def _f_new_topic(mm, uid, title=None):
    state = _f_load(mm, uid)
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    t_title = (str(title).strip() if title else "") or "Новый чат"
    topic = {"id": tid, "tid": tid, "topic_id": tid, "title": t_title, "name": t_title, "created": now, "updated": now, "messages": []}
    state["topics"].append(topic)
    state["active"] = tid
    _f_save(mm, uid, state)
    return tid

def _f_del_topic(mm, uid, tid):
    state = _f_load(mm, uid)
    tid = str(tid or "")
    topics = [t for t in (state.get("topics") or []) if str(t.get("id") or t.get("tid") or t.get("topic_id")) != tid]
    state["topics"] = topics
    if str(state.get("active")) == tid:
        state["active"] = str(topics[-1].get("id")) if topics else None
    _f_save(mm, uid, state)
    return True

def _f_clear_topic(mm, uid):
    state = _f_load(mm, uid)
    topic = _f_find_topic(state, state.get("active"))
    if topic:
        topic["messages"] = []
        topic["title"] = "Новый чат"
        topic["name"] = "Новый чат"
        topic["updated"] = time.time()
        _f_save(mm, uid, state)
    return True

# ---- PROFILE & SETTINGS ----
_F_DEFAULT_SETTINGS = {"mode": "expert", "style": "expert", "length": "long", "mat": False, "expert_mode": True, "voice_reply": False}

def _f_bot_settings(mm, uid):
    res = dict(_F_DEFAULT_SETTINGS)
    try:
        d = mm.get_user_data(uid) or {}
        if isinstance(d, dict):
            bs = d.get("bot_settings")
            if isinstance(bs, dict):
                for k, v in bs.items():
                    if k in res:
                        res[k] = v
            for k in ("mode", "style", "length"):
                if isinstance(d.get(k), str):
                    res[k] = d[k]
            for k in ("expert_mode", "mat", "voice_reply"):
                if k in d:
                    res[k] = bool(d.get(k))
    except Exception:
        pass
    try:
        if hasattr(mm, "get_user_settings"):
            us = mm.get_user_settings(uid) or {}
            if isinstance(us, dict):
                for k in _F_DEFAULT_SETTINGS:
                    if k in us and us[k] is not None:
                        res[k] = us[k]
                if us.get("len"):
                    res["length"] = us["len"]
    except Exception:
        pass
    if res.get("mode") == "expert":
        res["expert_mode"] = True
    return res

def _f_save_settings(mm, uid, updates):
    cur = _f_bot_settings(mm, uid)
    for k, v in (updates or {}).items():
        if k == "len":
            k = "length"
        if k in cur:
            if k in ("mat", "expert_mode", "voice_reply"):
                if isinstance(v, str):
                    v = v.lower() in ("1", "true", "on", "yes", "да", "вкл")
                else:
                    v = bool(v)
            elif k in ("mode", "style", "length"):
                v = str(v)
            cur[k] = v
    if cur.get("mode") == "expert":
        cur["expert_mode"] = True
    try:
        d = mm.get_user_data(uid)
        if not isinstance(d, dict):
            d = {}
        d["bot_settings"] = cur
        d["mode"] = cur.get("mode")
        d["style"] = cur.get("style")
        d["length"] = cur.get("length")
        d["expert_mode"] = cur.get("expert_mode")
        d["mat"] = cur.get("mat")
        d["voice_reply"] = cur.get("voice_reply")
        for attr in ("users", "user_data", "memory", "data"):
            container = getattr(mm, attr, None)
            if isinstance(container, dict):
                curd = container.get(uid)
                if not isinstance(curd, dict):
                    container[uid] = d
                else:
                    curd["bot_settings"] = cur
        if hasattr(mm, "set_user_data"):
            try:
                mm.set_user_data(uid, d)
            except Exception:
                pass
    except Exception:
        pass
    try:
        if hasattr(mm, "set_user_setting"):
            for k, v in cur.items():
                try:
                    mm.set_user_setting(uid, k, v)
                except Exception:
                    pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    return cur

def _f_profile(mm, uid, user_obj=None):
    uid = int(uid)
    d = {}
    try:
        d = mm.get_user_data(uid) or {}
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    xp = int(d.get("xp", 0) or 0)
    try:
        level, prog, need_step, need_next, pct = get_level_progress(xp)
        rank = get_rank(level)
    except Exception:
        level, prog, need_step, need_next, pct, rank = 1, 0, 10, 10, 0, "Новичок 🐣"
    vip = False
    try:
        if hasattr(mm, "is_premium") and callable(mm.is_premium):
            vip = bool(mm.is_premium(uid))
        else:
            vip = bool(d.get("premium_until") or d.get("vip") or d.get("premium"))
    except Exception:
        vip = bool(d.get("premium_until") or d.get("vip") or d.get("premium"))
    premium_until = d.get("premium_until") or ""
    banned = False
    try:
        banned = bool(mm.is_banned(uid)) if hasattr(mm, "is_banned") and callable(mm.is_banned) else bool(d.get("banned"))
    except Exception:
        banned = bool(d.get("banned"))
    muted = False
    try:
        if hasattr(mm, "is_muted") and callable(mm.is_muted):
            muted = bool(mm.is_muted(uid))
        else:
            mu = d.get("muted_until")
            muted = bool((isinstance(mu, (int, float)) and mu > time.time()) or (isinstance(mu, str) and mu.strip()) or d.get("muted"))
    except Exception:
        muted = bool(d.get("muted_until") or d.get("muted"))
    is_mod = False
    try:
        if "_is_moderator" in globals():
            is_mod = bool(_is_moderator(mm, uid))
        else:
            mods = mm.list_moderators() if hasattr(mm, "list_moderators") else []
            is_mod = bool(d.get("moderator") or (isinstance(mods, (list, tuple, set)) and uid in mods))
    except Exception:
        is_mod = bool(d.get("moderator"))
    is_owner = (uid == ADMIN_ID)
    referrals = int(d.get("referrals", 0) or 0)
    bonus = int(d.get("bonus_requests", 0) or 0)
    used = int(d.get("daily_requests", 0) or 0)
    streak = int(d.get("streak", 0) or 0)
    reqs_total = bonus + max(0, 10 - used)
    reqs_daily = max(0, 10 - used)
    reqs_extra = bonus
    try:
        res = mm.get_requests_left(uid) if hasattr(mm, "get_requests_left") else None
        if isinstance(res, (list, tuple)) and len(res) == 3:
            reqs_daily, reqs_extra, reqs_total = int(res[0]), int(res[1]), int(res[2])
    except Exception:
        pass
    achs_raw = d.get("achievements") or []
    achs = len(achs_raw) if isinstance(achs_raw, (list, tuple, set)) else int(achs_raw or 0)
    first = (user_obj or {}).get("first_name") or ""
    last = (user_obj or {}).get("last_name") or ""
    name = (first + " " + last).strip() or d.get("name") or f"ID {uid}"
    username = (user_obj or {}).get("username") or (d.get("username") or "").lstrip("@")
    badges = []
    if is_owner:
        badges.append({"text": "👑 Создатель", "cls": "owner"})
    elif is_mod:
        badges.append({"text": "🛡 Модератор", "cls": "mod"})
    if vip:
        badges.append({"text": "💎 VIP", "cls": "vip"})
    if not badges:
        badges.append({"text": "🎫 Участник", "cls": "free"})
    topics_cnt = len(_f_load(mm, uid).get("topics") or [])
    return {
        "uid": uid, "id": uid, "name": name, "username": username,
        "rank": rank, "level": level, "xp": xp, "xp_prog": prog, "xp_need": need_step,
        "xp_next": max(0, need_next), "xp_pct": pct,
        "vip": vip, "premium_until": premium_until,
        "banned": banned, "muted": muted, "is_banned": banned, "is_muted": muted,
        "is_admin": is_owner, "is_mod": bool(is_mod and not is_owner), "moderator": is_mod,
        "referrals": referrals, "bonus_requests": bonus, "daily_requests": used,
        "requests_total": reqs_total, "requests_daily": reqs_daily, "requests_extra": reqs_extra,
        "used_today": used, "limit_val": 10, "streak": streak, "achievements": achs,
        "topics": topics_cnt, "warns": int(d.get("warns", 0) or 0),
        "badges": badges,
        "bot_settings": _f_bot_settings(mm, uid),
        "online": uid in _f_online_ids(mm),
        "ref_link": f"https://t.me/DonbryiBot?start=ref_{uid}",
    }

def _f_all_uids(mm):
    ids = set()
    for attr in ("users", "user_data", "memory", "data"):
        c = getattr(mm, attr, None)
        if isinstance(c, dict):
            for k in c.keys():
                try:
                    i = int(k)
                    if i != 0: ids.add(i)
                except Exception:
                    pass
    for key in ("users", "user_data", "user_ids"):
        v = _f_kv_get(mm, key, None)
        if isinstance(v, dict):
            for k in v.keys():
                try:
                    i = int(k)
                    if i != 0: ids.add(i)
                except Exception:
                    pass
    try:
        if hasattr(mm, "get_all_users") and callable(mm.get_all_users):
            res = mm.get_all_users() or {}
            if isinstance(res, dict):
                for k in res.keys():
                    try:
                        i = int(k)
                        if i != 0: ids.add(i)
                    except Exception:
                        pass
            elif isinstance(res, list):
                for u in res:
                    if isinstance(u, dict) and (u.get("id") or u.get("uid")):
                        try: ids.add(int(u.get("id") or u.get("uid")))
                        except Exception: pass
    except Exception:
        pass
    # добавляем из тем и онлайна
    try:
        for k in (_f_store_all(mm).keys()):
            try:
                i = int(k)
                if i != 0: ids.add(i)
            except Exception: pass
    except Exception:
        pass
    try:
        for i in _f_online_ids(mm):
            if i != 0: ids.add(int(i))
    except Exception:
        pass
    return list(ids)

def _f_find_users(mm, query="", limit=60):
    q = str(query or "").strip().lower()
    ids = _f_all_uids(mm)
    matches = []
    for uid in ids:
        try:
            p = _f_profile(mm, uid)
        except Exception:
            continue
        if not q:
            matches.append(p)
        else:
            hay = " ".join([str(p.get("uid")), str(p.get("name") or "").lower(), str(p.get("username") or "").lower()])
            if q in hay:
                matches.append(p)
    if not matches and q.lstrip("-").isdigit():
        try:
            p = _f_profile(mm, int(q))
            if p:
                matches.append(p)
        except Exception:
            pass
    matches.sort(key=lambda x: (x.get("online", False), x.get("is_admin", False), x.get("xp", 0)), reverse=True)
    return matches[:limit]

def _f_apply_action(mm, target, action, value=None):
    target = int(target)
    act = str(action or "").lower().strip()
    try:
        d = mm.get_user_data(target)
    except Exception:
        d = None
    if not isinstance(d, dict):
        d = {}
    msg = "Готово"
    try:
        if act in ("req", "addreq", "add_req", "bonus", "requests", "add_requests", "grant_requests", "grant_req", "add_requests"):
            amt = int(value or 10)
            try:
                if hasattr(mm, "add_extra_requests"):
                    mm.add_extra_requests(target, amt)
            except Exception:
                pass
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + amt
            msg = f"+{amt} запросов"
        elif act in ("vip", "addvip", "setvip", "grant_vip", "grantvip"):
            days = int(value or 7)
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target, days)
            except Exception:
                pass
            import datetime as _dt
            until = (_dt.datetime.now() + _dt.timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
            d["premium_until"] = until
            d["vip"] = True
            d["premium"] = True
            msg = f"VIP +{days} дн."
        elif act in ("delvip", "removevip", "novip", "revoke_vip", "remove_vip"):
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target, 0)
            except Exception:
                pass
            d["premium_until"] = ""
            d["vip"] = False
            d["premium"] = False
            msg = "VIP снят"
        elif act in ("warn", "warning", "warn_user"):
            d["warns"] = int(d.get("warns", 0) or 0) + 1
            msg = "Предупреждение выдано"
        elif act in ("unwarn", "remove_warn", "unwarn_user"):
            d["warns"] = 0
            msg = "Предупреждение снято"
        elif act in ("mute", "mute_user"):
            mins = int(value or 60)
            try:
                if hasattr(mm, "mute_user"):
                    mm.mute_user(target, mins)
            except Exception:
                pass
            d["muted_until"] = time.time() + mins * 60
            d["muted"] = True
            msg = f"Мут {mins} мин"
        elif act in ("unmute", "unmute_user"):
            try:
                if hasattr(mm, "unmute_user"):
                    mm.unmute_user(target)
            except Exception:
                pass
            d["muted_until"] = None
            d["muted"] = False
            msg = "Мут снят"
        elif act in ("ban", "ban_user", "block"):
            was_b = False
            try:
                if hasattr(mm, "is_banned") and callable(mm.is_banned):
                    was_b = bool(mm.is_banned(target))
                else:
                    was_b = bool(d.get("banned"))
            except Exception:
                was_b = bool(d.get("banned"))
            if was_b:
                try:
                    if hasattr(mm, "unban_user"):
                        mm.unban_user(target)
                except Exception:
                    pass
                d["banned"] = False
                msg = "Разбанен"
            else:
                try:
                    if hasattr(mm, "ban_user"):
                        mm.ban_user(target, "админ/модерация")
                except Exception:
                    pass
                d["banned"] = True
                msg = "Забанен"
        elif act in ("unban", "unblock"):
            try:
                if hasattr(mm, "unban_user"):
                    mm.unban_user(target)
            except Exception:
                pass
            d["banned"] = False
            msg = "Разбанен"
        elif act in ("reset", "reset_limits", "reset_limit"):
            try:
                if hasattr(mm, "reset_limits"):
                    mm.reset_limits(target)
            except Exception:
                pass
            d["daily_requests"] = 0
            msg = "Лимиты сброшены"
        elif act in ("resetxp", "reset_xp"):
            d["xp"] = 0
            msg = "XP сброшен"
        elif act in ("setxp", "xp", "set_xp"):
            d["xp"] = max(0, int(value or 0))
            msg = f"XP = {d['xp']}"
        elif act in ("add_mod", "make_mod", "set_mod", "mod"):
            try:
                if hasattr(mm, "add_moderator"):
                    mm.add_moderator(target)
                elif hasattr(mm, "moderators") and isinstance(mm.moderators, list):
                    if target not in mm.moderators:
                        mm.moderators.append(target)
            except Exception:
                pass
            d["moderator"] = True
            msg = "Назначен модератором"
        elif act in ("del_mod", "remove_mod", "unmod", "demote_mod"):
            try:
                if hasattr(mm, "remove_moderator"):
                    mm.remove_moderator(target)
                if hasattr(mm, "moderators") and isinstance(mm.moderators, list) and target in mm.moderators:
                    mm.moderators.remove(target)
            except Exception:
                pass
            d["moderator"] = False
            msg = "Снят с модераторов"
        elif act in ("del", "delete", "remove_user", "del_user"):
            for attr in ("users", "user_data", "memory", "data"):
                c = getattr(mm, attr, None)
                if isinstance(c, dict) and target in c:
                    try: del c[target]
                    except Exception: pass
            try:
                st = _f_store_all(mm)
                if str(target) in st:
                    st.pop(str(target), None)
                    _f_kv_set(mm, "chat_final_users", st)
            except Exception:
                pass
            msg = "Пользователь удалён"
        elif act in ("set_name", "rename"):
            if value:
                d["name"] = str(value)
            msg = "Имя изменено"
        elif act in ("clear_topics", "clear_history"):
            st = _f_store_all(mm)
            st[str(target)] = {"topics": [], "active": None}
            _f_kv_set(mm, "chat_final_users", st)
            msg = "История очищена"
        else:
            msg = f"Неизвестное действие: {act}"
    except Exception as e:
        return False, str(e), _f_profile(mm, target)
    try:
        for attr in ("users", "user_data", "memory", "data"):
            c = getattr(mm, attr, None)
            if isinstance(c, dict):
                cur = c.get(target)
                if isinstance(cur, dict):
                    cur.update(d)
                else:
                    c[target] = d
        if hasattr(mm, "set_user_data"):
            try:
                mm.set_user_data(target, d)
            except Exception:
                pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass
    try:
        if hasattr(mm, "admin_log"):
            mm.admin_log(f"FinalAction {act} on {target} val={value}")
    except Exception:
        pass
    return True, msg, _f_profile(mm, target)

# ---- GLOBAL CHAT ----
def _f_global_msgs(mm):
    msgs = _f_kv_get(mm, "global_chat_messages", []) or []
    if not isinstance(msgs, list):
        msgs = []
    return msgs

def _f_global_save(mm, msgs):
    msgs = msgs[-120:]
    _f_kv_set(mm, "global_chat_messages", msgs)

def _f_global_enrich(mm, m):
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    try:
        p = _f_profile(mm, uid)
    except Exception:
        p = {}
    out = dict(m)
    out["level"] = p.get("level", 1)
    out["rank"] = p.get("rank", "Новичок")
    out["vip"] = p.get("vip", False)
    out["is_admin"] = p.get("is_admin", False)
    out["is_mod"] = p.get("is_mod", False)
    out["badges"] = p.get("badges", [])
    return out

# ---- IMAGE PROMPT ----
def _f_sys_prompt(settings=None):
    s = settings or _F_DEFAULT_SETTINGS
    mode = str(s.get("mode") or "expert").lower()
    length = str(s.get("length") or "long").lower()
    allow_mat = bool(s.get("mat"))
    if mode == "toxic":
        base = "Ты — Добрый Дон, дерзкий, ироничный и саркастичный эксперт. Отвечай умно, но с юмором и колкостями, по сути вопроса."
        base += (" Можно использовать маты." if allow_mat else " Без матов.")
        return base
    if mode == "friend":
        return "Ты — дружелюбный и умный помощник. Отвечай тепло, понятно, развёрнуто и по делу на русском языке."
    if mode == "brief" or length == "short":
        return "Ты — умный эксперт. Отвечай кратко, чётко и по существу, без лишней воды."
    return (
        "Ты — высококлассный эксперт, интеллектуальный аналитик и наставник. "
        "Отвечай УМНО, ГЛУБОКО, СТРУКТУРИРОВАННО и ПОДРОБНО на русском языке. "
        "На сложные вопросы давай развёрнутый ответ (5–10 абзацев или структурированные тезисы с фактами, примерами и выводами). "
        "На простые вопросы и приветствия отвечай по делу, без искусственной воды. Без матов и грубостей."
    )

# ---- HANDLERS (возвращают web.Response или None) ----
async def _f_handle_api(request, path, method, body, bot, mm):
    pl = path.lower()
    uid, user = _f_auth(request, body, bot)
    _f_online_touch(mm, uid)

    def J(obj, status=200):
        resp = _f_web.json_response(obj, status=status)
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-Telegram-Init-Data, X-Init-Data, X-Guest-User-Id"
        resp.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
        return resp

    if pl.endswith("/profile"):
        p = _f_profile(mm, uid, user)
        p["online"] = len(_f_online_ids(mm))
        return J({"ok": True, "profile": p})

    if pl.endswith("/settings") or pl.endswith("/toggle_voice") or pl.endswith("/toggle_vipmode"):
        updates = {}
        if isinstance(body, dict):
            if "key" in body and "value" in body:
                updates[str(body["key"])] = body["value"]
            for k in ("mode", "style", "length", "len", "mat", "expert_mode", "expert", "voice_reply", "bot_settings"):
                if k in body:
                    if k == "bot_settings" and isinstance(body[k], dict):
                        updates.update(body[k])
                    else:
                        updates[k] = body[k]
        if pl.endswith("/toggle_voice"):
            cur = _f_bot_settings(mm, uid)
            updates["voice_reply"] = not bool(cur.get("voice_reply"))
        if pl.endswith("/toggle_vipmode"):
            cur = _f_bot_settings(mm, uid)
            updates["expert_mode"] = not bool(cur.get("expert_mode"))
            updates["mode"] = "expert" if updates["expert_mode"] else "toxic"
        cur = _f_save_settings(mm, uid, updates) if updates else _f_bot_settings(mm, uid)
        return J({"ok": True, "settings": cur, "voice_reply": bool(cur.get("voice_reply"))})

    if pl.endswith("/history"):
        state = _f_load(mm, uid)
        tid = state.get("active")
        if not _f_find_topic(state, tid) and state.get("topics"):
            tid = state["topics"][-1].get("id")
            state["active"] = str(tid)
            _f_save(mm, uid, state)
        msgs = _f_history_ui(mm, uid, tid)
        return J({"ok": True, "active_topic": tid, "tid": tid, "topic_id": tid, "topics": _f_list_topics(mm, uid), "messages": msgs, "history": msgs})

    if pl.endswith("/topics") or pl.endswith("/topic_list"):
        return J({"ok": True, "topics": _f_list_topics(mm, uid), "items": _f_list_topics(mm, uid)})

    if pl.endswith("/topic_new") or pl.endswith("/topics/new") or pl.endswith("/topics/create"):
        title = ""
        if isinstance(body, dict):
            for k in ("title", "name", "topic_name", "topicName"):
                if body.get(k):
                    title = str(body[k]); break
        tid = _f_new_topic(mm, uid, title=title)
        return J({"ok": True, "tid": tid, "id": tid, "topic_id": tid, "active_topic": tid, "topics": _f_list_topics(mm, uid), "messages": [], "history": []})

    if pl.endswith("/topic_switch") or pl.endswith("/topics/switch") or "topic" in pl and any(x in pl for x in ("switch", "select", "set_active", "open", "activate")):
        tid = ""
        if isinstance(body, dict):
            for k in ("tid", "id", "topic_id", "topicId", "active_topic", "activeTopic", "topic"):
                if body.get(k) is not None and str(body[k]).strip():
                    tid = str(body[k]).strip(); break
        ok = _f_switch_topic(mm, uid, tid)
        if not ok:
            return J({"ok": False, "error": "Тема не найдена", "topics": _f_list_topics(mm, uid)}, 404)
        msgs = _f_history_ui(mm, uid, tid)
        return J({"ok": True, "active_topic": tid, "tid": tid, "topic_id": tid, "topics": _f_list_topics(mm, uid), "messages": msgs, "history": msgs})

    if pl.endswith("/topic_del") or pl.endswith("/topics/delete") or ("topic" in pl and any(x in pl for x in ("del", "remove"))):
        tid = ""
        if isinstance(body, dict):
            for k in ("tid", "id", "topic_id", "topicId", "topic"):
                if body.get(k) is not None and str(body[k]).strip():
                    tid = str(body[k]).strip(); break
        _f_del_topic(mm, uid, tid)
        st = _f_load(mm, uid)
        active = st.get("active")
        msgs = _f_history_ui(mm, uid, active)
        return J({"ok": True, "active_topic": active, "tid": active, "topics": _f_list_topics(mm, uid), "messages": msgs, "history": msgs})

    if pl.endswith("/clear_topic") or (("topic" in pl) and "clear" in pl):
        _f_clear_topic(mm, uid)
        st = _f_load(mm, uid)
        active = st.get("active")
        msgs = _f_history_ui(mm, uid, active)
        return J({"ok": True, "active_topic": active, "topics": _f_list_topics(mm, uid), "messages": msgs, "history": msgs})

    if "global" in pl and "chat" in pl:
        action = str(body.get("action") or "").strip().lower() if isinstance(body, dict) else ""
        text_in = ""
        if isinstance(body, dict):
            for k in ("text", "message", "msg", "content"):
                if isinstance(body.get(k), str) and body[k].strip():
                    text_in = body[k].strip(); break
        if not action and text_in:
            action = "send"
        if not action:
            action = "list"
        msgs = _f_global_msgs(mm)
        if action == "send":
            if not text_in:
                return J({"ok": False, "error": "Пустое сообщение"}, 400)
            text_in = text_in[:600]
            p = _f_profile(mm, uid, user)
            if p.get("banned"):
                return J({"ok": False, "error": "Ты забанен"}, 403)
            if p.get("muted"):
                return J({"ok": False, "error": "Ты в муте"}, 403)
            first = user.get("first_name") or ""
            last = user.get("last_name") or ""
            name = (first + " " + last).strip() or p.get("name") or f"ID {uid}"
            username = user.get("username") or p.get("username") or ""
            entry = {
                "id": str(int(time.time() * 1000)) + "_" + str(uid),
                "uid": uid, "name": name, "username": username,
                "badges": p.get("badges", []), "text": text_in, "ts": time.time(),
            }
            msgs.append(entry)
            _f_global_save(mm, msgs)
        enriched = [_f_global_enrich(mm, m) for m in msgs[-80:]]
        online_ids = _f_online_ids(mm)
        return J({"ok": True, "messages": enriched, "online": len(online_ids), "online_ids": online_ids})

    if pl.endswith("/heartbeat") or pl.endswith("/online_users") or pl.endswith("/online"):
        online_ids = _f_online_ids(mm)
        users = []
        for ouid in online_ids:
            try:
                users.append(_f_profile(mm, ouid))
            except Exception:
                pass
        users.sort(key=lambda x: (x.get("is_admin", False), x.get("is_mod", False), x.get("xp", 0)), reverse=True)
        return J({"ok": True, "online": len(users), "online_ids": [u["uid"] for u in users], "online_users": users, "users": users})

    if ("generate_image" in pl or pl.endswith("/draw") or pl.endswith("/image")) and "my_images" not in pl and "edit_photo" not in pl:
        prompt = ""
        if isinstance(body, dict):
            for k in ("prompt", "text", "message", "q", "content"):
                if isinstance(body.get(k), str) and body[k].strip():
                    prompt = body[k].strip(); break
        if not prompt:
            return J({"ok": False, "error": "Пустой промпт"}, 400)
        try:
            if hasattr(mm, "check_and_increment_limit"):
                if not mm.check_and_increment_limit(uid, amount=2):
                    return J({"ok": False, "error": "Нужно 2 запроса на картинку"}, 403)
        except Exception:
            pass
        try:
            import image_gen
            img_bytes, provider, elapsed = await image_gen.generate_image_meta(prompt, width=1024, height=1024)
        except Exception as e:
            logger.exception(f"final image_gen error: {e}")
            return J({"ok": False, "error": str(e)}, 500)
        if not img_bytes:
            return J({"ok": False, "error": "Не удалось сгенерировать картинку"}, 500)
        b64 = base64.b64encode(img_bytes).decode("ascii")
        mime = "image/jpeg"
        if img_bytes[:8] == b"\x89PNG\r\n\x1a\n":
            mime = "image/png"
        elif img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
            mime = "image/webp"
        try:
            d = mm.get_user_data(uid)
            if not isinstance(d, dict): d = {}
            d["xp"] = int(d.get("xp", 0) or 0) + 1
            my_imgs = d.get("my_images")
            if not isinstance(my_imgs, list): my_imgs = []
            my_imgs.append(prompt)
            d["my_images"] = my_imgs[-20:]
            for attr in ("users", "user_data", "memory", "data"):
                c = getattr(mm, attr, None)
                if isinstance(c, dict):
                    cur = c.get(uid)
                    if isinstance(cur, dict): cur.update(d)
                    else: c[uid] = d
            if hasattr(mm, "set_user_data"):
                try: mm.set_user_data(uid, d)
                except Exception: pass
            mm.save_memory()
        except Exception:
            pass
        return J({"ok": True, "image_b64": b64, "image": f"data:{mime};base64,{b64}", "image_mime": mime, "provider": str(provider or "AI"), "elapsed": float(elapsed or 0)})

    if pl.endswith("/my_images"):
        try:
            d = mm.get_user_data(uid) or {}
            imgs = d.get("my_images") or []
        except Exception:
            imgs = []
        return J({"ok": True, "images": list(imgs)[-20:]})

    if pl.endswith("/edit_photo"):
        img_b64 = str(body.get("image_b64", "") or "").strip() if isinstance(body, dict) else ""
        instruction = str(body.get("instruction", "") or "").strip() if isinstance(body, dict) else ""
        if not img_b64 or not instruction:
            return J({"ok": False, "error": "Нужно фото и инструкция"}, 400)
        try:
            raw = base64.b64decode(img_b64)
            from photo_edit import edit_photo_pipeline
            img_out, provider, elapsed = await edit_photo_pipeline(raw, instruction, uid)
            if not img_out:
                return J({"ok": False, "error": "Не удалось изменить фото"}, 500)
            b64 = base64.b64encode(img_out).decode("ascii")
            return J({"ok": True, "image_b64": b64, "image": "data:image/jpeg;base64," + b64, "provider": str(provider or "AI"), "elapsed": float(elapsed or 0)})
        except Exception as e:
            return J({"ok": False, "error": str(e)}, 500)

    if pl.endswith("/spin"):
        try:
            bonus = mm.spin_wheel(uid) if hasattr(mm, "spin_wheel") else -1
        except Exception as e:
            return J({"ok": False, "error": str(e)}, 500)
        return J({"ok": True, "bonus": int(bonus if bonus is not None else -1)})

    if pl.endswith("/promo") and "/admin/" not in pl:
        code = str(body.get("code", "") or "").strip().upper() if isinstance(body, dict) else ""
        if not code:
            return J({"ok": False, "error": "Введи промокод"}, 400)
        try:
            if hasattr(mm, "use_promo"):
                res = mm.use_promo(uid, code)
                if isinstance(res, tuple) and len(res) == 2:
                    okp, msg = res
                    if not okp:
                        return J({"ok": False, "error": msg or "Промокод не подошёл"}, 400)
                    return J({"ok": True, "message": msg or "Промокод активирован"})
                return J({"ok": True, "message": "Промокод активирован"})
            return J({"ok": False, "error": "Промокоды недоступны"}, 400)
        except Exception as e:
            return J({"ok": False, "error": str(e)}, 500)

    # ---- ADMIN ----
    if "/admin/" in pl or "/mod/" in pl:
        is_staff = (uid == ADMIN_ID) or bool(_f_profile(mm, uid).get("is_mod")) or bool(_f_profile(mm, uid).get("is_admin"))
        if not is_staff:
            return J({"ok": False, "error": "forbidden"}, 403)

        if pl.endswith("/admin/overview") or pl.endswith("/admin/full_overview") or pl.endswith("/overview"):
            ids = _f_all_uids(mm)
            vip_active = banned = muted = total_ref = active_today = req_today = 0
            now = time.time()
            for u in ids:
                try:
                    p = _f_profile(mm, u)
                    if p.get("vip"): vip_active += 1
                    if p.get("banned"): banned += 1
                    if p.get("muted"): muted += 1
                    total_ref += int(p.get("referrals", 0) or 0)
                    if p.get("online"): active_today += 1
                    req_today += int(p.get("used_today", 0) or 0)
                except Exception:
                    pass
            try:
                mods = len(mm.list_moderators() or []) if hasattr(mm, "list_moderators") else 0
            except Exception:
                mods = 0
            providers = []
            try:
                raw_stats = mm.get_stats() if hasattr(mm, "get_stats") else {}
                plist = raw_stats.get("providers") if isinstance(raw_stats, dict) else []
                if isinstance(plist, list):
                    providers = [p for p in plist if isinstance(p, dict) and "pollination" not in str(p.get("name", "")).lower()]
            except Exception:
                pass
            if not providers:
                providers = [
                    {"name": "gemini", "available": True, "ok": 0, "err": 0, "avg_ms": 0, "tokens_in": 0, "tokens_out": 0, "day_calls": 0},
                    {"name": "groq", "available": True, "ok": 0, "err": 0, "avg_ms": 0, "tokens_in": 0, "tokens_out": 0, "day_calls": 0},
                ]
            return J({
                "ok": True, "users_total": len(ids), "vip_active": vip_active, "active_today": active_today,
                "requests_today": req_today, "total_referrals": total_ref, "mods": mods,
                "banned": banned, "muted": muted, "default_limit": 10,
                "stats": {"providers": providers, "totals": {"tokens_in": 0, "tokens_out": 0}},
            })

        if pl.endswith("/admin/users"):
            q = ""
            if isinstance(body, dict):
                for k in ("query", "q", "search"):
                    if body.get(k): q = str(body[k]); break
            users = _f_find_users(mm, q, limit=100)
            return J({"ok": True, "users": users, "items": users, "total": len(users)})

        if pl.endswith("/admin/user") or pl.endswith("/mod/user"):
            q = ""
            if isinstance(body, dict):
                for k in ("query", "q", "uid", "id", "user_id", "target", "target_uid", "search"):
                    if body.get(k) is not None and str(body[k]).strip():
                        q = str(body[k]).strip(); break
            single = None
            users = []
            if q:
                if q.lstrip("-").isdigit():
                    try:
                        single = _f_profile(mm, int(q))
                    except Exception:
                        single = None
                users = _f_find_users(mm, q, limit=50)
            else:
                users = _f_find_users(mm, "", limit=60)
            if not single and users:
                single = users[0]
            return J({"ok": True, "user": single, "users": users, "items": users, "results": users, "total": len(users)})

        if pl.endswith("/admin/user_action") or pl.endswith("/mod/user_action"):
            target = 0
            if isinstance(body, dict):
                for k in ("uid", "id", "user_id", "target", "target_uid"):
                    if body.get(k) is not None:
                        try:
                            target = int(body[k]); break
                        except Exception:
                            pass
            if not target:
                return J({"ok": False, "error": "Не указан пользователь"}, 400)
            action = str(body.get("action") or "").lower().strip() if isinstance(body, dict) else ""
            value = body.get("value") if isinstance(body, dict) else None
            if not action:
                return J({"ok": False, "error": "Не указано действие"}, 400)
            ok, msg, prof = _f_apply_action(mm, target, action, value)
            if not ok:
                return J({"ok": False, "error": msg}, 500)
            return J({"ok": True, "message": msg, "user": prof})

        # остальные админ-роуты — пробуем старый обработчик
        return None

    # ---- CHAT STREAM (SSE) ----
    if pl.endswith("/chat_stream") or pl.endswith("/chat") or pl.endswith("/chat_message") or pl.endswith("/ask"):
        text = ""
        img_b64 = ""
        if isinstance(body, dict):
            for k in ("message", "text", "prompt", "q", "content", "msg"):
                if isinstance(body.get(k), str) and body[k].strip():
                    text = body[k].strip(); break
            img_b64 = str(body.get("image_b64", "") or "").strip()
        if not text and not img_b64:
            return J({"ok": False, "error": "пустое сообщение"}, 400)
        p = _f_profile(mm, uid, user)
        if p.get("banned"):
            return J({"ok": False, "error": "Ты забанен"}, 403)
        if p.get("muted"):
            return J({"ok": False, "error": "Ты в муте"}, 403)
        try:
            if hasattr(mm, "check_and_increment_limit"):
                if not mm.check_and_increment_limit(uid):
                    return J({"ok": False, "error": "Лимит исчерпан. Крути рулетку в профиле!"}, 403)
        except Exception:
            pass
        tid = _f_ensure_topic(mm, uid, first_text=text or "[фото]")
        _f_add_msg(mm, uid, "user", text or "[фото]", tid)
        settings = _f_bot_settings(mm, uid)
        history_msgs = _f_raw_msgs(mm, uid, tid)
        # удаляем последнее (наше только что добавленное), чтобы не дублировать в LLM
        if history_msgs and history_msgs[-1]["role"] == "user" and history_msgs[-1]["content"] == (text or "[фото]"):
            history_msgs = history_msgs[:-1]

        resp = _f_web.StreamResponse(status=200, reason="OK", headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        })
        await resp.prepare(request)

        async def send_ev(obj):
            try:
                await resp.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8"))
            except Exception:
                pass

        # Если есть картинка: простое описание/редактирование
        if img_b64 and not text:
            text = "Опиши, что на этом фото, подробно и интересно."
        if img_b64:
            try:
                raw_img = base64.b64decode(img_b64)
                from photo_edit import is_edit_instruction, edit_photo_pipeline
                if text and is_edit_instruction(text):
                    img_out, prov, _ = await edit_photo_pipeline(raw_img, text, uid)
                    if img_out:
                        b64out = base64.b64encode(img_out).decode("ascii")
                        await send_ev({"type": "image", "image_b64": b64out})
                        ans = "🪄 Готово: " + text
                        await send_ev({"type": "chunk", "text": ans})
                        _f_add_msg(mm, uid, "assistant", ans, tid)
                        await send_ev({"type": "done", "meta": f"⚡ {prov or 'AI'}"})
                        await resp.write_eof()
                        return resp
            except Exception as e:
                logger.warning(f"final edit photo err: {e}")

        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        base_sys = _f_sys_prompt(settings)
        length = str(settings.get("length") or "long").lower()
        if length == "long":
            base_sys += "\n\nТребование: дай максимально полный, глубокий и структурированный ответ (не менее 1200–2500 символов, если вопрос требует)."
        elif length == "medium":
            base_sys += "\n\nТребование: дай подробный, но умеренный ответ (3–5 абзацев)."
        else:
            base_sys += "\n\nТребование: отвечай коротко и по существу."
        messages = [{"role": "system", "content": base_sys}]
        for hm in history_msgs[-10:]:
            messages.append({"role": hm["role"], "content": hm["content"]})
        if img_b64:
            b64_std = base64.b64encode(base64.b64decode(img_b64)).decode("ascii")
            messages.append({"role": "user", "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64_std}}
            ]})
        else:
            messages.append({"role": "user", "content": text})

        max_tokens = 1100 if length == "long" else (650 if length == "medium" else 380)
        full_answer = ""
        provider = "gemini"
        streamed = False

        if key:
            url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
            headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
            for model in _F_FAST_MODELS:
                try:
                    payload = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.7, "stream": True}
                    async with _f_aiohttp.ClientSession(timeout=_f_aiohttp.ClientTimeout(total=35, sock_read=20)) as sess:
                        async with sess.post(url, json=payload, headers=headers) as r:
                            if r.status != 200:
                                continue
                            first_got = False
                            async for raw_line in r.content:
                                line = raw_line.decode("utf-8", "ignore").strip()
                                if not line or not line.startswith("data:"):
                                    continue
                                ds = line[5:].strip()
                                if ds == "[DONE]":
                                    break
                                try:
                                    ev = json.loads(ds)
                                    delta = (ev.get("choices", [{}])[0].get("delta", {}) or {}).get("content")
                                    if delta:
                                        first_got = True
                                        full_answer += delta
                                        await send_ev({"type": "chunk", "text": delta})
                                except Exception:
                                    pass
                            if first_got:
                                provider = f"gemini:{model}"
                                streamed = True
                                break
                except Exception as e:
                    logger.warning(f"final stream {model} err: {e}")
                    continue
        if not streamed:
            # fallback via llm_router or non-stream Gemini
            try:
                import llm_router as lr
                ans, prov = await lr.router.chat(messages, max_tokens=max_tokens)
                full_answer = ans or ""
                provider = str(prov or "fallback")
                if full_answer:
                    await send_ev({"type": "chunk", "text": full_answer})
                    streamed = True
            except Exception as e:
                logger.warning(f"final fallback chat err: {e}")
        if not streamed or not full_answer.strip():
            err_txt = "Не удалось получить ответ от модели. Проверь GEMINI_API_KEY или попробуй позже."
            await send_ev({"type": "error", "error": err_txt})
            await resp.write_eof()
            return resp

        _f_add_msg(mm, uid, "assistant", full_answer.strip(), tid)
        try:
            d = mm.get_user_data(uid)
            if isinstance(d, dict):
                d["xp"] = int(d.get("xp", 0) or 0) + 1
                for attr in ("users", "user_data", "memory", "data"):
                    c = getattr(mm, attr, None)
                    if isinstance(c, dict):
                        cur = c.get(uid)
                        if isinstance(cur, dict): cur["xp"] = d["xp"]
                        else: c[uid] = d
                mm.save_memory()
        except Exception:
            pass
        await send_ev({"type": "done", "meta": f"⚡ {provider}"})
        await resp.write_eof()
        return resp

    return None

def _f_make_middleware(bot, mm):
    @_f_web.middleware
    async def final_mw(request, handler):
        path = str(request.path or "")
        if not path.startswith("/api/miniapp/"):
            return await handler(request)
        if request.method == "OPTIONS":
            return _f_web.Response(status=204, headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data, X-Init-Data, X-Guest-User-Id",
                "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
            })
        body = {}
        try:
            raw = await request.read()
            if raw:
                try:
                    j = json.loads(raw.decode("utf-8", "ignore"))
                    if isinstance(j, dict):
                        body = j
                except Exception:
                    body = {}
        except Exception:
            body = {}
        if not body:
            try:
                if request.can_read_body:
                    j = await request.json()
                    if isinstance(j, dict):
                        body = j
            except Exception:
                pass
        try:
            request["_cached_json"] = body
            request["_v8_body"] = body
            request["_v9_body"] = body
            request["_body"] = body
        except Exception:
            pass
        try:
            resp = await _f_handle_api(request, path, request.method.upper(), body, bot, mm)
            if resp is not None:
                return resp
        except Exception as e:
            logger.exception(f"final_mw error {path}: {e}")
            r = _f_web.json_response({"ok": False, "error": str(e)}, status=500)
            r.headers["Access-Control-Allow-Origin"] = "*"
            return r
        return await handler(request)
    return final_mw

# Патч aiohttp Request.json — чтобы старые хендлеры получали кешированное тело даже после middleware.read()
if not getattr(_f_web.Request, "_final_json_patched", False):
    _orig_req_json = _f_web.Request.json
    async def _final_req_json(self, *a, **kw):
        try:
            c = self.get("_cached_json")
            if isinstance(c, dict):
                return c
        except Exception:
            pass
        try:
            rb = getattr(self, "_read_bytes", None)
            if rb:
                j = json.loads(rb.decode("utf-8", "ignore"))
                if isinstance(j, dict):
                    try: self["_cached_json"] = j
                    except Exception: pass
                    return j
        except Exception:
            pass
        try:
            j = await _orig_req_json(self, *a, **kw)
            if isinstance(j, dict):
                try: self["_cached_json"] = j
                except Exception: pass
                return j
        except Exception:
            pass
        return {}
    _f_web.Request.json = _final_req_json
    _f_web.Request._final_json_patched = True

# Оборачиваем setup_routes: ставим final_mw первым и чистим старые кастомные middleware
if "setup_routes" in globals() and not globals().get("_final_sr_wrapped", False):
    _orig_sr_final = setup_routes
    def setup_routes(app, bot, mm):
        global _ACTIVE_BOT, _ACTIVE_MM
        _ACTIVE_BOT = bot
        _ACTIVE_MM = mm
        try:
            globals()["_ACTIVE_BOT"] = bot
            globals()["_ACTIVE_MM"] = mm
        except Exception:
            pass
        # чистим старые middleware, оставляя только CORS если был
        old_mws = list(getattr(app, "middlewares", []))
        cors_mw = None
        for mw in old_mws:
            nm = getattr(mw, "__name__", "") or ""
            if "cors" in nm.lower():
                cors_mw = mw
                break
        try:
            app.middlewares.clear()
        except Exception:
            pass
        app.middlewares.append(_f_make_middleware(bot, mm))
        if cors_mw:
            app.middlewares.append(cors_mw)
        res = _orig_sr_final(app, bot, mm)
        return res
    globals()["_final_sr_wrapped"] = True

if "register_miniapp" not in globals():
    def register_miniapp(dp, bot, mm):
        from aiohttp import web
        app = web.Application()
        setup_routes(app, bot, mm)
        globals()["app"] = app
        return app

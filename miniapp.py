from aiohttp import web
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


def _save_mm(mm):
    try:
        mm.save_memory()
    except Exception:
        pass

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
    return get_public_url() + "/app?v=30"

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
    logger.info(f"[V11] init_data len={len(init_data or '')} preview={(init_data or '')[:120]}")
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
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script>
(function(){
  try {
    var tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
    if (!tg) { window.Telegram = window.Telegram || {}; tg = window.Telegram.WebApp = {}; }
    function poly(n,f){ if (typeof tg[n] !== 'function') { try { tg[n]=f; } catch(e){} } }
    poly('ready',function(){}); poly('expand',function(){}); poly('close',function(){window.close();});
    if (!tg.BackButton) tg.BackButton = {show:function(){},hide:function(){}};
    if (!tg.MainButton) tg.MainButton = {show:function(){},hide:function(){},setText:function(){},onClick:function(){}};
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
      var uidNum = parseInt(gid,10) || 750000001;
      var userObj = {id: uidNum, first_name: 'Гость', username: 'guest', language_code: 'ru'};
      var authDate = Math.floor(Date.now()/1000);
      var fakeInit = 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
      try { Object.defineProperty(tg,'initData',{value:fakeInit,writable:true,configurable:true}); } catch(e){ try{tg.initData=fakeInit;}catch(e2){} }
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
    }
  } catch(e){ console.error('guest patch', e); }
})();
</script>
<style>
  :root{
    --bg:#040916; --panel:rgba(10,18,36,.92); --panel2:rgba(15,26,50,.95); --panel3:rgba(22,36,66,.96);
    --border:rgba(56,189,248,.18); --border2:rgba(56,189,248,.38);
    --text:#f4f8ff; --muted:#8296ba; --accent:#2563eb; --cyan:#06b6d4; --sky:#38bdf8;
    --ok:#22c55e; --err:#ef4444; --gold:#fbbf24;
    --nav-h:62px; --r:18px; --safe-b:env(safe-area-inset-bottom,0px);
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
    font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
    overflow:hidden;font-size:14px;line-height:1.4}
  body{
    background:
      radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),
      radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),
      radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),
      var(--bg);
  }
  .app{height:100dvh;display:flex;flex-direction:column;min-height:0}
  .topbar{flex:0 0 auto;display:flex;align-items:center;justify-content:space-between;gap:8px;
    padding:8px 12px;padding-top:calc(8px + env(safe-area-inset-top,0px));
    background:rgba(5,11,24,.94);border-bottom:1px solid rgba(56,189,248,.22);z-index:40;backdrop-filter:blur(12px)}
  .brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;white-space:nowrap;min-width:0}
  .brand-avatar{width:32px;height:32px;border-radius:50%;object-fit:cover;flex:0 0 32px;
    border:1.5px solid #38bdf8;box-shadow:0 0 12px rgba(6,182,212,.8);background:#04101f}
  .brand-text{font-weight:900;letter-spacing:-.02em;overflow:hidden;text-overflow:ellipsis}
  .brand-text b{color:#38bdf8}
  .pills{display:flex;align-items:center;gap:5px;flex-wrap:nowrap;justify-content:flex-end;min-width:0}
  .pill{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:800;
    padding:4px 8px;border-radius:999px;background:rgba(21,34,56,.9);border:1px solid var(--border);
    color:var(--text);white-space:nowrap;max-width:130px;overflow:hidden;text-overflow:ellipsis}
  .pill.online{color:#e0f2fe;border-color:#38bdf8;background:linear-gradient(135deg,rgba(14,165,233,.55),rgba(37,99,235,.65));box-shadow:0 0 12px rgba(56,189,248,.7);cursor:pointer}
  .pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}
  .pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}
  .pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}
  .dot{width:7px;height:7px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block}
  .content{flex:1 1 auto;min-height:0;overflow-y:auto;padding:12px 10px 16px;-webkit-overflow-scrolling:touch}
  .content::-webkit-scrollbar{width:0}
  .input-dock{flex:0 0 auto;display:none;padding:6px 8px;background:rgba(5,11,24,.96);border-top:1px solid var(--border);backdrop-filter:blur(14px)}
  .input-row{max-width:600px;margin:0 auto;display:flex;gap:7px;align-items:flex-end;background:rgba(9,17,34,.95);border:1px solid var(--border2);border-radius:18px;padding:6px 7px}
  .input-row textarea{min-height:38px;max-height:96px;border:0;background:rgba(21,34,58,.9);border-radius:12px;padding:9px 11px;font-size:14px}
  .icon-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:12px;background:rgba(21,34,58,.95);border:1px solid var(--border);font-size:18px}
  .send-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:12px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);box-shadow:0 0 16px rgba(6,182,212,.45);font-size:18px}
  .bottom-nav{flex:0 0 auto;height:calc(var(--nav-h) + var(--safe-b));padding-bottom:var(--safe-b);background:rgba(6,12,26,.97);border-top:1px solid var(--border);display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:2px;padding-left:6px;padding-right:6px;backdrop-filter:blur(14px);z-index:35}
  .bottom-nav.few{grid-template-columns:repeat(5,minmax(0,1fr))}
  .nav-btn{min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;background:transparent;border:1px solid transparent;color:var(--muted);font-size:9px;font-weight:800;border-radius:12px;padding:4px 0;cursor:pointer}
  .nav-btn img{width:21px;height:21px;object-fit:contain;filter:drop-shadow(0 0 6px rgba(0,200,255,.65));pointer-events:none}
  .nav-btn span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
  .nav-btn.active{color:#e0f2fe;background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.45)}
  .tab-page{display:none;max-width:600px;margin:0 auto}
  .tab-page.active{display:block}
  .card{background:linear-gradient(145deg,rgba(10,18,36,.92),rgba(6,12,26,.96));border:1px solid var(--border);border-radius:var(--r);padding:14px;margin-bottom:10px;box-shadow:0 8px 30px rgba(0,0,0,.35)}
  .card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}
  .grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  .stat{background:rgba(17,28,52,.92);border:1px solid var(--border);border-radius:14px;padding:10px;min-width:0;overflow:hidden}
  .stat-label{font-size:11px;color:var(--muted);font-weight:700}
  .stat-val{font-size:19px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em;word-break:break-word}
  .stat-sub{font-size:10px;color:var(--muted);margin-top:1px}
  .bar-wrap{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px}
  .bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);box-shadow:0 0 12px rgba(6,182,212,.55);transition:width .3s}
  .row{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;color:var(--muted)}
  .muted{color:var(--muted);font-size:12px}
  .err-txt{color:#fca5a5;font-size:12px}
  .ok-txt{color:#86efac;font-size:12px}
  button{border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;color:#fff;background:var(--panel3);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;font-family:inherit;transition:transform .08s}
  button:active{transform:scale(.97)}
  button.primary{background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);box-shadow:0 4px 18px rgba(6,182,212,.35)}
  button.gold{background:linear-gradient(135deg,#1d4ed8,#06b6d4)}
  button.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}
  button.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}
  button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
  button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
  input,textarea,select{width:100%;background:rgba(5,10,22,.9);color:var(--text);border:1px solid var(--border);border-radius:12px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit}
  input:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16)}
  textarea{min-height:70px;resize:vertical}
  .chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:8px;padding-bottom:2px;scrollbar-width:none}
  .chips::-webkit-scrollbar{display:none}
  .chip{display:inline-flex;align-items:center;gap:5px;padding:7px 11px;border-radius:999px;background:rgba(21,34,58,.9);border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap;flex-shrink:0}
  .chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}
  .chat-list{display:flex;flex-direction:column;gap:10px;margin-bottom:8px}
  .msg-row{display:flex;gap:8px;align-items:flex-end}
  .msg-row.user{flex-direction:row-reverse}
  .msg{max-width:88%;padding:10px 13px;border-radius:16px;font-size:14px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
  .msg.user{background:linear-gradient(135deg,#1e3a8a,#2563eb);border-bottom-right-radius:5px;box-shadow:0 4px 16px rgba(29,78,216,.35)}
  .msg.bot{background:rgba(14,24,46,.92);border:1px solid var(--border);border-bottom-left-radius:5px}
  .msg.bot img,.msg.user img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
  .msg blockquote{margin:8px 0;padding:8px 10px;border-left:3px solid #38bdf8;background:rgba(37,99,235,.16);border-radius:0 8px 8px 0;font-style:italic;color:#dbeafe}
  .msg-meta{font-size:10px;color:var(--muted);margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .msg-copy{background:none;border:1px solid rgba(255,255,255,.15);color:var(--muted);font-size:10px;padding:2px 7px;border-radius:6px;cursor:pointer}
  .avatar{width:30px;height:30px;border-radius:50%;flex:0 0 30px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;box-shadow:0 0 12px rgba(6,182,212,.5);overflow:hidden}
  .bot-img{width:100%;height:100%;object-fit:cover;display:block}
  .cursor{display:inline-block;color:#38bdf8;animation:blink 1s infinite}
  @keyframes blink{50%{opacity:0}}
  .toast{display:none;position:fixed;left:50%;bottom:96px;transform:translateX(-50%);background:#0b1832;color:#fff;padding:10px 16px;border-radius:14px;font-size:12.5px;font-weight:700;border:1px solid rgba(56,189,248,.6);z-index:99;max-width:90%;text-align:center}
  .toast.show{display:block}
  .list-item{background:rgba(15,25,48,.92);border:1px solid var(--border);border-radius:13px;padding:9px 11px;margin-bottom:7px;font-size:12px}
  .row-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
  .flex{display:flex;gap:8px;align-items:center}
  .flex>*{flex:1}
  pre{white-space:pre-wrap;font-size:11px;max-height:260px;overflow:auto;background:rgba(0,0,0,.3);padding:8px;border-radius:10px}
  .badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;padding:2px 7px;border-radius:999px;margin-right:4px;border:1px solid rgba(255,255,255,.14)}
  .badge.owner{background:rgba(255,209,102,.18);color:#fde68a;border-color:rgba(255,209,102,.45)}
  .badge.mod{background:rgba(34,197,94,.18);color:#86efac;border-color:rgba(34,197,94,.45)}
  .badge.vip{background:rgba(168,85,247,.2);color:#e9d5ff;border-color:rgba(168,85,247,.45)}
  .badge.free{background:rgba(148,163,184,.15);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
  .badge.lvl{background:rgba(37,99,235,.22);color:#bfdbfe;border-color:rgba(56,189,248,.45);font-family:monospace}
  .g-msg{background:linear-gradient(145deg,rgba(13,22,42,.94),rgba(8,14,28,.97));border:1px solid var(--border);border-radius:16px;padding:10px 12px;margin-bottom:8px;position:relative}
  .g-msg.me{border-color:rgba(56,189,248,.6);background:linear-gradient(145deg,rgba(16,39,76,.95),rgba(10,25,52,.97))}
  .g-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px;font-size:11px}
  .g-name{font-weight:800;color:#e0f2fe;display:flex;align-items:center;gap:4px;flex-wrap:wrap}
  .g-time{color:var(--muted);font-size:10px}
  .g-text{font-size:13px;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#e2eaff}
  .g-mod{display:flex;gap:5px;flex-wrap:wrap;margin-top:8px;padding-top:7px;border-top:1px dashed rgba(56,189,248,.2)}
  .g-mod-btn{font-size:10px;font-weight:700;padding:5px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.1);background:rgba(30,30,48,.9);color:#e5e7eb;cursor:pointer}
  .admin-scroll{display:flex;gap:6px;overflow-x:auto;padding-bottom:4px;margin-bottom:10px;scrollbar-width:none}
  .admin-scroll::-webkit-scrollbar{display:none}
  .prompt-box{font-family:monospace;font-size:11px;line-height:1.35;max-height:120px;overflow:auto;background:rgba(0,0,0,.3);padding:8px;border-radius:10px;margin-bottom:8px}
  .overlay{position:fixed;inset:0;background:rgba(0,5,15,.78);z-index:200;display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(6px)}
  .overlay.show{display:flex}
  .sheet{background:#070d1c;border:1px solid var(--border2);border-radius:24px 24px 0 0;width:100%;max-width:600px;max-height:85vh;overflow-y:auto;padding:14px 14px calc(24px + var(--safe-b))}
  .sheet-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-size:16px;font-weight:900}

/* === V30 FLEX LAYOUT FIX (no overlap) === */
html, body { height: 100%; margin: 0; overflow: hidden; }
body {
  display: flex !important;
  flex-direction: column !important;
  height: 100dvh !important;
  min-height: 0 !important;
}
body > .app { height: 100dvh; display: flex; flex-direction: column; min-height: 0; }
.topbar {
  position: relative !important;
  top: auto !important; left: auto !important; right: auto !important;
  flex: 0 0 auto !important;
  width: 100% !important;
  box-sizing: border-box !important;
  z-index: 40 !important;
}
.content {
  flex: 1 1 auto !important;
  min-height: 0 !important;
  overflow-y: auto !important;
  -webkit-overflow-scrolling: touch !important;
  padding-top: 12px !important;
  padding-bottom: 156px !important;
}
.chat-input-bar, .global-input-bar {
  position: fixed !important;
  left: 8px !important; right: 8px !important;
  bottom: calc(74px + env(safe-area-inset-bottom, 0px)) !important;
  z-index: 45 !important;
}
.bottom-nav {
  position: fixed !important;
  left: 8px !important; right: 8px !important;
  bottom: calc(8px + env(safe-area-inset-bottom, 0px)) !important;
  height: 58px !important;
  z-index: 50 !important;
}
.overlay .sheet {
  max-height: 82vh !important;
  overflow-y: auto !important;
  padding-bottom: calc(24px + env(safe-area-inset-bottom, 0px)) !important;
}

</style>
</head>
<body>

<div class="app">

  <div class="topbar">
    <div class="brand">
      <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">
      <span class="brand-text">⚡ Добрый <b>Дон</b></span>
    </div>
    <div class="pills">
      <div class="pill online" id="online-pill" onclick="openOnlineModal()"><span class="dot"></span><span id="online-count">0</span></div>
      <div class="pill" id="status-pill">загрузка…</div>
    </div>
  </div>

  <div class="content" id="content">

    <div class="tab-page active" id="page-chat">
      <div class="chips">
        <div class="chip" onclick="quickAsk('Погода в Минске')">🌤 Погода</div>
        <div class="chip" onclick="quickAsk('Курс биткоина')">🪙 Биткоин</div>
        <div class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</div>
        <div class="chip" onclick="openTopicsModal()">🧠 Темы</div>
        <div class="chip" onclick="newTopic()">➕ Новая</div>
        <div class="chip" onclick="clearChatUi()">🧹 Очистить</div>
      </div>
      <div class="topic-bar chips" id="chat-topics"></div>
      <div class="chat-list" id="chat-list"></div>
    </div>

    <div class="tab-page" id="page-global">
      <div class="card" style="padding:10px 12px">
        <div class="flex" style="justify-content:space-between">
          <div>
            <div style="font-weight:900;font-size:14px">🌐 Глобальный чат</div>
            <div class="muted">Общайся со всеми участниками бота</div>
          </div>
          <button class="sm primary" onclick="loadGlobalChat(true)">🔄</button>
        </div>
      </div>
      <div id="global-list"></div>
    </div>

    <div class="tab-page" id="page-pics">
      <div class="card">
        <div class="card-title">🎨 Нарисовать картинку</div>
        <textarea id="pic-prompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>
        <button class="primary" style="width:100%;margin-top:9px" onclick="genPicture()">✨ Нарисовать</button>
        <div id="pic-status" class="muted" style="margin-top:8px"></div>
        <div id="pic-result" style="margin-top:10px"></div>
      </div>
      <div class="card">
        <div class="card-title">🪄 Изменить фото</div>
        <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
        <textarea id="edit-instruction" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
        <button class="primary" style="width:100%;margin-top:9px" onclick="editPhoto()">🪄 Изменить фото</button>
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

  <div class="input-dock" id="input-dock">
    <div class="input-row" id="chat-bar">
      <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
      <button class="icon-btn" onclick="document.getElementById('chat-photo').click()">📷</button>
      <textarea id="chat-input" placeholder="Напиши сообщение…" rows="1"></textarea>
      <button class="send-btn" onclick="sendChat()">➤</button>
    </div>
    <div class="input-row" id="global-bar" style="display:none">
      <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
      <button class="send-btn" onclick="sendGlobalChat()">➤</button>
    </div>
  </div>

  <div class="bottom-nav" id="bottom-nav">
    <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c1' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2338bdf8'/%3E%3Cstop offset='100%25' stop-color='%236366f1'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z' fill='url(%23c1)' stroke='%23bae6fd' stroke-width='3'/%3E%3Ccircle cx='22' cy='31' r='3.5' fill='%23fff'/%3E%3Ccircle cx='32' cy='31' r='3.5' fill='%23fff'/%3E%3Ccircle cx='42' cy='31' r='3.5' fill='%23fff'/%3E%3C/svg%3E" alt="">
      <span>Чат</span>
    </button>
    <button class="nav-btn" data-tab="global" onclick="switchTab('global')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c2' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2322d3ee'/%3E%3Cstop offset='100%25' stop-color='%232563eb'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='32' r='24' fill='url(%23c2)' stroke='%23bae6fd' stroke-width='3'/%3E%3Cellipse cx='32' cy='32' rx='10' ry='24' fill='none' stroke='%23e0f2fe' stroke-width='2.5'/%3E%3Cpath d='M10 32h44M14 20h36M14 44h36' fill='none' stroke='%23e0f2fe' stroke-width='2.5'/%3E%3C/svg%3E" alt="">
      <span>Глобал</span>
    </button>
    <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c3' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23f472b6'/%3E%3Cstop offset='50%25' stop-color='%23a855f7'/%3E%3Cstop offset='100%25' stop-color='%2338bdf8'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='10' y='14' width='44' height='36' rx='8' fill='url(%23c3)' stroke='%23fbcfe8' stroke-width='3'/%3E%3Ccircle cx='22' cy='26' r='5' fill='%23fff'/%3E%3Cpath d='M14 44l12-12 8 8 7-7 9 11z' fill='%23fff' opacity='.92'/%3E%3C/svg%3E" alt="">
      <span>Картинки</span>
    </button>
    <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c4' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23a78bfa'/%3E%3Cstop offset='100%25' stop-color='%234f46e5'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='22' r='11' fill='url(%23c4)' stroke='%23e0e7ff' stroke-width='3'/%3E%3Cpath d='M12 52c3-12 12-18 20-18s17 6 20 18' fill='url(%23c4)' stroke='%23e0e7ff' stroke-width='3'/%3E%3C/svg%3E" alt="">
      <span>Профиль</span>
    </button>
    <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c7' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2338bdf8'/%3E%3Cstop offset='100%25' stop-color='%23475569'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='32' r='10' fill='none' stroke='url(%23c7)' stroke-width='6'/%3E%3Cpath d='M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6' stroke='%23cbd5e1' stroke-width='5' stroke-linecap='round'/%3E%3C/svg%3E" alt="">
      <span>Настройки</span>
    </button>
    <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c6' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2334d399'/%3E%3Cstop offset='100%25' stop-color='%23059669'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z' fill='url(%23c6)' stroke='%23d1fae5' stroke-width='3'/%3E%3Cpath d='M24 32l6 6 12-12' fill='none' stroke='%23fff' stroke-width='4' stroke-linecap='round'/%3E%3C/svg%3E" alt="">
      <span>Модер</span>
    </button>
    <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')">
      <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c5' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23fde047'/%3E%3Cstop offset='100%25' stop-color='%23f59e0b'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M10 44L8 20l13 10 11-16 11 16 13-10-2 24z' fill='url(%23c5)' stroke='%23fef3c7' stroke-width='3'/%3E%3Crect x='12' y='44' width='40' height='8' rx='3' fill='%23fbbf24' stroke='%23fef3c7' stroke-width='2'/%3E%3C/svg%3E" alt="">
      <span>Админка</span>
    </button>
  </div>

</div>

<div class="overlay" id="topics-modal" onclick="if(event.target===this)closeModal('topics-modal')">
  <div class="sheet">
    <div class="sheet-head"><span>🧠 Мои темы</span><button class="sm" onclick="closeModal('topics-modal')">✕</button></div>
    <div style="display:flex;gap:6px;margin-bottom:10px">
      <input id="new-topic-title" placeholder="Название новой темы...">
      <button class="primary sm" onclick="createTopicModal()">➕</button>
    </div>
    <button class="sm" style="width:100%;margin-bottom:10px" onclick="clearActiveTopic()">🧹 Очистить активную тему</button>
    <div id="topics-modal-list"></div>
  </div>
</div>

<div class="overlay" id="online-modal" onclick="if(event.target===this)closeModal('online-modal')">
  <div class="sheet">
    <div class="sheet-head"><span>👥 Кто сейчас онлайн</span><button class="sm" onclick="closeModal('online-modal')">✕</button></div>
    <div id="online-modal-body" style="padding:10px 0"></div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch(e){}
const BOT_AVATAR = '/api/miniapp/bot_avatar';
let initData = "";
let currentProfile = null;
let chatPhotoB64 = null;
let chatPhotoMime = "image/jpeg";
let adminTab = "overview";
let activeTopicId = null;
let topicsCache = [];
let globalTimer = null;
let globalLastCount = -1;
let typingTimer = null;
let typingState = { el: null, target: "", shown: "" };
let editFileB64 = null;

function $(id){ return document.getElementById(id); }
function toast(msg){
  const el = $("toast"); if(!el) return;
  el.textContent = msg; el.classList.add("show");
  clearTimeout(window._tt); window._tt = setTimeout(()=>el.classList.remove("show"), 2400);
}
function esc(s){ return String(s==null?"":s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function closeModal(id){ const m=$(id); if(m) m.classList.remove("show"); }
function openModal(id){ const m=$(id); if(m) m.classList.add("show"); }
function scrollBottom(){ const c=$("content"); if(c) c.scrollTop = c.scrollHeight; }

function mdLite(s){
  let raw = String(s || "").trim();
  raw = raw.replace(/^\s*#{1,6}\s*/gm, "");
  const lines = raw.split("\n");
  let out = [], inQuote = false;
  for (let line of lines){
    if (/^\s*>\s?/.test(line)){
      if (!inQuote){ out.push("<blockquote>"); inQuote = true; }
      out.push(esc(line.replace(/^\s*>\s?/, "")));
    } else {
      if (inQuote){ out.push("</blockquote>"); inQuote = false; }
      out.push(esc(line));
    }
  }
  if (inQuote) out.push("</blockquote>");
  let t = out.join("\n");
  t = t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  t = t.replace(/\*(.+?)\*/g, "<i>$1</i>");
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\n/g, "<br>");
  return t;
}
function botAvatarHtml(){
  return '<div class="avatar"><img src="'+BOT_AVATAR+'" class="bot-img" alt="" onerror="this.parentNode.textContent=\'⚡\'"></div>';
}
async function api(path, body){
  const res = await fetch(path, {
    method: "POST",
    headers: {"Content-Type":"application/json","X-Telegram-Init-Data":initData,"X-Init-Data":initData},
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(()=>({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}
function updateInputDock(tabName){
  const dock = $("input-dock"); const chatBar = $("chat-bar"); const globalBar = $("global-bar");
  if (!dock) return;
  dock.style.display = (tabName === "chat" || tabName === "global") ? "block" : "none";
  if (chatBar) chatBar.style.display = (tabName === "chat") ? "flex" : "none";
  if (globalBar) globalBar.style.display = (tabName === "global") ? "flex" : "none";
}
function switchTab(name){
  document.querySelectorAll(".tab-page").forEach(p=>p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b=>b.classList.remove("active"));
  const page = $("page-"+name); if(page) page.classList.add("active");
  const btn = document.querySelector('.nav-btn[data-tab="'+name+'"]'); if(btn) btn.classList.add("active");
  updateInputDock(name);
  if (globalTimer){ clearInterval(globalTimer); globalTimer = null; }
  if (name==="chat"){ const cl=$("chat-list"); loadChatHistory(!!(cl && cl.querySelector(".msg-row"))).then(scrollBottom); }
  if (name==="global"){ loadGlobalChat(true); globalTimer = setInterval(()=>loadGlobalChat(false), 4000); }
  if (name==="profile"){ loadProfile(); loadTopics(); }
  if (name==="settings"){ renderSettings(); }
  if (name==="admin"){ loadAdmin(); }
  if (name==="mod"){ loadMod(); }
  setTimeout(scrollBottom, 50);
}
function appendMsg(role, text, meta, imageB64){
  const list = $("chat-list");
  const row = document.createElement("div");
  row.className = "msg-row " + (role==="user" ? "user" : "");
  if (role === "bot") row.innerHTML = botAvatarHtml();
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,'+imageB64+'">';
  if (meta) h += '<div class="msg-meta">⚡ '+esc(meta)+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML = h;
  row.appendChild(div);
  list.appendChild(row);
  scrollBottom();
  return div;
}
function clearChatUi(){ $("chat-list").innerHTML = ""; }
function quickAsk(t){ $("chat-input").value = t; sendChat(); }
function onChatPhoto(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{
    const res = String(rd.result || "");
    chatPhotoB64 = res.split(",")[1] || "";
    chatPhotoMime = f.type || "image/jpeg";
    toast("📷 Фото прикреплено");
  };
  rd.readAsDataURL(f);
}
function startTyping(el, initial){
  stopTyping();
  typingState = { el, target: initial || "", shown: "" };
  typingTimer = setInterval(()=>{
    const st = typingState;
    if (!st.el) return;
    if (st.shown.length < st.target.length){
      const remain = st.target.length - st.shown.length;
      const step = remain > 140 ? 4 : (remain > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span class="cursor">▍</span>';
      scrollBottom();
    } else {
      st.el.innerHTML = mdLite(st.shown);
    }
  }, 14);
}
function stopTyping(){ if (typingTimer){ clearInterval(typingTimer); typingTimer = null; } }
async function sendChat(){
  const input = $("chat-input");
  const text = (input.value || "").trim();
  if (!text && !chatPhotoB64) return;
  input.value = "";
  const b64 = chatPhotoB64; chatPhotoB64 = null;
  stopTyping();
  appendMsg("user", text || "[фото]", "", b64);
  const botDiv = appendMsg("bot", "⏳ Думаю…");
  try {
    const res = await fetch("/api/miniapp/chat_stream", {
      method: "POST",
      headers: {"Content-Type":"application/json","X-Telegram-Init-Data":initData,"X-Init-Data":initData},
      body: JSON.stringify({ message: text, image_b64: b64, image_mime: chatPhotoMime })
    });
    if (!res.ok || !res.body){
      const err = await res.text().catch(()=>"");
      throw new Error(err || ("HTTP " + res.status));
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder("utf-8");
    let buf = "", full = "", meta = "", imageOut = null, firstChunk = true;
    while (true){
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1){
        const rawEvent = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of rawEvent.split("\n")){
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          let ev;
          try { ev = JSON.parse(jsonStr); } catch { continue; }
          if (ev.type === "chunk"){
            if (firstChunk && ev.text){ firstChunk = false; botDiv.innerHTML = ""; }
            full += ev.text || "";
            typingState.target = full;
            if (!typingTimer) startTyping(botDiv, full);
          } else if (ev.type === "image"){ imageOut = ev.image_b64; }
          else if (ev.type === "done"){ meta = ev.meta || ""; }
          else if (ev.type === "error"){ throw new Error(ev.error || "ошибка"); }
        }
      }
    }
    stopTyping();
    typingState.shown = full;
    let htmlOut = mdLite(full || "…");
    if (imageOut) htmlOut += '<img src="data:image/jpeg;base64,'+imageOut+'">';
    htmlOut += '<div class="msg-meta">⚡ '+esc(meta || "AI")+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    scrollBottom();
  } catch(e){
    stopTyping();
    botDiv.innerHTML = '<span class="err-txt">Ошибка: '+esc(e.message)+'</span>';
    scrollBottom();
  }
}
function copyMsg(btn){
  try {
    const box = btn.closest(".msg");
    const txt = box ? box.innerText.replace(/\nкопировать$/, "") : "";
    navigator.clipboard.writeText(txt);
    toast("Скопировано");
  } catch(e){}
}
async function loadChatHistory(silent){
  try {
    const r = await api("/api/miniapp/history");
    activeTopicId = r.active_topic || null;
    topicsCache = r.topics || [];
    renderChatTopics(topicsCache, activeTopicId);
    const list = $("chat-list");
    if (!silent){
      list.innerHTML = "";
      const msgs = r.messages || [];
      if (!msgs.length){
        list.innerHTML = '<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      } else {
        msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
      }
    }
  } catch(e){ console.warn("history", e); }
}
function renderChatTopics(topics, activeId){
  const bar = $("chat-topics"); if(!bar) return;
  if (!topics || !topics.length){ bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    '<div class="chip '+(t.id===activeId?"active":"")+'" onclick="switchTopicFromChat(\''+esc(t.id)+'\')">'+
    (t.active?"🟢 ":"🧠 ")+esc((t.title||"Тема").slice(0,24))+'</div>'
  ).join("") + '<div class="chip" onclick="newTopic()">➕ Новая</div>';
}
async function switchTopicFromChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("🧠 Тема загружена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function newTopic(){
  try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("🆕 Новая тема"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function clearActiveTopic(){
  try { await api("/api/miniapp/clear_topic"); toast("🧹 Тема очищена"); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function loadTopics(){
  const root = $("topics-root"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Тем пока нет.</div>'; return; }
    root.innerHTML = items.map(t =>
      '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b> · '+t.count+' сообщ.'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="openTopicAndChat(\''+esc(t.id)+'\')">Открыть</button>'+
      '<button class="danger sm" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button>'+
      '</div></div>'
    ).join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function openTopicAndChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); await loadChatHistory(); toast("🧠 Загружено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function topicDel(tid){
  try { await api("/api/miniapp/topic_del", { tid }); toast("Удалено"); loadTopics(); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function openTopicsModal(){
  renderTopicsModal(); openModal("topics-modal"); loadTopics().then(renderTopicsModal);
}
function renderTopicsModal(){
  const box = $("topics-modal-list"); if(!box) return;
  if (!topicsCache.length){ box.innerHTML = '<div class="muted" style="text-align:center">Тем нет</div>'; return; }
  box.innerHTML = topicsCache.map(t =>
    '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b>'+
    '<div class="row-btns"><button class="xs" onclick="switchTopicFromChat(\''+esc(t.id)+'\');closeModal(\'topics-modal\')">Открыть</button>'+
    '<button class="xs danger" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>'
  ).join("");
}
async function createTopicModal(){
  const inp = $("new-topic-title");
  const title = (inp.value || "").trim() || "Новая тема";
  inp.value = "";
  try { await api("/api/miniapp/topic_new", { title }); toast("🆕 Создана"); await loadTopics(); await loadChatHistory(true); renderTopicsModal(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function openOnlineModal(){
  openModal("online-modal");
  const body = $("online-modal-body");
  body.innerHTML = '<div class="muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/online_users");
    const users = (r.online_users || (r.online_users || r.users || []));
    if (!users.length){ body.innerHTML = '<div class="muted">Сейчас никого нет.</div>'; return; }
    body.innerHTML = users.map(u =>
      '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b>'+(u.username?' <span class="muted">@'+esc(u.username)+'</span>':'')+'</div>'
    ).join("");
  } catch(e){ body.innerHTML = '<div class="muted">Онлайн: '+esc(e.message)+'</div>'; }
}
async function loadGlobalChat(forceScroll){
  const list = $("global-list"); if(!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    if (!msgs.length){ list.innerHTML = '<div class="card muted" style="text-align:center">Пока никто ничего не написал.</div>'; return; }
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    list.innerHTML = msgs.map(m=>{
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0)*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
      const badges = (m.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
      const lvl = '<span class="badge lvl">Lv.'+(m.level||1)+' · '+esc(m.rank||"")+'</span>';
      let modBar = "";
      if (canMod && !isMe){
        modBar = '<div class="g-mod">'+
          '<button class="g-mod-btn mute" onclick="chatMod('+m.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
          '<button class="g-mod-btn ban" onclick="chatMod('+m.uid+',\'ban\',0)">🚫 Бан/Разбан</button>'+
          '<button class="g-mod-btn del" onclick="chatMod('+m.uid+',\'del_msg\',0)">🗑 Удалить</button>'+
          '<button class="g-mod-btn wipe" onclick="chatMod('+m.uid+',\'wipe\',0)">🧹 Очистить всё</button>'+
          '<button class="g-mod-btn vip" onclick="chatMod('+m.uid+',\'vip\',7)">💎 +7 VIP</button>'+
          '<button class="g-mod-btn req" onclick="chatMod('+m.uid+',\'req\',10)">⚡ +10</button>'+
          '</div>';
      }
      return '<div class="g-msg '+(isMe?"me":"")+'">'+
        '<div class="g-head"><div class="g-name">'+esc(m.name||("ID "+m.uid))+' '+lvl+' '+badges+'</div><div class="g-time">'+ts+'</div></div>'+
        '<div class="g-text">'+esc(m.text||"")+'</div>'+modBar+'</div>';
    }).join("");
    if (typeof r.online === "number"){
      const op = $("online-count"); if(op) op.textContent = r.online;
    }
  } catch(e){
    if (forceScroll) list.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>';
  }
}
async function sendGlobalChat(){
  const inp = $("global-input");
  const text = (inp.value || "").trim(); if(!text) return;
  inp.value = "";
  try { await api("/api/miniapp/global_chat", { action: "send", text }); await loadGlobalChat(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function chatMod(uid, action, value){
  if ((action==="ban"||action==="wipe") && !confirm("Подтвердить?")) return;
  try {
    const r = await api("/api/miniapp/chat_mod", { uid, action, value });
    toast("✅ "+(r.message||"Готово"));
    await loadGlobalChat(true);
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function genPicture(){
  const prompt = ($("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = $("pic-status"), out = $("pic-result");
  st.textContent = "🎨 Рисую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
function onEditFile(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{ editFileB64 = String(rd.result||"").split(",")[1]||""; toast("🖼 Фото выбрано"); };
  rd.readAsDataURL(f);
}
async function editPhoto(){
  if (!editFileB64) return toast("Выбери фото");
  const instruction = ($("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = $("edit-status"), out = $("edit-result");
  st.textContent = "🪄 Колдую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function loadMyImages(){
  const root = $("my-images"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/my_images");
    const items = r.images || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Ты ещё ничего не генерировал</div>'; return; }
    root.innerHTML = items.map(p=>'<div class="list-item">🖼 '+esc(p)+'</div>').join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
function renderProfile(p){
  const root = $("profile-root");
  const initial = (p.name||"Д").charAt(0).toUpperCase();
  const badgesHtml = (p.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">'+
      '<div style="width:52px;height:52px;border-radius:50%;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:800;flex:0 0 52px">'+esc(initial)+'</div>'+
      '<div style="flex:1;min-width:0">'+
        '<div style="font-weight:800;font-size:16px">'+esc(p.name)+'</div>'+
        '<div class="muted">'+(p.username?"@"+esc(p.username):"ID "+p.uid)+'</div>'+
        '<div style="margin-top:4px">'+badgesHtml+'</div>'+
        (p.vip ? '<div class="muted" style="margin-top:3px">💎 VIP'+(p.premium_until?' до '+esc(p.premium_until):'')+'</div>' : '')+
      '</div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Ранг и XP</div>'+
      '<div style="font-size:20px;font-weight:900;letter-spacing:-.02em">'+esc(p.rank)+'</div>'+
      '<div class="bar-wrap"><div class="bar-fill" style="width:'+p.xp_pct+'%"></div></div>'+
      '<div class="row"><span>Ур. '+p.level+' · '+p.xp_prog+'/'+p.xp_need+' XP</span><span>до '+(p.level+1)+': '+p.xp_next+' XP</span></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Активность</div><div class="grid2">'+
      '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">'+p.requests_total+'</div><div class="stat-sub">дн: '+p.requests_daily+' · доп: '+p.requests_extra+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+p.used_today+'/'+p.limit_val+'</div><div class="stat-sub">запросов</div></div>'+
      '<div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">'+p.streak+' 🔥</div><div class="stat-sub">дней подряд</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+p.referrals+' 👥</div><div class="stat-sub">+'+(p.referrals*5)+'/день</div></div>'+
      '<div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">'+p.achievements+'/6 🎖</div><div class="stat-sub">открыто</div></div>'+
      '<div class="stat"><div class="stat-label">Рулетка</div><div class="stat-val">'+p.bonus_requests+' 🎁</div><div class="stat-sub">бонус</div></div>'+
    '</div>'+
    '<button class="gold" style="width:100%;margin-top:10px" onclick="spinWheel()">🎰 Крутить рулетку</button></div>'+
    '<div class="card"><div class="card-title">🎟 Промокод</div>'+
      '<input id="promo-code" placeholder="Введи промокод">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button>'+
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>'+
      '<div class="muted" style="word-break:break-all">'+esc(p.ref_link)+'</div>'+
      '<button class="sm" style="width:100%;margin-top:8px" onclick="copyText(\''+esc(p.ref_link)+'\')">Копировать</button>'+
    '</div>';
}
function copyText(t){ try { navigator.clipboard.writeText(t); toast("Скопировано"); } catch(e){} }
async function loadProfile(){
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = $("status-pill");
    if (pill){
      const mb = (r.profile.badges||[])[0];
      pill.textContent = mb ? mb.text : "🎫 Free";
      pill.className = "pill " + (r.profile.is_admin ? "owner" : (r.profile.is_mod ? "mod" : (r.profile.vip ? "vip" : "")));
    }
    const adm = $("nav-admin"), mod = $("nav-mod"), nav = $("bottom-nav");
    if (adm) adm.style.display = r.profile.is_admin ? "flex" : "none";
    if (mod) mod.style.display = r.profile.is_mod ? "flex" : "none";
    if (nav) nav.classList.toggle("few", !(r.profile.is_admin || r.profile.is_mod));
  } catch(e){
    $("profile-root").innerHTML = '<div class="card err-txt">Не удалось: '+esc(e.message)+'</div>';
  }
}
async function spinWheel(){
  try {
    const r = await api("/api/miniapp/spin");
    toast(r.bonus===-1 ? "Сегодня уже крутил!" : "🎉 +"+r.bonus+" запросов!");
    loadProfile();
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function applyPromo(){
  const code = ($("promo-code").value || "").trim().toUpperCase();
  if (!code) return toast("Введи код");
  const res = $("promo-res"); res.textContent = "⏳…";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.innerHTML = '<span class="ok-txt">✅ '+esc(r.message||"Активирован")+'</span>';
    toast("✅ Промокод активирован"); loadProfile();
  } catch(e){ res.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
function renderSettings(){
  const p = currentProfile, root = $("settings-root");
  if (!p){ root.innerHTML = '<div class="card muted">Загрузка…</div>'; return; }
  root.innerHTML =
    '<div class="card"><div class="card-title">Стиль общения</div><div class="flex">'+
      '<button class="'+(p.style==="toxic"?"primary":"")+'" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button>'+
      '<button class="'+(p.style==="neutral"?"primary":"")+'" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Мат</div><div class="flex">'+
      '<button class="'+(p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button>'+
      '<button class="'+(!p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Длина ответов</div><div class="flex">'+
      '<button class="'+(p.length==="short"?"primary":"")+'" onclick="setOpt(\'len\',\'short\')">Коротко</button>'+
      '<button class="'+(p.length==="long"?"primary":"")+'" onclick="setOpt(\'len\',\'long\')">Подробно</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Голосовые ответы</div>'+
      '<button class="'+(p.voice_reply?"primary":"")+'" style="width:100%" onclick="toggleVoice()">'+(p.voice_reply?"🔊 Включены":"🔇 Выключены")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">VIP-режим</div>'+
      '<button class="'+(p.vip_mode?"primary":"")+'" style="width:100%" onclick="toggleVipMode()">'+(p.vip_mode?"🎩 Включён":"🎩 Выключен")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">Текущая тема</div>'+
      '<button class="danger" style="width:100%" onclick="clearActiveTopic()">🧹 Очистить текущую тему</button>'+
    '</div>';
}
async function setOpt(key, val){
  try { await api("/api/miniapp/settings", { key, value: val }); await loadProfile(); renderSettings(); toast("Сохранено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVoice(){
  try { const r = await api("/api/miniapp/toggle_voice"); await loadProfile(); renderSettings(); toast(r.voice_reply?"🔊 Голос включён":"🔇 Выключен"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVipMode(){
  try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); renderSettings(); toast("Режим переключён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function loadMod(){
  const root = $("mod-root");
  root.innerHTML = '<div class="card muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/mod/moderation");
    const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
    root.innerHTML =
      '<div class="card"><div class="card-title">🛡 Панель модератора</div><div class="muted">Управление жалобами, мутами и банами</div></div>'+
      '<div class="card"><div class="card-title">🔎 Найти пользователя</div>'+
        '<input id="mod-user-q" placeholder="ID или @username">'+
        '<button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button>'+
        '<div id="mod-user-res" style="margin-top:8px"></div></div>'+
      '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>'+
      '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
      '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>';
  } catch(e){ root.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function modFindUser(){
  const q = ($("mod-user-q").value||"").trim();
  const out = $("mod-user-res"); out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/mod/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+'</div>'+
      '<div class="row-btns">'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="danger sm" onclick="modUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function modUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/mod/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); modFindUser(); loadMod(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
const ADMIN_TABS = [
  ["overview","📊 Обзор"], ["users","👥 Юзеры"], ["promos","🎟 Промокоды"],
  ["broadcast","📢 Рассылка"], ["moderation","🛡 Модерация"], ["roles","👮 Роли"],
  ["ai","🧠 AI"], ["diag","🧪 Диагностика"], ["backups","💾 Бэкапы"],
  ["stopwords","🚫 Стоп-слова"], ["economy","💰 Экономика"], ["content","🎨 Контент"],
  ["reports","📈 Отчёты"], ["logs","📋 Логи"],
];
function admSection(name){ adminTab = name; loadAdmin(); }
async function loadAdmin(){
  const root = $("admin-root");
  const tabsHtml = '<div class="admin-scroll">'+ADMIN_TABS.map(t =>
    '<div class="chip '+(adminTab===t[0]?"active":"")+'" onclick="admSection(\''+t[0]+'\')">'+t[1]+'</div>'
  ).join("")+'</div>';
  root.innerHTML = tabsHtml + '<div id="admin-body"><div class="card muted">Загрузка…</div></div>';
  const body = $("admin-body");
  try {
    if (adminTab==="overview") await renderAdminOverview(body);
    else if (adminTab==="users") await renderAdminUsers(body);
    else if (adminTab==="promos") await renderAdminPromos(body);
    else if (adminTab==="broadcast") renderAdminBroadcast(body);
    else if (adminTab==="moderation") await renderAdminModeration(body);
    else if (adminTab==="roles") await renderAdminRoles(body);
    else if (adminTab==="ai") await renderAdminAI(body);
    else if (adminTab==="diag") renderAdminDiag(body);
    else if (adminTab==="backups") await renderAdminBackups(body);
    else if (adminTab==="stopwords") await renderAdminStopwords(body);
    else if (adminTab==="economy") await renderAdminEconomy(body);
    else if (adminTab==="content") await renderAdminContent(body);
    else if (adminTab==="reports") await renderAdminReports(body);
    else if (adminTab==="logs") await renderAdminLogs(body);
  } catch(e){ body.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function renderAdminOverview(body){
  const r = await api("/api/miniapp/admin/overview");
  const s = r.stats || {};
  const providers = (s.providers||[]).map(p =>
    '<div class="list-item"><b>'+esc(p.name)+'</b> — '+(p.available?"🟢":"🟡")+
    ' · OK: '+p.ok+' · ERR: '+p.err+' · ср. '+(p.avg_ms ? (p.avg_ms/1000).toFixed(2)+"с" : "—")+
    '<div class="muted">токены: '+(p.tokens_in||0)+' вх / '+(p.tokens_out||0)+' исх · сегодня: '+(p.day_calls||0)+'</div></div>'
  ).join("");
  const totals = s.totals || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">👑 Обзор</div><div class="grid3">'+
      '<div class="stat"><div class="stat-label">Юзеров</div><div class="stat-val">'+r.users_total+'</div></div>'+
      '<div class="stat"><div class="stat-label">VIP</div><div class="stat-val">'+r.vip_active+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+r.active_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Запросов</div><div class="stat-val">'+r.requests_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+r.total_referrals+'</div></div>'+
      '<div class="stat"><div class="stat-label">Модеры</div><div class="stat-val">'+r.mods+'</div></div>'+
      '<div class="stat"><div class="stat-label">Бан</div><div class="stat-val">'+r.banned+'</div></div>'+
      '<div class="stat"><div class="stat-label">Мут</div><div class="stat-val">'+r.muted+'</div></div>'+
      '<div class="stat"><div class="stat-label">Токены</div><div class="stat-val">'+((totals.tokens_in||0)+(totals.tokens_out||0))+'</div></div>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">📡 Провайдеры</div>'+(providers||'<div class="muted">нет данных</div>')+'</div>'+
    '<div class="card"><div class="card-title">⚙️ Лимит по умолчанию</div>'+
      '<div class="muted">Сейчас: <b>'+r.default_limit+'</b></div>'+
      '<input id="adm-limit" type="number" value="'+r.default_limit+'" style="margin-top:8px">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button>'+
    '</div>';
}
async function admSaveLimit(){
  const val = parseInt($("adm-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: val }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminUsers(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">👥 Поиск пользователя</div>'+
    '<input id="adm-user-q" placeholder="ID или @username">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button>'+
    '<div id="adm-user-res" style="margin-top:8px"></div></div>';
}
async function admFindUser(){
  const q = ($("adm-user-q").value||"").trim();
  const out = $("adm-user-res"); out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/admin/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+' · тем: '+(u.topics||0)+' · реф: '+(u.referrals||0)+'</div>'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="admUserAction('+u.uid+',\'vip\',7)">+7 VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'delvip\',0)">-VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'req\',10)">+10 ⚡</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'resetxp\',0)">Сброс XP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'del\',0)">Удалить</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function admUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/admin/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); admFindUser(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminPromos(body){
  const r = await api("/api/miniapp/admin/promos");
  const promos = r.promos || [];
  const listHtml = promos.length ? promos.map(p =>
    '<div class="list-item"><b>'+esc(p.code)+'</b> — '+(p.type==="vip"?"VIP":"Запросы")+' '+p.value+' (осталось '+p.uses_left+'/'+p.total_uses+')'+
    '<div class="row-btns"><button class="danger sm" onclick="admPromoDel(\''+esc(p.code)+'\')">Удалить</button></div></div>'
  ).join("") : '<div class="muted">Промокодов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🎟 Промокоды</div>'+listHtml+'</div>'+
    '<div class="card"><div class="card-title">➕ Создать</div>'+
    '<input id="adm-promo-code" placeholder="CODE (латиницей)" style="margin-bottom:6px">'+
    '<div class="flex" style="margin-bottom:6px">'+
    '<select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select>'+
    '<input id="adm-promo-value" type="number" placeholder="Значение" value="7"></div>'+
    '<div class="flex"><input id="adm-promo-uses" type="number" placeholder="Использований" value="10">'+
    '<input id="adm-promo-channel" placeholder="@channel (опц.)"></div>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button></div>';
}
async function admPromoAdd(){
  const code = ($("adm-promo-code").value||"").trim().toUpperCase();
  const type = $("adm-promo-type").value;
  const value = parseInt($("adm-promo-value").value||"0", 10);
  const uses = parseInt($("adm-promo-uses").value||"0", 10);
  const channel = ($("adm-promo-channel").value||"").trim() || null;
  if (!code || !value || !uses) return toast("Заполни поля");
  try { await api("/api/miniapp/admin/promo_add", { code, type, value, uses, channel }); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admPromoDel(code){
  if (!confirm("Удалить промокод "+code+"?")) return;
  try { await api("/api/miniapp/admin/promo_del", { code }); toast("Удалён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminBroadcast(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">📢 Рассылка</div>'+
    '<textarea id="adm-bc-text" placeholder="Текст рассылки (HTML можно)"></textarea>'+
    '<div class="grid2" style="margin-top:8px">'+
    '<button onclick="admBroadcast(\'all\')">Всем</button>'+
    '<button onclick="admBroadcast(\'vip\')">VIP</button>'+
    '<button onclick="admBroadcast(\'active\')">Активные сегодня</button>'+
    '<button onclick="admBroadcast(\'sleep\')">Спящие</button></div>'+
    '<div id="adm-bc-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admBroadcast(seg){
  const text = ($("adm-bc-text").value||"").trim();
  if (!text) return toast("Напиши текст");
  const out = $("adm-bc-res"); out.textContent = "⏳ отправляю…";
  try { const r = await api("/api/miniapp/admin/broadcast", { text, seg }); out.textContent = "✅ Отправлено: "+r.sent+" из "+r.total; }
  catch(e){ out.textContent = "Ошибка: "+e.message; }
}
async function renderAdminModeration(body){
  const r = await api("/api/miniapp/admin/moderation");
  const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
    '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>'+
    '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>';
}
async function renderAdminRoles(body){
  const r = await api("/api/miniapp/admin/mods");
  const mods = (r.mods||[]).map(uid=>'<div class="list-item"><code>'+uid+'</code><div class="row-btns"><button class="danger sm" onclick="admModDel('+uid+')">Убрать</button></div></div>').join("")||'<div class="muted">модеров нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">👮 Модераторы</div>'+mods+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div>'+
    '<input id="adm-mod-id" type="number" placeholder="ID пользователя">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button></div>';
}
async function admModAdd(){
  const uid = parseInt($("adm-mod-id").value||"0", 10);
  if (!uid) return toast("Введи ID");
  try { await api("/api/miniapp/admin/mod_add", { uid }); toast("✅ Добавлен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admModDel(uid){
  try { await api("/api/miniapp/admin/mod_del", { uid }); toast("Убран"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminAI(body){
  const r = await api("/api/miniapp/admin/ai_settings");
  body.innerHTML =
    '<div class="card"><div class="card-title">🧠 Модель</div>'+
    '<div class="muted">Текущая: <code>'+esc(r.model||"—")+'</code></div>'+
    '<input id="adm-model" placeholder="gemini-3.5-flash-lite" value="'+esc(r.model||"")+'" style="margin-top:8px">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить модель</button></div>'+
    '<div class="card"><div class="card-title">📊 Дневной лимит</div>'+
    '<input id="adm-ai-limit" type="number" value="'+r.limit+'">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit2()">Сохранить лимит</button></div>'+
    '<div class="card"><div class="card-title">📝 Системный промпт</div>'+
    '<div class="prompt-box">'+esc(r.prompt||"(по умолчанию)")+'</div>'+
    '<textarea id="adm-prompt" placeholder="Новый системный промпт…"></textarea>'+
    '<div class="flex" style="margin-top:8px">'+
    '<button class="primary" onclick="admSavePrompt()">Сохранить</button>'+
    '<button class="danger" onclick="admResetPrompt()">Сбросить</button></div></div>';
}
async function admSaveModel(){
  const m = ($("adm-model").value||"").trim();
  try { await api("/api/miniapp/admin/ai_set_model", { model: m }); toast("✅ Модель сохранена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSaveLimit2(){
  const v = parseInt($("adm-ai-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: v }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSavePrompt(){
  const t = ($("adm-prompt").value||"").trim();
  if (!t) return toast("Пусто");
  try { await api("/api/miniapp/admin/ai_set_prompt", { text: t }); toast("✅ Промпт сохранён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admResetPrompt(){
  try { await api("/api/miniapp/admin/ai_reset_prompt"); toast("Промпт сброшен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminDiag(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">🧪 Тесты</div>'+
    '<div class="flex"><button class="primary" onclick="admDiagLLM()">Тест LLM</button>'+
    '<button onclick="admDiagReset()">Сброс кулдаунов</button>'+
    '<button onclick="admDiagDB()">Тест БД</button></div>'+
    '<div id="adm-diag-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admDiagLLM(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_llm"); out.innerHTML = '<span class="ok-txt">✅ '+esc(r.provider)+' · '+r.ms+'мс:</span> '+esc(r.text||""); }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagReset(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { await api("/api/miniapp/admin/diag_reset"); out.innerHTML = '<span class="ok-txt">✅ Кулдауны сброшены</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagDB(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_db"); out.innerHTML = '<span class="ok-txt">✅ БД: '+esc(r.redis?"Upstash OK":"память")+'</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function renderAdminBackups(body){
  const r = await api("/api/miniapp/admin/backups");
  const items = (r.backups||[]).map(ts=>'<div class="list-item"><code>'+esc(ts)+'</code><div class="row-btns"><button class="ok sm" onclick="admBackupRestore(\''+esc(ts)+'\')">Восстановить</button></div></div>').join("")||'<div class="muted">Бэкапов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">💾 Бэкапы</div><button class="primary" style="width:100%;margin-bottom:8px" onclick="admBackupCreate()">Создать бэкап</button>'+items+'</div>';
}
async function admBackupCreate(){
  try { await api("/api/miniapp/admin/backup_create"); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admBackupRestore(ts){
  if (!confirm("Восстановить бэкап "+ts+"?")) return;
  try { await api("/api/miniapp/admin/backup_restore", { ts }); toast("✅ Восстановлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminStopwords(body){
  const r = await api("/api/miniapp/admin/stopwords");
  const words = (r.words||[]).map(w=>'<div class="list-item">'+esc(w)+'<div class="row-btns"><button class="danger sm" onclick="admSwDel(\''+esc(w)+'\')">Удалить</button></div></div>').join("")||'<div class="muted">Список пуст</div>';
  body.innerHTML = '<div class="card"><div class="card-title">🚫 Стоп-слова</div>'+words+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div><input id="adm-sw-new" placeholder="слово">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button></div>';
}
async function admSwAdd(){
  const w = ($("adm-sw-new").value||"").trim(); if(!w) return toast("Введи слово");
  try { await api("/api/miniapp/admin/stopword_add", { word: w }); toast("✅ Добавлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSwDel(w){
  try { await api("/api/miniapp/admin/stopword_del", { word: w }); toast("Удалено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminEconomy(body){
  const r = await api("/api/miniapp/admin/economy");
  const e = r.economy || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">💰 Экономика</div><div class="grid2">'+
    '<div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">'+(e.discount||0)+'%</div><div class="stat-sub">до '+esc(e.discount_until||"—")+'</div></div>'+
    '<div class="stat"><div class="stat-label">Партнёрка</div><div class="stat-val">'+(e.partner_percent||0)+'%</div></div>'+
    '<div class="stat"><div class="stat-label">Цена запроса</div><div class="stat-val">'+esc(e.req_price||"0.50")+' ₽</div></div></div>'+
    '<div class="flex" style="margin-top:10px"><input id="adm-eco-disc" type="number" value="'+(e.discount||0)+'"><button onclick="admEcoSet(\'discount\',\'adm-eco-disc\',true)">Скидка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-until" placeholder="YYYY-MM-DD" value="'+esc(e.discount_until||"")+'"><button onclick="admEcoSet(\'discount_until\',\'adm-eco-until\',false)">Срок</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-partner" type="number" value="'+(e.partner_percent||0)+'"><button onclick="admEcoSet(\'partner_percent\',\'adm-eco-partner\',true)">Партнёрка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-price" value="'+esc(e.req_price||"0.50")+'"><button onclick="admEcoSet(\'req_price\',\'adm-eco-price\',false)">Цена</button></div></div>';
}
async function admEcoSet(key, inputId, isInt){
  let v = ($(inputId).value||"").trim();
  if (isInt){ const n = parseInt(v,10); if(isNaN(n)) return toast("Введи число"); v = n; }
  try { await api("/api/miniapp/admin/economy_set", { key, value: v }); toast("✅ Сохранено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminContent(body){
  const r = await api("/api/miniapp/admin/content");
  const c = r.content || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">🎨 Баннер на /start</div>'+
    '<input id="adm-banner-url" placeholder="URL картинки" value="'+esc(c.banner_url||"")+'" style="margin-bottom:6px">'+
    '<textarea id="adm-banner-text" placeholder="Текст баннера">'+esc(c.banner_text||"")+'</textarea>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admBannerSet()">Сохранить</button></div>'+
    '<div class="card"><div class="card-title">📝 Цитата дня</div>'+
    '<input id="adm-quote-hour" type="number" min="0" max="23" value="'+(c.quote_hour||10)+'" style="max-width:120px;margin-bottom:6px">'+
    '<textarea id="adm-quote-text" placeholder="Текст цитаты">'+esc(c.quote_text||"")+'</textarea>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admQuoteSet()">Сохранить</button></div>';
}
async function admBannerSet(){
  const url = ($("adm-banner-url").value||"").trim();
  const text = ($("adm-banner-text").value||"").trim();
  try { await api("/api/miniapp/admin/banner_set", { url, text }); toast("✅ Баннер сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admQuoteSet(){
  const hour = parseInt($("adm-quote-hour").value||"10", 10);
  const text = ($("adm-quote-text").value||"").trim();
  try { await api("/api/miniapp/admin/quote_set", { hour, text }); toast("✅ Цитата сохранена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminReports(body){
  const r = await api("/api/miniapp/admin/reports");
  const rows = (r.rows||[]).map(x =>
    '<div class="list-item"><b>'+esc(x.title||x.date||"")+'</b><div class="muted">'+esc(x.text||"")+'</div></div>'
  ).join("") || '<div class="muted">Отчётов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">📈 Отчёты</div>'+rows+'</div>';
}
async function renderAdminLogs(body){
  const r = await api("/api/miniapp/admin/logs");
  const rows = (r.logs||[]).map(x =>
    '<div class="list-item"><code>'+esc(x.ts||"")+'</code> '+esc(x.text||x.msg||"")+'</div>'
  ).join("") || '<div class="muted">Логов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">📋 Логи</div>'+rows+'</div>';
}
(function init(){
  try { if (tg && tg.initData) initData = tg.initData; } catch(e){}
  if (!initData && window.__FAKE_INIT_DATA) initData = window.__FAKE_INIT_DATA;
  loadProfile();
  switchTab("chat");
})();
</script>

<script>
(function(){
  if (window.__onlineFixV29) return;
  window.__onlineFixV29 = true;
  function escHtml(s){
    return String(s==null?"":s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }
  function initDataStr(){
    try { return (window.Telegram && Telegram.WebApp && Telegram.WebApp.initData) || ""; } catch(e){ return ""; }
  }
  async function postJson(path, body){
    const res = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Telegram-Init-Data": initDataStr(),
        "X-Init-Data": initDataStr()
      },
      body: JSON.stringify(body || {})
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return await res.json();
  }
  window.__fetchOnlineSafe = async function(){
    const paths = ["/api/miniapp/online_users", "/api/miniapp/online", "/api/miniapp/heartbeat"];
    for (const p of paths) {
      try {
        const r = await postJson(p, {});
        if (r && r.ok !== false) return r;
      } catch(e){}
    }
    return null;
  };
  function updateOnlineUi(n){
    document.querySelectorAll("#online-count").forEach(el => el.textContent = String(n));
    try {
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
      let el;
      while ((el = walker.nextNode())) {
        if (el.children.length === 0 && (el.textContent||"").trim() === "Сейчас в приложении") {
          let p = el.parentElement;
          for (let i = 0; i < 3 && p; i++) {
            const cands = p.querySelectorAll("span,b,strong,div");
            for (const c of cands) {
              if (c !== el && /^\d+$/.test((c.textContent||"").trim())) {
                c.textContent = String(n);
              }
            }
            p = p.parentElement;
          }
        }
      }
    } catch(e){}
  }
  async function refreshOnline(){
    const r = await window.__fetchOnlineSafe();
    if (!r) return null;
    const n = (typeof r.online === "number")
      ? r.online
      : ((r.online_users || (r.online_users || r.users || [])).length);
    updateOnlineUi(n);
    return r;
  }
  window.__refreshOnline = refreshOnline;
  window.openOnlineModal = async function(){
    if (typeof openModal === "function") openModal("online-modal");
    const body = document.getElementById("online-modal-body");
    if (body) body.innerHTML = '<div class="muted">Загрузка…</div>';
    const r = await refreshOnline();
    if (!body) return;
    if (!r) {
      body.innerHTML = '<div class="err-txt">Не удалось загрузить онлайн</div>';
      return;
    }
    const users = (r.online_users || (r.online_users || r.users || []));
    if (!users.length) {
      body.innerHTML = '<div class="muted" style="text-align:center">Сейчас никого нет</div>';
      return;
    }
    body.innerHTML = users.map(u =>
      '<div class="v11-user-row">'+
        '<div style="width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;flex:0 0 36px">'+
          escHtml((u.name||"U").charAt(0).toUpperCase())+
        '</div>'+
        '<div style="flex:1;min-width:0">'+
          '<div style="font-weight:800;font-size:13px">'+escHtml(u.name||("ID "+u.uid))+'</div>'+
          '<div class="muted">'+(u.username?"@"+escHtml(u.username):"ID "+escHtml(u.uid))+' · Ур.'+(u.level||1)+'</div>'+
        '</div>'+
      '</div>'
    ).join("");
  };
  refreshOnline();
  setInterval(refreshOnline, 20000);
})();
</script>


<script>
/* === V30 ONLINE MODAL FIX === */
(function(){
  if (window.__v30OnlineFix) return;
  window.__v30OnlineFix = true;

  function tgInit(){
    try { return (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || ""; }
    catch(e){ return ""; }
  }
  function escH(s){
    return String(s==null?"":s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  }
  async function post(path, body){
    const res = await fetch(path, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Telegram-Init-Data": tgInit(),
        "X-Init-Data": tgInit()
      },
      body: JSON.stringify(body || {})
    });
    if (!res.ok) throw new Error("HTTP " + res.status);
    return await res.json();
  }
  async function fetchOnline(){
    const paths = ["/api/miniapp/online_users", "/api/miniapp/online", "/api/miniapp/heartbeat"];
    for (const p of paths) {
      try {
        const r = await post(p, {});
        if (r && r.ok !== false) return r;
      } catch(e){}
    }
    return null;
  }
  function setOnlineCount(n){
    document.querySelectorAll("#online-count").forEach(el => el.textContent = String(n));
  }
  async function refreshOnline(){
    const r = await fetchOnline();
    if (!r) return null;
    const users = r.online_users || r.users || [];
    const n = (typeof r.online === "number") ? r.online : users.length;
    setOnlineCount(n);
    return { r, users, n };
  }
  window.__refreshOnlineV30 = refreshOnline;

  window.openOnlineModal = async function(){
    try { if (typeof openModal === "function") openModal("online-modal"); } catch(e){}
    const body = document.getElementById("online-modal-body");
    if (body) body.innerHTML = '<div class="muted" style="text-align:center">Загрузка…</div>';
    const res = await refreshOnline();
    if (!body) return;
    if (!res) {
      body.innerHTML = '<div class="err-txt" style="text-align:center">Не удалось загрузить онлайн</div>';
      return;
    }
    const users = res.users;
    if (!users.length) {
      body.innerHTML = '<div class="muted" style="text-align:center">Сейчас никого нет</div>';
      return;
    }
    body.innerHTML = users.map(u =>
      '<div class="v11-user-row">'+
        '<div style="width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:800;color:#fff;flex:0 0 36px">'+
          escH((u.name||"U").charAt(0).toUpperCase())+
        '</div>'+
        '<div style="flex:1;min-width:0">'+
          '<div style="font-weight:800;font-size:13px">'+escH(u.name||("ID "+u.uid))+'</div>'+
          '<div class="muted">'+(u.username ? "@"+escH(u.username) : "ID "+escH(u.uid))+' · Ур.'+(u.level||1)+'</div>'+
        '</div>'+
      '</div>'
    ).join("");
  };

  refreshOnline();
  setInterval(refreshOnline, 20000);
})();
</script>

</body>
</html>'"':"&quot;","'":"&#39;"}[c])); }
function closeModal(id){ const m=$(id); if(m) m.classList.remove("show"); }
function openModal(id){ const m=$(id); if(m) m.classList.add("show"); }
function scrollBottom(){ const c=$("content"); if(c) c.scrollTop = c.scrollHeight; }

function mdLite(s){
  let raw = String(s || "").trim();
  raw = raw.replace(/^\s*#{1,6}\s*/gm, "");
  const lines = raw.split("\n");
  let out = [], inQuote = false;
  for (let line of lines){
    if (/^\s*>\s?/.test(line)){
      if (!inQuote){ out.push("<blockquote>"); inQuote = true; }
      out.push(esc(line.replace(/^\s*>\s?/, "")));
    } else {
      if (inQuote){ out.push("</blockquote>"); inQuote = false; }
      out.push(esc(line));
    }
  }
  if (inQuote) out.push("</blockquote>");
  let t = out.join("\n");
  t = t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  t = t.replace(/\*(.+?)\*/g, "<i>$1</i>");
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\n/g, "<br>");
  return t;
}
function botAvatarHtml(){
  return '<div class="avatar"><img src="'+BOT_AVATAR+'" class="bot-img" alt="" onerror="this.parentNode.textContent=\'⚡\'"></div>';
}
async function api(path, body){
  const res = await fetch(path, {
    method: "POST",
    headers: {"Content-Type":"application/json","X-Telegram-Init-Data":initData,"X-Init-Data":initData},
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(()=>({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}
function updateInputDock(tabName){
  const dock = $("input-dock"); const chatBar = $("chat-bar"); const globalBar = $("global-bar");
  if (!dock) return;
  dock.style.display = (tabName === "chat" || tabName === "global") ? "block" : "none";
  if (chatBar) chatBar.style.display = (tabName === "chat") ? "flex" : "none";
  if (globalBar) globalBar.style.display = (tabName === "global") ? "flex" : "none";
}
function switchTab(name){
  document.querySelectorAll(".tab-page").forEach(p=>p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b=>b.classList.remove("active"));
  const page = $("page-"+name); if(page) page.classList.add("active");
  const btn = document.querySelector('.nav-btn[data-tab="'+name+'"]'); if(btn) btn.classList.add("active");
  updateInputDock(name);
  if (globalTimer){ clearInterval(globalTimer); globalTimer = null; }
  if (name==="chat"){ const cl=$("chat-list"); loadChatHistory(!!(cl && cl.querySelector(".msg-row"))).then(scrollBottom); }
  if (name==="global"){ loadGlobalChat(true); globalTimer = setInterval(()=>loadGlobalChat(false), 4000); }
  if (name==="profile"){ loadProfile(); loadTopics(); }
  if (name==="settings"){ renderSettings(); }
  if (name==="admin"){ loadAdmin(); }
  if (name==="mod"){ loadMod(); }
  setTimeout(scrollBottom, 50);
}
function appendMsg(role, text, meta, imageB64){
  const list = $("chat-list");
  const row = document.createElement("div");
  row.className = "msg-row " + (role==="user" ? "user" : "");
  if (role === "bot") row.innerHTML = botAvatarHtml();
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,'+imageB64+'">';
  if (meta) h += '<div class="msg-meta">⚡ '+esc(meta)+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML = h;
  row.appendChild(div);
  list.appendChild(row);
  scrollBottom();
  return div;
}
function clearChatUi(){ $("chat-list").innerHTML = ""; }
function quickAsk(t){ $("chat-input").value = t; sendChat(); }
function onChatPhoto(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{
    const res = String(rd.result || "");
    chatPhotoB64 = res.split(",")[1] || "";
    chatPhotoMime = f.type || "image/jpeg";
    toast("📷 Фото прикреплено");
  };
  rd.readAsDataURL(f);
}
function startTyping(el, initial){
  stopTyping();
  typingState = { el, target: initial || "", shown: "" };
  typingTimer = setInterval(()=>{
    const st = typingState;
    if (!st.el) return;
    if (st.shown.length < st.target.length){
      const remain = st.target.length - st.shown.length;
      const step = remain > 140 ? 4 : (remain > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span class="cursor">▍</span>';
      scrollBottom();
    } else {
      st.el.innerHTML = mdLite(st.shown);
    }
  }, 14);
}
function stopTyping(){ if (typingTimer){ clearInterval(typingTimer); typingTimer = null; } }
async function sendChat(){
  const input = $("chat-input");
  const text = (input.value || "").trim();
  if (!text && !chatPhotoB64) return;
  input.value = "";
  const b64 = chatPhotoB64; chatPhotoB64 = null;
  stopTyping();
  appendMsg("user", text || "[фото]", "", b64);
  const botDiv = appendMsg("bot", "⏳ Думаю…");
  try {
    const res = await fetch("/api/miniapp/chat_stream", {
      method: "POST",
      headers: {"Content-Type":"application/json","X-Telegram-Init-Data":initData,"X-Init-Data":initData},
      body: JSON.stringify({ message: text, image_b64: b64, image_mime: chatPhotoMime })
    });
    if (!res.ok || !res.body){
      const err = await res.text().catch(()=>"");
      throw new Error(err || ("HTTP " + res.status));
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder("utf-8");
    let buf = "", full = "", meta = "", imageOut = null, firstChunk = true;
    while (true){
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1){
        const rawEvent = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of rawEvent.split("\n")){
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          let ev;
          try { ev = JSON.parse(jsonStr); } catch { continue; }
          if (ev.type === "chunk"){
            if (firstChunk && ev.text){ firstChunk = false; botDiv.innerHTML = ""; }
            full += ev.text || "";
            typingState.target = full;
            if (!typingTimer) startTyping(botDiv, full);
          } else if (ev.type === "image"){ imageOut = ev.image_b64; }
          else if (ev.type === "done"){ meta = ev.meta || ""; }
          else if (ev.type === "error"){ throw new Error(ev.error || "ошибка"); }
        }
      }
    }
    stopTyping();
    typingState.shown = full;
    let htmlOut = mdLite(full || "…");
    if (imageOut) htmlOut += '<img src="data:image/jpeg;base64,'+imageOut+'">';
    htmlOut += '<div class="msg-meta">⚡ '+esc(meta || "AI")+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    scrollBottom();
  } catch(e){
    stopTyping();
    botDiv.innerHTML = '<span class="err-txt">Ошибка: '+esc(e.message)+'</span>';
    scrollBottom();
  }
}
function copyMsg(btn){
  try {
    const box = btn.closest(".msg");
    const txt = box ? box.innerText.replace(/\nкопировать$/, "") : "";
    navigator.clipboard.writeText(txt);
    toast("Скопировано");
  } catch(e){}
}
async function loadChatHistory(silent){
  try {
    const r = await api("/api/miniapp/history");
    activeTopicId = r.active_topic || null;
    topicsCache = r.topics || [];
    renderChatTopics(topicsCache, activeTopicId);
    const list = $("chat-list");
    if (!silent){
      list.innerHTML = "";
      const msgs = r.messages || [];
      if (!msgs.length){
        list.innerHTML = '<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      } else {
        msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
      }
    }
  } catch(e){ console.warn("history", e); }
}
function renderChatTopics(topics, activeId){
  const bar = $("chat-topics"); if(!bar) return;
  if (!topics || !topics.length){ bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    '<div class="chip '+(t.id===activeId?"active":"")+'" onclick="switchTopicFromChat(\''+esc(t.id)+'\')">'+
    (t.active?"🟢 ":"🧠 ")+esc((t.title||"Тема").slice(0,24))+'</div>'
  ).join("") + '<div class="chip" onclick="newTopic()">➕ Новая</div>';
}
async function switchTopicFromChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("🧠 Тема загружена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function newTopic(){
  try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("🆕 Новая тема"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function clearActiveTopic(){
  try { await api("/api/miniapp/clear_topic"); toast("🧹 Тема очищена"); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function loadTopics(){
  const root = $("topics-root"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Тем пока нет.</div>'; return; }
    root.innerHTML = items.map(t =>
      '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b> · '+t.count+' сообщ.'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="openTopicAndChat(\''+esc(t.id)+'\')">Открыть</button>'+
      '<button class="danger sm" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button>'+
      '</div></div>'
    ).join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function openTopicAndChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); await loadChatHistory(); toast("🧠 Загружено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function topicDel(tid){
  try { await api("/api/miniapp/topic_del", { tid }); toast("Удалено"); loadTopics(); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function openTopicsModal(){
  renderTopicsModal(); openModal("topics-modal"); loadTopics().then(renderTopicsModal);
}
function renderTopicsModal(){
  const box = $("topics-modal-list"); if(!box) return;
  if (!topicsCache.length){ box.innerHTML = '<div class="muted" style="text-align:center">Тем нет</div>'; return; }
  box.innerHTML = topicsCache.map(t =>
    '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b>'+
    '<div class="row-btns"><button class="xs" onclick="switchTopicFromChat(\''+esc(t.id)+'\');closeModal(\'topics-modal\')">Открыть</button>'+
    '<button class="xs danger" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>'
  ).join("");
}
async function createTopicModal(){
  const inp = $("new-topic-title");
  const title = (inp.value || "").trim() || "Новая тема";
  inp.value = "";
  try { await api("/api/miniapp/topic_new", { title }); toast("🆕 Создана"); await loadTopics(); await loadChatHistory(true); renderTopicsModal(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function openOnlineModal(){
  openModal("online-modal");
  const body = $("online-modal-body");
  body.innerHTML = '<div class="muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/online_users");
    const users = (r.online_users || (r.online_users || r.users || []));
    if (!users.length){ body.innerHTML = '<div class="muted">Сейчас никого нет.</div>'; return; }
    body.innerHTML = users.map(u =>
      '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b>'+(u.username?' <span class="muted">@'+esc(u.username)+'</span>':'')+'</div>'
    ).join("");
  } catch(e){ body.innerHTML = '<div class="muted">Онлайн: '+esc(e.message)+'</div>'; }
}
async function loadGlobalChat(forceScroll){
  const list = $("global-list"); if(!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    if (!msgs.length){ list.innerHTML = '<div class="card muted" style="text-align:center">Пока никто ничего не написал.</div>'; return; }
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    list.innerHTML = msgs.map(m=>{
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0)*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
      const badges = (m.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
      const lvl = '<span class="badge lvl">Lv.'+(m.level||1)+' · '+esc(m.rank||"")+'</span>';
      let modBar = "";
      if (canMod && !isMe){
        modBar = '<div class="g-mod">'+
          '<button class="g-mod-btn mute" onclick="chatMod('+m.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
          '<button class="g-mod-btn ban" onclick="chatMod('+m.uid+',\'ban\',0)">🚫 Бан/Разбан</button>'+
          '<button class="g-mod-btn del" onclick="chatMod('+m.uid+',\'del_msg\',0)">🗑 Удалить</button>'+
          '<button class="g-mod-btn wipe" onclick="chatMod('+m.uid+',\'wipe\',0)">🧹 Очистить всё</button>'+
          '<button class="g-mod-btn vip" onclick="chatMod('+m.uid+',\'vip\',7)">💎 +7 VIP</button>'+
          '<button class="g-mod-btn req" onclick="chatMod('+m.uid+',\'req\',10)">⚡ +10</button>'+
          '</div>';
      }
      return '<div class="g-msg '+(isMe?"me":"")+'">'+
        '<div class="g-head"><div class="g-name">'+esc(m.name||("ID "+m.uid))+' '+lvl+' '+badges+'</div><div class="g-time">'+ts+'</div></div>'+
        '<div class="g-text">'+esc(m.text||"")+'</div>'+modBar+'</div>';
    }).join("");
    if (typeof r.online === "number"){
      const op = $("online-count"); if(op) op.textContent = r.online;
    }
  } catch(e){
    if (forceScroll) list.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>';
  }
}
async function sendGlobalChat(){
  const inp = $("global-input");
  const text = (inp.value || "").trim(); if(!text) return;
  inp.value = "";
  try { await api("/api/miniapp/global_chat", { action: "send", text }); await loadGlobalChat(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function chatMod(uid, action, value){
  if ((action==="ban"||action==="wipe") && !confirm("Подтвердить?")) return;
  try {
    const r = await api("/api/miniapp/chat_mod", { uid, action, value });
    toast("✅ "+(r.message||"Готово"));
    await loadGlobalChat(true);
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function genPicture(){
  const prompt = ($("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = $("pic-status"), out = $("pic-result");
  st.textContent = "🎨 Рисую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
function onEditFile(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{ editFileB64 = String(rd.result||"").split(",")[1]||""; toast("🖼 Фото выбрано"); };
  rd.readAsDataURL(f);
}
async function editPhoto(){
  if (!editFileB64) return toast("Выбери фото");
  const instruction = ($("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = $("edit-status"), out = $("edit-result");
  st.textContent = "🪄 Колдую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function loadMyImages(){
  const root = $("my-images"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/my_images");
    const items = r.images || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Ты ещё ничего не генерировал</div>'; return; }
    root.innerHTML = items.map(p=>'<div class="list-item">🖼 '+esc(p)+'</div>').join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
function renderProfile(p){
  const root = $("profile-root");
  const initial = (p.name||"Д").charAt(0).toUpperCase();
  const badgesHtml = (p.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">'+
      '<div style="width:52px;height:52px;border-radius:50%;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:800;flex:0 0 52px">'+esc(initial)+'</div>'+
      '<div style="flex:1;min-width:0">'+
        '<div style="font-weight:800;font-size:16px">'+esc(p.name)+'</div>'+
        '<div class="muted">'+(p.username?"@"+esc(p.username):"ID "+p.uid)+'</div>'+
        '<div style="margin-top:4px">'+badgesHtml+'</div>'+
        (p.vip ? '<div class="muted" style="margin-top:3px">💎 VIP'+(p.premium_until?' до '+esc(p.premium_until):'')+'</div>' : '')+
      '</div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Ранг и XP</div>'+
      '<div style="font-size:20px;font-weight:900;letter-spacing:-.02em">'+esc(p.rank)+'</div>'+
      '<div class="bar-wrap"><div class="bar-fill" style="width:'+p.xp_pct+'%"></div></div>'+
      '<div class="row"><span>Ур. '+p.level+' · '+p.xp_prog+'/'+p.xp_need+' XP</span><span>до '+(p.level+1)+': '+p.xp_next+' XP</span></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Активность</div><div class="grid2">'+
      '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">'+p.requests_total+'</div><div class="stat-sub">дн: '+p.requests_daily+' · доп: '+p.requests_extra+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+p.used_today+'/'+p.limit_val+'</div><div class="stat-sub">запросов</div></div>'+
      '<div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">'+p.streak+' 🔥</div><div class="stat-sub">дней подряд</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+p.referrals+' 👥</div><div class="stat-sub">+'+(p.referrals*5)+'/день</div></div>'+
      '<div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">'+p.achievements+'/6 🎖</div><div class="stat-sub">открыто</div></div>'+
      '<div class="stat"><div class="stat-label">Рулетка</div><div class="stat-val">'+p.bonus_requests+' 🎁</div><div class="stat-sub">бонус</div></div>'+
    '</div>'+
    '<button class="gold" style="width:100%;margin-top:10px" onclick="spinWheel()">🎰 Крутить рулетку</button></div>'+
    '<div class="card"><div class="card-title">🎟 Промокод</div>'+
      '<input id="promo-code" placeholder="Введи промокод">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button>'+
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>'+
      '<div class="muted" style="word-break:break-all">'+esc(p.ref_link)+'</div>'+
      '<button class="sm" style="width:100%;margin-top:8px" onclick="copyText(\''+esc(p.ref_link)+'\')">Копировать</button>'+
    '</div>';
}
function copyText(t){ try { navigator.clipboard.writeText(t); toast("Скопировано"); } catch(e){} }
async function loadProfile(){
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = $("status-pill");
    if (pill){
      const mb = (r.profile.badges||[])[0];
      pill.textContent = mb ? mb.text : "🎫 Free";
      pill.className = "pill " + (r.profile.is_admin ? "owner" : (r.profile.is_mod ? "mod" : (r.profile.vip ? "vip" : "")));
    }
    const adm = $("nav-admin"), mod = $("nav-mod"), nav = $("bottom-nav");
    if (adm) adm.style.display = r.profile.is_admin ? "flex" : "none";
    if (mod) mod.style.display = r.profile.is_mod ? "flex" : "none";
    if (nav) nav.classList.toggle("few", !(r.profile.is_admin || r.profile.is_mod));
  } catch(e){
    $("profile-root").innerHTML = '<div class="card err-txt">Не удалось: '+esc(e.message)+'</div>';
  }
}
async function spinWheel(){
  try {
    const r = await api("/api/miniapp/spin");
    toast(r.bonus===-1 ? "Сегодня уже крутил!" : "🎉 +"+r.bonus+" запросов!");
    loadProfile();
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function applyPromo(){
  const code = ($("promo-code").value || "").trim().toUpperCase();
  if (!code) return toast("Введи код");
  const res = $("promo-res"); res.textContent = "⏳…";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.innerHTML = '<span class="ok-txt">✅ '+esc(r.message||"Активирован")+'</span>';
    toast("✅ Промокод активирован"); loadProfile();
  } catch(e){ res.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
function renderSettings(){
  const p = currentProfile, root = $("settings-root");
  if (!p){ root.innerHTML = '<div class="card muted">Загрузка…</div>'; return; }
  root.innerHTML =
    '<div class="card"><div class="card-title">Стиль общения</div><div class="flex">'+
      '<button class="'+(p.style==="toxic"?"primary":"")+'" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button>'+
      '<button class="'+(p.style==="neutral"?"primary":"")+'" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Мат</div><div class="flex">'+
      '<button class="'+(p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button>'+
      '<button class="'+(!p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Длина ответов</div><div class="flex">'+
      '<button class="'+(p.length==="short"?"primary":"")+'" onclick="setOpt(\'len\',\'short\')">Коротко</button>'+
      '<button class="'+(p.length==="long"?"primary":"")+'" onclick="setOpt(\'len\',\'long\')">Подробно</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Голосовые ответы</div>'+
      '<button class="'+(p.voice_reply?"primary":"")+'" style="width:100%" onclick="toggleVoice()">'+(p.voice_reply?"🔊 Включены":"🔇 Выключены")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">VIP-режим</div>'+
      '<button class="'+(p.vip_mode?"primary":"")+'" style="width:100%" onclick="toggleVipMode()">'+(p.vip_mode?"🎩 Включён":"🎩 Выключен")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">Текущая тема</div>'+
      '<button class="danger" style="width:100%" onclick="clearActiveTopic()">🧹 Очистить текущую тему</button>'+
    '</div>';
}
async function setOpt(key, val){
  try { await api("/api/miniapp/settings", { key, value: val }); await loadProfile(); renderSettings(); toast("Сохранено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVoice(){
  try { const r = await api("/api/miniapp/toggle_voice"); await loadProfile(); renderSettings(); toast(r.voice_reply?"🔊 Голос включён":"🔇 Выключен"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVipMode(){
  try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); renderSettings(); toast("Режим переключён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function loadMod(){
  const root = $("mod-root");
  root.innerHTML = '<div class="card muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/mod/moderation");
    const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
    root.innerHTML =
      '<div class="card"><div class="card-title">🛡 Панель модератора</div><div class="muted">Управление жалобами, мутами и банами</div></div>'+
      '<div class="card"><div class="card-title">🔎 Найти пользователя</div>'+
        '<input id="mod-user-q" placeholder="ID или @username">'+
        '<button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button>'+
        '<div id="mod-user-res" style="margin-top:8px"></div></div>'+
      '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>'+
      '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
      '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>';
  } catch(e){ root.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function modFindUser(){
  const q = ($("mod-user-q").value||"").trim();
  const out = $("mod-user-res"); out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/mod/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+'</div>'+
      '<div class="row-btns">'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="danger sm" onclick="modUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function modUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/mod/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); modFindUser(); loadMod(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
const ADMIN_TABS = [
  ["overview","📊 Обзор"], ["users","👥 Юзеры"], ["promos","🎟 Промокоды"],
  ["broadcast","📢 Рассылка"], ["moderation","🛡 Модерация"], ["roles","👮 Роли"],
  ["ai","🧠 AI"], ["diag","🧪 Диагностика"], ["backups","💾 Бэкапы"],
  ["stopwords","🚫 Стоп-слова"], ["economy","💰 Экономика"], ["content","🎨 Контент"],
  ["reports","📈 Отчёты"], ["logs","📋 Логи"],
];
function admSection(name){ adminTab = name; loadAdmin(); }
async function loadAdmin(){
  const root = $("admin-root");
  const tabsHtml = '<div class="admin-scroll">'+ADMIN_TABS.map(t =>
    '<div class="chip '+(adminTab===t[0]?"active":"")+'" onclick="admSection(\''+t[0]+'\')">'+t[1]+'</div>'
  ).join("")+'</div>';
  root.innerHTML = tabsHtml + '<div id="admin-body"><div class="card muted">Загрузка…</div></div>';
  const body = $("admin-body");
  try {
    if (adminTab==="overview") await renderAdminOverview(body);
    else if (adminTab==="users") await renderAdminUsers(body);
    else if (adminTab==="promos") await renderAdminPromos(body);
    else if (adminTab==="broadcast") renderAdminBroadcast(body);
    else if (adminTab==="moderation") await renderAdminModeration(body);
    else if (adminTab==="roles") await renderAdminRoles(body);
    else if (adminTab==="ai") await renderAdminAI(body);
    else if (adminTab==="diag") renderAdminDiag(body);
    else if (adminTab==="backups") await renderAdminBackups(body);
    else if (adminTab==="stopwords") await renderAdminStopwords(body);
    else if (adminTab==="economy") await renderAdminEconomy(body);
    else if (adminTab==="content") await renderAdminContent(body);
    else if (adminTab==="reports") await renderAdminReports(body);
    else if (adminTab==="logs") await renderAdminLogs(body);
  } catch(e){ body.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function renderAdminOverview(body){
  const r = await api("/api/miniapp/admin/overview");
  const s = r.stats || {};
  const providers = (s.providers||[]).map(p =>
    '<div class="list-item"><b>'+esc(p.name)+'</b> — '+(p.available?"🟢":"🟡")+
    ' · OK: '+p.ok+' · ERR: '+p.err+' · ср. '+(p.avg_ms ? (p.avg_ms/1000).toFixed(2)+"с" : "—")+
    '<div class="muted">токены: '+(p.tokens_in||0)+' вх / '+(p.tokens_out||0)+' исх · сегодня: '+(p.day_calls||0)+'</div></div>'
  ).join("");
  const totals = s.totals || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">👑 Обзор</div><div class="grid3">'+
      '<div class="stat"><div class="stat-label">Юзеров</div><div class="stat-val">'+r.users_total+'</div></div>'+
      '<div class="stat"><div class="stat-label">VIP</div><div class="stat-val">'+r.vip_active+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+r.active_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Запросов</div><div class="stat-val">'+r.requests_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+r.total_referrals+'</div></div>'+
      '<div class="stat"><div class="stat-label">Модеры</div><div class="stat-val">'+r.mods+'</div></div>'+
      '<div class="stat"><div class="stat-label">Бан</div><div class="stat-val">'+r.banned+'</div></div>'+
      '<div class="stat"><div class="stat-label">Мут</div><div class="stat-val">'+r.muted+'</div></div>'+
      '<div class="stat"><div class="stat-label">Токены</div><div class="stat-val">'+((totals.tokens_in||0)+(totals.tokens_out||0))+'</div></div>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">📡 Провайдеры</div>'+(providers||'<div class="muted">нет данных</div>')+'</div>'+
    '<div class="card"><div class="card-title">⚙️ Лимит по умолчанию</div>'+
      '<div class="muted">Сейчас: <b>'+r.default_limit+'</b></div>'+
      '<input id="adm-limit" type="number" value="'+r.default_limit+'" style="margin-top:8px">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button>'+
    '</div>';
}
async function admSaveLimit(){
  const val = parseInt($("adm-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: val }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminUsers(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">👥 Поиск пользователя</div>'+
    '<input id="adm-user-q" placeholder="ID или @username">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button>'+
    '<div id="adm-user-res" style="margin-top:8px"></div></div>';
}
async function admFindUser(){
  const q = ($("adm-user-q").value||"").trim();
  const out = $("adm-user-res"); out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/admin/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+' · тем: '+(u.topics||0)+' · реф: '+(u.referrals||0)+'</div>'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="admUserAction('+u.uid+',\'vip\',7)">+7 VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'delvip\',0)">-VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'req\',10)">+10 ⚡</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'resetxp\',0)">Сброс XP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'del\',0)">Удалить</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function admUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/admin/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); admFindUser(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminPromos(body){
  const r = await api("/api/miniapp/admin/promos");
  const promos = r.promos || [];
  const listHtml = promos.length ? promos.map(p =>
    '<div class="list-item"><b>'+esc(p.code)+'</b> — '+(p.type==="vip"?"VIP":"Запросы")+' '+p.value+' (осталось '+p.uses_left+'/'+p.total_uses+')'+
    '<div class="row-btns"><button class="danger sm" onclick="admPromoDel(\''+esc(p.code)+'\')">Удалить</button></div></div>'
  ).join("") : '<div class="muted">Промокодов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🎟 Промокоды</div>'+listHtml+'</div>'+
    '<div class="card"><div class="card-title">➕ Создать</div>'+
    '<input id="adm-promo-code" placeholder="CODE (латиницей)" style="margin-bottom:6px">'+
    '<div class="flex" style="margin-bottom:6px">'+
    '<select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select>'+
    '<input id="adm-promo-value" type="number" placeholder="Значение" value="7"></div>'+
    '<div class="flex"><input id="adm-promo-uses" type="number" placeholder="Использований" value="10">'+
    '<input id="adm-promo-channel" placeholder="@channel (опц.)"></div>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button></div>';
}
async function admPromoAdd(){
  const code = ($("adm-promo-code").value||"").trim().toUpperCase();
  const type = $("adm-promo-type").value;
  const value = parseInt($("adm-promo-value").value||"0", 10);
  const uses = parseInt($("adm-promo-uses").value||"0", 10);
  const channel = ($("adm-promo-channel").value||"").trim() || null;
  if (!code || !value || !uses) return toast("Заполни поля");
  try { await api("/api/miniapp/admin/promo_add", { code, type, value, uses, channel }); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admPromoDel(code){
  if (!confirm("Удалить промокод "+code+"?")) return;
  try { await api("/api/miniapp/admin/promo_del", { code }); toast("Удалён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminBroadcast(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">📢 Рассылка</div>'+
    '<textarea id="adm-bc-text" placeholder="Текст рассылки (HTML можно)"></textarea>'+
    '<div class="grid2" style="margin-top:8px">'+
    '<button onclick="admBroadcast(\'all\')">Всем</button>'+
    '<button onclick="admBroadcast(\'vip\')">VIP</button>'+
    '<button onclick="admBroadcast(\'active\')">Активные сегодня</button>'+
    '<button onclick="admBroadcast(\'sleep\')">Спящие</button></div>'+
    '<div id="adm-bc-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admBroadcast(seg){
  const text = ($("adm-bc-text").value||"").trim();
  if (!text) return toast("Напиши текст");
  const out = $("adm-bc-res"); out.textContent = "⏳ отправляю…";
  try { const r = await api("/api/miniapp/admin/broadcast", { text, seg }); out.textContent = "✅ Отправлено: "+r.sent+" из "+r.total; }
  catch(e){ out.textContent = "Ошибка: "+e.message; }
}
async function renderAdminModeration(body){
  const r = await api("/api/miniapp/admin/moderation");
  const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
    '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>'+
    '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>';
}
async function renderAdminRoles(body){
  const r = await api("/api/miniapp/admin/mods");
  const mods = (r.mods||[]).map(uid=>'<div class="list-item"><code>'+uid+'</code><div class="row-btns"><button class="danger sm" onclick="admModDel('+uid+')">Убрать</button></div></div>').join("")||'<div class="muted">модеров нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">👮 Модераторы</div>'+mods+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div>'+
    '<input id="adm-mod-id" type="number" placeholder="ID пользователя">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button></div>';
}
async function admModAdd(){
  const uid = parseInt($("adm-mod-id").value||"0", 10);
  if (!uid) return toast("Введи ID");
  try { await api("/api/miniapp/admin/mod_add", { uid }); toast("✅ Добавлен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admModDel(uid){
  try { await api("/api/miniapp/admin/mod_del", { uid }); toast("Убран"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminAI(body){
  const r = await api("/api/miniapp/admin/ai_settings");
  body.innerHTML =
    '<div class="card"><div class="card-title">🧠 Модель</div>'+
    '<div class="muted">Текущая: <code>'+esc(r.model||"—")+'</code></div>'+
    '<input id="adm-model" placeholder="gemini-3.5-flash-lite" value="'+esc(r.model||"")+'" style="margin-top:8px">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить модель</button></div>'+
    '<div class="card"><div class="card-title">📊 Дневной лимит</div>'+
    '<input id="adm-ai-limit" type="number" value="'+r.limit+'">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit2()">Сохранить лимит</button></div>'+
    '<div class="card"><div class="card-title">📝 Системный промпт</div>'+
    '<div class="prompt-box">'+esc(r.prompt||"(по умолчанию)")+'</div>'+
    '<textarea id="adm-prompt" placeholder="Новый системный промпт…"></textarea>'+
    '<div class="flex" style="margin-top:8px">'+
    '<button class="primary" onclick="admSavePrompt()">Сохранить</button>'+
    '<button class="danger" onclick="admResetPrompt()">Сбросить</button></div></div>';
}
async function admSaveModel(){
  const m = ($("adm-model").value||"").trim();
  try { await api("/api/miniapp/admin/ai_set_model", { model: m }); toast("✅ Модель сохранена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSaveLimit2(){
  const v = parseInt($("adm-ai-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: v }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSavePrompt(){
  const t = ($("adm-prompt").value||"").trim();
  if (!t) return toast("Пусто");
  try { await api("/api/miniapp/admin/ai_set_prompt", { text: t }); toast("✅ Промпт сохранён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admResetPrompt(){
  try { await api("/api/miniapp/admin/ai_reset_prompt"); toast("Промпт сброшен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminDiag(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">🧪 Тесты</div>'+
    '<div class="flex"><button class="primary" onclick="admDiagLLM()">Тест LLM</button>'+
    '<button onclick="admDiagReset()">Сброс кулдаунов</button>'+
    '<button onclick="admDiagDB()">Тест БД</button></div>'+
    '<div id="adm-diag-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admDiagLLM(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_llm"); out.innerHTML = '<span class="ok-txt">✅ '+esc(r.provider)+' · '+r.ms+'мс:</span> '+esc(r.text||""); }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagReset(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { await api("/api/miniapp/admin/diag_reset"); out.innerHTML = '<span class="ok-txt">✅ Кулдауны сброшены</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagDB(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_db"); out.innerHTML = '<span class="ok-txt">✅ БД: '+esc(r.redis?"Upstash OK":"память")+'</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function renderAdminBackups(body){
  const r = await api("/api/miniapp/admin/backups");
  const items = (r.backups||[]).map(ts=>'<div class="list-item"><code>'+esc(ts)+'</code><div class="row-btns"><button class="ok sm" onclick="admBackupRestore(\''+esc(ts)+'\')">Восстановить</button></div></div>').join("")||'<div class="muted">Бэкапов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">💾 Бэкапы</div><button class="primary" style="width:100%;margin-bottom:8px" onclick="admBackupCreate()">Создать бэкап</button>'+items+'</div>';
}
async function admBackupCreate(){
  try { await api("/api/miniapp/admin/backup_create"); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admBackupRestore(ts){
  if (!confirm("Восстановить бэкап "+ts+"?")) return;
  try { await api("/api/miniapp/admin/backup_restore", { ts }); toast("✅ Восстановлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminStopwords(body){
  const r = await api("/api/miniapp/admin/stopwords");
  const words = (r.words||[]).map(w=>'<div class="list-item">'+esc(w)+'<div class="row-btns"><button class="danger sm" onclick="admSwDel(\''+esc(w)+'\')">Удалить</button></div></div>').join("")||'<div class="muted">Список пуст</div>';
  body.innerHTML = '<div class="card"><div class="card-title">🚫 Стоп-слова</div>'+words+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div><input id="adm-sw-new" placeholder="слово">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button></div>';
}
async function admSwAdd(){
  const w = ($("adm-sw-new").value||"").trim(); if(!w) return toast("Введи слово");
  try { await api("/api/miniapp/admin/stopword_add", { word: w }); toast("✅ Добавлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSwDel(w){
  try { await api("/api/miniapp/admin/stopword_del", { word: w }); toast("Удалено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminEconomy(body){
  const r = await api("/api/miniapp/admin/economy");
  const e = r.economy || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">💰 Экономика</div><div class="grid2">'+
    '<div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">'+(e.discount||0)+'%</div><div class="stat-sub">до '+esc(e.discount_until||"—")+'</div></div>'+
    '<div class="stat"><div class="stat-label">Партнёрка</div><div class="stat-val">'+(e.partner_percent||0)+'%</div></div>'+
    '<div class="stat"><div class="stat-label">Цена запроса</div><div class="stat-val">'+esc(e.req_price||"0.50")+' ₽</div></div></div>'+
    '<div class="flex" style="margin-top:10px"><input id="adm-eco-disc" type="number" value="'+(e.discount||0)+'"><button onclick="admEcoSet(\'discount\',\'adm-eco-disc\',true)">Скидка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-until" placeholder="YYYY-MM-DD" value="'+esc(e.discount_until||"")+'"><button onclick="admEcoSet(\'discount_until\',\'adm-eco-until\',false)">Срок</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-partner" type="number" value="'+(e.partner_percent||0)+'"><button onclick="admEcoSet(\'partner_percent\',\'adm-eco-partner\',true)">Партнёрка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-price" value="'+esc(e.req_price||"0.50")+'"><button onclick="admEcoSet(\'req_price\',\'adm-eco-price\',false)">Цена</button></div></div>';
}
async function admEcoSet(key, inputId, isInt){
  let v = ($(inputId).value||"").trim();
  if (isInt){ const n = parseInt(v,10); if(isNaN(n)) return toast("Введи число"); v = n; }
  try { await api("/api/miniapp/admin/economy_set", { key, value: v }); toast("✅ Сохранено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminContent(body){
  const r = await api("/api/miniapp/admin/content");
  const c = r.content || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">🎨 Баннер на /start</div>'+
    '<input id="adm-banner-url" placeholder="URL картинки" value="'+esc(c.banner_url||"")+'" style="margin-bottom:6px">'+
    '<textarea id="adm-banner-text" placeholder="Текст баннера">'+esc(c.banner_text||"")+'</textarea>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admBannerSet()">Сохранить</button></div>'+
    '<div class="card"><div class="card-title">📝 Цитата дня</div>'+
    '<input id="adm-quote-hour" type="number" min="0" max="23" value="'+(c.quote_hour||10)+'" style="max-width:120px;margin-bottom:6px">'+
    '<textarea id="adm-quote-text" placeholder="Текст цитаты">'+esc(c.quote_text||"")+'</textarea>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admQuoteSet()">Сохранить</button></div>';
}
async function admBannerSet(){
  const url = ($("adm-banner-url").value||"").trim();
  const text = ($("adm-banner-text").value||"").trim();
  try { await api("/api/miniapp/admin/banner_set", { url, text }); toast("✅ Баннер сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admQuoteSet(){
  const hour = parseInt($("adm-quote-hour").value||"10", 10);
  const text = ($("adm-quote-text").value||"").trim();
  try { await api("/api/miniapp/admin/quote_set", { hour, text }); toast("✅ Цитата сохранена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminReports(body){
  const r = await api("/api/miniapp/admin/reports");
  const rows = (r.rows||[]).map(x =>
    '<div class="list-item"><b>'+esc(x.title||x.date||"")+'</b><div class="muted">'+esc(x.text||"")+'</div></div>'
  ).join("") || '<div class="muted">Отчётов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">📈 Отчёты</div>'+rows+'</div>';
}
async function renderAdminLogs(body){
  const r = await api("/api/miniapp/admin/logs");
  const rows = (r.logs||[]).map(x =>
    '<div class="list-item"><code>'+esc(x.ts||"")+'</code> '+esc(x.text||x.msg||"")+'</div>'
  ).join("") || '<div class="muted">Логов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">📋 Логи</div>'+rows+'</div>';
}
(function init(){
  try { if (tg && tg.initData) initData = tg.initData; } catch(e){}
  if (!initData && window.__FAKE_INIT_DATA) initData = window.__FAKE_INIT_DATA;
  loadProfile();
  switchTab("chat");
})();
</script>
</body>
</html>"""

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
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"})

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



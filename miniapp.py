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
_G_KV = {}

def _kv_get(mm, key, default=None):
    try:
        if hasattr(mm, 'get_setting'):
            v = mm.get_setting(key, None)
            if v is not None:
                return v
    except Exception:
        pass
    return _G_KV.get(key, default)

def _kv_set(mm, key, value):
    _G_KV[key] = value
    try:
        if hasattr(mm, 'set_setting'):
            mm.set_setting(key, value)
    except Exception:
        pass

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
    return get_public_url() + "/app?v=42"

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
<style>
:root{
  --bg:#020612;--panel:rgba(8,18,42,.94);--panel2:rgba(13,26,58,.96);--panel3:rgba(20,38,78,.98);
  --border:rgba(56,189,248,.26);--border2:rgba(56,189,248,.55);
  --text:#f3f8ff;--muted:#7f95bc;--sky:#38bdf8;--blue:#2563eb;--cyan:#06b6d4;
  --purple:#8b5cf6;--pink:#ec4899;--gold:#fbbf24;--ok:#22c55e;--err:#ef4444;
  --nav-h:64px;--safe-b:env(safe-area-inset-bottom,0px);
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
  overflow:hidden;font-size:14px;line-height:1.42}
body{
  display:flex;flex-direction:column;height:100dvh;min-height:0;
  background:
    radial-gradient(900px 420px at -10% -10%, rgba(37,99,235,.36), transparent 60%),
    radial-gradient(800px 420px at 110% 0%, rgba(6,182,212,.28), transparent 60%),
    radial-gradient(700px 500px at 50% 110%, rgba(139,92,246,.2), transparent 65%),
    #020612;
}
@keyframes auroraText{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
@keyframes botGlowPulse{0%{box-shadow:0 0 0 0 rgba(56,189,248,.35),0 0 18px rgba(6,182,212,.25)}50%{box-shadow:0 0 0 5px rgba(56,189,248,.15),0 0 30px rgba(139,92,246,.5)}100%{box-shadow:0 0 0 0 rgba(56,189,248,.35),0 0 18px rgba(6,182,212,.25)}}
@keyframes borderFlow{0%{background-position:0% 50%}100%{background-position:200% 50%}}
@keyframes dotJump{0%,80%,100%{transform:translateY(0);opacity:.35}40%{transform:translateY(-5px);opacity:1}}
@keyframes avatarRing{0%{box-shadow:0 0 0 0 rgba(56,189,248,.7),0 0 16px rgba(6,182,212,.8)}70%{box-shadow:0 0 0 8px rgba(56,189,248,0),0 0 22px rgba(139,92,246,.8)}100%{box-shadow:0 0 0 0 rgba(56,189,248,0),0 0 16px rgba(6,182,212,.8)}}
@keyframes navBeam{from{box-shadow:0 4px 14px 1px rgba(56,189,248,.7)}to{box-shadow:0 6px 24px 4px rgba(139,92,246,.95)}}
@keyframes bluePulse{0%,100%{box-shadow:0 0 16px rgba(56,189,248,.5),0 0 28px rgba(37,99,235,.35)}50%{box-shadow:0 0 30px rgba(56,189,248,.95),0 0 48px rgba(139,92,246,.55)}}
@keyframes glowPulse{from{box-shadow:0 0 18px rgba(56,189,248,.24),0 8px 30px rgba(0,0,0,.5)}to{box-shadow:0 0 34px rgba(56,189,248,.6),0 8px 34px rgba(0,0,0,.7)}}
.topbar{flex:0 0 auto;display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:9px 12px;padding-top:calc(9px + env(safe-area-inset-top,0px));
  background:rgba(3,8,20,.96);border-bottom:1px solid rgba(56,189,248,.28);z-index:40;backdrop-filter:blur(14px)}
.brand{display:flex;align-items:center;gap:9px;font-weight:900;font-size:17px;white-space:nowrap;min-width:0}
.brand-avatar{width:34px;height:34px;border-radius:50%;object-fit:cover;flex:0 0 34px;border:1.5px solid #38bdf8;box-shadow:0 0 14px rgba(6,182,212,.85);background:#04101f}
.brand-text{font-weight:900;letter-spacing:-.02em;background:linear-gradient(90deg,#fff,#7dd3fc,#a78bfa,#fff);background-size:200% auto;-webkit-background-clip:text;-webkit-text-fill-color:transparent;animation:auroraText 6s linear infinite}
.pills{display:flex;align-items:center;gap:6px;min-width:0}
.pill{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:800;padding:5px 10px;border-radius:999px;background:rgba(16,30,58,.94);border:1px solid var(--border);white-space:nowrap;max-width:150px;overflow:hidden;text-overflow:ellipsis}
.pill.online{color:#e0f2fe;border-color:#38bdf8;background:linear-gradient(135deg,rgba(14,165,233,.65),rgba(37,99,235,.78));box-shadow:0 0 16px rgba(56,189,248,.8);cursor:pointer}
.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}
.pill.mod{color:#86efac;border-color:rgba(34,197,94,.5);background:rgba(34,197,94,.14)}
.pill.vip{color:#e9d5ff;border-color:rgba(168,85,247,.55);background:rgba(168,85,247,.16)}
.dot{width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 9px #38bdf8;display:inline-block}
.content{flex:1 1 auto;min-height:0;overflow-y:auto;padding:12px 10px 176px;-webkit-overflow-scrolling:touch}
.content::-webkit-scrollbar{width:0}
.tab-page{display:none;max-width:620px;margin:0 auto}
.tab-page.active{display:block}
.card,.stat,.g-msg,.list-item,.v11-user-row,.admin-hero,.shop-card,.token-card,.ref-card{
  background:linear-gradient(145deg,rgba(8,20,48,.95),rgba(2,6,18,.98));
  border:1px solid rgba(56,189,248,.32);
  box-shadow:0 8px 32px rgba(0,0,0,.55),0 0 22px rgba(37,99,235,.16);
  transition:transform .16s ease,box-shadow .2s ease,border-color .2s ease;
}
.card{border-radius:20px;padding:14px;margin-bottom:10px}
.card:hover,.stat:hover,.shop-card:hover,.ref-card:hover,.token-card:hover{
  border-color:rgba(56,189,248,.7);
  box-shadow:0 10px 36px rgba(0,0,0,.65),0 0 28px rgba(56,189,248,.35);
  transform:translateY(-1px);
}
.card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;color:#7dd3fc;text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{border-radius:15px;padding:10px;min-width:0;overflow:hidden}
.stat-label{font-size:11px;color:var(--muted);font-weight:700}
.stat-val{font-size:19px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em;word-break:break-word;text-shadow:0 0 12px rgba(56,189,248,.35)}
.stat-sub{font-size:10px;color:var(--muted);margin-top:1px}
.bar-wrap{height:10px;background:rgba(16,28,56,.96);border-radius:999px;overflow:hidden;margin:10px 0 5px}
.bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#1d4ed8,#38bdf8,#8b5cf6,#06b6d4);background-size:200% auto;box-shadow:0 0 14px rgba(56,189,248,.65);animation:auroraText 4s linear infinite}
.row{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;color:var(--muted)}
.muted{color:var(--muted);font-size:12px}
.err-txt{color:#fca5a5;font-size:12px}
.ok-txt{color:#86efac;font-size:12px}
button{border:0;border-radius:13px;padding:10px 14px;font-size:13px;font-weight:800;color:#fff;background:var(--panel3);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;font-family:inherit;transition:transform .08s,filter .15s}
button:active{transform:scale(.97)}
button.primary,.send-btn,.roulette-btn,.buy-btn{background:linear-gradient(135deg,#0b2a6b,#1d4ed8 45%,#06b6d4);box-shadow:0 0 18px rgba(56,189,248,.48),0 4px 16px rgba(37,99,235,.45)}
button.primary:hover,.roulette-btn:hover,.buy-btn:hover{filter:brightness(1.14);box-shadow:0 0 26px rgba(56,189,248,.8),0 6px 20px rgba(6,182,212,.55)}
button.ok{background:linear-gradient(135deg,#14532d,#16a34a);border:1px solid rgba(34,197,94,.5)}
button.danger{background:linear-gradient(135deg,#4c1515,#991b1b);border:1px solid rgba(239,68,68,.5)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
.roulette-btn{position:relative;overflow:hidden;animation:bluePulse 2.2s ease-in-out infinite}
input,textarea,select{width:100%;background:rgba(4,10,24,.95);color:var(--text);border:1px solid var(--border);border-radius:13px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit}
input:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.2)}
textarea{min-height:70px;resize:vertical}
.chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:8px;padding-bottom:2px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}
.chip{display:inline-flex;align-items:center;gap:5px;padding:7px 12px;border-radius:999px;background:rgba(16,30,58,.94);border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap;flex-shrink:0}
.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent;box-shadow:0 0 14px rgba(56,189,248,.55)}
.chat-list{display:flex;flex-direction:column;gap:10px;margin-bottom:8px}
.msg-row{display:flex;gap:8px;align-items:flex-end}
.msg-row.user{flex-direction:row-reverse}
.msg{max-width:88%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.48;white-space:pre-wrap;word-break:break-word;position:relative}
.msg.user{background:linear-gradient(135deg,#1e3a8a,#2563eb);border-bottom-right-radius:5px;box-shadow:0 4px 18px rgba(29,78,216,.42)}
.msg.bot{background:rgba(8,18,40,.96);border:1px solid rgba(56,189,248,.3);border-bottom-left-radius:5px}
.msg.bot.thinking{animation:borderFlow 2.4s linear infinite,botGlowPulse 1.8s ease-in-out infinite;background:linear-gradient(135deg,rgba(12,24,52,.98),rgba(5,12,28,.99)) padding-box,linear-gradient(120deg,#38bdf8,#8b5cf6,#06b6d4,#38bdf8) border-box;background-size:100% 100%,200% 200%;border:1.5px solid transparent}
.thinking-wrap{display:inline-flex;align-items:center;gap:7px;font-weight:800;color:#cfe9ff;background:linear-gradient(90deg,#7dd3fc,#c4b5fd,#67e8f9,#7dd3fc);background-size:200% auto;-webkit-background-clip:text;-webkit-text-fill-color:transparent;animation:auroraText 2.2s linear infinite}
.think-dots{display:inline-flex;gap:3px}
.think-dots i{width:5px;height:5px;border-radius:50%;background:#38bdf8;display:inline-block;font-style:normal;animation:dotJump 1.2s infinite}
.think-dots i:nth-child(2){animation-delay:.15s;background:#a78bfa}
.think-dots i:nth-child(3){animation-delay:.3s;background:#22d3ee}
.msg.bot img,.msg.user img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
.msg blockquote{margin:8px 0;padding:8px 10px;border-left:3px solid #38bdf8;background:rgba(37,99,235,.16);border-radius:0 8px 8px 0;font-style:italic;color:#dbeafe}
.msg-meta{font-size:10px;color:var(--muted);margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.msg-copy{background:none;border:1px solid rgba(255,255,255,.15);color:var(--muted);font-size:10px;padding:2px 7px;border-radius:6px;cursor:pointer}
.avatar{width:32px;height:32px;border-radius:50%;flex:0 0 32px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;box-shadow:0 0 12px rgba(6,182,212,.5);overflow:hidden}
.avatar.thinking-av{animation:avatarRing 1.5s ease-in-out infinite}
.bot-img{width:100%;height:100%;object-fit:cover;display:block}
.cursor{display:inline-block;color:#38bdf8;animation:blink 1s infinite;font-weight:900}
@keyframes blink{50%{opacity:0}}
.dock{position:fixed;left:10px;right:10px;bottom:calc(80px + env(safe-area-inset-bottom,0px));z-index:45;display:none;justify-content:center;pointer-events:none}
.dock-inner{pointer-events:auto;width:100%;max-width:620px;display:flex;gap:7px;align-items:flex-end;background:rgba(5,12,28,.96);border:1px solid var(--border2);border-radius:21px;padding:6px 7px;backdrop-filter:blur(16px);box-shadow:0 10px 30px rgba(0,0,0,.55),0 0 18px rgba(56,189,248,.18)}
.dock-inner textarea{min-height:40px;max-height:100px;border:0;background:rgba(16,30,58,.94);border-radius:13px;padding:9px 11px;font-size:14px;flex:1}
.icon-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:13px;background:rgba(16,30,58,.96);border:1px solid var(--border);font-size:18px}
.send-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:13px;font-size:18px}
.bottom-nav{position:fixed;left:8px;right:8px;bottom:calc(8px + env(safe-area-inset-bottom,0px));height:var(--nav-h);z-index:50;background:rgba(3,8,20,.98);border:1px solid rgba(56,189,248,.28);border-radius:24px;display:flex;align-items:stretch;backdrop-filter:blur(18px);box-shadow:0 -8px 32px rgba(0,0,0,.65),0 0 22px rgba(37,99,235,.2);overflow:hidden}
.nav-btn{position:relative;flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;background:transparent;border:0;color:var(--muted);font-size:9.5px;font-weight:800;padding:4px 0;cursor:pointer}
.nav-btn svg{width:24px;height:24px;display:block;filter:drop-shadow(0 0 7px rgba(56,189,248,.65));opacity:.84}
.nav-btn span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.nav-btn.active{color:#fff}
.nav-btn.active svg{opacity:1;filter:drop-shadow(0 0 11px rgba(56,189,248,.98))}
.nav-btn.active::before{content:"";position:absolute;top:-1px;left:50%;transform:translateX(-50%);width:44px;height:4.5px;border-radius:0 0 6px 6px;background:linear-gradient(90deg,#38bdf8,#8b5cf6,#06b6d4);animation:navBeam 1.5s ease-in-out infinite alternate}
.toast{display:none;position:fixed;left:50%;bottom:164px;transform:translateX(-50%);background:#07142e;color:#fff;padding:10px 16px;border-radius:14px;font-size:12.5px;font-weight:700;border:1px solid rgba(56,189,248,.7);box-shadow:0 0 22px rgba(56,189,248,.35);z-index:99;max-width:90%;text-align:center}
.toast.show{display:block}
.list-item{background:rgba(12,24,50,.94);border:1px solid var(--border);border-radius:14px;padding:10px 12px;margin-bottom:8px;font-size:12px}
.row-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:7px}
.flex{display:flex;gap:8px;align-items:center}.flex>*{flex:1}
pre{white-space:pre-wrap;font-size:11px;max-height:260px;overflow:auto;background:rgba(0,0,0,.35);padding:8px;border-radius:10px}
.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;margin-right:4px;border:1px solid rgba(255,255,255,.14)}
.badge.owner{background:rgba(255,209,102,.18);color:#fde68a;border-color:rgba(255,209,102,.45)}
.badge.mod{background:rgba(34,197,94,.18);color:#86efac;border-color:rgba(34,197,94,.45)}
.badge.vip{background:rgba(168,85,247,.2);color:#e9d5ff;border-color:rgba(168,85,247,.45)}
.badge.free{background:rgba(148,163,184,.15);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
.badge.lvl{background:rgba(37,99,235,.22);color:#bfdbfe;border-color:rgba(56,189,248,.45);font-family:monospace}
.g-msg{border-radius:17px;padding:10px 12px;margin-bottom:8px}
.g-msg.me{border-color:rgba(56,189,248,.7);background:linear-gradient(145deg,rgba(14,38,78,.96),rgba(6,18,42,.98))}
.g-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px;font-size:11px}
.g-name{font-weight:800;color:#e0f2fe;display:flex;align-items:center;gap:4px;flex-wrap:wrap}
.g-time{color:var(--muted);font-size:10px}
.g-text{font-size:13px;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#e2eaff}
.g-mod{display:flex;gap:5px;flex-wrap:wrap;margin-top:8px;padding-top:7px;border-top:1px dashed rgba(56,189,248,.25)}
.g-mod-btn{font-size:10px;font-weight:700;padding:5px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.12);background:rgba(18,32,62,.95);color:#e5e7eb;cursor:pointer}
.admin-scroll{display:flex;gap:7px;overflow-x:auto;padding-bottom:4px;margin-bottom:12px;scrollbar-width:none}
.admin-scroll::-webkit-scrollbar{display:none}
.admin-hero{background:linear-gradient(135deg,rgba(14,44,98,.88),rgba(3,10,26,.96),rgba(14,44,98,.78));background-size:200% 200%;animation:auroraText 6s linear infinite,glowPulse 3s ease-in-out infinite alternate;border-radius:20px;padding:16px;margin-bottom:12px}
.admin-tab{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:999px;background:rgba(14,26,54,.94);border:1px solid var(--border);font-size:11px;font-weight:800;color:#cbd5e1;white-space:nowrap;cursor:pointer}
.admin-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent;box-shadow:0 0 16px rgba(56,189,248,.55)}
.overlay{position:fixed;inset:0;background:rgba(0,4,14,.84);z-index:200;display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(8px)}
.overlay.show{display:flex}
.sheet{background:linear-gradient(180deg,#061126,#020712);border:1px solid var(--border2);border-radius:26px 26px 0 0;width:100%;max-width:620px;max-height:86vh;overflow-y:auto;padding:14px 14px calc(24px + env(safe-area-inset-bottom,0px));box-shadow:0 -10px 40px rgba(0,0,0,.7),0 0 28px rgba(56,189,248,.22)}
.sheet-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-size:16px;font-weight:900}
.v11-user-row{display:flex;align-items:center;gap:10px;background:rgba(14,26,54,.9);border:1px solid rgba(56,189,248,.28);border-radius:15px;padding:10px 12px;margin-bottom:8px;cursor:pointer}
.token-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:10px}
.token-card{padding:11px;border-radius:16px}
.token-val{font-size:17px;font-weight:900;color:#e0f2fe;text-shadow:0 0 12px rgba(56,189,248,.55);word-break:break-word}
.ref-card{padding:11px 12px;border-radius:16px;margin-bottom:8px;display:flex;gap:10px;align-items:center}
.ref-rank{width:34px;height:34px;border-radius:12px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:900;font-size:14px;color:#fff;box-shadow:0 0 14px rgba(56,189,248,.55);flex:0 0 34px}
.ref-rank.top1{background:linear-gradient(135deg,#f59e0b,#ec4899);box-shadow:0 0 16px rgba(251,191,36,.75)}
.ref-rank.top2{background:linear-gradient(135deg,#38bdf8,#6366f1)}
.ref-rank.top3{background:linear-gradient(135deg,#22d3ee,#2563eb)}
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-card{border-radius:18px;padding:12px;display:flex;flex-direction:column;gap:6px;position:relative;overflow:hidden}
.shop-title{font-weight:900;font-size:13.5px;color:#e0f2fe}
.shop-desc{font-size:11px;color:var(--muted);min-height:30px}
.shop-price{font-weight:900;font-size:15px;color:#7dd3fc;text-shadow:0 0 10px rgba(56,189,248,.55)}
.shop-badge{position:absolute;top:8px;right:8px;font-size:9px;font-weight:800;padding:2px 7px;border-radius:999px;background:rgba(37,99,235,.55);border:1px solid rgba(56,189,248,.6);color:#e0f2fe}
.balance-card{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px;border-radius:18px;background:linear-gradient(135deg,rgba(14,44,102,.94),rgba(2,8,22,.99));border:1px solid rgba(56,189,248,.55);box-shadow:0 0 24px rgba(37,99,235,.32);margin-bottom:10px}
.balance-val{font-size:22px;font-weight:900;color:#7dd3fc;text-shadow:0 0 14px rgba(56,189,248,.75)}
.profile-shop-btn{width:100%;margin-top:8px;padding:13px 16px;font-size:14px;border-radius:16px;animation:bluePulse 2.4s ease-in-out infinite}
#rubles-float-btn-v6{display:none !important;visibility:hidden !important;pointer-events:none !important;}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">
    <span class="brand-text">Добрый <b>Дон</b></span>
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

<div class="dock" id="dock">
  <div class="dock-inner" id="chat-bar">
    <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
    <button class="icon-btn" onclick="document.getElementById('chat-photo').click()">📷</button>
    <textarea id="chat-input" placeholder="Напиши сообщение…" rows="1"></textarea>
    <button class="send-btn" onclick="sendChat()">➤</button>
  </div>
  <div class="dock-inner" id="global-bar" style="display:none">
    <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
    <button class="send-btn" onclick="sendGlobalChat()">➤</button>
  </div>
</div>

<div class="bottom-nav" id="bottom-nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><path d="M12 12h40a8 8 0 0 1 8 8v22a8 8 0 0 1-8 8H34l-13 10v-10h-9a8 8 0 0 1-8-8V20a8 8 0 0 1 8-8z" fill="url(#i1)" stroke="#bae6fd" stroke-width="2.5"/><circle cx="22" cy="31" r="3.6" fill="#fff"/><circle cx="32" cy="31" r="3.6" fill="#fff"/><circle cx="42" cy="31" r="3.6" fill="#fff"/></svg>
    <span>Чат</span>
  </button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#22d3ee"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="23" fill="url(#i2)" stroke="#bae6fd" stroke-width="2.5"/><ellipse cx="32" cy="32" rx="10" ry="23" fill="none" stroke="#e0f2fe" stroke-width="2.2"/><path d="M10 32h44M14 20h36M14 44h36" fill="none" stroke="#e0f2fe" stroke-width="2.2"/></svg>
    <span>Глобал</span>
  </button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#f472b6"/><stop offset="50%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="9" y="13" width="46" height="38" rx="10" fill="url(#i3)" stroke="#fbcfe8" stroke-width="2.5"/><circle cx="22" cy="25" r="5" fill="#fff"/><path d="M14 45l13-13 8 8 7-7 9 12z" fill="#fff" opacity=".95"/></svg>
    <span>Картинки</span>
  </button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a78bfa"/><stop offset="100%" stop-color="#4f46e5"/></linearGradient></defs><circle cx="32" cy="22" r="11" fill="url(#i4)" stroke="#e0e7ff" stroke-width="2.5"/><path d="M11 53c3-13 13-19 21-19s18 6 21 19" fill="url(#i4)" stroke="#e0e7ff" stroke-width="2.5"/></svg>
    <span>Профиль</span>
  </button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#475569"/></linearGradient></defs><circle cx="32" cy="32" r="9" fill="none" stroke="url(#i5)" stroke-width="5.5"/><path d="M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6" stroke="#cbd5e1" stroke-width="4.5" stroke-linecap="round"/></svg>
    <span>Настройки</span>
  </button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#34d399"/><stop offset="100%" stop-color="#059669"/></linearGradient></defs><path d="M32 7l20 8v14c0 14-9 22-20 27-11-5-20-13-20-27V15z" fill="url(#i6)" stroke="#d1fae5" stroke-width="2.5"/><path d="M24 32l6 6 12-12" fill="none" stroke="#fff" stroke-width="4" stroke-linecap="round"/></svg>
    <span>Модер</span>
  </button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')">
    <svg viewBox="0 0 64 64"><defs><linearGradient id="i7" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M9 44L7 19l13 10 12-17 12 17 13-10-2 25z" fill="url(#i7)" stroke="#fef3c7" stroke-width="2.5"/><rect x="11" y="45" width="42" height="8" rx="3" fill="#fbbf24" stroke="#fef3c7" stroke-width="2"/></svg>
    <span>Админка</span>
  </button>
</div>

<div class="overlay" id="shop-modal" onclick="if(event.target===this)closeModal('shop-modal')">
  <div class="sheet">
    <div class="sheet-head"><span>🛒 Магазин Доброго Дона</span><button class="sm" onclick="closeModal('shop-modal')">✕</button></div>
    <div id="shop-modal-body"><div class="muted">Загрузка…</div></div>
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

<div class="overlay" id="topic-view-modal" onclick="if(event.target===this)closeModal('topic-view-modal')">
  <div class="sheet">
    <div class="sheet-head"><span id="tv-title">🧠 Просмотр темы</span><button class="sm" onclick="closeModal('topic-view-modal')">✕</button></div>
    <div id="topic-view-body" style="padding:6px 0"></div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg=window.Telegram&&window.Telegram.WebApp?window.Telegram.WebApp:null;
try{if(tg){tg.ready();tg.expand();}}catch(e){}
const BOT_AVATAR='/api/miniapp/bot_avatar';
let initData='',currentProfile=null,chatPhotoB64=null,chatPhotoMime='image/jpeg';
let adminTab='overview',activeTopicId=null,topicsCache=[],globalTimer=null,globalLastCount=-1;
let typingTimer=null,typingState={el:null,target:'',shown:''},editFileB64=null;

function $(id){return document.getElementById(id)}
function toast(m){const e=$('toast');if(!e)return;e.textContent=m;e.classList.add('show');clearTimeout(window._tt);window._tt=setTimeout(()=>e.classList.remove('show'),2400)}
function esc(s){return String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function closeModal(id){const m=$(id);if(m)m.classList.remove('show')}
function openModal(id){const m=$(id);if(m)m.classList.add('show')}
function scrollBottom(){const c=$('content');if(c)c.scrollTop=c.scrollHeight}

function fmtVipDate(v){
  if(!v)return '';v=String(v).trim();if(!v)return '';
  if(/^\d{2}\.\d{2}\.\d{4}$/.test(v))return v;
  if(/^\d+(\.\d+)?$/.test(v)){const n=Number(v);const d=new Date(n<1e12?n*1000:n);if(!isNaN(d)&&d.getFullYear()>2000)return String(d.getDate()).padStart(2,'0')+'.'+String(d.getMonth()+1).padStart(2,'0')+'.'+d.getFullYear()}
  const d=new Date(v);if(!isNaN(d)&&d.getFullYear()>2000)return String(d.getDate()).padStart(2,'0')+'.'+String(d.getMonth()+1).padStart(2,'0')+'.'+d.getFullYear();
  return v;
}

function mdLite(s){
  let raw=String(s||'').trim().replace(/^\s*#{1,6}\s*/gm,'');
  const lines=raw.split('\n');let out=[],inQ=false;
  for(const line of lines){
    if(/^\s*>\s?/.test(line)){if(!inQ){out.push('<blockquote>');inQ=true}out.push(esc(line.replace(/^\s*>\s?/,'')))}
    else{if(inQ){out.push('</blockquote>');inQ=false}out.push(esc(line))}
  }
  if(inQ)out.push('</blockquote>');
  let t=out.join('\n');
  t=t.replace(/\*\*(.+?)\*\*/g,'<b>$1</b>').replace(/\*(.+?)\*/g,'<i>$1</i>').replace(/`([^`]+)`/g,'<code>$1</code>').replace(/\n/g,'<br>');
  return t;
}

function botAvatarHtml(thinking){
  return '<div class="avatar '+(thinking?'thinking-av':'')+'"><img src="'+BOT_AVATAR+'" class="bot-img" alt=""></div>';
}

async function api(path,body){
  const res=await fetch(path,{
    method:'POST',
    headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData,'X-Init-Data':initData},
    body:JSON.stringify(body||{})
  });
  const rawText=await res.text().catch(()=> '');
  let data=null;
  try{ data=rawText?JSON.parse(rawText):{}; }catch(e){ data=null; }
  if(!res.ok || (data && data.ok===false)){
    let msg='';
    if(data && (data.error||data.message)) msg=String(data.error||data.message);
    else if(rawText){
      try{ const j=JSON.parse(rawText); msg=j.error||j.message||rawText; }catch(e){ msg=rawText; }
    }
    throw new Error(msg||('HTTP '+res.status));
  }
  return data||{};
}

function switchTab(name){
  document.querySelectorAll('.tab-page').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b=>b.classList.remove('active'));
  const page=$('page-'+name);if(page)page.classList.add('active');
  const btn=document.querySelector('.nav-btn[data-tab="'+name+'"]');if(btn)btn.classList.add('active');
  const dock=$('dock'),cb=$('chat-bar'),gb=$('global-bar');
  if(dock)dock.style.display=(name==='chat'||name==='global')?'flex':'none';
  if(cb)cb.style.display=(name==='chat')?'flex':'none';
  if(gb)gb.style.display=(name==='global')?'flex':'none';
  if(globalTimer){clearInterval(globalTimer);globalTimer=null}
  if(name==='chat'){const cl=$('chat-list');loadChatHistory(!!(cl&&cl.querySelector('.msg-row'))).then(scrollBottom)}
  if(name==='global'){loadGlobalChat(true);globalTimer=setInterval(()=>loadGlobalChat(false),4000)}
  if(name==='profile'){loadProfile();loadTopics()}
  if(name==='settings'){renderSettings()}
  if(name==='admin'){loadAdmin()}
  if(name==='mod'){loadMod()}
}

function appendMsg(role,text,meta,imageB64,thinking){
  const list=$('chat-list');const row=document.createElement('div');
  row.className='msg-row '+(role==='user'?'user':'');
  if(role==='bot')row.innerHTML=botAvatarHtml(thinking);
  const div=document.createElement('div');div.className='msg '+role+(thinking?' thinking':'');
  let h=mdLite(text||'');
  if(imageB64)h+='<img src="data:image/jpeg;base64,'+imageB64+'">';
  if(meta)h+='<div class="msg-meta">✨ '+esc(meta)+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML=h;row.appendChild(div);list.appendChild(row);scrollBottom();return div;
}

function setThinking(botDiv,on){
  if(!botDiv)return;
  botDiv.classList.toggle('thinking',!!on);
  const row=botDiv.parentElement;
  if(row){
    const av=row.querySelector('.avatar');
    if(av)av.classList.toggle('thinking-av',!!on);
  }
}

function clearChatUi(){$('chat-list').innerHTML=''}
function quickAsk(t){$('chat-input').value=t;sendChat()}

function onChatPhoto(e){
  const f=e.target.files&&e.target.files[0];if(!f)return;
  const rd=new FileReader();
  rd.onload=()=>{const res=String(rd.result||'');chatPhotoB64=res.split(',')[1]||'';chatPhotoMime=f.type||'image/jpeg';toast('📷 Фото прикреплено')};
  rd.readAsDataURL(f);
}

function startTyping(el,initial){
  stopTyping();
  typingState={el,target:initial||'',shown:''};
  typingTimer=setInterval(()=>{
    const st=typingState;if(!st.el)return;
    if(st.shown.length<st.target.length){
      const rem=st.target.length-st.shown.length;
      const step=rem>140?4:(rem>50?2:1);
      st.shown=st.target.slice(0,st.shown.length+step);
      st.el.innerHTML=mdLite(st.shown)+'<span class="cursor">▍</span>';
      scrollBottom();
    }else{
      st.el.innerHTML=mdLite(st.shown);
    }
  },14);
}
function stopTyping(){if(typingTimer){clearInterval(typingTimer);typingTimer=null}}

async function sendChat(){
  const input=$('chat-input');const text=(input.value||'').trim();
  if(!text&&!chatPhotoB64)return;
  input.value='';const b64=chatPhotoB64;chatPhotoB64=null;stopTyping();
  appendMsg('user',text||'[фото]','',b64);
  const botDiv=appendMsg('bot','','',null,true);
  botDiv.innerHTML='<span class="thinking-wrap">Думаю<span class="think-dots"><i></i><i></i><i></i></span></span>';
  setThinking(botDiv,true);
  try{
    const res=await fetch('/api/miniapp/chat_stream',{
      method:'POST',
      headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData,'X-Init-Data':initData},
      body:JSON.stringify({message:text,image_b64:b64,image_mime:chatPhotoMime})
    });
    if(!res.ok){
      const raw=await res.text().catch(()=> '');
      let msg=raw||('HTTP '+res.status);
      try{ const j=JSON.parse(raw); msg=j.error||j.message||msg; }catch(e){}
      throw new Error(msg);
    }
    if(!res.body)throw new Error('Нет потока ответа');
    const reader=res.body.getReader(),dec=new TextDecoder('utf-8');
    let buf='',full='',meta='',imageOut=null,first=true;
    while(true){
      const {done,value}=await reader.read();if(done)break;
      buf+=dec.decode(value,{stream:true});let idx;
      while((idx=buf.indexOf('\n\n'))!==-1){
        const rawEv=buf.slice(0,idx);buf=buf.slice(idx+2);
        for(const line of rawEv.split('\n')){
          if(!line.startsWith('data:'))continue;
          const js=line.slice(5).trim();if(!js)continue;let ev;try{ev=JSON.parse(js)}catch{continue}
          if(ev.type==='chunk'){
            if(first&&ev.text){first=false;stopTyping();setThinking(botDiv,false);botDiv.innerHTML='';}
            full+=ev.text||'';
            typingState.target=full;
            if(!typingTimer)startTyping(botDiv,full);
          }
          else if(ev.type==='image')imageOut=ev.image_b64;
          else if(ev.type==='done')meta=ev.meta||'';
          else if(ev.type==='error')throw new Error(ev.error||'ошибка');
        }
      }
    }
    stopTyping();setThinking(botDiv,false);typingState.shown=full;
    let h=mdLite(full||'…');
    if(imageOut)h+='<img src="data:image/jpeg;base64,'+imageOut+'">';
    h+='<div class="msg-meta">✨ '+esc(meta||'AI')+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML=h;scrollBottom();try{loadProfile();}catch(e){}
  }catch(e){
    stopTyping();setThinking(botDiv,false);
    let m=String(e.message||'Ошибка');
    if(m.trim().startsWith('{')){ try{const j=JSON.parse(m); if(j.error) m=j.error; else if(j.message) m=j.message;}catch(_){} }
    botDiv.innerHTML='<span class="err-txt">⚠️ '+esc(m)+'</span>';
    scrollBottom();
  }
}

function copyMsg(btn){
  try{
    const box=btn.closest('.msg');
    navigator.clipboard.writeText(box?box.innerText.replace(/\nкопировать$/,''):'');
    toast('Скопировано');
  }catch(e){}
}

async function loadChatHistory(silent){
  try{
    const r=await api('/api/miniapp/history');
    activeTopicId=r.active_topic||null;topicsCache=r.topics||[];
    renderChatTopics(topicsCache,activeTopicId);
    const list=$('chat-list');
    if(!silent){
      list.innerHTML='';const msgs=r.messages||[];
      if(!msgs.length)list.innerHTML='<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      else msgs.forEach(m=>appendMsg(m.role==='user'?'user':'bot',m.content||''));
    }
  }catch(e){}
}

function renderChatTopics(topics,activeId){
  const bar=$('chat-topics');if(!bar)return;
  if(!topics||!topics.length){bar.innerHTML='';return}
  bar.innerHTML=topics.slice(0,12).map(t=>'<div class="chip '+(t.id===activeId?'active':'')+'" onclick="switchTopicFromChat(\''+esc(t.id)+'\')">'+(t.active?'🟢 ':'🧠 ')+esc((t.title||'Тема').slice(0,24))+'</div>').join('')+'<div class="chip" onclick="newTopic()">➕ Новая</div>';
}

async function switchTopicFromChat(tid){
  try{await api('/api/miniapp/topic_switch',{tid});await loadChatHistory();toast('🧠 Тема загружена')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function newTopic(){
  try{await api('/api/miniapp/topic_new');await loadChatHistory();toast('🆕 Новая тема')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function clearActiveTopic(){
  try{await api('/api/miniapp/clear_topic');toast('🧹 Тема очищена');loadChatHistory(true)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function loadTopics(){
  const root=$('topics-root');root.innerHTML='⏳…';
  try{
    const r=await api('/api/miniapp/topics');const items=r.topics||[];
    if(!items.length){root.innerHTML='<div class="muted">Тем пока нет.</div>';return}
    root.innerHTML=items.map(t=>'<div class="list-item"><b>'+(t.active?'🟢 ':'🧠 ')+esc(t.title)+'</b> · '+t.count+' сообщ.<div class="row-btns"><button class="ok sm" onclick="openTopicAndChat(\''+esc(t.id)+'\')">Открыть</button><button class="danger sm" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>').join('');
  }catch(e){root.innerHTML='<div class="err-txt">'+esc(e.message)+'</div>'}
}
async function openTopicAndChat(tid){
  try{await api('/api/miniapp/topic_switch',{tid});switchTab('chat');await loadChatHistory();toast('🧠 Загружено')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function topicDel(tid){
  try{await api('/api/miniapp/topic_del',{tid});toast('Удалено');loadTopics();loadChatHistory(true)}
  catch(e){toast('Ошибка: '+e.message)}
}
function openTopicsModal(){renderTopicsModal();openModal('topics-modal');loadTopics().then(renderTopicsModal)}
function renderTopicsModal(){
  const box=$('topics-modal-list');if(!box)return;
  if(!topicsCache.length){box.innerHTML='<div class="muted" style="text-align:center">Тем нет</div>';return}
  box.innerHTML=topicsCache.map(t=>'<div class="list-item"><b>'+(t.active?'🟢 ':'🧠 ')+esc(t.title)+'</b><div class="row-btns"><button class="xs" onclick="switchTopicFromChat(\''+esc(t.id)+'\');closeModal(\'topics-modal\')">Открыть</button><button class="xs danger" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>').join('');
}
async function createTopicModal(){
  const inp=$('new-topic-title');const title=(inp.value||'').trim()||'Новая тема';inp.value='';
  try{await api('/api/miniapp/topic_new',{title});toast('🆕 Создана');await loadTopics();await loadChatHistory(true);renderTopicsModal()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function loadGlobalChat(force){
  const list=$('global-list');if(!list)return;
  try{
    const r=await api('/api/miniapp/global_chat',{action:'list'});const msgs=r.messages||[];
    if(!force&&msgs.length===globalLastCount)return;
    globalLastCount=msgs.length;
    if(typeof r.online==='number'){const op=$('online-count');if(op)op.textContent=r.online}
    const myUid=currentProfile?currentProfile.uid:0;
    if(!msgs.length){list.innerHTML='<div class="card muted" style="text-align:center">Пока никто ничего не написал.</div>';return}
    const canMod=currentProfile&&(currentProfile.is_admin||currentProfile.is_mod);
    list.innerHTML=msgs.map(m=>{
      const isMe=m.uid===myUid;
      const ts=new Date((m.ts||0)*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
      const badges=(m.badges||[]).map(b=>'<span class="badge '+esc(b.cls||'free')+'">'+esc(b.text)+'</span>').join('');
      const lvl='<span class="badge lvl">Lv.'+(m.level||1)+' · '+esc(m.rank||'')+'</span>';
      let mb='';
      if(canMod&&!isMe){
        mb='<div class="g-mod">'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'unmute\',0)">🔊 Размут</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'ban\',0)">🚫 Бан/Разбан</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'del_msg\',0)">🗑 Удалить</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'wipe\',0)">🧹 Очистить всё</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'vip\',7)">💎 +7 VIP</button>'+
        '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'req\',10)">⚡ +10</button></div>';
      }
      return '<div class="g-msg '+(isMe?'me':'')+'"><div class="g-head"><div class="g-name">'+esc(m.name||('ID '+m.uid))+' '+lvl+' '+badges+'</div><div class="g-time">'+ts+'</div></div><div class="g-text">'+esc(m.text||'')+'</div>'+mb+'</div>';
    }).join('');
  }catch(e){if(force)list.innerHTML='<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'}
}

async function sendGlobalChat(){
  const inp=$('global-input');const text=(inp.value||'').trim();if(!text)return;inp.value='';
  try{await api('/api/miniapp/global_chat',{action:'send',text});await loadGlobalChat(true)}
  catch(e){toast('Ошибка: '+e.message)}
}
async function chatMod(uid,action,value){
  if((action==='ban'||action==='wipe')&&!confirm('Подтвердить?'))return;
  try{const r=await api('/api/miniapp/chat_mod',{uid,action,value});toast('✅ '+(r.message||'Готово'));await loadGlobalChat(true)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function genPicture(){
  const prompt=($('pic-prompt').value||'').trim();if(!prompt)return toast('Напиши промпт');
  const st=$('pic-status'),out=$('pic-result');st.textContent='🎨 Рисую…';out.innerHTML='';
  try{
    const r=await api('/api/miniapp/generate_image',{prompt});
    st.textContent='✨ '+(r.provider||'AI')+' · ⏱ '+Number(r.elapsed||0).toFixed(1)+'с';
    out.innerHTML='<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  }catch(e){st.textContent='';out.innerHTML='<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'}
}
function onEditFile(e){
  const f=e.target.files&&e.target.files[0];if(!f)return;
  const rd=new FileReader();
  rd.onload=()=>{editFileB64=String(rd.result||'').split(',')[1]||'';toast('🖼 Фото выбрано')};
  rd.readAsDataURL(f);
}
async function editPhoto(){
  if(!editFileB64)return toast('Выбери фото');
  const ins=($('edit-instruction').value||'').trim();if(!ins)return toast('Напиши, что изменить');
  const st=$('edit-status'),out=$('edit-result');st.textContent='🪄 Колдую…';out.innerHTML='';
  try{
    const r=await api('/api/miniapp/edit_photo',{image_b64:editFileB64,instruction:ins});
    st.textContent='✨ '+(r.provider||'AI')+' · ⏱ '+Number(r.elapsed||0).toFixed(1)+'с';
    out.innerHTML='<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  }catch(e){st.textContent='';out.innerHTML='<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'}
}
async function loadMyImages(){
  const root=$('my-images');root.innerHTML='⏳…';
  try{const r=await api('/api/miniapp/my_images');const items=r.images||[];root.innerHTML=items.length?items.map(p=>'<div class="list-item">🖼 '+esc(p)+'</div>').join(''):'<div class="muted">Ты ещё ничего не генерировал</div>'}
  catch(e){root.innerHTML='<div class="err-txt">'+esc(e.message)+'</div>'}
}

function renderProfile(p){
  const root=$('profile-root');const initial=(p.name||'Д').charAt(0).toUpperCase();
  const badgesHtml=(p.badges||[]).map(b=>'<span class="badge '+esc(b.cls||'free')+'">'+esc(b.text)+'</span>').join('');
  const coins=p.coins||p.balance||0;
  const vipBlock = p.vip
    ? '<div class="card" style="padding:11px 14px;display:flex;align-items:center;justify-content:space-between;border-color:rgba(251,191,36,.55);background:linear-gradient(135deg,rgba(251,191,36,.18),rgba(245,158,11,.08))"><div style="font-weight:900;color:#fde68a;font-size:13px">💎 VIP подписка</div><div style="font-weight:900;color:#fde68a;font-size:13px">'+(fmtVipDate(p.premium_until)?'до '+esc(fmtVipDate(p.premium_until)):'активна')+'</div></div>'
    : '';
  root.innerHTML=
  '<div class="card flex" style="align-items:center;gap:12px">'+
    '<div style="width:54px;height:54px;border-radius:50%;background:linear-gradient(135deg,#7c3aed,#38bdf8);display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:900;flex:0 0 54px;box-shadow:0 0 18px rgba(139,92,246,.5)">'+esc(initial)+'</div>'+
    '<div style="flex:1;min-width:0"><div style="font-weight:900;font-size:16px">'+esc(p.name)+'</div><div class="muted">'+(p.username?'@'+esc(p.username):'ID '+p.uid)+'</div><div style="margin-top:4px">'+badgesHtml+'</div></div>'+
  '</div>'+ vipBlock +
  '<div class="card"><div class="card-title">🛒 Магазин и баланс</div>'+
    '<div class="balance-card"><div><div class="muted">💰 Монет на балансе</div><div class="balance-val">'+coins+' 🪙</div></div><div style="text-align:right"><div class="muted">VIP пропуск и запросы</div><button class="primary sm" style="margin-top:4px" onclick="openShopModal()">🛒 Магазин</button></div></div>'+
    (p.spin_available===false?'<button class="profile-shop-btn" disabled style="opacity:.55;width:100%;margin-top:8px;padding:13px 16px;font-size:14px;border-radius:16px">🎰 Уже крутили сегодня</button>':'<button class="primary roulette-btn profile-shop-btn" onclick="spinWheel()">🎰 Крутить рулетку (+запросы и монеты)</button>')+
  '</div>'+
  '<div class="card" style="display:flex;justify-content:space-between;align-items:center;padding:12px 14px"><span class="muted">👥 Сейчас в приложении</span><b id="profile-online">'+(p.online||0)+'</b></div>'+
  '<div class="card"><div class="card-title">Ранг и XP</div><div style="font-size:19px;font-weight:900">'+esc(p.rank)+'</div><div class="bar-wrap"><div class="bar-fill" style="width:'+p.xp_pct+'%"></div></div><div class="row"><span>Ур. '+p.level+' · '+p.xp_prog+'/'+p.xp_need+' XP</span><span>до '+(p.level+1)+': '+p.xp_next+' XP</span></div></div>'+
  '<div class="card"><div class="card-title">Активность</div><div class="grid2">'+
    '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">'+p.requests_total+'</div><div class="stat-sub">дн: '+p.requests_daily+' · доп: '+p.requests_extra+'</div></div>'+
    '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+p.used_today+'/'+p.limit_val+'</div><div class="stat-sub">запросов</div></div>'+
    '<div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">'+p.streak+' 🔥</div><div class="stat-sub">дней подряд</div></div>'+
    '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+p.referrals+' 👥</div><div class="stat-sub">+'+(p.referrals*5)+'/день</div></div>'+
    '<div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">'+p.achievements+'/6 🎖</div><div class="stat-sub">открыто</div></div>'+
    '<div class="stat"><div class="stat-label">Темы</div><div class="stat-val">'+(p.topics_count||0)+' 🧠</div><div class="stat-sub">чатов</div></div>'+
  '</div></div>'+
  '<div class="card"><div class="card-title">🎟 Промокод</div><input id="promo-code" placeholder="Введи промокод"><button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button><div id="promo-res" class="muted" style="margin-top:6px"></div></div>'+
  '<div class="card"><div class="card-title">🔗 Реф-ссылка</div><div class="muted" style="word-break:break-all">'+esc(p.ref_link)+'</div><button class="sm" style="width:100%;margin-top:8px" onclick="copyRef()">Копировать</button></div>';
}

function copyRef(){
  if(currentProfile&&currentProfile.ref_link){
    navigator.clipboard.writeText(currentProfile.ref_link);
    toast('Скопировано');
  }
}

async function loadProfile(){
  try{
    const r=await api('/api/miniapp/profile');
    currentProfile=r.profile;
    renderProfile(r.profile);
    const pill=$('status-pill');
    if(pill){const mb=(r.profile.badges||[])[0];pill.textContent=mb?mb.text:'🎫 Участник';pill.className='pill '+(r.profile.is_admin?'owner':(r.profile.is_mod?'mod':(r.profile.vip?'vip':'')))}
    const adm=$('nav-admin'),mod=$('nav-mod');
    if(adm)adm.style.display=r.profile.is_admin?'flex':'none';
    if(mod)mod.style.display=r.profile.is_mod?'flex':'none';
    const op=$('online-count');if(op&&typeof r.profile.online==='number')op.textContent=r.profile.online;
  }catch(e){
    const pill=$('status-pill');if(pill)pill.textContent='ошибка';
    $('profile-root').innerHTML='<div class="card err-txt">Не удалось: '+esc(e.message)+'</div>';
  }
}

async function spinWheel(){
  try{
    const r=await api('/api/miniapp/spin',{});
    if(r.bonus===-1||r.bonus<0) toast(r.message||'Сегодня уже крутил!');
    else toast(r.message||('🎉 +'+r.bonus+' запросов!'));
    await loadProfile();
  }catch(e){
    toast('Ошибка: '+e.message);
    try{await loadProfile();}catch(_){}
  }
}

function openShopModal(){
  openModal('shop-modal');
  loadShopModal();
}

async function loadShopModal(){
  const root=$('shop-modal-body');
  root.innerHTML='<div class="muted">Загрузка магазина…</div>';
  try{
    const r=await api('/api/miniapp/shop',{action:'list'});
    const items=r.items||[];
    const bal=r.balance||r.coins||0;
    const vipHtml=r.vip?'<span class="badge vip">💎 VIP активен'+(r.premium_until?' до '+esc(fmtVipDate(r.premium_until)):'')+'</span>':'<span class="badge free">🎫 Без VIP</span>';
    let h='<div class="balance-card"><div><div class="muted">💰 Твой баланс</div><div class="balance-val">'+bal+' 🪙</div></div>'+vipHtml+'</div>';
    h+='<div class="muted" style="margin-bottom:10px">Покупай VIP-пропуск и пакеты запросов. Монеты выпадают в рулетке, за рефералов и выдаются админом.</div>';
    h+='<div class="shop-grid">';
    items.forEach(it=>{
      const can=bal>=it.price;
      const btnCls=can?'primary buy-btn':'buy-btn';
      const btnAttr=can?'':'disabled style="opacity:.5"';
      h+='<div class="shop-card">'+
        '<div class="shop-badge">'+esc(it.badge||'')+'</div>'+
        '<div style="font-size:22px">'+esc(it.icon||'💎')+'</div>'+
        '<div class="shop-title">'+esc(it.title)+'</div>'+
        '<div class="shop-desc">'+esc(it.desc)+'</div>'+
        '<div class="shop-price">'+it.price+' 🪙</div>'+
        '<button class="'+btnCls+'" style="width:100%;margin-top:4px" '+btnAttr+' onclick="buyShopItem(\''+esc(it.id)+'\')">'+(can?'Купить':'Не хватает')+'</button>'+
      '</div>';
    });
    h+='</div>';
    root.innerHTML=h;
  }catch(e){root.innerHTML='<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'}
}

async function buyShopItem(id){
  try{
    const r=await api('/api/miniapp/shop',{action:'buy',item_id:id});
    toast('✅ '+(r.message||'Куплено!'));
    await loadProfile();
    await loadShopModal();
  }catch(e){toast('Ошибка: '+e.message)}
}

async function applyPromo(){
  const code=($('promo-code').value||'').trim().toUpperCase();if(!code)return toast('Введи код');
  const res=$('promo-res');res.textContent='⏳…';
  try{const r=await api('/api/miniapp/promo',{code});res.innerHTML='<span class="ok-txt">✅ '+esc(r.message||'Активирован')+'</span>';toast('✅ Промокод активирован');loadProfile()}
  catch(e){res.innerHTML='<span class="err-txt">'+esc(e.message)+'</span>'}
}

function renderSettings(){
  const p=currentProfile,root=$('settings-root');if(!p){root.innerHTML='<div class="card muted">Загрузка…</div>';return}
  root.innerHTML=
  '<div class="card"><div class="card-title">Стиль общения</div><div class="flex"><button class="'+(p.style==='toxic'?'primary':'')+'" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button><button class="'+(p.style==='neutral'?'primary':'')+'" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button></div></div>'+
  '<div class="card"><div class="card-title">Мат</div><div class="flex"><button class="'+(p.mat?'primary':'')+'" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button><button class="'+(!p.mat?'primary':'')+'" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button></div></div>'+
  '<div class="card"><div class="card-title">Длина ответов</div><div class="flex"><button class="'+(p.length==='short'?'primary':'')+'" onclick="setOpt(\'len\',\'short\')">Коротко</button><button class="'+(p.length==='long'?'primary':'')+'" onclick="setOpt(\'len\',\'long\')">Подробно</button></div></div>'+
  '<div class="card"><div class="card-title">Голосовые ответы</div><button class="'+(p.voice_reply?'primary':'')+'" style="width:100%" onclick="toggleVoice()">'+(p.voice_reply?'🔊 Включены':'🔇 Выключены')+'</button></div>'+
  '<div class="card"><div class="card-title">VIP-режим (Эксперт)</div>'+(p.vip?('<button class="'+(p.vip_mode?'primary':'')+'" style="width:100%" onclick="toggleVipMode()">'+(p.vip_mode?'🎩 Включён':'🎩 Выключен')+'</button>'):('<button style="width:100%;opacity:.5" disabled>🔒 Только для VIP</button>'))+'<div class="muted" style="margin-top:6px">Доступно только при активном VIP</div></div>'+
  '<div class="card"><div class="card-title">Текущая тема</div><button class="danger" style="width:100%" onclick="clearActiveTopic()">🧹 Очистить текущую тему</button></div>';
}
async function setOpt(key,val){
  try{await api('/api/miniapp/settings',{key,value:val});await loadProfile();renderSettings();toast('Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function toggleVoice(){
  try{const r=await api('/api/miniapp/toggle_voice');await loadProfile();renderSettings();toast(r.voice_reply?'🔊 Голос включён':'🔇 Выключен')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function toggleVipMode(){
  try{await api('/api/miniapp/toggle_vipmode');await loadProfile();renderSettings();toast('Режим переключён')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function loadMod(){
  const root=$('mod-root');root.innerHTML='<div class="card muted">Загрузка…</div>';
  try{
    const r=await api('/api/miniapp/mod/moderation');
    const banned=(r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||'—')+'</div>').join('')||'<div class="muted">никого</div>';
    const muted=(r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||'—')+'</div>').join('')||'<div class="muted">никого</div>';
    const reports=(r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||'')+'</div>').join('')||'<div class="muted">жалоб нет</div>';
    root.innerHTML='<div class="admin-hero"><div style="font-size:18px;font-weight:900">🛡 Панель модератора</div><div class="muted" style="margin-top:4px">Управление жалобами, мутами и банами</div></div>'+
    '<div class="card"><div class="card-title">🔎 Найти пользователя</div><input id="mod-user-q" placeholder="ID или @username"><button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button><div id="mod-user-res" style="margin-top:8px"></div></div>'+
    '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>'+
    '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
    '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>';
  }catch(e){root.innerHTML='<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'}
}
async function modFindUser(){
  const q=($('mod-user-q').value||'').trim();const out=$('mod-user-res');out.innerHTML='⏳…';
  try{
    const r=await api('/api/miniapp/mod/user',{query:q});const u=r.user;if(!u){out.innerHTML='<div class="err-txt">Не найден</div>';return}
    out.innerHTML='<div class="list-item"><b>'+esc(u.name||('ID '+u.uid))+'</b> · <code>'+u.uid+'</code><div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?'да':'нет')+' · бан: '+(u.banned?'да':'нет')+' · мут: '+(u.muted?'да':'нет')+'</div><div class="row-btns"><button class="sm" onclick="modUserAction('+u.uid+',\'mute\',60)">Мут 60м</button><button class="sm" onclick="modUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button><button class="danger sm" onclick="modUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button></div></div>';
  }catch(e){out.innerHTML='<div class="err-txt">'+esc(e.message)+'</div>'}
}
async function modUserAction(uid,action,value){
  try{const r=await api('/api/miniapp/mod/user_action',{uid,action,value});toast('✅ '+(r.message||'Готово'));modFindUser();loadMod()}
  catch(e){toast('Ошибка: '+e.message)}
}

const ADMIN_TABS=[
  ['overview','📊','Обзор'],['tokens','⚡','Токены'],['toprefs','🔗','Топ рефов'],
  ['users','👥','Юзеры'],['promos','🎟','Промокоды'],['broadcast','📢','Рассылка'],
  ['moderation','🛡','Модерация'],['roles','👮','Роли'],['ai','🧠','AI'],
  ['diag','🧪','Диагностика'],['backups','💾','Бэкапы'],['stopwords','🚫','Стоп-слова'],
  ['economy','💰','Экономика'],['content','🎨','Контент'],['reports','📈','Отчёты'],['logs','📋','Логи']
];
function admSection(name){adminTab=name;loadAdmin()}
async function loadAdmin(){
  const root=$('admin-root');
  const tabsHtml='<div class="admin-scroll">'+ADMIN_TABS.map(t=>'<div class="admin-tab '+(adminTab===t[0]?'active':'')+'" onclick="admSection(\''+t[0]+'\')">'+t[1]+' '+t[2]+'</div>').join('')+'</div>';
  root.innerHTML='<div class="admin-hero"><div style="display:flex;align-items:center;justify-content:space-between;gap:10px"><div><div style="font-size:19px;font-weight:900">👑 Центр управления</div><div class="muted" style="margin-top:3px">Полный контроль над ботом и Mini App</div></div><div style="font-size:32px">👑</div></div></div>'+tabsHtml+'<div id="admin-body"><div class="card muted">Загрузка…</div></div>';
  const body=$('admin-body');
  try{
    if(adminTab==='overview')await renderAdminOverview(body);
    else if(adminTab==='tokens')await renderAdminTokens(body);
    else if(adminTab==='toprefs')await renderAdminTopRefs(body);
    else if(adminTab==='users')await renderAdminUsers(body);
    else if(adminTab==='promos')await renderAdminPromos(body);
    else if(adminTab==='broadcast')renderAdminBroadcast(body);
    else if(adminTab==='moderation')await renderAdminModeration(body);
    else if(adminTab==='roles')await renderAdminRoles(body);
    else if(adminTab==='ai')await renderAdminAI(body);
    else if(adminTab==='diag')renderAdminDiag(body);
    else if(adminTab==='backups')await renderAdminBackups(body);
    else if(adminTab==='stopwords')await renderAdminStopwords(body);
    else if(adminTab==='economy')await renderAdminEconomy(body);
    else if(adminTab==='content')await renderAdminContent(body);
    else if(adminTab==='reports')await renderAdminReports(body);
    else if(adminTab==='logs')await renderAdminLogs(body);
  }catch(e){body.innerHTML='<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'}
}

async function renderAdminOverview(body){
  const r=await api('/api/miniapp/admin/overview');const s=r.stats||{};const tok=r.tokens||{};
  const providers=(s.providers||[]).map(p=>'<div class="token-card" style="margin-bottom:8px"><div style="display:flex;justify-content:space-between"><b>'+esc(p.name)+'</b><span>'+(p.available?'🟢':'🟡')+'</span></div><div class="muted" style="margin-top:4px">OK: '+p.ok+' · ERR: '+p.err+' · ср. '+(p.avg_ms?(p.avg_ms/1000).toFixed(2)+'с':'—')+'</div><div class="muted">вход: '+(p.tokens_in||0)+' · выход: '+(p.tokens_out||0)+' · сегодня: '+(p.day_calls||0)+'</div></div>').join('');
  const refs=(r.top_referrals||[]).map((u,i)=>'<div class="ref-card"><div class="ref-rank '+(i===0?'top1':i===1?'top2':i===2?'top3':'')+'">#'+(i+1)+'</div><div style="flex:1;min-width:0"><div style="font-weight:800">'+esc(u.name||('ID '+u.uid))+(u.vip?' 💎':'')+'</div><div class="muted">'+(u.username?'@'+esc(u.username):'ID '+u.uid)+' · Ур.'+(u.level||1)+'</div></div><div style="text-align:right"><div style="font-weight:900;color:#7dd3fc">'+(u.referrals||0)+' 👥</div><div class="muted">рефов</div></div></div>').join('')||'<div class="muted">рефералов пока нет</div>';
  body.innerHTML=
    '<div class="card"><div class="card-title">📊 Основные метрики</div><div class="grid3">'+
    '<div class="stat"><div class="stat-label">👥 Юзеров</div><div class="stat-val">'+r.users_total+'</div></div>'+
    '<div class="stat"><div class="stat-label">💎 VIP</div><div class="stat-val">'+r.vip_active+'</div></div>'+
    '<div class="stat"><div class="stat-label">⚡ Сегодня</div><div class="stat-val">'+r.active_today+'</div></div>'+
    '<div class="stat"><div class="stat-label">📨 Запросов</div><div class="stat-val">'+r.requests_today+'</div></div>'+
    '<div class="stat"><div class="stat-label">🔗 Рефералы</div><div class="stat-val">'+r.total_referrals+'</div></div>'+
    '<div class="stat"><div class="stat-label">🛡 Модеры</div><div class="stat-val">'+r.mods+'</div></div>'+
    '<div class="stat"><div class="stat-label">🚫 Бан</div><div class="stat-val">'+r.banned+'</div></div>'+
    '<div class="stat"><div class="stat-label">🔇 Мут</div><div class="stat-val">'+r.muted+'</div></div>'+
    '<div class="stat"><div class="stat-label">🧠 Токены</div><div class="stat-val">'+(tok.total||0)+'</div></div></div></div>'+
    '<div class="card"><div class="card-title">⚡ Расход токенов</div><div class="token-grid">'+
    '<div class="token-card"><div class="stat-label">Всего</div><div class="token-val">'+(tok.total||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Вход</div><div class="token-val">'+(tok.in||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Выход</div><div class="token-val">'+(tok.out||0)+'</div></div></div>'+
    (providers||'<div class="muted">нет данных провайдеров</div>')+'</div>'+
    '<div class="card"><div class="card-title">🔗 Топ рефералов</div>'+refs+'</div>'+
    '<div class="card"><div class="card-title">⚙️ Лимит по умолчанию</div><div class="muted">Сейчас: <b>'+r.default_limit+'</b></div><input id="adm-limit" type="number" value="'+r.default_limit+'" style="margin-top:8px"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button></div>';
}

async function renderAdminTokens(body){
  const r=await api('/api/miniapp/admin/tokens');const t=r.tokens||{};const ps=r.providers||[];
  const cards=ps.map(p=>'<div class="token-card" style="margin-bottom:8px"><div style="display:flex;justify-content:space-between"><b>'+esc(p.name)+'</b><span>'+(p.available?'🟢':'🟡')+'</span></div><div class="token-grid" style="margin:8px 0 0"><div><div class="stat-label">Вход</div><div class="token-val">'+(p.tokens_in||0)+'</div></div><div><div class="stat-label">Выход</div><div class="token-val">'+(p.tokens_out||0)+'</div></div><div><div class="stat-label">Сегодня</div><div class="token-val">'+(p.day_calls||0)+'</div></div></div><div class="muted" style="margin-top:6px">OK: '+(p.ok||0)+' · ERR: '+(p.err||0)+' · ср. '+(p.avg_ms?(p.avg_ms/1000).toFixed(2)+'с':'—')+'</div></div>').join('')||'<div class="muted">Нет данных</div>';
  body.innerHTML='<div class="card"><div class="card-title">⚡ Расход токенов</div><div class="token-grid">'+
    '<div class="token-card"><div class="stat-label">Всего</div><div class="token-val">'+(t.total||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Вход</div><div class="token-val">'+(t.in||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Выход</div><div class="token-val">'+(t.out||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Сегодня вход</div><div class="token-val">'+(t.day_in||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Сегодня выход</div><div class="token-val">'+(t.day_out||0)+'</div></div>'+
    '<div class="token-card"><div class="stat-label">Вызовов сегодня</div><div class="token-val">'+(t.day_calls||0)+'</div></div></div></div>'+
    '<div class="card"><div class="card-title">📡 По провайдерам</div>'+cards+'</div>';
}

async function renderAdminTopRefs(body){
  const r=await api('/api/miniapp/admin/top_refs');const list=r.top||[];
  const max=Math.max(1,...list.map(x=>x.referrals||0));
  const cards=list.map((u,i)=>{
    const pct=Math.round((u.referrals||0)/max*100);
    return '<div class="ref-card" onclick="openUserCard('+u.uid+')" style="cursor:pointer"><div class="ref-rank '+(i===0?'top1':i===1?'top2':i===2?'top3':'')+'">#'+(i+1)+'</div><div style="flex:1;min-width:0"><div style="font-weight:800">'+esc(u.name||('ID '+u.uid))+(u.vip?' 💎':'')+'</div><div class="muted">'+(u.username?'@'+esc(u.username):'ID '+u.uid)+' · Ур.'+(u.level||1)+' '+esc(u.rank||'')+'</div><div class="bar-wrap" style="margin:6px 0 0;height:6px"><div class="bar-fill" style="width:'+pct+'%"></div></div></div><div style="text-align:right"><div style="font-weight:900;color:#7dd3fc;font-size:16px">'+(u.referrals||0)+'</div><div class="muted">рефов</div></div></div>';
  }).join('')||'<div class="muted">Рефералов пока нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">🔗 Топ рефералов</div><div class="muted" style="margin-bottom:8px">Всего пользователей: '+(r.total_users||0)+'</div>'+cards+'</div>';
}

async function admSaveLimit(){
  const v=parseInt($('adm-limit').value||'10',10);
  try{await api('/api/miniapp/admin/ai_set_limit',{value:v});toast('✅ Лимит сохранён')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function renderAdminUsers(body){body.innerHTML='<div class="card"><div class="card-title">👥 Поиск пользователя</div><input id="adm-user-q" placeholder="ID или @username"><button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button><div id="adm-user-res" style="margin-top:8px"></div></div>'}
async function admFindUser(){
  const q=($('adm-user-q').value||'').trim();const out=$('adm-user-res');out.innerHTML='⏳…';
  try{
    const r=await api('/api/miniapp/admin/user',{query:q});const u=r.user;if(!u){out.innerHTML='<div class="err-txt">Не найден</div>';return}
    out.innerHTML='<div class="list-item"><b>'+esc(u.name||('ID '+u.uid))+'</b> · <code>'+u.uid+'</code><div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?'да':'нет')+' · бан: '+(u.banned?'да':'нет')+' · мут: '+(u.muted?'да':'нет')+' · тем: '+(u.topics||0)+' · реф: '+(u.referrals||0)+'</div><div class="row-btns">'+
    '<button class="ok sm" onclick="admUserAction('+u.uid+',\'vip\',7)">💎 +7 VIP</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'delvip\',0)">-VIP</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'req\',10)">⚡ +10</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'coins_add\',50)">🪙 +50</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'coins_take\',50)">🪙 -50</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'resetxp\',0)">Сброс XP</button>'+
    '<button class="sm" onclick="admUserAction('+u.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
    '<button class="danger sm" onclick="admUserAction('+u.uid+',\'ban\',0)">🚫 Бан/Разбан</button>'+
    '<button class="danger sm" onclick="admUserAction('+u.uid+',\'del\',0)">Удалить</button>'+
    '<button class="primary sm" onclick="openUserCard('+u.uid+')">Карточка</button></div></div>';
  }catch(e){out.innerHTML='<div class="err-txt">'+esc(e.message)+'</div>'}
}
async function admUserAction(uid,action,value){
  try{const r=await api('/api/miniapp/admin/user_action',{uid,action,value});toast('✅ '+(r.message||'Готово'));admFindUser()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminPromos(body){
  const r=await api('/api/miniapp/admin/promos');const promos=r.promos||[];
  const listHtml=promos.length?promos.map(p=>'<div class="list-item"><b>'+esc(p.code)+'</b> — '+(p.type==='vip'?'💎 VIP':'⚡ Запросы')+' '+p.value+' (осталось '+p.uses_left+'/'+p.total_uses+')<div class="row-btns"><button class="danger sm" onclick="admPromoDel(\''+esc(p.code)+'\')">Удалить</button></div></div>').join(''):'<div class="muted">Промокодов нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">🎟 Промокоды</div>'+listHtml+'</div><div class="card"><div class="card-title">➕ Создать</div><input id="adm-promo-code" placeholder="CODE (латиницей)" style="margin-bottom:6px"><div class="flex" style="margin-bottom:6px"><select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select><input id="adm-promo-value" type="number" placeholder="Значение" value="7"></div><div class="flex"><input id="adm-promo-uses" type="number" placeholder="Использований" value="10"><input id="adm-promo-channel" placeholder="@channel (опц.)"></div><button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button></div>';
}
async function admPromoAdd(){
  const code=($('adm-promo-code').value||'').trim().toUpperCase();const type=$('adm-promo-type').value;
  const value=parseInt($('adm-promo-value').value||'0',10),uses=parseInt($('adm-promo-uses').value||'0',10),channel=($('adm-promo-channel').value||'').trim()||null;
  if(!code||!value||!uses)return toast('Заполни поля');
  try{await api('/api/miniapp/admin/promo_add',{code,type,value,uses,channel});toast('✅ Создан');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admPromoDel(code){
  if(!confirm('Удалить промокод '+code+'?'))return;
  try{await api('/api/miniapp/admin/promo_del',{code});toast('Удалён');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

function renderAdminBroadcast(body){body.innerHTML='<div class="card"><div class="card-title">📢 Рассылка</div><textarea id="adm-bc-text" placeholder="Текст рассылки (HTML можно)"></textarea><div class="grid2" style="margin-top:8px"><button onclick="admBroadcast(\'all\')">Всем</button><button onclick="admBroadcast(\'vip\')">VIP</button><button onclick="admBroadcast(\'active\')">Активные сегодня</button><button onclick="admBroadcast(\'sleep\')">Спящие</button></div><div id="adm-bc-res" class="muted" style="margin-top:8px"></div></div>'}
async function admBroadcast(seg){
  const text=($('adm-bc-text').value||'').trim();if(!text)return toast('Напиши текст');
  const out=$('adm-bc-res');out.textContent='⏳ отправляю…';
  try{const r=await api('/api/miniapp/admin/broadcast',{text,seg});out.textContent='✅ Отправлено: '+r.sent+' из '+r.total}
  catch(e){out.textContent='Ошибка: '+e.message}
}

async function renderAdminModeration(body){
  const r=await api('/api/miniapp/admin/moderation');
  const banned=(r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||'—')+'</div>').join('')||'<div class="muted">никого</div>';
  const muted=(r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||'—')+'</div>').join('')||'<div class="muted">никого</div>';
  const reports=(r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||'')+'</div>').join('')||'<div class="muted">жалоб нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div><div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div><div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>';
}

async function renderAdminRoles(body){
  const r=await api('/api/miniapp/admin/mods');
  const mods=(r.mods||[]).map(uid=>'<div class="list-item"><code>'+uid+'</code><div class="row-btns"><button class="danger sm" onclick="admModDel('+uid+')">Убрать</button></div></div>').join('')||'<div class="muted">модеров нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">👮 Модераторы</div>'+mods+'</div><div class="card"><div class="card-title">➕ Добавить</div><input id="adm-mod-id" type="number" placeholder="ID пользователя"><button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button></div>';
}
async function admModAdd(){
  const uid=parseInt($('adm-mod-id').value||'0',10);if(!uid)return toast('Введи ID');
  try{await api('/api/miniapp/admin/mod_add',{uid});toast('✅ Добавлен');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admModDel(uid){
  try{await api('/api/miniapp/admin/mod_del',{uid});toast('Убран');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminAI(body){
  const r=await api('/api/miniapp/admin/ai_settings');
  body.innerHTML='<div class="card"><div class="card-title">🧠 Модель</div><div class="muted">Текущая: <code>'+esc(r.model||'—')+'</code></div><input id="adm-model" placeholder="gemini-3.5-flash-lite" value="'+esc(r.model||'')+'" style="margin-top:8px"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить модель</button></div>'+
  '<div class="card"><div class="card-title">📊 Дневной лимит</div><input id="adm-ai-limit" type="number" value="'+r.limit+'"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit2()">Сохранить лимит</button></div>'+
  '<div class="card"><div class="card-title">📝 Системный промпт</div><div class="prompt-box">'+esc(r.prompt||'(по умолчанию)')+'</div><textarea id="adm-prompt" placeholder="Новый системный промпт…"></textarea><div class="flex" style="margin-top:8px"><button class="primary" onclick="admSavePrompt()">Сохранить</button><button class="danger" onclick="admResetPrompt()">Сбросить</button></div></div>';
}
async function admSaveModel(){
  const m=($('adm-model').value||'').trim();
  try{await api('/api/miniapp/admin/ai_set_model',{model:m});toast('✅ Модель сохранена')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admSaveLimit2(){
  const v=parseInt($('adm-ai-limit').value||'10',10);
  try{await api('/api/miniapp/admin/ai_set_limit',{value:v});toast('✅ Лимит сохранён')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admSavePrompt(){
  const t=($('adm-prompt').value||'').trim();if(!t)return toast('Пусто');
  try{await api('/api/miniapp/admin/ai_set_prompt',{text:t});toast('✅ Промпт сохранён');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admResetPrompt(){
  try{await api('/api/miniapp/admin/ai_reset_prompt');toast('Промпт сброшен');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

function renderAdminDiag(body){body.innerHTML='<div class="card"><div class="card-title">🧪 Тесты</div><div class="flex"><button class="primary" onclick="admDiagLLM()">Тест LLM</button><button onclick="admDiagReset()">Сброс кулдаунов</button><button onclick="admDiagDB()">Тест БД</button></div><div id="adm-diag-res" class="muted" style="margin-top:8px"></div></div>'}
async function admDiagLLM(){
  const out=$('adm-diag-res');out.textContent='⏳…';
  try{const r=await api('/api/miniapp/admin/diag_llm');out.innerHTML='<span class="ok-txt">✅ '+esc(r.provider)+' · '+r.ms+'мс:</span> '+esc(r.text||'')}
  catch(e){out.innerHTML='<span class="err-txt">'+esc(e.message)+'</span>'}
}
async function admDiagReset(){
  const out=$('adm-diag-res');out.textContent='⏳…';
  try{await api('/api/miniapp/admin/diag_reset');out.innerHTML='<span class="ok-txt">✅ Кулдауны сброшены</span>'}
  catch(e){out.innerHTML='<span class="err-txt">'+esc(e.message)+'</span>'}
}
async function admDiagDB(){
  const out=$('adm-diag-res');out.textContent='⏳…';
  try{const r=await api('/api/miniapp/admin/diag_db');out.innerHTML='<span class="ok-txt">✅ БД: '+esc(r.redis?'Upstash OK':'память')+'</span>'}
  catch(e){out.innerHTML='<span class="err-txt">'+esc(e.message)+'</span>'}
}

async function renderAdminBackups(body){
  const r=await api('/api/miniapp/admin/backups');
  const items=(r.backups||[]).map(ts=>'<div class="list-item"><code>'+esc(ts)+'</code><div class="row-btns"><button class="ok sm" onclick="admBackupRestore(\''+esc(ts)+'\')">Восстановить</button></div></div>').join('')||'<div class="muted">Бэкапов нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">💾 Бэкапы</div><button class="primary" style="width:100%;margin-bottom:8px" onclick="admBackupCreate()">Создать бэкап</button>'+items+'</div>';
}
async function admBackupCreate(){
  try{await api('/api/miniapp/admin/backup_create');toast('✅ Создан');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admBackupRestore(ts){
  if(!confirm('Восстановить бэкап '+ts+'?'))return;
  try{await api('/api/miniapp/admin/backup_restore',{ts});toast('✅ Восстановлено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminStopwords(body){
  const r=await api('/api/miniapp/admin/stopwords');
  const words=(r.words||[]).map(w=>'<div class="list-item">'+esc(w)+'<div class="row-btns"><button class="danger sm" onclick="admSwDel(\''+esc(w)+'\')">Удалить</button></div></div>').join('')||'<div class="muted">Список пуст</div>';
  body.innerHTML='<div class="card"><div class="card-title">🚫 Стоп-слова</div>'+words+'</div><div class="card"><div class="card-title">➕ Добавить</div><input id="adm-sw-new" placeholder="слово"><button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button></div>';
}
async function admSwAdd(){
  const w=($('adm-sw-new').value||'').trim();if(!w)return toast('Введи слово');
  try{await api('/api/miniapp/admin/stopword_add',{word:w});toast('✅ Добавлено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admSwDel(w){
  try{await api('/api/miniapp/admin/stopword_del',{word:w});toast('Удалено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminEconomy(body){
  const r=await api('/api/miniapp/admin/economy');const e=r.economy||{};
  body.innerHTML='<div class="card"><div class="card-title">💰 Экономика</div><div class="grid2"><div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">'+(e.discount||0)+'%</div><div class="stat-sub">до '+esc(e.discount_until||'—')+'</div></div><div class="stat"><div class="stat-label">Партнёрка</div><div class="stat-val">'+(e.partner_percent||0)+'%</div></div><div class="stat"><div class="stat-label">Цена запроса</div><div class="stat-val">'+esc(e.req_price||'0.50')+' ₽</div></div></div>'+
  '<div class="flex" style="margin-top:10px"><input id="adm-eco-disc" type="number" value="'+(e.discount||0)+'"><button onclick="admEcoSet(\'discount\',\'adm-eco-disc\',true)">Скидка</button></div>'+
  '<div class="flex" style="margin-top:6px"><input id="adm-eco-until" placeholder="YYYY-MM-DD" value="'+esc(e.discount_until||'')+'"><button onclick="admEcoSet(\'discount_until\',\'adm-eco-until\',false)">Срок</button></div>'+
  '<div class="flex" style="margin-top:6px"><input id="adm-eco-partner" type="number" value="'+(e.partner_percent||0)+'"><button onclick="admEcoSet(\'partner_percent\',\'adm-eco-partner\',true)">Партнёрка</button></div>'+
  '<div class="flex" style="margin-top:6px"><input id="adm-eco-price" value="'+esc(e.req_price||'0.50')+'"><button onclick="admEcoSet(\'req_price\',\'adm-eco-price\',false)">Цена</button></div></div>';
}
async function admEcoSet(key,inputId,isInt){
  let v=($(inputId).value||'').trim();
  if(isInt){const n=parseInt(v,10);if(isNaN(n))return toast('Введи число');v=n}
  try{await api('/api/miniapp/admin/economy_set',{key,value:v});toast('✅ Сохранено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminContent(body){
  const r=await api('/api/miniapp/admin/content');const c=r.content||{};
  body.innerHTML='<div class="card"><div class="card-title">🎨 Баннер на /start</div><input id="adm-banner-url" placeholder="URL картинки" value="'+esc(c.banner_url||'')+'" style="margin-bottom:6px"><textarea id="adm-banner-text" placeholder="Текст баннера">'+esc(c.banner_text||'')+'</textarea><button class="primary" style="width:100%;margin-top:8px" onclick="admBannerSet()">Сохранить</button></div>'+
  '<div class="card"><div class="card-title">📝 Цитата дня</div><input id="adm-quote-hour" type="number" min="0" max="23" value="'+(c.quote_hour||10)+'" style="max-width:120px;margin-bottom:6px"><textarea id="adm-quote-text" placeholder="Текст цитаты">'+esc(c.quote_text||'')+'</textarea><button class="primary" style="width:100%;margin-top:8px" onclick="admQuoteSet()">Сохранить</button></div>';
}
async function admBannerSet(){
  const url=($('adm-banner-url').value||'').trim(),text=($('adm-banner-text').value||'').trim();
  try{await api('/api/miniapp/admin/banner_set',{url,text});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function admQuoteSet(){
  const hour=parseInt($('adm-quote-hour').value||'10',10),text=($('adm-quote-text').value||'').trim();if(!text)return toast('Введи текст');
  try{await api('/api/miniapp/admin/quote_set',{text,hour});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function renderAdminReports(body){
  const r=await api('/api/miniapp/admin/reports');const funnel=r.funnel||{};
  const funnelTxt=Object.keys(funnel).map(k=>k+': '+funnel[k]).join(' · ')||'—';
  const ret=r.retention||{},hours=r.hours||{};
  const topHours=Object.keys(hours).map(h=>[h,hours[h]]).sort((a,b)=>b[1]-a[1]).slice(0,5).map(p=>p[0]+'ч: '+p[1]).join(' · ')||'—';
  body.innerHTML='<div class="card"><div class="card-title">📈 Отчёты</div><div class="list-item"><b>Воронка сегодня:</b> '+esc(funnelTxt)+'</div><div class="list-item"><b>Retention:</b> D1 = '+(ret.d1||0)+' · D7 = '+(ret.d7||0)+' · всего '+(ret.total||0)+'</div><div class="list-item"><b>VIP выдано сегодня:</b> '+(r.vip_grants||0)+'</div><div class="list-item"><b>Топ часов активности:</b> '+esc(topHours)+'</div></div>';
}

async function renderAdminLogs(body){
  const r=await api('/api/miniapp/admin/action_log');
  const logs=(r.logs||[]).map(x=>'<div class="list-item"><i>'+esc(x.ts)+'</i> — '+esc(x.text)+'</div>').join('')||'<div class="muted">логов нет</div>';
  body.innerHTML='<div class="card"><div class="card-title">📋 Действия админа</div>'+logs+'</div><div class="card"><div class="card-title">📄 bot.log</div><button style="width:100%" onclick="admTailLog()">Показать последние 80 строк</button><pre id="adm-tail"></pre></div>';
}
async function admTailLog(){
  const pre=$('adm-tail');pre.textContent='⏳…';
  try{const r=await api('/api/miniapp/admin/logs');pre.textContent=r.logs||'пусто'}
  catch(e){pre.textContent='Ошибка: '+e.message}
}

async function openOnlineModal(){
  openModal('online-modal');
  const body=$('online-modal-body');if(body)body.innerHTML='<div class="muted" style="text-align:center">Загрузка…</div>';
  try{
    const r=await api('/api/miniapp/online_users',{});
    const users=(r.online_users||r.users||[]);
    const n=(typeof r.online==='number')?r.online:users.length;
    const op=$('online-count');if(op)op.textContent=n;
    if(!body)return;
    if(!users.length){body.innerHTML='<div class="muted" style="text-align:center">Сейчас никого нет</div>';return}
    const canStaff=currentProfile&&(currentProfile.is_admin||currentProfile.is_mod);
    body.innerHTML=users.map(u=>{
      const onclick=canStaff?' onclick="openUserCard('+u.uid+')"':'';
      return '<div class="v11-user-row"'+onclick+'><div style="width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:900;color:#fff;flex:0 0 36px">'+esc((u.name||'U').charAt(0).toUpperCase())+'</div><div style="flex:1;min-width:0"><div style="font-weight:800;font-size:13px">'+esc(u.name||('ID '+u.uid))+'</div><div class="muted">'+(u.username?'@'+esc(u.username):'ID '+u.uid)+' · Ур.'+(u.level||1)+(canStaff?' · нажми':'')+'</div></div></div>';
    }).join('');
  }catch(e){if(body)body.innerHTML='<div class="err-txt" style="text-align:center">Ошибка: '+esc(e.message)+'</div>'}
}

async function openUserCard(uid){
  openModal('online-modal');
  const body=$('online-modal-body');if(body)body.innerHTML='<div class="muted" style="text-align:center">Загрузка профиля…</div>';
  try{
    const r=await api('/api/miniapp/user_card',{uid});
    const u=r.user||{};
    const topics=u.topics_list||[];
    const vipUntil=u.premium_until?fmtVipDate(u.premium_until):'';
    let h='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><button class="sm" onclick="openOnlineModal()">← Назад</button><span class="muted">ID '+u.uid+'</span></div>';
    h+='<div class="card" style="margin-bottom:8px;padding:12px">';
    h+='<div style="font-weight:900;font-size:15px">'+esc(u.name||('ID '+u.uid))+'</div>';
    h+='<div class="muted">'+(u.username?'@'+esc(u.username):'без username')+' · Ур.'+(u.level||1)+' '+esc(u.rank||'')+'</div>';
    h+='<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">';
    if(u.is_admin)h+='<span class="badge owner">👑 Создатель</span>';
    if(u.is_mod)h+='<span class="badge mod">🛡 Модератор</span>';
    if(u.vip)h+='<span class="badge vip">💎 VIP'+(vipUntil?' до '+esc(vipUntil):'')+'</span>';
    else h+='<span class="badge free">🎫 Участник</span>';
    if(u.banned)h+='<span class="badge" style="background:rgba(239,68,68,.2);color:#fca5a5">🚫 Бан</span>';
    if(u.muted)h+='<span class="badge" style="background:rgba(245,158,11,.2);color:#fcd34d">🔇 Мут</span>';
    h+='</div>';
    h+='<div class="grid3" style="margin-top:10px"><div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">'+(u.requests_total||0)+'</div><div class="stat-sub">дн: '+(u.requests_daily||0)+' · доп: '+(u.requests_extra||0)+'</div></div><div class="stat"><div class="stat-label">Тем</div><div class="stat-val">'+topics.length+' 🧠</div></div><div class="stat"><div class="stat-label">Баланс</div><div class="stat-val">'+(u.coins||u.balance||0)+' 🪙</div></div></div>';
    h+='<div class="row-btns" style="margin-top:10px">'+
      '<button class="ok sm" onclick="staffAction('+u.uid+',\'vip\',7)">💎 +7 VIP</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'vip\',30)">💎 +30 VIP</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'delvip\',0)">-VIP</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'req_add\',10)">⚡ +10</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'req_take\',0)">− Забрать ⚡</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'unmute\',0)">🔊 Размут</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'coins_add\',50)">🪙 +50</button>'+
      '<button class="sm" onclick="staffAction('+u.uid+',\'coins_take\',50)">🪙 -50</button>'+
      '<button class="danger sm" onclick="staffAction('+u.uid+',\'ban\',0)">🚫 Бан/Разбан</button></div>';
    h+='</div>';
    h+='<div class="card" style="padding:10px 12px"><div class="card-title">🧠 Темы пользователя</div><div id="user-topics-list">';
    if(topics.length){
      h+=topics.map(t=>'<div class="list-item"><b>'+esc(t.title)+'</b> · '+t.count+' сообщ.'+(t.active?' 🟢':'')+'<div class="row-btns"><button class="primary xs" onclick="viewUserTopic('+u.uid+',\''+esc(t.id)+'\',\''+esc(t.title).replace(/'/g,'')+'\')">👁 Сообщения</button><button class="danger xs" onclick="staffTopicDel('+u.uid+',\''+esc(t.id)+'\')">Удалить</button></div></div>').join('');
    }else h+='<div class="muted">Тем нет</div>';
    h+='</div></div>';
    if(body)body.innerHTML=h;
  }catch(e){if(body)body.innerHTML='<div class="err-txt" style="text-align:center">Ошибка: '+esc(e.message)+'</div>'}
}

async function staffAction(uid,action,value){
  try{const r=await api('/api/miniapp/staff_action',{uid,action,value});toast('✅ '+(r.message||'Готово'));openUserCard(uid)}
  catch(e){toast('Ошибка: '+e.message)}
}
async function staffTopicDel(uid,tid){
  if(!confirm('Удалить тему пользователя?'))return;
  try{const r=await api('/api/miniapp/staff_action',{uid,action:'topic_del',tid});toast('✅ '+(r.message||'Удалено'));openUserCard(uid)}
  catch(e){toast('Ошибка: '+e.message)}
}
async function viewUserTopic(uid,tid,title){
  $('tv-title').textContent='🧠 '+title;
  const body=$('topic-view-body');body.innerHTML='<div class="muted">Загрузка сообщений…</div>';
  openModal('topic-view-modal');
  try{
    const r=await api('/api/miniapp/user_topic_view',{uid,tid});
    const msgs=r.messages||[];
    if(!msgs.length){body.innerHTML='<div class="muted">Сообщений нет</div>';return}
    body.innerHTML=msgs.map(m=>'<div class="msg-row '+(m.role==='user'?'user':'')+'" style="margin-bottom:8px">'+(m.role!=='user'?'<div class="avatar"><img src="'+BOT_AVATAR+'" class="bot-img"></div>':'')+'<div class="msg '+(m.role==='user'?'user':'bot')+'">'+mdLite(m.content)+'</div></div>').join('');
  }catch(e){body.innerHTML='<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'}
}

async function heartbeat(){
  try{
    const r=await api('/api/miniapp/heartbeat',{});
    if(typeof r.online==='number'){const op=$('online-count');if(op)op.textContent=r.online}
  }catch(e){}
}

function startMiniApp(){
  try{if(tg&&tg.initData)initData=tg.initData}catch(e){}
  if(!initData&&window.__FAKE_INIT_DATA)initData=window.__FAKE_INIT_DATA;
  loadProfile().then(()=>{
    switchTab('chat');
    loadChatHistory();
    heartbeat();
    setInterval(heartbeat,20000);
  });
  const inp=$('chat-input');
  if(inp)inp.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendChat()}});
  const ginp=$('global-input');
  if(ginp)ginp.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendGlobalChat()}});
}




// ===== PATCH V6: DOWNLOAD + RUBLES =====
(function(){
  if(window.__PATCH_V6_APPLIED) return;
  window.__PATCH_V6_APPLIED = true;

  function toastSafe(msg){
    try { if(typeof toast === 'function') toast(msg); else console.log(msg); } catch(e){}
  }

  function dataUrlToBlob(dataUrl){
    try {
      const parts = dataUrl.split(',');
      const mime = (parts[0].match(/:(.*?);/) || [])[1] || 'image/png';
      const bin = atob(parts[1]);
      const len = bin.length;
      const arr = new Uint8Array(len);
      for(let i=0;i<len;i++) arr[i] = bin.charCodeAt(i);
      return new Blob([arr], {type: mime});
    } catch(e){ return null; }
  }

  function downloadImage(src){
    try {
      if(!src || !src.startsWith('data:image/')) return;
      const mimeMatch = src.match(/^data:(image\/[a-z0-9+.-]+);/i);
      const ext = ((mimeMatch && mimeMatch[1].split('/')[1]) || 'png').replace('jpeg','jpg');
      const fname = 'image_' + Date.now() + '.' + ext;

      // 1) Telegram WebApp downloadFile
      try {
        const tgApp = window.Telegram && window.Telegram.WebApp;
        if(tgApp && typeof tgApp.downloadFile === 'function'){
          tgApp.downloadFile({url: src, file_name: fname});
          toastSafe('📥 Скачивание через Telegram...');
          return;
        }
      } catch(e){}

      // 2) Blob + object URL
      const blob = dataUrlToBlob(src);
      if(blob){
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = fname;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(function(){ try{ URL.revokeObjectURL(url); }catch(e){} }, 60000);
        toastSafe('📥 Картинка скачивается...');
        return;
      }

      // 3) fallback: data-url anchor
      const a2 = document.createElement('a');
      a2.href = src;
      a2.download = fname;
      document.body.appendChild(a2);
      a2.click();
      a2.remove();
      toastSafe('📥 Картинка скачивается...');
    } catch(e){
      console.error('download error', e);
      toastSafe('❌ Не удалось скачать');
    }
  }

  function attachDownload(img){
    if(!img || img.__dlAttached) return;
    const src = img.getAttribute('src') || '';
    if(!src.startsWith('data:image/')) return;
    img.__dlAttached = true;
    img.style.cursor = 'pointer';
    img.title = 'Нажми, чтобы скачать картинку';
    img.addEventListener('click', function(e){
      e.preventDefault(); e.stopPropagation();
      downloadImage(img.getAttribute('src') || '');
    });
    try {
      const wrap = img.parentElement;
      if(wrap){
        const cs = getComputedStyle(wrap);
        if(cs.position === 'static') wrap.style.position = 'relative';
        if(!wrap.querySelector('.dl-badge-v6')){
          const btn = document.createElement('button');
          btn.className = 'dl-badge-v6';
          btn.textContent = '📥 Скачать';
          btn.style.cssText = 'position:absolute;top:6px;right:6px;background:rgba(0,0,0,.75);color:#fff;font-size:11px;padding:5px 9px;border-radius:8px;z-index:1000;font-weight:700;border:none;cursor:pointer;';
          btn.addEventListener('click', function(e){
            e.preventDefault(); e.stopPropagation();
            downloadImage(img.getAttribute('src') || '');
          });
          wrap.appendChild(btn);
        }
      }
    } catch(e){}
  }

  function scanImages(){
    document.querySelectorAll('img').forEach(attachDownload);
  }

  try {
    const obs = new MutationObserver(function(muts){
      for(const m of muts){
        if(m.addedNodes && m.addedNodes.length){
          for(const n of m.addedNodes){
            if(n.nodeType === 1){
              if(n.tagName === 'IMG') attachDownload(n);
              else if(n.querySelectorAll) n.querySelectorAll('img').forEach(attachDownload);
            }
          }
        }
        if(m.type === 'attributes' && m.target && m.target.tagName === 'IMG'){
          attachDownload(m.target);
        }
      }
    });
    obs.observe(document.body, {childList:true, subtree:true, attributes:true, attributeFilter:['src']});
    setTimeout(scanImages, 400);
    setTimeout(scanImages, 1500);
  } catch(e){}

  // ---- Пополнение в рублях ----
  window.openRublesPrompt = async function(){
    const v = prompt('💸 Введите сумму в рублях (минимум 10₽):\n\nКурс: 1 ₽ = 2 монеты', '50');
    if(v === null) return;
    const n = parseInt(String(v).replace(/[^\d]/g, ''), 10);
    if(!n || n < 10){ toastSafe('❌ Минимум 10 ₽'); return; }
    if(n > 50000){ toastSafe('❌ Максимум 50000 ₽'); return; }
    try {
      toastSafe('⏳ Создаём заявку...');
      let res;
      if(typeof api === 'function'){
        res = await api('/api/miniapp/shop', {action:'buy_rubles_custom', amount:n});
      } else {
        const initData = (window.initData || (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) || '');
        const r = await fetch('/api/miniapp/shop', {
          method:'POST',
          headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData},
          body: JSON.stringify({action:'buy_rubles_custom', amount:n})
        });
        res = await r.json();
      }
      if(res && res.ok){
        toastSafe('✅ ' + (res.message || 'Заявка создана'));
        try { if(typeof loadProfile === 'function') loadProfile(); } catch(e){}
      } else {
        toastSafe('❌ ' + ((res && res.error) || 'Ошибка'));
      }
    } catch(e){ toastSafe('❌ ' + e.message); }
  };

  function addFloatingButton(){
    if(document.getElementById('rubles-float-btn-v6')) return;
    const btn = document.createElement('button');
    btn.id = 'rubles-float-btn-v6';
    btn.innerHTML = '💸 Пополнить';
    btn.style.cssText = 'position:fixed;bottom:90px;right:14px;z-index:9998;background:linear-gradient(135deg,#2563eb,#06b6d4);color:#fff;border:none;border-radius:24px;padding:10px 16px;font-weight:800;font-size:13px;box-shadow:0 4px 16px rgba(37,99,235,.5);cursor:pointer;font-family:inherit;';
    btn.addEventListener('click', window.openRublesPrompt);
    document.body.appendChild(btn);
  }
  try{var _fb=document.getElementById('rubles-float-btn-v6');if(_fb)_fb.remove();}catch(e){}
  setInterval(function(){try{var _fb=document.getElementById('rubles-float-btn-v6');if(_fb)_fb.remove();}catch(e){}}, 1500);

  function wrapShopOpener(name){
    const orig = window[name];
    if(typeof orig !== 'function' || orig.__rubWrappedV6) return;
    window[name] = function(){
      const r = orig.apply(this, arguments);
      setTimeout(function(){
        try {
          const sels = ['#shop-modal-body','#shopModal','#shop-modal','.shop-modal','[data-modal="shop"]'];
          let el = null;
          for(const s of sels){ el = document.querySelector(s); if(el) break; }
          if(!el) return;
          if(el.querySelector('.rubles-inline-btn-v6')) return;
          const b = document.createElement('button');
          b.className = 'rubles-inline-btn-v6';
          b.textContent = '💸 Пополнить в рублях';
          b.style.cssText = 'margin:10px auto;display:block;width:100%;max-width:340px;background:linear-gradient(135deg,#2563eb,#06b6d4);color:#fff;border:none;border-radius:12px;padding:12px 16px;font-weight:800;font-size:14px;cursor:pointer;font-family:inherit;';
          b.addEventListener('click', window.openRublesPrompt);
          el.insertBefore(b, el.firstChild);
        } catch(e){}
      }, 300);
      return r;
    };
    window[name].__rubWrappedV6 = true;
  }

  ['openShop','openShopModal','showShop','switchToShop','renderShop','loadShop'].forEach(function(n){
    wrapShopOpener(n);
    setTimeout(function(){ wrapShopOpener(n); }, 2000);
  });
})();
// ===== END PATCH V6 =====

startMiniApp();
</script>
</body>
</html>"""



def _ud(mm, uid):
    uid = int(uid)
    mem = None
    try:
        mem = getattr(mm, "memory", None)
    except Exception:
        mem = None
    d = None
    if isinstance(mem, dict):
        if uid in mem and isinstance(mem[uid], dict):
            d = mem[uid]
        elif str(uid) in mem and isinstance(mem[str(uid)], dict):
            d = mem[str(uid)]
    if d is None:
        try:
            dd = mm.get_user_data(uid)
            if isinstance(dd, dict):
                d = dd
        except Exception:
            pass
    if d is None:
        d = {}
    if isinstance(mem, dict):
        try:
            mem[uid] = d
            mem[str(uid)] = d
        except Exception:
            pass
    return d


def _save_mm(mm):
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass
    try:
        if hasattr(mm, "save"):
            mm.save()
    except Exception:
        pass


def _v41_real_user(mm, uid):
    uid = int(uid)
    return _ud(mm, uid), uid


def _v41_save_real(mm, uid, d):
    uid = int(uid)
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict):
            mem[uid] = d
            mem[str(uid)] = d
    except Exception:
        pass
    try:
        if hasattr(mm, "set_user_data"):
            mm.set_user_data(uid, d)
    except Exception:
        pass
    _save_mm(mm)


def _v41_base_limit(d):
    try:
        lvl = 1
        xp = int(d.get("xp", 0) or 0)
        try:
            lvl = int(get_level_progress(xp)[0])
        except Exception:
            lvl = 1
        refs = int(d.get("referrals", 0) or 0)
        base = int(d.get("limit_val", 0) or 0)
        if base <= 0:
            base = 10 + max(0, lvl - 1) + refs * 5
        return max(1, base)
    except Exception:
        return 10


def _usage_state_path():
    try:
        return os.path.join(os.getcwd(), "usage_state.json")
    except Exception:
        return "usage_state.json"

def _usage_load(mm):
    st = {}
    try:
        p = _usage_state_path()
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                j = json.load(f)
                if isinstance(j, dict):
                    st.update(j)
    except Exception:
        pass
    try:
        if hasattr(mm, "get_setting"):
            s = mm.get_setting("usage_state", None)
            if isinstance(s, dict):
                st.update(s)
    except Exception:
        pass
    try:
        s = _G_KV.get("usage_state")
        if isinstance(s, dict):
            st.update(s)
    except Exception:
        pass
    return st

def _usage_save(mm, st):
    try:
        _G_KV["usage_state"] = st
    except Exception:
        pass
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting("usage_state", st)
    except Exception:
        pass
    try:
        p = _usage_state_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:
        pass
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass

def _usage_get_used(mm, uid):
    uid = int(uid)
    today = time.strftime("%Y-%m-%d")
    st = _usage_load(mm)
    u = st.get(str(uid))
    if isinstance(u, dict) and str(u.get("date", "")) == today:
        return int(u.get("used", 0) or 0)
    return 0



def _v41_consume_request(mm, uid, amount=1):
    uid = int(uid)
    amount = int(amount or 1)
    d = _ud(mm, uid)
    today = time.strftime("%Y-%m-%d")
    if str(d.get("last_request_date", "")) != today:
        d["daily_requests"] = 0
        d["last_request_date"] = today
    daily = int(d.get("daily_requests", 0) or 0)
    used_file = _usage_get_used(mm, uid)
    used = max(daily, used_file)
    base = _v41_base_limit(d)
    extra_state = _roulette_get_extra(mm, uid)
    bonus = max(int(d.get("bonus_requests", 0) or 0), int(extra_state or 0))
    total_limit = base + bonus
    if used + amount > total_limit:
        _v41_save_real(mm, uid, d)
        return False
    new_used = used + amount
    d["daily_requests"] = new_used
    d["last_request_date"] = today
    _v41_save_real(mm, uid, d)
    st = _usage_load(mm)
    u = st.get(str(uid))
    if not isinstance(u, dict) or str(u.get("date", "")) != today:
        u = {"date": today, "used": 0}
    u["used"] = new_used
    st[str(uid)] = u
    _usage_save(mm, st)
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict):
            mem[uid] = d
            mem[str(uid)] = d
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass
    return True


def _roulette_state_path():
    try:
        return os.path.join(os.getcwd(), "roulette_state.json")
    except Exception:
        return "roulette_state.json"

def _roulette_load_state(mm):
    state = {}
    try:
        p = _roulette_state_path()
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                j = json.load(f)
                if isinstance(j, dict):
                    state.update(j)
    except Exception:
        pass
    try:
        if hasattr(mm, "get_setting"):
            s = mm.get_setting("roulette_state", None)
            if isinstance(s, dict):
                for k, v in s.items():
                    if isinstance(v, dict):
                        cur = state.get(k)
                        if not isinstance(cur, dict):
                            state[k] = dict(v)
                        elif float(v.get("last_ts", 0) or 0) >= float(cur.get("last_ts", 0) or 0):
                            cur.update(v)
    except Exception:
        pass
    try:
        s2 = _G_KV.get("roulette_state")
        if isinstance(s2, dict):
            for k, v in s2.items():
                if isinstance(v, dict):
                    cur = state.get(k)
                    if not isinstance(cur, dict):
                        state[k] = dict(v)
                    elif float(v.get("last_ts", 0) or 0) >= float(cur.get("last_ts", 0) or 0):
                        cur.update(v)
    except Exception:
        pass
    return state

def _roulette_save_state(mm, state):
    try:
        _G_KV["roulette_state"] = state
    except Exception:
        pass
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting("roulette_state", state)
    except Exception:
        pass
    try:
        p = _roulette_state_path()
        tmp = p + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, p)
    except Exception:
        pass
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass

def _roulette_get_extra(mm, uid):
    uid = int(uid)
    state = _roulette_load_state(mm)
    st = state.get(str(uid)) or {}
    if isinstance(st, dict):
        return int(st.get("extra_total", 0) or 0)
    return 0



def _v41_spin_available(mm, uid):
    uid = int(uid)
    today = time.strftime("%Y-%m-%d")
    state = _roulette_load_state(mm)
    st = state.get(str(uid)) or {}
    if isinstance(st, dict) and str(st.get("last_date", "")) == today:
        return False
    d = _ud(mm, uid)
    if str(d.get("last_spin_date", "")) == today:
        return False
    return True


def _v41_do_spin(mm, uid):
    import random
    uid = int(uid)
    today = time.strftime("%Y-%m-%d")
    state = _roulette_load_state(mm)
    st = state.get(str(uid))
    if not isinstance(st, dict):
        st = {}
    d = _ud(mm, uid)
    if str(st.get("last_date", "")) == today or str(d.get("last_spin_date", "")) == today:
        return -1, "Сегодня уже крутил! Возвращайся завтра."
    req_bonus = random.choice([1, 2, 2, 3, 3, 4, 5])
    coin_bonus = 1 if random.random() < 0.3 else 0
    old_extra = max(int(st.get("extra_total", 0) or 0), int(d.get("bonus_requests", 0) or 0))
    new_extra = old_extra + int(req_bonus)
    st["last_date"] = today
    st["last_ts"] = time.time()
    st["extra_total"] = new_extra
    state[str(uid)] = st
    _roulette_save_state(mm, state)
    d["bonus_requests"] = new_extra
    d["last_spin_date"] = today
    if coin_bonus:
        d["coins"] = int(d.get("coins", 0) or 0) + coin_bonus
        d["balance"] = d["coins"]
    d["xp"] = int(d.get("xp", 0) or 0) + 1
    _v41_save_real(mm, uid, d)
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict):
            mem[uid] = d
            mem[str(uid)] = d
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass
    parts = [f"+{req_bonus} запросов"]
    if coin_bonus:
        parts.append("+1 монета")
    msg = "🎰 " + " и ".join(parts) + "!"
    return int(req_bonus), msg


def _v41_fix_profile_display(mm, uid, prof):
    try:
        d = _ud(mm, uid)
        today = time.strftime("%Y-%m-%d")
        if str(d.get("last_request_date", "")) != today:
            d["daily_requests"] = 0
            d["last_request_date"] = today
            _v41_save_real(mm, uid, d)
        used_mem = int(d.get("daily_requests", 0) or 0)
        used_file = _usage_get_used(mm, uid)
        used = max(used_mem, used_file)
        if used_mem != used:
            d["daily_requests"] = used
            _v41_save_real(mm, uid, d)
        base = _v41_base_limit(d)
        extra_state = _roulette_get_extra(mm, uid)
        bonus = max(int(d.get("bonus_requests", 0) or 0), int(extra_state or 0))
        if int(d.get("bonus_requests", 0) or 0) != bonus:
            d["bonus_requests"] = bonus
            _v41_save_real(mm, uid, d)
        total_limit = base + bonus
        prof["used_today"] = used
        prof["requests_daily"] = base
        prof["requests_extra"] = bonus
        prof["limit_val"] = total_limit
        prof["requests_total"] = max(0, total_limit - used)
        prof["bonus_requests"] = bonus
        prof["spin_available"] = _v41_spin_available(mm, uid)
        prof["coins"] = int(d.get("coins", d.get("balance", 0)) or 0)
        prof["balance"] = prof["coins"]
    except Exception:
        pass
    return prof


def _online_payload(mm, ids):
    out = []
    for oid in ids[:50]:
        try:
            oid = int(oid)
            d = _ud(mm, oid)
            try:
                xp = int(d.get("xp", 0) or 0)
            except Exception:
                xp = 0
            try:
                lvl = get_level_progress(xp)[0]
            except Exception:
                lvl = 1
            name = str(d.get("name") or d.get("username") or f"ID {oid}")
            username = str(d.get("username") or "").lstrip("@")
            out.append({"uid": oid, "name": name, "username": username, "level": lvl})
        except Exception:
            continue
    return out



_AVATAR_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="200" height="200"><defs><radialGradient id="bg" cx="50%" cy="50%" r="50%"><stop offset="0%" stop-color="#0d3b66"/><stop offset="65%" stop-color="#05172b"/><stop offset="100%" stop-color="#00050c"/></radialGradient><filter id="glow" x="-40%" y="-40%" width="180%" height="180%"><feGaussianBlur stdDeviation="5" result="blur"/><feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter><linearGradient id="ring" x1="0%" y1="0%" x2="100%" y2="100%"><stop offset="0%" stop-color="#7ef0ff"/><stop offset="50%" stop-color="#00a8ff"/><stop offset="100%" stop-color="#1d4ed8"/></linearGradient><linearGradient id="hat" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#d6efff"/></linearGradient><clipPath id="circ"><circle cx="100" cy="100" r="98"/></clipPath></defs><g clip-path="url(#circ)"><circle cx="100" cy="100" r="98" fill="url(#bg)"/><circle cx="100" cy="100" r="88" fill="none" stroke="url(#ring)" stroke-width="9" filter="url(#glow)"/><circle cx="100" cy="100" r="81" fill="none" stroke="#67e8f9" stroke-width="1.8" opacity="0.55"/><g transform="translate(0,4)"><ellipse cx="100" cy="128" rx="64" ry="18" fill="url(#hat)"/><ellipse cx="100" cy="133" rx="56" ry="12" fill="#b7e4ff" opacity="0.85"/><path d="M64 124 L69 78 C71 67 82 63 90 69 C95 72 100 71 105 67 C113 61 126 65 130 77 L136 124 Z" fill="url(#hat)"/><path d="M65 111 L135 111 L136 124 L64 124 Z" fill="#0099ff"/><path d="M72 78 C74 68 83 65 90 70 C95 73 100 72 105 68 C112 63 123 66 127 76" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.9"/></g></g></svg>'


def _normalize_premium_dates(mm):
    try:
        mem = getattr(mm, "memory", None)
        if not isinstance(mem, dict):
            return
        for uid_k, d in mem.items():
            if not isinstance(d, dict):
                continue
            pu = d.get("premium_until")
            if not pu:
                continue
            s = str(pu).strip()
            if len(s) == 16 and s[4] == "-" and s[7] == "-" and s[10] == " ":
                d["premium_until"] = s + ":00"
            elif len(s) == 10 and s[4] == "-" and s[7] == "-":
                d["premium_until"] = s + " 23:59:59"
    except Exception:
        pass

def _patch_mm_premium(mm):
    _normalize_premium_dates(mm)

    orig_is = getattr(mm, "is_premium", None)
    if orig_is and not getattr(orig_is, "_v35_safe", False):
        def safe_is_premium(uid, *a, **kw):
            _normalize_premium_dates(mm)
            try:
                return bool(orig_is(uid, *a, **kw))
            except Exception as e:
                if "time data" in str(e) or "does not match format" in str(e):
                    from datetime import datetime
                    d = _ud(mm, uid)
                    pu = d.get("premium_until")
                    if not pu:
                        return False
                    s = str(pu).strip()
                    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
                        try:
                            dt = datetime.strptime(s, fmt)
                            if fmt == "%Y-%m-%d":
                                dt = dt.replace(hour=23, minute=59, second=59)
                            return dt > datetime.now()
                        except Exception:
                            pass
                    return False
                raise
        safe_is_premium._v35_safe = True
        mm.is_premium = safe_is_premium

    orig_set = getattr(mm, "set_premium", None)
    if orig_set and not getattr(orig_set, "_v35_safe", False):
        def safe_set_premium(uid, days, *a, **kw):
            _normalize_premium_dates(mm)
            try:
                res = orig_set(uid, int(days), *a, **kw)
            except Exception as e:
                if "time data" in str(e) or "does not match format" in str(e):
                    from datetime import datetime, timedelta
                    d = _ud(mm, uid)
                    d["premium_until"] = (datetime.now() + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
                    _save_mm(mm)
                    res = True
                else:
                    raise
            _normalize_premium_dates(mm)
            try:
                mm.save_memory()
            except Exception:
                pass
            return res
        safe_set_premium._v35_safe = True
        mm.set_premium = safe_set_premium

    orig_use = getattr(mm, "use_promo", None)
    if orig_use and not getattr(orig_use, "_v35_safe", False):
        def safe_use_promo(uid, code, *a, **kw):
            _normalize_premium_dates(mm)
            try:
                return orig_use(uid, code, *a, **kw)
            except Exception as e:
                if "time data" in str(e) or "does not match format" in str(e):
                    _normalize_premium_dates(mm)
                    try:
                        return orig_use(uid, code, *a, **kw)
                    except Exception:
                        return False, "Ошибка даты VIP. Попробуй ещё раз."
                raise
        safe_use_promo._v35_safe = True
        mm.use_promo = safe_use_promo


async def _body(request):
    try:
        if request.can_read_body:
            j = await request.json()
            if isinstance(j, dict):
                return j
    except Exception:
        pass
    return {}

async def _body_safe(request):
    return await _body(request)


def _normalize_premium_dates_v36(mm):
    try:
        mem = getattr(mm, "memory", None)
        if not isinstance(mem, dict):
            return
        for _, d in mem.items():
            if not isinstance(d, dict):
                continue
            pu = d.get("premium_until")
            if not pu:
                continue
            s = str(pu).strip()
            if len(s) == 16 and s[4] == "-" and s[7] == "-" and s[10] == " ":
                d["premium_until"] = s + ":00"
            elif len(s) == 10 and s[4] == "-" and s[7] == "-":
                d["premium_until"] = s + " 23:59:59"
    except Exception:
        pass

def _premium_active_from_data(d):
    try:
        pu = (d or {}).get("premium_until") or (d or {}).get("vip_until")
        if not pu:
            return False
        s = str(pu).strip()
        from datetime import datetime
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                dt = datetime.strptime(s, fmt)
                if fmt == "%Y-%m-%d":
                    dt = dt.replace(hour=23, minute=59, second=59)
                return dt > datetime.now()
            except Exception:
                pass
        return False
    except Exception:
        return False

def _patch_mm_premium_v36(mm):
    _normalize_premium_dates_v36(mm)

    cur_is = getattr(mm, "is_premium", None)
    if cur_is and not getattr(cur_is, "_v36_safe", False):
        def safe_is_premium(uid, *a, **kw):
            _normalize_premium_dates_v36(mm)
            try:
                return bool(cur_is(uid, *a, **kw))
            except Exception:
                try:
                    return bool(_premium_active_from_data(_ud(mm, int(uid))))
                except Exception:
                    return False
        safe_is_premium._v36_safe = True
        mm.is_premium = safe_is_premium

    cur_set = getattr(mm, "set_premium", None)
    if cur_set and not getattr(cur_set, "_v36_safe", False):
        def safe_set_premium(uid, days, *a, **kw):
            _normalize_premium_dates_v36(mm)
            try:
                return cur_set(uid, int(days), *a, **kw)
            except Exception:
                try:
                    from datetime import datetime, timedelta
                    d = _ud(mm, int(uid))
                    d["premium_until"] = (datetime.now() + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
                    d["premium"] = True
                    _save_mm(mm)
                    return True
                except Exception:
                    return False
        safe_set_premium._v36_safe = True
        mm.set_premium = safe_set_premium

    cur_use = getattr(mm, "use_promo", None)
    if cur_use and not getattr(cur_use, "_v36_safe", False):
        def safe_use_promo(uid, code, *a, **kw):
            _normalize_premium_dates_v36(mm)
            try:
                return cur_use(uid, code, *a, **kw)
            except Exception as e:
                if "time data" in str(e) or "does not match format" in str(e):
                    _normalize_premium_dates_v36(mm)
                    try:
                        return cur_use(uid, code, *a, **kw)
                    except Exception:
                        return False, "Ошибка даты VIP, попробуй ещё раз"
                return False, str(e)
        safe_use_promo._v36_safe = True
        mm.use_promo = safe_use_promo

def _build_profile_safe_v36(mm, uid, user_obj=None):
    uid = int(uid)
    user_obj = user_obj or {}
    prof = None
    try:
        prof = _build_profile(mm, uid, user_obj)
    except Exception:
        prof = {}
    if not isinstance(prof, dict):
        prof = {}
    d = _ud(mm, uid)
    xp = int(d.get("xp", 0) or 0)
    try:
        level, prog, need_step, need_next, pct = get_level_progress(xp)
    except Exception:
        level, prog, need_step, need_next, pct = 1, 0, 10, 10, 0
    vip = _v39_is_vip(mm, uid)
    us = {}
    try:
        us = mm.get_user_settings(uid) or {}
    except Exception:
        us = {}
    name = ((user_obj.get("first_name") or "") + " " + (user_obj.get("last_name") or "")).strip() or d.get("name") or f"ID {uid}"
    username = (user_obj.get("username") or d.get("username") or "").lstrip("@")
    ach = d.get("achievements") or []
    achs = len(ach) if isinstance(ach, (list, tuple, set)) else int(ach or 0)
    is_owner = uid == ADMIN_ID
    try:
        is_mod = _is_moderator(mm, uid)
    except Exception:
        is_mod = False
    coins = _v41_get_coins(d)
    base = {
        "uid": uid,
        "name": name,
        "username": username,
        "rank": get_rank(level),
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": need_step,
        "xp_next": max(0, need_next),
        "xp_pct": pct,
        "vip": vip,
        "premium_until": d.get("premium_until") or "",
        "requests_total": int(d.get("bonus_requests", 0) or 0),
        "requests_daily": 0,
        "requests_extra": int(d.get("bonus_requests", 0) or 0),
        "used_today": int(d.get("daily_requests", 0) or 0),
        "limit_val": 10 + max(0, level - 1) + int(d.get("referrals", 0) or 0) * 5,
        "streak": int(d.get("streak", 0) or 0),
        "referrals": int(d.get("referrals", 0) or 0),
        "bonus_requests": int(d.get("bonus_requests", 0) or 0),
        "achievements": achs,
        "voice_reply": bool(us.get("voice_reply")),
        "style": us.get("style", "toxic"),
        "mat": bool(us.get("mat", True)),
        "length": us.get("length", "short"),
        "vip_mode": bool(us.get("vip_mode")),
        "ref_link": f"https://t.me/DonbryiBot?start=ref_{uid}",
        "is_admin": is_owner,
        "is_mod": bool(is_mod and not is_owner),
        "coins": coins,
        "balance": coins,
        "spin_available": _v41_spin_available(mm, uid),
    }
    for k, v in base.items():
        prof.setdefault(k, v)
    prof["coins"] = coins
    prof["balance"] = coins
    prof["spin_available"] = _v41_spin_available(mm, uid)
    if not isinstance(prof.get("badges"), list):
        try:
            prof["badges"] = _role_badges(mm, uid, vip=vip)
        except Exception:
            prof["badges"] = [{"text": "👑 Создатель" if is_owner else "🎫 Участник", "cls": "owner" if is_owner else "free"}]
    try:
        prof["online"] = len(_online_ids(mm))
    except Exception:
        prof["online"] = 0
    try:
        prof["topics_count"] = len(_v39_get_topics(mm, uid))
    except Exception:
        pass
    return prof


def _v39_fix_date_str(s):
    if s is None:
        return s
    s = str(s).strip()
    if not s:
        return s
    if len(s) == 16 and s[4] == "-" and s[7] == "-" and s[10] == " ":
        return s + ":00"
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s + " 23:59:59"
    if s.endswith("T") or "T" in s:
        try:
            return s.replace("T", " ").split(".")[0][:19]
        except Exception:
            pass
    return s

def _v39_recursive_fix_dates(obj, depth=0):
    if depth > 6 or obj is None:
        return
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            kl = str(k).lower()
            if any(x in kl for x in ("premium_until", "vip_until", "muted_until", "until", "date")):
                if isinstance(v, (str, int, float)):
                    nv = _v39_fix_date_str(v)
                    if nv != v:
                        obj[k] = nv
            elif isinstance(v, (dict, list)):
                _v39_recursive_fix_dates(v, depth + 1)
    elif isinstance(obj, list):
        for it in obj:
            if isinstance(it, (dict, list)):
                _v39_recursive_fix_dates(it, depth + 1)

def _v39_fix_all_dates(mm):
    try:
        _v39_recursive_fix_dates(getattr(mm, "memory", None))
    except Exception:
        pass
    try:
        _v39_recursive_fix_dates(getattr(mm, "settings", None))
    except Exception:
        pass
    try:
        _v39_recursive_fix_dates(_G_KV)
    except Exception:
        pass
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass

def _v39_parse_date(s):
    from datetime import datetime
    if not s:
        return None
    s = _v39_fix_date_str(s)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except Exception:
            pass
    return None

def _v39_is_vip(mm, uid):
    _v39_fix_all_dates(mm)
    try:
        if hasattr(mm, "is_premium"):
            return bool(mm.is_premium(int(uid)))
    except Exception:
        pass
    d = _ud(mm, int(uid))
    dt = _v39_parse_date(d.get("premium_until") or d.get("vip_until"))
    if dt:
        from datetime import datetime
        return dt > datetime.now()
    return bool(d.get("vip") or d.get("premium"))

def _v39_set_vip(mm, uid, days):
    from datetime import datetime, timedelta
    uid = int(uid)
    _v39_fix_all_dates(mm)
    try:
        if hasattr(mm, "set_premium"):
            mm.set_premium(uid, int(days))
            _v39_fix_all_dates(mm)
            return True
    except Exception:
        pass
    d = _ud(mm, uid)
    cur = _v39_parse_date(d.get("premium_until"))
    base = cur if (cur and cur > datetime.now()) else datetime.now()
    d["premium_until"] = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    d["vip"] = True
    _save_mm(mm)
    return True

def _v39_remove_vip(mm, uid):
    uid = int(uid)
    try:
        if hasattr(mm, "remove_vip"):
            mm.remove_vip(uid)
            _v39_fix_all_dates(mm)
            return True
    except Exception:
        pass
    d = _ud(mm, uid)
    d["premium_until"] = ""
    d["vip"] = False
    d["premium"] = False
    _save_mm(mm)
    return True

def _v39_raw_chat_users(mm):
    candidates = []
    try:
        v = _G_KV.get("chat_v5_users")
        if isinstance(v, dict): candidates.append(v)
    except Exception:
        pass
    for attr in ("settings",):
        try:
            s = getattr(mm, attr, None)
            if isinstance(s, dict) and isinstance(s.get("chat_v5_users"), dict):
                candidates.append(s["chat_v5_users"])
        except Exception:
            pass
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting("chat_v5_users", None)
            if isinstance(v, dict): candidates.append(v)
    except Exception:
        pass
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict) and isinstance(mem.get("chat_v5_users"), dict):
            candidates.append(mem["chat_v5_users"])
    except Exception:
        pass
    return candidates

def _v39_get_topics(mm, uid):
    uid = int(uid)
    # 1) штатный _cs_list_topics
    try:
        res = _cs_list_topics(mm, uid)
        if isinstance(res, list) and res:
            return res
    except Exception:
        pass
    # 2) mm.get_topics
    try:
        if hasattr(mm, "get_topics"):
            res = mm.get_topics(uid)
            if isinstance(res, list) and res:
                return res
    except Exception:
        pass
    # 3) прямое чтение chat_v5_users
    for all_st in _v39_raw_chat_users(mm):
        if not isinstance(all_st, dict):
            continue
        state = all_st.get(str(uid)) or all_st.get(uid)
        if not isinstance(state, dict):
            continue
        active = str(state.get("active") or "")
        out = []
        for t in (state.get("topics") or []):
            if not isinstance(t, dict):
                continue
            msgs = t.get("messages") or []
            out.append({
                "id": str(t.get("id") or ""),
                "title": str(t.get("title") or "Новый чат"),
                "active": str(t.get("id") or "") == active,
                "count": len(msgs) if isinstance(msgs, list) else 0,
                "updated": float(t.get("updated") or t.get("created") or 0),
            })
        if out:
            out.sort(key=lambda x: (1 if x["active"] else 0, x["updated"]), reverse=True)
            return out
    return []

def _v39_get_topic_messages(mm, uid, tid):
    uid = int(uid)
    tid = str(tid or "")
    def _norm_list(raw):
        out = []
        if isinstance(raw, dict):
            if isinstance(raw.get("messages"), list):
                raw = raw["messages"]
            elif isinstance(raw.get("history"), list):
                raw = raw["history"]
            elif isinstance(raw.get("msgs"), list):
                raw = raw["msgs"]
            else:
                raw = list(raw.values())
        if not isinstance(raw, list):
            return []
        for m in raw:
            if isinstance(m, str) and m.strip():
                out.append({"role": "user", "content": m})
            elif isinstance(m, dict):
                content = m.get("content")
                if content is None:
                    content = m.get("text")
                if content is None:
                    content = m.get("message")
                if content is None:
                    content = m.get("msg")
                if content is not None and str(content).strip():
                    role = str(m.get("role") or m.get("from") or m.get("sender") or "assistant").lower()
                    out.append({"role": "user" if role in ("user", "human", "me") else "assistant", "content": str(content)})
        return out
    # 1) внутренний метод
    try:
        res = _norm_list(_cs_get_raw_messages(mm, uid, tid))
        if res:
            return res
    except Exception:
        pass
    # 2) методы mm
    for mname in ("get_topic_messages", "admin_get_topic_messages", "get_topic_history"):
        fn = getattr(mm, mname, None)
        if callable(fn):
            try:
                raw = fn(uid, tid, limit=100) if mname != "get_topic_history" else fn(uid, limit=100)
                res = _norm_list(raw)
                if res:
                    return res
            except Exception:
                try:
                    raw = fn(uid, tid)
                    res = _norm_list(raw)
                    if res:
                        return res
                except Exception:
                    pass
    # 3) всевозможные хранилища
    containers = []
    try:
        containers.extend(_v39_raw_chat_users(mm))
    except Exception:
        pass
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict):
            containers.append(mem)
            if isinstance(mem.get("chat_v5_users"), dict):
                containers.append(mem["chat_v5_users"])
    except Exception:
        pass
    try:
        if isinstance(_G_KV, dict):
            containers.append(_G_KV)
    except Exception:
        pass
    try:
        st = getattr(mm, "settings", None)
        if isinstance(st, dict):
            containers.append(st)
    except Exception:
        pass
    for all_st in containers:
        if not isinstance(all_st, dict):
            continue
        state = all_st.get(str(uid)) or all_st.get(uid)
        if isinstance(state, dict):
            topics = state.get("topics") or state.get("chats") or []
            if isinstance(topics, dict):
                topics = list(topics.values())
            if isinstance(topics, list):
                for t in topics:
                    if isinstance(t, dict) and str(t.get("id")) == tid:
                        for k in ("messages", "msgs", "history", "items"):
                            if k in t:
                                res = _norm_list(t.get(k))
                                if res:
                                    return res
            for k in (f"topic_{tid}", f"topic_{tid}_messages", f"messages_{tid}"):
                if k in state:
                    res = _norm_list(state.get(k))
                    if res:
                        return res
        for k in (f"topic_msgs_{uid}_{tid}", f"topic_msgs_{uid}", f"chat_v5_topic_{uid}_{tid}"):
            if k in all_st:
                res = _norm_list(all_st.get(k))
                if res:
                    return res
    # 4) mm.get_setting
    try:
        for k in (f"topic_msgs_{uid}_{tid}", f"topic_msgs_{uid}", "chat_v5_users"):
            raw = mm.get_setting(k, None)
            if raw:
                if k == "chat_v5_users" and isinstance(raw, dict):
                    state = raw.get(str(uid)) or raw.get(uid)
                    if isinstance(state, dict):
                        topics = state.get("topics") or []
                        if isinstance(topics, dict):
                            topics = list(topics.values())
                        if isinstance(topics, list):
                            for t in topics:
                                if isinstance(t, dict) and str(t.get("id")) == tid:
                                    res = _norm_list(t.get("messages") or t.get("msgs") or [])
                                    if res:
                                        return res
                else:
                    res = _norm_list(raw)
                    if res:
                        return res
    except Exception:
        pass
    return []

def _v39_manual_promo(mm, uid, code):
    uid = int(uid)
    code = str(code or "").strip().upper()
    if not code:
        return False, "Введи промокод"
    _v39_fix_all_dates(mm)
    promos = None
    try:
        if hasattr(mm, "get_promos"):
            promos = mm.get_promos() or {}
    except Exception:
        promos = None
    if not isinstance(promos, dict):
        try:
            promos = _kv_get(mm, "promos", {}) or {}
        except Exception:
            promos = {}
    if not isinstance(promos, dict):
        return False, "Промокоды недоступны"
    # поиск кода
    key = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code:
            key = k
            break
    if key is None:
        return False, "Промокод не найден"
    item = promos.get(key)
    if not isinstance(item, dict):
        return False, "Некорректный промокод"
    uses_left = int(item.get("uses_left", 0) or 0)
    if uses_left <= 0:
        return False, "Промокод закончился"
    ptype = str(item.get("type", "vip") or "vip").lower()
    val = int(item.get("value", 0) or 0)
    item["uses_left"] = uses_left - 1
    promos[key] = item
    try:
        if hasattr(mm, "save_promos"):
            mm.save_promos(promos)
        else:
            _kv_set(mm, "promos", promos)
    except Exception:
        pass
    if ptype == "vip":
        _v39_set_vip(mm, uid, val)
        return True, f"VIP на {val} дн. активирован"
    d = _ud(mm, uid)
    d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + val
    _save_mm(mm)
    return True, f"+{val} запросов начислено"

def _v39_normalize_all_dates(mm):
    _v39_fix_all_dates(mm)



_V41_RUBLES_ITEMS = [
    {"id": "rub_100", "type": "coins", "value": 100, "price": 50, "currency": "rubles",
     "title": "100 монет", "desc": "Пополнение кошелька на 100 монет", "icon": "💰", "badge": "50 ₽"},
    {"id": "rub_500", "type": "coins", "value": 500, "price": 200, "currency": "rubles",
     "title": "500 монет", "desc": "Пополнение кошелька на 500 монет", "icon": "💰", "badge": "200 ₽"},
    {"id": "rub_1000", "type": "coins", "value": 1000, "price": 350, "currency": "rubles",
     "title": "1000 монет", "desc": "Пополнение кошелька на 1000 монет", "icon": "💎", "badge": "350 ₽"},
]

_V41_SHOP_ITEMS = [
    {"id": "vip_1", "type": "vip", "value": 1, "title": "VIP на 1 день", "desc": "VIP-функции, эксперт-режим и лимиты x2", "price": 15, "icon": "💎", "badge": "1 день"},
    {"id": "vip_7", "type": "vip", "value": 7, "title": "VIP на 7 дней", "desc": "Выгоднее: эксперт-режим и максимум вайба", "price": 80, "icon": "👑", "badge": "Хит"},
    {"id": "vip_30", "type": "vip", "value": 30, "title": "VIP на 30 дней", "desc": "Максимальная выгода и полный доступ", "price": 250, "icon": "🔥", "badge": "Выгодно"},
    {"id": "req_10", "type": "req", "value": 10, "title": "+10 запросов", "desc": "Дополнительные запросы к AI без ожидания", "price": 10, "icon": "⚡", "badge": "+10"},
    {"id": "req_50", "type": "req", "value": 50, "title": "+50 запросов", "desc": "Большой пакет для активного общения", "price": 40, "icon": "🚀", "badge": "+50"},
    {"id": "req_100", "type": "req", "value": 100, "title": "+100 запросов", "desc": "Максимальный пакет со скидкой", "price": 70, "icon": "💫", "badge": "+100"},
]



def _v41_save_user(mm, uid, d):
    """Надёжно сохранить словарь пользователя, даже если _ud вернул копию."""
    uid = int(uid)
    try:
        mem = getattr(mm, "memory", None)
        if isinstance(mem, dict):
            if uid in mem:
                mem[uid] = d
            elif str(uid) in mem:
                mem[str(uid)] = d
            else:
                mem[uid] = d
    except Exception:
        pass
    try:
        if hasattr(mm, "set_user_data"):
            mm.set_user_data(uid, d)
    except Exception:
        pass
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass



def _v41_get_coins(d):
    if not isinstance(d, dict):
        return 0
    return int(d.get("coins", d.get("balance", 0)) or 0)

def _v41_set_coins(mm, uid, val):
    d = _ud(mm, uid)
    val = max(0, int(val))
    d["coins"] = val
    d["balance"] = val
    try:
        _v41_save_user(mm, int(uid), d)
    except Exception:
        _save_mm(mm)
    return val

def _v41_add_coins(mm, uid, delta):
    d = _ud(mm, uid)
    return _v41_set_coins(mm, uid, _v41_get_coins(d) + int(delta))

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

    # ===== V39 HANDLERS START =====
    async def api_online_users_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        ids = _online_ids(mm)
        out = []
        for oid in ids[:50]:
            try:
                oid = int(oid)
                d = _ud(mm, oid)
                xp = int(d.get("xp", 0) or 0)
                try:
                    lvl = get_level_progress(xp)[0]
                except Exception:
                    lvl = 1
                out.append({
                    "uid": oid,
                    "name": str(d.get("name") or d.get("username") or f"ID {oid}"),
                    "username": str(d.get("username") or "").lstrip("@"),
                    "level": lvl,
                })
            except Exception:
                pass
        return web.json_response({"ok": True, "online": len(ids), "online_ids": ids, "online_users": out, "users": out})

    async def api_heartbeat_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        try:
            _v41_sync_referral_coins(mm, uid)
        except Exception:
            pass
        ids = _online_ids(mm)
        return web.json_response({"ok": True, "online": len(ids), "online_ids": ids})

    async def api_profile_v39(request):
        try:
            body = await _body_safe(request)
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
            uid = int(user["id"])
            _touch_online(mm, uid)
            _v39_fix_all_dates(mm)
            try:
                prof = _build_profile_safe_v36(mm, uid, user)
            except Exception:
                prof = {}
            prof = prof or {}
            prof["uid"] = uid
            prof["is_admin"] = (uid == ADMIN_ID)
            try:
                prof["is_mod"] = bool(_is_moderator(mm, uid) and uid != ADMIN_ID)
            except Exception:
                prof["is_mod"] = False
            prof["vip"] = _v39_is_vip(mm, uid)
            prof["online"] = len(_online_ids(mm))
            prof["topics_count"] = len(_v39_get_topics(mm, uid))
            _d_p39 = _ud(mm, uid)
            prof["coins"] = _v41_get_coins(_d_p39)
            prof["balance"] = _v41_get_coins(_d_p39)
            prof["spin_available"] = _v41_spin_available(mm, uid)
            try:
                prof["badges"] = _role_badges(mm, uid, vip=prof["vip"])
            except Exception:
                prof["badges"] = [{"text": "👑 Создатель" if uid == ADMIN_ID else "🎭 Участник",
                                   "cls": "owner" if uid == ADMIN_ID else "free"}]
            try:
                prof = _v41_fix_profile_display(mm, uid, prof)
            except Exception:
                pass
            return web.json_response({"ok": True, "profile": prof})
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)

    async def api_user_card_v39(request):
        try:
            body = await _body_safe(request)
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
            actor = int(user["id"])
            if not (actor == ADMIN_ID or _is_moderator(mm, actor)):
                return web.json_response({"ok": False, "error": "forbidden"}, status=403)
            target = int(body.get("uid", 0) or 0)
            if not target:
                return web.json_response({"ok": False, "error": "не выбран пользователь"}, status=400)
            _v39_fix_all_dates(mm)
            d = _ud(mm, target)
            try:
                prof = _build_profile_safe_v36(mm, target,
                    {"first_name": d.get("name") or "", "username": d.get("username") or ""})
            except Exception:
                prof = {}
            prof = prof or {}
            prof["uid"] = target
            prof["vip"] = _v39_is_vip(mm, target)
            banned = bool(d.get("banned"))
            try:
                if hasattr(mm, "is_banned"):
                    banned = bool(mm.is_banned(target))
            except Exception:
                pass
            muted = bool(d.get("muted_until"))
            try:
                if hasattr(mm, "is_muted"):
                    muted = bool(mm.is_muted(target))
            except Exception:
                pass
            topics = _v39_get_topics(mm, target)
            out = dict(prof)
            out["banned"] = banned
            out["muted"] = muted
            out["topics_count"] = len(topics)
            out["topics_list"] = topics
            out["coins"] = _v41_get_coins(d)
            out["balance"] = _v41_get_coins(d)
            out["spin_available"] = _v41_spin_available(mm, target)
            try:
                out = _v41_fix_profile_display(mm, target, out)
            except Exception:
                pass
            return web.json_response({"ok": True, "user": out})
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)

    async def api_user_topics_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        actor = int(user["id"])
        if not (actor == ADMIN_ID or _is_moderator(mm, actor)):
            return web.json_response({"ok": False, "error": "forbidden"}, status=403)
        target = int(body.get("uid", 0) or 0)
        if not target:
            return web.json_response({"ok": False, "error": "не выбран пользователь"}, status=400)
        topics = _v39_get_topics(mm, target)
        return web.json_response({"ok": True, "topics": topics})

    async def api_user_topic_view_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        actor = int(user["id"])
        if not (actor == ADMIN_ID or _is_moderator(mm, actor)):
            return web.json_response({"ok": False, "error": "forbidden"}, status=403)
        target = int(body.get("uid", 0) or 0)
        tid = str(body.get("tid", "") or "")
        if not target or not tid:
            return web.json_response({"ok": False, "error": "нет uid/tid"}, status=400)
        msgs = _v39_get_topic_messages(mm, target, tid)
        return web.json_response({"ok": True, "messages": msgs[-80:]})

    async def api_staff_action_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        actor = int(user["id"])
        if not (actor == ADMIN_ID or _is_moderator(mm, actor)):
            return web.json_response({"ok": False, "error": "forbidden"}, status=403)
        target = int(body.get("uid", 0) or 0)
        action = str(body.get("action", "") or "")
        value = body.get("value", 0)
        if not target:
            return web.json_response({"ok": False, "error": "не выбран пользователь"}, status=400)
        _v39_fix_all_dates(mm)
        d = _ud(mm, target)
        msg = "Готово"
        try:
            if action == "ban":
                is_b = False
                try:
                    is_b = bool(mm.is_banned(target)) if hasattr(mm, "is_banned") else bool(d.get("banned"))
                except Exception:
                    is_b = bool(d.get("banned"))
                if is_b:
                    if hasattr(mm, "unban_user"): mm.unban_user(target)
                    d["banned"] = False; _save_mm(mm)
                    msg = "Разбанен"
                else:
                    if hasattr(mm, "ban_user"): mm.ban_user(target, "staff")
                    d["banned"] = True; _save_mm(mm)
                    msg = "Забанен"
            elif action == "mute":
                mins = int(value or 60)
                if hasattr(mm, "mute_user"): mm.mute_user(target, mins)
                else:
                    d["muted_until"] = mins; _save_mm(mm)
                msg = f"Мут {mins} мин"
            elif action == "unmute":
                if hasattr(mm, "unmute_user"): mm.unmute_user(target)
                d.pop("muted_until", None); _save_mm(mm)
                msg = "Мут снят"
            elif action == "reset":
                if hasattr(mm, "reset_limits"): mm.reset_limits(target)
                d["daily_requests"] = 0; d["bonus_requests"] = 0; _save_mm(mm)
                msg = "Лимиты сброшены"
            elif action == "resetxp":
                if hasattr(mm, "reset_xp"): mm.reset_xp(target)
                else: d["xp"] = 0; _save_mm(mm)
                msg = "XP сброшен"
            elif action == "vip":
                days = int(value or 7)
                _v39_set_vip(mm, target, days)
                msg = f"VIP на {days} дн."
            elif action == "delvip":
                _v39_remove_vip(mm, target)
                msg = "VIP снят"
            elif action == "req_add":
                n = int(value or 10)
                if hasattr(mm, "add_extra_requests"): mm.add_extra_requests(target, n)
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + n
                _save_mm(mm)
                msg = f"+{n} запросов"
            elif action == "req_take":
                if hasattr(mm, "reset_limits"): mm.reset_limits(target)
                d["bonus_requests"] = 0; d["extra_requests"] = 0; d["daily_requests"] = 0
                _save_mm(mm)
                msg = "Запросы забраны"
            elif action == "coins_add":
                n = int(value or 50)
                _v41_add_coins(mm, target, n)
                msg = f"+{n} монет"
            elif action == "coins_take":
                n = int(value or 50)
                _v41_add_coins(mm, target, -n)
                msg = f"-{n} монет"
            elif action == "spin_reset":
                _d_sp = _ud(mm, target)
                _d_sp.pop("last_spin_date", None)
                _save_mm(mm)
                msg = "Рулетка сброшена"
            elif action == "topic_del":
                tid = str(body.get("tid") or body.get("id") or "")
                try:
                    _cs_del_topic(mm, target, tid)
                except Exception:
                    try: mm.delete_topic(target, tid)
                    except Exception: pass
                msg = "Тема удалена"
            else:
                return web.json_response({"ok": False, "error": "unknown action"}, status=400)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
        return web.json_response({"ok": True, "message": msg})

    async def api_promo_v39(request):
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        code = str(body.get("code", "") or "").strip().upper()
        if not code:
            return web.json_response({"ok": False, "error": "Введи промокод"}, status=400)
        _v39_fix_all_dates(mm)
        ok, msg = False, "Промокод не подошёл"
        try:
            if hasattr(mm, "use_promo"):
                ok, msg = mm.use_promo(uid, code)
        except Exception:
            ok, msg = False, "Ошибка даты VIP"
        if not ok:
            ok2, msg2 = _v39_manual_promo(mm, uid, code)
            if ok2:
                ok, msg = ok2, msg2
            elif not msg or "time data" in str(msg) or "Ошибка даты" in str(msg):
                msg = msg2
        if not ok:
            return web.json_response({"ok": False, "error": str(msg)}, status=400)
        return web.json_response({"ok": True, "message": str(msg)})

    async def api_bot_avatar_v39(request):
        try:
            svg = _AVATAR_SVG
        except Exception:
            svg = "<svg xmlns='http://www.w3.org/2000/svg'></svg>"
        return web.Response(text=svg, content_type="image/svg+xml", charset="utf-8", headers={"Cache-Control": "public, max-age=3600"})
    # ===== V39 HANDLERS END =====

    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8", headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"})

    async def api_history(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("unauthorized", 401)
        uid = int(user["id"])
        topics = []
        try:
            topics = _v39_get_topics(mm, uid) or []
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
        msgs = _v39_get_topic_messages(mm, uid, active_tid)
        if not msgs:
            msgs = _normalize_topic_messages(mm, uid, active_tid)
        else:
            msgs = [{"role": "user" if m.get("role") == "user" else "bot", "content": str(m.get("content") or "")} for m in msgs if m.get("content")]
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
            if uid != ADMIN_ID:
                try:
                    if hasattr(mm, 'is_banned') and mm.is_banned(uid):
                        return _err('Ты забанен', 403)
                    if hasattr(mm, 'is_muted') and mm.is_muted(uid):
                        return _err('Ты в муте', 403)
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
        body = await _body_safe(request)
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
        uid = int(user["id"])
        try:
            is_vip = bool(mm.is_premium(uid)) if hasattr(mm, "is_premium") else False
        except Exception:
            is_vip = False
        if not is_vip:
            return web.json_response({"ok": False, "error": "VIP-режим доступен только при активном VIP"}, status=403)
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("vip_mode"))
            mm.set_user_setting(uid, "vip_mode", new_val)
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)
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
        try:
            body = await _body_safe(request)
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return _err("unauthorized", 401)
            uid = int(user["id"])
            if not _v41_spin_available(mm, uid):
                return web.json_response({"ok": False, "error": "Сегодня уже крутил! Возвращайся завтра.", "spin_available": False}, status=400)
            bonus, msg = _v41_do_spin(mm, uid)
            if int(bonus) < 0:
                return web.json_response({"ok": False, "error": msg, "spin_available": False}, status=400)
            return web.json_response({"ok": True, "bonus": int(bonus), "message": msg, "spin_available": _v41_spin_available(mm, uid)})
        except Exception as e:
            return _err(str(e), 500)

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
            topics = _v39_get_topics(mm, uid) or []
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
        except Exception:
            pass
        for _st_all in _v39_raw_chat_users(mm):
            if isinstance(_st_all, dict):
                _st = _st_all.get(str(uid)) or _st_all.get(uid)
                if isinstance(_st, dict):
                    _st["active"] = tid
        try:
            mm.save_memory()
        except Exception:
            pass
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
        except Exception:
            for _st_all in _v39_raw_chat_users(mm):
                if isinstance(_st_all, dict):
                    _st = _st_all.get(str(uid)) or _st_all.get(uid)
                    if isinstance(_st, dict) and isinstance(_st.get("topics"), list):
                        _st["topics"] = [t for t in _st["topics"] if str(t.get("id")) != str(tid)]
            try:
                mm.save_memory()
            except Exception:
                pass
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
        try:
            body = await request.json() if request.can_read_body else {}
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return _err("unauthorized", 401)
            uid = int(user["id"])
            prompt = str(body.get("prompt", "")).strip()
            if not prompt:
                return _err("пустой промпт")
            if not _v41_consume_request(mm, uid, amount=2):
                return _err("Нужно 2 запроса на картинку", 403)

            en_prompt = prompt
            try:
                from extras import _translate_pic_prompt
                en_prompt = await _translate_pic_prompt(mm, prompt) or prompt
            except Exception:
                en_prompt = prompt

            img_bytes = None
            provider = "Cloudflare"
            elapsed = 0.0
            errors = []

            # 1) Cloudflare: функции из image_gen
            try:
                import image_gen as ig
                cf_funcs = []
                for nm in dir(ig):
                    low = nm.lower()
                    if "cloud" in low or "flare" in low or low.startswith("cf_") or "_cf" in low:
                        fn = getattr(ig, nm)
                        if callable(fn):
                            cf_funcs.append(fn)
                for fn in cf_funcs:
                    for args in ((en_prompt,), (en_prompt, 1024, 1024), (en_prompt, prompt)):
                        try:
                            res = fn(*args)
                            if hasattr(res, "__await__"):
                                res = await res
                            if isinstance(res, tuple):
                                img_bytes = res[0]; provider = str(res[1] if len(res) > 1 and res[1] else "Cloudflare")
                                if len(res) > 2 and res[2]: elapsed = res[2]
                            else:
                                img_bytes = res
                            if img_bytes:
                                break
                        except Exception as e:
                            errors.append(f"cf:{e}")
                    if img_bytes:
                        break
            except Exception as e:
                errors.append(f"import_cf:{e}")

            # 2) Cloudflare напрямую по env-токенам
            if not img_bytes:
                acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("CF_ACCOUNT_ID")
                token = os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CF_API_TOKEN")
                if acct and token:
                    try:
                        import aiohttp
                        models = [
                            "@cf/black-forest-labs/flux-1-schnell",
                            "@cf/bytedance/stable-diffusion-xl-lightning",
                            "@cf/stabilityai/stable-diffusion-xl-base-1.0",
                        ]
                        url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/"
                        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
                        async with aiohttp.ClientSession() as sess:
                            for model in models:
                                try:
                                    payload = {"prompt": en_prompt or prompt}
                                    async with sess.post(url + model, headers=headers, json=payload,
                                                         timeout=aiohttp.ClientTimeout(total=90)) as resp:
                                        raw = await resp.read()
                                        if resp.status == 200 and raw:
                                            ct = (resp.headers.get("Content-Type") or "").lower()
                                            if "image" in ct:
                                                img_bytes = raw
                                            else:
                                                try:
                                                    j = await resp.json()
                                                    b64 = (j.get("result") or {}).get("image") if isinstance(j, dict) else None
                                                    if not b64 and isinstance(j, dict):
                                                        imgs = (j.get("result") or {}).get("images")
                                                        if imgs: b64 = imgs[0]
                                                    if b64:
                                                        img_bytes = base64.b64decode(b64)
                                                except Exception:
                                                    pass
                                            if img_bytes:
                                                provider = f"Cloudflare:{model.split('/')[-1]}"
                                                break
                                except Exception as e:
                                    errors.append(f"cf_http:{e}")
                    except Exception as e:
                        errors.append(f"cf_http_import:{e}")

            # 3) старый генератор (image_gen.generate_image_meta / generate_image)
            if not img_bytes:
                try:
                    from image_gen import generate_image_meta
                    for p in (en_prompt, prompt):
                        try:
                            res = await generate_image_meta(p, width=1024, height=1024)
                            if isinstance(res, tuple):
                                if len(res) >= 1: img_bytes = res[0]
                                if len(res) > 1 and res[1]: provider = res[1]
                                if len(res) > 2 and res[2]: elapsed = res[2]
                            else:
                                img_bytes = res
                            if img_bytes:
                                break
                        except Exception as e:
                            errors.append(str(e))
                except Exception as e:
                    errors.append(str(e))

            if not img_bytes:
                try:
                    from image_gen import generate_image
                    res = await generate_image(en_prompt, width=1024, height=1024)
                    if res:
                        img_bytes = res; provider = "image_gen"
                except Exception as e:
                    errors.append(str(e))

            # 4) Pollinations только как last resort
            if not img_bytes:
                try:
                    import urllib.parse, aiohttp
                    url = ("https://image.pollinations.ai/prompt/" +
                           urllib.parse.quote(en_prompt or prompt) + "?width=1024&height=1024&nologo=true")
                    async with aiohttp.ClientSession() as sess:
                        async with sess.get(url, timeout=aiohttp.ClientTimeout(total=60)) as resp:
                            if resp.status == 200:
                                img_bytes = await resp.read()
                                provider = "Pollinations"
                except Exception as e:
                    errors.append(f"pollinations:{e}")

            if not img_bytes:
                return _err("Не удалось сгенерировать картинку: " + (errors[-1] if errors else "провайдер недоступен"), 500)

            try:
                d = _ud(mm, uid)
                d["xp"] = int(d.get("xp", 0) or 0) + 1
                _v41_save_real(mm, uid, d)
                mm.add_my_image(uid, prompt)
            except Exception:
                pass

            return web.json_response({"ok": True,
                "image_b64": base64.b64encode(img_bytes).decode("utf-8"),
                "provider": str(provider or "AI"),
                "elapsed": float(elapsed or 0)})
        except Exception as e:
            return _err(str(e), 500)

    async def api_edit_photo(request):
        try:
            body = await request.json() if request.can_read_body else {}
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return _err("unauthorized", 401)
            uid = int(user["id"])
            img_b64 = str(body.get("image_b64", "")).strip()
            instruction = str(body.get("instruction", "")).strip()
            if not img_b64 or not instruction:
                return _err("нужно фото и инструкция")
            if not _v41_consume_request(mm, uid, amount=2):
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
                real_d, _ = _v41_real_user(mm, uid)
                real_d["xp"] = int(real_d.get("xp", 0) or 0) + 1
                try: mm.save_memory()
                except Exception: pass
            except Exception:
                pass
            return web.json_response({"ok": True,
                "image_b64": base64.b64encode(img_out).decode("utf-8"),
                "provider": str(provider or "AI"),
                "elapsed": float(elapsed or 0)})
        except Exception as e:
            return _err(str(e), 500)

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
        if uid != ADMIN_ID:
            try:
                if hasattr(mm, 'is_banned') and mm.is_banned(uid):
                    return _err('Ты забанен', 403)
                if hasattr(mm, 'is_muted') and mm.is_muted(uid):
                    return _err('Ты в муте', 403)
            except Exception:
                pass
        try:
            if not _v41_consume_request(mm, uid, amount=1):
                return _err('Лимит исчерпан. Крути рулетку в профиле!', 403)
        except Exception:
            pass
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
                try:
                    _len_s = str((mm.get_user_settings(uid) or {}).get("length") or "short").lower()
                    if _len_s == "short":
                        mt = 320
                    elif _len_s == "long":
                        mt = 900 if len(text) < 180 else 1200
                except Exception:
                    pass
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


    async def api_admin_applications(request):
        body = await _body_safe(request)
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        apps = _v41_get_applications(mm)
        pending = [a for a in apps if a.get("status") == "pending"]
        return web.json_response({"ok": True, "applications": apps[-100:], "pending": len(pending)})

    async def api_admin_application_action(request):
        body = await _body_safe(request)
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        app_id = str(body.get("app_id", "")).strip()
        action = str(body.get("action", "")).strip()
        note = str(body.get("note", "") or "")
        if not app_id or action not in ("approve", "reject"):
            return _err("Неверные параметры")
        apps = _v41_get_applications(mm)
        target = next((a for a in apps if a.get("id") == app_id), None)
        if not target:
            return _err("Заявка не найдена")
        if target.get("status") != "pending":
            return _err("Заявка уже обработана")
        target["processed"] = time.time()
        target["admin_note"] = note
        uid = int(target.get("uid", 0))
        item = target.get("item") or {}
        if action == "approve":
            target["status"] = "approved"
            if item.get("type") == "coins":
                _v41_add_coins(mm, uid, int(item.get("value", 0)))
                msg = f"Одобрено, начислено {item.get('value')} монет"
            elif item.get("type") == "vip":
                _v39_set_vip(mm, uid, int(item.get("value", 7)))
                msg = f"Одобрено, VIP на {item.get('value')} дн."
            else:
                msg = "Одобрено"
            try:
                await bot.send_message(uid, f"✅ Заявка <code>{app_id}</code> одобрена! {msg}", parse_mode="HTML")
            except Exception:
                pass
        else:
            target["status"] = "rejected"
            msg = "Отклонено"
            try:
                txt = f"❌ Заявка <code>{app_id}</code> отклонена."
                if note:
                    txt += f"\nПричина: {note}"
                await bot.send_message(uid, txt, parse_mode="HTML")
            except Exception:
                pass
        _v41_save_applications(mm, apps)
        return web.json_response({"ok": True, "message": msg})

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
        top_refs_raw = []
        for uid_k, d in users.items():
            try:
                if d.get("last_request_date") == today:
                    active_today += 1
                    requests_today += int(d.get("daily_requests", 0) or 0)
                if mm.is_premium(uid_k):
                    vip_active += 1
                refs_n = int(d.get("referrals", 0) or 0)
                total_refs += refs_n
                if d.get("banned"):
                    banned += 1
                if mm.is_muted(uid_k):
                    muted += 1
                if d.get("moderator"):
                    mods += 1
                xp_v = int(d.get("xp", 0) or 0)
                try:
                    lvl_v = get_level_progress(xp_v)[0]
                except Exception:
                    lvl_v = 1
                top_refs_raw.append({
                    "uid": int(uid_k),
                    "name": d.get("name") or d.get("username") or f"ID {uid_k}",
                    "username": str(d.get("username") or "").lstrip("@"),
                    "referrals": refs_n,
                    "xp": xp_v,
                    "level": lvl_v,
                    "rank": get_rank(lvl_v),
                    "vip": bool(mm.is_premium(uid_k)) if hasattr(mm, "is_premium") else False,
                })
            except Exception:
                pass
        top_refs_raw.sort(key=lambda x: (x["referrals"], x["xp"]), reverse=True)
        top_referrals = top_refs_raw[:10]
        try:
            import llm_router as lr_mod
            stats = lr_mod.router.get_stats_snapshot()
        except Exception:
            stats = {"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}}
        totals = stats.get("totals") or {}
        tin = int(totals.get("tokens_in", 0) or 0)
        tout = int(totals.get("tokens_out", 0) or 0)
        default_limit = 10
        try:
            default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            pass
        return web.json_response({"ok": True,
            "users_total": users_total, "vip_active": vip_active,
            "active_today": active_today, "requests_today": requests_today,
            "total_referrals": total_refs, "banned": banned, "muted": muted, "mods": mods,
            "stats": stats, "default_limit": default_limit,
            "tokens": {"in": tin, "out": tout, "total": tin + tout},
            "top_referrals": top_referrals})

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
            elif action == "coins_add":
                n = int(value or 50)
                _v41_add_coins(mm, uid, n)
                msg_out = f"+{n} монет"
            elif action == "coins_take":
                n = int(value or 50)
                _v41_add_coins(mm, uid, -n)
                msg_out = f"-{n} монет"
            elif action == "spin_reset":
                _d = _ud(mm, uid)
                _d.pop("last_spin_date", None)
                _save_mm(mm)
                msg_out = "Рулетка сброшена"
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

    async def api_shop_v39(request):
        try:
            body = await _body_safe(request)
            user = _get_auth_user(request, body, bot)
            if not user or not user.get("id"):
                return web.json_response({"ok": False, "error": "unauthorized"}, status=401)
            uid = int(user["id"])
            action = str(body.get("action", "list") or "list")
            d = _ud(mm, uid)

            if action == "buy_rubles_custom":
                try:
                    amount_rub = int(body.get("amount", 0) or 0)
                except Exception:
                    amount_rub = 0
                if amount_rub < 10:
                    return web.json_response({"ok": False, "error": "Минимум 10 ₽"}, status=400)
                if amount_rub > 50000:
                    return web.json_response({"ok": False, "error": "Максимум 50000 ₽"}, status=400)
                coins_amount = amount_rub * 2
                item = {"id": f"rub_custom_{amount_rub}", "type": "coins", "value": coins_amount,
                        "price": amount_rub, "currency": "rubles",
                        "title": f"{coins_amount} монет за {amount_rub} ₽",
                        "desc": f"Пополнение на {coins_amount} монет", "icon": "💰",
                        "badge": f"{amount_rub} ₽", "custom": True}
                app = _v41_create_application(mm, uid, item)
                try:
                    await bot.send_message(ADMIN_ID,
                        f"💸 <b>Заявка на пополнение (рубли)</b>\nID: <code>{app['id']}</code>\n"
                        f"Пользователь: <a href='tg://user?id={uid}'>ID {uid}</a>\n"
                        f"Сумма: {amount_rub} ₽ → {coins_amount} монет",
                        parse_mode="HTML")
                except Exception:
                    pass
                return web.json_response({"ok": True,
                    "message": f"Заявка на {amount_rub} ₽ ({coins_amount} монет) создана. ID: {app['id']}",
                    "application_id": app["id"], "amount_rub": amount_rub, "coins_amount": coins_amount})

            if action in ("buy_rubles", "buy"):
                item_id = str(body.get("item_id", "") or body.get("id", "") or "")
                pool = _V41_RUBLES_ITEMS if action == "buy_rubles" else (_V41_SHOP_ITEMS + _V41_RUBLES_ITEMS)
                item = next((x for x in pool if x["id"] == item_id), None)
                if not item:
                    return web.json_response({"ok": False, "error": "Товар не найден"}, status=400)
                if item.get("currency") == "rubles":
                    app = _v41_create_application(mm, uid, item)
                    try:
                        await bot.send_message(ADMIN_ID,
                            f"💸 <b>Заявка на покупку за рубли</b>\nID: <code>{app['id']}</code>\n"
                            f"Пользователь: <a href='tg://user?id={uid}'>ID {uid}</a>\n"
                            f"Товар: {item['title']}\nЦена: {item['price']} ₽",
                            parse_mode="HTML")
                    except Exception:
                        pass
                    return web.json_response({"ok": True,
                        "message": f"Заявка создана. Админ свяжется с вами. ID: {app['id']}",
                        "application_id": app["id"]})
                bal = int(d.get("coins", d.get("balance", 0)) or 0)
                price = int(item["price"])
                if bal < price:
                    return web.json_response({"ok": False, "error": f"Недостаточно монет: нужно {price}, у тебя {bal}"}, status=400)
                d["coins"] = bal - price
                d["balance"] = d["coins"]
                _v41_save_real(mm, uid, d)
                if item["type"] == "vip":
                    _v39_set_vip(mm, uid, int(item["value"]))
                    msg = f"💎 VIP на {item['value']} дн. активирован!"
                else:
                    d = _ud(mm, uid)
                    d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + int(item["value"])
                    _v41_save_real(mm, uid, d)
                    msg = f"⚡ +{item['value']} запросов начислено!"
                try:
                    mm.admin_log(f"Shop: {uid} купил {item['id']} за {price} монет")
                except Exception:
                    pass
                return web.json_response({"ok": True, "message": msg, "balance": int(_ud(mm, uid).get("coins", 0) or 0)})

            bal = int(d.get("coins", d.get("balance", 0)) or 0)
            return web.json_response({
                "ok": True,
                "balance": bal,
                "coins": bal,
                "vip": _v39_is_vip(mm, uid),
                "premium_until": d.get("premium_until") or "",
                "spin_available": _v41_spin_available(mm, uid),
                "items": _V41_SHOP_ITEMS,
                "rubles_items": _V41_RUBLES_ITEMS,
                "custom_rate": {"coins_per_ruble": 2, "min_rub": 10, "max_rub": 50000},
            })
        except Exception as e:
            return web.json_response({"ok": False, "error": str(e)}, status=500)

    async def api_admin_tokens(request):
        body = await _body_safe(request)
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        try:
            import llm_router as lr_mod
            stats = lr_mod.router.get_stats_snapshot()
        except Exception:
            stats = {"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}}
        providers = stats.get("providers") or []
        totals = stats.get("totals") or {}
        tin = int(totals.get("tokens_in", 0) or 0)
        tout = int(totals.get("tokens_out", 0) or 0)
        day_in = sum(int(p.get("tokens_in", 0) or 0) for p in providers)
        day_out = sum(int(p.get("tokens_out", 0) or 0) for p in providers)
        day_calls = sum(int(p.get("day_calls", 0) or 0) for p in providers)
        return web.json_response({
            "ok": True,
            "tokens": {
                "in": tin, "out": tout, "total": tin + tout,
                "day_in": day_in, "day_out": day_out, "day_total": day_in + day_out,
                "day_calls": day_calls,
            },
            "providers": providers,
        })

    async def api_admin_top_refs(request):
        body = await _body_safe(request)
        if not await _auth_admin(request, body):
            return _err("forbidden", 403)
        out = []
        for uid_k, d in mm.memory.items():
            try:
                refs_n = int(d.get("referrals", 0) or 0)
                xp_v = int(d.get("xp", 0) or 0)
                try:
                    lvl_v = get_level_progress(xp_v)[0]
                except Exception:
                    lvl_v = 1
                out.append({
                    "uid": int(uid_k),
                    "name": d.get("name") or d.get("username") or f"ID {uid_k}",
                    "username": str(d.get("username") or "").lstrip("@"),
                    "referrals": refs_n,
                    "xp": xp_v,
                    "level": lvl_v,
                    "rank": get_rank(lvl_v),
                    "vip": bool(mm.is_premium(uid_k)) if hasattr(mm, "is_premium") else False,
                })
            except Exception:
                pass
        out.sort(key=lambda x: (x["referrals"], x["xp"]), reverse=True)
        return web.json_response({"ok": True, "top": out[:20], "total_users": len(mm.memory)})

    app.router.add_get("/app", page_app)
    app.router.add_get("/api/miniapp/history", api_history)
    app.router.add_post("/api/miniapp/history", api_history)
    app.router.add_get("/api/miniapp/global_chat", api_global_chat)
    app.router.add_post("/api/miniapp/global_chat", api_global_chat)
    app.router.add_post("/api/miniapp/settings", api_settings)
    app.router.add_post("/api/miniapp/toggle_voice", api_toggle_voice)
    app.router.add_post("/api/miniapp/toggle_vipmode", api_toggle_vipmode)
    app.router.add_post("/api/miniapp/clear_topic", api_clear_topic)
    app.router.add_post("/api/miniapp/spin", api_spin)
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
    for route, handler in (
        ("/api/miniapp/admin/overview", api_admin_overview),
        ("/api/miniapp/admin/user", api_admin_user),
        ("/api/miniapp/admin/user_action", api_admin_user_action),
        ("/api/miniapp/admin/promos", api_admin_promos),
        ("/api/miniapp/admin/promo_add", api_admin_promo_add),
        ("/api/miniapp/admin/promo_del", api_admin_promo_del),
        ("/api/miniapp/admin/broadcast", api_admin_broadcast),
        ("/api/miniapp/admin/moderation", api_admin_moderation),
        ("/api/miniapp/admin/mods", api_admin_mods),
        ("/api/miniapp/admin/mod_add", api_admin_mod_add),
        ("/api/miniapp/admin/mod_del", api_admin_mod_del),
        ("/api/miniapp/admin/ai_settings", api_admin_ai_settings),
        ("/api/miniapp/admin/ai_set_model", api_admin_ai_set_model),
        ("/api/miniapp/admin/ai_set_limit", api_admin_ai_set_limit),
        ("/api/miniapp/admin/ai_set_prompt", api_admin_ai_set_prompt),
        ("/api/miniapp/admin/ai_reset_prompt", api_admin_ai_reset_prompt),
        ("/api/miniapp/admin/diag_llm", api_admin_diag_llm),
        ("/api/miniapp/admin/diag_reset", api_admin_diag_reset),
        ("/api/miniapp/admin/diag_db", api_admin_diag_db),
        ("/api/miniapp/admin/backups", api_admin_backups),
        ("/api/miniapp/admin/backup_create", api_admin_backup_create),
        ("/api/miniapp/admin/backup_restore", api_admin_backup_restore),
        ("/api/miniapp/admin/stopwords", api_admin_stopwords),
        ("/api/miniapp/admin/stopword_add", api_admin_stopword_add),
        ("/api/miniapp/admin/stopword_del", api_admin_stopword_del),
        ("/api/miniapp/admin/economy", api_admin_economy),
        ("/api/miniapp/admin/economy_set", api_admin_economy_set),
        ("/api/miniapp/admin/content", api_admin_content),
        ("/api/miniapp/admin/banner_set", api_admin_banner_set),
        ("/api/miniapp/admin/quote_set", api_admin_quote_set),
        ("/api/miniapp/admin/reports", api_admin_reports),
        ("/api/miniapp/admin/action_log", api_admin_action_log),
        ("/api/miniapp/admin/logs", api_admin_logs),
    ):
        app.router.add_post(route, handler)

    # V39 user + foreign topics + staff + promo + avatar
    for route, handler in (
        ("/api/miniapp/online_users", api_online_users_v39),
        ("/api/miniapp/online", api_online_users_v39),
        ("/api/miniapp/heartbeat", api_heartbeat_v39),
        ("/api/miniapp/profile", api_profile_v39),
        ("/api/miniapp/user_card", api_user_card_v39),
        ("/api/miniapp/user_topics", api_user_topics_v39),
        ("/api/miniapp/user_topic_view", api_user_topic_view_v39),
        ("/api/miniapp/staff_action", api_staff_action_v39),
        ("/api/miniapp/promo", api_promo_v39),
    ):
        app.router.add_get(route, handler)
        app.router.add_post(route, handler)
    app.router.add_get("/api/miniapp/bot_avatar", api_bot_avatar_v39)
    app.router.add_get("/api/miniapp/shop", api_shop_v39)
    app.router.add_post("/api/miniapp/shop", api_shop_v39)
    app.router.add_get("/api/miniapp/admin/tokens", api_admin_tokens)
    app.router.add_post("/api/miniapp/admin/tokens", api_admin_tokens)
    app.router.add_get("/api/miniapp/admin/top_refs", api_admin_top_refs)
    app.router.add_post("/api/miniapp/admin/top_refs", api_admin_top_refs)
    # Applications (rubles shop)
    app.router.add_get("/api/miniapp/admin/applications", api_admin_applications)
    app.router.add_post("/api/miniapp/admin/applications", api_admin_applications)
    app.router.add_get("/api/miniapp/admin/application_action", api_admin_application_action)
    app.router.add_post("/api/miniapp/admin/application_action", api_admin_application_action)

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



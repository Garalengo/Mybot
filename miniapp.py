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
    if init_data and ("hash=guest" in init_data or "hash%3Dguest" in init_data):
        try:
            _pairs = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
            _u = _pairs.get("user")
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

# === CORE ONLINE & LIMIT HELPERS START ===
ONLINE_WINDOW = 120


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


def _online_users_info(mm):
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
            ts = float(v or 0)
            if now - ts > ONLINE_WINDOW:
                continue
            uid = int(k)
            u = {}
            try:
                u = mm.peek_user(uid) or mm.get_user_data(uid) or {}
            except Exception:
                u = {}
            xp = int(u.get("xp", 0) or 0)
            level, prog, need_step, need_next, pct = get_level_progress(xp)
            rank = get_rank(level)
            vip = False
            try:
                vip = bool(mm.is_premium(uid))
            except Exception:
                vip = bool(u.get("premium_until"))
            uname = (u.get("username") or "").lstrip("@")
            name = u.get("name") or (("@" + uname) if uname else f"ID {uid}")
            is_adm = (uid == ADMIN_ID)
            is_mod = bool(_is_moderator(mm, uid) and not is_adm)
            out.append({
                "uid": uid,
                "name": name,
                "username": uname,
                "level": level,
                "rank": rank,
                "vip": vip,
                "is_admin": is_adm,
                "is_mod": is_mod,
                "badges": _role_badges(mm, uid, vip=vip),
                "last_seen": int(now - ts),
            })
        except Exception:
            pass
    out.sort(key=lambda x: (not x["is_admin"], not x["is_mod"], not x["vip"], -x["level"], x["uid"]))
    return out


def _enrich_global_msg(mm, m):
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    u = {}
    try:
        u = mm.get_user_data(uid) or {}
    except Exception:
        u = {}
    xp = int(u.get("xp", 0) or 0)
    level, prog, need_step, need_next, pct = get_level_progress(xp)
    rank = get_rank(level)
    vip = False
    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        vip = bool(u.get("premium_until"))
    is_admin = (uid == ADMIN_ID)
    is_mod = bool(_is_moderator(mm, uid) and not is_admin)
    muted = False
    banned = False
    try:
        muted = bool(mm.is_muted(uid))
        banned = bool(mm.is_banned(uid))
    except Exception:
        pass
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
    out["muted"] = muted
    out["banned"] = banned
    return out


def _can_spend(mm, uid, amount=1):
    try:
        ok = bool(mm.check_and_increment_limit(uid, amount=amount))
    except Exception:
        ok = True
    if uid == ADMIN_ID:
        return True
    try:
        if mm.is_premium(uid):
            return True
    except Exception:
        pass
    return ok


# === CORE ONLINE & LIMIT HELPERS END ===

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
<script src="/telegram-web-app.js"></script>
<style>
  :root {
    --bg: #07070f;
    --bg2: #101024;
    --card: rgba(20, 20, 36, 0.82);
    --card2: rgba(30, 30, 54, 0.88);
    --glass: rgba(255,255,255,0.06);
    --border: rgba(255,255,255,0.10);
    --accent: #8b5cf6;
    --accent2: #ec4899;
    --accent3: #06b6d4;
    --gold: #fbbf24;
    --text: #f8fafc;
    --muted: #94a3b8;
    --ok: #22c55e;
    --warn: #f59e0b;
    --err: #ef4444;
    --radius: 18px;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin: 0; padding: 0; height: 100%; }
  body {
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, system-ui, sans-serif;
    display: flex; flex-direction: column; height: 100vh; overflow: hidden;
    position: relative;
  }
  /* Aurora background */
  body::before, body::after {
    content: ""; position: fixed; inset: -30%; z-index: -2; pointer-events: none;
    background:
      radial-gradient(circle at 20% 20%, rgba(139,92,246,.28), transparent 42%),
      radial-gradient(circle at 80% 10%, rgba(236,72,153,.22), transparent 40%),
      radial-gradient(circle at 50% 90%, rgba(6,182,212,.18), transparent 45%);
    animation: auroraMove 16s ease-in-out infinite alternate;
  }
  body::after {
    background:
      radial-gradient(circle at 70% 40%, rgba(236,72,153,.12), transparent 35%),
      radial-gradient(circle at 20% 80%, rgba(139,92,246,.15), transparent 40%);
    animation-duration: 22s; animation-direction: alternate-reverse;
  }
  @keyframes auroraMove {
    0% { transform: translate3d(0,0,0) scale(1); }
    100% { transform: translate3d(3%, -3%, 0) scale(1.08); }
  }

  .ico { width: 18px; height: 18px; fill: currentColor; vertical-align: middle; flex-shrink: 0; display: inline-block; }
  .ico-sm { width: 14px; height: 14px; }
  .ico-lg { width: 22px; height: 22px; }
  .ico-xl { width: 28px; height: 28px; }

  /* Topbar */
  .topbar {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    padding: 10px 12px;
    background: rgba(10,10,20,.82);
    backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--border);
    flex-shrink: 0; z-index: 40;
  }
  .brand {
    display: flex; align-items: center; gap: 7px;
    font-weight: 900; font-size: 16px; letter-spacing: -0.02em;
    background: linear-gradient(90deg, #fff, #c4b5fd, #f472b6);
    -webkit-background-clip: text; background-clip: text; color: transparent;
  }
  .brand-bolt { color: #a78bfa; filter: drop-shadow(0 0 8px rgba(167,139,250,.8)); animation: boltPulse 2.2s infinite; }
  @keyframes boltPulse { 0%,100% { transform: scale(1); opacity: .9; } 50% { transform: scale(1.12); opacity: 1; } }

  .top-pills { display: flex; align-items: center; gap: 6px; }
  .pill {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 11px; font-weight: 700; padding: 4px 9px; border-radius: 999px;
    background: rgba(255,255,255,.06); border: 1px solid var(--border);
    color: var(--text); white-space: nowrap;
  }
  .pill.online { border-color: rgba(34,197,94,.45); color: #86efac; background: rgba(34,197,94,.12); }
  .pill.vip { border-color: rgba(251,191,36,.55); color: #fde68a; background: linear-gradient(135deg, rgba(251,191,36,.18), rgba(236,72,153,.16)); }
  .pill.owner { border-color: rgba(251,191,36,.65); color: #fef08a; background: rgba(251,191,36,.15); }
  .dot-live { width: 7px; height: 7px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 10px var(--ok); animation: dotPulse 1.6s infinite; }
  @keyframes dotPulse { 0%,100% { transform: scale(1); opacity: 1; } 50% { transform: scale(1.35); opacity: .55; } }

  /* Content */
  .content { flex: 1; overflow-y: auto; padding: 12px 12px 132px; scroll-behavior: smooth; }
  .tab-page { display: none; max-width: 580px; margin: 0 auto; }
  .tab-page.active { display: block; animation: tabIn .28s cubic-bezier(.22,1,.36,1); }
  @keyframes tabIn { from { opacity: 0; transform: translateY(10px) scale(.99); } to { opacity: 1; transform: none; } }

  /* Cards */
  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: var(--radius); padding: 14px; margin-bottom: 12px;
    backdrop-filter: blur(14px);
    box-shadow: 0 8px 28px rgba(0,0,0,.28);
    position: relative; overflow: hidden;
  }
  .card::before {
    content: ""; position: absolute; inset: 0 0 auto 0; height: 1px;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,.25), transparent);
  }
  .card-title {
    display: flex; align-items: center; gap: 7px;
    font-size: 12px; font-weight: 800; color: var(--muted);
    text-transform: uppercase; letter-spacing: .08em; margin-bottom: 11px;
  }
  .grid2 { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
  .grid3 { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
  .stat {
    background: var(--card2); border: 1px solid var(--border); border-radius: 14px;
    padding: 11px 12px; min-width: 0; transition: transform .15s, border-color .15s;
  }
  .stat:active { transform: scale(.97); }
  .stat-label { display: flex; align-items: center; gap: 5px; font-size: 11px; color: var(--muted); font-weight: 600; }
  .stat-val { font-size: 19px; font-weight: 900; margin-top: 4px; overflow-wrap: anywhere; }
  .stat-sub { font-size: 10px; color: var(--muted); margin-top: 2px; }

  .bar-wrap { height: 10px; background: rgba(255,255,255,.08); border-radius: 999px; overflow: hidden; margin: 9px 0 6px; position: relative; }
  .bar-fill {
    height: 100%; border-radius: 999px;
    background: linear-gradient(90deg, #8b5cf6, #ec4899, #06b6d4);
    background-size: 200% 100%;
    animation: barShimmer 2.6s linear infinite;
    box-shadow: 0 0 12px rgba(139,92,246,.65);
    transition: width .5s cubic-bezier(.22,1,.36,1);
  }
  @keyframes barShimmer { 0% { background-position: 0% 50%; } 100% { background-position: 200% 50%; } }
  .row { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; color: var(--muted); }

  /* Buttons */
  button {
    border: 1px solid var(--border); border-radius: 13px; padding: 11px 12px;
    font-size: 13px; font-weight: 700; color: #fff;
    background: linear-gradient(135deg, #252540, #18182a);
    cursor: pointer; display: inline-flex; align-items: center; justify-content: center; gap: 7px;
    transition: transform .12s ease, filter .18s ease, box-shadow .18s ease;
    font-family: inherit;
  }
  button:active { transform: scale(.96); }
  button.primary {
    background: linear-gradient(135deg, #7c3aed, #ec4899);
    border: 0; box-shadow: 0 6px 20px rgba(139,92,246,.4);
  }
  button.ok {
    background: linear-gradient(135deg, #15803d, #065f46);
    border-color: rgba(34,197,94,.45); box-shadow: 0 4px 14px rgba(34,197,94,.22);
  }
  button.danger {
    background: linear-gradient(135deg, #991b1b, #450a0a);
    border-color: rgba(239,68,68,.45);
  }
  button.gold {
    background: linear-gradient(135deg, #d97706, #ec4899);
    border: 0; box-shadow: 0 6px 18px rgba(251,191,36,.35);
  }
  button.sm { padding: 7px 10px; font-size: 11.5px; border-radius: 10px; gap: 5px; }
  button.xs { padding: 5px 8px; font-size: 10.5px; border-radius: 8px; gap: 4px; }
  button:disabled { opacity: .5; pointer-events: none; }

  /* Inputs */
  input, textarea, select {
    width: 100%; background: rgba(10,10,20,.85); color: var(--text);
    border: 1px solid var(--border); border-radius: 13px;
    padding: 11px 13px; font-size: 14px; outline: none; font-family: inherit;
    transition: border-color .2s, box-shadow .2s;
  }
  input:focus, textarea:focus, select:focus {
    border-color: #a78bfa; box-shadow: 0 0 0 3px rgba(139,92,246,.22);
  }
  textarea { resize: vertical; min-height: 74px; }

  /* Badges */
  .badge {
    display: inline-flex; align-items: center; gap: 4px;
    font-size: 10px; font-weight: 800; padding: 3px 8px; border-radius: 999px;
    border: 1px solid var(--border); vertical-align: middle;
  }
  .badge.owner { background: rgba(251,191,36,.16); color: #fde68a; border-color: rgba(251,191,36,.5); }
  .badge.mod { background: rgba(34,197,94,.16); color: #86efac; border-color: rgba(34,197,94,.45); }
  .badge.vip { background: rgba(168,85,247,.2); color: #e9d5ff; border-color: rgba(168,85,247,.5); }
  .badge.free { background: rgba(148,163,184,.12); color: #cbd5e1; border-color: rgba(148,163,184,.3); }
  .badge.warn { background: rgba(245,158,11,.18); color: #fcd34d; border-color: rgba(245,158,11,.45); }
  .badge.ban { background: rgba(239,68,68,.18); color: #fca5a5; border-color: rgba(239,68,68,.5); }

  /* Chat */
  .chips { display: flex; gap: 7px; overflow-x: auto; margin-bottom: 9px; padding-bottom: 2px; scrollbar-width: none; }
  .chips::-webkit-scrollbar, .topic-bar::-webkit-scrollbar { display: none; }
  .chip {
    display: inline-flex; align-items: center; gap: 5px;
    font-size: 11.5px; font-weight: 700; padding: 6px 11px; border-radius: 999px;
    background: rgba(139,92,246,.14); border: 1px solid rgba(139,92,246,.32);
    color: #ddd6fe; cursor: pointer; white-space: nowrap; flex-shrink: 0;
    transition: transform .12s, background .2s;
  }
  .chip:active { transform: scale(.95); }
  .chip.active { background: linear-gradient(135deg, #7c3aed, #ec4899); color: #fff; border-color: transparent; }

  .topic-bar { display: flex; gap: 6px; overflow-x: auto; margin-bottom: 11px; scrollbar-width: none; }

  .chat-list { display: flex; flex-direction: column; gap: 11px; margin-bottom: 12px; }
  .msg {
    max-width: 92%; padding: 11px 14px; border-radius: 18px;
    font-size: 14px; line-height: 1.48; white-space: pre-wrap; word-break: break-word;
    position: relative; animation: msgIn .22s cubic-bezier(.22,1,.36,1);
  }
  @keyframes msgIn { from { opacity: 0; transform: translateY(8px) scale(.98); } to { opacity: 1; transform: none; } }
  .msg.user {
    align-self: flex-end;
    background: linear-gradient(135deg, #4f46e5, #9333ea);
    border-bottom-right-radius: 5px;
    box-shadow: 0 6px 20px rgba(99,102,241,.28);
  }
  .msg.bot {
    align-self: flex-start;
    background: var(--card2); border: 1px solid var(--border);
    border-bottom-left-radius: 5px;
  }
  .msg.bot img, .msg.user img { max-width: 100%; border-radius: 12px; margin-top: 8px; display: block; }
  .msg blockquote {
    border-left: 3px solid #a78bfa; padding: 5px 9px; margin: 6px 0;
    background: rgba(139,92,246,.12); border-radius: 8px; color: #e9d5ff;
  }
  .msg-meta { display: flex; align-items: center; gap: 8px; font-size: 10px; color: var(--muted); margin-top: 7px; }
  .msg-copy {
    background: rgba(255,255,255,.07); border: 1px solid var(--border);
    color: var(--muted); font-size: 10px; padding: 2px 7px; border-radius: 6px; cursor: pointer;
  }

  /* Typing dots */
  .typing-dots { display: inline-flex; gap: 4px; align-items: center; height: 18px; }
  .typing-dots span {
    width: 6px; height: 6px; border-radius: 50%; background: #a78bfa;
    animation: dotBounce 1.2s infinite ease-in-out;
  }
  .typing-dots span:nth-child(2) { animation-delay: .15s; background: #ec4899; }
  .typing-dots span:nth-child(3) { animation-delay: .3s; background: #06b6d4; }
  @keyframes dotBounce { 0%,80%,100% { transform: scale(.6); opacity: .4; } 40% { transform: scale(1.15) translateY(-3px); opacity: 1; } }

  /* Global chat */
  .g-msg {
    background: var(--card2); border: 1px solid var(--border);
    border-radius: 16px; padding: 11px 13px; margin-bottom: 9px;
    animation: msgIn .22s ease; transition: border-color .2s, transform .15s;
  }
  .g-msg.me { border-color: rgba(139,92,246,.55); background: rgba(139,92,246,.12); }
  .g-head {
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-bottom: 6px; cursor: pointer;
  }
  .g-user { display: flex; align-items: center; gap: 8px; min-width: 0; }
  .avatar {
    width: 34px; height: 34px; border-radius: 50%; flex: 0 0 34px;
    display: flex; align-items: center; justify-content: center;
    font-weight: 900; font-size: 14px; color: #fff;
    background: linear-gradient(135deg, #7c3aed, #ec4899);
    box-shadow: 0 3px 10px rgba(139,92,246,.35);
  }
  .g-name { font-weight: 800; color: #f1f5f9; display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
  .g-time { color: var(--muted); font-size: 10px; white-space: nowrap; }
  .g-text { font-size: 13.5px; line-height: 1.45; white-space: pre-wrap; word-break: break-word; }

  /* Mod action bar */
  .mod-bar { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 9px; padding-top: 8px; border-top: 1px dashed rgba(255,255,255,.1); }

  /* Modals */
  .modal-overlay {
    position: fixed; inset: 0; background: rgba(3,3,10,.78);
    backdrop-filter: blur(8px); z-index: 200;
    display: none; align-items: center; justify-content: center; padding: 12px;
  }
  .modal-overlay.show { display: flex; animation: overlayIn .2s ease; }
  @keyframes overlayIn { from { opacity: 0; } to { opacity: 1; } }
  .modal-box {
    background: linear-gradient(180deg, #16162a, #0f0f1e);
    border: 1px solid rgba(255,255,255,.14);
    border-radius: 22px; width: 100%; max-width: 540px;
    max-height: 88vh; overflow-y: auto; padding: 16px;
    box-shadow: 0 24px 64px rgba(0,0,0,.65), 0 0 0 1px rgba(139,92,246,.18);
    animation: modalPop .28s cubic-bezier(.22,1,.36,1);
  }
  @keyframes modalPop { from { opacity: 0; transform: scale(.92) translateY(14px); } to { opacity: 1; transform: none; } }
  .modal-head {
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 12px; font-weight: 900; font-size: 16px; gap: 8px;
  }
  .modal-close {
    background: rgba(255,255,255,.08); border: 1px solid var(--border);
    color: #fff; border-radius: 10px; padding: 6px 10px; font-size: 12px; cursor: pointer;
  }

  /* Shop FAB */
  .shop-fab {
    position: fixed; right: 12px; bottom: 70px; z-index: 45;
    padding: 11px 16px; border-radius: 999px; border: 0;
    background: linear-gradient(135deg, #f59e0b, #ec4899, #8b5cf6);
    background-size: 200% 200%;
    animation: fabGrad 4s ease infinite, fabFloat 3s ease-in-out infinite;
    color: #fff; font-weight: 900; font-size: 13px;
    box-shadow: 0 8px 24px rgba(236,72,153,.5), 0 0 0 1px rgba(255,255,255,.18) inset;
  }
  @keyframes fabGrad { 0%,100% { background-position: 0% 50%; } 50% { background-position: 100% 50%; } }
  @keyframes fabFloat { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-4px); } }

  /* Bottom nav */
  .bottom-nav {
    position: fixed; bottom: 0; left: 0; right: 0; height: 62px;
    background: rgba(10,10,20,.94); backdrop-filter: blur(16px);
    border-top: 1px solid var(--border);
    display: flex; z-index: 50;
  }
  .nav-btn {
    flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 2px; background: none; border: 0; color: var(--muted); font-size: 9.5px; font-weight: 800;
    border-radius: 0; padding: 0; min-width: 0; position: relative;
    transition: color .2s;
  }
  .nav-btn.active { color: #e9d5ff; }
  .nav-btn.active::before {
    content: ""; position: absolute; top: 0; width: 28px; height: 3px; border-radius: 0 0 4px 4px;
    background: linear-gradient(90deg, #8b5cf6, #ec4899);
    box-shadow: 0 0 12px #8b5cf6;
  }
  .nav-btn .ico { width: 20px; height: 20px; transition: transform .2s; }
  .nav-btn.active .ico { transform: translateY(-1px) scale(1.12); color: #c4b5fd; }

  /* Input bars */
  .chat-input-bar, .global-input-bar {
    position: fixed; bottom: 62px; left: 0; right: 0;
    background: rgba(10,10,20,.94); backdrop-filter: blur(14px);
    border-top: 1px solid var(--border);
    padding: 8px 10px; display: none; gap: 8px; align-items: flex-end; z-index: 42;
  }
  .chat-input-bar textarea, .global-input-bar textarea {
    min-height: 40px; max-height: 100px; padding: 9px 12px; border-radius: 14px;
  }

  /* Toast */
  .toast {
    display: none; position: fixed; left: 50%; bottom: 132px; transform: translateX(-50%) translateY(10px);
    background: linear-gradient(135deg, #1f1f38, #16162a); color: #fff;
    padding: 10px 16px; border-radius: 14px; font-size: 12.5px; font-weight: 700;
    border: 1px solid rgba(139,92,246,.45); z-index: 300; max-width: 90%;
    text-align: center; box-shadow: 0 10px 30px rgba(0,0,0,.5);
    opacity: 0; transition: opacity .2s, transform .2s;
    align-items: center; gap: 8px;
  }
  .toast.show { display: flex; opacity: 1; transform: translateX(-50%) translateY(0); }

  /* Confetti burst */
  .spark {
    position: fixed; width: 8px; height: 8px; border-radius: 2px; pointer-events: none; z-index: 400;
    animation: sparkFly .8s ease-out forwards;
  }
  @keyframes sparkFly {
    0% { opacity: 1; transform: translate(0,0) rotate(0deg) scale(1); }
    100% { opacity: 0; transform: translate(var(--dx), var(--dy)) rotate(220deg) scale(.3); }
  }

  .list-item {
    background: var(--card2); border: 1px solid var(--border);
    border-radius: 13px; padding: 10px 12px; margin-bottom: 8px; font-size: 12.5px;
  }
  .flex { display: flex; gap: 8px; align-items: center; }
  .flex > * { flex: 1; }
  .row-btns { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .muted { color: var(--muted); font-size: 12px; }
  .err-txt { color: #fca5a5; font-size: 12px; }
  .ok-txt { color: #86efac; font-size: 12px; }
  .promo-hero {
    display: flex; align-items: center; gap: 12px; margin-bottom: 12px;
    padding: 12px; border-radius: 16px;
    background: linear-gradient(135deg, rgba(251,191,36,.14), rgba(236,72,153,.14));
    border: 1px solid rgba(251,191,36,.3);
  }
  .shop-card {
    background: var(--card2); border: 1px solid var(--border); border-radius: 15px;
    padding: 13px; display: flex; flex-direction: column; gap: 8px;
    transition: transform .15s, border-color .2s;
  }
  .shop-card:active { transform: scale(.97); }
  .shop-card.vip { border-color: rgba(251,191,36,.4); background: linear-gradient(160deg, rgba(251,191,36,.1), rgba(30,30,54,.9)); }
  .switch {
    width: 46px; height: 26px; border-radius: 999px; background: rgba(255,255,255,.12);
    position: relative; cursor: pointer; transition: background .2s; border: 1px solid var(--border);
  }
  .switch.on { background: linear-gradient(135deg, #7c3aed, #ec4899); border-color: transparent; }
  .switch::after {
    content: ""; position: absolute; top: 2px; left: 2px; width: 20px; height: 20px;
    border-radius: 50%; background: #fff; transition: transform .2s cubic-bezier(.22,1,.36,1);
    box-shadow: 0 2px 6px rgba(0,0,0,.4);
  }
  .switch.on::after { transform: translateX(20px); }
  pre { white-space: pre-wrap; font-size: 11px; max-height: 260px; overflow: auto; background: rgba(0,0,0,.35); padding: 10px; border-radius: 12px; }
</style>
</head>
<body>

<!-- SVG SPRITE ICONS -->
<svg style="display:none" xmlns="http://www.w3.org/2000/svg">
  <symbol id="ic-bolt" viewBox="0 0 24 24"><path d="M13 2L3 14h7l-1 8 10-12h-7l1-8z"/></symbol>
  <symbol id="ic-chat" viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></symbol>
  <symbol id="ic-globe" viewBox="0 0 24 24"><path d="M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20zm6.93 6h-2.95a15.65 15.65 0 0 0-1.38-3.56A8.03 8.03 0 0 1 18.93 8zM12 4c.83 1.2 1.48 2.53 1.91 4h-3.82c.43-1.47 1.08-2.8 1.91-4zM4.26 14a7.82 7.82 0 0 1 0-4h3.38a16.5 16.5 0 0 0 0 4H4.26zm.81 2h2.95c.32 1.25.78 2.45 1.38 3.56A7.99 7.99 0 0 1 5.07 16zm2.95-8H5.07a7.99 7.99 0 0 1 4.33-3.56A15.65 15.65 0 0 0 8.02 8zM12 20c-.83-1.2-1.48-2.53-1.91-4h3.82c-.43 1.47-1.08 2.8-1.91 4zm2.34-6H9.66a14.7 14.7 0 0 1 0-4h4.68a14.7 14.7 0 0 1 0 4zm.26 5.56c.6-1.11 1.06-2.31 1.38-3.56h2.95a8.03 8.03 0 0 1-4.33 3.56zM16.36 14a16.5 16.5 0 0 0 0-4h3.38a7.82 7.82 0 0 1 0 4h-3.38z"/></symbol>
  <symbol id="ic-palette" viewBox="0 0 24 24"><path d="M12 2a10 10 0 0 0 0 20c1.66 0 3-1.34 3-3 0-.78-.3-1.49-.78-2.02-.46-.52-.72-1.2-.72-1.98a3 3 0 0 1 3-3h2.5A4 4 0 0 0 23 8c0-3.31-4.92-6-11-6zm-5.5 9A1.5 1.5 0 1 1 8 9.5 1.5 1.5 0 0 1 6.5 11zm3-4A1.5 1.5 0 1 1 11 5.5 1.5 1.5 0 0 1 9.5 7zm5 0A1.5 1.5 0 1 1 16 5.5 1.5 1.5 0 0 1 14.5 7zm3 4A1.5 1.5 0 1 1 19 9.5 1.5 1.5 0 0 1 17.5 11z"/></symbol>
  <symbol id="ic-user" viewBox="0 0 24 24"><path d="M12 12a5 5 0 1 0 0-10 5 5 0 0 0 0 10zm0 2c-4.42 0-8 2.24-8 5v1h16v-1c0-2.76-3.58-5-8-5z"/></symbol>
  <symbol id="ic-settings" viewBox="0 0 24 24"><path d="M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58a.49.49 0 0 0 .12-.61l-1.92-3.32a.49.49 0 0 0-.59-.22l-2.39.96a7.03 7.03 0 0 0-1.62-.94l-.36-2.54a.48.48 0 0 0-.48-.41h-3.84a.48.48 0 0 0-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96a.49.49 0 0 0-.59.22L2.74 8.87a.48.48 0 0 0 .12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58a.49.49 0 0 0-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32a.49.49 0 0 0-.12-.61l-2.01-1.58zM12 15.6A3.6 3.6 0 1 1 12 8.4a3.6 3.6 0 0 1 0 7.2z"/></symbol>
  <symbol id="ic-cart" viewBox="0 0 24 24"><path d="M7 18c-1.1 0-1.99.9-1.99 2S5.9 22 7 22s2-.9 2-2-.9-2-2-2zM1 2v2h2l3.6 7.59-1.35 2.45c-.16.28-.25.61-.25.96 0 1.1.9 2 2 2h12v-2H7.42c-.14 0-.25-.11-.25-.25l.03-.12.9-1.63h7.45c.75 0 1.41-.41 1.75-1.03l3.58-6.49A1 1 0 0 0 20 4H5.21l-.94-2H1zm16 16c-1.1 0-1.99.9-1.99 2s.89 2 1.99 2 2-.9 2-2-.9-2-2-2z"/></symbol>
  <symbol id="ic-gem" viewBox="0 0 24 24"><path d="M6 3h12l4 6-10 12L2 9l4-6zm.5 2L4.2 8.5h4.3L9 5H6.5zm4.5 0l-.5 3.5h4L14 5h-3zM5.7 10.5L12 18l6.3-7.5H5.7zM15 5l.5 3.5h4.3L17.5 5H15z"/></symbol>
  <symbol id="ic-crown" viewBox="0 0 24 24"><path d="M2 19h20v2H2v-2zm1-11l4.5 4L12 5l4.5 7L21 8l-1.5 8h-15L3 8z"/></symbol>
  <symbol id="ic-shield" viewBox="0 0 24 24"><path d="M12 2L4 5v6.09c0 5.05 3.41 9.76 8 10.91 4.59-1.15 8-5.86 8-10.91V5l-8-3z"/></symbol>
  <symbol id="ic-fire" viewBox="0 0 24 24"><path d="M13.5.67s.74 2.65.74 4.8c0 2.06-1.35 3.73-3.41 3.73-2.07 0-3.63-1.67-3.63-3.73l.03-.36C5.21 7.51 4 10.62 4 14c0 4.42 3.58 8 8 8s8-3.58 8-8C20 8.61 17.41 3.8 13.5.67zM11.71 19c-1.78 0-3.22-1.4-3.22-3.14 0-1.62 1.05-2.76 2.81-3.12 1.77-.36 3.6-1.21 4.62-2.58.39 1.29.59 2.65.59 4.04 0 2.65-2.15 4.8-4.8 4.8z"/></symbol>
  <symbol id="ic-users" viewBox="0 0 24 24"><path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5s-3 1.34-3 3 1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5zm8 0c-.29 0-.62.02-.97.05 1.16.84 1.97 1.97 1.97 3.45V19h6v-2.5c0-2.33-4.67-3.5-7-3.5z"/></symbol>
  <symbol id="ic-star" viewBox="0 0 24 24"><path d="M12 17.27L18.18 21l-1.64-7.03L22 9.24l-7.19-.61L12 2 9.19 8.63 2 9.24l5.46 4.73L5.82 21z"/></symbol>
  <symbol id="ic-trophy" viewBox="0 0 24 24"><path d="M19 5h-2V3H7v2H5c-1.1 0-2 .9-2 2v1c0 2.55 1.92 4.63 4.39 4.94.63 1.5 1.98 2.63 3.61 2.96V19H7v2h10v-2h-4v-3.1c1.63-.33 2.98-1.46 3.61-2.96C19.08 12.63 21 10.55 21 8V7c0-1.1-.9-2-2-2zM5 8V7h2v3.82C5.84 10.4 5 9.3 5 8zm14 0c0 1.3-.84 2.4-2 2.82V7h2v1z"/></symbol>
  <symbol id="ic-gift" viewBox="0 0 24 24"><path d="M20 6h-2.18c.11-.31.18-.65.18-1a2.996 2.996 0 0 0-5.5-1.65l-.5.67-.5-.68A3.004 3.004 0 0 0 6 4c0 .35.07.69.18 1H4c-1.11 0-1.99.89-1.99 2L2 19c0 1.11.89 2 2 2h16c1.11 0 2-.89 2-2V8c0-1.11-.89-2-2-2zm-5-2c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zM9 4c.55 0 1 .45 1 1s-.45 1-1 1-1-.45-1-1 .45-1 1-1zm11 15H4v-2h16v2zm0-5H4V8h5.08L7 10.83 8.62 12 11 8.76l1-1.36 1 1.36L15.38 12 17 10.83 14.92 8H20v6z"/></symbol>
  <symbol id="ic-mute" viewBox="0 0 24 24"><path d="M16.5 12c0-1.77-1.02-3.29-2.5-4.03v2.21l2.45 2.45c.03-.2.05-.41.05-.63zm2.5 0c0 .94-.2 1.82-.54 2.64l1.51 1.51A8.796 8.796 0 0 0 21 12c0-4.28-2.99-7.86-7-8.77v2.06c2.89.86 5 3.54 5 6.71zM4.27 3L3 4.27 7.73 9H3v6h4l5 5v-6.73l4.25 4.25c-.67.52-1.42.93-2.25 1.18v2.06a8.99 8.99 0 0 0 3.69-1.81L19.73 21 21 19.73l-9-9L4.27 3zM12 4L9.91 6.09 12 8.18V4z"/></symbol>
  <symbol id="ic-volume-on" viewBox="0 0 24 24"><path d="M3 9v6h4l5 5V4L7 9H3zm13.5 3c0-1.77-1.02-3.29-2.5-4.03v8.05c1.48-.73 2.5-2.25 2.5-4.02zM14 3.23v2.06c2.89.86 5 3.54 5 6.71s-2.11 5.85-5 6.71v2.06c4.01-.91 7-4.49 7-8.77s-2.99-7.86-7-8.77z"/></symbol>
  <symbol id="ic-ban" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.42 0-8-3.58-8-8 0-1.85.63-3.55 1.69-4.9L16.9 18.31A7.902 7.902 0 0 1 12 20zm6.31-3.1L7.1 5.69A7.902 7.902 0 0 1 12 4c4.42 0 8 3.58 8 8 0 1.85-.63 3.55-1.69 4.9z"/></symbol>
  <symbol id="ic-unlock" viewBox="0 0 24 24"><path d="M12 17a2 2 0 1 0 0-4 2 2 0 0 0 0 4zm6-9h-1V6c0-2.76-2.24-5-5-5S7 3.24 7 6h1.9c0-1.71 1.39-3.1 3.1-3.1 1.71 0 3.1 1.39 3.1 3.1v2H6c-1.1 0-2 .9-2 2v10c0 1.1.9 2 2 2h12c1.1 0 2-.9 2-2V10c0-1.1-.9-2-2-2zm0 12H6V10h12v10z"/></symbol>
  <symbol id="ic-alert" viewBox="0 0 24 24"><path d="M1 21h22L12 2 1 21zm12-3h-2v-2h2v2zm0-4h-2v-4h2v4z"/></symbol>
  <symbol id="ic-check" viewBox="0 0 24 24"><path d="M9 16.17L4.83 12l-1.42 1.41L9 19 21 7l-1.41-1.41z"/></symbol>
  <symbol id="ic-send" viewBox="0 0 24 24"><path d="M2.01 21L23 12 2.01 3 2 10l15 2-15 2z"/></symbol>
  <symbol id="ic-camera" viewBox="0 0 24 24"><path d="M9 2L7.17 4H4c-1.1 0-2 .9-2 2v12c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V6c0-1.1-.9-2-2-2h-3.17L15 2H9zm3 15c-2.76 0-5-2.24-5-5s2.24-5 5-5 5 2.24 5 5-2.24 5-5 5zm0-8c-1.65 0-3 1.35-3 3s1.35 3 3 3 3-1.35 3-3-1.35-3-3-3z"/></symbol>
  <symbol id="ic-trash" viewBox="0 0 24 24"><path d="M6 19c0 1.1.9 2 2 2h8c1.1 0 2-.9 2-2V7H6v12zM19 4h-3.5l-1-1h-5l-1 1H5v2h14V4z"/></symbol>
  <symbol id="ic-coin" viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm1.41 16.09V20h-2.67v-1.93c-1.71-.36-3.16-1.46-3.27-3.4h1.96c.1 1.05.82 1.87 2.65 1.87 1.96 0 2.4-.98 2.4-1.59 0-.83-.44-1.61-2.67-2.14-2.48-.6-4.18-1.62-4.18-3.67 0-1.72 1.39-2.84 3.11-3.21V4h2.67v1.95c1.86.45 2.79 1.86 2.85 3.39H14.3c-.05-1.11-.64-1.87-2.22-1.87-1.5 0-2.4.68-2.4 1.64 0 .84.65 1.39 2.67 1.91s4.18 1.39 4.18 3.91c-.01 1.83-1.38 2.83-3.12 3.16z"/></symbol>
  <symbol id="ic-news" viewBox="0 0 24 24"><path d="M19 3H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2V5c0-1.1-.9-2-2-2zm-5 14H7v-2h7v2zm3-4H7v-2h10v2zm0-4H7V7h10v2z"/></symbol>
  <symbol id="ic-sun" viewBox="0 0 24 24"><path d="M6.76 4.84l-1.8-1.79-1.41 1.41 1.79 1.79 1.42-1.41zM4 10.5H1v2h3v-2zm9-9.95h-2V3.5h2V.55zm7.45 3.91l-1.41-1.41-1.79 1.79 1.41 1.41 1.79-1.79zm-3.21 13.7l1.79 1.8 1.41-1.41-1.8-1.79-1.4 1.4zM20 10.5v2h3v-2h-3zm-8-5c-3.31 0-6 2.69-6 6s2.69 6 6 6 6-2.69 6-6-2.69-6-6-6zm-1 16.95h2V19.5h-2v2.95zm-7.45-3.91l1.41 1.41 1.79-1.8-1.41-1.41-1.79 1.8z"/></symbol>
  <symbol id="ic-brain" viewBox="0 0 24 24"><path d="M12 2a5 5 0 0 0-5 5c0 .65.13 1.27.35 1.84A5 5 0 0 0 4 13.5 5 5 0 0 0 9 18.5V21h6v-2.5a5 5 0 0 0 5-5 5 5 0 0 0-3.35-4.66A5 5 0 0 0 12 2z"/></symbol>
  <symbol id="ic-wand" viewBox="0 0 24 24"><path d="M7.5 5.6L10 7 8.6 4.5 10 2 7.5 3.4 5 2l1.4 2.5L5 7zm12 9.8L17 14l1.4 2.5L17 19l2.5-1.4L22 19l-1.4-2.5L22 14zM22 2l-2.5 1.4L17 2l1.4 2.5L17 7l2.5-1.4L22 7l-1.4-2.5zm-7.63 5.29a.996.996 0 0 0-1.41 0L1.29 18.96a.996.996 0 0 0 0 1.41l2.34 2.34c.39.39 1.02.39 1.41 0L16.7 11.05a.996.996 0 0 0 0-1.41l-2.33-2.35zm-1.03 5.49l-2.12-2.12 2.44-2.44 2.12 2.12-2.44 2.44z"/></symbol>
  <symbol id="ic-image" viewBox="0 0 24 24"><path d="M21 19V5c0-1.1-.9-2-2-2H5c-1.1 0-2 .9-2 2v14c0 1.1.9 2 2 2h14c1.1 0 2-.9 2-2zM8.5 13.5l2.5 3.01L14.5 12l4.5 6H5l3.5-4.5z"/></symbol>
</svg>

<div class="topbar">
  <div class="brand">
    <svg class="ico ico-lg brand-bolt"><use href="#ic-bolt"/></svg>
    <span>Добрый Дон</span>
  </div>
  <div class="top-pills">
    <div class="pill online"><span class="dot-live"></span><span id="online-count">0</span></div>
    <div class="pill vip" id="vip-pill"><svg class="ico ico-sm"><use href="#ic-gem"/></svg><span>VIP</span></div>
    <div class="pill" id="status-pill"><svg class="ico ico-sm"><use href="#ic-user"/></svg><span>загрузка…</span></div>
  </div>
</div>

<div class="content" id="content">

  <div class="tab-page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')"><svg class="ico ico-sm"><use href="#ic-sun"/></svg> Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')"><svg class="ico ico-sm"><use href="#ic-coin"/></svg> Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')"><svg class="ico ico-sm"><use href="#ic-news"/></svg> Новости</div>
      <div class="chip" onclick="clearChatUi()"><svg class="ico ico-sm"><use href="#ic-trash"/></svg> Очистить</div>
    </div>
    <div class="topic-bar" id="chat-topics"></div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <div class="tab-page" id="page-global">
    <div class="card" style="padding:11px 13px">
      <div class="flex" style="justify-content:space-between">
        <div>
          <div style="font-weight:900;font-size:15px;display:flex;align-items:center;gap:6px">
            <svg class="ico"><use href="#ic-globe"/></svg> Глобальный чат
          </div>
          <div class="muted">Общайся со всеми · модерация и уровни</div>
        </div>
        <button class="sm" onclick="loadGlobalChat(true)"><svg class="ico ico-sm"><use href="#ic-check"/></svg></button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <div class="tab-page" id="page-pics">
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-palette"/></svg> Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: киберпанк-город на закате, 3 водопада"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="genPicture()">
        <svg class="ico"><use href="#ic-wand"/></svg> Нарисовать
      </button>
      <div id="pic-status" class="muted" style="margin-top:8px"></div>
      <div id="pic-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-wand"/></svg> Изменить фото</div>
      <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
      <textarea id="edit-instruction" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="editPhoto()">
        <svg class="ico"><use href="#ic-wand"/></svg> Изменить фото
      </button>
      <div id="edit-status" class="muted" style="margin-top:8px"></div>
      <div id="edit-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-image"/></svg> Мои картинки</div>
      <button style="width:100%" onclick="loadMyImages()"><svg class="ico"><use href="#ic-image"/></svg> Показать последние</button>
      <div id="my-images" style="margin-top:8px"></div>
    </div>
  </div>

  <div class="tab-page" id="page-profile">
    <div id="profile-root"><div class="card muted">Загрузка профиля…</div></div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-brain"/></svg> Мои темы</div>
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

<button class="shop-fab" onclick="openShopModal()">
  <svg class="ico"><use href="#ic-cart"/></svg><span>Магазин</span>
</button>

<div class="chat-input-bar" id="chat-bar">
  <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
  <button class="sm" onclick="document.getElementById('chat-photo').click()"><svg class="ico"><use href="#ic-camera"/></svg></button>
  <textarea id="chat-input" placeholder="Напиши сообщение…" rows="1"></textarea>
  <button class="primary sm" onclick="sendChat()"><svg class="ico"><use href="#ic-send"/></svg></button>
</div>

<div class="global-input-bar" id="global-bar">
  <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
  <button class="primary sm" onclick="sendGlobalChat()"><svg class="ico"><use href="#ic-send"/></svg></button>
</div>

<div class="bottom-nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><svg class="ico"><use href="#ic-chat"/></svg>Чат</button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><svg class="ico"><use href="#ic-globe"/></svg>Глобал</button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')"><svg class="ico"><use href="#ic-palette"/></svg>Картинки</button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><svg class="ico"><use href="#ic-user"/></svg>Профиль</button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><svg class="ico"><use href="#ic-settings"/></svg>Настройки</button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')"><svg class="ico"><use href="#ic-shield"/></svg>Модер</button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')"><svg class="ico"><use href="#ic-crown"/></svg>Админка</button>
</div>

<!-- SHOP MODAL -->
<div class="modal-overlay" id="shop-modal" onclick="if(event.target===this)closeModals()">
  <div class="modal-box" id="shop-modal-body"></div>
</div>

<!-- USER PROFILE MODAL -->
<div class="modal-overlay" id="user-modal" onclick="if(event.target===this)closeModals()">
  <div class="modal-box" id="user-modal-body"></div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch (e) {}
let initData = "";
try { if (tg) initData = tg.initData || ""; } catch (e) {}
let currentProfile = null;
let chatPhotoB64 = null;
let chatPhotoMime = "image/jpeg";
let activeTopicId = null;
let topicsCache = [];
let globalTimer = null;
let globalLastCount = -1;
let adminTimer = null;
let typingTimer = null;
let typingState = { el: null, target: "", shown: "" };

function svgIcon(name, cls) {
  return `<svg class="ico ${cls || ""}"><use href="#ic-${name}"/></svg>`;
}
function stripEmoji(str) {
  return String(str || "").replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, "").trim();
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.innerHTML = svgIcon("bolt", "ico-sm") + "<span>" + esc(msg) + "</span>";
  el.classList.add("show");
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => el.classList.remove("show"), 2600);
}
function burstSparks() {
  const colors = ["#fbbf24", "#ec4899", "#8b5cf6", "#06b6d4", "#22c55e"];
  for (let i = 0; i < 16; i++) {
    const el = document.createElement("div");
    el.className = "spark";
    el.style.left = (window.innerWidth / 2) + "px";
    el.style.top = (window.innerHeight / 2) + "px";
    el.style.background = colors[i % colors.length];
    const angle = Math.random() * Math.PI * 2;
    const dist = 70 + Math.random() * 130;
    el.style.setProperty("--dx", Math.cos(angle) * dist + "px");
    el.style.setProperty("--dy", Math.sin(angle) * dist + "px");
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 850);
  }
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
      st.el.innerHTML = mdLite(st.shown) + '<span style="color:#a78bfa">▍</span>';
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
  if (adminTimer) { clearInterval(adminTimer); adminTimer = null; }
  if (name === "chat") loadChatHistory();
  if (name === "global") { loadGlobalChat(true); globalTimer = setInterval(() => loadGlobalChat(false), 4000); }
  if (name === "profile") { loadProfile(); loadTopics(); }
  if (name === "settings") renderSettings();
  if (name === "admin") { loadAdmin(); adminTimer = setInterval(loadAdmin, 10000); }
  if (name === "mod") loadMod();
}

function appendMsg(role, text, meta, imageB64) {
  const list = document.getElementById("chat-list");
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,' + imageB64 + '">';
  if (meta) h += '<div class="msg-meta"><span>' + esc(meta) + '</span> <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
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
    toast("Фото прикреплено");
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
  const botDiv = appendMsg("bot", "");
  botDiv.innerHTML = '<div class="typing-dots"><span></span><span></span><span></span></div>';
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
    if (meta) htmlOut += '<div class="msg-meta"><span>' + esc(meta) + '</span> <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    else htmlOut += '<div class="msg-meta"><button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    const c = document.getElementById("content");
    c.scrollTop = c.scrollHeight;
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

/* HISTORY & TOPICS */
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
        list.innerHTML = '<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      } else {
        msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
      }
    }
  } catch (e) { console.warn("history err", e); }
}
function renderChatTopics(topics, activeId) {
  const bar = document.getElementById("chat-topics");
  if (!bar) return;
  if (!topics || !topics.length) { bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    '<div class="chip ' + (t.id === activeId ? "active" : "") + '" onclick="switchTopicFromChat(\'' + esc(t.id) + '\')">' +
      svgIcon("brain", "ico-sm") + esc((t.title || "Тема").slice(0, 22)) +
    '</div>'
  ).join("") + '<div class="chip" onclick="createTopicFromChat()">' + svgIcon("bolt", "ico-sm") + 'Новая</div>';
}
async function switchTopicFromChat(tid) {
  try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("Тема загружена"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function createTopicFromChat() {
  try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("Новая тема"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function loadTopics() {
  const root = document.getElementById("topics-root");
  root.innerHTML = '<div class="muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length) { root.innerHTML = '<div class="muted">Тем пока нет. Напиши сообщение в чат.</div>'; return; }
    root.innerHTML = items.map(t =>
      '<div class="list-item"><b>' + (t.active ? "• " : "") + esc(t.title) + '</b> · ' + t.count + ' сообщ.' +
      '<div class="row-btns">' +
        '<button class="ok sm" onclick="openTopicAndChat(\'' + esc(t.id) + '\')">Открыть</button>' +
        '<button class="danger sm" onclick="topicDel(\'' + esc(t.id) + '\')">Удалить</button>' +
      '</div></div>'
    ).join("") + '<button class="primary" style="width:100%;margin-top:8px" onclick="topicNew()">' + svgIcon("bolt") + 'Новая тема</button>';
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}
async function openTopicAndChat(tid) {
  try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); await loadChatHistory(); toast("Тема загружена"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function topicDel(tid) {
  try { await api("/api/miniapp/topic_del", { tid }); toast("Удалено"); loadTopics(); loadChatHistory(true); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function topicNew() {
  try { await api("/api/miniapp/topic_new"); toast("Новая тема"); loadTopics(); }
  catch (e) { toast("Ошибка: " + e.message); }
}

/* GLOBAL CHAT */
async function loadGlobalChat(forceScroll) {
  const list = document.getElementById("global-list");
  if (!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    if (!msgs.length) {
      list.innerHTML = '<div class="card muted" style="text-align:center">Пока никто ничего не написал. Будь первым!</div>';
      return;
    }
    const c = document.getElementById("content");
    const nearBottom = (c.scrollHeight - c.scrollTop - c.clientHeight) < 180;
    list.innerHTML = msgs.map(m => {
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
      const lv = m.level || 1;
      const rk = stripEmoji(m.rank || "");
      const initial = String(m.name || "U").trim().charAt(0).toUpperCase() || "U";
      const badges = [];
      if (m.uid === 7516994147) badges.push('<span class="badge owner">' + svgIcon("crown", "ico-sm") + 'Создатель</span>');
      else if (m.is_mod) badges.push('<span class="badge mod">' + svgIcon("shield", "ico-sm") + 'Модер</span>');
      if (m.vip) badges.push('<span class="badge vip">' + svgIcon("gem", "ico-sm") + 'VIP</span>');
      if (m.muted) badges.push('<span class="badge warn">' + svgIcon("mute", "ico-sm") + 'Мут</span>');
      if (m.banned) badges.push('<span class="badge ban">' + svgIcon("ban", "ico-sm") + 'Бан</span>');
      if ((m.warns || 0) > 0) badges.push('<span class="badge warn">' + svgIcon("alert", "ico-sm") + 'Варны: ' + m.warns + '</span>');

      let modBar = "";
      if (canMod && m.uid !== myUid) {
        modBar = '<div class="mod-bar">' +
          '<button class="sm" onclick="event.stopPropagation();openUserProfileModal(' + m.uid + ')">' + svgIcon("user", "ico-sm") + 'Профиль</button>' +
          (m.muted
            ? '<button class="ok sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'unmute\')">' + svgIcon("volume-on", "ico-sm") + 'Размут</button>'
            : '<button class="sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'mute\')">' + svgIcon("mute", "ico-sm") + 'Мут</button>') +
          '<button class="sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'warn\')">' + svgIcon("alert", "ico-sm") + 'Варн</button>' +
          ((m.warns || 0) > 0 ? '<button class="sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'clear_warns\')">' + svgIcon("check", "ico-sm") + 'Снять варны</button>' : '') +
          (m.banned
            ? '<button class="ok sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'unban\')">' + svgIcon("unlock", "ico-sm") + 'Разбан</button>'
            : '<button class="danger sm" onclick="event.stopPropagation();quickMod(' + m.uid + ',\'ban\')">' + svgIcon("ban", "ico-sm") + 'Бан</button>') +
          '</div>';
      }
      return '<div class="g-msg ' + (isMe ? "me" : "") + '">' +
        '<div class="g-head" onclick="openUserProfileModal(' + m.uid + ')">' +
          '<div class="g-user">' +
            '<div class="avatar">' + esc(initial) + '</div>' +
            '<div class="g-name">' + esc(m.name || ("ID " + m.uid)) +
              ' <span class="badge free">Ур.' + lv + ' ' + esc(rk) + '</span> ' + badges.join(" ") +
            '</div>' +
          '</div>' +
          '<div class="g-time">' + ts + '</div>' +
        '</div>' +
        '<div class="g-text">' + esc(m.text || "") + '</div>' +
        modBar +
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

/* PICS */
async function genPicture() {
  const prompt = (document.getElementById("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = document.getElementById("pic-status");
  const out = document.getElementById("pic-result");
  st.textContent = "Рисую…";
  out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = r.provider + " · " + Number(r.elapsed || 0).toFixed(1) + "с";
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
    toast("Фото выбрано");
  };
  reader.readAsDataURL(f);
}
async function editPhoto() {
  if (!editFileB64) return toast("Выбери фото");
  const instruction = (document.getElementById("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = document.getElementById("edit-status");
  const out = document.getElementById("edit-result");
  st.textContent = "Колдую над фото…";
  out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = r.provider + " · " + Number(r.elapsed || 0).toFixed(1) + "с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
  } catch (e) {
    st.textContent = "";
    out.innerHTML = '<div class="err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function loadMyImages() {
  const root = document.getElementById("my-images");
  root.innerHTML = '<div class="muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/my_images");
    const items = r.images || [];
    if (!items.length) { root.innerHTML = '<div class="muted">Ты ещё ничего не генерировал</div>'; return; }
    root.innerHTML = items.map(p => '<div class="list-item">' + esc(p) + '</div>').join("");
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

/* PROFILE */
function renderProfile(p) {
  const root = document.getElementById("profile-root");
  const initial = (p.name || "Д").charAt(0).toUpperCase();
  const badgesHtml = (p.badges || []).map(b => {
    let icon = "user";
    if (b.cls === "owner") icon = "crown";
    else if (b.cls === "mod") icon = "shield";
    else if (b.cls === "vip") icon = "gem";
    return '<span class="badge ' + esc(b.cls || "free") + '">' + svgIcon(icon, "ico-sm") + esc(stripEmoji(b.text)) + '</span>';
  }).join("");
  const vipDate = p.vip && p.premium_until ? ' до ' + esc(String(p.premium_until).slice(0, 16)) : "";
  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">' +
      '<div class="avatar" style="width:54px;height:54px;font-size:22px;flex:0 0 54px">' + esc(initial) + '</div>' +
      '<div style="flex:1;min-width:0">' +
        '<div style="font-weight:900;font-size:16px">' + esc(p.name) + '</div>' +
        '<div class="muted">' + (p.username ? "@" + esc(p.username) : "ID " + p.uid) + '</div>' +
        '<div style="margin-top:5px;display:flex;flex-wrap:wrap;gap:4px">' + badgesHtml + '</div>' +
        (p.vip ? '<div class="ok-txt" style="margin-top:4px">VIP' + vipDate + '</div>' : '') +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("trophy") + ' Ранг и XP</div>' +
      '<div style="font-size:18px;font-weight:900">' + esc(stripEmoji(p.rank)) + '</div>' +
      '<div class="bar-wrap"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row"><span>Ур. ' + p.level + ' · ' + p.xp_prog + '/' + p.xp_need + ' XP</span><span>до ' + (p.level + 1) + ': ' + p.xp_next + ' XP</span></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("bolt") + ' Активность</div><div class="grid2">' +
      '<div class="stat"><div class="stat-label">' + svgIcon("bolt", "ico-sm") + 'Осталось</div><div class="stat-val">' + p.requests_total + '</div><div class="stat-sub">дн: ' + p.requests_daily + ' · доп: ' + p.requests_extra + '</div></div>' +
      '<div class="stat"><div class="stat-label">' + svgIcon("chat", "ico-sm") + 'Сегодня</div><div class="stat-val">' + p.used_today + '/' + p.limit_val + '</div><div class="stat-sub">запросов</div></div>' +
      '<div class="stat"><div class="stat-label">' + svgIcon("fire", "ico-sm") + 'Стрик</div><div class="stat-val">' + p.streak + '</div><div class="stat-sub">дней подряд</div></div>' +
      '<div class="stat"><div class="stat-label">' + svgIcon("users", "ico-sm") + 'Рефералы</div><div class="stat-val">' + p.referrals + '</div><div class="stat-sub">+' + (p.referrals * 5) + '/день</div></div>' +
      '<div class="stat"><div class="stat-label">' + svgIcon("star", "ico-sm") + 'Ачивки</div><div class="stat-val">' + p.achievements + '/6</div><div class="stat-sub">открыто</div></div>' +
      '<div class="stat"><div class="stat-label">' + svgIcon("gift", "ico-sm") + 'Рулетка</div><div class="stat-val">' + p.bonus_requests + '</div><div class="stat-sub">бонус</div></div>' +
    '</div>' +
    '<button class="gold" style="width:100%;margin-top:10px" onclick="spinWheel()">' + svgIcon("gift") + 'Крутить рулетку</button>' +
    '<button class="primary" style="width:100%;margin-top:8px" onclick="openShopModal()">' + svgIcon("cart") + 'Открыть магазин VIP / Запросов</button></div>' +
    '<div class="card"><div class="card-title">' + svgIcon("cart") + ' Промокод</div>' +
      '<input id="promo-code" placeholder="Введи промокод">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">' + svgIcon("check") + 'Активировать</button>' +
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("users") + ' Реф-ссылка</div><div class="muted" style="word-break:break-all">' + esc(p.ref_link) + '</div></div>';
}
async function loadProfile() {
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = document.getElementById("status-pill");
    if (pill) {
      const mainBadge = (r.profile.badges || [])[0];
      const icon = r.profile.is_admin ? "crown" : (r.profile.is_mod ? "shield" : "user");
      pill.className = "pill" + (r.profile.is_admin ? " owner" : "");
      pill.innerHTML = svgIcon(icon, "ico-sm") + "<span>" + esc(stripEmoji(mainBadge ? mainBadge.text : "Участник")) + "</span>";
    }
    const adm = document.getElementById("nav-admin");
    const mod = document.getElementById("nav-mod");
    if (adm) adm.style.display = r.profile.is_admin ? "flex" : "none";
    if (mod) mod.style.display = r.profile.is_mod ? "flex" : "none";
    renderSettings();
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
    else { burstSparks(); toast("+" + r.bonus + " запросов!"); }
    loadProfile();
  } catch (e) { toast("Ошибка: " + e.message); }
}
async function applyPromo() {
  const code = (document.getElementById("promo-code").value || "").trim();
  if (!code) return toast("Введи промокод");
  const res = document.getElementById("promo-res");
  res.textContent = "Проверяю...";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.textContent = r.message || "Промокод активирован!";
    burstSparks();
    loadProfile();
  } catch (e) {
    res.textContent = "Ошибка: " + e.message;
  }
}

/* SETTINGS */
function renderSettings() {
  const root = document.getElementById("settings-root");
  if (!root || !currentProfile) return;
  const p = currentProfile;
  root.innerHTML =
    '<div class="card"><div class="card-title">' + svgIcon("settings") + ' Настройки общения</div>' +
      '<div class="list-item flex" style="justify-content:space-between;align-items:center">' +
        '<div><b>Голосовые ответы</b><div class="muted">Озвучивать ответы бота</div></div>' +
        '<div class="switch ' + (p.voice_reply ? "on" : "") + '" onclick="toggleVoice()"></div>' +
      '</div>' +
      '<div class="list-item flex" style="justify-content:space-between;align-items:center">' +
        '<div><b>VIP режим эксперта</b><div class="muted">Подробные ответы без матов</div></div>' +
        '<div class="switch ' + (p.vip_mode ? "on" : "") + '" onclick="toggleVipMode()"></div>' +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("user") + ' Профиль</div>' +
      '<button class="primary" style="width:100%" onclick="switchTab(\'profile\')">' + svgIcon("user") + 'Открыть профиль</button>' +
    '</div>';
}
async function toggleVoice() {
  try { await api("/api/miniapp/toggle_voice"); await loadProfile(); renderSettings(); toast("Голос переключён"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function toggleVipMode() {
  try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); renderSettings(); toast("VIP-режим переключён"); }
  catch (e) { toast("Ошибка: " + e.message); }
}

/* SHOP MODAL */
window.closeModals = function() {
  document.querySelectorAll(".modal-overlay").forEach(el => el.classList.remove("show"));
};
window.openShopModal = function() {
  const box = document.getElementById("shop-modal-body");
  const shop = document.getElementById("shop-modal");
  if (!box || !shop) return;
  const isAdmin = currentProfile && currentProfile.is_admin;
  box.innerHTML =
    '<div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("cart", "ico-lg") + 'Магазин</span>' +
      '<button class="modal-close" onclick="closeModals()">Закрыть</button></div>' +
    '<div class="promo-hero">' +
      '<div style="width:42px;height:42px;border-radius:14px;background:linear-gradient(135deg,#fbbf24,#ec4899);display:flex;align-items:center;justify-content:center">' + svgIcon("gem", "ico-lg") + '</div>' +
      '<div><div style="font-weight:900">VIP Подписка & Запросы</div>' +
        '<div class="muted">' + (isAdmin ? "Режим Создателя: выдача мгновенная" : "Заявка отправляется @idobrynia") + '</div></div>' +
    '</div>' +
    '<div class="card-title">' + svgIcon("gem") + ' VIP подписка</div>' +
    '<div class="grid2" style="margin-bottom:12px">' +
      '<div class="shop-card vip"><div style="font-weight:900;font-size:15px">VIP 1 день</div><div class="muted">Безлимит · x2 XP</div><button class="gold sm" onclick="buyShopItem(\'vip\',1)">' + svgIcon("gem", "ico-sm") + 'Купить</button></div>' +
      '<div class="shop-card vip"><div style="font-weight:900;font-size:15px">VIP 7 дней</div><div class="muted">Безлимит · x2 XP</div><button class="gold sm" onclick="buyShopItem(\'vip\',7)">' + svgIcon("gem", "ico-sm") + 'Купить</button></div>' +
      '<div class="shop-card vip"><div style="font-weight:900;font-size:15px">VIP 30 дней</div><div class="muted">Безлимит · x2 XP</div><button class="gold sm" onclick="buyShopItem(\'vip\',30)">' + svgIcon("gem", "ico-sm") + 'Купить</button></div>' +
      '<div class="shop-card vip"><div style="font-weight:900;font-size:15px">VIP 365 дней</div><div class="muted">Максимум выгоды</div><button class="gold sm" onclick="buyShopItem(\'vip\',365)">' + svgIcon("gem", "ico-sm") + 'Купить</button></div>' +
    '</div>' +
    '<div class="card-title">' + svgIcon("bolt") + ' Доп. запросы (навсегда)</div>' +
    '<div class="grid3" style="margin-bottom:10px">' +
      '<button class="ok" onclick="buyShopItem(\'requests\',50)">' + svgIcon("bolt", "ico-sm") + '+50</button>' +
      '<button class="ok" onclick="buyShopItem(\'requests\',100)">' + svgIcon("bolt", "ico-sm") + '+100</button>' +
      '<button class="ok" onclick="buyShopItem(\'requests\',500)">' + svgIcon("bolt", "ico-sm") + '+500</button>' +
    '</div>' +
    '<button style="width:100%;margin-top:6px" onclick="window.open(\'https://t.me/idobrynia\',\'_blank\')">' + svgIcon("chat") + 'Написать @idobrynia</button>';
  shop.classList.add("show");
};
window.buyShopItem = async function(item, value) {
  try {
    const payload = item === "vip" ? { item, days: value } : { item, amount: value };
    const r = await api("/api/miniapp/shop_buy", payload);
    burstSparks();
    toast(r.message || "Готово!");
    closeModals();
    loadProfile();
  } catch (e) {
    toast("Ошибка: " + e.message);
  }
};

/* MOD ACTIONS */
window.quickMod = async function(uid, action) {
  try {
    const val = action === "mute" ? 60 : 1;
    const r = await api("/api/miniapp/mod_action", { uid, action, value: val });
    toast(r.message || "Выполнено");
    loadGlobalChat(true);
  } catch (e) {
    toast("Ошибка: " + e.message);
  }
};
window.modAction = async function(uid, action, value) {
  try {
    const r = await api("/api/miniapp/mod_action", { uid, action, value });
    toast(r.message || "Готово");
    openUserProfileModal(uid);
  } catch (e) {
    toast("Ошибка: " + e.message);
  }
};

/* USER PROFILE MODAL */
window.openUserProfileModal = async function(uid) {
  const box = document.getElementById("user-modal-body");
  const modal = document.getElementById("user-modal");
  if (!box || !modal) return;
  box.innerHTML = '<div class="modal-head"><span>Профиль</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="muted">Загрузка…</div>';
  modal.classList.add("show");
  try {
    const r = await api("/api/miniapp/user_view", { uid });
    const p = r.profile || {};
    const topics = r.topics || [];
    const canEdit = !!r.can_edit;
    const initial = (p.name || "U").charAt(0).toUpperCase();
    const badges = (p.badges || []).map(b => {
      let icon = "user";
      if (b.cls === "owner") icon = "crown";
      else if (b.cls === "mod") icon = "shield";
      else if (b.cls === "vip") icon = "gem";
      return '<span class="badge ' + esc(b.cls || "free") + '">' + svgIcon(icon, "ico-sm") + esc(stripEmoji(b.text)) + '</span>';
    }).join("");
    const topicsHtml = topics.length
      ? topics.map(t => '<div class="list-item"><b>' + svgIcon("brain", "ico-sm") + ' ' + esc(t.title) + '</b> · ' + t.count + ' сообщ. <button class="ok sm" style="float:right" onclick="viewUserTopic(' + uid + ',\'' + esc(t.id) + '\')">Открыть</button></div>').join("")
      : '<div class="muted">Тем нет</div>';
    const editHtml = canEdit ? (
      '<div class="card-title" style="margin-top:12px">' + svgIcon("shield") + ' Управление профилем</div>' +
      '<div class="row-btns">' +
        '<button class="gold sm" onclick="modAction(' + uid + ',\'vip\',7)">' + svgIcon("gem", "ico-sm") + 'VIP 7д</button>' +
        '<button class="gold sm" onclick="modAction(' + uid + ',\'vip\',30)">' + svgIcon("gem", "ico-sm") + 'VIP 30д</button>' +
        '<button class="danger sm" onclick="modAction(' + uid + ',\'vip\',0)">Снять VIP</button>' +
        '<button class="ok sm" onclick="modAction(' + uid + ',\'requests\',100)">' + svgIcon("bolt", "ico-sm") + '+100 запр.</button>' +
        '<button class="ok sm" onclick="modAction(' + uid + ',\'xp_add\',100)">' + svgIcon("star", "ico-sm") + '+100 XP</button>' +
        '<button class="sm" onclick="modAction(' + uid + ',\'reset_limit\',0)">Сброс лимита</button>' +
        '<button class="sm" onclick="modAction(' + uid + ',\'mute\',60)">' + svgIcon("mute", "ico-sm") + 'Мут 1ч</button>' +
        '<button class="ok sm" onclick="modAction(' + uid + ',\'unmute\',0)">' + svgIcon("volume-on", "ico-sm") + 'Размут</button>' +
        '<button class="sm" onclick="modAction(' + uid + ',\'warn\',1)">' + svgIcon("alert", "ico-sm") + 'Варн</button>' +
        '<button class="sm" onclick="modAction(' + uid + ',\'clear_warns\',0)">' + svgIcon("check", "ico-sm") + 'Снять варны</button>' +
        '<button class="danger sm" onclick="modAction(' + uid + ',\'ban\',1)">' + svgIcon("ban", "ico-sm") + 'Бан</button>' +
        '<button class="ok sm" onclick="modAction(' + uid + ',\'unban\',0)">' + svgIcon("unlock", "ico-sm") + 'Разбан</button>' +
      '</div>'
    ) : "";
    box.innerHTML =
      '<div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("user", "ico-lg") + esc(p.name || ("ID " + uid)) + ' <span class="muted">#' + uid + '</span></span>' +
        '<button class="modal-close" onclick="closeModals()">Закрыть</button></div>' +
      '<div class="card flex" style="align-items:center;gap:12px">' +
        '<div class="avatar" style="width:48px;height:48px;font-size:20px;flex:0 0 48px">' + esc(initial) + '</div>' +
        '<div style="flex:1;min-width:0">' +
          '<div style="font-weight:900">' + esc(p.name || ("ID " + uid)) + '</div>' +
          '<div class="muted">' + (p.username ? "@" + esc(p.username) : ("ID " + uid)) + '</div>' +
          '<div style="margin-top:4px;display:flex;flex-wrap:wrap;gap:4px">' + badges + '</div>' +
        '</div>' +
      '</div>' +
      '<div class="card">' +
        '<div style="font-weight:900">' + esc(stripEmoji(p.rank)) + ' · Ур. ' + (p.level || 1) + '</div>' +
        '<div class="bar-wrap"><div class="bar-fill" style="width:' + (p.xp_pct || 0) + '%"></div></div>' +
        '<div class="row"><span>XP: ' + (p.xp || 0) + '</span><span>VIP: ' + (p.vip ? ("до " + esc((p.premium_until || "").slice(0,16))) : "нет") + '</span></div>' +
      '</div>' +
      '<div class="grid2">' +
        '<div class="stat"><div class="stat-label">' + svgIcon("bolt", "ico-sm") + 'Запросы</div><div class="stat-val">' + (p.requests_total || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">' + svgIcon("users", "ico-sm") + 'Рефералы</div><div class="stat-val">' + (p.referrals || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">' + svgIcon("fire", "ico-sm") + 'Стрик</div><div class="stat-val">' + (p.streak || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">' + svgIcon("alert", "ico-sm") + 'Варны</div><div class="stat-val">' + (p.warns || 0) + '</div></div>' +
        '<div class="stat"><div class="stat-label">' + svgIcon("mute", "ico-sm") + 'Мут</div><div class="stat-val">' + (p.muted ? "Да" : "Нет") + '</div></div>' +
        '<div class="stat"><div class="stat-label">' + svgIcon("ban", "ico-sm") + 'Бан</div><div class="stat-val">' + (p.banned ? "Да" : "Нет") + '</div></div>' +
      '</div>' +
      editHtml +
      '<div class="card-title" style="margin-top:12px">' + svgIcon("brain") + ' Темы пользователя</div>' +
      '<div id="user-topics-box">' + topicsHtml + '</div>' +
      '<div id="user-topic-reader" style="margin-top:10px"></div>';
  } catch (e) {
    box.innerHTML = '<div class="modal-head"><span>Ошибка</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="err-txt">' + esc(e.message) + '</div>';
  }
};
window.viewUserTopic = async function(uid, tid) {
  const reader = document.getElementById("user-topic-reader");
  if (!reader) return;
  reader.innerHTML = '<div class="muted">Загрузка темы…</div>';
  try {
    const r = await api("/api/miniapp/user_topic_messages", { uid, tid });
    const msgs = r.messages || [];
    reader.innerHTML = '<div class="card-title">' + svgIcon("chat") + ' Сообщения темы</div>' + (
      msgs.length
        ? msgs.map(m => '<div class="list-item"><b>' + (m.role === "user" ? "Юзер" : "Бот") + ':</b> ' + esc(m.content || "") + '</div>').join("")
        : '<div class="muted">Пусто</div>'
    );
  } catch (e) {
    reader.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>';
  }
};

/* ADMIN & MOD */
async function loadAdmin() {
  const root = document.getElementById("admin-root");
  if (!root) return;
  try {
    const r = await api("/api/miniapp/admin/overview");
    root.innerHTML =
      '<div class="card"><div class="card-title">' + svgIcon("crown") + ' Панель Создателя</div>' +
        '<pre>' + esc(JSON.stringify(r, null, 2)) + '</pre>' +
      '</div>';
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
}
async function loadMod() {
  const root = document.getElementById("mod-root");
  if (!root) return;
  root.innerHTML = '<div class="card"><div class="card-title">' + svgIcon("shield") + ' Модерация</div>' +
    '<div class="muted">Открой Глобальный чат и нажми на сообщение или кнопки под ним для управления пользователем.</div>' +
    '<button class="primary" style="width:100%;margin-top:10px" onclick="switchTab(\'global\')">' + svgIcon("globe") + 'Перейти в Глобальный чат</button></div>';
}

async function startMiniApp() {
  try { await loadProfile(); } catch (e) {}
  try { await loadChatHistory(); } catch (e) {}
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const oc = document.getElementById("online-count");
    if (oc) oc.textContent = String((r.messages || []).length || 1);
  } catch (e) {}
}
startMiniApp();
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
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        online_list = _online_users_info(mm)
        return web.json_response({
            "ok": True,
            "online": len(online_list),
            "online_users": online_list,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def api_chat_mod(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        if not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _err("Недостаточно прав", 403)
        target = int(body.get("uid", 0) or 0)
        action = str(body.get("action", ""))
        value = body.get("value", 0)
        msg_id = str(body.get("msg_id", "") or "")
        if not target and action not in ("del_msg", "wipe"):
            return _err("Не выбран пользователь")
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
                msg_out = f"Мут на {mins} мин"
            elif action == "unmute":
                try:
                    if hasattr(mm, "unmute_user"):
                        mm.unmute_user(target)
                    else:
                        _d = mm.get_user_data(target) or {}
                        _d["muted_until"] = None
                        mm.save_memory()
                except Exception:
                    pass
                msg_out = "Мут снят"
            elif action == "del_msg":
                msgs = mm.get_setting("global_chat_messages", []) or []
                before = len(msgs)
                if msg_id:
                    msgs = [m for m in msgs if str(m.get("id", "")) != msg_id]
                else:
                    for idx in range(len(msgs) - 1, -1, -1):
                        if int(msgs[idx].get("uid", 0) or 0) == target:
                            msgs.pop(idx)
                            break
                removed = before - len(msgs)
                mm.set_setting("global_chat_messages", msgs)
                msg_out = f"Удалено сообщений: {removed}" if removed else "Сообщение не найдено"
            elif action == "wipe":
                msgs = mm.get_setting("global_chat_messages", []) or []
                msgs = [m for m in msgs if not (isinstance(m, dict) and int(m.get("uid", 0) or 0) == target)]
                mm.set_setting("global_chat_messages", msgs)
                msg_out = "Все сообщения пользователя удалены"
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
                return _err("Неизвестное действие")
            try:
                mm.admin_log(f"Chat mod: {action} {target} (by {uid})")
            except Exception:
                pass
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg_out}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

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
        return web.json_response({"ok": False, "error": msg}, status=code, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def api_profile(request):
        body = await request.json() if request.can_read_body else {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return _err("Требуется авторизация Telegram", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        _prof = _build_profile(mm, uid, user)
        _onl = _online_users_info(mm)
        _prof["online"] = len(_onl)
        try:
            _econ = mm.get_economy() or {}
        except Exception:
            _econ = {}
        return web.json_response({
            "ok": True,
            "profile": _prof,
            "online": len(_onl),
            "online_users": _onl,
            "economy": _econ,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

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
            return _err("Требуется авторизация Telegram", 401)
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
                    return _err("🚫 Ты забанен. Обжаловать можно у @idobrynia.", 403)
                if mm.is_muted(uid):
                    return _err("🔇 Ты в муте. Подожди или напиши модератору.", 403)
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

        elif action == "report":
            target_uid = int(body.get("target_uid", 0) or 0)
            msg_id = str(body.get("msg_id", "") or "")
            reason = str(body.get("reason", "Жалоба в чате") or "Жалоба в чате")[:250]
            rep = {
                "from": uid,
                "target": target_uid,
                "msg_id": msg_id,
                "text": reason,
                "ts": time.time(),
            }
            try:
                reports = mm.get_setting("chat_reports", []) or []
                if not isinstance(reports, list):
                    reports = []
                reports.append(rep)
                mm.set_setting("chat_reports", reports[-80:])
            except Exception:
                pass
            try:
                if hasattr(mm, "add_report"):
                    mm.add_report(uid, target_uid, reason)
            except Exception:
                pass
            return web.json_response({"ok": True, "message": "Жалоба отправлена модераторам"}, dumps=lambda x: json.dumps(x, ensure_ascii=False))

        online_list = _online_users_info(mm)
        enriched = [_enrich_global_msg(mm, m) for m in msgs[-80:]]
        return web.json_response({
            "ok": True,
            "messages": enriched,
            "online": len(online_list),
            "online_users": online_list,
        }, dumps=lambda x: json.dumps(x, ensure_ascii=False))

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
        if not _can_spend(mm, uid, 2):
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
        if not _can_spend(mm, uid, 2):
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
        if not _can_spend(mm, uid, 1):
            return _err("⚡ Лимит запросов исчерпан! Крути рулетку 🎰 в профиле или купи запросы в магазине.", 403)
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
                    system_prompt = "Ты - Добрый, токсичный и смешной ассистент. Отвечай кратко."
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
            "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, профиль с промокодами, темы и панели управления - всё в одном окне.</blockquote>",
            reply_markup=kb,
            parse_mode="HTML"
        )
    logger.info("✅ Mini App /app command registered")


# ================= BULLETPROOF MIDDLEWARE PATCH =================
def _ext_install_middleware(app, bot, mm):
    from aiohttp import web
    import json as _json
    from datetime import datetime as _dt, timedelta as _td

    async def _ext_mw(request, handler):
        path = request.path
        if request.method == "POST" and path in (
            "/api/miniapp/shop_buy",
            "/api/miniapp/user_view",
            "/api/miniapp/user_topic_messages",
            "/api/miniapp/mod_action",
            "/api/miniapp/promo",
        ):
            try:
                body = await request.json()
            except Exception:
                body = {}
            user = _get_auth_user(request, body, bot)
            if not user:
                return web.json_response({"ok": False, "error": "auth required"}, status=401)
            req_uid = int(user["id"])

            if path == "/api/miniapp/promo":
                code = str(body.get("code") or "").strip().upper()
                if not code:
                    return web.json_response({"ok": False, "error": "Введи промокод"}, status=400)
                try:
                    res, msg = mm.use_promo(req_uid, code)
                except Exception as e:
                    return web.json_response({"ok": False, "error": str(e)}, status=400)
                if res:
                    return web.json_response({"ok": True, "message": msg})
                return web.json_response({"ok": False, "error": msg}, status=400)

            if path == "/api/miniapp/shop_buy":
                item = body.get("item")
                if item == "vip":
                    days = int(body.get("days") or 7)
                    if req_uid == ADMIN_ID:
                        try:
                            mm.set_premium(req_uid, days)
                        except Exception:
                            ud = mm.get_user_data(req_uid)
                            ud["premium_until"] = (_dt.now() + _td(days=days)).strftime("%Y-%m-%d %H:%M:%S")
                            mm.save_memory()
                        return web.json_response({"ok": True, "message": f"VIP на {days} дн. активирован"})
                    try:
                        await bot.send_message(
                            ADMIN_ID,
                            f"<b>Заявка на VIP</b>\nПользователь <code>{req_uid}</code> хочет VIP на <b>{days} дн.</b>",
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass
                    return web.json_response({"ok": True, "pending": True, "message": f"Заявка на VIP ({days} дн.) отправлена @idobrynia"})
                elif item == "requests":
                    amount = int(body.get("amount") or 50)
                    if req_uid == ADMIN_ID:
                        mm.add_extra_requests(req_uid, amount)
                        return web.json_response({"ok": True, "message": f"+{amount} запросов начислено"})
                    try:
                        await bot.send_message(
                            ADMIN_ID,
                            f"<b>Заявка на запросы</b>\nПользователь <code>{req_uid}</code> хочет <b>+{amount} запросов</b>.",
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass
                    return web.json_response({"ok": True, "pending": True, "message": f"Заявка на +{amount} запросов отправлена @idobrynia"})
                return web.json_response({"ok": False, "error": "unknown item"}, status=400)

            if path == "/api/miniapp/user_view":
                target_uid = int(body.get("uid") or req_uid)
                try:
                    if hasattr(mm, "memory") and target_uid not in mm.memory:
                        mm.memory[target_uid] = {}
                except Exception:
                    pass
                can_edit = bool(_is_moderator(mm, req_uid) or req_uid == ADMIN_ID)
                try:
                    prof = _build_profile(mm, target_uid, {"id": target_uid})
                except Exception:
                    d = {}
                    try:
                        d = mm.get_user_data(target_uid) or {}
                    except Exception:
                        d = {}
                    prof = {
                        "uid": target_uid,
                        "name": d.get("name") or f"ID {target_uid}",
                        "username": (d.get("username") or "").lstrip("@"),
                        "rank": get_rank(1),
                        "level": 1,
                        "xp": int(d.get("xp", 0) or 0),
                        "xp_pct": 0,
                        "vip": False,
                        "requests_total": int(d.get("extra_requests", 0) or 0),
                        "referrals": int(d.get("referrals", 0) or 0),
                        "streak": int(d.get("streak", 0) or 0),
                        "achievements": 0,
                        "warns": int(d.get("warns", 0) or 0),
                        "muted": bool(d.get("muted_until") or d.get("muted")),
                        "banned": bool(d.get("banned")),
                        "badges": _role_badges(mm, target_uid, vip=False),
                    }
                try:
                    d = mm.get_user_data(target_uid) or {}
                    prof["warns"] = int(d.get("warns", 0) or 0)
                    prof["muted"] = bool(d.get("muted_until") or d.get("muted"))
                    prof["banned"] = bool(d.get("banned"))
                except Exception:
                    pass
                topics = []
                if can_edit or req_uid == target_uid:
                    for fn_name in ("admin_get_topics", "get_topics"):
                        fn = getattr(mm, fn_name, None)
                        if callable(fn):
                            try:
                                res = fn(target_uid)
                                if res:
                                    topics = res
                                    break
                            except Exception:
                                pass
                return web.json_response({
                    "ok": True,
                    "profile": prof,
                    "topics": topics,
                    "can_edit": can_edit,
                })

            if path == "/api/miniapp/user_topic_messages":
                target_uid = int(body.get("uid") or req_uid)
                tid = str(body.get("tid") or "")
                if not (_is_moderator(mm, req_uid) or req_uid == target_uid or req_uid == ADMIN_ID):
                    return web.json_response({"ok": False, "error": "forbidden"}, status=403)
                msgs = []
                for fn_name in ("admin_get_topic_messages", "get_topic_messages"):
                    fn = getattr(mm, fn_name, None)
                    if callable(fn):
                        try:
                            msgs = fn(target_uid, tid, limit=40) or []
                            break
                        except Exception:
                            pass
                return web.json_response({"ok": True, "messages": msgs})

            if path == "/api/miniapp/mod_action":
                if not (_is_moderator(mm, req_uid) or req_uid == ADMIN_ID):
                    return web.json_response({"ok": False, "error": "Только для админа/модера"}, status=403)
                target_uid = int(body.get("uid") or 0)
                action = str(body.get("action") or "")
                value = body.get("value", 0)
                if not target_uid:
                    return web.json_response({"ok": False, "error": "uid required"}, status=400)
                try:
                    if hasattr(mm, "memory") and target_uid not in mm.memory:
                        mm.memory[target_uid] = {}
                    d = mm.get_user_data(target_uid)
                except Exception:
                    d = {}
                msg = "Готово"
                if action == "vip":
                    days = int(value or 0)
                    if days <= 0:
                        d["premium_until"] = None
                        msg = "VIP снят"
                    else:
                        try:
                            mm.set_premium(target_uid, days)
                            msg = f"VIP на {days} дн. выдан"
                        except Exception:
                            d["premium_until"] = (_dt.now() + _td(days=days)).strftime("%Y-%m-%d %H:%M:%S")
                            msg = f"VIP на {days} дн. выдан"
                elif action == "unvip":
                    d["premium_until"] = None
                    msg = "VIP снят"
                elif action == "requests":
                    amount = int(value or 50)
                    try:
                        mm.add_extra_requests(target_uid, amount)
                    except Exception:
                        d["extra_requests"] = int(d.get("extra_requests", 0) or 0) + amount
                    msg = f"+{amount} запросов начислено"
                elif action == "xp_add":
                    amount = int(value or 100)
                    d["xp"] = int(d.get("xp", 0) or 0) + amount
                    msg = f"+{amount} XP"
                elif action == "mute":
                    mins = int(value or 60)
                    d["muted_until"] = (_dt.now() + _td(minutes=mins)).strftime("%Y-%m-%d %H:%M:%S")
                    d["muted"] = True
                    msg = f"Мут на {mins} мин."
                elif action == "unmute":
                    d["muted_until"] = None
                    d["muted"] = False
                    msg = "Размучен"
                elif action == "ban":
                    d["banned"] = True
                    msg = "Забанен"
                elif action == "unban":
                    d["banned"] = False
                    msg = "Разбанен"
                elif action == "warn":
                    d["warns"] = int(d.get("warns", 0) or 0) + 1
                    msg = f"Варн выдан (всего: {d['warns']})"
                elif action == "clear_warns":
                    d["warns"] = 0
                    msg = "Варны сброшены"
                elif action == "reset_limit":
                    d["daily_requests"] = 0
                    msg = "Лимит сброшен"
                else:
                    return web.json_response({"ok": False, "error": "unknown action"}, status=400)
                try:
                    mm.save_memory()
                except Exception:
                    pass
                try:
                    await bot.send_message(target_uid, f"<b>Действие модератора:</b> {html.escape(msg)}", parse_mode="HTML")
                except Exception:
                    pass
                return web.json_response({"ok": True, "message": msg})

        # Global chat intercept & enrich
        if request.method == "POST" and path == "/api/miniapp/global_chat":
            try:
                body = await request.json()
            except Exception:
                body = {}
            user = _get_auth_user(request, body, bot)
            if user and body.get("action") == "send":
                uid = int(user["id"])
                if uid != ADMIN_ID:
                    try:
                        if hasattr(mm, "is_banned") and mm.is_banned(uid):
                            return web.json_response({"ok": False, "error": "Ты забанен"}, status=403)
                        if hasattr(mm, "is_muted") and mm.is_muted(uid):
                            return web.json_response({"ok": False, "error": "Ты в муте"}, status=403)
                    except Exception:
                        pass
            resp = await handler(request)
            try:
                if resp.status == 200 and getattr(resp, "body", None):
                    data = _json.loads(resp.body.decode("utf-8"))
                    if isinstance(data, dict) and data.get("messages"):
                        for m in data["messages"]:
                            uid = int(m.get("uid") or 0)
                            if uid:
                                try:
                                    if hasattr(mm, "memory") and uid not in mm.memory:
                                        mm.memory[uid] = {}
                                    ud = mm.get_user_data(uid) or {}
                                except Exception:
                                    ud = {}
                                xp = int(ud.get("xp", 0) or 0)
                                lvl, _, _, _, _ = get_level_progress(xp)
                                vip = False
                                try:
                                    vip = bool(mm.is_premium(uid))
                                except Exception:
                                    vip = bool(ud.get("premium_until"))
                                m["level"] = lvl
                                m["rank"] = get_rank(lvl)
                                m["vip"] = vip
                                m["is_mod"] = bool(_is_moderator(mm, uid))
                                m["muted"] = bool(ud.get("muted_until") or ud.get("muted"))
                                m["banned"] = bool(ud.get("banned"))
                                m["warns"] = int(ud.get("warns", 0) or 0)
                                m["badges"] = _role_badges(mm, uid, vip=vip)
                        return web.json_response(data)
            except Exception:
                pass
            return resp

        return await handler(request)

    try:
        app.middlewares.append(_ext_mw)
    except Exception:
        try:
            app._middlewares.append(_ext_mw)
        except Exception:
            pass

if "setup_routes" in globals() and not getattr(setup_routes, "_ext_wrapped", False):
    _orig_setup_routes_fn = setup_routes
    def setup_routes(app, bot, mm):
        _ext_install_middleware(app, bot, mm)
        return _orig_setup_routes_fn(app, bot, mm)
    setup_routes._ext_wrapped = True


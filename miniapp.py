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
    --bg: #07070f; --bg2: #101024; --card: rgba(22,22,38,.88); --card2: rgba(32,32,54,.92);
    --accent: #8b5cf6; --accent2: #d946ef; --cyan: #06b6d4; --gold: #fbbf24;
    --text: #f8fafc; --muted: #94a3b8; --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
    --border: rgba(255,255,255,.09);
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html, body { margin: 0; padding: 0; height: 100%; }
  body {
    background: radial-gradient(circle at 15% 0%, #241549 0%, transparent 45%),
                radial-gradient(circle at 90% 15%, #0e3a4a 0%, transparent 40%),
                var(--bg);
    color: var(--text); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    display: flex; flex-direction: column; height: 100vh; overflow: hidden;
  }
  .topbar {
    display: flex; align-items: center; justify-content: space-between;
    padding: 8px 10px; background: rgba(10,10,20,.88); backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--border); flex-shrink: 0; gap: 6px; z-index: 40;
  }
  .brand { font-weight: 900; font-size: 15px; white-space: nowrap; letter-spacing: -.02em; }
  .brand span { background: linear-gradient(90deg, #a78bfa, #f472b6); -webkit-background-clip: text; color: transparent; }
  .top-right { display: flex; gap: 5px; align-items: center; }
  .pill {
    font-size: 11px; font-weight: 700; padding: 5px 9px; border-radius: 999px;
    background: rgba(139,92,246,.16); border: 1px solid rgba(139,92,246,.35);
    color: #ddd6fe; white-space: nowrap; cursor: pointer; transition: transform .12s;
  }
  .pill:active { transform: scale(.95); }
  .online-pill { background: rgba(34,197,94,.16); border-color: rgba(34,197,94,.45); color: #86efac; display: flex; align-items: center; gap: 4px; }
  .online-dot { width: 7px; height: 7px; border-radius: 50%; background: #22c55e; box-shadow: 0 0 8px #22c55e; animation: pulse 1.6s infinite; }
  @keyframes pulse { 0%,100% { opacity: 1; transform: scale(1); } 50% { opacity: .45; transform: scale(.8); } }
  .vip-pill { background: linear-gradient(135deg, rgba(251,191,36,.22), rgba(217,70,239,.2)); border-color: rgba(251,191,36,.5); color: #fde68a; }

  .content { flex: 1; overflow-y: auto; padding: 12px 12px 136px; scroll-behavior: smooth; }
  .tab-page { display: none; max-width: 600px; margin: 0 auto; animation: fadeIn .18s ease; }
  .tab-page.active { display: block; }
  @keyframes fadeIn { from { opacity: 0; transform: translateY(5px); } to { opacity: 1; transform: none; } }

  .card {
    background: var(--card); border: 1px solid var(--border);
    border-radius: 20px; padding: 14px; margin-bottom: 12px;
    box-shadow: 0 8px 24px rgba(0,0,0,.28);
  }
  .card-title { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .08em; margin-bottom: 10px; font-weight: 800; }
  .hero-card {
    background: linear-gradient(135deg, rgba(139,92,246,.22), rgba(217,70,239,.14), rgba(6,182,212,.12));
    border: 1px solid rgba(167,139,250,.32);
  }
  .grid2 { display: grid; grid-template-columns: repeat(2, minmax(0,1fr)); gap: 9px; }
  .grid3 { display: grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 8px; }
  .stat { background: var(--card2); border-radius: 15px; padding: 10px 12px; border: 1px solid rgba(255,255,255,.06); min-width: 0; }
  .stat-label { font-size: 11px; color: var(--muted); }
  .stat-val { font-size: 19px; font-weight: 900; margin-top: 3px; overflow-wrap: anywhere; }
  .stat-sub { font-size: 10px; color: var(--muted); margin-top: 2px; }

  .bar-wrap { height: 10px; background: rgba(255,255,255,.08); border-radius: 999px; overflow: hidden; margin: 8px 0 6px; }
  .bar-fill { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2), var(--cyan)); border-radius: 999px; transition: width .4s; }
  .row { display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); gap: 8px; }

  button {
    border: 0; border-radius: 14px; padding: 11px 12px; font-size: 13px; font-weight: 800;
    color: #fff; background: linear-gradient(135deg, #2b2b48, #1c1c30);
    border: 1px solid rgba(255,255,255,.09); cursor: pointer; transition: transform .1s, filter .15s;
  }
  button:active { transform: scale(.97); }
  button.primary { background: linear-gradient(135deg, #7c3aed, #c026d3); border: 0; box-shadow: 0 5px 18px rgba(139,92,246,.35); }
  button.gold { background: linear-gradient(135deg, #d97706, #f59e0b); color: #111827; border: 0; box-shadow: 0 5px 16px rgba(245,158,11,.3); }
  button.ok { background: linear-gradient(135deg, #15803d, #052e16); border: 1px solid rgba(34,197,94,.45); }
  button.danger { background: linear-gradient(135deg, #991b1b, #450a0a); border: 1px solid rgba(239,68,68,.45); }
  button.sm { padding: 6px 9px; font-size: 11px; border-radius: 10px; }
  button.ghost { background: rgba(255,255,255,.06); border: 1px solid rgba(255,255,255,.12); }

  input, textarea, select {
    width: 100%; background: rgba(12,12,22,.92); color: var(--text);
    border: 1px solid rgba(255,255,255,.13); border-radius: 13px;
    padding: 10px 12px; font-size: 14px; outline: none;
  }
  input:focus, textarea:focus { border-color: var(--accent); box-shadow: 0 0 0 2px rgba(139,92,246,.2); }
  textarea { resize: vertical; min-height: 70px; }

  .chat-list { display: flex; flex-direction: column; gap: 10px; margin-bottom: 12px; }
  .msg {
    max-width: 92%; padding: 10px 13px; border-radius: 18px; font-size: 14px; line-height: 1.45;
    white-space: pre-wrap; word-break: break-word; position: relative; animation: fadeIn .16s ease;
  }
  .msg.user { align-self: flex-end; background: linear-gradient(135deg, #4f46e5, #9333ea); border-bottom-right-radius: 5px; }
  .msg.bot { align-self: flex-start; background: var(--card2); border: 1px solid var(--border); border-bottom-left-radius: 5px; }
  .msg.bot img, .msg.user img { max-width: 100%; border-radius: 12px; margin-top: 8px; display: block; }
  .msg-meta { font-size: 10px; color: var(--muted); margin-top: 6px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .msg-copy { background: rgba(255,255,255,.07); border: 1px solid rgba(255,255,255,.15); color: #cbd5e1; font-size: 10px; padding: 2px 7px; border-radius: 7px; cursor: pointer; }
  .cursor { display: inline-block; color: #f472b6; animation: blink 1s infinite; }
  @keyframes blink { 50% { opacity: 0; } }
  .msg blockquote {
    border-left: 3px solid var(--accent2);
    padding: 5px 9px; margin: 6px 0; color: #e9d5ff;
    background: rgba(139,92,246,.12); border-radius: 8px;
  }
  .msg spoiler, .spoiler { background: #1e1e32; color: transparent; border-radius: 4px; padding: 0 3px; transition: .2s; cursor: pointer; }
  .msg spoiler:hover, .spoiler:hover { color: var(--text); }

  .chat-input-bar, .global-input-bar {
    position: fixed; bottom: 62px; left: 0; right: 0;
    background: rgba(10,10,20,.95); backdrop-filter: blur(16px);
    border-top: 1px solid var(--border);
    padding: 7px 10px; display: none; gap: 7px; align-items: flex-end; z-index: 25;
  }
  .chat-input-bar textarea, .global-input-bar textarea { min-height: 38px; max-height: 100px; padding: 8px 11px; border-radius: 14px; flex: 1; }
  .bottom-nav {
    position: fixed; bottom: 0; left: 0; right: 0; height: 62px;
    background: rgba(8,8,16,.97); border-top: 1px solid var(--border);
    display: flex; z-index: 35;
  }
  .nav-btn {
    flex: 1; display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 2px; background: none; border: 0; color: var(--muted); font-size: 9px; font-weight: 800;
    border-radius: 0; padding: 0; min-width: 0;
  }
  .nav-btn .ico { font-size: 18px; line-height: 1; }
  .nav-btn.active { color: #e9d5ff; background: rgba(139,92,246,.14); box-shadow: inset 0 2px 0 #a855f7; }

  .toast {
    display: none; position: fixed; left: 50%; bottom: 128px; transform: translateX(-50%);
    background: #1d1d35; color: #fff; padding: 10px 15px; border-radius: 14px;
    font-size: 12px; font-weight: 700; border: 1px solid rgba(255,255,255,.16);
    z-index: 120; max-width: 90%; text-align: center; box-shadow: 0 8px 24px rgba(0,0,0,.45);
  }
  .toast.show { display: block; }
  .chips { display: flex; gap: 6px; flex-wrap: nowrap; overflow-x: auto; margin-bottom: 8px; padding-bottom: 2px; scrollbar-width: none; }
  .chips::-webkit-scrollbar { display: none; }
  .chip {
    font-size: 11px; font-weight: 700; padding: 6px 10px; border-radius: 999px;
    background: rgba(139,92,246,.14); border: 1px solid rgba(139,92,246,.32);
    color: #ddd6fe; cursor: pointer; white-space: nowrap; flex-shrink: 0;
  }
  .chip.active { background: linear-gradient(135deg, #7c3aed, #c026d3); color: #fff; border-color: transparent; }
  .topic-bar { display: flex; gap: 6px; overflow-x: auto; margin-bottom: 10px; scrollbar-width: none; }
  .topic-bar::-webkit-scrollbar { display: none; }
  .muted { color: var(--muted); font-size: 12px; }
  .err-txt { color: #fca5a5; font-size: 12px; }
  .ok-txt { color: #86efac; font-size: 12px; }

  .list-item {
    background: var(--card2); border: 1px solid rgba(255,255,255,.07);
    border-radius: 14px; padding: 10px 12px; margin-bottom: 7px; font-size: 12px;
  }
  .flex { display: flex; gap: 8px; align-items: center; }
  .flex > * { flex: 1; }
  .row-btns { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 7px; }
  pre { white-space: pre-wrap; font-size: 10px; max-height: 260px; overflow: auto; background: rgba(0,0,0,.35); padding: 8px; border-radius: 10px; }

  .badge {
    display: inline-flex; align-items: center; font-size: 10px; font-weight: 800;
    padding: 2px 7px; border-radius: 999px; margin-right: 4px; margin-top: 3px;
    border: 1px solid rgba(255,255,255,.15);
  }
  .badge.owner { background: rgba(251,191,36,.2); color: #fde68a; border-color: rgba(251,191,36,.5); }
  .badge.mod { background: rgba(34,197,94,.18); color: #86efac; border-color: rgba(34,197,94,.45); }
  .badge.vip { background: rgba(217,70,239,.2); color: #f5d0fe; border-color: rgba(217,70,239,.45); }
  .badge.free { background: rgba(148,163,184,.14); color: #cbd5e1; border-color: rgba(148,163,184,.28); }
  .badge.lvl { background: rgba(139,92,246,.22); color: #ddd6fe; border-color: rgba(139,92,246,.45); font-family: ui-monospace, monospace; }

  .g-msg {
    background: var(--card2); border: 1px solid rgba(255,255,255,.07);
    border-radius: 16px; padding: 11px 12px; margin-bottom: 9px; animation: fadeIn .15s ease;
  }
  .g-msg.me { border-color: rgba(139,92,246,.55); background: rgba(139,92,246,.13); }
  .g-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin-bottom: 4px; font-size: 11px; flex-wrap: wrap; }
  .g-name { font-weight: 900; color: #ede9fe; }
  .g-time { color: var(--muted); font-size: 10px; }
  .g-text { font-size: 13.5px; line-height: 1.42; white-space: pre-wrap; word-break: break-word; margin-top: 3px; }
  .g-mod { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 9px; padding-top: 8px; border-top: 1px dashed rgba(255,255,255,.08); }
  .g-mod-btn {
    font-size: 10px; font-weight: 800; padding: 5px 8px; border-radius: 9px;
    border: 1px solid rgba(255,255,255,.12); background: rgba(18,18,32,.9);
    color: #e2e8f0; cursor: pointer; line-height: 1;
  }
  .g-mod-btn.mute { border-color: rgba(245,158,11,.45); color: #fcd34d; }
  .g-mod-btn.unmute { border-color: rgba(34,197,94,.45); color: #86efac; }
  .g-mod-btn.ban { border-color: rgba(239,68,68,.45); color: #fca5a5; }
  .g-mod-btn.del { border-color: rgba(148,163,184,.45); color: #cbd5e1; }
  .g-mod-btn.wipe { border-color: rgba(168,85,247,.45); color: #e9d5ff; }
  .g-mod-btn.vip { border-color: rgba(251,191,36,.45); color: #fde68a; }
  .g-mod-btn.req { border-color: rgba(34,197,94,.45); color: #86efac; }
  .g-mod-btn.report { border-color: rgba(244,63,94,.4); color: #fda4af; }

  /* MODALS */
  .modal-overlay {
    position: fixed; inset: 0; background: rgba(4,4,12,.76); backdrop-filter: blur(8px);
    z-index: 100; display: none; align-items: flex-end; justify-content: center;
  }
  .modal-overlay.open { display: flex; }
  .modal-sheet {
    width: 100%; max-width: 580px; max-height: 86vh; overflow-y: auto;
    background: linear-gradient(180deg, #161629 0%, #0e0e1c 100%);
    border: 1px solid rgba(255,255,255,.12); border-bottom: 0;
    border-radius: 26px 26px 0 0; padding: 14px 14px 28px;
    box-shadow: 0 -12px 40px rgba(0,0,0,.55); animation: sheetUp .22s ease;
  }
  @keyframes sheetUp { from { transform: translateY(30px); opacity: .4; } to { transform: none; opacity: 1; } }
  .modal-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 12px; }
  .modal-title { font-size: 16px; font-weight: 900; }
  .modal-close { background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.14); color: #fff; width: 32px; height: 32px; border-radius: 50%; padding: 0; font-size: 16px; display: flex; align-items: center; justify-content: center; }

  .online-user-card {
    display: flex; align-items: center; gap: 10px; padding: 10px;
    background: var(--card2); border: 1px solid rgba(255,255,255,.07);
    border-radius: 15px; margin-bottom: 7px;
  }
  .avatar {
    width: 40px; height: 40px; border-radius: 50%; flex: 0 0 40px;
    background: linear-gradient(135deg, #7c3aed, #ec4899);
    display: flex; align-items: center; justify-content: center;
    font-weight: 900; font-size: 16px; position: relative;
  }
  .avatar .online-mark {
    position: absolute; right: 0; bottom: 0; width: 11px; height: 11px;
    border-radius: 50%; background: #22c55e; border: 2px solid #101020;
  }

  .plan-card {
    background: var(--card2); border: 1px solid rgba(255,255,255,.09);
    border-radius: 18px; padding: 13px; margin-bottom: 10px; position: relative; overflow: hidden;
  }
  .plan-card.hot { border-color: rgba(251,191,36,.55); background: linear-gradient(135deg, rgba(251,191,36,.1), rgba(139,92,246,.14)); }
  .plan-tag {
    position: absolute; top: 0; right: 0; font-size: 9px; font-weight: 900;
    padding: 4px 10px; border-radius: 0 0 0 12px;
    background: linear-gradient(135deg, #f59e0b, #ef4444); color: #fff;
  }
  .plan-head { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .plan-title { font-weight: 900; font-size: 15px; }
  .plan-price { font-weight: 900; font-size: 16px; color: #fde68a; white-space: nowrap; }
  .plan-old { font-size: 11px; color: var(--muted); text-decoration: line-through; margin-right: 5px; font-weight: 600; }
  .plan-feats { font-size: 11px; color: #cbd5e1; margin: 6px 0 9px; line-height: 1.45; }
  .discount-banner {
    background: linear-gradient(135deg, rgba(34,197,94,.22), rgba(6,182,212,.18));
    border: 1px solid rgba(34,197,94,.5); color: #bbf7d0;
    padding: 9px 12px; border-radius: 14px; font-size: 12px; font-weight: 800; margin-bottom: 10px;
  }

  .shop-fab {
    position: fixed; right: 12px; bottom: 68px; z-index: 28;
    padding: 11px 16px; border-radius: 999px; border: 0;
    background: linear-gradient(135deg, #f59e0b, #ec4899);
    color: #fff; font-weight: 800; font-size: 13px;
    box-shadow: 0 6px 20px rgba(236,72,153,.45);
    cursor: pointer;
  }
  .modal-overlay {
    position: fixed; inset: 0; background: rgba(0,0,0,.78);
    backdrop-filter: blur(6px); z-index: 200;
    display: none; align-items: center; justify-content: center; padding: 12px;
  }
  .modal-overlay.show { display: flex; }
  .modal-box {
    background: #171726; border: 1px solid rgba(255,255,255,.12);
    border-radius: 18px; width: 100%; max-width: 520px;
    max-height: 86vh; overflow-y: auto; padding: 16px;
  }
  .modal-head {
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 12px; font-weight: 800; font-size: 16px;
  }
  .modal-close {
    background: rgba(255,255,255,.08); border: 1px solid rgba(255,255,255,.15);
    color: #fff; border-radius: 10px; padding: 5px 10px; font-size: 12px; cursor: pointer;
  }

</style>
</head>
<body>

</div>
<div class="topbar">
  <div class="brand">⚡ Добрый <span>Дон</span></div>
  <div class="top-right">
    <div class="pill online-pill" id="online-pill" onclick="openOnlineModal()">
      <span class="online-dot"></span> <b id="online-count">0</b>
    </div>
    <div class="pill vip-pill" onclick="openShopModal()">💎 VIP</div>
    <div class="pill" id="status-pill" onclick="switchTab('profile')">загрузка…</div>
  </div>
</div>

<div class="content" id="content">
  <div class="tab-page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')">🌤 Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')">🪙 Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</div>
      <div class="chip" onclick="openShopModal()">💎 Купить VIP</div>
      <div class="chip" onclick="clearChatUi()">🧹 Очистить экран</div>
    </div>
    <div class="topic-bar" id="chat-topics"></div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <div class="tab-page" id="page-global">
    <div class="card hero-card" style="padding:11px 13px">
      <div class="flex" style="justify-content:space-between">
        <div>
          <div style="font-weight:900;font-size:15px">🌍 Глобальный чат</div>
          <div class="muted">Общайся со всеми участниками · <span id="global-online-txt">0 в сети</span></div>
        </div>
        <button class="sm ghost" onclick="loadGlobalChat(true)">🔄</button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <div class="tab-page" id="page-pics">
    <div class="card">
      <div class="card-title">🎨 Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: неоновый киберпанк-город под дождём"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="genPicture()">✨ Нарисовать</button>
      <div id="pic-status" class="muted" style="margin-top:8px"></div>
      <div id="pic-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="card-title">🪄 Изменить фото</div>
      <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
      <textarea id="edit-instruction" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
      <button class="primary" style="width:100%;margin-top:10px" onclick="editPhoto()">🪄 Изменить фото</button>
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
  <button class="sm ghost" onclick="document.getElementById('chat-photo').click()">📷</button>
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
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclic
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch (e) {}
let initData = "";
try { if (window.Telegram && window.Telegram.WebApp) { initData = window.Telegram.WebApp.initData || ""; } } catch(e) { console.error("initData err", e); }
let currentProfile = null;
let currentEconomy = {};
let onlineCache = [];
let chatPhotoB64 = null;
let chatPhotoMime = "image/jpeg";
let adminTab = "overview";
let activeTopicId = null;
let topicsCache = [];
let globalTimer = null;
let heartbeatTimer = null;
let globalLastCount = -1;

function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  setTimeout(() => el.classList.remove("show"), 2500);
}
function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function safeMdLite(s) {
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
  t = t.replace(/\|\|(.+?)\|\|/g, "<spoiler>$1</spoiler>");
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
      st.el.innerHTML = safeMdLite(st.shown) + '<span class="cursor">▍</span>';
      const c = document.getElementById("content");
      if (c) c.scrollTop = c.scrollHeight;
    } else {
      st.el.innerHTML = safeMdLite(st.shown);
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
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok || data.ok === false) {
    let msg = data.error || ("HTTP " + res.status);
    try {
      if (msg && msg.startsWith("{") && msg.endsWith("}")) {
        const parsed = JSON.parse(msg);
        if (parsed && parsed.error) msg = parsed.error;
      }
    } catch (e) {}
    throw new Error(msg);
  }
  return data;
}

function closeModal(id) {
  const el = document.getElementById(id);
  if (el) el.classList.remove("open");
}

function updateOnlineUI(count, list) {
  if (typeof count === "number") {
    const el = document.getElementById("online-count");
    if (el) el.textContent = count;
    const g = document.getElementById("global-online-txt");
    if (g) g.textContent = count + " в сети";
    const om = document.getElementById("online-modal-count");
    if (om) om.textContent = count;
  }
  if (Array.isArray(list)) {
    onlineCache = list;
  }
}

function renderOnlineModal() {
  const root = document.getElementById("online-list");
  const list = onlineCache || [];
  document.getElementById("online-modal-count").textContent = list.length;
  if (!list.length) {
    root.innerHTML = '<div class="card muted" style="text-align:center">Сейчас никого нет в сети. Зайди и будь первым!</div>';
    return;
  }
  root.innerHTML = list.map(u => {
    const initial = (u.name || "U").charAt(0).toUpperCase();
    const badges = (u.badges || []).map(b =>
      '<span class="badge ' + esc(b.cls || "free") + '">' + esc(b.text) + '</span>'
    ).join("");
    const sub = u.username ? ("@" + esc(u.username)) : ("ID " + u.uid);
    const lvl = '<span class="badge lvl">Lv.' + (u.level || 1) + ' · ' + esc(u.rank || "") + '</span>';
    return '<div class="online-user-card">' +
      '<div class="avatar">' + esc(initial) + '<span class="online-mark"></span></div>' +
      '<div style="flex:1;min-width:0">' +
        '<div style="font-weight:900;font-size:13px">' + esc(u.name || sub) + '</div>' +
        '<div class="muted" style="font-size:11px">' + sub + '</div>' +
        '<div style="margin-top:2px">' + lvl + badges + '</div>' +
      '</div>' +
      '<div class="muted" style="font-size:10px;white-space:nowrap">онлайн</div>' +
    '</div>';
  }).join("");
}

async function openOnlineModal() {
  document.getElementById("online-modal").classList.add("open");
  renderOnlineModal();
  try {
    const r = await api("/api/miniapp/heartbeat");
    updateOnlineUI(r.online, r.online_users);
    renderOnlineModal();
  } catch (e) {}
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
  let h = safeMdLite(text || "");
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
      let errMsg = "HTTP " + res.status;
      try {
        const j = await res.json();
        if (j && j.error) errMsg = j.error;
      } catch (_) {
        try {
          const txt = await res.text();
          if (txt) {
            try { const j2 = JSON.parse(txt); errMsg = j2.error || txt; } catch (_) { errMsg = txt; }
          }
        } catch (_) {}
      }
      throw new Error(errMsg);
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
    let htmlOut = safeMdLite(full || "…");
    if (imageOut) htmlOut += '<img src="data:image/jpeg;base64,' + imageOut + '">';
    htmlOut += '<div class="msg-meta">' + (meta ? esc(meta) + ' ' : '') + '<button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    const c = document.getElementById("content");
    c.scrollTop = c.scrollHeight;
    loadChatHistory(true);
    if (!meta && text && /рулет|лимит/i.test(full)) {}
  } catch (e) {
    stopTyping();
    let msg = e.message || "Ошибка";
    let htmlErr = '<div class="err-txt" style="font-weight:700">⚠️ ' + esc(msg) + '</div>';
    if (/лимит/i.test(msg)) {
          htmlErr += `<div class="row-btns">
            <button class="sm primary" onclick="openShopModal()">💎 Купить VIP / Запросы</button>
            <button class="sm ok" onclick="switchTab('profile')">🎰 Рулетка</button>
          </div>`;
        }
        botDiv.innerHTML = htmlErr;
  }
}
function copyMsg(btn) {
  try {
    const box = btn.closest(".msg");
    const txt = box ? box.innerText.replace(/\nкопировать$/, "") : "";
    navigator.clipboard.writeText(txt);
    toast("📋 Скопировано");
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
        hint.textContent = "Напиши первое сообщение - история сохранится.";
        list.appendChild(hint);
      } else {
        msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
      }
    }
  } catch (e) {}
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
  try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("🧠 Тема загружена"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function createTopicFromChat() {
  try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("🆕 Новая тема"); }
  catch (e) { toast("Ошибка: " + e.message); }
}
async function loadTopics() {
  const root = document.getElementById("topics-root");
  root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length) { root.innerHTML = '<div class="muted">Тем пока нет. Напиши сообщение в чат - создам автоматически.</div>'; return; }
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
  try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); await loadChatHistory(); toast("🧠 Загружено"); }
  catch (e) { toast("Ошибка: " + e.message); }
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
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    if (!msgs.length) {
      list.innerHTML = `<div class="card muted" style="text-align:center">Пока никто ничего не написал. Будь первым!</div>`;
      return;
    }
    const c = document.getElementById("content");
    const nearBottom = (c.scrollHeight - c.scrollTop - c.clientHeight) < 180;
    list.innerHTML = msgs.map(m => {
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"});
      const lv = m.level || 1;
      const rk = m.rank || "";
      const badges = (m.badges || []).map(b => `<span class="badge ${esc(b.cls || "free")}">${esc(b.text)}</span>`).join("");
      const modBar = (canMod && m.uid !== myUid) ? (
        `<div class="row-btns" style="margin-top:6px">` +
        `<button class="sm" onclick="event.stopPropagation();openUserProfileModal(${m.uid})">👤 Профиль</button>` +
        `<button class="sm" onclick="event.stopPropagation();quickMod(${m.uid},'mute')">🔇 Мут</button>` +
        `<button class="sm" onclick="event.stopPropagation();quickMod(${m.uid},'warn')">⚠️ Варн</button>` +
        `<button class="sm danger" onclick="event.stopPropagation();quickMod(${m.uid},'ban')">🚫 Бан</button>` +
        `</div>`
      ) : "";
      return `<div class="g-msg ${isMe ? "me" : ""}">` +
        `<div class="g-head" onclick="openUserProfileModal(${m.uid})" style="cursor:pointer">` +
          `<div class="g-name">${esc(m.name || ("ID " + m.uid))} ` +
            `<span class="badge free">Ур.${lv} ${esc(rk)}</span> ${badges}` +
          `</div>` +
          `<div class="g-time">${ts}</div>` +
        `</div>` +
        `<div class="g-text">${esc(m.text || "")}</div>` +
        modBar +
      `</div>`;
    }).join("");
    if (forceScroll || nearBottom) c.scrollTop = c.scrollHeight;
  } catch (e) {
    if (forceScroll) list.innerHTML = `<div class="card err-txt">Ошибка: ${esc(e.message)}</div>`;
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
    out.innerHTML = '<img style="width:100%;border-radius:16px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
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
    out.innerHTML = '<img style="width:100%;border-radius:16px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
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
  const disc = Number((currentEconomy && currentEconomy.discount) || 0);
  const shopBanner = '<div class="card hero-card" style="display:flex;justify-content:space-between;align-items:center;gap:10px">' +
    '<div><div style="font-weight:900;font-size:15px">💎 VIP Подписка & ⚡ Запросы</div>' +
    '<div class="muted">' + (p.vip ? 'VIP активен' + vipDate : 'Безлимит, Эксперт-режим и x2 XP') + (disc > 0 ? ' · 🔥 скидка ' + disc + '%' : '') + '</div></div>' +
    '<button class="gold sm" style="flex:0 0 auto" onclick="openShopModal()">Магазин</button></div>';

  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">' +
      '<div class="avatar" style="width:54px;height:54px;flex:0 0 54px;font-size:22px">' + esc(initial) + '</div>' +
      '<div style="flex:1;min-width:0">' +
        '<div style="font-weight:900;font-size:17px">' + esc(p.name) + '</div>' +
        '<div class="muted">' + (p.username ? "@" + esc(p.username) : "ID " + p.uid) + '</div>' +
        '<div style="margin-top:3px">' + badgesHtml + '</div>' +
        (p.vip ? '<div class="muted" style="margin-top:3px">💎 VIP' + vipDate + '</div>' : '') +
      '</div>' +
    '</div>' +
    shopBanner +
    '<div class="card" style="padding:10px 14px;display:flex;justify-content:space-between;align-items:center;cursor:pointer" onclick="openOnlineModal()">' +
      '<div class="muted">👥 Сейчас в приложении</div>' +
      '<b style="font-size:15px;color:#86efac" id="prof-online">' + (p.online || 0) + '</b>' +
    '</div>' +
    '<div class="card"><div class="card-title">Ранг и XP</div>' +
      '<div style="font-size:18px;font-weight:900">' + esc(p.rank) + '</div>' +
      '<div class="bar-wrap"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row"><span>Ур. ' + p.level + ' · ' + p.xp_prog + '/' + p.xp_need + ' XP</span><span>до ' + (p.level + 1) + ': ' + p.xp_next + ' XP</span></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">Активность</div><div class="grid2">' +
      '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">' + (p.vip ? '♾' : p.requests_total) + '</div><div class="stat-sub">дн: ' + (p.vip ? '∞' : p.requests_daily) + ' · доп: ' + p.requests_extra + '</div></div>' +
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">' + p.used_today + (p.vip ? '' : '/' + p.limit_val) + '</div><div class="stat-sub">запросов</div></div>' +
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
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>' +
      '<div class="muted" style="word-break:break-all;margin-bottom:8px">' + esc(p.ref_link) + '</div>' +
      '<button class="sm ghost" style="width:100%" onclick="copyRef(\'' + esc(p.ref_link) + '\')">📋 Копировать ссылку</button>' +
    '</div>';
}
function copyRef(link) {
  try { navigator.clipboard.writeText(link); toast("📋 Ссылка скопирована"); } catch (e) {}
}
async function loadProfile() {
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    currentEconomy = r.economy || {};
    updateOnlineUI(r.profile.online, r.online_users);
    renderProfile(r.profile);
    const pill = document.getElementById("status-pill");
    if (pill) {
      const mainBadge = (r.profile.badges || [])[0];
      pill.textContent = mainBadge ? mainBadge.text + (r.profile.vip && mainBadge.cls !== "vip" ? " · 💎" : "") : "🎫 Участник";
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
  const code = (document.getElementById("promo-code").value || "").trim();
  if (!code) return toast("Введи промокод");
  const res = document.getElementById("promo-res");
  res.textContent = "⏳ Проверяю...";
  try {
    const r = await api("/api/miniapp/promo", { code });
    if (r.ok) {
      res.textContent = "✅ " + (r.message || "Промокод активирован!");
      toast("✅ Промокод активирован!");
      loadProfile();
    } else {
      res.textContent = "❌ " + (r.error || "Неверный промокод");
    }
  } catch (e) {
    res.textContent = "❌ Ошибка: " + e.message;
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
    const banned = (r.banned || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> - ' + esc(u.reason || "-") + '</div>').join("") || '<div class="muted">никого</div>';
    const muted = (r.muted || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> - до ' + esc(u.until || "-") + '</div>').join("") || '<div class="muted">никого</div>';
    const online = (r.online || []).map(uid => '<code>' + uid + '</code>').join(", ") || "никого";
    const reports = (r.reports || []).map(x => '<div class="list-item"><code>' + x.from + '</code> → <code>' + x.target + '</code>: ' + esc(x.text || "") + '</div>').join("") || '<div class="muted">жалоб нет</div>';
    root.innerHTML =
      '<div class="card hero-card"><div class="card-title">🛡 Панель модератора</div>' +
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
        '<button class="sm ok" onclick="modUserAction(' + u.uid + ',\'unmute\',0)">Размут</button>' +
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
  const tabsHtml = '<div class="chips">' + ADMIN_TABS.map(t =>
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
    '<div class="list-item"><b>' + esc(p.name) + '</b> - ' + (p.available ? "🟢" : "🟡") +
    ' · OK: ' + p.ok + ' · ERR: ' + p.err +
    ' · ср. ' + (p.avg_ms ? (p.avg_ms / 1000).toFixed(2) + "с" : "-") +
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
    '<div class="list-item"><b>' + esc(p.code) + '</b> - ' + (p.type === "vip" ? "VIP" : "Запросы") + ' ' + p.value + ' (осталось ' + p.uses_left + '/' + p.total_uses + ')' +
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
  const banned = (r.banned || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> - ' + esc(u.reason || "-") + '</div>').join("") || '<div class="muted">никого</div>';
  const muted = (r.muted || []).map(u => '<div class="list-item"><code>' + u.uid + '</code> - до ' + esc(u.until || "-") + '</div>').join("") || '<div class="muted">никого</div>';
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
      '<div class="muted">Текущая: <code>' + esc(r.model || "-") + '</code></div>' +
      '<input id="adm-model" placeholder="Например gemini-2.5-flash" value="' + esc(r.model || "") + '" style="margin-top:8px">' +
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
    '<div class="card"><div class="card-title">💰 Экономика и скидки</div>' +
      '<div class="grid2">' +
        '<div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">' + (e.discount || 0) + '%</div><div class="stat-sub">до ' + esc(e.discount_until || "-") + '</div></div>' +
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
  const funnelTxt = Object.keys(funnel).map(k => k + ": " + funnel[k]).join(" · ") || "-";
  const ret = r.retention || {};
  const hours = r.hours || {};
  const topHours = Object.keys(hours).map(h => [h, hours[h]]).sort((a,b) => b[1]-a[1]).slice(0, 5).map(p => p[0] + "ч: " + p[1]).join(" · ") || "-";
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
    '<div class="list-item"><i>' + esc(x.ts) + '</i> - ' + esc(x.text) + '</div>'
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

/* ================= HEARTBEAT & INIT ================= */
async function sendHeartbeat(silent) {
  try {
    const r = await api("/api/miniapp/heartbeat");
    updateOnlineUI(r.online, r.online_users);
    if (!silent) renderOnlineModal();
  } catch (e) {}
}
function startHeartbeat() {
  sendHeartbeat(true);
  if (heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = setInterval(() => sendHeartbeat(true), 20000);
}
function getOrCreateGuestInit() {
  let gid = null;
  try { gid = localStorage.getItem("guest_uid"); } catch(e) {}
  if (!gid) {
    const q = new URLSearchParams(location.search);
    gid = q.get("user_id") || q.get("uid") || "750000001";
    try { localStorage.setItem("guest_uid", gid); } catch(e) {}
  }
  const uidNum = parseInt(gid, 10) || 750000001;
  const userObj = { id: uidNum, first_name: "Гость", username: "guest", language_code: "ru" };
  const authDate = Math.floor(Date.now() / 1000);
  return "query_id=guest&user=" + encodeURIComponent(JSON.stringify(userObj)) + "&auth_date=" + authDate + "&hash=guest";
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

/* ================= SHOP & USER MODALS ================= */
window.closeModals = function() {
  document.querySelectorAll(".modal-overlay").forEach(el => el.classList.remove("show"));
};

window.openShopModal = function() {
  const box = document.getElementById("shop-modal-body");
  const shop = document.getElementById("shop-modal");
  if (!box || !shop) return;
  const isAdmin = currentProfile && currentProfile.is_admin;
  box.innerHTML = `
    <div class="modal-head">
      <span>🛒 Магазин VIP & Запросов</span>
      <button class="modal-close" onclick="closeModals()">✕</button>
    </div>
    ${isAdmin ? '<div class="ok-txt" style="margin-bottom:8px">👑 Режим Создателя: выдача мгновенная</div>' : '<div class="muted" style="margin-bottom:8px">Оплата через @idobrynia или заявка админу</div>'}
    <div class="card-title">💎 VIP подписка</div>
    <div class="grid2" style="margin-bottom:12px">
      <button class="primary" onclick="buyShopItem('vip',1)">VIP 1 день</button>
      <button class="primary" onclick="buyShopItem('vip',7)">VIP 7 дней</button>
      <button class="primary" onclick="buyShopItem('vip',30)">VIP 30 дней</button>
      <button class="primary" onclick="buyShopItem('vip',365)">VIP 365 дней</button>
    </div>
    <div class="card-title">⚡ Доп. запросы (навсегда)</div>
    <div class="grid3" style="margin-bottom:10px">
      <button class="ok" onclick="buyShopItem('requests',50)">+50</button>
      <button class="ok" onclick="buyShopItem('requests',100)">+100</button>
      <button class="ok" onclick="buyShopItem('requests',500)">+500</button>
    </div>
    <button style="width:100%;margin-top:6px" onclick="window.open('https://t.me/idobrynia','_blank')">💬 Написать @idobrynia</button>
  `;
  shop.classList.add("show");
};

window.buyShopItem = async function(item, value) {
  try {
    const payload = item === "vip" ? { item, days: value } : { item, amount: value };
    const r = await api("/api/miniapp/shop_buy", payload);
    toast(r.message || "✅ Готово!");
    closeModals();
    loadProfile();
  } catch (e) {
    toast("❌ " + e.message);
  }
};

window.quickMod = async function(uid, action) {
  try {
    const r = await api("/api/miniapp/mod_action", { uid, action, value: action === "mute" ? 60 : 1 });
    toast(r.message || "✅ Выполнено");
    loadGlobalChat(true);
  } catch (e) {
    toast("❌ " + e.message);
  }
};

window.openUserProfileModal = async function(uid) {
  const box = document.getElementById("user-modal-body");
  const modal = document.getElementById("user-modal");
  if (!box || !modal) return;
  box.innerHTML = `<div class="modal-head"><span>👤 Профиль</span><button class="modal-close" onclick="closeModals()">✕</button></div><div class="muted">Загрузка…</div>`;
  modal.classList.add("show");
  try {
    const r = await api("/api/miniapp/user_view", { uid });
    const p = r.profile || {};
    const topics = r.topics || [];
    const canEdit = r.can_edit;
    const badges = (p.badges || []).map(b => `<span class="badge ${esc(b.cls || "free")}">${esc(b.text)}</span>`).join("");
    const topicsHtml = topics.length
      ? topics.map(t => `<div class="list-item"><b>🧠 ${esc(t.title)}</b> · ${t.count} сообщ. <button class="sm ok" style="float:right" onclick="viewUserTopic(${uid},'${esc(t.id)}')">Открыть</button></div>`).join("")
      : `<div class="muted">Тем нет</div>`;
    const editHtml = canEdit ? `
      <div class="card-title" style="margin-top:12px">🛡 Управление профилем</div>
      <div class="row-btns">
        <button class="sm ok" onclick="modAction(${uid},'vip',7)">+VIP 7д</button>
        <button class="sm ok" onclick="modAction(${uid},'vip',30)">+VIP 30д</button>
        <button class="sm danger" onclick="modAction(${uid},'vip',0)">Снять VIP</button>
        <button class="sm ok" onclick="modAction(${uid},'requests',100)">+100 запр.</button>
        <button class="sm ok" onclick="modAction(${uid},'xp_add',100)">+100 XP</button>
        <button class="sm" onclick="modAction(${uid},'reset_limit',0)">Сброс лимита</button>
        <button class="sm" onclick="modAction(${uid},'mute',60)">🔇 Мут 1ч</button>
        <button class="sm danger" onclick="modAction(${uid},'ban',1)">🚫 Бан</button>
        <button class="sm ok" onclick="modAction(${uid},'unban',1)">✅ Разбан</button>
        <button class="sm" onclick="modAction(${uid},'warn',1)">⚠️ Варн</button>
      </div>
    ` : "";
    box.innerHTML = `
      <div class="modal-head">
        <span>👤 ${esc(p.name || ("ID " + uid))} <span class="muted">#${uid}</span></span>
        <button class="modal-close" onclick="closeModals()">✕</button>
      </div>
      <div style="margin-bottom:8px">${badges}</div>
      <div class="card">
        <div style="font-weight:800">${esc(p.rank || "")} · Ур. ${p.level || 1}</div>
        <div class="bar-wrap"><div class="bar-fill" style="width:${p.xp_pct || 0}%"></div></div>
        <div class="row"><span>XP: ${p.xp || 0}</span><span>VIP: ${p.vip ? ("до " + esc((p.premium_until || "").slice(0,16))) : "нет"}</span></div>
      </div>
      <div class="grid2">
        <div class="stat"><div class="stat-label">Запросы</div><div class="stat-val">${p.requests_total || 0}</div></div>
        <div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">${p.referrals || 0}</div></div>
        <div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">${p.streak || 0}</div></div>
        <div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">${p.achievements || 0}</div></div>
      </div>
      ${editHtml}
      <div class="card-title" style="margin-top:12px">🧠 Темы пользователя</div>
      <div id="user-topics-box">${topicsHtml}</div>
      <div id="user-topic-reader" style="margin-top:10px"></div>
    `;
  } catch (e) {
    box.innerHTML = `<div class="modal-head"><span>Ошибка</span><button class="modal-close" onclick="closeModals()">✕</button></div><div class="err-txt">${esc(e.message)}</div>`;
  }
};

window.modAction = async function(uid, action, value) {
  try {
    const r = await api("/api/miniapp/mod_action", { uid, action, value });
    toast(r.message || "✅ Готово");
    if (action === "vip" && value === 0) {
      // обновить карточку
    }
    openUserProfileModal(uid);
  } catch (e) {
    toast("❌ " + e.message);
  }
};

window.viewUserTopic = async function(uid, tid) {
  const reader = document.getElementById("user-topic-reader");
  if (!reader) return;
  reader.innerHTML = `<div class="muted">Загрузка темы…</div>`;
  try {
    const r = await api("/api/miniapp/user_topic_messages", { uid, tid });
    const msgs = r.messages || [];
    reader.innerHTML = `<div class="card-title">Сообщения темы</div>` + (
      msgs.length
        ? msgs.map(m => `<div class="list-item"><b>${m.role === "user" ? "👤" : "🤖"}:</b> ${esc(m.content || "")}</div>`).join("")
        : `<div class="muted">Пусто</div>`
    );
  } catch (e) {
    reader.innerHTML = `<div class="err-txt">${esc(e.message)}</div>`;
  }
};


startMiniApp();
heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = setInterval(() => sendHeartbeat(true), 20000);
}
function getOrCreateGuestInit() {
  let gid = null;
  try { gid = localStorage.getItem("guest_uid"); } catch(e) {}
  if (!gid) {
    const q = new URLSearchParams(location.search);
    gid = q.get("user_id") || q.get("uid") || "750000001";
    try { localStorage.setItem("guest_uid", gid); } catch(e) {}
  }
  const uidNum = parseInt(gid, 10) || 750000001;
  const userObj = { id: uidNum, first_name: "Гость", username: "guest", language_code: "ru" };
  const authDate = Math.floor(Date.now() / 1000);
  return "query_id=guest&user=" + encodeURIComponent(JSON.stringify(userObj)) + "&auth_date=" + authDate + "&hash=guest";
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


# ================= AUTO-PATCH: SHOP / USER PROFILE / MOD / GLOBAL CHAT ENRICH =================
def _register_extra_routes(app, bot, mm):
    from aiohttp import web
    import json as _json
    from datetime import datetime as _dt, timedelta as _td

    async def shop_buy(request):
        body = await request.json()
        user = _get_auth_user(request, body, bot)
        if not user:
            return web.json_response({"ok": False, "error": "auth required"}, status=401)
        uid = int(user["id"])
        item = body.get("item")
        if item == "vip":
            days = int(body.get("days") or 7)
            if uid == ADMIN_ID:
                mm.set_premium(uid, days)
                return web.json_response({"ok": True, "message": f"👑 VIP на {days} дн. активирован (Создатель)"})
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"🛒 <b>Заявка на VIP</b>\n<blockquote>Пользователь <code>{uid}</code> ({html.escape(user.get('username') or user.get('first_name') or '')})\nХочет VIP на <b>{days} дней</b>.</blockquote>",
                    parse_mode="HTML"
                )
            except Exception:
                pass
            return web.json_response({"ok": True, "pending": True, "message": "Заявка отправлена @idobrynia. Напиши ему для оплаты."})
        elif item == "requests":
            amount = int(body.get("amount") or 50)
            if uid == ADMIN_ID:
                mm.add_extra_requests(uid, amount)
                return web.json_response({"ok": True, "message": f"👑 +{amount} запросов начислено (Создатель)"})
            try:
                await bot.send_message(
                    ADMIN_ID,
                    f"🛒 <b>Заявка на запросы</b>\n<blockquote>Пользователь <code>{uid}</code> ({html.escape(user.get('username') or user.get('first_name') or '')})\nХочет <b>+{amount} запросов</b>.</blockquote>",
                    parse_mode="HTML"
                )
            except Exception:
                pass
            return web.json_response({"ok": True, "pending": True, "message": "Заявка отправлена @idobrynia. Напиши ему для оплаты."})
        return web.json_response({"ok": False, "error": "unknown item"}, status=400)

    async def user_view(request):
        body = await request.json()
        user = _get_auth_user(request, body, bot)
        if not user:
            return web.json_response({"ok": False, "error": "auth required"}, status=401)
        req_uid = int(user["id"])
        target_uid = int(body.get("uid") or req_uid)
        can_edit = _is_moderator(mm, req_uid)
        prof = _build_profile(mm, target_uid, {"id": target_uid})
        topics = []
        if can_edit or req_uid == target_uid:
            try:
                topics = mm.admin_get_topics(target_uid) if hasattr(mm, "admin_get_topics") else []
            except Exception:
                topics = []
        return web.json_response({
            "ok": True,
            "profile": prof,
            "topics": topics,
            "can_edit": bool(can_edit or req_uid == ADMIN_ID),
        })

    async def user_topic_messages(request):
        body = await request.json()
        user = _get_auth_user(request, body, bot)
        if not user:
            return web.json_response({"ok": False, "error": "auth required"}, status=401)
        req_uid = int(user["id"])
        target_uid = int(body.get("uid") or req_uid)
        tid = str(body.get("tid") or "")
        if not (_is_moderator(mm, req_uid) or req_uid == target_uid):
            return web.json_response({"ok": False, "error": "forbidden"}, status=403)
        msgs = []
        try:
            if hasattr(mm, "admin_get_topic_messages"):
                msgs = mm.admin_get_topic_messages(target_uid, tid, limit=40) or []
            elif hasattr(mm, "get_topic_messages"):
                msgs = mm.get_topic_messages(target_uid, tid, limit=40) or []
        except Exception:
            msgs = []
        return web.json_response({"ok": True, "messages": msgs})

    async def mod_action(request):
        body = await request.json()
        user = _get_auth_user(request, body, bot)
        if not user:
            return web.json_response({"ok": False, "error": "auth required"}, status=401)
        req_uid = int(user["id"])
        if not _is_moderator(mm, req_uid):
            return web.json_response({"ok": False, "error": "только для админа/модера"}, status=403)
        target_uid = int(body.get("uid") or 0)
        action = str(body.get("action") or "")
        value = body.get("value", 0)
        if not target_uid:
            return web.json_response({"ok": False, "error": "uid required"}, status=400)
        d = mm.get_user_data(target_uid)
        msg = "Готово"
        if action == "vip":
            days = int(value or 0)
            if days <= 0:
                d["premium_until"] = None
                msg = "VIP снят"
            else:
                mm.set_premium(target_uid, days)
                msg = f"VIP на {days} дн. выдан"
        elif action == "requests":
            amount = int(value or 50)
            mm.add_extra_requests(target_uid, amount)
            msg = f"+{amount} запросов начислено"
        elif action == "xp_add":
            amount = int(value or 100)
            d["xp"] = int(d.get("xp", 0) or 0) + amount
            msg = f"+{amount} XP"
        elif action == "mute":
            mins = int(value or 60)
            d["muted_until"] = (_dt.now() + _td(minutes=mins)).strftime("%Y-%m-%d %H:%M:%S")
            msg = f"Мут на {mins} мин."
        elif action == "ban":
            d["banned"] = True
            msg = "Забанен"
        elif action == "unban":
            d["banned"] = False
            msg = "Разбанен"
        elif action == "warn":
            d["warns"] = int(d.get("warns", 0) or 0) + 1
            msg = "Варн выдан"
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
            await bot.send_message(target_uid, f"🛡 Действие модератора: <b>{html.escape(msg)}</b>", parse_mode="HTML")
        except Exception:
            pass
        return web.json_response({"ok": True, "message": msg})

    app.router.add_post("/api/miniapp/shop_buy", shop_buy)
    app.router.add_post("/api/miniapp/user_view", user_view)
    app.router.add_post("/api/miniapp/user_topic_messages", user_topic_messages)
    app.router.add_post("/api/miniapp/mod_action", mod_action)

# Оборачиваем существующий обработчик /api/miniapp/global_chat для обогащения уровнями/рангами
_orig_setup_routes = setup_routes
def setup_routes(app, bot, mm):
    _orig_setup_routes(app, bot, mm)
    _register_extra_routes(app, bot, mm)
    from aiohttp import web
    import json as _json
    for route in list(app.router.routes()):
        if getattr(route, "path", "") == "/api/miniapp/global_chat" and getattr(route, "method", "") == "POST":
            orig_handler = route._handler
            async def wrapped_gc(request, _orig=orig_handler, _mm=mm):
                resp = await _orig(request)
                try:
                    if resp.status == 200 and getattr(resp, "text", None):
                        data = _json.loads(resp.text)
                        if isinstance(data, dict) and data.get("messages"):
                            for m in data["messages"]:
                                uid = int(m.get("uid") or 0)
                                if uid:
                                    ud = _mm.get_user_data(uid) if hasattr(_mm, "get_user_data") else {}
                                    xp = int(ud.get("xp", 0) or 0)
                                    lvl, _, _, _, _ = get_level_progress(xp)
                                    vip = bool(_mm.is_premium(uid)) if hasattr(_mm, "is_premium") else False
                                    m["level"] = lvl
                                    m["rank"] = get_rank(lvl)
                                    m["vip"] = vip
                                    m["badges"] = _role_badges(_mm, uid, vip=vip)
                            return web.json_response(data)
                except Exception:
                    pass
                return resp
            route._handler = wrapped_gc

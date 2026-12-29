import asyncio
import random
import string
import aiohttp
try:
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
except Exception:
    InlineKeyboardMarkup = None
    InlineKeyboardButton = None

"""Miniapp module for Добрый Дон bot (aiohttp + aiogram) — ULTRA UI Edition."""

import base64
import hashlib
import hmac
import json
import logging
import os
import time
import urllib.parse
from typing import Any, Optional

from aiohttp import web

logger = logging.getLogger(__name__)

# ────────────────────────── CONFIG ──────────────────────────
NL = "\n"
ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147"))
ONLINE_WINDOW = 120  # сек

RANKS = [
    (1, "Новичок 🐣"),
    (3, "Гопник 🧢"),
    (5, "Сисадмин 💻"),
    (7, "Авторитет 🕶"),
    (10, "Босс 👑"),
    (15, "Легенда Доброго 🔥"),
]

GLOBAL_CHAT_KEY = "global_chat_messages"
ONLINE_KEY = "online_users"

# ────────────────────────── PURE HELPERS ──────────────────────────


def get_rank(level: int) -> str:
    rank = RANKS[0][1]
    for lvl, name in RANKS:
        if level >= lvl:
            rank = name
    return rank


def get_level_progress(xp: int) -> tuple[int, int, int, int, int]:
    """Return (level, progress, need_step, need_next, pct)."""
    level = 1
    while 5 * level * (level + 1) <= xp:
        level += 1
    start = 5 * (level - 1) * level
    end = 5 * level * (level + 1)
    need_step = max(1, end - start)
    progress = xp - start
    need_next = max(0, end - xp)
    pct = min(100, max(0, int(progress / need_step * 100)))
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


def validate_init_data(init_data: str, bot_token: str) -> Optional[dict]:
    """Verify Telegram WebApp initData HMAC. Returns user dict or None."""
    if not init_data or not bot_token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        recv_hash = data.pop("hash", None)
        if not recv_hash:
            return None
        check_string = NL.join(f"{k}={v}" for k, v in sorted(data.items()))
        secret_key = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        calc_hash = hmac.new(secret_key, check_string.encode(), hashlib.sha256).hexdigest()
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


def _extract_init_data(request, body: Optional[dict] = None) -> str:
    hdr = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data")
    if hdr:
        return hdr
    if body and isinstance(body, dict) and body.get("init_data"):
        return str(body.get("init_data"))
    return request.query.get("init_data", "")


def _get_auth_user(request, body: Optional[dict], bot) -> Optional[dict]:
    token = _get_bot_token(bot)
    init_data = _extract_init_data(request, body)
    return validate_init_data(init_data, token)


def _is_admin(user: Optional[dict]) -> bool:
    return bool(user) and int(user.get("id", 0) or 0) == ADMIN_ID


def _is_moderator(mm, uid: int) -> bool:
    if uid == ADMIN_ID:
        return True
    try:
        if uid in (mm.list_moderators() or []):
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


def _role_badges(mm, uid: int, vip: bool = False) -> list[dict]:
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


def _build_profile(mm, uid: int, user_obj: Optional[dict]) -> dict:
    data: dict = {}
    try:
        data = mm.get_user_data(uid) or {}
    except Exception:
        pass

    xp = int(data.get("xp", 0) or 0)
    level, prog, need_step, need_next, pct = get_level_progress(xp)
    rank = get_rank(level)

    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        vip = bool(data.get("premium_until"))

    left_daily, extra, total_left = 0, 0, 0
    try:
        res = mm.get_requests_left(uid)
        if isinstance(res, (list, tuple)) and len(res) == 3:
            left_daily, extra, total_left = (int(res[0]), int(res[1]), int(res[2]))
    except Exception:
        pass

    refs = int(data.get("referrals", 0) or 0)
    bonus = int(data.get("bonus_requests", 0) or 0)
    used = int(data.get("daily_requests", 0) or 0)
    streak = int(data.get("streak", 0) or 0)

    achs_raw = data.get("achievements") or []
    achs = len(achs_raw) if isinstance(achs_raw, (list, tuple, set)) else int(achs_raw or 0)

    base_limit = 10 + max(0, level - 1) + refs * 5 + bonus
    limit_val = base_limit * 2 if vip else base_limit

    try:
        us = mm.get_user_settings(uid) or {}
    except Exception:
        us = {}

    first = (user_obj or {}).get("first_name") or ""
    last = (user_obj or {}).get("last_name") or ""
    name = (first + " " + last).strip() or data.get("name") or f"ID {uid}"
    username = ((user_obj or {}).get("username") or (data.get("username") or "")).lstrip("@")

    return {
        "uid": uid,
        "name": name,
        "username": username,
        "rank": rank,
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": need_step,
        "xp_next": need_next,
        "xp_pct": pct,
        "vip": vip,
        "premium_until": data.get("premium_until") or "",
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
        "ref_link": f"https://t.me/DonbryiBot?start=ref_{uid}",
        "is_admin": uid == ADMIN_ID,
        "is_mod": bool(_is_moderator(mm, uid) and uid != ADMIN_ID),
        "badges": _role_badges(mm, uid, vip=vip),
        "warns": int(data.get("warns", 0) or 0),
        "muted": bool(data.get("muted_until") and float(data["muted_until"]) > time.time()),
        "banned": bool(data.get("banned")),
    }


# ────────────────────────── ONLINE / LIMIT ──────────────────────────


def _touch_online(mm, uid: int) -> dict:
    now = time.time()
    try:
        data = mm.get_setting(ONLINE_KEY, {}) or {}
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
        mm.set_setting(ONLINE_KEY, cleaned)
    except Exception:
        pass
    return cleaned


def _online_ids(mm) -> list[int]:
    now = time.time()
    try:
        data = mm.get_setting(ONLINE_KEY, {}) or {}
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


def _online_users_info(mm) -> list[dict]:
    now = time.time()
    try:
        data = mm.get_setting(ONLINE_KEY, {}) or {}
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
            try:
                u = mm.peek_user(uid) or mm.get_user_data(uid) or {}
            except Exception:
                u = {}
            xp = int(u.get("xp", 0) or 0)
            level, *_ = get_level_progress(xp)
            try:
                vip = bool(mm.is_premium(uid))
            except Exception:
                vip = bool(u.get("premium_until"))
            uname = (u.get("username") or "").lstrip("@")
            name = u.get("name") or (("@" + uname) if uname else f"ID {uid}")
            is_adm = uid == ADMIN_ID
            is_mod = bool(_is_moderator(mm, uid) and not is_adm)
            out.append({
                "uid": uid,
                "name": name,
                "username": uname,
                "level": level,
                "rank": get_rank(level),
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


def _enrich_global_msg(mm, m: dict) -> dict:
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    try:
        u = mm.get_user_data(uid) or {}
    except Exception:
        u = {}
    xp = int(u.get("xp", 0) or 0)
    level, _p, _s, need_next, pct = get_level_progress(xp)

    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        vip = bool(u.get("premium_until"))
    is_adm = uid == ADMIN_ID
    is_mod = bool(_is_moderator(mm, uid) and not is_adm)

    try:
        muted = bool(mm.is_muted(uid))
    except Exception:
        muted = False
    try:
        banned = bool(mm.is_banned(uid))
    except Exception:
        banned = False

    out = dict(m)
    out.update({
        "level": level,
        "rank": get_rank(level),
        "xp": xp,
        "vip": vip,
        "is_admin": is_adm,
        "is_mod": is_mod,
        "badges": _role_badges(mm, uid, vip=vip),
        "level_pct": pct,
        "xp_next": max(0, need_next),
        "muted": muted,
        "banned": banned,
        "warns": int(u.get("warns", 0) or 0),
    })
    return out


def _can_spend(mm, uid: int, amount: int = 1) -> bool:
    if uid == ADMIN_ID:
        return True
    try:
        if mm.is_premium(uid):
            return True
    except Exception:
        pass
    try:
        return bool(mm.check_and_increment_limit(uid, amount=amount))
    except Exception:
        return True


def _normalize_topic_messages(mm, uid: int, tid: Optional[str]) -> list[dict]:
    msgs = []
    if tid:
        for method_name in ("get_topic_messages", "admin_get_topic_messages"):
            fn = getattr(mm, method_name, None)
            if not callable(fn):
                continue
            try:
                raw = fn(uid, tid, limit=60)
            except TypeError:
                try:
                    raw = fn(uid, tid)
                except Exception:
                    continue
            except Exception:
                continue
            if raw:
                msgs = raw
                break
    if not msgs:
        try:
            msgs = mm.get_topic_history(uid, limit=60) or []
        except Exception:
            msgs = []

    out = []
    for m in msgs:
        if not isinstance(m, dict):
            continue
        if m.get("role") == "system":
            continue
        content = m.get("content") or ""
        if not content:
            continue
        out.append({
            "role": "user" if m.get("role") == "user" else "bot",
            "content": str(content),
        })
    return out


# ────────────────────────── ULTRA HTML PAGE ──────────────────────────
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Ultra Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root{
    --bg:#04040a;
    --bg2:#0c0c1d;
    --card:rgba(16,16,32,.72);
    --card2:rgba(26,26,48,.85);
    --glass:rgba(255,255,255,.06);
    --border:rgba(255,255,255,.11);
    --purple:#8b5cf6;
    --pink:#ec4899;
    --cyan:#06b6d4;
    --gold:#fbbf24;
    --gold2:#f59e0b;
    --text:#f8fafc;
    --muted:#94a3b8;
    --ok:#22c55e;
    --err:#ef4444;
    --r:22px;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;padding:0;height:100%;background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;overflow:hidden}
  body{display:flex;flex-direction:column;height:100vh;position:relative}

  /* Animated Aurora Background */
  .aurora{position:fixed;inset:-35%;z-index:-3;pointer-events:none;background:
    radial-gradient(circle at 18% 22%, rgba(139,92,246,.38), transparent 42%),
    radial-gradient(circle at 82% 14%, rgba(236,72,153,.30), transparent 40%),
    radial-gradient(circle at 52% 88%, rgba(6,182,212,.24), transparent 45%);
    animation:auroraSpin 20s ease-in-out infinite alternate;
  }
  .aurora2{position:fixed;inset:-25%;z-index:-2;pointer-events:none;background:
    radial-gradient(circle at 75% 45%, rgba(251,191,36,.14), transparent 35%),
    radial-gradient(circle at 20% 80%, rgba(139,92,246,.20), transparent 42%);
    animation:auroraSpin2 26s ease-in-out infinite alternate-reverse;
  }
  .grid-overlay{position:fixed;inset:0;z-index:-1;pointer-events:none;opacity:.22;
    background-image:linear-gradient(rgba(255,255,255,.05) 1px,transparent 1px),linear-gradient(90deg,rgba(255,255,255,.05) 1px,transparent 1px);
    background-size:36px 36px;mask-image:radial-gradient(circle at 50% 40%,#000 30%,transparent 85%);
  }
  @keyframes auroraSpin{0%{transform:translate3d(0,0,0) scale(1) rotate(0deg)}100%{transform:translate3d(4%,-4%,0) scale(1.12) rotate(6deg)}}
  @keyframes auroraSpin2{0%{transform:translate3d(0,0,0) scale(1)}100%{transform:translate3d(-4%,4%,0) scale(1.1)}}

  .ico{width:19px;height:19px;fill:currentColor;vertical-align:middle;flex-shrink:0;display:inline-block}
  .ico-sm{width:15px;height:15px}.ico-lg{width:23px;height:23px}.ico-xl{width:30px;height:30px}

  /* Top Bar */
  .topbar{
    display:flex;align-items:center;justify-content:space-between;gap:8px;
    padding:12px 14px;margin:8px 10px 0;border-radius:20px;
    background:rgba(10,10,22,.75);backdrop-filter:blur(20px);
    border:1px solid var(--border);box-shadow:0 8px 32px rgba(0,0,0,.45);
    flex-shrink:0;z-index:40;
  }
  .brand{display:flex;align-items:center;gap:8px;font-weight:900;font-size:16px;letter-spacing:-.02em;
    background:linear-gradient(90deg,#fff,#c4b5fd,#f472b6,#38bdf8);
    background-size:200% auto;-webkit-background-clip:text;background-clip:text;color:transparent;
    animation:gradFlow 4s linear infinite;
  }
  @keyframes gradFlow{0%{background-position:0% 50%}100%{background-position:200% 50%}}
  .brand-bolt{color:#a78bfa;filter:drop-shadow(0 0 10px rgba(167,139,250,.9));animation:boltPulse 2s infinite}
  @keyframes boltPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.18) rotate(4deg)}}

  .top-pills{display:flex;align-items:center;gap:6px}
  .pill{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:800;
    padding:5px 10px;border-radius:999px;background:rgba(255,255,255,.07);
    border:1px solid var(--border);color:var(--text);white-space:nowrap;backdrop-filter:blur(8px)
  }
  .pill.online{border-color:rgba(34,197,94,.45);color:#86efac;background:rgba(34,197,94,.12)}
  .pill.owner{border-color:rgba(251,191,36,.65);color:#fef08a;background:rgba(251,191,36,.16)}
  .pill.vip{border-color:rgba(251,191,36,.55);color:#fde68a;background:linear-gradient(135deg,rgba(251,191,36,.2),rgba(236,72,153,.18))}
  .dot-live{width:8px;height:8px;border-radius:50%;background:var(--ok);box-shadow:0 0 12px var(--ok);animation:dotPulse 1.5s infinite}
  @keyframes dotPulse{0%,100%{transform:scale(1);opacity:1}50%{transform:scale(1.4);opacity:.5}}

  /* Content */
  .content{flex:1;overflow-y:auto;padding:10px 12px 145px;scroll-behavior:smooth}
  .content::-webkit-scrollbar{width:0}
  .tab-page{display:none;max-width:600px;margin:0 auto}
  .tab-page.active{display:block;animation:tabSlide .32s cubic-bezier(.22,1,.36,1)}
  @keyframes tabSlide{from{opacity:0;transform:translateY(14px) scale(.985)}to{opacity:1;transform:none}}

  .card{
    background:var(--card);border:1px solid var(--border);border-radius:var(--r);
    padding:15px;margin-bottom:12px;backdrop-filter:blur(18px);
    box-shadow:0 10px 34px rgba(0,0,0,.35);position:relative;overflow:hidden;
  }
  .card::before{content:"";position:absolute;inset:0 0 auto 0;height:1px;
    background:linear-gradient(90deg,transparent,rgba(255,255,255,.3),transparent)}
  .card-title{display:flex;align-items:center;gap:8px;font-size:12px;font-weight:900;color:var(--muted);
    text-transform:uppercase;letter-spacing:.09em;margin-bottom:12px}

  .grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}
  .stat{background:var(--card2);border:1px solid var(--border);border-radius:16px;padding:12px;min-width:0;
    transition:transform .16s,border-color .2s;position:relative;overflow:hidden}
  .stat:active{transform:scale(.96)}
  .stat-label{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--muted);font-weight:700}
  .stat-val{font-size:21px;font-weight:900;margin-top:4px;background:linear-gradient(90deg,#fff,#c4b5fd);
    -webkit-background-clip:text;background-clip:text;color:transparent}
  .stat-sub{font-size:10px;color:var(--muted);margin-top:2px}

  .bar-wrap{height:12px;background:rgba(255,255,255,.07);border-radius:999px;overflow:hidden;margin:10px 0 6px;position:relative;border:1px solid rgba(255,255,255,.08)}
  .bar-fill{height:100%;border-radius:999px;
    background:linear-gradient(90deg,#8b5cf6,#ec4899,#06b6d4,#8b5cf6);
    background-size:250% 100%;animation:barShimmer 2.6s linear infinite;
    box-shadow:0 0 16px rgba(139,92,246,.75);transition:width .6s cubic-bezier(.22,1,.36,1)}
  @keyframes barShimmer{0%{background-position:0% 50%}100%{background-position:250% 50%}}

  .row{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:var(--muted)}

  button{
    border:1px solid var(--border);border-radius:14px;padding:12px 14px;font-size:13.5px;font-weight:800;
    color:#fff;background:linear-gradient(135deg,#262648,#17172b);cursor:pointer;
    display:inline-flex;align-items:center;justify-content:center;gap:7px;
    transition:transform .14s cubic-bezier(.34,1.56,.64,1),filter .2s,box-shadow .2s;font-family:inherit;
    position:relative;overflow:hidden;
  }
  button::after{content:"";position:absolute;inset:0;background:linear-gradient(120deg,transparent,rgba(255,255,255,.15),transparent);transform:translateX(-100%);transition:transform .5s}
  button:active{transform:scale(.95)}
  button:active::after{transform:translateX(100%)}
  button.primary{background:linear-gradient(135deg,#7c3aed,#ec4899);border:0;box-shadow:0 8px 24px rgba(139,92,246,.45)}
  button.gold{background:linear-gradient(135deg,#f59e0b,#ec4899,#8b5cf6);background-size:200% auto;border:0;box-shadow:0 8px 24px rgba(251,191,36,.4);animation:gradFlow 4s linear infinite}
  button.ok{background:linear-gradient(135deg,#16a34a,#065f46);border-color:rgba(34,197,94,.45);box-shadow:0 4px 16px rgba(34,197,94,.25)}
  button.danger{background:linear-gradient(135deg,#dc2626,#450a0a);border-color:rgba(239,68,68,.45)}
  button.sm{padding:8px 12px;font-size:12px;border-radius:11px;gap:5px}
  button.xs{padding:5px 9px;font-size:11px;border-radius:9px;gap:4px}
  button:disabled{opacity:.45;pointer-events:none}

  input,textarea,select{
    width:100%;background:rgba(8,8,18,.85);color:var(--text);border:1px solid var(--border);
    border-radius:14px;padding:12px 14px;font-size:14px;outline:none;font-family:inherit;
    transition:border-color .2s,box-shadow .2s;
  }
  input:focus,textarea:focus,select:focus{border-color:#a78bfa;box-shadow:0 0 0 3px rgba(139,92,246,.25)}
  textarea{resize:vertical;min-height:76px}

  .badge{display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:900;
    padding:3px 9px;border-radius:999px;border:1px solid var(--border);vertical-align:middle}
  .badge.owner{background:rgba(251,191,36,.18);color:#fde68a;border-color:rgba(251,191,36,.55)}
  .badge.mod{background:rgba(34,197,94,.18);color:#86efac;border-color:rgba(34,197,94,.5)}
  .badge.vip{background:linear-gradient(135deg,rgba(251,191,36,.25),rgba(236,72,153,.25));color:#fde68a;border-color:rgba(251,191,36,.6)}
  .badge.free{background:rgba(148,163,184,.14);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
  .badge.warn{background:rgba(245,158,11,.2);color:#fcd34d;border-color:rgba(245,158,11,.5)}
  .badge.ban{background:rgba(239,68,68,.2);color:#fca5a5;border-color:rgba(239,68,68,.55)}

  /* Chips & Topics */
  .chips{display:flex;gap:8px;overflow-x:auto;margin-bottom:10px;padding-bottom:3px;scrollbar-width:none}
  .chips::-webkit-scrollbar,.topic-bar::-webkit-scrollbar{display:none}
  .chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:800;
    padding:7px 13px;border-radius:999px;background:rgba(139,92,246,.16);
    border:1px solid rgba(139,92,246,.4);color:#ddd6fe;cursor:pointer;white-space:nowrap;flex-shrink:0;
    transition:transform .14s,background .2s,box-shadow .2s}
  .chip:active{transform:scale(.94)}
  .chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent;box-shadow:0 4px 16px rgba(236,72,153,.4)}
  .topic-bar{display:flex;gap:7px;overflow-x:auto;margin-bottom:12px;scrollbar-width:none}

  /* Chat */
  .chat-list{display:flex;flex-direction:column;gap:14px;margin-bottom:14px}
  .msg-wrap{display:flex;gap:9px;align-items:flex-end;animation:msgPop .28s cubic-bezier(.34,1.56,.64,1)}
  .msg-wrap.user{flex-direction:row-reverse}
  @keyframes msgPop{from{opacity:0;transform:translateY(12px) scale(.94)}to{opacity:1;transform:none}}
  .bot-avatar{width:34px;height:34px;border-radius:50%;flex:0 0 34px;display:flex;align-items:center;justify-content:center;
    background:linear-gradient(135deg,#7c3aed,#ec4899);box-shadow:0 0 14px rgba(139,92,246,.6);font-size:16px}
  .msg{max-width:84%;padding:12px 15px;border-radius:20px;font-size:14.5px;line-height:1.5;
    white-space:pre-wrap;word-break:break-word;position:relative}
  .msg.user{background:linear-gradient(135deg,#4f46e5,#9333ea);border-bottom-right-radius:6px;box-shadow:0 8px 24px rgba(99,102,241,.35)}
  .msg.bot{background:var(--card2);border:1px solid var(--border);border-bottom-left-radius:6px;box-shadow:0 6px 20px rgba(0,0,0,.3)}
  .msg img{max-width:100%;border-radius:14px;margin-top:8px;display:block;border:1px solid rgba(255,255,255,.15)}
  .msg blockquote{border-left:3px solid #a78bfa;padding:6px 10px;margin:7px 0;background:rgba(139,92,246,.14);border-radius:10px;color:#e9d5ff}
  .msg code{background:rgba(0,0,0,.4);padding:2px 6px;border-radius:6px;font-size:13px}
  .msg-meta{display:flex;align-items:center;gap:8px;font-size:10.5px;color:var(--muted);margin-top:8px}
  .msg-copy{background:rgba(255,255,255,.08);border:1px solid var(--border);color:#cbd5e1;
    font-size:10px;padding:3px 8px;border-radius:7px;cursor:pointer}

  .typing-dots{display:inline-flex;gap:5px;align-items:center;height:20px}
  .typing-dots span{width:7px;height:7px;border-radius:50%;background:#a78bfa;animation:dotBounce 1.2s infinite ease-in-out}
  .typing-dots span:nth-child(2){animation-delay:.16s;background:#ec4899}
  .typing-dots span:nth-child(3){animation-delay:.32s;background:#06b6d4}
  @keyframes dotBounce{0%,80%,100%{transform:scale(.55);opacity:.4}40%{transform:scale(1.25) translateY(-4px);opacity:1}}

  /* Global Chat */
  .g-msg{background:var(--card2);border:1px solid var(--border);border-radius:18px;padding:12px 14px;
    margin-bottom:10px;transition:border-color .2s,transform .15s;animation:msgPop .25s ease}
  .g-msg.me{border-color:rgba(139,92,246,.6);background:rgba(139,92,246,.13)}
  .g-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:7px;cursor:pointer}
  .g-user{display:flex;align-items:center;gap:9px;min-width:0}
  .avatar{width:36px;height:36px;border-radius:50%;flex:0 0 36px;display:flex;align-items:center;justify-content:center;
    font-weight:900;font-size:15px;color:#fff;background:linear-gradient(135deg,#7c3aed,#ec4899);
    box-shadow:0 0 12px rgba(139,92,246,.4)}
  .g-name{font-weight:800;color:#f1f5f9;display:flex;flex-wrap:wrap;align-items:center;gap:5px;font-size:13.5px}
  .g-time{color:var(--muted);font-size:10.5px;white-space:nowrap}
  .g-text{font-size:14px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
  .mod-bar{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;padding-top:9px;border-top:1px dashed rgba(255,255,255,.12)}

  /* Modals */
  .modal-overlay{position:fixed;inset:0;background:rgba(2,2,10,.82);backdrop-filter:blur(12px);
    z-index:200;display:none;align-items:flex-end;justify-content:center;padding:0}
  .modal-overlay.show{display:flex;animation:overlayIn .22s ease}
  @keyframes overlayIn{from{opacity:0}to{opacity:1}}
  .modal-box{background:linear-gradient(180deg,#15152c,#0b0b18);
    border:1px solid rgba(255,255,255,.16);border-top-left-radius:28px;border-top-right-radius:28px;
    border-bottom-left-radius:0;border-bottom-right-radius:0;
    width:100%;max-width:600px;max-height:90vh;overflow-y:auto;padding:20px 16px 28px;
    box-shadow:0 -16px 64px rgba(0,0,0,.7),0 0 0 1px rgba(139,92,246,.22);
    animation:sheetUp .34s cubic-bezier(.22,1,.36,1)}
  @keyframes sheetUp{from{transform:translateY(100%)}to{transform:none}}
  .modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;font-weight:900;font-size:17px;gap:8px}
  .modal-close{background:rgba(255,255,255,.09);border:1px solid var(--border);color:#fff;border-radius:12px;padding:7px 12px;font-size:12px;cursor:pointer}
  .drag-handle{width:44px;height:5px;border-radius:999px;background:rgba(255,255,255,.25);margin:0 auto 14px}

  /* Shop Cards */
  .shop-hero{
    display:flex;align-items:center;gap:14px;margin-bottom:16px;padding:16px;border-radius:20px;
    background:linear-gradient(135deg,rgba(251,191,36,.18),rgba(236,72,153,.18),rgba(139,92,246,.18));
    border:1px solid rgba(251,191,36,.45);position:relative;overflow:hidden;
  }
  .shop-hero::after{content:"";position:absolute;inset:0;background:linear-gradient(120deg,transparent,rgba(255,255,255,.18),transparent);
    transform:translateX(-100%);animation:shimmerSweep 3.2s infinite}
  @keyframes shimmerSweep{0%{transform:translateX(-100%)}60%,100%{transform:translateX(100%)}}
  .shop-card{
    background:var(--card2);border:1px solid var(--border);border-radius:18px;padding:14px;
    display:flex;flex-direction:column;gap:7px;transition:transform .16s,border-color .2s;position:relative;overflow:hidden;
  }
  .shop-card:active{transform:scale(.97)}
  .shop-card.vip{
    border-color:rgba(251,191,36,.5);
    background:linear-gradient(155deg,rgba(251,191,36,.14),rgba(236,72,153,.08),rgba(20,20,38,.92));
  }
  .shop-card.vip::before{content:"";position:absolute;inset:-2px;border-radius:18px;
    background:linear-gradient(90deg,#fbbf24,#ec4899,#8b5cf6,#fbbf24);background-size:300% 100%;
    z-index:-1;animation:gradFlow 4s linear infinite;opacity:.45}
  .shop-card .s-price{font-size:12px;font-weight:900;color:#fde68a;background:rgba(251,191,36,.16);
    padding:3px 8px;border-radius:8px;display:inline-block;width:fit-content}
  .shop-card .s-title{font-weight:900;font-size:15.5px}
  .shop-card .s-desc{font-size:11.5px;color:var(--muted);line-height:1.35}
  .hot-tag{position:absolute;top:10px;right:10px;font-size:9px;font-weight:900;padding:3px 7px;border-radius:7px;
    background:linear-gradient(135deg,#ec4899,#f59e0b);color:#fff;letter-spacing:.04em;text-transform:uppercase}

  /* FAB */
  .shop-fab{
    position:fixed;right:14px;bottom:78px;z-index:45;padding:13px 18px;border-radius:999px;
    background:linear-gradient(135deg,#f59e0b,#ec4899,#8b5cf6);background-size:200% 200%;
    animation:gradFlow 4s ease infinite,fabFloat 3.2s ease-in-out infinite;
    color:#fff;font-weight:900;font-size:13.5px;border:1px solid rgba(255,255,255,.25);
    box-shadow:0 10px 28px rgba(236,72,153,.55);
  }
  @keyframes fabFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}

  /* Bottom Nav */
  .bottom-nav{
    position:fixed;bottom:10px;left:10px;right:10px;height:64px;
    background:rgba(10,10,22,.86);backdrop-filter:blur(22px);
    border:1px solid var(--border);border-radius:22px;
    display:flex;z-index:50;box-shadow:0 12px 36px rgba(0,0,0,.55);
  }
  .nav-btn{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;
    background:none;border:0;color:var(--muted);font-size:10px;font-weight:800;border-radius:18px;padding:0;position:relative;transition:color .2s}
  .nav-btn.active{color:#fff}
  .nav-btn.active::before{content:"";position:absolute;top:4px;width:28px;height:3px;border-radius:999px;
    background:linear-gradient(90deg,#8b5cf6,#ec4899);box-shadow:0 0 14px #ec4899}
  .nav-btn .ico{width:21px;height:21px;transition:transform .22s cubic-bezier(.34,1.56,.64,1)}
  .nav-btn.active .ico{transform:translateY(-1px) scale(1.16);color:#e9d5ff}

  /* Input Bars */
  .chat-input-bar,.global-input-bar{
    position:fixed;bottom:80px;left:10px;right:10px;
    background:rgba(12,12,24,.9);backdrop-filter:blur(20px);
    border:1px solid var(--border);border-radius:20px;padding:8px 10px;
    display:none;gap:8px;align-items:flex-end;z-index:42;
    box-shadow:0 10px 32px rgba(0,0,0,.5);
  }
  .chat-input-bar textarea,.global-input-bar textarea{min-height:42px;max-height:110px;padding:10px 14px;border-radius:14px;border:0;background:rgba(255,255,255,.06)}
  .chat-input-bar textarea:focus,.global-input-bar textarea:focus{box-shadow:none}

  .toast{
    display:none;position:fixed;left:50%;bottom:155px;transform:translateX(-50%) translateY(12px);
    background:linear-gradient(135deg,#1f1f3a,#141428);color:#fff;padding:11px 18px;border-radius:15px;
    font-size:13px;font-weight:800;border:1px solid rgba(139,92,246,.55);z-index:300;max-width:90%;
    text-align:center;box-shadow:0 12px 34px rgba(0,0,0,.55);opacity:0;
    transition:opacity .22s,transform .22s;align-items:center;gap:8px;
  }
  .toast.show{display:flex;opacity:1;transform:translateX(-50%) translateY(0)}

  .spark{position:fixed;width:9px;height:9px;border-radius:3px;pointer-events:none;z-index:400;animation:sparkFly .85s ease-out forwards}
  @keyframes sparkFly{0%{opacity:1;transform:translate(0,0) rotate(0deg) scale(1)}100%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(240deg) scale(.25)}}

  .list-item{background:var(--card2);border:1px solid var(--border);border-radius:15px;padding:11px 13px;margin-bottom:8px;font-size:13px}
  .flex{display:flex;gap:8px;align-items:center}
  .flex>*{flex:1}
  .row-btns{display:flex;gap:7px;flex-wrap:wrap;margin-top:9px}
  .muted{color:var(--muted);font-size:12px}
  .err-txt{color:#fca5a5;font-size:12.5px}
  .ok-txt{color:#86efac;font-size:12.5px}

  .switch{width:50px;height:28px;border-radius:999px;background:rgba(255,255,255,.14);position:relative;cursor:pointer;transition:background .25s;border:1px solid var(--border);flex:0 0 50px}
  .switch.on{background:linear-gradient(135deg,#7c3aed,#ec4899);border-color:transparent;box-shadow:0 0 14px rgba(236,72,153,.45)}
  .switch::after{content:"";position:absolute;top:2px;left:2px;width:22px;height:22px;border-radius:50%;background:#fff;
    transition:transform .25s cubic-bezier(.34,1.56,.64,1);box-shadow:0 2px 7px rgba(0,0,0,.4)}
  .switch.on::after{transform:translateX(22px)}
  pre{white-space:pre-wrap;font-size:11px;max-height:280px;overflow:auto;background:rgba(0,0,0,.4);padding:12px;border-radius:14px}

  .online-item{display:flex;align-items:center;gap:11px;padding:11px 13px;border-radius:15px;background:var(--card2);border:1px solid var(--border);margin-bottom:8px;cursor:pointer;transition:transform .14s}
  .online-item:active{transform:scale(.97)}
  .online-item .avatar{width:40px;height:40px;flex:0 0 40px;font-size:16px}
  .online-dot{width:10px;height:10px;border-radius:50%;background:var(--ok);box-shadow:0 0 10px var(--ok);flex-shrink:0}
  .admin-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:12px}
  .admin-stat{position:relative;padding:16px;border-radius:18px;overflow:hidden;border:1px solid var(--border);background:var(--card2)}
  .admin-stat .a-icon{position:absolute;top:10px;right:10px;opacity:.25}
  .admin-stat .a-label{font-size:11px;color:var(--muted);font-weight:800;text-transform:uppercase;letter-spacing:.06em}
  .admin-stat .a-value{font-size:26px;font-weight:900;margin-top:4px;background:linear-gradient(135deg,#fff,#a78bfa);-webkit-background-clip:text;background-clip:text;color:transparent}
  .admin-stat.purple{border-color:rgba(139,92,246,.5);background:linear-gradient(155deg,rgba(139,92,246,.18),rgba(20,20,38,.92))}
  .admin-stat.pink{border-color:rgba(236,72,153,.5);background:linear-gradient(155deg,rgba(236,72,153,.16),rgba(20,20,38,.92))}
  .admin-stat.gold{border-color:rgba(251,191,36,.55);background:linear-gradient(155deg,rgba(251,191,36,.16),rgba(20,20,38,.92))}
  .admin-stat.green{border-color:rgba(34,197,94,.5);background:linear-gradient(155deg,rgba(34,197,94,.16),rgba(20,20,38,.92))}
  .top-user{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:13px;background:rgba(255,255,255,.04);border:1px solid var(--border);margin-bottom:7px}
  .top-rank{width:24px;height:24px;border-radius:50%;background:linear-gradient(135deg,#7c3aed,#ec4899);display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:900;flex-shrink:0}
  .top-rank.gold{background:linear-gradient(135deg,#fbbf24,#f59e0b)}
  .top-rank.silver{background:linear-gradient(135deg,#cbd5e1,#94a3b8)}
  .top-rank.bronze{background:linear-gradient(135deg,#d97706,#92400e)}
<style id="admin-v3-style">
  .shop-fab{display:none!important}
  button.gold{animation:none!important;background:linear-gradient(135deg,#f59e0b,#ec4899,#8b5cf6)!important;background-size:100% 100%!important}
  .shop-hero::after{display:none!important}
  .bot-avatar{width:36px;height:36px;border-radius:50%;flex:0 0 36px;overflow:hidden;
    display:flex;align-items:center;justify-content:center;font-size:16px;
    background:linear-gradient(135deg,#7c3aed,#ec4899);box-shadow:0 0 14px rgba(139,92,246,.6)}
  .bot-avatar img{width:100%;height:100%;object-fit:cover;border-radius:50%;display:block}
  .adm-tabs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
  .adm-tab{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:800;
    padding:7px 11px;border-radius:999px;background:rgba(139,92,246,.14);
    border:1px solid rgba(139,92,246,.38);color:#ddd6fe;cursor:pointer;white-space:nowrap;
    transition:transform .14s,background .2s,box-shadow .2s}
  .adm-tab:active{transform:scale(.95)}
  .adm-tab.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent;
    box-shadow:0 4px 16px rgba(236,72,153,.45)}
  .adm-grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:10px}
  .adm-stat{background:rgba(26,26,48,.85);border:1px solid var(--border);border-radius:15px;padding:10px 9px;
    position:relative;overflow:hidden}
  .adm-stat .as-l{font-size:10px;color:var(--muted);font-weight:800;text-transform:uppercase;letter-spacing:.04em}
  .adm-stat .as-v{font-size:20px;font-weight:900;margin-top:3px;line-height:1.1;
    background:linear-gradient(135deg,#fff,#c4b5fd);-webkit-background-clip:text;background-clip:text;color:transparent}
  .adm-stat.p{border-color:rgba(139,92,246,.45);background:linear-gradient(155deg,rgba(139,92,246,.16),rgba(20,20,38,.92))}
  .adm-stat.g{border-color:rgba(34,197,94,.45);background:linear-gradient(155deg,rgba(34,197,94,.14),rgba(20,20,38,.92))}
  .adm-stat.y{border-color:rgba(251,191,36,.5);background:linear-gradient(155deg,rgba(251,191,36,.14),rgba(20,20,38,.92))}
  .adm-stat.k{border-color:rgba(236,72,153,.45);background:linear-gradient(155deg,rgba(236,72,153,.14),rgba(20,20,38,.92))}
  .adm-prov{background:var(--card2);border:1px solid var(--border);border-radius:15px;padding:11px 12px;margin-bottom:8px}
  .adm-prov-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:5px}
  .adm-prov-name{font-weight:900;font-size:14px;display:flex;align-items:center;gap:6px}
  .adm-prov-sub{font-size:11px;color:var(--muted);line-height:1.45}
  .adm-model{display:flex;align-items:center;justify-content:space-between;gap:6px;
    padding:6px 8px;border-radius:10px;background:rgba(255,255,255,.04);margin-top:5px;font-size:11px}
  .adm-user{display:flex;align-items:center;gap:9px;background:var(--card2);border:1px solid var(--border);
    border-radius:14px;padding:9px 11px;margin-bottom:7px;cursor:pointer}
  .adm-user .au-info{flex:1;min-width:0}
  .adm-user .au-name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}
  .adm-user .au-sub{font-size:10.5px;color:var(--muted);margin-top:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .adm-user .au-actions{display:flex;gap:4px;flex-shrink:0;flex-wrap:wrap;justify-content:flex-end}
  .promo-row{background:var(--card2);border:1px solid var(--border);border-radius:13px;padding:9px 11px;
    margin-bottom:7px;display:flex;align-items:center;justify-content:space-between;gap:8px}
  .promo-code{font-weight:900;font-size:13.5px;color:#fde68a;letter-spacing:.03em}
  .adm-search-row{display:flex;gap:6px;margin-bottom:9px}
  .adm-search-row input{flex:1;min-width:0}
  .adm-empty{text-align:center;padding:20px 12px;color:var(--muted);font-size:12.5px}
  .adm-filter{display:flex;gap:5px;flex-wrap:wrap;margin-bottom:9px}
  .adm-fchip{font-size:11px;font-weight:800;padding:5px 10px;border-radius:999px;
    background:rgba(255,255,255,.06);border:1px solid var(--border);color:var(--muted);cursor:pointer}
  .adm-fchip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}
  .adm-logbox{white-space:pre-wrap;font-size:10.5px;max-height:300px;overflow:auto;
    background:rgba(0,0,0,.45);padding:10px;border-radius:12px;border:1px solid var(--border);line-height:1.4}
  .adm-topic-msg{background:rgba(255,255,255,.04);border:1px solid var(--border);border-radius:12px;
    padding:8px 10px;margin-bottom:6px;font-size:12px}
  .set-chip{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:800;
    padding:8px 13px;border-radius:999px;background:rgba(139,92,246,.14);
    border:1px solid rgba(139,92,246,.38);color:#ddd6fe;cursor:pointer;margin:0 6px 6px 0}
  .set-chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}
</style>
</style>
</head>
<body>

<div class="aurora"></div>
<div class="aurora2"></div>
<div class="grid-overlay"></div>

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
    <div class="pill online" style="cursor:pointer" onclick="showOnlineUsers()"><span class="dot-live"></span><span id="online-count">0</span></div>
    <div class="pill vip" id="vip-pill"><svg class="ico ico-sm"><use href="#ic-gem"/></svg><span>VIP</span></div>
    <div class="pill" id="status-pill"><svg class="ico ico-sm"><use href="#ic-user"/></svg><span>загрузка…</span></div>
  </div>
</div>

<div class="content" id="content">
  <!-- CHAT -->
  <div class="tab-page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')"><svg class="ico ico-sm"><use href="#ic-sun"/></svg> Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')"><svg class="ico ico-sm"><use href="#ic-coin"/></svg> Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')"><svg class="ico ico-sm"><use href="#ic-news"/></svg> Новости</div>
      <div class="chip" onclick="quickAsk('Расскажи смешную шутку')"><svg class="ico ico-sm"><use href="#ic-fire"/></svg> Шутка</div>
      <div class="chip" onclick="clearChatUi()"><svg class="ico ico-sm"><use href="#ic-trash"/></svg> Очистить</div>
    </div>
    <div class="topic-bar" id="chat-topics"></div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <!-- GLOBAL -->
  <div class="tab-page" id="page-global">
    <div class="card" style="padding:12px 14px">
      <div class="flex" style="justify-content:space-between">
        <div>
          <div style="font-weight:900;font-size:15.5px;display:flex;align-items:center;gap:7px">
            <svg class="ico"><use href="#ic-globe"/></svg> Глобальный чат
          </div>
          <div class="muted">Общайся со всеми · модерация и уровни</div>
        </div>
        <button class="sm" onclick="loadGlobalChat(true)"><svg class="ico ico-sm"><use href="#ic-check"/></svg></button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <!-- PICS -->
  <div class="tab-page" id="page-pics">
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-palette"/></svg> Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: киберпанк-город на закате, неон, дождь"></textarea>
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

  <!-- PROFILE -->
  <div class="tab-page" id="page-profile">
    <div id="profile-root"><div class="card muted">Загрузка профиля…</div></div>
    <div class="card">
      <div class="card-title"><svg class="ico"><use href="#ic-brain"/></svg> Мои темы</div>
      <div id="topics-root" style="margin-top:4px"></div>
    </div>
  </div>

  <!-- SETTINGS -->
  <div class="tab-page" id="page-settings">
    <div id="settings-root"><div class="card muted">Загрузка настроек…</div></div>
  </div>

  <!-- MOD -->
  <div class="tab-page" id="page-mod">
    <div id="mod-root"><div class="card muted">Панель модератора</div></div>
  </div>

  <!-- ADMIN -->
  <div class="tab-page" id="page-admin">
    <div id="admin-root"><div class="card muted">Доступно только создателю.</div></div>
  </div>
</div>

<button class="shop-fab" onclick="openShopModal()">
  <svg class="ico"><use href="#ic-cart"/></svg><span>VIP & Запросы</span>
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

<div class="modal-overlay" id="shop-modal" onclick="if(event.target===this)closeModals()">
  <div class="modal-box" id="shop-modal-body"></div>
</div>
<div class="modal-overlay" id="user-modal" onclick="if(event.target===this)closeModals()">
  <div class="modal-box" id="user-modal-body"></div>
</div>
<div class="modal-overlay" id="online-modal" onclick="if(event.target===this)closeModals()"><div class="modal-box" id="online-modal-body"></div></div>
<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); tg.setHeaderColor('#04040a'); tg.setBackgroundColor('#04040a'); } } catch (e) {}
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
let heartbeatTimer = null;
let typingTimer = null;
let typingState = { el: null, target: "", shown: "" };

function svgIcon(name, cls) { return `<svg class="ico ${cls || ""}"><use href="#ic-${name}"/></svg>`; }
function stripEmoji(str) { return String(str || "").replace(/[\u{1F300}-\u{1FAFF}\u{2600}-\u{27BF}\u{FE0F}]/gu, "").trim(); }
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function toast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.innerHTML = svgIcon("bolt", "ico-sm") + "<span>" + esc(msg) + "</span>";
  el.classList.add("show");
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => el.classList.remove("show"), 2800);
}
function burstSparks() {
  const colors = ["#fbbf24", "#ec4899", "#8b5cf6", "#06b6d4", "#22c55e", "#fff"];
  for (let i = 0; i < 28; i++) {
    const el = document.createElement("div");
    el.className = "spark";
    el.style.left = (window.innerWidth / 2) + "px";
    el.style.top = (window.innerHeight / 2) + "px";
    el.style.background = colors[i % colors.length];
    const angle = Math.random() * Math.PI * 2;
    const dist = 80 + Math.random() * 170;
    el.style.setProperty("--dx", Math.cos(angle) * dist + "px");
    el.style.setProperty("--dy", Math.sin(angle) * dist + "px");
    document.body.appendChild(el);
    setTimeout(() => el.remove(), 900);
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
  t = t.replace(/\|\|(.+?)\|\|/g, '<tg-spoiler>$1</tg-spoiler>');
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
      const step = remain > 140 ? 5 : (remain > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span style="color:#a78bfa;font-weight:900">▍</span>';
      const c = document.getElementById("content");
      if (c) c.scrollTop = c.scrollHeight;
    } else {
      st.el.innerHTML = mdLite(st.shown);
    }
  }, 28);
}
function stopTyping() { if (typingTimer) { clearInterval(typingTimer); typingTimer = null; } }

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
  if (name === "global") { loadGlobalChat(true); globalTimer = setInterval(() => loadGlobalChat(false), 5000); }
  if (name === "profile") { loadProfile(); loadTopics(); }
  if (name === "settings") renderSettings();
  if (name === "admin") { loadAdmin(); adminTimer = setInterval(loadAdmin, 10000); }
  if (name === "mod") loadMod();
}

function appendMsg(role, text, meta, imageB64) {
  const list = document.getElementById("chat-list");
  const wrap = document.createElement("div");
  wrap.className = "msg-wrap " + role;
  if (role === "bot") {
    const av = document.createElement("div");
    av.className = "bot-avatar";
    av.innerHTML = '<img src="/api/miniapp/bot_avatar" alt="bot" onerror="this.style.display=\'none\';this.parentNode.textContent=\'⚡\'">';
    wrap.appendChild(av);
  }
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,' + imageB64 + '">';
  if (meta) h += '<div class="msg-meta"><span>' + esc(meta) + '</span> <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML = h;
  wrap.appendChild(div);
  list.appendChild(wrap);
  const c = document.getElementById("content");
  c.scrollTop = c.scrollHeight;
  return div;
}
function clearChatUi() {
  document.getElementById("chat-list").innerHTML =
    '<div class="card" style="text-align:center;padding:28px 16px"><div style="font-size:36px;margin-bottom:8px">⚡</div><div style="font-weight:900;font-size:16px;margin-bottom:4px">Добрый Дон на связи</div><div class="muted">Напиши первое сообщение — история сохранится</div></div>';
}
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
    toast("Фото прикреплено 📸");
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
    let buf = "", full = "", meta = "", imageOut = null, firstChunk = true;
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
        clearChatUi();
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
      '<div class="list-item"><b>' + (t.active ? "🟢 " : "🧠 ") + esc(t.title) + '</b> · ' + t.count + ' сообщ.' +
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
    out.innerHTML = '<img style="width:100%;border-radius:16px" src="data:image/jpeg;base64,' + r.image_b64 + '">';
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
    root.innerHTML = items.map(it => {
      if (typeof it === "string") {
        if (it.startsWith("http") || it.startsWith("data:") || it.startsWith("/")) {
          return '<div class="list-item"><img src="' + esc(it) + '" style="width:100%;border-radius:12px;margin-bottom:6px">' +
            '<button class="sm" style="width:100%" onclick="copyText(\'' + esc(it) + '\')">Скопировать ссылку</button></div>';
        }
        return '<div class="list-item">' + esc(it) + '</div>';
      }
      const u = it.url || "";
      const pr = it.prompt || "";
      let html = '<div class="list-item">';
      if (u) {
        if (u.startsWith("http") || u.startsWith("data:")) {
          html += '<img src="' + esc(u) + '" style="width:100%;border-radius:12px;margin-bottom:6px">';
        }
      }
      if (pr) html += '<div class="muted" style="font-size:11.5px">' + esc(pr) + '</div>';
      html += '</div>';
      return html;
    }).join("");
  } catch (e) { root.innerHTML = '<div class="err-txt">' + esc(e.message) + '</div>'; }
}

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
    '<div class="card flex" style="align-items:center;gap:14px">' +
      '<div class="avatar" style="width:58px;height:58px;font-size:24px;flex:0 0 58px;box-shadow:0 0 22px rgba(236,72,153,.6)">' + esc(initial) + '</div>' +
      '<div style="flex:1;min-width:0">' +
        '<div style="font-weight:900;font-size:17px">' + esc(p.name) + '</div>' +
        '<div class="muted">' + (p.username ? "@" + esc(p.username) : "ID " + p.uid) + '</div>' +
        '<div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:5px">' + badgesHtml + '</div>' +
        (p.vip ? '<div class="ok-txt" style="margin-top:5px;font-weight:800">💎 VIP' + vipDate + '</div>' : '') +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("trophy") + ' Ранг и XP</div>' +
      '<div style="font-size:20px;font-weight:900">' + esc(stripEmoji(p.rank)) + '</div>' +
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
    '<button class="gold" style="width:100%;margin-top:12px" onclick="spinWheel()">' + svgIcon("gift") + 'Крутить рулетку 🎰</button>' +
    '<button class="primary" style="width:100%;margin-top:8px" onclick="openShopModal()">' + svgIcon("cart") + 'Открыть VIP Магазин</button></div>' +
    '<div class="card"><div class="card-title">' + svgIcon("cart") + ' Промокод</div>' +
      '<input id="promo-code" placeholder="Введи промокод">' +
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">' + svgIcon("check") + 'Активировать</button>' +
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("users") + ' Реф-ссылка</div>' +
      '<div class="muted" style="word-break:break-all;font-size:11.5px">' + esc(p.ref_link) + '</div>' +
      '<button class="sm" style="width:100%;margin-top:8px" onclick="copyText(\'' + esc(p.ref_link) + '\')">' + svgIcon("check", "ico-sm") + 'Скопировать ссылку</button>' +
    '</div>';
}
function copyText(t) {
  try { navigator.clipboard.writeText(t); toast("Скопировано!"); burstSparks(); } catch(e) {}
}
async function loadProfile() {
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const oc = document.getElementById("online-count");
    if (oc && typeof r.online === "number") oc.textContent = String(r.online);
    const pill = document.getElementById("status-pill");
    if (pill) {
      const mainBadge = (r.profile.badges || [])[0];
      const icon = r.profile.is_admin ? "crown" : (r.profile.is_mod ? "shield" : "user");
      pill.className = "pill" + (r.profile.is_admin ? " owner" : "");
      pill.innerHTML = svgIcon(icon, "ico-sm") + "<span>" + esc(stripEmoji(mainBadge ? mainBadge.text : "Участник")) + "</span>";
    }
    const vipPill = document.getElementById("vip-pill");
    if (vipPill) vipPill.style.display = r.profile.vip ? "inline-flex" : "none";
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
    else toast("🎉 +" + r.bonus + " запросов!");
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

function renderSettings() {
  const root = document.getElementById("settings-root");
  if (!root) return;
  const p = currentProfile || {};
  const style = p.style || "toxic";
  const length = p.length || "short";
  const mat = p.mat !== undefined ? !!p.mat : true;
  const voice = !!p.voice_reply;
  const vipm = !!p.vip_mode;

  const styleChip = (val, label, icon) =>
    '<div class="set-chip ' + (style === val ? "active" : "") + '" onclick="saveSetting(\'style\',\'' + val + '\')">' + svgIcon(icon, "ico-sm") + ' ' + label + '</div>';
  const lenChip = (val, label) =>
    '<div class="set-chip ' + (length === val ? "active" : "") + '" onclick="saveSetting(\'length\',\'' + val + '\')">' + label + '</div>';

  root.innerHTML =
    '<div class="card"><div class="card-title">' + svgIcon("palette") + ' Стиль общения</div>' +
      '<div style="margin-bottom:6px">' +
        styleChip("toxic", "Токсичный 🔥", "fire") +
        styleChip("friendly", "Дружелюбный 😊", "user") +
        styleChip("expert", "Эксперт 🎓", "brain") +
        styleChip("funny", "Юмор 🎭", "star") +
        styleChip("short", "Кратко ⚡", "bolt") +
      '</div>' +
      '<div class="muted" style="font-size:11.5px">Стиль влияет на характер ответов бота в чате и Mini App.</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("settings") + ' Параметры ответов</div>' +
      '<div class="list-item flex" style="justify-content:space-between;align-items:center">' +
        '<div><b>Маты</b><div class="muted">Разрешить нецензурную лексику</div></div>' +
        '<div class="switch ' + (mat ? "on" : "") + '" onclick="saveSetting(\'mat\',' + (!mat) + ')"></div>' +
      '</div>' +
      '<div class="list-item flex" style="justify-content:space-between;align-items:center">' +
        '<div><b>Голосовые ответы</b><div class="muted">Озвучивать ответы бота (в Telegram)</div></div>' +
        '<div class="switch ' + (voice ? "on" : "") + '" onclick="saveSetting(\'voice_reply\',' + (!voice) + ')"></div>' +
      '</div>' +
      '<div class="list-item flex" style="justify-content:space-between;align-items:center">' +
        '<div><b>VIP режим эксперта</b><div class="muted">Подробные ответы без матов</div></div>' +
        '<div class="switch ' + (vipm ? "on" : "") + '" onclick="saveSetting(\'vip_mode\',' + (!vipm) + ')"></div>' +
      '</div>' +
      '<div style="margin-top:8px"><div class="muted" style="margin-bottom:5px">Длина ответов</div>' +
        lenChip("short", "Короткие") +
        lenChip("medium", "Средние") +
        lenChip("long", "Длинные") +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">' + svgIcon("user") + ' Профиль</div>' +
      '<button class="primary" style="width:100%" onclick="switchTab(\'profile\')">' + svgIcon("user") + ' Открыть профиль</button>' +
      '<div class="muted" style="margin-top:8px;font-size:11.5px">Настройки сохраняются автоматически и синхронизируются с ботом.</div>' +
    '</div>';
}
window.saveSetting = async function(key, value) {
  try {
    await api("/api/miniapp/settings_update", { key, value });
    if (currentProfile) currentProfile[key] = value;
    await loadProfile();
    renderSettings();
    toast("Сохранено");
  } catch (e) { toast("Ошибка: " + e.message); }
};

window.closeModals = function() {
  document.querySelectorAll(".modal-overlay").forEach(el => el.classList.remove("show"));
};
window.openShopModal = function() {
  const box = document.getElementById("shop-modal-body");
  const shop = document.getElementById("shop-modal");
  if (!box || !shop) return;
  const isAdmin = currentProfile && currentProfile.is_admin;
  box.innerHTML =
    '<div class="drag-handle"></div>' +
    '<div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("cart", "ico-lg") + 'VIP Магазин</span>' +
      '<button class="modal-close" onclick="closeModals()">Закрыть</button></div>' +
    '<div class="shop-hero">' +
      '<div style="width:48px;height:48px;border-radius:16px;background:linear-gradient(135deg,#fbbf24,#ec4899);display:flex;align-items:center;justify-content:center;box-shadow:0 0 20px rgba(251,191,36,.6)">' + svgIcon("gem", "ico-xl") + '</div>' +
      '<div><div style="font-weight:900;font-size:16px">VIP Пропуск & Запросы</div>' +
        '<div class="muted">' + (isAdmin ? "👑 Режим Создателя: выдача мгновенная" : "Заявка отправляется @idobrynia") + '</div></div>' +
    '</div>' +
    '<div class="card-title">' + svgIcon("crown") + ' VIP Пропуск (Безлимит + x2 XP)</div>' +
    '<div class="grid2" style="margin-bottom:16px">' +
      '<div class="shop-card vip">' +
        '<span class="s-price">50 ₽</span>' +
        '<div class="s-title">VIP 1 день</div>' +
        '<div class="s-desc">♾ Безлимит запросов<br>⭐ x2 XP<br>⚡ Быстрый антифлуд</div>' +
        '<button class="gold sm" style="width:100%;margin-top:4px" onclick="buyShopItem(\'vip\',1)">' + svgIcon("gem", "ico-sm") + 'Купить</button>' +
      '</div>' +
      '<div class="shop-card vip">' +
        '<span class="hot-tag">🔥 ХИТ</span>' +
        '<span class="s-price">250 ₽</span>' +
        '<div class="s-title">VIP 7 дней</div>' +
        '<div class="s-desc">♾ Безлимит запросов<br>⭐ x2 XP<br>🎁 Выгода 30%</div>' +
        '<button class="gold sm" style="width:100%;margin-top:4px" onclick="buyShopItem(\'vip\',7)">' + svgIcon("gem", "ico-sm") + 'Купить</button>' +
      '</div>' +
      '<div class="shop-card vip">' +
        '<span class="hot-tag">👑 ТОП</span>' +
        '<span class="s-price">700 ₽</span>' +
        '<div class="s-title">VIP 30 дней</div>' +
        '<div class="s-desc">♾ Безлимит запросов<br>⭐ x2 XP<br>💎 Максимум бонусов</div>' +
        '<button class="gold sm" style="width:100%;margin-top:4px" onclick="buyShopItem(\'vip\',30)">' + svgIcon("gem", "ico-sm") + 'Купить</button>' +
      '</div>' +
      '<div class="shop-card vip">' +
        '<span class="s-price">5000 ₽</span>' +
        '<div class="s-title">VIP 365 дней</div>' +
        '<div class="s-desc">♾ Безлимит на год<br>⭐ x2 XP<br>🔥 Легенда навсегда</div>' +
        '<button class="gold sm" style="width:100%;margin-top:4px" onclick="buyShopItem(\'vip\',365)">' + svgIcon("gem", "ico-sm") + 'Купить</button>' +
      '</div>' +
    '</div>' +
    '<div class="card-title">' + svgIcon("bolt") + ' Доп. запросы (навсегда)</div>' +
    '<div class="grid3" style="margin-bottom:14px">' +
      '<div class="shop-card" style="text-align:center;align-items:center">' +
        '<div style="font-size:22px;font-weight:900;color:#a78bfa">+50</div>' +
        '<div class="muted">25 ₽</div>' +
        '<button class="ok sm" style="width:100%" onclick="buyShopItem(\'requests\',50)">' + svgIcon("bolt", "ico-sm") + 'Купить</button>' +
      '</div>' +
      '<div class="shop-card" style="text-align:center;align-items:center;border-color:rgba(34,197,94,.45)">' +
        '<div style="font-size:22px;font-weight:900;color:#86efac">+100</div>' +
        '<div class="muted">45 ₽</div>' +
        '<button class="ok sm" style="width:100%" onclick="buyShopItem(\'requests\',100)">' + svgIcon("bolt", "ico-sm") + 'Купить</button>' +
      '</div>' +
      '<div class="shop-card" style="text-align:center;align-items:center">' +
        '<div style="font-size:22px;font-weight:900;color:#fde68a">+500</div>' +
        '<div class="muted">200 ₽</div>' +
        '<button class="gold sm" style="width:100%" onclick="buyShopItem(\'requests\',500)">' + svgIcon("bolt", "ico-sm") + 'Купить</button>' +
      '</div>' +
    '</div>' +
    '<button class="primary" style="width:100%" onclick="window.open(\'https://t.me/idobrynia\',\'_blank\')">' + svgIcon("chat") + 'Написать @idobrynia</button>';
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
  } catch (e) { toast("Ошибка: " + e.message); }
};

window.quickMod = async function(uid, action) {
  try {
    const val = action === "mute" ? 60 : 1;
    const r = await api("/api/miniapp/mod_action", { uid, action, value: val });
    toast(r.message || "Выполнено");
    loadGlobalChat(true);
  } catch (e) { toast("Ошибка: " + e.message); }
};
window.modAction = async function(uid, action, value) {
  try {
    const r = await api("/api/miniapp/mod_action", { uid, action, value });
    toast(r.message || "Готово");
    openUserProfileModal(uid);
  } catch (e) { toast("Ошибка: " + e.message); }
};

window.openUserProfileModal = async function(uid) {
  const box = document.getElementById("user-modal-body");
  const modal = document.getElementById("user-modal");
  if (!box || !modal) return;
  box.innerHTML = '<div class="drag-handle"></div><div class="modal-head"><span>Профиль</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="muted">Загрузка…</div>';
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
      '<div class="drag-handle"></div>' +
      '<div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("user", "ico-lg") + esc(p.name || ("ID " + uid)) + ' <span class="muted">#' + uid + '</span></span>' +
        '<button class="modal-close" onclick="closeModals()">Закрыть</button></div>' +
      '<div class="card flex" style="align-items:center;gap:12px">' +
        '<div class="avatar" style="width:50px;height:50px;font-size:20px;flex:0 0 50px">' + esc(initial) + '</div>' +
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


window.showOnlineUsers = async function() {
  const box = document.getElementById("online-modal-body");
  const modal = document.getElementById("online-modal");
  if (!box || !modal) return;
  box.innerHTML = '<div class="drag-handle"></div><div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("users", "ico-lg") + ' Кто в сети</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="muted">Загрузка…</div>';
  modal.classList.add("show");
  try {
    const r = await api("/api/miniapp/online");
    const users = r.users || [];
    if (!users.length) {
      box.innerHTML = '<div class="drag-handle"></div><div class="modal-head"><span>Кто в сети</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="card" style="text-align:center;padding:28px"><div style="font-size:36px">👻</div><div class="muted" style="margin-top:8px">Сейчас никого нет онлайн</div></div>';
      return;
    }
    const items = users.map(u => {
      const init = (u.name || "U").charAt(0).toUpperCase();
      const badges = (u.badges || []).map(b => {
        let ic = "user";
        if (b.cls === "owner") ic = "crown"; else if (b.cls === "mod") ic = "shield"; else if (b.cls === "vip") ic = "gem";
        return '<span class="badge ' + esc(b.cls || "free") + '">' + svgIcon(ic, "ico-sm") + esc(stripEmoji(b.text)) + '</span>';
      }).join(" ");
      const seen = u.last_seen < 30 ? "только что" : (u.last_seen < 60 ? u.last_seen + " сек назад" : Math.floor(u.last_seen/60) + " мин назад");
      return '<div class="online-item" onclick="closeModals();openUserProfileModal(' + u.uid + ')"><div class="avatar">' + esc(init) + '</div><div style="flex:1;min-width:0"><div style="font-weight:800;font-size:14px;display:flex;align-items:center;gap:6px;flex-wrap:wrap">' + esc(u.name) + ' <span class="badge free">Ур.' + u.level + ' ' + esc(stripEmoji(u.rank || "")) + '</span> ' + badges + '</div><div class="muted" style="font-size:11px">' + esc(seen) + '</div></div><span class="online-dot"></span></div>';
    }).join("");
    box.innerHTML = '<div class="drag-handle"></div><div class="modal-head"><span style="display:flex;align-items:center;gap:8px">' + svgIcon("users", "ico-lg") + ' Кто в сети <span class="badge mod">' + users.length + '</span></span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div style="max-height:60vh;overflow-y:auto">' + items + '</div>';
  } catch (e) {
    box.innerHTML = '<div class="drag-handle"></div><div class="modal-head"><span>Кто в сети</span><button class="modal-close" onclick="closeModals()">Закрыть</button></div><div class="err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
};
window.loadAdmin = async function() {
  const root = document.getElementById("admin-root");
  if (!root) return;
  try {
    const r = await api("/api/miniapp/admin/overview");
    const s = r.stats || {};
    const top = r.top_users || [];
    const statsHtml = '<div class="admin-grid">' +
      '<div class="admin-stat purple"><div class="a-icon">' + svgIcon("users", "ico-xl") + '</div><div class="a-label">Всего юзеров</div><div class="a-value">' + (s.total_users || 0) + '</div></div>' +
      '<div class="admin-stat green"><div class="a-icon">' + svgIcon("globe", "ico-xl") + '</div><div class="a-label">Онлайн</div><div class="a-value">' + (s.online || 0) + '</div></div>' +
      '<div class="admin-stat gold"><div class="a-icon">' + svgIcon("gem", "ico-xl") + '</div><div class="a-label">VIP</div><div class="a-value">' + (s.vip || 0) + '</div></div>' +
      '<div class="admin-stat pink"><div class="a-icon">' + svgIcon("chat", "ico-xl") + '</div><div class="a-label">Сообщений в глобале</div><div class="a-value">' + (s.global_msgs || 0) + '</div></div>' +
      '<div class="admin-stat purple"><div class="a-icon">' + svgIcon("star", "ico-xl") + '</div><div class="a-label">Общий XP</div><div class="a-value">' + (s.total_xp || 0) + '</div></div>' +
      '<div class="admin-stat pink"><div class="a-icon">' + svgIcon("shield", "ico-xl") + '</div><div class="a-label">Модеров</div><div class="a-value">' + (s.moderators || 0) + '</div></div>' +
    '</div>';
    const topHtml = top.length ? top.map((u, i) => {
      const cls = i === 0 ? "gold" : (i === 1 ? "silver" : (i === 2 ? "bronze" : ""));
      return '<div class="top-user"><div class="top-rank ' + cls + '">' + (i + 1) + '</div><div style="flex:1;min-width:0;font-weight:800;font-size:13.5px">' + esc(u.name || ("ID " + u.uid)) + '</div><span class="badge vip">' + svgIcon("star", "ico-sm") + ' ' + u.xp + ' XP</span></div>';
    }).join("") : '<div class="muted">Пока нет данных</div>';
    root.innerHTML = '<div class="card" style="border-color:rgba(251,191,36,.35);background:linear-gradient(155deg,rgba(251,191,36,.08),rgba(20,20,38,.92))"><div class="card-title" style="color:#fde68a">' + svgIcon("crown") + ' Панель Создателя</div><div class="muted" style="margin-bottom:10px">Обновляется каждые 10 сек</div>' + statsHtml + '</div><div class="card"><div class="card-title">' + svgIcon("trophy") + ' Топ по XP</div>' + topHtml + '</div><div class="card"><div class="card-title">' + svgIcon("bolt") + ' Быстрые действия</div><div class="row-btns"><button class="primary sm" onclick="switchTab(\'global\')">' + svgIcon("globe", "ico-sm") + 'Глобал</button><button class="sm" onclick="showOnlineUsers()">' + svgIcon("users", "ico-sm") + 'Онлайн</button><button class="sm" onclick="loadAdmin()">' + svgIcon("check", "ico-sm") + 'Обновить</button></div></div>';
  } catch (e) {
    root.innerHTML = '<div class="card err-txt">Ошибка: ' + esc(e.message) + '</div>';
  }
};

async function loadMod() {
  const root = document.getElementById("mod-root");
  if (!root) return;
  root.innerHTML = '<div class="card"><div class="card-title">' + svgIcon("shield") + ' Модерация</div>' +
    '<div class="muted">Открой Глобальный чат и нажми на сообщение или кнопки под ним для управления пользователем.</div>' +
    '<button class="primary" style="width:100%;margin-top:12px" onclick="switchTab(\'global\')">' + svgIcon("globe") + 'Перейти в Глобальный чат</button></div>';
}

async function sendHeartbeat() {
  try {
    const r = await api("/api/miniapp/heartbeat");
    const oc = document.getElementById("online-count");
    if (oc && typeof r.online === "number") oc.textContent = String(r.online);
  } catch (e) {}
}
async function startMiniApp() {
  try { await loadProfile(); } catch (e) {}
  try { await loadChatHistory(); } catch (e) {}
  await sendHeartbeat();
  if (heartbeatTimer) clearInterval(heartbeatTimer);
  heartbeatTimer = setInterval(sendHeartbeat, 30000);
}
startMiniApp();
</script>
<script id="admin-v3-script">
(function(){
  function syncFab(){
    const fab = document.querySelector('.shop-fab');
    if (fab) fab.style.display = 'none';
  }
  syncFab();

  const _origSwitchTab = window.switchTab;
  window.switchTab = function(name){
    if (typeof _origSwitchTab === 'function') _origSwitchTab(name);
    syncFab();
    if (name === 'admin' && typeof AdminUI !== 'undefined') AdminUI.open();
    if (name === 'settings') renderSettings();
  };

  const AdminUI = {
    state: { tab:'overview', shellReady:false, usersQuery:'', usersFilter:'all', users:[] },
    esc(s){ return esc(s); },
    icon(n,c){ return svgIcon(n, c||'ico-sm'); },

    open(tab){
      if (tab) this.state.tab = tab;
      const root = document.getElementById('admin-root');
      if (!root) return;
      if (!this.state.shellReady){
        this.renderShell(root);
        this.state.shellReady = true;
      }
      this.highlightTabs();
      this.loadTab(this.state.tab);
    },

    refresh(){
      const root = document.getElementById('admin-root');
      if (!root || !root.offsetParent) return;
      if (this.state.tab === 'overview' || this.state.tab === 'providers') this.loadTab(this.state.tab, true);
    },

    renderShell(root){
      root.innerHTML =
        '<div class="card" style="padding:12px 10px 10px;border-color:rgba(251,191,36,.3);background:linear-gradient(155deg,rgba(251,191,36,.07),rgba(20,20,38,.92))">' +
          '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;padding:0 4px">' +
            '<div style="font-weight:900;font-size:15px;color:#fde68a;display:flex;align-items:center;gap:7px">' +
              svgIcon('crown','ico-lg') + ' Панель Создателя' +
            '</div>' +
            '<button class="sm" onclick="AdminUI.loadTab(AdminUI.state.tab,false,true)">' + svgIcon('check','ico-sm') + '</button>' +
          '</div>' +
          '<div class="adm-tabs">' +
            '<div class="adm-tab" data-atab="overview" onclick="AdminUI.switchTab(\'overview\')">' + svgIcon('trophy','ico-sm') + ' Обзор</div>' +
            '<div class="adm-tab" data-atab="users" onclick="AdminUI.switchTab(\'users\')">' + svgIcon('users','ico-sm') + ' Юзеры</div>' +
            '<div class="adm-tab" data-atab="promos" onclick="AdminUI.switchTab(\'promos\')">' + svgIcon('gift','ico-sm') + ' Промокоды</div>' +
            '<div class="adm-tab" data-atab="broadcast" onclick="AdminUI.switchTab(\'broadcast\')">' + svgIcon('bolt','ico-sm') + ' Рассылка</div>' +
            '<div class="adm-tab" data-atab="providers" onclick="AdminUI.switchTab(\'providers\')">' + svgIcon('globe','ico-sm') + ' Провайдеры</div>' +
            '<div class="adm-tab" data-atab="logs" onclick="AdminUI.switchTab(\'logs\')">' + svgIcon('news','ico-sm') + ' Логи и Темы</div>' +
            '<div class="adm-tab" data-atab="settings" onclick="AdminUI.switchTab(\'settings\')">' + svgIcon('settings','ico-sm') + ' Настройки</div>' +
          '</div>' +
          '<div id="adm-content"><div class="muted" style="padding:14px;text-align:center">Загрузка…</div></div>' +
        '</div>';
    },

    highlightTabs(){
      document.querySelectorAll('.adm-tab').forEach(el => {
        el.classList.toggle('active', el.getAttribute('data-atab') === this.state.tab);
      });
    },

    switchTab(tab){
      this.state.tab = tab;
      this.highlightTabs();
      this.loadTab(tab);
    },

    async loadTab(tab, silent, force){
      const box = document.getElementById('adm-content');
      if (!box) return;
      if (!silent && !force) box.innerHTML = '<div class="muted" style="padding:20px;text-align:center">Загрузка…</div>';
      try {
        if (tab === 'overview') await this.renderOverview(box, silent);
        else if (tab === 'users') await this.renderUsers(box, silent);
        else if (tab === 'promos') await this.renderPromos(box, silent);
        else if (tab === 'broadcast') this.renderBroadcast(box);
        else if (tab === 'providers') await this.renderProviders(box, silent);
        else if (tab === 'logs') await this.renderLogs(box, silent);
        else if (tab === 'settings') await this.renderSettings(box, silent);
      } catch(e) {
        if (!silent) box.innerHTML = '<div class="err-txt" style="padding:14px">Ошибка: ' + this.esc(e.message) + '</div>';
      }
    },

    async renderOverview(box, silent){
      const r = await api('/api/miniapp/admin/full_overview');
      if (this.state.tab !== 'overview') return;
      const s = r.stats || {};
      const provs = r.providers || [];
      const rank = r.ranking || {};
      const cards =
        '<div class="adm-grid3">' +
          '<div class="adm-stat p"><div class="as-l">Юзеров</div><div class="as-v">' + (s.total_users||0) + '</div></div>' +
          '<div class="adm-stat g"><div class="as-l">Активных сегодня</div><div class="as-v">' + (s.active_today||0) + '</div></div>' +
          '<div class="adm-stat y"><div class="as-l">Запросов сегодня</div><div class="as-v">' + (s.requests_today||0) + '</div></div>' +
          '<div class="adm-stat y"><div class="as-l">VIP активных</div><div class="as-v">' + (s.vip||0) + '</div></div>' +
          '<div class="adm-stat k"><div class="as-l">Рефералов</div><div class="as-v">' + (s.total_referrals||0) + '</div></div>' +
          '<div class="adm-stat p"><div class="as-l">Модеров</div><div class="as-v">' + (s.moderators||0) + '</div></div>' +
          '<div class="adm-stat g"><div class="as-l">Онлайн</div><div class="as-v">' + (s.online||0) + '</div></div>' +
          '<div class="adm-stat k"><div class="as-l">Глобал</div><div class="as-v">' + (s.global_msgs||0) + '</div></div>' +
          '<div class="adm-stat k"><div class="as-l">Бан</div><div class="as-v">' + (s.banned||0) + '</div></div>' +
          '<div class="adm-stat y"><div class="as-l">Мут</div><div class="as-v">' + (s.muted||0) + '</div></div>' +
          '<div class="adm-stat p"><div class="as-l">Общий XP</div><div class="as-v">' + (s.total_xp||0) + '</div></div>' +
          '<div class="adm-stat g"><div class="as-l">Токены</div><div class="as-v">' + (s.tokens_total||0) + '</div></div>' +
        '</div>' +
        '<div class="card" style="padding:10px 12px;margin-bottom:10px">' +
          '<div class="muted">🪙 Токены: <b>' + (s.tokens_in||0) + '</b> вх / <b>' + (s.tokens_out||0) + '</b> исх · 💰 <b>' + (s.cost_usd||'$0.0000') + '</b></div>' +
          '<div class="muted" style="margin-top:4px">⏱ Аптайм: <b>' + this.esc(s.uptime_str||'—') + '</b> · 🤖 Модель: <code>' + this.esc(s.model_name||'—') + '</code></div>' +
        '</div>';

      const provHtml = provs.map(p => {
        const cd = p.cooldown_sec || 0;
        const dot = cd > 0 ? '🟡' : (p.name==='groq' && p.day_calls>=100 ? '🟡' : '🟢');
        const avg = p.avg_ms ? (p.avg_ms/1000).toFixed(2)+'с' : '—';
        const status = cd > 0 ? ('кулдаун ' + cd + 'с') :
          (p.name==='groq' && p.day_calls>=100 ? ('лимит 100/100 · сброс ' + (r.groq_reset_str||'')) : 'активен');
        const modelsHtml = (p.models||[]).map(m => {
          const mcd = m.cooldown_sec || 0;
          return '<div class="adm-model">' +
            '<span>' + (mcd>0?'🟡':'🟢') + ' <b>' + this.esc(m.model) + '</b>' + (mcd>0?(' · ' + mcd + 'с'):'') + '</span>' +
            '<span class="muted">OK:' + (m.ok||0) + ' ERR:' + (m.err||0) + '</span>' +
            (mcd>0 ? '<button class="sm xs" onclick="AdminUI.resetModel(\'' + this.esc(p.name) + '\',\'' + this.esc(m.model) + '\')">Сброс</button>' : '') +
          '</div>';
        }).join('');
        return '<div class="adm-prov">' +
          '<div class="adm-prov-head">' +
            '<div class="adm-prov-name">' + this.esc(p.name) + ' — ' + dot + ' <span class="badge ' + (cd>0?'warn':'mod') + '">' + this.esc(status) + '</span></div>' +
            '<button class="sm xs" onclick="AdminUI.resetProvider(\'' + this.esc(p.name) + '\')">Сброс</button>' +
          '</div>' +
          '<div class="adm-prov-sub">⚡ Ср. скорость: <b>' + avg + '</b> · 📊 Запросов: <b>' + (p.total||0) + '</b> (OK: ' + (p.ok||0) + ', ERR: ' + (p.err||0) + ')' + (p.fail_count?(' · fails: '+p.fail_count):'') + '</div>' +
          '<div class="adm-prov-sub">🪙 Токены: <b>' + (p.tokens_in||0) + '</b> вх / <b>' + (p.tokens_out||0) + '</b> исх · 📅 Сегодня: <b>' + (p.day_calls||0) + '</b></div>' +
          (p.last_err ? '<div class="adm-prov-sub" style="color:#fca5a5">⚠️ ' + this.esc(String(p.last_err).slice(0,110)) + '</div>' : '') +
          (modelsHtml ? '<div style="margin-top:6px">' + modelsHtml + '</div>' : '') +
        '</div>';
      }).join('');

      const rankHtml =
        '<div class="adm-prov-sub">⚡ Самый быстрый: <b>' + this.esc(rank.fastest||'—') + '</b></div>' +
        '<div class="adm-prov-sub">👑 Чаще всего: <b>' + this.esc(rank.most_used||'—') + '</b></div>' +
        '<div class="adm-prov-sub">🛡 Самый надёжный: <b>' + this.esc(rank.reliable||'—') + '</b></div>';

      const topUsersHtml = (list, isRef) => (list||[]).length ? list.map((u,i) =>
        '<div class="top-user" onclick="openUserProfileModal(' + u.uid + ')">' +
          '<div class="top-rank ' + (i===0?'gold':i===1?'silver':i===2?'bronze':'') + '">' + (i+1) + '</div>' +
          '<div style="flex:1;min-width:0;font-weight:800;font-size:13px">' + this.esc(u.name||('ID '+u.uid)) + '</div>' +
          '<span class="badge vip">' + (isRef ? (u.refs + ' реф.') : (u.xp + ' XP')) + '</span>' +
        '</div>'
      ).join('') : '<div class="muted">Пока нет данных</div>';

      box.innerHTML = cards +
        '<div class="card" style="padding:12px;margin-bottom:10px"><div class="card-title">' + this.icon('globe') + ' Провайдеры ИИ</div>' + (provHtml || '<div class="muted">Нет данных</div>') + '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px"><div class="card-title">' + this.icon('trophy') + ' Рейтинг провайдеров</div>' + rankHtml + '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px"><div class="card-title">' + this.icon('users') + ' Топ по рефералам</div>' + topUsersHtml(r.top_ref, true) + '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px"><div class="card-title">' + this.icon('bolt') + ' Топ по запросам сегодня</div>' + topUsersHtml(r.top_today, false) + '</div>' +
        '<div class="card" style="padding:12px"><div class="card-title">' + this.icon('star') + ' Топ по XP</div>' + topUsersHtml(r.top_xp, false) + '</div>';
    },

    async renderUsers(box, silent){
      if (!silent){
        box.innerHTML =
          '<div class="adm-search-row">' +
            '<input id="adm-users-q" placeholder="Поиск по ID / имени / @username" value="' + this.esc(this.state.usersQuery) + '" onkeydown="if(event.key===\'Enter\')AdminUI.searchUsers(this.value)">' +
            '<button class="primary sm" onclick="AdminUI.searchUsers(document.getElementById(\'adm-users-q\').value)">' + this.icon('check') + '</button>' +
          '</div>' +
          '<div class="adm-filter">' +
            ['all','vip','active','banned','muted'].map(f => {
              const names = {all:'Все', vip:'VIP', active:'Активные', banned:'Бан', muted:'Мут'};
              return '<div class="adm-fchip ' + (this.state.usersFilter===f?'active':'') + '" onclick="AdminUI.setFilter(\''+f+'\')">' + names[f] + '</div>';
            }).join('') +
          '</div>' +
          '<div id="adm-users-list"><div class="muted" style="padding:14px;text-align:center">Загрузка…</div></div>';
      }
      const r = await api('/api/miniapp/admin/users_list', { q: this.state.usersQuery, filter: this.state.usersFilter, limit: 200 });
      this.state.users = r.users || [];
      if (this.state.tab !== 'users') return;
      const list = document.getElementById('adm-users-list');
      if (!list) return;
      if (!this.state.users.length){
        list.innerHTML = '<div class="adm-empty">Никого не найдено</div>';
        return;
      }
      list.innerHTML = this.state.users.map(u => {
        const init = (u.name||'U').charAt(0).toUpperCase();
        const badges = [];
        if (u.is_mod) badges.push('<span class="badge mod">🛡</span>');
        if (u.vip) badges.push('<span class="badge vip">💎</span>');
        if (u.banned) badges.push('<span class="badge ban">🚫</span>');
        if (u.muted) badges.push('<span class="badge warn">🔇</span>');
        if (u.warns) badges.push('<span class="badge warn">⚠️'+u.warns+'</span>');
        return '<div class="adm-user" onclick="openUserProfileModal(' + u.uid + ')">' +
          '<div class="avatar" style="width:36px;height:36px;flex:0 0 36px;font-size:14px">' + this.esc(init) + '</div>' +
          '<div class="au-info">' +
            '<div class="au-name">' + this.esc(u.name || ('ID '+u.uid)) + ' ' + badges.join(' ') + '</div>' +
            '<div class="au-sub">ID ' + u.uid + ' · Ур.' + u.level + ' · XP ' + u.xp + ' · Сегодня: ' + u.daily_requests + (u.referrals?(' · Реф: '+u.referrals):'') + '</div>' +
          '</div>' +
          '<div class="au-actions">' +
            '<button class="ok xs" onclick="event.stopPropagation();AdminUI.quickUser(' + u.uid + ',\'requests\',50)">+50⚡</button>' +
            '<button class="gold xs" onclick="event.stopPropagation();AdminUI.quickUser(' + u.uid + ',\'vip\',7)">+VIP</button>' +
            '<button class="sm xs" onclick="event.stopPropagation();AdminUI.inspectTopics(' + u.uid + ')">Темы</button>' +
          '</div>' +
        '</div>';
      }).join('');
    },
    setFilter(f){ this.state.usersFilter = f; this.loadTab('users'); },
    searchUsers(q){ this.state.usersQuery = (q||'').trim(); this.loadTab('users'); },
    async quickUser(uid, action, value){
      try { await api('/api/miniapp/admin/user_action', { uid, action, value }); toast('Готово'); this.loadTab('users', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },

    async renderPromos(box, silent){
      if (!silent){
        box.innerHTML =
          '<div class="card" style="padding:12px;margin-bottom:10px">' +
            '<div class="card-title">' + this.icon('gift') + ' Создать промокод</div>' +
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:7px;margin-bottom:7px">' +
              '<input id="pr-code" placeholder="Код (пусто = авто)">' +
              '<select id="pr-type"><option value="vip">VIP (дни)</option><option value="requests">Запросы</option><option value="xp">XP</option></select>' +
              '<input id="pr-val" type="number" placeholder="Значение" value="7">' +
              '<input id="pr-uses" type="number" placeholder="Активаций" value="1">' +
            '</div>' +
            '<button class="primary sm" style="width:100%" onclick="AdminUI.createPromo()">' + this.icon('bolt') + ' Создать</button>' +
          '</div>' +
          '<div id="adm-promos-list"><div class="muted" style="padding:14px;text-align:center">Загрузка…</div></div>';
      }
      const r = await api('/api/miniapp/admin/promos', { action:'list' });
      if (this.state.tab !== 'promos') return;
      const list = document.getElementById('adm-promos-list');
      if (!list) return;
      const promos = r.promos || [];
      if (!promos.length){ list.innerHTML = '<div class="adm-empty">Промокодов пока нет</div>'; return; }
      list.innerHTML = promos.map(pr =>
        '<div class="promo-row">' +
          '<div style="min-width:0"><div class="promo-code">' + this.esc(pr.code) + '</div>' +
          '<div class="muted" style="font-size:11px">' + this.esc(pr.type) + ' × ' + pr.value + ' · использован: ' + pr.used + '/' + pr.max_uses + '</div></div>' +
          '<div style="display:flex;gap:5px;flex-shrink:0">' +
            '<button class="sm xs" onclick="copyText(\'' + this.esc(pr.code) + '\')">Копировать</button>' +
            '<button class="danger xs" onclick="AdminUI.delPromo(\'' + this.esc(pr.code) + '\')">Удалить</button>' +
          '</div>' +
        '</div>'
      ).join('');
    },
    async createPromo(){
      const code = (document.getElementById('pr-code').value || '').trim();
      const type = document.getElementById('pr-type').value;
      const val = parseInt(document.getElementById('pr-val').value || '0', 10);
      const uses = parseInt(document.getElementById('pr-uses').value || '1', 10);
      if (!val) return toast('Укажи значение');
      try { const r = await api('/api/miniapp/admin/promos', { action:'create', code, type, value: val, max_uses: uses }); toast('Промокод: ' + (r.code || 'создан')); this.loadTab('promos'); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async delPromo(code){
      try { await api('/api/miniapp/admin/promos', { action:'delete', code }); toast('Удалён'); this.loadTab('promos', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },

    renderBroadcast(box){
      box.innerHTML =
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('bolt') + ' Рассылка всем пользователям</div>' +
          '<textarea id="bc-text" placeholder="Текст рассылки (HTML разрешён: <b>жирный</b>)"></textarea>' +
          '<div style="display:flex;align-items:center;gap:7px;margin:8px 0">' +
            '<input type="checkbox" id="bc-active" style="width:18px;height:18px">' +
            '<label for="bc-active" class="muted" style="font-size:12px">Только активные сегодня</label>' +
          '</div>' +
          '<button class="primary" style="width:100%" onclick="AdminUI.sendBroadcast()">' + this.icon('send') + ' Отправить</button>' +
          '<div id="bc-res" class="muted" style="margin-top:8px"></div>' +
        '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('news') + ' Пост Mini App в канал</div>' +
          '<input id="bc-channel" placeholder="@channel или -100... (пусто = из настроек)">' +
          '<button class="primary sm" style="width:100%;margin-top:8px" onclick="AdminUI.postChannel()">' + this.icon('send') + ' Запостить в канал</button>' +
          '<div id="bc-ch-res" class="muted" style="margin-top:8px"></div>' +
        '</div>' +
        '<div class="card" style="padding:12px">' +
          '<div class="card-title">' + this.icon('trash') + ' Очистка базы</div>' +
          '<div class="muted" style="margin-bottom:8px">Удаляет пустых/неактивных юзеров (0 XP, 0 запросов, без VIP/рефов)</div>' +
          '<button class="danger sm" style="width:100%" onclick="AdminUI.cleanupUsers()">' + this.icon('trash') + ' Запустить /cleanup</button>' +
          '<div id="bc-cl-res" class="muted" style="margin-top:8px"></div>' +
        '</div>';
    },
    async sendBroadcast(){
      const text = (document.getElementById('bc-text').value || '').trim();
      if (!text) return toast('Напиши текст');
      const only_active = document.getElementById('bc-active').checked;
      const res = document.getElementById('bc-res');
      res.textContent = 'Отправляю...';
      try {
        const r = await api('/api/miniapp/admin/broadcast', { text, only_active });
        res.innerHTML = '<span class="ok-txt">Отправлено: ' + r.sent + ' · Ошибок: ' + r.failed + '</span>';
        toast('Рассылка завершена');
      } catch(e){ res.innerHTML = '<span class="err-txt">Ошибка: ' + this.esc(e.message) + '</span>'; }
    },
    async postChannel(){
      const raw = (document.getElementById('bc-channel').value || '').trim();
      if (raw && !raw.startsWith('@') && !raw.startsWith('-') && !/^\d+$/.test(raw)) {
        toast('Укажи @канал или -100... (или оставь пустым)');
        return;
      }
      const res = document.getElementById('bc-ch-res');
      res.textContent = 'Отправляю...';
      try {
        const r = await api('/api/miniapp/admin/post_channel', { chat_id: raw });
        res.innerHTML = '<span class="ok-txt">' + this.esc(r.message || 'Отправлено') + '</span>';
        toast('Пост отправлен');
      } catch(e){ res.innerHTML = '<span class="err-txt">Ошибка: ' + this.esc(e.message) + '</span>'; }
    },
    async cleanupUsers(){
      const res = document.getElementById('bc-cl-res');
      res.textContent = 'Чищу...';
      try { const r = await api('/api/miniapp/admin/cleanup'); res.innerHTML = '<span class="ok-txt">Удалено: ' + r.removed + ' · Осталось: ' + r.left + '</span>'; toast('Очистка завершена'); }
      catch(e){ res.innerHTML = '<span class="err-txt">Ошибка: ' + this.esc(e.message) + '</span>'; }
    },

    async renderProviders(box, silent){
      if (!silent) box.innerHTML = '<div class="muted" style="padding:14px;text-align:center">Загрузка…</div>';
      const r = await api('/api/miniapp/admin/providers', { action:'list' });
      if (this.state.tab !== 'providers') return;
      const provs = r.providers || [];
      const html = provs.map(p => {
        const dot = (p.cooldown_sec||0) > 0 ? '🟡' : '🟢';
        const avg = p.avg_ms ? (p.avg_ms/1000).toFixed(2)+'с' : '—';
        const models = (p.models||[]).map(m => {
          const mcd = m.cooldown_sec||0;
          return '<div class="adm-model">' +
            '<span>' + (mcd>0?'🟡':'🟢') + ' <b>' + this.esc(m.model) + '</b>' + (mcd>0?(' · кулдаун '+mcd+'с'):'') + '</span>' +
            '<span class="muted">OK:' + (m.ok||0) + ' ERR:' + (m.err||0) + '</span>' +
            (mcd>0 ? '<button class="sm xs" onclick="AdminUI.resetModel(\'' + this.esc(p.name) + '\',\'' + this.esc(m.model) + '\')">Сброс</button>' : '') +
          '</div>';
        }).join('');
        return '<div class="adm-prov">' +
          '<div class="adm-prov-head"><div class="adm-prov-name">' + this.esc(p.name) + ' — ' + dot + '</div>' +
          '<button class="sm xs" onclick="AdminUI.resetProvider(\'' + this.esc(p.name) + '\')">Сброс кулдауна</button></div>' +
          '<div class="adm-prov-sub">OK: <b>' + (p.ok||0) + '</b> · ERR: <b>' + (p.err||0) + '</b> · ср. <b>' + avg + '</b> · кулдаун: <b>' + (p.cooldown_sec||0) + 'с</b></div>' +
          '<div class="adm-prov-sub">Токены: <b>' + (p.tokens_in||0) + '</b> вх / <b>' + (p.tokens_out||0) + '</b> исх · сегодня: <b>' + (p.day_calls||0) + '</b></div>' +
          (p.last_err ? '<div class="adm-prov-sub" style="color:#fca5a5">Ошибка: ' + this.esc(String(p.last_err).slice(0,120)) + '</div>' : '') +
          (models ? '<div style="margin-top:6px">' + models + '</div>' : '') +
        '</div>';
      }).join('');
      const ov = r.model_override || '';
      box.innerHTML = html +
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('settings') + ' Override модели</div>' +
          '<div class="muted" style="margin-bottom:6px">Текущий override: <code>' + this.esc(ov || 'нет') + '</code></div>' +
          '<input id="adm-model-ov" placeholder="gemini-3.5-flash или openai/gpt-oss-120b" value="' + this.esc(ov) + '">' +
          '<div class="row-btns">' +
            '<button class="primary sm" onclick="AdminUI.saveModelOverride()">' + this.icon('check') + ' Сохранить</button>' +
            '<button class="sm" onclick="AdminUI.saveModelOverride(true)">Сбросить</button>' +
          '</div>' +
        '</div>' +
        '<div class="card" style="padding:12px">' +
          '<div class="card-title">' + this.icon('bolt') + ' Тест ИИ</div>' +
          '<input id="adm-test-prompt" placeholder="Например: Привет, как дела?" value="Привет, как дела?">' +
          '<button class="primary sm" style="width:100%;margin-top:8px" onclick="AdminUI.testLLM()">' + this.icon('send') + ' Отправить тест</button>' +
          '<div id="adm-test-res" class="muted" style="margin-top:8px"></div>' +
        '</div>';
    },
    async resetProvider(name){
      try { await api('/api/miniapp/admin/providers', { action:'reset_provider', name }); toast('Кулдаун сброшен'); this.loadTab('providers', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async resetModel(name, model){
      try { await api('/api/miniapp/admin/providers', { action:'reset_model', name, model }); toast('Кулдаун модели сброшен'); this.loadTab('providers', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async saveModelOverride(reset){
      const val = reset ? '' : (document.getElementById('adm-model-ov').value || '').trim();
      try { await api('/api/miniapp/admin/providers', { action:'set_model', model: val }); toast(reset ? 'Override сброшен' : 'Модель сохранена'); this.loadTab('providers', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async testLLM(){
      const prompt = (document.getElementById('adm-test-prompt').value || '').trim();
      if (!prompt) return toast('Напиши промпт');
      const res = document.getElementById('adm-test-res');
      res.textContent = 'Проверяю...';
      try {
        const r = await api('/api/miniapp/admin/providers', { action:'test_llm', prompt });
        res.innerHTML = '<div class="ok-txt">Провайдер: <b>' + this.esc(r.provider||'?') + '</b> · ' + (r.ms||0) + 'мс</div>' +
          '<div class="list-item" style="margin-top:6px">' + this.esc(r.text||'') + '</div>';
      } catch(e){ res.innerHTML = '<span class="err-txt">Ошибка: ' + this.esc(e.message) + '</span>'; }
    },

    async renderLogs(box, silent){
      if (!silent){
        box.innerHTML =
          '<div class="card" style="padding:12px;margin-bottom:10px">' +
            '<div class="card-title">' + this.icon('news') + ' Логи бота (последние строки)</div>' +
            '<div class="row-btns" style="margin-bottom:8px">' +
              '<button class="sm" onclick="AdminUI.loadLogs()">' + this.icon('check') + ' Обновить</button>' +
              '<button class="sm" onclick="AdminUI.downloadLogs()">' + this.icon('bolt') + ' Скачать bot.log</button>' +
            '</div>' +
            '<div id="adm-logs-box" class="adm-logbox">Загрузка…</div>' +
          '</div>' +
          '<div class="card" style="padding:12px">' +
            '<div class="card-title">' + this.icon('brain') + ' Темы пользователя (админ)</div>' +
            '<div class="adm-search-row">' +
              '<input id="adm-topic-uid" type="number" placeholder="ID пользователя">' +
              '<button class="primary sm" onclick="AdminUI.loadAdminTopics()">Темы</button>' +
            '</div>' +
            '<div id="adm-topics-list"></div>' +
            '<div id="adm-topic-messages"></div>' +
            '<div id="adm-topic-reply-box" style="display:none;margin-top:8px">' +
              '<textarea id="adm-topic-reply-text" placeholder="Ответ от лица Создателя..."></textarea>' +
              '<button class="primary sm" style="width:100%;margin-top:6px" onclick="AdminUI.sendTopicReply()">' + this.icon('send') + ' Ответить в тему</button>' +
            '</div>' +
          '</div>';
      }
      await this.loadLogs();
    },
    async loadLogs(){
      const box = document.getElementById('adm-logs-box');
      if (!box) return;
      try { const r = await api('/api/miniapp/admin/logs'); box.textContent = r.text || 'Лог пуст'; box.scrollTop = box.scrollHeight; }
      catch(e){ box.textContent = 'Ошибка: ' + e.message; }
    },
    async downloadLogs(){
      try {
        const r = await api('/api/miniapp/admin/logs');
        const blob = new Blob([r.text || ''], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a'); a.href = url; a.download = 'bot.log';
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 2000);
        toast('bot.log скачан');
      } catch(e){ toast('Ошибка: ' + e.message); }
    },
    async loadAdminTopics(){
      const uid = parseInt(document.getElementById('adm-topic-uid').value || '0', 10);
      if (!uid) return toast('Введи ID пользователя');
      const list = document.getElementById('adm-topics-list');
      const msgs = document.getElementById('adm-topic-messages');
      const replyBox = document.getElementById('adm-topic-reply-box');
      if (msgs) msgs.innerHTML = '';
      if (replyBox) replyBox.style.display = 'none';
      list.innerHTML = '<div class="muted">Загрузка тем…</div>';
      try {
        const r = await api('/api/miniapp/admin/user_topics', { uid });
        const topics = r.topics || [];
        if (!topics.length){ list.innerHTML = '<div class="muted">У пользователя нет тем</div>'; return; }
        list.innerHTML = topics.map(t =>
          '<div class="list-item" style="display:flex;align-items:center;justify-content:space-between;gap:8px">' +
            '<div><b>🧠 ' + this.esc(t.title||'Тема') + '</b> <span class="muted">(' + (t.count||0) + ' сообщ.)</span></div>' +
            '<button class="ok sm xs" onclick="AdminUI.loadTopicMessages(' + uid + ',\'' + this.esc(t.id) + '\')">Открыть</button>' +
          '</div>'
        ).join('');
      } catch(e){ list.innerHTML = '<div class="err-txt">Ошибка: ' + this.esc(e.message) + '</div>'; }
    },
    async loadTopicMessages(uid, tid){
      const msgs = document.getElementById('adm-topic-messages');
      const replyBox = document.getElementById('adm-topic-reply-box');
      msgs.innerHTML = '<div class="muted">Загрузка сообщений…</div>';
      try {
        const r = await api('/api/miniapp/admin/topic_messages', { uid, tid });
        const items = r.messages || [];
        msgs.innerHTML = '<div class="card-title" style="margin-top:8px">Сообщения темы</div>' +
          (items.length ? items.map(m => {
            const who = m.role === 'user' ? '👤 Юзер' : (m.admin ? '👑 Создатель' : '🤖 Бот');
            return '<div class="adm-topic-msg"><b>' + who + ':</b><br>' + this.esc(m.content||'') + '</div>';
          }).join('') : '<div class="muted">Пусто</div>');
        this.state._activeTopic = { uid, tid };
        if (replyBox){ replyBox.style.display = 'block'; document.getElementById('adm-topic-reply-text').value = ''; }
      } catch(e){ msgs.innerHTML = '<div class="err-txt">Ошибка: ' + this.esc(e.message) + '</div>'; }
    },
    async sendTopicReply(){
      const at = this.state._activeTopic;
      if (!at) return toast('Выбери тему');
      const text = (document.getElementById('adm-topic-reply-text').value || '').trim();
      if (!text) return toast('Напиши ответ');
      try {
        const r = await api('/api/miniapp/admin/topic_reply', { uid: at.uid, tid: at.tid, text });
        toast(r.message || 'Ответ отправлен');
        document.getElementById('adm-topic-reply-text').value = '';
        await this.loadTopicMessages(at.uid, at.tid);
      } catch(e){ toast('Ошибка: ' + e.message); }
    },

    async renderSettings(box, silent){
      if (!silent) box.innerHTML = '<div class="muted" style="padding:14px;text-align:center">Загрузка…</div>';
      const r = await api('/api/miniapp/admin/settings', { action:'get' });
      if (this.state.tab !== 'settings') return;
      const mods = r.moderators || [];
      const modsHtml = mods.length ? mods.map(id =>
        '<div class="list-item" style="display:flex;align-items:center;justify-content:space-between"><span><code>' + id + '</code></span>' +
        '<button class="danger xs" onclick="AdminUI.removeMod(' + id + ')">Снять</button></div>'
      ).join('') : '<div class="muted">Модераторов пока нет</div>';
      const b = r.banner || {};
      box.innerHTML =
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('bolt') + ' Лимиты и экономика</div>' +
          '<div style="margin-bottom:8px"><div class="muted" style="margin-bottom:4px">Дневной лимит по умолчанию</div>' +
          '<input id="set-default-limit" type="number" value="' + (r.default_limit||10) + '"></div>' +
          '<div style="margin-bottom:8px"><div class="muted" style="margin-bottom:4px">Партнёрский процент (0-50)</div>' +
          '<input id="set-partner-percent" type="number" value="' + (r.partner_percent||0) + '"></div>' +
          '<button class="primary sm" style="width:100%" onclick="AdminUI.saveSettings()">' + this.icon('check') + ' Сохранить лимиты</button>' +
        '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('shield') + ' Модераторы</div>' + modsHtml +
          '<div class="adm-search-row" style="margin-top:8px">' +
            '<input id="set-mod-id" type="number" placeholder="ID нового модератора">' +
            '<button class="primary sm" onclick="AdminUI.addMod()">Добавить</button>' +
          '</div>' +
        '</div>' +
        '<div class="card" style="padding:12px;margin-bottom:10px">' +
          '<div class="card-title">' + this.icon('image') + ' Баннер / приветствие</div>' +
          '<input id="set-banner-url" placeholder="URL картинки (необязательно)" value="' + this.esc(b.url||'') + '" style="margin-bottom:6px">' +
          '<textarea id="set-banner-text" placeholder="Текст баннера (HTML)">' + this.esc(b.text||'') + '</textarea>' +
          '<button class="primary sm" style="width:100%;margin-top:6px" onclick="AdminUI.saveBanner()">' + this.icon('check') + ' Сохранить баннер</button>' +
        '</div>' +
        '<div class="card" style="padding:12px">' +
          '<div class="card-title">' + this.icon('globe') + ' Канал и инфо</div>' +
          '<input id="set-channel-id" placeholder="CHANNEL_ID (@channel или -100...)" value="' + this.esc(r.channel_id||'') + '" style="margin-bottom:6px">' +
          '<button class="primary sm" style="width:100%" onclick="AdminUI.saveChannel()">' + this.icon('check') + ' Сохранить канал</button>' +
          '<div class="muted" style="margin-top:10px">MiniApp URL: <code>' + this.esc(r.webapp_url||'') + '</code></div>' +
          '<div class="muted" style="margin-top:4px">Админ ID: <code>' + (r.admin_id||0) + '</code> · Бот: <code>@' + this.esc(r.bot_username||'') + '</code></div>' +
        '</div>';
    },
    async saveSettings(){
      const dl = parseInt(document.getElementById('set-default-limit').value||'10', 10);
      const pp = parseInt(document.getElementById('set-partner-percent').value||'0', 10);
      try { await api('/api/miniapp/admin/settings', { action:'save_limits', default_limit: dl, partner_percent: pp }); toast('Настройки сохранены'); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async addMod(){
      const id = parseInt(document.getElementById('set-mod-id').value||'0', 10);
      if (!id) return toast('Введи ID');
      try { await api('/api/miniapp/admin/settings', { action:'add_mod', uid: id }); toast('Модератор добавлен'); this.loadTab('settings', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async removeMod(uid){
      try { await api('/api/miniapp/admin/settings', { action:'remove_mod', uid }); toast('Модератор снят'); this.loadTab('settings', true); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async saveBanner(){
      const text = (document.getElementById('set-banner-text').value || '').trim();
      const url = (document.getElementById('set-banner-url').value || '').trim();
      try { await api('/api/miniapp/admin/settings', { action:'save_banner', text, url }); toast('Баннер сохранён'); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async saveChannel(){
      const channel_id = (document.getElementById('set-channel-id').value || '').trim();
      try { await api('/api/miniapp/admin/settings', { action:'save_channel', channel_id }); toast('Канал сохранён'); }
      catch(e){ toast('Ошибка: ' + e.message); }
    },
    async inspectTopics(uid){
      this.switchTab('logs');
      setTimeout(() => {
        const inp = document.getElementById('adm-topic-uid');
        if (inp) inp.value = uid;
        this.loadAdminTopics();
      }, 150);
    }
  };

  window.AdminUI = AdminUI;
  window.loadAdmin = function(){
    if (!AdminUI.state.shellReady) AdminUI.open();
    else AdminUI.refresh();
  };
})();
</script>
</body>
</html>"""


# ────────────────────────── ROUTES ──────────────────────────



_chat_callback = None

def set_chat_callback(fn):
    global _chat_callback
    _chat_callback = fn

async def _generate_response(bot, uid: int, message: str, image_b64: Optional[str] = None) -> str:
    for name in ("chat_response", "generate_response", "get_ai_response", "ai_chat"):
        fn = getattr(bot, name, None)
        if callable(fn):
            try:
                r = fn(uid, message, image_b64) if image_b64 else fn(uid, message)
                if hasattr(r, "__await__"): r = await r
                return str(r)
            except Exception as e:
                logger.warning(f"bot.{name} failed: {e}")
    if _chat_callback:
        try:
            r = _chat_callback(uid, message, image_b64)
            if hasattr(r, "__await__"): r = await r
            return str(r)
        except Exception as e:
            logger.warning(f"chat_callback failed: {e}")
    return "🤖 Добрый Дон на связи. Подключи LLM-генератор."


def setup_routes(app, bot, mm):
    from aiohttp import web
    import asyncio

    def _ok(data: Optional[dict] = None, **extra) -> web.Response:
        payload = {"ok": True}
        if data: payload.update(data)
        payload.update(extra)
        return web.json_response(payload, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    def _err(msg: str, code: int = 400) -> web.Response:
        return web.json_response({"ok": False, "error": msg}, status=code, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    def _update_user(uid: int, **updates) -> bool:
        try:
            u = mm.get_user_data(uid) or {}
            u.update(updates)
            for name in ("save_user_data", "update_user_data", "set_user_data"):
                fn = getattr(mm, name, None)
                if callable(fn):
                    try: fn(uid, u); return True
                    except Exception:
                        try: fn(uid, **updates); return True
                        except Exception: continue
            return False
        except Exception as e:
            logger.warning(f"_update_user err: {e}")
            return False

    def _require_auth(request, body=None):
        user = _get_auth_user(request, body, bot)
        if not user: return None, _err("unauthorized", 401)
        return user, None

    async def index(request):
        return web.Response(text=HTML_PAGE, content_type="text/html")

    async def api_heartbeat(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        data = _touch_online(mm, int(user["id"]))
        return _ok(online=len(data))

    async def api_online(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        _touch_online(mm, int(user["id"]))
        users = _online_users_info(mm)
        return _ok(online=len(users), users=users)

    async def api_profile(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        _touch_online(mm, uid)
        return _ok(profile=_build_profile(mm, uid, user), online=len(_online_ids(mm)))

    async def api_history(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        try: topics = mm.list_topics(uid) or []
        except Exception: topics = []
        norm = []
        for t in topics if isinstance(topics, list) else []:
            if isinstance(t, dict):
                norm.append({"id": t.get("id") or t.get("topic_id") or "", "title": t.get("title") or "Тема", "count": int(t.get("count") or t.get("messages") or 0), "active": bool(t.get("active"))})
        try: active_topic = mm.get_active_topic(uid)
        except Exception: active_topic = None
        return _ok(messages=_normalize_topic_messages(mm, uid, active_topic), topics=norm, active_topic=active_topic)

    async def api_topics(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        try: raw = mm.list_topics(uid) or []
        except Exception: raw = []
        out = [{"id": t.get("id") or t.get("topic_id") or "", "title": t.get("title") or "Тема", "count": int(t.get("count") or t.get("messages") or 0), "active": bool(t.get("active"))} for t in raw if isinstance(t, dict)]
        return _ok(topics=out)

    async def api_topic_switch(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"]); tid = body.get("tid")
        for name in ("set_active_topic", "switch_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try: fn(uid, tid); break
                except Exception: pass
        return _ok()

    async def api_topic_new(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        for name in ("create_topic", "new_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try: fn(uid); break
                except Exception: pass
        return _ok()

    async def api_topic_del(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"]); tid = body.get("tid")
        for name in ("delete_topic", "del_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try: fn(uid, tid); break
                except Exception: pass
        return _ok()

    async def api_chat_stream(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        message = str(body.get("message") or "").strip()
        image_b64 = body.get("image_b64")
        if not message and not image_b64: return _err("empty message")
        try:
            if mm.is_banned(uid): return _err("banned", 403)
            if mm.is_muted(uid): return _err("muted", 403)
        except Exception: pass
        if not _can_spend(mm, uid, 1): return _err("limit", 429)

        resp = web.StreamResponse()
        resp.headers["Content-Type"] = "text/event-stream"
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        await resp.prepare(request)

        async def send(evt: dict):
            await resp.write(("data: " + json.dumps(evt, ensure_ascii=False) + "\n\n").encode())

        try:
            text = (await _generate_response(bot, uid, message, image_b64) or "").strip() or "…"
            for i in range(0, len(text), 18):
                await send({"type": "chunk", "text": text[i:i+18]})
                await asyncio.sleep(0.012)
            meta = ""
            try:
                left = mm.get_requests_left(uid)
                if isinstance(left, (list, tuple)) and len(left) >= 3:
                    meta = f"осталось: {left[2]} запр."
            except Exception: pass
            await send({"type": "done", "meta": meta})
        except Exception as e:
            logger.exception("chat_stream err")
            await send({"type": "error", "error": str(e)})
        finally:
            try: await resp.write_eof()
            except Exception: pass
        return resp

    async def api_global_chat(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        _touch_online(mm, uid)
        action = body.get("action") or "list"
        try: data = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
        except Exception: data = []
        if not isinstance(data, list): data = []

        if action == "list":
            return _ok(messages=[_enrich_global_msg(mm, m) for m in data[-120:]])

        if action == "send":
            try:
                if mm.is_banned(uid) or mm.is_muted(uid): return _err("muted or banned", 403)
            except Exception: pass
            text = str(body.get("text") or "").strip()[:500]
            if not text: return _err("empty")
            prof = _build_profile(mm, uid, user)
            data.append({"uid": uid, "name": prof["name"], "username": prof["username"], "text": text, "ts": int(time.time())})
            try: mm.set_setting(GLOBAL_CHAT_KEY, data[-300:])
            except Exception: pass
            return _ok()
        return _err("unknown action")

    async def api_generate_image(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        prompt = str(body.get("prompt") or "").strip()
        if not prompt: return _err("empty prompt")
        if not _can_spend(mm, uid, 1): return _err("limit", 429)
        fn = getattr(bot, "generate_image", None) or getattr(bot, "draw", None)
        if not callable(fn): return _err("image generator not connected", 501)
        t0 = time.time()
        try:
            r = fn(prompt)
            if hasattr(r, "__await__"): r = await r
            b64 = getattr(r, "image_b64", None) or (r if isinstance(r, str) else "")
            return _ok(image_b64=b64, provider=str(getattr(r, "provider", "AI")), elapsed=time.time()-t0)
        except Exception as e: return _err(str(e))

    async def api_edit_photo(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        image_b64 = body.get("image_b64"); instruction = str(body.get("instruction") or "").strip()
        if not image_b64 or not instruction: return _err("no image or instruction")
        if not _can_spend(mm, uid, 1): return _err("limit", 429)
        fn = getattr(bot, "edit_photo", None) or getattr(bot, "edit_image", None)
        if not callable(fn): return _err("editor not connected", 501)
        t0 = time.time()
        try:
            r = fn(image_b64, instruction)
            if hasattr(r, "__await__"): r = await r
            b64 = getattr(r, "image_b64", None) or (r if isinstance(r, str) else "")
            return _ok(image_b64=b64, provider=str(getattr(r, "provider", "AI")), elapsed=time.time()-t0)
        except Exception as e: return _err(str(e))

    async def api_my_images(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        fn = getattr(mm, "list_user_images", None) or getattr(mm, "get_user_images", None)
        images = []
        if callable(fn):
            try: images = fn(uid, limit=20) or []
            except Exception: pass
        return _ok(images=images)

    async def api_spin(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        key = f"spin_{uid}_{time.strftime('%Y-%m-%d')}"
        try:
            if mm.get_setting(key): return _ok(bonus=-1)
        except Exception: pass
        import random
        bonus = random.choice([1, 2, 3, 5, 10])
        u = mm.get_user_data(uid) or {}
        u["bonus_requests"] = int(u.get("bonus_requests", 0)) + bonus
        _update_user(uid, **u)
        try: mm.set_setting(key, True)
        except Exception: pass
        return _ok(bonus=bonus)

    async def api_promo(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"]); code = str(body.get("code") or "").strip().upper()
        if not code: return _err("empty code")
        try: promos = mm.get_setting("promocodes", {}) or {}
        except Exception: promos = {}
        p = promos.get(code) if isinstance(promos, dict) else None
        if not p: return _err("неверный промокод")
        if p.get("used"): return _err("уже использован")
        u = mm.get_user_data(uid) or {}
        if p.get("type") == "vip": u["premium_until"] = time.time() + int(p.get("days", 1)) * 86400
        elif p.get("type") == "requests": u["bonus_requests"] = int(u.get("bonus_requests", 0)) + int(p.get("amount", 10))
        elif p.get("type") == "xp": u["xp"] = int(u.get("xp", 0)) + int(p.get("amount", 100))
        _update_user(uid, **u)
        p["used"] = True; p["used_by"] = uid; promos[code] = p
        try: mm.set_setting("promocodes", promos)
        except Exception: pass
        return _ok(message=f"Промокод активирован: {code}")

    async def api_shop_buy(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"]); item = body.get("item")
        u = mm.get_user_data(uid) or {}
        if item == "vip":
            days = int(body.get("days", 1))
            u["premium_until"] = max(float(u.get("premium_until") or 0), time.time()) + days * 86400
            _update_user(uid, **u); return _ok(message=f"VIP на {days} дн. активирован 👑")
        if item == "requests":
            amount = int(body.get("amount", 0))
            u["bonus_requests"] = int(u.get("bonus_requests", 0)) + amount
            _update_user(uid, **u); return _ok(message=f"+{amount} запросов")
        return _err("unknown item")

    async def api_mod_action(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        if not _is_moderator(mm, int(user["id"])): return _err("forbidden", 403)
        target = int(body.get("uid") or 0); action = body.get("action"); value = body.get("value", 0)
        if not target: return _err("no uid")
        u = mm.get_user_data(target) or {}
        if action == "vip":
            u["premium_until"] = (time.time() + int(value)*86400) if int(value) > 0 else 0
            _update_user(target, **u); return _ok(message="VIP обновлён")
        if action == "requests":
            u["bonus_requests"] = int(u.get("bonus_requests", 0)) + int(value)
            _update_user(target, **u); return _ok(message=f"+{value} запросов")
        if action == "xp_add":
            u["xp"] = int(u.get("xp", 0)) + int(value)
            _update_user(target, **u); return _ok(message=f"+{value} XP")
        if action == "reset_limit":
            u["daily_requests"] = 0; _update_user(target, **u); return _ok(message="Лимит сброшен")
        if action == "mute":
            u["muted_until"] = time.time() + int(value or 60)*60; _update_user(target, **u); return _ok(message="Замучен")
        if action == "unmute":
            u["muted_until"] = 0; _update_user(target, **u); return _ok(message="Размучен")
        if action == "warn":
            u["warns"] = int(u.get("warns", 0)) + int(value or 1); _update_user(target, **u); return _ok(message=f"Варнов: {u['warns']}")
        if action == "clear_warns":
            u["warns"] = 0; _update_user(target, **u); return _ok(message="Варны сняты")
        if action == "ban":
            u["banned"] = True; _update_user(target, **u); return _ok(message="Забанен")
        if action == "unban":
            u["banned"] = False; _update_user(target, **u); return _ok(message="Разбанен")
        return _err("unknown action")

    async def api_user_view(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        actor = int(user["id"]); target = int(body.get("uid") or 0)
        if not target: return _err("no uid")
        prof = _build_profile(mm, target, None)
        try: topics = mm.list_topics(target) or []
        except Exception: topics = []
        norm = [{"id": t.get("id") or t.get("topic_id") or "", "title": t.get("title") or "Тема", "count": int(t.get("count") or t.get("messages") or 0)} for t in topics if isinstance(t, dict)]
        return _ok(profile=prof, topics=norm, can_edit=(_is_moderator(mm, actor) or actor == target))

    async def api_user_topic_messages(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        actor = int(user["id"]); target = int(body.get("uid") or 0); tid = body.get("tid")
        if not (actor == target or _is_moderator(mm, actor)): return _err("forbidden", 403)
        return _ok(messages=_normalize_topic_messages(mm, target, tid))

    async def api_admin_overview(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        if not _is_admin(user): return _err("forbidden", 403)
        all_users = vip_count = banned_count = total_xp = 0
        top_users = []
        try:
            fn = getattr(mm, "list_all_users", None) or getattr(mm, "all_users", None)
            if callable(fn):
                users_raw = fn() or []
                if isinstance(users_raw, dict): users_raw = list(users_raw.values())
                all_users = len(users_raw)
                for u in users_raw:
                    if not isinstance(u, dict): continue
                    if u.get("premium_until") and float(u["premium_until"]) > time.time(): vip_count += 1
                    if u.get("banned"): banned_count += 1
                    total_xp += int(u.get("xp", 0) or 0)
                    top_users.append({"uid": u.get("uid") or u.get("id") or 0, "name": u.get("name") or "—", "xp": int(u.get("xp", 0) or 0)})
        except Exception as e:
            logger.warning(f"admin overview err: {e}")
        top_users.sort(key=lambda x: -x["xp"])
        try:
            gc = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            gc_count = len(gc) if isinstance(gc, list) else 0
        except Exception: gc_count = 0
        try: mods = mm.list_moderators() or []
        except Exception: mods = []
        return _ok(
            stats={
                "total_users": all_users, "vip": vip_count, "banned": banned_count,
                "online": len(_online_ids(mm)), "global_msgs": gc_count,
                "total_xp": total_xp, "moderators": len(mods) if isinstance(mods, list) else 0,
            },
            top_users=top_users[:10],
            moderator_ids=[m for m in (mods if isinstance(mods, list) else [])],
            uptime=int(time.time()),
        )

    async def api_toggle_voice(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        us = mm.get_user_settings(uid) or {}
        us["voice_reply"] = not bool(us.get("voice_reply"))
        for name in ("save_user_settings", "set_user_settings"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try: fn(uid, us); break
                except Exception: pass
        return _ok(voice_reply=us["voice_reply"])

    async def api_toggle_vipmode(request):
        body = await request.json() if request.can_read_body else {}
        user, err = _require_auth(request, body)
        if err: return err
        uid = int(user["id"])
        us = mm.get_user_settings(uid) or {}
        us["vip_mode"] = not bool(us.get("vip_mode"))
        for name in ("save_user_settings", "set_user_settings"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try: fn(uid, us); break
                except Exception: pass
        return _ok(vip_mode=us["vip_mode"])

    app.router.add_get("/", index)
    app.router.add_get("/miniapp", index)
    app.router.add_post("/api/miniapp/heartbeat", api_heartbeat)
    app.router.add_post("/api/miniapp/online", api_online)
    app.router.add_post("/api/miniapp/profile", api_profile)
    app.router.add_post("/api/miniapp/history", api_history)
    app.router.add_post("/api/miniapp/topics", api_topics)
    app.router.add_post("/api/miniapp/topic_switch", api_topic_switch)
    app.router.add_post("/api/miniapp/topic_new", api_topic_new)
    app.router.add_post("/api/miniapp/topic_del", api_topic_del)
    app.router.add_post("/api/miniapp/chat_stream", api_chat_stream)
    app.router.add_post("/api/miniapp/global_chat", api_global_chat)
    app.router.add_post("/api/miniapp/generate_image", api_generate_image)
    app.router.add_post("/api/miniapp/edit_photo", api_edit_photo)
    app.router.add_post("/api/miniapp/my_images", api_my_images)
    app.router.add_post("/api/miniapp/spin", api_spin)
    app.router.add_post("/api/miniapp/promo", api_promo)
    app.router.add_post("/api/miniapp/shop_buy", api_shop_buy)
    app.router.add_post("/api/miniapp/mod_action", api_mod_action)
    app.router.add_post("/api/miniapp/user_view", api_user_view)
    app.router.add_post("/api/miniapp/user_topic_messages", api_user_topic_messages)
    app.router.add_post("/api/miniapp/admin/overview", api_admin_overview)
    app.router.add_post("/api/miniapp/toggle_voice", api_toggle_voice)
    app.router.add_post("/api/miniapp/toggle_vipmode", api_toggle_vipmode)


# === FINAL_V6 ===
import sys as _sys_v6
from datetime import datetime as _dt_v6, timedelta as _td_v6, timezone as _tz_v6

_BOT = globals().get("_BOT")
_MM = globals().get("_MM")
_DP = globals().get("_DP")

_BOT_AVATAR_CACHE = {"bytes": None, "ts": 0.0, "mime": "image/jpeg"}


def _safe_ts(val) -> float:
    if not val:
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    try:
        return float(s)
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return time.mktime(time.strptime(s[:19], fmt))
        except Exception:
            pass
    return 0.0


def _is_premium_data(mm, uid: int, data: dict) -> bool:
    try:
        if hasattr(mm, "is_premium"):
            return bool(mm.is_premium(uid))
    except Exception:
        pass
    return _safe_ts((data or {}).get("premium_until")) > time.time()


def _is_muted_data(mm, uid: int, data: dict) -> bool:
    try:
        if hasattr(mm, "is_muted"):
            return bool(mm.is_muted(uid))
    except Exception:
        pass
    return _safe_ts((data or {}).get("muted_until")) > time.time()


def _get_topics_safe(mm, uid: int) -> list:
    for name in ("get_topics", "list_topics", "admin_get_topics"):
        fn = getattr(mm, name, None)
        if callable(fn):
            try:
                r = fn(uid)
                if isinstance(r, list):
                    return r
            except Exception:
                continue
    return []


def _get_active_topic_safe(mm, uid: int, topics=None) -> Optional[str]:
    try:
        if hasattr(mm, "get_active_topic"):
            r = mm.get_active_topic(uid)
            if r:
                return r
    except Exception:
        pass
    for t in (topics if topics is not None else _get_topics_safe(mm, uid)):
        if isinstance(t, dict) and t.get("active"):
            return t.get("id") or t.get("topic_id")
    return None


def get_miniapp_url() -> str:
    env_url = (os.getenv("MINIAPP_URL") or "").strip()
    if env_url:
        return env_url
    render_url = (os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if render_url:
        return render_url + "/app"
    return "https://mybot-hvx4.onrender.com/app"


def register_miniapp(dp, bot, mm):
    global _DP, _BOT, _MM
    _DP, _BOT, _MM = dp, bot, mm
    _ensure_promo_patch(mm)
    return None


def _adm_save_user(mm, uid: int, u: dict) -> bool:
    for fn_name in ("save_user_data", "update_user_data", "set_user_data"):
        fn = getattr(mm, fn_name, None)
        if callable(fn):
            try:
                fn(uid, u)
                return True
            except Exception:
                try:
                    fn(uid, **u)
                    return True
                except Exception:
                    continue
    for fn_name in ("save_memory", "save"):
        fn = getattr(mm, fn_name, None)
        if callable(fn):
            try:
                fn()
                return True
            except Exception:
                continue
    return False


def _adm_sync_tg_user(user: dict, mm):
    if not user or not isinstance(user, dict) or mm is None:
        return
    try:
        uid = int(user.get("id", 0) or 0)
        if not uid:
            return
        u = mm.get_user_data(uid) or {}
        changed = False
        full = (str(user.get("first_name") or "") + " " + str(user.get("last_name") or "")).strip()
        if full and u.get("name") != full:
            u["name"] = full
            changed = True
        uname = str(user.get("username") or "").lstrip("@")
        if uname and u.get("username") != uname:
            u["username"] = uname
            changed = True
        if changed:
            _adm_save_user(mm, uid, u)
    except Exception:
        pass


# ── Promo unified system ──
def _find_promo_store(mm):
    for attr in ("promocodes", "promos", "promo_codes", "PROMOCODES"):
        v = getattr(mm, attr, None)
        if isinstance(v, dict):
            return v, attr, "attr"
    if hasattr(mm, "memory") and isinstance(mm.memory, dict):
        for key in ("promocodes", "promos", "promo_codes"):
            if isinstance(mm.memory.get(key), dict):
                return mm.memory[key], key, "memory"
    for key in ("promocodes", "promos", "promo_codes"):
        try:
            v = mm.get_setting(key, None)
            if isinstance(v, dict):
                return v, key, "setting"
        except Exception:
            pass
    new_store = {}
    try:
        mm.set_setting("promocodes", new_store)
    except Exception:
        pass
    return new_store, "promocodes", "setting"


def _save_promo_store(mm, store, key, where):
    try:
        if where == "memory" and isinstance(getattr(mm, "memory", None), dict):
            mm.memory[key] = store
        elif where == "setting":
            mm.set_setting(key, store)
            mm.set_setting("promocodes", store)
            mm.set_setting("promos", store)
        elif where == "attr":
            setattr(mm, key, store)
            try:
                mm.set_setting(key, store)
                mm.set_setting("promocodes", store)
            except Exception:
                pass
    except Exception:
        pass
    try:
        mm.save_memory()
    except Exception:
        pass


def _promo_used_count(p: dict) -> int:
    ub = p.get("used_by")
    if isinstance(ub, list):
        return len(ub)
    if isinstance(ub, (int, str)) and str(ub).isdigit():
        return int(ub)
    try:
        return int(p.get("used", 0) or 0)
    except Exception:
        return 0


def _redeem_promo(mm, uid: int, raw_code: str):
    code_u = str(raw_code or "").strip().upper()
    if not code_u:
        return False, "Пустой промокод"
    store, key, where = _find_promo_store(mm)
    p = store.get(code_u) if isinstance(store, dict) else None
    if not isinstance(p, dict):
        return False, "Неверный или просроченный промокод"
    if p.get("active") is False:
        return False, "Промокод отключён"
    max_uses = max(1, int(p.get("max_uses") or p.get("uses_left") or p.get("uses") or 1))
    used = _promo_used_count(p)
    if used >= max_uses:
        return False, "Промокод уже использован"

    ptype = str(p.get("type") or "").lower()
    days = int(p.get("days") or (p.get("value") if ptype == "vip" else 0) or 0)
    amount = int(p.get("requests") or p.get("amount") or p.get("bonus") or (p.get("value") if ptype in ("requests", "bonus") else 0) or 0)
    xp_add = int(p.get("xp") or (p.get("value") if ptype == "xp" else 0) or 0)

    msg_parts = []
    u = mm.get_user_data(uid) or {}
    if days > 0:
        if hasattr(mm, "set_premium"):
            try:
                r = mm.set_premium(uid, days)
                if hasattr(r, "__await__"):
                    pass
            except Exception:
                pass
        u = mm.get_user_data(uid) or u
        cur = _safe_ts(u.get("premium_until"))
        base = max(time.time(), cur)
        u["premium_until"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(base + days * 86400))
        msg_parts.append(f"VIP на {days} дн.")
    if amount > 0:
        if hasattr(mm, "add_extra_requests"):
            try:
                r = mm.add_extra_requests(uid, amount)
                if hasattr(r, "__await__"):
                    pass
            except Exception:
                pass
        u = mm.get_user_data(uid) or u
        u["bonus_requests"] = int(u.get("bonus_requests", 0) or 0) + amount
        u["extra_requests"] = int(u.get("extra_requests", 0) or 0) + amount
        msg_parts.append(f"+{amount} запросов")
    if xp_add > 0:
        u["xp"] = int(u.get("xp", 0) or 0) + xp_add
        msg_parts.append(f"+{xp_add} XP")

    _adm_save_user(mm, uid, u)

    p["used"] = used + 1
    if isinstance(p.get("used_by"), list):
        p["used_by"].append(uid)
    else:
        p["used_by"] = [uid]
    p["uses_left"] = max(0, max_uses - (used + 1))
    store[code_u] = p
    _save_promo_store(mm, store, key, where)
    reward_txt = ", ".join(msg_parts) if msg_parts else "активирован"
    return True, f"Промокод {code_u} активирован: {reward_txt}"


def _ensure_promo_patch(mm):
    if mm is None or getattr(mm, "_miniapp_promo_patched", False):
        return
    orig = getattr(mm, "use_promo", None)
    def _patched(uid, code):
        ok, msg = _redeem_promo(mm, uid, code)
        if ok:
            return True, msg
        if callable(orig):
            try:
                res = orig(uid, code)
                if isinstance(res, tuple) and len(res) >= 2:
                    return res
            except Exception:
                pass
        return False, msg
    if callable(orig):
        try:
            mm.use_promo = _patched
            mm._miniapp_promo_patched = True
        except Exception:
            pass


def _adm_system_prompt(uid: int, message: str) -> str:
    prompt = (
        "Ты — Добрый Дон, сверхбыстрый, дерзкий и очень смешной ИИ-собеседник. "
        "Отвечай кратко 2–5 предложений, живо, с юмором, без markdown-заголовков."
    )
    for mod_name in ("__main__", "main"):
        mmod = _sys_v6.modules.get(mod_name)
        if not mmod:
            continue
        try:
            if hasattr(mmod, "build_system_prompt"):
                p = mmod.build_system_prompt(uid, message, None)
                if isinstance(p, str) and p.strip():
                    return p
            if hasattr(mmod, "get_toxic_prompt"):
                p = mmod.get_toxic_prompt(uid)
                if isinstance(p, str) and p.strip():
                    return p
        except Exception:
            continue
    return prompt


async def _generate_response(*args, **kwargs):
    bot_ = kwargs.get("bot")
    uid = kwargs.get("uid")
    message = kwargs.get("message") or ""
    image_b64 = kwargs.get("image_b64")

    if args:
        if len(args) >= 4:
            bot_, uid, message, image_b64 = args[0], args[1], args[2], args[3]
        elif len(args) == 3:
            if isinstance(args[0], int):
                uid, message, image_b64 = args[0], args[1], args[2]
            else:
                bot_, uid, message = args[0], args[1], args[2]
        elif len(args) == 2:
            uid, message = args[0], args[1]
        elif len(args) == 1:
            message = args[0]

    if bot_ is None:
        bot_ = globals().get("_BOT")
    mm_ = globals().get("_MM")
    uid = int(uid or 0)
    message = str(message or "").strip()

    for name in ("chat_response", "generate_response", "get_ai_response", "ai_chat"):
        fn = getattr(bot_, name, None) if bot_ else None
        if callable(fn):
            try:
                r = fn(uid, message, image_b64) if image_b64 else fn(uid, message)
                if hasattr(r, "__await__"):
                    r = await r
                if r:
                    return str(r)
            except Exception as e:
                logger.warning(f"bot.{name} failed: {e}")
    if _chat_callback:
        try:
            r = _chat_callback(uid, message, image_b64)
            if hasattr(r, "__await__"):
                r = await r
            if r:
                return str(r)
        except Exception as e:
            logger.warning(f"chat_callback failed: {e}")

    sys_prompt = _adm_system_prompt(uid, message)

    if image_b64:
        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": [
                {"type": "text", "text": message or "Опиши это изображение подробно."},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
            ]},
        ]
    else:
        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": message or "Привет"},
        ]

    mt = 600
    try:
        from smart import smart_max_tokens as _smt
        _v = _smt(message, vision=bool(image_b64))
        if isinstance(_v, (int, float)) and _v > 0:
            mt = int(_v)
    except Exception:
        try:
            from smart import smart_max_tokens as _smt
            _v = _smt(message)
            if isinstance(_v, (int, float)) and _v > 0:
                mt = int(_v)
        except Exception:
            pass

    answer = ""
    provider = "unknown"

    try:
        import llm_router as _lr_mod
        _router = getattr(_lr_mod, "router", None)
        if _router is not None:
            res = await _router.chat(messages, max_tokens=mt, vision=bool(image_b64))
            if isinstance(res, tuple) and len(res) >= 2:
                answer, provider = str(res[0] or ""), str(res[1] or "llm")
            elif isinstance(res, str):
                answer = res
    except Exception as e:
        logger.exception(f"miniapp llm_router.chat error: {e}")

    if not answer.strip():
        try:
            mmod = _sys_v6.modules.get("__main__") or _sys_v6.modules.get("main")
            oa = getattr(mmod, "openai_client", None) if mmod else None
            cfg = getattr(mmod, "config", None) if mmod else None
            model = getattr(cfg, "OPENAI_MODEL", None) if cfg else None
            if oa is not None:
                resp = await oa.chat.completions.create(
                    model=model or "gemini-2.0-flash",
                    messages=messages,
                    max_tokens=mt,
                )
                txt = (resp.choices[0].message.content or "").strip()
                if txt:
                    answer = txt
                    provider = "openai_fallback"
        except Exception as e:
            logger.exception(f"miniapp openai fallback error: {e}")

    answer = (answer or "").strip() or "🤖 Не смог получить ответ от ИИ, попробуй ещё раз."

    try:
        if mm_:
            if hasattr(mm_, "add_topic_message"):
                mm_.add_topic_message(uid, "user", message or "[фото]")
                mm_.add_topic_message(uid, "assistant", answer)
            if hasattr(mm_, "set_last_response"):
                mm_.set_last_response(uid, message, answer)
            if hasattr(mm_, "maybe_add_xp"):
                try:
                    mm_.maybe_add_xp(uid)
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"miniapp save history err: {e}")

    logger.info(f"miniapp answer via {provider}: {len(answer)} chars")
    return answer


async def _fetch_pollinations_image(prompt: str, width=1024, height=1024, seed=None):
    seed = seed or random.randint(1, 999999999)
    base = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt, safe="")
    url = f"{base}?width={width}&height={height}&nologo=true&seed={seed}"
    timeout = aiohttp.ClientTimeout(total=65)
    async with aiohttp.ClientSession(timeout=timeout) as sess:
        async with sess.get(url, headers={"User-Agent": "Mozilla/5.0"}) as resp:
            if resp.status != 200:
                raise Exception(f"Pollinations HTTP {resp.status}")
            data = await resp.read()
            if not data or len(data) < 500:
                raise Exception("Pollinations empty image")
            return data, url


def _save_img_history(mm, uid: int, prompt: str, url_or_b64: str, provider: str):
    try:
        key = f"img_history_{uid}"
        hist = mm.get_setting(key, []) or []
        if not isinstance(hist, list):
            hist = []
        item = {"url": url_or_b64, "prompt": prompt, "provider": provider, "ts": int(time.time())}
        hist.insert(0, item)
        hist = hist[:20]
        mm.set_setting(key, hist)
        try:
            mm.save_memory()
        except Exception:
            pass
    except Exception:
        pass


def _adm_ok(data=None, **extra):
    payload = {"ok": True}
    if data:
        payload.update(data)
    payload.update(extra)
    return web.json_response(payload, dumps=lambda x: json.dumps(x, ensure_ascii=False))


def _adm_err(msg, code=400):
    return web.json_response(
        {"ok": False, "error": str(msg)}, status=code,
        dumps=lambda x: json.dumps(x, ensure_ascii=False),
    )


def setup_routes(app, bot, mm):
    global _BOT, _MM
    _BOT, _MM = bot, mm
    _ensure_promo_patch(mm)

    def _auth(request, body):
        user = _get_auth_user(request, body, bot)
        if not user or not _is_admin(user):
            return None
        _adm_sync_tg_user(user, mm)
        return user

    def _auth_user(request, body):
        user = _get_auth_user(request, body, bot)
        if not user:
            return None
        _adm_sync_tg_user(user, mm)
        return user

    # ── BOT AVATAR ──
    async def bot_avatar(request):
        now = time.time()
        for fn, mime in (
            ("bot_avatar.jpg", "image/jpeg"),
            ("bot_avatar.jpeg", "image/jpeg"),
            ("bot_avatar.png", "image/png"),
            ("avatar.jpg", "image/jpeg"),
            ("avatar.png", "image/png"),
        ):
            fp = os.path.join(os.getcwd(), fn)
            if os.path.exists(fp):
                try:
                    mt = os.path.getmtime(fp)
                    if _BOT_AVATAR_CACHE["bytes"] is None or mt > _BOT_AVATAR_CACHE["ts"]:
                        data = open(fp, "rb").read()
                        if data:
                            _BOT_AVATAR_CACHE.update({"bytes": data, "ts": mt, "mime": mime})
                    if _BOT_AVATAR_CACHE["bytes"]:
                        return web.Response(body=_BOT_AVATAR_CACHE["bytes"], content_type=_BOT_AVATAR_CACHE["mime"])
                except Exception:
                    pass
        if _BOT_AVATAR_CACHE["bytes"] and now - _BOT_AVATAR_CACHE["ts"] < 3600:
            return web.Response(body=_BOT_AVATAR_CACHE["bytes"], content_type=_BOT_AVATAR_CACHE["mime"])
        try:
            if bot is not None:
                me = await bot.me()
                photos = await bot.get_user_profile_photos(me.id, limit=1)
                if getattr(photos, "total_count", 0) > 0 and photos.photos:
                    file_id = photos.photos[0][-1].file_id
                    f = await bot.get_file(file_id)
                    dl = await bot.download_file(f.file_path)
                    data = dl.read() if hasattr(dl, "read") else bytes(dl)
                    if data:
                        _BOT_AVATAR_CACHE.update({"bytes": data, "ts": now, "mime": "image/jpeg"})
                        return web.Response(body=data, content_type="image/jpeg")
        except Exception as e:
            logger.warning(f"bot_avatar err: {e}")
        return web.Response(status=404, text="no avatar")

    # ── HEARTBEAT / ONLINE ──
    async def api_heartbeat(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        data = _touch_online(mm, int(user["id"]))
        return _adm_ok(online=len(data))

    async def api_online(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        _touch_online(mm, int(user["id"]))
        users = _online_users_info(mm)
        return _adm_ok(online=len(users), users=users)

    # ── PROFILE ──
    async def api_profile(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        return _adm_ok(profile=_build_profile(mm, uid, user), online=len(_online_ids(mm)))

    # ── SETTINGS USER ──
    def _save_user_settings(mm_, uid: int, us: dict):
        for name in ("save_user_settings", "set_user_settings"):
            fn = getattr(mm_, name, None)
            if callable(fn):
                try:
                    fn(uid, us)
                    return True
                except Exception:
                    continue
        return False

    async def api_settings_update(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        us = mm.get_user_settings(uid) or {}
        if not isinstance(us, dict):
            us = {}
        changed = False
        if "key" in body and "value" in body:
            k = str(body.get("key"))
            v = body.get("value")
            if k in ("voice_reply", "vip_mode", "mat"):
                us[k] = bool(v)
                changed = True
            elif k in ("style", "length"):
                us[k] = str(v)
                changed = True
        else:
            for k in ("voice_reply", "vip_mode", "mat"):
                if k in body:
                    us[k] = bool(body.get(k))
                    changed = True
            for k in ("style", "length"):
                if k in body:
                    us[k] = str(body.get(k))
                    changed = True
        if changed:
            _save_user_settings(mm, uid, us)
        return _adm_ok(settings=us)

    async def api_toggle_voice(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        us = mm.get_user_settings(uid) or {}
        us["voice_reply"] = not bool(us.get("voice_reply"))
        _save_user_settings(mm, uid, us)
        return _adm_ok(voice_reply=us["voice_reply"])

    async def api_toggle_vipmode(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        us = mm.get_user_settings(uid) or {}
        us["vip_mode"] = not bool(us.get("vip_mode"))
        _save_user_settings(mm, uid, us)
        return _adm_ok(vip_mode=us["vip_mode"])

    # ── CHAT ──
    async def api_history(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        topics_raw = _get_topics_safe(mm, uid)
        norm = []
        for t in topics_raw:
            if isinstance(t, dict):
                norm.append({
                    "id": t.get("id") or t.get("topic_id") or "",
                    "title": t.get("title") or "Тема",
                    "count": int(t.get("count") or t.get("messages") or 0),
                    "active": bool(t.get("active")),
                })
        active_topic = _get_active_topic_safe(mm, uid, topics_raw)
        msgs = _normalize_topic_messages(mm, uid, active_topic)
        return _adm_ok(messages=msgs, topics=norm, active_topic=active_topic)

    async def api_topics(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        raw = _get_topics_safe(mm, uid)
        out = []
        for t in raw:
            if isinstance(t, dict):
                out.append({
                    "id": t.get("id") or t.get("topic_id") or "",
                    "title": t.get("title") or "Тема",
                    "count": int(t.get("count") or t.get("messages") or 0),
                    "active": bool(t.get("active")),
                })
        return _adm_ok(topics=out)

    async def api_topic_switch(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        tid = body.get("tid")
        for name in ("set_active_topic", "switch_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try:
                    fn(uid, tid)
                    break
                except Exception:
                    pass
        return _adm_ok()

    async def api_topic_new(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        for name in ("create_topic", "new_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try:
                    fn(uid)
                    break
                except Exception:
                    pass
        return _adm_ok()

    async def api_topic_del(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        tid = body.get("tid")
        for name in ("delete_topic", "del_topic"):
            fn = getattr(mm, name, None)
            if callable(fn):
                try:
                    fn(uid, tid)
                    break
                except Exception:
                    pass
        return _adm_ok()

    async def api_chat_stream(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        message = str(body.get("message") or "").strip()
        image_b64 = body.get("image_b64")
        if not message and not image_b64:
            return _adm_err("empty message")
        try:
            if mm.is_banned(uid):
                return _adm_err("banned", 403)
            if mm.is_muted(uid):
                return _adm_err("muted", 403)
        except Exception:
            pass
        if not _can_spend(mm, uid, 1):
            return _adm_err("limit", 429)

        resp = web.StreamResponse()
        resp.headers["Content-Type"] = "text/event-stream"
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["X-Accel-Buffering"] = "no"
        await resp.prepare(request)

        async def send(evt: dict):
            await resp.write(("data: " + json.dumps(evt, ensure_ascii=False) + "\n\n").encode())

        try:
            text = await _generate_response(bot=bot, uid=uid, message=message, image_b64=image_b64)
            text = (text or "").strip() or "…"
            for i in range(0, len(text), 20):
                await send({"type": "chunk", "text": text[i:i+20]})
                await asyncio.sleep(0.015)
            meta = ""
            try:
                left = mm.get_requests_left(uid)
                if isinstance(left, (list, tuple)) and len(left) >= 3:
                    meta = f"осталось: {left[2]} запр."
            except Exception:
                pass
            await send({"type": "done", "meta": meta})
        except Exception as e:
            logger.exception("chat_stream err")
            await send({"type": "error", "error": str(e)})
        finally:
            try:
                await resp.write_eof()
            except Exception:
                pass
        return resp

    # ── GLOBAL CHAT ──
    async def api_global_chat(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        _touch_online(mm, uid)
        action = body.get("action") or "list"
        try:
            data = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
        except Exception:
            data = []
        if not isinstance(data, list):
            data = []
        if action == "list":
            return _adm_ok(messages=[_enrich_global_msg(mm, m) for m in data[-120:]])
        if action == "send":
            try:
                if mm.is_banned(uid) or mm.is_muted(uid):
                    return _adm_err("muted or banned", 403)
            except Exception:
                pass
            text = str(body.get("text") or "").strip()[:500]
            if not text:
                return _adm_err("empty")
            prof = _build_profile(mm, uid, user)
            data.append({
                "uid": uid, "name": prof["name"], "username": prof["username"],
                "text": text, "ts": int(time.time()),
            })
            try:
                mm.set_setting(GLOBAL_CHAT_KEY, data[-300:])
            except Exception:
                pass
            return _adm_ok()
        return _adm_err("unknown action")

    # ── IMAGES ──
    async def api_generate_image(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return _adm_err("empty prompt")
        if not _can_spend(mm, uid, 1):
            return _adm_err("limit", 429)
        t0 = time.time()

        # try native modules
        modules = []
        for mname in ("ai_tools", "photo_edit", "extras"):
            mod = _sys_v6.modules.get(mname)
            if mod:
                modules.append(mod)
        if bot is not None:
            modules.append(bot)
        for mod in modules:
            for fn_name in ("generate_image", "draw", "gen_image", "create_image", "make_image"):
                fn = getattr(mod, fn_name, None)
                if not callable(fn):
                    continue
                try:
                    r = fn(prompt)
                    if hasattr(r, "__await__"):
                        r = await r
                    b64, prov = None, fn_name
                    if isinstance(r, (bytes, bytearray)):
                        b64 = base64.b64encode(bytes(r)).decode()
                    elif isinstance(r, str):
                        if r.startswith("http"):
                            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=45)) as s:
                                async with s.get(r) as resp:
                                    if resp.status == 200:
                                        b64 = base64.b64encode(await resp.read()).decode()
                        else:
                            b64 = r
                    elif isinstance(r, dict):
                        b64 = r.get("image_b64") or r.get("b64") or r.get("image")
                        prov = r.get("provider") or fn_name
                    if b64:
                        _save_img_history(mm, uid, prompt, "data:image/jpeg;base64," + b64, prov)
                        return _adm_ok(image_b64=b64, provider=str(prov), elapsed=time.time()-t0)
                except Exception:
                    continue

        # fallback Pollinations
        try:
            data, url = await _fetch_pollinations_image(prompt)
            b64 = base64.b64encode(data).decode()
            _save_img_history(mm, uid, prompt, url, "pollinations")
            return _adm_ok(image_b64=b64, provider="pollinations", elapsed=time.time()-t0)
        except Exception as e:
            return _adm_err(f"Не удалось сгенерировать картинку: {e}", 500)

    async def api_edit_photo(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        image_b64 = body.get("image_b64")
        instruction = str(body.get("instruction") or "").strip()
        if not image_b64 or not instruction:
            return _adm_err("no image or instruction")
        if not _can_spend(mm, uid, 1):
            return _adm_err("limit", 429)
        t0 = time.time()

        # try native modules
        modules = []
        for mname in ("photo_edit", "ai_tools", "extras"):
            mod = _sys_v6.modules.get(mname)
            if mod:
                modules.append(mod)
        if bot is not None:
            modules.append(bot)
        for mod in modules:
            for fn_name in ("edit_photo", "edit_image", "apply_edit", "img2img", "image_edit"):
                fn = getattr(mod, fn_name, None)
                if not callable(fn):
                    continue
                for call_args in ((image_b64, instruction), (uid, image_b64, instruction)):
                    try:
                        r = fn(*call_args)
                        if hasattr(r, "__await__"):
                            r = await r
                        b64, prov = None, fn_name
                        if isinstance(r, (bytes, bytearray)):
                            b64 = base64.b64encode(bytes(r)).decode()
                        elif isinstance(r, str):
                            b64 = r if not r.startswith("http") else None
                        elif isinstance(r, dict):
                            b64 = r.get("image_b64") or r.get("b64") or r.get("image")
                            prov = r.get("provider") or fn_name
                        if b64:
                            _save_img_history(mm, uid, instruction, "data:image/jpeg;base64," + b64, prov)
                            return _adm_ok(image_b64=b64, provider=str(prov), elapsed=time.time()-t0)
                    except Exception:
                        continue

        # fallback: generate edited via Pollinations
        try:
            prompt2 = f"{instruction}. Photorealistic high quality edit."
            data, url = await _fetch_pollinations_image(prompt2)
            b64 = base64.b64encode(data).decode()
            _save_img_history(mm, uid, instruction, url, "pollinations_edit")
            return _adm_ok(image_b64=b64, provider="pollinations_edit", elapsed=time.time()-t0)
        except Exception as e:
            return _adm_err(f"Не удалось изменить фото: {e}", 500)

    async def api_my_images(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        images = []
        try:
            hist = mm.get_setting(f"img_history_{uid}", []) or []
            if isinstance(hist, list):
                images = hist
        except Exception:
            images = []
        if not images:
            fn = getattr(mm, "list_user_images", None) or getattr(mm, "get_user_images", None)
            if callable(fn):
                try:
                    r = fn(uid, limit=20)
                    if isinstance(r, list):
                        images = r
                except Exception:
                    pass
        return _adm_ok(images=images)

    # ── GAMIFICATION ──
    async def api_spin(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        if hasattr(mm, "spin_wheel"):
            try:
                b = mm.spin_wheel(uid)
                return _adm_ok(bonus=int(b))
            except Exception:
                pass
        key = f"spin_{uid}_{time.strftime('%Y-%m-%d')}"
        try:
            if mm.get_setting(key):
                return _adm_ok(bonus=-1)
        except Exception:
            pass
        bonus = random.choice([1, 2, 3, 5, 10])
        u = mm.get_user_data(uid) or {}
        u["bonus_requests"] = int(u.get("bonus_requests", 0) or 0) + bonus
        _adm_save_user(mm, uid, u)
        try:
            mm.set_setting(key, True)
        except Exception:
            pass
        return _adm_ok(bonus=bonus)

    async def api_promo(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        code = str(body.get("code") or "").strip().upper()
        if not code:
            return _adm_err("empty code")
        ok, msg = _redeem_promo(mm, uid, code)
        if not ok:
            # fallback to native mm.use_promo if not patched or different store
            orig = getattr(mm, "use_promo", None)
            if callable(orig):
                try:
                    res = orig(uid, code)
                    if isinstance(res, tuple) and len(res) >= 2:
                        ok, msg = bool(res[0]), str(res[1])
                except Exception:
                    pass
        if ok:
            return _adm_ok(message=msg)
        return _adm_err(msg or "Неверный промокод")

    async def api_shop_buy(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        uid = int(user["id"])
        item = body.get("item")
        u = mm.get_user_data(uid) or {}
        if item == "vip":
            days = int(body.get("days", 1))
            if hasattr(mm, "set_premium"):
                try:
                    mm.set_premium(uid, days)
                except Exception:
                    pass
            u = mm.get_user_data(uid) or u
            cur = _safe_ts(u.get("premium_until"))
            base = max(time.time(), cur)
            u["premium_until"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(base + days * 86400))
            _adm_save_user(mm, uid, u)
            return _adm_ok(message=f"VIP на {days} дн. активирован 👑")
        if item == "requests":
            amount = int(body.get("amount", 0))
            if hasattr(mm, "add_extra_requests"):
                try:
                    mm.add_extra_requests(uid, amount)
                except Exception:
                    pass
            u = mm.get_user_data(uid) or u
            u["bonus_requests"] = int(u.get("bonus_requests", 0) or 0) + amount
            _adm_save_user(mm, uid, u)
            return _adm_ok(message=f"+{amount} запросов")
        return _adm_err("unknown item")

    # ── MODERATION / USER VIEW ──
    async def _do_user_action(actor_id: int, target: int, action: str, value=0, text="", notify=True):
        if not target:
            return False, "no uid"
        u = mm.get_user_data(target) or {}

        if action == "vip":
            days = int(value or 1)
            if hasattr(mm, "set_premium"):
                try:
                    mm.set_premium(target, days)
                except Exception:
                    pass
            u = mm.get_user_data(target) or u
            cur = _safe_ts(u.get("premium_until"))
            base = max(time.time(), cur)
            u["premium_until"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(base + days * 86400))
            _adm_save_user(mm, target, u)
            if notify:
                try:
                    await bot.send_message(target, f"💎 <b>VIP активирован!</b>\n<blockquote>VIP на <b>{days} дней</b>.</blockquote>", parse_mode="HTML")
                except Exception:
                    pass
            return True, f"VIP на {days} дн."

        if action == "unvip":
            u["premium_until"] = ""
            _adm_save_user(mm, target, u)
            return True, "VIP снят"

        if action == "requests":
            amount = int(value or 50)
            if hasattr(mm, "add_extra_requests"):
                try:
                    mm.add_extra_requests(target, amount)
                except Exception:
                    pass
            u = mm.get_user_data(target) or u
            u["bonus_requests"] = int(u.get("bonus_requests", 0) or 0) + amount
            _adm_save_user(mm, target, u)
            if notify:
                try:
                    await bot.send_message(target, f"⚡ <b>Запросы начислены!</b>\n<blockquote>+<b>{amount}</b> запросов.</blockquote>", parse_mode="HTML")
                except Exception:
                    pass
            return True, f"+{amount} запросов"

        if action == "xp":
            u["xp"] = int(u.get("xp", 0) or 0) + int(value or 100)
            _adm_save_user(mm, target, u)
            return True, f"+{value} XP"

        if action == "reset_limit":
            u["daily_requests"] = 0
            _adm_save_user(mm, target, u)
            return True, "Лимит сброшен"

        if action == "ban":
            u["banned"] = True
            _adm_save_user(mm, target, u)
            return True, "Забанен"

        if action == "unban":
            u["banned"] = False
            _adm_save_user(mm, target, u)
            return True, "Разбанен"

        if action == "mute":
            mins = int(value or 60)
            u["muted_until"] = (_dt_v6.now() + _td_v6(minutes=mins)).strftime("%Y-%m-%d %H:%M:%S")
            _adm_save_user(mm, target, u)
            return True, "Замучен"

        if action == "unmute":
            u["muted_until"] = ""
            _adm_save_user(mm, target, u)
            return True, "Размучен"

        if action == "warn":
            u["warns"] = int(u.get("warns", 0) or 0) + int(value or 1)
            _adm_save_user(mm, target, u)
            return True, "Варн выдан"

        if action == "clear_warns":
            u["warns"] = 0
            _adm_save_user(mm, target, u)
            return True, "Варны сняты"

        if action == "reset_streak":
            u["streak"] = 0
            _adm_save_user(mm, target, u)
            return True, "Стрик сброшен"

        if action == "clear_topic":
            try:
                if hasattr(mm, "clear_active_topic"):
                    mm.clear_active_topic(target)
            except Exception:
                pass
            return True, "Тема очищена"

        if action == "mod_on":
            mods = []
            try:
                if hasattr(mm, "list_moderators"):
                    mods = list(mm.list_moderators() or [])
                else:
                    mods = list(mm.get_setting("moderators", []) or [])
            except Exception:
                mods = []
            if target not in mods:
                mods.append(target)
            if hasattr(mm, "moderators"):
                try:
                    mm.moderators.add(target) if isinstance(mm.moderators, set) else mm.moderators.append(target)
                except Exception:
                    pass
            try:
                mm.set_setting("moderators", mods)
                mm.save_memory()
            except Exception:
                pass
            return True, "Модератор добавлен"

        if action == "mod_off":
            mods = []
            try:
                if hasattr(mm, "list_moderators"):
                    mods = [x for x in (mm.list_moderators() or []) if int(x) != target]
                else:
                    mods = [x for x in (mm.get_setting("moderators", []) or []) if int(x) != target]
            except Exception:
                mods = []
            if hasattr(mm, "moderators"):
                try:
                    if isinstance(mm.moderators, set):
                        mm.moderators.discard(target)
                    else:
                        mm.moderators[:] = [x for x in mm.moderators if int(x) != target]
                except Exception:
                    pass
            try:
                mm.set_setting("moderators", mods)
                mm.save_memory()
            except Exception:
                pass
            return True, "Модератор снят"

        if action == "send_msg":
            msg_t = str(text or "").strip()
            if not msg_t:
                return False, "пустой текст"
            try:
                await bot.send_message(target, msg_t)
                return True, "Сообщение отправлено"
            except Exception as e:
                return False, str(e)

        return False, "unknown action"

    async def api_mod_action(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        actor = int(user["id"])
        if not _is_moderator(mm, actor):
            return _adm_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        action = str(body.get("action") or "")
        value = body.get("value", 0)
        text = body.get("text", "")
        ok, msg = await _do_user_action(actor, target, action, value, text)
        if ok:
            return _adm_ok(message=msg)
        return _adm_err(msg)

    async def api_user_view(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        actor = int(user["id"])
        target = int(body.get("uid") or 0)
        if not target:
            return _adm_err("no uid")
        prof = _build_profile(mm, target, None)
        topics_raw = _get_topics_safe(mm, target)
        norm = []
        for t in topics_raw:
            if isinstance(t, dict):
                norm.append({
                    "id": t.get("id") or t.get("topic_id") or "",
                    "title": t.get("title") or "Тема",
                    "count": int(t.get("count") or t.get("messages") or 0),
                })
        can_edit = _is_moderator(mm, actor) or actor == target
        return _adm_ok(profile=prof, topics=norm, can_edit=can_edit)

    async def api_user_topic_messages(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth_user(request, body)
        if not user:
            return _adm_err("unauthorized", 401)
        actor = int(user["id"])
        target = int(body.get("uid") or 0)
        tid = body.get("tid")
        if not (actor == target or _is_moderator(mm, actor)):
            return _adm_err("forbidden", 403)
        msgs = _normalize_topic_messages(mm, target, tid)
        return _adm_ok(messages=msgs)

    # ── ADMIN ROUTES ──
    def _lr_snapshot():
        try:
            import llm_router as _lr_mod
            r = getattr(_lr_mod, "router", None)
            if r and hasattr(r, "get_stats_snapshot"):
                return r.get_stats_snapshot()
        except Exception as e:
            logger.warning(f"_lr_snapshot err: {e}")
        return {"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}}

    def _providers_enriched():
        snap = _lr_snapshot()
        pers = {}
        try:
            from smart import get_metrics
            pers = get_metrics(mm) or {}
        except Exception:
            pers = {}
        out = []
        for p in snap.get("providers", []) or []:
            name = p.get("name")
            avg_ms = int(p.get("avg_ms", 0) or 0)
            if not avg_ms:
                pv = pers.get(name)
                if isinstance(pv, (list, tuple)) and len(pv) >= 2:
                    avg_ms = int(pv[1] or 0)
                elif isinstance(pv, dict):
                    avg_ms = int(pv.get("avg_ms", 0) or 0)
            models = []
            for m in p.get("models", []) or []:
                models.append({
                    "model": m.get("model") or "?",
                    "cooldown_sec": int(m.get("cooldown_sec", 0) or 0),
                    "available": bool(m.get("available", True)),
                    "total": int(m.get("total", 0) or 0),
                    "ok": int(m.get("ok", 0) or 0),
                    "err": int(m.get("err", 0) or 0),
                    "avg_ms": int(m.get("avg_ms", 0) or 0),
                    "last_err": str(m.get("last_err") or ""),
                })
            out.append({
                "name": name,
                "cooldown_sec": int(p.get("cooldown_sec", 0) or 0),
                "available": bool(p.get("available", True)),
                "fail_count": int(p.get("fail_count", 0) or 0),
                "total": int(p.get("total", 0) or 0),
                "ok": int(p.get("ok", 0) or 0),
                "err": int(p.get("err", 0) or 0),
                "avg_ms": avg_ms,
                "day_calls": int(p.get("day_calls", 0) or 0),
                "last_err": str(p.get("last_err") or ""),
                "tokens_in": int(p.get("tokens_in", 0) or 0),
                "tokens_out": int(p.get("tokens_out", 0) or 0),
                "models": models,
            })
        return out, snap

    async def full_overview(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        today = time.strftime("%Y-%m-%d")
        items = list(mm.memory.items()) if hasattr(mm, "memory") and isinstance(mm.memory, dict) else []
        total_users = len(items)
        vip = active_today = requests_today = total_refs = banned = muted = total_xp = 0
        top_ref, top_today, top_xp = [], [], []
        for uid, u in items:
            if not isinstance(u, dict):
                continue
            try:
                uid_i = int(uid)
            except Exception:
                uid_i = 0
            is_vip = _is_premium_data(mm, uid_i, u)
            if is_vip:
                vip += 1
            if u.get("banned"):
                banned += 1
            if _is_muted_data(mm, uid_i, u):
                muted += 1
            refs = int(u.get("referrals", 0) or 0)
            total_refs += refs
            dr = int(u.get("daily_requests", 0) or 0)
            is_active_today = (u.get("last_request_date") == today)
            if is_active_today:
                active_today += 1
                requests_today += dr
            xp = int(u.get("xp", 0) or 0)
            total_xp += xp
            uname = str(u.get("username") or "").lstrip("@")
            name = u.get("name") or (("@" + uname) if uname else f"ID {uid_i}")
            if refs > 0:
                top_ref.append({"uid": uid_i, "name": name, "refs": refs})
            if is_active_today and dr > 0:
                top_today.append({"uid": uid_i, "name": name, "xp": dr})
            top_xp.append({"uid": uid_i, "name": name, "xp": xp})
        top_ref.sort(key=lambda x: -x["refs"])
        top_today.sort(key=lambda x: -x["xp"])
        top_xp.sort(key=lambda x: -x["xp"])

        try:
            mods = mm.list_moderators() if hasattr(mm, "list_moderators") else (mm.get_setting("moderators", []) or [])
        except Exception:
            mods = []
        try:
            gc = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            gc_count = len(gc) if isinstance(gc, list) else 0
        except Exception:
            gc_count = 0

        provs, snap = _providers_enriched()
        tt = snap.get("totals") or {}
        tin = int(tt.get("tokens_in", 0) or 0)
        tout = int(tt.get("tokens_out", 0) or 0)
        if not (tin or tout):
            tin = sum(p["tokens_in"] for p in provs)
            tout = sum(p["tokens_out"] for p in provs)
        cost_usd = (tin / 1e6) * 0.10 + (tout / 1e6) * 0.40
        cost_txt = f"${cost_usd:.4f}" if cost_usd >= 0.0001 else "$0.0000 (free tier)"

        fastest = most_used = reliable = "—"
        if provs:
            cand_fast = [p for p in provs if p["avg_ms"] > 0]
            if cand_fast:
                f0 = min(cand_fast, key=lambda x: x["avg_ms"])
                fastest = f"{f0['name']} ({f0['avg_ms']/1000:.2f}с)"
            m0 = max(provs, key=lambda x: x["total"])
            if m0["total"] > 0:
                most_used = f"{m0['name']} ({m0['total']} запр.)"
            r0 = max(provs, key=lambda x: ((x["ok"]/x["total"]) if x["total"]>0 else 0, x["ok"]))
            if r0["total"] > 0:
                reliable = f"{r0['name']} ({int(r0['ok']/r0['total']*100)}%)"

        groq_reset_str = ""
        try:
            now_utc = _dt_v6.now(_tz_v6.utc)
            nxt = (now_utc + _td_v6(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            sec = int((nxt - now_utc).total_seconds())
            groq_reset_str = f"{sec//3600}ч {(sec%3600)//60}м"
        except Exception:
            pass

        uptime_str = "—"
        model_name = "—"
        try:
            mmod = _sys_v6.modules.get("__main__") or _sys_v6.modules.get("main")
            if mmod:
                st = getattr(mmod, "START_TIME", None)
                if st:
                    up = int(time.time() - float(st))
                    uptime_str = f"{up//3600}ч {(up%3600)//60}м"
                cfg = getattr(mmod, "config", None)
                if cfg and getattr(cfg, "OPENAI_MODEL", None):
                    model_name = str(cfg.OPENAI_MODEL)
        except Exception:
            pass

        try:
            default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            default_limit = 10

        return _adm_ok(
            stats={
                "total_users": total_users,
                "active_today": active_today,
                "requests_today": requests_today,
                "vip": vip,
                "total_referrals": total_refs,
                "moderators": len(mods) if isinstance(mods, (list, tuple, set)) else 0,
                "banned": banned,
                "muted": muted,
                "online": len(_online_ids(mm)),
                "global_msgs": gc_count,
                "total_xp": total_xp,
                "tokens_in": tin,
                "tokens_out": tout,
                "tokens_total": tin + tout,
                "cost_usd": cost_txt,
                "uptime_str": uptime_str,
                "model_name": model_name,
                "default_limit": default_limit,
            },
            providers=provs,
            ranking={"fastest": fastest, "most_used": most_used, "reliable": reliable},
            top_ref=top_ref[:10],
            top_today=top_today[:10],
            top_xp=top_xp[:10],
            groq_reset_str=groq_reset_str,
        )

    async def users_list(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        q = str(body.get("q") or "").strip().lower()
        flt = str(body.get("filter") or "all").lower()
        limit = int(body.get("limit") or 200)
        today = time.strftime("%Y-%m-%d")
        items = list(mm.memory.items()) if hasattr(mm, "memory") and isinstance(mm.memory, dict) else []
        out = []
        for uid, u in items:
            if not isinstance(u, dict):
                continue
            try:
                uid_i = int(uid)
            except Exception:
                continue
            name = u.get("name") or ""
            uname = str(u.get("username") or "").lstrip("@")
            if q and (q not in str(uid_i) and q not in name.lower() and q not in uname.lower()):
                continue
            is_vip = _is_premium_data(mm, uid_i, u)
            is_muted = _is_muted_data(mm, uid_i, u)
            is_banned = bool(u.get("banned"))
            is_active = (u.get("last_request_date") == today)
            if flt == "vip" and not is_vip:
                continue
            if flt == "active" and not is_active:
                continue
            if flt == "banned" and not is_banned:
                continue
            if flt == "muted" and not is_muted:
                continue
            xp = int(u.get("xp", 0) or 0)
            level, _p, _s, _n, _pct = get_level_progress(xp)
            out.append({
                "uid": uid_i,
                "name": name or (("@" + uname) if uname else f"ID {uid_i}"),
                "username": uname,
                "xp": xp,
                "level": level,
                "rank": get_rank(level),
                "vip": is_vip,
                "banned": is_banned,
                "muted": is_muted,
                "warns": int(u.get("warns", 0) or 0),
                "daily_requests": int(u.get("daily_requests", 0) or 0),
                "referrals": int(u.get("referrals", 0) or 0),
                "streak": int(u.get("streak", 0) or 0),
                "last_date": u.get("last_request_date") or "—",
                "premium_until": str(u.get("premium_until") or ""),
                "is_mod": _is_moderator(mm, uid_i) and uid_i != ADMIN_ID,
            })
        out.sort(key=lambda x: (not x["vip"], not x["is_mod"], -x["xp"], x["uid"]))
        return _adm_ok(users=out[:limit], total=len(out))

    async def user_action(request):
        body = await request.json() if request.can_read_body else {}
        user = _auth(request, body)
        if not user:
            return _adm_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        action = str(body.get("action") or "")
        value = body.get("value", 0)
        text = body.get("text", "")
        ok, msg = await _do_user_action(int(user["id"]), target, action, value, text)
        if ok:
            return _adm_ok(message=msg)
        return _adm_err(msg)

    async def promos_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        action = str(body.get("action") or "list")
        store, key, where = _find_promo_store(mm)

        if action == "list":
            out = []
            for k, v in (store or {}).items():
                if not isinstance(v, dict):
                    v = {"value": v}
                used = _promo_used_count(v)
                ptype = v.get("type") or ("vip" if v.get("days") else ("requests" if v.get("amount") or v.get("requests") else "xp"))
                val = v.get("value") or v.get("days") or v.get("amount") or v.get("requests") or v.get("xp") or 0
                out.append({
                    "code": k, "type": ptype, "value": val,
                    "used": used,
                    "max_uses": int(v.get("max_uses") or v.get("uses_left") or v.get("uses") or 1),
                })
            out.sort(key=lambda x: x["code"])
            return _adm_ok(promos=out)

        if action == "create":
            code_ = str(body.get("code") or "").strip().upper()
            if not code_:
                code_ = "DON-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=6))
            ptype = str(body.get("type") or "vip").lower()
            val = int(body.get("value") or 1)
            max_uses = max(1, int(body.get("max_uses") or 1))
            pdata = {
                "code": code_, "type": ptype, "value": val,
                "days": val if ptype == "vip" else 0,
                "amount": val if ptype != "vip" else 0,
                "requests": val if ptype == "requests" else 0,
                "xp": val if ptype == "xp" else 0,
                "max_uses": max_uses, "uses_left": max_uses,
                "uses": 0, "used": 0, "used_by": [], "created": int(time.time()),
                "active": True,
            }
            store[code_] = pdata
            if hasattr(mm, "promocodes") and isinstance(mm.promocodes, dict):
                mm.promocodes[code_] = pdata
            if hasattr(mm, "promos") and isinstance(mm.promos, dict):
                mm.promos[code_] = pdata
            _save_promo_store(mm, store, key, where)
            return _adm_ok(code=code_)

        if action == "delete":
            code_ = str(body.get("code") or "").strip().upper()
            store.pop(code_, None)
            if hasattr(mm, "promocodes") and isinstance(mm.promocodes, dict):
                mm.promocodes.pop(code_, None)
            if hasattr(mm, "promos") and isinstance(mm.promos, dict):
                mm.promos.pop(code_, None)
            _save_promo_store(mm, store, key, where)
            return _adm_ok()

        return _adm_err("unknown action")

    async def broadcast_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        text = str(body.get("text") or "").strip()
        if not text:
            return _adm_err("empty text")
        only_active = bool(body.get("only_active"))
        today = time.strftime("%Y-%m-%d")
        items = list(mm.memory.items()) if hasattr(mm, "memory") and isinstance(mm.memory, dict) else []
        sent = 0
        failed = 0
        for uid, u in items:
            if not isinstance(u, dict):
                continue
            if u.get("banned"):
                continue
            if only_active and u.get("last_request_date") != today:
                continue
            try:
                await bot.send_message(int(uid), text, parse_mode="HTML")
                sent += 1
            except Exception:
                failed += 1
            try:
                await asyncio.sleep(0.05)
            except Exception:
                pass
        return _adm_ok(sent=sent, failed=failed, total=sent + failed)

    async def post_channel(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        target = str(body.get("chat_id") or "").strip()
        if not target:
            try:
                target = str(mm.get_setting("channel_id") or mm.get_setting("CHANNEL_ID") or "").strip()
            except Exception:
                target = ""
        if not target:
            target = (os.getenv("CHANNEL_ID") or os.getenv("TELEGRAM_CHANNEL_ID") or "").strip()
        if not target:
            return _adm_err("Не задан ID канала. Укажи @channel или -100... в поле или в Настройках.")
        if target and not target.startswith("@") and not target.startswith("-") and not target.isdigit():
            return _adm_err("Некорректный ID канала. Нужно @username или -100...")
        url = get_miniapp_url()
        msg_text = (
            "📱 <b>Добрый Дон · Mini App</b>\n"
            "<blockquote>Чат с ИИ, глобальный чат, картинки, фото-редактор, профиль с промокодами и темы — всё в одном окне.</blockquote>"
        )
        try:
            kb = None
            if InlineKeyboardMarkup and InlineKeyboardButton:
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="🚀 Открыть Mini App", url=url)]
                ])
            if kb:
                await bot.send_message(target, msg_text, reply_markup=kb, parse_mode="HTML")
            else:
                await bot.send_message(target, msg_text + f"\n\n{url}", parse_mode="HTML")
            return _adm_ok(message=f"Пост отправлен в {target}")
        except Exception as e:
            return _adm_err(f"Ошибка отправки: {e}")

    async def cleanup_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        removed = 0
        if hasattr(mm, "memory") and isinstance(mm.memory, dict):
            for uid in list(mm.memory.keys()):
                if int(uid) == ADMIN_ID:
                    continue
                d = mm.memory.get(uid, {})
                if (
                    d.get("xp", 0) == 0
                    and d.get("daily_requests", 0) == 0
                    and d.get("referrals", 0) == 0
                    and not d.get("premium_until")
                    and d.get("extra_requests", 0) == 0
                    and not d.get("referred_by")
                ):
                    del mm.memory[uid]
                    removed += 1
            try:
                mm.save_memory()
            except Exception:
                pass
        left = len(mm.memory) if hasattr(mm, "memory") and isinstance(mm.memory, dict) else 0
        return _adm_ok(removed=removed, left=left)

    async def providers_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        action = str(body.get("action") or "list")

        if action in ("reset_provider", "reset_model"):
            name = str(body.get("name") or "")
            try:
                import llm_router as _lr_mod
                r = getattr(_lr_mod, "router", None)
                if r:
                    if action == "reset_provider":
                        if hasattr(r, "cooldown_until") and isinstance(r.cooldown_until, dict):
                            r.cooldown_until[name] = 0.0
                        if hasattr(r, "fail_count") and isinstance(r.fail_count, dict):
                            r.fail_count[name] = 0
                        if hasattr(r, "model_cooldown") and isinstance(r.model_cooldown, dict):
                            for k in list(r.model_cooldown.keys()):
                                if str(k).startswith(f"{name}:") or k == name:
                                    r.model_cooldown[k] = 0.0
                        if hasattr(r, "groq_key_cooldown") and name == "groq":
                            for k in list(r.groq_key_cooldown.keys()):
                                r.groq_key_cooldown[k] = 0.0
                    else:
                        model = str(body.get("model") or "")
                        if hasattr(r, "model_cooldown") and isinstance(r.model_cooldown, dict):
                            r.model_cooldown[f"{name}:{model}"] = 0.0
                            r.model_cooldown[model] = 0.0
            except Exception as e:
                logger.warning(f"reset cooldown err: {e}")
            return _adm_ok(reset=True)

        if action == "set_model":
            model = str(body.get("model") or "").strip()
            try:
                mm.set_setting("model_override", model)
            except Exception:
                pass
            try:
                import llm_router as _lr_mod
                r = getattr(_lr_mod, "router", None)
                if r and hasattr(r, "models") and model:
                    ml = model.lower()
                    if "gemini" in ml:
                        r.models["gemini"] = [model]
                    elif "gpt-oss" in ml or "llama" in ml or "groq" in ml:
                        r.models["groq"] = [model]
                    elif "pollination" in ml or "openai" in ml:
                        r.models["pollinations"] = [model]
            except Exception:
                pass
            try:
                mm.save_memory()
            except Exception:
                pass
            return _adm_ok(model=model)

        if action == "test_llm":
            prompt = str(body.get("prompt") or "").strip() or "Привет"
            t0 = time.time()
            try:
                import llm_router as _lr_mod
                r = getattr(_lr_mod, "router", None)
                if not r:
                    return _adm_err("llm_router not found")
                text, prov = await r.chat([{"role": "user", "content": prompt}], max_tokens=200)
                ms = int((time.time() - t0) * 1000)
                return _adm_ok(text=str(text or ""), provider=str(prov or "?"), ms=ms)
            except Exception as e:
                return _adm_err(str(e))

        provs, _snap = _providers_enriched()
        try:
            ov = mm.get_setting("model_override", "") or ""
        except Exception:
            ov = ""
        return _adm_ok(providers=provs, model_override=ov)

    async def logs_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        text = ""
        try:
            for fp in ("bot.log", os.path.join(os.getcwd(), "bot.log")):
                if os.path.exists(fp):
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                        lines = f.readlines()[-100:]
                    text = "".join(lines).strip()
                    break
        except Exception as e:
            text = f"Ошибка чтения логов: {e}"
        if not text:
            text = "Лог пока пуст."
        return _adm_ok(text=text)

    async def user_topics_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        uid = int(body.get("uid") or 0)
        if not uid:
            return _adm_err("no uid")
        topics = _get_topics_safe(mm, uid)
        norm = []
        for t in topics:
            if isinstance(t, dict):
                norm.append({
                    "id": t.get("id") or t.get("topic_id") or "",
                    "title": t.get("title") or "Тема",
                    "count": int(t.get("count") or t.get("messages") or 0),
                })
        return _adm_ok(topics=norm)

    async def topic_messages_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        uid = int(body.get("uid") or 0)
        tid = body.get("tid")
        if not uid or not tid:
            return _adm_err("no uid/tid")
        msgs = []
        for fn_name in ("admin_get_topic_messages", "get_topic_messages"):
            fn = getattr(mm, fn_name, None)
            if callable(fn):
                try:
                    try:
                        r = fn(uid, tid, limit=60)
                    except TypeError:
                        r = fn(uid, tid)
                    if isinstance(r, list):
                        msgs = r
                        break
                except Exception:
                    continue
        out = []
        for m in msgs:
            if not isinstance(m, dict):
                continue
            if m.get("role") == "system":
                continue
            out.append({
                "role": m.get("role") or "assistant",
                "content": str(m.get("content") or ""),
                "admin": bool(m.get("admin") or m.get("by_admin")),
            })
        return _adm_ok(messages=out)

    async def topic_reply_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        uid = int(body.get("uid") or 0)
        tid = body.get("tid")
        text = str(body.get("text") or "").strip()
        if not uid or not tid or not text:
            return _adm_err("no uid/tid/text")
        ok = False
        if hasattr(mm, "admin_add_message"):
            try:
                r = mm.admin_add_message(uid, tid, "assistant", text, by_admin=True)
                ok = bool(r)
            except Exception:
                ok = False
        if not ok and hasattr(mm, "add_topic_message"):
            try:
                mm.add_topic_message(uid, "assistant", text)
                ok = True
            except Exception:
                ok = False
        try:
            if hasattr(mm, "set_active_topic"):
                mm.set_active_topic(uid, tid)
        except Exception:
            pass
        try:
            await bot.send_message(
                uid,
                f"👑 <b>Создатель ответил в теме:</b>\n<blockquote>{text[:1500]}</blockquote>",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return _adm_ok(message="Ответ отправлен пользователю")

    async def settings_api(request):
        body = await request.json() if request.can_read_body else {}
        if not _auth(request, body):
            return _adm_err("forbidden", 403)
        action = str(body.get("action") or "get")

        def _get_mods():
            try:
                if hasattr(mm, "list_moderators"):
                    r = mm.list_moderators()
                    if isinstance(r, list):
                        return [int(x) for x in r]
                r = mm.get_setting("moderators", []) or []
                if isinstance(r, list):
                    return [int(x) for x in r]
            except Exception:
                pass
            return []

        def _save_mods(mods):
            mods = list(dict.fromkeys([int(x) for x in mods]))
            if hasattr(mm, "moderators") and isinstance(mm.moderators, (list, set)):
                if isinstance(mm.moderators, set):
                    mm.moderators.clear()
                    mm.moderators.update(mods)
                else:
                    mm.moderators[:] = mods
            try:
                mm.set_setting("moderators", mods)
                mm.save_memory()
            except Exception:
                pass

        if action == "save_limits":
            try:
                if "default_limit" in body:
                    mm.set_setting("default_limit", int(body.get("default_limit") or 10))
                if "partner_percent" in body:
                    econ = {}
                    try:
                        econ = mm.get_economy() or {}
                    except Exception:
                        econ = {}
                    if not isinstance(econ, dict):
                        econ = {}
                    econ["partner_percent"] = int(body.get("partner_percent") or 0)
                    if hasattr(mm, "save_economy"):
                        try:
                            mm.save_economy(econ)
                        except Exception:
                            pass
                    mm.set_setting("economy", econ)
                mm.save_memory()
                return _adm_ok(message="Сохранено")
            except Exception as e:
                return _adm_err(str(e))

        if action == "add_mod":
            uid = int(body.get("uid") or 0)
            if not uid:
                return _adm_err("no uid")
            mods = _get_mods()
            if uid not in mods:
                mods.append(uid)
            _save_mods(mods)
            return _adm_ok(moderators=mods)

        if action == "remove_mod":
            uid = int(body.get("uid") or 0)
            mods = [x for x in _get_mods() if x != uid]
            _save_mods(mods)
            return _adm_ok(moderators=mods)

        if action == "save_banner":
            text = str(body.get("text") or "").strip()
            url = str(body.get("url") or "").strip()
            try:
                mm.set_setting("banner", {"text": text, "url": url})
                mm.save_memory()
                return _adm_ok(message="Баннер сохранён")
            except Exception as e:
                return _adm_err(str(e))

        if action == "save_channel":
            cid = str(body.get("channel_id") or "").strip()
            try:
                mm.set_setting("channel_id", cid)
                mm.set_setting("CHANNEL_ID", cid)
                mm.save_memory()
                return _adm_ok(message="Канал сохранён")
            except Exception as e:
                return _adm_err(str(e))

        try:
            dl = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            dl = 10
        try:
            econ = mm.get_economy() or {}
        except Exception:
            econ = {}
        if not isinstance(econ, dict):
            econ = {}
        try:
            banner = mm.get_banner() if hasattr(mm, "get_banner") else (mm.get_setting("banner", {}) or {})
        except Exception:
            banner = {}
        if not isinstance(banner, dict):
            banner = {}
        try:
            cid = mm.get_setting("channel_id") or mm.get_setting("CHANNEL_ID") or os.getenv("CHANNEL_ID") or ""
        except Exception:
            cid = os.getenv("CHANNEL_ID") or ""
        bot_username = ""
        try:
            if bot is not None:
                me = await bot.me()
                bot_username = me.username or ""
        except Exception:
            pass
        return _adm_ok(
            default_limit=dl,
            partner_percent=int(econ.get("partner_percent", 0) or 0),
            moderators=_get_mods(),
            banner=banner,
            channel_id=str(cid or ""),
            webapp_url=get_miniapp_url(),
            admin_id=ADMIN_ID,
            bot_username=bot_username,
        )

    # ── REGISTER ALL ROUTES ──
    app.router.add_get("/api/miniapp/bot_avatar", bot_avatar)
    app.router.add_post("/api/miniapp/heartbeat", api_heartbeat)
    app.router.add_post("/api/miniapp/online", api_online)
    app.router.add_post("/api/miniapp/profile", api_profile)
    app.router.add_post("/api/miniapp/settings_update", api_settings_update)
    app.router.add_post("/api/miniapp/toggle_voice", api_toggle_voice)
    app.router.add_post("/api/miniapp/toggle_vipmode", api_toggle_vipmode)
    app.router.add_post("/api/miniapp/history", api_history)
    app.router.add_post("/api/miniapp/topics", api_topics)
    app.router.add_post("/api/miniapp/topic_switch", api_topic_switch)
    app.router.add_post("/api/miniapp/topic_new", api_topic_new)
    app.router.add_post("/api/miniapp/topic_del", api_topic_del)
    app.router.add_post("/api/miniapp/chat_stream", api_chat_stream)
    app.router.add_post("/api/miniapp/global_chat", api_global_chat)
    app.router.add_post("/api/miniapp/generate_image", api_generate_image)
    app.router.add_post("/api/miniapp/edit_photo", api_edit_photo)
    app.router.add_post("/api/miniapp/my_images", api_my_images)
    app.router.add_post("/api/miniapp/spin", api_spin)
    app.router.add_post("/api/miniapp/promo", api_promo)
    app.router.add_post("/api/miniapp/shop_buy", api_shop_buy)
    app.router.add_post("/api/miniapp/mod_action", api_mod_action)
    app.router.add_post("/api/miniapp/user_view", api_user_view)
    app.router.add_post("/api/miniapp/user_topic_messages", api_user_topic_messages)

    app.router.add_post("/api/miniapp/admin/full_overview", full_overview)
    app.router.add_post("/api/miniapp/admin/panel_overview", full_overview)
    app.router.add_post("/api/miniapp/admin/users_list", users_list)
    app.router.add_post("/api/miniapp/admin/panel_users", users_list)
    app.router.add_post("/api/miniapp/admin/user_action", user_action)
    app.router.add_post("/api/miniapp/admin/panel_user_action", user_action)
    app.router.add_post("/api/miniapp/admin/promos", promos_api)
    app.router.add_post("/api/miniapp/admin/panel_promos", promos_api)
    app.router.add_post("/api/miniapp/admin/broadcast", broadcast_api)
    app.router.add_post("/api/miniapp/admin/panel_broadcast", broadcast_api)
    app.router.add_post("/api/miniapp/admin/post_channel", post_channel)
    app.router.add_post("/api/miniapp/admin/cleanup", cleanup_api)
    app.router.add_post("/api/miniapp/admin/providers", providers_api)
    app.router.add_post("/api/miniapp/admin/panel_providers", providers_api)
    app.router.add_post("/api/miniapp/admin/logs", logs_api)
    app.router.add_post("/api/miniapp/admin/user_topics", user_topics_api)
    app.router.add_post("/api/miniapp/admin/topic_messages", topic_messages_api)
    app.router.add_post("/api/miniapp/admin/topic_reply", topic_reply_api)
    app.router.add_post("/api/miniapp/admin/settings", settings_api)
    app.router.add_post("/api/miniapp/admin/panel_settings", settings_api)


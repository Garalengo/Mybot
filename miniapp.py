"""Miniapp module for Добрый Дон bot (aiohttp + aiogram)."""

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
    level, *_rest, pct, _next = (*get_level_progress(xp),)[:1], None, None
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


# ────────────────────────── HTML PAGE ──────────────────────────
# Полный HTML — ниже, тот же, что был, с двумя правками в JS:
#   (1) startMiniApp теперь шлёт heartbeat и обновляет #online-count
#   (2) loadProfile тоже ставит #online-count из r.online
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="/telegram-web-app.js"></script>
<style>
  :root{--bg:#07070f;--bg2:#101024;--card:rgba(20,20,36,.82);--card2:rgba(30,30,54,.88);--glass:rgba(255,255,255,.06);--border:rgba(255,255,255,.10);--accent:#8b5cf6;--accent2:#ec4899;--accent3:#06b6d4;--gold:#fbbf24;--text:#f8fafc;--muted:#94a3b8;--ok:#22c55e;--warn:#f59e0b;--err:#ef4444;--radius:18px}
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;padding:0;height:100%}
  body{background:var(--bg);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,system-ui,sans-serif;display:flex;flex-direction:column;height:100vh;overflow:hidden;position:relative}
  body::before,body::after{content:"";position:fixed;inset:-30%;z-index:-2;pointer-events:none;background:radial-gradient(circle at 20% 20%,rgba(139,92,246,.28),transparent 42%),radial-gradient(circle at 80% 10%,rgba(236,72,153,.22),transparent 40%),radial-gradient(circle at 50% 90%,rgba(6,182,212,.18),transparent 45%);animation:auroraMove 16s ease-in-out infinite alternate}
  body::after{background:radial-gradient(circle at 70% 40%,rgba(236,72,153,.12),transparent 35%),radial-gradient(circle at 20% 80%,rgba(139,92,246,.15),transparent 40%);animation-duration:22s;animation-direction:alternate-reverse}
  @keyframes auroraMove{0%{transform:translate3d(0,0,0) scale(1)}100%{transform:translate3d(3%,-3%,0) scale(1.08)}}
  .ico{width:18px;height:18px;fill:currentColor;vertical-align:middle;flex-shrink:0;display:inline-block}
  .ico-sm{width:14px;height:14px}.ico-lg{width:22px;height:22px}.ico-xl{width:28px;height:28px}
  .topbar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:10px 12px;background:rgba(10,10,20,.82);backdrop-filter:blur(16px);border-bottom:1px solid var(--border);flex-shrink:0;z-index:40}
  .brand{display:flex;align-items:center;gap:7px;font-weight:900;font-size:16px;letter-spacing:-.02em;background:linear-gradient(90deg,#fff,#c4b5fd,#f472b6);-webkit-background-clip:text;background-clip:text;color:transparent}
  .brand-bolt{color:#a78bfa;filter:drop-shadow(0 0 8px rgba(167,139,250,.8));animation:boltPulse 2.2s infinite}
  @keyframes boltPulse{0%,100%{transform:scale(1);opacity:.9}50%{transform:scale(1.12);opacity:1}}
  .top-pills{display:flex;align-items:center;gap:6px}
  .pill{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:700;padding:4px 9px;border-radius:999px;background:rgba(255,255,255,.06);border:1px solid var(--border);color:var(--text);white-space:nowrap}
  .pill.online{border-color:rgba(34,197,94,.45);color:#86efac;background:rgba(34,197,94,.12)}
  .pill.vip{border-color:rgba(251,191,36,.55);color:#fde68a;background:linear-gradient(135deg,rgba(251,191,36,.18),rgba(236,72,153,.16))}
  .pill.owner{border-color:rgba(251,191,36,.65);color:#fef08a;background:rgba(251,191,36,.15)}
  .dot-live{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 10px var(--ok);animation:dotPulse 1.6s infinite}
  @keyframes dotPulse{0%,100%{transform:scale(1);opacity:1}50%{transform:scale(1.35);opacity:.55}}
  .content{flex:1;overflow-y:auto;padding:12px 12px 132px;scroll-behavior:smooth}
  .tab-page{display:none;max-width:580px;margin:0 auto}
  .tab-page.active{display:block;animation:tabIn .28s cubic-bezier(.22,1,.36,1)}
  @keyframes tabIn{from{opacity:0;transform:translateY(10px) scale(.99)}to{opacity:1;transform:none}}
  .card{background:var(--card);border:1px solid var(--border);border-radius:var(--radius);padding:14px;margin-bottom:12px;backdrop-filter:blur(14px);box-shadow:0 8px 28px rgba(0,0,0,.28);position:relative;overflow:hidden}
  .card::before{content:"";position:absolute;inset:0 0 auto 0;height:1px;background:linear-gradient(90deg,transparent,rgba(255,255,255,.25),transparent)}
  .card-title{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:800;color:var(--muted);text-transform:uppercase;letter-spacing:.08em;margin-bottom:11px}
  .grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
  .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  .stat{background:var(--card2);border:1px solid var(--border);border-radius:14px;padding:11px 12px;min-width:0;transition:transform .15s,border-color .15s}
  .stat:active{transform:scale(.97)}
  .stat-label{display:flex;align-items:center;gap:5px;font-size:11px;color:var(--muted);font-weight:600}
  .stat-val{font-size:19px;font-weight:900;margin-top:4px;overflow-wrap:anywhere}
  .stat-sub{font-size:10px;color:var(--muted);margin-top:2px}
  .bar-wrap{height:10px;background:rgba(255,255,255,.08);border-radius:999px;overflow:hidden;margin:9px 0 6px;position:relative}
  .bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#8b5cf6,#ec4899,#06b6d4);background-size:200% 100%;animation:barShimmer 2.6s linear infinite;box-shadow:0 0 12px rgba(139,92,246,.65);transition:width .5s cubic-bezier(.22,1,.36,1)}
  @keyframes barShimmer{0%{background-position:0% 50%}100%{background-position:200% 50%}}
  .row{display:flex;justify-content:space-between;gap:8px;font-size:12px;color:var(--muted)}
  button{border:1px solid var(--border);border-radius:13px;padding:11px 12px;font-size:13px;font-weight:700;color:#fff;background:linear-gradient(135deg,#252540,#18182a);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:7px;transition:transform .12s ease,filter .18s ease,box-shadow .18s ease;font-family:inherit}
  button:active{transform:scale(.96)}
  button.primary{background:linear-gradient(135deg,#7c3aed,#ec4899);border:0;box-shadow:0 6px 20px rgba(139,92,246,.4)}
  button.ok{background:linear-gradient(135deg,#15803d,#065f46);border-color:rgba(34,197,94,.45);box-shadow:0 4px 14px rgba(34,197,94,.22)}
  button.danger{background:linear-gradient(135deg,#991b1b,#450a0a);border-color:rgba(239,68,68,.45)}
  button.gold{background:linear-gradient(135deg,#d97706,#ec4899);border:0;box-shadow:0 6px 18px rgba(251,191,36,.35)}
  button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px;gap:5px}
  button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px;gap:4px}
  button:disabled{opacity:.5;pointer-events:none}
  input,textarea,select{width:100%;background:rgba(10,10,20,.85);color:var(--text);border:1px solid var(--border);border-radius:13px;padding:11px 13px;font-size:14px;outline:none;font-family:inherit;transition:border-color .2s,box-shadow .2s}
  input:focus,textarea:focus,select:focus{border-color:#a78bfa;box-shadow:0 0 0 3px rgba(139,92,246,.22)}
  textarea{resize:vertical;min-height:74px}
  .badge{display:inline-flex;align-items:center;gap:4px;font-size:10px;font-weight:800;padding:3px 8px;border-radius:999px;border:1px solid var(--border);vertical-align:middle}
  .badge.owner{background:rgba(251,191,36,.16);color:#fde68a;border-color:rgba(251,191,36,.5)}
  .badge.mod{background:rgba(34,197,94,.16);color:#86efac;border-color:rgba(34,197,94,.45)}
  .badge.vip{background:rgba(168,85,247,.2);color:#e9d5ff;border-color:rgba(168,85,247,.5)}
  .badge.free{background:rgba(148,163,184,.12);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
  .badge.warn{background:rgba(245,158,11,.18);color:#fcd34d;border-color:rgba(245,158,11,.45)}
  .badge.ban{background:rgba(239,68,68,.18);color:#fca5a5;border-color:rgba(239,68,68,.5)}
  .chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:9px;padding-bottom:2px;scrollbar-width:none}
  .chips::-webkit-scrollbar,.topic-bar::-webkit-scrollbar{display:none}
  .chip{display:inline-flex;align-items:center;gap:5px;font-size:11.5px;font-weight:700;padding:6px 11px;border-radius:999px;background:rgba(139,92,246,.14);border:1px solid rgba(139,92,246,.32);color:#ddd6fe;cursor:pointer;white-space:nowrap;flex-shrink:0;transition:transform .12s,background .2s}
  .chip:active{transform:scale(.95)}
  .chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}
  .topic-bar{display:flex;gap:6px;overflow-x:auto;margin-bottom:11px;scrollbar-width:none}
  .chat-list{display:flex;flex-direction:column;gap:11px;margin-bottom:12px}
  .msg{max-width:92%;padding:11px 14px;border-radius:18px;font-size:14px;line-height:1.48;white-space:pre-wrap;word-break:break-word;position:relative;animation:msgIn .22s cubic-bezier(.22,1,.36,1)}
  @keyframes msgIn{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
  .msg.user{align-self:flex-end;background:linear-gradient(135deg,#4f46e5,#9333ea);border-bottom-right-radius:5px;box-shadow:0 6px 20px rgba(99,102,241,.28)}
  .msg.bot{align-self:flex-start;background:var(--card2);border:1px solid var(--border);border-bottom-left-radius:5px}
  .msg.bot img,.msg.user img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
  .msg blockquote{border-left:3px solid #a78bfa;padding:5px 9px;margin:6px 0;background:rgba(139,92,246,.12);border-radius:8px;color:#e9d5ff}
  .msg-meta{display:flex;align-items:center;gap:8px;font-size:10px;color:var(--muted);margin-top:7px}
  .msg-copy{background:rgba(255,255,255,.07);border:1px solid var(--border);color:var(--muted);font-size:10px;padding:2px 7px;border-radius:6px;cursor:pointer}
  .typing-dots{display:inline-flex;gap:4px;align-items:center;height:18px}
  .typing-dots span{width:6px;height:6px;border-radius:50%;background:#a78bfa;animation:dotBounce 1.2s infinite ease-in-out}
  .typing-dots span:nth-child(2){animation-delay:.15s;background:#ec4899}
  .typing-dots span:nth-child(3){animation-delay:.3s;background:#06b6d4}
  @keyframes dotBounce{0%,80%,100%{transform:scale(.6);opacity:.4}40%{transform:scale(1.15) translateY(-3px);opacity:1}}
  .g-msg{background:var(--card2);border:1px solid var(--border);border-radius:16px;padding:11px 13px;margin-bottom:9px;animation:msgIn .22s ease;transition:border-color .2s,transform .15s}
  .g-msg.me{border-color:rgba(139,92,246,.55);background:rgba(139,92,246,.12)}
  .g-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;cursor:pointer}
  .g-user{display:flex;align-items:center;gap:8px;min-width:0}
  .avatar{width:34px;height:34px;border-radius:50%;flex:0 0 34px;display:flex;align-items:center;justify-content:center;font-weight:900;font-size:14px;color:#fff;background:linear-gradient(135deg,#7c3aed,#ec4899);box-shadow:0 3px 10px rgba(139,92,246,.35)}
  .g-name{font-weight:800;color:#f1f5f9;display:flex;flex-wrap:wrap;align-items:center;gap:5px}
  .g-time{color:var(--muted);font-size:10px;white-space:nowrap}
  .g-text{font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
  .mod-bar{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;padding-top:8px;border-top:1px dashed rgba(255,255,255,.1)}
  .modal-overlay{position:fixed;inset:0;background:rgba(3,3,10,.78);backdrop-filter:blur(8px);z-index:200;display:none;align-items:center;justify-content:center;padding:12px}
  .modal-overlay.show{display:flex;animation:overlayIn .2s ease}
  @keyframes overlayIn{from{opacity:0}to{opacity:1}}
  .modal-box{background:linear-gradient(180deg,#16162a,#0f0f1e);border:1px solid rgba(255,255,255,.14);border-radius:22px;width:100%;max-width:540px;max-height:88vh;overflow-y:auto;padding:16px;box-shadow:0 24px 64px rgba(0,0,0,.65),0 0 0 1px rgba(139,92,246,.18);animation:modalPop .28s cubic-bezier(.22,1,.36,1)}
  @keyframes modalPop{from{opacity:0;transform:scale(.92) translateY(14px)}to{opacity:1;transform:none}}
  .modal-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;font-weight:900;font-size:16px;gap:8px}
  .modal-close{background:rgba(255,255,255,.08);border:1px solid var(--border);color:#fff;border-radius:10px;padding:6px 10px;font-size:12px;cursor:pointer}
  .shop-fab{position:fixed;right:12px;bottom:70px;z-index:45;padding:11px 16px;border-radius:999px;border:0;background:linear-gradient(135deg,#f59e0b,#ec4899,#8b5cf6);background-size:200% 200%;animation:fabGrad 4s ease infinite,fabFloat 3s ease-in-out infinite;color:#fff;font-weight:900;font-size:13px;box-shadow:0 8px 24px rgba(236,72,153,.5),0 0 0 1px rgba(255,255,255,.18) inset}
  @keyframes fabGrad{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
  @keyframes fabFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}
  .bottom-nav{position:fixed;bottom:0;left:0;right:0;height:62px;background:rgba(10,10,20,.94);backdrop-filter:blur(16px);border-top:1px solid var(--border);display:flex;z-index:50}
  .nav-btn{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;background:none;border:0;color:var(--muted);font-size:9.5px;font-weight:800;border-radius:0;padding:0;min-width:0;position:relative;transition:color .2s}
  .nav-btn.active{color:#e9d5ff}
  .nav-btn.active::before{content:"";position:absolute;top:0;width:28px;height:3px;border-radius:0 0 4px 4px;background:linear-gradient(90deg,#8b5cf6,#ec4899);box-shadow:0 0 12px #8b5cf6}
  .nav-btn .ico{width:20px;height:20px;transition:transform .2s}
  .nav-btn.active .ico{transform:translateY(-1px) scale(1.12);color:#c4b5fd}
  .chat-input-bar,.global-input-bar{position:fixed;bottom:62px;left:0;right:0;background:rgba(10,10,20,.94);backdrop-filter:blur(14px);border-top:1px solid var(--border);padding:8px 10px;display:none;gap:8px;align-items:flex-end;z-index:42}
  .chat-input-bar textarea,.global-input-bar textarea{min-height:40px;max-height:100px;padding:9px 12px;border-radius:14px}
  .toast{display:none;position:fixed;left:50%;bottom:132px;transform:translateX(-50%) translateY(10px);background:linear-gradient(135deg,#1f1f38,#16162a);color:#fff;padding:10px 16px;border-radius:14px;font-size:12.5px;font-weight:700;border:1px solid rgba(139,92,246,.45);z-index:300;max-width:90%;text-align:center;box-shadow:0 10px 30px rgba(0,0,0,.5);opacity:0;transition:opacity .2s,transform .2s;align-items:center;gap:8px}
  .toast.show{display:flex;opacity:1;transform:translateX(-50%) translateY(0)}
  .spark{position:fixed;width:8px;height:8px;border-radius:2px;pointer-events:none;z-index:400;animation:sparkFly .8s ease-out forwards}
  @keyframes sparkFly{0%{opacity:1;transform:translate(0,0) rotate(0deg) scale(1)}100%{opacity:0;transform:translate(var(--dx),var(--dy)) rotate(220deg) scale(.3)}}
  .list-item{background:var(--card2);border:1px solid var(--border);border-radius:13px;padding:10px 12px;margin-bottom:8px;font-size:12.5px}
  .flex{display:flex;gap:8px;align-items:center}
  .flex>*{flex:1}
  .row-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}
  .muted{color:var(--muted);font-size:12px}
  .err-txt{color:#fca5a5;font-size:12px}
  .ok-txt{color:#86efac;font-size:12px}
  .promo-hero{display:flex;align-items:center;gap:12px;margin-bottom:12px;padding:12px;border-radius:16px;background:linear-gradient(135deg,rgba(251,191,36,.14),rgba(236,72,153,.14));border:1px solid rgba(251,191,36,.3)}
  .shop-card{background:var(--card2);border:1px solid var(--border);border-radius:15px;padding:13px;display:flex;flex-direction:column;gap:8px;transition:transform .15s,border-color .2s}
  .shop-card:active{transform:scale(.97)}
  .shop-card.vip{border-color:rgba(251,191,36,.4);background:linear-gradient(160deg,rgba(251,191,36,.1),rgba(30,30,54,.9))}
  .switch{width:46px;height:26px;border-radius:999px;background:rgba(255,255,255,.12);position:relative;cursor:pointer;transition:background .2s;border:1px solid var(--border)}
  .switch.on{background:linear-gradient(135deg,#7c3aed,#ec4899);border-color:transparent}
  .switch::after{content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;background:#fff;transition:transform .2s cubic-bezier(.22,1,.36,1);box-shadow:0 2px 6px rgba(0,0,0,.4)}
  .switch.on::after{transform:translateX(20px)}
  pre{white-space:pre-wrap;font-size:11px;max-height:260px;overflow:auto;background:rgba(0,0,0,.35);padding:10px;border-radius:12px}
</style>
</head>
<body>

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

<div class="modal-overlay" id="shop-modal" onclick="if(event.target===this)closeModals()">
  <div class="modal-box" id="shop-modal-body"></div>
</div>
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
      if (!msgs.length) list.innerHTML = '<div class="card muted" style="text-align:center">Напиши первое сообщение — история сохранится.</div>';
      else msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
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
    const oc = document.getElementById("online-count");
    if (oc && typeof r.online === "number") oc.textContent = String(r.online);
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
</body>
</html>"""


# ────────────────────────── ROUTES ──────────────────────────


def setup_routes(app, bot, mm):
    """Register all miniapp routes on aiohttp app."""
    from aiohttp import web

    # ─── shared helpers ───
    def _ok(data: Optional[dict] = None, **extra) -> web.Response:
        payload = {"ok": True}
        if data:
            payload.update(data)
        payload.update(extra)
        return web.json_response(payload, dumps=lambda x: json.dumps(x, ensure_ascii=False))

    def _err(msg: str, code: int = 400) -> web.Response:
        return web.json_response(
            {"ok": False, "error": msg},
            status=code,
            dumps=lambda x: json.dumps(x, ensure_ascii=False),
        )

    async def _auth(request) -> Optional[tuple[dict, dict]]:
        """Returns (user, body) or None if unauthorized."""
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception:
            body = {}
        user = _get_auth_user(request, body, bot)
        if not user or not user.get("id"):
            return None
        return user, body

    # ─── middleware ───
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

    # ─── page ───
    async def page_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    # ─── heartbeat ───
    async def api_heartbeat(request):
        r = await _auth(request)
        if not r:
            return _err("Требуется авторизация Telegram", 401)
        user, body = r
        uid = int(user["id"])
        _touch_online(mm, uid)
        online_list = _online_users_info(mm)
        return _ok(online=len(online_list), online_users=online_list)

    # ─── profile ───
    async def api_profile(request):
        r = await _auth(request)
        if not r:
            return _err("Требуется авторизация Telegram", 401)
        user, _ = r
        uid = int(user["id"])
        _touch_online(mm, uid)
        prof = _build_profile(mm, uid, user)
        onl = _online_users_info(mm)
        prof["online"] = len(onl)
        try:
            econ = mm.get_economy() or {}
        except Exception:
            econ = {}
        return _ok(profile=prof, online=len(onl), online_users=onl, economy=econ)

    # ─── history ───
    async def api_history(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        _touch_online(mm, uid)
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
                    if isinstance(t, dict):
                        t["active"] = (t.get("id") == active_tid)
            except Exception:
                pass
        msgs = _normalize_topic_messages(mm, uid, active_tid)
        return _ok(active_topic=active_tid, topics=topics, messages=msgs)

    # ─── topics ───
    async def api_topics(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        try:
            topics = mm.get_topics(uid) or []
        except Exception:
            topics = []
        out = []
        for t in topics:
            if not isinstance(t, dict):
                continue
            cnt = t.get("count")
            if cnt is None:
                cnt = len(t.get("messages", [])) if isinstance(t.get("messages"), list) else 0
            out.append({
                "id": str(t.get("id", "")),
                "title": t.get("title") or "Тема",
                "count": int(cnt or 0),
                "active": bool(t.get("active")),
            })
        return _ok(topics=out)

    async def api_topic_switch(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        tid = str(body.get("tid", "") or "")
        if not tid:
            return _err("Не указана тема")
        try:
            mm.set_active_topic(uid, tid)
        except Exception as e:
            return _err(str(e), 500)
        return _ok(switched=tid)

    async def api_topic_new(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        try:
            if hasattr(mm, "create_topic"):
                tid = mm.create_topic(uid)
            elif hasattr(mm, "new_topic"):
                tid = mm.new_topic(uid)
            else:
                return _err("Метод создания темы не настроен", 500)
        except Exception as e:
            return _err(str(e), 500)
        return _ok(tid=str(tid) if tid else "")

    async def api_topic_del(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        tid = str(body.get("tid", "") or "")
        if not tid:
            return _err("Не указана тема")
        try:
            if hasattr(mm, "delete_topic"):
                mm.delete_topic(uid, tid)
            elif hasattr(mm, "del_topic"):
                mm.del_topic(uid, tid)
            else:
                return _err("Метод удаления темы не настроен", 500)
        except Exception as e:
            return _err(str(e), 500)
        return _ok()

    # ─── chat_stream ───
    async def api_chat_stream(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        _touch_online(mm, uid)

        msg = str(body.get("message", "") or "").strip()
        img_b64 = str(body.get("image_b64", "") or "")
        img_mime = str(body.get("image_mime", "image/jpeg") or "image/jpeg")

        if not msg and not img_b64:
            return _err("Пустое сообщение")
        if not _can_spend(mm, uid, 1):
            return _err("Лимит запросов исчерпан. VIP даёт безлимит.", 429)

        resp = web.StreamResponse(status=200, headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        })
        await resp.prepare(request)

        async def send_ev(ev: dict):
            try:
                await resp.write(("data: " + json.dumps(ev, ensure_ascii=False) + "\n\n").encode())
            except Exception:
                pass

        # ─── hook: подставь свой вызов LLM / chat-функции ───
        # Ожидается асинхронный генератор событий одного из видов:
        #   {"type": "chunk", "text": "..."}
        #   {"type": "image", "image_b64": "..."}
        #   {"type": "done",  "meta": "provider · 1.2с"}
        #   {"type": "error", "error": "..."}
        # Порядок поиска методов на объекте `bot`:
        #   bot.generate_response_stream / bot.chat_stream / bot.generate_response
        async def _run_reply():
            for name in ("generate_response_stream", "chat_stream", "generate_response"):
                fn = getattr(bot, name, None)
                if not callable(fn):
                    continue
                try:
                    result = fn(uid, msg, img_b64, img_mime, mm)
                except TypeError:
                    try:
                        result = fn(uid, msg, img_b64, img_mime)
                    except TypeError:
                        try:
                            result = fn(uid, msg)
                        except Exception as e:
                            yield {"type": "error", "error": str(e)}
                            return
                except Exception as e:
                    yield {"type": "error", "error": str(e)}
                    return

                if hasattr(result, "__aiter__"):
                    async for ev in result:
                        yield ev
                    return
                if hasattr(result, "__await__"):
                    res = await result
                    if isinstance(res, dict):
                        if res.get("text"):
                            yield {"type": "chunk", "text": res["text"]}
                        if res.get("image_b64"):
                            yield {"type": "image", "image_b64": res["image_b64"]}
                        yield {"type": "done", "meta": res.get("meta", "")}
                        return
                    if isinstance(res, str):
                        yield {"type": "chunk", "text": res}
                        yield {"type": "done", "meta": ""}
                        return
                yield {"type": "error", "error": "Неподдерживаемый ответ от чат-обработчика"}
                return
            yield {"type": "error", "error": "Чат-обработчик не настроен"}

        try:
            async for ev in _run_reply():
                await send_ev(ev)
        except Exception as e:
            logger.exception("chat_stream error")
            await send_ev({"type": "error", "error": str(e)})

        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp

    # ─── global chat ───
    async def api_global_chat(request):
        r = await _auth(request)
        if not r:
            return _err("Требуется авторизация Telegram", 401)
        user, body = r
        uid = int(user["id"])
        _touch_online(mm, uid)
        action = str(body.get("action", "list"))

        if action == "list":
            msgs = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            if not isinstance(msgs, list):
                msgs = []
            msgs = msgs[-100:]
            return _ok(messages=[_enrich_global_msg(mm, m) for m in msgs if isinstance(m, dict)])

        if action == "send":
            text = str(body.get("text", "") or "").strip()
            if not text:
                return _err("Пустое сообщение")
            if len(text) > 500:
                return _err("Слишком длинное сообщение (макс 500)")
            try:
                if mm.is_banned(uid):
                    return _err("Вы забанены в чате", 403)
            except Exception:
                pass
            try:
                if mm.is_muted(uid):
                    return _err("Вы в муте, подождите", 403)
            except Exception:
                pass

            msgs = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            if not isinstance(msgs, list):
                msgs = []
            now = time.time()
            # anti-flood 3 сек
            for m in reversed(msgs):
                if isinstance(m, dict) and int(m.get("uid", 0) or 0) == uid:
                    try:
                        if now - float(m.get("ts", 0) or 0) < 3:
                            return _err("Слишком быстро, подожди 3 секунды", 429)
                    except Exception:
                        pass
                    break

            name = ((user.get("first_name") or "") + " " + (user.get("last_name") or "")).strip()
            new_msg = {
                "id": f"{uid}-{int(now * 1000)}",
                "uid": uid,
                "text": text,
                "ts": now,
                "name": name or f"ID {uid}",
            }
            msgs.append(new_msg)
            msgs = msgs[-200:]
            mm.set_setting(GLOBAL_CHAT_KEY, msgs)
            return _ok(sent=True)

        return _err(f"Неизвестное действие: {action}")

    # ─── image generation ───
    async def _run_media(method_names: tuple[str, ...], *args) -> tuple[str, str]:
        """Try to invoke image method on bot or mm. Returns (b64, provider)."""
        for obj in (bot, mm):
            for name in method_names:
                fn = getattr(obj, name, None)
                if not callable(fn):
                    continue
                try:
                    res = fn(*args)
                    if hasattr(res, "__await__"):
                        res = await res
                except Exception:
                    continue
                if isinstance(res, dict):
                    return (
                        str(res.get("image_b64") or res.get("b64") or ""),
                        str(res.get("provider") or "ai"),
                    )
                if isinstance(res, bytes):
                    return base64.b64encode(res).decode(), "ai"
                if isinstance(res, str):
                    return res, "ai"
        raise RuntimeError("Генератор изображений не настроен")

    async def api_generate_image(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        _touch_online(mm, uid)
        prompt = str(body.get("prompt", "") or "").strip()
        if not prompt:
            return _err("Пустой промпт")
        if not _can_spend(mm, uid, 1):
            return _err("Лимит исчерпан", 429)
        try:
            t0 = time.time()
            b64, provider = await _run_media(("generate_image", "gen_image", "generate_picture"), prompt, uid)
            if not b64:
                return _err("Пустой результат генерации", 500)
            return _ok(image_b64=b64, provider=provider, elapsed=time.time() - t0)
        except Exception as e:
            logger.exception("generate_image error")
            return _err(str(e), 500)

    async def api_edit_photo(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        _touch_online(mm, uid)
        img_b64 = str(body.get("image_b64", "") or "")
        instruction = str(body.get("instruction", "") or "").strip()
        if not img_b64 or not instruction:
            return _err("Нужны фото и инструкция")
        if not _can_spend(mm, uid, 1):
            return _err("Лимит исчерпан", 429)
        try:
            t0 = time.time()
            b64, provider = await _run_media(("edit_photo", "edit_image", "modify_image"), img_b64, instruction, uid)
            if not b64:
                return _err("Пустой результат", 500)
            return _ok(image_b64=b64, provider=provider, elapsed=time.time() - t0)
        except Exception as e:
            logger.exception("edit_photo error")
            return _err(str(e), 500)

    async def api_my_images(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            images = us.get("generated_images", [])
            if not isinstance(images, list):
                images = []
            return _ok(images=images[-50:])
        except Exception:
            return _ok(images=[])

    # ─── spin / promo / settings ───
    async def api_spin(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        today = time.strftime("%Y-%m-%d")
        try:
            last = mm.get_setting(f"spin_{uid}", "")
            if last == today:
                return _ok(bonus=-1)
            data = mm.get_user_data(uid) or {}
            bonus = 1 + (int(time.time()) % 5)
            data["bonus_requests"] = int(data.get("bonus_requests", 0) or 0) + bonus
            mm.save_memory()
            mm.set_setting(f"spin_{uid}", today)
            return _ok(bonus=bonus)
        except Exception as e:
            return _err(str(e), 500)

    async def api_promo(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        code = str(body.get("code", "") or "").strip().upper()
        if not code:
            return _err("Пустой промокод")
        try:
            promos = mm.get_setting("promocodes", {}) or {}
            entry = promos.get(code)
            if not entry:
                return _err("Промокод не найден")
            used_by = entry.get("used_by", []) if isinstance(entry, dict) else []
            if uid in used_by:
                return _err("Ты уже использовал этот промокод")
            if isinstance(entry, dict) and entry.get("max_uses") and len(used_by) >= int(entry["max_uses"]):
                return _err("Промокод исчерпан")
            # Apply reward
            data = mm.get_user_data(uid) or {}
            kind = entry.get("kind", "requests") if isinstance(entry, dict) else "requests"
            amount = int(entry.get("amount", 10) if isinstance(entry, dict) else 10)
            if kind == "vip":
                try:
                    mm.set_premium(uid, amount)
                except Exception:
                    pass
                msg = f"VIP на {amount} дн.!"
            elif kind == "xp":
                data["xp"] = int(data.get("xp", 0) or 0) + amount
                mm.save_memory()
                msg = f"+{amount} XP!"
            else:
                mm.add_extra_requests(uid, amount)
                msg = f"+{amount} запросов!"
            used_by.append(uid)
            entry["used_by"] = used_by
            promos[code] = entry
            mm.set_setting("promocodes", promos)
            return _ok(message=msg)
        except Exception as e:
            logger.exception("promo error")
            return _err(str(e), 500)

    async def _toggle_setting(request, key: str):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            us[key] = not bool(us.get(key))
            mm.set_user_settings(uid, us)
            return _ok(value=us[key])
        except Exception as e:
            return _err(str(e), 500)

    async def api_toggle_voice(request):
        return await _toggle_setting(request, "voice_reply")

    async def api_toggle_vipmode(request):
        return await _toggle_setting(request, "vip_mode")

    # ─── shop ───
    async def api_shop_buy(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        uid = int(user["id"])
        item = str(body.get("item", "") or "").lower()
        is_admin = uid == ADMIN_ID

        if item == "vip":
            days = int(body.get("days", 7) or 7)
            if is_admin:
                try:
                    mm.set_premium(uid, days)
                    return _ok(message=f"VIP на {days} дн. активирован")
                except Exception as e:
                    return _err(str(e), 500)
            # Notify admin (Telegram-side) — replace with your own notify
            try:
                if hasattr(bot, "send_message"):
                    await bot.send_message(ADMIN_ID, f"💎 Заявка на VIP {days}д от {uid}")
            except Exception:
                pass
            return _ok(message="Заявка отправлена @idobrynia")

        if item == "requests":
            amount = int(body.get("amount", 50) or 50)
            if is_admin:
                try:
                    mm.add_extra_requests(uid, amount)
                    return _ok(message=f"+{amount} запросов")
                except Exception as e:
                    return _err(str(e), 500)
            try:
                if hasattr(bot, "send_message"):
                    await bot.send_message(ADMIN_ID, f"⚡ Заявка на +{amount} запросов от {uid}")
            except Exception:
                pass
            return _ok(message="Заявка отправлена @idobrynia")

        return _err(f"Неизвестный товар: {item}")

    # ─── moderation ───
    async def _mod_action_logic(admin_uid: int, body: dict) -> tuple[bool, str]:
        action = str(body.get("action", "")).lower()
        target = int(body.get("uid", 0) or 0)
        value = body.get("value")
        if value is None:
            value = body.get("days") or body.get("amount") or body.get("count") or 0

        if action == "ban":
            if not target:
                return False, "Не указан пользователь"
            if mm.is_banned(target):
                mm.unban_user(target)
                return True, "Разбанен"
            mm.ban_user(target, "модерация")
            return True, "Забанен"

        if action == "unban":
            mm.unban_user(target)
            return True, "Разбанен"

        if action == "mute":
            mins = int(value or 60)
            mm.mute_user(target, mins)
            return True, f"Мут на {mins} мин"

        if action == "unmute":
            try:
                if hasattr(mm, "unmute_user"):
                    mm.unmute_user(target)
                else:
                    data = mm.get_user_data(target) or {}
                    data["muted_until"] = 0
                    mm.save_memory()
            except Exception:
                pass
            return True, "Мут снят"

        if action == "warn":
            count = int(value or 1)
            try:
                if hasattr(mm, "warn_user"):
                    mm.warn_user(target, count)
                else:
                    data = mm.get_user_data(target) or {}
                    data["warns"] = int(data.get("warns", 0) or 0) + count
                    mm.save_memory()
            except Exception as e:
                return False, f"Ошибка: {e}"
            return True, f"Выдан варн (+{count})"

        if action == "clear_warns":
            try:
                if hasattr(mm, "clear_warns"):
                    mm.clear_warns(target)
                else:
                    data = mm.get_user_data(target) or {}
                    data["warns"] = 0
                    mm.save_memory()
            except Exception:
                pass
            return True, "Варны сняты"

        if action == "vip":
            days = int(value or 7)
            if days <= 0:
                try:
                    data = mm.get_user_data(target) or {}
                    data["premium_until"] = 0
                    mm.save_memory()
                except Exception:
                    pass
                return True, "VIP снят"
            mm.set_premium(target, days)
            return True, f"VIP на {days} дн."

        if action in ("requests", "req"):
            amt = int(value or 10)
            mm.add_extra_requests(target, amt)
            return True, f"+{amt} запросов"

        if action == "xp_add":
            amt = int(value or 0)
            try:
                if hasattr(mm, "add_xp"):
                    mm.add_xp(target, amt)
                else:
                    data = mm.get_user_data(target) or {}
                    data["xp"] = int(data.get("xp", 0) or 0) + amt
                    mm.save_memory()
            except Exception as e:
                return False, f"Ошибка: {e}"
            return True, f"+{amt} XP"

        if action in ("reset", "reset_limit"):
            mm.reset_limits(target)
            return True, "Лимиты сброшены"

        if action == "del_msg":
            msg_id = str(body.get("msg_id", "") or "")
            msgs = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            if not isinstance(msgs, list):
                msgs = []
            before = len(msgs)
            if msg_id:
                msgs = [m for m in msgs if str(m.get("id", "")) != msg_id]
            elif target:
                for i in range(len(msgs) - 1, -1, -1):
                    if int(msgs[i].get("uid", 0) or 0) == target:
                        msgs.pop(i)
                        break
            removed = before - len(msgs)
            mm.set_setting(GLOBAL_CHAT_KEY, msgs)
            return True, (f"Удалено: {removed}" if removed else "Не найдено")

        if action == "wipe":
            msgs = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            if not isinstance(msgs, list):
                msgs = []
            msgs = [m for m in msgs if int(m.get("uid", 0) or 0) != target]
            mm.set_setting(GLOBAL_CHAT_KEY, msgs)
            return True, "Сообщения удалены"

        return False, f"Неизвестное действие: {action}"

    async def api_mod_action(request):
        r = await _auth(request)
        if not r:
            return _err("Требуется авторизация", 401)
        user, body = r
        uid = int(user["id"])
        if not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _err("Недостаточно прав", 403)
        ok, msg = await _mod_action_logic(uid, body)
        if not ok:
            return _err(msg, 400)
        try:
            mm.admin_log(f"Mod: {body.get('action')} -> {body.get('uid')} (by {uid})")
        except Exception:
            pass
        return _ok(message=msg)

    async def api_chat_mod(request):
        return await api_mod_action(request)

    # ─── user view ───
    async def api_user_view(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        viewer = int(user["id"])
        target = int(body.get("uid", 0) or 0)
        if not target:
            return _err("Не указан пользователь")
        try:
            u_data = mm.get_user_data(target) or {}
        except Exception:
            u_data = {}
        user_obj = {
            "first_name": u_data.get("first_name") or u_data.get("name") or f"ID {target}",
            "username": u_data.get("username", ""),
        }
        prof = _build_profile(mm, target, user_obj)
        try:
            topics = mm.get_topics(target) or []
        except Exception:
            topics = []
        can_edit = (viewer == ADMIN_ID) or _is_moderator(mm, viewer)
        return _ok(profile=prof, topics=topics, can_edit=can_edit)

    async def api_user_topic_messages(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, body = r
        viewer = int(user["id"])
        if not (viewer == ADMIN_ID or _is_moderator(mm, viewer)):
            return _err("Недостаточно прав", 403)
        target = int(body.get("uid", 0) or 0)
        tid = str(body.get("tid", "") or "")
        if not target or not tid:
            return _err("Не указаны uid / tid")
        msgs = _normalize_topic_messages(mm, target, tid)
        return _ok(messages=msgs)

    # ─── admin ───
    async def api_admin_overview(request):
        r = await _auth(request)
        if not r:
            return _err("unauthorized", 401)
        user, _ = r
        uid = int(user["id"])
        if uid != ADMIN_ID:
            return _err("Доступно только создателю", 403)
        try:
            online = len(_online_ids(mm))
            online_users = _online_users_info(mm)
            global_msgs = mm.get_setting(GLOBAL_CHAT_KEY, []) or []
            return _ok(
                online=online,
                online_users=online_users,
                global_messages_count=len(global_msgs) if isinstance(global_msgs, list) else 0,
                admin_id=ADMIN_ID,
                timestamp=int(time.time()),
            )
        except Exception as e:
            return _err(str(e), 500)

    # ─── register all ───
    routes = [
        ("GET", "/app", page_app),
        ("POST", "/api/miniapp/heartbeat", api_heartbeat),
        ("POST", "/api/miniapp/profile", api_profile),
        ("POST", "/api/miniapp/history", api_history),
        ("POST", "/api/miniapp/topics", api_topics),
        ("POST", "/api/miniapp/topic_switch", api_topic_switch),
        ("POST", "/api/miniapp/topic_new", api_topic_new),
        ("POST", "/api/miniapp/topic_del", api_topic_del),
        ("POST", "/api/miniapp/chat_stream", api_chat_stream),
        ("POST", "/api/miniapp/global_chat", api_global_chat),
        ("POST", "/api/miniapp/generate_image", api_generate_image),
        ("POST", "/api/miniapp/edit_photo", api_edit_photo),
        ("POST", "/api/miniapp/my_images", api_my_images),
        ("POST", "/api/miniapp/spin", api_spin),
        ("POST", "/api/miniapp/promo", api_promo),
        ("POST", "/api/miniapp/toggle_voice", api_toggle_voice),
        ("POST", "/api/miniapp/toggle_vipmode", api_toggle_vipmode),
        ("POST", "/api/miniapp/shop_buy", api_shop_buy),
        ("POST", "/api/miniapp/mod_action", api_mod_action),
        ("POST", "/api/miniapp/chat_mod", api_chat_mod),
        ("POST", "/api/miniapp/user_view", api_user_view),
        ("POST", "/api/miniapp/user_topic_messages", api_user_topic_messages),
        ("POST", "/api/miniapp/admin/overview", api_admin_overview),
    ]
    for method, path, handler in routes:
        app.router.add_route(method, path, handler)

    logger.info(f"MiniApp routes registered: {len(routes)}")

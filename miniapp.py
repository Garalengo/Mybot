import asyncio
import hashlib
import hmac
import json
import logging
import os
import random
import time
import urllib.parse
from datetime import datetime, timedelta
from typing import Optional

from aiohttp import web

try:
    from aiogram import types
    from aiogram.filters import Command
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
except Exception:
    types = None
    Command = None
    InlineKeyboardMarkup = None
    InlineKeyboardButton = None
    WebAppInfo = None

logger = logging.getLogger(__name__)

NL = "\n"
ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147") or 7516994147)
ONLINE_WINDOW = 120
ONLINE_KEY = "online_users"
GLOBAL_KEY = "global_chat_messages"
SHOP_KEY = "miniapp_shop_v3"
REQ_KEY = "miniapp_shop_requests_v3"
MODS_KEY = "miniapp_moderators_v3"

RANKS = [
    (1, "Новичок 🐣"),
    (3, "Гопник 🧢"),
    (5, "Сисадмин 💻"),
    (7, "Авторитет 🕶"),
    (10, "Босс 👑"),
    (15, "Легенда 🔥"),
]

DEFAULT_SHOP = [
    {"id": "vip_1", "section": "vip", "title": "VIP 1 день", "price": "50 ₽",
     "days": 1, "requests": 0, "badge": "",
     "lines": ["♾ Безлимит запросов", "⭐ x2 XP", "⚡ Быстрый антифлуд"]},
    {"id": "vip_7", "section": "vip", "title": "VIP 7 дней", "price": "250 ₽",
     "days": 7, "requests": 0, "badge": "🔥 ХИТ",
     "lines": ["♾ Безлимит запросов", "⭐ x2 XP", "🎁 Выгода 30%"]},
    {"id": "vip_30", "section": "vip", "title": "VIP 30 дней", "price": "700 ₽",
     "days": 30, "requests": 0, "badge": "👑 ТОП",
     "lines": ["♾ Безлимит запросов", "⭐ x2 XP", "💎 Максимум бонусов"]},
    {"id": "vip_365", "section": "vip", "title": "VIP 365 дней", "price": "5000 ₽",
     "days": 365, "requests": 0, "badge": "",
     "lines": ["♾ Безлимит на год", "⭐ x2 XP", "🔥 Легенда навсегда"]},
    {"id": "req_50", "section": "requests", "title": "+50", "price": "25 ₽",
     "days": 0, "requests": 50, "badge": "",
     "lines": ["доп. запросов", "навсегда"]},
    {"id": "req_100", "section": "requests", "title": "+100", "price": "45 ₽",
     "days": 0, "requests": 100, "badge": "",
     "lines": ["доп. запросов", "навсегда"]},
    {"id": "req_500", "section": "requests", "title": "+500", "price": "190 ₽",
     "days": 0, "requests": 500, "badge": "",
     "lines": ["доп. запросов", "навсегда"]},
]


def _rank(level: int) -> str:
    r = RANKS[0][1]
    for l, n in RANKS:
        if level >= l:
            r = n
    return r


def _lvl_progress(xp: int):
    level = 1
    while 5 * level * (level + 1) <= xp:
        level += 1
    start = 5 * (level - 1) * level
    end = 5 * level * (level + 1)
    step = max(1, end - start)
    prog = max(0, xp - start)
    nxt = max(0, end - xp)
    pct = min(100, max(0, int(prog / step * 100)))
    return level, prog, step, nxt, pct


def _get_token(bot) -> str:
    try:
        import config
        tok = getattr(config, "TELEGRAM_BOT_TOKEN", None)
        if tok:
            return str(tok)
    except Exception:
        pass
    t = getattr(bot, "token", None)
    if t is not None:
        try:
            if hasattr(t, "get_secret_value"):
                t = t.get_secret_value()
        except Exception:
            pass
        if t and "***" not in str(t):
            return str(t)
    return os.getenv("TELEGRAM_BOT_TOKEN", "")


def _validate_init(init_data: str, token: str) -> Optional[dict]:
    if not init_data or not token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        h = data.pop("hash", None)
        if not h:
            return None
        s = NL.join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, s.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, h):
            return None
        raw = data.get("user")
        return json.loads(raw) if raw else None
    except Exception:
        return None


BOT_REF = None


def _auth(request, body=None) -> Optional[dict]:
    try:
        hdr = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data")
        init = hdr
        if not init and isinstance(body, dict):
            init = str(body.get("init_data") or "")
        if not init:
            init = request.query.get("init_data", "")
        return _validate_init(init, _get_token(BOT_REF))
    except Exception:
        return None


def _save_mm(mm):
    for name in ("save_memory", "_save", "save", "flush"):
        fn = getattr(mm, name, None)
        if callable(fn):
            try:
                fn()
                return
            except Exception:
                pass


def _get_setting(mm, key, default=None):
    try:
        fn = getattr(mm, "get_setting", None)
        if callable(fn):
            try:
                return fn(key, default)
            except TypeError:
                return fn(key)
    except Exception:
        pass
    return default


def _set_setting(mm, key, val):
    try:
        fn = getattr(mm, "set_setting", None)
        if callable(fn):
            fn(key, val)
            _save_mm(mm)
            return True
    except Exception:
        pass
    return False


def _user_data(mm, uid: int) -> dict:
    try:
        fn = getattr(mm, "get_user_data", None)
        if callable(fn):
            d = fn(uid)
            if isinstance(d, dict):
                return d
    except Exception:
        pass
    mem = getattr(mm, "memory", None)
    if isinstance(mem, dict):
        if uid not in mem or not isinstance(mem[uid], dict):
            mem[uid] = {}
        return mem[uid]
    return {}


def _user_settings(mm, uid: int) -> dict:
    try:
        fn = getattr(mm, "get_user_settings", None)
        if callable(fn):
            us = fn(uid)
            if isinstance(us, dict):
                return us
    except Exception:
        pass
    d = _user_data(mm, uid)
    us = d.get("settings")
    if not isinstance(us, dict):
        us = {}
        d["settings"] = us
    return us


def _set_user_settings(mm, uid: int, us: dict):
    try:
        fn = getattr(mm, "set_user_settings", None)
        if callable(fn):
            fn(uid, us)
    except Exception:
        pass
    d = _user_data(mm, uid)
    d["settings"] = us
    _save_mm(mm)


def _is_premium(mm, uid: int) -> bool:
    try:
        fn = getattr(mm, "is_premium", None)
        if callable(fn):
            return bool(fn(uid))
    except Exception:
        pass
    d = _user_data(mm, uid)
    pu = d.get("premium_until")
    if pu:
        try:
            return datetime.strptime(str(pu), "%Y-%m-%d %H:%M:%S") > datetime.now()
        except Exception:
            return True
    return False


def _set_premium(mm, uid: int, days: int) -> bool:
    try:
        fn = getattr(mm, "set_premium", None)
        if callable(fn):
            fn(uid, days)
            return True
    except Exception:
        pass
    d = _user_data(mm, uid)
    d["premium_until"] = (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    _save_mm(mm)
    return True


def _add_extra(mm, uid: int, n: int) -> bool:
    try:
        fn = getattr(mm, "add_extra_requests", None)
        if callable(fn):
            fn(uid, n)
            return True
    except Exception:
        pass
    d = _user_data(mm, uid)
    d["extra_requests"] = int(d.get("extra_requests", 0) or 0) + int(n)
    _save_mm(mm)
    return True


def _requests_left(mm, uid: int):
    try:
        fn = getattr(mm, "get_requests_left", None)
        if callable(fn):
            r = fn(uid)
            if isinstance(r, (list, tuple)) and len(r) == 3:
                return int(r[0]), int(r[1]), int(r[2])
    except Exception:
        pass
    d = _user_data(mm, uid)
    xp = int(d.get("xp", 0) or 0)
    level, *_ = _lvl_progress(xp)
    refs = int(d.get("referrals", 0) or 0)
    bonus = int(d.get("bonus_requests", 0) or 0)
    base = 10 + max(0, level - 1) + refs * 5 + bonus
    if _is_premium(mm, uid):
        base *= 2
    used = int(d.get("daily_requests", 0) or 0)
    if d.get("last_request_date") != datetime.now().strftime("%Y-%m-%d"):
        used = 0
    daily_left = max(0, base - used)
    extra = int(d.get("extra_requests", 0) or 0)
    return daily_left, extra, daily_left + extra


def _check_limit(mm, uid: int, amount: int = 1) -> bool:
    if _is_premium(mm, uid):
        return True
    try:
        fn = getattr(mm, "can_spend", None)
        if callable(fn):
            return bool(fn(uid, amount))
    except Exception:
        pass
    try:
        fn = getattr(mm, "check_and_increment_limit", None)
        if callable(fn):
            try:
                return bool(fn(uid, amount=amount))
            except TypeError:
                return bool(fn(uid))
    except Exception:
        pass
    d = _user_data(mm, uid)
    today = datetime.now().strftime("%Y-%m-%d")
    if d.get("last_request_date") != today:
        d["daily_requests"] = 0
        d["last_request_date"] = today
    daily_left, extra, _ = _requests_left(mm, uid)
    used = int(d.get("daily_requests", 0) or 0)
    if daily_left >= amount:
        d["daily_requests"] = used + amount
        _save_mm(mm)
        return True
    if extra >= amount:
        d["extra_requests"] = extra - amount
        _save_mm(mm)
        return True
    _save_mm(mm)
    return False


def _touch_online(mm, uid: int):
    now = time.time()
    data = _get_setting(mm, ONLINE_KEY, {}) or {}
    if not isinstance(data, dict):
        data = {}
    data[str(uid)] = now
    clean = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < ONLINE_WINDOW:
                clean[str(k)] = float(v or 0)
        except Exception:
            pass
    _set_setting(mm, ONLINE_KEY, clean)


def _online_ids(mm) -> list:
    now = time.time()
    data = _get_setting(mm, ONLINE_KEY, {}) or {}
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


def _is_muted(mm, uid: int) -> bool:
    d = _user_data(mm, uid)
    mu = d.get("muted_until")
    try:
        if mu and float(mu) > time.time():
            return True
    except Exception:
        pass
    if d.get("muted") is True:
        return True
    try:
        fn = getattr(mm, "is_muted", None)
        if callable(fn):
            return bool(fn(uid))
    except Exception:
        pass
    return False


def _set_muted(mm, uid: int, muted: bool, minutes: int = 0):
    d = _user_data(mm, uid)
    if muted:
        minutes = minutes or 60
        d["muted_until"] = time.time() + max(60, minutes * 60)
        d["muted"] = True
    else:
        d["muted_until"] = 0
        d["muted"] = False
        for k in ("mute_until", "muted_at", "mute_expires"):
            d.pop(k, None)
    _save_mm(mm)


def _is_banned(mm, uid: int) -> bool:
    try:
        fn = getattr(mm, "is_banned", None)
        if callable(fn):
            return bool(fn(uid))
    except Exception:
        pass
    return bool(_user_data(mm, uid).get("banned"))


def _set_banned(mm, uid: int, val: bool):
    d = _user_data(mm, uid)
    d["banned"] = bool(val)
    _save_mm(mm)


def _warn(mm, uid: int) -> int:
    d = _user_data(mm, uid)
    d["warns"] = int(d.get("warns", 0) or 0) + 1
    _save_mm(mm)
    return d["warns"]


def _list_mods(mm) -> list:
    s = _get_setting(mm, MODS_KEY, []) or []
    out = set()
    if isinstance(s, list):
        for x in s:
            try:
                out.add(int(x))
            except Exception:
                pass
    mem = getattr(mm, "memory", {}) or {}
    for k, d in mem.items():
        if isinstance(d, dict) and (d.get("moderator") or d.get("is_mod")):
            try:
                out.add(int(k))
            except Exception:
                pass
    out.discard(ADMIN_ID)
    return sorted(out)


def _is_mod(mm, uid: int) -> bool:
    if uid == ADMIN_ID:
        return True
    try:
        if uid in _list_mods(mm):
            return True
    except Exception:
        pass
    d = _user_data(mm, uid)
    return bool(d.get("moderator") or d.get("is_mod"))


def _set_mod(mm, uid: int, enable: bool) -> bool:
    if uid <= 0 or uid == ADMIN_ID:
        return False
    s = set()
    for x in (_get_setting(mm, MODS_KEY, []) or []):
        try:
            s.add(int(x))
        except Exception:
            pass
    if enable:
        s.add(uid)
    else:
        s.discard(uid)
    _set_setting(mm, MODS_KEY, sorted(s))
    d = _user_data(mm, uid)
    d["moderator"] = bool(enable)
    if not enable:
        d.pop("is_mod", None)
    _save_mm(mm)
    return True


def _online_users_info(mm) -> list:
    now = time.time()
    data = _get_setting(mm, ONLINE_KEY, {}) or {}
    if not isinstance(data, dict):
        return []
    out = []
    for k, v in data.items():
        try:
            if now - float(v or 0) > ONLINE_WINDOW:
                continue
            uid = int(k)
            d = _user_data(mm, uid)
            xp = int(d.get("xp", 0) or 0)
            level, *_ = _lvl_progress(xp)
            out.append({
                "uid": uid,
                "name": d.get("name") or f"ID {uid}",
                "level": level,
                "vip": _is_premium(mm, uid),
                "muted": _is_muted(mm, uid),
                "is_admin": uid == ADMIN_ID,
                "is_mod": _is_mod(mm, uid),
            })
        except Exception:
            pass
    out.sort(key=lambda x: (not x["is_admin"], not x["is_mod"], not x["vip"], -x["level"], x["uid"]))
    return out


def _get_shop(mm) -> list:
    cfg = _get_setting(mm, SHOP_KEY, None)
    if isinstance(cfg, list) and cfg:
        return cfg
    return [dict(x) for x in DEFAULT_SHOP]


def _set_shop(mm, items: list) -> bool:
    if not isinstance(items, list) or not items:
        return False
    clean = []
    for it in items:
        if not isinstance(it, dict):
            continue
        clean.append({
            "id": str(it.get("id") or f"it{len(clean)}"),
            "section": str(it.get("section") or "vip"),
            "title": str(it.get("title") or ""),
            "price": str(it.get("price") or ""),
            "days": int(it.get("days") or 0),
            "requests": int(it.get("requests") or 0),
            "badge": str(it.get("badge") or ""),
            "lines": [str(x) for x in (it.get("lines") or []) if str(x).strip()],
        })
    return _set_setting(mm, SHOP_KEY, clean)


def _get_requests(mm) -> list:
    arr = _get_setting(mm, REQ_KEY, []) or []
    return arr if isinstance(arr, list) else []


def _save_requests(mm, arr: list):
    _set_setting(mm, REQ_KEY, arr[-200:])


def _find_item(shop: list, item_id: str):
    for it in shop:
        if str(it.get("id")) == str(item_id):
            return it
    return None


def _grant(mm, uid: int, days: int, reqs: int) -> bool:
    try:
        if days:
            _set_premium(mm, uid, days)
        if reqs:
            _add_extra(mm, uid, reqs)
        return True
    except Exception as e:
        logger.warning(f"grant err: {e}")
        return False


def _add_history(mm, uid: int, role: str, content: str):
    key = f"miniapp_chat_{uid}"
    arr = _get_setting(mm, key, []) or []
    if not isinstance(arr, list):
        arr = []
    arr.append({"role": role, "content": content})
    _set_setting(mm, key, arr[-40:])


def _get_history(mm, uid: int) -> list:
    arr = _get_setting(mm, f"miniapp_chat_{uid}", []) or []
    if isinstance(arr, list):
        out = []
        for m in arr[-50:]:
            if isinstance(m, dict) and m.get("content"):
                out.append({
                    "role": "user" if m.get("role") == "user" else "assistant",
                    "content": str(m.get("content")),
                })
        return out
    return []


def _role_badges(mm, uid: int, vip: bool) -> list:
    b = []
    if uid == ADMIN_ID:
        b.append({"text": "👑 Создатель", "cls": "owner"})
    elif _is_mod(mm, uid):
        b.append({"text": "🛡 Модератор", "cls": "mod"})
    if vip:
        b.append({"text": "💎 VIP", "cls": "vip"})
    if not b:
        b.append({"text": "🎫 Участник", "cls": "free"})
    return b


def _build_profile(mm, uid: int, u: Optional[dict]) -> dict:
    d = _user_data(mm, uid)
    xp = int(d.get("xp", 0) or 0)
    level, prog, step, nxt, pct = _lvl_progress(xp)
    vip = _is_premium(mm, uid)
    refs = int(d.get("referrals", 0) or 0)
    bonus = int(d.get("bonus_requests", 0) or 0)
    used = int(d.get("daily_requests", 0) or 0)
    streak = int(d.get("streak", 0) or 0)
    ach_raw = d.get("achievements") or []
    ach = len(ach_raw) if isinstance(ach_raw, (list, tuple, set)) else int(ach_raw or 0)
    left_daily, extra, total_left = _requests_left(mm, uid)
    base = 10 + max(0, level - 1) + refs * 5 + bonus
    limit_val = base * 2 if vip else base
    us = _user_settings(mm, uid)
    name = ((u or {}).get("first_name") or d.get("name") or f"ID {uid}").strip()
    uname = ((u or {}).get("username") or d.get("username") or "").lstrip("@")
    return {
        "ok": True,
        "uid": uid,
        "name": name,
        "username": uname,
        "rank": _rank(level),
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": step,
        "xp_pct": pct,
        "vip": vip,
        "premium_until": d.get("premium_until") or "",
        "requests_total": total_left,
        "requests_daily": left_daily,
        "requests_extra": extra,
        "used_today": used,
        "limit_val": limit_val,
        "streak": streak,
        "referrals": refs,
        "bonus_requests": bonus,
        "achievements": ach,
        "voice_reply": bool(us.get("voice_reply")),
        "mat": bool(us.get("mat", True)),
        "style": us.get("style", "toxic"),
        "ref_link": f"https://t.me/DonbryiBot?start=ref_{uid}",
        "is_admin": uid == ADMIN_ID,
        "is_mod": _is_mod(mm, uid) and uid != ADMIN_ID,
        "muted": _is_muted(mm, uid),
        "banned": _is_banned(mm, uid),
        "online": len(_online_ids(mm)) or 1,
        "badges": _role_badges(mm, uid, vip),
    }


def get_miniapp_url() -> str:
    u = (os.environ.get("MINIAPP_URL")
         or os.environ.get("RENDER_EXTERNAL_URL")
         or os.environ.get("WEBHOOK_URL")
         or "https://mybot-hvx4.onrender.com").rstrip("/")
    return u if u.endswith("/app") else u + "/app"


HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  --bg:#070710;--card:#121224;--card2:#191932;--card3:#20203e;
  --border:rgba(255,255,255,.09);--border2:rgba(255,255,255,.16);
  --purple:#8b5cf6;--pink:#ec4899;--gold:#fbbf24;--text:#f6f6fd;--muted:#9298b2;
  --ok:#22c55e;--err:#ef4444;--r:16px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent;touch-action:manipulation}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
  overflow:hidden;font-size:14px;line-height:1.35}
body{display:flex;flex-direction:column;height:100vh;
  background:radial-gradient(600px 300px at 10% -10%,rgba(139,92,246,.18),transparent 60%),
    radial-gradient(600px 300px at 110% 110%,rgba(236,72,153,.12),transparent 60%),#070710;}
.topbar{display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:10px 12px;margin:8px 10px 0;border-radius:18px;background:#101022;
  border:1px solid var(--border);flex-shrink:0;z-index:40;contain:content}
.brand{display:flex;align-items:center;gap:7px;font-weight:800;font-size:16px;
  letter-spacing:-.02em;color:#fff;line-height:1.05}
.bolt{color:#a78bfa;font-size:19px}
.pills{display:flex;align-items:center;gap:5px;flex-wrap:wrap;justify-content:flex-end}
.pill{display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:700;
  padding:4px 9px;border-radius:999px;background:#1b1b36;border:1px solid var(--border);
  color:var(--text);white-space:nowrap;max-width:150px;overflow:hidden;text-overflow:ellipsis}
.pill.online{color:#86efac;border-color:rgba(34,197,94,.35);background:rgba(34,197,94,.08)}
.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.45);background:rgba(251,191,36,.1)}
.pill.user{color:#e9d5ff;border-color:rgba(168,85,247,.4);background:rgba(168,85,247,.1)}
.dot{width:7px;height:7px;border-radius:50%;background:var(--ok)}
.content{flex:1;overflow-y:auto;padding:10px 10px 142px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}
.content::-webkit-scrollbar{width:0}
.page{display:none;max-width:600px;margin:0 auto;animation:pageIn .15s ease}
.page.active{display:block}
@keyframes pageIn{from{opacity:.4;transform:translateY(5px)}to{opacity:1;transform:none}}
.card{background:var(--card);border:1px solid var(--border);border-radius:var(--r);
  padding:13px;margin-bottom:10px;contain:content}
.card-title{display:flex;align-items:center;gap:6px;font-size:11px;font-weight:800;
  color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:10px}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.muted{color:var(--muted);font-size:12px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.stat{background:var(--card2);border:1px solid var(--border);border-radius:13px;padding:11px;min-width:0}
.stat .l{font-size:11px;color:var(--muted);font-weight:600}
.stat .v{font-size:20px;font-weight:800;margin-top:2px;color:#fff;letter-spacing:-.02em}
.stat .s{font-size:10px;color:var(--muted);margin-top:1px}
button{border:0;border-radius:12px;padding:10px 12px;font-size:13px;font-weight:700;
  color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;align-items:center;
  justify-content:center;gap:6px;font-family:inherit;transition:transform .08s ease}
button:active{transform:scale(.97)}
button.primary{background:linear-gradient(135deg,#7c3aed,#ec4899)}
button.gold{background:linear-gradient(135deg,#f59e0b,#ec4899)}
button.ok{background:#166534;border:1px solid rgba(34,197,94,.35)}
button.danger{background:#7f1d1d;border:1px solid rgba(239,68,68,.35)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
button.wide{width:100%}
button:disabled{opacity:.5;pointer-events:none}
input,textarea{width:100%;background:#0b0b19;color:var(--text);border:1px solid var(--border);
  border-radius:11px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit}
input:focus,textarea:focus{border-color:#a78bfa}
textarea{min-height:64px;resize:vertical}
.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;
  padding:2px 7px;border-radius:999px;border:1px solid var(--border);vertical-align:middle;line-height:1.2}
.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}
.badge.owner{color:#fde68a;background:rgba(251,191,36,.15);border-color:rgba(251,191,36,.55)}
.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.4)}
.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}
.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}
.badge.free{color:#cbd5e1;background:rgba(148,163,184,.12)}
.bar{height:9px;background:#222242;border-radius:999px;overflow:hidden;margin:9px 0 5px}
.bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#8b5cf6,#ec4899);transition:width .3s ease}
.switch{width:44px;height:25px;border-radius:999px;background:#25254a;position:relative;
  cursor:pointer;flex:0 0 44px;border:1px solid var(--border)}
.switch.on{background:#7c3aed;border-color:transparent}
.switch::after{content:"";position:absolute;top:2px;left:2px;width:19px;height:19px;border-radius:50%;
  background:#fff;transition:transform .15s}
.switch.on::after{transform:translateX(19px)}
.chip{display:inline-flex;align-items:center;gap:5px;padding:7px 11px;border-radius:999px;
  background:#1b1b36;border:1px solid var(--border);font-size:11.5px;font-weight:700;
  color:#cbd5e1;cursor:pointer;white-space:nowrap}
.chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}
.chips{display:flex;gap:6px;overflow-x:auto;padding:2px 0 8px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}
.chat-list{display:flex;flex-direction:column;gap:10px}
.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}
.msg-row.user{flex-direction:row-reverse}
.avatar{width:30px;height:30px;border-radius:50%;background:linear-gradient(135deg,#7c3aed,#ec4899);
  display:flex;align-items:center;justify-content:center;font-size:14px;flex:0 0 30px}
.msg{max-width:82%;padding:10px 13px;border-radius:16px;font-size:14px;line-height:1.45;
  white-space:pre-wrap;word-break:break-word}
.msg.user{background:#5b21b6;border-bottom-right-radius:4px}
.msg.bot{background:var(--card2);border:1px solid var(--border);border-bottom-left-radius:4px}
.g-msg{background:var(--card2);border:1px solid var(--border);border-radius:14px;
  padding:11px 12px;margin-bottom:8px;contain:content}
.g-msg.me{border-color:rgba(139,92,246,.5);background:#1c1735}
.g-head{display:flex;justify-content:space-between;gap:7px;margin-bottom:5px}
.g-user{display:flex;align-items:center;gap:8px;min-width:0}
.g-avatar{width:32px;height:32px;border-radius:50%;flex:0 0 32px;display:flex;align-items:center;
  justify-content:center;font-weight:800;font-size:13px;background:linear-gradient(135deg,#6d28d9,#9333ea)}
.g-name{font-weight:800;font-size:12.5px;display:flex;gap:4px;align-items:center;flex-wrap:wrap}
.g-time{color:var(--muted);font-size:10px}
.g-text{font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px;padding-top:8px;border-top:1px dashed rgba(255,255,255,.1)}
.nav{position:fixed;left:10px;right:10px;bottom:8px;height:58px;background:#101022;
  border:1px solid var(--border);border-radius:19px;display:flex;z-index:50}
.nav-btn{flex:1;background:none;border:0;color:var(--muted);font-size:10px;font-weight:700;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;padding:0;border-radius:15px;position:relative}
.nav-btn.active{color:#fff}
.nav-btn.active::before{content:"";position:absolute;top:4px;width:22px;height:3px;border-radius:999px;
  background:linear-gradient(90deg,#8b5cf6,#ec4899)}
.nav-btn .ic{font-size:19px;line-height:1}
.input-bar{position:fixed;left:10px;right:10px;bottom:72px;background:#13132a;border:1px solid var(--border);
  border-radius:16px;padding:6px 8px;display:none;gap:6px;align-items:flex-end;z-index:45}
.input-bar.show{display:flex}
.input-bar textarea{min-height:38px;max-height:100px;border:0;background:#1e1e3a}
.overlay{position:fixed;inset:0;background:rgba(0,0,0,.8);z-index:200;display:none;align-items:flex-end;justify-content:center}
.overlay.show{display:flex}
.sheet{background:#111124;border:1px solid var(--border2);border-radius:22px 22px 0 0;width:100%;
  max-width:600px;max-height:90vh;overflow-y:auto;padding:14px 12px 24px;-webkit-overflow-scrolling:touch}
.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;font-size:16px;font-weight:800}
.drag{width:40px;height:4px;border-radius:999px;background:rgba(255,255,255,.22);margin:0 auto 10px}
.shop-hero{display:flex;align-items:center;gap:12px;padding:13px;border-radius:16px;
  background:linear-gradient(135deg,rgba(251,191,36,.16),rgba(236,72,153,.13),rgba(139,92,246,.16));
  border:1px solid rgba(251,191,36,.38);margin-bottom:12px}
.shop-hero-icon{width:48px;height:48px;border-radius:13px;flex:0 0 48px;
  background:linear-gradient(135deg,#fbbf24,#ec4899);display:flex;align-items:center;justify-content:center;font-size:23px}
.shop-sec-title{font-size:11px;font-weight:800;color:#94a3b8;letter-spacing:.06em;margin:12px 0 8px;text-transform:uppercase}
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}
.shop-card{background:#191932;border:1px solid rgba(251,191,36,.32);border-radius:15px;padding:11px;
  display:flex;flex-direction:column;gap:5px;position:relative}
.shop-card.req{border-color:rgba(139,92,246,.35);align-items:center;text-align:center;padding:12px 6px}
.shop-card .price{font-size:11px;font-weight:800;color:#fde68a;background:rgba(251,191,36,.16);
  padding:2px 7px;border-radius:6px;align-self:flex-start}
.shop-card .title{font-size:14px;font-weight:800}
.shop-card .desc{font-size:11px;color:#cbd5e1;line-height:1.38;white-space:pre-line}
.shop-card .buy{margin-top:auto;width:100%;padding:8px;font-size:12px;border-radius:10px;
  background:linear-gradient(135deg,#f59e0b,#ec4899);font-weight:800}
.shop-card.req .big{font-size:19px;font-weight:900;color:#a78bfa}
.shop-card.req .buy{background:linear-gradient(135deg,#7c3aed,#ec4899)}
.adm-tabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}
.adm-tab{padding:6px 11px;border-radius:999px;background:#1e1e3a;border:1px solid var(--border);
  font-size:11px;font-weight:700;color:#cbd5e1;cursor:pointer}
.adm-tab.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent}
.row-item{background:var(--card2);border:1px solid var(--border);border-radius:12px;
  padding:9px 11px;margin-bottom:7px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.row-item .info{min-width:0;flex:1}
.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.row-item .sub{font-size:10.5px;color:var(--muted);margin-top:2px}
.editor-item{background:var(--card2);border:1px solid var(--border);border-radius:13px;padding:10px;margin-bottom:9px}
.editor-item label{display:block;font-size:10px;color:var(--muted);font-weight:800;margin:6px 0 3px;text-transform:uppercase}
.toast{display:none;position:fixed;left:50%;bottom:142px;transform:translateX(-50%);
  background:#1f1f3a;color:#fff;padding:10px 16px;border-radius:14px;font-size:13px;font-weight:800;
  border:1px solid rgba(139,92,246,.55);z-index:400;max-width:90%;text-align:center}
.toast.show{display:block}
@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand"><span class="bolt">⚡</span><span>Добрый<br>Дон</span></div>
  <div class="pills">
    <div class="pill online"><span class="dot"></span><span id="onlineCount">0</span></div>
    <div class="pill vip" id="vipPill">💎 VIP</div>
    <div class="pill user" id="userPill">👤 загрузка...</div>
  </div>
</div>

<div class="content" id="content">
  <div class="page active" id="page-chat">
    <div class="chips">
      <button class="chip" onclick="quickAsk('Погода в Минске')">🌤 Погода</button>
      <button class="chip" onclick="quickAsk('Курс биткоина')">💲 Биткоин</button>
      <button class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</button>
      <button class="chip" onclick="clearChat()">🧹 Очистить</button>
    </div>
    <div class="chat-list" id="chatList"></div>
  </div>

  <div class="page" id="page-global">
    <div class="card" style="padding:10px 12px;margin-bottom:10px">
      <div class="row">
        <b style="font-size:14px">🌐 Глобальный чат</b>
        <span class="muted" id="globalOnlineTxt">Онлайн: 0</span>
      </div>
    </div>
    <div id="globalList"></div>
  </div>

  <div class="page" id="page-images">
    <div class="card">
      <div class="card-title">🎨 Генератор картинок</div>
      <textarea id="imgPrompt" placeholder="Опиши картинку: кот в космосе, киберпанк Минск..."></textarea>
      <div class="chips" style="margin-top:8px">
        <div class="chip" onclick="setPrompt('Кот в космосе, неон, киберпанк')">🐱 Кот</div>
        <div class="chip" onclick="setPrompt('Ночной Минск, дождь, неон, cinematic')">🌃 Минск</div>
        <div class="chip" onclick="setPrompt('Дерзкий гопник в очках, стиль GTA')">🧢 GTA</div>
      </div>
      <button class="primary wide" style="margin-top:9px" id="genBtn" onclick="generateImage()">✨ Сгенерировать</button>
      <div id="imgResult" style="margin-top:10px"></div>
    </div>
  </div>

  <div class="page" id="page-profile">
    <div id="profileBox"></div>
  </div>

  <div class="page" id="page-settings">
    <div id="settingsBox"></div>
    <div id="adminBox"></div>
  </div>
</div>

<div class="input-bar" id="chatBar">
  <textarea id="chatInput" rows="1" placeholder="Напиши сообщение..."></textarea>
  <button class="primary sm" onclick="sendChat()">➤</button>
</div>

<div class="input-bar" id="globalBar">
  <textarea id="globalInput" rows="1" placeholder="Сообщение в глобальный..."></textarea>
  <button class="primary sm" onclick="sendGlobal()">➤</button>
</div>

<div class="nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><span class="ic">💬</span><span>Чат</span></button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><span class="ic">🌐</span><span>Глобал</span></button>
  <button class="nav-btn" data-tab="images" onclick="switchTab('images')"><span class="ic">🎨</span><span>Картинки</span></button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><span class="ic">👤</span><span>Профиль</span></button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><span class="ic">⚙️</span><span>Настройки</span></button>
</div>

<div class="overlay" id="shopModal">
  <div class="sheet" id="shopBody"></div>
</div>

<div class="overlay" id="editorModal">
  <div class="sheet" id="editorBody"></div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

const S = {
  profile: null, tab: 'chat', messages: [], global: [], shop: [], requests: [],
  editorTab: 'products', sending: false, _chatSig: '', _profileSig: '',
  _loadingChat: false, _loadingGlobal: false, _loadingProfile: false,
};

function $(id){ return document.getElementById(id); }
function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }

let _toastTimer = null;
function toast(msg){
  const el = $('toast');
  if (!el) return;
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(_toastTimer);
  _toastTimer = setTimeout(() => el.classList.remove('show'), 2300);
}

async function api(path, opts){
  opts = opts || {};
  let ctrl = null, timer = null;
  try {
    ctrl = new AbortController();
    timer = setTimeout(() => { try{ ctrl.abort(); }catch(e){} }, 18000);
  } catch(e){}
  try {
    const r = await fetch(path, {
      method: opts.method || 'GET',
      headers: Object.assign({
        'Content-Type':'application/json',
        'X-Telegram-Init-Data': tg && tg.initData ? tg.initData : ''
      }, opts.headers || {}),
      body: opts.body,
      signal: ctrl ? ctrl.signal : undefined
    });
    if (timer) clearTimeout(timer);
    const ct = (r.headers.get('content-type') || '').toLowerCase();
    if (ct.includes('application/json')) {
      const j = await r.json().catch(()=>({ok:false, error:'JSON error'}));
      if (!r.ok && !j.error) j.error = 'HTTP ' + r.status;
      return j;
    }
    const txt = await r.text().catch(()=> '');
    try {
      const j = JSON.parse(txt);
      if (j && typeof j === 'object') return j;
    } catch(e){}
    return {ok:false, error: (txt || ('HTTP ' + r.status)).slice(0, 140)};
  } catch(e) {
    if (timer) clearTimeout(timer);
    return {ok:false, error: e && e.name === 'AbortError' ? 'Таймаут' : 'Сеть'};
  }
}

function setUserPill(text, cls){
  const el = $('userPill');
  if (!el) return;
  el.textContent = text;
  el.className = 'pill user' + (cls ? ' ' + cls : '');
}

function renderTop(){
  const p = S.profile;
  if (!p) return;
  const o = $('onlineCount'); if (o) o.textContent = p.online || 1;
  const vp = $('vipPill');
  if (vp) {
    vp.textContent = p.vip ? '💎 VIP' : ('⭐ Ур.' + p.level);
    vp.classList.toggle('vip', !!p.vip);
  }
  let label = '👤 ' + (p.name || ('ID ' + p.uid));
  if (p.is_admin) label = '👑 ' + (p.name || 'Создатель');
  else if (p.is_mod) label = '🛡 ' + (p.name || 'Модератор');
  setUserPill(label);
}

function switchTab(tab){
  S.tab = tab;
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  const pg = $('page-' + tab);
  if (pg) pg.classList.add('active');
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  const cb = $('chatBar'), gb = $('globalBar');
  if (cb) cb.classList.toggle('show', tab === 'chat');
  if (gb) gb.classList.toggle('show', tab === 'global');
  if (tab === 'chat') loadChat();
  else if (tab === 'global') loadGlobal(true);
  else if (tab === 'profile') { if (S.profile) renderProfile(); else loadProfile(true); }
  else if (tab === 'settings') renderSettingsTab();
}

async function loadProfile(force){
  if (S._loadingProfile && !force) return;
  S._loadingProfile = true;
  try {
    const res = await api('/api/profile');
    if (!res || res.error){
      setUserPill('👤 ' + ((res && res.error) ? res.error.slice(0,14) : 'ошибка'));
      return;
    }
    const sig = JSON.stringify(res);
    const changed = sig !== S._profileSig;
    S.profile = res;
    S._profileSig = sig;
    renderTop();
    if (changed){
      if (S.tab === 'profile') renderProfile();
      if (S.tab === 'settings') renderSettingsTab();
    }
  } finally { S._loadingProfile = false; }
}

async function loadChat(force){
  if (S._loadingChat && !force) return;
  S._loadingChat = true;
  try {
    const res = await api('/api/chat/history');
    if (!res || res.error) return;
    const msgs = res.messages || [];
    const last = msgs[msgs.length-1] || null;
    const sig = msgs.length + '|' + (last ? last.role + ':' + (last.content||'').slice(0,40) : '');
    const changed = sig !== S._chatSig;
    S.messages = msgs;
    if (!changed && $('chatList').children.length) return;
    S._chatSig = sig;
    renderChat();
  } finally { S._loadingChat = false; }
}

function makeChatRow(m){
  const row = document.createElement('div');
  if (m.role === 'user'){
    row.className = 'msg-row user';
    const msg = document.createElement('div');
    msg.className = 'msg user';
    msg.textContent = m.content || '';
    row.appendChild(msg);
  } else {
    row.className = 'msg-row';
    const av = document.createElement('div');
    av.className = 'avatar';
    av.textContent = '⚡';
    const msg = document.createElement('div');
    msg.className = 'msg bot';
    msg.textContent = m.content || '';
    row.appendChild(av);
    row.appendChild(msg);
  }
  return row;
}

function renderChat(){
  const box = $('chatList');
  if (!S.messages.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>';
    return;
  }
  const frag = document.createDocumentFragment();
  S.messages.forEach(m => frag.appendChild(makeChatRow(m)));
  box.innerHTML = '';
  box.appendChild(frag);
  const c = $('content'); if (c) c.scrollTop = c.scrollHeight;
}

function appendChatMessage(m){
  const box = $('chatList');
  const first = box.firstElementChild;
  if (first && first.classList && first.classList.contains('card')){
    box.innerHTML = '';
  }
  box.appendChild(makeChatRow(m));
  const c = $('content'); if (c) c.scrollTop = c.scrollHeight;
}

function clearChat(){ S.messages = []; S._chatSig = ''; renderChat(); }
function quickAsk(t){
  const inp = $('chatInput');
  if (!inp) return;
  inp.value = t;
  sendChat();
}

async function sendChat(){
  if (S.sending) return;
  const inp = $('chatInput');
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  S.sending = true;
  S.messages.push({role:'user', content:text});
  appendChatMessage({role:'user', content:text});
  try {
    const res = await api('/api/chat', {method:'POST', body: JSON.stringify({text: text})});
    const reply = res && res.reply;
    if (reply){
      S.messages.push({role:'assistant', content: reply});
      appendChatMessage({role:'assistant', content: reply});
      const last = S.messages[S.messages.length-1];
      S._chatSig = S.messages.length + '|' + (last ? last.role + ':' + (last.content||'').slice(0,40) : '');
    } else if (res && res.error) toast(res.error);
    else toast('Пустой ответ');
  } catch(e){ toast('Ошибка сети'); }
  S.sending = false;
}

async function loadGlobal(force){
  if (S._loadingGlobal && !force) return;
  S._loadingGlobal = true;
  try {
    const res = await api('/api/global/messages');
    if (!res || res.error) return;
    const list = res.messages || [];
    const onlineTxt = 'Онлайн: ' + (res.online || 1);
    const oe = $('globalOnlineTxt');
    if (oe && oe.textContent !== onlineTxt) oe.textContent = onlineTxt;
    const old = S.global;
    const samePrefix = list.length >= old.length && old.every((m,i) =>
      list[i] && list[i].ts === m.ts && list[i].text === m.text && list[i].uid === m.uid
    );
    const attrChanged = old.some((m,i) => {
      const n = list[i];
      return n && (n.warns !== m.warns || n.muted !== m.muted);
    });
    if (samePrefix && list.length === old.length && !attrChanged) return;
    S.global = list;
    if (samePrefix && !attrChanged && list.length - old.length <= 5){
      for (let i = old.length; i < list.length; i++) appendGlobalMessage(list[i]);
    } else {
      renderGlobal();
    }
  } finally { S._loadingGlobal = false; }
}

function buildGlobalItem(m){
  const my = S.profile ? S.profile.uid : 0;
  const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);
  const me = m.uid === my ? ' me' : '';
  const wrap = document.createElement('div');
  wrap.className = 'g-msg' + me;
  const badges = (m.badges || []).map(b =>
    '<span class="badge ' + esc(b.cls || '') + '">' + esc(b.text) + '</span>'
  ).join('');
  const warn = m.warns ? '<span class="badge warn">⚠ ' + m.warns + '</span>' : '';
  const mute = m.muted ? '<span class="badge ban">🔇 мут</span>' : '';
  const timeStr = new Date((m.ts || 0) * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
  const initial = esc(((m.name || '?')[0] || '?').toUpperCase());
  let modBar = '';
  if (canMod && m.uid !== my && m.uid !== 7516994147){
    const u = m.uid;
    modBar =
      '<div class="mod-bar">' +
        '<button class="xs" onclick="modAction(\'warn\',' + u + ')">⚠ Варн</button>' +
        (m.muted
          ? '<button class="xs ok" onclick="modAction(\'unmute\',' + u + ')">🔊 Снять мут</button>'
          : '<button class="xs danger" onclick="modAction(\'mute\',' + u + ', 10)">🔇 Мут 10м</button>') +
        '<button class="xs danger" onclick="modAction(\'mute\',' + u + ', 1440)">🔇 1д</button>' +
        '<button class="xs" onclick="modAction(\'ban\',' + u + ')">🚫 Бан</button>' +
      '</div>';
  }
  wrap.innerHTML =
    '<div class="g-head"><div class="g-user">' +
      '<div class="g-avatar">' + initial + '</div>' +
      '<div><div class="g-name">' + esc(m.name || 'Гость') + badges + warn + mute + '</div>' +
      '<div class="g-time">' + timeStr + '</div>' +
      '</div></div></div>' +
    '<div class="g-text">' + esc(m.text || '') + '</div>' +
    modBar;
  return wrap;
}

function renderGlobal(){
  const box = $('globalList');
  if (!S.global.length){
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>';
    return;
  }
  const frag = document.createDocumentFragment();
  S.global.forEach(m => frag.appendChild(buildGlobalItem(m)));
  box.innerHTML = '';
  box.appendChild(frag);
}

function appendGlobalMessage(m){
  const box = $('globalList');
  const first = box.firstElementChild;
  if (first && first.classList && first.classList.contains('card')){
    box.innerHTML = '';
  }
  box.appendChild(buildGlobalItem(m));
  const c = $('content');
  if (c){
    const nearBottom = c.scrollHeight - c.scrollTop - c.clientHeight < 200;
    if (nearBottom) c.scrollTop = c.scrollHeight;
  }
}

async function modAction(action, uid, minutes){
  const res = await api('/api/global/action', {
    method:'POST',
    body: JSON.stringify({action: action, uid: uid, minutes: minutes || 0})
  });
  toast((res && (res.message || res.error)) || (res && res.ok ? 'Готово' : 'Ошибка'));
  if (res && res.ok){
    if (S.tab === 'global') loadGlobal(true);
    if (S.tab === 'settings') renderSettingsTab();
  }
}

async function sendGlobal(){
  const inp = $('globalInput');
  const text = inp.value.trim();
  if (!text) return;
  inp.value = '';
  const res = await api('/api/global/send', {method:'POST', body: JSON.stringify({text: text})});
  if (res && res.ok) loadGlobal(true);
  else toast((res && res.error) || 'Ошибка');
}

function setPrompt(p){ $('imgPrompt').value = p; }

async function generateImage(){
  const prompt = $('imgPrompt').value.trim();
  if (!prompt){ toast('Опиши картинку'); return; }
  const btn = $('genBtn');
  btn.disabled = true; btn.textContent = '⏳ Рисую...';
  const res = await api('/api/image', {method:'POST', body: JSON.stringify({prompt: prompt})});
  if (res && res.url){
    $('imgResult').innerHTML = '<img decoding="async" loading="lazy" src="' + esc(res.url) + '" style="width:100%;border-radius:13px;margin-top:8px">';
  } else toast((res && res.error) || 'Не удалось');
  btn.disabled = false; btn.textContent = '✨ Сгенерировать';
}

function renderProfile(){
  const p = S.profile;
  if (!p) return;
  const vipBadge = p.vip ? '<span class="badge vip">💎 VIP</span>' : '<span class="badge free">🎫 Участник</span>';
  $('profileBox').innerHTML =
    '<div class="card">' +
      '<div class="row" style="margin-bottom:6px"><div><b style="font-size:16px">' + esc(p.name) + '</b> ' + vipBadge + '</div>' +
      '<span class="muted">' + esc(p.rank) + '</span></div>' +
      '<div class="bar"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row" style="font-size:11px;color:var(--muted)"><span>Ур. ' + p.level + '</span><span>' + p.xp_prog + '/' + p.xp_need + ' XP</span></div>' +
      '<div class="grid2" style="margin-top:10px">' +
        '<div class="stat"><div class="l">📈 Запросов</div><div class="v">' + p.requests_total + '</div><div class="s">из ' + p.limit_val + ' в день</div></div>' +
        '<div class="stat"><div class="l">🔥 Стрик</div><div class="v">' + p.streak + '</div><div class="s">дней подряд</div></div>' +
        '<div class="stat"><div class="l">👥 Рефералы</div><div class="v">' + p.referrals + '</div><div class="s">+' + (p.referrals * 5) + ' к лимиту</div></div>' +
        '<div class="stat"><div class="l">🎖 Ачивки</div><div class="v">' + p.achievements + '</div><div class="s">открыто</div></div>' +
        '<div class="stat" style="grid-column:span 2"><div class="l">🎰 Рулетка</div><div class="v">' + (p.bonus_requests || 0) + '</div><div class="s">бонус к дневному лимиту</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;margin-top:10px">' +
        '<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>' +
        '<button class="primary wide" onclick="openShop()">🛒 VIP Магазин & Запросы</button>' +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🎟️ Промокод</div>' +
      '<div style="display:flex;gap:6px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>' +
      '<div style="font-size:12px;word-break:break-all;background:#0b0b19;padding:9px;border-radius:10px;border:1px solid var(--border)">' + esc(p.ref_link) + '</div>' +
      '<button class="sm" style="margin-top:8px" onclick="copyRef()">📋 Скопировать</button>' +
    '</div>';
}

async function spinRoulette(){
  const res = await api('/api/roulette', {method:'POST', body: JSON.stringify({})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) loadProfile(true);
}

async function applyPromo(){
  const code = $('promoInput').value.trim();
  if (!code) return;
  const res = await api('/api/promo', {method:'POST', body: JSON.stringify({code: code})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok){ $('promoInput').value = ''; loadProfile(true); }
}

function copyRef(){
  if (!S.profile) return;
  try {
    navigator.clipboard.writeText(S.profile.ref_link);
    toast('Скопировано');
  } catch(e){ toast('Не удалось скопировать'); }
}

function renderSettingsTab(){
  const p = S.profile;
  const box = $('settingsBox');
  const adminBox = $('adminBox');
  if (!p){
    box.innerHTML = '<div class="card"><div class="muted">Загрузка...</div></div>';
    adminBox.innerHTML = '';
    return;
  }
  box.innerHTML =
    '<div class="card"><div class="card-title">⚙️ Настройки стиля</div>' +
      '<div class="row" style="margin-bottom:8px"><div>🔊 Голосовые ответы</div>' +
      '<div class="switch ' + (p.voice_reply ? 'on' : '') + '" onclick="toggleSetting(\'voice_reply\')"></div></div>' +
      '<div class="row" style="margin-bottom:8px"><div>🤬 Маты</div>' +
      '<div class="switch ' + (p.mat ? 'on' : '') + '" onclick="toggleSetting(\'mat\')"></div></div>' +
      '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">' +
        '<div class="chip ' + (p.style === 'toxic' ? 'active' : '') + '" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>' +
        '<div class="chip ' + (p.style === 'friendly' ? 'active' : '') + '" onclick="setStyle(\'friendly\')">🙂 Дружелюбный</div>' +
        '<div class="chip ' + (p.style === 'short' ? 'active' : '') + '" onclick="setStyle(\'short\')">⚡ Короткий</div>' +
      '</div>' +
      '<button class="primary wide" style="margin-top:10px" onclick="openShop()">🛒 VIP Магазин & Запросы</button>' +
    '</div>';
  if (!p.is_admin && !p.is_mod){
    adminBox.innerHTML = '';
    return;
  }
  renderAdminPanel();
}

async function renderAdminPanel(){
  const p = S.profile;
  const adminBox = $('adminBox');
  if (!p || (!p.is_admin && !p.is_mod)){ adminBox.innerHTML = ''; return; }
  const res = await api('/api/admin/overview');
  if (!res || res.error){
    adminBox.innerHTML = '<div class="card"><div class="muted">' + esc((res && res.error) || 'Ошибка') + '</div></div>';
    return;
  }
  let modsHtml = '';
  if (p.is_admin){
    const mr = await api('/api/admin/moderators');
    const mods = (mr && mr.moderators) || [];
    modsHtml = '<div class="card"><div class="card-title">👮 Модераторы</div>' +
      '<div style="display:flex;gap:6px;margin-bottom:8px">' +
        '<input id="modUid" placeholder="ID пользователя" style="flex:1">' +
        '<button class="primary sm" onclick="setMod(true)">Выдать</button>' +
        '<button class="danger sm" onclick="setMod(false)">Снять</button>' +
      '</div>' +
      (mods.length ? mods.map(u => '<div class="row-item"><span>ID ' + u + '</span>' +
        '<button class="xs danger" onclick="setModUid(' + u + ', false)">Снять</button></div>').join('')
        : '<div class="muted">Модераторов пока нет</div>') +
      '</div>';
  }
  const onlineHtml = (res.online_users || []).map(u =>
    '<div class="row-item">' +
      '<div class="info"><div class="name">' + esc(u.name) + ' <span class="muted">ID ' + u.uid + '</span>' +
      (u.vip ? ' <span class="badge vip">VIP</span>' : '') +
      (u.muted ? ' <span class="badge ban">🔇 мут</span>' : '') + '</div>' +
      '<div class="sub">Ур. ' + u.level + (u.is_admin ? ' · 👑' : (u.is_mod ? ' · 🛡' : '')) + '</div></div>' +
      '<div style="display:flex;gap:5px">' +
        (u.muted
          ? '<button class="xs ok" onclick="modAction(\'unmute\',' + u.uid + ')">🔊 Снять</button>'
          : '<button class="xs danger" onclick="modAction(\'mute\',' + u.uid + ', 60)">🔇 Мут</button>') +
      '</div>' +
    '</div>'
  ).join('') || '<div class="muted" style="text-align:center;padding:12px">Никого онлайн</div>';

  adminBox.innerHTML =
    '<div class="card"><div class="card-title">👑 Админ-панель</div>' +
      '<div class="grid2">' +
        '<div class="stat"><div class="l">👥 Юзеров</div><div class="v">' + (res.users || 0) + '</div></div>' +
        '<div class="stat"><div class="l">💎 VIP</div><div class="v">' + (res.vip || 0) + '</div></div>' +
        '<div class="stat"><div class="l">📈 Сегодня</div><div class="v">' + (res.requests_today || 0) + '</div></div>' +
        '<div class="stat"><div class="l">⚡ Онлайн</div><div class="v">' + (res.online || 0) + '</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:8px;margin-top:10px">' +
        (p.is_admin ? '<button class="primary wide" onclick="openShopEditor(\'products\')">✏️ Редактировать магазин</button>' : '') +
        (p.is_admin ? '<button class="gold wide" onclick="openShopEditor(\'requests\')">📥 Заявки (' + (res.pending_requests || 0) + ')</button>' : '') +
      '</div>' +
    '</div>' +
    modsHtml +
    '<div class="card"><div class="card-title">🟢 Онлайн</div>' + onlineHtml + '</div>';
}

async function toggleSetting(key){
  if (!S.profile) return;
  S.profile[key] = !S.profile[key];
  await api('/api/settings', {method:'POST', body: JSON.stringify({[key]: S.profile[key]})});
  renderSettingsTab();
}

async function setStyle(style){
  if (!S.profile) return;
  S.profile.style = style;
  await api('/api/settings', {method:'POST', body: JSON.stringify({style: style})});
  toast('Стиль: ' + style);
  renderSettingsTab();
}

async function setMod(enable){
  const el = $('modUid');
  const uid = parseInt((el && el.value || '').trim(), 10);
  if (!uid){ toast('Введи ID'); return; }
  await setModUid(uid, enable);
  if (el) el.value = '';
}

async function setModUid(uid, enable){
  const res = await api('/api/admin/moderators/set', {
    method:'POST', body: JSON.stringify({uid: uid, enable: !!enable})
  });
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) renderAdminPanel();
}

function openShop(){
  $('shopModal').classList.add('show');
  loadShop();
}
function closeShop(){ $('shopModal').classList.remove('show'); }

async function loadShop(){
  const res = await api('/api/shop');
  S.shop = (res && res.items) || [];
  renderShop();
}

function cardVip(it){
  return '<div class="shop-card">' +
    '<div style="display:flex;justify-content:space-between;gap:4px">' +
      '<span class="price">' + esc(it.price) + '</span>' +
      (it.badge ? '<span class="badge vip">' + esc(it.badge) + '</span>' : '') +
    '</div>' +
    '<div class="title">' + esc(it.title) + '</div>' +
    '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
    '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">💎 Купить</button>' +
  '</div>';
}

function cardReq(it){
  return '<div class="shop-card req">' +
    '<div class="big">' + esc(it.title) + '</div>' +
    '<div class="price">' + esc(it.price) + '</div>' +
    '<div class="desc">' + esc((it.lines || []).join('\n')) + '</div>' +
    '<button class="buy" onclick="buyItem(\'' + esc(it.id) + '\')">Купить</button>' +
  '</div>';
}

function renderShop(){
  const vip = S.shop.filter(i => i.section === 'vip');
  const req = S.shop.filter(i => i.section !== 'vip');
  let html = '<div class="drag"></div>' +
    '<div class="sheet-head"><span>🛒 VIP Магазин</span>' +
    '<button class="sm" onclick="closeShop()">Закрыть</button></div>' +
    '<div class="shop-hero"><div class="shop-hero-icon">💎</div>' +
    '<div><div style="font-weight:800;font-size:15px">VIP Пропуск &amp; Запросы</div>' +
    '<div style="font-size:11px;color:#cbd5e1;margin-top:2px">👑 Выдача после подтверждения заявки</div></div></div>' +
    '<div class="shop-sec-title">👑 VIP ПРОПУСК (БЕЗЛИМИТ + X2 XP)</div>' +
    '<div class="shop-grid">' + vip.map(cardVip).join('') + '</div>' +
    '<div class="shop-sec-title">⚡ ДОП. ЗАПРОСЫ (НАВСЕГДА)</div>' +
    '<div class="shop-grid req">' + req.map(cardReq).join('') + '</div>';
  $('shopBody').innerHTML = html;
}

async function buyItem(id){
  const res = await api('/api/shop/buy', {method:'POST', body: JSON.stringify({id: id})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) closeShop();
}

function openShopEditor(tab){
  S.editorTab = tab || 'products';
  $('editorModal').classList.add('show');
  loadEditor();
}
function closeEditor(){ $('editorModal').classList.remove('show'); }

async function loadEditor(){
  const body = $('editorBody');
  body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>🛒 Редактор магазина</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' +
    '<div class="muted" style="text-align:center;padding:20px">Загрузка...</div>';
  if (S.editorTab === 'products'){
    const res = await api('/api/shop');
    S.shop = (res && res.items) || [];
    renderEditorProducts();
  } else {
    const res = await api('/api/shop/requests');
    S.requests = (res && res.requests) || [];
    renderEditorRequests();
  }
}

function editorTabsHtml(){
  const reqCount = S.requests ? S.requests.length : 0;
  return '<div class="adm-tabs">' +
    '<div class="adm-tab ' + (S.editorTab === 'products' ? 'active' : '') + '" onclick="editorSwitch(\'products\')">Товары</div>' +
    '<div class="adm-tab ' + (S.editorTab === 'requests' ? 'active' : '') + '" onclick="editorSwitch(\'requests\')">Заявки (' + reqCount + ')</div>' +
  '</div>';
}

function editorSwitch(tab){
  S.editorTab = tab;
  loadEditor();
}

function renderEditorProducts(){
  const body = $('editorBody');
  let html = '<div class="drag"></div><div class="sheet-head"><span>🛒 Редактор магазина</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' + editorTabsHtml();
  html += S.shop.map(it =>
    '<div class="editor-item" data-id="' + esc(it.id) + '" data-section="' + esc(it.section || 'vip') + '">' +
      '<label>Название</label><input class="f-title" value="' + esc(it.title || '') + '">' +
      '<label>Цена</label><input class="f-price" value="' + esc(it.price || '') + '">' +
      '<label>Бейдж</label><input class="f-badge" value="' + esc(it.badge || '') + '">' +
      '<div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:5px">' +
        '<div><label>Дней VIP</label><input class="f-days" type="number" value="' + (it.days || 0) + '"></div>' +
        '<div><label>Запросов</label><input class="f-req" type="number" value="' + (it.requests || 0) + '"></div>' +
      '</div>' +
      '<label>Описание (по строке)</label><textarea class="f-lines">' + esc((it.lines || []).join('\n')) + '</textarea>' +
    '</div>'
  ).join('');
  html += '<button class="primary wide" onclick="saveShop()">💾 Сохранить изменения</button>';
  body.innerHTML = html;
}

async function saveShop(){
  const items = [];
  document.querySelectorAll('#editorBody .editor-item').forEach(el => {
    items.push({
      id: el.dataset.id,
      section: el.dataset.section || 'vip',
      title: el.querySelector('.f-title').value,
      price: el.querySelector('.f-price').value,
      days: parseInt(el.querySelector('.f-days').value || '0', 10),
      requests: parseInt(el.querySelector('.f-req').value || '0', 10),
      badge: el.querySelector('.f-badge').value,
      lines: el.querySelector('.f-lines').value.split('\n').filter(Boolean),
    });
  });
  const res = await api('/api/shop/save', {method:'POST', body: JSON.stringify({items: items})});
  toast(res && res.ok ? '✅ Магазин сохранён' : ((res && res.error) || 'Ошибка сохранения'));
  if (res && res.ok){
    const sr = await api('/api/shop');
    S.shop = (sr && sr.items) || [];
    renderEditorProducts();
  }
}

function renderEditorRequests(){
  const body = $('editorBody');
  let html = '<div class="drag"></div><div class="sheet-head"><span>📥 Заявки</span>' +
    '<button class="sm" onclick="closeEditor()">Закрыть</button></div>' + editorTabsHtml();
  if (!S.requests.length){
    html += '<div class="muted" style="text-align:center;padding:20px">Заявок нет</div>';
  } else {
    html += S.requests.map(r => {
      const dt = new Date((r.ts || 0) * 1000).toLocaleString();
      return '<div class="editor-item">' +
        '<div style="font-weight:800;font-size:13px">' + esc(r.title || r.item_id) +
        ' <span style="color:#fde68a">' + esc(r.price || '') + '</span></div>' +
        '<div class="muted" style="margin:4px 0">👤 ' + esc(r.name || '') + ' (ID ' + r.uid + ') · ' + dt + '</div>' +
        '<div style="display:flex;gap:6px;margin-top:8px">' +
          '<button class="ok sm" style="flex:1" onclick="approveReq(\'' + esc(r.id) + '\')">✅ Выдать</button>' +
          '<button class="danger sm" style="flex:1" onclick="rejectReq(\'' + esc(r.id) + '\')">❌ Отклонить</button>' +
        '</div>' +
      '</div>';
    }).join('');
  }
  body.innerHTML = html;
}

async function approveReq(id){
  const res = await api('/api/shop/requests/approve', {method:'POST', body: JSON.stringify({id: id})});
  toast(res && res.ok ? '✅ Выдано' : ((res && res.error) || 'Ошибка'));
  if (res && res.ok){
    const rr = await api('/api/shop/requests');
    S.requests = (rr && rr.requests) || [];
    renderEditorRequests();
  }
}

async function rejectReq(id){
  const res = await api('/api/shop/requests/reject', {method:'POST', body: JSON.stringify({id: id})});
  toast(res && res.ok ? 'Отклонено' : ((res && res.error) || 'Ошибка'));
  if (res && res.ok){
    const rr = await api('/api/shop/requests');
    S.requests = (rr && rr.requests) || [];
    renderEditorRequests();
  }
}

(async function init(){
  try {
    await loadProfile(true);
    if (S.profile) loadChat(true);
  } catch(e){}
  setInterval(() => {
    if (document.hidden) return;
    if (S.tab === 'global') loadGlobal();
  }, 10000);
  document.addEventListener('visibilitychange', () => {
    if (!document.hidden && S.tab === 'global') loadGlobal();
  });
})();
</script>
</body>
</html>
"""


def _j(data, status=200):
    return web.json_response(data, status=status)


def _err(msg, status=400):
    return _j({"ok": False, "error": str(msg)}, status=status)


def setup_routes(app, bot, memory_manager):
    global BOT_REF
    BOT_REF = bot
    mm = memory_manager

    async def api_profile(request):
        u = _auth(request)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        _touch_online(mm, uid)
        return _j(_build_profile(mm, uid, u))

    async def api_chat_history(request):
        u = _auth(request)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        return _j({"ok": True, "messages": _get_history(mm, uid)})

    async def api_chat(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        text = (body.get("text") or "").strip()
        if not text:
            return _err("empty", 400)
        _touch_online(mm, uid)
        if not _check_limit(mm, uid, 1):
            return _err("⚡ Лимит запросов исчерпан! Крути рулетку 🎰 в профиле или купи запросы.", 403)
        sys_prompt = "Ты — Добрый 3.0, дерзкий, саркастичный и смешной ИИ. Отвечай кратко 2-5 предложений."
        try:
            import __main__
            fn = getattr(__main__, "get_toxic_prompt", None)
            if callable(fn):
                sys_prompt = fn(uid)
        except Exception:
            pass
        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": text},
        ]
        answer = "Что-то пошло не так, братан."
        try:
            import llm_router
            router_obj = getattr(llm_router, "router", llm_router)
            res = await router_obj.chat(messages, max_tokens=500)
            if isinstance(res, (tuple, list)):
                if res:
                    answer = res[0] or answer
            elif isinstance(res, str):
                answer = res
        except Exception as e:
            logger.warning(f"api_chat err: {e}")
        _add_history(mm, uid, "user", text)
        _add_history(mm, uid, "assistant", answer)
        return _j({"ok": True, "reply": answer})

    async def api_global_messages(request):
        u = _auth(request)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        _touch_online(mm, uid)
        arr = _get_setting(mm, GLOBAL_KEY, []) or []
        if not isinstance(arr, list):
            arr = []
        out = []
        for m in arr[-60:]:
            if not isinstance(m, dict):
                continue
            muid = int(m.get("uid", 0) or 0)
            d = _user_data(mm, muid)
            xp = int(d.get("xp", 0) or 0)
            level, *_ = _lvl_progress(xp)
            vip = _is_premium(mm, muid)
            out.append({
                "uid": muid,
                "name": m.get("name") or d.get("name") or f"ID {muid}",
                "text": m.get("text") or "",
                "ts": m.get("ts") or 0,
                "level": level,
                "vip": vip,
                "muted": _is_muted(mm, muid),
                "warns": int(d.get("warns", 0) or 0),
                "badges": _role_badges(mm, muid, vip),
            })
        return _j({"ok": True, "messages": out, "online": len(_online_ids(mm)) or 1})

    async def api_global_send(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        if _is_banned(mm, uid):
            return _err("Ты забанен в глобальном чате", 403)
        if _is_muted(mm, uid):
            return _err("Ты в муте. Подожди немного.", 403)
        text = (body.get("text") or "").strip()[:500]
        if not text:
            return _err("empty", 400)
        _touch_online(mm, uid)
        p = _build_profile(mm, uid, u)
        arr = _get_setting(mm, GLOBAL_KEY, []) or []
        if not isinstance(arr, list):
            arr = []
        arr.append({"uid": uid, "name": p["name"], "text": text, "ts": int(time.time())})
        _set_setting(mm, GLOBAL_KEY, arr[-150:])
        return _j({"ok": True})

    async def api_global_action(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        actor = int(u["id"])
        if not (actor == ADMIN_ID or _is_mod(mm, actor)):
            return _err("forbidden", 403)
        action = str(body.get("action") or "").lower()
        try:
            target = int(body.get("uid") or 0)
        except Exception:
            target = 0
        minutes = int(body.get("minutes") or 0)
        if not target:
            return _err("bad target", 400)
        if target == ADMIN_ID:
            return _err("Создателя трогать нельзя", 403)
        if action == "unmute":
            _set_muted(mm, target, False)
            return _j({"ok": True, "message": "🔊 Мут снят"})
        if action == "mute":
            _set_muted(mm, target, True, minutes or 60)
            return _j({"ok": True, "message": f"🔇 Мут на {minutes or 60} мин"})
        if action == "warn":
            w = _warn(mm, target)
            return _j({"ok": True, "message": f"⚠ Варн ({w})"})
        if action == "ban":
            _set_banned(mm, target, True)
            return _j({"ok": True, "message": "🚫 Забанен"})
        if action == "unban":
            _set_banned(mm, target, False)
            return _j({"ok": True, "message": "Разбанен"})
        return _err("unknown action", 400)

    async def api_image(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        prompt = (body.get("prompt") or "").strip()
        if not prompt:
            return _err("empty", 400)
        url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?width=768&height=768&nologo=true"
        return _j({"ok": True, "url": url})

    async def api_settings(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        us = _user_settings(mm, uid)
        for k in ("voice_reply", "mat", "style", "length", "vip_mode"):
            if k in body:
                us[k] = body[k]
        _set_user_settings(mm, uid, us)
        return _j({"ok": True})

    async def api_promo(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        code = (body.get("code") or "").strip().upper()
        if not code:
            return _j({"ok": False, "error": "Пусто"})
        ok, msg = False, "Неверный промокод"
        try:
            fn = getattr(mm, "use_promo", None)
            if callable(fn):
                r = fn(uid, code)
                if isinstance(r, (tuple, list)) and len(r) >= 2:
                    ok, msg = bool(r[0]), str(r[1])
                else:
                    ok, msg = bool(r), "Промокод применён"
        except Exception:
            pass
        if not ok and code == "DOBRY":
            _add_extra(mm, uid, 5)
            ok, msg = True, "+5 запросов"
        return _j({"ok": bool(ok), "message": msg, "error": None if ok else msg})

    async def api_roulette(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        key = f"roulette_{datetime.now().strftime('%Y-%m-%d')}_{uid}"
        if _get_setting(mm, key):
            return _j({"ok": False, "error": "Один раз в день", "message": "Один раз в день"})
        bonus = random.randint(1, 10)
        d = _user_data(mm, uid)
        d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + bonus
        _save_mm(mm)
        _set_setting(mm, key, True)
        return _j({"ok": True, "bonus": bonus, "message": f"🎉 +{bonus} запросов к дневному лимиту"})

    async def api_shop_get(request):
        return _j({"ok": True, "items": _get_shop(mm)})

    async def api_shop_save(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        items = body.get("items")
        if not _set_shop(mm, items):
            return _err("bad items", 400)
        return _j({"ok": True})

    async def api_shop_buy(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        item_id = str(body.get("id") or "")
        item = _find_item(_get_shop(mm), item_id)
        if not item:
            return _j({"ok": False, "error": "Товар не найден"}, 404)
        arr = _get_requests(mm)
        req = {
            "id": f"r{int(time.time() * 1000)}{uid}",
            "uid": uid,
            "name": ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip() or f"ID {uid}",
            "username": (u.get("username") or ""),
            "item_id": item_id,
            "title": item.get("title", item_id),
            "price": item.get("price", ""),
            "days": int(item.get("days") or 0),
            "requests": int(item.get("requests") or 0),
            "ts": int(time.time()),
            "status": "pending",
        }
        arr.append(req)
        _save_requests(mm, arr)
        try:
            await bot.send_message(
                ADMIN_ID,
                f"🛒 <b>Новая заявка</b>\n"
                f"👤 {req['name']} ({req['username'] or '—'}, ID <code>{uid}</code>)\n"
                f"📦 <b>{req['title']}</b> — {req['price']}\n"
                f"🆔 <code>{req['id']}</code>\n\n"
                f"Mini App → Настройки → Заявки",
                parse_mode="HTML"
            )
        except Exception:
            pass
        return _j({
            "ok": True,
            "message": "Заявка создана. Оплата — @idobrynia",
            "request_id": req["id"],
        })

    async def api_shop_requests(request):
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        arr = [r for r in _get_requests(mm) if r.get("status") == "pending"]
        return _j({"ok": True, "requests": arr})

    async def api_shop_approve(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        req_id = str(body.get("id") or "")
        arr = _get_requests(mm)
        target = next((r for r in arr if r.get("id") == req_id and r.get("status") == "pending"), None)
        if not target:
            return _j({"ok": False, "error": "Заявка не найдена"})
        _grant(mm, int(target["uid"]), int(target.get("days") or 0), int(target.get("requests") or 0))
        target["status"] = "approved"
        target["approved_at"] = int(time.time())
        _save_requests(mm, arr)
        try:
            await bot.send_message(
                int(target["uid"]),
                f"✅ <b>Товар выдан!</b>\n<blockquote>{target['title']} — активирован.</blockquote>",
                parse_mode="HTML"
            )
        except Exception:
            pass
        return _j({"ok": True})

    async def api_shop_reject(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        req_id = str(body.get("id") or "")
        arr = _get_requests(mm)
        target = next((r for r in arr if r.get("id") == req_id and r.get("status") == "pending"), None)
        if not target:
            return _j({"ok": False, "error": "Заявка не найдена"})
        target["status"] = "rejected"
        target["rejected_at"] = int(time.time())
        _save_requests(mm, arr)
        try:
            await bot.send_message(
                int(target["uid"]),
                f"❌ <b>Заявка отклонена</b>\n<blockquote>{target['title']}</blockquote>",
                parse_mode="HTML"
            )
        except Exception:
            pass
        return _j({"ok": True})

    async def api_admin_overview(request):
        u = _auth(request)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        if not (uid == ADMIN_ID or _is_mod(mm, uid)):
            return _err("forbidden", 403)
        mem = getattr(mm, "memory", {}) or {}
        users_total = len(mem)
        vip_total = 0
        reqs_today = 0
        today = datetime.now().strftime("%Y-%m-%d")
        for k, d in mem.items():
            if not isinstance(d, dict):
                continue
            try:
                if _is_premium(mm, int(k)):
                    vip_total += 1
            except Exception:
                pass
            if d.get("last_request_date") == today:
                reqs_today += int(d.get("daily_requests", 0) or 0)
        online_users = _online_users_info(mm)
        pending = len([r for r in _get_requests(mm) if r.get("status") == "pending"])
        return _j({
            "ok": True,
            "users": users_total,
            "vip": vip_total,
            "requests_today": reqs_today,
            "online": len(online_users) or 1,
            "online_users": online_users,
            "pending_requests": pending,
        })

    async def api_admin_mods(request):
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        return _j({"ok": True, "moderators": _list_mods(mm)})

    async def api_admin_mods_set(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        try:
            target = int(body.get("uid") or 0)
        except Exception:
            target = 0
        enable = bool(body.get("enable"))
        if target <= 0 or target == ADMIN_ID:
            return _j({"ok": False, "error": "Неверный ID"})
        ok = _set_mod(mm, target, enable)
        return _j({
            "ok": ok,
            "message": "✅ Модератор выдан" if enable and ok else ("Модератор снят" if ok else "Ошибка"),
        })

    app.router.add_get("/api/profile", api_profile)
    app.router.add_get("/api/chat/history", api_chat_history)
    app.router.add_post("/api/chat", api_chat)
    app.router.add_get("/api/global/messages", api_global_messages)
    app.router.add_post("/api/global/send", api_global_send)
    app.router.add_post("/api/global/action", api_global_action)
    app.router.add_post("/api/image", api_image)
    app.router.add_post("/api/settings", api_settings)
    app.router.add_post("/api/promo", api_promo)
    app.router.add_post("/api/roulette", api_roulette)
    app.router.add_get("/api/shop", api_shop_get)
    app.router.add_post("/api/shop/save", api_shop_save)
    app.router.add_post("/api/shop/buy", api_shop_buy)
    app.router.add_get("/api/shop/requests", api_shop_requests)
    app.router.add_post("/api/shop/requests/approve", api_shop_approve)
    app.router.add_post("/api/shop/requests/reject", api_shop_reject)
    app.router.add_get("/api/admin/overview", api_admin_overview)
    app.router.add_get("/api/admin/moderators", api_admin_mods)
    app.router.add_post("/api/admin/moderators/set", api_admin_mods_set)


def register_miniapp(dp, bot, memory_manager):
    if Command is None or types is None or InlineKeyboardMarkup is None:
        return

    @dp.message(Command("app"))
    async def cmd_app(message):
        url = get_miniapp_url()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]
        ])
        await message.answer("📱 <b>Добрый Дон · Mini App</b>", reply_markup=kb, parse_mode="HTML")

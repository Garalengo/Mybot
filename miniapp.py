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
PROMO_KEY = "miniapp_promos_v3"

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


def _remove_premium(mm, uid: int) -> bool:
    d = _user_data(mm, uid)
    d["premium_until"] = ""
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
            name = d.get("name") or f"ID {uid}"
            uname = (d.get("username") or "").lstrip("@")
            vip = _is_premium(mm, uid)
            out.append({
                "uid": uid,
                "name": name,
                "username": uname,
                "display": ("@" + uname) if uname else name,
                "level": level,
                "rank": _rank(level),
                "vip": vip,
                "muted": _is_muted(mm, uid),
                "banned": _is_banned(mm, uid),
                "is_admin": uid == ADMIN_ID,
                "is_mod": _is_mod(mm, uid),
                "badges": _role_badges(mm, uid, vip),
            })
        except Exception:
            pass
    out.sort(key=lambda x: (not x["is_admin"], not x["is_mod"], not x["vip"], -x["level"], x["uid"]))
    return out


def _get_user_topics(mm, uid: int) -> list:
    out = []
    try:
        fn = getattr(mm, "get_topics", None)
        if callable(fn):
            raw = fn(uid) or []
            for t in raw:
                if isinstance(t, dict):
                    out.append({
                        "id": str(t.get("id", "")),
                        "title": str(t.get("title", "Тема")),
                        "count": int(t.get("count", 0) or 0),
                        "active": bool(t.get("active")),
                    })
    except Exception:
        pass
    return out


def _get_topic_messages(mm, uid: int, tid: str) -> list:
    out = []
    for method_name in ("get_topic_messages", "admin_get_topic_messages"):
        fn = getattr(mm, method_name, None)
        if callable(fn):
            try:
                raw = fn(uid, tid, limit=80) or []
                if raw:
                    for m in raw:
                        if isinstance(m, dict) and m.get("content"):
                            out.append({
                                "role": str(m.get("role") or "assistant"),
                                "content": str(m.get("content")),
                                "admin": bool(m.get("admin")),
                            })
                    if out:
                        return out
            except Exception:
                pass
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


def _get_promos(mm) -> list:
    arr = _get_setting(mm, PROMO_KEY, None)
    if isinstance(arr, list):
        return arr
    try:
        fn = getattr(mm, "list_promos", None)
        if callable(fn):
            r = fn()
            if isinstance(r, list):
                return r
    except Exception:
        pass
    return []


def _save_promos(mm, arr: list):
    _set_setting(mm, PROMO_KEY, arr)


def _create_promo(mm, code: str, days: int, uses: int) -> bool:
    code = code.strip().upper()
    if not code:
        return False
    try:
        fn = getattr(mm, "create_promo", None)
        if callable(fn):
            fn(code, days=days, uses=uses)
            return True
    except Exception:
        pass
    arr = _get_promos(mm)
    arr = [p for p in arr if str(p.get("code", "")).upper() != code]
    arr.append({
        "code": code,
        "days": int(days or 0),
        "requests": 0,
        "uses_total": int(uses or 10),
        "uses_left": int(uses or 10),
        "created": int(time.time()),
    })
    _save_promos(mm, arr)
    return True


def _delete_promo(mm, code: str) -> bool:
    code = code.strip().upper()
    try:
        fn = getattr(mm, "delete_promo", None)
        if callable(fn):
            fn(code)
            return True
    except Exception:
        pass
    arr = _get_promos(mm)
    arr = [p for p in arr if str(p.get("code", "")).upper() != code]
    _save_promos(mm, arr)
    return True


def _use_promo(mm, uid: int, code: str):
    code = code.strip().upper()
    try:
        fn = getattr(mm, "use_promo", None)
        if callable(fn):
            r = fn(uid, code)
            if isinstance(r, (tuple, list)) and len(r) >= 2:
                return bool(r[0]), str(r[1])
            return bool(r), ("Промокод применён" if r else "Неверный промокод")
    except Exception:
        pass
    arr = _get_promos(mm)
    found = None
    for p in arr:
        if str(p.get("code", "")).upper() == code:
            found = p
            break
    if not found:
        return False, "Неверный промокод"
    if int(found.get("uses_left", 0)) <= 0:
        return False, "Промокод исчерпан"
    d = _user_data(mm, uid)
    used_list = d.get("used_promos") or []
    if code in used_list:
        return False, "Ты уже активировал этот промокод"
    days = int(found.get("days", 0) or 0)
    reqs = int(found.get("requests", 0) or 0)
    if days:
        _set_premium(mm, uid, days)
    if reqs:
        _add_extra(mm, uid, reqs)
    used_list.append(code)
    d["used_promos"] = used_list
    found["uses_left"] = max(0, int(found.get("uses_left", 0)) - 1)
    _save_promos(mm, arr)
    _save_mm(mm)
    parts = []
    if days:
        parts.append(f"VIP +{days}д")
    if reqs:
        parts.append(f"+{reqs} запросов")
    return True, "Активировано: " + (", ".join(parts) or "бонус")


def _add_history(mm, uid: int, role: str, content: str):
    key = f"miniapp_chat_{uid}"
    arr = _get_setting(mm, key, []) or []
    if not isinstance(arr, list):
        arr = []
    arr.append({"role": role, "content": content})
    _set_setting(mm, key, arr[-40:])


def _get_history(mm, uid: int) -> list:
    arr = _get_setting(mm, f"miniapp_chat_{uid}", []) or []
    if isinstance(arr, list) and arr:
        out = []
        for m in arr[-50:]:
            if isinstance(m, dict) and m.get("content"):
                out.append({
                    "role": "user" if m.get("role") == "user" else "assistant",
                    "content": str(m.get("content")),
                })
        return out
    try:
        fn = getattr(mm, "get_topic_history", None)
        if callable(fn):
            raw = fn(uid, limit=50) or []
            out = []
            for m in raw:
                if isinstance(m, dict) and m.get("content"):
                    out.append({
                        "role": "user" if m.get("role") == "user" else "assistant",
                        "content": str(m.get("content")),
                    })
            return out
    except Exception:
        pass
    return []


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
    first = ((u or {}).get("first_name") or "").strip()
    last = ((u or {}).get("last_name") or "").strip()
    name = (first + " " + last).strip() or d.get("name") or f"ID {uid}"
    uname = ((u or {}).get("username") or d.get("username") or "").lstrip("@")
    if uname and not (u or {}).get("first_name"):
        name = "@" + uname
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
        "xp_next": nxt,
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


def _build_public_user(mm, target_uid: int, viewer_uid: int) -> dict:
    d = _user_data(mm, target_uid)
    xp = int(d.get("xp", 0) or 0)
    level, prog, step, nxt, pct = _lvl_progress(xp)
    vip = _is_premium(mm, target_uid)
    refs = int(d.get("referrals", 0) or 0)
    streak = int(d.get("streak", 0) or 0)
    ach_raw = d.get("achievements") or []
    ach = len(ach_raw) if isinstance(ach_raw, (list, tuple, set)) else int(ach_raw or 0)
    left_daily, extra, total_left = _requests_left(mm, target_uid)
    base = 10 + max(0, level - 1) + refs * 5
    limit_val = base * 2 if vip else base
    uname = (d.get("username") or "").lstrip("@")
    name = d.get("name") or (("@" + uname) if uname else f"ID {target_uid}")
    muted_until = 0
    try:
        muted_until = float(d.get("muted_until") or 0)
    except Exception:
        pass
    return {
        "uid": target_uid,
        "name": name,
        "username": uname,
        "rank": _rank(level),
        "level": level,
        "xp": xp,
        "xp_prog": prog,
        "xp_need": step,
        "xp_next": nxt,
        "xp_pct": pct,
        "vip": vip,
        "premium_until": d.get("premium_until") or "",
        "requests_total": total_left,
        "requests_daily": left_daily,
        "requests_extra": extra,
        "limit_val": limit_val,
        "streak": streak,
        "referrals": refs,
        "achievements": ach,
        "warns": int(d.get("warns", 0) or 0),
        "muted": _is_muted(mm, target_uid),
        "muted_until": int(muted_until),
        "banned": _is_banned(mm, target_uid),
        "is_admin": target_uid == ADMIN_ID,
        "is_mod": _is_mod(mm, target_uid) and target_uid != ADMIN_ID,
        "badges": _role_badges(mm, target_uid, vip),
        "is_self": target_uid == viewer_uid,
    }


def _get_providers_stats(mm) -> dict:
    providers_out = []
    totals_in = 0
    totals_out = 0
    snap = None
    try:
        import llm_router
        r = getattr(llm_router, "router", llm_router)
        fn = getattr(r, "get_stats_snapshot", None)
        if callable(fn):
            snap = fn()
    except Exception:
        snap = None
    if isinstance(snap, dict):
        totals = snap.get("totals") or {}
        totals_in = int(totals.get("tokens_in", 0) or 0)
        totals_out = int(totals.get("tokens_out", 0) or 0)
        for p in snap.get("providers", []):
            avg_ms = int(p.get("avg_ms", 0) or 0)
            avg_s = f"{avg_ms / 1000:.2f}с" if avg_ms else "-"
            providers_out.append({
                "name": p.get("name", "?"),
                "ok": int(p.get("ok", 0) or 0),
                "err": int(p.get("err", 0) or 0),
                "avg": avg_s,
                "tokens_in": int(p.get("tokens_in", 0) or 0),
                "tokens_out": int(p.get("tokens_out", 0) or 0),
                "today": int(p.get("day_calls", p.get("total", 0)) or 0),
            })
    if not providers_out:
        for name in ("gemini", "groq", "pollinations"):
            providers_out.append({
                "name": name, "ok": 0, "err": 0, "avg": "-",
                "tokens_in": 0, "tokens_out": 0, "today": 0,
            })
    if not totals_in and not totals_out:
        try:
            mfn = getattr(mm, "get_metrics", None)
            if callable(mfn):
                met = mfn() or {}
                if isinstance(met, dict):
                    totals_in = int(met.get("tokens_in", 0) or 0)
                    totals_out = int(met.get("tokens_out", 0) or 0)
        except Exception:
            pass
    return {
        "providers": providers_out,
        "tokens_total": totals_in + totals_out,
        "tokens_in": totals_in,
        "tokens_out": totals_out,
    }


def get_miniapp_url() -> str:
    u = (os.environ.get("MINIAPP_URL")
         or os.environ.get("RENDER_EXTERNAL_URL")
         or os.environ.get("WEBHOOK_URL")
         or "https://mybot-hvx4.onrender.com").rstrip("/")
    return u if u.endswith("/app") else u + "/app"


# ───────────── HTML (redesigned) ─────────────

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<link rel="icon" href="data:,">
<title>Добрый Дон</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{
  --bg:#03030a;
  --card:rgba(14,14,34,.9);
  --card2:rgba(21,21,48,.94);
  --card3:rgba(29,29,64,.96);
  --border:rgba(255,255,255,.085);
  --border2:rgba(255,255,255,.16);
  --purple:#8b5cf6;
  --violet:#7c3aed;
  --pink:#ec4899;
  --cyan:#06b6d4;
  --gold:#fbbf24;
  --gold2:#f59e0b;
  --green:#22c55e;
  --red:#ef4444;
  --text:#f7f7ff;
  --muted:#8f95b2;
  --r:18px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{
  margin:0;height:100%;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
  overflow:hidden;font-size:14px;line-height:1.38;touch-action:manipulation;
}
body{
  display:flex;flex-direction:column;height:100vh;position:relative;isolation:isolate;
  background:
    radial-gradient(800px 520px at 10% -5%, rgba(124,58,237,.28), transparent 62%),
    radial-gradient(700px 500px at 95% 10%, rgba(236,72,153,.2), transparent 62%),
    radial-gradient(800px 520px at 50% 110%, rgba(6,182,212,.16), transparent 62%),
    #03030a;
  background-attachment:fixed;
}
html::before{
  content:"";position:fixed;inset:0;z-index:-1;pointer-events:none;
  background-image:
    radial-gradient(circle at 20% 30%, rgba(255,255,255,.06) 1px, transparent 1.5px),
    radial-gradient(circle at 70% 60%, rgba(255,255,255,.045) 1px, transparent 1.5px),
    linear-gradient(rgba(139,92,246,.035) 1px, transparent 1px),
    linear-gradient(90deg, rgba(139,92,246,.035) 1px, transparent 1px);
  background-size:140px 140px, 190px 190px, 64px 64px, 64px 64px;
}
.ico{width:18px;height:18px;fill:currentColor;vertical-align:middle;flex-shrink:0}

/* TOPBAR */
.topbar{
  position:relative;z-index:40;flex-shrink:0;display:flex;align-items:center;justify-content:space-between;gap:6px;
  padding:9px 10px;margin:8px 10px 0;border-radius:17px;
  background:linear-gradient(145deg, rgba(20,20,48,.94), rgba(10,10,24,.94));
  border:1px solid var(--border);box-shadow:0 8px 26px rgba(0,0,0,.48), inset 0 1px 0 rgba(255,255,255,.06);overflow:hidden;
}
.brand{display:flex;align-items:center;gap:7px;font-weight:800;font-size:14.5px;letter-spacing:-.02em;color:#fff;white-space:nowrap;flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis}
.brand::before{
  content:"";width:26px;height:26px;flex:0 0 26px;border-radius:8px;
  background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='%23fff' d='M13 2L4.5 13.5H11L9.5 22L19.5 9.5H13L13 2Z'/%3E%3C/svg%3E") center/14px 14px no-repeat, linear-gradient(135deg,#7c3aed,#ec4899);
  box-shadow:0 0 14px rgba(139,92,246,.65);animation:boltGlow 2.8s ease-in-out infinite;
}
@keyframes boltGlow{0%,100%{transform:scale(1);filter:brightness(1)}50%{transform:scale(1.06);filter:brightness(1.22)}}
.bolt{display:none}
.pills{display:flex;align-items:center;gap:3.5px;flex:0 1 auto;min-width:0;justify-content:flex-end;overflow:hidden}
.pill{display:inline-flex;align-items:center;gap:3px;font-size:9.5px;font-weight:800;padding:3px 6.5px;border-radius:999px;background:#171736;border:1px solid var(--border);color:var(--text);white-space:nowrap;line-height:1.15;max-width:110px;overflow:hidden;text-overflow:ellipsis}
.pill.online{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.1)}
.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.55);background:rgba(251,191,36,.12)}
.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.65);background:rgba(251,191,36,.16)}
.pill.mod{color:#86efac;border-color:rgba(34,197,94,.48);background:rgba(34,197,94,.12)}
.dot{width:6px;height:6px;border-radius:50%;background:var(--green);box-shadow:0 0 8px rgba(34,197,94,.95);animation:dotPulse 2s ease-in-out infinite}
@keyframes dotPulse{0%,100%{transform:scale(1);opacity:1}50%{transform:scale(1.35);opacity:.65}}

/* CONTENT */
.content{position:relative;z-index:1;flex:1;overflow-y:auto;padding:10px 10px 156px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}
.content::-webkit-scrollbar{width:0}
.page{display:none;max-width:600px;margin:0 auto;animation:pageSlide .2s cubic-bezier(.22,1,.36,1)}
.page.active{display:block}
@keyframes pageSlide{from{opacity:0;transform:translate3d(0,10px,0) scale(.99)}to{opacity:1;transform:none}}

.card{background:linear-gradient(155deg, rgba(20,20,46,.92), rgba(11,11,26,.92));border:1px solid var(--border);border-radius:var(--r);padding:13px;margin-bottom:10px;box-shadow:0 6px 22px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.04);contain:layout style}
.card-title{display:flex;align-items:center;gap:6px;font-size:11px;font-weight:800;color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:10px}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.muted{color:var(--muted);font-size:12px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{background:linear-gradient(150deg,#181838,#101026);border:1px solid var(--border);border-radius:14px;padding:11px;min-width:0;contain:layout style paint;position:relative;overflow:hidden}
.stat::after{content:"";position:absolute;top:-35%;right:-35%;width:80px;height:80px;border-radius:50%;background:radial-gradient(circle, rgba(139,92,246,.16), transparent 70%);pointer-events:none}
.stat .l{font-size:11px;color:var(--muted);font-weight:600;display:flex;align-items:center;gap:4px}
.stat .v{font-size:21px;font-weight:800;margin-top:2px;letter-spacing:-.02em;background:linear-gradient(135deg,#fff,#b89cff);-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
.stat .s{font-size:10px;color:var(--muted);margin-top:1px}

/* BUTTONS */
button{border:0;border-radius:12px;padding:10px 12px;font-size:13px;font-weight:700;color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;font-family:inherit;position:relative;overflow:hidden;transition:transform .1s ease, opacity .15s ease;box-shadow:0 2px 8px rgba(0,0,0,.28);user-select:none}
button:active{transform:scale(.955)}
button.primary{background:linear-gradient(135deg,#7c3aed,#ec4899);box-shadow:0 4px 16px rgba(139,92,246,.4)}
button.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);box-shadow:0 4px 16px rgba(245,158,11,.35)}
button.ok{background:#14532d;border:1px solid rgba(34,197,94,.45)}
button.danger{background:#7f1d1d;border:1px solid rgba(239,68,68,.45)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
button.wide{width:100%}
button:disabled{opacity:.5;pointer-events:none}

input,textarea{width:100%;background:#0a0a19;color:var(--text);border:1px solid var(--border);border-radius:12px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit;transition:border-color .16s ease}
input:focus,textarea:focus{border-color:#a78bfa}
textarea{min-height:64px;resize:vertical}

/* BADGES & CHIPS (ВОССТАНОВЛЕНЫ!) */
.badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;padding:2px 7px;border-radius:999px;border:1px solid var(--border);vertical-align:middle;line-height:1.2}
.badge.vip{color:#fde68a;background:rgba(251,191,36,.14);border-color:rgba(251,191,36,.58)}
.badge.owner{color:#fde68a;background:rgba(251,191,36,.17);border-color:rgba(251,191,36,.65)}
.badge.mod{color:#86efac;background:rgba(34,197,94,.14);border-color:rgba(34,197,94,.48)}
.badge.ban{color:#fca5a5;background:rgba(239,68,68,.17);border-color:rgba(239,68,68,.52)}
.badge.warn{color:#fcd34d;background:rgba(245,158,11,.17);border-color:rgba(245,158,11,.52)}
.badge.free{color:#cbd5e1;background:rgba(148,163,184,.14)}
.chips{display:flex;gap:6px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none;flex-wrap:nowrap}
.chips::-webkit-scrollbar{display:none}
.chip{display:inline-flex;align-items:center;gap:5px;padding:7px 11px;border-radius:999px;background:#181836;border:1px solid var(--border);font-size:11.5px;font-weight:700;color:#cbd5e1;cursor:pointer;white-space:nowrap;flex-shrink:0;transition:transform .1s,background .15s}
.chip:active{transform:scale(.95)}
.chip.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent;box-shadow:0 2px 10px rgba(139,92,246,.4)}

/* FIXED AVATARS (РОВНЫЙ КРУГ, БЕЗ ПОЛОВИНОК) */
.u-avatar, .g-avatar, .avatar, .bot-avatar, .online-av, .profile-av{
  position:relative!important;overflow:hidden!important;border-radius:50%!important;
  width:42px!important;height:42px!important;min-width:42px!important;max-width:42px!important;
  min-height:42px!important;max-height:42px!important;flex:0 0 42px!important;
  display:inline-flex!important;align-items:center!important;justify-content:center!important;
  border:2px solid rgba(139,92,246,.75);background:#141430;
  box-shadow:0 0 12px rgba(139,92,246,.35);vertical-align:middle;
}
.avatar:not(.bot-avatar), .bot-avatar{width:36px!important;height:36px!important;min-width:36px!important;max-width:36px!important;min-height:36px!important;max-height:36px!important;flex:0 0 36px!important}
.u-avatar img, .g-avatar img, .avatar img, .bot-avatar img, .online-av img, .profile-av img,
.sheet img.avatar-img, .sheet .u-avatar img{
  position:absolute!important;inset:0!important;
  width:100%!important;height:100%!important;max-width:100%!important;max-height:100%!important;
  object-fit:cover!important;border-radius:50%!important;display:block!important;
}
.u-avatar-fallback{
  position:absolute!important;inset:0!important;width:100%!important;height:100%!important;
  border-radius:50%!important;display:flex!important;align-items:center!important;justify-content:center!important;
  font-weight:900!important;color:#fff!important;font-size:16px!important;text-shadow:0 1px 3px rgba(0,0,0,.45);
}
.u-avatar.vip-ring, .profile-av.vip-ring{border-color:rgba(251,191,36,.85);box-shadow:0 0 14px rgba(251,191,36,.4)}
.u-avatar.owner-ring, .profile-av.owner-ring{border-color:rgba(251,191,36,.95);box-shadow:0 0 16px rgba(251,191,36,.5)}
.u-online-dot{position:absolute;right:0;bottom:1px;width:10px;height:10px;border-radius:50%;background:#22c55e;border:2px solid #0a0a1c;box-shadow:0 0 8px rgba(34,197,94,.9);z-index:2}
.bot-avatar{border-color:rgba(236,72,153,.8);box-shadow:0 0 12px rgba(236,72,153,.35);background:linear-gradient(135deg,#141432,#2a1650)}
.sheet img:not(.img-result-img){max-width:100%;height:auto}

/* GLOBAL CHAT */
.g-msg{
  position:relative;
  background:linear-gradient(155deg, rgba(26,26,58,.95), rgba(13,13,30,.97)) padding-box,
             linear-gradient(135deg, rgba(139,92,246,.45), rgba(236,72,153,.28), rgba(6,182,212,.3)) border-box;
  border:1.5px solid transparent;border-radius:18px;padding:12px 13px;margin-bottom:10px;
  contain:layout style paint;content-visibility:auto;contain-intrinsic-size:auto 110px;
  box-shadow:0 8px 24px rgba(0,0,0,.38), inset 0 1px 0 rgba(255,255,255,.06);animation:msgIn .2s ease-out;
}
.g-msg.me{
  background:linear-gradient(155deg, rgba(34,24,68,.97), rgba(18,14,38,.97)) padding-box,
             linear-gradient(135deg, rgba(251,191,36,.65), rgba(236,72,153,.55), rgba(139,92,246,.65)) border-box;
  box-shadow:0 8px 28px rgba(139,92,246,.22), inset 0 1px 0 rgba(255,255,255,.08);
}
.g-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px;margin-bottom:8px}
.g-user{display:flex;align-items:center;gap:10px;min-width:0}
.g-avatar{width:42px;height:42px;flex:0 0 42px;display:flex;align-items:center;justify-content:center;font-weight:800;font-size:15px;background:linear-gradient(135deg,#6d28d9,#ec4899)}
.g-name-row{display:flex;gap:4px;align-items:center;flex-wrap:wrap}
.g-name{font-weight:800;font-size:13.5px;color:#fff}
.g-meta{font-size:10.5px;color:var(--muted);margin-top:2px;display:flex;gap:6px;align-items:center}
.g-time{color:var(--muted);font-size:10px}
.g-text{font-size:14px;line-height:1.48;color:#f1f2ff;background:rgba(8,8,20,.58);border:1px solid rgba(255,255,255,.06);border-radius:12px;padding:9px 11px;white-space:pre-wrap;word-break:break-word}
.mod-bar{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;padding-top:9px;border-top:1px dashed rgba(255,255,255,.12)}

/* CHAT & TYPING */
.chat-list{display:flex;flex-direction:column;gap:10px}
.msg-row{display:flex;gap:8px;align-items:flex-end;contain:layout style paint;animation:msgIn .18s cubic-bezier(.22,1,.36,1)}
@keyframes msgIn{from{opacity:0;transform:translate3d(0,6px,0)}to{opacity:1;transform:none}}
.msg-row.user{flex-direction:row-reverse}
.msg{max-width:82%;padding:10px 13px;border-radius:17px;font-size:14px;line-height:1.45;white-space:pre-wrap;word-break:break-word;box-shadow:0 3px 10px rgba(0,0,0,.22)}
.msg.user{background:linear-gradient(135deg,#5b21b6,#8b5cf6);border-bottom-right-radius:4px}
.msg.bot{background:linear-gradient(155deg, rgba(24,24,54,.95), rgba(14,14,32,.95));border:1px solid var(--border);border-bottom-left-radius:4px}
.typing-cloud{position:relative;display:inline-flex;align-items:center;gap:7px;padding:14px 18px;border-radius:20px 20px 20px 6px;background:radial-gradient(circle at 20% 0%, rgba(139,92,246,.28), transparent 60%),linear-gradient(145deg, rgba(32,28,74,.95), rgba(15,15,36,.98));border:1px solid rgba(139,92,246,.5);box-shadow:0 6px 22px rgba(139,92,246,.25), inset 0 1px 0 rgba(255,255,255,.08)}
.typing-dot{width:8px;height:8px;border-radius:50%;background:linear-gradient(135deg,#c4b5fd,#f472b6);box-shadow:0 0 10px rgba(167,139,250,.9);animation:typingBounce 1.2s infinite ease-in-out}
.typing-dot:nth-child(2){animation-delay:.16s}
.typing-dot:nth-child(3){animation-delay:.32s}
@keyframes typingBounce{0%,60%,100%{transform:translate3d(0,0,0) scale(.85);opacity:.45}30%{transform:translate3d(0,-8px,0) scale(1.18);opacity:1}}

/* NAV */
.nav{position:fixed;left:10px;right:10px;bottom:8px;height:62px;background:linear-gradient(180deg, rgba(18,18,42,.96), rgba(8,8,20,.96));border:1px solid var(--border);border-radius:20px;display:flex;z-index:50;box-shadow:0 -6px 28px rgba(0,0,0,.6), 0 4px 18px rgba(139,92,246,.14);padding:0 4px}
.nav-btn{flex:1;min-width:0;background:none;border:0;color:var(--muted);font-size:9.5px;font-weight:800;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;padding:0;border-radius:16px;position:relative;transition:color .2s ease,transform .12s ease;box-shadow:none}
.nav-btn:active{transform:scale(.93)}
.nav-btn.active{color:#fff}
.nav-btn.active::before{content:"";position:absolute;top:4px;width:26px;height:3px;border-radius:999px;background:linear-gradient(90deg,#8b5cf6,#ec4899);box-shadow:0 0 10px rgba(139,92,246,.85)}
.nav-btn .ic{display:flex;align-items:center;justify-content:center;width:24px;height:24px;font-size:0;line-height:1;transition:transform .25s cubic-bezier(.34,1.56,.64,1)}
.nav-btn .ic svg{width:21px;height:21px;display:block;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
.nav-btn.active .ic{transform:translateY(-2px) scale(1.14);filter:drop-shadow(0 0 8px rgba(139,92,246,.9))}

/* INPUT BAR */
.input-bar{position:fixed;left:10px;right:10px;bottom:76px;background:linear-gradient(180deg,#13132e,#0e0e22);border:1px solid var(--border2);border-radius:16px;padding:6px 8px;display:none;gap:6px;align-items:flex-end;z-index:45;box-shadow:0 -4px 18px rgba(0,0,0,.4)}
.input-bar.show{display:flex;animation:barUp .2s cubic-bezier(.22,1,.36,1)}
@keyframes barUp{from{opacity:0;transform:translate3d(0,8px,0)}to{opacity:1;transform:none}}
.input-bar textarea{min-height:38px;max-height:96px;border:0;background:#19193a}

/* SHEETS */
.overlay{position:fixed;inset:0;background:rgba(0,0,0,.84);z-index:200;display:none;align-items:flex-end;justify-content:center}
.overlay.show{display:flex;animation:ovFade .16s ease}
@keyframes ovFade{from{opacity:0}to{opacity:1}}
.sheet{background:linear-gradient(180deg,#141432,#0c0c1e);border:1px solid var(--border2);border-radius:24px 24px 0 0;width:100%;max-width:600px;max-height:90vh;overflow-y:auto;padding:14px 12px 26px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain;box-shadow:0 -10px 44px rgba(0,0,0,.7), inset 0 1px 0 rgba(255,255,255,.06);animation:sheetSlide .24s cubic-bezier(.22,1,.36,1)}
@keyframes sheetSlide{from{transform:translate3d(0,50px,0);opacity:.5}to{transform:none;opacity:1}}
.sheet-head{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:12px;font-size:16px;font-weight:800}
.drag{width:40px;height:4px;border-radius:999px;background:rgba(255,255,255,.2);margin:0 auto 10px}

/* SETTINGS */
.settings-hero{display:flex;align-items:center;gap:12px;padding:13px 14px;border-radius:16px;margin-bottom:12px;background:linear-gradient(135deg,rgba(139,92,246,.22),rgba(236,72,153,.14),rgba(6,182,212,.14));border:1px solid rgba(139,92,246,.42)}
.settings-hero-icon{width:40px;height:40px;border-radius:12px;background:linear-gradient(135deg,#7c3aed,#ec4899);display:flex;align-items:center;justify-content:center;font-size:20px}
.settings-title{font-size:15px;font-weight:900;color:#fff}
.settings-sub{font-size:11px;color:var(--muted);margin-top:2px}
.set-list{display:flex;flex-direction:column;gap:9px}
.set-row{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 13px;border-radius:15px;background:linear-gradient(150deg, rgba(24,24,54,.92), rgba(13,13,30,.94));border:1px solid var(--border)}
.set-row-left{display:flex;align-items:center;gap:10px;min-width:0}
.set-ico{width:34px;height:34px;border-radius:10px;background:rgba(139,92,246,.14);border:1px solid rgba(139,92,246,.3);display:flex;align-items:center;justify-content:center;font-size:17px;flex:0 0 34px}
.set-name{font-weight:800;font-size:13.5px;color:#fff}
.set-desc{font-size:11px;color:var(--muted);margin-top:2px}
.switch{width:46px;height:26px;border-radius:999px;background:#23234a;position:relative;cursor:pointer;flex:0 0 46px;border:1px solid var(--border);transition:background .18s ease}
.switch.on{background:linear-gradient(135deg,#7c3aed,#ec4899);border-color:transparent;box-shadow:0 0 12px rgba(139,92,246,.55)}
.switch::after{content:"";position:absolute;top:2px;left:2px;width:20px;height:20px;border-radius:50%;background:#fff;transform:translate3d(0,0,0);transition:transform .2s cubic-bezier(.34,1.56,.64,1);box-shadow:0 2px 4px rgba(0,0,0,.35)}
.switch.on::after{transform:translate3d(20px,0,0)}
.style-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-top:8px}
.style-card{display:flex;align-items:center;gap:8px;padding:10px 11px;border-radius:13px;background:linear-gradient(150deg, rgba(24,24,54,.9), rgba(13,13,30,.92));border:1px solid var(--border);cursor:pointer;transition:transform .12s ease,border-color .18s}
.style-card:active{transform:scale(.97)}
.style-card.active{background:linear-gradient(135deg, rgba(124,58,237,.35), rgba(236,72,153,.25));border-color:rgba(139,92,246,.8);box-shadow:0 4px 16px rgba(139,92,246,.22)}
.style-card .sc-emoji{font-size:18px}
.style-card .sc-title{font-weight:800;font-size:12.5px;color:#fff}
.style-card .sc-sub{font-size:10px;color:var(--muted)}
.len-seg{display:grid;grid-template-columns:repeat(3,1fr);gap:6px;margin-top:8px;background:#0c0c1c;padding:4px;border-radius:13px;border:1px solid var(--border)}
.len-btn{padding:8px 6px;border-radius:10px;font-size:11.5px;font-weight:800;color:var(--muted);background:transparent;border:0;cursor:pointer;box-shadow:none}
.len-btn.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;box-shadow:0 2px 10px rgba(139,92,246,.4)}

/* SHOP */
.shop-hero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:18px;margin-bottom:12px;background:radial-gradient(circle at 90% 10%, rgba(251,191,36,.25), transparent 50%),linear-gradient(135deg,rgba(139,92,246,.22),rgba(236,72,153,.15));border:1px solid rgba(251,191,36,.45);box-shadow:0 8px 26px rgba(251,191,36,.12)}
.shop-hero-ico{width:46px;height:46px;border-radius:14px;flex:0 0 46px;background:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath fill='%23fff' d='M3 18h18v2H3v-2zm0-2L5 7l4.5 4L12 5l2.5 6L19 7l2 9H3z'/%3E%3C/svg%3E") center/24px no-repeat,linear-gradient(135deg,#fbbf24,#ec4899);box-shadow:0 4px 18px rgba(251,191,36,.45);display:flex;align-items:center;justify-content:center}
.shop-sec-title{font-size:11px;font-weight:800;color:#94a3b8;letter-spacing:.06em;margin:12px 0 8px;text-transform:uppercase;display:flex;align-items:center;gap:5px}
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}
.shop-card{background:linear-gradient(155deg, rgba(28,28,62,.96), rgba(14,14,32,.96));border:1px solid rgba(251,191,36,.36);border-radius:16px;padding:12px;display:flex;flex-direction:column;gap:6px;position:relative;overflow:hidden;box-shadow:0 6px 20px rgba(0,0,0,.3)}
.shop-card.req{border-color:rgba(139,92,246,.42);align-items:center;text-align:center;padding:12px 8px}
.shop-card .badge-top{position:absolute;top:8px;right:8px;font-size:9.5px;font-weight:900;padding:2px 7px;border-radius:999px;background:rgba(251,191,36,.2);border:1px solid rgba(251,191,36,.6);color:#fde68a}
.shop-card .price{font-size:14px;font-weight:900;color:#fde68a;margin-top:2px}
.shop-card .title{font-size:14.5px;font-weight:900;color:#fff}
.shop-card .desc{font-size:11px;color:#cbd5e1;line-height:1.4;white-space:pre-line}
.shop-card .buy{margin-top:auto;width:100%;padding:9px;font-size:12px;border-radius:11px;background:linear-gradient(135deg,#f59e0b,#ec4899);font-weight:800;box-shadow:0 3px 12px rgba(245,158,11,.35)}
.shop-card.req .buy{background:linear-gradient(135deg,#7c3aed,#ec4899)}
.shop-card.req .big{font-size:20px;font-weight:900;background:linear-gradient(135deg,#a78bfa,#ec4899);-webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}

/* PROFILE MODAL */
.prof-hero{display:flex;align-items:center;gap:12px;padding:14px;border-radius:18px;margin-bottom:10px;background:radial-gradient(circle at 100% 0%, rgba(251,191,36,.15), transparent 48%),linear-gradient(135deg, rgba(139,92,246,.22), rgba(236,72,153,.12)),#101024;border:1px solid rgba(139,92,246,.45);box-shadow:0 8px 28px rgba(139,92,246,.18)}
.xp-box{background:linear-gradient(150deg,#171736,#101026);border:1px solid var(--border);border-radius:15px;padding:12px;margin-bottom:10px}
.xp-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:6px}
.xp-rank{font-weight:900;font-size:14px;color:#fff}
.xp-lvl{font-size:11px;font-weight:800;color:#c4b5fd}
.bar{height:9px;background:#1e1e3e;border-radius:999px;overflow:hidden;margin:6px 0}
.bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#ec4899,#8b5cf6,#06b6d4);background-size:200% 100%;transition:width .35s ease;box-shadow:0 0 10px rgba(139,92,246,.55)}
.xp-sub{display:flex;justify-content:space-between;font-size:10.5px;color:var(--muted)}
.mgmt-group{margin-bottom:10px}
.mgmt-label{font-size:10.5px;font-weight:800;color:var(--muted);text-transform:uppercase;letter-spacing:.05em;margin:0 0 6px 2px}
.mgmt-btns{display:flex;flex-wrap:wrap;gap:6px}

/* ADMIN & PROVIDERS */
.adm-tabs{display:flex;gap:6px;margin-bottom:12px;flex-wrap:wrap}
.adm-tab{padding:7px 12px;border-radius:999px;background:#18183a;border:1px solid var(--border);font-size:11.5px;font-weight:800;color:#cbd5e1;cursor:pointer}
.adm-tab.active{background:linear-gradient(135deg,#7c3aed,#ec4899);color:#fff;border-color:transparent;box-shadow:0 3px 14px rgba(139,92,246,.45)}
.prov-grid{display:flex;flex-direction:column;gap:10px;margin-top:8px}
.prov-card{background:linear-gradient(150deg, rgba(24,24,56,.96), rgba(13,13,30,.96));border:1px solid rgba(139,92,246,.34);border-radius:16px;padding:13px}
.prov-card.active-prov{border-color:rgba(34,197,94,.65);background:linear-gradient(150deg, rgba(20,42,42,.88), rgba(12,24,26,.96))}
.prov-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px}
.prov-name{font-weight:900;font-size:15px;text-transform:capitalize;color:#fff}
.prov-status{font-size:10.5px;font-weight:800;padding:3px 9px;border-radius:999px;border:1px solid var(--border)}
.prov-status.ok{color:#86efac;background:rgba(34,197,94,.14);border-color:rgba(34,197,94,.45)}
.prov-status.warn{color:#fde68a;background:rgba(251,191,36,.14);border-color:rgba(251,191,36,.45)}
.prov-status.err{color:#fca5a5;background:rgba(239,68,68,.14);border-color:rgba(239,68,68,.45)}
.prov-metrics{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.prov-pill{font-size:11px;font-weight:700;padding:4px 8px;border-radius:8px;background:rgba(10,10,26,.72);border:1px solid var(--border);color:#dbe0f5}
.prov-bar{height:6px;border-radius:999px;background:#1b1b3e;overflow:hidden;margin-top:6px}
.prov-bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#22c55e,#06b6d4,#8b5cf6)}

.online-card{display:flex;align-items:center;justify-content:space-between;gap:10px;background:linear-gradient(145deg, rgba(24,24,56,.95), rgba(13,13,30,.95));border:1px solid rgba(139,92,246,.28);border-radius:15px;padding:10px 12px;margin-bottom:8px;cursor:pointer}
.online-left{display:flex;align-items:center;gap:11px;min-width:0}
.online-name{font-weight:800;font-size:13.5px;color:#fff;display:flex;gap:5px;align-items:center;flex-wrap:wrap}
.online-sub{font-size:10.5px;color:var(--muted);margin-top:2px}

.row-item{background:linear-gradient(150deg,#171736,#111126);border:1px solid var(--border);border-radius:13px;padding:9px 11px;margin-bottom:7px;display:flex;align-items:center;justify-content:space-between;gap:8px;contain:layout style paint}
.row-item .info{min-width:0;flex:1}
.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.row-item .sub{font-size:10.5px;color:var(--muted);margin-top:2px}
.editor-item{background:var(--card2);border:1px solid var(--border);border-radius:13px;padding:10px;margin-bottom:9px}
.editor-item label{display:block;font-size:10px;color:var(--muted);font-weight:800;margin:6px 0 3px;text-transform:uppercase;letter-spacing:.05em}

.toast{display:none;position:fixed;left:50%;bottom:144px;transform:translate3d(-50%,0,0);background:linear-gradient(135deg,#202048,#151534);color:#fff;padding:10px 16px;border-radius:14px;font-size:13px;font-weight:800;border:1px solid rgba(139,92,246,.65);z-index:400;max-width:90%;text-align:center;box-shadow:0 8px 30px rgba(139,92,246,.35)}
.toast.show{display:block;animation:toastPop .2s cubic-bezier(.22,1,.36,1)}
@keyframes toastPop{from{opacity:0;transform:translate3d(-50%,12px,0) scale(.94)}to{opacity:1;transform:translate3d(-50%,0,0) scale(1)}}
@media (prefers-reduced-motion:reduce){*,*::before,*::after{transition:none!important;animation:none!important}}

</style>
</head>
<body>

<div class="topbar">
  <div class="brand"><span class="bolt">⚡</span><span class="b1">Добрый</span> <span class="b2">Дон</span></div>
  <div class="pills">
    <div class="pill online clickable" id="onlinePill" onclick="openOnline()"><span class="dot"></span><span id="onlineCount">0</span></div>
    <div class="pill vip off" id="vipPill">💎 VIP</div>
    <div class="pill role" id="rolePill">👤 загрузка...</div>
  </div>
</div>

<div class="content" id="content">

  <div class="page active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')">☀ Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')">💲 Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</div>
      <div class="chip" onclick="clearChat()">🧹 Очистить</div>
    </div>
    <div class="chat-list" id="chatList"></div>
  </div>

  <div class="page" id="page-global">
    <div class="card" style="padding:13px 15px;margin-bottom:11px">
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
      <div class="chips" style="margin-top:9px;padding-bottom:0">
        <div class="chip" onclick="setPrompt('Кот в космосе, неон, киберпанк')">🐱 Кот</div>
        <div class="chip" onclick="setPrompt('Ночной Минск, дождь, неон, cinematic')">🌃 Минск</div>
        <div class="chip" onclick="setPrompt('Дерзкий гопник в очках, стиль GTA')">🧢 GTA</div>
      </div>
      <button class="primary wide" style="margin-top:11px" id="genBtn" onclick="generateImage()">✨ Сгенерировать</button>
      <div id="imgResult" style="margin-top:11px"></div>
    </div>
  </div>

  <div class="page" id="page-profile">
    <div id="profileBox"></div>
  </div>

  <div class="page" id="page-settings">
    <div id="settingsBox"></div>
  </div>

  <div class="page" id="page-admin">
    <div class="adm-tabs" id="adminTabs"></div>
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

<div class="nav" id="bottomNav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><span class="ic"><svg viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/><path d="M12 7v5l3 2" opacity=".65"/></svg></span><span>Чат</span></button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><span class="ic"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M3.5 9h17M3.5 15h17"/><path d="M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/></svg></span><span>Глобал</span></button>
  <button class="nav-btn" data-tab="images" onclick="switchTab('images')"><span class="ic"><svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 0 0 0 18h1.5a2.5 2.5 0 0 0 2.5-2.5 2.5 2.5 0 0 1 2.5-2.5H20a4 4 0 0 0 4-4 9 9 0 0 0-12-9z"/><circle cx="7.5" cy="10.5" r="1.2" fill="currentColor" stroke="none"/><circle cx="10.5" cy="7.2" r="1.2" fill="currentColor" stroke="none"/><circle cx="15" cy="7.5" r="1.2" fill="currentColor" stroke="none"/></svg></span><span>Картинки</span></button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><span class="ic"><svg viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/></svg></span><span>Профиль</span></button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><span class="ic"><svg viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/><path d="M12 7v5l3 2" opacity=".65"/></svg></span><span>Настройки</span></button>
  <button class="nav-btn" data-tab="admin" id="navAdmin" style="display:none" onclick="switchTab('admin')"><span class="ic"><svg viewBox="0 0 24 24"><path d="M3 18h18v2H3v-2zm0-2L5 7l4.5 4L12 4.5 14.5 11 19 7l2 9H3z"/></svg></span><span>Админка</span></button>
</div>

<div class="overlay" id="onlineModal"><div class="sheet" id="onlineBody"></div></div>
<div class="overlay" id="userModal"><div class="sheet" id="userBody"></div></div>
<div class="overlay" id="topicModal"><div class="sheet" id="topicBody"></div></div>
<div class="overlay" id="shopModal"><div class="sheet" id="shopBody"></div></div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

const S = {
  profile: null,
  tab: 'chat',
  adminTab: 'overview',
  messages: [],
  global: [],
  shop: [],
  requests: [],
  foundUser: null,
  onlineUsers: [],
  currentUser: null, // открытый профиль другого юзера
  currentTopics: [],
  currentTopic: null,
  sending: false,
  _chatSig: '',
  _profileSig: '',
  _loadingChat: false,
  _loadingGlobal: false,
  _loadingProfile: false,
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
  _toastTimer = setTimeout(() => el.classList.remove('show'), 2400);
}

async function api(path, opts){
  opts = opts || {};
  let ctrl = null, timer = null;
  try {
    ctrl = new AbortController();
    timer = setTimeout(() => { try{ ctrl.abort(); }catch(e){} }, 20000);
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

function renderTop(){
  const p = S.profile;
  if (!p) return;
  const o = $('onlineCount'); if (o) o.textContent = p.online || 1;
  const vp = $('vipPill');
  if (vp) {
    vp.textContent = '💎 VIP';
    vp.className = 'pill vip' + (p.vip ? '' : ' off');
  }
  const rp = $('rolePill');
  if (rp) {
    let txt = '👤 ' + (p.name || ('ID ' + p.uid));
    if (p.is_admin) txt = '👑 Создатель · 💎';
    else if (p.is_mod) txt = '🛡 Модератор' + (p.vip ? ' · 💎' : '');
    rp.textContent = txt;
  }
  const na = $('navAdmin');
  if (na) na.style.display = (p.is_admin || p.is_mod) ? 'flex' : 'none';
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
  else if (tab === 'settings') renderSettings();
  else if (tab === 'admin') renderAdmin();
}

async function loadProfile(force){
  if (S._loadingProfile && !force) return;
  S._loadingProfile = true;
  try {
    const res = await api('/api/profile');
    if (!res || res.error){
      const rp = $('rolePill');
      if (rp) rp.textContent = '👤 ' + ((res && res.error) || 'ошибка');
      return;
    }
    const sig = JSON.stringify(res);
    const changed = sig !== S._profileSig;
    S.profile = res;
    S._profileSig = sig;
    renderTop();
    if (changed){
      if (S.tab === 'profile') renderProfile();
      if (S.tab === 'settings') renderSettings();
      if (S.tab === 'admin') renderAdmin();
    }
  } finally { S._loadingProfile = false; }
}

// ─── Online Modal ───
async function openOnline(){
  $('onlineModal').classList.add('show');
  const body = $('onlineBody');
  body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>👥 Кто сейчас в сети</span><button class="close-x" onclick="closeOnline()">✕</button></div><div class="skel"></div><div class="skel" style="width:70%"></div><div class="skel"></div>';
  const res = await api('/api/online');
  const users = (res && res.users) || [];
  S.onlineUsers = users;
  let html = '<div class="drag"></div><div class="sheet-head"><span>👥 Кто сейчас в сети (' + (users.length || (S.profile ? S.profile.online : 1)) + ')</span>' +
    '<button class="close-x" onclick="closeOnline()">✕</button></div>';
  if (!users.length){
    html += '<div class="card"><div class="muted" style="text-align:center;padding:14px">Никого нет</div></div>';
  } else {
    html += users.map(u => {
      const disp = esc(u.display || u.name || ('ID ' + u.uid));
      const sub = esc(u.username ? ('@' + u.username) : ('ID ' + u.uid));
      const isAt = (u.display || '').startsWith('@');
      const avChar = isAt ? '@' : esc(((u.display || u.name || '?')[0] || '?').toUpperCase());
      let avCls = 'ov-av';
      if (u.is_admin) avCls += ' owner';
      else if (u.is_mod) avCls += ' mod';
      else if (u.vip) avCls += ' vip';
      const badges = (u.badges || []).map(b =>
        '<span class="badge ' + esc(b.cls || 'free') + '">' + esc(b.text) + '</span>'
      ).join('');
      const status = u.banned ? '🚫 забанен' : (u.muted ? '🔇 мут' : 'онлайн');
      const statusCls = (u.banned || u.muted) ? 'ov-status' : 'ov-status';
      const statusColor = u.banned ? '#fca5a5' : (u.muted ? '#fcd34d' : '#86efac');
      return '<div class="ov-user" onclick="openUserProfile(' + u.uid + ')">' +
        '<div class="' + avCls + '">' + avChar + '<span class="on-dot"></span></div>' +
        '<div class="ov-info">' +
          '<div class="ov-name">' + disp + '</div>' +
          '<div class="ov-sub">' + sub + '</div>' +
          '<div class="ov-rank">Lv.' + u.level + ' · ' + esc(u.rank || 'Новичок') + '</div>' +
          '<div class="ov-badges">' + badges + '</div>' +
        '</div>' +
        '<div class="' + statusCls + '" style="color:' + statusColor + '">' + status + '</div>' +
      '</div>';
    }).join('');
  }
  body.innerHTML = html;
}
function closeOnline(){ $('onlineModal').classList.remove('show'); }

// ─── User Profile Modal ───
async function openUserProfile(uid){
  closeOnline();
  $('userModal').classList.add('show');
  const body = $('userBody');
  body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>Профиль</span><button class="close-x" onclick="closeUserProfile()">✕</button></div><div class="skel" style="height:70px"></div><div class="skel"></div><div class="skel" style="width:70%"></div>';
  const res = await api('/api/user/profile', {method:'POST', body: JSON.stringify({uid: uid})});
  if (!res || res.error){
    body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>Профиль</span><button class="close-x" onclick="closeUserProfile()">✕</button></div><div class="card"><div class="muted">' + esc((res && res.error) || 'Ошибка') + '</div></div>';
    return;
  }
  S.currentUser = res.user;
  S.currentTopics = res.topics || [];
  const perms = res.permissions || {};
  renderUserProfileModal(res.user, res.topics || [], perms);
}
function closeUserProfile(){ $('userModal').classList.remove('show'); S.currentUser = null; }

function renderUserProfileModal(u, topics, perms){
  const body = $('userBody');
  let avCls = 'user-hero-av';
  if (u.is_admin) avCls += ' owner';
  else if (u.is_mod) avCls += ' mod';
  else if (u.vip) avCls += ' vip';
  const initial = esc((u.name || '?')[0].toUpperCase());
  const badgesHtml = (u.badges || []).map(b =>
    '<span class="badge ' + esc(b.cls || 'free') + '">' + esc(b.text) + '</span>'
  ).join(' ');
  const vipLine = u.vip && u.premium_until
    ? '<div class="muted" style="margin-top:4px">💎 VIP до ' + esc(String(u.premium_until).slice(0, 16)) + '</div>'
    : '';
  const statusLine = (u.banned ? '<span class="badge ban">🚫 Забанен</span>' : '') +
    (u.muted ? '<span class="badge warn">🔇 Мут</span>' : '') +
    (u.warns ? '<span class="badge warn">⚠ ' + u.warns + '</span>' : '');

  let html = '<div class="drag"></div>' +
    '<div class="sheet-head"><span>Профиль пользователя</span><button class="close-x" onclick="closeUserProfile()">✕</button></div>' +
    '<div class="user-hero">' +
      '<div class="' + avCls + '">' + initial + '</div>' +
      '<div class="user-hero-info">' +
        '<div class="user-hero-name">' + esc(u.name) + '</div>' +
        '<div class="user-hero-un">' + (u.username ? '@' + esc(u.username) : 'ID ' + u.uid) + '</div>' +
        '<div class="user-hero-badges">' + badgesHtml + '</div>' +
        vipLine +
      '</div>' +
    '</div>';

  if (statusLine) html += '<div class="card" style="padding:10px 13px">' + statusLine + '</div>';

  html += '<div class="card">' +
    '<div class="row" style="margin-bottom:5px"><b>' + esc(u.rank) + '</b><span class="muted">Ур. ' + u.level + '</span></div>' +
    '<div class="bar"><div class="bar-fill" style="width:' + u.xp_pct + '%"></div></div>' +
    '<div class="row" style="font-size:11.5px;color:var(--muted)"><span>' + u.xp_prog + '/' + u.xp_need + ' XP</span><span>до ' + (u.level + 1) + ': ' + u.xp_next + ' XP</span></div>' +
    '<div class="grid3" style="margin-top:12px">' +
      '<div class="stat"><div class="l">Запросов ⚡</div><div class="v">' + u.requests_total + '</div></div>' +
      '<div class="stat"><div class="l">Стрик 🔥</div><div class="v">' + u.streak + '</div></div>' +
      '<div class="stat"><div class="l">Рефералы 👥</div><div class="v">' + u.referrals + '</div></div>' +
      '<div class="stat"><div class="l">Ачивки 🎖</div><div class="v">' + u.achievements + '</div></div>' +
      '<div class="stat"><div class="l">Лимит</div><div class="v">' + u.limit_val + '</div></div>' +
      '<div class="stat"><div class="l">Варны ⚠</div><div class="v">' + (u.warns || 0) + '</div></div>' +
    '</div>' +
  '</div>';

  // Topics
  if (topics.length){
    html += '<div class="card"><div class="card-title">🧠 Темы (' + topics.length + ')</div>';
    topics.forEach(t => {
      html += '<div class="topic-item" onclick="openTopicMessages(' + u.uid + ', \'' + esc(t.id) + '\')">' +
        '<div class="topic-emoji">' + (t.active ? '🟢' : '🧠') + '</div>' +
        '<div class="topic-info">' +
          '<div class="topic-title">' + esc(t.title) + '</div>' +
          '<div class="topic-sub">' + t.count + ' сообщений</div>' +
        '</div>' +
        '<div class="topic-arrow">›</div>' +
      '</div>';
    });
    html += '</div>';
  } else if (perms.can_moderate || perms.is_self){
    html += '<div class="card"><div class="card-title">🧠 Темы</div><div class="muted" style="text-align:center;padding:8px">Тем пока нет</div></div>';
  }

  // Actions
  if (perms.can_manage || perms.can_moderate){
    html += '<div class="card"><div class="card-title">⚙️ Действия</div><div class="act-grid" style="display:flex;flex-wrap:wrap;gap:8px">';
    if (perms.can_manage){
      html += '<button class="sm ok" onclick="userAct(\'give_vip\',7)">+7 VIP</button>';
      html += '<button class="sm" onclick="userAct(\'remove_vip\')">-VIP</button>';
      html += '<button class="sm primary" onclick="userAct(\'give_requests\',10)">+10 ⚡</button>';
      html += '<button class="sm" onclick="userAct(\'give_requests\',50)">+50 ⚡</button>';
      html += '<button class="sm" onclick="userAct(\'reset_limits\')">Сброс лимитов</button>';
      html += '<button class="sm" onclick="userAct(\'reset_xp\')">Сброс XP</button>';
    }
    if (perms.can_moderate){
      if (u.muted){
        html += '<button class="sm ok" onclick="userAct(\'unmute\')">🔊 Снять мут</button>';
      } else {
        html += '<button class="sm danger" onclick="userAct(\'mute\',60)">🔇 Мут 60м</button>';
        html += '<button class="sm danger" onclick="userAct(\'mute\',1440)">🔇 Мут 1д</button>';
      }
      html += '<button class="sm" onclick="userAct(\'warn\')">⚠ Варн</button>';
      html += '<button class="sm danger" onclick="userAct(\'ban_toggle\')">' + (u.banned ? '✅ Разбанить' : '🚫 Забанить') + '</button>';
    }
    if (perms.can_manage && !u.is_admin){
      html += '<button class="sm danger" onclick="userAct(\'delete\')">🗑 Удалить</button>';
    }
    html += '</div></div>';
  }

  body.innerHTML = html;
}

async function userAct(action, value){
  if (!S.currentUser) return;
  if (action === 'delete' && !confirm('Удалить пользователя ID ' + S.currentUser.uid + '?')) return;
  const res = await api('/api/admin/user_action', {
    method:'POST',
    body: JSON.stringify({uid: S.currentUser.uid, action: action, value: value || 0})
  });
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok){
    if (action === 'delete'){ closeUserProfile(); return; }
    // Перезагружаем профиль
    await openUserProfile(S.currentUser.uid);
  }
}

// ─── Topic Messages ───
async function openTopicMessages(uid, tid){
  $('topicModal').classList.add('show');
  const body = $('topicBody');
  body.innerHTML = '<div class="drag"></div><div class="sheet-head"><span>Сообщения</span><button class="close-x" onclick="closeTopicMessages()">✕</button></div><div class="skel"></div><div class="skel"></div><div class="skel" style="width:60%"></div>';
  const res = await api('/api/user/topic_messages', {method:'POST', body: JSON.stringify({uid: uid, tid: tid})});
  const msgs = (res && res.messages) || [];
  const topicTitle = res && res.topic ? res.topic.title : 'Тема';
  let html = '<div class="drag"></div>' +
    '<div class="sheet-head"><span>🧠 ' + esc(topicTitle) + '</span>' +
    '<button class="close-x" onclick="closeTopicMessages()">✕</button></div>';
  if (!msgs.length){
    html += '<div class="card"><div class="muted" style="text-align:center;padding:14px">Сообщений нет</div></div>';
  } else {
    msgs.forEach(m => {
      const role = m.role || 'assistant';
      let cls = 'tmsg ' + (role === 'user' ? 'user' : 'assistant');
      if (m.admin) cls = 'tmsg admin-msg';
      let head = '';
      if (role === 'user') head = '👤 Пользователь';
      else if (m.admin) head = '👑 Создатель';
      else head = '🤖 Бот';
      html += '<div class="' + cls + '"><div class="tmsg-head">' + head + '</div>' + esc(m.content || '') + '</div>';
    });
  }
  body.innerHTML = html;
}
function closeTopicMessages(){ $('topicModal').classList.remove('show'); }

// ─── Chat ───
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
    av.className = 'av-bot';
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
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center;padding:14px">Напиши первое сообщение — я отвечу.</div></div>';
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
function quickAsk(t){ const inp = $('chatInput'); if (!inp) return; inp.value = t; sendChat(); }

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

// ─── Global chat ───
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
    '<span class="badge ' + esc(b.cls || 'free') + '">' + esc(b.text) + '</span>'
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
        '<button class="xs" onclick="event.stopPropagation();modAction(\'warn\',' + u + ')">⚠ Варн</button>' +
        (m.muted
          ? '<button class="xs ok" onclick="event.stopPropagation();modAction(\'unmute\',' + u + ')">🔊 Снять мут</button>'
          : '<button class="xs danger" onclick="event.stopPropagation();modAction(\'mute\',' + u + ', 10)">🔇 Мут 10м</button>') +
        '<button class="xs danger" onclick="event.stopPropagation();modAction(\'mute\',' + u + ', 1440)">🔇 1д</button>' +
        '<button class="xs danger" onclick="event.stopPropagation();modAction(\'ban\',' + u + ')">🚫 Бан</button>' +
      '</div>';
  }
  wrap.innerHTML =
    '<div class="g-head"><div class="g-user" onclick="openUserProfile(' + m.uid + ')">' +
      '<div class="g-av">' + initial + '</div>' +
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
    box.innerHTML = '<div class="card"><div class="muted" style="text-align:center;padding:14px">Пока никто не писал в глобальный чат.</div></div>';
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
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok){
    if (S.tab === 'global') loadGlobal(true);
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

// ─── Images ───
function setPrompt(p){ $('imgPrompt').value = p; }

async function generateImage(){
  const prompt = $('imgPrompt').value.trim();
  if (!prompt){ toast('Опиши картинку'); return; }
  const btn = $('genBtn');
  btn.disabled = true; btn.textContent = '⏳ Рисую...';
  const res = await api('/api/image', {method:'POST', body: JSON.stringify({prompt: prompt})});
  if (res && res.url){
    $('imgResult').innerHTML = '<img decoding="async" loading="lazy" src="' + esc(res.url) + '" style="width:100%;border-radius:16px;margin-top:8px">';
  } else toast((res && res.error) || 'Не удалось');
  btn.disabled = false; btn.textContent = '✨ Сгенерировать';
}

// ─── Profile (self) ───
function renderProfile(){
  const p = S.profile;
  if (!p) return;
  const badgesHtml = (p.badges || []).map(b =>
    '<span class="badge ' + esc(b.cls || 'free') + '">' + esc(b.text) + '</span>'
  ).join(' ');
  const initial = esc((p.name || 'Д')[0].toUpperCase());
  let avCls = 'prof-av';
  if (p.is_admin) avCls += ' owner';
  else if (p.vip) avCls += ' vip';
  $('profileBox').innerHTML =
    '<div class="card">' +
      '<div class="prof-head">' +
        '<div class="' + avCls + '">' + initial + '</div>' +
        '<div style="flex:1;min-width:0">' +
          '<div style="font-weight:900;font-size:17px;letter-spacing:-.02em">' + esc(p.name) + '</div>' +
          '<div class="muted">' + (p.username ? '@' + esc(p.username) : ('ID ' + p.uid)) + '</div>' +
          '<div style="margin-top:6px;display:flex;gap:5px;flex-wrap:wrap">' + badgesHtml + '</div>' +
        '</div>' +
      '</div>' +
      '<div class="row" style="margin-bottom:5px"><b>' + esc(p.rank) + '</b><span class="muted">Ур. ' + p.level + '</span></div>' +
      '<div class="bar"><div class="bar-fill" style="width:' + p.xp_pct + '%"></div></div>' +
      '<div class="row" style="font-size:11.5px;color:var(--muted)"><span>' + p.xp_prog + '/' + p.xp_need + ' XP</span><span>до ' + (p.level + 1) + ': ' + p.xp_next + ' XP</span></div>' +
      '<div class="grid3" style="margin-top:13px">' +
        '<div class="stat"><div class="l">Осталось ⚡</div><div class="v">' + p.requests_total + '</div></div>' +
        '<div class="stat"><div class="l">Сегодня</div><div class="v">' + p.used_today + '/' + p.limit_val + '</div></div>' +
        '<div class="stat"><div class="l">Стрик 🔥</div><div class="v">' + p.streak + '</div></div>' +
        '<div class="stat"><div class="l">Рефералы 👥</div><div class="v">' + p.referrals + '</div></div>' +
        '<div class="stat"><div class="l">Ачивки 🎖</div><div class="v">' + p.achievements + '</div></div>' +
        '<div class="stat"><div class="l">Рулетка 🎁</div><div class="v">' + (p.bonus_requests || 0) + '</div></div>' +
      '</div>' +
      '<div style="display:flex;flex-direction:column;gap:9px;margin-top:13px">' +
        '<button class="gold wide" onclick="spinRoulette()">🎰 Крутить рулетку</button>' +
        '<button class="primary wide" onclick="openShop()">🛒 VIP Магазин & Запросы</button>' +
      '</div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🎟 Промокод</div>' +
      '<div style="display:flex;gap:8px"><input id="promoInput" placeholder="Введи промокод..."><button class="primary sm" onclick="applyPromo()">ОК</button></div>' +
    '</div>' +
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div>' +
      '<div style="font-size:12px;word-break:break-all;background:rgba(13,10,28,.85);padding:11px;border-radius:12px;border:1px solid var(--border)">' + esc(p.ref_link) + '</div>' +
      '<button class="sm" style="margin-top:9px" onclick="copyRef()">📋 Скопировать</button>' +
    '</div>';
}

async function spinRoulette(){
  const res = await api('/api/roulette', {method:'POST', body: JSON.stringify({})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) loadProfile(true);
}

async function applyPromo(){
  const code = ($('promoInput').value || '').trim();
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

// ─── Settings ───
function renderSettings(){
  const p = S.profile;
  const box = $('settingsBox');
  if (!p){
    box.innerHTML = '<div class="card"><div class="skel"></div><div class="skel"></div></div>';
    return;
  }
  box.innerHTML =
    '<div class="card"><div class="card-title">⚙️ Настройки стиля</div>' +
      '<div class="row" style="margin-bottom:12px"><div>🔊 Голосовые ответы</div>' +
      '<div class="switch ' + (p.voice_reply ? 'on' : '') + '" onclick="toggleSetting(\'voice_reply\')"></div></div>' +
      '<div class="row" style="margin-bottom:12px"><div>🤬 Маты</div>' +
      '<div class="switch ' + (p.mat ? 'on' : '') + '" onclick="toggleSetting(\'mat\')"></div></div>' +
      '<div style="display:flex;gap:7px;flex-wrap:wrap;margin-top:10px">' +
        '<div class="chip" style="' + (p.style === 'toxic' ? 'background:linear-gradient(135deg,#7c3aed,#a855f7);color:#fff;border-color:transparent' : '') + '" onclick="setStyle(\'toxic\')">😈 Дерзкий</div>' +
        '<div class="chip" style="' + (p.style === 'friendly' ? 'background:linear-gradient(135deg,#7c3aed,#a855f7);color:#fff;border-color:transparent' : '') + '" onclick="setStyle(\'friendly\')">🙂 Дружелюбный</div>' +
        '<div class="chip" style="' + (p.style === 'short' ? 'background:linear-gradient(135deg,#7c3aed,#a855f7);color:#fff;border-color:transparent' : '') + '" onclick="setStyle(\'short\')">⚡ Короткий</div>' +
      '</div>' +
      '<button class="primary wide" style="margin-top:13px" onclick="openShop()">🛒 VIP Магазин & Запросы</button>' +
    '</div>';
}

async function toggleSetting(key){
  if (!S.profile) return;
  S.profile[key] = !S.profile[key];
  await api('/api/settings', {method:'POST', body: JSON.stringify({[key]: S.profile[key]})});
  renderSettings();
}

async function setStyle(style){
  if (!S.profile) return;
  S.profile.style = style;
  await api('/api/settings', {method:'POST', body: JSON.stringify({style: style})});
  toast('Стиль: ' + style);
  renderSettings();
}

// ─── Admin panel ───
function renderAdminTabs(){
  const tabs = [
    ['overview', '📊 Обзор'],
    ['users', '👥 Юзеры'],
    ['promos', '🎟 Промокоды'],
    ['broadcast', '📢 Рассылка'],
    ['shop', '🛒 Магазин'],
    ['requests', '📥 Заявки'],
    ['mods', '🛡 Модеры'],
  ];
  $('adminTabs').innerHTML = tabs.map(([id, label]) =>
    '<div class="adm-tab ' + (S.adminTab === id ? 'active' : '') + '" onclick="setAdminTab(\'' + id + '\')">' + label + '</div>'
  ).join('');
}

function setAdminTab(t){
  S.adminTab = t;
  renderAdmin();
}

async function renderAdmin(){
  const p = S.profile;
  if (!p || (!p.is_admin && !p.is_mod)) return;
  renderAdminTabs();
  const box = $('adminBox');
  
  if (S.adminTab === 'overview'){
    box.innerHTML = '<div class="card"><div class="skel"></div><div class="skel" style="width:70%"></div></div>';
    const res = await api('/api/admin/overview');
    if (!res || res.error){
      box.innerHTML = '<div class="card"><div class="muted">' + esc((res && res.error) || 'Ошибка') + '</div></div>';
      return;
    }
    const provs = res.providers || [];
    const provHtml = provs.map(pv =>
      '<div class="prov-item">' +
        '<div class="prov-top"><span class="prov-name">' + esc(pv.name) + '</span> - <span class="prov-dot"></span> · OK: ' + (pv.ok || 0) +
        ' · ERR: ' + (pv.err || 0) + ' · ср. ' + esc(pv.avg || '-') + '</div>' +
        '<div class="prov-sub">токены: ' + (pv.tokens_in || 0) + ' вх / ' + (pv.tokens_out || 0) + ' исх · сегодня: ' + (pv.today || 0) + '</div>' +
      '</div>'
    ).join('');
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-title">👑 ОБЗОР</div>' +
        '<div class="grid3">' +
          '<div class="stat"><div class="l">Юзеров</div><div class="v">' + (res.users || 0) + '</div></div>' +
          '<div class="stat gold"><div class="l">VIP</div><div class="v">' + (res.vip || 0) + '</div></div>' +
          '<div class="stat green"><div class="l">Сегодня</div><div class="v">' + (res.active_today || 0) + '</div></div>' +
          '<div class="stat purple"><div class="l">Запросов</div><div class="v">' + (res.requests_today || 0) + '</div></div>' +
          '<div class="stat"><div class="l">Рефералы</div><div class="v">' + (res.referrals || 0) + '</div></div>' +
          '<div class="stat"><div class="l">Модеры</div><div class="v">' + (res.mods || 0) + '</div></div>' +
          '<div class="stat red"><div class="l">Бан</div><div class="v">' + (res.banned || 0) + '</div></div>' +
          '<div class="stat gold"><div class="l">Мут</div><div class="v">' + (res.muted || 0) + '</div></div>' +
          '<div class="stat purple"><div class="l">Токены</div><div class="v">' + (res.tokens || 0) + '</div></div>' +
        '</div>' +
      '</div>' +
      '<div class="card">' +
        '<div class="card-title">📡 ПРОВАЙДЕРЫ</div>' +
        (provHtml || '<div class="muted">Нет данных</div>') +
      '</div>' +
      '<div class="card">' +
        '<div class="card-title">⚙️ ЛИМИТ ПО УМОЛЧАНИЮ</div>' +
        '<div class="row"><span class="muted">Базовый дневной лимит</span><b style="font-size:17px;color:#fde68a">' + (res.default_limit || 10) + ' ⚡</b></div>' +
        (res.pending_requests ? '<div class="row" style="margin-top:9px"><span class="muted">Новых заявок в магазине</span><b style="color:#fde68a">' + res.pending_requests + '</b></div>' : '') +
        '<button class="primary wide" style="margin-top:11px" onclick="setAdminTab(\'users\')">👥 Найти пользователя</button>' +
        '<button class="sm wide" style="margin-top:8px" onclick="openOnline()">🟢 Кто сейчас в сети (' + (res.online || 1) + ')</button>' +
      '</div>';
  }
  else if (S.adminTab === 'users'){
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-title">👥 ПОИСК ПОЛЬЗОВАТЕЛЯ</div>' +
        '<input id="adminSearchInput" placeholder="ID или @username">' +
        '<button class="primary wide" style="margin-top:11px" onclick="adminFindUser()">Найти</button>' +
        '<div class="muted" style="margin-top:10px;text-align:center">Нажми на пользователя из «Кто в сети» или введи ID/username</div>' +
      '</div>';
  }
  else if (S.adminTab === 'promos'){
    const res = await api('/api/admin/promos');
    const promos = (res && res.promos) || [];
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-title">🎟 СОЗДАТЬ ПРОМОКОД</div>' +
        '<input id="newPromoCode" placeholder="КОД (например VIP2025)">' +
        '<div class="grid2" style="margin-top:9px">' +
          '<input id="newPromoDays" type="number" placeholder="Дней VIP" value="7">' +
          '<input id="newPromoUses" type="number" placeholder="Активаций" value="10">' +
        '</div>' +
        '<button class="primary wide" style="margin-top:11px" onclick="adminCreatePromo()">➕ Создать</button>' +
      '</div>' +
      '<div class="card"><div class="card-title">СПИСОК ПРОМОКОДОВ</div>' +
        (promos.length ? promos.map(pr =>
          '<div class="row-item"><div><b>' + esc(pr.code) + '</b><div class="muted">+' + (pr.days || 0) + 'д VIP · ' +
          (pr.uses_left != null ? pr.uses_left : pr.uses || 0) + ' активаций</div></div>' +
          '<button class="sm danger" onclick="adminDelPromo(\'' + esc(pr.code) + '\')">🗑</button></div>'
        ).join('') : '<div class="muted" style="text-align:center;padding:8px">Промокодов пока нет</div>') +
      '</div>';
  }
  else if (S.adminTab === 'broadcast'){
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-title">📢 РАССЫЛКА ВСЕМ</div>' +
        '<textarea id="bcText" placeholder="Текст рассылки (поддерживается HTML)"></textarea>' +
        '<button class="primary wide" style="margin-top:11px" onclick="adminBroadcast()">🚀 Отправить всем</button>' +
      '</div>';
  }
  else if (S.adminTab === 'shop'){
    const res = await api('/api/shop');
    S.shop = (res && res.items) || [];
    let html = '<div class="card"><div class="card-title">🛒 РЕДАКТОР МАГАЗИНА</div>';
    html += S.shop.map(it =>
      '<div class="editor-item" data-id="' + esc(it.id) + '" data-section="' + esc(it.section || 'vip') + '">' +
        '<label>Название</label><input class="f-title" value="' + esc(it.title || '') + '">' +
        '<label>Цена</label><input class="f-price" value="' + esc(it.price || '') + '">' +
        '<label>Бейдж</label><input class="f-badge" value="' + esc(it.badge || '') + '">' +
        '<div class="grid2" style="margin-top:7px">' +
          '<div><label>Дней VIP</label><input class="f-days" type="number" value="' + (it.days || 0) + '"></div>' +
          '<div><label>Запросов</label><input class="f-req" type="number" value="' + (it.requests || 0) + '"></div>' +
        '</div>' +
        '<label>Описание (по строке)</label><textarea class="f-lines">' + esc((it.lines || []).join('\n')) + '</textarea>' +
      '</div>'
    ).join('');
    html += '<button class="primary wide" onclick="saveShop()">💾 Сохранить магазин</button></div>';
    box.innerHTML = html;
  }
  else if (S.adminTab === 'requests'){
    const res = await api('/api/shop/requests');
    const reqs = (res && res.requests) || [];
    if (!reqs.length){
      box.innerHTML = '<div class="card"><div class="muted" style="text-align:center;padding:14px">Заявок нет</div></div>';
    } else {
      box.innerHTML = '<div class="card"><div class="card-title">📥 ЗАЯВКИ</div>' +
        reqs.map(r => {
          const dt = new Date((r.ts || 0) * 1000).toLocaleString();
          return '<div class="editor-item">' +
            '<div style="font-weight:900">' + esc(r.title || r.item_id) + ' <span style="color:#fde68a">' + esc(r.price || '') + '</span></div>' +
            '<div class="muted" style="margin:5px 0">👤 ' + esc(r.name || '') + ' (ID ' + r.uid + ') · ' + dt + '</div>' +
            '<div style="display:flex;gap:8px;margin-top:9px">' +
              '<button class="ok sm" style="flex:1" onclick="approveReq(\'' + esc(r.id) + '\')">✅ Выдать</button>' +
              '<button class="danger sm" style="flex:1" onclick="rejectReq(\'' + esc(r.id) + '\')">❌ Отклонить</button>' +
            '</div>' +
          '</div>';
        }).join('') + '</div>';
    }
  }
  else if (S.adminTab === 'mods'){
    const res = await api('/api/admin/moderators');
    const mods = (res && res.moderators) || [];
    box.innerHTML =
      '<div class="card">' +
        '<div class="card-title">🛡 УПРАВЛЕНИЕ МОДЕРАМИ</div>' +
        '<input id="modUid" placeholder="ID пользователя">' +
        '<div class="grid2" style="margin-top:9px">' +
          '<button class="ok sm" onclick="setMod(true)">➕ Выдать</button>' +
          '<button class="danger sm" onclick="setMod(false)">➖ Снять</button>' +
        '</div>' +
      '</div>' +
      '<div class="card"><div class="card-title">СПИСОК МОДЕРАТОРОВ</div>' +
        (mods.length ? mods.map(u =>
          '<div class="row-item">' +
            '<div style="display:flex;align-items:center;gap:9px;cursor:pointer" onclick="openUserProfile(' + u + ')">' +
              '<div class="badge mod">🛡 Мод</div><b>ID ' + u + '</b>' +
            '</div>' +
            '<button class="xs danger" onclick="setModUid(' + u + ', false)">Снять</button>' +
          '</div>'
        ).join('') : '<div class="muted" style="text-align:center;padding:8px">Модераторов пока нет</div>') +
      '</div>';
  }
}

async function adminFindUser(){
  const val = ($('adminSearchInput').value || '').trim();
  if (!val){ toast('Введи ID или @username'); return; }
  const res = await api('/api/admin/user_find', {method:'POST', body: JSON.stringify({query: val})});
  if (!res || res.error || !res.user){
    toast((res && res.error) || 'Пользователь не найден');
    return;
  }
  openUserProfile(res.user.uid);
}

async function adminCreatePromo(){
  const code = ($('newPromoCode').value || '').trim().toUpperCase();
  const days = parseInt($('newPromoDays').value || '7', 10);
  const uses = parseInt($('newPromoUses').value || '10', 10);
  if (!code){ toast('Введи код'); return; }
  const res = await api('/api/admin/promo_create', {method:'POST', body: JSON.stringify({code, days, uses})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) renderAdmin();
}

async function adminDelPromo(code){
  const res = await api('/api/admin/promo_delete', {method:'POST', body: JSON.stringify({code})});
  toast((res && (res.message || res.error)) || 'Удалён');
  if (res && res.ok) renderAdmin();
}

async function adminBroadcast(){
  const text = ($('bcText').value || '').trim();
  if (!text){ toast('Напиши текст'); return; }
  if (!confirm('Отправить всем пользователям?')) return;
  const res = await api('/api/admin/broadcast', {method:'POST', body: JSON.stringify({text})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) $('bcText').value = '';
}

async function saveShop(){
  const items = [];
  document.querySelectorAll('#adminBox .editor-item').forEach(el => {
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
  const res = await api('/api/shop/save', {method:'POST', body: JSON.stringify({items})});
  toast(res && res.ok ? '✅ Магазин сохранён' : ((res && res.error) || 'Ошибка'));
  if (res && res.ok) renderAdmin();
}

async function approveReq(id){
  const res = await api('/api/shop/requests/approve', {method:'POST', body: JSON.stringify({id})});
  toast(res && res.ok ? '✅ Выдано' : ((res && res.error) || 'Ошибка'));
  if (res && res.ok) renderAdmin();
}

async function rejectReq(id){
  const res = await api('/api/shop/requests/reject', {method:'POST', body: JSON.stringify({id})});
  toast(res && res.ok ? 'Отклонено' : ((res && res.error) || 'Ошибка'));
  if (res && res.ok) renderAdmin();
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
  if (res && res.ok) renderAdmin();
}

// ─── Shop Modal ───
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
  const html = '<div class="drag"></div>' +
    '<div class="sheet-head"><span>🛒 VIP Магазин</span><button class="close-x" onclick="closeShop()">✕</button></div>' +
    '<div class="shop-hero"><div class="shop-hero-icon">💎</div>' +
    '<div><div style="font-weight:900;font-size:15px;letter-spacing:-.01em">VIP Пропуск & Запросы</div>' +
    '<div class="muted" style="margin-top:3px">👑 Выдача после подтверждения заявки</div></div></div>' +
    '<div class="shop-sec-title">👑 VIP ПРОПУСК (БЕЗЛИМИТ + X2 XP)</div>' +
    '<div class="shop-grid">' + vip.map(cardVip).join('') + '</div>' +
    '<div class="shop-sec-title">⚡ ДОП. ЗАПРОСЫ (НАВСЕГДА)</div>' +
    '<div class="shop-grid req">' + req.map(cardReq).join('') + '</div>';
  $('shopBody').innerHTML = html;
}

async function buyItem(id){
  const res = await api('/api/shop/buy', {method:'POST', body: JSON.stringify({id})});
  toast((res && (res.message || res.error)) || 'Готово');
  if (res && res.ok) closeShop();
}

// init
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

<script>
(function(){
  // Красим иконку профиля/настроек, если нужно
  const styleSettings = () => {
    const box = document.getElementById('settingsBox');
    if (!box) return;
    // Проверяем, есть ли уже наша панель настроек
    if (document.getElementById('botSettingsPanel')) return;
    const wrap = document.createElement('div');
    wrap.id = 'botSettingsPanel';
    wrap.className = 'card';
    wrap.style.marginTop = '10px';
    wrap.innerHTML = `
      <div class="card-title">⚙️ Настройки общения бота</div>
      <div class="settings-grid">
        <div class="settings-row">
          <div><div class="s-title">Маты и жёсткий юмор</div><div class="s-sub">Разрешить боту ругаться</div></div>
          <div class="switch" id="setMat"></div>
        </div>
        <div class="settings-row">
          <div><div class="s-title">Голосовые ответы</div><div class="s-sub">Озвучивать ответы в чате</div></div>
          <div class="switch" id="setVoice"></div>
        </div>
        <div class="settings-row">
          <div><div class="s-title">Эмодзи</div><div class="s-sub">Использовать смайлики в ответах</div></div>
          <div class="switch" id="setEmoji"></div>
        </div>
        <div class="settings-row">
          <div><div class="s-title">Помнить контекст</div><div class="s-sub">Учитывать темы и историю</div></div>
          <div class="switch" id="setMemory"></div>
        </div>
        <div>
          <div class="s-title" style="margin-bottom:6px;font-size:12px;color:var(--muted);font-weight:800;text-transform:uppercase">Стиль общения</div>
          <div class="chips" id="setStyleChips">
            <div class="chip" data-style="toxic">🔥 Дерзкий</div>
            <div class="chip" data-style="friendly">🤝 Добрый</div>
            <div class="chip" data-style="smart">🧠 Умный</div>
            <div class="chip" data-style="funny">😂 Юмор</div>
            <div class="chip" data-style="short">⚡ Краткий</div>
            <div class="chip" data-style="flirty">😏 Флирт</div>
          </div>
        </div>
        <div>
          <div class="s-title" style="margin-bottom:6px;font-size:12px;color:var(--muted);font-weight:800;text-transform:uppercase">Длина ответа</div>
          <div class="chips" id="setLenChips">
            <div class="chip" data-len="short">Коротко</div>
            <div class="chip" data-len="medium">Средне</div>
            <div class="chip" data-len="detailed">Подробно</div>
          </div>
        </div>
        <button class="primary wide" id="saveBotSettings">💾 Сохранить настройки</button>
      </div>
    `;
    box.appendChild(wrap);

    const state = {
      mat: true,
      voice_reply: false,
      emoji: true,
      memory: true,
      style: 'toxic',
      length: 'medium'
    };
    const p = S.profile || {};
    if (typeof p.mat === 'boolean') state.mat = p.mat;
    if (typeof p.voice_reply === 'boolean') state.voice_reply = p.voice_reply;
    if (typeof p.emoji === 'boolean') state.emoji = p.emoji;
    if (typeof p.memory === 'boolean') state.memory = p.memory;
    if (p.style) state.style = p.style;
    if (p.length) state.length = p.length;

    const upd = () => {
      document.getElementById('setMat').classList.toggle('on', !!state.mat);
      document.getElementById('setVoice').classList.toggle('on', !!state.voice_reply);
      document.getElementById('setEmoji').classList.toggle('on', !!state.emoji);
      document.getElementById('setMemory').classList.toggle('on', !!state.memory);
      document.querySelectorAll('#setStyleChips .chip').forEach(c => c.classList.toggle('active', c.dataset.style === state.style));
      document.querySelectorAll('#setLenChips .chip').forEach(c => c.classList.toggle('active', c.dataset.len === state.length));
    };
    upd();

    document.getElementById('setMat').onclick = () => { state.mat = !state.mat; upd(); };
    document.getElementById('setVoice').onclick = () => { state.voice_reply = !state.voice_reply; upd(); };
    document.getElementById('setEmoji').onclick = () => { state.emoji = !state.emoji; upd(); };
    document.getElementById('setMemory').onclick = () => { state.memory = !state.memory; upd(); };
    document.querySelectorAll('#setStyleChips .chip').forEach(c => c.onclick = () => { state.style = c.dataset.style; upd(); });
    document.querySelectorAll('#setLenChips .chip').forEach(c => c.onclick = () => { state.length = c.dataset.len; upd(); });

    document.getElementById('saveBotSettings').onclick = async () => {
      const res = await api('/api/settings', {method:'POST', body: JSON.stringify(state)});
      if (res.ok) {
        toast('✅ Настройки сохранены! Бот теперь слушается');
        if (S.profile) Object.assign(S.profile, state);
      } else toast(res.error || 'Ошибка сохранения');
    };
  };

  // Патчим рендер админки/настроек
  const origRenderAdminTab = window.renderAdminTab;
  window.renderAdminTab = function(){
    if (origRenderAdminTab) origRenderAdminTab();
    styleSettings();
  };

  // Слушаем вкладку
  const origSwitch = window.switchTab;
  window.switchTab = function(t){
    if (origSwitch) origSwitch(t);
    if (t === 'admin') setTimeout(styleSettings, 60);
  };

  // Автоскролл и озвучка ответа из MiniApp
  const origSendChat = window.sendChat;
  window.sendChat = async function(){
    if (S.sending) return;
    const inp = document.getElementById('chatInput');
    const text = inp.value.trim();
    if (!text) return;
    inp.value = '';
    S.messages.push({role:'user', content:text});
    if (window.renderChat) renderChat();
    S.sending = true;
    try {
      const res = await api('/api/chat', {method:'POST', body: JSON.stringify({text: text})});
      if (res.reply) S.messages.push({role:'assistant', content: res.reply});
      else if (res.error) toast(res.error);
      if (res.audio && res.audio.length > 50) {
        try {
          const audio = new Audio('data:audio/mp3;base64,' + res.audio);
          audio.play().catch(()=>{});
        } catch(e){}
      }
    } catch(e){ toast('Ошибка сети'); }
    S.sending = false;
    if (window.renderChat) renderChat();
  };
})();
</script>


<script>
(function(){
  // Оключаем двойной тап-зум и лишние рефлоу в Telegram WebView
  document.addEventListener('touchstart', function(e){
    if (e.touches.length > 1) e.preventDefault();
  }, {passive:false});
  // Плавный passive-скролл для всех контейнеров
  window.addEventListener('load', function(){
    document.querySelectorAll('.content, .sheet').forEach(function(el){
      el.style.webkitOverflowScrolling = 'touch';
    });
  });
})();
</script>

<script id="ultra-ui-v6">
(function(){
  if (window.__ultraV6Loaded) return;
  window.__ultraV6Loaded = true;

  window._AVATARS = window._AVATARS || {};
  window._ONLINE_USERS = window._ONLINE_USERS || [];
  window._PROFILES = window._PROFILES || {};
  window._SHOP_ITEMS = window._SHOP_ITEMS || [];

  function esc(s){ return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;'); }
  function selfPhoto(){ try { return (window.Telegram && Telegram.WebApp && Telegram.WebApp.initDataUnsafe && Telegram.WebApp.initDataUnsafe.user && Telegram.WebApp.initDataUnsafe.user.photo_url) || ''; } catch(e){ return ''; } }

  const BOT_AVATAR_URI = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%237c3aed'/%3E%3Cstop offset='50%25' stop-color='%23ec4899'/%3E%3Cstop offset='100%25' stop-color='%23f59e0b'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect width='64' height='64' rx='32' fill='%230b0b1e'/%3E%3Ccircle cx='32' cy='32' r='29' fill='url(%23g)' opacity='0.22'/%3E%3Crect x='16' y='21' width='32' height='25' rx='10' fill='%23141432' stroke='url(%23g)' stroke-width='2.5'/%3E%3Ccircle cx='25' cy='33' r='3.5' fill='%2367e8f9'/%3E%3Ccircle cx='39' cy='33' r='3.5' fill='%2367e8f9'/%3E%3Cpath d='M27 40 Q32 43.5 37 40' stroke='%23f472b6' stroke-width='2.2' fill='none' stroke-linecap='round'/%3E%3Cpath d='M32 9 L35 16 L42 17 L36.5 22 L38 30 L32 26 L26 30 L27.5 22 L22 17 L29 16 Z' fill='%23fbbf24'/%3E%3C/svg%3E";

  window.getBotAvatarHtml = function(){
    return `<div class="avatar bot-avatar"><img src="${BOT_AVATAR_URI}" class="avatar-img" alt="Бот"></div>`;
  };

  window.getAvatarHtml = function(uid, name, avatarUrl, size, extraClass){
    const uidStr = String(uid == null ? '' : uid);
    let url = avatarUrl || window._AVATARS[uidStr] || '';
    if (!url && S && S.profile && String(S.profile.uid) === uidStr) url = S.profile.avatar || selfPhoto() || '';
    const initial = (name || '?').trim().charAt(0).toUpperCase() || '?';
    const hues = [265, 320, 195, 155, 35, 15, 280];
    let hash = 0; for (let i = 0; i < uidStr.length; i++) hash = (hash * 31 + uidStr.charCodeAt(i)) & 0xffff;
    const hue = hues[hash % hues.length];
    const fb = `background:linear-gradient(135deg,hsl(${hue},75%,55%),hsl(${(hue+55)%360},78%,45%))`;
    if (url) {
      return `<span class="u-avatar ${extraClass||''}"><img src="${esc(url)}" class="avatar-img" loading="lazy" onerror="this.style.display='none';if(this.nextElementSibling)this.nextElementSibling.style.display='flex';"><span class="u-avatar-fallback" style="display:none;${fb}">${esc(initial)}</span></span>`;
    }
    return `<span class="u-avatar ${extraClass||''}"><span class="u-avatar-fallback" style="${fb}">${esc(initial)}</span></span>`;
  };

  // Перехват fetch для сбора аватаров, профилей, магазина
  const origFetch = window.fetch;
  window.fetch = async function(url, opts){
    const resp = await origFetch.apply(this, arguments);
    try {
      const u = String(url || '');
      if (u.includes('/api/')) {
        resp.clone().json().then(data => {
          if (!data) return;
          const walk = (o) => {
            if (!o) return;
            if (Array.isArray(o)) { o.forEach(walk); return; }
            if (typeof o === 'object') {
              const uid = o.uid || o.user_id || o.id;
              if (uid != null) {
                if (o.avatar) window._AVATARS[String(uid)] = o.avatar;
                if (o.name || o.username || o.first_name) window._PROFILES[String(uid)] = Object.assign({}, window._PROFILES[String(uid)] || {}, o);
              }
              for (const k in o) walk(o[k]);
            }
          };
          walk(data);
          if (Array.isArray(data.online_users)) window._ONLINE_USERS = data.online_users;
          if (Array.isArray(data.users) && u.includes('online')) window._ONLINE_USERS = data.users;
          if (Array.isArray(data.shop)) window._SHOP_ITEMS = data.shop;
          if (Array.isArray(data.items)) window._SHOP_ITEMS = data.items;
        }).catch(()=>{});
      }
    } catch(e){}
    return resp;
  };

  // 1. ГЛОБАЛЬНЫЙ ЧАТ: НОВЫЕ СВЕРХУ + ПОЛНЫЕ АВАТАРКИ
  window.renderGlobal = function(){
    const box = document.getElementById('globalList');
    if (!box) return;
    if (!S.global || !S.global.length){
      box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Пока никто не писал в глобальный чат.</div></div>';
      return;
    }
    const my = S.profile ? S.profile.uid : 0;
    const canMod = S.profile && (S.profile.is_admin || S.profile.is_mod);
    const list = S.global.slice().reverse(); // новые сверху
    box.innerHTML = list.map(m => {
      const me = String(m.uid) === String(my) ? ' me' : '';
      const badges = (m.badges || []).map(b => `<span class="badge ${esc(b.cls||'')}">${esc(b.text)}</span>`).join('');
      const warn = m.warns ? `<span class="badge warn">⚠ ${m.warns}</span>` : '';
      const mute = m.muted ? `<span class="badge ban">🔇 мут</span>` : '';
      const avCls = m.uid === 7516994147 ? 'owner-ring' : ((m.badges||[]).some(b=>b.cls==='vip') ? 'vip-ring' : '');
      const av = window.getAvatarHtml(m.uid, m.name || 'Гость', m.avatar, 42, avCls);
      let modBar = '';
      if (canMod && String(m.uid) !== String(my) && m.uid !== 7516994147){
        modBar = '<div class="mod-bar">' +
          `<button class="xs" onclick="modAction('warn',${m.uid})">⚠ Варн</button>` +
          (m.muted
            ? `<button class="xs ok" onclick="modAction('unmute',${m.uid})">🔊 Снять мут</button>`
            : `<button class="xs danger" onclick="modAction('mute',${m.uid},10)">🔇 Мут 10м</button>`) +
          `<button class="xs danger" onclick="modAction('mute',${m.uid},1440)">🔇 1д</button>` +
          `<button class="xs danger" onclick="modAction('ban',${m.uid})">🚫 Бан</button>` +
          '</div>';
      }
      const timeStr = m.ts ? new Date(m.ts * 1000).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'}) : '';
      return `<div class="g-msg${me}"><div class="g-head"><div class="g-user">${av}<div><div class="g-name-row"><span class="g-name">${esc(m.name||'Гость')}</span>${badges}${warn}${mute}</div><div class="g-meta"><span class="g-time">${esc(timeStr)}</span></div></div></div></div><div class="g-text">${esc(m.text||'')}</div>${modBar}</div>`;
    }).join('');
    const c = document.getElementById('content');
    if (c && S.tab === 'global') c.scrollTop = 0;
  };

  window.loadGlobal = async function(){
    const res = await api('/api/global/messages');
    if (res.error){ toast(res.error); return; }
    S.global = res.messages || [];
    window._ONLINE_USERS = res.online_users || res.users || window._ONLINE_USERS || [];
    const gt = document.getElementById('globalOnlineTxt');
    if (gt) gt.textContent = 'Онлайн: ' + (res.online || window._ONLINE_USERS.length || 1);
    window.renderGlobal();
    const c = document.getElementById('content');
    if (c) c.scrollTop = 0;
  };

  window.sendGlobal = async function(){
    const inp = document.getElementById('globalInput');
    if (!inp) return;
    const text = inp.value.trim();
    if (!text) return;
    inp.value = '';
    const res = await api('/api/global/send', {method:'POST', body: JSON.stringify({text})});
    if (res && res.ok) {
      await window.loadGlobal();
      const c = document.getElementById('content');
      if (c) c.scrollTop = 0;
    } else toast((res && res.error) || 'Ошибка');
  };

  // 2. ЧАТ С БОТОМ (АВАТАРКА БОТА ВМЕСТО МОЛНИИ)
  window.renderChat = function(){
    const box = document.getElementById('chatList');
    if (!box) return;
    if (!S.messages || !S.messages.length){
      box.innerHTML = '<div class="card"><div class="muted" style="text-align:center">Напиши первое сообщение — я отвечу.</div></div>';
      return;
    }
    const botAv = window.getBotAvatarHtml();
    box.innerHTML = S.messages.map(m => {
      if (m.typing) return `<div class="msg-row">${botAv}<div class="msg bot typing-cloud"><span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span></div></div>`;
      if (m.role === 'user') return `<div class="msg-row user"><div class="msg user">${esc(m.content)}</div></div>`;
      return `<div class="msg-row">${botAv}<div class="msg bot">${esc(m.content)}</div></div>`;
    }).join('');
    const c = document.getElementById('content'); if (c) c.scrollTop = c.scrollHeight;
  };

  window.sendChat = async function(){
    if (S.sending) return;
    const inp = document.getElementById('chatInput'); if (!inp) return;
    const text = inp.value.trim(); if (!text) return;
    inp.value = '';
    S.messages.push({role:'user', content:text});
    const typingMsg = {role:'assistant', typing:true};
    S.messages.push(typingMsg);
    window.renderChat(); S.sending = true;
    try {
      const res = await api('/api/chat', {method:'POST', body: JSON.stringify({text})});
      const idx = S.messages.indexOf(typingMsg); if (idx !== -1) S.messages.splice(idx, 1);
      if (res.reply) S.messages.push({role:'assistant', content: res.reply});
      else if (res.error) toast(res.error);
      if (res.audio && res.audio.length > 50) { try { new Audio('data:audio/mp3;base64,' + res.audio).play().catch(()=>{}); } catch(e){} }
    } catch(e){
      const idx = S.messages.indexOf(typingMsg); if (idx !== -1) S.messages.splice(idx, 1);
      toast('Ошибка сети');
    }
    S.sending = false; window.renderChat();
  };

  window.clearBotChat = async function(){
    S.messages = [];
    try { localStorage.removeItem('miniapp_chat_' + (S.profile ? S.profile.uid : '')); } catch(e){}
    window.renderChat();
    try { await api('/api/chat/clear', {method:'POST', body: JSON.stringify({})}); } catch(e){}
    toast('🧹 Чат очищен');
  };

  function cleanChips(){
    document.querySelectorAll('.chip, button').forEach(el => {
      const t = (el.textContent || '').trim().toLowerCase();
      if (t.includes('погод') || t.includes('биткоин') || t.includes('курс') || t.includes('новост') || t === 'очистить' || t.includes('очистит')) {
        if (el.parentElement && el.parentElement.classList.contains('chips')) el.parentElement.style.display = 'none';
        else el.style.display = 'none';
      }
    });
  }

  // 3. КРАСИВЫЕ НАСТРОЙКИ
  async function renderBeautifulSettings(){
    const containers = [document.getElementById('settingsBox'), document.getElementById('page-admin')].filter(Boolean);
    let targetCard = null;
    for (const box of containers) {
      box.querySelectorAll('.card, div').forEach(c => {
        if (!targetCard && (c.textContent||'').includes('НАСТРОЙКИ СТИЛЯ') && (c.textContent||'').includes('Голосовые ответы')) targetCard = c;
      });
    }
    if (!targetCard) return;
    if (targetCard.dataset.v6Settings === '1') return;
    targetCard.dataset.v6Settings = '1';

    let st = {mat:true, voice_reply:false, emoji:true, memory:true, style:'toxic', length:'medium'};
    try {
      const p = S.profile || {};
      if (typeof p.mat === 'boolean') st.mat = p.mat;
      if (typeof p.voice_reply === 'boolean') st.voice_reply = p.voice_reply;
      if (typeof p.emoji === 'boolean') st.emoji = p.emoji;
      if (typeof p.memory === 'boolean') st.memory = p.memory;
      if (p.style) st.style = p.style;
      if (p.length) st.length = p.length;
      const res = await api('/api/settings');
      if (res && res.settings) Object.assign(st, res.settings);
    } catch(e){}

    const styles = [
      {id:'toxic', emoji:'😈', title:'Дерзкий', sub:'Сарказм и троллинг'},
      {id:'friendly', emoji:'🤝', title:'Добрый', sub:'Тёплый и вежливый'},
      {id:'smart', emoji:'🧠', title:'Эксперт', sub:'Чётко и по делу'},
      {id:'funny', emoji:'😂', title:'Юмор', sub:'Шутки и мемы'},
      {id:'short', emoji:'⚡', title:'Краткий', sub:'1–2 предложения'},
      {id:'flirty', emoji:'😏', title:'Флирт', sub:'Игривый тон'}
    ];

    targetCard.innerHTML = `
      <div class="settings-hero">
        <div class="settings-hero-icon">⚙️</div>
        <div><div class="settings-title">Настройки бота</div><div class="settings-sub">Меняй стиль и поведение — сохраняется сразу</div></div>
      </div>
      <div class="set-list">
        <div class="set-row">
          <div class="set-row-left"><div class="set-ico">🔊</div><div><div class="set-name">Голосовые ответы</div><div class="set-desc">Озвучивать ответы бота</div></div></div>
          <div class="switch ${st.voice_reply?'on':''}" data-k="voice_reply"></div>
        </div>
        <div class="set-row">
          <div class="set-row-left"><div class="set-ico">🤬</div><div><div class="set-name">Маты и жёсткий юмор</div><div class="set-desc">Разрешить нецензурную лексику</div></div></div>
          <div class="switch ${st.mat?'on':''}" data-k="mat"></div>
        </div>
        <div class="set-row">
          <div class="set-row-left"><div class="set-ico">😀</div><div><div class="set-name">Эмодзи в ответах</div><div class="set-desc">Использовать смайлики</div></div></div>
          <div class="switch ${st.emoji?'on':''}" data-k="emoji"></div>
        </div>
        <div class="set-row">
          <div class="set-row-left"><div class="set-ico">🧠</div><div><div class="set-name">Помнить контекст</div><div class="set-desc">Учитывать историю и темы</div></div></div>
          <div class="switch ${st.memory?'on':''}" data-k="memory"></div>
        </div>
      </div>
      <div style="margin-top:12px">
        <div class="card-title">🎭 Стиль общения</div>
        <div class="style-grid" id="v6StyleGrid">
          ${styles.map(x => `<div class="style-card ${st.style===x.id?'active':''}" data-style="${x.id}"><span class="sc-emoji">${x.emoji}</span><div><div class="sc-title">${x.title}</div><div class="sc-sub">${x.sub}</div></div></div>`).join('')}
        </div>
      </div>
      <div style="margin-top:12px">
        <div class="card-title">📏 Длина ответов</div>
        <div class="len-seg" id="v6LenSeg">
          <button class="len-btn ${st.length==='short'?'active':''}" data-len="short">Коротко</button>
          <button class="len-btn ${st.length==='medium'?'active':''}" data-len="medium">Средне</button>
          <button class="len-btn ${st.length==='detailed'?'active':''}" data-len="detailed">Подробно</button>
        </div>
      </div>
    `;

    const save = async () => {
      try {
        const res = await api('/api/settings', {method:'POST', body: JSON.stringify(st)});
        if (res && res.ok) {
          if (S.profile) Object.assign(S.profile, st);
          toast('✅ Настройки сохранены');
        } else toast('Ошибка сохранения');
      } catch(e){ toast('Ошибка сети'); }
    };

    targetCard.querySelectorAll('.switch').forEach(sw => {
      sw.onclick = () => {
        const k = sw.dataset.k;
        st[k] = !st[k];
        sw.classList.toggle('on', !!st[k]);
        save();
      };
    });
    targetCard.querySelectorAll('.style-card').forEach(sc => {
      sc.onclick = () => {
        st.style = sc.dataset.style;
        targetCard.querySelectorAll('.style-card').forEach(x => x.classList.toggle('active', x.dataset.style === st.style));
        save();
      };
    });
    targetCard.querySelectorAll('.len-btn').forEach(btn => {
      btn.onclick = () => {
        st.length = btn.dataset.len;
        targetCard.querySelectorAll('.len-btn').forEach(x => x.classList.toggle('active', x.dataset.len === st.length));
        save();
      };
    });
  }

  // 4. VIP МАГАЗИН
  window.openShop = async function(){
    const modal = document.getElementById('shopModal');
    const body = document.getElementById('shopBody');
    if (!modal || !body) return;
    modal.classList.add('show');
    body.innerHTML = `<div class="drag"></div><div class="sheet-head"><span>🛒 VIP Магазин</span><button class="sm" onclick="document.getElementById('shopModal').classList.remove('show')">✕</button></div><div class="muted" style="text-align:center;padding:20px">Загрузка товаров...</div>`;
    let items = window._SHOP_ITEMS;
    if (!items || !items.length) {
      try {
        const res = await api('/api/shop');
        items = res.shop || res.items || (Array.isArray(res) ? res : []);
        window._SHOP_ITEMS = items || [];
      } catch(e){ items = []; }
    }
    if (!items || !items.length) {
      body.innerHTML = `<div class="drag"></div><div class="sheet-head"><span>🛒 VIP Магазин</span><button class="sm" onclick="document.getElementById('shopModal').classList.remove('show')">✕</button></div><div class="card"><div class="muted" style="text-align:center">Магазин временно недоступен</div></div>`;
      return;
    }
    const vipItems = items.filter(x => (x.section||'vip') === 'vip');
    const reqItems = items.filter(x => (x.section||'') === 'requests');
    const isVip = S.profile && S.profile.vip;

    body.innerHTML = `
      <div class="drag"></div>
      <div class="sheet-head">
        <span>🛒 VIP Магазин</span>
        <button class="sm" onclick="document.getElementById('shopModal').classList.remove('show')">✕</button>
      </div>
      <div class="shop-hero">
        <div class="shop-hero-ico"></div>
        <div>
          <div style="font-size:16px;font-weight:900;color:#fff">VIP Пропуск & Запросы</div>
          <div class="muted" style="margin-top:2px">${isVip ? '💎 У тебя активен VIP' : 'Выбери тариф — выдача после подтверждения'}</div>
        </div>
      </div>
      <div class="shop-sec-title">💎 VIP Пропуск (безлимит + x2 XP)</div>
      <div class="shop-grid">
        ${vipItems.map(it => `
          <div class="shop-card">
            ${it.badge ? `<span class="badge-top">${esc(it.badge)}</span>` : ''}
            <div class="title">${esc(it.title)}</div>
            <div class="price">${esc(it.price)}</div>
            <div class="desc">${(it.lines||[]).map(l => '✓ ' + esc(l)).join('\n')}</div>
            <button class="buy" onclick="window.buyShopItem('${esc(it.id)}')">💎 Купить</button>
          </div>`).join('')}
      </div>
      <div class="shop-sec-title">⚡ Доп. запросы (навсегда)</div>
      <div class="shop-grid req">
        ${reqItems.map(it => `
          <div class="shop-card req">
            <div class="big">${esc(it.title)}</div>
            <div class="price">${esc(it.price)}</div>
            <button class="buy" onclick="window.buyShopItem('${esc(it.id)}')">Купить</button>
          </div>`).join('')}
      </div>
    `;
  };

  window.buyShopItem = async function(itemId){
    const res = await api('/api/shop/buy', {method:'POST', body: JSON.stringify({item_id: itemId})});
    if (res && res.ok) {
      toast(res.message || '✅ Заявка отправлена создателю!');
      document.getElementById('shopModal')?.classList.remove('show');
    } else {
      toast((res && res.error) || 'Ошибка заявки');
    }
  };

  // 5. ОНЛАЙН-МОДАЛКА С АВАТАРКАМИ
  window.openOnlineModal = async function(){
    let ov = document.getElementById('onlineModal');
    if (!ov) {
      ov = document.createElement('div');
      ov.className = 'overlay';
      ov.id = 'onlineModal';
      ov.innerHTML = '<div class="sheet" id="onlineSheet"></div>';
      document.body.appendChild(ov);
      ov.onclick = (e) => { if (e.target === ov) ov.classList.remove('show'); };
    }
    ov.classList.add('show');
    const sheet = document.getElementById('onlineSheet');
    sheet.innerHTML = '<div class="drag"></div><div class="muted" style="text-align:center;padding:24px">Загрузка онлайна...</div>';
    let users = [];
    try {
      const res = await api('/api/admin/online');
      users = res.users || res.online_users || [];
      if (Array.isArray(users)) window._ONLINE_USERS = users;
    } catch(e){}
    if (!users.length && window._ONLINE_USERS.length) users = window._ONLINE_USERS;
    if (!users.length) {
      sheet.innerHTML = `<div class="drag"></div><div class="sheet-head"><span>👥 Кто сейчас в сети (0)</span><button class="sm" onclick="document.getElementById('onlineModal').classList.remove('show')">✕</button></div><div class="card"><div class="muted" style="text-align:center">Никого нет в сети</div></div>`;
      return;
    }
    const html = users.map(u => {
      const uid = u.uid || u.id;
      const name = u.name || u.first_name || ('ID ' + uid);
      const uname = (u.username || '').replace(/^@/, '');
      const avCls = u.is_admin ? 'owner-ring' : (u.vip ? 'vip-ring' : '');
      const av = window.getAvatarHtml(uid, name, u.avatar, 42, avCls);
      const badges = [];
      if (u.is_admin) badges.push('<span class="badge owner">👑 Создатель</span>');
      else if (u.is_mod) badges.push('<span class="badge mod">🛡 Модератор</span>');
      if (u.vip) badges.push('<span class="badge vip">💎 VIP</span>');
      return `<div class="online-card" onclick="window.openUserProfileModal(${Number(uid)},'${esc(name)}','${esc(uname)}')">
        <div class="online-left">${av}<div>
          <div class="online-name">${esc(name)} ${badges.join('')}</div>
          <div class="online-sub">${uname ? '@'+esc(uname)+' · ' : ''}Lv.${u.level||1} · 🟢 онлайн</div>
        </div></div>
        <button class="xs primary">Профиль</button>
      </div>`;
    }).join('');
    sheet.innerHTML = `<div class="drag"></div><div class="sheet-head"><span>👥 Кто сейчас в сети (${users.length})</span><button class="sm" onclick="document.getElementById('onlineModal').classList.remove('show')">✕</button></div>${html}`;
  };

  // 6. ПРОФИЛЬ ПОЛЬЗОВАТЕЛЯ (XP-БАР + ВСЕ ДЕЙСТВИЯ)
  window.openUserProfileModal = async function(uid, name, uname){
    document.querySelectorAll('.overlay.show').forEach(o => o.classList.remove('show'));
    let ov = document.getElementById('ultraProfileModal');
    if (!ov) {
      ov = document.createElement('div');
      ov.className = 'overlay';
      ov.id = 'ultraProfileModal';
      ov.innerHTML = '<div class="sheet" id="ultraProfileSheet"></div>';
      document.body.appendChild(ov);
      ov.onclick = (e) => { if (e.target === ov) ov.classList.remove('show'); };
    }
    ov.classList.add('show');
    await window._renderUltraProfile(uid, name, uname, document.getElementById('ultraProfileSheet'));
  };

  window._renderUltraProfile = async function(uid, name, uname, sheet){
    sheet.innerHTML = '<div class="drag"></div><div class="muted" style="text-align:center;padding:24px">Загрузка профиля...</div>';
    let p = {};
    try {
      const res = await api('/api/admin/user/full?uid=' + encodeURIComponent(uid));
      if (res && !res.error) p = res;
    } catch(e){}
    const realName = p.name || name || ('ID ' + uid);
    const realUname = (p.username || uname || '').replace(/^@/, '');
    const avCls = (uid == 7516994147 || p.is_admin) ? 'owner-ring' : (p.vip ? 'vip-ring' : '');
    const av = window.getAvatarHtml(uid, realName, p.avatar, 42, avCls);
    const badges = [];
    if (uid == 7516994147 || p.is_admin) badges.push('<span class="badge owner">👑 Создатель</span>');
    else if (p.is_mod) badges.push('<span class="badge mod">🛡 Модератор</span>');
    if (p.vip) badges.push('<span class="badge vip">💎 VIP</span>');
    if (p.muted) badges.push('<span class="badge ban">🔇 Мут</span>');
    if (p.banned) badges.push('<span class="badge ban">🚫 Бан</span>');
    if (!badges.length) badges.push('<span class="badge free">🎫 Участник</span>');

    const xp = Number(p.xp || 0);
    const level = Number(p.level || 1);
    const prog = Number(p.xp_prog || 0);
    const need = Math.max(1, Number(p.xp_need || 10));
    const next = Math.max(0, Number(p.xp_need_next || (need - prog)));
    const pct = Math.min(100, Math.max(0, Math.round(prog / need * 100)));

    sheet.innerHTML = `
      <div class="drag"></div>
      <div class="sheet-head">
        <span>👤 Профиль пользователя</span>
        <button class="sm" onclick="document.getElementById('ultraProfileModal').classList.remove('show')">✕</button>
      </div>
      <div class="prof-hero">
        ${av}
        <div style="min-width:0;flex:1">
          <div style="font-size:17px;font-weight:900;color:#fff">${esc(realName)}</div>
          <div class="muted" style="margin-top:2px">${realUname ? '@' + esc(realUname) + ' · ' : ''}ID ${esc(uid)}</div>
          <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:6px">${badges.join('')}</div>
          ${p.vip && p.premium_until ? `<div class="muted" style="margin-top:4px">💎 VIP до ${esc(p.premium_until)}</div>` : ''}
        </div>
      </div>
      <div class="xp-box">
        <div class="xp-top">
          <span class="xp-rank">${esc(p.rank || 'Новичок')} · Ур. ${level}</span>
          <span class="xp-lvl">${pct}%</span>
        </div>
        <div class="bar"><div class="bar-fill" style="width:${pct}%"></div></div>
        <div class="xp-sub"><span>XP: ${prog}/${need}</span><span>до след. ур.: ${next} XP</span></div>
      </div>
      <div class="grid2" style="margin-bottom:10px">
        <div class="stat"><div class="l">⚡ Запросы</div><div class="v">${p.requests_left ?? 0}</div><div class="s">лимит: ${p.limit_val ?? 10}/день · доп: ${p.extra_requests ?? 0}</div></div>
        <div class="stat"><div class="l">👥 Рефералы</div><div class="v">${p.referrals ?? 0}</div><div class="s">+${(p.referrals||0)*5} к лимиту</div></div>
        <div class="stat"><div class="l">🔥 Стрик</div><div class="v">${p.streak ?? 0}</div><div class="s">дней подряд</div></div>
        <div class="stat"><div class="l">⚠ Варны</div><div class="v">${p.warns ?? 0}</div><div class="s">${p.muted ? '🔇 в муте' : '🟢 активен'}</div></div>
      </div>
      <div class="card">
        <div class="mgmt-group">
          <div class="mgmt-label">💎 VIP управление</div>
          <div class="mgmt-btns">
            <button class="sm gold" onclick="window.userAct(${Number(uid)},'vip7')">+7д VIP</button>
            <button class="sm gold" onclick="window.userAct(${Number(uid)},'vip30')">+30д VIP</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'vip_remove')">Снять VIP</button>
          </div>
        </div>
        <div class="mgmt-group">
          <div class="mgmt-label">⚡ Запросы</div>
          <div class="mgmt-btns">
            <button class="sm ok" onclick="window.userAct(${Number(uid)},'req_add',50)">+50</button>
            <button class="sm ok" onclick="window.userAct(${Number(uid)},'req_add',100)">+100</button>
            <button class="sm ok" onclick="window.userAct(${Number(uid)},'req_add',500)">+500</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'req_remove',50)">-50</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'req_clear')">Снять все доп.</button>
          </div>
        </div>
        <div class="mgmt-group">
          <div class="mgmt-label">⭐ XP</div>
          <div class="mgmt-btns">
            <button class="sm primary" onclick="window.userAct(${Number(uid)},'xp_add',100)">+100 XP</button>
            <button class="sm primary" onclick="window.userAct(${Number(uid)},'xp_add',500)">+500 XP</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'xp_remove',100)">-100 XP</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'reset_xp')">Сброс XP</button>
          </div>
        </div>
        <div class="mgmt-group" style="margin-bottom:0">
          <div class="mgmt-label">🛡 Модерация</div>
          <div class="mgmt-btns">
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'mute',60)">🔇 Мут 1ч</button>
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'mute',1440)">🔇 Мут 1д</button>
            <button class="sm ok" onclick="window.userAct(${Number(uid)},'unmute')">🔊 Размут</button>
            <button class="sm" onclick="window.userAct(${Number(uid)},'warn')">⚠ Варн</button>
            ${p.banned
              ? `<button class="sm ok" onclick="window.userAct(${Number(uid)},'unban')">✅ Разбан</button>`
              : `<button class="sm danger" onclick="window.userAct(${Number(uid)},'ban')">🚫 Бан</button>`}
            <button class="sm danger" onclick="window.userAct(${Number(uid)},'delete')">🗑 Удалить</button>
          </div>
        </div>
      </div>
    `;
  };

  window.userAct = async function(uid, action, amount){
    const res = await api('/api/admin/user/action', {method:'POST', body: JSON.stringify({uid, action, amount: amount || 0})});
    if (res && res.ok) {
      toast(res.message || '✅ Выполнено');
      if (action === 'delete') {
        document.getElementById('ultraProfileModal')?.classList.remove('show');
        return;
      }
      const sheet = document.getElementById('ultraProfileSheet');
      if (sheet) setTimeout(() => window._renderUltraProfile(uid, '', '', sheet), 150);
    } else {
      toast((res && res.message) || (res && res.error) || 'Ошибка действия');
    }
  };

  // Перехват кликов по "Кто сейчас в сети" и старым кнопкам профиля
  document.addEventListener('click', function(e){
    const el = e.target.closest('button, .row-item, div');
    if (!el) return;
    const txt = (el.textContent || '').trim();
    if (txt.includes('Кто сейчас в сети') && txt.length < 60) {
      e.preventDefault(); e.stopPropagation();
      window.openOnlineModal();
    }
  }, true);

  // 7. АДМИНКА: ПРОВАЙДЕРЫ БЕЗ ДУБЛЕЙ + ПЕРЕКЛЮЧЕНИЕ
  async function beautifyAdmin(force){
    const root = document.getElementById('adminBox');
    if (!root) return;
    // Убираем старые сгенерированные сетки
    root.querySelectorAll('.prov-grid').forEach(g => g.remove());
    // Ищем текстовый блок провайдеров
    const all = root.querySelectorAll('div, p, pre, blockquote');
    for (const el of all) {
      const txt = el.textContent || '';
      if ((txt.includes('gemini') || txt.includes('groq')) && txt.includes('OK:')) {
        let data = null;
        try { data = await api('/api/admin/provider'); } catch(e){}
        const current = (data && data.current ? String(data.current) : 'gemini').toLowerCase();
        const providers = (data && Array.isArray(data.providers)) ? data.providers : [
          {name:'gemini', ok:0, err:0, speed:'—', tokens:'', active: current==='gemini'},
          {name:'groq', ok:0, err:0, speed:'—', tokens:'', active: current==='groq'},
          {name:'pollinations', ok:0, err:0, speed:'—', tokens:'', active: current==='pollinations'}
        ];
        const grid = document.createElement('div');
        grid.className = 'prov-grid';
        grid.innerHTML = providers.map(p => {
          const nm = (p.name || '').toLowerCase();
          const ok = Number(p.ok || 0);
          const err = Number(p.err || 0);
          const speed = p.speed || '—';
          const total = ok + err;
          const pct = total ? Math.round(ok / total * 100) : 0;
          const isAct = nm === current || p.active;
          const statusCls = isAct ? 'ok' : (total === 0 ? 'warn' : (pct >= 80 ? 'ok' : 'err'));
          const statusTxt = isAct ? '⭐ Основной' : (total === 0 ? '⚪ ожидание' : (pct >= 80 ? '🟢 активен' : '🟡 ошибки'));
          const tokHtml = p.tokens ? `<span class="prov-pill">🪙 <b>${esc(p.tokens)}</b></span>` : '';
          return `<div class="prov-card ${isAct?'active-prov':''}">
            <div class="prov-head"><span class="prov-name">${esc(p.name)}</span><span class="prov-status ${statusCls}">${statusTxt}</span></div>
            <div class="prov-metrics">
              <span class="prov-pill">OK: <b>${ok}</b></span>
              <span class="prov-pill">ERR: <b>${err}</b></span>
              <span class="prov-pill">⚡ <b>${esc(speed)}</b></span>
              ${tokHtml}
            </div>
            <div class="prov-bar"><div class="prov-bar-fill" style="width:${pct}%"></div></div>
            <div style="margin-top:8px"><button class="sm ${isAct?'ok':'primary'} wide" onclick="window.switchProvider('${nm}')">${isAct?'✅ Активен':'⚡ Сделать основным'}</button></div>
          </div>`;
        }).join('');
        el.parentNode.insertBefore(grid, el);
        el.style.display = 'none';
        break;
      }
    }
    const stats = root.querySelectorAll('.stat');
    if (stats.length >= 3) {
      const colors = ['c-purple','c-gold','c-green','c-pink','c-cyan','c-red'];
      stats.forEach((st, i) => st.classList.add('adm-stat', colors[i % colors.length]));
    }
  }
  window.beautifyAdmin = beautifyAdmin;

  window.switchProvider = async function(prov){
    const res = await api('/api/admin/provider', {method:'POST', body: JSON.stringify({provider: prov})});
    if (res && res.ok){ toast('✅ Провайдер: ' + prov); setTimeout(() => beautifyAdmin(true), 100); }
    else toast((res && res.error) || 'Ошибка');
  };

  // 8. НЕЙРО-КАРТИНКИ (С ГОРИЗОНТАЛЬНЫМИ ЧИПСАМИ)
  function upgradeImages(){
    const pg = document.getElementById('page-images');
    if (!pg || pg.dataset.v6) return;
    pg.dataset.v6 = '1';
    pg.innerHTML = `
      <div class="shop-hero">
        <div class="shop-hero-ico" style="background:linear-gradient(135deg,#06b6d4,#8b5cf6,#ec4899);display:flex;align-items:center;justify-content:center;font-size:22px">✨</div>
        <div><div style="font-size:16px;font-weight:900;color:#fff">Нейро-Студия</div><div class="muted">Опиши идею — нарисуем за секунды</div></div>
      </div>
      <div class="card">
        <textarea id="imgPrompt" placeholder="Опиши картинку: кот в космосе, киберпанк Минск..."></textarea>
        <div class="chips" style="margin-top:9px">
          <div class="chip" onclick="document.getElementById('imgPrompt').value='Кот в космосе, неон, 8K'">🐱 Кот</div>
          <div class="chip" onclick="document.getElementById('imgPrompt').value='Ночной Минск, дождь, неон'">🌃 Минск</div>
          <div class="chip" onclick="document.getElementById('imgPrompt').value='Киберпанк гопник, GTA V'">🧢 GTA</div>
          <div class="chip" onclick="document.getElementById('imgPrompt').value='Космический дракон, эпично, арт'">🐉 Дракон</div>
        </div>
        <div style="display:flex;gap:8px;margin-top:10px">
          <button class="sm" style="flex:0 0 auto" onclick="document.getElementById('imgPrompt').value='Космический дракон над неоновым городом, арт'">🎲 Идея</button>
          <button class="primary" style="flex:1" id="genBtn" onclick="window.generateImage()">✨ Сгенерировать</button>
        </div>
        <div id="imgResult" style="margin-top:10px"></div>
      </div>`;
  }
  window.generateImage = async function(){
    const prompt = (document.getElementById('imgPrompt')?.value || '').trim();
    if (!prompt) return toast('Опиши картинку');
    const btn = document.getElementById('genBtn');
    const box = document.getElementById('imgResult');
    if (btn){ btn.disabled = true; btn.textContent = '⏳ Рисую...'; }
    if (box) box.innerHTML = `<div class="card"><div class="muted" style="text-align:center">🎨 Нейросеть рисует...</div></div>`;
    try {
      const res = await api('/api/image', {method:'POST', body: JSON.stringify({prompt})});
      if (res.url) {
        box.innerHTML = `<img src="${esc(res.url)}" style="width:100%;border-radius:14px"><div style="margin-top:8px;display:flex;gap:8px"><button class="sm primary" onclick="window.open('${esc(res.url)}','_blank')">🔍 Открыть</button><button class="sm" onclick="window.generateImage()">🔄 Ещё</button></div>`;
      } else box.innerHTML = `<div class="muted" style="text-align:center">${esc(res.error||'Ошибка')}</div>`;
    } catch(e){ box.innerHTML = '<div class="muted" style="text-align:center">Ошибка сети</div>'; }
    if (btn){ btn.disabled = false; btn.textContent = '✨ Сгенерировать'; }
  };

  // Патч переключения вкладок и наблюдатели
  const origSwitch = window.switchTab;
  window.switchTab = function(tab){
    if (origSwitch) origSwitch(tab);
    if (tab === 'images') upgradeImages();
    if (tab === 'admin') setTimeout(() => { renderBeautifulSettings(); beautifyAdmin(); }, 150);
    if (tab === 'chat') setTimeout(cleanChips, 50);
  };

  const obs = new MutationObserver(() => {
    cleanChips();
    if (document.getElementById('settingsBox')) {
      clearTimeout(window._setT);
      window._setT = setTimeout(renderBeautifulSettings, 120);
    }
    if (document.getElementById('adminBox')) {
      clearTimeout(window._admT);
      window._admT = setTimeout(() => beautifyAdmin(false), 120);
    }
  });
  window.addEventListener('DOMContentLoaded', () => {
    obs.observe(document.body, {childList:true, subtree:true});
    cleanChips(); upgradeImages();
    setTimeout(() => { renderBeautifulSettings(); beautifyAdmin(); }, 400);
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

    async def api_online(request):
        u = _auth(request)
        if not u:
            return _err("unauthorized", 401)
        uid = int(u["id"])
        _touch_online(mm, uid)
        users = _online_users_info(mm)
        return _j({"ok": True, "users": users, "online": len(users) or 1})

    async def api_user_profile(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        actor = int(u["id"])
        try:
            target = int(body.get("uid") or actor)
        except Exception:
            target = actor
        _touch_online(mm, actor)
        is_admin = actor == ADMIN_ID
        is_mod = _is_mod(mm, actor)
        can_moderate = is_admin or is_mod
        can_manage = is_admin
        is_self = target == actor
        
        user_info = _build_public_user(mm, target, actor)
        
        topics = []
        if can_moderate or is_self:
            topics = _get_user_topics(mm, target)
        
        return _j({
            "ok": True,
            "user": user_info,
            "topics": topics,
            "permissions": {
                "can_moderate": can_moderate,
                "can_manage": can_manage,
                "is_self": is_self,
            },
        })

    async def api_user_topic_messages(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        actor = int(u["id"])
        try:
            target = int(body.get("uid") or actor)
        except Exception:
            target = actor
        tid = body.get("tid")
        if not tid:
            return _err("нет id темы", 400)
        is_admin = actor == ADMIN_ID
        is_mod = _is_mod(mm, actor)
        if not (is_admin or is_mod or target == actor):
            return _err("forbidden", 403)
        msgs = _get_topic_messages(mm, target, str(tid))
        topic = None
        for t in _get_user_topics(mm, target):
            if str(t.get("id")) == str(tid):
                topic = t
                break
        return _j({"ok": True, "messages": msgs, "topic": topic or {"title": "Тема"}})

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
        ok, msg = _use_promo(mm, uid, code)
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
                f"Mini App → Админка → Заявки",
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
        active_today = 0
        reqs_today = 0
        referrals_total = 0
        banned_total = 0
        muted_total = 0
        today = datetime.now().strftime("%Y-%m-%d")
        for k, d in mem.items():
            if not isinstance(d, dict):
                continue
            try:
                ku = int(k)
                if _is_premium(mm, ku):
                    vip_total += 1
                if _is_banned(mm, ku):
                    banned_total += 1
                if _is_muted(mm, ku):
                    muted_total += 1
            except Exception:
                pass
            referrals_total += int(d.get("referrals", 0) or 0)
            if d.get("last_request_date") == today:
                active_today += 1
                reqs_today += int(d.get("daily_requests", 0) or 0)
        online_users = _online_users_info(mm)
        pending = len([r for r in _get_requests(mm) if r.get("status") == "pending"])
        pstats = _get_providers_stats(mm)
        mods = len(_list_mods(mm))
        return _j({
            "ok": True,
            "users": users_total,
            "vip": vip_total,
            "active_today": active_today,
            "requests_today": reqs_today,
            "referrals": referrals_total,
            "mods": mods,
            "banned": banned_total,
            "muted": muted_total,
            "tokens": pstats["tokens_total"],
            "providers": pstats["providers"],
            "default_limit": 10,
            "online": len(online_users) or 1,
            "online_users": online_users,
            "pending_requests": pending,
        })

    async def api_admin_user_find(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        q = str(body.get("query") or "").strip()
        if not q:
            return _err("Введи ID или username", 400)
        mem = getattr(mm, "memory", {}) or {}
        target_uid = None
        if q.isdigit():
            target_uid = int(q)
        else:
            ql = q.lstrip("@").lower()
            for k, d in mem.items():
                if not isinstance(d, dict):
                    continue
                un = str(d.get("username") or "").lstrip("@").lower()
                nm = str(d.get("name") or "").lower()
                if un == ql or nm == ql:
                    try:
                        target_uid = int(k)
                        break
                    except Exception:
                        pass
        if not target_uid:
            return _j({"ok": False, "error": "Пользователь не найден"})
        return _j({"ok": True, "user": _build_public_user(mm, target_uid, int(u["id"]))})

    async def api_admin_user_action(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u:
            return _err("unauthorized", 401)
        actor = int(u["id"])
        is_admin = actor == ADMIN_ID
        is_mod = _is_mod(mm, actor)
        if not (is_admin or is_mod):
            return _err("forbidden", 403)
        try:
            target = int(body.get("uid") or 0)
        except Exception:
            target = 0
        action = str(body.get("action") or "")
        val = int(body.get("value") or 0)
        if not target or target == ADMIN_ID:
            return _err("Нельзя изменить этого пользователя", 400)
        # Проверка прав для админских действий
        admin_only_actions = {"give_vip", "remove_vip", "give_requests", "reset_limits", "reset_xp", "delete"}
        if action in admin_only_actions and not is_admin:
            return _err("Только создатель может это делать", 403)
        mod_actions = {"mute", "unmute", "warn", "ban_toggle"}
        if action in mod_actions and not (is_admin or is_mod):
            return _err("forbidden", 403)
        msg = "Готово"
        if action == "give_vip":
            days = val or 7
            _set_premium(mm, target, days)
            msg = f"💎 VIP +{days}д"
        elif action == "remove_vip":
            _remove_premium(mm, target)
            msg = "💎 VIP снят"
        elif action == "give_requests":
            amount = val or 10
            _add_extra(mm, target, amount)
            msg = f"⚡ +{amount} запросов"
        elif action == "reset_limits":
            d = _user_data(mm, target)
            d["daily_requests"] = 0
            _save_mm(mm)
            msg = "Лимиты сброшены"
        elif action == "reset_xp":
            d = _user_data(mm, target)
            d["xp"] = 0
            _save_mm(mm)
            msg = "XP сброшен"
        elif action == "mute":
            mins = val or 60
            _set_muted(mm, target, True, mins)
            msg = f"🔇 Мут на {mins}м"
        elif action == "unmute":
            _set_muted(mm, target, False)
            msg = "🔊 Мут снят"
        elif action == "warn":
            w = _warn(mm, target)
            msg = f"⚠ Варн ({w})"
        elif action == "ban_toggle":
            cur = _is_banned(mm, target)
            _set_banned(mm, target, not cur)
            msg = "Разбанен" if cur else "🚫 Забанен"
        elif action == "delete":
            mem = getattr(mm, "memory", None)
            if isinstance(mem, dict):
                mem.pop(target, None)
                mem.pop(str(target), None)
                _save_mm(mm)
            return _j({"ok": True, "message": "🗑 Пользователь удалён"})
        else:
            return _err("unknown action", 400)
        return _j({"ok": True, "message": msg})

    async def api_admin_promos(request):
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        return _j({"ok": True, "promos": _get_promos(mm)})

    async def api_admin_promo_create(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        code = (body.get("code") or "").strip().upper()
        days = int(body.get("days") or 7)
        uses = int(body.get("uses") or 10)
        if not code:
            return _err("Пустой код", 400)
        _create_promo(mm, code, days, uses)
        return _j({"ok": True, "message": f"🎟 Промокод {code} создан"})

    async def api_admin_promo_delete(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        code = (body.get("code") or "").strip().upper()
        if not code:
            return _err("Пустой код", 400)
        _delete_promo(mm, code)
        return _j({"ok": True, "message": "🗑 Промокод удалён"})

    async def api_admin_broadcast(request):
        try:
            body = await request.json()
        except Exception:
            body = {}
        u = _auth(request, body)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return _err("forbidden", 403)
        text = (body.get("text") or "").strip()
        if not text:
            return _err("Пустое сообщение", 400)
        users = list((getattr(mm, "memory", {}) or {}).keys())
        sent = 0
        for target in users:
            try:
                await bot.send_message(int(target), text, parse_mode="HTML")
                sent += 1
                await asyncio.sleep(0.04)
            except Exception:
                continue
        return _j({"ok": True, "sent": sent, "total": len(users), "message": f"📢 Отправлено {sent}/{len(users)}"})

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
    app.router.add_get("/api/online", api_online)
    app.router.add_post("/api/user/profile", api_user_profile)
    app.router.add_post("/api/user/topic_messages", api_user_topic_messages)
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
    app.router.add_post("/api/admin/user_find", api_admin_user_find)
    app.router.add_post("/api/admin/user_action", api_admin_user_action)
    app.router.add_get("/api/admin/promos", api_admin_promos)
    app.router.add_post("/api/admin/promo_create", api_admin_promo_create)
    app.router.add_post("/api/admin/promo_delete", api_admin_promo_delete)
    app.router.add_post("/api/admin/broadcast", api_admin_broadcast)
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


# ═══ SETTINGS & CHAT MIDDLEWARE PATCH ═══
_bot_settings_patched = True
_orig_setup_routes = setup_routes

def setup_routes(app, bot, memory_manager):
    global BOT_REF
    BOT_REF = bot
    _orig_setup_routes(app, bot, memory_manager)

    @web.middleware
    async def bot_settings_mw(request, handler):
        try:
            import llm_router as _lr
            import contextvars as _cv
            if not hasattr(_lr, "CURRENT_UID"):
                _lr.CURRENT_UID = _cv.ContextVar("bot_uid", default=None)
            if not hasattr(_lr, "CURRENT_SETTINGS"):
                _lr.CURRENT_SETTINGS = _cv.ContextVar("bot_settings", default=None)
            uid = None
            us = {}
            body = None
            if request.path.startswith("/api/"):
                try:
                    if request.can_read_body:
                        body = await request.json()
                except Exception:
                    body = None
                u = _auth(request, body)
                if u and u.get("id"):
                    uid = int(u["id"])
                    us = _user_settings(memory_manager, uid)
                else:
                    # fallback: init_data в query или body
                    init = request.query.get("init_data") or (body.get("init_data") if isinstance(body, dict) else "")
                    u2 = _validate_init(init, _get_token(bot))
                    if u2 and u2.get("id"):
                        uid = int(u2["id"])
                        us = _user_settings(memory_manager, uid)

            if request.path == "/api/settings":
                if uid is None:
                    return web.json_response({"ok": False, "error": "auth required"}, status=403)
                if request.method == "GET":
                    return web.json_response({"ok": True, "settings": us})
                if request.method == "POST":
                    data = body if isinstance(body, dict) else {}
                    allowed = ("mat", "style", "voice_reply", "emoji", "memory", "length")
                    for k in allowed:
                        if k in data:
                            if k in ("mat", "voice_reply", "emoji", "memory"):
                                us[k] = bool(data[k])
                            else:
                                us[k] = str(data[k])
                    _set_user_settings(memory_manager, uid, us)
                    return web.json_response({"ok": True, "settings": us})

            if uid is not None:
                _lr.CURRENT_UID.set(uid)
                _lr.CURRENT_SETTINGS.set(us)

            resp = await handler(request)

            # Если voice_reply включен и это /api/chat — добавляем mp3 в ответ
            if uid is not None and request.path == "/api/chat" and us.get("voice_reply"):
                try:
                    if isinstance(resp, web.Response) and resp.body:
                        raw = resp.body.decode("utf-8", errors="ignore")
                        import json as _json
                        j = _json.loads(raw)
                        reply_txt = re.sub(r"<[^>]+>", "", str(j.get("reply") or ""))
                        reply_txt = re.sub(r"https?://\S+", "", reply_txt).strip()
                        if reply_txt and len(reply_txt) <= 450:
                            try:
                                from voice_utils import tts_mp3_bytes
                                import base64 as _b64
                                mp3 = await tts_mp3_bytes(reply_txt)
                                if mp3:
                                    j["audio"] = _b64.b64encode(mp3).decode("ascii")
                                    return web.json_response(j)
                            except Exception:
                                pass
                except Exception:
                    pass
            return resp
        except Exception as e:
            logger.warning(f"bot_settings_mw err: {e}")
            return await handler(request)

    app.middlewares.append(bot_settings_mw)

# ═══ ULTRA UI V3 BACKEND: АВАТАРКИ В ГЛОБАЛЕ И ОНЛАЙНЕ ═══
_ultra_ui_backend_v3 = True
_ULTRA_AVATAR_CACHE = {}
_ULTRA_AVATAR_LOCK = asyncio.Lock()

async def _ultra_fetch_avatar(uid, bot_obj):
    try:
        uid = int(uid)
    except Exception:
        return ""
    if uid <= 0 or bot_obj is None:
        return ""
    now = time.time()
    cached = _ULTRA_AVATAR_CACHE.get(uid)
    if cached and now - cached[0] < 604800:
        return cached[1]
    try:
        photos = await asyncio.wait_for(bot_obj.get_user_profile_photos(uid, limit=1), timeout=2.0)
        url = ""
        if photos and photos.total_count > 0:
            file_id = photos.photos[0][0].file_id
            f = await asyncio.wait_for(bot_obj.get_file(file_id), timeout=2.0)
            tok = _get_token(bot_obj)
            if tok and f and f.file_path:
                url = f"https://api.telegram.org/file/bot{tok}/{f.file_path}"
        _ULTRA_AVATAR_CACHE[uid] = (now, url)
        return url
    except Exception:
        _ULTRA_AVATAR_CACHE[uid] = (now, "")
        return ""

@web.middleware
async def ultra_avatar_mw(request, handler):
    resp = await handler(request)
    try:
        if request.path.startswith("/api/") and isinstance(resp, web.Response) and resp.body:
            ct = (resp.content_type or "")
            if "json" in ct:
                raw = resp.body.decode("utf-8", errors="ignore")
                data = json.loads(raw)
                uids = set()
                def _collect(obj):
                    if isinstance(obj, dict):
                        u = obj.get("uid") or obj.get("user_id")
                        if u is not None and (obj.get("name") or obj.get("username") or obj.get("text") is not None or obj.get("first_name")):
                            try: uids.add(int(u))
                            except Exception: pass
                        for v in obj.values():
                            _collect(v)
                    elif isinstance(obj, list):
                        for it in obj:
                            _collect(it)
                _collect(data)
                if uids:
                    uids_list = list(uids)[:35]
                    bot_obj = BOT_REF
                    results = await asyncio.gather(*(_ultra_fetch_avatar(u, bot_obj) for u in uids_list), return_exceptions=True)
                    amap = {}
                    for u, r in zip(uids_list, results):
                        if isinstance(r, str) and r:
                            amap[u] = r
                    def _apply(obj):
                        changed = False
                        if isinstance(obj, dict):
                            u = obj.get("uid") or obj.get("user_id")
                            if u is not None:
                                try:
                                    ui = int(u)
                                    if ui in amap and not obj.get("avatar"):
                                        obj["avatar"] = amap[ui]
                                        changed = True
                                except Exception:
                                    pass
                            for v in obj.values():
                                if _apply(v): changed = True
                        elif isinstance(obj, list):
                            for it in obj:
                                if _apply(it): changed = True
                        return changed
                    if _apply(data):
                        return web.json_response(data, status=resp.status)
    except Exception as e:
        logger.debug(f"ultra_avatar_mw: {e}")
    return resp

if not globals().get("_ultra_setup_wrapped_v3", False):
    _ultra_setup_wrapped_v3 = True
    _prev_setup_routes_v3 = setup_routes
    def setup_routes(app, bot, memory_manager):
        global BOT_REF
        BOT_REF = bot
        _prev_setup_routes_v3(app, bot, memory_manager)
        if not any(getattr(m, "__name__", "") == "ultra_avatar_mw" for m in app.middlewares):
            app.middlewares.append(ultra_avatar_mw)

# ═══ ULTRA V4 BACKEND: AVATARS, CLEAR CHAT, PROVIDER SWITCH ═══
_ultra_v4_be = True
_ULTRA_AV_CACHE = {}

async def _ultra4_avatar(uid, bot_obj):
    try: uid = int(uid)
    except Exception: return ""
    if uid <= 0 or bot_obj is None: return ""
    now = time.time()
    c = _ULTRA_AV_CACHE.get(uid)
    if c and now - c[0] < 604800: return c[1]
    try:
        photos = await asyncio.wait_for(bot_obj.get_user_profile_photos(uid, limit=1), timeout=2.0)
        url = ""
        if photos and photos.total_count > 0:
            f = await asyncio.wait_for(bot_obj.get_file(photos.photos[0][0].file_id), timeout=2.0)
            tok = _get_token(bot_obj)
            if tok and f and f.file_path:
                url = f"https://api.telegram.org/file/bot{tok}/{f.file_path}"
        _ULTRA_AV_CACHE[uid] = (now, url)
        return url
    except Exception:
        _ULTRA_AV_CACHE[uid] = (now, "")
        return ""

@web.middleware
async def ultra4_mw(request, handler):
    # /api/chat/clear
    if request.path == "/api/chat/clear":
        try:
            body = await request.json() if request.can_read_body else {}
        except Exception: body = {}
        u = _auth(request, body)
        uid = int(u["id"]) if (u and u.get("id")) else None
        if uid:
            try: _set_setting(memory_manager, f"miniapp_chat_{uid}", [])
            except Exception: pass
            try: memory_manager.clear_active_topic(uid)
            except Exception: pass
        return web.json_response({"ok": True})

    # /api/admin/provider
    if request.path == "/api/admin/provider":
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return web.json_response({"ok": False, "error": "admin only"}, status=403)
        if request.method == "GET":
            cur = _get_setting(memory_manager, "preferred_provider", "gemini") or "gemini"
            return web.json_response({"ok": True, "current": cur})
        if request.method == "POST":
            try: body = await request.json()
            except Exception: body = {}
            prov = str(body.get("provider") or "").lower().strip()
            if prov not in ("gemini", "groq", "pollinations"):
                return web.json_response({"ok": False, "error": "unknown provider"}, status=400)
            _set_setting(memory_manager, "preferred_provider", prov)
            _set_setting(memory_manager, "provider_override", prov)
            return web.json_response({"ok": True, "current": prov})

    # /api/user/profile?uid=
    if request.path == "/api/user/profile" and request.method == "GET":
        try:
            uid_q = int(request.query.get("uid", "0"))
        except Exception: uid_q = 0
        u = _auth(request)
        target_uid = uid_q or (int(u["id"]) if (u and u.get("id")) else 0)
        if target_uid:
            d = _user_data(memory_manager, target_uid)
            av = await _ultra4_avatar(target_uid, BOT_REF)
            return web.json_response({
                "ok": True,
                "uid": target_uid,
                "name": d.get("name") or f"ID {target_uid}",
                "username": (d.get("username") or "").lstrip("@"),
                "avatar": av or d.get("avatar") or "",
                "vip": _is_premium(memory_manager, target_uid),
                "is_admin": target_uid == ADMIN_ID,
                "is_mod": _is_mod(memory_manager, target_uid),
                "level": d.get("level", 1),
                "rank": d.get("rank", "Новичок"),
                "xp": d.get("xp", 0),
                "requests_total": d.get("extra_requests", 0) + max(0, 10 - d.get("daily_requests", 0)),
                "referrals": d.get("referrals", 0),
                "streak": d.get("streak", 0),
                "warns": d.get("warns", 0),
            })

    resp = await handler(request)
    try:
        if request.path.startswith("/api/") and isinstance(resp, web.Response) and resp.body and "json" in (resp.content_type or ""):
            data = json.loads(resp.body.decode("utf-8", errors="ignore"))
            uids = set()
            def collect(o):
                if isinstance(o, dict):
                    u = o.get("uid") or o.get("user_id") or o.get("id")
                    if u is not None:
                        try: uids.add(int(u))
                        except Exception: pass
                    for v in o.values(): collect(v)
                elif isinstance(o, list):
                    for x in o: collect(x)
            collect(data)
            uids = {u for u in uids if u > 0}
            if uids:
                ul = list(uids)[:30]
                res = await asyncio.gather(*(_ultra4_avatar(x, BOT_REF) for x in ul), return_exceptions=True)
                amap = {x: r for x, r in zip(ul, res) if isinstance(r, str) and r}
                changed = False
                def apply(o):
                    nonlocal changed
                    if isinstance(o, dict):
                        u = o.get("uid") or o.get("user_id") or o.get("id")
                        if u is not None:
                            try:
                                ui = int(u)
                                if ui in amap and not o.get("avatar"):
                                    o["avatar"] = amap[ui]; changed = True
                            except Exception: pass
                        for v in o.values(): apply(v)
                    elif isinstance(o, list):
                        for x in o: apply(x)
                apply(data)
                if changed: return web.json_response(data)
    except Exception as e:
        logger.debug(f"ultra4_mw: {e}")
    return resp

if not globals().get("_ultra_v4_setup_wrapped", False):
    _ultra_v4_setup_wrapped = True
    _prev_setup_v4 = setup_routes
    def setup_routes(app, bot, memory_manager):
        global BOT_REF
        BOT_REF = bot
        _prev_setup_v4(app, bot, memory_manager)
        if not any(getattr(m, "__name__", "") == "ultra4_mw" for m in app.middlewares):
            app.middlewares.append(ultra4_mw)

# ═══ ULTRA V5 BACKEND: FULL PROFILE MANAGEMENT, SHOP BUY, SETTINGS ═══
_ultra_v5_be = True

def _v5_xp_progress(xp):
    xp = int(xp or 0)
    lvl = 1
    while 5 * lvl * (lvl + 1) <= xp:
        lvl += 1
    start = 5 * (lvl - 1) * lvl
    end = 5 * lvl * (lvl + 1)
    step = max(1, end - start)
    prog = max(0, xp - start)
    nxt = max(0, end - xp)
    return lvl, prog, step, nxt

@web.middleware
async def ultra5_mw(request, handler):
    # 1. Полный профиль юзера для админки
    if request.path == "/api/admin/user/full" and request.method == "GET":
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return web.json_response({"ok": False, "error": "admin only"}, status=403)
        try: uid = int(request.query.get("uid", "0"))
        except Exception: uid = 0
        if not uid:
            return web.json_response({"ok": False, "error": "uid required"}, status=400)
        d = _user_data(memory_manager, uid)
        xp = int(d.get("xp", 0) or 0)
        lvl, prog, need, nxt = _v5_xp_progress(xp)
        left_daily, extra, total_left = _requests_left(memory_manager, uid)
        vip = _is_premium(memory_manager, uid)
        refs = int(d.get("referrals", 0) or 0)
        base_lim = 10 + max(0, lvl - 1) + refs * 5 + int(d.get("bonus_requests", 0) or 0)
        lim_val = base_lim * 2 if vip else base_lim
        av = await _ultra4_avatar(uid, BOT_REF) if "_ultra4_avatar" in globals() else ""
        return web.json_response({
            "ok": True,
            "uid": uid,
            "name": d.get("name") or f"ID {uid}",
            "username": (d.get("username") or "").lstrip("@"),
            "avatar": av or d.get("avatar") or "",
            "vip": vip,
            "premium_until": d.get("premium_until") or "",
            "is_admin": uid == ADMIN_ID,
            "is_mod": _is_mod(memory_manager, uid),
            "level": lvl,
            "rank": _rank(lvl),
            "xp": xp,
            "xp_prog": prog,
            "xp_need": need,
            "xp_need_next": nxt,
            "requests_left": total_left,
            "requests_daily": left_daily,
            "extra_requests": extra,
            "limit_val": lim_val,
            "referrals": refs,
            "streak": int(d.get("streak", 0) or 0),
            "warns": int(d.get("warns", 0) or 0),
            "muted": _is_muted(memory_manager, uid),
            "banned": _is_banned(memory_manager, uid),
        })

    # 2. Действия с профилем юзера
    if request.path == "/api/admin/user/action" and request.method == "POST":
        u = _auth(request)
        if not u or int(u.get("id", 0)) != ADMIN_ID:
            return web.json_response({"ok": False, "error": "admin only"}, status=403)
        try: body = await request.json()
        except Exception: body = {}
        uid = int(body.get("uid", 0))
        action = str(body.get("action", "")).lower()
        amount = int(body.get("amount", 0) or 0)
        if not uid:
            return web.json_response({"ok": False, "error": "uid required"}, status=400)
        d = _user_data(memory_manager, uid)
        msg = "✅ Готово"
        if action == "vip7":
            _set_premium(memory_manager, uid, 7); msg = "💎 Выдан VIP на 7 дней"
        elif action == "vip30":
            _set_premium(memory_manager, uid, 30); msg = "💎 Выдан VIP на 30 дней"
        elif action in ("vip_remove", "vip_off"):
            d.pop("premium_until", None); _save_mm(memory_manager); msg = "💎 VIP снят"
        elif action == "req_add":
            n = amount or 50; _add_extra(memory_manager, uid, n); msg = f"⚡ Добавлено +{n} запросов"
        elif action == "req_remove":
            n = amount or 50; d["extra_requests"] = max(0, int(d.get("extra_requests", 0) or 0) - n); _save_mm(memory_manager); msg = f"⚡ Списано -{n} запросов"
        elif action == "req_clear":
            d["extra_requests"] = 0; d["daily_requests"] = 0; _save_mm(memory_manager); msg = "⚡ Доп. запросы сброшены"
        elif action == "xp_add":
            n = amount or 100; d["xp"] = int(d.get("xp", 0) or 0) + n; _save_mm(memory_manager); msg = f"⭐ Добавлено +{n} XP"
        elif action == "xp_remove":
            n = amount or 100; d["xp"] = max(0, int(d.get("xp", 0) or 0) - n); _save_mm(memory_manager); msg = f"⭐ Списано -{n} XP"
        elif action == "mute":
            mins = amount or 60; _set_muted(memory_manager, uid, True, mins); msg = f"🔇 Мут на {mins} мин."
        elif action == "unmute":
            _set_muted(memory_manager, uid, False); msg = "🔊 Мут снят"
        elif action == "warn":
            w = _warn(memory_manager, uid); msg = f"⚠ Варн выдан (всего: {w})"
        elif action == "ban":
            _set_banned(memory_manager, uid, True); msg = "🚫 Пользователь забанен"
        elif action == "unban":
            _set_banned(memory_manager, uid, False); msg = "✅ Пользователь разбанен"
        else:
            return web.json_response({"ok": False, "error": "unknown action"}, status=400)
        return web.json_response({"ok": True, "message": msg})

    # 3. Покупка в магазине (создаёт заявку)
    if request.path in ("/api/shop/buy", "/api/shop/request") and request.method == "POST":
        try: body = await request.json()
        except Exception: body = {}
        u = _auth(request, body)
        uid = int(u["id"]) if (u and u.get("id")) else 0
        item_id = str(body.get("item_id") or body.get("id") or "")
        shop = _get_shop(memory_manager)
        item = _find_item(shop, item_id)
        if not item:
            return web.json_response({"ok": False, "error": "Товар не найден"}, status=404)
        arr = _get_requests(memory_manager)
        arr.append({
            "ts": time.time(),
            "uid": uid,
            "username": (u or {}).get("username", ""),
            "item_id": item_id,
            "title": item.get("title", ""),
            "price": item.get("price", ""),
            "days": item.get("days", 0),
            "requests": item.get("requests", 0),
            "status": "pending",
        })
        _save_requests(memory_manager, arr)
        try:
            await bot.send_message(ADMIN_ID, f"🛒 <b>Новая заявка в магазине!</b>\n<blockquote>Юзер: <code>{uid}</code>\nТовар: <b>{item.get('title')}</b> — {item.get('price')}</blockquote>", parse_mode="HTML")
        except Exception: pass
        return web.json_response({"ok": True, "message": "✅ Заявка отправлена создателю!"})

    return await handler(request)

if not globals().get("_ultra_v5_setup", False):
    _ultra_v5_setup = True
    _prev_setup_v5 = setup_routes
    def setup_routes(app, bot, memory_manager):
        global BOT_REF
        BOT_REF = bot
        _prev_setup_v5(app, bot, memory_manager)
        if not any(getattr(m, "__name__", "") == "ultra5_mw" for m in app.middlewares):
            app.middlewares.insert(0, ultra5_mw)

# ═══ ULTRA V6 BACKEND: ЕДИНЫЙ БЕЗОПАСНЫЙ MIDDLEWARE (БЕЗ 500) ═══
_ultra_v6_be = True
MM_REF = None
_V6_AV_CACHE = {}

def _v6_get_mm():
    return globals().get("MM_REF") or globals().get("memory_manager")

def _v6_get_bot():
    return globals().get("BOT_REF") or globals().get("bot")

async def _v6_avatar(uid):
    try: uid = int(uid)
    except Exception: return ""
    if uid <= 0: return ""
    now = time.time()
    c = _V6_AV_CACHE.get(uid)
    if c and now - c[0] < 604800: return c[1]
    b = _v6_get_bot()
    if b is None: return ""
    try:
        photos = await asyncio.wait_for(b.get_user_profile_photos(uid, limit=1), timeout=2.0)
        url = ""
        if photos and photos.total_count > 0:
            f = await asyncio.wait_for(b.get_file(photos.photos[0][0].file_id), timeout=2.0)
            tok = _get_token(b)
            if tok and f and f.file_path:
                url = f"https://api.telegram.org/file/bot{tok}/{f.file_path}"
        _V6_AV_CACHE[uid] = (now, url)
        return url
    except Exception:
        _V6_AV_CACHE[uid] = (now, "")
        return ""

def _v6_xp_prog(xp):
    xp = int(xp or 0)
    lvl = 1
    while 5 * lvl * (lvl + 1) <= xp:
        lvl += 1
    start = 5 * (lvl - 1) * lvl
    end = 5 * lvl * (lvl + 1)
    step = max(1, end - start)
    prog = max(0, xp - start)
    nxt = max(0, end - xp)
    return lvl, prog, step, nxt

@web.middleware
async def ultra6_mw(request, handler):
    mm = _v6_get_mm()
    b = _v6_get_bot()
    path = request.path or ""

    try:
        if path == "/api/settings":
            body = await request.json() if request.can_read_body else {}
            u = _auth(request, body)
            uid = int(u["id"]) if (u and u.get("id")) else None
            if uid is None:
                return web.json_response({"ok": False, "error": "auth required"})
            us = _user_settings(mm, uid)
            if request.method == "GET":
                return web.json_response({"ok": True, "settings": us})
            if request.method == "POST":
                for k in ("mat", "voice_reply", "emoji", "memory"):
                    if k in body: us[k] = bool(body[k])
                for k in ("style", "length"):
                    if k in body: us[k] = str(body[k])
                _set_user_settings(mm, uid, us)
                return web.json_response({"ok": True, "settings": us})

        if path == "/api/chat/clear":
            body = await request.json() if request.can_read_body else {}
            u = _auth(request, body)
            uid = int(u["id"]) if (u and u.get("id")) else None
            if uid:
                try: _set_setting(mm, f"miniapp_chat_{uid}", [])
                except Exception: pass
                try: mm.clear_active_topic(uid)
                except Exception: pass
            return web.json_response({"ok": True})

        if path in ("/api/admin/online", "/api/online"):
            u = _auth(request)
            uid = int(u["id"]) if (u and u.get("id")) else 0
            users = []
            try:
                users = _online_users_info(mm) or []
            except Exception:
                users = []
            out = []
            for item in users:
                uu = int(item.get("uid") or 0)
                d = _user_data(mm, uu)
                av = await _v6_avatar(uu)
                out.append({
                    "uid": uu,
                    "name": item.get("name") or d.get("name") or f"ID {uu}",
                    "username": (d.get("username") or "").lstrip("@"),
                    "avatar": av or d.get("avatar") or "",
                    "level": item.get("level") or 1,
                    "rank": _rank(item.get("level") or 1),
                    "vip": bool(item.get("vip")),
                    "is_admin": bool(item.get("is_admin")),
                    "is_mod": bool(item.get("is_mod")),
                    "muted": bool(item.get("muted")),
                })
            return web.json_response({"ok": True, "users": out, "online_users": out})

        if path == "/api/admin/user/full" and request.method == "GET":
            u = _auth(request)
            if not u or int(u.get("id", 0)) != ADMIN_ID:
                return web.json_response({"ok": False, "error": "admin only"})
            try: uid = int(request.query.get("uid", "0"))
            except Exception: uid = 0
            d = _user_data(mm, uid)
            xp = int(d.get("xp", 0) or 0)
            lvl, prog, need, nxt = _v6_xp_prog(xp)
            left_daily, extra, total_left = _requests_left(mm, uid)
            vip = _is_premium(mm, uid)
            refs = int(d.get("referrals", 0) or 0)
            base_lim = 10 + max(0, lvl - 1) + refs * 5 + int(d.get("bonus_requests", 0) or 0)
            lim_val = base_lim * 2 if vip else base_lim
            av = await _v6_avatar(uid)
            return web.json_response({
                "ok": True, "uid": uid,
                "name": d.get("name") or f"ID {uid}",
                "username": (d.get("username") or "").lstrip("@"),
                "avatar": av or d.get("avatar") or "",
                "vip": vip, "premium_until": d.get("premium_until") or "",
                "is_admin": uid == ADMIN_ID, "is_mod": _is_mod(mm, uid),
                "level": lvl, "rank": _rank(lvl), "xp": xp,
                "xp_prog": prog, "xp_need": need, "xp_need_next": nxt,
                "requests_left": total_left, "requests_daily": left_daily,
                "extra_requests": extra, "limit_val": lim_val,
                "referrals": refs, "streak": int(d.get("streak", 0) or 0),
                "warns": int(d.get("warns", 0) or 0),
                "muted": _is_muted(mm, uid), "banned": _is_banned(mm, uid),
            })

        if path in ("/api/admin/user/action", "/api/admin/user_action") and request.method == "POST":
            u = _auth(request)
            if not u or int(u.get("id", 0)) != ADMIN_ID:
                return web.json_response({"ok": False, "error": "admin only"})
            body = await request.json() if request.can_read_body else {}
            uid = int(body.get("uid") or body.get("user_id") or 0)
            action = str(body.get("action") or body.get("type") or "").lower().strip()
            amount = int(body.get("amount", 0) or 0)
            if not uid:
                return web.json_response({"ok": False, "error": "uid required"})
            d = _user_data(mm, uid)
            msg = "✅ Готово"
            if action in ("vip7", "vip", "vip_add"):
                _set_premium(mm, uid, 7); msg = "💎 Выдан VIP на 7 дней"
            elif action in ("vip30", "vip_30"):
                _set_premium(mm, uid, 30); msg = "💎 Выдан VIP на 30 дней"
            elif action in ("vip_remove", "vip_off", "unvip", "remove_vip"):
                d.pop("premium_until", None); _save_mm(mm); msg = "💎 VIP снят"
            elif action in ("req_add", "add_requests", "requests_add"):
                n = amount or 50; _add_extra(mm, uid, n); msg = f"⚡ Добавлено +{n} запросов"
            elif action in ("req_remove", "remove_requests", "requests_remove"):
                n = amount or 50; d["extra_requests"] = max(0, int(d.get("extra_requests", 0) or 0) - n); _save_mm(mm); msg = f"⚡ Списано -{n} запросов"
            elif action in ("req_clear", "reset_limits", "reset_limit", "limits_reset"):
                d["extra_requests"] = 0; d["daily_requests"] = 0; d["bonus_requests"] = 0; _save_mm(mm); msg = "⚡ Лимиты и доп. запросы сброшены"
            elif action in ("reset_xp", "xp_reset"):
                d["xp"] = 0; _save_mm(mm); msg = "⭐ XP сброшен"
            elif action in ("xp_add", "add_xp"):
                n = amount or 100; d["xp"] = int(d.get("xp", 0) or 0) + n; _save_mm(mm); msg = f"⭐ Добавлено +{n} XP"
            elif action in ("xp_remove", "remove_xp"):
                n = amount or 100; d["xp"] = max(0, int(d.get("xp", 0) or 0) - n); _save_mm(mm); msg = f"⭐ Списано -{n} XP"
            elif action == "mute":
                mins = amount or 60; _set_muted(mm, uid, True, mins); msg = f"🔇 Мут на {mins} мин."
            elif action in ("unmute", "razmut"):
                _set_muted(mm, uid, False); msg = "🔊 Мут снят"
            elif action == "warn":
                w = _warn(mm, uid); msg = f"⚠ Варн выдан (всего: {w})"
            elif action in ("ban", "zabanit"):
                _set_banned(mm, uid, True); msg = "🚫 Пользователь забанен"
            elif action in ("unban", "razban"):
                _set_banned(mm, uid, False); msg = "✅ Пользователь разбанен"
            elif action in ("delete", "del", "del_user"):
                try:
                    if isinstance(mm.memory, dict):
                        mm.memory.pop(uid, None)
                        _save_mm(mm)
                except Exception: pass
                msg = "🗑 Пользователь удалён"
            else:
                msg = "✅ OK"
            return web.json_response({"ok": True, "message": msg})

        if path in ("/api/shop/buy", "/api/shop/request", "/api/shop/order") and request.method == "POST":
            body = await request.json() if request.can_read_body else {}
            u = _auth(request, body)
            uid = int(u["id"]) if (u and u.get("id")) else 0
            item_id = str(body.get("item_id") or body.get("id") or "")
            shop = _get_shop(mm)
            item = _find_item(shop, item_id)
            if not item:
                return web.json_response({"ok": False, "error": "Товар не найден"})
            arr = _get_requests(mm)
            arr.append({
                "ts": time.time(), "uid": uid,
                "username": (u or {}).get("username", ""),
                "item_id": item_id, "title": item.get("title", ""),
                "price": item.get("price", ""),
                "days": item.get("days", 0), "requests": item.get("requests", 0),
                "status": "pending",
            })
            _save_requests(mm, arr)
            if b is not None:
                try:
                    await b.send_message(ADMIN_ID, f"🛒 <b>Новая заявка в магазине!</b>\n<blockquote>Юзер: <code>{uid}</code>\nТовар: <b>{item.get('title')}</b> — {item.get('price')}</blockquote>", parse_mode="HTML")
                except Exception: pass
            return web.json_response({"ok": True, "message": "✅ Заявка отправлена создателю!"})

        if path == "/api/admin/provider":
            u = _auth(request)
            if not u or int(u.get("id", 0)) != ADMIN_ID:
                return web.json_response({"ok": False, "error": "admin only"})
            if request.method == "GET":
                cur = str(_get_setting(mm, "preferred_provider", "gemini") or "gemini").lower()
                provs = []
                for name in ("gemini", "groq", "pollinations"):
                    ok, err, avg = 0, 0, 0
                    try:
                        red = getattr(mm, "redis", None)
                        if red is not None:
                            md = red.hgetall(f"metric:{name}") or {}
                            def _iv(k):
                                v = md.get(k) or md.get(k.encode())
                                return int(v or 0)
                            ok = _iv("ok") or _iv("count")
                            err = _iv("err")
                            tms = _iv("time_ms")
                            if ok and tms: avg = int(tms / ok)
                    except Exception: pass
                    spd = f"{avg/1000:.2f}c" if avg else "—"
                    provs.append({"name": name, "ok": ok, "err": err, "speed": spd, "active": name == cur})
                return web.json_response({"ok": True, "current": cur, "providers": provs})
            if request.method == "POST":
                body = await request.json() if request.can_read_body else {}
                prov = str(body.get("provider") or "").lower().strip()
                if prov not in ("gemini", "groq", "pollinations"):
                    return web.json_response({"ok": False, "error": "unknown provider"})
                _set_setting(mm, "preferred_provider", prov)
                _set_setting(mm, "provider_override", prov)
                return web.json_response({"ok": True, "current": prov})

        # Прокидываем настройки в llm_router для /api/chat
        if path == "/api/chat":
            try:
                import llm_router as _lr
                u = _auth(request)
                if u and u.get("id"):
                    uid_chat = int(u["id"])
                    us = _user_settings(mm, uid_chat)
                    _lr.CURRENT_UID = getattr(_lr, "CURRENT_UID", None)
                    if not hasattr(_lr, "CURRENT_UID"):
                        import contextvars as _cv
                        _lr.CURRENT_UID = _cv.ContextVar("bot_uid", default=None)
                        _lr.CURRENT_SETTINGS = _cv.ContextVar("bot_settings", default=None)
                    _lr.CURRENT_UID.set(uid_chat)
                    _lr.CURRENT_SETTINGS.set(us)
            except Exception: pass

        resp = await handler(request)

        # Обогащаем ответы API аватарками
        try:
            if path.startswith("/api/") and isinstance(resp, web.Response) and resp.body and "json" in (resp.content_type or ""):
                data = json.loads(resp.body.decode("utf-8", errors="ignore"))
                uids = set()
                def collect(o):
                    if isinstance(o, dict):
                        u = o.get("uid") or o.get("user_id") or o.get("id")
                        if u is not None:
                            try: uids.add(int(u))
                            except Exception: pass
                        for v in o.values(): collect(v)
                    elif isinstance(o, list):
                        for x in o: collect(x)
                collect(data)
                uids = {x for x in uids if x > 0}
                if uids:
                    ul = list(uids)[:30]
                    res = await asyncio.gather(*(_v6_avatar(x) for x in ul), return_exceptions=True)
                    amap = {x: r for x, r in zip(ul, res) if isinstance(r, str) and r}
                    changed = False
                    def apply(o):
                        nonlocal changed
                        if isinstance(o, dict):
                            u = o.get("uid") or o.get("user_id") or o.get("id")
                            if u is not None:
                                try:
                                    ui = int(u)
                                    if ui in amap and not o.get("avatar"):
                                        o["avatar"] = amap[ui]; changed = True
                                except Exception: pass
                            for v in o.values(): apply(v)
                        elif isinstance(o, list):
                            for x in o: apply(x)
                    apply(data)
                    if changed:
                        return web.json_response(data)
        except Exception as e:
            logger.debug(f"ultra6 enrich: {e}")
        return resp

    except Exception as e:
        logger.error(f"ultra6_mw error on {path}: {e}", exc_info=True)
        return web.json_response({"ok": False, "error": f"Ошибка сервера: {e}"})

if not globals().get("_ultra_v6_setup_wrapped", False):
    _ultra_v6_setup_wrapped = True
    _prev_setup_v6 = setup_routes
    def setup_routes(app, bot, memory_manager):
        global BOT_REF, MM_REF
        BOT_REF = bot
        MM_REF = memory_manager
        try:
            _prev_setup_v6(app, bot, memory_manager)
        except Exception as e:
            logger.warning(f"_prev_setup_v6: {e}")
        # Чистим старые/сломанные middleware, оставляем один ultra6_mw
        bad = ("ultra_avatar_mw", "bot_settings_mw", "ultra4_mw", "ultra5_mw", "ultra6_mw")
        try:
            app.middlewares[:] = [m for m in app.middlewares if getattr(m, "__name__", "") not in bad]
        except Exception: pass
        app.middlewares.insert(0, ultra6_mw)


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

# === RESTORED HTML_PAGE (from bak2) ===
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
:root{
  --bg:#000008;
  --bg2:#040818;
  --card:#0a1020;
  --card2:#111a2e;
  --card3:#1a2740;
  --border:rgba(100,180,255,.1);
  --border2:rgba(100,180,255,.22);
  --purple:#3b82f6;
  --pink:#06b6d4;
  --cyan:#06b6d4;
  --gold:#fbbf24;
  --gold2:#f59e0b;
  --text:#f6f6fd;
  --muted:#7a8ba8;
  --ok:#22c55e;
  --err:#ef4444;
  --r:16px;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
  font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
  overflow:hidden;font-size:14px;line-height:1.35}
body{
  display:flex;flex-direction:column;height:100vh;
  background:
    radial-gradient(800px 400px at 10% -10%, rgba(59,130,246,.22), transparent 60%),
    radial-gradient(800px 400px at 110% 110%, rgba(6,182,212,.18), transparent 60%),
    radial-gradient(400px 300px at 50% 50%, rgba(29,78,216,.08), transparent 70%),
    #000008;
}
.ico{width:18px;height:18px;fill:currentColor;vertical-align:middle;flex-shrink:0}

.topbar{
  display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:10px 12px;margin:8px 10px 0;border-radius:18px;
  background:#0a0f1e;border:1px solid var(--border);
  flex-shrink:0;z-index:40;
  box-shadow:0 4px 20px rgba(0,0,0,.4), inset 0 1px 0 rgba(100,180,255,.05);
}
.brand{display:flex;align-items:center;gap:7px;font-weight:800;font-size:16px;letter-spacing:-.02em;color:#fff}
.bolt{color:#60a5fa;font-size:19px;text-shadow:0 0 12px rgba(96,165,250,.6)}
.pills{display:flex;align-items:center;gap:5px;flex-wrap:wrap;justify-content:flex-end}
.pill{
  display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:700;
  padding:4px 9px;border-radius:999px;background:#152238;border:1px solid var(--border);
  color:var(--text);white-space:nowrap;
}
.pill.online{color:#86efac;border-color:rgba(34,197,94,.35);background:rgba(34,197,94,.08)}
.pill.vip{color:#fde68a;border-color:rgba(251,191,36,.45);background:rgba(251,191,36,.1)}
.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.55);background:rgba(251,191,36,.13)}
.pill.mod{color:#86efac;border-color:rgba(34,197,94,.4);background:rgba(34,197,94,.1)}
.dot{width:7px;height:7px;border-radius:50%;background:var(--ok);box-shadow:0 0 8px var(--ok)}

.content{flex:1;overflow-y:auto;padding:10px 10px 142px;-webkit-overflow-scrolling:touch;overscroll-behavior:contain}
.content::-webkit-scrollbar{width:0}
.page{display:none;max-width:600px;margin:0 auto;animation:pageIn .18s ease}
.page.active{display:block}
@keyframes pageIn{from{opacity:.4;transform:translateY(6px)}to{opacity:1;transform:none}}

.card{
  background:var(--card);border:1px solid var(--border);border-radius:var(--r);
  padding:13px;margin-bottom:10px;contain:content;
  box-shadow:0 2px 12px rgba(0,0,0,.25);
}
.card-title{
  display:flex;align-items:center;gap:6px;font-size:11px;font-weight:800;
  color:var(--muted);text-transform:uppercase;letter-spacing:.07em;margin-bottom:10px;
}
.row{display:flex;align-items:center;justify-content:space-between;gap:8px}
.muted{color:var(--muted);font-size:12px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{
  background:var(--card2);border:1px solid var(--border);border-radius:13px;
  padding:11px;min-width:0;
}
.stat .l{font-size:11px;color:var(--muted);font-weight:600;display:flex;align-items:center;gap:4px}
.stat .v{font-size:20px;font-weight:800;margin-top:2px;color:#fff;letter-spacing:-.02em}
.stat .s{font-size:10px;color:var(--muted);margin-top:1px}

button{
  border:0;border-radius:12px;padding:10px 12px;font-size:13px;font-weight:700;
  color:#fff;background:var(--card3);cursor:pointer;
  display:inline-flex;align-items:center;justify-content:center;gap:6px;
  font-family:inherit;transition:transform .08s ease,background .15s ease,box-shadow .15s;
}
button:active{transform:scale(.97)}
button.primary{background:linear-gradient(135deg,#1d4ed8,#06b6d4);box-shadow:0 4px 14px rgba(29,78,216,.4)}
button.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);box-shadow:0 4px 14px rgba(245,158,11,.35)}
button.ok{background:#134e24;border:1px solid rgba(34,197,94,.35)}
button.danger{background:#4c1515;border:1px solid rgba(239,68,68,.35)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
button.wide{width:100%}
button:disabled{opacity:.5;pointer-events:none}

input,textarea{
  width:100%;background:#050a14;color:var(--text);border:1px solid var(--border);
  border-radius:11px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit;
  transition:border-color .15s,box-shadow .15s;
}
input:focus,textarea:focus{border-color:#3b82f6;box-shadow:0 0 0 3px rgba(59,130,246,.15)}
textarea{min-height:64px;resize:vertical}

.badge{
  display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;
  padding:2px 7px;border-radius:999px;border:1px solid var(--border);vertical-align:middle;
  line-height:1.2;
}
.badge.vip{color:#fde68a;background:rgba(251,191,36,.12);border-color:rgba(251,191,36,.5)}
.badge.owner{color:#fde68a;background:rgba(251,191,36,.15);border-color:rgba(251,191,36,.55)}
.badge.mod{color:#86efac;background:rgba(34,197,94,.12);border-color:rgba(34,197,94,.4)}
.badge.ban{color:#fca5a5;background:rgba(239,68,68,.15);border-color:rgba(239,68,68,.45)}
.badge.warn{color:#fcd34d;background:rgba(245,158,11,.15);border-color:rgba(245,158,11,.45)}
.badge.free{color:#93c5fd;background:rgba(59,130,246,.12);border-color:rgba(59,130,246,.35)}

.bar{height:9px;background:#152340;border-radius:999px;overflow:hidden;margin:9px 0 5px}
.bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#1d4ed8,#06b6d4);transition:width .3s ease;box-shadow:0 0 10px rgba(6,182,212,.5)}

.switch{
  width:44px;height:25px;border-radius:999px;background:#1a2c48;position:relative;
  cursor:pointer;flex:0 0 44px;border:1px solid var(--border);transition:background .15s;
}
.switch.on{background:#1d4ed8;border-color:transparent;box-shadow:0 0 12px rgba(29,78,216,.5)}
.switch::after{
  content:"";position:absolute;top:2px;left:2px;width:19px;height:19px;
  border-radius:50%;background:#fff;transition:transform .15s;
}
.switch.on::after{transform:translateX(19px)}
.chip{
  display:inline-flex;align-items:center;gap:5px;padding:7px 11px;border-radius:999px;
  background:#152238;border:1px solid var(--border);font-size:11.5px;font-weight:700;
  color:#cbd5e1;cursor:pointer;white-space:nowrap;
}
.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}
.chips{display:flex;gap:6px;overflow-x:auto;padding-bottom:2px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}

.chat-list{display:flex;flex-direction:column;gap:10px}
.msg-row{display:flex;gap:8px;align-items:flex-end;contain:content}
.msg-row.user{flex-direction:row-reverse}
.avatar{
  width:30px;height:30px;border-radius:50%;background:linear-gradient(135deg,#1d4ed8,#06b6d4);
  display:flex;align-items:center;justify-content:center;font-size:14px;flex:0 0 30px;
}
.msg{
  max-width:82%;padding:10px 13px;border-radius:16px;font-size:14px;line-height:1.45;
  white-space:pre-wrap;word-break:break-word;
}
.msg.user{background:#1e3a8a;border-bottom-right-radius:4px;box-shadow:0 2px 10px rgba(30,58,138,.4)}
.msg.bot{background:var(--card2);border:1px solid var(--border);border-bottom-left-radius:4px}

.g-msg{
  background:var(--card2);border:1px solid var(--border);border-radius:14px;
  padding:11px 12px;margin-bottom:8px;contain:content;
}
.g-msg.me{border-color:rgba(59,130,246,.55);background:#0c2140}
.g-head{display:flex;justify-content:space-between;gap:7px;margin-bottom:5px}
.g-user{display:flex;align-items:center;gap:8px;min-width:0}
.g-avatar{
  width:32px;height:32px;border-radius:50%;flex:0 0 32px;display:flex;
  align-items:center;justify-content:center;font-weight:800;font-size:13px;
  background:linear-gradient(135deg,#1d4ed8,#06b6d4);
}
.g-name{font-weight:800;font-size:12.5px;display:flex;gap:4px;align-items:center;flex-wrap:wrap}
.g-time{color:var(--muted);font-size:10px}
.g-text{font-size:13.5px;line-height:1.45;white-space:pre-wrap;word-break:break-word}
.mod-bar{display:flex;flex-wrap:wrap;gap:5px;margin-top:8px;padding-top:8px;border-top:1px dashed rgba(100,180,255,.15)}

.nav{
  position:fixed;left:10px;right:10px;bottom:8px;height:58px;
  background:#0a0f1e;border:1px solid var(--border);border-radius:19px;
  display:flex;z-index:50;
  box-shadow:0 -4px 20px rgba(0,0,0,.4), inset 0 1px 0 rgba(100,180,255,.05);
}
.nav-btn{
  flex:1;background:none;border:0;color:var(--muted);font-size:10px;font-weight:700;
  display:flex;flex-direction:column;align-items:center;justify-content:center;gap:2px;
  padding:0;border-radius:15px;position:relative;
}
.nav-btn.active{color:#fff}
.nav-btn.active::before{
  content:"";position:absolute;top:4px;width:22px;height:3px;border-radius:999px;
  background:linear-gradient(90deg,#3b82f6,#06b6d4);
  box-shadow:0 0 8px rgba(6,182,212,.8);
}
.nav-btn .ic{font-size:19px;line-height:1}

.input-bar{
  position:fixed;left:10px;right:10px;bottom:72px;background:#0d1526;
  border:1px solid var(--border);border-radius:16px;padding:6px 8px;
  display:none;gap:6px;align-items:flex-end;z-index:45;
  box-shadow:0 -2px 12px rgba(0,0,0,.3);
}
.input-bar.show{display:flex}
.input-bar textarea{min-height:38px;max-height:100px;border:0;background:#152340}

.overlay{
  position:fixed;inset:0;background:rgba(0,0,0,.85);z-index:200;
  display:none;align-items:flex-end;justify-content:center;
  backdrop-filter:blur(4px);
}
.overlay.show{display:flex;animation:ovIn .15s ease}
@keyframes ovIn{from{opacity:0}to{opacity:1}}
.sheet{
  background:#080d1a;border:1px solid var(--border2);
  border-radius:22px 22px 0 0;width:100%;max-width:600px;max-height:90vh;
  overflow-y:auto;padding:14px 12px 24px;-webkit-overflow-scrolling:touch;
  animation:sheetUp .22s cubic-bezier(.22,1,.36,1);
  box-shadow:0 -8px 40px rgba(29,78,216,.2);
}
@keyframes sheetUp{from{transform:translateY(60px);opacity:.5}to{transform:none;opacity:1}}
.sheet-head{
  display:flex;justify-content:space-between;align-items:center;gap:8px;
  margin-bottom:12px;font-size:16px;font-weight:800;
}
.drag{width:40px;height:4px;border-radius:999px;background:rgba(100,180,255,.3);margin:0 auto 10px}

.shop-hero{
  display:flex;align-items:center;gap:12px;padding:13px;border-radius:16px;
  background:linear-gradient(135deg,rgba(251,191,36,.16),rgba(6,182,212,.13),rgba(59,130,246,.18));
  border:1px solid rgba(251,191,36,.38);margin-bottom:12px;
  box-shadow:0 4px 20px rgba(251,191,36,.15);
}
.shop-hero-icon{
  width:48px;height:48px;border-radius:13px;flex:0 0 48px;
  background:linear-gradient(135deg,#fbbf24,#ec4899);
  display:flex;align-items:center;justify-content:center;font-size:23px;
  box-shadow:0 4px 16px rgba(251,191,36,.4);
}
.shop-sec-title{
  font-size:11px;font-weight:800;color:#94a3b8;letter-spacing:.06em;
  margin:12px 0 8px;text-transform:uppercase;display:flex;align-items:center;gap:5px;
}
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-grid.req{grid-template-columns:repeat(3,minmax(0,1fr))}
.shop-card{
  background:var(--card2);border:1px solid rgba(251,191,36,.32);border-radius:15px;
  padding:11px;display:flex;flex-direction:column;gap:5px;position:relative;
}
.shop-card.req{
  border-color:rgba(59,130,246,.4);align-items:center;text-align:center;padding:12px 6px;
}
.shop-card .price{
  font-size:11px;font-weight:800;color:#fde68a;background:rgba(251,191,36,.16);
  padding:2px 7px;border-radius:6px;align-self:flex-start;
}
.shop-card .title{font-size:14px;font-weight:800}
.shop-card .desc{font-size:11px;color:#cbd5e1;line-height:1.38;white-space:pre-line}
.shop-card .buy{
  margin-top:auto;width:100%;padding:8px;font-size:12px;border-radius:10px;
  background:linear-gradient(135deg,#f59e0b,#ec4899);font-weight:800;
}
.shop-card.req .big{font-size:19px;font-weight:900;color:#60a5fa}
.shop-card.req .buy{background:linear-gradient(135deg,#1d4ed8,#06b6d4)}

.adm-tabs{display:flex;gap:6px;margin-bottom:10px;flex-wrap:wrap}
.adm-tab{
  padding:6px 11px;border-radius:999px;background:#152238;border:1px solid var(--border);
  font-size:11px;font-weight:700;color:#cbd5e1;cursor:pointer;
}
.adm-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent}
.row-item{
  background:var(--card2);border:1px solid var(--border);border-radius:12px;
  padding:9px 11px;margin-bottom:7px;display:flex;align-items:center;
  justify-content:space-between;gap:8px;
}
.row-item .info{min-width:0;flex:1}
.row-item .name{font-weight:800;font-size:13px;display:flex;align-items:center;gap:5px;flex-wrap:wrap}
.row-item .sub{font-size:10.5px;color:var(--muted);margin-top:2px}
.editor-item{
  background:var(--card2);border:1px solid var(--border);border-radius:13px;
  padding:10px;margin-bottom:9px;
}
.editor-item label{
  display:block;font-size:10px;color:var(--muted);font-weight:800;
  margin:6px 0 3px;text-transform:uppercase;
}

.toast{
  display:none;position:fixed;left:50%;bottom:142px;transform:translateX(-50%);
  background:#0d1830;color:#fff;padding:10px 16px;border-radius:14px;font-size:13px;
  font-weight:800;border:1px solid rgba(59,130,246,.55);z-index:400;max-width:90%;
  text-align:center;
  box-shadow:0 8px 32px rgba(29,78,216,.4);
}
.toast.show{display:block}

@media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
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

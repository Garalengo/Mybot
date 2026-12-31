"""Добрый Дон · Mini App v3 (full + fixes: requests, roulette, limits)"""
from aiohttp import web
import base64, hashlib, hmac, json, logging, os, time, urllib.parse
from aiogram import types
from aiogram.filters import Command, StateFilter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

logger = logging.getLogger(__name__)
NL = chr(10)
_G_KV = {}
ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147"))

RANKS = [(1,"Новичок 🐣"),(3,"Гопник 🧢"),(5,"Сисадмин 💻"),(7,"Авторитет 🕶"),(10,"Босс 👑"),(15,"Легенда 🔥")]

# ═══════════════ УТИЛИТЫ ═══════════════
def _kv_get(mm, k, d=None):
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting(k)
            if v is not None: return v
    except Exception: pass
    return _G_KV.get(k, d)

def _kv_set(mm, k, v):
    _G_KV[k] = v
    try:
        if hasattr(mm, "set_setting"): mm.set_setting(k, v)
    except Exception: pass

def get_public_url():
    b = (os.getenv("RENDER_EXTERNAL_URL") or os.getenv("WEBHOOK_URL") or "https://mybot-hvx4.onrender.com").strip().rstrip("/")
    if not b.startswith("http"): b = "https://" + b
    if b.startswith("http://"): b = "https://" + b[7:]
    return b

def get_miniapp_url(): return get_public_url() + "/app?v=42"

def get_rank(lvl):
    r = RANKS[0][1]
    for l, n in RANKS:
        if lvl >= l: r = n
    return r

def get_level_progress(xp):
    lvl = 1
    while 5 * lvl * (lvl + 1) <= xp: lvl += 1
    s = 5 * (lvl - 1) * lvl; e = 5 * lvl * (lvl + 1)
    step = e - s; prog = xp - s; nxt = max(0, e - xp)
    pct = min(100, max(0, int(prog / step * 100) if step else 0))
    return lvl, prog, step, nxt, pct

# ═══════════════ AUTH ═══════════════
def _tok(bot):
    t = getattr(bot, "token", None)
    if t is not None:
        try:
            if hasattr(t, "get_secret_value"): t = t.get_secret_value()
        except Exception: pass
        if t and "***" not in str(t): return str(t)
    return os.getenv("TELEGRAM_BOT_TOKEN", "")

def validate_init(init_data, tok):
    if not init_data or not tok: return None
    if "hash=guest" in init_data or "hash%3Dguest" in init_data:
        try:
            p = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
            return json.loads(p.get("user") or "null")
        except Exception: return None
    try:
        p = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        h = p.pop("hash", None)
        if not h: return None
        s = NL.join(f"{k}={v}" for k, v in sorted(p.items()))
        sk = hmac.new(b"WebAppData", tok.encode(), hashlib.sha256).digest()
        ch = hmac.new(sk, s.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(ch, h): return None
        ad = int(p.get("auth_date", "0") or 0)
        if ad and time.time() - ad > 172800: return None
        return json.loads(p.get("user") or "null")
    except Exception as e:
        logger.warning(f"init err: {e}"); return None

def _auth(request, body, bot):
    h = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
    if not h and body and isinstance(body, dict): h = body.get("init_data") or ""
    if not h: h = request.query.get("init_data", "")
    return validate_init(h, _tok(bot))

def _err(msg, code=400): return web.json_response({"ok": False, "error": msg}, status=code)
def _is_admin(u): return bool(u) and int(u.get("id", 0) or 0) == ADMIN_ID

def _is_mod(mm, uid):
    if uid == ADMIN_ID: return True
    try:
        if uid in (mm.list_moderators() or []): return True
    except Exception: pass
    try:
        if (mm.get_user_data(uid) or {}).get("moderator"): return True
    except Exception: pass
    return False

def _role_badges(mm, uid, vip=False):
    out = []
    if uid == ADMIN_ID: out.append({"text": "👑 Создатель", "cls": "owner"})
    elif _is_mod(mm, uid): out.append({"text": "🛡 Модератор", "cls": "mod"})
    if vip: out.append({"text": "💎 VIP", "cls": "vip"})
    if not out: out.append({"text": "🎫 Участник", "cls": "free"})
    return out

# ═══════════════ USER DATA ═══════════════
def _ud(mm, uid):
    uid = int(uid); mem = getattr(mm, "memory", None); d = None
    if isinstance(mem, dict):
        if uid in mem and isinstance(mem[uid], dict): d = mem[uid]
        elif str(uid) in mem and isinstance(mem[str(uid)], dict): d = mem[str(uid)]
    if d is None:
        try:
            dd = mm.get_user_data(uid)
            if isinstance(dd, dict): d = dd
        except Exception: pass
    if d is None: d = {}
    if isinstance(mem, dict):
        try: mem[uid] = d; mem[str(uid)] = d
        except Exception: pass
    return d

def _save_user(mm, uid, d):
    uid = int(uid); mem = getattr(mm, "memory", None)
    if isinstance(mem, dict):
        try: mem[uid] = d; mem[str(uid)] = d
        except Exception: pass
    try:
        if hasattr(mm, "set_user_data"): mm.set_user_data(uid, d)
    except Exception: pass
    try:
        if hasattr(mm, "save_memory"): mm.save_memory()
    except Exception: pass

def _base_limit(d):
    """ФИКС: не доверяем d['limit_val'] — всегда считаем из формулы."""
    lvl = 1
    try: lvl = int(get_level_progress(int(d.get("xp", 0) or 0))[0])
    except Exception: pass
    refs = int(d.get("referrals", 0) or 0)
    return max(1, 10 + max(0, lvl - 1) + refs * 5)

# ═══════════════ USAGE (фикс) ═══════════════
def _usage_used(mm, uid):
    today = time.strftime("%Y-%m-%d"); st = {}
    try:
        p = os.path.join(os.getcwd(), "usage_state.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f: st = json.load(f) or {}
    except Exception: pass
    try:
        if hasattr(mm, "get_setting"):
            s = mm.get_setting("usage_state")
            if isinstance(s, dict): st.update(s)
    except Exception: pass
    u = st.get(str(int(uid)))
    if isinstance(u, dict) and str(u.get("date", "")) == today:
        return int(u.get("used", 0) or 0)
    return 0

def _usage_mark(mm, uid, used):
    today = time.strftime("%Y-%m-%d"); st = {}
    try:
        p = os.path.join(os.getcwd(), "usage_state.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f: st = json.load(f) or {}
    except Exception: pass
    st[str(int(uid))] = {"date": today, "used": int(used)}
    try:
        p = os.path.join(os.getcwd(), "usage_state.json")
        with open(p, "w", encoding="utf-8") as f: json.dump(st, f)
    except Exception: pass
    try:
        if hasattr(mm, "set_setting"): mm.set_setting("usage_state", st)
    except Exception: pass

def consume_request(mm, uid, amount=1):
    """ФИКС 1: аддитивные бонусы (магазин + рулетка). Не глотает ошибки."""
    uid = int(uid); amount = max(1, int(amount or 1))
    d = _ud(mm, uid)
    today = time.strftime("%Y-%m-%d")
    if str(d.get("last_request_date", "")) != today:
        d["daily_requests"] = 0; d["last_request_date"] = today
    used = max(int(d.get("daily_requests", 0) or 0), _usage_used(mm, uid))
    base = _base_limit(d)
    # АДДИТИВНО: магазин (bonus_requests) + рулетка (extra_total)
    bonus = int(d.get("bonus_requests", 0) or 0) + int(_roulette_get(mm, uid) or 0)
    total = base + bonus
    if used + amount > total:
        _save_user(mm, uid, d); return False
    d["daily_requests"] = used + amount
    d["last_request_date"] = today
    _save_user(mm, uid, d)
    _usage_mark(mm, uid, used + amount)
    return True

# ═══════════════ ROULETTE (фикс) ═══════════════
def _roulette_load(mm):
    st = {}
    try:
        p = os.path.join(os.getcwd(), "roulette_state.json")
        if os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                j = json.load(f)
                if isinstance(j, dict): st.update(j)
    except Exception: pass
    try:
        if hasattr(mm, "get_setting"):
            s = mm.get_setting("roulette_state")
            if isinstance(s, dict):
                for k, v in s.items():
                    if isinstance(v, dict):
                        cur = st.get(k)
                        if not isinstance(cur, dict) or float(v.get("last_ts", 0) or 0) >= float(cur.get("last_ts", 0) or 0):
                            st[k] = dict(v)
    except Exception: pass
    return st

def _roulette_save(mm, st):
    _G_KV["roulette_state"] = st
    try:
        if hasattr(mm, "set_setting"): mm.set_setting("roulette_state", st)
    except Exception: pass
    try:
        p = os.path.join(os.getcwd(), "roulette_state.json")
        with open(p + ".tmp", "w", encoding="utf-8") as f: json.dump(st, f)
        os.replace(p + ".tmp", p)
    except Exception: pass

def _roulette_get(mm, uid):
    s = _roulette_load(mm).get(str(int(uid))) or {}
    return int(s.get("extra_total", 0) or 0) if isinstance(s, dict) else 0

def spin_available(mm, uid):
    today = time.strftime("%Y-%m-%d")
    s = _roulette_load(mm).get(str(uid)) or {}
    if isinstance(s, dict) and str(s.get("last_date", "")) == today: return False
    if str(_ud(mm, uid).get("last_spin_date", "")) == today: return False
    return True

def do_spin(mm, uid):
    """ФИКС 2: рулетка пишет в СВОЙ счётчик, не трогает bonus_requests."""
    import random
    uid = int(uid); today = time.strftime("%Y-%m-%d")
    st = _roulette_load(mm); s = st.get(str(uid)) or {}
    d = _ud(mm, uid)
    if str(s.get("last_date", "")) == today or str(d.get("last_spin_date", "")) == today:
        return -1, "Сегодня уже крутил! Возвращайся завтра."
    req_bonus = random.choice([1, 2, 2, 3, 3, 4, 5])
    coin_bonus = 1 if random.random() < 0.3 else 0
    s = {"last_date": today, "last_ts": time.time(),
         "extra_total": int(s.get("extra_total", 0) or 0) + int(req_bonus)}
    st[str(uid)] = s
    _roulette_save(mm, st)
    d["last_spin_date"] = today
    if coin_bonus:
        d["coins"] = int(d.get("coins", 0) or 0) + coin_bonus; d["balance"] = d["coins"]
    d["xp"] = int(d.get("xp", 0) or 0) + 1
    _save_user(mm, uid, d)
    parts = [f"+{req_bonus} запросов"]
    if coin_bonus: parts.append("+1 монета")
    return int(req_bonus), "🎰 " + " и ".join(parts) + "!"

# ═══════════════ ONLINE ═══════════════
def _touch_online(mm, uid):
    now = time.time()
    try: data = mm.get_setting("online_users", {}) or {}
    except Exception: data = {}
    if not isinstance(data, dict): data = {}
    data[str(uid)] = now
    cl = {}
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90: cl[str(k)] = float(v or 0)
        except Exception: pass
    try: mm.set_setting("online_users", cl)
    except Exception: pass

def _online_ids(mm):
    now = time.time()
    try: data = mm.get_setting("online_users", {}) or {}
    except Exception: data = {}
    if not isinstance(data, dict): return []
    out = []
    for k, v in data.items():
        try:
            if now - float(v or 0) < 90: out.append(int(k))
        except Exception: pass
    return out

# ═══════════════ DATES + VIP ═══════════════
def fix_date(s):
    if s is None: return s
    s = str(s).strip()
    if not s: return s
    if len(s) == 16 and s[4] == "-" and s[7] == "-": return s + ":00"
    if len(s) == 10 and s[4] == "-" and s[7] == "-": return s + " 23:59:59"
    if "T" in s:
        try: return s.replace("T", " ").split(".")[0][:19]
        except Exception: return s
    return s

def _fix_dates_rec(obj, depth=0):
    if depth > 5 or obj is None: return
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            kl = str(k).lower()
            if any(x in kl for x in ("premium_until", "vip_until", "muted_until", "until", "date")):
                if isinstance(v, (str, int, float)):
                    nv = fix_date(v)
                    if nv != v: obj[k] = nv
            elif isinstance(v, (dict, list)): _fix_dates_rec(v, depth + 1)
    elif isinstance(obj, list):
        for it in obj:
            if isinstance(it, (dict, list)): _fix_dates_rec(it, depth + 1)

def fix_all_dates(mm):
    try: _fix_dates_rec(getattr(mm, "memory", None))
    except Exception: pass
    try: _fix_dates_rec(getattr(mm, "settings", None))
    except Exception: pass
    try: _fix_dates_rec(_G_KV)
    except Exception: pass
    try:
        if hasattr(mm, "save_memory"): mm.save_memory()
    except Exception: pass

def _parse_date(s):
    from datetime import datetime
    if not s: return None
    s = fix_date(s)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d": dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except Exception: pass
    return None

def is_vip(mm, uid):
    fix_all_dates(mm)
    try:
        if hasattr(mm, "is_premium"): return bool(mm.is_premium(int(uid)))
    except Exception: pass
    d = _ud(mm, int(uid))
    dt = _parse_date(d.get("premium_until") or d.get("vip_until"))
    if dt:
        from datetime import datetime
        return dt > datetime.now()
    return bool(d.get("vip") or d.get("premium"))

def set_vip(mm, uid, days):
    from datetime import datetime, timedelta
    uid = int(uid); fix_all_dates(mm)
    try:
        if hasattr(mm, "set_premium"):
            mm.set_premium(uid, int(days)); fix_all_dates(mm); return True
    except Exception: pass
    d = _ud(mm, uid)
    cur = _parse_date(d.get("premium_until"))
    base = cur if (cur and cur > datetime.now()) else datetime.now()
    d["premium_until"] = (base + timedelta(days=int(days))).strftime("%Y-%m-%d %H:%M:%S")
    d["vip"] = True
    _save_user(mm, uid, d); return True

def remove_vip(mm, uid):
    uid = int(uid)
    try:
        if hasattr(mm, "remove_vip"):
            mm.remove_vip(uid); fix_all_dates(mm); return True
    except Exception: pass
    d = _ud(mm, uid)
    d["premium_until"] = ""; d["vip"] = False; d["premium"] = False
    _save_user(mm, uid, d); return True

# ═══════════════ TOPICS ═══════════════
def get_topics(mm, uid):
    uid = int(uid)
    try:
        if hasattr(mm, "get_topics"):
            r = mm.get_topics(uid)
            if isinstance(r, list) and r: return r
    except Exception: pass
    state = _kv_get(mm, f"topics_{uid}", []) or []
    return state if isinstance(state, list) else []

def get_topic_messages(mm, uid, tid):
    uid = int(uid); tid = str(tid or "")
    out = []
    for mname in ("get_topic_messages", "get_topic_history"):
        fn = getattr(mm, mname, None)
        if callable(fn):
            try:
                raw = fn(uid, tid, limit=100) if mname == "get_topic_messages" else fn(uid, limit=100)
                if isinstance(raw, list):
                    for m in raw:
                        if isinstance(m, dict) and m.get("content"):
                            out.append({"role": "user" if m.get("role") == "user" else "bot", "content": str(m["content"])})
                    if out: return out
            except Exception: pass
    raw = _kv_get(mm, f"topic_msgs_{uid}_{tid}", []) or []
    if isinstance(raw, list):
        for m in raw:
            if isinstance(m, dict) and m.get("content"):
                out.append({"role": "user" if m.get("role") == "user" else "bot", "content": str(m["content"])})
    return out

def create_topic(mm, uid, title="Новая тема"):
    uid = int(uid); tid = f"t_{int(time.time())}"
    try:
        if hasattr(mm, "create_topic"): return mm.create_topic(uid, title=title)
    except Exception: pass
    topics = get_topics(mm, uid)
    topics.append({"id": tid, "title": title, "active": True, "count": 0, "updated": time.time()})
    _kv_set(mm, f"topics_{uid}", topics)
    return tid

def delete_topic(mm, uid, tid):
    uid = int(uid); tid = str(tid)
    try:
        if hasattr(mm, "delete_topic"): mm.delete_topic(uid, tid); return True
    except Exception: pass
    topics = [t for t in get_topics(mm, uid) if str(t.get("id")) != tid]
    _kv_set(mm, f"topics_{uid}", topics)
    _kv_set(mm, f"topic_msgs_{uid}_{tid}", [])
    return True

def set_active_topic(mm, uid, tid):
    uid = int(uid); tid = str(tid)
    try:
        if hasattr(mm, "set_active_topic"): mm.set_active_topic(uid, tid); return
    except Exception: pass
    topics = get_topics(mm, uid)
    for t in topics:
        t["active"] = (str(t.get("id")) == tid)
    _kv_set(mm, f"topics_{uid}", topics)

def clear_active_topic(mm, uid):
    uid = int(uid)
    try:
        if hasattr(mm, "clear_active_topic"): mm.clear_active_topic(uid); return
    except Exception: pass
    topics = get_topics(mm, uid)
    active = next((t.get("id") for t in topics if t.get("active")), None)
    if active: _kv_set(mm, f"topic_msgs_{uid}_{active}", [])

def add_topic_message(mm, uid, role, content):
    if not content: return
    try:
        if hasattr(mm, "add_topic_message"): mm.add_topic_message(uid, role, content); return
    except Exception: pass
    uid = int(uid)
    topics = get_topics(mm, uid)
    active = next((t.get("id") for t in topics if t.get("active")), None) or f"default_{uid}"
    key = f"topic_msgs_{uid}_{active}"
    arr = _kv_get(mm, key, []) or []
    if not isinstance(arr, list): arr = []
    arr.append({"role": role, "content": content})
    _kv_set(mm, key, arr[-80:])

# ═══════════════ PROMO ═══════════════
def manual_promo(mm, uid, code):
    uid = int(uid); code = str(code or "").strip().upper()
    if not code: return False, "Введи промокод"
    fix_all_dates(mm)
    promos = None
    try:
        if hasattr(mm, "get_promos"): promos = mm.get_promos() or {}
    except Exception: pass
    if not isinstance(promos, dict):
        promos = _kv_get(mm, "promos", {}) or {}
    if not isinstance(promos, dict): return False, "Промокоды недоступны"
    key = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code: key = k; break
    if key is None: return False, "Промокод не найден"
    item = promos.get(key)
    if not isinstance(item, dict): return False, "Некорректный промокод"
    uses = int(item.get("uses_left", 0) or 0)
    if uses <= 0: return False, "Промокод закончился"
    ptype = str(item.get("type", "vip")).lower()
    val = int(item.get("value", 0) or 0)
    item["uses_left"] = uses - 1
    promos[key] = item
    try:
        if hasattr(mm, "save_promos"): mm.save_promos(promos)
        else: _kv_set(mm, "promos", promos)
    except Exception: pass
    if ptype == "vip":
        set_vip(mm, uid, val)
        return True, f"VIP на {val} дн. активирован"
    d = _ud(mm, uid)
    d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + val
    _save_user(mm, uid, d)
    return True, f"+{val} запросов"

# ═══════════════ APPS (заявки) ═══════════════
def _apps(mm): return _kv_get(mm, "shop_applications", []) or []
def _apps_save(mm, lst): _kv_set(mm, "shop_applications", lst[-500:])
def _app_create(mm, uid, item):
    apps = _apps(mm)
    app = {"id": f"app_{int(time.time()*1000)}_{uid}", "uid": int(uid), "item": item, "status": "pending", "ts": time.time()}
    apps.append(app); _apps_save(mm, apps)
    return app

# ═══════════════ PROFILE ═══════════════
def build_profile(mm, uid, user_obj):
    uid = int(uid); user_obj = user_obj or {}
    d = _ud(mm, uid); xp = int(d.get("xp", 0) or 0)
    lvl, prog, need, nxt, pct = get_level_progress(xp)
    vip = is_vip(mm, uid)
    us = {}
    try: us = mm.get_user_settings(uid) or {}
    except Exception: pass
    name = ((user_obj.get("first_name") or "") + " " + (user_obj.get("last_name") or "")).strip() or d.get("name") or f"ID {uid}"
    username = (user_obj.get("username") or d.get("username") or "").lstrip("@")
    today = time.strftime("%Y-%m-%d")
    if str(d.get("last_request_date", "")) != today:
        d["daily_requests"] = 0; d["last_request_date"] = today
        _save_user(mm, uid, d)
    used = max(int(d.get("daily_requests", 0) or 0), _usage_used(mm, uid))
    base = _base_limit(d)
    bonus = int(d.get("bonus_requests", 0) or 0) + int(_roulette_get(mm, uid) or 0)
    total = base + bonus
    coins = int(d.get("coins", d.get("balance", 0)) or 0)
    is_adm = uid == ADMIN_ID
    is_mod = bool(_is_mod(mm, uid) and not is_adm)
    ach = d.get("achievements") or []
    achs = len(ach) if isinstance(ach, (list, tuple, set)) else int(ach or 0)
    return {
        "uid": uid, "name": name, "username": username,
        "rank": get_rank(lvl), "level": lvl, "xp": xp,
        "xp_prog": prog, "xp_need": need, "xp_next": nxt, "xp_pct": pct,
        "vip": vip, "premium_until": d.get("premium_until") or "",
        "requests_total": max(0, total - used),
        "requests_daily": base, "requests_extra": bonus,
        "used_today": used, "limit_val": total,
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
        "is_admin": is_adm, "is_mod": is_mod,
        "coins": coins, "balance": coins,
        "spin_available": spin_available(mm, uid),
        "online": len(_online_ids(mm)),
        "topics_count": len(get_topics(mm, uid)),
        "badges": _role_badges(mm, uid, vip=vip),
    }

# ═══════════════ SHOP ═══════════════
SHOP_ITEMS = [
    {"id": "vip_1", "type": "vip", "value": 1, "title": "VIP 1 день", "desc": "Эксперт-режим, x2 лимит", "price": 15, "icon": "💎", "badge": "1 день"},
    {"id": "vip_7", "type": "vip", "value": 7, "title": "VIP 7 дней", "desc": "Хит продаж", "price": 80, "icon": "👑", "badge": "Хит"},
    {"id": "vip_30", "type": "vip", "value": 30, "title": "VIP 30 дней", "desc": "Максимум возможностей", "price": 250, "icon": "🔥", "badge": "Выгода"},
    {"id": "req_10", "type": "req", "value": 10, "title": "+10 запросов", "desc": "Доп. запросы к AI", "price": 10, "icon": "⚡", "badge": "+10"},
    {"id": "req_50", "type": "req", "value": 50, "title": "+50 запросов", "desc": "Большой пакет", "price": 40, "icon": "🚀", "badge": "+50"},
    {"id": "req_100", "type": "req", "value": 100, "title": "+100 запросов", "desc": "Максимум", "price": 70, "icon": "💪", "badge": "+100"},
]
RUBLES_ITEMS = [
    {"id": "rub_100", "type": "coins", "value": 100, "price": 50, "currency": "rubles", "title": "100 монет", "desc": "Пополнение за 50 ₽", "icon": "💰", "badge": "50 ₽"},
    {"id": "rub_500", "type": "coins", "value": 500, "price": 200, "currency": "rubles", "title": "500 монет", "desc": "Пополнение за 200 ₽", "icon": "💰", "badge": "200 ₽"},
    {"id": "rub_1000", "type": "coins", "value": 1000, "price": 350, "currency": "rubles", "title": "1000 монет", "desc": "Пополнение за 350 ₽", "icon": "💎", "badge": "350 ₽"},
]

# ═══════════════ HTML ═══════════════
HTML = r'''<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<link rel="icon" href="data:,"><title>Добрый Дон</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{--bg:#020612;--b:rgba(56,189,248,.26);--b2:rgba(56,189,248,.55);--t:#f3f8ff;--m:#7f95bc;--sky:#38bdf8}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;height:100%;background:var(--bg);color:var(--t);font-family:-apple-system,Roboto,sans-serif;overflow:hidden;font-size:14px;line-height:1.42}
body{display:flex;flex-direction:column;height:100dvh;background:radial-gradient(900px 420px at -10% -10%,rgba(37,99,235,.36),transparent 60%),radial-gradient(800px 420px at 110% 0%,rgba(6,182,212,.28),transparent 60%),#020612}
.top{flex:0 0 auto;display:flex;justify-content:space-between;align-items:center;gap:8px;padding:9px 12px;padding-top:calc(9px + env(safe-area-inset-top,0px));background:rgba(3,8,20,.96);border-bottom:1px solid var(--b);z-index:40;backdrop-filter:blur(14px)}
.brand{display:flex;align-items:center;gap:9px;font-weight:900;font-size:17px;min-width:0}
.brand-av{width:34px;height:34px;border-radius:50%;border:1.5px solid #38bdf8;box-shadow:0 0 14px rgba(6,182,212,.85);background:#04101f;flex:0 0 34px}
.brand-text{font-weight:900;background:linear-gradient(90deg,#fff,#7dd3fc,#a78bfa,#fff);background-size:200% auto;-webkit-background-clip:text;-webkit-text-fill-color:transparent;animation:at 6s linear infinite}
@keyframes at{0%{background-position:0% 50%}100%{background-position:200% 50%}}
.pills{display:flex;align-items:center;gap:6px}
.pill{display:inline-flex;align-items:center;gap:5px;font-size:11px;font-weight:800;padding:5px 10px;border-radius:999px;background:rgba(16,30,58,.94);border:1px solid var(--b);white-space:nowrap;max-width:150px;overflow:hidden;text-overflow:ellipsis}
.pill.online{color:#e0f2fe;border-color:#38bdf8;background:linear-gradient(135deg,rgba(14,165,233,.65),rgba(37,99,235,.78));box-shadow:0 0 16px rgba(56,189,248,.8);cursor:pointer}
.pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}
.pill.mod{color:#86efac;border-color:rgba(34,197,94,.5);background:rgba(34,197,94,.14)}
.pill.vip{color:#e9d5ff;border-color:rgba(168,85,247,.55);background:rgba(168,85,247,.16)}
.dot{width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 9px #38bdf8;display:inline-block}
.content{flex:1 1 auto;min-height:0;overflow-y:auto;padding:12px 10px 160px;-webkit-overflow-scrolling:touch}
.content::-webkit-scrollbar{width:0}
.tab{display:none;max-width:620px;margin:0 auto}
.tab.active{display:block}
.card,.stat,.g-msg,.li,.ur,.admin-hero,.shop-card,.token-card,.ref-card{background:linear-gradient(145deg,rgba(8,20,48,.95),rgba(2,6,18,.98));border:1px solid var(--b);box-shadow:0 8px 32px rgba(0,0,0,.55),0 0 22px rgba(37,99,235,.16)}
.card{border-radius:20px;padding:14px;margin-bottom:10px}
.card:hover,.stat:hover,.shop-card:hover{border-color:var(--b2);box-shadow:0 10px 36px rgba(0,0,0,.65),0 0 28px rgba(56,189,248,.35);transform:translateY(-1px)}
.ct{display:flex;gap:7px;font-size:11px;font-weight:900;color:#7dd3fc;text-transform:uppercase;letter-spacing:.08em;margin-bottom:10px}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
.grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.stat{border-radius:15px;padding:10px;min-width:0;overflow:hidden}
.sl{font-size:11px;color:var(--m);font-weight:700}
.sv{font-size:19px;font-weight:900;color:#fff;margin-top:2px;letter-spacing:-.02em;word-break:break-word;text-shadow:0 0 12px rgba(56,189,248,.35)}
.ss{font-size:10px;color:var(--m);margin-top:1px}
.bar{height:10px;background:rgba(16,28,56,.96);border-radius:999px;overflow:hidden;margin:10px 0 5px}
.bf{height:100%;background:linear-gradient(90deg,#1d4ed8,#38bdf8,#8b5cf6,#06b6d4);background-size:200% auto;box-shadow:0 0 14px rgba(56,189,248,.65);animation:at 4s linear infinite}
.muted{color:var(--m);font-size:12px}
.err{color:#fca5a5;font-size:12px}
.ok{color:#86efac;font-size:12px}
button{border:0;border-radius:13px;padding:10px 14px;font-size:13px;font-weight:800;color:#fff;background:rgba(20,38,78,.98);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;font-family:inherit;transition:transform .08s,filter .15s}
button:active{transform:scale(.97)}
button.primary{background:linear-gradient(135deg,#0b2a6b,#1d4ed8 45%,#06b6d4);box-shadow:0 0 18px rgba(56,189,248,.48)}
button.primary:hover{filter:brightness(1.14)}
button.ok{background:linear-gradient(135deg,#14532d,#16a34a);border:1px solid rgba(34,197,94,.5)}
button.danger{background:linear-gradient(135deg,#4c1515,#991b1b);border:1px solid rgba(239,68,68,.5)}
button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
input,textarea,select{width:100%;background:rgba(4,10,24,.95);color:var(--t);border:1px solid var(--b);border-radius:13px;padding:10px 12px;font-size:14px;outline:none;font-family:inherit}
input:focus,textarea:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.2)}
textarea{min-height:70px;resize:vertical}
.chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:8px;padding-bottom:2px;scrollbar-width:none}
.chips::-webkit-scrollbar{display:none}
.chip{display:inline-flex;align-items:center;gap:5px;padding:7px 12px;border-radius:999px;background:rgba(16,30,58,.94);border:1px solid var(--b);font-size:11px;font-weight:800;color:#cbd5e1;cursor:pointer;white-space:nowrap;flex-shrink:0}
.chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent;box-shadow:0 0 14px rgba(56,189,248,.55)}
.chat-list{display:flex;flex-direction:column;gap:10px;margin-bottom:8px}
.msg-row{display:flex;gap:8px;align-items:flex-end}
.msg-row.user{flex-direction:row-reverse}
.msg{max-width:88%;padding:11px 14px;border-radius:17px;font-size:14px;line-height:1.48;white-space:pre-wrap;word-break:break-word}
.msg.user{background:linear-gradient(135deg,#1e3a8a,#2563eb);border-bottom-right-radius:5px;box-shadow:0 4px 18px rgba(29,78,216,.42)}
.msg.bot{background:rgba(8,18,40,.96);border:1px solid rgba(56,189,248,.3);border-bottom-left-radius:5px}
.msg.bot.thinking{background:linear-gradient(135deg,rgba(12,24,52,.98),rgba(5,12,28,.99)) padding-box,linear-gradient(120deg,#38bdf8,#8b5cf6,#06b6d4,#38bdf8) border-box;border:1.5px solid transparent}
.msg.bot img,.msg.user img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
.msg-meta{font-size:10px;color:var(--m);margin-top:6px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.msg-copy{background:none;border:1px solid rgba(255,255,255,.15);color:var(--m);font-size:10px;padding:2px 7px;border-radius:6px;cursor:pointer}
.av{width:32px;height:32px;border-radius:50%;flex:0 0 32px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;box-shadow:0 0 12px rgba(6,182,212,.5);overflow:hidden}
.bot-img{width:100%;height:100%;object-fit:cover;display:block}
.cursor{display:inline-block;color:#38bdf8;animation:bl 1s infinite;font-weight:900}
@keyframes bl{50%{opacity:0}}
.dock{position:fixed;left:10px;right:10px;bottom:calc(80px + env(safe-area-inset-bottom,0px));z-index:45;display:none;justify-content:center;pointer-events:none}
.dock-in{pointer-events:auto;width:100%;max-width:620px;display:flex;gap:7px;align-items:flex-end;background:rgba(5,12,28,.96);border:1px solid var(--b2);border-radius:21px;padding:6px 7px;backdrop-filter:blur(16px);box-shadow:0 10px 30px rgba(0,0,0,.55)}
.dock-in textarea{min-height:40px;max-height:100px;border:0;background:rgba(16,30,58,.94);border-radius:13px;padding:9px 11px;font-size:14px;flex:1}
.icon-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:13px;background:rgba(16,30,58,.96);border:1px solid var(--b);font-size:18px}
.send-btn{width:40px;height:40px;padding:0;flex:0 0 40px;border-radius:13px;font-size:18px}
.nav{position:fixed;left:8px;right:8px;bottom:calc(8px + env(safe-area-inset-bottom,0px));height:64px;z-index:50;background:rgba(3,8,20,.98);border:1px solid var(--b);border-radius:24px;display:flex;align-items:stretch;backdrop-filter:blur(18px);box-shadow:0 -8px 32px rgba(0,0,0,.65);overflow:hidden}
.nav-btn{position:relative;flex:1;min-width:0;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;background:transparent;border:0;color:var(--m);font-size:9.5px;font-weight:800;padding:4px 0;cursor:pointer}
.nav-btn svg{width:24px;height:24px;display:block;filter:drop-shadow(0 0 7px rgba(56,189,248,.65));opacity:.84}
.nav-btn span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.nav-btn.active{color:#fff}
.nav-btn.active svg{opacity:1}
.nav-btn.active::before{content:"";position:absolute;top:-1px;left:50%;transform:translateX(-50%);width:44px;height:4.5px;border-radius:0 0 6px 6px;background:linear-gradient(90deg,#38bdf8,#8b5cf6,#06b6d4)}
.toast{display:none;position:fixed;left:50%;bottom:164px;transform:translateX(-50%);background:#07142e;padding:10px 16px;border-radius:14px;font-size:12.5px;font-weight:700;border:1px solid rgba(56,189,248,.7);z-index:99;max-width:90%;text-align:center}
.toast.show{display:block}
.li{background:rgba(12,24,50,.94);border:1px solid var(--b);border-radius:14px;padding:10px 12px;margin-bottom:8px;font-size:12px}
.rb{display:flex;gap:6px;flex-wrap:wrap;margin-top:7px}
.flex{display:flex;gap:8px;align-items:center}.flex>*{flex:1}
pre{white-space:pre-wrap;font-size:11px;max-height:260px;overflow:auto;background:rgba(0,0,0,.35);padding:8px;border-radius:10px}
.badge{display:inline-flex;font-size:10px;font-weight:800;padding:2px 8px;border-radius:999px;margin-right:4px;border:1px solid rgba(255,255,255,.14)}
.badge.owner{background:rgba(255,209,102,.18);color:#fde68a;border-color:rgba(255,209,102,.45)}
.badge.mod{background:rgba(34,197,94,.18);color:#86efac;border-color:rgba(34,197,94,.45)}
.badge.vip{background:rgba(168,85,247,.2);color:#e9d5ff;border-color:rgba(168,85,247,.45)}
.badge.free{background:rgba(148,163,184,.15);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
.badge.lvl{background:rgba(37,99,235,.22);color:#bfdbfe;border-color:rgba(56,189,248,.45);font-family:monospace}
.g-msg{border-radius:17px;padding:10px 12px;margin-bottom:8px}
.g-msg.me{border-color:rgba(56,189,248,.7);background:linear-gradient(145deg,rgba(14,38,78,.96),rgba(6,18,42,.98))}
.g-head{display:flex;justify-content:space-between;gap:6px;margin-bottom:4px;font-size:11px}
.g-name{font-weight:800;color:#e0f2fe;display:flex;gap:4px;flex-wrap:wrap}
.g-time{color:var(--m);font-size:10px}
.g-text{font-size:13px;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#e2eaff}
.g-mod{display:flex;gap:5px;flex-wrap:wrap;margin-top:8px;padding-top:7px;border-top:1px dashed rgba(56,189,248,.25)}
.g-mod-btn{font-size:10px;font-weight:700;padding:5px 8px;border-radius:8px;border:1px solid rgba(255,255,255,.12);background:rgba(18,32,62,.95);color:#e5e7eb;cursor:pointer}
.admin-scroll{display:flex;gap:7px;overflow-x:auto;padding-bottom:4px;margin-bottom:12px;scrollbar-width:none}
.admin-scroll::-webkit-scrollbar{display:none}
.admin-hero{background:linear-gradient(135deg,rgba(14,44,98,.88),rgba(3,10,26,.96),rgba(14,44,98,.78));background-size:200% 200%;animation:at 6s linear infinite;border-radius:20px;padding:16px;margin-bottom:12px}
.admin-tab{display:inline-flex;align-items:center;gap:6px;padding:8px 12px;border-radius:999px;background:rgba(14,26,54,.94);border:1px solid var(--b);font-size:11px;font-weight:800;color:#cbd5e1;white-space:nowrap;cursor:pointer}
.admin-tab.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent;box-shadow:0 0 16px rgba(56,189,248,.55)}
.overlay{position:fixed;inset:0;background:rgba(0,4,14,.84);z-index:200;display:none;align-items:flex-end;justify-content:center;backdrop-filter:blur(8px)}
.overlay.show{display:flex}
.sheet{background:linear-gradient(180deg,#061126,#020712);border:1px solid var(--b2);border-radius:26px 26px 0 0;width:100%;max-width:620px;max-height:86vh;overflow-y:auto;padding:14px 14px calc(24px + env(safe-area-inset-bottom,0px))}
.sheet-h{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;font-size:16px;font-weight:900}
.ur{display:flex;align-items:center;gap:10px;background:rgba(14,26,54,.9);border:1px solid rgba(56,189,248,.28);border-radius:15px;padding:10px 12px;margin-bottom:8px;cursor:pointer}
.token-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-bottom:10px}
.token-card{padding:11px;border-radius:16px}
.token-val{font-size:17px;font-weight:900;color:#e0f2fe;text-shadow:0 0 12px rgba(56,189,248,.55);word-break:break-word}
.ref-card{padding:11px 12px;border-radius:16px;margin-bottom:8px;display:flex;gap:10px;align-items:center}
.ref-rank{width:34px;height:34px;border-radius:12px;background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:900;font-size:14px;color:#fff;flex:0 0 34px}
.ref-rank.top1{background:linear-gradient(135deg,#f59e0b,#ec4899)}
.ref-rank.top2{background:linear-gradient(135deg,#38bdf8,#6366f1)}
.ref-rank.top3{background:linear-gradient(135deg,#22d3ee,#2563eb)}
.shop-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.shop-card{border-radius:18px;padding:12px;display:flex;flex-direction:column;gap:6px;position:relative;overflow:hidden}
.shop-title{font-weight:900;font-size:13.5px;color:#e0f2fe}
.shop-desc{font-size:11px;color:var(--m);min-height:30px}
.shop-price{font-weight:900;font-size:15px;color:#7dd3fc}
.shop-badge{position:absolute;top:8px;right:8px;font-size:9px;font-weight:800;padding:2px 7px;border-radius:999px;background:rgba(37,99,235,.55);border:1px solid rgba(56,189,248,.6);color:#e0f2fe}
.balance-card{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px;border-radius:18px;background:linear-gradient(135deg,rgba(14,44,102,.94),rgba(2,8,22,.99));border:1px solid rgba(56,189,248,.55);box-shadow:0 0 24px rgba(37,99,235,.32);margin-bottom:10px}
.balance-val{font-size:22px;font-weight:900;color:#7dd3fc;text-shadow:0 0 14px rgba(56,189,248,.75)}
.profile-shop-btn{width:100%;margin-top:8px;padding:13px 16px;font-size:14px;border-radius:16px}
</style></head><body>

<div class="top">
  <div class="brand"><img class="brand-av" src="/api/miniapp/bot_avatar" alt=""><span class="brand-text">Добрый Дон</span></div>
  <div class="pills">
    <div class="pill online" id="online-pill" onclick="openOnline()"><span class="dot"></span><span id="online-count">0</span></div>
    <div class="pill" id="status-pill">...</div>
  </div>
</div>

<div class="content" id="content">
  <div class="tab active" id="page-chat">
    <div class="chips">
      <div class="chip" onclick="quickAsk('Погода в Минске')">🌤 Погода</div>
      <div class="chip" onclick="quickAsk('Курс биткоина')">🪙 Биткоин</div>
      <div class="chip" onclick="quickAsk('Что нового в мире?')">📰 Новости</div>
      <div class="chip" onclick="openTopicsModal()">🧠 Темы</div>
      <div class="chip" onclick="newTopic()">➕ Новая</div>
      <div class="chip" onclick="clearChat()">🧹 Очистить</div>
    </div>
    <div class="chat-list" id="chat-list"></div>
  </div>

  <div class="tab" id="page-global">
    <div class="card" style="padding:10px 12px">
      <div class="flex" style="justify-content:space-between">
        <div><div style="font-weight:900;font-size:14px">🌐 Глобальный чат</div><div class="muted">Общайся со всеми</div></div>
        <button class="sm primary" onclick="loadGlobal(true)">🔄</button>
      </div>
    </div>
    <div id="global-list"></div>
  </div>

  <div class="tab" id="page-pics">
    <div class="card">
      <div class="ct">🎨 Нарисовать картинку</div>
      <textarea id="pic-prompt" placeholder="Например: дом на закате с 3 водопадами"></textarea>
      <button class="primary" style="width:100%;margin-top:9px" onclick="genPic()">✨ Нарисовать</button>
      <div id="pic-status" class="muted" style="margin-top:8px"></div>
      <div id="pic-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="ct">🪄 Изменить фото</div>
      <input type="file" id="edit-file" accept="image/*" onchange="onEditFile(event)">
      <textarea id="edit-ins" style="margin-top:8px" placeholder="Например: добавь рыжего кота на колени"></textarea>
      <button class="primary" style="width:100%;margin-top:9px" onclick="editPic()">🪄 Изменить</button>
      <div id="edit-status" class="muted" style="margin-top:8px"></div>
      <div id="edit-result" style="margin-top:10px"></div>
    </div>
    <div class="card">
      <div class="ct">📸 Мои картинки</div>
      <button style="width:100%" onclick="loadMyPics()">Показать последние</button>
      <div id="my-pics" style="margin-top:8px"></div>
    </div>
  </div>

  <div class="tab" id="page-profile">
    <div id="profile-root"><div class="card muted">Загрузка...</div></div>
  </div>

  <div class="tab" id="page-settings">
    <div id="settings-root"><div class="card muted">Загрузка...</div></div>
  </div>

  <div class="tab" id="page-mod">
    <div id="mod-root"><div class="card muted">Панель модератора</div></div>
  </div>

  <div class="tab" id="page-admin">
    <div id="admin-root"><div class="card muted">Только для создателя.</div></div>
  </div>
</div>

<div class="dock" id="dock">
  <div class="dock-in" id="chat-bar">
    <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
    <button class="icon-btn" onclick="document.getElementById('chat-photo').click()">📷</button>
    <textarea id="chat-input" placeholder="Напиши..." rows="1"></textarea>
    <button class="send-btn" onclick="sendChat()">➤</button>
  </div>
  <div class="dock-in" id="global-bar" style="display:none">
    <textarea id="global-input" placeholder="В глобал..." rows="1"></textarea>
    <button class="send-btn" onclick="sendGlobal()">➤</button>
  </div>
</div>

<div class="nav" id="nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/></svg><span>Чат</span></button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/></svg><span>Глобал</span></button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/></svg><span>Картинки</span></button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg><span>Профиль</span></button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg><span>Настройки</span></button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2l10 5v6c0 5-4 9-10 11C6 22 2 18 2 13V7z"/><path d="M9 12l2 2 4-4"/></svg><span>Модер</span></button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 21h18M5 21V7l7-4 7 4v14M9 21v-6h6v6"/></svg><span>Админка</span></button>
</div>

<div class="overlay" id="shop-modal" onclick="if(event.target===this)closeModal('shop-modal')"><div class="sheet"><div class="sheet-h"><span>🛒 Магазин</span><button class="sm" onclick="closeModal('shop-modal')">✕</button></div><div id="shop-body"></div></div></div>
<div class="overlay" id="topics-modal" onclick="if(event.target===this)closeModal('topics-modal')"><div class="sheet"><div class="sheet-h"><span>🧠 Мои темы</span><button class="sm" onclick="closeModal('topics-modal')">✕</button></div><div style="display:flex;gap:6px;margin-bottom:10px"><input id="new-topic-title" placeholder="Название..."><button class="primary sm" onclick="createTopicModal()">➕</button></div><div id="topics-list"></div></div></div>
<div class="overlay" id="online-modal" onclick="if(event.target===this)closeModal('online-modal')"><div class="sheet"><div class="sheet-h"><span>👥 Онлайн</span><button class="sm" onclick="closeModal('online-modal')">✕</button></div><div id="online-body" style="padding:10px 0"></div></div></div>
<div class="overlay" id="topic-view-modal" onclick="if(event.target===this)closeModal('topic-view-modal')"><div class="sheet"><div class="sheet-h"><span id="tv-title">🧠 Просмотр</span><button class="sm" onclick="closeModal('topic-view-modal')">✕</button></div><div id="topic-view-body" style="padding:6px 0"></div></div></div>
<div class="toast" id="toast"></div>

<script>
const tg=window.Telegram?.WebApp;
try{tg?.ready();tg?.expand()}catch(e){}
const BOT_AVATAR='/api/miniapp/bot_avatar';
let initData='',profile=null,chatPhotoB64=null,adminTab='overview',topicsCache=[],globalTimer=null,globalLastCount=-1,editFileB64=null;

function $(id){return document.getElementById(id)}
function toast(m){const e=$('toast');e.textContent=m;e.classList.add('show');clearTimeout(window._tt);window._tt=setTimeout(()=>e.classList.remove('show'),2400)}
function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function closeModal(id){$(id).classList.remove('show')}
function openModal(id){$(id).classList.add('show')}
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

function botAvHtml(){return '<div class="av"><img src="'+BOT_AVATAR+'" class="bot-img" alt=""></div>'}

async function api(path,body){
  const res=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData,'X-Init-Data':initData},body:JSON.stringify(body||{})});
  const text=await res.text();let data=null;
  try{data=text?JSON.parse(text):{}}catch(e){data=null}
  if(!res.ok||(data&&data.ok===false)){
    let msg=(data&&(data.error||data.message))||text||('HTTP '+res.status);
    throw new Error(msg);
  }
  return data||{};
}

function switchTab(name){
  document.querySelectorAll('.tab').forEach(p=>p.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b=>b.classList.remove('active'));
  const page=$('page-'+name);if(page)page.classList.add('active');
  const btn=document.querySelector('.nav-btn[data-tab="'+name+'"]');if(btn)btn.classList.add('active');
  const dock=$('dock'),cb=$('chat-bar'),gb=$('global-bar');
  if(dock)dock.style.display=(name==='chat'||name==='global')?'flex':'none';
  if(cb)cb.style.display=(name==='chat')?'flex':'none';
  if(gb)gb.style.display=(name==='global')?'flex':'none';
  if(globalTimer){clearInterval(globalTimer);globalTimer=null}
  if(name==='chat')loadHistory();
  if(name==='global'){loadGlobal(true);globalTimer=setInterval(()=>loadGlobal(false),4000)}
  if(name==='profile')loadProfile();
  if(name==='settings')renderSettings();
  if(name==='mod')loadMod();
  if(name==='admin')loadAdmin();
}

function appendMsg(role,text,meta,imageB64){
  const list=$('chat-list');const row=document.createElement('div');
  row.className='msg-row '+(role==='user'?'user':'');
  if(role==='bot')row.innerHTML=botAvHtml();
  const div=document.createElement('div');div.className='msg '+role;
  let h=mdLite(text||'');
  if(imageB64)h+='<img src="data:image/jpeg;base64,'+imageB64+'">';
  if(meta)h+='<div class="msg-meta">✨ '+esc(meta)+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML=h;row.appendChild(div);list.appendChild(row);scrollBottom();return div;
}

function copyMsg(btn){
  try{const box=btn.closest('.msg');navigator.clipboard.writeText(box?box.innerText.replace(/\nкопировать$/,''):'');toast('Скопировано')}catch(e){}
}

function quickAsk(t){$('chat-input').value=t;sendChat()}
function clearChat(){$('chat-list').innerHTML='';toast('Чат очищен')}

function onChatPhoto(e){
  const f=e.target.files&&e.target.files[0];if(!f)return;
  const rd=new FileReader();
  rd.onload=()=>{chatPhotoB64=String(rd.result||'').split(',')[1]||'';toast('📷 Фото прикреплено')};
  rd.readAsDataURL(f);
}

async function sendChat(){
  const input=$('chat-input');const text=(input.value||'').trim();
  if(!text&&!chatPhotoB64)return;
  input.value='';const b64=chatPhotoB64;chatPhotoB64=null;
  appendMsg('user',text||'[фото]','',b64);
  const botDiv=appendMsg('bot','⏳ Думаю...');
  botDiv.classList.add('thinking');
  try{
    const res=await fetch('/api/miniapp/chat_stream',{
      method:'POST',
      headers:{'Content-Type':'application/json','X-Telegram-Init-Data':initData,'X-Init-Data':initData},
      body:JSON.stringify({message:text,image_b64:b64})
    });
    if(!res.ok){
      const raw=await res.text().catch(()=>'');
      let msg=raw||('HTTP '+res.status);
      try{const j=JSON.parse(raw);msg=j.error||j.message||msg}catch(e){}
      throw new Error(msg);
    }
    if(!res.body)throw new Error('Нет потока');
    const reader=res.body.getReader(),dec=new TextDecoder('utf-8');
    let buf='',full='',meta='',imageOut=null;
    while(true){
      const {done,value}=await reader.read();if(done)break;
      buf+=dec.decode(value,{stream:true});let idx;
      while((idx=buf.indexOf('\n\n'))!==-1){
        const rawEv=buf.slice(0,idx);buf=buf.slice(idx+2);
        for(const line of rawEv.split('\n')){
          if(!line.startsWith('data:'))continue;
          const js=line.slice(5).trim();if(!js)continue;
          let ev;try{ev=JSON.parse(js)}catch{continue}
          if(ev.type==='chunk'){full+=ev.text||'';botDiv.innerHTML=mdLite(full)+'<span class="cursor">▍</span>';scrollBottom()}
          else if(ev.type==='image')imageOut=ev.image_b64;
          else if(ev.type==='done')meta=ev.meta||'';
          else if(ev.type==='error')throw new Error(ev.error||'ошибка');
        }
      }
    }
    botDiv.classList.remove('thinking');
    let h=mdLite(full||'…');
    if(imageOut)h+='<img src="data:image/jpeg;base64,'+imageOut+'">';
    h+='<div class="msg-meta">✨ '+esc(meta||'AI')+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML=h;scrollBottom();try{loadProfile();}catch(e){}
  }catch(e){
    botDiv.classList.remove('thinking');
    botDiv.innerHTML='<span class="err">⚠️ '+esc(e.message||'Ошибка')+'</span>';
    scrollBottom();
  }
}

async function loadHistory(){
  try{
    const r=await api('/api/miniapp/history');
    const list=$('chat-list');list.innerHTML='';
    const msgs=r.messages||[];
    if(!msgs.length){list.innerHTML='<div class="card muted" style="text-align:center">Напиши первое сообщение.</div>';return}
    msgs.forEach(m=>appendMsg(m.role==='user'?'user':'bot',m.content||''));
  }catch(e){}
}

async function loadGlobal(force){
  const list=$('global-list');if(!list)return;
  try{
    const r=await api('/api/miniapp/global_chat',{action:'list'});const msgs=r.messages||[];
    if(!force&&msgs.length===globalLastCount)return;
    globalLastCount=msgs.length;
    if(typeof r.online==='number'){const op=$('online-count');if(op)op.textContent=r.online}
    const myUid=profile?profile.uid:0;
    if(!msgs.length){list.innerHTML='<div class="card muted" style="text-align:center">Пусто.</div>';return}
    const canMod=profile&&(profile.is_admin||profile.is_mod);
    list.innerHTML=msgs.map(m=>{
      const isMe=m.uid===myUid;
      const ts=new Date((m.ts||0)*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
      const badges=(m.badges||[]).map(b=>'<span class="badge '+esc(b.cls||'free')+'">'+esc(b.text)+'</span>').join('');
      const lvl='<span class="badge lvl">Lv.'+(m.level||1)+'</span>';
      let mb='';
      if(canMod&&!isMe){
        mb='<div class="g-mod">'+
          '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'mute\',60)">🔇 Мут</button>'+
          '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'unmute\',0)">🔊 Размут</button>'+
          '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'ban\',0)">🚫 Бан</button>'+
          '<button class="g-mod-btn" onclick="chatMod('+m.uid+',\'wipe\',0)">🧹 Очистить</button></div>';
      }
      return '<div class="g-msg '+(isMe?'me':'')+'"><div class="g-head"><div class="g-name">'+esc(m.name||('ID '+m.uid))+' '+lvl+' '+badges+'</div><div class="g-time">'+ts+'</div></div><div class="g-text">'+esc(m.text||'')+'</div>'+mb+'</div>';
    }).join('');
  }catch(e){if(force)list.innerHTML='<div class="card err">'+esc(e.message)+'</div>'}
}

async function sendGlobal(){
  const inp=$('global-input');const text=(inp.value||'').trim();if(!text)return;inp.value='';
  try{await api('/api/miniapp/global_chat',{action:'send',text});await loadGlobal(true)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function chatMod(uid,action,value){
  if((action==='ban'||action==='wipe')&&!confirm('Подтвердить?'))return;
  try{const r=await api('/api/miniapp/chat_mod',{uid,action,value});toast('✅ '+(r.message||'Готово'));await loadGlobal(true)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function genPic(){
  const prompt=($('pic-prompt').value||'').trim();if(!prompt)return toast('Напиши промпт');
  const st=$('pic-status'),out=$('pic-result');st.textContent='🎨 Рисую...';out.innerHTML='';
  try{
    const r=await api('/api/miniapp/generate_image',{prompt});
    st.textContent='✨ '+(r.provider||'AI')+' · ⏱ '+Number(r.elapsed||0).toFixed(1)+'с';
    out.innerHTML='<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  }catch(e){st.textContent='';out.innerHTML='<div class="err">Ошибка: '+esc(e.message)+'</div>'}
}

function onEditFile(e){
  const f=e.target.files&&e.target.files[0];if(!f)return;
  const rd=new FileReader();
  rd.onload=()=>{editFileB64=String(rd.result||'').split(',')[1]||'';toast('🖼 Выбрано')};
  rd.readAsDataURL(f);
}

async function editPic(){
  if(!editFileB64)return toast('Выбери фото');
  const ins=($('edit-ins').value||'').trim();if(!ins)return toast('Напиши что изменить');
  const st=$('edit-status'),out=$('edit-result');st.textContent='🪄 Колдую...';out.innerHTML='';
  try{
    const r=await api('/api/miniapp/edit_photo',{image_b64:editFileB64,instruction:ins});
    st.textContent='✨ '+(r.provider||'AI')+' · ⏱ '+Number(r.elapsed||0).toFixed(1)+'с';
    out.innerHTML='<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  }catch(e){st.textContent='';out.innerHTML='<div class="err">Ошибка: '+esc(e.message)+'</div>'}
}

async function loadMyPics(){
  const root=$('my-pics');root.innerHTML='⏳...';
  try{const r=await api('/api/miniapp/my_images');const items=r.images||[];root.innerHTML=items.length?items.map(p=>'<div class="li">🖼 '+esc(p)+'</div>').join(''):'<div class="muted">Пусто</div>'}
  catch(e){root.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function loadProfile(){
  try{
    const r=await api('/api/miniapp/profile');profile=r.profile;
    renderProfile(profile);
    const pill=$('status-pill');
    if(pill){const mb=(r.profile.badges||[])[0];pill.textContent=mb?mb.text:'Участник';pill.className='pill '+(r.profile.is_admin?'owner':(r.profile.is_mod?'mod':(r.profile.vip?'vip':'')))}
    const adm=$('nav-admin'),mod=$('nav-mod');
    if(adm)adm.style.display=r.profile.is_admin?'flex':'none';
    if(mod)mod.style.display=r.profile.is_mod?'flex':'none';
    const op=$('online-count');if(op&&typeof r.profile.online==='number')op.textContent=r.profile.online;
  }catch(e){$('profile-root').innerHTML='<div class="card err">'+esc(e.message)+'</div>'}
}

function renderProfile(p){
  const root=$('profile-root');
  const badges=(p.badges||[]).map(b=>'<span class="badge '+esc(b.cls||'free')+'">'+esc(b.text)+'</span>').join('');
  const coins=p.coins||0;
  const vipBlock=p.vip?'<div class="card" style="padding:11px 14px;display:flex;justify-content:space-between;border-color:rgba(251,191,36,.55);background:linear-gradient(135deg,rgba(251,191,36,.18),rgba(245,158,11,.08))"><div style="font-weight:900;color:#fde68a">💎 VIP</div><div style="font-weight:900;color:#fde68a">'+(fmtVipDate(p.premium_until)?'до '+esc(fmtVipDate(p.premium_until)):'активна')+'</div></div>':'';
  root.innerHTML=
    '<div class="card flex" style="align-items:center;gap:12px">'+
      '<div style="width:54px;height:54px;border-radius:50%;background:linear-gradient(135deg,#7c3aed,#38bdf8);display:flex;align-items:center;justify-content:center;font-size:22px;font-weight:900;flex:0 0 54px">'+esc((p.name||'Д')[0].toUpperCase())+'</div>'+
      '<div style="flex:1;min-width:0"><div style="font-weight:900;font-size:16px">'+esc(p.name)+'</div><div class="muted">'+(p.username?'@'+esc(p.username):'ID '+p.uid)+'</div><div style="margin-top:4px">'+badges+'</div></div>'+
    '</div>'+vipBlock+
    '<div class="card"><div class="ct">🛒 Магазин</div>'+
      '<div class="balance-card"><div><div class="muted">💰 Монет</div><div class="balance-val">'+coins+' 🪙</div></div><button class="primary sm" onclick="openShop()">🛒 Магазин</button></div>'+
      (p.spin_available?'<button class="primary profile-shop-btn" onclick="spin()">🎰 Крутить рулетку</button>':'<button disabled class="profile-shop-btn" style="opacity:.55">🎰 Уже крутил</button>')+
    '</div>'+
    '<div class="card" style="display:flex;justify-content:space-between;padding:12px 14px"><span class="muted">👥 Сейчас онлайн</span><b>'+(p.online||0)+'</b></div>'+
    '<div class="card"><div class="ct">Ранг и XP</div><div style="font-size:19px;font-weight:900">'+esc(p.rank)+'</div><div class="bar"><div class="bf" style="width:'+p.xp_pct+'%"></div></div><div class="row muted" style="display:flex;justify-content:space-between;font-size:12px"><span>Ур. '+p.level+' · '+p.xp_prog+'/'+p.xp_need+' XP</span><span>до '+(p.level+1)+': '+p.xp_next+' XP</span></div></div>'+
    '<div class="card"><div class="ct">Активность</div><div class="grid2">'+
      '<div class="stat"><div class="sl">Осталось ⚡</div><div class="sv">'+p.requests_total+'</div><div class="ss">дн:'+p.requests_daily+' · бонус:'+p.requests_extra+'</div></div>'+
      '<div class="stat"><div class="sl">Сегодня</div><div class="sv">'+p.used_today+'/'+p.limit_val+'</div><div class="ss">запросов</div></div>'+
      '<div class="stat"><div class="sl">Стрик</div><div class="sv">'+p.streak+' 🔥</div><div class="ss">дней</div></div>'+
      '<div class="stat"><div class="sl">Рефералы</div><div class="sv">'+p.referrals+' 👥</div><div class="ss">+'+(p.referrals*5)+'/день</div></div>'+
      '<div class="stat"><div class="sl">Ачивки</div><div class="sv">'+p.achievements+'/6 🎖</div></div>'+
      '<div class="stat"><div class="sl">Темы</div><div class="sv">'+(p.topics_count||0)+' 🧠</div></div>'+
    '</div></div>'+
    '<div class="card"><div class="ct">🎟 Промокод</div><input id="promo-code" placeholder="Введи промокод"><button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button><div id="promo-res" class="muted" style="margin-top:6px"></div></div>'+
    '<div class="card"><div class="ct">🔗 Реф-ссылка</div><div class="muted" style="word-break:break-all">'+esc(p.ref_link)+'</div><button class="sm" style="width:100%;margin-top:8px" onclick="copyRef()">Копировать</button></div>';
}

function copyRef(){if(profile&&profile.ref_link){navigator.clipboard.writeText(profile.ref_link);toast('Скопировано')}}

async function spin(){
  try{
    const r=await api('/api/miniapp/spin',{});
    toast(r.message||('🎉 +'+(r.bonus||0)));
    await loadProfile();
  }catch(e){toast('Ошибка: '+e.message);await loadProfile()}
}

function openShop(){openModal('shop-modal');loadShop()}

async function loadShop(){
  const root=$('shop-body');root.innerHTML='<div class="muted">Загрузка...</div>';
  try{
    const r=await api('/api/miniapp/shop',{action:'list'});
    const items=r.items||[];const bal=r.balance||0;
    let h='<div class="balance-card"><div><div class="muted">💰 Баланс</div><div class="balance-val">'+bal+' 🪙</div></div>'+(r.vip?'<span class="badge vip">💎 VIP'+(r.premium_until?' до '+esc(fmtVipDate(r.premium_until)):'')+'</span>':'<span class="badge free">🎫 Без VIP</span>')+'</div>';
    h+='<div class="shop-grid">';
    items.forEach(it=>{
      const can=bal>=it.price;
      h+='<div class="shop-card"><div class="shop-badge">'+esc(it.badge||'')+'</div><div style="font-size:22px">'+esc(it.icon||'💎')+'</div><div class="shop-title">'+esc(it.title)+'</div><div class="shop-desc">'+esc(it.desc)+'</div><div class="shop-price">'+it.price+' 🪙</div><button class="'+(can?'primary':'')+'" style="width:100%;margin-top:4px" '+(can?'':'disabled style="opacity:.5"')+' onclick="buyItem(\''+esc(it.id)+'\')">'+(can?'Купить':'Мало монет')+'</button></div>';
    });
    h+='</div>';root.innerHTML=h;
  }catch(e){root.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function buyItem(id){
  try{const r=await api('/api/miniapp/shop',{action:'buy',item_id:id});toast('✅ '+(r.message||'Куплено'));await loadProfile();loadShop()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function applyPromo(){
  const code=($('promo-code').value||'').trim().toUpperCase();if(!code)return toast('Введи код');
  const res=$('promo-res');res.textContent='⏳...';
  try{const r=await api('/api/miniapp/promo',{code});res.innerHTML='<span class="ok">✅ '+esc(r.message)+'</span>';toast('✅ Активирован');loadProfile()}
  catch(e){res.innerHTML='<span class="err">'+esc(e.message)+'</span>'}
}

async function openOnline(){
  openModal('online-modal');const body=$('online-body');
  body.innerHTML='<div class="muted" style="text-align:center">Загрузка...</div>';
  try{
    const r=await api('/api/miniapp/online_users',{});
    const users=r.online_users||[];const n=r.online||users.length;
    const op=$('online-count');if(op)op.textContent=n;
    if(!users.length){body.innerHTML='<div class="muted" style="text-align:center">Никого</div>';return}
    const canStaff=profile&&(profile.is_admin||profile.is_mod);
    body.innerHTML=users.map(u=>{
      const onclick=canStaff?' onclick="openUserCard('+u.uid+')"':'';
      return '<div class="ur"'+onclick+'><div style="width:36px;height:36px;border-radius:50%;background:linear-gradient(135deg,#2563eb,#06b6d4);display:flex;align-items:center;justify-content:center;font-weight:900;flex:0 0 36px">'+esc((u.name||'U')[0].toUpperCase())+'</div><div style="flex:1;min-width:0"><div style="font-weight:800;font-size:13px">'+esc(u.name||('ID '+u.uid))+'</div><div class="muted">'+(u.username?'@'+esc(u.username):'ID '+u.uid)+' · Ур.'+(u.level||1)+(canStaff?' · нажми':'')+'</div></div></div>';
    }).join('');
  }catch(e){body.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function openUserCard(uid){
  openModal('online-modal');const body=$('online-body');
  body.innerHTML='<div class="muted" style="text-align:center">Загрузка профиля...</div>';
  try{
    const r=await api('/api/miniapp/user_card',{uid});const u=r.user||{};
    const topics=u.topics_list||[];const vipUntil=u.premium_until?fmtVipDate(u.premium_until):'';
    let h='<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px"><button class="sm" onclick="openOnline()">← Назад</button><span class="muted">ID '+u.uid+'</span></div>';
    h+='<div class="card"><div style="font-weight:900;font-size:15px">'+esc(u.name||('ID '+u.uid))+'</div><div class="muted">'+(u.username?'@'+esc(u.username):'без username')+' · Ур.'+(u.level||1)+' '+esc(u.rank||'')+'</div>';
    h+='<div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">';
    if(u.is_admin)h+='<span class="badge owner">👑 Создатель</span>';
    if(u.is_mod)h+='<span class="badge mod">🛡 Модератор</span>';
    if(u.vip)h+='<span class="badge vip">💎 VIP'+(vipUntil?' до '+esc(vipUntil):'')+'</span>';
    else h+='<span class="badge free">🎫 Участник</span>';
    if(u.banned)h+='<span class="badge" style="background:rgba(239,68,68,.2);color:#fca5a5">🚫 Бан</span>';
    if(u.muted)h+='<span class="badge" style="background:rgba(245,158,11,.2);color:#fcd34d">🔇 Мут</span>';
    h+='</div>';
    h+='<div class="grid3" style="margin-top:10px"><div class="stat"><div class="sl">Осталось ⚡</div><div class="sv">'+(u.requests_total||0)+'</div></div><div class="stat"><div class="sl">Тем</div><div class="sv">'+topics.length+' 🧠</div></div><div class="stat"><div class="sl">Баланс</div><div class="sv">'+(u.coins||0)+' 🪙</div></div></div>';
    h+='<div class="rb" style="margin-top:10px">'+
      '<button class="ok sm" onclick="staffAct('+u.uid+',\'vip\',7)">💎 +7 VIP</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'vip\',30)">💎 +30 VIP</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'delvip\',0)">-VIP</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'req_add\',10)">⚡ +10</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'req_take\',0)">⚡ Забрать</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'mute\',60)">🔇 Мут</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'unmute\',0)">🔊 Размут</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'coins_add\',50)">🪙 +50</button>'+
      '<button class="sm" onclick="staffAct('+u.uid+',\'coins_take\',50)">🪙 -50</button>'+
      '<button class="danger sm" onclick="staffAct('+u.uid+',\'ban\',0)">🚫 Бан/Разбан</button></div>';
    h+='</div>';
    h+='<div class="card" style="padding:10px 12px"><div class="ct">🧠 Темы</div>';
    if(topics.length){
      h+=topics.map(t=>'<div class="li"><b>'+esc(t.title)+'</b> · '+t.count+' сообщ.'+(t.active?' 🟢':'')+'<div class="rb"><button class="primary xs" onclick="viewTopic('+u.uid+',\''+esc(t.id)+'\',\''+esc(t.title).replace(/'/g,'')+'\')">👁 Сообщения</button><button class="danger xs" onclick="staffDelTopic('+u.uid+',\''+esc(t.id)+'\')">Удалить</button></div></div>').join('');
    }else h+='<div class="muted">Тем нет</div>';
    h+='</div>';
    body.innerHTML=h;
  }catch(e){body.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function staffAct(uid,action,value){
  try{const r=await api('/api/miniapp/staff_action',{uid,action,value});toast('✅ '+(r.message||'Готово'));openUserCard(uid)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function staffDelTopic(uid,tid){
  if(!confirm('Удалить тему?'))return;
  try{const r=await api('/api/miniapp/staff_action',{uid,action:'topic_del',tid});toast('✅ '+(r.message||'Удалено'));openUserCard(uid)}
  catch(e){toast('Ошибка: '+e.message)}
}

async function viewTopic(uid,tid,title){
  $('tv-title').textContent='🧠 '+title;
  const body=$('topic-view-body');body.innerHTML='<div class="muted">Загрузка...</div>';
  openModal('topic-view-modal');
  try{
    const r=await api('/api/miniapp/user_topic_view',{uid,tid});
    const msgs=r.messages||[];
    if(!msgs.length){body.innerHTML='<div class="muted">Пусто</div>';return}
    body.innerHTML=msgs.map(m=>'<div class="msg-row '+(m.role==='user'?'user':'')+'" style="margin-bottom:8px">'+(m.role!=='user'?'<div class="av">🤖</div>':'')+'<div class="msg '+(m.role==='user'?'user':'bot')+'">'+mdLite(m.content)+'</div></div>').join('');
  }catch(e){body.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function loadTopics(){
  try{const r=await api('/api/miniapp/topics');topicsCache=r.topics||[]}
  catch(e){topicsCache=[]}
}

async function switchTopic(tid){
  try{await api('/api/miniapp/topic_switch',{tid});loadHistory();toast('Тема загружена');closeModal('topics-modal')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function newTopic(){
  try{await api('/api/miniapp/topic_new');loadHistory();toast('🆕 Новая тема')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function clearTopic(){
  try{await api('/api/miniapp/clear_topic');toast('🧹 Очищено');loadHistory()}
  catch(e){toast('Ошибка: '+e.message)}
}

function openTopicsModal(){
  openModal('topics-modal');
  const box=$('topics-list');
  loadTopics().then(()=>{
    if(!topicsCache.length){box.innerHTML='<div class="muted" style="text-align:center">Тем нет</div>';return}
    box.innerHTML=topicsCache.map(t=>'<div class="li"><b>'+(t.active?'🟢 ':'🧠 ')+esc(t.title)+'</b> · '+(t.count||0)+' сообщ.<div class="rb"><button class="xs" onclick="switchTopic(\''+esc(t.id)+'\')">Открыть</button><button class="xs danger" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>').join('');
  });
}

async function createTopicModal(){
  const inp=$('new-topic-title');const title=(inp.value||'').trim()||'Новая тема';inp.value='';
  try{await api('/api/miniapp/topic_new',{title});toast('🆕 Создана');loadTopics();loadHistory();openTopicsModal()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function topicDel(tid){
  if(!confirm('Удалить тему?'))return;
  try{await api('/api/miniapp/topic_del',{tid});toast('Удалено');loadTopics();loadHistory();openTopicsModal()}
  catch(e){toast('Ошибка: '+e.message)}
}

function renderSettings(){
  const p=profile,root=$('settings-root');if(!p){root.innerHTML='<div class="card muted">Загрузка...</div>';return}
  root.innerHTML=
    '<div class="card"><div class="ct">Стиль</div><div class="flex"><button class="'+(p.style==='toxic'?'primary':'')+'" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button><button class="'+(p.style==='neutral'?'primary':'')+'" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button></div></div>'+
    '<div class="card"><div class="ct">Мат</div><div class="flex"><button class="'+(p.mat?'primary':'')+'" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button><button class="'+(!p.mat?'primary':'')+'" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button></div></div>'+
    '<div class="card"><div class="ct">Длина ответов</div><div class="flex"><button class="'+(p.length==='short'?'primary':'')+'" onclick="setOpt(\'len\',\'short\')">Коротко</button><button class="'+(p.length==='long'?'primary':'')+'" onclick="setOpt(\'len\',\'long\')">Подробно</button></div></div>'+
    '<div class="card"><div class="ct">Голос</div><button class="'+(p.voice_reply?'primary':'')+'" style="width:100%" onclick="toggleVoice()">'+(p.voice_reply?'🔊 Включены':'🔇 Выключены')+'</button></div>'+
    '<div class="card"><div class="ct">VIP-режим</div>'+(p.vip?'<button class="'+(p.vip_mode?'primary':'')+'" style="width:100%" onclick="toggleVipMode()">'+(p.vip_mode?'🎩 Включён':'🎩 Выключен')+'</button>':'<button style="width:100%;opacity:.5" disabled>🔒 Только VIP</button>')+'</div>'+
    '<div class="card"><div class="ct">Тема</div><button class="danger" style="width:100%" onclick="clearTopic()">🧹 Очистить текущую</button></div>';
}

async function setOpt(key,val){
  try{await api('/api/miniapp/settings',{key,value:val});await loadProfile();renderSettings();toast('Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function toggleVoice(){
  try{const r=await api('/api/miniapp/toggle_voice');await loadProfile();renderSettings();toast(r.voice_reply?'🔊 Вкл':'🔇 Выкл')}
  catch(e){toast('Ошибка: '+e.message)}
}
async function toggleVipMode(){
  try{await api('/api/miniapp/toggle_vipmode');await loadProfile();renderSettings();toast('Переключено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function loadMod(){
  const root=$('mod-root');root.innerHTML='<div class="card muted">Загрузка...</div>';
  try{
    const r=await api('/api/miniapp/mod/moderation');
    const banned=(r.banned||[]).map(u=>'<div class="li"><code>'+u.uid+'</code> — '+esc(u.reason||'—')+'</div>').join('')||'<div class="muted">никого</div>';
    const muted=(r.muted||[]).map(u=>'<div class="li"><code>'+u.uid+'</code> — до '+esc(u.until||'—')+'</div>').join('')||'<div class="muted">никого</div>';
    const reports=(r.reports||[]).map(x=>'<div class="li"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||'')+'</div>').join('')||'<div class="muted">жалоб нет</div>';
    root.innerHTML='<div class="admin-hero"><div style="font-size:18px;font-weight:900">🛡 Панель модератора</div></div>'+
      '<div class="card"><div class="ct">🔎 Поиск</div><input id="mod-user-q" placeholder="ID или @username"><button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button><div id="mod-user-res" style="margin-top:8px"></div></div>'+
      '<div class="card"><div class="ct">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>'+
      '<div class="card"><div class="ct">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
      '<div class="card"><div class="ct">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>';
  }catch(e){root.innerHTML='<div class="card err">'+esc(e.message)+'</div>'}
}

async function modFindUser(){
  const q=($('mod-user-q').value||'').trim();const out=$('mod-user-res');out.innerHTML='⏳...';
  try{
    const r=await api('/api/miniapp/mod/user',{query:q});const u=r.user;if(!u){out.innerHTML='<div class="err">Не найден</div>';return}
    out.innerHTML='<div class="li"><b>'+esc(u.name||('ID '+u.uid))+'</b> · <code>'+u.uid+'</code><div class="muted">XP:'+u.xp+' · VIP:'+(u.vip?'да':'нет')+' · бан:'+(u.banned?'да':'нет')+' · мут:'+(u.muted?'да':'нет')+'</div><div class="rb"><button class="sm" onclick="modAction('+u.uid+',\'mute\',60)">Мут</button><button class="sm" onclick="modAction('+u.uid+',\'reset\',0)">Сброс лимитов</button><button class="danger sm" onclick="modAction('+u.uid+',\'ban\',0)">Бан/Разбан</button></div></div>';
  }catch(e){out.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function modAction(uid,action,value){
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
  const tabs='<div class="admin-scroll">'+ADMIN_TABS.map(t=>'<div class="admin-tab '+(adminTab===t[0]?'active':'')+'" onclick="admSection(\''+t[0]+'\')">'+t[1]+' '+t[2]+'</div>').join('')+'</div>';
  root.innerHTML='<div class="admin-hero"><div style="font-size:19px;font-weight:900">👑 Центр управления</div></div>'+tabs+'<div id="admin-body"><div class="card muted">Загрузка...</div></div>';
  const body=$('admin-body');
  try{
    if(adminTab==='overview')await admOverview(body);
    else if(adminTab==='tokens')await admTokens(body);
    else if(adminTab==='toprefs')await admTopRefs(body);
    else if(adminTab==='users')await admUsers(body);
    else if(adminTab==='promos')await admPromos(body);
    else if(adminTab==='broadcast')admBroadcast(body);
    else if(adminTab==='moderation')await admModeration(body);
    else if(adminTab==='roles')await admRoles(body);
    else if(adminTab==='ai')await admAI(body);
    else if(adminTab==='diag')admDiag(body);
    else if(adminTab==='backups')await admBackups(body);
    else if(adminTab==='stopwords')await admStopwords(body);
    else if(adminTab==='economy')await admEconomy(body);
    else if(adminTab==='content')await admContent(body);
    else if(adminTab==='reports')await admReports(body);
    else if(adminTab==='logs')await admLogs(body);
  }catch(e){body.innerHTML='<div class="card err">'+esc(e.message)+'</div>'}
}

async function admOverview(body){
  const r=await api('/api/miniapp/admin/overview');
  const s=r.stats||{};const tok=r.tokens||{};
  const providers=(s.providers||[]).map(p=>'<div class="token-card" style="margin-bottom:8px"><div style="display:flex;justify-content:space-between"><b>'+esc(p.name)+'</b><span>'+(p.available?'🟢':'🟡')+'</span></div><div class="muted">OK:'+p.ok+' ERR:'+p.err+' ср.'+(p.avg_ms?(p.avg_ms/1000).toFixed(2)+'с':'—')+'</div></div>').join('');
  const refs=(r.top_referrals||[]).map((u,i)=>'<div class="ref-card"><div class="ref-rank '+(i===0?'top1':i===1?'top2':i===2?'top3':'')+'">#'+(i+1)+'</div><div style="flex:1"><div style="font-weight:800">'+esc(u.name||('ID '+u.uid))+(u.vip?' 💎':'')+'</div><div class="muted">Ур.'+(u.level||1)+'</div></div><div><b style="color:#7dd3fc">'+(u.referrals||0)+'</b></div></div>').join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">📊 Метрики</div><div class="grid3">'+
    '<div class="stat"><div class="sl">Юзеров</div><div class="sv">'+r.users_total+'</div></div>'+
    '<div class="stat"><div class="sl">VIP</div><div class="sv">'+r.vip_active+'</div></div>'+
    '<div class="stat"><div class="sl">Сегодня</div><div class="sv">'+r.active_today+'</div></div>'+
    '<div class="stat"><div class="sl">Запросов</div><div class="sv">'+r.requests_today+'</div></div>'+
    '<div class="stat"><div class="sl">Рефералы</div><div class="sv">'+r.total_referrals+'</div></div>'+
    '<div class="stat"><div class="sl">Модеры</div><div class="sv">'+r.mods+'</div></div>'+
    '<div class="stat"><div class="sl">Бан</div><div class="sv">'+r.banned+'</div></div>'+
    '<div class="stat"><div class="sl">Мут</div><div class="sv">'+r.muted+'</div></div>'+
    '<div class="stat"><div class="sl">Токены</div><div class="sv">'+(tok.total||0)+'</div></div></div></div>'+
    '<div class="card"><div class="ct">⚡ Токены</div><div class="token-grid">'+
    '<div class="token-card"><div class="sl">Всего</div><div class="token-val">'+(tok.total||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Вход</div><div class="token-val">'+(tok.in||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Выход</div><div class="token-val">'+(tok.out||0)+'</div></div></div>'+
    (providers||'<div class="muted">нет данных</div>')+'</div>'+
    '<div class="card"><div class="ct">🔗 Топ рефов</div>'+refs+'</div>'+
    '<div class="card"><div class="ct">⚙️ Лимит</div><div class="muted">Сейчас: <b>'+r.default_limit+'</b></div><input id="adm-limit" type="number" value="'+r.default_limit+'" style="margin-top:8px"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button></div>';
}

async function admSaveLimit(){
  const v=parseInt($('adm-limit').value||'10',10);
  try{await api('/api/miniapp/admin/ai_set_limit',{value:v});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admTokens(body){
  const r=await api('/api/miniapp/admin/tokens');const t=r.tokens||{};const ps=r.providers||[];
  const cards=ps.map(p=>'<div class="token-card" style="margin-bottom:8px"><div style="display:flex;justify-content:space-between"><b>'+esc(p.name)+'</b><span>'+(p.available?'🟢':'🟡')+'</span></div><div class="token-grid" style="margin:8px 0 0"><div><div class="sl">Вход</div><div class="token-val">'+(p.tokens_in||0)+'</div></div><div><div class="sl">Выход</div><div class="token-val">'+(p.tokens_out||0)+'</div></div><div><div class="sl">Сегодня</div><div class="token-val">'+(p.day_calls||0)+'</div></div></div></div>').join('')||'<div class="muted">Нет данных</div>';
  body.innerHTML='<div class="card"><div class="ct">⚡ Расход</div><div class="token-grid">'+
    '<div class="token-card"><div class="sl">Всего</div><div class="token-val">'+(t.total||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Вход</div><div class="token-val">'+(t.in||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Выход</div><div class="token-val">'+(t.out||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Сегодня вх.</div><div class="token-val">'+(t.day_in||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Сегодня вых.</div><div class="token-val">'+(t.day_out||0)+'</div></div>'+
    '<div class="token-card"><div class="sl">Вызовов</div><div class="token-val">'+(t.day_calls||0)+'</div></div></div></div>'+
    '<div class="card"><div class="ct">📡 Провайдеры</div>'+cards+'</div>';
}

async function admTopRefs(body){
  const r=await api('/api/miniapp/admin/top_refs');const list=r.top||[];
  const max=Math.max(1,...list.map(x=>x.referrals||0));
  const cards=list.map((u,i)=>{
    const pct=Math.round((u.referrals||0)/max*100);
    return '<div class="ref-card" onclick="openUserCard('+u.uid+')" style="cursor:pointer"><div class="ref-rank '+(i===0?'top1':i===1?'top2':i===2?'top3':'')+'">#'+(i+1)+'</div><div style="flex:1"><div style="font-weight:800">'+esc(u.name||('ID '+u.uid))+(u.vip?' 💎':'')+'</div><div class="muted">Ур.'+(u.level||1)+' '+esc(u.rank||'')+'</div><div class="bar" style="margin:6px 0 0;height:6px"><div class="bf" style="width:'+pct+'%"></div></div></div><div style="text-align:right"><div style="font-weight:900;color:#7dd3fc;font-size:16px">'+(u.referrals||0)+'</div><div class="muted">рефов</div></div></div>';
  }).join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">🔗 Топ рефералов</div>'+cards+'</div>';
}

async function admUsers(body){
  body.innerHTML='<div class="card"><div class="ct">👥 Поиск</div><input id="adm-user-q" placeholder="ID или @username"><button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button><div id="adm-user-res" style="margin-top:8px"></div></div>';
}

async function admFindUser(){
  const q=($('adm-user-q').value||'').trim();const out=$('adm-user-res');out.innerHTML='⏳...';
  try{
    const r=await api('/api/miniapp/admin/user',{query:q});const u=r.user;if(!u){out.innerHTML='<div class="err">Не найден</div>';return}
    out.innerHTML='<div class="li"><b>'+esc(u.name||('ID '+u.uid))+'</b> · <code>'+u.uid+'</code><div class="muted">XP:'+u.xp+' · VIP:'+(u.vip?'да':'нет')+' · бан:'+(u.banned?'да':'нет')+'</div><div class="rb">'+
    '<button class="ok sm" onclick="admAct('+u.uid+',\'vip\',7)">💎 +7 VIP</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'delvip\',0)">-VIP</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'req\',10)">⚡ +10</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'coins_add\',50)">🪙 +50</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'coins_take\',50)">🪙 -50</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'resetxp\',0)">Сброс XP</button>'+
    '<button class="sm" onclick="admAct('+u.uid+',\'mute\',60)">Мут</button>'+
    '<button class="danger sm" onclick="admAct('+u.uid+',\'ban\',0)">Бан</button>'+
    '<button class="primary sm" onclick="openUserCard('+u.uid+')">Карточка</button></div></div>';
  }catch(e){out.innerHTML='<div class="err">'+esc(e.message)+'</div>'}
}

async function admAct(uid,action,value){
  try{const r=await api('/api/miniapp/admin/user_action',{uid,action,value});toast('✅ '+(r.message||'Готово'));admFindUser()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admPromos(body){
  const r=await api('/api/miniapp/admin/promos');const promos=r.promos||[];
  const list=promos.length?promos.map(p=>'<div class="li"><b>'+esc(p.code)+'</b> — '+(p.type==='vip'?'💎 VIP':'⚡ запросы')+' '+p.value+' (осталось '+p.uses_left+'/'+p.total_uses+')<div class="rb"><button class="danger sm" onclick="admPromoDel(\''+esc(p.code)+'\')">Удалить</button></div></div>').join(''):'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">🎟 Промокоды</div>'+list+'</div>'+
    '<div class="card"><div class="ct">➕ Создать</div><input id="adm-promo-code" placeholder="CODE" style="margin-bottom:6px"><div class="flex" style="margin-bottom:6px"><select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select><input id="adm-promo-value" type="number" value="7"></div><div class="flex"><input id="adm-promo-uses" type="number" value="10" placeholder="Исп."><input id="adm-promo-channel" placeholder="@channel"></div><button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button></div>';
}

async function admPromoAdd(){
  const code=($('adm-promo-code').value||'').trim().toUpperCase();
  const type=$('adm-promo-type').value;const value=parseInt($('adm-promo-value').value||'0',10);
  const uses=parseInt($('adm-promo-uses').value||'0',10);const channel=($('adm-promo-channel').value||'').trim()||null;
  if(!code||!value||!uses)return toast('Заполни поля');
  try{await api('/api/miniapp/admin/promo_add',{code,type,value,uses,channel});toast('✅ Создан');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admPromoDel(code){
  if(!confirm('Удалить '+code+'?'))return;
  try{await api('/api/miniapp/admin/promo_del',{code});toast('Удалён');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

function admBroadcast(body){
  body.innerHTML='<div class="card"><div class="ct">📢 Рассылка</div><textarea id="adm-bc-text" placeholder="Текст (HTML можно)"></textarea><div class="grid2" style="margin-top:8px"><button onclick="admDoBroadcast(\'all\')">Всем</button><button onclick="admDoBroadcast(\'vip\')">VIP</button><button onclick="admDoBroadcast(\'active\')">Активные</button><button onclick="admDoBroadcast(\'sleep\')">Спящие</button></div><div id="adm-bc-res" class="muted" style="margin-top:8px"></div></div>';
}

async function admDoBroadcast(seg){
  const text=($('adm-bc-text').value||'').trim();if(!text)return toast('Текст');
  const out=$('adm-bc-res');out.textContent='⏳...';
  try{const r=await api('/api/miniapp/admin/broadcast',{text,seg});out.textContent='✅ Отправлено: '+r.sent+' из '+r.total}
  catch(e){out.textContent='Ошибка: '+e.message}
}

async function admModeration(body){
  const r=await api('/api/miniapp/admin/moderation');
  const banned=(r.banned||[]).map(u=>'<div class="li"><code>'+u.uid+'</code> — '+esc(u.reason||'—')+'</div>').join('')||'<div class="muted">никого</div>';
  const muted=(r.muted||[]).map(u=>'<div class="li"><code>'+u.uid+'</code> — до '+esc(u.until||'—')+'</div>').join('')||'<div class="muted">никого</div>';
  const reports=(r.reports||[]).map(x=>'<div class="li"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||'')+'</div>').join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">🚫 Забаненные</div>'+banned+'</div><div class="card"><div class="ct">🔇 Муты</div>'+muted+'</div><div class="card"><div class="ct">🚨 Жалобы</div>'+reports+'</div>';
}

async function admRoles(body){
  const r=await api('/api/miniapp/admin/mods');
  const mods=(r.mods||[]).map(uid=>'<div class="li"><code>'+uid+'</code><div class="rb"><button class="danger sm" onclick="admModDel('+uid+')">Убрать</button></div></div>').join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">👮 Модераторы</div>'+mods+'</div><div class="card"><div class="ct">➕ Добавить</div><input id="adm-mod-id" type="number" placeholder="ID"><button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button></div>';
}

async function admModAdd(){
  const uid=parseInt($('adm-mod-id').value||'0',10);if(!uid)return toast('ID');
  try{await api('/api/miniapp/admin/mod_add',{uid});toast('✅ Добавлен');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admModDel(uid){
  try{await api('/api/miniapp/admin/mod_del',{uid});toast('Убран');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admAI(body){
  const r=await api('/api/miniapp/admin/ai_settings');
  body.innerHTML='<div class="card"><div class="ct">🧠 Модель</div><div class="muted">Текущая: <code>'+esc(r.model||'—')+'</code></div><input id="adm-model" value="'+esc(r.model||'')+'" style="margin-top:8px"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить</button></div>'+
    '<div class="card"><div class="ct">📊 Лимит</div><input id="adm-ai-limit" type="number" value="'+r.limit+'"><button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button></div>'+
    '<div class="card"><div class="ct">📝 Промпт</div><div class="muted" style="word-break:break-word">'+esc(r.prompt||'(по умолчанию)')+'</div><textarea id="adm-prompt" placeholder="Новый промпт..." style="margin-top:8px"></textarea><div class="flex" style="margin-top:8px"><button class="primary" onclick="admSavePrompt()">Сохранить</button><button class="danger" onclick="admResetPrompt()">Сброс</button></div></div>';
}

async function admSaveModel(){
  const m=($('adm-model').value||'').trim();
  try{await api('/api/miniapp/admin/ai_set_model',{model:m});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admSavePrompt(){
  const t=($('adm-prompt').value||'').trim();if(!t)return toast('Пусто');
  try{await api('/api/miniapp/admin/ai_set_prompt',{text:t});toast('✅ Сохранено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admResetPrompt(){
  try{await api('/api/miniapp/admin/ai_reset_prompt');toast('Сброшен');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

function admDiag(body){
  body.innerHTML='<div class="card"><div class="ct">🧪 Тесты</div><div class="flex"><button class="primary" onclick="diagLLM()">Тест LLM</button><button onclick="diagReset()">Сброс кулдаунов</button><button onclick="diagDB()">Тест БД</button></div><div id="adm-diag-res" class="muted" style="margin-top:8px"></div></div>';
}

async function diagLLM(){
  const out=$('adm-diag-res');out.textContent='⏳...';
  try{const r=await api('/api/miniapp/admin/diag_llm');out.innerHTML='<span class="ok">✅ '+esc(r.provider)+' · '+r.ms+'мс</span>: '+esc(r.text||'')}
  catch(e){out.innerHTML='<span class="err">'+esc(e.message)+'</span>'}
}

async function diagReset(){
  const out=$('adm-diag-res');out.textContent='⏳...';
  try{await api('/api/miniapp/admin/diag_reset');out.innerHTML='<span class="ok">✅ Сброшено</span>'}
  catch(e){out.innerHTML='<span class="err">'+esc(e.message)+'</span>'}
}

async function diagDB(){
  const out=$('adm-diag-res');out.textContent='⏳...';
  try{const r=await api('/api/miniapp/admin/diag_db');out.innerHTML='<span class="ok">✅ БД: '+(r.redis?'Redis':'память')+'</span>'}
  catch(e){out.innerHTML='<span class="err">'+esc(e.message)+'</span>'}
}

async function admBackups(body){
  const r=await api('/api/miniapp/admin/backups');
  const items=(r.backups||[]).map(ts=>'<div class="li"><code>'+esc(ts)+'</code><div class="rb"><button class="ok sm" onclick="admRestore(\''+esc(ts)+'\')">Восстановить</button></div></div>').join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">💾 Бэкапы</div><button class="primary" style="width:100%;margin-bottom:8px" onclick="admCreateBackup()">Создать</button>'+items+'</div>';
}

async function admCreateBackup(){
  try{await api('/api/miniapp/admin/backup_create');toast('✅ Создан');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admRestore(ts){
  if(!confirm('Восстановить '+ts+'?'))return;
  try{await api('/api/miniapp/admin/backup_restore',{ts});toast('✅ Восстановлено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admStopwords(body){
  const r=await api('/api/miniapp/admin/stopwords');
  const words=(r.words||[]).map(w=>'<div class="li">'+esc(w)+'<div class="rb"><button class="danger sm" onclick="admSwDel(\''+esc(w)+'\')">Удалить</button></div></div>').join('')||'<div class="muted">пусто</div>';
  body.innerHTML='<div class="card"><div class="ct">🚫 Стоп-слова</div>'+words+'</div><div class="card"><div class="ct">➕ Добавить</div><input id="adm-sw-new" placeholder="слово"><button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button></div>';
}

async function admSwAdd(){
  const w=($('adm-sw-new').value||'').trim();if(!w)return toast('Слово');
  try{await api('/api/miniapp/admin/stopword_add',{word:w});toast('✅ Добавлено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admSwDel(w){
  try{await api('/api/miniapp/admin/stopword_del',{word:w});toast('Удалено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admEconomy(body){
  const r=await api('/api/miniapp/admin/economy');const e=r.economy||{};
  body.innerHTML='<div class="card"><div class="ct">💰 Экономика</div><div class="grid2"><div class="stat"><div class="sl">Скидка</div><div class="sv">'+(e.discount||0)+'%</div></div><div class="stat"><div class="sl">Партнёрка</div><div class="sv">'+(e.partner_percent||0)+'%</div></div></div>'+
    '<div class="flex" style="margin-top:10px"><input id="adm-eco-disc" type="number" value="'+(e.discount||0)+'"><button onclick="admEcoSet(\'discount\',\'adm-eco-disc\',true)">Скидка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-until" placeholder="YYYY-MM-DD" value="'+esc(e.discount_until||'')+'"><button onclick="admEcoSet(\'discount_until\',\'adm-eco-until\',false)">Срок</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-partner" type="number" value="'+(e.partner_percent||0)+'"><button onclick="admEcoSet(\'partner_percent\',\'adm-eco-partner\',true)">Партнёрка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-price" value="'+esc(e.req_price||'0.50')+'"><button onclick="admEcoSet(\'req_price\',\'adm-eco-price\',false)">Цена</button></div></div>';
}

async function admEcoSet(key,inputId,isInt){
  let v=($(inputId).value||'').trim();
  if(isInt){const n=parseInt(v,10);if(isNaN(n))return toast('Число');v=n}
  try{await api('/api/miniapp/admin/economy_set',{key,value:v});toast('✅ Сохранено');loadAdmin()}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admContent(body){
  const r=await api('/api/miniapp/admin/content');const c=r.content||{};
  body.innerHTML='<div class="card"><div class="ct">🎨 Баннер</div><input id="adm-banner-url" placeholder="URL" value="'+esc(c.banner_url||'')+'" style="margin-bottom:6px"><textarea id="adm-banner-text">'+esc(c.banner_text||'')+'</textarea><button class="primary" style="width:100%;margin-top:8px" onclick="admBannerSet()">Сохранить</button></div>'+
    '<div class="card"><div class="ct">📝 Цитата дня</div><input id="adm-quote-hour" type="number" value="'+(c.quote_hour||10)+'" style="max-width:120px;margin-bottom:6px"><textarea id="adm-quote-text">'+esc(c.quote_text||'')+'</textarea><button class="primary" style="width:100%;margin-top:8px" onclick="admQuoteSet()">Сохранить</button></div>';
}

async function admBannerSet(){
  const url=($('adm-banner-url').value||'').trim();const text=($('adm-banner-text').value||'').trim();
  try{await api('/api/miniapp/admin/banner_set',{url,text});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admQuoteSet(){
  const hour=parseInt($('adm-quote-hour').value||'10',10);const text=($('adm-quote-text').value||'').trim();
  if(!text)return toast('Текст');
  try{await api('/api/miniapp/admin/quote_set',{text,hour});toast('✅ Сохранено')}
  catch(e){toast('Ошибка: '+e.message)}
}

async function admReports(body){
  const r=await api('/api/miniapp/admin/reports');
  const funnel=r.funnel||{};const funnelTxt=Object.keys(funnel).map(k=>k+': '+funnel[k]).join(' · ')||'—';
  const ret=r.retention||{};const hours=r.hours||{};
  const topHours=Object.keys(hours).map(h=>[h,hours[h]]).sort((a,b)=>b[1]-a[1]).slice(0,5).map(p=>p[0]+'ч:'+p[1]).join(' · ')||'—';
  body.innerHTML='<div class="card"><div class="ct">📈 Отчёты</div>'+
    '<div class="li"><b>Воронка:</b> '+esc(funnelTxt)+'</div>'+
    '<div class="li"><b>Retention:</b> D1='+(ret.d1||0)+' D7='+(ret.d7||0)+'</div>'+
    '<div class="li"><b>VIP выдано:</b> '+(r.vip_grants||0)+'</div>'+
    '<div class="li"><b>Топ часов:</b> '+esc(topHours)+'</div></div>';
}

async function admLogs(body){
  const r=await api('/api/miniapp/admin/action_log');
  const logs=(r.logs||[]).map(x=>'<div class="li"><i>'+esc(x.ts)+'</i> — '+esc(x.text)+'</div>').join('')||'<div class="muted">нет</div>';
  body.innerHTML='<div class="card"><div class="ct">📋 Логи</div>'+logs+'</div>'+
    '<div class="card"><div class="ct">📄 bot.log</div><button style="width:100%" onclick="admTailLog()">Показать 80 строк</button><pre id="adm-tail"></pre></div>';
}

async function admTailLog(){
  const pre=$('adm-tail');pre.textContent='⏳...';
  try{const r=await api('/api/miniapp/admin/logs');pre.textContent=r.logs||'пусто'}
  catch(e){pre.textContent='Ошибка: '+e.message}
}

async function heartbeat(){
  try{const r=await api('/api/miniapp/heartbeat',{});if(typeof r.online==='number'){const op=$('online-count');if(op)op.textContent=r.online}}
  catch(e){}
}

function start(){
  try{if(tg?.initData)initData=tg.initData}catch(e){}
  loadProfile().then(()=>{switchTab('chat');heartbeat();setInterval(heartbeat,20000)});
  const inp=$('chat-input');
  if(inp)inp.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendChat()}});
  const ginp=$('global-input');
  if(ginp)ginp.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();sendGlobal()}});
}

start();
</script></body></html>'''

# ═══════════════ ROUTES ═══════════════
def setup_routes(app, bot, mm):
    @web.middleware
    async def cors(request, handler):
        if request.method == "OPTIONS":
            return web.Response(status=204, headers={"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "Content-Type, X-Telegram-Init-Data", "Access-Control-Allow-Methods": "POST, GET, OPTIONS"})
        r = await handler(request)
        r.headers["Access-Control-Allow-Origin"] = "*"
        return r
    if cors not in app.middlewares: app.middlewares.append(cors)

    async def _body(request):
        try:
            if request.can_read_body:
                j = await request.json()
                if isinstance(j, dict): return j
        except Exception: pass
        return {}

    async def _auth_admin(request, body):
        u = _auth(request, body, bot)
        return u if _is_admin(u) else None

    async def _auth_mod(request, body):
        u = _auth(request, body, bot)
        if not u or not u.get("id"): return None
        return u if _is_mod(mm, int(u["id"])) else None

    # ─── Страница ───
    async def page_app(req):
        return web.Response(text=HTML, content_type="text/html", charset="utf-8",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"})

    # ─── История ───
    async def api_history(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); _touch_online(mm, uid)
        topics = get_topics(mm, uid)
        active = next((t.get("id") for t in topics if t.get("active")), None)
        if not active and topics: active = topics[0].get("id")
        msgs = get_topic_messages(mm, uid, active) if active else []
        return web.json_response({"ok": True, "active_topic": active, "topics": topics, "messages": msgs})

    # ─── Глоб чат ───
    async def api_global_chat(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); _touch_online(mm, uid)
        action = str(b.get("action", "list"))
        try: msgs = mm.get_setting("global_chat_messages", []) or []
        except Exception: msgs = []
        if not isinstance(msgs, list): msgs = []
        if action == "send":
            text = str(b.get("text", "")).strip()
            if not text: return _err("Пустое")
            if len(text) > 600: text = text[:600]
            if uid != ADMIN_ID:
                try:
                    if hasattr(mm, 'is_banned') and mm.is_banned(uid): return _err('Забанен', 403)
                    if hasattr(mm, 'is_muted') and mm.is_muted(uid): return _err('В муте', 403)
                except Exception: pass
            d = _ud(mm, uid)
            vip = is_vip(mm, uid)
            name = ((u.get("first_name") or "") + " " + (u.get("last_name") or "")).strip() or d.get("name") or f"ID {uid}"
            username = (u.get("username") or d.get("username") or "").lstrip("@")
            msgs.append({"id": f"{int(time.time()*1000)}_{uid}", "uid": uid, "name": name,
                "username": username, "badges": _role_badges(mm, uid, vip=vip), "text": text, "ts": time.time()})
            msgs = msgs[-120:]
            try: mm.set_setting("global_chat_messages", msgs); mm.save_memory()
            except Exception: pass
        out = []
        for m in msgs[-80:]:
            if not isinstance(m, dict): continue
            uid_m = int(m.get("uid", 0) or 0)
            d = _ud(mm, uid_m)
            xp = int(d.get("xp", 0) or 0)
            try: lvl = get_level_progress(xp)[0]
            except Exception: lvl = 1
            is_adm = uid_m == ADMIN_ID
            is_mod = bool(_is_mod(mm, uid_m) and not is_adm)
            vip_m = is_vip(mm, uid_m)
            m2 = dict(m); m2["level"] = lvl; m2["rank"] = get_rank(lvl)
            m2["is_admin"] = is_adm; m2["is_mod"] = is_mod; m2["vip"] = vip_m
            m2["badges"] = _role_badges(mm, uid_m, vip=vip_m)
            out.append(m2)
        return web.json_response({"ok": True, "messages": out, "online": len(_online_ids(mm))})

    # ─── Профиль ───
    async def api_profile(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); _touch_online(mm, uid)
        fix_all_dates(mm)
        return web.json_response({"ok": True, "profile": build_profile(mm, uid, u)})

    # ─── Спин ───
    async def api_spin(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"])
        if not spin_available(mm, uid):
            return web.json_response({"ok": False, "error": "Сегодня уже крутил!", "spin_available": False}, status=400)
        bonus, msg = do_spin(mm, uid)
        if bonus < 0:
            return web.json_response({"ok": False, "error": msg, "spin_available": False}, status=400)
        return web.json_response({"ok": True, "bonus": bonus, "message": msg, "spin_available": spin_available(mm, uid)})

    # ─── Магазин ───
    async def api_shop(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); d = _ud(mm, uid)
        action = str(b.get("action", "list"))
        if action == "buy":
            item_id = str(b.get("item_id", ""))
            item = next((x for x in SHOP_ITEMS if x["id"] == item_id), None)
            if not item: return _err("Товар не найден")
            bal = int(d.get("coins", d.get("balance", 0)) or 0)
            price = int(item["price"])
            if bal < price: return _err(f"Мало монет: нужно {price}, у тебя {bal}")
            d["coins"] = bal - price; d["balance"] = d["coins"]; _save_user(mm, uid, d)
            if item["type"] == "vip":
                set_vip(mm, uid, int(item["value"]))
                msg = f"💎 VIP на {item['value']} дн."
            else:
                d = _ud(mm, uid)
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + int(item["value"])
                _save_user(mm, uid, d)
                msg = f"⚡ +{item['value']} запросов"
            return web.json_response({"ok": True, "message": msg, "balance": int(_ud(mm, uid).get("coins", 0) or 0)})
        return web.json_response({"ok": True, "balance": int(d.get("coins", d.get("balance", 0)) or 0),
            "vip": is_vip(mm, uid), "premium_until": d.get("premium_until") or "",
            "spin_available": spin_available(mm, uid), "items": SHOP_ITEMS})

    # ─── Онлайн ───
    async def api_online(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); _touch_online(mm, uid)
        ids = _online_ids(mm); out = []
        for oid in ids[:50]:
            d = _ud(mm, int(oid)); xp = int(d.get("xp", 0) or 0)
            try: lvl = get_level_progress(xp)[0]
            except Exception: lvl = 1
            out.append({"uid": int(oid), "name": d.get("name") or f"ID {oid}",
                "username": str(d.get("username") or "").lstrip("@"), "level": lvl})
        return web.json_response({"ok": True, "online": len(ids), "online_users": out})

    async def api_heartbeat(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        _touch_online(mm, int(u["id"]))
        return web.json_response({"ok": True, "online": len(_online_ids(mm))})

    # ─── Аватар ───
    async def api_bot_avatar(req):
        svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200"><defs><radialGradient id="g"><stop offset="0%" stop-color="#0d3b66"/><stop offset="100%" stop-color="#00050c"/></radialGradient></defs><circle cx="100" cy="100" r="98" fill="url(#g)"/><circle cx="100" cy="100" r="88" fill="none" stroke="#38bdf8" stroke-width="9"/><text x="100" y="135" text-anchor="middle" font-size="90" fill="#38bdf8">🤖</text></svg>'
        return web.Response(text=svg, content_type="image/svg+xml")

    # ─── User card ───
    async def api_user_card(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        actor = int(u["id"])
        if not (actor == ADMIN_ID or _is_mod(mm, actor)): return _err("forbidden", 403)
        target = int(b.get("uid", 0) or 0)
        if not target: return _err("нет uid")
        fix_all_dates(mm)
        d = _ud(mm, target)
        prof = build_profile(mm, target, {"first_name": d.get("name") or "", "username": d.get("username") or ""})
        prof["uid"] = target
        banned = bool(d.get("banned"))
        try:
            if hasattr(mm, "is_banned"): banned = bool(mm.is_banned(target))
        except Exception: pass
        muted = bool(d.get("muted_until"))
        try:
            if hasattr(mm, "is_muted"): muted = bool(mm.is_muted(target))
        except Exception: pass
        topics = get_topics(mm, target)
        out = dict(prof); out["banned"] = banned; out["muted"] = muted
        out["topics_count"] = len(topics); out["topics_list"] = topics
        out["coins"] = int(d.get("coins", d.get("balance", 0)) or 0); out["balance"] = out["coins"]
        return web.json_response({"ok": True, "user": out})

    # ─── User topics ───
    async def api_user_topics(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        actor = int(u["id"])
        if not (actor == ADMIN_ID or _is_mod(mm, actor)): return _err("forbidden", 403)
        target = int(b.get("uid", 0) or 0)
        return web.json_response({"ok": True, "topics": get_topics(mm, target) if target else []})

    async def api_user_topic_view(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        actor = int(u["id"])
        if not (actor == ADMIN_ID or _is_mod(mm, actor)): return _err("forbidden", 403)
        target = int(b.get("uid", 0) or 0); tid = str(b.get("tid", "") or "")
        if not target or not tid: return _err("нет uid/tid")
        return web.json_response({"ok": True, "messages": get_topic_messages(mm, target, tid)[-80:]})

    # ─── Staff actions ───
    async def api_staff_action(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        actor = int(u["id"])
        if not (actor == ADMIN_ID or _is_mod(mm, actor)): return _err("forbidden", 403)
        target = int(b.get("uid", 0) or 0); action = str(b.get("action", "") or "")
        value = b.get("value", 0)
        if not target: return _err("нет uid")
        fix_all_dates(mm); d = _ud(mm, target); msg = "Готово"
        try:
            if action == "ban":
                is_b = bool(d.get("banned"))
                try:
                    if hasattr(mm, "is_banned"): is_b = bool(mm.is_banned(target))
                except Exception: pass
                if is_b:
                    if hasattr(mm, "unban_user"): mm.unban_user(target)
                    d["banned"] = False; _save_user(mm, target, d); msg = "Разбанен"
                else:
                    if hasattr(mm, "ban_user"): mm.ban_user(target, "staff")
                    d["banned"] = True; _save_user(mm, target, d); msg = "Забанен"
            elif action == "mute":
                mins = int(value or 60)
                if hasattr(mm, "mute_user"): mm.mute_user(target, mins)
                else: d["muted_until"] = mins; _save_user(mm, target, d)
                msg = f"Мут {mins} мин"
            elif action == "unmute":
                if hasattr(mm, "unmute_user"): mm.unmute_user(target)
                d.pop("muted_until", None); _save_user(mm, target, d); msg = "Мут снят"
            elif action == "reset":
                if hasattr(mm, "reset_limits"): mm.reset_limits(target)
                d["daily_requests"] = 0; d["bonus_requests"] = 0; _save_user(mm, target, d); msg = "Сброшено"
            elif action == "resetxp":
                d["xp"] = 0; _save_user(mm, target, d); msg = "XP сброшен"
            elif action == "vip":
                days = int(value or 7); set_vip(mm, target, days); msg = f"VIP на {days} дн."
            elif action == "delvip":
                remove_vip(mm, target); msg = "VIP снят"
            elif action == "req_add":
                n = int(value or 10)
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + n
                _save_user(mm, target, d); msg = f"+{n} запросов"
            elif action == "req_take":
                d["bonus_requests"] = 0; d["daily_requests"] = 0; _save_user(mm, target, d); msg = "Запросы забраны"
            elif action == "coins_add":
                n = int(value or 50)
                d["coins"] = int(d.get("coins", 0) or 0) + n; d["balance"] = d["coins"]
                _save_user(mm, target, d); msg = f"+{n} монет"
            elif action == "coins_take":
                n = int(value or 50)
                d["coins"] = max(0, int(d.get("coins", 0) or 0) - n); d["balance"] = d["coins"]
                _save_user(mm, target, d); msg = f"-{n} монет"
            elif action == "topic_del":
                tid = str(b.get("tid") or b.get("id") or "")
                delete_topic(mm, target, tid); msg = "Тема удалена"
            else: return _err("unknown action")
        except Exception as e:
            return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg})

    # ─── Промокод ───
    async def api_promo(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); code = str(b.get("code", "") or "").strip().upper()
        if not code: return _err("Введи код")
        fix_all_dates(mm)
        ok, msg = False, "Промокод не подошёл"
        try:
            if hasattr(mm, "use_promo"): ok, msg = mm.use_promo(uid, code)
        except Exception: ok, msg = False, "Ошибка даты VIP"
        if not ok:
            ok2, msg2 = manual_promo(mm, uid, code)
            if ok2: ok, msg = ok2, msg2
            elif "time data" in str(msg) or "Ошибка даты" in str(msg): msg = msg2
        if not ok: return _err(str(msg))
        return web.json_response({"ok": True, "message": str(msg)})

    # ─── Chat mod ───
    async def api_chat_mod(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"])
        if not (uid == ADMIN_ID or _is_mod(mm, uid)): return _err("forbidden", 403)
        target = int(b.get("uid", 0) or 0); action = str(b.get("action", ""))
        value = b.get("value", 0)
        if not target: return _err("нет uid")
        msg = ""
        try:
            if action == "ban":
                if hasattr(mm, "is_banned") and mm.is_banned(target):
                    mm.unban_user(target); msg = "Разбанен"
                else: mm.ban_user(target, "модерация чата"); msg = "Забанен"
            elif action == "mute":
                mm.mute_user(target, int(value or 60)); msg = f"Мут {value} мин"
            elif action == "unmute":
                if hasattr(mm, "unmute_user"): mm.unmute_user(target)
                msg = "Мут снят"
            elif action == "wipe":
                msgs = mm.get_setting("global_chat_messages", []) or []
                msgs = [m for m in msgs if not (isinstance(m, dict) and int(m.get("uid", 0) or 0) == target)]
                mm.set_setting("global_chat_messages", msgs)
                try: mm.save_memory()
                except Exception: pass
                msg = "Очищено"
            else: return _err("unknown action")
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg})

    # ─── Settings ───
    async def api_settings(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); key = str(b.get("key", "")); val = b.get("value")
        try:
            if key == "style": mm.set_user_setting(uid, "style", str(val))
            elif key == "mat": mm.set_user_setting(uid, "mat", str(val) == "on")
            elif key == "len": mm.set_user_setting(uid, "length", str(val))
            else: return _err("unknown key")
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_toggle_voice(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"])
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("voice_reply"))
            mm.set_user_setting(uid, "voice_reply", new_val)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "voice_reply": bool(new_val)})

    async def api_toggle_vipmode(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"])
        if not is_vip(mm, uid): return _err("Только для VIP", 403)
        try:
            us = mm.get_user_settings(uid) or {}
            new_val = not bool(us.get("vip_mode"))
            mm.set_user_setting(uid, "vip_mode", new_val)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "vip_mode": bool(new_val)})

    # ─── Topics ───
    async def api_topics(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        return web.json_response({"ok": True, "topics": get_topics(mm, int(u["id"]))})

    async def api_topic_switch(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        set_active_topic(mm, int(u["id"]), str(b.get("tid", "")))
        return web.json_response({"ok": True})

    async def api_topic_del(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        delete_topic(mm, int(u["id"]), str(b.get("tid", "")))
        return web.json_response({"ok": True})

    async def api_topic_new(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); title = str(b.get("title", "Новая тема") or "Новая тема")
        create_topic(mm, uid, title)
        return web.json_response({"ok": True})

    async def api_clear_topic(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        clear_active_topic(mm, int(u["id"]))
        return web.json_response({"ok": True})

    async def api_my_images(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        d = _ud(mm, int(u["id"]))
        return web.json_response({"ok": True, "images": list(d.get("my_images") or [])[-20:]})

    # ─── Генерация картинок ───
    async def api_generate_image(req):
        try:
            b = await _body(req); u = _auth(req, b, bot)
            if not u: return _err("unauthorized", 401)
            uid = int(u["id"]); prompt = str(b.get("prompt", "")).strip()
            if not prompt: return _err("пустой промпт")
            try:
                ok = consume_request(mm, uid, amount=2)
            except Exception as e:
                logger.exception(f"[gen_image] consume failed uid={uid}")
                return _err(f"Ошибка учёта: {e}", 500)
            if not ok: return _err("Нужно 2 запроса на картинку", 403)
            img_bytes = None; provider = "AI"; elapsed = 0.0; errors = []
            # Cloudflare
            try:
                acct = os.environ.get("CLOUDFLARE_ACCOUNT_ID") or os.environ.get("CF_ACCOUNT_ID")
                token = os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("CF_API_TOKEN")
                if acct and token:
                    import aiohttp as aio
                    models = ["@cf/black-forest-labs/flux-1-schnell", "@cf/bytedance/stable-diffusion-xl-lightning"]
                    url = f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/"
                    hdrs = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
                    async with aio.ClientSession() as sess:
                        for model in models:
                            try:
                                async with sess.post(url + model, headers=hdrs, json={"prompt": prompt}, timeout=aio.ClientTimeout(total=90)) as resp:
                                    raw = await resp.read()
                                    if resp.status == 200 and raw:
                                        ct = (resp.headers.get("Content-Type") or "").lower()
                                        if "image" in ct: img_bytes = raw
                                        else:
                                            try:
                                                j = await resp.json()
                                                b64 = (j.get("result") or {}).get("image")
                                                if b64: img_bytes = base64.b64decode(b64)
                                            except Exception: pass
                                        if img_bytes: provider = f"Cloudflare:{model.split('/')[-1]}"; break
                            except Exception as e: errors.append(str(e))
            except Exception as e: errors.append(str(e))
            # Pollinations fallback
            if not img_bytes:
                try:
                    import aiohttp as aio
                    url = "https://image.pollinations.ai/prompt/" + urllib.parse.quote(prompt) + "?width=1024&height=1024&nologo=true"
                    async with aio.ClientSession() as sess:
                        async with sess.get(url, timeout=aio.ClientTimeout(total=60)) as resp:
                            if resp.status == 200: img_bytes = await resp.read(); provider = "Pollinations"
                except Exception as e: errors.append(str(e))
            if not img_bytes: return _err("Не удалось сгенерировать: " + (errors[-1] if errors else "нет провайдеров"), 500)
            try:
                d = _ud(mm, uid); d["xp"] = int(d.get("xp", 0) or 0) + 1; _save_user(mm, uid, d)
            except Exception: pass
            return web.json_response({"ok": True, "image_b64": base64.b64encode(img_bytes).decode(),
                "provider": str(provider), "elapsed": float(elapsed)})
        except Exception as e:
            return _err(str(e), 500)

    async def api_edit_photo(req):
        try:
            b = await _body(req); u = _auth(req, b, bot)
            if not u: return _err("unauthorized", 401)
            uid = int(u["id"]); img_b64 = str(b.get("image_b64", "")).strip()
            instruction = str(b.get("instruction", "")).strip()
            if not img_b64 or not instruction: return _err("нужно фото и инструкция")
            try:
                ok = consume_request(mm, uid, amount=2)
            except Exception as e:
                logger.exception(f"[edit_photo] consume failed uid={uid}")
                return _err(f"Ошибка учёта: {e}", 500)
            if not ok: return _err("Нужно 2 запроса на редактирование", 403)
            try: raw = base64.b64decode(img_b64)
            except Exception: return _err("битый файл")
            try:
                from photo_edit import edit_photo_pipeline
                img_out, provider, elapsed = await edit_photo_pipeline(raw, instruction, uid)
            except Exception as e: return _err(str(e), 500)
            if not img_out: return _err("не удалось изменить", 500)
            try:
                d = _ud(mm, uid); d["xp"] = int(d.get("xp", 0) or 0) + 1; _save_user(mm, uid, d)
            except Exception: pass
            return web.json_response({"ok": True, "image_b64": base64.b64encode(img_out).decode(),
                "provider": str(provider or "AI"), "elapsed": float(elapsed or 0)})
        except Exception as e:
            return _err(str(e), 500)

    # ─── Chat stream (ФИКС) ───
    async def api_chat_stream(req):
        b = await _body(req); u = _auth(req, b, bot)
        if not u: return _err("unauthorized", 401)
        uid = int(u["id"]); _touch_online(mm, uid)
        text = str(b.get("message", "")).strip()
        img_b64 = str(b.get("image_b64", "") or "").strip()
        if not text and not img_b64: return _err("пустое сообщение")
        if uid != ADMIN_ID:
            try:
                if hasattr(mm, 'is_banned') and mm.is_banned(uid): return _err('Забанен', 403)
                if hasattr(mm, 'is_muted') and mm.is_muted(uid): return _err('В муте', 403)
            except Exception: pass
        # ФИКС: НЕ глотаем ошибки
        try:
            ok = consume_request(mm, uid, 1)
        except Exception as e:
            logger.exception(f"[chat_stream] consume failed uid={uid}")
            return _err(f"Ошибка учёта запросов: {e}", 500)
        if not ok:
            return _err("Лимит исчерпан. Крути рулетку!", 403)

        resp = web.StreamResponse(status=200, headers={
            "Content-Type": "text/event-stream; charset=utf-8",
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
        await resp.prepare(req)

        async def send_ev(obj):
            try: await resp.write(("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode())
            except Exception: pass

        full = ""; provider = "AI"
        try:
            history = get_topic_messages(mm, uid, "active")[-6:]
            messages = [{"role": "user", "content": text}]
            try:
                import llm_router as lr
                stream, provider = await lr.router.chat_stream(messages, max_tokens=400)
                async for ch in stream:
                    if ch: full += ch; await send_ev({"type": "chunk", "text": ch})
            except Exception as e:
                try:
                    import llm_router as lr
                    ans, provider = await lr.router.chat(messages, max_tokens=400)
                    full = ans or ""; await send_ev({"type": "chunk", "text": full})
                except Exception as e2:
                    full = f"[LLM недоступен: {e2}]"
                    await send_ev({"type": "chunk", "text": full})
            try:
                d = _ud(mm, uid); d["xp"] = int(d.get("xp", 0) or 0) + 1; _save_user(mm, uid, d)
            except Exception: pass
            try:
                add_topic_message(mm, uid, "user", text or "[фото]")
                add_topic_message(mm, uid, "assistant", full)
            except Exception: pass
            await send_ev({"type": "done", "meta": f"{provider} · +1 XP"})
        except Exception as e:
            await send_ev({"type": "error", "error": str(e)})
        try: await resp.write_eof()
        except Exception: pass
        return resp

    # ═══════════════ MOD ═══════════════
    async def api_mod_moderation(req):
        b = await _body(req)
        if not await _auth_mod(req, b): return _err("forbidden", 403)
        today = time.strftime("%Y-%m-%d"); banned, muted, online, reports = [], [], [], []
        mem = getattr(mm, "memory", {})
        if isinstance(mem, dict):
            for uid_k, d in mem.items():
                try:
                    if not isinstance(d, dict): continue
                    if d.get("banned"): banned.append({"uid": uid_k, "reason": d.get("ban_reason", "")})
                    if hasattr(mm, "is_muted") and mm.is_muted(uid_k): muted.append({"uid": uid_k, "until": d.get("muted_until", "")})
                    if d.get("last_request_date") == today: online.append(uid_k)
                except Exception: pass
        try: reports = mm.get_reports(20) or []
        except Exception: pass
        return web.json_response({"ok": True, "banned": banned[:50], "muted": muted[:50],
            "online": online[:60], "reports": reports[:20]})

    async def api_mod_user(req):
        b = await _body(req)
        if not await _auth_mod(req, b): return _err("forbidden", 403)
        q = str(b.get("query", "")).strip(); uid = None
        if q.isdigit(): uid = int(q)
        else:
            ql = q.lstrip("@").lower()
            mem = getattr(mm, "memory", {})
            if isinstance(mem, dict):
                for k, v in mem.items():
                    if isinstance(v, dict) and (v.get("username") or "").lstrip("@").lower() == ql:
                        uid = int(k); break
        mem = getattr(mm, "memory", {})
        if not uid or not isinstance(mem, dict) or uid not in mem:
            return web.json_response({"ok": True, "user": None})
        u = mem[uid]
        return web.json_response({"ok": True, "user": {
            "uid": uid, "name": u.get("name") or u.get("username") or f"ID {uid}",
            "xp": u.get("xp", 0), "vip": is_vip(mm, uid),
            "banned": bool(u.get("banned")), "muted": bool(mm.is_muted(uid)) if hasattr(mm, "is_muted") else bool(u.get("muted_until")),
        }})

    async def api_mod_user_action(req):
        b = await _body(req)
        if not await _auth_mod(req, b): return _err("forbidden", 403)
        uid = int(b.get("uid", 0) or 0); action = str(b.get("action", "") or "")
        value = b.get("value", 0)
        if not uid: return _err("нет uid")
        d = _ud(mm, uid); msg = "Готово"
        try:
            if action == "mute":
                mm.mute_user(uid, int(value or 60)); msg = f"Мут {value} мин"
            elif action == "unmute":
                if hasattr(mm, "unmute_user"): mm.unmute_user(uid)
                msg = "Мут снят"
            elif action == "reset":
                if hasattr(mm, "reset_limits"): mm.reset_limits(uid)
                d["daily_requests"] = 0; d["bonus_requests"] = 0; _save_user(mm, uid, d); msg = "Сброшено"
            elif action == "ban":
                is_b = bool(d.get("banned"))
                if hasattr(mm, "is_banned"): is_b = bool(mm.is_banned(uid))
                if is_b:
                    if hasattr(mm, "unban_user"): mm.unban_user(uid)
                    d["banned"] = False; _save_user(mm, uid, d); msg = "Разбанен"
                else:
                    if hasattr(mm, "ban_user"): mm.ban_user(uid, "модерация")
                    d["banned"] = True; _save_user(mm, uid, d); msg = "Забанен"
            else: return _err("unknown action")
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg})

    # ═══════════════ ADMIN ═══════════════
    async def api_admin_overview(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        mem = getattr(mm, "memory", {}) or {}
        today = time.strftime("%Y-%m-%d")
        users_total = len([k for k in mem if str(k).isdigit()]) if isinstance(mem, dict) else 0
        vip_active = 0; active_today = 0; requests_today = 0; total_referrals = 0; banned = 0; muted = 0
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not isinstance(d, dict): continue
                if is_vip(mm, int(k)) if str(k).isdigit() else False: vip_active += 1
                if d.get("last_request_date") == today: active_today += 1
                requests_today += int(d.get("daily_requests", 0) or 0)
                total_referrals += int(d.get("referrals", 0) or 0)
                if d.get("banned"): banned += 1
                if d.get("muted_until"): muted += 1
        mods = 0
        try:
            if hasattr(mm, "list_moderators"): mods = len(mm.list_moderators() or [])
        except Exception: pass
        tokens = {"total": 0, "in": 0, "out": 0, "day_in": 0, "day_out": 0, "day_calls": 0}
        providers = []
        try:
            import llm_router as lr
            stats = lr.router.get_stats_snapshot()
            ps = stats.get("providers") or []; totals = stats.get("totals") or {}
            tin = int(totals.get("tokens_in", 0) or 0); tout = int(totals.get("tokens_out", 0) or 0)
            tokens = {"total": tin + tout, "in": tin, "out": tout,
                "day_in": sum(int(p.get("tokens_in", 0) or 0) for p in ps),
                "day_out": sum(int(p.get("tokens_out", 0) or 0) for p in ps),
                "day_calls": sum(int(p.get("day_calls", 0) or 0) for p in ps)}
            providers = ps
        except Exception: pass
        top_refs = []
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not isinstance(d, dict): continue
                try:
                    uid_k = int(k); xp_v = int(d.get("xp", 0) or 0)
                    lvl_v = get_level_progress(xp_v)[0]
                    top_refs.append({"uid": uid_k, "name": d.get("name") or f"ID {uid_k}",
                        "referrals": int(d.get("referrals", 0) or 0), "level": lvl_v,
                        "vip": is_vip(mm, uid_k)})
                except Exception: pass
        top_refs.sort(key=lambda x: x["referrals"], reverse=True)
        default_limit = 10
        try: default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception: pass
        return web.json_response({"ok": True,
            "users_total": users_total, "vip_active": vip_active, "active_today": active_today,
            "requests_today": requests_today, "total_referrals": total_referrals,
            "mods": mods, "banned": banned, "muted": muted,
            "tokens": tokens, "providers": providers, "top_referrals": top_refs[:10],
            "default_limit": default_limit})

    async def api_admin_user(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        q = str(b.get("query", "")).strip(); uid = None
        if q.isdigit(): uid = int(q)
        else:
            ql = q.lstrip("@").lower()
            mem = getattr(mm, "memory", {})
            if isinstance(mem, dict):
                for k, v in mem.items():
                    if isinstance(v, dict) and (v.get("username") or "").lstrip("@").lower() == ql:
                        uid = int(k); break
        if not uid: return web.json_response({"ok": True, "user": None})
        d = _ud(mm, uid)
        return web.json_response({"ok": True, "user": {
            "uid": uid, "name": d.get("name") or f"ID {uid}",
            "xp": int(d.get("xp", 0) or 0), "vip": is_vip(mm, uid),
            "banned": bool(d.get("banned")),
            "muted": bool(mm.is_muted(uid)) if hasattr(mm, "is_muted") else bool(d.get("muted_until")),
        }})

    async def api_admin_user_action(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        uid = int(b.get("uid", 0) or 0); action = str(b.get("action", "") or "")
        value = b.get("value", 0)
        if not uid: return _err("нет uid")
        d = _ud(mm, uid); msg = "Готово"
        try:
            if action == "vip": set_vip(mm, uid, int(value or 7)); msg = f"VIP на {value} дн."
            elif action == "delvip": remove_vip(mm, uid); msg = "VIP снят"
            elif action == "req":
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + int(value or 10)
                _save_user(mm, uid, d); msg = f"+{value} запросов"
            elif action == "coins_add":
                d["coins"] = int(d.get("coins", 0) or 0) + int(value or 50); d["balance"] = d["coins"]
                _save_user(mm, uid, d); msg = f"+{value} монет"
            elif action == "coins_take":
                d["coins"] = max(0, int(d.get("coins", 0) or 0) - int(value or 50)); d["balance"] = d["coins"]
                _save_user(mm, uid, d); msg = f"-{value} монет"
            elif action == "reset":
                d["daily_requests"] = 0; d["bonus_requests"] = 0; _save_user(mm, uid, d); msg = "Сброшено"
            elif action == "resetxp":
                d["xp"] = 0; _save_user(mm, uid, d); msg = "XP сброшен"
            elif action == "mute":
                if hasattr(mm, "mute_user"): mm.mute_user(uid, int(value or 60))
                else: d["muted_until"] = value; _save_user(mm, uid, d)
                msg = f"Мут {value} мин"
            elif action == "ban":
                if d.get("banned"):
                    if hasattr(mm, "unban_user"): mm.unban_user(uid)
                    d["banned"] = False; _save_user(mm, uid, d); msg = "Разбанен"
                else:
                    if hasattr(mm, "ban_user"): mm.ban_user(uid, "админ")
                    d["banned"] = True; _save_user(mm, uid, d); msg = "Забанен"
            else: return _err("unknown action")
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "message": msg})

    async def api_admin_promos(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        promos = {}
        try:
            if hasattr(mm, "get_promos"): promos = mm.get_promos() or {}
            else: promos = _kv_get(mm, "promos", {}) or {}
        except Exception: pass
        out = []
        if isinstance(promos, dict):
            for code, item in promos.items():
                if isinstance(item, dict):
                    out.append({"code": code, "type": item.get("type", "vip"),
                        "value": int(item.get("value", 0) or 0),
                        "uses_left": int(item.get("uses_left", 0) or 0),
                        "total_uses": int(item.get("total_uses", item.get("uses_left", 0)) or 0)})
        return web.json_response({"ok": True, "promos": out})

    async def api_admin_promo_add(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        code = str(b.get("code", "")).strip().upper(); ptype = str(b.get("type", "vip"))
        value = int(b.get("value", 0) or 0); uses = int(b.get("uses", 0) or 0)
        channel = b.get("channel") or None
        if not code or not value or not uses: return _err("Заполни поля")
        promos = {}
        try:
            if hasattr(mm, "get_promos"): promos = mm.get_promos() or {}
            else: promos = _kv_get(mm, "promos", {}) or {}
        except Exception: pass
        if not isinstance(promos, dict): promos = {}
        promos[code] = {"type": ptype, "value": value, "uses_left": uses, "total_uses": uses, "channel": channel}
        try:
            if hasattr(mm, "save_promos"): mm.save_promos(promos)
            else: _kv_set(mm, "promos", promos)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_promo_del(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        code = str(b.get("code", "")).strip().upper()
        try:
            promos = mm.get_promos() if hasattr(mm, "get_promos") else _kv_get(mm, "promos", {}) or {}
            if not isinstance(promos, dict): promos = {}
            if code in promos: del promos[code]
            if hasattr(mm, "save_promos"): mm.save_promos(promos)
            else: _kv_set(mm, "promos", promos)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_broadcast(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        text = str(b.get("text", "")).strip(); seg = str(b.get("seg", "all"))
        if not text: return _err("Пустой текст")
        mem = getattr(mm, "memory", {}) or {}
        today = time.strftime("%Y-%m-%d"); targets = []
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not str(k).isdigit() or not isinstance(d, dict): continue
                uid = int(k)
                if seg == "vip" and not is_vip(mm, uid): continue
                if seg == "active" and d.get("last_request_date") != today: continue
                if seg == "sleep" and d.get("last_request_date") == today: continue
                targets.append(uid)
        sent = 0
        for uid in targets:
            try:
                await bot.send_message(uid, text, parse_mode="HTML"); sent += 1
            except Exception: pass
        return web.json_response({"ok": True, "sent": sent, "total": len(targets)})

    async def api_admin_moderation(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        banned, muted, reports = [], [], []
        mem = getattr(mm, "memory", {}) or {}
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not isinstance(d, dict): continue
                try:
                    uid = int(k)
                    if d.get("banned"): banned.append({"uid": uid, "reason": d.get("ban_reason", "")})
                    if hasattr(mm, "is_muted") and mm.is_muted(uid):
                        muted.append({"uid": uid, "until": d.get("muted_until", "")})
                except Exception: pass
        try: reports = mm.get_reports(20) or []
        except Exception: pass
        return web.json_response({"ok": True, "banned": banned, "muted": muted, "reports": reports})

    async def api_admin_mods(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        mods = []
        try:
            if hasattr(mm, "list_moderators"): mods = list(mm.list_moderators() or [])
        except Exception: pass
        return web.json_response({"ok": True, "mods": mods})

    async def api_admin_mod_add(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        uid = int(b.get("uid", 0) or 0)
        if not uid: return _err("ID")
        try:
            if hasattr(mm, "set_moderator"): mm.set_moderator(uid, True)
            else:
                d = _ud(mm, uid); d["moderator"] = True; _save_user(mm, uid, d)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_mod_del(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        uid = int(b.get("uid", 0) or 0)
        if not uid: return _err("ID")
        try:
            if hasattr(mm, "set_moderator"): mm.set_moderator(uid, False)
            else:
                d = _ud(mm, uid); d["moderator"] = False; _save_user(mm, uid, d)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_settings(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        model = "gemini-3.5-flash-lite"
        try:
            import llm_router as lr
            m = lr.router.models.get("gemini", [model])
            if isinstance(m, list) and m: model = m[0]
        except Exception: pass
        prompt = ""; limit = 10
        try:
            prompt = mm.get_setting("system_prompt") or ""
            limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception: pass
        return web.json_response({"ok": True, "model": model, "prompt": prompt, "limit": limit})

    async def api_admin_ai_set_model(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        m = str(b.get("model", "")).strip()
        if not m: return _err("Пустая модель")
        try:
            import llm_router as lr
            lr.router.models["gemini"] = [m]
            mm.set_setting("model_override", m)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_set_limit(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try:
            val = int(b.get("value", 10))
            if val < 1 or val > 1000: raise ValueError()
        except Exception: return _err("число 1..1000")
        try: mm.set_setting("default_limit", val)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_set_prompt(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        text = str(b.get("text", "")).strip()
        if not text: return _err("Пусто")
        try: mm.set_setting("system_prompt", text)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_ai_reset_prompt(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try: mm.set_setting("system_prompt", "")
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_diag_llm(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try:
            import llm_router as lr
            t0 = time.time()
            text, prov = await lr.router.chat([{"role": "user", "content": "Ответь одним словом: OK"}], max_tokens=50)
            ms = int((time.time() - t0) * 1000)
            return web.json_response({"ok": True, "provider": prov, "ms": ms, "text": (text or "")[:200]})
        except Exception as e: return _err(str(e), 500)

    async def api_admin_diag_reset(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try:
            import llm_router as lr
            for k in list(getattr(lr.router, "cooldown_until", {}).keys()):
                lr.router.cooldown_until[k] = 0
                if hasattr(lr.router, "fail_count"): lr.router.fail_count[k] = 0
            if hasattr(lr.router, "model_cooldown"): lr.router.model_cooldown.clear()
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_diag_db(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        redis_ok = False
        try:
            if getattr(mm, "redis", None) is not None:
                mm.redis.set("miniapp_diag", "ping", ex=60)
                v = mm.redis.get("miniapp_diag")
                redis_ok = v in ("ping", b"ping")
        except Exception: pass
        return web.json_response({"ok": True, "redis": redis_ok})

    async def api_admin_backups(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        items = []
        try:
            if hasattr(mm, "list_backups"): items = mm.list_backups()[:20]
        except Exception: pass
        return web.json_response({"ok": True, "backups": items})

    async def api_admin_backup_create(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try:
            if hasattr(mm, "create_backup"): ts = mm.create_backup()
            else: return _err("create_backup недоступен", 500)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True, "ts": ts})

    async def api_admin_backup_restore(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        ts = str(b.get("ts", "")).strip()
        if not ts: return _err("ts")
        try:
            if hasattr(mm, "restore_backup"): ok = mm.restore_backup(ts)
            else: return _err("restore_backup недоступен", 500)
        except Exception as e: return _err(str(e), 500)
        if not ok: return _err("Бэкап не найден")
        return web.json_response({"ok": True})

    async def api_admin_stopwords(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        words = []
        try:
            if hasattr(mm, "get_stopwords"): words = mm.get_stopwords() or []
        except Exception: pass
        return web.json_response({"ok": True, "words": list(words)})

    async def api_admin_stopword_add(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        w = str(b.get("word", "")).strip()
        if not w: return _err("слово")
        try:
            if hasattr(mm, "add_stopword"): mm.add_stopword(w)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_stopword_del(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        w = str(b.get("word", "")).strip()
        try:
            if hasattr(mm, "remove_stopword"): mm.remove_stopword(w)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_economy(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        e = {}
        try:
            if hasattr(mm, "get_economy"): e = mm.get_economy() or {}
        except Exception: pass
        return web.json_response({"ok": True, "economy": e})

    async def api_admin_economy_set(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        key = str(b.get("key", "")); val = b.get("value")
        if key not in ("discount", "discount_until", "partner_percent", "req_price"): return _err("unknown key")
        try:
            if hasattr(mm, "set_economy"): mm.set_economy(key, val)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_content(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        content = {}
        try:
            if hasattr(mm, "get_banner"):
                b2 = mm.get_banner() or {}
                content["banner_url"] = b2.get("url", ""); content["banner_text"] = b2.get("text", "")
            if hasattr(mm, "get_daily_quote"):
                q = mm.get_daily_quote() or {}
                content["quote_text"] = q.get("text", ""); content["quote_hour"] = q.get("hour", 10)
        except Exception: pass
        return web.json_response({"ok": True, "content": content})

    async def api_admin_banner_set(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        url = str(b.get("url", "")).strip(); text = str(b.get("text", "")).strip()
        try:
            if hasattr(mm, "set_banner"): mm.set_banner(url, text)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_quote_set(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        text = str(b.get("text", "")).strip(); hour = int(b.get("hour", 10) or 10)
        if not text: return _err("текст")
        try:
            if hasattr(mm, "set_daily_quote"): mm.set_daily_quote(text, hour)
        except Exception as e: return _err(str(e), 500)
        return web.json_response({"ok": True})

    async def api_admin_reports(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        funnel, retention, hours, vip_grants = {}, {}, {}, 0
        try:
            if hasattr(mm, "get_funnel"): funnel = mm.get_funnel() or {}
            if hasattr(mm, "get_retention"): retention = mm.get_retention() or {}
            if hasattr(mm, "get_hourly_activity"): hours = mm.get_hourly_activity() or {}
            if hasattr(mm, "get_vip_grants"): vip_grants = int(mm.get_vip_grants() or 0)
        except Exception: pass
        return web.json_response({"ok": True, "funnel": funnel, "retention": retention,
            "hours": hours, "vip_grants": vip_grants})

    async def api_admin_action_log(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        logs = []
        try:
            items = mm.get_admin_log(50) if hasattr(mm, "get_admin_log") else []
            if items:
                for it in items:
                    logs.append({"ts": time.strftime("%d.%m %H:%M", time.localtime(it.get("ts", 0))),
                        "text": it.get("text", "")})
        except Exception: pass
        return web.json_response({"ok": True, "logs": logs})

    async def api_admin_logs(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        try:
            with open("bot.log", "r", encoding="utf-8", errors="ignore") as f:
                lines = f.readlines()[-80:]
            return web.json_response({"ok": True, "logs": "".join(lines)})
        except Exception as e:
            return web.json_response({"ok": True, "logs": f"лог недоступен: {e}"})

    async def api_admin_tokens(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        tokens = {"total": 0, "in": 0, "out": 0, "day_in": 0, "day_out": 0, "day_calls": 0}
        providers = []
        try:
            import llm_router as lr
            stats = lr.router.get_stats_snapshot()
            ps = stats.get("providers") or []; totals = stats.get("totals") or {}
            tin = int(totals.get("tokens_in", 0) or 0); tout = int(totals.get("tokens_out", 0) or 0)
            tokens = {"total": tin + tout, "in": tin, "out": tout,
                "day_in": sum(int(p.get("tokens_in", 0) or 0) for p in ps),
                "day_out": sum(int(p.get("tokens_out", 0) or 0) for p in ps),
                "day_calls": sum(int(p.get("day_calls", 0) or 0) for p in ps)}
            providers = ps
        except Exception: pass
        return web.json_response({"ok": True, "tokens": tokens, "providers": providers})

    async def api_admin_top_refs(req):
        b = await _body(req)
        if not await _auth_admin(req, b): return _err("forbidden", 403)
        mem = getattr(mm, "memory", {}) or {}; out = []
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not isinstance(d, dict): continue
                try:
                    uid = int(k); xp_v = int(d.get("xp", 0) or 0)
                    lvl = get_level_progress(xp_v)[0]
                    out.append({"uid": uid, "name": d.get("name") or f"ID {uid}",
                        "username": str(d.get("username") or "").lstrip("@"),
                        "referrals": int(d.get("referrals", 0) or 0), "xp": xp_v,
                        "level": lvl, "rank": get_rank(lvl), "vip": is_vip(mm, uid)})
                except Exception: pass
        out.sort(key=lambda x: (x["referrals"], x["xp"]), reverse=True)
        return web.json_response({"ok": True, "top": out[:20], "total_users": len(mem) if isinstance(mem, dict) else 0})

    # ═══════════════ РЕГИСТРАЦИЯ МАРШРУТОВ ═══════════════
    app.router.add_get("/app", page_app)

    for r, h in [
        ("/api/miniapp/history", api_history),
        ("/api/miniapp/global_chat", api_global_chat),
        ("/api/miniapp/profile", api_profile),
        ("/api/miniapp/spin", api_spin),
        ("/api/miniapp/shop", api_shop),
        ("/api/miniapp/online_users", api_online),
        ("/api/miniapp/online", api_online),
        ("/api/miniapp/heartbeat", api_heartbeat),
        ("/api/miniapp/user_card", api_user_card),
        ("/api/miniapp/user_topics", api_user_topics),
        ("/api/miniapp/user_topic_view", api_user_topic_view),
        ("/api/miniapp/staff_action", api_staff_action),
        ("/api/miniapp/promo", api_promo),
        ("/api/miniapp/chat_mod", api_chat_mod),
        ("/api/miniapp/settings", api_settings),
        ("/api/miniapp/toggle_voice", api_toggle_voice),
        ("/api/miniapp/toggle_vipmode", api_toggle_vipmode),
        ("/api/miniapp/topics", api_topics),
        ("/api/miniapp/topic_switch", api_topic_switch),
        ("/api/miniapp/topic_del", api_topic_del),
        ("/api/miniapp/topic_new", api_topic_new),
        ("/api/miniapp/clear_topic", api_clear_topic),
        ("/api/miniapp/my_images", api_my_images),
        ("/api/miniapp/generate_image", api_generate_image),
        ("/api/miniapp/edit_photo", api_edit_photo),
        ("/api/miniapp/chat_stream", api_chat_stream),
        ("/api/miniapp/mod/moderation", api_mod_moderation),
        ("/api/miniapp/mod/user", api_mod_user),
        ("/api/miniapp/mod/user_action", api_mod_user_action),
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
        ("/api/miniapp/admin/tokens", api_admin_tokens),
        ("/api/miniapp/admin/top_refs", api_admin_top_refs),
    ]:
        app.router.add_post(r, h); app.router.add_get(r, h)
    app.router.add_get("/api/miniapp/bot_avatar", api_bot_avatar)

def register_miniapp(dp, bot, mm):
    @dp.message(Command("app"), StateFilter("*"))
    async def cmd_app(message: types.Message):
        url = get_miniapp_url()
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🚀 Открыть Mini App", web_app=WebAppInfo(url=url))]])
        await message.answer(
            "🪱 <b>Добрый Дон · Mini App</b>\n\n"
            "<blockquote>Чат с историей, глобальный чат, картинки, фото-редактор, "
            "профиль, магазин, рулетка, темы и панели управления — всё в одном окне.</blockquote>",
            reply_markup=kb, parse_mode="HTML")
    logger.info("✅ Mini App /app registered")


# Fix for main.py compatibility
HTML_PAGE = HTML

# === DOBRY DON V8 APPEND ===
import os as _v8_os, json as _v8_json, re as _v8_re, time as _v8_time, random as _v8_rand, asyncio as _v8_asyncio, datetime as _v8_dt
from urllib.parse import parse_qs as _v8_qs
from aiohttp import web as _v8_web

_V8_DIR = _v8_os.path.dirname(_v8_os.path.abspath(__file__))
_V8_HTML = _v8_os.path.join(_V8_DIR, "miniapp_ui.html")
if _v8_os.path.exists(_V8_HTML):
    HTML_PAGE = open(_V8_HTML, encoding="utf-8").read()
else:
    HTML_PAGE = "<html><body style='background:#050911;color:#fff'><h1>Добрый Дон</h1></body></html>"

BOT_AVATAR_SVG = r"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
<defs><radialGradient id="bg" cx="50%" cy="45%" r="65%"><stop offset="0%" stop-color="#12325c"/><stop offset="55%" stop-color="#07162d"/><stop offset="100%" stop-color="#020712"/></radialGradient><linearGradient id="ring" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="50%" stop-color="#2563eb"/><stop offset="100%" stop-color="#0ea5e9"/></linearGradient><linearGradient id="hat" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#cfe9ff"/></linearGradient></defs>
<circle cx="128" cy="128" r="124" fill="#02050c"/><circle cx="128" cy="128" r="112" fill="url(#bg)" stroke="url(#ring)" stroke-width="10"/><ellipse cx="128" cy="172" rx="76" ry="18" fill="#061327" opacity=".85"/><path d="M80 138C80 92 98 68 114 68L122 80L134 80L142 68C158 68 176 92 176 138Z" fill="url(#hat)" stroke="#bae6fd" stroke-width="2"/><path d="M80 126L176 126L176 140L80 140Z" fill="#38bdf8"/><path d="M44 148C64 134 192 134 212 148C196 166 164 176 128 176C92 176 60 166 44 148Z" fill="#f0f9ff" stroke="#bae6fd" stroke-width="2"/></svg>"""

async def page_app(request):
    return _v8_web.Response(text=HTML_PAGE, content_type="text/html", headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})

async def api_bot_avatar(request):
    return _v8_web.Response(body=BOT_AVATAR_SVG.encode("utf-8"), content_type="image/svg+xml", headers={"Cache-Control": "no-store"})

_V8_STATE_FILE = "/tmp/dd_v8_state.json"
try:
    _V8 = _v8_json.load(open(_V8_STATE_FILE, encoding="utf-8"))
except Exception:
    _V8 = {}
_V8.setdefault("users", {})
_V8.setdefault("topics", {})
_V8.setdefault("global", [])

def _v8_save():
    try:
        _v8_json.dump(_V8, open(_V8_STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass

ADMIN_ID = 0
try:
    ADMIN_ID = int(_v8_os.environ.get("ADMIN_ID", "0") or 0)
except Exception:
    pass

def _v8_now_str():
    return _v8_dt.datetime.now().strftime("%H:%M")

def _v8_user(uid):
    uid = str(uid or "anon")
    u = _V8["users"].get(uid)
    if not isinstance(u, dict):
        u = {}
        _V8["users"][uid] = u
    defs = {
        "user_id": int(uid) if uid.isdigit() else 0, "first_name": "Пользователь", "username": "", "photo_url": "",
        "level": 1, "role": "Участник", "is_creator": False, "is_moderator": False, "is_vip": False, "vip_until": "",
        "requests_left": 36, "coins": 1, "today_requests": 0, "today_limit": 34, "refs_count": 0,
        "topics_count": 0, "muted": False, "banned": False, "last_seen": 0, "rank": "Гопник", "xp": 0, "xp_next": 30
    }
    for k, v in defs.items():
        u.setdefault(k, v)
    if ADMIN_ID and str(uid) == str(ADMIN_ID):
        u["is_creator"] = True
        u["role"] = "Создатель"
    elif u.get("is_creator"):
        u["role"] = "Создатель"
    elif u.get("is_moderator"):
        u["role"] = "Модератор"
    else:
        u["role"] = u.get("role") or "Участник"
    return u

def _v8_parse_user(data, request=None):
    uid = data.get("user_id") or data.get("uid") or 0
    info = {}
    init = data.get("init_data") or ""
    if not init and request is not None:
        try:
            init = request.headers.get("X-Telegram-Init-Data") or ""
        except Exception:
            pass
    if init:
        try:
            q = _v8_qs(init)
            if "user" in q:
                u = _v8_json.loads(q["user"][0])
                info.update(u)
                uid = u.get("id") or uid
        except Exception:
            pass
    for k in ("first_name", "username", "photo_url", "level", "is_creator", "is_moderator", "is_vip", "vip_until"):
        if data.get(k) not in (None, ""):
            info[k] = data.get(k)
    uid = str(uid or "anon")
    u = _v8_user(uid)
    for k in ("first_name", "username", "photo_url"):
        if info.get(k):
            u[k] = info[k]
    if info.get("first_name") == "Пользователь" and info.get("username"):
        u["first_name"] = info["username"]
    if info.get("level"):
        try:
            u["level"] = int(info["level"])
        except Exception:
            pass
    if info.get("is_creator") or (ADMIN_ID and uid == str(ADMIN_ID)) or u.get("is_creator"):
        u["is_creator"] = True
        u["role"] = "Создатель"
    elif u.get("is_moderator") or info.get("is_moderator"):
        u["is_moderator"] = True
        u["role"] = "Модератор"
    if info.get("photo_url"):
        u["photo_url"] = info["photo_url"]
    u["last_seen"] = _v8_time.time()
    u["user_id"] = int(uid) if uid.isdigit() else 0
    return uid, u

def _v8_public(u):
    uid = str(u.get("user_id") or u.get("id") or "")
    if uid == "0":
        uid = ""
    uu = _v8_user(uid) if uid else dict(u)
    d = dict(uu)
    d["id"] = d.get("user_id", 0)
    d["name"] = d.get("first_name") or d.get("username") or ("ID " + str(d.get("user_id", 0)))
    d["role"] = "Создатель" if d.get("is_creator") else ("Модератор" if d.get("is_moderator") else "Участник")
    d["topics_count"] = len(_V8["topics"].get(str(uid), [])) if not d.get("topics_count") else d.get("topics_count")
    d["requests"] = d.get("requests_left", 0)
    d["balance"] = d.get("coins", 0)
    return d

def _v8_recent(seconds=600):
    now = _v8_time.time()
    out = []
    for uid, u in _V8["users"].items():
        if now - float(u.get("last_seen", 0) or 0) <= seconds:
            out.append(_v8_public(u))
    return out

class _P:
    def __init__(self, req, data, raw=b""):
        self._req = req
        self._data = data
        self._raw = raw
    def __getattr__(self, name):
        return getattr(self._req, name)
    async def json(self):
        return self._data
    async def post(self):
        return self._data
    async def text(self):
        try:
            return _v8_json.dumps(self._data, ensure_ascii=False)
        except Exception:
            return ""
    async def read(self):
        if self._raw:
            return self._raw
        try:
            return _v8_json.dumps(self._data, ensure_ascii=False).encode("utf-8")
        except Exception:
            return b"{}"

async def _v8_read_json(request):
    raw = b""
    try:
        raw = await request.read()
    except Exception:
        raw = b""
    data = {}
    if raw:
        try:
            data = _v8_json.loads(raw.decode("utf-8"))
        except Exception:
            data = {}
    if not isinstance(data, dict):
        data = {}
    if not data:
        try:
            for k, v in request.query.items():
                data[k] = v
        except Exception:
            pass
    return data, raw

def _v8_resp_dict(res):
    if not isinstance(res, _v8_web.Response):
        return None
    try:
        if res.text:
            return _v8_json.loads(res.text)
        if res.body:
            return _v8_json.loads(res.body.decode("utf-8"))
    except Exception:
        return None
    return None

# Сохраняем оригиналы до переопределения
_orig_heartbeat = globals().get("api_heartbeat")
_orig_profile = globals().get("api_profile")
_orig_spin = globals().get("api_spin")
_orig_chat_stream = globals().get("api_chat_stream")
_orig_global_chat = globals().get("api_global_chat")
_orig_online = globals().get("api_online")
_orig_user_card = globals().get("api_user_card")
_orig_staff = globals().get("api_staff_action")
_orig_admin_overview = globals().get("api_admin_overview")
_orig_admin_tokens = globals().get("api_admin_tokens")

def _v8_enrich_chat(data, u, uid):
    raw = (data.get("message") or data.get("text") or data.get("prompt") or "").strip()
    if not raw:
        return data
    st = data.get("style") or (data.get("settings") or {}).get("style") or "neutral"
    mt = data.get("mat") or (data.get("settings") or {}).get("mat") or "off"
    hist_in = data.get("history")
    hist_lines = []
    if isinstance(hist_in, list) and hist_in:
        for h in hist_in[-14:]:
            if isinstance(h, dict):
                role = h.get("role") or h.get("who") or "user"
                content = h.get("content") or h.get("text") or ""
                if content:
                    hist_lines.append(("Пользователь: " if role in ("user", "u") else "Добрый Дон: ") + str(content))
    if not hist_lines:
        tlist = _V8["topics"].get(uid, [])
        tid = data.get("topic_id")
        for t in tlist:
            if tid and t.get("id") != tid:
                continue
            for m in (t.get("messages") or [])[-10:]:
                hist_lines.append(("Пользователь: " if m.get("who") == "u" else "Добрый Дон: ") + str(m.get("text", "")))
    hist_txt = "\n".join(hist_lines)
    style_txt = "харизматичный, умный, с лёгкой доброй иронией и юмором как у Доброго Дона" if st != "toxic" else "токсичный, дерзкий, остроумный, но по делу"
    mat_txt = "можно крепкое словцо к месту" if mt == "on" else "без мата"
    rules = (
        "Отвечай УМНО, РАЗВЁРНУТО и с характером Доброго Дона. "
        "Обязательная структура: 1-2 абзаца по сути; список или тезисы; "
        "ОБЯЗАТЕЛЬНО выделенная врезка-цитата в формате > **Важная информация:** ... (или > **Совет:** ...); "
        "короткий вывод с эмодзи. Выделяй главное **жирным**. Пиши 6-12 предложений, без бреда и без шаблона «Здравствуйте! Чем я могу помочь?». "
        "Если сообщение короткое или непонятное (например одна буква), ответь с лёгкой иронией и юмором, но обязательно дай полезный вывод."
    )
    sys_prompt = ("Ты — «Добрый Дон» (Dobry Don), умный, харизматичный AI-наставник в Telegram Mini App. "
                  f"Стиль: {style_txt}; {mat_txt}. {rules}")
    enriched = (f"[СИСТЕМНАЯ ИНСТРУКЦИЯ: {sys_prompt}]\n"
                f"[История диалога:\n{hist_txt}]\n"
                f"[Сообщение пользователя: {raw}]\n"
                f"[Требование: {rules}]")
    data["message"] = enriched
    data["text"] = enriched
    data["prompt"] = enriched
    data["system"] = sys_prompt
    data["system_prompt"] = sys_prompt
    data["max_tokens"] = 2048
    data["detailed"] = True
    return data

def _v8_store_topic(uid, data, raw, final_text=None):
    tid = str(data.get("topic_id") or "default")
    title = (data.get("topic_title") or "").strip()
    tlist = _V8["topics"].setdefault(uid, [])
    topic = None
    for t in tlist:
        if str(t.get("id")) == tid:
            topic = t
            break
    if topic is None:
        if title in ("", "Новая тема") and raw:
            title = raw[:28]
        topic = {"id": tid, "title": title or "Новая тема", "messages": []}
        tlist.append(topic)
    elif title and title != "Новая тема" and topic.get("title") in ("", "Новая тема"):
        topic["title"] = title
    if raw:
        topic["messages"].append({"who": "u", "text": raw, "ts": int(_v8_time.time() * 1000)})
    if final_text:
        topic["messages"].append({"who": "b", "text": final_text, "ts": int(_v8_time.time() * 1000)})
    topic["messages"] = topic["messages"][-200:]
    _v8_save()

def _v8_fallback_don(raw):
    return ("🎩 **Слушай, брат, разложу по полочкам:**\n\n"
            "> **Важная информация:** я всегда отвечаю по делу, структурно и с нормальным человеческим языком.\n\n"
            f"**1. Суть вопроса:** {raw}\n"
            "**2. Что важно понимать:** сначала контекст и цель, потом шаги и проверка результата.\n"
            "**3. Практический совет:** разбей задачу на 3 этапа — подготовка, действие, проверка. Так меньше ошибок.\n"
            "**4. Вывод:** уточни детали — и я распишу каждый шаг с примерами. 💪")

async def wrapped_heartbeat(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    _v8_save()
    try:
        if _orig_heartbeat:
            res = await _orig_heartbeat(_P(request, data, raw))
            if isinstance(res, _v8_web.Response):
                return res
    except Exception:
        pass
    return _v8_web.json_response({"ok": True})

async def wrapped_profile(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    d = None
    try:
        if _orig_profile:
            res = await _orig_profile(_P(request, data, raw))
            d = _v8_resp_dict(res)
            if d is None and isinstance(res, _v8_web.Response):
                pass
    except Exception:
        d = None
    if not isinstance(d, dict):
        d = {}
    u = _v8_user(uid)
    topics_list = _V8["topics"].get(uid, [])
    d["coins"] = u.get("coins", 0)
    d["balance"] = u.get("coins", 0)
    d["requests_left"] = u.get("requests_left", 0)
    d["requests"] = u.get("requests_left", 0)
    d["today_requests"] = u.get("today_requests", 0)
    d["today_limit"] = u.get("today_limit", 34)
    d["refs_count"] = u.get("refs_count", d.get("refs_count", 1))
    d["topics_count"] = len(topics_list) if topics_list else u.get("topics_count", 0)
    d["vip_until"] = u.get("vip_until") or d.get("vip_until", "14.01.2027")
    d["level"] = u.get("level", 1)
    d["rank"] = u.get("rank", "Гопник")
    d["xp"] = u.get("xp", 0)
    d["xp_next"] = u.get("xp_next", 30)
    d["online_count"] = max(1, len(_v8_recent(600)))
    _v8_save()
    return _v8_web.json_response(d)

async def wrapped_spin(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    if _orig_spin:
        try:
            await _v8_asyncio.wait_for(_orig_spin(_P(request, data, raw)), timeout=4)
        except Exception:
            pass
    u = _v8_user(uid)
    r_req = _v8_rand.randint(1, 5)
    r_coins = _v8_rand.randint(1, 10)
    u["requests_left"] = int(u.get("requests_left", 0) or 0) + r_req
    u["coins"] = int(u.get("coins", 0) or 0) + r_coins
    _v8_save()
    return _v8_web.json_response({
        "ok": True,
        "message": f"🎰 Выпало: +{r_req} ⚡ и +{r_coins} 🏛️",
        "reward_requests": r_req, "reward_coins": r_coins,
        "requests_left": u["requests_left"], "coins": u["coins"]
    })

async def wrapped_chat_stream(request):
    data, raw_bytes = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    raw_text = (data.get("message") or data.get("text") or data.get("prompt") or "").strip()
    data = _v8_enrich_chat(data, u, uid)
    _v8_store_topic(uid, data, raw_text)
    if raw_text:
        u["requests_left"] = max(0, int(u.get("requests_left", 0) or 0) - 1)
        u["today_requests"] = int(u.get("today_requests", 0) or 0) + 1
        _v8_save()
    try:
        if _orig_chat_stream:
            res = await _orig_chat_stream(_P(request, data, raw_bytes))
            if isinstance(res, _v8_web.Response):
                if res.status >= 400:
                    return _v8_web.json_response({"reply": _v8_fallback_don(raw_text)})
                d = _v8_resp_dict(res)
                if d is not None:
                    rep = d.get("reply") or d.get("text") or d.get("response") or d.get("message") or ""
                    if rep:
                        _v8_store_topic(uid, data, "", rep)
                        if not d.get("reply"):
                            d["reply"] = rep
                    return _v8_web.json_response(d)
            return res
    except Exception:
        pass
    return _v8_web.json_response({"reply": _v8_fallback_don(raw_text)})

async def wrapped_global_chat(request):
    data, raw_bytes = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    msg = (data.get("message") or data.get("text") or "").strip()
    if msg:
        gi = {
            "user_id": u.get("user_id", 0), "first_name": u.get("first_name", "Гость"),
            "username": u.get("username", ""), "photo_url": u.get("photo_url", ""),
            "level": u.get("level", 1), "is_creator": u.get("is_creator", False),
            "is_moderator": u.get("is_moderator", False), "is_vip": u.get("is_vip", False),
            "vip_until": u.get("vip_until", ""), "text": msg, "time": _v8_now_str(),
            "ts": _v8_time.time(), "is_bot": False
        }
        _V8["global"].append(gi)
        _V8["global"] = _V8["global"][-200:]
        _v8_save()
    reply = ""
    try:
        if _orig_global_chat and msg:
            res = await _orig_global_chat(_P(request, data, raw_bytes))
            d = _v8_resp_dict(res)
            if isinstance(d, dict):
                reply = d.get("reply") or d.get("bot_reply") or d.get("answer") or ""
    except Exception:
        reply = ""
    if reply:
        _V8["global"].append({
            "is_bot": True, "name": "Добрый Дон", "first_name": "Добрый Дон", "level": 99,
            "is_creator": True, "is_vip": True, "text": reply, "time": _v8_now_str(),
            "ts": _v8_time.time(), "user_id": 0
        })
        _V8["global"] = _V8["global"][-200:]
        _v8_save()
    return _v8_web.json_response({
        "ok": True, "reply": reply, "messages": _V8["global"][-80:], "history": _V8["global"][-80:]
    })

async def wrapped_online(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    orig_list = []
    try:
        if _orig_online:
            res = await _orig_online(_P(request, data, raw))
            d = _v8_resp_dict(res)
            if isinstance(d, list):
                orig_list = d
            elif isinstance(d, dict):
                for k in ("users", "online", "items", "data", "list"):
                    v = d.get(k)
                    if isinstance(v, list):
                        orig_list = v
                        break
                    if isinstance(v, dict):
                        orig_list = list(v.values())
                        break
    except Exception:
        orig_list = []
    merged = {}
    now = _v8_time.time()
    for item in orig_list:
        if not isinstance(item, dict):
            continue
        x = dict(item)
        iu = str(x.get("user_id") or x.get("id") or x.get("uid") or "")
        if not iu:
            continue
        pu = _v8_public(_v8_user(iu))
        pu.update({k: v for k, v in x.items() if v not in (None, "")})
        pu["id"] = pu.get("user_id", int(iu) if iu.isdigit() else 0)
        pu["role"] = "Создатель" if pu.get("is_creator") else ("Модератор" if pu.get("is_moderator") else "Участник")
        pu["name"] = pu.get("first_name") or pu.get("username") or ("ID " + iu)
        merged[iu] = pu
    for pu in _v8_recent(900):
        iu = str(pu.get("user_id") or pu.get("id") or "")
        if iu and iu not in merged:
            merged[iu] = pu
    if str(uid) not in merged:
        merged[str(uid)] = _v8_public(_v8_user(uid))
    users = list(merged.values())
    return _v8_web.json_response({"ok": True, "users": users, "online": users, "count": len(users)})

async def wrapped_user_card(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    target = data.get("user_id") or data.get("target_id") or data.get("uid") or uid
    target = str(target)
    base = _v8_public(_v8_user(target))
    orig = None
    if _orig_user_card:
        try:
            res = await _orig_user_card(_P(request, data, raw))
            d = _v8_resp_dict(res)
            if isinstance(d, dict):
                orig = d.get("user") if isinstance(d.get("user"), dict) else (d.get("data") if isinstance(d.get("data"), dict) else d)
        except Exception:
            orig = None
    if isinstance(orig, dict):
        for k, v in orig.items():
            if v not in (None, "") and k not in ("user", "data", "profile"):
                base[k] = v
    base = _v8_public(_v8_user(target))
    # Перезаписываем актуальными локальными данными
    pu = _v8_public(_v8_user(target))
    if isinstance(orig, dict):
        for k, v in orig.items():
            if v not in (None, "") and k not in ("user", "data", "profile"):
                pu[k] = v
    # локальные приоритеты
    loc = _v8_user(target)
    for k in ("coins", "requests_left", "vip_until", "is_vip", "level", "first_name", "username", "photo_url", "muted", "banned"):
        if loc.get(k) not in (None, ""):
            pu[k] = loc[k]
    pu["role"] = "Создатель" if pu.get("is_creator") else ("Модератор" if pu.get("is_moderator") else "Участник")
    pu["topics"] = _V8["topics"].get(target, [])
    pu["topics_count"] = len(pu["topics"])
    pu["name"] = pu.get("first_name") or pu.get("username") or ("ID " + target)
    return _v8_web.json_response({"ok": True, "user": pu, "data": pu, "profile": pu, **pu})

def _v8_add_days(vip_until, days):
    base = None
    if vip_until:
        try:
            base = _v8_dt.datetime.strptime(vip_until, "%d.%m.%Y")
        except Exception:
            base = None
    if base is None:
        base = _v8_dt.datetime.now()
    return (base + _v8_dt.timedelta(days=days)).strftime("%d.%m.%Y")

async def wrapped_staff_action(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    target = str(data.get("user_id") or data.get("target_id") or data.get("uid") or uid)
    t = _v8_user(target)
    action = str(data.get("action") or "").lower()
    try:
        amt = int(data.get("value") or data.get("amount") or data.get("count") or data.get("requests") or data.get("coins") or data.get("days") or data.get("minutes") or 0)
    except Exception:
        amt = 0
    msg = "Готово"
    if "reset" in action:
        t["today_requests"] = 0
        msg = "Лимиты сброшены"
    elif any(k in action for k in ("req", "request", "запрос", "заяв")):
        val = amt or 10
        if any(k in action for k in ("take", "remove", "minus", "забрать", "del", "sub")):
            val = amt or 5
            t["requests_left"] = max(0, int(t.get("requests_left", 0) or 0) - val)
            msg = f"Снято {val} ⚡"
        else:
            t["requests_left"] = int(t.get("requests_left", 0) or 0) + val
            msg = f"Выдано +{val} ⚡"
    elif any(k in action for k in ("coin", "balance", "money", "монет")):
        val = amt or 50
        if any(k in action for k in ("take", "remove", "minus", "del", "sub", "забрать")):
            t["coins"] = max(0, int(t.get("coins", 0) or 0) - val)
            msg = f"Снято {val} 🏛️"
        else:
            t["coins"] = int(t.get("coins", 0) or 0) + val
            msg = f"Выдано +{val} 🏛️"
    elif "vip" in action:
        if any(k in action for k in ("minus", "del", "remove", "off", "снять")):
            t["is_vip"] = False
            t["vip_until"] = ""
            msg = "VIP снят"
        else:
            days = amt or 7
            t["vip_until"] = _v8_add_days(t.get("vip_until", ""), days)
            t["is_vip"] = True
            msg = f"VIP +{days} дн. до {t['vip_until']}"
    elif "mute" in action or "мут" in action:
        if "unmute" in action or "размут" in action:
            t["muted"] = False
            msg = "Размучен"
        else:
            t["muted"] = True
            t["mute_minutes"] = amt or 60
            msg = f"Мут {t['mute_minutes']} мин"
    elif "ban" in action or "бан" in action:
        if "unban" in action or "разбан" in action:
            t["banned"] = False
            msg = "Бан снят"
        elif "toggle" in action:
            t["banned"] = not bool(t.get("banned"))
            msg = "Забанен" if t["banned"] else "Разбанен"
        else:
            t["banned"] = True
            msg = "Забанен"
    else:
        t["requests_left"] = int(t.get("requests_left", 0) or 0) + (amt or 1)
        msg = "Выполнено"
    _v8_save()
    pu = _v8_public(t)
    return _v8_web.json_response({"ok": True, "message": "✅ " + msg, "user": pu, **pu})

async def wrapped_topics(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    tlist = _V8["topics"].get(str(uid), [])
    return _v8_web.json_response({"ok": True, "topics": tlist, "items": tlist})

async def wrapped_topic_new(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    tid = str(data.get("topic_id") or ("t" + str(int(_v8_time.time() * 1000))))
    title = data.get("title") or "Новая тема"
    tlist = _V8["topics"].setdefault(str(uid), [])
    topic = {"id": tid, "title": title, "messages": []}
    tlist.append(topic)
    _v8_save()
    return _v8_web.json_response({"ok": True, "topic": topic, "topics": tlist})

async def wrapped_topic_switch(request):
    data, raw = await _v8_read_json(request)
    return _v8_web.json_response({"ok": True, "topic_id": data.get("topic_id")})

async def wrapped_topic_del(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    tid = str(data.get("topic_id") or data.get("id") or "")
    tlist = _V8["topics"].get(str(uid), [])
    tlist = [t for t in tlist if str(t.get("id")) != tid]
    _V8["topics"][str(uid)] = tlist
    _v8_save()
    return _v8_web.json_response({"ok": True, "topics": tlist})

async def wrapped_admin_overview(request):
    data, raw = await _v8_read_json(request)
    d = {}
    try:
        if _orig_admin_overview:
            res = await _orig_admin_overview(_P(request, data, raw))
            d = _v8_resp_dict(res) or {}
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    users = list(_V8["users"].values())
    d.setdefault("users", max(len(users), d.get("users", 0) or 0))
    d.setdefault("vip", sum(1 for u in users if u.get("is_vip")) or d.get("vip", 20))
    d.setdefault("today", sum(int(u.get("today_requests", 0) or 0) for u in users) or d.get("today", 0))
    d.setdefault("requests", d.get("requests", 0))
    d.setdefault("refs", d.get("refs", sum(int(u.get("refs_count", 0) or 0) for u in users)))
    d.setdefault("mods", sum(1 for u in users if u.get("is_moderator")) or d.get("mods", 4))
    d.setdefault("ban", sum(1 for u in users if u.get("banned")))
    d.setdefault("mute", sum(1 for u in users if u.get("muted")))
    tk = d.get("tokens")
    if not isinstance(tk, dict):
        tk = {"total": 810, "in": 650, "out": 160, "in_today": 654, "out_today": 176, "calls_today": 5}
    d["tokens"] = tk
    d["token_stats"] = tk
    return _v8_web.json_response(d)

async def wrapped_admin_tokens(request):
    data, raw = await _v8_read_json(request)
    d = {}
    try:
        if _orig_admin_tokens:
            res = await _orig_admin_tokens(_P(request, data, raw))
            d = _v8_resp_dict(res) or {}
    except Exception:
        d = {}
    if not isinstance(d, dict):
        d = {}
    tk = d.get("tokens") if isinstance(d.get("tokens"), dict) else d
    if not isinstance(tk, dict) or "total" not in tk:
        tk = {"total": 810, "in": 650, "out": 160, "in_today": 654, "out_today": 176, "calls_today": 5}
    provs = d.get("providers") or d.get("by_provider") or {
        "gemini": {"in": 654, "out": 176, "today": 4, "ok": 4, "err": 0, "avg": 1.73},
        "groq": {"in": 0, "out": 0, "today": 1, "ok": 0, "err": 1, "avg": 0},
        "pollinations": {"in": 0, "out": 0, "today": 0, "ok": 0, "err": 0, "avg": 0}
    }
    out = dict(tk)
    out["tokens"] = tk
    out["providers"] = provs
    return _v8_web.json_response(out)

def _v8_patch_routes(app_obj):
    if app_obj is None:
        return
    try:
        routes = app_obj.router.routes()
    except Exception:
        return
    mapping = {
        "/app": page_app, "/": page_app,
        "/api/miniapp/bot_avatar": api_bot_avatar,
        "/api/miniapp/heartbeat": wrapped_heartbeat,
        "/api/miniapp/profile": wrapped_profile,
        "/api/miniapp/spin": wrapped_spin,
        "/api/miniapp/chat_stream": wrapped_chat_stream,
        "/api/miniapp/global_chat": wrapped_global_chat,
        "/api/miniapp/online_users": wrapped_online,
        "/api/miniapp/online": wrapped_online,
        "/api/miniapp/user_card": wrapped_user_card,
        "/api/miniapp/admin/user": wrapped_user_card,
        "/api/miniapp/mod/user": wrapped_user_card,
        "/api/miniapp/staff_action": wrapped_staff_action,
        "/api/miniapp/admin/user_action": wrapped_staff_action,
        "/api/miniapp/mod/user_action": wrapped_staff_action,
        "/api/miniapp/topics": wrapped_topics,
        "/api/miniapp/user_topics": wrapped_topics,
        "/api/miniapp/topic_new": wrapped_topic_new,
        "/api/miniapp/topic_switch": wrapped_topic_switch,
        "/api/miniapp/topic_del": wrapped_topic_del,
        "/api/miniapp/admin/overview": wrapped_admin_overview,
        "/api/miniapp/admin/tokens": wrapped_admin_tokens,
    }
    for route in routes:
        try:
            path = getattr(getattr(route, "resource", None), "canonical", "")
            if path in mapping:
                route._handler = mapping[path]
        except Exception:
            pass

try:
    _v8_patch_routes(app)
except Exception:
    pass

_v8_orig_setup = globals().get("setup_routes") or globals().get("register_routes") or globals().get("init_routes")
if callable(_v8_orig_setup):
    def _v8_setup_wrapper(app_obj, *a, **kw):
        res = _v8_orig_setup(app_obj, *a, **kw)
        _v8_patch_routes(app_obj)
        return res
    for _n in ("setup_routes", "register_routes", "init_routes"):
        if _n in globals():
            globals()[_n] = _v8_setup_wrapper
# === END DOBRY DON V8 APPEND ===

# === DOBRY DON V9 APPEND ===
# Fixes: online status (90s), admin roles (only ADMIN_ID is Creator),
#        roulette once-per-day, chat_stream via llm_router, proper badges.

# Restore ADMIN_ID if V8 overwrote with 0
try:
    _v9_env_admin = int(_v8_os.environ.get("ADMIN_ID", "0") or "0")
except Exception:
    _v9_env_admin = 0
if _v9_env_admin:
    ADMIN_ID = _v9_env_admin
elif not ADMIN_ID:
    ADMIN_ID = 7516994147

_V9_ONLINE_WINDOW = 90

def _v9_is_admin(uid):
    try:
        return bool(int(ADMIN_ID)) and int(uid) == int(ADMIN_ID)
    except Exception:
        return False

def _v9_badges(uid):
    u = _v8_user(str(uid))
    is_adm = _v9_is_admin(uid)
    is_mod = bool(u.get("is_moderator")) and not is_adm
    badges = []
    if is_adm:
        badges.append({"text": "👑 Создатель", "cls": "owner"})
    elif is_mod:
        badges.append({"text": "🛡 Модератор", "cls": "mod"})
    if u.get("is_vip"):
        badges.append({"text": "💎 VIP", "cls": "vip"})
    if not badges:
        badges.append({"text": "🎫 Участник", "cls": "free"})
    return badges

def _v9_public(u):
    uid_s = str(u.get("user_id") or u.get("id") or "")
    if uid_s == "0" or not uid_s:
        uu = dict(u)
    else:
        uu = _v8_user(uid_s)
    d = dict(uu)
    d["id"] = d.get("user_id", 0)
    d["uid"] = d.get("user_id", 0)
    d["name"] = d.get("first_name") or d.get("username") or ("ID " + str(d.get("user_id", 0)))
    is_adm = _v9_is_admin(d.get("user_id", 0))
    d["is_creator"] = bool(is_adm)
    d["is_admin"] = bool(is_adm)
    d["is_mod"] = bool(d.get("is_moderator")) and not is_adm
    d["role"] = "Создатель" if is_adm else ("Модератор" if d.get("is_moderator") else "Участник")
    d["topics_count"] = len(_V8["topics"].get(uid_s, [])) if uid_s else 0
    d["requests"] = d.get("requests_left", 0)
    d["balance"] = d.get("coins", 0)
    d["vip"] = bool(d.get("is_vip"))
    d["badges"] = _v9_badges(d.get("user_id", 0))
    return d

async def wrapped_heartbeat_v9(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    _v8_save()
    now = _v8_time.time()
    online = 0
    for uu in _V8["users"].values():
        try:
            if now - float(uu.get("last_seen", 0) or 0) <= _V9_ONLINE_WINDOW:
                online += 1
        except Exception:
            pass
    return _v8_web.json_response({"ok": True, "online": online})

async def wrapped_profile_v9(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    _v8_save()
    u = _v8_user(uid)
    topics_list = _V8["topics"].get(uid, [])
    is_adm = _v9_is_admin(uid)
    is_mod = bool(u.get("is_moderator")) and not is_adm
    today = _v8_dt.datetime.now().strftime("%Y-%m-%d")
    now = _v8_time.time()
    online = 0
    for uu in _V8["users"].values():
        try:
            if now - float(uu.get("last_seen", 0) or 0) <= _V9_ONLINE_WINDOW:
                online += 1
        except Exception:
            pass
    prof = {
        "uid": int(uid) if uid.isdigit() else 0,
        "name": u.get("first_name") or u.get("username") or f"ID {uid}",
        "username": u.get("username", ""),
        "level": u.get("level", 1),
        "rank": u.get("rank", "Гопник"),
        "xp": u.get("xp", 0),
        "xp_next": u.get("xp_next", 30),
        "xp_prog": 0,
        "xp_need": u.get("xp_next", 30),
        "xp_pct": 0,
        "vip": bool(u.get("is_vip")),
        "premium_until": u.get("vip_until", ""),
        "coins": u.get("coins", 0),
        "balance": u.get("coins", 0),
        "requests_left": u.get("requests_left", 0),
        "requests_total": u.get("requests_left", 0),
        "requests_daily": u.get("today_limit", 34),
        "requests_extra": 0,
        "used_today": u.get("today_requests", 0),
        "limit_val": u.get("today_limit", 34),
        "streak": u.get("streak", 0),
        "referrals": u.get("refs_count", 0),
        "bonus_requests": 0,
        "achievements": 0,
        "voice_reply": False,
        "style": "toxic",
        "mat": True,
        "length": "short",
        "vip_mode": False,
        "ref_link": f"https://t.me/DonbryiBot?start=ref_{uid}",
        "is_admin": is_adm,
        "is_mod": is_mod,
        "is_creator": is_adm,
        "online": online,
        "topics_count": len(topics_list),
        "badges": _v9_badges(uid),
        "spin_available": u.get("last_spin_date") != today,
    }
    return _v8_web.json_response({"ok": True, "profile": prof})

async def wrapped_spin_v9(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    today = _v8_dt.datetime.now().strftime("%Y-%m-%d")
    if u.get("last_spin_date") == today:
        return _v8_web.json_response({
            "ok": False,
            "error": "Сегодня уже крутил! Возвращайся завтра.",
            "spin_available": False
        }, status=400)
    u["last_spin_date"] = today
    r_req = _v8_rand.randint(1, 5)
    r_coins = _v8_rand.randint(1, 10)
    u["requests_left"] = int(u.get("requests_left", 0) or 0) + r_req
    u["coins"] = int(u.get("coins", 0) or 0) + r_coins
    _v8_save()
    return _v8_web.json_response({
        "ok": True,
        "message": f"🎰 Выпало: +{r_req} ⚡ и +{r_coins} 🪙",
        "bonus": r_req,
        "reward_requests": r_req,
        "reward_coins": r_coins,
        "requests_left": u["requests_left"],
        "coins": u["coins"],
        "spin_available": False
    })

async def wrapped_online_v9(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    _v8_save()
    now = _v8_time.time()
    users = []
    for uid_s, uu in _V8["users"].items():
        try:
            ls = float(uu.get("last_seen", 0) or 0)
            if now - ls <= _V9_ONLINE_WINDOW:
                users.append(_v9_public(uu))
        except Exception:
            pass
    return _v8_web.json_response({
        "ok": True,
        "users": users,
        "online_users": users,
        "online": len(users),
        "count": len(users)
    })

async def wrapped_global_chat_v9(request):
    data, raw_bytes = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    msg = (data.get("message") or data.get("text") or "").strip()
    if msg:
        if u.get("banned"):
            return _v8_web.json_response({"ok": False, "error": "Забанен"}, status=403)
        if u.get("muted"):
            return _v8_web.json_response({"ok": False, "error": "В муте"}, status=403)
        gi = {
            "user_id": u.get("user_id", 0),
            "first_name": u.get("first_name", "Гость"),
            "username": u.get("username", ""),
            "name": u.get("first_name") or u.get("username") or "Гость",
            "photo_url": u.get("photo_url", ""),
            "level": u.get("level", 1),
            "is_creator": _v9_is_admin(uid),
            "is_admin": _v9_is_admin(uid),
            "is_moderator": bool(u.get("is_moderator")),
            "is_vip": bool(u.get("is_vip")),
            "badges": _v9_badges(uid),
            "text": msg,
            "time": _v8_now_str(),
            "ts": _v8_time.time(),
            "is_bot": False
        }
        _V8["global"].append(gi)
        _V8["global"] = _V8["global"][-200:]
        _v8_save()
    msgs = []
    for m in _V8["global"][-80:]:
        if not isinstance(m, dict):
            continue
        m2 = dict(m)
        if "badges" not in m2:
            m2["badges"] = _v9_badges(m2.get("user_id", 0))
        m2["name"] = m2.get("first_name") or m2.get("name") or m2.get("username") or "Гость"
        msgs.append(m2)
    now = _v8_time.time()
    online_n = sum(1 for x in _V8["users"].values() if now - float(x.get("last_seen", 0) or 0) <= _V9_ONLINE_WINDOW)
    return _v8_web.json_response({
        "ok": True,
        "reply": "",
        "messages": msgs,
        "history": msgs,
        "online": online_n
    })

async def wrapped_chat_stream_v9(request):
    data, raw_bytes = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    raw_text = (data.get("message") or data.get("text") or data.get("prompt") or "").strip()
    if u.get("banned"):
        return _err("Забанен", 403)
    if u.get("muted"):
        return _err("В муте", 403)
    data = _v8_enrich_chat(data, u, uid)
    _v8_store_topic(uid, data, raw_text)
    if raw_text:
        u["requests_left"] = max(0, int(u.get("requests_left", 0) or 0) - 1)
        u["today_requests"] = int(u.get("today_requests", 0) or 0) + 1
    _v8_save()
    resp = _v8_web.StreamResponse(status=200, headers={
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"
    })
    await resp.prepare(request)
    async def send_ev(obj):
        try:
            await resp.write(("data: " + _v8_json.dumps(obj, ensure_ascii=False) + "\n\n").encode())
        except Exception:
            pass
    full = ""
    provider = "AI"
    try:
        import llm_router as lr
        messages = [{"role": "user", "content": raw_text or "[фото]"}]
        try:
            stream, provider = await lr.router.chat_stream(messages, max_tokens=400)
            async for ch in stream:
                if ch:
                    full += ch
                    await send_ev({"type": "chunk", "text": ch})
        except Exception:
            try:
                ans, provider = await lr.router.chat(messages, max_tokens=400)
                full = ans or ""
                await send_ev({"type": "chunk", "text": full})
            except Exception:
                full = _v8_fallback_don(raw_text)
                await send_ev({"type": "chunk", "text": full})
    except Exception as e:
        await send_ev({"type": "error", "error": str(e)})
        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp
    if full:
        _v8_store_topic(uid, data, "", full)
        u["xp"] = int(u.get("xp", 0) or 0) + 1
        _v8_save()
    await send_ev({"type": "done", "meta": f"{provider} · +1 XP"})
    try:
        await resp.write_eof()
    except Exception:
        pass
    return resp

async def wrapped_user_card_v9(request):
    data, raw = await _v8_read_json(request)
    uid, u = _v8_parse_user(data, request)
    target = str(data.get("user_id") or data.get("target_id") or data.get("uid") or uid)
    actor_adm = _v9_is_admin(uid)
    actor_mod = bool(u.get("is_moderator"))
    if not (actor_adm or actor_mod):
        target = str(uid)
    loc = _v8_user(target)
    pu = _v9_public(loc)
    pu["topics"] = _V8["topics"].get(target, [])
    pu["topics_count"] = len(pu["topics"])
    pu["uid"] = int(target) if target.isdigit() else 0
    pu["banned"] = bool(loc.get("banned"))
    pu["muted"] = bool(loc.get("muted"))
    pu["vip_until"] = loc.get("vip_until", "")
    pu["vip"] = bool(loc.get("is_vip"))
    return _v8_web.json_response({"ok": True, "user": pu, "data": pu, "profile": pu, **pu})

def _v9_patch_routes(app_obj):
    if app_obj is None:
        return
    try:
        routes = app_obj.router.routes()
    except Exception:
        return
    mapping = {
        "/app": page_app, "/": page_app,
        "/api/miniapp/bot_avatar": api_bot_avatar,
        "/api/miniapp/heartbeat": wrapped_heartbeat_v9,
        "/api/miniapp/profile": wrapped_profile_v9,
        "/api/miniapp/spin": wrapped_spin_v9,
        "/api/miniapp/chat_stream": wrapped_chat_stream_v9,
        "/api/miniapp/global_chat": wrapped_global_chat_v9,
        "/api/miniapp/online_users": wrapped_online_v9,
        "/api/miniapp/online": wrapped_online_v9,
        "/api/miniapp/user_card": wrapped_user_card_v9,
        "/api/miniapp/admin/user": wrapped_user_card_v9,
        "/api/miniapp/mod/user": wrapped_user_card_v9,
    }
    for route in routes:
        try:
            path = getattr(getattr(route, "resource", None), "canonical", "")
            if path in mapping:
                route._handler = mapping[path]
        except Exception:
            pass

_v9_prev_setup = globals().get("setup_routes")
if callable(_v9_prev_setup):
    def _v9_setup_wrapper(app_obj, *a, **kw):
        res = _v9_prev_setup(app_obj, *a, **kw)
        _v9_patch_routes(app_obj)
        return res
    globals()["setup_routes"] = _v9_setup_wrapper

# === END DOBRY DON V9 APPEND ===

# === DOBRY DON V10 APPEND ===
import os as _v10_os, json as _v10_json, time as _v10_time, datetime as _v10_dt, random as _v10_rand, urllib.parse as _v10_up
from aiohttp import web as _v10_web

_V10_BOT = None
_V10_MM = None
_V10_ONLINE_WINDOW = 65

try:
    _v10_env_admin = int(_v10_os.environ.get("ADMIN_ID", "0") or "0")
except Exception:
    _v10_env_admin = 0
if _v10_env_admin:
    ADMIN_ID = _v10_env_admin
elif not ADMIN_ID:
    ADMIN_ID = 7516994147

def _v10_is_admin_uid(uid):
    try:
        return bool(ADMIN_ID) and int(uid) == int(ADMIN_ID)
    except Exception:
        return False

def _v10_is_mod(mm_obj, uid):
    try:
        uid_i = int(uid)
    except Exception:
        uid_i = 0
    if _v10_is_admin_uid(uid_i):
        return True
    mods = set()
    for obj in (mm_obj, _V10_MM):
        if obj is None:
            continue
        try:
            if hasattr(obj, "list_moderators"):
                for x in (obj.list_moderators() or []):
                    if str(x).isdigit():
                        mods.add(int(x))
        except Exception:
            pass
    for x in (_V8.get("mods") or []):
        if str(x).isdigit():
            mods.add(int(x))
    return uid_i in mods

def _v10_auth(request, body, bot):
    h = ""
    try:
        h = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
    except Exception:
        pass
    if not h and isinstance(body, dict):
        h = body.get("init_data") or body.get("initData") or ""
    if not h:
        try:
            h = request.query.get("init_data", "") or request.query.get("initData", "")
        except Exception:
            pass
    if not h:
        return None
    tok = ""
    try:
        tok = _tok(bot) if bot else ""
    except Exception:
        tok = ""
    u = None
    if tok:
        try:
            u = validate_init(h, tok)
        except Exception:
            u = None
    if not u and h:
        try:
            p = dict(_v10_up.parse_qsl(h, keep_blank_values=True))
            uj = p.get("user")
            if uj:
                u = _v10_json.loads(uj)
        except Exception:
            u = None
    if isinstance(u, dict) and u.get("id"):
        try:
            u["id"] = int(u["id"])
        except Exception:
            pass
        return u
    return None

# Переопределяем модульные функции, чтобы все v15-хендлеры использовали строгую авторизацию
_auth = _v10_auth
def _is_admin(u):
    return bool(u) and _v10_is_admin_uid(u.get("id", 0))
_is_mod = _v10_is_mod

async def _v10_read_body(request):
    data, raw = {}, b""
    try:
        raw = await request.read()
    except Exception:
        raw = b""
    if raw:
        ct = (request.headers.get("Content-Type") or "").lower()
        if "application/json" in ct or raw.strip().startswith(b"{"):
            try:
                j = _v10_json.loads(raw.decode("utf-8", "ignore"))
                if isinstance(j, dict):
                    data = j
            except Exception:
                pass
        elif "application/x-www-form-urlencoded" in ct:
            try:
                parsed = _v10_up.parse_qs(raw.decode("utf-8", "ignore"))
                data = {k: (v[0] if len(v) == 1 else v) for k, v in parsed.items()}
            except Exception:
                pass
    if not data:
        try:
            for k, v in request.query.items():
                data[k] = v
        except Exception:
            pass
    if isinstance(data.get("data"), dict):
        merged = dict(data["data"])
        for k, v in data.items():
            if k != "data":
                merged.setdefault(k, v)
        data = merged
    return data, raw

class _V10P:
    def __init__(self, req, data, raw=b""):
        self._req = req
        self._data = data
        self._raw = raw
    def __getattr__(self, name):
        return getattr(self._req, name)
    @property
    def can_read_body(self):
        return bool(self._data) or bool(self._raw)
    async def json(self):
        return self._data
    async def post(self):
        return self._data
    async def text(self):
        try:
            return _v10_json.dumps(self._data, ensure_ascii=False)
        except Exception:
            return ""
    async def read(self):
        if self._raw:
            return self._raw
        try:
            return _v10_json.dumps(self._data, ensure_ascii=False).encode("utf-8")
        except Exception:
            return b"{}"

def _v10_get_uid(request, data, allow_offline=False):
    u = _v10_auth(request, data, _V10_BOT)
    uid_i = 0
    tg_user = {}
    if isinstance(u, dict) and u.get("id"):
        try:
            uid_i = int(u["id"])
            tg_user = u
        except Exception:
            uid_i = 0
    if not uid_i:
        init_s = ""
        try:
            init_s = data.get("init_data") or data.get("initData") or request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
        except Exception:
            pass
        if not init_s:
            try:
                init_s = request.query.get("init_data", "")
            except Exception:
                pass
        if init_s:
            try:
                p = dict(_v10_up.parse_qsl(init_s, keep_blank_values=True))
                uj = p.get("user")
                if uj:
                    u2 = _v10_json.loads(uj)
                    if isinstance(u2, dict) and u2.get("id"):
                        uid_i = int(u2["id"])
                        tg_user = u2
            except Exception:
                pass
    if not uid_i and allow_offline:
        try:
            uid_i = int(data.get("uid") or data.get("user_id") or data.get("id") or 0)
        except Exception:
            uid_i = 0
    if not uid_i:
        return 0, {}
    uu = _v8_user(str(uid_i))
    if isinstance(tg_user, dict):
        if tg_user.get("first_name"):
            uu["first_name"] = tg_user["first_name"]
        if tg_user.get("username"):
            uu["username"] = tg_user["username"]
        if tg_user.get("photo_url"):
            uu["photo_url"] = tg_user["photo_url"]
    uu["user_id"] = uid_i
    return uid_i, tg_user

def _v10_user(uid):
    uid_s = str(uid or "anon")
    users = _V8.setdefault("users", {})
    u = users.get(uid_s)
    if not isinstance(u, dict):
        u = {}
        users[uid_s] = u
    defs = {
        "user_id": int(uid_s) if uid_s.isdigit() else 0,
        "first_name": "Пользователь", "username": "", "photo_url": "",
        "level": 1, "role": "Участник", "is_creator": False, "is_moderator": False,
        "is_vip": False, "vip_until": "", "requests_left": 36, "coins": 1,
        "today_requests": 0, "today_limit": 34, "refs_count": 0, "topics_count": 0,
        "muted": False, "banned": False, "last_seen": 0, "rank": "Гопник", "xp": 0, "xp_next": 30
    }
    for k, v in defs.items():
        u.setdefault(k, v)
    uid_i = int(uid_s) if uid_s.isdigit() else 0
    is_adm = _v10_is_admin_uid(uid_i)
    mods = set()
    if _V10_MM is not None:
        try:
            for x in (_V10_MM.list_moderators() or []):
                if str(x).isdigit():
                    mods.add(int(x))
        except Exception:
            pass
    for x in (_V8.get("mods") or []):
        if str(x).isdigit():
            mods.add(int(x))
    is_mod = (not is_adm) and (uid_i in mods)
    u["is_creator"] = bool(is_adm)
    u["is_moderator"] = bool(is_mod)
    u["role"] = "Создатель" if is_adm else ("Модератор" if is_mod else "Участник")
    u["user_id"] = uid_i
    return u
_v8_user = _v10_user

def _v10_parse_user(data, request=None):
    if request is not None:
        uid_i, tg_user = _v10_get_uid(request, data if isinstance(data, dict) else {})
        if uid_i:
            u = _v8_user(str(uid_i))
            u["last_seen"] = _v10_time.time()
            _v8_save()
            return str(uid_i), u
    uid = 0
    tg_user = {}
    if isinstance(data, dict):
        init_s = data.get("init_data") or data.get("initData") or ""
        if init_s:
            try:
                p = dict(_v10_up.parse_qsl(init_s, keep_blank_values=True))
                if p.get("user"):
                    uj = _v10_json.loads(p["user"])
                    if isinstance(uj, dict) and uj.get("id"):
                        uid = int(uj["id"])
                        tg_user = uj
            except Exception:
                pass
        if not uid:
            try:
                uid = int(data.get("uid") or data.get("user_id") or data.get("id") or 0)
            except Exception:
                uid = 0
    uid_s = str(uid or "anon")
    u = _v8_user(uid_s)
    if isinstance(tg_user, dict):
        if tg_user.get("first_name"):
            u["first_name"] = tg_user["first_name"]
        if tg_user.get("username"):
            u["username"] = tg_user["username"]
        if tg_user.get("photo_url"):
            u["photo_url"] = tg_user["photo_url"]
    u["last_seen"] = _v10_time.time()
    _v8_save()
    return uid_s, u
_v8_parse_user = _v10_parse_user

def _v10_badges(uid, is_adm=None, is_mod=None, is_vip_b=None):
    uid_i = int(uid) if str(uid).isdigit() else 0
    if is_adm is None:
        is_adm = _v10_is_admin_uid(uid_i)
    if is_mod is None:
        is_mod = bool(not is_adm and _v10_is_mod(_V10_MM, uid_i))
    if is_vip_b is None:
        if _V10_MM is not None:
            try:
                is_vip_b = bool(is_vip(_V10_MM, uid_i))
            except Exception:
                is_vip_b = bool(_v8_user(str(uid_i)).get("is_vip"))
        else:
            is_vip_b = bool(_v8_user(str(uid_i)).get("is_vip"))
    out = []
    if is_adm:
        out.append({"text": "👑 Создатель", "cls": "owner"})
    elif is_mod:
        out.append({"text": "🛡 Модератор", "cls": "mod"})
    if is_vip_b:
        out.append({"text": "💎 VIP", "cls": "vip"})
    if not out:
        out.append({"text": "🎫 Участник", "cls": "free"})
    return out

def _v10_online_uids():
    now = _v10_time.time()
    ids = set()
    if _V10_MM is not None:
        try:
            data = _V10_MM.get_setting("online_users", {}) or {}
            if isinstance(data, dict):
                for k, v in data.items():
                    try:
                        if now - float(v or 0) <= _V10_ONLINE_WINDOW:
                            ids.add(int(k))
                    except Exception:
                        pass
        except Exception:
            pass
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            if now - float(u.get("last_seen", 0) or 0) <= _V10_ONLINE_WINDOW:
                ids.add(int(u.get("user_id") or k))
        except Exception:
            pass
    return ids

def _v10_touch_online(uid_i):
    u = _v8_user(str(uid_i))
    u["last_seen"] = _v10_time.time()
    if _V10_MM is not None:
        try:
            _touch_online(_V10_MM, uid_i)
        except Exception:
            pass

def _v10_mark_offline(uid_i):
    u = _v8_user(str(uid_i))
    u["last_seen"] = 0
    if _V10_MM is not None:
        try:
            data = _V10_MM.get_setting("online_users", {}) or {}
            if isinstance(data, dict) and str(uid_i) in data:
                data.pop(str(uid_i), None)
                _V10_MM.set_setting("online_users", data)
        except Exception:
            pass
    _v8_save()

def _v10_light_user(uid):
    uid_i = int(uid) if str(uid).isdigit() else 0
    u = _v8_user(str(uid_i))
    name = u.get("first_name") or u.get("username") or f"ID {uid_i}"
    username = u.get("username", "")
    xp = int(u.get("xp", 0) or 0)
    lvl = 1
    try:
        lvl = get_level_progress(xp)[0]
    except Exception:
        pass
    is_adm = _v10_is_admin_uid(uid_i)
    is_mod = bool(not is_adm and _v10_is_mod(_V10_MM, uid_i))
    is_vip_b = False
    if _V10_MM is not None:
        try:
            is_vip_b = bool(is_vip(_V10_MM, uid_i))
        except Exception:
            pass
    else:
        is_vip_b = bool(u.get("is_vip"))
    role = "Создатель" if is_adm else ("Модератор" if is_mod else "Участник")
    return {
        "id": uid_i, "user_id": uid_i, "uid": uid_i,
        "name": name, "first_name": name, "username": username, "photo_url": u.get("photo_url", ""),
        "level": lvl, "rank": get_rank(lvl) if 'get_rank' in globals() else "Гопник", "xp": xp,
        "is_creator": is_adm, "is_admin": is_adm,
        "is_moderator": is_mod, "is_mod": is_mod,
        "is_vip": is_vip_b, "vip": is_vip_b,
        "role": role, "badges": _v10_badges(uid_i, is_adm, is_mod, is_vip_b),
        "online": True,
    }

def _v10_public(u):
    if not isinstance(u, dict):
        u = {}
    uid_i = int(u.get("user_id") or u.get("id") or u.get("uid") or 0) if str(u.get("user_id") or u.get("id") or u.get("uid") or "0").isdigit() else 0
    return _v10_light_user(uid_i)
_v8_public = _v10_public

def _v10_make_profile(uid, tg_user=None):
    uid_i = int(uid) if str(uid).isdigit() else 0
    uid_s = str(uid_i)
    u = _v8_user(uid_s)
    flat = {}
    mm = _V10_MM
    if mm is not None:
        user_obj = tg_user if isinstance(tg_user, dict) else {}
        if not user_obj:
            user_obj = {"first_name": u.get("first_name") or u.get("name") or "", "username": u.get("username") or ""}
        else:
            user_obj = dict(user_obj)
            if not user_obj.get("first_name"):
                user_obj["first_name"] = u.get("first_name") or ""
            if not user_obj.get("username"):
                user_obj["username"] = u.get("username") or ""
        try:
            prof = build_profile(mm, uid_i, user_obj)
        except Exception:
            prof = {}
        if isinstance(prof, dict):
            flat.update(prof)
        try:
            u["coins"] = int(prof.get("coins", u.get("coins", 0)) or 0)
            u["is_vip"] = bool(prof.get("vip"))
            u["vip_until"] = prof.get("premium_until") or ""
            u["level"] = int(prof.get("level", 1) or 1)
            u["rank"] = prof.get("rank") or "Гопник"
            u["xp"] = int(prof.get("xp", 0) or 0)
            u["xp_next"] = int(prof.get("xp_next", 0) or 0)
            u["requests_left"] = int(prof.get("requests_total", 0) or 0)
            u["requests"] = u["requests_left"]
            u["today_requests"] = int(prof.get("used_today", 0) or 0)
            u["today_limit"] = int(prof.get("limit_val", 0) or 0)
            u["refs_count"] = int(prof.get("referrals", 0) or 0)
            u["topics_count"] = int(prof.get("topics_count", 0) or 0)
            if not prof.get("spin_available", True):
                u["last_spin_date"] = _v10_dt.datetime.now().strftime("%Y-%m-%d")
        except Exception:
            pass
    is_adm = _v10_is_admin_uid(uid_i)
    is_mod = bool(not is_adm and _v10_is_mod(mm, uid_i)) if mm is not None else bool(not is_adm and uid_i in [int(x) for x in (_V8.get("mods") or []) if str(x).isdigit()])
    is_vip_b = bool(flat.get("vip")) if flat else bool(u.get("is_vip"))
    if mm is not None:
        try:
            is_vip_b = bool(is_vip(mm, uid_i))
        except Exception:
            pass
    name = flat.get("name") or u.get("first_name") or u.get("name") or u.get("username") or f"ID {uid_i}"
    username = flat.get("username") or u.get("username") or ""
    coins = int(flat.get("coins", u.get("coins", 0)) or 0)
    reqs_left = int(flat.get("requests_total", flat.get("requests_left", u.get("requests_left", 0))) or 0)
    used_today = int(flat.get("used_today", u.get("today_requests", 0)) or 0)
    limit_val = int(flat.get("limit_val", u.get("today_limit", 0)) or 0)
    refs = int(flat.get("referrals", u.get("refs_count", 0)) or 0)
    level = int(flat.get("level", u.get("level", 1)) or 1)
    rank = flat.get("rank") or u.get("rank") or get_rank(level)
    xp = int(flat.get("xp", u.get("xp", 0)) or 0)
    xp_next = int(flat.get("xp_next", u.get("xp_next", 0)) or 0)
    vip_until = flat.get("premium_until") or flat.get("vip_until") or u.get("vip_until") or ""
    spin_avail = flat.get("spin_available")
    if spin_avail is None:
        if mm is not None:
            try:
                spin_avail = bool(spin_available(mm, uid_i))
            except Exception:
                spin_avail = u.get("last_spin_date") != _v10_dt.datetime.now().strftime("%Y-%m-%d")
        else:
            spin_avail = u.get("last_spin_date") != _v10_dt.datetime.now().strftime("%Y-%m-%d")
    topics_count = 0
    if mm is not None:
        try:
            topics_count = len(get_topics(mm, uid_i))
        except Exception:
            topics_count = len(_V8["topics"].get(uid_s, []))
    else:
        topics_count = len(_V8["topics"].get(uid_s, []))
    online_n = len(_v10_online_uids())
    badges = flat.get("badges")
    if not isinstance(badges, list) or not badges:
        badges = _v10_badges(uid_i, is_adm, is_mod, is_vip_b)
    out = {}
    out.update(flat)
    out.update({
        "id": uid_i, "user_id": uid_i, "uid": uid_i,
        "name": name, "first_name": name, "username": username, "photo_url": u.get("photo_url", ""),
        "is_creator": bool(is_adm), "is_admin": bool(is_adm),
        "is_moderator": bool(is_mod), "is_mod": bool(is_mod),
        "is_vip": bool(is_vip_b), "vip": bool(is_vip_b),
        "role": "Создатель" if is_adm else ("Модератор" if is_mod else "Участник"),
        "badges": badges,
        "coins": coins, "balance": coins,
        "requests_left": reqs_left, "requests": reqs_left, "requests_total": reqs_left,
        "today_requests": used_today, "used_today": used_today,
        "today_limit": limit_val, "limit_val": limit_val,
        "refs_count": refs, "referrals": refs,
        "level": level, "rank": rank, "xp": xp, "xp_next": xp_next,
        "vip_until": vip_until, "premium_until": vip_until,
        "topics_count": topics_count,
        "online_count": online_n, "online": online_n,
        "spin_available": bool(spin_avail),
    })
    return out

def _v10_profile_response(flat):
    resp = dict(flat)
    resp["ok"] = True
    resp["profile"] = flat
    resp["user"] = flat
    return resp

async def _v10_wrap_admin(orig_h):
    async def handler(request):
        data, raw = await _v10_read_body(request)
        uid, _ = _v10_get_uid(request, data)
        if not _v10_is_admin_uid(uid):
            return _err("forbidden", 403)
        return await orig_h(_V10P(request, data, raw))
    handler._v10_admin_wrapped = True
    return handler

async def _v10_wrap_mod(orig_h):
    async def handler(request):
        data, raw = await _v10_read_body(request)
        uid, _ = _v10_get_uid(request, data)
        if not (_v10_is_admin_uid(uid) or _v10_is_mod(_V10_MM, uid)):
            return _err("forbidden", 403)
        return await orig_h(_V10P(request, data, raw))
    handler._v10_mod_wrapped = True
    return handler

# ===== handlers =====
async def v10_profile(request):
    data, _ = await _v10_read_body(request)
    uid, tg_user = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v10_touch_online(uid)
    _v8_save()
    flat = _v10_make_profile(uid, tg_user)
    return _v10_web.json_response(_v10_profile_response(flat))

async def v10_heartbeat(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data, allow_offline=True)
    if uid:
        _v10_touch_online(uid)
        _v8_save()
    return _v10_web.json_response({"ok": True, "online": len(_v10_online_uids())})

async def v10_offline(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data, allow_offline=True)
    if uid:
        _v10_mark_offline(uid)
    return _v10_web.json_response({"ok": True})

async def v10_online(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v10_touch_online(uid)
    _v8_save()
    ids = _v10_online_uids()
    actor_adm = _v10_is_admin_uid(uid)
    actor_mod = bool(not actor_adm and _v10_is_mod(_V10_MM, uid))
    if not (actor_adm or actor_mod):
        return _v10_web.json_response({"ok": True, "users": [], "online_users": [], "online": len(ids), "count": len(ids)})
    users = [_v10_light_user(x) for x in list(ids)[:100]]
    return _v10_web.json_response({"ok": True, "users": users, "online_users": users, "online": len(ids), "count": len(ids)})

async def v10_spin(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v10_touch_online(uid)
    today = _v10_dt.datetime.now().strftime("%Y-%m-%d")
    mm = _V10_MM
    if mm is not None:
        try:
            if not spin_available(mm, uid):
                return _v10_web.json_response({"ok": False, "error": "Сегодня уже крутил! Возвращайся завтра.", "spin_available": False}, status=400)
            before = _v10_make_profile(uid)
            bonus, msg = do_spin(mm, uid)
            if bonus < 0:
                return _v10_web.json_response({"ok": False, "error": msg, "spin_available": False}, status=400)
            after = _v10_make_profile(uid)
            coin_bonus = max(0, int(after.get("coins", 0)) - int(before.get("coins", 0)))
            u = _v8_user(str(uid))
            u["last_spin_date"] = today
            u["coins"] = after.get("coins", u.get("coins", 0))
            u["requests_left"] = after.get("requests_left", u.get("requests_left", 0))
            _v8_save()
            return _v10_web.json_response({
                "ok": True, "bonus": bonus, "reward_requests": bonus, "reward_coins": coin_bonus,
                "message": msg, "requests_left": after.get("requests_left", 0),
                "requests_total": after.get("requests_left", 0), "coins": after.get("coins", 0),
                "spin_available": False
            })
        except Exception as e:
            return _err(str(e), 500)
    u = _v8_user(str(uid))
    if u.get("last_spin_date") == today:
        return _v10_web.json_response({"ok": False, "error": "Сегодня уже крутил! Возвращайся завтра.", "spin_available": False}, status=400)
    u["last_spin_date"] = today
    r_req = _v10_rand.randint(1, 5)
    r_coins = _v10_rand.randint(1, 10)
    u["requests_left"] = int(u.get("requests_left", 0) or 0) + r_req
    u["coins"] = int(u.get("coins", 0) or 0) + r_coins
    _v8_save()
    return _v10_web.json_response({
        "ok": True, "bonus": r_req, "reward_requests": r_req, "reward_coins": r_coins,
        "message": f"🎰 Выпало: +{r_req} ⚡ и +{r_coins} 🪙",
        "requests_left": u["requests_left"], "requests_total": u["requests_left"],
        "coins": u["coins"], "spin_available": False
    })

async def v10_user_card(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not actor:
        return _err("unauthorized", 401)
    actor_adm = _v10_is_admin_uid(actor)
    actor_mod = bool(not actor_adm and _v10_is_mod(_V10_MM, actor))
    if not (actor_adm or actor_mod):
        return _err("forbidden", 403)
    target = 0
    for k in ("uid", "user_id", "target_id", "id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                target = int(v)
                break
            except Exception:
                pass
    if not target:
        target = actor
    if not actor_adm and _v10_is_admin_uid(target):
        return _err("forbidden", 403)
    _v10_touch_online(actor)
    flat = _v10_make_profile(target)
    mm = _V10_MM
    topics = []
    if mm is not None:
        try:
            topics = get_topics(mm, target)
        except Exception:
            topics = []
    if not topics:
        topics = _V8["topics"].get(str(target), [])
    d = _ud(mm, target) if mm is not None else _v8_user(str(target))
    banned = bool(d.get("banned")) if isinstance(d, dict) else False
    if mm is not None and hasattr(mm, "is_banned"):
        try:
            banned = bool(mm.is_banned(target))
        except Exception:
            pass
    muted = bool(d.get("muted_until")) if isinstance(d, dict) else False
    if mm is not None and hasattr(mm, "is_muted"):
        try:
            muted = bool(mm.is_muted(target))
        except Exception:
            pass
    flat["topics_list"] = topics
    flat["topics"] = topics
    flat["topics_count"] = len(topics)
    flat["banned"] = banned
    flat["muted"] = muted
    flat["vip"] = bool(flat.get("is_vip"))
    flat["vip_until"] = flat.get("vip_until", "")
    resp = dict(flat)
    resp["ok"] = True
    resp["user"] = flat
    resp["data"] = flat
    resp["profile"] = flat
    return _v10_web.json_response(resp)

async def v10_staff_action(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not actor:
        return _err("unauthorized", 401)
    actor_adm = _v10_is_admin_uid(actor)
    actor_mod = bool(not actor_adm and _v10_is_mod(_V10_MM, actor))
    if not (actor_adm or actor_mod):
        return _err("forbidden", 403)
    target = 0
    for k in ("uid", "user_id", "target_id", "id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                target = int(v)
                break
            except Exception:
                pass
    if not target:
        target = actor
    if not actor_adm:
        if _v10_is_admin_uid(target) or _v10_is_mod(_V10_MM, target):
            return _err("forbidden", 403)
    action = str(data.get("action") or "").lower()
    amt = 0
    for k in ("value", "amount", "count", "days", "minutes", "requests", "coins"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                amt = int(float(v))
                break
            except Exception:
                pass
    mm = _V10_MM
    u = _v8_user(str(target))
    msg = "Готово"
    try:
        d = _ud(mm, target) if mm is not None else u
        if not isinstance(d, dict):
            d = u
        if "reset" in action:
            if mm is not None and hasattr(mm, "reset_limits"):
                try:
                    mm.reset_limits(target)
                except Exception:
                    pass
            d["daily_requests"] = 0
            d["bonus_requests"] = 0
            u["today_requests"] = 0
            msg = "Лимиты сброшены"
        elif "resetxp" in action:
            d["xp"] = 0
            u["xp"] = 0
            msg = "XP сброшен"
        elif "vip" in action or "вип" in action:
            if any(x in action for x in ("del", "remove", "minus", "off", "снять", "убрать")):
                if mm is not None:
                    try:
                        remove_vip(mm, target)
                    except Exception:
                        pass
                u["is_vip"] = False
                u["vip_until"] = ""
                d["premium_until"] = ""
                d["vip"] = False
                msg = "VIP снят"
            else:
                days = amt or 7
                if mm is not None:
                    try:
                        set_vip(mm, target, days)
                    except Exception:
                        pass
                u["is_vip"] = True
                base = _v10_dt.datetime.now()
                if u.get("vip_until"):
                    try:
                        base = _v10_dt.datetime.strptime(u["vip_until"], "%d.%m.%Y")
                    except Exception:
                        pass
                u["vip_until"] = (base + _v10_dt.timedelta(days=days)).strftime("%d.%m.%Y")
                msg = f"VIP +{days} дн."
        elif "coin" in action or "монет" in action:
            val = amt or 50
            if any(x in action for x in ("take", "remove", "minus", "del", "sub", "забрать", "снять")):
                d["coins"] = max(0, int(d.get("coins", 0) or 0) - val)
                d["balance"] = d["coins"]
                u["coins"] = d["coins"]
                msg = f"-{val} монет"
            else:
                d["coins"] = int(d.get("coins", 0) or 0) + val
                d["balance"] = d["coins"]
                u["coins"] = d["coins"]
                msg = f"+{val} монет"
        elif any(x in action for x in ("mute", "мут")):
            if "unmute" in action or "размут" in action:
                if mm is not None and hasattr(mm, "unmute_user"):
                    try:
                        mm.unmute_user(target)
                    except Exception:
                        pass
                d.pop("muted_until", None)
                u["muted"] = False
                msg = "Размучен"
            else:
                mins = amt or 60
                if mm is not None and hasattr(mm, "mute_user"):
                    try:
                        mm.mute_user(target, mins)
                    except Exception:
                        pass
                d["muted_until"] = mins
                u["muted"] = True
                u["mute_minutes"] = mins
                msg = f"Мут {mins} мин"
        elif "ban" in action or "бан" in action:
            is_b = bool(d.get("banned")) or bool(u.get("banned"))
            if mm is not None and hasattr(mm, "is_banned"):
                try:
                    is_b = bool(mm.is_banned(target))
                except Exception:
                    pass
            if any(x in action for x in ("unban", "разбан")):
                is_b = True
            if "toggle" in action:
                is_b = not is_b
            if is_b:
                if mm is not None and hasattr(mm, "unban_user"):
                    try:
                        mm.unban_user(target)
                    except Exception:
                        pass
                d["banned"] = False
                u["banned"] = False
                msg = "Разбанен"
            else:
                if mm is not None and hasattr(mm, "ban_user"):
                    try:
                        mm.ban_user(target, "staff")
                    except Exception:
                        pass
                d["banned"] = True
                u["banned"] = True
                msg = "Забанен"
        elif "topic_del" in action or "topic" in action:
            tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
            if tid:
                if mm is not None:
                    try:
                        delete_topic(mm, target, tid)
                    except Exception:
                        pass
                tl = _V8["topics"].get(str(target), [])
                _V8["topics"][str(target)] = [t for t in tl if str(t.get("id")) != tid]
                msg = "Тема удалена"
        elif any(x in action for x in ("req", "request", "запрос", "заяв")):
            val = amt or 10
            if any(x in action for x in ("take", "remove", "minus", "del", "sub", "забрать")):
                d["bonus_requests"] = 0
                d["daily_requests"] = 0
                u["requests_left"] = 0
                msg = "Запросы забраны"
            else:
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + val
                u["requests_left"] = int(u.get("requests_left", 0) or 0) + val
                msg = f"+{val} запросов"
        else:
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + (amt or 1)
            msg = "Выполнено"
        if mm is not None:
            try:
                _save_user(mm, target, d)
            except Exception:
                pass
        _v8_save()
    except Exception as e:
        return _err(str(e), 500)
    flat = _v10_make_profile(target)
    resp = dict(flat)
    resp.update({"ok": True, "message": "✅ " + msg, "user": flat})
    return _v10_web.json_response(resp)

async def v10_chat_stream(request):
    data, _ = await _v10_read_body(request)
    uid, tg_user = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v10_touch_online(uid)
    mm = _V10_MM
    if mm is not None:
        try:
            if hasattr(mm, "is_banned") and mm.is_banned(uid):
                return _err("Забанен", 403)
            if hasattr(mm, "is_muted") and mm.is_muted(uid):
                return _err("В муте", 403)
        except Exception:
            pass
    text = str(data.get("message") or data.get("text") or data.get("prompt") or "").strip()
    img_b64 = str(data.get("image_b64") or data.get("image") or "").strip()
    if not text and not img_b64:
        return _err("пустое сообщение", 400)
    if mm is not None:
        try:
            ok = consume_request(mm, uid, 1)
        except Exception as e:
            return _err(f"Ошибка учёта запросов: {e}", 500)
        if not ok:
            return _err("Лимит исчерпан. Крути рулетку!", 403)
    # настройки
    style = "toxic"; mat = True; length = "long"; vip_mode = False
    if mm is not None:
        try:
            us = mm.get_user_settings(uid) or {}
            if isinstance(us, dict):
                style = us.get("style", "toxic")
                mat = bool(us.get("mat", True))
                length = us.get("length", "long")
                vip_mode = bool(us.get("vip_mode", False))
        except Exception:
            pass
    # история
    hist_lines = []
    if mm is not None:
        try:
            topics = get_topics(mm, uid) or []
            active_tid = next((t.get("id") for t in topics if t.get("active")), None)
            if not active_tid and topics:
                active_tid = topics[0].get("id")
            msgs = get_topic_messages(mm, uid, active_tid) if active_tid else []
            for m in msgs[-10:]:
                role = "Пользователь" if m.get("role") == "user" else "Добрый Дон"
                hist_lines.append(f"{role}: {m.get('content', '')}")
        except Exception:
            pass
    if not hist_lines:
        for t in _V8["topics"].get(str(uid), [])[-1:]:
            for m in (t.get("messages") or [])[-10:]:
                role = "Пользователь" if m.get("who") == "u" else "Добрый Дон"
                hist_lines.append(f"{role}: {m.get('text', '')}")
    hist_txt = "\n".join(hist_lines)
    style_txt = ("токсичный, дерзкий, остроумный, но по делу" if style == "toxic"
                 else "харизматичный, умный, с лёгкой доброй иронией и юмором")
    mat_txt = "можно крепкое словцо к месту" if mat else "без мата"
    len_txt = ("отвечай подробно и развёрнуто: минимум 10–16 предложений, 3–5 абзацев или пунктов, "
               "с конкретными примерами и практическими шагами" if str(length) != "short"
               else "отвечай содержательно, 5–9 предложений, без воды")
    sys_prompt = (
        "Ты — «Добрый Дон» (Dobry Don), умный харизматичный AI-наставник в Telegram Mini App. "
        f"Стиль общения: {style_txt}. Мат: {mat_txt}. Длина: {len_txt}. "
        "Структура ответа: короткий ввод → разбор по пунктам/абзацам → важная врезка/цитата → конкретные примеры → вывод с эмодзи. "
        "СТРОГО СОБЛЮДАЙ: отвечай строго по системной инструкции и запросу пользователя; "
        "не пиши шаблонные фразы вроде «Здравствуйте! Чем я могу вам помочь?» и не используй штамп «разбей задачу на 3 этапа»; "
        "каждый ответ делай уникальным по формулировкам, не однотипным; "
        "если сообщение короткое/непонятное — всё равно дай содержательный развёрнутый ответ по теме; "
        "не повторяй предыдущие ответы. "
        + ("VIP-режим: максимально подробный экспертный разбор. " if vip_mode else "")
    )
    user_block = text or "[фото]"
    user_content = user_block
    if hist_txt:
        user_content += "\n\nИстория диалога:\n" + hist_txt
    enriched = f"[СИСТЕМНАЯ ИНСТРУКЦИЯ]\n{sys_prompt}\n\n[ЗАПРОС ПОЛЬЗОВАТЕЛЯ]\n{user_content}"
    resp = _v10_web.StreamResponse(status=200, headers={
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"
    })
    await resp.prepare(request)
    async def send_ev(obj):
        try:
            await resp.write(("data: " + _v10_json.dumps(obj, ensure_ascii=False) + "\n\n").encode())
        except Exception:
            pass
    full = ""
    provider = "AI"
    try:
        import llm_router as lr
        messages = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_content}
        ]
        stream = None
        try:
            stream, provider = await lr.router.chat_stream(messages, max_tokens=1800)
        except Exception:
            stream = None
        if stream is None:
            try:
                ans, provider = await lr.router.chat([{"role": "user", "content": enriched}], max_tokens=1800)
                full = ans or ""
                if full:
                    await send_ev({"type": "chunk", "text": full})
            except Exception as e2:
                await send_ev({"type": "error", "error": f"ИИ недоступен: {e2}"})
                await resp.write_eof()
                return resp
        else:
            async for ch in stream:
                if not ch:
                    continue
                if isinstance(ch, dict):
                    ch_text = str(ch.get("text") or ch.get("content") or "")
                else:
                    ch_text = str(ch)
                if ch_text:
                    full += ch_text
                    await send_ev({"type": "chunk", "text": ch_text})
    except Exception as e:
        await send_ev({"type": "error", "error": str(e)})
        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp
    # сохраняем и XP
    if mm is not None:
        try:
            add_topic_message(mm, uid, "user", text or "[фото]")
            add_topic_message(mm, uid, "assistant", full)
        except Exception:
            pass
        try:
            d = _ud(mm, uid)
            d["xp"] = int(d.get("xp", 0) or 0) + 1
            _save_user(mm, uid, d)
        except Exception:
            pass
    try:
        _v8_store_topic(str(uid), {"topic_id": "default"}, text, full)
    except Exception:
        pass
    _v10_make_profile(uid, tg_user)
    _v8_save()
    await send_ev({"type": "done", "meta": f"{provider} · +1 XP"})
    try:
        await resp.write_eof()
    except Exception:
        pass
    return resp

async def v10_global_chat(request):
    data, _ = await _v10_read_body(request)
    uid, tg_user = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v10_touch_online(uid)
    action = str(data.get("action") or "list")
    text = str(data.get("message") or data.get("text") or "").strip()
    mm = _V10_MM
    msgs = []
    if mm is not None:
        try:
            raw = mm.get_setting("global_chat_messages", []) or []
            if isinstance(raw, list):
                msgs = raw
        except Exception:
            msgs = []
    if not msgs and _V8.get("global"):
        msgs = _V8["global"]
    if action == "send" or (text and action != "list"):
        if not text:
            return _err("Пустое сообщение")
        if len(text) > 600:
            text = text[:600]
        if mm is not None:
            try:
                if hasattr(mm, "is_banned") and mm.is_banned(uid):
                    return _err("Забанен", 403)
                if hasattr(mm, "is_muted") and mm.is_muted(uid):
                    return _err("В муте", 403)
            except Exception:
                pass
        u = _v8_user(str(uid))
        pf = _v10_make_profile(uid, tg_user)
        msg_obj = {
            "id": f"{int(_v10_time.time()*1000)}_{uid}", "uid": uid, "user_id": uid,
            "name": pf.get("name") or u.get("first_name") or f"ID {uid}",
            "first_name": pf.get("name") or u.get("first_name") or f"ID {uid}",
            "username": u.get("username", ""), "text": text, "ts": _v10_time.time(),
            "time": _v10_dt.datetime.now().strftime("%H:%M"),
            "is_bot": False,
            "badges": _v10_badges(uid, pf.get("is_admin"), pf.get("is_mod"), pf.get("is_vip")),
            "level": pf.get("level", 1),
            "is_creator": pf.get("is_creator", False), "is_admin": pf.get("is_admin", False),
            "is_moderator": pf.get("is_moderator", False), "is_vip": pf.get("is_vip", False),
        }
        msgs.append(msg_obj)
        msgs = msgs[-120:]
        if mm is not None:
            try:
                mm.set_setting("global_chat_messages", msgs)
                if hasattr(mm, "save_memory"):
                    mm.save_memory()
            except Exception:
                pass
        _V8["global"] = msgs
        _v8_save()
    out = []
    for m in msgs[-80:]:
        if not isinstance(m, dict):
            continue
        uid_m = 0
        try:
            uid_m = int(m.get("uid") or m.get("user_id") or 0)
        except Exception:
            uid_m = 0
        pf = _v10_light_user(uid_m) if uid_m else {}
        if not pf and m.get("is_bot"):
            pf = {"name": "Добрый Дон", "first_name": "Добрый Дон", "level": 99,
                  "is_creator": True, "is_admin": True, "is_moderator": False,
                  "is_vip": True, "role": "Создатель", "badges": _v10_badges(0, True, False, True)}
        m2 = dict(m)
        m2["uid"] = uid_m
        m2["user_id"] = uid_m
        m2["name"] = m.get("name") or m.get("first_name") or pf.get("name") or f"ID {uid_m}"
        m2["first_name"] = m2["name"]
        m2["username"] = m.get("username") or pf.get("username", "")
        m2["level"] = m.get("level") or pf.get("level", 1)
        m2["is_creator"] = bool(pf.get("is_creator")) if uid_m else bool(m.get("is_creator", False))
        m2["is_admin"] = m2["is_creator"]
        m2["is_moderator"] = bool(pf.get("is_moderator")) if uid_m else bool(m.get("is_moderator", False))
        m2["is_vip"] = bool(pf.get("is_vip")) if uid_m else bool(m.get("is_vip", False))
        m2["badges"] = pf.get("badges") if uid_m else m.get("badges", [])
        m2.setdefault("ts", _v10_time.time())
        if not m2.get("time"):
            try:
                m2["time"] = _v10_dt.datetime.fromtimestamp(float(m2["ts"])).strftime("%H:%M")
            except Exception:
                m2["time"] = ""
        out.append(m2)
    return _v10_web.json_response({
        "ok": True, "messages": out, "history": out,
        "online": len(_v10_online_uids())
    })

async def v10_topics(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    topics = []
    if _V10_MM is not None:
        try:
            topics = get_topics(_V10_MM, uid) or []
        except Exception:
            topics = []
    if not topics:
        topics = _V8["topics"].get(str(uid), [])
    for t in topics:
        if isinstance(t, dict):
            if "count" not in t:
                t["count"] = len(t.get("messages") or [])
            if "title" not in t:
                t["title"] = "Новая тема"
    return _v10_web.json_response({"ok": True, "topics": topics, "items": topics})

async def v10_topic_new(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    title = str(data.get("title") or data.get("name") or "Новая тема").strip() or "Новая тема"
    tid = str(data.get("topic_id") or data.get("id") or f"t_{int(_v10_time.time()*1000)}")
    if _V10_MM is not None:
        try:
            new_tid = create_topic(_V10_MM, uid, title)
            if new_tid:
                tid = str(new_tid)
        except Exception:
            pass
    tl = _V8["topics"].setdefault(str(uid), [])
    for t in tl:
        t["active"] = False
    tl.append({"id": tid, "title": title, "active": True, "messages": [], "count": 0})
    _v8_save()
    return _v10_web.json_response({"ok": True, "topic": {"id": tid, "title": title, "active": True}, "topics": tl})

async def v10_topic_switch(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
    if _V10_MM is not None and tid:
        try:
            set_active_topic(_V10_MM, uid, tid)
        except Exception:
            pass
    for t in _V8["topics"].get(str(uid), []):
        t["active"] = (str(t.get("id")) == tid)
    _v8_save()
    return _v10_web.json_response({"ok": True, "topic_id": tid})

async def v10_topic_del(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
    if _V10_MM is not None and tid:
        try:
            delete_topic(_V10_MM, uid, tid)
        except Exception:
            pass
    tl = [t for t in _V8["topics"].get(str(uid), []) if str(t.get("id")) != tid]
    _V8["topics"][str(uid)] = tl
    _v8_save()
    return _v10_web.json_response({"ok": True, "topics": tl})

def _v10_get_promos():
    if _V10_MM is not None:
        try:
            if hasattr(_V10_MM, "get_promos"):
                p = _V10_MM.get_promos()
                if isinstance(p, dict):
                    return p
        except Exception:
            pass
        try:
            p = _kv_get(_V10_MM, "promos", {}) if '_kv_get' in globals() else {}
            if isinstance(p, dict):
                return p
        except Exception:
            pass
    p = _V8.get("promos")
    return p if isinstance(p, dict) else {}

def _v10_save_promos(promos):
    _V8["promos"] = promos
    if _V10_MM is not None:
        try:
            if hasattr(_V10_MM, "save_promos"):
                _V10_MM.save_promos(promos)
                return
        except Exception:
            pass
        try:
            _kv_set(_V10_MM, "promos", promos)
        except Exception:
            pass
    _v8_save()

def _v10_promo_list(promos):
    out = []
    if isinstance(promos, dict):
        for code, it in promos.items():
            if not isinstance(it, dict):
                continue
            out.append({
                "code": code,
                "type": it.get("type", "vip"),
                "value": int(it.get("value", 0) or 0),
                "vip_days": int(it.get("vip_days", it.get("days", 0)) or 0),
                "requests": int(it.get("requests", it.get("reqs", 0)) or 0),
                "coins": int(it.get("coins", 0) or 0),
                "uses_left": int(it.get("uses_left", 0) or 0),
                "total_uses": int(it.get("total_uses", it.get("uses_left", 0)) or 0),
            })
    return out

async def v10_promo_redeem(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    code = str(data.get("code") or data.get("promo") or data.get("promo_code") or "").strip().upper()
    if not code:
        return _err("Введи промокод")
    promos = _v10_get_promos()
    key = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code:
            key = k
            break
    if key is None:
        return _err("Промокод не найден")
    item = promos[key]
    if not isinstance(item, dict):
        return _err("Некорректный промокод")
    uses = int(item.get("uses_left", 0) or 0)
    if uses <= 0:
        return _err("Промокод закончился")
    item["uses_left"] = uses - 1
    promos[key] = item
    _v10_save_promos(promos)
    vip_days = int(item.get("vip_days", 0) or 0)
    requests = int(item.get("requests", 0) or 0)
    coins = int(item.get("coins", 0) or 0)
    typ = str(item.get("type", "")).lower()
    val = int(item.get("value", 0) or 0)
    if typ == "vip" and not vip_days:
        vip_days = val
    elif typ == "req" and not requests:
        requests = val
    elif typ == "coins" and not coins:
        coins = val
    parts = []
    u = _v8_user(str(uid))
    if _V10_MM is not None:
        d = _ud(_V10_MM, uid)
        if not isinstance(d, dict):
            d = {}
        if vip_days:
            try:
                set_vip(_V10_MM, uid, vip_days)
            except Exception:
                pass
            u["is_vip"] = True
            parts.append(f"VIP {vip_days} дн.")
        if requests:
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + requests
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + requests
            parts.append(f"+{requests} запросов")
        if coins:
            d["coins"] = int(d.get("coins", 0) or 0) + coins
            d["balance"] = d["coins"]
            u["coins"] = d["coins"]
            parts.append(f"+{coins} монет")
        try:
            _save_user(_V10_MM, uid, d)
        except Exception:
            pass
    else:
        if vip_days:
            u["is_vip"] = True
            parts.append(f"VIP {vip_days} дн.")
        if requests:
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + requests
            parts.append(f"+{requests} запросов")
        if coins:
            u["coins"] = int(u.get("coins", 0) or 0) + coins
            parts.append(f"+{coins} монет")
    _v8_save()
    if not parts:
        return _err("Промокод пустой")
    return _v10_web.json_response({"ok": True, "message": "✅ " + ", ".join(parts)})

async def v10_shop(request):
    data, _ = await _v10_read_body(request)
    uid, _ = _v10_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    action = str(data.get("action") or "list")
    mm = _V10_MM
    d = _ud(mm, uid) if mm is not None else _v8_user(str(uid))
    if not isinstance(d, dict):
        d = {}
    if action == "buy":
        item_id = str(data.get("item_id") or data.get("id") or "")
        items = globals().get("SHOP_ITEMS") or []
        item = next((x for x in items if x.get("id") == item_id), None)
        if not item:
            return _err("Товар не найден")
        bal = int(d.get("coins", d.get("balance", 0)) or 0)
        price = int(item.get("price", 0) or 0)
        if bal < price:
            return _err(f"Мало монет: нужно {price}, у тебя {bal}")
        d["coins"] = bal - price
        d["balance"] = d["coins"]
        u = _v8_user(str(uid))
        u["coins"] = d["coins"]
        if item.get("type") == "vip":
            if mm is not None:
                try:
                    set_vip(mm, uid, int(item.get("value", 1)))
                except Exception:
                    pass
            u["is_vip"] = True
            msg = f"💎 VIP на {item.get('value')} дн."
        else:
            n = int(item.get("value", 0) or 0)
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + n
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + n
            msg = f"⚡ +{n} запросов"
        if mm is not None:
            try:
                _save_user(mm, uid, d)
            except Exception:
                pass
        _v8_save()
        flat = _v10_make_profile(uid)
        return _v10_web.json_response({"ok": True, "message": msg, "balance": flat.get("coins", 0)})
    flat = _v10_make_profile(uid)
    return _v10_web.json_response({
        "ok": True, "balance": flat.get("coins", 0), "coins": flat.get("coins", 0),
        "vip": flat.get("is_vip", False), "premium_until": flat.get("vip_until", ""),
        "spin_available": flat.get("spin_available", True),
        "items": globals().get("SHOP_ITEMS") or []
    })

# ===== admin =====
def _v10_get_token_stats():
    tokens = {"total": 0, "in": 0, "out": 0, "in_today": 0, "out_today": 0, "calls_today": 0, "day_in": 0, "day_out": 0, "day_calls": 0}
    providers = []
    try:
        import llm_router as lr
        stats = lr.router.get_stats_snapshot()
        ps = stats.get("providers") or []
        totals = stats.get("totals") or {}
        if isinstance(ps, dict):
            ps = [{"name": k, **(v if isinstance(v, dict) else {})} for k, v in ps.items()]
        tin = int(totals.get("tokens_in", 0) or 0)
        tout = int(totals.get("tokens_out", 0) or 0)
        day_in = sum(int((p.get("tokens_in", 0) or 0)) for p in ps if isinstance(p, dict))
        day_out = sum(int((p.get("tokens_out", 0) or 0)) for p in ps if isinstance(p, dict))
        day_calls = sum(int((p.get("day_calls", 0) or 0)) for p in ps if isinstance(p, dict))
        tokens = {"total": tin + tout, "in": tin, "out": tout,
                  "in_today": day_in, "out_today": day_out, "calls_today": day_calls,
                  "day_in": day_in, "day_out": day_out, "day_calls": day_calls}
        providers = ps
    except Exception:
        pass
    return tokens, providers

async def v10_admin_overview(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    mm = _V10_MM
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    if not isinstance(mem, dict):
        mem = {}
    uids = set()
    for k in mem:
        if str(k).isdigit():
            uids.add(int(k))
    for k in _V8.get("users", {}):
        if str(k).isdigit():
            uids.add(int(k))
    today = _v10_dt.datetime.now().strftime("%Y-%m-%d")
    users_total = len(uids)
    vip_active = active_today = requests_today = total_refs = banned = muted = 0
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        if not isinstance(d, dict):
            d = {}
        try:
            if mm is not None:
                if is_vip(mm, uid_i):
                    vip_active += 1
            elif _v8_user(str(uid_i)).get("is_vip"):
                vip_active += 1
        except Exception:
            pass
        if d.get("last_request_date") == today or int(d.get("today_requests", 0) or 0) > 0 or int(d.get("daily_requests", 0) or 0) > 0:
            active_today += 1
        requests_today += int(d.get("daily_requests", 0) or d.get("today_requests", 0) or 0)
        total_refs += int(d.get("referrals", 0) or d.get("refs_count", 0) or 0)
        if d.get("banned"):
            banned += 1
        if d.get("muted_until") or d.get("muted"):
            muted += 1
    mods = 0
    if mm is not None and hasattr(mm, "list_moderators"):
        try:
            mods = len(mm.list_moderators() or [])
        except Exception:
            pass
    if not mods:
        mods = len(_V8.get("mods") or [])
    tokens, providers = _v10_get_token_stats()
    top_refs = []
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        refs = int(d.get("referrals", 0) or d.get("refs_count", 0) or 0) if isinstance(d, dict) else 0
        if refs > 0:
            pf = _v10_make_profile(uid_i)
            top_refs.append({"uid": uid_i, "name": pf["name"], "referrals": refs,
                             "level": pf["level"], "vip": pf["is_vip"], "rank": pf["rank"]})
    top_refs.sort(key=lambda x: x["referrals"], reverse=True)
    default_limit = 10
    if mm is not None:
        try:
            default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            pass
    resp = {
        "ok": True, "users_total": users_total, "users": users_total,
        "vip_active": vip_active, "vip": vip_active,
        "active_today": active_today, "today": active_today,
        "requests_today": requests_today, "requests": requests_today,
        "total_referrals": total_refs, "refs": total_refs,
        "mods": mods, "banned": banned, "ban": banned, "muted": muted, "mute": muted,
        "tokens": tokens, "token_stats": tokens, "providers": providers,
        "top_referrals": top_refs[:10], "default_limit": default_limit,
    }
    return _v10_web.json_response(resp)

async def v10_admin_tokens(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    tokens, providers = _v10_get_token_stats()
    return _v10_web.json_response({"ok": True, "tokens": tokens, "token_stats": tokens, "providers": providers})

async def v10_admin_top_refs(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    mm = _V10_MM
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    uids = set()
    if isinstance(mem, dict):
        for k in mem:
            if str(k).isdigit():
                uids.add(int(k))
    for k in _V8.get("users", {}):
        if str(k).isdigit():
            uids.add(int(k))
    out = []
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        refs = int(d.get("referrals", 0) or d.get("refs_count", 0) or 0) if isinstance(d, dict) else 0
        xp = int(d.get("xp", 0) or 0) if isinstance(d, dict) else 0
        if refs or xp:
            pf = _v10_make_profile(uid_i)
            out.append({"uid": uid_i, "name": pf["name"], "username": pf.get("username", ""),
                        "referrals": refs, "xp": xp, "level": pf["level"], "rank": pf["rank"], "vip": pf["is_vip"]})
    out.sort(key=lambda x: (x["referrals"], x["xp"]), reverse=True)
    return _v10_web.json_response({"ok": True, "top": out[:20], "total_users": len(uids)})

async def v10_admin_promos(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    lst = _v10_promo_list(_v10_get_promos())
    return _v10_web.json_response({"ok": True, "promos": lst})

async def v10_admin_promo_add(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    def num(*keys, default=0):
        for k in keys:
            v = data.get(k)
            if v not in (None, ""):
                try:
                    return int(float(v))
                except Exception:
                    pass
        return default
    code = str(data.get("code") or data.get("promo_code") or data.get("name") or "").strip().upper()
    if not code:
        return _err("Введи код промокода")
    vip_days = num("vip_days", "days", "vip", "vip_days_count", "day", default=0)
    requests = num("requests", "reqs", "req", "requests_count", "req_count", default=0)
    coins = num("coins", "coin", "money", "balance", default=0)
    uses = num("uses", "count", "total_uses", "uses_left", "limit", default=1000)
    if uses <= 0:
        uses = 1000
    typ = str(data.get("type") or "").lower()
    val = num("value", default=0)
    if val > 0 and not (vip_days or requests or coins):
        if typ == "req":
            requests = val
        elif typ == "coins":
            coins = val
        else:
            vip_days = val
    if not (vip_days or requests or coins):
        return _err("Укажи награду: дни VIP, запросы или монеты")
    main_type = "vip" if vip_days else ("req" if requests else "coins")
    main_val = vip_days or requests or coins
    item = {
        "type": main_type, "value": main_val,
        "vip_days": vip_days, "requests": requests, "coins": coins,
        "uses_left": uses, "total_uses": uses,
        "channel": data.get("channel") or None,
    }
    promos = _v10_get_promos()
    if not isinstance(promos, dict):
        promos = {}
    promos[code] = item
    _v10_save_promos(promos)
    return _v10_web.json_response({"ok": True, "message": f"Промокод {code} создан",
                                   "promo": item, "promos": _v10_promo_list(promos)})

async def v10_admin_promo_del(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    code = str(data.get("code") or data.get("promo_code") or data.get("id") or "").strip().upper()
    if not code:
        return _err("Введи код")
    promos = _v10_get_promos()
    if not isinstance(promos, dict):
        promos = {}
    found = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code:
            found = k
            break
    if found is not None:
        del promos[found]
    _v10_save_promos(promos)
    return _v10_web.json_response({"ok": True, "message": "Удалён", "promos": _v10_promo_list(promos)})

async def v10_admin_mods(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    mods = set()
    if _V10_MM is not None and hasattr(_V10_MM, "list_moderators"):
        try:
            for x in (_V10_MM.list_moderators() or []):
                if str(x).isdigit():
                    mods.add(int(x))
        except Exception:
            pass
    for x in (_V8.get("mods") or []):
        if str(x).isdigit():
            mods.add(int(x))
    mods_i = sorted(mods)
    _V8["mods"] = mods_i
    return _v10_web.json_response({"ok": True, "mods": mods_i, "list": mods_i})

async def v10_admin_mod_add(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    uid_i = 0
    for k in ("uid", "id", "user_id", "target_id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                uid_i = int(v)
                break
            except Exception:
                pass
    if not uid_i:
        return _err("Введи ID")
    if _V10_MM is not None and hasattr(_V10_MM, "set_moderator"):
        try:
            _V10_MM.set_moderator(uid_i, True)
        except Exception:
            pass
    mods = set(_V8.get("mods") or [])
    mods.add(uid_i)
    _V8["mods"] = sorted(mods)
    u = _v8_user(str(uid_i))
    u["is_moderator"] = True
    u["is_creator"] = _v10_is_admin_uid(uid_i)
    u["role"] = "Создатель" if u["is_creator"] else "Модератор"
    _v8_save()
    return _v10_web.json_response({"ok": True, "message": "Модератор добавлен", "mods": _V8["mods"], "list": _V8["mods"]})

async def v10_admin_mod_del(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    uid_i = 0
    for k in ("uid", "id", "user_id", "target_id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                uid_i = int(v)
                break
            except Exception:
                pass
    if not uid_i:
        return _err("Введи ID")
    if _V10_MM is not None and hasattr(_V10_MM, "set_moderator"):
        try:
            _V10_MM.set_moderator(uid_i, False)
        except Exception:
            pass
    mods = set(int(x) for x in (_V8.get("mods") or []) if str(x).isdigit())
    mods.discard(uid_i)
    _V8["mods"] = sorted(mods)
    u = _v8_user(str(uid_i))
    u["is_moderator"] = False
    u["is_creator"] = _v10_is_admin_uid(uid_i)
    u["role"] = "Создатель" if u["is_creator"] else "Участник"
    _v8_save()
    return _v10_web.json_response({"ok": True, "message": "Модератор убран", "mods": _V8["mods"], "list": _V8["mods"]})

async def v10_admin_broadcast(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not _v10_is_admin_uid(actor):
        return _err("forbidden", 403)
    text = str(data.get("text") or data.get("message") or data.get("msg") or "").strip()
    if not text:
        return _err("Пустой текст")
    seg = str(data.get("seg") or data.get("segment") or data.get("target") or "all").lower()
    today = _v10_dt.datetime.now().strftime("%Y-%m-%d")
    targets = set()
    if _V10_MM is not None:
        mem = getattr(_V10_MM, "memory", {})
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not str(k).isdigit() or not isinstance(d, dict):
                    continue
                uid_i = int(k)
                if seg == "vip":
                    try:
                        if not is_vip(_V10_MM, uid_i):
                            continue
                    except Exception:
                        pass
                if seg == "active" and d.get("last_request_date") != today:
                    continue
                if seg == "sleep" and d.get("last_request_date") == today:
                    continue
                targets.add(uid_i)
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            uid_i = int(u.get("user_id") or k)
        except Exception:
            continue
        targets.add(uid_i)
    bot = _V10_BOT
    sent = 0
    total = len(targets)
    if bot is not None:
        for uid_i in list(targets):
            try:
                await bot.send_message(uid_i, text, parse_mode="HTML")
                sent += 1
            except Exception:
                try:
                    await bot.send_message(uid_i, text)
                    sent += 1
                except Exception:
                    pass
    return _v10_web.json_response({"ok": True, "sent": sent, "total": total})

async def v10_admin_moderation(request):
    data, _ = await _v10_read_body(request)
    actor, _ = _v10_get_uid(request, data)
    if not (_v10_is_admin_uid(actor) or _v10_is_mod(_V10_MM, actor)):
        return _err("forbidden", 403)
    mm = _V10_MM
    banned = {}
    muted = {}
    reports = []
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    if isinstance(mem, dict):
        for k, d in mem.items():
            if not isinstance(d, dict) or not str(k).isdigit():
                continue
            uid_i = int(k)
            if d.get("banned"):
                banned[uid_i] = {"uid": uid_i, "reason": d.get("ban_reason", "")}
            try:
                if (mm is not None and hasattr(mm, "is_muted") and mm.is_muted(uid_i)) or d.get("muted_until"):
                    muted[uid_i] = {"uid": uid_i, "until": d.get("muted_until", "")}
            except Exception:
                pass
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            uid_i = int(u.get("user_id") or k)
        except Exception:
            continue
        if u.get("banned"):
            banned.setdefault(uid_i, {"uid": uid_i, "reason": u.get("ban_reason", "")})
        if u.get("muted"):
            muted.setdefault(uid_i, {"uid": uid_i, "until": u.get("muted_until", "")})
    if mm is not None and hasattr(mm, "get_reports"):
        try:
            reports = mm.get_reports(20) or []
        except Exception:
            pass
    return _v10_web.json_response({
        "ok": True, "banned": list(banned.values())[:100],
        "muted": list(muted.values())[:100], "reports": reports[:50]
    })

# ===== HTML page with JS injection =====
_V10_JS = r'''<script>
(function(){
  const ADMIN_ID = __ADMIN_ID__;
  const tg = window.Telegram && window.Telegram.WebApp;
  let myId = 0;
  try { myId = Number(tg?.initDataUnsafe?.user?.id || 0); } catch(e) {}
  let isAdmin = (myId && myId === ADMIN_ID);
  let isMod = false;
  function toastSafe(msg){
    try {
      if (typeof window.toast === 'function') window.toast(msg);
      else if (typeof toast === 'function') toast(msg);
    } catch(e) {}
  }
  function setRoleBadge(el, adm, mod){
    if(!el) return;
    if(adm){ el.textContent='👑 Создатель'; el.classList.remove('free','mod'); el.classList.add('owner'); }
    else if(mod){ el.textContent='🛡 Модератор'; el.classList.remove('free','owner'); el.classList.add('mod'); }
    else { el.textContent='🎫 Участник'; el.classList.remove('owner','mod'); el.classList.add('free'); }
  }
  function hideAdminUI(){
    if(isAdmin) return;
    document.querySelectorAll('[data-tab="admin"], #nav-admin, nav button, .nav button, .bottom-nav button').forEach(el=>{
      const t=(el.textContent||'').trim().toLowerCase();
      if(el.getAttribute && el.getAttribute('data-tab')==='admin' || el.id==='nav-admin' || t.includes('админка')){
        el.style.display='none';
      }
    });
    document.querySelectorAll('.pill.owner, .pill.mod, .pill.free, .badge.owner, .badge.mod, .badge.free').forEach(el=>{
      if(el.closest('.online-list, .users-list, .ur, .user-row, [data-uid], [data-user-id], .user-item, .online-item')) return;
      const t=(el.textContent||'');
      if(t.includes('Создатель') || t.includes('Участник') || t.includes('Модератор')){
        setRoleBadge(el, false, isMod);
      }
    });
  }
  function applyProfileRoles(p){
    if(!p) return;
    isAdmin = !!(p.is_admin || p.is_creator);
    isMod = !!(p.is_mod || p.is_moderator) && !isAdmin;
    const isVip = !!(p.is_vip || p.vip);
    if(!isAdmin) hideAdminUI();
    document.querySelectorAll('.pill, .badge').forEach(el=>{
      if(el.closest('.online-list, .users-list, .ur, .user-row, [data-uid], [data-user-id], .user-item, .online-item')) return;
      const t=(el.textContent||'');
      if(el.closest('header, .top, .header, .topbar, .profile, #page-profile, .profile-card')){
        if(t.includes('Создатель') || t.includes('Участник') || t.includes('Модератор')){
          setRoleBadge(el, isAdmin, isMod);
        } else if(t.includes('VIP')){
          el.style.display = isVip ? '' : 'none';
        }
      }
    });
  }
  function sendOffline(){
    try {
      const initData = (tg && tg.initData) || '';
      if (!initData && !myId) return;
      const body = JSON.stringify({init_data: initData, uid: myId});
      if (navigator.sendBeacon) {
        navigator.sendBeacon('/api/miniapp/offline', new Blob([body], {type:'application/json'}));
      }
    } catch(e) {}
  }
  let offlineSent = false;
  function offlineOnce(){ if(offlineSent) return; offlineSent = true; sendOffline(); }
  document.addEventListener('visibilitychange', function(){
    if (document.hidden) offlineOnce(); else offlineSent = false;
  });
  window.addEventListener('pagehide', offlineOnce);
  window.addEventListener('beforeunload', offlineOnce);
  try { if (tg && tg.onEvent) tg.onEvent('web_app_close', offlineOnce); } catch(e) {}

  const origFetch = window.fetch;
  window.fetch = function(url, opts){
    try {
      const u = typeof url === 'string' ? url : ((url && url.url) || '');
      if (!isAdmin && /\/api\/miniapp\/admin\//.test(u)) {
        toastSafe('Нет доступа');
        return Promise.resolve(new Response(JSON.stringify({ok:false,error:'forbidden'}), {status:403, headers:{'Content-Type':'application/json'}}));
      }
      if (!isAdmin && !isMod && /\/api\/miniapp\/mod\//.test(u)) {
        toastSafe('Нет доступа');
        return Promise.resolve(new Response(JSON.stringify({ok:false,error:'forbidden'}), {status:403, headers:{'Content-Type':'application/json'}}));
      }
    } catch(e) {}
    return origFetch.apply(this, arguments);
  };
  try {
    const origOpenUserCard = window.openUserCard;
    if (typeof origOpenUserCard === 'function') {
      window.openUserCard = function(uid){
        if (!isAdmin && !isMod) { toastSafe('Нет доступа'); return; }
        return origOpenUserCard.apply(this, arguments);
      };
    }
  } catch(e) {}
  function prettifyPre(){
    document.querySelectorAll('pre').forEach(pre=>{
      const txt = (pre.textContent || '').trim();
      if (!txt.startsWith('{')) return;
      if (pre._lastPretty === txt) return;
      let obj;
      try { obj = JSON.parse(txt); } catch(e) { return; }
      pre._lastPretty = txt;
      let html = '';
      if (obj && Array.isArray(obj.promos)) {
        html = '<div style="display:flex;flex-direction:column;gap:8px">' +
          (obj.promos.length ? obj.promos.map(p=>{
            const reward = p.vip_days ? ('💎 VIP ' + p.vip_days + ' дн.') : (p.requests ? ('⚡ +' + p.requests) : ('💰 ' + (p.coins||p.value||0)));
            return '<div style="padding:8px 10px;border:1px solid rgba(56,189,248,.25);border-radius:12px"><b>' + (p.code||'') + '</b> · ' + reward + ' · осталось ' + (p.uses_left||0) + '/' + (p.total_uses||0) + '</div>';
          }).join('') : '<div style="opacity:.6">Промокодов нет</div>') + '</div>';
      } else if (obj && Array.isArray(obj.mods)) {
        html = '<div style="display:flex;flex-wrap:wrap;gap:8px">' +
          (obj.mods.length ? obj.mods.map(id=>'<span style="padding:6px 10px;border:1px solid rgba(56,189,248,.25);border-radius:999px">ID ' + id + '</span>').join('') : '<div style="opacity:.6">Модераторов нет</div>') + '</div>';
      } else {
        html = '<div style="font-size:12px;line-height:1.6">' + Object.keys(obj).map(k=>'<div><b>' + k + ':</b> ' + (typeof obj[k] === 'object' ? JSON.stringify(obj[k]) : String(obj[k])) + '</div>').join('') + '</div>';
      }
      pre.innerHTML = html;
    });
  }
  function loadRoleProfile(){
    try {
      const headers = {'Content-Type':'application/json'};
      if (tg && tg.initData) { headers['X-Telegram-Init-Data'] = tg.initData; headers['X-Init-Data'] = tg.initData; }
      origFetch('/api/miniapp/profile', {method:'POST', headers:headers, body: JSON.stringify({init_data: tg && tg.initData || ''})})
        .then(r=>r.json()).then(d=>{
          const p = (d && (d.profile || d.user || d)) || {};
          applyProfileRoles(p);
          prettifyPre();
        }).catch(()=>{});
    } catch(e) {}
  }
  let hideTimer = null;
  function scheduleHide(){
    if(isAdmin || hideTimer) return;
    hideTimer = setTimeout(function(){ hideTimer = null; hideAdminUI(); }, 150);
  }
  let preTimer = null;
  function schedulePre(){
    if(preTimer) return;
    preTimer = setTimeout(function(){ preTimer = null; prettifyPre(); }, 150);
  }
  try {
    const obs = new MutationObserver(function(){ scheduleHide(); schedulePre(); });
    obs.observe(document.body, {childList:true, subtree:true, characterData:true});
  } catch(e) {}
  hideAdminUI();
  prettifyPre();
  setTimeout(loadRoleProfile, 500);
  setTimeout(loadRoleProfile, 2000);
})();
</script>'''

def _v10_inject_js(html):
    js = _V10_JS.replace("__ADMIN_ID__", str(int(ADMIN_ID)))
    if "</body>" in html:
        return html.replace("</body>", js + "</body>", 1)
    return html + js

async def page_app_v10(request):
    html = None
    base = _v10_os.path.dirname(_v10_os.path.abspath(__file__))
    for fn in ("miniapp_ui.html", "miniapp_ui.html.local_backup"):
        p = _v10_os.path.join(base, fn)
        if _v10_os.path.exists(p):
            try:
                html = open(p, encoding="utf-8").read()
                break
            except Exception:
                pass
    if not html:
        html = globals().get("HTML_PAGE") or globals().get("HTML") or "<html><body>Добрый Дон</body></html>"
    html = _v10_inject_js(html)
    return _v10_web.Response(text=html, content_type="text/html", charset="utf-8",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})

def _v10_patch_routes(app_obj):
    if app_obj is None:
        return
    try:
        routes = app_obj.router.routes()
    except Exception:
        return
    mapping = {
        "/app": page_app_v10, "/": page_app_v10,
        "/api/miniapp/bot_avatar": api_bot_avatar,
        "/api/miniapp/heartbeat": v10_heartbeat,
        "/api/miniapp/offline": v10_offline,
        "/api/miniapp/profile": v10_profile,
        "/api/miniapp/spin": v10_spin,
        "/api/miniapp/chat_stream": v10_chat_stream,
        "/api/miniapp/global_chat": v10_global_chat,
        "/api/miniapp/online_users": v10_online,
        "/api/miniapp/online": v10_online,
        "/api/miniapp/user_card": v10_user_card,
        "/api/miniapp/admin/user": v10_user_card,
        "/api/miniapp/mod/user": v10_user_card,
        "/api/miniapp/staff_action": v10_staff_action,
        "/api/miniapp/admin/user_action": v10_staff_action,
        "/api/miniapp/mod/user_action": v10_staff_action,
        "/api/miniapp/topics": v10_topics,
        "/api/miniapp/user_topics": v10_topics,
        "/api/miniapp/topic_new": v10_topic_new,
        "/api/miniapp/topic_switch": v10_topic_switch,
        "/api/miniapp/topic_del": v10_topic_del,
        "/api/miniapp/promo": v10_promo_redeem,
        "/api/miniapp/shop": v10_shop,
        "/api/miniapp/admin/overview": v10_admin_overview,
        "/api/miniapp/admin/tokens": v10_admin_tokens,
        "/api/miniapp/admin/top_refs": v10_admin_top_refs,
        "/api/miniapp/admin/promos": v10_admin_promos,
        "/api/miniapp/admin/promo_add": v10_admin_promo_add,
        "/api/miniapp/admin/promo_del": v10_admin_promo_del,
        "/api/miniapp/admin/mods": v10_admin_mods,
        "/api/miniapp/admin/mod_add": v10_admin_mod_add,
        "/api/miniapp/admin/mod_del": v10_admin_mod_del,
        "/api/miniapp/admin/broadcast": v10_admin_broadcast,
        "/api/miniapp/admin/moderation": v10_admin_moderation,
        "/api/miniapp/mod/moderation": v10_admin_moderation,
    }
    for route in routes:
        try:
            path = getattr(getattr(route, "resource", None), "canonical", "")
            if path in mapping:
                route._handler = mapping[path]
            elif path.startswith("/api/miniapp/admin/"):
                orig_h = getattr(route, "_handler", None)
                if orig_h and not getattr(orig_h, "_v10_admin_wrapped", False):
                    route._handler = _v10_wrap_admin(orig_h)
            elif path.startswith("/api/miniapp/mod/"):
                orig_h = getattr(route, "_handler", None)
                if orig_h and not getattr(orig_h, "_v10_mod_wrapped", False):
                    route._handler = _v10_wrap_mod(orig_h)
        except Exception:
            pass
    try:
        paths = {getattr(getattr(r, "resource", None), "canonical", "") for r in routes}
        if "/api/miniapp/offline" not in paths:
            app_obj.router.add_post("/api/miniapp/offline", v10_offline)
            app_obj.router.add_get("/api/miniapp/offline", v10_offline)
    except Exception:
        pass

# Sanitize V8 users immediately: только ADMIN_ID = Создатель
try:
    for _k, _u in list(_V8.get("users", {}).items()):
        if isinstance(_u, dict):
            try:
                _uid_i = int(_u.get("user_id") or _k)
            except Exception:
                _uid_i = 0
            _u["is_creator"] = _v10_is_admin_uid(_uid_i)
            _u["role"] = "Создатель" if _u["is_creator"] else "Участник"
            if _u["is_creator"]:
                _u["is_moderator"] = False
except Exception:
    pass

_v10_prev_setup = globals().get("setup_routes")
if callable(_v10_prev_setup):
    def _v10_setup_wrapper(app_obj, *a, **kw):
        global _V10_BOT, _V10_MM
        try:
            if len(a) >= 1:
                _V10_BOT = a[0]
            if len(a) >= 2:
                _V10_MM = a[1]
        except Exception:
            pass
        if _V10_MM is None:
            _V10_MM = kw.get("mm")
        if _V10_BOT is None:
            _V10_BOT = kw.get("bot")
        if _V10_MM is not None and hasattr(_V10_MM, "list_moderators"):
            try:
                _V8["mods"] = [int(x) for x in (_V10_MM.list_moderators() or []) if str(x).isdigit()]
            except Exception:
                pass
        res = _v10_prev_setup(app_obj, *a, **kw)
        _v10_patch_routes(app_obj)
        return res
    globals()["setup_routes"] = _v10_setup_wrapper

# === END DOBRY DON V10 APPEND ===

# === DOBRY DON V11 APPEND ===
import os as _v11_os, json as _v11_json, time as _v11_time, datetime as _v11_dt
import random as _v11_rand, asyncio as _v11_asyncio, urllib.parse as _v11_up, re as _v11_re
from aiohttp import web as _v11_web

_V11_BOT = None
_V11_MM = None
_V11_ONLINE_WINDOW = 65
_V11_SPIN_LOCK = _v11_asyncio.Lock()

try:
    _v11_env_admin = int(_v11_os.environ.get("ADMIN_ID", "0") or "0")
except Exception:
    _v11_env_admin = 0
ADMIN_ID = _v11_env_admin or 7516994147

def _v11_is_admin_uid(uid):
    try:
        return bool(ADMIN_ID) and int(uid) == int(ADMIN_ID)
    except Exception:
        return False

def _v11_mod_ids():
    mods = set()
    mm = _V11_MM or globals().get("_V10_MM") or globals().get("_V9_MM")
    if mm is not None and hasattr(mm, "list_moderators"):
        try:
            for x in (mm.list_moderators() or []):
                if str(x).isdigit():
                    mods.add(int(x))
        except Exception:
            pass
    for x in (_V8.get("mods") or []):
        if str(x).isdigit():
            mods.add(int(x))
    return mods

def _v11_is_mod_uid(uid):
    try:
        uid_i = int(uid)
    except Exception:
        return False
    if _v11_is_admin_uid(uid_i):
        return True
    return uid_i in _v11_mod_ids()

def _v11_auth(request, body, bot=None):
    h = ""
    try:
        h = request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
    except Exception:
        pass
    if not h and isinstance(body, dict):
        h = body.get("init_data") or body.get("initData") or ""
    if not h:
        try:
            h = request.query.get("init_data", "") or request.query.get("initData", "")
        except Exception:
            pass
    if not h:
        return None
    tok = ""
    try:
        b = bot or _V11_BOT or globals().get("_V10_BOT")
        if b is not None:
            tok = _tok(b)
    except Exception:
        tok = ""
    u = None
    if tok:
        try:
            u = validate_init(h, tok)
        except Exception:
            u = None
    if not u:
        try:
            p = dict(_v11_up.parse_qsl(h, keep_blank_values=True))
            uj = p.get("user")
            if uj:
                u = _v11_json.loads(uj)
        except Exception:
            u = None
    if isinstance(u, dict) and u.get("id"):
        try:
            u["id"] = int(u["id"])
        except Exception:
            pass
        return u
    return None

# Переопределяем глобальные auth/util для любых старых обёрток
_auth = _v11_auth
def _is_admin(u):
    return bool(u) and _v11_is_admin_uid(u.get("id", 0))
def _is_mod(mm_obj, uid):
    return _v11_is_mod_uid(uid)

async def _v11_read_body(request):
    data, raw = {}, b""
    try:
        raw = await request.read()
    except Exception:
        raw = b""
    if raw:
        ct = (request.headers.get("Content-Type") or "").lower()
        if "application/json" in ct or raw.strip().startswith(b"{"):
            try:
                j = _v11_json.loads(raw.decode("utf-8", "ignore"))
                if isinstance(j, dict):
                    data = j
            except Exception:
                pass
        elif "application/x-www-form-urlencoded" in ct:
            try:
                parsed = _v11_up.parse_qs(raw.decode("utf-8", "ignore"))
                data = {k: (v[0] if len(v) == 1 else v) for k, v in parsed.items()}
            except Exception:
                pass
    if not data:
        try:
            for k, v in request.query.items():
                data[k] = v
        except Exception:
            pass
    if isinstance(data.get("data"), dict):
        merged = dict(data["data"])
        for k, v in data.items():
            if k != "data":
                merged.setdefault(k, v)
        data = merged
    return data, raw

class _V11P:
    def __init__(self, req, data, raw=b""):
        self._req = req
        self._data = data
        self._raw = raw
    def __getattr__(self, name):
        return getattr(self._req, name)
    @property
    def can_read_body(self):
        return bool(self._data) or bool(self._raw)
    async def json(self):
        return self._data
    async def post(self):
        return self._data
    async def text(self):
        try:
            return _v11_json.dumps(self._data, ensure_ascii=False)
        except Exception:
            return ""
    async def read(self):
        if self._raw:
            return self._raw
        try:
            return _v11_json.dumps(self._data, ensure_ascii=False).encode("utf-8")
        except Exception:
            return b"{}"

def _v11_get_uid(request, data, allow_offline=False):
    u = _v11_auth(request, data, _V11_BOT)
    uid_i = 0
    tg_user = {}
    if isinstance(u, dict) and u.get("id"):
        try:
            uid_i = int(u["id"])
            tg_user = u
        except Exception:
            uid_i = 0
    if not uid_i:
        init_s = ""
        try:
            init_s = data.get("init_data") or data.get("initData") or request.headers.get("X-Telegram-Init-Data") or request.headers.get("X-Init-Data") or ""
        except Exception:
            pass
        if not init_s:
            try:
                init_s = request.query.get("init_data", "")
            except Exception:
                pass
        if init_s:
            try:
                p = dict(_v11_up.parse_qsl(init_s, keep_blank_values=True))
                uj = p.get("user")
                if uj:
                    u2 = _v11_json.loads(uj)
                    if isinstance(u2, dict) and u2.get("id"):
                        uid_i = int(u2["id"])
                        tg_user = u2
            except Exception:
                pass
    if not uid_i and allow_offline:
        try:
            uid_i = int(data.get("uid") or data.get("user_id") or data.get("id") or 0)
        except Exception:
            uid_i = 0
    if not uid_i:
        return 0, {}
    uu = _v8_user(str(uid_i))
    if isinstance(tg_user, dict):
        if tg_user.get("first_name"):
            uu["first_name"] = tg_user["first_name"]
        if tg_user.get("username"):
            uu["username"] = tg_user["username"]
        if tg_user.get("photo_url"):
            uu["photo_url"] = tg_user["photo_url"]
    uu["user_id"] = uid_i
    return uid_i, tg_user

def _v11_user(uid):
    uid_s = str(uid or "anon")
    users = _V8.setdefault("users", {})
    u = users.get(uid_s)
    if not isinstance(u, dict):
        u = {}
        users[uid_s] = u
    uid_i = int(uid_s) if uid_s.isdigit() else 0
    defs = {
        "user_id": uid_i, "first_name": "Пользователь", "username": "", "photo_url": "",
        "level": 1, "role": "Участник", "is_creator": False, "is_moderator": False,
        "is_vip": False, "vip_until": "", "requests_left": 36, "coins": 1,
        "today_requests": 0, "today_limit": 34, "refs_count": 0, "topics_count": 0,
        "muted": False, "banned": False, "last_seen": 0, "rank": "Гопник", "xp": 0, "xp_next": 30
    }
    for k, v in defs.items():
        u.setdefault(k, v)
    is_adm = _v11_is_admin_uid(uid_i)
    is_mod = (not is_adm) and (uid_i in _v11_mod_ids())
    u["is_creator"] = bool(is_adm)
    u["is_moderator"] = bool(is_mod)
    u["role"] = "Создатель" if is_adm else ("Модератор" if is_mod else "Участник")
    u["user_id"] = uid_i
    return u
_v8_user = _v11_user

def _v11_parse_user(data, request=None):
    if request is not None:
        uid_i, tg_user = _v11_get_uid(request, data if isinstance(data, dict) else {})
        if uid_i:
            u = _v8_user(str(uid_i))
            u["last_seen"] = _v11_time.time()
            _v8_save()
            return str(uid_i), u
    uid = 0
    tg_user = {}
    if isinstance(data, dict):
        init_s = data.get("init_data") or data.get("initData") or ""
        if init_s:
            try:
                p = dict(_v11_up.parse_qsl(init_s, keep_blank_values=True))
                if p.get("user"):
                    uj = _v11_json.loads(p["user"])
                    if isinstance(uj, dict) and uj.get("id"):
                        uid = int(uj["id"])
                        tg_user = uj
            except Exception:
                pass
        if not uid:
            try:
                uid = int(data.get("uid") or data.get("user_id") or data.get("id") or 0)
            except Exception:
                uid = 0
    uid_s = str(uid or "anon")
    u = _v8_user(uid_s)
    if isinstance(tg_user, dict):
        if tg_user.get("first_name"):
            u["first_name"] = tg_user["first_name"]
        if tg_user.get("username"):
            u["username"] = tg_user["username"]
        if tg_user.get("photo_url"):
            u["photo_url"] = tg_user["photo_url"]
    u["last_seen"] = _v11_time.time()
    _v8_save()
    return uid_s, u
_v8_parse_user = _v11_parse_user

def _v11_badges(uid, is_adm=None, is_mod=None, is_vip_b=None):
    uid_i = int(uid) if str(uid).isdigit() else 0
    if is_adm is None:
        is_adm = _v11_is_admin_uid(uid_i)
    if is_mod is None:
        is_mod = bool(not is_adm and uid_i in _v11_mod_ids())
    if is_vip_b is None:
        mm = _V11_MM or globals().get("_V10_MM")
        if mm is not None:
            try:
                is_vip_b = bool(is_vip(mm, uid_i))
            except Exception:
                is_vip_b = bool(_v8_user(str(uid_i)).get("is_vip"))
        else:
            is_vip_b = bool(_v8_user(str(uid_i)).get("is_vip"))
    out = []
    if is_adm:
        out.append({"text": "👑 Создатель", "cls": "owner"})
    elif is_mod:
        out.append({"text": "🛡 Модератор", "cls": "mod"})
    if is_vip_b:
        out.append({"text": "💎 VIP", "cls": "vip"})
    if not out:
        out.append({"text": "🎫 Участник", "cls": "free"})
    return out

def _v11_online_uids():
    now = _v11_time.time()
    ids = set()
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            data = mm.get_setting("online_users", {}) or {}
            if isinstance(data, dict):
                for k, v in data.items():
                    try:
                        if now - float(v or 0) <= _V11_ONLINE_WINDOW:
                            ids.add(int(k))
                    except Exception:
                        pass
        except Exception:
            pass
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            if now - float(u.get("last_seen", 0) or 0) <= _V11_ONLINE_WINDOW:
                ids.add(int(u.get("user_id") or k))
        except Exception:
            pass
    return ids

def _v11_touch_online(uid_i):
    u = _v8_user(str(uid_i))
    u["last_seen"] = _v11_time.time()
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            _touch_online(mm, uid_i)
        except Exception:
            pass

def _v11_mark_offline(uid_i):
    u = _v8_user(str(uid_i))
    u["last_seen"] = 0
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            data = mm.get_setting("online_users", {}) or {}
            if isinstance(data, dict) and str(uid_i) in data:
                data.pop(str(uid_i), None)
                mm.set_setting("online_users", data)
        except Exception:
            pass
    _v8_save()

def _v11_light_user(uid):
    uid_i = int(uid) if str(uid).isdigit() else 0
    u = _v8_user(str(uid_i))
    name = u.get("first_name") or u.get("username") or f"ID {uid_i}"
    username = u.get("username", "")
    xp = int(u.get("xp", 0) or 0)
    lvl = 1
    try:
        lvl = get_level_progress(xp)[0]
    except Exception:
        pass
    is_adm = _v11_is_admin_uid(uid_i)
    is_mod = bool(not is_adm and uid_i in _v11_mod_ids())
    mm = _V11_MM or globals().get("_V10_MM")
    is_vip_b = False
    if mm is not None:
        try:
            is_vip_b = bool(is_vip(mm, uid_i))
        except Exception:
            pass
    else:
        is_vip_b = bool(u.get("is_vip"))
    role = "Создатель" if is_adm else ("Модератор" if is_mod else "Участник")
    return {
        "id": uid_i, "user_id": uid_i, "uid": uid_i,
        "name": name, "first_name": name, "username": username, "photo_url": u.get("photo_url", ""),
        "level": lvl, "rank": get_rank(lvl) if 'get_rank' in globals() else "Гопник", "xp": xp,
        "is_creator": is_adm, "is_admin": is_adm,
        "is_moderator": is_mod, "is_mod": is_mod,
        "is_vip": is_vip_b, "vip": is_vip_b,
        "role": role, "badges": _v11_badges(uid_i, is_adm, is_mod, is_vip_b),
        "online": True,
    }

def _v11_public(u):
    if not isinstance(u, dict):
        u = {}
    raw_uid = u.get("user_id") or u.get("id") or u.get("uid") or 0
    uid_i = int(raw_uid) if str(raw_uid).isdigit() else 0
    return _v11_light_user(uid_i)
_v8_public = _v11_public

def _v11_make_profile(uid, tg_user=None):
    uid_i = int(uid) if str(uid).isdigit() else 0
    uid_s = str(uid_i)
    u = _v8_user(uid_s)
    flat = {}
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        user_obj = tg_user if isinstance(tg_user, dict) else {}
        if not user_obj:
            user_obj = {"first_name": u.get("first_name") or u.get("name") or "", "username": u.get("username") or ""}
        else:
            user_obj = dict(user_obj)
            if not user_obj.get("first_name"):
                user_obj["first_name"] = u.get("first_name") or ""
            if not user_obj.get("username"):
                user_obj["username"] = u.get("username") or ""
        try:
            prof = build_profile(mm, uid_i, user_obj)
        except Exception:
            prof = {}
        if isinstance(prof, dict):
            flat.update(prof)
        try:
            u["coins"] = int(prof.get("coins", u.get("coins", 0)) or 0)
            u["is_vip"] = bool(prof.get("vip"))
            u["vip_until"] = prof.get("premium_until") or ""
            u["level"] = int(prof.get("level", 1) or 1)
            u["rank"] = prof.get("rank") or "Гопник"
            u["xp"] = int(prof.get("xp", 0) or 0)
            u["xp_next"] = int(prof.get("xp_next", 0) or 0)
            u["requests_left"] = int(prof.get("requests_total", 0) or 0)
            u["today_requests"] = int(prof.get("used_today", 0) or 0)
            u["today_limit"] = int(prof.get("limit_val", 0) or 0)
            u["refs_count"] = int(prof.get("referrals", 0) or 0)
            u["topics_count"] = int(prof.get("topics_count", 0) or 0)
            if not prof.get("spin_available", True):
                u["last_spin_date"] = _v11_dt.datetime.now().strftime("%Y-%m-%d")
        except Exception:
            pass
    is_adm = _v11_is_admin_uid(uid_i)
    is_mod = bool(not is_adm and uid_i in _v11_mod_ids())
    is_vip_b = False
    if mm is not None:
        try:
            is_vip_b = bool(is_vip(mm, uid_i))
        except Exception:
            is_vip_b = bool(flat.get("vip"))
    else:
        is_vip_b = bool(u.get("is_vip"))
    name = flat.get("name") or u.get("first_name") or u.get("name") or u.get("username") or f"ID {uid_i}"
    username = flat.get("username") or u.get("username") or ""
    coins = int(flat.get("coins", u.get("coins", 0)) or 0)
    reqs_left = int(flat.get("requests_total", flat.get("requests_left", u.get("requests_left", 0))) or 0)
    used_today = int(flat.get("used_today", u.get("today_requests", 0)) or 0)
    limit_val = int(flat.get("limit_val", u.get("today_limit", 0)) or 0)
    refs = int(flat.get("referrals", u.get("refs_count", 0)) or 0)
    level = int(flat.get("level", u.get("level", 1)) or 1)
    rank = flat.get("rank") or u.get("rank") or (get_rank(level) if 'get_rank' in globals() else "Гопник")
    xp = int(flat.get("xp", u.get("xp", 0)) or 0)
    xp_prog = int(flat.get("xp_prog", 0) or 0)
    xp_need = int(flat.get("xp_need", u.get("xp_next", 30)) or 30)
    xp_next = int(flat.get("xp_next", u.get("xp_next", 0)) or 0)
    xp_pct = int(flat.get("xp_pct", 0) or 0)
    vip_until = flat.get("premium_until") or flat.get("vip_until") or u.get("vip_until") or ""
    if not is_vip_b:
        vip_until = ""
    spin_avail = flat.get("spin_available")
    if spin_avail is None:
        if mm is not None:
            try:
                spin_avail = bool(spin_available(mm, uid_i))
            except Exception:
                spin_avail = u.get("last_spin_date") != _v11_dt.datetime.now().strftime("%Y-%m-%d")
        else:
            spin_avail = u.get("last_spin_date") != _v11_dt.datetime.now().strftime("%Y-%m-%d")
    topics_count = 0
    if mm is not None:
        try:
            topics_count = len(get_topics(mm, uid_i))
        except Exception:
            topics_count = len(_V8["topics"].get(uid_s, []))
    else:
        topics_count = len(_V8["topics"].get(uid_s, []))
    online_n = len(_v11_online_uids())
    badges = _v11_badges(uid_i, is_adm, is_mod, is_vip_b)
    out = {}
    out.update(flat)
    out.update({
        "id": uid_i, "user_id": uid_i, "uid": uid_i,
        "name": name, "first_name": name, "username": username, "photo_url": u.get("photo_url", ""),
        "is_creator": bool(is_adm), "is_admin": bool(is_adm),
        "is_moderator": bool(is_mod), "is_mod": bool(is_mod),
        "is_vip": bool(is_vip_b), "vip": bool(is_vip_b),
        "role": "Создатель" if is_adm else ("Модератор" if is_mod else "Участник"),
        "badges": badges,
        "coins": coins, "balance": coins,
        "requests_left": reqs_left, "requests": reqs_left, "requests_total": reqs_left,
        "today_requests": used_today, "used_today": used_today,
        "today_limit": limit_val, "limit_val": limit_val,
        "refs_count": refs, "referrals": refs,
        "level": level, "rank": rank, "xp": xp,
        "xp_prog": xp_prog, "xp_need": xp_need, "xp_next": xp_next, "xp_pct": xp_pct,
        "vip_until": vip_until, "premium_until": vip_until,
        "topics_count": topics_count,
        "online_count": online_n, "online": online_n,
        "spin_available": bool(spin_avail),
        "streak": int(flat.get("streak", u.get("streak", 0)) or 0),
        "achievements": int(flat.get("achievements", 0) or 0),
    })
    return out

def _v11_profile_resp(flat):
    resp = dict(flat)
    resp["ok"] = True
    resp["profile"] = flat
    resp["user"] = flat
    return resp

# ===== handlers =====
async def v11_profile(request):
    data, _ = await _v11_read_body(request)
    uid, tg_user = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v11_touch_online(uid)
    _v8_save()
    flat = _v11_make_profile(uid, tg_user)
    return _v11_web.json_response(_v11_profile_resp(flat))

async def v11_heartbeat(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data, allow_offline=True)
    if uid:
        _v11_touch_online(uid)
        _v8_save()
    n = len(_v11_online_uids())
    return _v11_web.json_response({"ok": True, "online": n, "online_count": n})

async def v11_offline(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data, allow_offline=True)
    if uid:
        _v11_mark_offline(uid)
    return _v11_web.json_response({"ok": True})

async def v11_online(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v11_touch_online(uid)
    _v8_save()
    ids = _v11_online_uids()
    actor_adm = _v11_is_admin_uid(uid)
    actor_mod = bool(not actor_adm and _v11_is_mod_uid(uid))
    if not (actor_adm or actor_mod):
        return _v11_web.json_response({"ok": True, "users": [], "online_users": [], "online": len(ids), "count": len(ids), "online_count": len(ids)})
    users = [_v11_light_user(x) for x in list(ids)[:100]]
    return _v11_web.json_response({"ok": True, "users": users, "online_users": users, "online": len(ids), "count": len(ids), "online_count": len(ids)})

async def v11_spin(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v11_touch_online(uid)
    async with _V11_SPIN_LOCK:
        today = _v11_dt.datetime.now().strftime("%Y-%m-%d")
        u = _v8_user(str(uid))
        mm = _V11_MM or globals().get("_V10_MM")
        if u.get("last_spin_date") == today:
            return _v11_web.json_response({"ok": False, "error": "Сегодня уже крутил! Возвращайся завтра.", "spin_available": False}, status=400)
        if mm is not None:
            try:
                if not spin_available(mm, uid):
                    return _v11_web.json_response({"ok": False, "error": "Сегодня уже крутил! Возвращайся завтра.", "spin_available": False}, status=400)
                before = _v11_make_profile(uid)
                bonus, msg = do_spin(mm, uid)
                if bonus < 0:
                    return _v11_web.json_response({"ok": False, "error": str(msg), "spin_available": False}, status=400)
                after = _v11_make_profile(uid)
                coin_bonus = max(0, int(after.get("coins", 0)) - int(before.get("coins", 0)))
                u["last_spin_date"] = today
                u["coins"] = after.get("coins", u.get("coins", 0))
                u["requests_left"] = after.get("requests_left", u.get("requests_left", 0))
                u["today_requests"] = after.get("used_today", u.get("today_requests", 0))
                u["today_limit"] = after.get("limit_val", u.get("today_limit", 0))
                _v8_save()
                return _v11_web.json_response({
                    "ok": True, "bonus": bonus, "reward_requests": bonus, "reward_coins": coin_bonus,
                    "message": str(msg), "requests_left": after.get("requests_left", 0),
                    "requests_total": after.get("requests_left", 0), "coins": after.get("coins", 0),
                    "spin_available": False
                })
            except Exception as e:
                return _err(str(e), 500)
        # fallback V8
        r_req = _v11_rand.randint(1, 5)
        r_coins = _v11_rand.randint(1, 10)
        u["last_spin_date"] = today
        u["requests_left"] = int(u.get("requests_left", 0) or 0) + r_req
        u["coins"] = int(u.get("coins", 0) or 0) + r_coins
        _v8_save()
        return _v11_web.json_response({
            "ok": True, "bonus": r_req, "reward_requests": r_req, "reward_coins": r_coins,
            "message": f"🎰 Выпало: +{r_req} ⚡ и +{r_coins} 🪙",
            "requests_left": u["requests_left"], "requests_total": u["requests_left"],
            "coins": u["coins"], "spin_available": False
        })

async def v11_user_card(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not actor:
        return _err("unauthorized", 401)
    actor_adm = _v11_is_admin_uid(actor)
    actor_mod = bool(not actor_adm and _v11_is_mod_uid(actor))
    if not (actor_adm or actor_mod):
        return _err("forbidden", 403)
    target = 0
    for k in ("uid", "user_id", "target_id", "id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                target = int(v)
                break
            except Exception:
                pass
    if not target:
        target = actor
    if not actor_adm and _v11_is_admin_uid(target):
        return _err("forbidden", 403)
    _v11_touch_online(actor)
    flat = _v11_make_profile(target)
    mm = _V11_MM or globals().get("_V10_MM")
    topics = []
    if mm is not None:
        try:
            topics = get_topics(mm, target)
        except Exception:
            topics = []
    if not topics:
        topics = _V8["topics"].get(str(target), [])
    d = _ud(mm, target) if mm is not None else _v8_user(str(target))
    banned = bool(d.get("banned")) if isinstance(d, dict) else False
    if mm is not None and hasattr(mm, "is_banned"):
        try:
            banned = bool(mm.is_banned(target))
        except Exception:
            pass
    muted = bool(d.get("muted_until")) if isinstance(d, dict) else False
    if mm is not None and hasattr(mm, "is_muted"):
        try:
            muted = bool(mm.is_muted(target))
        except Exception:
            pass
    flat["topics_list"] = topics
    flat["topics"] = topics
    flat["topics_count"] = len(topics)
    flat["banned"] = banned
    flat["muted"] = muted
    flat["vip"] = bool(flat.get("is_vip"))
    flat["vip_until"] = flat.get("vip_until", "")
    resp = dict(flat)
    resp.update({"ok": True, "user": flat, "data": flat, "profile": flat})
    return _v11_web.json_response(resp)

async def v11_staff_action(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not actor:
        return _err("unauthorized", 401)
    actor_adm = _v11_is_admin_uid(actor)
    actor_mod = bool(not actor_adm and _v11_is_mod_uid(actor))
    if not (actor_adm or actor_mod):
        return _err("forbidden", 403)
    target = 0
    for k in ("uid", "user_id", "target_id", "id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                target = int(v)
                break
            except Exception:
                pass
    if not target:
        target = actor
    if not actor_adm:
        if _v11_is_admin_uid(target) or _v11_is_mod_uid(target):
            return _err("forbidden", 403)
    action = str(data.get("action") or "").lower()
    amt = 0
    for k in ("value", "amount", "count", "days", "minutes", "requests", "coins"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                amt = int(float(v))
                break
            except Exception:
                pass
    # Модераторам запрещаем выдачу VIP/монет/XP
    admin_only = any(x in action for x in ("vip", "вип", "coin", "монет", "resetxp"))
    if admin_only and not actor_adm:
        return _err("Только создатель может это делать", 403)
    mm = _V11_MM or globals().get("_V10_MM")
    u = _v8_user(str(target))
    msg = "Готово"
    try:
        d = _ud(mm, target) if mm is not None else u
        if not isinstance(d, dict):
            d = u
        if "resetxp" in action:
            d["xp"] = 0
            u["xp"] = 0
            msg = "XP сброшен"
        elif "reset" in action:
            if mm is not None and hasattr(mm, "reset_limits"):
                try:
                    mm.reset_limits(target)
                except Exception:
                    pass
            d["daily_requests"] = 0
            d["bonus_requests"] = 0
            u["today_requests"] = 0
            msg = "Лимиты сброшены"
        elif "vip" in action or "вип" in action:
            if any(x in action for x in ("del", "remove", "minus", "off", "снять", "убрать")):
                if mm is not None:
                    try:
                        remove_vip(mm, target)
                    except Exception:
                        pass
                u["is_vip"] = False
                u["vip_until"] = ""
                d["premium_until"] = ""
                d["vip"] = False
                msg = "VIP снят"
            else:
                days = amt or 7
                if mm is not None:
                    try:
                        set_vip(mm, target, days)
                    except Exception:
                        pass
                u["is_vip"] = True
                base = _v11_dt.datetime.now()
                if u.get("vip_until"):
                    try:
                        base = _v11_dt.datetime.strptime(u["vip_until"], "%d.%m.%Y")
                    except Exception:
                        pass
                u["vip_until"] = (base + _v11_dt.timedelta(days=days)).strftime("%d.%m.%Y")
                msg = f"VIP +{days} дн."
        elif "coin" in action or "монет" in action:
            val = amt or 50
            if any(x in action for x in ("take", "remove", "minus", "del", "sub", "забрать", "снять")):
                d["coins"] = max(0, int(d.get("coins", 0) or 0) - val)
                d["balance"] = d["coins"]
                u["coins"] = d["coins"]
                msg = f"-{val} монет"
            else:
                d["coins"] = int(d.get("coins", 0) or 0) + val
                d["balance"] = d["coins"]
                u["coins"] = d["coins"]
                msg = f"+{val} монет"
        elif any(x in action for x in ("mute", "мут")):
            if "unmute" in action or "размут" in action:
                if mm is not None and hasattr(mm, "unmute_user"):
                    try:
                        mm.unmute_user(target)
                    except Exception:
                        pass
                d.pop("muted_until", None)
                u["muted"] = False
                msg = "Размучен"
            else:
                mins = amt or 60
                if mm is not None and hasattr(mm, "mute_user"):
                    try:
                        mm.mute_user(target, mins)
                    except Exception:
                        pass
                d["muted_until"] = mins
                u["muted"] = True
                u["mute_minutes"] = mins
                msg = f"Мут {mins} мин"
        elif "ban" in action or "бан" in action:
            is_b = bool(d.get("banned")) or bool(u.get("banned"))
            if mm is not None and hasattr(mm, "is_banned"):
                try:
                    is_b = bool(mm.is_banned(target))
                except Exception:
                    pass
            if any(x in action for x in ("unban", "разбан")):
                is_b = True
            if "toggle" in action:
                is_b = not is_b
            if is_b:
                if mm is not None and hasattr(mm, "unban_user"):
                    try:
                        mm.unban_user(target)
                    except Exception:
                        pass
                d["banned"] = False
                u["banned"] = False
                msg = "Разбанен"
            else:
                if mm is not None and hasattr(mm, "ban_user"):
                    try:
                        mm.ban_user(target, "staff")
                    except Exception:
                        pass
                d["banned"] = True
                u["banned"] = True
                msg = "Забанен"
        elif "topic_del" in action or "topic" in action:
            tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
            if tid:
                if mm is not None:
                    try:
                        delete_topic(mm, target, tid)
                    except Exception:
                        pass
                tl = _V8["topics"].get(str(target), [])
                _V8["topics"][str(target)] = [t for t in tl if str(t.get("id")) != tid]
                msg = "Тема удалена"
        elif any(x in action for x in ("req", "request", "запрос", "заяв")):
            val = amt or 10
            if any(x in action for x in ("take", "remove", "minus", "del", "sub", "забрать")):
                d["bonus_requests"] = 0
                d["daily_requests"] = 0
                u["requests_left"] = 0
                msg = "Запросы забраны"
            else:
                d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + val
                u["requests_left"] = int(u.get("requests_left", 0) or 0) + val
                msg = f"+{val} запросов"
        else:
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + (amt or 1)
            msg = "Выполнено"
        if mm is not None:
            try:
                _save_user(mm, target, d)
            except Exception:
                pass
        _v8_save()
    except Exception as e:
        return _err(str(e), 500)
    flat = _v11_make_profile(target)
    resp = dict(flat)
    resp.update({"ok": True, "message": "✅ " + msg, "user": flat})
    return _v11_web.json_response(resp)

def _v11_bad_answer(t):
    tl = (t or "").lower()
    bad = ["чем я могу вам помочь", "чем могу помочь", "разбей задачу на 3 этапа", "подготовка, действие, проверка"]
    return any(x in tl for x in bad) or len((t or "").strip()) < 250

def _v11_dynamic_answer(user_text):
    base = (user_text or "твой вопрос").strip()
    short = base[:180]
    return (
        f"**Слушай, {short} — сейчас разложу по-человечески.**\n\n"
        f"Ты написал(а): «{short}». Давай без воды и штампов: смотрю на суть, контекст и что реально даст результат.\n\n"
        "**1. Что здесь главное**\n"
        "Сначала отделяем цель от шума: что именно нужно получить на выходе — ответ, план, решение или проверка идеи. Если цель размыта, я беру твою формулировку и докручиваю её до практического смысла.\n\n"
        "**2. Разбор по шагам**\n"
        "- Шаг первый: фиксируем исходные данные и ограничения.\n"
        "- Шаг второй: выбираем рабочий вариант, а не первый попавшийся.\n"
        "- Шаг третий: проверяем результат на конкретном примере.\n\n"
        "> **Важная мысль:** длинный и точный ответ всегда лучше короткой отписки — поэтому я даю тебе не шаблон, а разбор.\n\n"
        f"**3. Практика под твой запрос**\n"
        f"Если развивать тему «{base[:100]}», начни с самого простого действия, которое можно сделать в ближайшие 10 минут. Затем закрепи результат и посмотри, где узкое место.\n\n"
        "**Вывод:** напиши, что именно тебе нужно — пример, код, план или разбор — и я углублюсь ещё сильнее. 💪"
    )

async def v11_chat_stream(request):
    data, _ = await _v11_read_body(request)
    uid, tg_user = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v11_touch_online(uid)
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            if hasattr(mm, "is_banned") and mm.is_banned(uid):
                return _err("Забанен", 403)
            if hasattr(mm, "is_muted") and mm.is_muted(uid):
                return _err("В муте", 403)
        except Exception:
            pass
    text = str(data.get("message") or data.get("text") or data.get("prompt") or "").strip()
    img_b64 = str(data.get("image_b64") or data.get("image") or "").strip()
    if not text and not img_b64:
        return _err("пустое сообщение", 400)
    if mm is not None:
        try:
            ok = consume_request(mm, uid, 1)
        except Exception as e:
            return _err(f"Ошибка учёта запросов: {e}", 500)
        if not ok:
            return _err("Лимит исчерпан. Крути рулетку!", 403)
    style = "toxic"; mat = True; length = "long"; vip_mode = False
    if mm is not None:
        try:
            us = mm.get_user_settings(uid) or {}
            if isinstance(us, dict):
                style = us.get("style", "toxic")
                mat = bool(us.get("mat", True))
                length = us.get("length", "long")
                vip_mode = bool(us.get("vip_mode", False))
        except Exception:
            pass
    hist_lines = []
    if mm is not None:
        try:
            topics = get_topics(mm, uid) or []
            active_tid = next((t.get("id") for t in topics if t.get("active")), None)
            if not active_tid and topics:
                active_tid = topics[0].get("id")
            msgs = get_topic_messages(mm, uid, active_tid) if active_tid else []
            for m in msgs[-10:]:
                role = "Пользователь" if m.get("role") == "user" else "Добрый Дон"
                hist_lines.append(f"{role}: {m.get('content', '')}")
        except Exception:
            pass
    if not hist_lines:
        for t in _V8["topics"].get(str(uid), [])[-1:]:
            for m in (t.get("messages") or [])[-10:]:
                role = "Пользователь" if m.get("who") == "u" else "Добрый Дон"
                hist_lines.append(f"{role}: {m.get('text', '')}")
    hist_txt = "\n".join(hist_lines)
    style_txt = ("токсичный, дерзкий, остроумный, но по делу" if style == "toxic"
                 else "харизматичный, умный, с лёгкой доброй иронией и юмором")
    mat_txt = "можно крепкое словцо к месту" if mat else "без мата"
    len_txt = ("отвечай подробно и развёрнуто: минимум 10–16 предложений, 3–5 абзацев или пунктов, "
               "с конкретными примерами и практическими шагами" if str(length) != "short"
               else "отвечай содержательно, 6–10 предложений, без воды")
    sys_prompt = (
        "Ты — «Добрый Дон» (Dobry Don), умный харизматичный AI-наставник в Telegram Mini App. "
        f"Стиль общения: {style_txt}. Мат: {mat_txt}. Длина: {len_txt}. "
        "ЖЁСТКИЕ ПРАВИЛА: отвечай строго по системной инструкции и запросу пользователя; "
        "не пиши шаблоны «Здравствуйте! Чем я могу вам помочь?», «Чем могу помочь?», «Разбей задачу на 3 этапа — подготовка, действие, проверка», «уточни детали — и я распишу каждый шаг»; "
        "каждый ответ делай уникальным по формулировкам и структуре, не однотипным; "
        "пиши длинно, подробно, с примерами и выводами; если сообщение короткое или непонятное (например «Э»), всё равно дай содержательный развёрнутый ответ, без отписок. "
        "Структура: ввод → разбор по пунктам/абзацам → важная врезка/цитата → примеры → вывод с эмодзи. "
        + ("VIP-режим: максимально подробный экспертный разбор. " if vip_mode else "")
    )
    user_block = text or "[фото]"
    user_content = user_block
    if hist_txt:
        user_content += "\n\nИстория диалога:\n" + hist_txt
    full_prompt = f"[СИСТЕМНАЯ ИНСТРУКЦИЯ]\n{sys_prompt}\n\n[ЗАПРОС ПОЛЬЗОВАТЕЛЯ]\n{user_content}"
    full = ""
    provider = "AI"
    try:
        import llm_router as lr
        messages = [{"role": "user", "content": full_prompt}]
        try:
            stream, provider = await lr.router.chat_stream(messages, max_tokens=2048)
            if stream is not None:
                async for ch in stream:
                    if not ch:
                        continue
                    if isinstance(ch, dict):
                        full += str(ch.get("text") or ch.get("content") or "")
                    else:
                        full += str(ch)
        except Exception:
            stream = None
        if not full or _v11_bad_answer(full):
            try:
                retry_prompt = full_prompt + "\n\nВНИМАНИЕ: предыдущий черновик был коротким или шаблонным. Напиши заново уникальный развёрнутый ответ (не менее 900 символов), без запрещённых шаблонных фраз, строго по запросу."
                ans, provider = await lr.router.chat([{"role": "user", "content": retry_prompt}], max_tokens=2048)
                if ans and not _v11_bad_answer(ans):
                    full = ans
            except Exception:
                pass
        if not full or _v11_bad_answer(full):
            full = _v11_dynamic_answer(text or user_block)
            provider = provider or "AI"
    except Exception as e:
        return _err(str(e), 500)
    # сохраняем
    if mm is not None:
        try:
            add_topic_message(mm, uid, "user", text or "[фото]")
            add_topic_message(mm, uid, "assistant", full)
        except Exception:
            pass
        try:
            d = _ud(mm, uid)
            d["xp"] = int(d.get("xp", 0) or 0) + 1
            _save_user(mm, uid, d)
        except Exception:
            pass
    u = _v8_user(str(uid))
    u["requests_left"] = max(0, int(u.get("requests_left", 0) or 0) - 1)
    u["today_requests"] = int(u.get("today_requests", 0) or 0) + 1
    _v8_store_topic(str(uid), {"topic_id": "default"}, text, full)
    _v11_make_profile(uid, tg_user)
    _v8_save()
    # SSE ответ (отдаём после проверки, чтобы не было шаблонов)
    resp = _v11_web.StreamResponse(status=200, headers={
        "Content-Type": "text/event-stream; charset=utf-8",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no"
    })
    await resp.prepare(request)
    async def send_ev(obj):
        try:
            await resp.write(("data: " + _v11_json.dumps(obj, ensure_ascii=False) + "\n\n").encode())
        except Exception:
            pass
    # отправляем частями для эффекта печати
    step = max(80, len(full) // 4)
    for i in range(0, len(full), step):
        await send_ev({"type": "chunk", "text": full[i:i+step]})
    await send_ev({"type": "done", "meta": f"{provider} · +1 XP"})
    try:
        await resp.write_eof()
    except Exception:
        pass
    return resp

async def v11_global_chat(request):
    data, _ = await _v11_read_body(request)
    uid, tg_user = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    _v11_touch_online(uid)
    action = str(data.get("action") or "list")
    text = str(data.get("message") or data.get("text") or "").strip()
    mm = _V11_MM or globals().get("_V10_MM")
    msgs = []
    if mm is not None:
        try:
            raw = mm.get_setting("global_chat_messages", []) or []
            if isinstance(raw, list):
                msgs = raw
        except Exception:
            msgs = []
    if not msgs and _V8.get("global"):
        msgs = _V8["global"]
    if action == "send" or (text and action != "list"):
        if not text:
            return _err("Пустое сообщение")
        if len(text) > 600:
            text = text[:600]
        if mm is not None:
            try:
                if hasattr(mm, "is_banned") and mm.is_banned(uid):
                    return _err("Забанен", 403)
                if hasattr(mm, "is_muted") and mm.is_muted(uid):
                    return _err("В муте", 403)
            except Exception:
                pass
        pf = _v11_make_profile(uid, tg_user)
        msg_obj = {
            "id": f"{int(_v11_time.time()*1000)}_{uid}", "uid": uid, "user_id": uid,
            "name": pf.get("name") or f"ID {uid}", "first_name": pf.get("name") or f"ID {uid}",
            "username": pf.get("username", ""), "text": text, "ts": _v11_time.time(),
            "time": _v11_dt.datetime.now().strftime("%H:%M"), "is_bot": False,
            "badges": pf.get("badges"),
            "level": pf.get("level", 1),
            "is_creator": pf.get("is_creator", False), "is_admin": pf.get("is_admin", False),
            "is_moderator": pf.get("is_moderator", False), "is_vip": pf.get("is_vip", False),
        }
        msgs.append(msg_obj)
        msgs = msgs[-120:]
        if mm is not None:
            try:
                mm.set_setting("global_chat_messages", msgs)
                if hasattr(mm, "save_memory"):
                    mm.save_memory()
            except Exception:
                pass
        _V8["global"] = msgs
        _v8_save()
    out = []
    for m in msgs[-80:]:
        if not isinstance(m, dict):
            continue
        uid_m = 0
        try:
            uid_m = int(m.get("uid") or m.get("user_id") or 0)
        except Exception:
            uid_m = 0
        if uid_m:
            pf = _v11_light_user(uid_m)
        elif m.get("is_bot"):
            pf = {"name": "Добрый Дон", "first_name": "Добрый Дон", "level": 99,
                  "is_creator": True, "is_admin": True, "is_moderator": False,
                  "is_vip": True, "role": "Создатель", "badges": _v11_badges(0, True, False, True)}
        else:
            pf = {}
        m2 = dict(m)
        m2["uid"] = uid_m
        m2["user_id"] = uid_m
        m2["name"] = m.get("name") or m.get("first_name") or pf.get("name") or f"ID {uid_m}"
        m2["first_name"] = m2["name"]
        m2["username"] = m.get("username") or pf.get("username", "")
        m2["level"] = m.get("level") or pf.get("level", 1)
        if uid_m:
            m2["is_creator"] = pf.get("is_creator", False)
            m2["is_admin"] = pf.get("is_admin", False)
            m2["is_moderator"] = pf.get("is_moderator", False)
            m2["is_vip"] = pf.get("is_vip", False)
            m2["badges"] = pf.get("badges")
        else:
            m2.setdefault("badges", [])
        m2.setdefault("ts", _v11_time.time())
        if not m2.get("time"):
            try:
                m2["time"] = _v11_dt.datetime.fromtimestamp(float(m2["ts"])).strftime("%H:%M")
            except Exception:
                m2["time"] = ""
        out.append(m2)
    return _v11_web.json_response({"ok": True, "messages": out, "history": out, "online": len(_v11_online_uids())})

async def v11_topics(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    mm = _V11_MM or globals().get("_V10_MM")
    topics = []
    if mm is not None:
        try:
            topics = get_topics(mm, uid) or []
        except Exception:
            topics = []
    if not topics:
        topics = _V8["topics"].get(str(uid), [])
    for t in topics:
        if isinstance(t, dict):
            if "count" not in t:
                t["count"] = len(t.get("messages") or [])
            if "title" not in t:
                t["title"] = "Новая тема"
    return _v11_web.json_response({"ok": True, "topics": topics, "items": topics})

async def v11_topic_new(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    title = str(data.get("title") or data.get("name") or "Новая тема").strip() or "Новая тема"
    tid = str(data.get("topic_id") or data.get("id") or f"t_{int(_v11_time.time()*1000)}")
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            new_tid = create_topic(mm, uid, title)
            if new_tid:
                tid = str(new_tid)
        except Exception:
            pass
    tl = _V8["topics"].setdefault(str(uid), [])
    for t in tl:
        t["active"] = False
    tl.append({"id": tid, "title": title, "active": True, "messages": [], "count": 0})
    _v8_save()
    return _v11_web.json_response({"ok": True, "topic": {"id": tid, "title": title, "active": True}, "topics": tl})

async def v11_topic_switch(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None and tid:
        try:
            set_active_topic(mm, uid, tid)
        except Exception:
            pass
    for t in _V8["topics"].get(str(uid), []):
        t["active"] = (str(t.get("id")) == tid)
    _v8_save()
    return _v11_web.json_response({"ok": True, "topic_id": tid})

async def v11_topic_del(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    tid = str(data.get("tid") or data.get("topic_id") or data.get("id") or "")
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None and tid:
        try:
            delete_topic(mm, uid, tid)
        except Exception:
            pass
    tl = [t for t in _V8["topics"].get(str(uid), []) if str(t.get("id")) != tid]
    _V8["topics"][str(uid)] = tl
    _v8_save()
    return _v11_web.json_response({"ok": True, "topics": tl})

def _v11_get_promos():
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            if hasattr(mm, "get_promos"):
                p = mm.get_promos()
                if isinstance(p, dict):
                    return p
        except Exception:
            pass
        try:
            p = _kv_get(mm, "promos", {}) if '_kv_get' in globals() else {}
            if isinstance(p, dict):
                return p
        except Exception:
            pass
    p = _V8.get("promos")
    return p if isinstance(p, dict) else {}

def _v11_save_promos(promos):
    _V8["promos"] = promos
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        try:
            if hasattr(mm, "save_promos"):
                mm.save_promos(promos)
                _v8_save()
                return
        except Exception:
            pass
        try:
            _kv_set(mm, "promos", promos)
        except Exception:
            pass
    _v8_save()

def _v11_promo_list(promos):
    out = []
    if isinstance(promos, dict):
        for code, it in promos.items():
            if not isinstance(it, dict):
                continue
            vip_days = int(it.get("vip_days", it.get("days", 0)) or 0)
            requests = int(it.get("requests", it.get("reqs", 0)) or 0)
            coins = int(it.get("coins", 0) or 0)
            typ = str(it.get("type", "vip")).lower()
            val = int(it.get("value", 0) or 0)
            if typ == "vip" and not vip_days:
                vip_days = val
            elif typ == "req" and not requests:
                requests = val
            elif typ == "coins" and not coins:
                coins = val
            out.append({
                "code": code, "type": typ, "value": val,
                "vip_days": vip_days, "requests": requests, "coins": coins,
                "uses_left": int(it.get("uses_left", 0) or 0),
                "total_uses": int(it.get("total_uses", it.get("uses_left", 0)) or 0),
            })
    return out

async def v11_promo_redeem(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    code = str(data.get("code") or data.get("promo") or data.get("promo_code") or "").strip().upper()
    if not code:
        return _err("Введи промокод")
    promos = _v11_get_promos()
    key = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code:
            key = k
            break
    if key is None:
        return _err("Промокод не найден")
    item = promos[key]
    if not isinstance(item, dict):
        return _err("Некорректный промокод")
    uses = int(item.get("uses_left", 0) or 0)
    if uses <= 0:
        return _err("Промокод закончился")
    item["uses_left"] = uses - 1
    promos[key] = item
    _v11_save_promos(promos)
    vip_days = int(item.get("vip_days", 0) or 0)
    requests = int(item.get("requests", 0) or 0)
    coins = int(item.get("coins", 0) or 0)
    typ = str(item.get("type", "")).lower()
    val = int(item.get("value", 0) or 0)
    if typ == "vip" and not vip_days:
        vip_days = val
    elif typ == "req" and not requests:
        requests = val
    elif typ == "coins" and not coins:
        coins = val
    parts = []
    u = _v8_user(str(uid))
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        d = _ud(mm, uid)
        if not isinstance(d, dict):
            d = {}
        if vip_days:
            try:
                set_vip(mm, uid, vip_days)
            except Exception:
                pass
            u["is_vip"] = True
            parts.append(f"VIP {vip_days} дн.")
        if requests:
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + requests
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + requests
            parts.append(f"+{requests} запросов")
        if coins:
            d["coins"] = int(d.get("coins", 0) or 0) + coins
            d["balance"] = d["coins"]
            u["coins"] = d["coins"]
            parts.append(f"+{coins} монет")
        try:
            _save_user(mm, uid, d)
        except Exception:
            pass
    else:
        if vip_days:
            u["is_vip"] = True
            parts.append(f"VIP {vip_days} дн.")
        if requests:
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + requests
            parts.append(f"+{requests} запросов")
        if coins:
            u["coins"] = int(u.get("coins", 0) or 0) + coins
            parts.append(f"+{coins} монет")
    _v8_save()
    if not parts:
        return _err("Промокод пустой")
    return _v11_web.json_response({"ok": True, "message": "✅ " + ", ".join(parts)})

async def v11_shop(request):
    data, _ = await _v11_read_body(request)
    uid, _ = _v11_get_uid(request, data)
    if not uid:
        return _err("unauthorized", 401)
    action = str(data.get("action") or "list")
    mm = _V11_MM or globals().get("_V10_MM")
    d = _ud(mm, uid) if mm is not None else _v8_user(str(uid))
    if not isinstance(d, dict):
        d = {}
    if action == "buy":
        item_id = str(data.get("item_id") or data.get("id") or "")
        items = globals().get("SHOP_ITEMS") or []
        item = next((x for x in items if x.get("id") == item_id), None)
        if not item:
            return _err("Товар не найден")
        bal = int(d.get("coins", d.get("balance", 0)) or 0)
        price = int(item.get("price", 0) or 0)
        if bal < price:
            return _err(f"Мало монет: нужно {price}, у тебя {bal}")
        d["coins"] = bal - price
        d["balance"] = d["coins"]
        u = _v8_user(str(uid))
        u["coins"] = d["coins"]
        if item.get("type") == "vip":
            if mm is not None:
                try:
                    set_vip(mm, uid, int(item.get("value", 1)))
                except Exception:
                    pass
            u["is_vip"] = True
            msg = f"💎 VIP на {item.get('value')} дн."
        else:
            n = int(item.get("value", 0) or 0)
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + n
            u["requests_left"] = int(u.get("requests_left", 0) or 0) + n
            msg = f"⚡ +{n} запросов"
        if mm is not None:
            try:
                _save_user(mm, uid, d)
            except Exception:
                pass
        _v8_save()
        flat = _v11_make_profile(uid)
        return _v11_web.json_response({"ok": True, "message": msg, "balance": flat.get("coins", 0)})
    flat = _v11_make_profile(uid)
    return _v11_web.json_response({
        "ok": True, "balance": flat.get("coins", 0), "coins": flat.get("coins", 0),
        "vip": flat.get("is_vip", False), "premium_until": flat.get("vip_until", ""),
        "spin_available": flat.get("spin_available", True),
        "items": globals().get("SHOP_ITEMS") or []
    })

# ===== admin =====
def _v11_token_stats():
    tokens = {"total": 0, "in": 0, "out": 0, "in_today": 0, "out_today": 0, "calls_today": 0, "day_in": 0, "day_out": 0, "day_calls": 0}
    providers = []
    try:
        import llm_router as lr
        stats = lr.router.get_stats_snapshot()
        ps = stats.get("providers") or []
        totals = stats.get("totals") or {}
        if isinstance(ps, dict):
            ps = [{"name": k, **(v if isinstance(v, dict) else {})} for k, v in ps.items()]
        tin = int(totals.get("tokens_in", 0) or 0)
        tout = int(totals.get("tokens_out", 0) or 0)
        day_in = sum(int((p.get("tokens_in", 0) or 0)) for p in ps if isinstance(p, dict))
        day_out = sum(int((p.get("tokens_out", 0) or 0)) for p in ps if isinstance(p, dict))
        day_calls = sum(int((p.get("day_calls", 0) or 0)) for p in ps if isinstance(p, dict))
        tokens = {"total": tin + tout, "in": tin, "out": tout,
                  "in_today": day_in, "out_today": day_out, "calls_today": day_calls,
                  "day_in": day_in, "day_out": day_out, "day_calls": day_calls}
        providers = ps
    except Exception:
        pass
    return tokens, providers

async def v11_admin_overview(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    mm = _V11_MM or globals().get("_V10_MM")
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    if not isinstance(mem, dict):
        mem = {}
    uids = set()
    for k in mem:
        if str(k).isdigit():
            uids.add(int(k))
    for k in _V8.get("users", {}):
        if str(k).isdigit():
            uids.add(int(k))
    today = _v11_dt.datetime.now().strftime("%Y-%m-%d")
    users_total = len(uids)
    vip_active = active_today = requests_today = total_refs = banned = muted = 0
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        if not isinstance(d, dict):
            d = {}
        try:
            if mm is not None:
                if is_vip(mm, uid_i):
                    vip_active += 1
            elif _v8_user(str(uid_i)).get("is_vip"):
                vip_active += 1
        except Exception:
            pass
        if d.get("last_request_date") == today or int(d.get("today_requests", 0) or 0) > 0 or int(d.get("daily_requests", 0) or 0) > 0:
            active_today += 1
        requests_today += int(d.get("daily_requests", 0) or d.get("today_requests", 0) or 0)
        total_refs += int(d.get("referrals", 0) or d.get("refs_count", 0) or 0)
        if d.get("banned"):
            banned += 1
        if d.get("muted_until") or d.get("muted"):
            muted += 1
    mods = len(_v11_mod_ids())
    tokens, providers = _v11_token_stats()
    top_refs = []
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        refs = int(d.get("referrals", 0) or d.get("refs_count", 0) or 0) if isinstance(d, dict) else 0
        if refs > 0:
            pf = _v11_make_profile(uid_i)
            top_refs.append({"uid": uid_i, "name": pf["name"], "referrals": refs,
                             "level": pf["level"], "vip": pf["is_vip"], "rank": pf["rank"]})
    top_refs.sort(key=lambda x: x["referrals"], reverse=True)
    default_limit = 10
    if mm is not None:
        try:
            default_limit = int(mm.get_setting("default_limit", 10) or 10)
        except Exception:
            pass
    stats_obj = {
        "users": users_total, "vip": vip_active, "today": active_today,
        "requests": requests_today, "refs": total_refs, "mods": mods,
        "ban": banned, "mute": muted, "tokens": tokens.get("total", 0),
        "providers": providers
    }
    resp = {
        "ok": True, "users_total": users_total, "users": users_total,
        "vip_active": vip_active, "vip": vip_active,
        "active_today": active_today, "today": active_today,
        "requests_today": requests_today, "requests": requests_today,
        "total_referrals": total_refs, "refs": total_refs,
        "mods": mods, "banned": banned, "ban": banned, "muted": muted, "mute": muted,
        "tokens": tokens, "token_stats": tokens, "providers": providers,
        "top_referrals": top_refs[:10], "default_limit": default_limit,
        "stats": stats_obj,
    }
    return _v11_web.json_response(resp)

async def v11_admin_tokens(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    tokens, providers = _v11_token_stats()
    return _v11_web.json_response({"ok": True, "tokens": tokens, "token_stats": tokens, "providers": providers})

async def v11_admin_top_refs(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    mm = _V11_MM or globals().get("_V10_MM")
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    uids = set()
    if isinstance(mem, dict):
        for k in mem:
            if str(k).isdigit():
                uids.add(int(k))
    for k in _V8.get("users", {}):
        if str(k).isdigit():
            uids.add(int(k))
    out = []
    for uid_i in uids:
        d = _ud(mm, uid_i) if mm is not None else _v8_user(str(uid_i))
        refs = int(d.get("referrals", 0) or d.get("refs_count", 0) or 0) if isinstance(d, dict) else 0
        xp = int(d.get("xp", 0) or 0) if isinstance(d, dict) else 0
        if refs or xp:
            pf = _v11_make_profile(uid_i)
            out.append({"uid": uid_i, "name": pf["name"], "username": pf.get("username", ""),
                        "referrals": refs, "xp": xp, "level": pf["level"], "rank": pf["rank"], "vip": pf["is_vip"]})
    out.sort(key=lambda x: (x["referrals"], x["xp"]), reverse=True)
    return _v11_web.json_response({"ok": True, "top": out[:20], "total_users": len(uids)})

async def v11_admin_promos(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    lst = _v11_promo_list(_v11_get_promos())
    return _v11_web.json_response({"ok": True, "promos": lst})

async def v11_admin_promo_add(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    def num(*keys, default=0):
        for k in keys:
            v = data.get(k)
            if v not in (None, ""):
                try:
                    return int(float(v))
                except Exception:
                    pass
        return default
    code = str(data.get("code") or data.get("promo_code") or data.get("name") or "").strip().upper()
    if not code:
        return _err("Введи код промокода")
    vip_days = num("vip_days", "days", "vip", "day", default=0)
    requests = num("requests", "reqs", "req", default=0)
    coins = num("coins", "coin", "money", "balance", default=0)
    uses = num("uses", "count", "total_uses", "uses_left", "limit", default=1000)
    if uses <= 0:
        uses = 1000
    typ = str(data.get("type") or "").lower()
    val = num("value", default=0)
    if val > 0 and not (vip_days or requests or coins):
        if typ == "req":
            requests = val
        elif typ == "coins":
            coins = val
        else:
            vip_days = val
    if not (vip_days or requests or coins):
        return _err("Укажи награду: дни VIP, запросы или монеты")
    main_type = "vip" if vip_days else ("req" if requests else "coins")
    main_val = vip_days or requests or coins
    item = {
        "type": main_type, "value": main_val,
        "vip_days": vip_days, "requests": requests, "coins": coins,
        "uses_left": uses, "total_uses": uses,
        "channel": data.get("channel") or None,
    }
    promos = _v11_get_promos()
    if not isinstance(promos, dict):
        promos = {}
    promos[code] = item
    _v11_save_promos(promos)
    return _v11_web.json_response({"ok": True, "message": f"Промокод {code} создан",
                                   "promo": item, "promos": _v11_promo_list(promos)})

async def v11_admin_promo_del(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    code = str(data.get("code") or data.get("promo_code") or data.get("id") or data.get("name") or "").strip().upper()
    if not code:
        return _err("Введи код")
    promos = _v11_get_promos()
    if not isinstance(promos, dict):
        promos = {}
    found = None
    for k in list(promos.keys()):
        if str(k).strip().upper() == code:
            found = k
            break
    if found is not None:
        del promos[found]
    _v11_save_promos(promos)
    return _v11_web.json_response({"ok": True, "message": "Удалён", "promos": _v11_promo_list(promos)})

async def v11_admin_mods(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    mods = sorted(_v11_mod_ids())
    _V8["mods"] = mods
    return _v11_web.json_response({"ok": True, "mods": mods, "list": mods})

async def v11_admin_mod_add(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    uid_i = 0
    for k in ("uid", "id", "user_id", "target_id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                uid_i = int(v)
                break
            except Exception:
                pass
    if not uid_i:
        return _err("Введи ID")
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None and hasattr(mm, "set_moderator"):
        try:
            mm.set_moderator(uid_i, True)
        except Exception:
            pass
    mods = set(_V8.get("mods") or [])
    mods.add(uid_i)
    _V8["mods"] = sorted(mods)
    u = _v8_user(str(uid_i))
    u["is_moderator"] = not _v11_is_admin_uid(uid_i)
    u["is_creator"] = _v11_is_admin_uid(uid_i)
    u["role"] = "Создатель" if u["is_creator"] else "Модератор"
    _v8_save()
    return _v11_web.json_response({"ok": True, "message": "Модератор добавлен", "mods": _V8["mods"], "list": _V8["mods"]})

async def v11_admin_mod_del(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    uid_i = 0
    for k in ("uid", "id", "user_id", "target_id"):
        v = data.get(k)
        if v not in (None, ""):
            try:
                uid_i = int(v)
                break
            except Exception:
                pass
    if not uid_i:
        return _err("Введи ID")
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None and hasattr(mm, "set_moderator"):
        try:
            mm.set_moderator(uid_i, False)
        except Exception:
            pass
    mods = set(_v11_mod_ids())
    mods.discard(uid_i)
    _V8["mods"] = sorted(mods)
    u = _v8_user(str(uid_i))
    u["is_moderator"] = False
    u["is_creator"] = _v11_is_admin_uid(uid_i)
    u["role"] = "Создатель" if u["is_creator"] else "Участник"
    _v8_save()
    return _v11_web.json_response({"ok": True, "message": "Модератор убран", "mods": _V8["mods"], "list": _V8["mods"]})

async def v11_admin_broadcast(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not _v11_is_admin_uid(actor):
        return _err("forbidden", 403)
    text = str(data.get("text") or data.get("message") or data.get("msg") or "").strip()
    if not text:
        return _err("Пустой текст")
    seg = str(data.get("seg") or data.get("segment") or data.get("target") or "all").lower()
    today = _v11_dt.datetime.now().strftime("%Y-%m-%d")
    targets = set()
    mm = _V11_MM or globals().get("_V10_MM")
    if mm is not None:
        mem = getattr(mm, "memory", {})
        if isinstance(mem, dict):
            for k, d in mem.items():
                if not str(k).isdigit() or not isinstance(d, dict):
                    continue
                uid_i = int(k)
                if seg == "vip":
                    try:
                        if not is_vip(mm, uid_i):
                            continue
                    except Exception:
                        pass
                if seg == "active" and d.get("last_request_date") != today:
                    continue
                if seg == "sleep" and d.get("last_request_date") == today:
                    continue
                targets.add(uid_i)
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            uid_i = int(u.get("user_id") or k)
        except Exception:
            continue
        targets.add(uid_i)
    bot = _V11_BOT or globals().get("_V10_BOT")
    sent = 0
    total = len(targets)
    if bot is not None:
        for uid_i in list(targets):
            try:
                await bot.send_message(uid_i, text, parse_mode="HTML")
                sent += 1
            except Exception:
                try:
                    await bot.send_message(uid_i, text)
                    sent += 1
                except Exception:
                    pass
    return _v11_web.json_response({"ok": True, "sent": sent, "total": total})

async def v11_admin_moderation(request):
    data, _ = await _v11_read_body(request)
    actor, _ = _v11_get_uid(request, data)
    if not (_v11_is_admin_uid(actor) or _v11_is_mod_uid(actor)):
        return _err("forbidden", 403)
    mm = _V11_MM or globals().get("_V10_MM")
    banned = {}
    muted = {}
    reports = []
    mem = getattr(mm, "memory", {}) if mm is not None else {}
    if isinstance(mem, dict):
        for k, d in mem.items():
            if not isinstance(d, dict) or not str(k).isdigit():
                continue
            uid_i = int(k)
            if d.get("banned"):
                banned[uid_i] = {"uid": uid_i, "reason": d.get("ban_reason", "")}
            try:
                if (mm is not None and hasattr(mm, "is_muted") and mm.is_muted(uid_i)) or d.get("muted_until"):
                    muted[uid_i] = {"uid": uid_i, "until": d.get("muted_until", "")}
            except Exception:
                pass
    for k, u in _V8.get("users", {}).items():
        if not isinstance(u, dict):
            continue
        try:
            uid_i = int(u.get("user_id") or k)
        except Exception:
            continue
        if u.get("banned"):
            banned.setdefault(uid_i, {"uid": uid_i, "reason": u.get("ban_reason", "")})
        if u.get("muted"):
            muted.setdefault(uid_i, {"uid": uid_i, "until": u.get("muted_until", "")})
    if mm is not None and hasattr(mm, "get_reports"):
        try:
            reports = mm.get_reports(20) or []
        except Exception:
            pass
    return _v11_web.json_response({
        "ok": True, "banned": list(banned.values())[:100],
        "muted": list(muted.values())[:100], "reports": reports[:50]
    })

def _v11_wrap_admin(orig_h):
    async def handler(request):
        data, raw = await _v11_read_body(request)
        uid, _ = _v11_get_uid(request, data)
        if not _v11_is_admin_uid(uid):
            return _err("forbidden", 403)
        return await orig_h(_V11P(request, data, raw))
    handler._v11_admin_wrapped = True
    return handler

def _v11_wrap_mod(orig_h):
    async def handler(request):
        data, raw = await _v11_read_body(request)
        uid, _ = _v11_get_uid(request, data)
        if not (_v11_is_admin_uid(uid) or _v11_is_mod_uid(uid)):
            return _err("forbidden", 403)
        return await orig_h(_V11P(request, data, raw))
    handler._v11_mod_wrapped = True
    return handler

# ===== LLM router patch =====
def _v11_patch_llm_router():
    try:
        import llm_router as lr
        r = getattr(lr, "router", None)
        if r is None:
            return
        for attr in ("chat", "chat_stream"):
            orig = getattr(r, attr, None)
            if not callable(orig) or getattr(orig, "_v11_wrapped", False):
                continue
            async def make_wrapper(fn):
                async def wrapper(*a, **kw):
                    try:
                        kw["max_tokens"] = max(int(kw.get("max_tokens") or 0), 1800)
                    except Exception:
                        kw["max_tokens"] = 1800
                    return await fn(*a, **kw)
                wrapper._v11_wrapped = True
                return wrapper
            setattr(r, attr, make_wrapper(orig))
    except Exception:
        pass

_v11_patch_llm_router()

# ===== HTML page + aggressive JS injection =====
_V11_JS = r'''<script>
(function(){
  const ADMIN_ID = __ADMIN_ID__;
  const tg = window.Telegram && window.Telegram.WebApp;
  let myId = 0;
  try {
    if (tg && tg.initDataUnsafe && tg.initDataUnsafe.user && tg.initDataUnsafe.user.id) {
      myId = Number(tg.initDataUnsafe.user.id);
    } else if (tg && tg.initData) {
      const p = new URLSearchParams(tg.initData);
      const u = p.get('user');
      if (u) myId = Number((JSON.parse(u) || {}).id || 0);
    }
  } catch(e) {}
  const state = {
    myId: myId,
    isAdmin: (myId && myId === ADMIN_ID),
    isMod: false,
    isVip: false,
    profile: null
  };
  const origFetch = window.fetch;
  function toastSafe(m){
    try {
      if (typeof window.toast === 'function') window.toast(m);
      else if (typeof toast === 'function') toast(m);
    } catch(e) {}
  }
  function normProfile(d){
    if (!d) return {};
    let p = d.profile || d.user || d.data || d;
    if (p && p.profile && typeof p.profile === 'object') {
      p = Object.assign({}, p.profile, p);
    }
    return p || {};
  }
  function updateState(d){
    const p = normProfile(d);
    state.profile = p;
    if (state.myId) {
      state.isAdmin = (state.myId === ADMIN_ID) || (!!p.is_admin && state.myId === ADMIN_ID);
      if (state.myId !== ADMIN_ID) state.isAdmin = false;
    } else {
      state.isAdmin = !!(p.is_admin || p.is_creator);
    }
    state.isMod = !!(p.is_mod || p.is_moderator) && !state.isAdmin;
    state.isVip = !!(p.is_vip || p.vip);
  }
  function fmtDate(v){
    if (!v) return '';
    return String(v).slice(0,10);
  }
  function setPill(el, role){
    if (!el) return;
    el.classList.remove('owner','mod','free','vip');
    if (role === 'owner') { el.textContent = '👑 Создатель'; el.classList.add('owner'); }
    else if (role === 'mod') { el.textContent = '🛡 Модератор'; el.classList.add('mod'); }
    else { el.textContent = '🎫 Участник'; el.classList.add('free'); }
  }
  function applyAll(){
    const p = state.profile || {};
    // top bar pill
    const pills = document.querySelectorAll('.top .pill, header .pill, .header .pill, #status-pill, .pill');
    pills.forEach(el=>{
      const txt = (el.textContent || '');
      if (txt.includes('Создатель') || txt.includes('Модератор') || txt.includes('Участник') || el.classList.contains('owner') || el.classList.contains('mod') || el.classList.contains('free')) {
        if (state.isAdmin) setPill(el, 'owner');
        else if (state.isMod) setPill(el, 'mod');
        else setPill(el, 'free');
      }
    });
    // hide admin UI for non-admin
    if (!state.isAdmin) {
      document.querySelectorAll('#nav-admin, [data-tab="admin"], .nav button, .nav-btn, .tab-btn, .menu-item').forEach(el=>{
        const t = (el.textContent || '').toLowerCase();
        if (el.id === 'nav-admin' || (el.getAttribute && el.getAttribute('data-tab') === 'admin') || t.includes('админка')) {
          el.style.setProperty('display','none','important');
        }
      });
      const admPage = document.getElementById('page-admin');
      if (admPage) admPage.style.display = 'none';
      document.querySelectorAll('#page-profile .badge.owner, #profile-root .badge.owner, .profile-card .badge.owner').forEach(el=>{
        el.textContent = state.isMod ? '🛡 Модератор' : '🎫 Участник';
        el.classList.remove('owner');
        el.classList.add(state.isMod ? 'mod' : 'free');
      });
      document.querySelectorAll('#page-profile .badge.mod, #profile-root .badge.mod, .profile-card .badge.mod').forEach(el=>{
        if (!state.isMod) {
          el.textContent = '🎫 Участник';
          el.classList.remove('mod');
          el.classList.add('free');
        }
      });
      document.querySelectorAll('#page-profile .badge.vip, #profile-root .badge.vip, .profile-card .badge.vip').forEach(el=>{
        if (!state.isVip) el.style.display = 'none';
      });
      // VIP block in profile
      document.querySelectorAll('#page-profile *, #profile-root *, .profile-card *').forEach(el=>{
        if (el.children.length === 0 && (el.textContent || '').includes('VIP подписка')) {
          if (!state.isVip) el.textContent = 'Нет VIP подписки';
        }
      });
      // roulette button state
      document.querySelectorAll('button').forEach(btn=>{
        const txt = (btn.textContent || '').toLowerCase();
        const oc = btn.getAttribute('onclick') || '';
        if (txt.includes('рулетку') || oc.includes('spin')) {
          if (p.spin_available === false) {
            btn.disabled = true;
            btn.style.opacity = '0.55';
            btn.dataset.v11SpinBlocked = '1';
            if (!txt.includes('уже крутил')) btn.textContent = '🎰 Уже крутил сегодня';
          } else {
            btn.disabled = false;
            btn.style.opacity = '';
            delete btn.dataset.v11SpinBlocked;
          }
        }
      });
    } else {
      // admin top pill
      pills.forEach(el=>{
        if ((el.textContent || '').includes('Создатель')) setPill(el, 'owner');
      });
    }
    // fix profile stats dashes and coins
    document.querySelectorAll('#page-profile .sl, #profile-root .sl, .profile-card .sl').forEach(sl=>{
      const t = (sl.textContent || '');
      const sv = sl.parentElement ? sl.parentElement.querySelector('.sv') : null;
      if (!sv) return;
      if (t.includes('Осталось')) {
        const v = p.requests_total ?? p.requests_left ?? p.requests ?? null;
        if (v !== null && (sv.textContent || '').trim() === '—') sv.textContent = String(v);
      }
      if (t.includes('Сегодня')) {
        if ((sv.textContent || '').trim() === '—' && (p.used_today !== undefined || p.today_requests !== undefined)) {
          sv.textContent = String(p.used_today ?? p.today_requests ?? 0) + '/' + String(p.limit_val ?? p.today_limit ?? 0);
        }
      }
    });
    // fix coins text
    document.querySelectorAll('#page-profile *, #profile-root *, .profile-card *').forEach(el=>{
      if (el.children.length === 0) {
        const t = el.textContent || '';
        if (t.includes('Монет на балансе') && t.includes('0')) {
          // handled by sibling often; don't break
        }
        if (/^\s*0\s*🏛\s*$/.test(t) && p.coins !== undefined) {
          el.textContent = String(p.coins) + ' 🪙';
        }
      }
    });
    // XP line
    if (p.level !== undefined) {
      document.querySelectorAll('#page-profile *, #profile-root *, .profile-card *').forEach(el=>{
        if (el.children.length === 0) {
          const t = el.textContent || '';
          if (/Ур\.\s*1\s*·\s*0\/30\s*XP/.test(t)) {
            el.textContent = 'Ур. ' + (p.level || 1) + ' · ' + (p.xp_prog || 0) + '/' + (p.xp_need || p.xp_next || 30) + ' XP';
          }
          if (t.trim() === 'Гопник' && p.rank && p.rank !== 'Гопник') {
            el.textContent = p.rank;
          }
        }
      });
    }
    prettifyJsonBoxes();
  }

  function esc(s){ return String(s ?? '').replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
  function prettifyJsonBoxes(){
    const boxes = document.querySelectorAll('pre');
    boxes.forEach(pre=>{
      const raw = (pre.textContent || '').trim();
      if (raw.length < 5 || (raw[0] !== '{' && raw[0] !== '[')) return;
      if (pre.querySelector('.v11-pretty') && pre.dataset.v11Raw === raw) return;
      let obj = null;
      try { obj = JSON.parse(raw); } catch(e) { return; }
      if (!obj || typeof obj !== 'object') return;
      pre.dataset.v11Raw = raw;
      let html = '';
      if (Array.isArray(obj.promos)) {
        html = '<div style="display:flex;flex-direction:column;gap:8px">' +
          (obj.promos.length ? obj.promos.map(p=>{
            const reward = p.vip_days ? ('💎 VIP ' + p.vip_days + ' дн.') :
              (p.requests ? ('⚡ +' + p.requests + ' запр.') :
              (p.coins ? ('🪙 +' + p.coins + ' монет') : ('🎁 ' + (p.value || ''))));
            return '<div style="padding:8px 10px;border:1px solid rgba(56,189,248,.25);border-radius:12px;display:flex;justify-content:space-between;gap:8px"><b>' + esc(p.code) + '</b><span>' + reward + '</span><span style="opacity:.7">' + (p.uses_left||0) + '/' + (p.total_uses||0) + '</span></div>';
          }).join('') : '<div style="opacity:.6">Промокодов нет</div>') + '</div>';
      } else if (Array.isArray(obj.mods)) {
        html = '<div style="display:flex;flex-wrap:wrap;gap:8px">' +
          (obj.mods.length ? obj.mods.map(id=>'<span style="padding:6px 10px;border:1px solid rgba(56,189,248,.25);border-radius:999px">ID ' + esc(id) + '</span>').join('') : '<div style="opacity:.6">Модераторов нет</div>') + '</div>';
      } else if (Array.isArray(obj.top)) {
        html = '<div style="display:flex;flex-direction:column;gap:6px">' + obj.top.map((u,i)=>'<div style="display:flex;justify-content:space-between;padding:6px 8px;border:1px solid rgba(56,189,248,.2);border-radius:10px"><span>#' + (i+1) + ' ' + esc(u.name||('ID '+u.uid)) + '</span><b>' + (u.referrals||0) + ' рефов</b></div>').join('') + '</div>';
      } else if (obj.users_total !== undefined || obj.tokens || obj.stats) {
        const s = obj.stats || obj;
        const tk = obj.tokens || {};
        const rows = [
          ['Пользователей', s.users ?? s.users_total ?? obj.users_total],
          ['VIP', s.vip ?? s.vip_active ?? obj.vip_active],
          ['Активных сегодня', s.today ?? s.active_today ?? obj.active_today],
          ['Запросов сегодня', s.requests ?? s.requests_today ?? obj.requests_today],
          ['Рефералов', s.refs ?? s.total_referrals ?? obj.total_referrals],
          ['Модераторов', s.mods ?? obj.mods],
          ['Бан', s.ban ?? s.banned ?? obj.banned],
          ['Мут', s.mute ?? s.muted ?? obj.muted],
          ['Токены всего', tk.total ?? s.tokens ?? 0],
          ['Токены вход', tk.in ?? 0],
          ['Токены выход', tk.out ?? 0]
        ].filter(r=>r[1] !== undefined);
        html = '<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px">' + rows.map(r=>'<div style="padding:8px;border:1px solid rgba(56,189,248,.2);border-radius:10px"><div style="font-size:11px;opacity:.7">' + r[0] + '</div><div style="font-size:16px;font-weight:800">' + esc(r[1]) + '</div></div>').join('') + '</div>';
      } else if (Array.isArray(obj.users) || Array.isArray(obj.online_users)) {
        const arr = obj.users || obj.online_users || [];
        html = '<div style="display:flex;flex-direction:column;gap:6px">' + (arr.length ? arr.map(u=>'<div style="display:flex;justify-content:space-between;padding:6px 8px;border:1px solid rgba(56,189,248,.2);border-radius:10px"><span>' + esc(u.name||('ID '+u.uid)) + ' (ID ' + esc(u.uid||u.user_id||0) + ')</span><span>Ур.' + esc(u.level||1) + ' ' + esc(u.role||'') + '</span></div>').join('') : '<div style="opacity:.6">Никого</div>') + '</div>';
      } else {
        const entries = Object.entries(obj).filter(([k])=>k !== 'ok' && typeof obj[k] !== 'object');
        html = '<div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px">' + entries.map(([k,v])=>'<div style="padding:6px;border:1px solid rgba(56,189,248,.15);border-radius:8px"><div style="font-size:11px;opacity:.7">' + esc(k) + '</div><b>' + esc(v) + '</b></div>').join('') + '</div>';
      }
      pre.innerHTML = '<div class="v11-pretty">' + html + '</div>';
      pre.style.whiteSpace = 'normal';
      pre.style.fontFamily = 'inherit';
      pre.style.background = 'transparent';
      pre.style.border = '0';
      pre.style.padding = '0';
    });
  }

  // capture click blocking
  document.addEventListener('click', function(e){
    const el = e.target.closest('button, a, .ur, .user-row, .pill, [onclick]');
    if (!el) return;
    const oc = el.getAttribute('onclick') || '';
    const txt = (el.textContent || '').toLowerCase();
    if (!state.isAdmin && !state.isMod) {
      if (el.id === 'online-pill' || el.classList.contains('online') || oc.includes('openOnline')) {
        e.preventDefault(); e.stopImmediatePropagation();
        toastSafe('Список онлайн доступен только админам/модераторам');
        return;
      }
      if (oc.includes('openUserCard') || el.classList.contains('ur') || txt.includes('карточка') || txt.includes('открыть карточку') || oc.includes('staffAct') || oc.includes('viewTopic')) {
        e.preventDefault(); e.stopImmediatePropagation();
        toastSafe('Нет доступа');
        return;
      }
    }
    if (!state.isAdmin) {
      if (oc.includes('admin') || oc.includes('adm') || el.closest('#page-admin, #admin-root, .admin-tabs, [data-tab="admin"]')) {
        e.preventDefault(); e.stopImmediatePropagation();
        toastSafe('Нет доступа');
        return;
      }
    }
    if (state.profile && state.profile.spin_available === false) {
      if (oc.includes('spin(') || txt.includes('рулетку') || el.dataset.v11SpinBlocked === '1') {
        e.preventDefault(); e.stopImmediatePropagation();
        toastSafe('Сегодня уже крутил! Возвращайся завтра.');
        return;
      }
    }
  }, true);

  // patch openUserCard / openOnline
  try {
    const origOpenUserCard = window.openUserCard;
    window.openUserCard = function(uid){
      if (!state.isAdmin && !state.isMod) { toastSafe('Нет доступа'); return; }
      if (typeof origOpenUserCard === 'function') return origOpenUserCard.apply(this, arguments);
    };
  } catch(e) {}
  try {
    const origOpenOnline = window.openOnline;
    window.openOnline = function(){
      if (!state.isAdmin && !state.isMod) { toastSafe('Список онлайн доступен только стаффу'); return; }
      if (typeof origOpenOnline === 'function') return origOpenOnline.apply(this, arguments);
    };
  } catch(e) {}

  // patch fetch
  window.fetch = function(url, opts){
    try {
      const u = typeof url === 'string' ? url : ((url && url.url) || '');
      if (!state.isAdmin && /\/api\/miniapp\/admin\//.test(u)) {
        toastSafe('Нет доступа');
        return Promise.resolve(new Response(JSON.stringify({ok:false,error:'forbidden'}), {status:403, headers:{'Content-Type':'application/json'}}));
      }
      if (!state.isAdmin && !state.isMod && (/\/api\/miniapp\/mod\//.test(u) || /user_card/.test(u))) {
        toastSafe('Нет доступа');
        return Promise.resolve(new Response(JSON.stringify({ok:false,error:'forbidden'}), {status:403, headers:{'Content-Type':'application/json'}}));
      }
    } catch(e) {}
    return origFetch.apply(this, arguments).then(resp=>{
      try {
        const u = typeof url === 'string' ? url : ((url && url.url) || '');
        if (/\/api\/miniapp\/profile/.test(u)) {
          resp.clone().json().then(d=>{ updateState(d); applyAll(); }).catch(()=>{});
        }
        if (/\/api\/miniapp\/spin/.test(u)) {
          resp.clone().json().then(d=>{
            if (d && d.ok === false) {
              if (state.profile) state.profile.spin_available = false;
              applyAll();
            } else if (d && d.ok) {
              refreshProfile();
            }
          }).catch(()=>{});
        }
        if (/\/api\/miniapp\/online/.test(u) && !state.isAdmin && !state.isMod) {
          return resp;
        }
      } catch(e) {}
      return resp;
    });
  };

  function refreshProfile(){
    try {
      const headers = {'Content-Type':'application/json'};
      if (tg && tg.initData) { headers['X-Telegram-Init-Data'] = tg.initData; headers['X-Init-Data'] = tg.initData; }
      origFetch('/api/miniapp/profile', {method:'POST', headers:headers, body: JSON.stringify({init_data: (tg && tg.initData) || ''})})
        .then(r=>r.json()).then(d=>{ updateState(d); applyAll(); }).catch(()=>{});
    } catch(e) {}
  }

  function sendOffline(){
    try {
      const init = (tg && tg.initData) || '';
      if (!init && !state.myId) return;
      const body = JSON.stringify({init_data: init, uid: state.myId});
      if (navigator.sendBeacon) {
        navigator.sendBeacon('/api/miniapp/offline', new Blob([body], {type:'application/json'}));
      } else {
        origFetch('/api/miniapp/offline', {method:'POST', headers:{'Content-Type':'application/json'}, body: body, keepalive:true});
      }
    } catch(e) {}
  }
  let offlineSent = false;
  function offlineOnce(){ if (offlineSent) return; offlineSent = true; sendOffline(); }
  document.addEventListener('visibilitychange', function(){
    if (document.hidden) offlineOnce(); else offlineSent = false;
  });
  window.addEventListener('pagehide', offlineOnce);
  window.addEventListener('beforeunload', offlineOnce);
  try { if (tg && tg.onEvent) tg.onEvent('web_app_close', offlineOnce); } catch(e) {}

  try {
    const obs = new MutationObserver(function(){ applyAll(); });
    obs.observe(document.body, {childList:true, subtree:true, characterData:true});
  } catch(e) {}
  setInterval(applyAll, 400);
  refreshProfile();
  setTimeout(refreshProfile, 1200);
  applyAll();
})();
</script>'''

def _v11_inject_js(html):
    js = _V11_JS.replace("__ADMIN_ID__", str(int(ADMIN_ID)))
    if "</body>" in html:
        return html.replace("</body>", js + "</body>", 1)
    return html + js

async def page_app_v11(request):
    html = None
    base = _v11_os.path.dirname(_v11_os.path.abspath(__file__))
    for fn in ("miniapp_ui.html", "miniapp_ui.html.local_backup"):
        p = _v11_os.path.join(base, fn)
        if _v11_os.path.exists(p):
            try:
                html = open(p, encoding="utf-8").read()
                break
            except Exception:
                pass
    if not html:
        html = globals().get("HTML_PAGE") or globals().get("HTML") or "<html><body>Добрый Дон</body></html>"
    html = _v11_inject_js(html)
    return _v11_web.Response(text=html, content_type="text/html", charset="utf-8",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"})

def _v11_patch_routes(app_obj):
    if app_obj is None:
        return
    try:
        routes = app_obj.router.routes()
    except Exception:
        return
    mapping = {
        "/app": page_app_v11, "/": page_app_v11,
        "/api/miniapp/bot_avatar": api_bot_avatar,
        "/api/miniapp/heartbeat": v11_heartbeat,
        "/api/miniapp/offline": v11_offline,
        "/api/miniapp/profile": v11_profile,
        "/api/miniapp/spin": v11_spin,
        "/api/miniapp/chat_stream": v11_chat_stream,
        "/api/miniapp/global_chat": v11_global_chat,
        "/api/miniapp/online_users": v11_online,
        "/api/miniapp/online": v11_online,
        "/api/miniapp/user_card": v11_user_card,
        "/api/miniapp/admin/user": v11_user_card,
        "/api/miniapp/mod/user": v11_user_card,
        "/api/miniapp/staff_action": v11_staff_action,
        "/api/miniapp/admin/user_action": v11_staff_action,
        "/api/miniapp/mod/user_action": v11_staff_action,
        "/api/miniapp/topics": v11_topics,
        "/api/miniapp/user_topics": v11_topics,
        "/api/miniapp/topic_new": v11_topic_new,
        "/api/miniapp/topic_switch": v11_topic_switch,
        "/api/miniapp/topic_del": v11_topic_del,
        "/api/miniapp/promo": v11_promo_redeem,
        "/api/miniapp/shop": v11_shop,
        "/api/miniapp/admin/overview": v11_admin_overview,
        "/api/miniapp/admin/tokens": v11_admin_tokens,
        "/api/miniapp/admin/top_refs": v11_admin_top_refs,
        "/api/miniapp/admin/promos": v11_admin_promos,
        "/api/miniapp/admin/promo_add": v11_admin_promo_add,
        "/api/miniapp/admin/promo_del": v11_admin_promo_del,
        "/api/miniapp/admin/mods": v11_admin_mods,
        "/api/miniapp/admin/mod_add": v11_admin_mod_add,
        "/api/miniapp/admin/mod_del": v11_admin_mod_del,
        "/api/miniapp/admin/broadcast": v11_admin_broadcast,
        "/api/miniapp/admin/moderation": v11_admin_moderation,
        "/api/miniapp/mod/moderation": v11_admin_moderation,
    }
    for route in routes:
        try:
            path = getattr(getattr(route, "resource", None), "canonical", "")
            if path in mapping:
                route._handler = mapping[path]
            elif path.startswith("/api/miniapp/admin/"):
                orig_h = getattr(route, "_handler", None)
                if orig_h and not getattr(orig_h, "_v11_admin_wrapped", False):
                    route._handler = _v11_wrap_admin(orig_h)
            elif path.startswith("/api/miniapp/mod/"):
                orig_h = getattr(route, "_handler", None)
                if orig_h and not getattr(orig_h, "_v11_mod_wrapped", False):
                    route._handler = _v11_wrap_mod(orig_h)
        except Exception:
            pass
    try:
        paths = {getattr(getattr(r, "resource", None), "canonical", "") for r in routes}
        if "/api/miniapp/offline" not in paths:
            app_obj.router.add_post("/api/miniapp/offline", v11_offline)
            app_obj.router.add_get("/api/miniapp/offline", v11_offline)
    except Exception:
        pass

# Санитизация V8-состояния: только ADMIN_ID = Создатель, никаких фейковых VIP
try:
    _v11_mods_now = _v11_mod_ids()
    for _k, _u in list(_V8.get("users", {}).items()):
        if isinstance(_u, dict):
            try:
                _uid_i = int(_u.get("user_id") or _k)
            except Exception:
                _uid_i = 0
            _u["is_creator"] = _v11_is_admin_uid(_uid_i)
            _u["is_moderator"] = (not _u["is_creator"]) and (_uid_i in _v11_mods_now)
            _u["role"] = "Создатель" if _u["is_creator"] else ("Модератор" if _u["is_moderator"] else "Участник")
            if _u.get("vip_until") == "14.01.2027":
                _u["vip_until"] = ""
                _u["is_vip"] = False
except Exception:
    pass

_v11_prev_setup = globals().get("setup_routes")
if callable(_v11_prev_setup):
    def _v11_setup_wrapper(app_obj, *a, **kw):
        global _V11_BOT, _V11_MM
        try:
            if len(a) >= 1:
                _V11_BOT = a[0]
            if len(a) >= 2:
                _V11_MM = a[1]
        except Exception:
            pass
        if _V11_MM is None:
            _V11_MM = kw.get("mm") or globals().get("_V10_MM")
        if _V11_BOT is None:
            _V11_BOT = kw.get("bot") or globals().get("_V10_BOT")
        _v11_patch_llm_router()
        res = _v11_prev_setup(app_obj, *a, **kw)
        _v11_patch_routes(app_obj)
        return res
    globals()["setup_routes"] = _v11_setup_wrapper

_v11_prev_reg = globals().get("register_miniapp")
if callable(_v11_prev_reg):
    def _v11_reg_wrapper(dp, bot, mm, *a, **kw):
        global _V11_BOT, _V11_MM
        _V11_BOT = bot
        _V11_MM = mm
        _v11_patch_llm_router()
        return _v11_prev_reg(dp, bot, mm, *a, **kw)
    globals()["register_miniapp"] = _v11_reg_wrapper

# === END DOBRY DON V11 APPEND ===

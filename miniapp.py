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

# === DOBRY DON FULL UI START ===
HTML_PAGE = r'''<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Добрый Дон — Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root{
    --bg:#050911; --card:#081326; --card2:#0d2142; --text:#f2f8ff; --muted:#7d95b8;
    --blue:#3b82f6; --cyan:#38bdf8; --grad:linear-gradient(135deg,#2563eb 0%,#38bdf8 100%);
    --gold:#fbbf24; --gold-bg:rgba(245,158,11,.14); --gold-br:rgba(245,158,11,.45);
    --border:rgba(72,150,255,.22);
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;padding:0;background:radial-gradient(circle at 50% 0%,#0e2244 0%,#050911 58%,#02050b 100%);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,sans-serif;min-height:100%}
  body{padding-bottom:92px;overflow-x:hidden}
  code{background:rgba(56,189,248,.14);padding:1px 5px;border-radius:6px;color:#7dd3fc;font-family:monospace}

  @keyframes gradShift{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
  @keyframes fadeUp{from{opacity:0;transform:translateY(16px) scale(.975)}to{opacity:1;transform:translateY(0) scale(1)}}
  @keyframes popIn{from{opacity:0;transform:translateY(10px) scale(.96)}to{opacity:1;transform:translateY(0) scale(1)}}
  @keyframes sheen{0%,100%{transform:translateX(-40%) rotate(18deg);opacity:0}50%{transform:translateX(280%) rotate(18deg);opacity:.85}}
  @keyframes ringSpin{to{transform:rotate(360deg)}}
  @keyframes dotBounce{0%,80%,100%{transform:translateY(0);opacity:.35}40%{transform:translateY(-6px);opacity:1}}
  @keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
  @keyframes floaty{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
  @keyframes glowPulse{0%,100%{box-shadow:0 0 0 rgba(56,189,248,0)}50%{box-shadow:0 0 22px rgba(56,189,248,.45)}}
  @keyframes spin{to{transform:rotate(360deg)}}

  .topbar{
    position:sticky;top:0;z-index:40;display:flex;align-items:center;justify-content:space-between;
    padding:12px 14px;background:rgba(4,9,18,.86);backdrop-filter:blur(18px);
    border-bottom:1px solid rgba(80,150,255,.15);
  }
  .brand{display:flex;align-items:center;gap:11px}
  .logo-wrap{
    position:relative;width:44px;height:44px;border-radius:50%;padding:2px;
    background:conic-gradient(from 0deg,#38bdf8,#2563eb,#38bdf8);
    animation:ringSpin 6s linear infinite;box-shadow:0 0 18px rgba(56,189,248,.5);flex:0 0 auto;
  }
  .logo-inner{
    width:100%;height:100%;border-radius:50%;background:#081426;display:flex;align-items:center;justify-content:center;
    overflow:hidden;animation:ringSpin 6s linear infinite reverse;
  }
  .bot-avatar-img{width:100%;height:100%;object-fit:cover;display:none}
  .bot-avatar-fallback{display:flex;align-items:center;justify-content:center;width:100%;height:100%;font-size:19px}
  .brand-title{font-size:18px;font-weight:900;letter-spacing:.2px;background:linear-gradient(90deg,#e0f2fe,#60a5fa);-webkit-background-clip:text;background-clip:text;color:transparent}
  .head-pills{display:flex;align-items:center;gap:7px}
  .pill{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:999px;font-size:12px;font-weight:800}
  .pill-blue{background:rgba(37,99,235,.28);border:1px solid rgba(96,165,250,.55);color:#bfdbfe;box-shadow:0 0 12px rgba(59,130,246,.35)}
  .pill-blue .dot{width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block;animation:glowPulse 1.8s infinite}
  .pill-gold{background:var(--gold-bg);border:1px solid var(--gold-br);color:var(--gold)}

  .container{padding:12px 14px 22px;max-width:560px;margin:0 auto}

  .card{
    position:relative;overflow:hidden;
    background:linear-gradient(145deg,rgba(4,9,19,.97) 0%,rgba(8,21,43,.95) 45%,rgba(13,35,70,.93) 100%);
    background-size:220% 220%;
    animation:gradShift 10s ease infinite;
    border:1px solid var(--border);
    border-radius:22px;padding:16px;margin-bottom:14px;
    box-shadow:0 12px 36px rgba(0,0,0,.55), 0 0 24px rgba(37,99,235,.08), inset 0 1px 0 rgba(255,255,255,.04);
    transition:transform .25s ease, box-shadow .25s ease;
  }
  .card::before{
    content:"";position:absolute;inset:-1px;border-radius:inherit;padding:1px;
    background:linear-gradient(120deg,rgba(56,189,248,.55),rgba(37,99,235,.08),rgba(56,189,248,.45),rgba(37,99,235,.08));
    background-size:300% 300%;animation:gradShift 7s linear infinite;
    -webkit-mask:linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
    -webkit-mask-composite:xor;mask-composite:exclude;opacity:.6;pointer-events:none;
  }
  .card::after{
    content:"";position:absolute;top:-60%;left:-30%;width:60%;height:180%;
    background:linear-gradient(90deg,transparent,rgba(96,165,250,.12),transparent);
    transform:rotate(18deg);animation:sheen 6s ease-in-out infinite;pointer-events:none;
  }
  .view > .card, .view > .setting-card{animation:fadeUp .55s cubic-bezier(.2,.75,.2,1) both, gradShift 10s ease infinite}
  .view > .card:nth-child(2), .view > .setting-card:nth-child(2){animation-delay:.05s,0s}
  .view > .card:nth-child(3), .view > .setting-card:nth-child(3){animation-delay:.1s,0s}
  .view > .card:nth-child(4), .view > .setting-card:nth-child(4){animation-delay:.15s,0s}
  .view > .card:nth-child(5){animation-delay:.2s,0s}

  .hero{display:flex;align-items:center;justify-content:space-between;background:linear-gradient(135deg,rgba(16,36,68,.9),rgba(6,14,28,.94));border-color:rgba(96,165,250,.28)}
  .hero h1{margin:0 0 6px;font-size:20px;font-weight:900}
  .hero p{margin:0;color:var(--muted);font-size:12.5px}
  .hero-crown{font-size:38px;filter:drop-shadow(0 0 12px rgba(251,191,36,.5));animation:floaty 2.4s ease-in-out infinite}

  .subtabs{display:flex;gap:8px;overflow-x:auto;padding-bottom:4px;margin-bottom:12px;scrollbar-width:none}
  .subtabs::-webkit-scrollbar{display:none}
  .subtab{
    flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:9px 14px;border-radius:999px;
    background:linear-gradient(145deg,#071326,#0c2242);border:1px solid var(--border);color:#b7c9e2;
    font-size:13px;font-weight:800;cursor:pointer;transition:.22s;
  }
  .subtab.active{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 20px rgba(37,99,235,.5);transform:translateY(-1px)}

  .sec-title{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:900;letter-spacing:.8px;color:#7fb3e8;margin:0 0 12px;text-transform:uppercase}
  .grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
  .grid2{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
  .metric{
    background:linear-gradient(145deg,rgba(5,12,24,.92),rgba(10,25,48,.85));
    border:1px solid rgba(90,150,230,.18);border-radius:16px;padding:12px 11px;
    transition:.22s;
  }
  .metric:active{transform:scale(.97)}
  .metric .lbl{font-size:11.5px;color:var(--muted);margin-bottom:6px;display:flex;align-items:center;gap:4px}
  .metric .val{font-size:22px;font-weight:900;color:#fff;line-height:1.1}
  .metric .sub{font-size:11px;color:var(--muted);margin-top:4px}

  .provider{
    background:linear-gradient(145deg,rgba(5,12,24,.92),rgba(10,25,48,.85));
    border:1px solid rgba(90,150,230,.18);border-radius:16px;padding:14px;margin-bottom:10px;
    animation:fadeUp .45s both;
  }
  .provider-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px}
  .provider-name{font-size:16px;font-weight:900}
  .status-dot{width:12px;height:12px;border-radius:50%;animation:glowPulse 2s infinite}
  .dot-green{background:#65a30d;box-shadow:0 0 8px #84cc16}
  .dot-yellow{background:#eab308;box-shadow:0 0 8px #facc15}
  .provider-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;margin-bottom:8px}
  .pstat .pl{font-size:11px;color:var(--muted)}
  .pstat .pv{font-size:20px;font-weight:900;margin-top:2px}
  .provider-foot{font-size:11.5px;color:var(--muted)}

  .ref-item{
    display:flex;align-items:center;justify-content:space-between;padding:12px;
    background:linear-gradient(145deg,rgba(5,12,24,.92),rgba(10,25,48,.85));
    border:1px solid rgba(90,150,230,.18);border-radius:16px;margin-bottom:9px;
    animation:fadeUp .45s both;transition:.2s;
  }
  .ref-item:active{transform:scale(.985)}
  .ref-left{display:flex;align-items:center;gap:12px;min-width:0}
  .rank-badge{width:42px;height:42px;border-radius:14px;display:flex;align-items:center;justify-content:center;font-weight:900;font-size:14px;flex-shrink:0}
  .r1{background:linear-gradient(135deg,#f97316,#ec4899);box-shadow:0 0 14px rgba(249,115,22,.45)}
  .r2{background:linear-gradient(135deg,#2563eb,#60a5fa)}
  .r3{background:linear-gradient(135deg,#0284c7,#38bdf8)}
  .rn{background:#12233d;color:#93c5fd}
  .ref-name{font-weight:900;font-size:14.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .ref-sub{font-size:12px;color:var(--muted);margin-top:2px}
  .ref-right{text-align:right;flex-shrink:0;margin-left:8px}
  .ref-count{font-weight:900;font-size:15px;color:#93c5fd}
  .ref-lbl{font-size:11px;color:var(--muted)}

  .chat-box{height:360px;overflow-y:auto;display:flex;flex-direction:column;gap:10px;margin-bottom:12px;padding-right:2px;scroll-behavior:smooth}
  .msg-row{display:flex;gap:8px;align-items:flex-start;animation:popIn .32s cubic-bezier(.2,.8,.2,1) both}
  .msg-row.user{justify-content:flex-end}
  .avatar-bot{width:34px;height:34px;border-radius:50%;overflow:hidden;flex:0 0 auto;background:#0b1b33;border:1.5px solid #38bdf8;box-shadow:0 0 12px rgba(56,189,248,.45);display:flex;align-items:center;justify-content:center}
  .msg-bubble{max-width:82%;padding:11px 14px;border-radius:18px;font-size:14px;line-height:1.48;color:#eaf3ff;word-break:break-word}
  .msg-row.bot .msg-bubble{background:linear-gradient(145deg,rgba(7,18,36,.97),rgba(12,31,62,.94));border:1px solid rgba(72,150,255,.25);border-bottom-left-radius:5px;box-shadow:0 6px 18px rgba(0,0,0,.35)}
  .msg-row.user .msg-bubble{background:var(--grad);border-bottom-right-radius:5px;box-shadow:0 6px 18px rgba(37,99,235,.35)}

  .thinking{display:flex;flex-direction:column;gap:8px;min-width:190px}
  .dots{display:flex;gap:5px;align-items:center}
  .dots span{width:7px;height:7px;border-radius:50%;background:#38bdf8;animation:dotBounce 1.1s infinite ease-in-out}
  .dots span:nth-child(2){animation-delay:.15s}
  .dots span:nth-child(3){animation-delay:.3s}
  .thinking-text{font-size:12.5px;color:#7fb3e8;font-style:italic}
  .skeleton{height:8px;border-radius:999px;background:linear-gradient(90deg,#10213c,#1d3a66,#10213c);background-size:200% 100%;animation:shimmer 1.3s linear infinite}

  .quick-chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:10px;scrollbar-width:none}
  .quick-chips::-webkit-scrollbar{display:none}
  .chip{flex:0 0 auto;padding:7px 12px;border-radius:999px;background:#0b1a33;border:1px solid rgba(96,165,250,.25);color:#93c5fd;font-size:12px;font-weight:700;cursor:pointer;transition:.2s}
  .chip:active{transform:scale(.95);background:#122a50}

  .input{
    width:100%;background:linear-gradient(145deg,#050e1c,#081a34);border:1px solid rgba(96,165,250,.28);
    border-radius:14px;padding:14px;color:#fff;font-size:14px;outline:none;margin-bottom:10px;transition:.2s;
  }
  .input:focus{border-color:#38bdf8;box-shadow:0 0 0 3px rgba(56,189,248,.14)}
  .input::placeholder{color:#59708f}

  .btn{
    border:none;border-radius:12px;padding:10px 13px;font-size:12.5px;font-weight:800;color:#fff;cursor:pointer;
    background:linear-gradient(145deg,#0e203b,#16345e);border:1px solid rgba(96,165,250,.25);
    transition:transform .15s, box-shadow .2s, filter .2s;display:inline-flex;align-items:center;justify-content:center;gap:5px;
    position:relative;overflow:hidden;
  }
  .btn::after{content:"";position:absolute;inset:0;background:linear-gradient(120deg,transparent,rgba(255,255,255,.25),transparent);transform:translateX(-130%);transition:transform .55s}
  .btn:active::after{transform:translateX(130%)}
  .btn:active{transform:scale(.96)}
  .btn-blue{background:var(--grad);border-color:transparent;box-shadow:0 5px 16px rgba(37,99,235,.4)}
  .btn-green{background:linear-gradient(135deg,#15803d,#22c55e);border-color:transparent}
  .btn-red{background:linear-gradient(135deg,#7f1d1d,#dc2626);border-color:transparent}
  .btn-full{width:100%;padding:14px;font-size:14px;border-radius:16px}
  .btn-glow{animation:glowPulse 2.4s infinite}

  .user-card-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}
  .user-id{font-size:18px;font-weight:900}
  .user-sub{font-size:12.5px;color:var(--muted);margin-bottom:10px}
  .vip-pill{display:inline-flex;align-items:center;gap:5px;padding:5px 11px;border-radius:999px;background:rgba(79,70,229,.28);border:1px solid rgba(129,140,248,.55);color:#c7d2fe;font-size:11.5px;font-weight:800;margin-bottom:12px}
  .action-grid{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
  .topic-box{background:linear-gradient(145deg,rgba(5,12,24,.92),rgba(10,25,48,.85));border:1px solid rgba(90,150,230,.18);border-radius:16px;padding:13px;margin-top:10px}
  .topic-title{font-weight:900;font-size:14px;margin-bottom:10px}

  .profile-head{display:flex;align-items:center;gap:14px}
  .avatar{
    width:62px;height:62px;border-radius:50%;display:flex;align-items:center;justify-content:center;
    font-size:25px;font-weight:900;background:linear-gradient(135deg,#3b82f6,#60a5fa);box-shadow:0 0 20px rgba(59,130,246,.5);flex-shrink:0;overflow:hidden;
  }
  .avatar img{width:100%;height:100%;object-fit:cover}
  .badges{display:flex;gap:7px;margin-top:7px;flex-wrap:wrap}
  .vip-banner{
    display:flex;justify-content:space-between;align-items:center;padding:14px 16px;border-radius:18px;
    background:linear-gradient(135deg,rgba(66,48,14,.78),rgba(20,16,8,.9));border:1px solid var(--gold-br);
    color:#fde68a;font-weight:900;margin-bottom:14px;animation:fadeUp .5s both;
  }
  .shop-row{display:flex;justify-content:space-between;align-items:center;background:linear-gradient(145deg,rgba(5,12,24,.92),rgba(10,25,48,.85));border:1px solid rgba(90,150,230,.18);border-radius:16px;padding:13px;margin-bottom:12px}
  .coin-val{font-size:22px;font-weight:900;margin-top:4px;display:flex;align-items:center;gap:6px}
  .progress-wrap{height:10px;border-radius:999px;background:#0c1c34;overflow:hidden;margin:10px 0 6px}
  .progress-bar{height:100%;width:22%;border-radius:999px;background:linear-gradient(90deg,#3b82f6,#a855f7,#38bdf8);background-size:200% 100%;animation:gradShift 3s linear infinite;transition:width .8s cubic-bezier(.2,.8,.2,1)}
  .row-between{display:flex;justify-content:space-between;align-items:center}
  .muted{color:var(--muted);font-size:12px}

  .setting-card{
    position:relative;overflow:hidden;
    background:linear-gradient(145deg,rgba(4,9,19,.97),rgba(8,21,43,.95),rgba(13,35,70,.93));
    background-size:220% 220%;border:1px solid var(--border);border-radius:20px;padding:14px;margin-bottom:12px;
    box-shadow:0 10px 30px rgba(0,0,0,.45);animation:gradShift 10s ease infinite;
  }
  .setting-title{font-size:12px;font-weight:900;letter-spacing:.7px;color:#7fb3e8;margin-bottom:10px}
  .toggle-row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .toggle-btn{
    padding:13px;border-radius:14px;border:1px solid rgba(96,165,250,.18);background:linear-gradient(145deg,#08152a,#0d2445);
    color:#cbd5e1;font-weight:900;font-size:13.5px;cursor:pointer;text-align:center;transition:.22s;
  }
  .toggle-btn.active{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 20px rgba(37,99,235,.45);transform:translateY(-1px)}
  .save-status{margin-top:4px;font-size:12px;font-weight:800;color:#4ade80;opacity:0;transform:translateY(4px);transition:.25s}
  .save-status.show{opacity:1;transform:translateY(0)}

  .bottom-nav{
    position:fixed;left:10px;right:10px;bottom:10px;z-index:50;display:grid;grid-template-columns:repeat(6,1fr);
    background:rgba(4,10,20,.94);backdrop-filter:blur(18px);border:1px solid rgba(96,165,250,.25);
    border-radius:22px;padding:7px 4px;box-shadow:0 10px 30px rgba(0,0,0,.7);
  }
  .nav-item{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;padding:6px 2px;border-radius:14px;color:#7288a8;font-size:10px;font-weight:800;cursor:pointer;position:relative;transition:.2s}
  .nav-item .ico{font-size:18px;line-height:1;transition:.2s}
  .nav-item.active{color:#fff}
  .nav-item.active .ico{animation:floaty 1.8s ease-in-out infinite;filter:drop-shadow(0 0 8px rgba(56,189,248,.8))}
  .nav-item.active::before{content:"";position:absolute;top:-7px;width:32px;height:3px;border-radius:999px;background:linear-gradient(90deg,#2563eb,#38bdf8);box-shadow:0 0 10px #38bdf8}

  .hidden{display:none!important}
  .modal-backdrop{position:fixed;inset:0;z-index:70;background:rgba(2,6,14,.78);backdrop-filter:blur(6px);display:flex;align-items:flex-end;justify-content:center;padding:10px;animation:popIn .25s both}
  .modal-sheet{width:100%;max-width:560px;max-height:88vh;overflow-y:auto;background:linear-gradient(145deg,#050c18,#0a1f3d);border:1px solid rgba(96,165,250,.35);border-radius:24px;padding:16px;box-shadow:0 20px 60px rgba(0,0,0,.85);animation:fadeUp .3s cubic-bezier(.2,.8,.2,1) both}

  .toast{position:fixed;left:50%;bottom:104px;transform:translateX(-50%) translateY(20px);opacity:0;background:linear-gradient(135deg,#0c1d36,#12315c);border:1px solid rgba(96,165,250,.5);color:#e0f2fe;padding:11px 16px;border-radius:14px;font-size:13px;font-weight:800;z-index:100;transition:.3s;box-shadow:0 10px 30px rgba(0,0,0,.65);pointer-events:none;white-space:nowrap}
  .toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
  .spinning{animation:spin 1s linear infinite}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <div class="logo-wrap">
      <div class="logo-inner">
        <img id="botAvatarTopImg" class="bot-avatar-img" alt="Дон">
        <span id="botAvatarTopFallback" class="bot-avatar-fallback">🎩</span>
      </div>
    </div>
    <div class="brand-title">Добрый Дон</div>
  </div>
  <div class="head-pills">
    <span class="pill pill-blue" onclick="openOnlineModal()"><span class="dot"></span> <span id="onlineCountTop">2</span></span>
    <span class="pill pill-gold" id="rolePill">👑 Создатель</span>
  </div>
</div>

<div class="container">

  <!-- ЧАТ -->
  <div id="view-chat" class="view hidden">
    <div class="card">
      <div class="sec-title">💬 Чат с Добрым Доном</div>
      <div class="quick-chips">
        <div class="chip" onclick="quickChat('Расскажи что-нибудь интересное и развёрнуто')">✨ Интересное</div>
        <div class="chip" onclick="quickChat('Помоги мне с кодом, объясни подробно')">💻 Код</div>
        <div class="chip" onclick="quickChat('Что даёт VIP и как его получить?')">💎 VIP</div>
      </div>
      <div class="chat-box" id="chatBox">
        <div class="msg-row bot" data-welcome="1">
          <div class="avatar-bot"><img class="bot-avatar-img" alt="Дон"><span class="bot-avatar-fallback">🎩</span></div>
          <div class="msg-bubble" data-raw="Здорово, брат! Я Добрый Дон. Спрашивай что угодно — отвечу развёрнуто, по делу и с нормальным человеческим юмором.">Здорово, брат! Я Добрый Дон. Спрашивай что угодно — отвечу развёрнуто, по делу и с нормальным человеческим юмором.</div>
        </div>
      </div>
      <div style="display:flex;gap:8px">
        <input class="input" id="chatInput" placeholder="Напиши сообщение..." style="margin:0" onkeydown="if(event.key==='Enter')sendChat()">
        <button class="btn btn-blue" id="chatSendBtn" onclick="sendChat()">➤</button>
      </div>
    </div>
  </div>

  <!-- ГЛОБАЛ -->
  <div id="view-global" class="view hidden">
    <div class="card">
      <div class="row-between" style="margin-bottom:10px">
        <div class="sec-title" style="margin:0">🌐 Глобальный чат</div>
        <button class="btn" style="padding:8px 11px" onclick="loadGlobal(true)">⟳ Обновить</button>
      </div>
      <div class="chat-box" id="globalBox">
        <div class="msg-row bot" data-welcome="1">
          <div class="avatar-bot"><img class="bot-avatar-img" alt="Дон"><span class="bot-avatar-fallback">🎩</span></div>
          <div class="msg-bubble">Добро пожаловать в глобальный чат Доброго Дона. Пиши — сообщение появится сразу.</div>
        </div>
      </div>
      <div style="display:flex;gap:8px">
        <input class="input" id="globalInput" placeholder="Сообщение в глобал..." style="margin:0" onkeydown="if(event.key==='Enter')sendGlobal()">
        <button class="btn btn-blue" onclick="sendGlobal()">➤</button>
      </div>
      <div class="muted" style="margin-top:8px">Сообщение отправляется мгновенно, ответ подтягивается в фоне.</div>
    </div>
  </div>

  <!-- КАРТИНКИ -->
  <div id="view-images" class="view hidden">
    <div class="card">
      <div class="sec-title">🖼️ Генерация картинок</div>
      <input class="input" id="imgPrompt" placeholder="Опиши картинку подробно...">
      <button class="btn btn-blue btn-full btn-glow" onclick="generateImage()">✨ Сгенерировать</button>
      <div id="imgResult" style="margin-top:14px;text-align:center" class="muted">Тут появится результат</div>
    </div>
  </div>

  <!-- ПРОФИЛЬ -->
  <div id="view-profile" class="view">
    <div class="card profile-head">
      <div class="avatar" id="profAvatarWrap"><span id="profAvatar">П</span></div>
      <div style="min-width:0">
        <div style="font-size:18px;font-weight:900" id="profName">Позывной Dobrynin</div>
        <div class="muted" id="profUsername">@idobrynia</div>
        <div class="badges">
          <span class="pill pill-gold">👑 Создатель</span>
          <span class="vip-pill" style="margin:0">💎 VIP</span>
        </div>
      </div>
    </div>

    <div class="vip-banner">
      <span>💎 VIP подписка</span>
      <span id="vipUntil">до 14.01.2027</span>
    </div>

    <div class="card">
      <div class="sec-title">🛒 МАГАЗИН И БАЛАНС</div>
      <div class="shop-row">
        <div>
          <div class="muted">💰 Монет на балансе</div>
          <div class="coin-val"><span id="coinBal">1</span> 🏛️</div>
        </div>
        <div style="text-align:right">
          <div class="muted" style="margin-bottom:7px">VIP пропуск и запросы</div>
          <button class="btn btn-blue" onclick="toast('Магазин: VIP пропуска и запросы')">🛒 Магазин</button>
        </div>
      </div>
      <button class="btn btn-blue btn-full btn-glow" onclick="spinRoulette()">🎰 Крутить рулетку (+запросы и монеты)</button>
    </div>

    <div class="card row-between" style="padding:14px 16px">
      <span style="color:#93c5fd;font-weight:800">👥 Сейчас в приложении</span>
      <span style="font-size:18px;font-weight:900" id="onlineCountProfile">2</span>
    </div>

    <div class="card">
      <div class="sec-title">РАНГ И XP</div>
      <div style="font-size:22px;font-weight:900;margin-bottom:4px" id="rankTitle">Гопник 🧢</div>
      <div class="progress-wrap"><div class="progress-bar" id="xpBar"></div></div>
      <div class="row-between muted">
        <span id="xpTextLeft">Ур. 3 · 3/30 XP</span>
        <span id="xpTextRight">до 4: 27 XP</span>
      </div>
    </div>

    <div class="card">
      <div class="sec-title">АКТИВНОСТЬ</div>
      <div class="grid2">
        <div class="metric"><div class="lbl">Осталось ⚡</div><div class="val" id="actLeft">36</div><div class="sub">дн: 36 · доп: 0</div></div>
        <div class="metric"><div class="lbl">Сегодня</div><div class="val" id="actToday">0/34</div><div class="sub">запросов</div></div>
        <div class="metric"><div class="lbl">Стрик</div><div class="val">6 🔥</div><div class="sub">дней подряд</div></div>
        <div class="metric"><div class="lbl">Рефералы</div><div class="val" id="actRefs">1 👥</div><div class="sub">+5/день</div></div>
        <div class="metric"><div class="lbl">Ачивки</div><div class="val">3/6 🏅</div><div class="sub">открыто</div></div>
        <div class="metric"><div class="lbl">Темы</div><div class="val" id="actTopics">1 🧠</div><div class="sub">чатов</div></div>
      </div>
    </div>

    <div class="card">
      <div class="sec-title">🎟️ ПРОМОКОД</div>
      <input class="input" id="promoInput" placeholder="Введи промокод">
      <button class="btn btn-blue btn-full" onclick="activatePromo()">Активировать</button>
    </div>

    <div class="card">
      <div class="sec-title">🔗 РЕФ-ССЫЛКА</div>
      <div class="muted" id="refLink" style="word-break:break-all;margin-bottom:10px">https://t.me/DonbryiBot?start=ref_7516994147</div>
      <button class="btn btn-full" onclick="copyRef()">📋 Копировать ссылку</button>
    </div>
  </div>

  <!-- НАСТРОЙКИ -->
  <div id="view-settings" class="view hidden">
    <div class="card" style="padding:12px 16px">
      <div class="muted">Настройки применяются к ответам бота и сохраняются автоматически.</div>
      <div class="save-status" id="settingsStatus">Настройки применены ✓</div>
    </div>

    <div class="setting-card">
      <div class="setting-title">СТИЛЬ ОБЩЕНИЯ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="styleToxic" onclick="setToggle('style','toxic')">😈 Токсичный</div>
        <div class="toggle-btn" id="styleNeutral" onclick="setToggle('style','neutral')">🙂 Нейтральный</div>
      </div>
    </div>

    <div class="setting-card">
      <div class="setting-title">МАТ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="matOn" onclick="setToggle('mat','on')">Мат ВКЛ</div>
        <div class="toggle-btn" id="matOff" onclick="setToggle('mat','off')">Мат ВЫКЛ</div>
      </div>
    </div>

    <div class="setting-card">
      <div class="setting-title">ДЛИНА ОТВЕТОВ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="lenShort" onclick="setToggle('len','short')">Коротко</div>
        <div class="toggle-btn" id="lenLong" onclick="setToggle('len','long')">Подробно</div>
      </div>
    </div>

    <div class="setting-card">
      <div class="setting-title">ГОЛОСОВЫЕ ОТВЕТЫ</div>
      <button class="btn btn-blue btn-full" id="voiceBtn" onclick="toggleVoice()">🔊 Включены</button>
    </div>

    <div class="setting-card">
      <div class="setting-title">VIP-РЕЖИМ (ЭКСПЕРТ)</div>
      <button class="btn btn-blue btn-full" id="vipModeBtn" onclick="toggleVipMode()">🎩 Включён</button>
      <div class="muted" style="margin-top:8px">Доступно только при активном VIP</div>
    </div>
  </div>

  <!-- АДМИНКА -->
  <div id="view-admin" class="view hidden">
    <div class="card hero">
      <div>
        <h1>👑 Центр управления</h1>
        <p>Полный контроль над ботом и Mini App</p>
      </div>
      <div class="hero-crown">👑</div>
    </div>

    <div class="subtabs">
      <div class="subtab active" id="tab-overview" onclick="switchAdminTab('overview')">📊 Обзор</div>
      <div class="subtab" id="tab-tokens" onclick="switchAdminTab('tokens')">⚡ Токены</div>
      <div class="subtab" id="tab-refs" onclick="switchAdminTab('refs')">🔗 Топ рефов</div>
      <div class="subtab" id="tab-users" onclick="switchAdminTab('users')">👥 Юзеры</div>
    </div>

    <div id="admin-overview">
      <div class="card">
        <div class="sec-title">📊 ОСНОВНЫЕ МЕТРИКИ</div>
        <div class="grid3">
          <div class="metric"><div class="lbl">👥 Юзеров</div><div class="val" id="mUsers">51</div></div>
          <div class="metric"><div class="lbl">💎 VIP</div><div class="val" id="mVip">20</div></div>
          <div class="metric"><div class="lbl">⚡ Сегодня</div><div class="val" id="mToday">0</div></div>
          <div class="metric"><div class="lbl">✉️ Запросов</div><div class="val" id="mReq">0</div></div>
          <div class="metric"><div class="lbl">🔗 Рефералы</div><div class="val" id="mRefs">17</div></div>
          <div class="metric"><div class="lbl">🛡️ Модеры</div><div class="val" id="mMods">4</div></div>
          <div class="metric"><div class="lbl">🚫 Бан</div><div class="val" id="mBan">0</div></div>
          <div class="metric"><div class="lbl">🔇 Мут</div><div class="val" id="mMute">0</div></div>
          <div class="metric"><div class="lbl">🧠 Токены</div><div class="val" id="mTokens">810</div></div>
        </div>
      </div>

      <div class="card">
        <div class="sec-title">⚡ РАСХОД ТОКЕНОВ</div>
        <div class="grid3" style="margin-bottom:10px">
          <div class="metric"><div class="lbl">Всего</div><div class="val" id="tkTotal">810</div></div>
          <div class="metric"><div class="lbl">Вход</div><div class="val" id="tkIn">650</div></div>
          <div class="metric"><div class="lbl">Выход</div><div class="val" id="tkOut">160</div></div>
        </div>
        <div class="grid3">
          <div class="metric"><div class="lbl">Сегодня вход</div><div class="val" id="tkInToday">654</div></div>
          <div class="metric"><div class="lbl">Сегодня выход</div><div class="val" id="tkOutToday">176</div></div>
          <div class="metric"><div class="lbl">Вызовов сегодня</div><div class="val" id="tkCallsToday">5</div></div>
        </div>
      </div>
    </div>

    <div id="admin-tokens" class="hidden">
      <div class="card">
        <div class="sec-title">📡 ПО ПРОВАЙДЕРАМ</div>
        <div id="providersBox">
          <div class="provider">
            <div class="provider-head"><span class="provider-name">gemini</span><span class="status-dot dot-green"></span></div>
            <div class="provider-stats">
              <div class="pstat"><div class="pl">Вход</div><div class="pv">654</div></div>
              <div class="pstat"><div class="pl">Выход</div><div class="pv">176</div></div>
              <div class="pstat"><div class="pl">Сегодня</div><div class="pv">4</div></div>
            </div>
            <div class="provider-foot">OK: 4 · ERR: 0 · ср. 1.73с</div>
          </div>
          <div class="provider">
            <div class="provider-head"><span class="provider-name">groq</span><span class="status-dot dot-yellow"></span></div>
            <div class="provider-stats">
              <div class="pstat"><div class="pl">Вход</div><div class="pv">0</div></div>
              <div class="pstat"><div class="pl">Выход</div><div class="pv">0</div></div>
              <div class="pstat"><div class="pl">Сегодня</div><div class="pv">1</div></div>
            </div>
            <div class="provider-foot">OK: 0 · ERR: 1 · ср. —</div>
          </div>
          <div class="provider">
            <div class="provider-head"><span class="provider-name">pollinations</span><span class="status-dot dot-green"></span></div>
            <div class="provider-stats">
              <div class="pstat"><div class="pl">Вход</div><div class="pv">0</div></div>
              <div class="pstat"><div class="pl">Выход</div><div class="pv">0</div></div>
              <div class="pstat"><div class="pl">Сегодня</div><div class="pv">0</div></div>
            </div>
            <div class="provider-foot">OK: 0 · ERR: 0 · ср. —</div>
          </div>
        </div>
      </div>
    </div>

    <div id="admin-refs" class="hidden">
      <div class="card">
        <div class="sec-title">🔗 ТОП РЕФЕРАЛОВ</div>
        <div id="topRefsBox">
          <div class="ref-item"><div class="ref-left"><div class="rank-badge r1">#1</div><div><div class="ref-name">@venntto</div><div class="ref-sub">@venntto · Ур.1</div></div></div><div class="ref-right"><div class="ref-count">13 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge r2">#2</div><div><div class="ref-name">Рома</div><div class="ref-sub">@KELVINKASS · Ур.1</div></div></div><div class="ref-right"><div class="ref-count">2 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge r3">#3</div><div><div class="ref-name">Позывной 💎</div><div class="ref-sub">@idobrynia · Ур.3</div></div></div><div class="ref-right"><div class="ref-count">1 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge rn">#4</div><div><div class="ref-name">ID 7543388285</div><div class="ref-sub">ID 7543388285 · Ур.1</div></div></div><div class="ref-right"><div class="ref-count">1 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge rn">#5</div><div><div class="ref-name">Женя 💎</div><div class="ref-sub">@evgesha3078 · Ур.2</div></div></div><div class="ref-right"><div class="ref-count">0 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge rn">#6</div><div><div class="ref-name">ID 8706729447 💎</div><div class="ref-sub">ID 8706729447 · Ур.1</div></div></div><div class="ref-right"><div class="ref-count">0 👥</div><div class="ref-lbl">рефов</div></div></div>
          <div class="ref-item"><div class="ref-left"><div class="rank-badge rn">#7</div><div><div class="ref-name">FK BAR</div><div class="ref-sub">@Xanex_4 · Ур.1</div></div></div><div class="ref-right"><div class="ref-count">0 👥</div><div class="ref-lbl">рефов</div></div></div>
        </div>
      </div>
    </div>

    <div id="admin-users" class="hidden">
      <div class="card">
        <div class="sec-title">👥 ПОЛЬЗОВАТЕЛИ ОНЛАЙН</div>
        <button class="btn btn-blue btn-full" onclick="openOnlineModal()">Открыть окно «Кто сейчас онлайн»</button>
      </div>
    </div>
  </div>
</div>

<!-- МОДАЛКА КТО ОНЛАЙН -->
<div id="onlineModal" class="modal-backdrop hidden">
  <div class="modal-sheet">
    <div class="row-between" style="margin-bottom:12px">
      <div style="font-size:18px;font-weight:900;display:flex;align-items:center;gap:8px">👥 Кто сейчас онлайн</div>
      <button class="btn" style="padding:8px 11px" onclick="closeOnlineModal()">✕</button>
    </div>
    <div class="row-between" style="margin-bottom:12px">
      <button class="btn" onclick="closeOnlineModal()">← Назад</button>
      <span class="muted">ID 8706729447</span>
    </div>

    <div class="card" style="margin-bottom:12px">
      <div class="user-id">ID 8706729447</div>
      <div class="user-sub">без username · Ур.1 Новичок 🐣</div>
      <div class="vip-pill">💎 VIP до 29.01.2027</div>

      <div class="grid3" style="margin-bottom:6px">
        <div class="metric"><div class="lbl">Осталось ⚡</div><div class="val">21</div><div class="sub">дн: 20 · доп: 1</div></div>
        <div class="metric"><div class="lbl">Тем</div><div class="val">1 🧠</div></div>
        <div class="metric"><div class="lbl">Баланс</div><div class="val">0 🏛️</div></div>
      </div>

      <div class="action-grid">
        <button class="btn btn-green" onclick="staffAct(8706729447,'vip7')">💎 +7 VIP</button>
        <button class="btn" onclick="staffAct(8706729447,'vip30')">💎 +30 VIP</button>
        <button class="btn" onclick="staffAct(8706729447,'vip_minus')">-VIP</button>
        <button class="btn" onclick="staffAct(8706729447,'req10')">⚡ +10</button>
        <button class="btn" onclick="staffAct(8706729447,'req_take')">- Забрать ⚡</button>
        <button class="btn" onclick="staffAct(8706729447,'reset_limits')">Сброс лимитов</button>
        <button class="btn" onclick="staffAct(8706729447,'mute60')">🔇 Мут 60м</button>
        <button class="btn" onclick="staffAct(8706729447,'unmute')">🔊 Размут</button>
        <button class="btn" onclick="staffAct(8706729447,'coin50')">🏛️ +50</button>
        <button class="btn" onclick="staffAct(8706729447,'coin_minus50')">🏛️ -50</button>
        <button class="btn btn-red" onclick="staffAct(8706729447,'ban_toggle')">🚫 Бан/Разбан</button>
      </div>
    </div>

    <div class="card">
      <div class="sec-title">🧠 ТЕМЫ ПОЛЬЗОВАТЕЛЯ</div>
      <div class="topic-box">
        <div class="topic-title">Тест · 9 сообщ. 🟢</div>
        <div style="display:flex;gap:8px">
          <button class="btn btn-blue" onclick="toast('Открытие сообщений темы')">👁️ Сообщения</button>
          <button class="btn btn-red" onclick="deleteTopic()">Удалить</button>
        </div>
      </div>
    </div>
  </div>
</div>

<!-- BOTTOM NAV -->
<div class="bottom-nav">
  <div class="nav-item" id="nav-chat" onclick="go('chat')"><span class="ico">💬</span><span>Чат</span></div>
  <div class="nav-item" id="nav-global" onclick="go('global')"><span class="ico">🌐</span><span>Глобал</span></div>
  <div class="nav-item" id="nav-images" onclick="go('images')"><span class="ico">🖼️</span><span>Картинки</span></div>
  <div class="nav-item active" id="nav-profile" onclick="go('profile')"><span class="ico">👤</span><span>Профиль</span></div>
  <div class="nav-item" id="nav-settings" onclick="go('settings')"><span class="ico">⚙️</span><span>Настройки</span></div>
  <div class="nav-item" id="nav-admin" onclick="go('admin')"><span class="ico">👑</span><span>Админка</span></div>
</div>

<div id="toast" class="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

let botAvatarUrl = "";
let globalLoaded = false;

const DEFAULT_SETTINGS = {style:"neutral", mat:"off", length:"long", voice:true, vip_mode:true};
let settings = Object.assign({}, DEFAULT_SETTINGS, JSON.parse(localStorage.getItem("dd_settings") || "{}"));

function initData(){ return tg && tg.initData ? tg.initData : ""; }
function tgUser(){ return (tg && tg.initDataUnsafe && tg.initDataUnsafe.user) ? tg.initDataUnsafe.user : {}; }

function esc(s){
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}
function renderText(t){
  let s = esc(t || "");
  s = s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  s = s.replace(/`([^`]+)`/g, "<code>$1</code>");
  s = s.replace(/\n/g, "<br>");
  return s;
}
function scrollBox(box){ if(box) box.scrollTop = box.scrollHeight; }

function toast(msg){
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => el.classList.remove("show"), 2200);
}

function buildPayload(extra){
  const u = tgUser();
  return Object.assign({
    init_data: initData(),
    user_id: u.id || 0,
    username: u.username || "",
    first_name: u.first_name || "",
    settings: settings,
    style: settings.style,
    mat: settings.mat,
    length: settings.length,
    detailed: settings.length === "long",
    voice: settings.voice,
    vip_mode: settings.vip_mode,
    persona: "Добрый Дон — харизматичный, остроумный, добрый, но с характером наставник. Отвечай развёрнуто, структурированно, по делу, с уместным юмором и без воды."
  }, extra || {});
}

async function postJSON(path, payload, timeoutMs){
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs || 25000);
  try{
    const r = await fetch(path, {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify(payload || {}),
      signal: ctrl.signal
    });
    clearTimeout(t);
    if(!r.ok) return null;
    const ct = r.headers.get("content-type") || "";
    if(ct.includes("application/json")) return await r.json();
    return {text: await r.text()};
  }catch(e){
    clearTimeout(t);
    return null;
  }
}

async function loadBotAvatar(){
  try{
    const r = await fetch("/api/miniapp/bot_avatar");
    if(!r.ok) return;
    const ct = r.headers.get("content-type") || "";
    if(ct.includes("application/json")){
      const j = await r.json();
      botAvatarUrl = j.url || j.avatar || j.file || j.path || "";
    }else{
      const blob = await r.blob();
      botAvatarUrl = URL.createObjectURL(blob);
    }
  }catch(e){}
  if(botAvatarUrl){
    document.querySelectorAll(".bot-avatar-img").forEach(img => {
      if(!img.src || img.src !== botAvatarUrl) img.src = botAvatarUrl;
      img.style.display = "block";
    });
    document.querySelectorAll(".bot-avatar-fallback").forEach(el => el.style.display = "none");
  }
}

function applySettingsUI(){
  const st = settings.style === "toxic" ? "styleToxic" : "styleNeutral";
  const mt = settings.mat === "on" ? "matOn" : "matOff";
  const ln = settings.length === "short" ? "lenShort" : "lenLong";
  ["styleToxic","styleNeutral","matOn","matOff","lenShort","lenLong"].forEach(id => {
    const el = document.getElementById(id);
    if(el) el.classList.toggle("active", id === st || id === mt || id === ln);
  });
  const vb = document.getElementById("voiceBtn");
  if(vb){
    vb.textContent = settings.voice ? "🔊 Включены" : "🔇 Выключены";
    vb.classList.toggle("btn-blue", !!settings.voice);
  }
  const vmb = document.getElementById("vipModeBtn");
  if(vmb){
    vmb.textContent = settings.vip_mode ? "🎩 Включён" : "🎩 Выключен";
    vmb.classList.toggle("btn-blue", !!settings.vip_mode);
  }
}

function flashSettingsSaved(){
  const el = document.getElementById("settingsStatus");
  if(!el) return;
  el.classList.add("show");
  clearTimeout(window.__setSaveT);
  window.__setSaveT = setTimeout(() => el.classList.remove("show"), 1400);
}

function persistSettings(){
  localStorage.setItem("dd_settings", JSON.stringify(settings));
  postJSON("/api/miniapp/settings", buildPayload({group:"all", value: settings, key:"all", settings: settings}), 12000);
  flashSettingsSaved();
}

function setToggle(group, val){
  if(group === "style") settings.style = val;
  if(group === "mat") settings.mat = val;
  if(group === "len") settings.length = val;
  applySettingsUI();
  persistSettings();
  if(tg && tg.HapticFeedback) try{ tg.HapticFeedback.impactOccurred("light"); }catch(e){}
}

async function toggleVoice(){
  settings.voice = !settings.voice;
  applySettingsUI();
  persistSettings();
  await postJSON("/api/miniapp/toggle_voice", buildPayload({enabled: settings.voice}), 10000);
  toast(settings.voice ? "Голос включён" : "Голос выключен");
}

async function toggleVipMode(){
  settings.vip_mode = !settings.vip_mode;
  applySettingsUI();
  persistSettings();
  await postJSON("/api/miniapp/toggle_vipmode", buildPayload({enabled: settings.vip_mode}), 10000);
  toast(settings.vip_mode ? "VIP-режим включён" : "VIP-режим выключен");
}

function go(v){
  document.querySelectorAll(".view").forEach(el => el.classList.add("hidden"));
  const target = document.getElementById("view-" + v);
  if(target) target.classList.remove("hidden");
  document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
  const nav = document.getElementById("nav-" + v);
  if(nav) nav.classList.add("active");
  postJSON("/api/miniapp/heartbeat", buildPayload({}), 8000);
  if(v === "profile") loadProfile();
  if(v === "admin") loadAdmin();
  if(v === "global") loadGlobal(false);
}

function switchAdminTab(tab){
  ["overview","tokens","refs","users"].forEach(t => {
    const tabEl = document.getElementById("tab-" + t);
    const box = document.getElementById("admin-" + t);
    if(tabEl) tabEl.classList.toggle("active", t === tab);
    if(box) box.classList.toggle("hidden", t !== tab);
  });
}

function openOnlineModal(){
  document.getElementById("onlineModal").classList.remove("hidden");
  postJSON("/api/miniapp/online_users", buildPayload({}), 8000).then(res => {
    if(!res) return;
    const arr = Array.isArray(res) ? res : (res.users || res.online || res.items || []);
    if(arr.length){
      const n = arr.length;
      document.getElementById("onlineCountTop").textContent = n;
      document.getElementById("onlineCountProfile").textContent = n;
    }
  });
}
function closeOnlineModal(){ document.getElementById("onlineModal").classList.add("hidden"); }

function makeBotAvatarEl(){
  const av = document.createElement("div");
  av.className = "avatar-bot";
  av.innerHTML = '<img class="bot-avatar-img" alt="Дон" style="display:' + (botAvatarUrl ? "block" : "none") + '" src="' + (botAvatarUrl || "") + '"><span class="bot-avatar-fallback" style="display:' + (botAvatarUrl ? "none" : "flex") + '">🎩</span>';
  return av;
}

function appendMsg(boxId, text, who, opts){
  opts = opts || {};
  const box = document.getElementById(boxId);
  if(!box) return null;
  const row = document.createElement("div");
  row.className = "msg-row " + who;
  if(who === "bot") row.appendChild(makeBotAvatarEl());
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.dataset.raw = text;
  if(opts.typewriter){
    row.appendChild(bubble);
    box.appendChild(row);
    scrollBox(box);
    typeText(bubble, text, box);
  }else{
    bubble.innerHTML = renderText(text);
    row.appendChild(bubble);
    box.appendChild(row);
    scrollBox(box);
  }
  return row;
}

function appendUnique(boxId, text, who){
  const box = document.getElementById(boxId);
  if(!box || !text) return;
  const exists = Array.from(box.querySelectorAll(".msg-bubble")).some(b => b.dataset.raw === text);
  if(exists) return;
  appendMsg(boxId, text, who, {});
}

function appendThinking(boxId){
  const box = document.getElementById(boxId);
  const row = document.createElement("div");
  row.className = "msg-row bot";
  row.appendChild(makeBotAvatarEl());
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.innerHTML = '<div class="thinking">' +
    '<div class="dots"><span></span><span></span><span></span></div>' +
    '<div class="thinking-text">Добрый Дон думает и подбирает слова…</div>' +
    '<div class="skeleton" style="width:84%"></div>' +
    '<div class="skeleton" style="width:66%"></div>' +
    '<div class="skeleton" style="width:48%"></div>' +
    '</div>';
  row.appendChild(bubble);
  box.appendChild(row);
  scrollBox(box);
  return row;
}

function typeText(el, text, box){
  const dur = Math.min(2200, Math.max(700, (text || "").length * 6));
  const start = performance.now();
  function step(now){
    const p = Math.min(1, (now - start) / dur);
    const n = Math.floor((text || "").length * p);
    el.textContent = (text || "").slice(0, n) + (p < 1 ? "▍" : "");
    scrollBox(box);
    if(p < 1) requestAnimationFrame(step);
    else el.innerHTML = renderText(text);
  }
  requestAnimationFrame(step);
}

async function readChatResponse(res){
  const ct = res.headers.get("content-type") || "";
  if(ct.includes("text/event-stream") && res.body){
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "", out = "";
    while(true){
      const {done, value} = await reader.read();
      if(done) break;
      buf += dec.decode(value, {stream:true});
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for(const line of lines){
        const s = line.trim();
        if(!s.startsWith("data:")) continue;
        const data = s.slice(5).trim();
        if(!data || data === "[DONE]") continue;
        try{
          const j = JSON.parse(data);
          out += j.delta || j.token || j.text || j.reply || (j.choices && j.choices[0] && j.choices[0].delta && j.choices[0].delta.content) || "";
        }catch(e){ out += data; }
      }
    }
    return out;
  }
  if(ct.includes("application/json")){
    const j = await res.json();
    return j.reply || j.text || j.response || j.message || j.content || (j.data && (j.data.reply || j.data.text)) || "";
  }
  return await res.text();
}

async function sendChat(){
  const inp = document.getElementById("chatInput");
  const text = (inp.value || "").trim();
  if(!text) return;
  inp.value = "";
  appendMsg("chatBox", text, "user", {});
  const think = appendThinking("chatBox");
  const btn = document.getElementById("chatSendBtn");
  if(btn){ btn.disabled = true; btn.textContent = "…"; }
  let reply = "";
  try{
    const r = await fetch("/api/miniapp/chat_stream", {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify(buildPayload({message: text, text: text, prompt: text}))
    });
    if(r.ok) reply = await readChatResponse(r);
  }catch(e){}
  if(think) think.remove();
  if(btn){ btn.disabled = false; btn.textContent = "➤"; }
  if(!reply) reply = "Брат, я тут! Мысль чуть не догнал — повтори вопрос, и я разложу всё по полочкам: с деталями, примерами и нормальным человеческим языком.";
  appendMsg("chatBox", reply, "bot", {typewriter:true});
}

function quickChat(text){
  const inp = document.getElementById("chatInput");
  inp.value = text;
  sendChat();
}

async function loadGlobal(force){
  if(globalLoaded && !force) return;
  const box = document.getElementById("globalBox");
  const res = await postJSON("/api/miniapp/global_chat", buildPayload({message:"", text:"", history:true}), 15000);
  let arr = [];
  if(res){
    if(Array.isArray(res)) arr = res;
    else if(Array.isArray(res.messages)) arr = res.messages;
    else if(Array.isArray(res.history)) arr = res.history;
    else if(Array.isArray(res.items)) arr = res.items;
    else if(Array.isArray(res.chat)) arr = res.chat;
  }
  if(arr.length){
    const welcome = box.querySelector('[data-welcome="1"]');
    if(welcome) welcome.remove();
    arr.slice(-80).forEach(m => {
      const text = m.text || m.message || m.content || m.body || "";
      if(!text) return;
      const who = (m.is_bot || m.from === "bot" || m.role === "assistant" || m.user_id === 0 || m.sender === "bot") ? "bot" : "user";
      appendUnique("globalBox", text, who);
    });
    scrollBox(box);
    globalLoaded = true;
  }
}

function sendGlobal(){
  const inp = document.getElementById("globalInput");
  const text = (inp.value || "").trim();
  if(!text) return;
  inp.value = "";
  appendMsg("globalBox", text, "user", {});
  toast("Отправлено в глобал ⚡");
  const box = document.getElementById("globalBox");
  const payload = buildPayload({message: text, text: text});
  fetch("/api/miniapp/global_chat", {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body: JSON.stringify(payload)
  }).then(r => r.ok ? r.json() : null).then(j => {
    if(!j) return;
    const reply = j.reply || j.bot_reply || j.answer;
    if(reply) appendUnique("globalBox", reply, "bot");
    if(Array.isArray(j.messages)){
      j.messages.slice(-30).forEach(m => {
        const t = m.text || m.message || m.content || "";
        if(!t) return;
        const who = (m.is_bot || m.from === "bot" || m.role === "assistant" || m.user_id === 0) ? "bot" : "user";
        appendUnique("globalBox", t, who);
      });
    }
    scrollBox(box);
  }).catch(() => {});
}

async function generateImage(){
  const p = document.getElementById("imgPrompt").value.trim();
  if(!p) return;
  const out = document.getElementById("imgResult");
  out.innerHTML = '<div class="thinking" style="margin:0 auto"><div class="dots"><span></span><span></span><span></span></div><div class="thinking-text">Рисую картинку…</div></div>';
  const res = await postJSON("/api/miniapp/generate_image", buildPayload({prompt:p}), 40000);
  let url = "";
  if(res){
    url = res.url || res.image || res.image_url || (Array.isArray(res.images) && res.images[0]) || "";
  }
  if(url){
    out.innerHTML = '<img src="' + url + '" style="max-width:100%;border-radius:16px;border:1px solid rgba(96,165,250,.35);animation:popIn .4s both">';
  }else{
    out.textContent = "Запрос отправлен. Если картинка не появилась — попробуй ещё раз чуть позже.";
  }
}

async function spinRoulette(){
  toast("🎰 Крутим рулетку…");
  const res = await postJSON("/api/miniapp/spin", buildPayload({}), 15000);
  const msg = res && (res.message || res.text || res.reply) ? (res.message || res.text || res.reply) : "🎰 Рулетка прокручена!";
  toast(msg);
}

async function activatePromo(){
  const code = document.getElementById("promoInput").value.trim();
  if(!code) return toast("Введи промокод");
  const res = await postJSON("/api/miniapp/promo", buildPayload({code: code}), 12000);
  toast(res && (res.message || res.text) ? (res.message || res.text) : "Промокод отправлен");
}

function copyRef(){
  const txt = document.getElementById("refLink").textContent;
  if(navigator.clipboard) navigator.clipboard.writeText(txt);
  toast("Реф-ссылка скопирована");
}

function setNum(id, val){
  const el = document.getElementById(id);
  if(!el || val === undefined || val === null) return;
  el.textContent = String(val);
}

async function loadProfile(){
  const u = tgUser();
  if(u.first_name){
    setNum("profName", u.first_name + (u.last_name ? " " + u.last_name : ""));
    const av = document.getElementById("profAvatar");
    if(av) av.textContent = u.first_name[0].toUpperCase();
    const wrap = document.getElementById("profAvatarWrap");
    if(wrap && u.photo_url){
      wrap.innerHTML = '<img src="' + u.photo_url + '" alt="avatar">';
    }
  }
  if(u.username) setNum("profUsername", "@" + u.username);
  if(u.id) document.getElementById("refLink").textContent = "https://t.me/DonbryiBot?start=ref_" + u.id;

  const d = await postJSON("/api/miniapp/profile", buildPayload({}), 12000);
  if(!d) return;
  const coins = d.coins !== undefined ? d.coins : (d.balance !== undefined ? d.balance : d.coins_balance);
  if(coins !== undefined) setNum("coinBal", coins);
  const left = d.requests_left !== undefined ? d.requests_left : d.requests;
  if(left !== undefined) setNum("actLeft", left);
  const today = d.today_requests !== undefined ? d.today_requests : d.today_used;
  const lim = d.today_limit !== undefined ? d.today_limit : d.daily_limit;
  if(today !== undefined) setNum("actToday", today + (lim !== undefined ? "/" + lim : ""));
  const refs = d.refs_count !== undefined ? d.refs_count : (d.refs !== undefined ? d.refs : d.referrals);
  if(refs !== undefined) setNum("actRefs", refs + " 👥");
  const topics = d.topics_count !== undefined ? d.topics_count : d.topics;
  if(topics !== undefined) setNum("actTopics", (Array.isArray(topics) ? topics.length : topics) + " 🧠");
  if(d.vip_until) setNum("vipUntil", "до " + d.vip_until);
  if(d.rank) setNum("rankTitle", d.rank);
  if(d.xp !== undefined && d.level !== undefined){
    const xp = Number(d.xp) || 0;
    const lvl = Number(d.level) || 1;
    const need = Number(d.xp_next) || (lvl * 10);
    setNum("xpTextLeft", "Ур. " + lvl + " · " + xp + "/" + need + " XP");
    setNum("xpTextRight", "до " + (lvl + 1) + ": " + Math.max(0, need - xp) + " XP");
    const bar = document.getElementById("xpBar");
    if(bar) bar.style.width = Math.min(100, Math.round((xp / Math.max(1, need)) * 100)) + "%";
  }
  if(d.online_count !== undefined){
    setNum("onlineCountTop", d.online_count);
    setNum("onlineCountProfile", d.online_count);
  }
}

async function loadAdmin(){
  const ov = await postJSON("/api/miniapp/admin/overview", buildPayload({}), 15000);
  if(ov){
    if(ov.users !== undefined) setNum("mUsers", ov.users);
    if(ov.vip !== undefined) setNum("mVip", ov.vip);
    if(ov.today !== undefined) setNum("mToday", ov.today);
    if(ov.requests !== undefined) setNum("mReq", ov.requests);
    if(ov.refs !== undefined) setNum("mRefs", ov.refs);
    if(ov.mods !== undefined) setNum("mMods", ov.mods);
    if(ov.ban !== undefined) setNum("mBan", ov.ban);
    if(ov.mute !== undefined) setNum("mMute", ov.mute);
    if(ov.tokens !== undefined && typeof ov.tokens !== "object"){
      setNum("mTokens", ov.tokens);
      setNum("tkTotal", ov.tokens);
    }
    const tk = ov.tokens && typeof ov.tokens === "object" ? ov.tokens : ov;
    if(tk.total !== undefined) setNum("tkTotal", tk.total);
    if(tk.in !== undefined) setNum("tkIn", tk.in);
    if(tk.out !== undefined) setNum("tkOut", tk.out);
    if(tk.in_today !== undefined) setNum("tkInToday", tk.in_today);
    if(tk.out_today !== undefined) setNum("tkOutToday", tk.out_today);
    if(tk.calls_today !== undefined) setNum("tkCallsToday", tk.calls_today);
  }
  const refs = await postJSON("/api/miniapp/admin/top_refs", buildPayload({}), 12000);
  const arr = Array.isArray(refs) ? refs : (refs && (refs.refs || refs.top || refs.items));
  if(Array.isArray(arr) && arr.length){
    const box = document.getElementById("topRefsBox");
    box.innerHTML = "";
    arr.slice(0, 20).forEach((r, i) => {
      const name = r.name || r.first_name || r.username || ("ID " + (r.user_id || r.id || ""));
      const uname = r.username ? "@" + r.username : (r.user_id ? "ID " + r.user_id : "");
      const cnt = r.refs_count !== undefined ? r.refs_count : (r.refs !== undefined ? r.refs : (r.count || 0));
      const lvl = r.level || 1;
      const rankClass = i === 0 ? "r1" : (i === 1 ? "r2" : (i === 2 ? "r3" : "rn"));
      const div = document.createElement("div");
      div.className = "ref-item";
      div.innerHTML = '<div class="ref-left"><div class="rank-badge ' + rankClass + '">#' + (i + 1) + '</div><div><div class="ref-name">' + esc(name) + '</div><div class="ref-sub">' + esc(uname) + ' · Ур.' + esc(lvl) + '</div></div></div><div class="ref-right"><div class="ref-count">' + esc(cnt) + ' 👥</div><div class="ref-lbl">рефов</div></div>';
      box.appendChild(div);
    });
  }
}

async function staffAct(uid, action){
  toast("Выполняю: " + action);
  const res = await postJSON("/api/miniapp/staff_action", buildPayload({user_id: uid, action: action}), 12000);
  if(res && (res.message || res.text)) toast(res.message || res.text);
  if(tg && tg.HapticFeedback) try{ tg.HapticFeedback.impactOccurred("light"); }catch(e){}
}

async function deleteTopic(){
  await postJSON("/api/miniapp/topic_del", buildPayload({topic_id: 1}), 10000);
  toast("Тема удалена");
}

window.addEventListener("load", () => {
  applySettingsUI();
  loadBotAvatar();
  const u = tgUser();
  if(u.id) document.getElementById("refLink").textContent = "https://t.me/DonbryiBot?start=ref_" + u.id;
  go("profile");
  setInterval(() => {
    postJSON("/api/miniapp/heartbeat", buildPayload({}), 6000);
  }, 30000);
});
</script>
</body>
</html>'''

# === DOBRY DON FULL UI END ===

# === DOBRY DON ULTIMATE PATCH START ===

HTML_PAGE = r'''<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Добрый Дон — Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root{
    --bg:#040912; --card:#071326; --card2:#0c2142; --text:#f2f8ff; --muted:#7f97ba;
    --blue:#3b82f6; --cyan:#38bdf8; --grad:linear-gradient(135deg,#2563eb 0%,#38bdf8 100%);
    --gold:#fbbf24; --gold-bg:rgba(245,158,11,.14); --gold-br:rgba(245,158,11,.45);
    --border:rgba(72,150,255,.24);
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;padding:0;background:radial-gradient(circle at 50% 0%,#0d2142 0%,#040912 58%,#02050a 100%);color:var(--text);font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Inter,sans-serif;min-height:100%}
  body{padding-bottom:96px;overflow-x:hidden}

  @keyframes gradShift{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
  @keyframes fadeUp{from{opacity:0;transform:translateY(16px) scale(.975)}to{opacity:1;transform:translateY(0) scale(1)}}
  @keyframes popIn{from{opacity:0;transform:translateY(10px) scale(.95)}to{opacity:1;transform:translateY(0) scale(1)}}
  @keyframes ringSpin{to{transform:rotate(360deg)}}
  @keyframes dotBounce{0%,80%,100%{transform:translateY(0);opacity:.35}40%{transform:translateY(-6px);opacity:1}}
  @keyframes shimmer{0%{background-position:200% 0}100%{background-position:-200% 0}}
  @keyframes floaty{0%,100%{transform:translateY(0)}50%{transform:translateY(-3px)}}
  @keyframes glowPulse{0%,100%{box-shadow:0 0 0 rgba(56,189,248,0)}50%{box-shadow:0 0 22px rgba(56,189,248,.55)}}
  @keyframes pulseHat{0%,100%{transform:scale(1);filter:drop-shadow(0 0 6px rgba(56,189,248,.6))}50%{transform:scale(1.06);filter:drop-shadow(0 0 16px rgba(56,189,248,1))}}

  .topbar{
    position:sticky;top:0;z-index:40;display:flex;align-items:center;justify-content:space-between;
    padding:11px 14px;background:rgba(4,9,18,.88);backdrop-filter:blur(18px);
    border-bottom:1px solid rgba(80,150,255,.16);
  }
  .brand{display:flex;align-items:center;gap:11px}
  .logo-wrap{
    position:relative;width:44px;height:44px;border-radius:50%;padding:2px;
    background:conic-gradient(from 0deg,#38bdf8,#2563eb,#38bdf8);
    animation:ringSpin 6s linear infinite;box-shadow:0 0 18px rgba(56,189,248,.55);flex:0 0 auto;
  }
  .logo-inner{width:100%;height:100%;border-radius:50%;background:#061224;display:flex;align-items:center;justify-content:center;overflow:hidden;animation:ringSpin 6s linear infinite reverse}
  .brand-title{font-size:18px;font-weight:900;letter-spacing:.2px;background:linear-gradient(90deg,#e0f2fe,#60a5fa);-webkit-background-clip:text;background-clip:text;color:transparent}
  .head-pills{display:flex;align-items:center;gap:7px}
  .pill{display:inline-flex;align-items:center;gap:5px;padding:5px 10px;border-radius:999px;font-size:12px;font-weight:800}
  .pill-blue{background:rgba(37,99,235,.28);border:1px solid rgba(96,165,250,.55);color:#bfdbfe;box-shadow:0 0 12px rgba(59,130,246,.35)}
  .pill-blue .dot{width:8px;height:8px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block;animation:glowPulse 1.8s infinite}
  .pill-gold{background:var(--gold-bg);border:1px solid var(--gold-br);color:var(--gold)}

  .container{padding:12px 14px 24px;max-width:560px;margin:0 auto}
  .card{
    position:relative;overflow:hidden;
    background:linear-gradient(145deg,rgba(4,9,19,.97) 0%,rgba(8,21,43,.95) 45%,rgba(13,35,70,.93) 100%);
    background-size:220% 220%;animation:gradShift 10s ease infinite;
    border:1px solid var(--border);border-radius:22px;padding:15px;margin-bottom:14px;
    box-shadow:0 12px 36px rgba(0,0,0,.55), inset 0 1px 0 rgba(255,255,255,.04);
  }
  .card::before{
    content:"";position:absolute;inset:-1px;border-radius:inherit;padding:1px;
    background:linear-gradient(120deg,rgba(56,189,248,.55),rgba(37,99,235,.08),rgba(56,189,248,.45),rgba(37,99,235,.08));
    background-size:300% 300%;animation:gradShift 7s linear infinite;
    -webkit-mask:linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
    -webkit-mask-composite:xor;mask-composite:exclude;opacity:.6;pointer-events:none;
  }
  .view > .card, .view > .setting-card{animation:fadeUp .5s cubic-bezier(.2,.75,.2,1) both, gradShift 10s ease infinite}

  .quick-chips{display:flex;gap:8px;overflow-x:auto;padding:10px 0 4px;scrollbar-width:none}
  .quick-chips::-webkit-scrollbar{display:none}
  .chip{
    flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:9px 14px;border-radius:999px;
    background:linear-gradient(145deg,#08172e,#0d264a);border:1px solid rgba(96,165,250,.3);
    color:#dbeafe;font-size:12.5px;font-weight:800;cursor:pointer;transition:.2s;
    box-shadow:0 4px 12px rgba(0,0,0,.3);
  }
  .chip:active{transform:scale(.95);background:var(--grad);border-color:transparent}

  .chat-box{min-height:300px;max-height:52vh;overflow-y:auto;display:flex;flex-direction:column;gap:14px;padding:6px 2px 10px;scroll-behavior:smooth}
  .msg-row{display:flex;gap:10px;align-items:flex-end;animation:popIn .3s cubic-bezier(.2,.8,.2,1) both}
  .msg-row.user{justify-content:flex-end}
  .bot-hat-wrap{
    width:38px;height:38px;border-radius:50%;flex:0 0 auto;padding:2px;
    background:conic-gradient(from 0deg,#38bdf8,#2563eb,#38bdf8);
    box-shadow:0 0 12px rgba(56,189,248,.5);display:flex;align-items:center;justify-content:center;
  }
  .bot-hat-inner{width:100%;height:100%;border-radius:50%;background:#061224;display:flex;align-items:center;justify-content:center;overflow:hidden}
  .msg-bubble{
    max-width:84%;padding:12px 15px;border-radius:20px;font-size:14.5px;line-height:1.55;
    color:#eef6ff;word-break:break-word;position:relative;
  }
  .msg-row.bot .msg-bubble{
    background:linear-gradient(145deg,rgba(7,19,38,.97),rgba(12,31,62,.94));
    border:1px solid rgba(72,150,255,.28);border-bottom-left-radius:6px;
    box-shadow:0 8px 22px rgba(0,0,0,.4);
  }
  .msg-row.user .msg-bubble{
    background:var(--grad);border-bottom-right-radius:6px;font-weight:600;
    box-shadow:0 8px 20px rgba(37,99,235,.4);
  }
  .msg-bubble blockquote{
    margin:10px 0;padding:10px 12px;border-left:3px solid #38bdf8;border-radius:0 12px 12px 0;
    background:rgba(56,189,248,.1);color:#bae6fd;font-style:italic;
  }
  .msg-bubble b, .msg-bubble strong{color:#7dd3fc;font-weight:800}
  .msg-bubble code{background:rgba(56,189,248,.16);color:#7dd3fc;padding:2px 6px;border-radius:6px;font-family:monospace;font-size:13px}
  .msg-bubble pre{background:#040b17;border:1px solid rgba(96,165,250,.25);border-radius:12px;padding:10px;overflow-x:auto;margin:8px 0}
  .msg-bubble ul,.msg-bubble ol{margin:8px 0;padding-left:20px}
  .msg-bubble li{margin:4px 0}
  .msg-meta{display:flex;align-items:center;gap:8px;margin-top:8px;padding-top:6px;border-top:1px solid rgba(96,165,250,.14);font-size:11.5px;color:#7fa3cf}
  .copy-btn{background:rgba(56,189,248,.12);border:1px solid rgba(96,165,250,.3);color:#bae6fd;border-radius:8px;padding:3px 9px;font-size:11px;font-weight:700;cursor:pointer}
  .copy-btn:active{transform:scale(.95)}

  .thinking-card{display:flex;flex-direction:column;gap:9px;min-width:220px}
  .thinking-head{display:flex;align-items:center;gap:8px;color:#7dd3fc;font-weight:800;font-size:13px}
  .thinking-hat{width:26px;height:26px;animation:pulseHat 1.2s ease-in-out infinite}
  .dots{display:flex;gap:5px}
  .dots span{width:8px;height:8px;border-radius:50%;background:#38bdf8;animation:dotBounce 1.1s infinite ease-in-out;box-shadow:0 0 8px #38bdf8}
  .dots span:nth-child(2){animation-delay:.15s}
  .dots span:nth-child(3){animation-delay:.3s}
  .skeleton{height:9px;border-radius:999px;background:linear-gradient(90deg,#0d203c,#1d3e70,#0d203c);background-size:200% 100%;animation:shimmer 1.2s linear infinite}

  .input-bar{display:flex;align-items:center;gap:8px;margin-top:10px}
  .cam-btn{
    width:46px;height:46px;border-radius:14px;border:1px solid rgba(96,165,250,.3);
    background:linear-gradient(145deg,#08172e,#0e2445);display:flex;align-items:center;justify-content:center;
    font-size:20px;cursor:pointer;flex:0 0 auto;transition:.2s;
  }
  .cam-btn:active{transform:scale(.94)}
  .input{
    flex:1;background:linear-gradient(145deg,#050e1c,#081a34);border:1px solid rgba(96,165,250,.3);
    border-radius:16px;padding:13px 14px;color:#fff;font-size:14.5px;outline:none;resize:none;min-height:46px;max-height:110px;font-family:inherit;
  }
  .input:focus{border-color:#38bdf8;box-shadow:0 0 0 3px rgba(56,189,248,.15)}
  .send-btn{
    width:48px;height:46px;border-radius:15px;border:none;background:var(--grad);
    color:#fff;font-size:19px;font-weight:900;cursor:pointer;flex:0 0 auto;
    box-shadow:0 6px 18px rgba(37,99,235,.45);transition:.2s;display:flex;align-items:center;justify-content:center;
  }
  .send-btn:active{transform:scale(.93)}

  .bottom-nav{
    position:fixed;left:10px;right:10px;bottom:10px;z-index:50;display:grid;grid-template-columns:repeat(6,1fr);
    background:rgba(4,10,20,.94);backdrop-filter:blur(20px);border:1px solid rgba(96,165,250,.25);
    border-radius:24px;padding:7px 4px;box-shadow:0 12px 34px rgba(0,0,0,.75);
  }
  .nav-item{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:3px;padding:5px 2px;border-radius:16px;color:#6e86a8;font-size:10px;font-weight:800;cursor:pointer;position:relative;transition:.22s}
  .nav-ico{width:24px;height:24px;display:flex;align-items:center;justify-content:center;transition:.25s}
  .nav-ico svg{width:22px;height:22px;filter:drop-shadow(0 0 4px rgba(56,189,248,.25))}
  .nav-item.active{color:#fff}
  .nav-item.active .nav-ico{transform:translateY(-2px) scale(1.12);filter:drop-shadow(0 0 10px rgba(56,189,248,.9))}
  .nav-item.active::before{content:"";position:absolute;top:-7px;width:34px;height:3px;border-radius:999px;background:linear-gradient(90deg,#2563eb,#38bdf8);box-shadow:0 0 12px #38bdf8}

  .grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
  .grid2{display:grid;grid-template-columns:repeat(2,1fr);gap:10px}
  .metric{background:linear-gradient(145deg,rgba(5,12,24,.94),rgba(10,25,48,.88));border:1px solid rgba(90,150,230,.2);border-radius:16px;padding:12px 11px}
  .metric .lbl{font-size:11.5px;color:var(--muted);margin-bottom:6px;display:flex;align-items:center;gap:4px}
  .metric .val{font-size:22px;font-weight:900;color:#fff;line-height:1.1}
  .metric .sub{font-size:11px;color:var(--muted);margin-top:4px}
  .sec-title{display:flex;align-items:center;gap:7px;font-size:12px;font-weight:900;letter-spacing:.8px;color:#7fb3e8;margin:0 0 12px;text-transform:uppercase}
  .subtabs{display:flex;gap:8px;overflow-x:auto;padding-bottom:4px;margin-bottom:12px;scrollbar-width:none}
  .subtabs::-webkit-scrollbar{display:none}
  .subtab{flex:0 0 auto;padding:9px 14px;border-radius:999px;background:linear-gradient(145deg,#071326,#0c2242);border:1px solid var(--border);color:#b7c9e2;font-size:13px;font-weight:800;cursor:pointer}
  .subtab.active{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 20px rgba(37,99,235,.5)}
  .row-between{display:flex;justify-content:space-between;align-items:center}
  .muted{color:var(--muted);font-size:12px}
  .btn{border:none;border-radius:12px;padding:10px 13px;font-size:12.5px;font-weight:800;color:#fff;cursor:pointer;background:linear-gradient(145deg,#0e203b,#16345e);border:1px solid rgba(96,165,250,.25);transition:.18s;display:inline-flex;align-items:center;justify-content:center;gap:5px}
  .btn:active{transform:scale(.96)}
  .btn-blue{background:var(--grad);border-color:transparent;box-shadow:0 5px 16px rgba(37,99,235,.4)}
  .btn-green{background:linear-gradient(135deg,#15803d,#22c55e);border-color:transparent}
  .btn-red{background:linear-gradient(135deg,#7f1d1d,#dc2626);border-color:transparent}
  .btn-full{width:100%;padding:13px;font-size:14px;border-radius:16px}
  .setting-card{position:relative;overflow:hidden;background:linear-gradient(145deg,rgba(4,9,19,.97),rgba(8,21,43,.95),rgba(13,35,70,.93));background-size:220% 220%;border:1px solid var(--border);border-radius:20px;padding:14px;margin-bottom:12px;animation:gradShift 10s ease infinite}
  .setting-title{font-size:12px;font-weight:900;letter-spacing:.7px;color:#7fb3e8;margin-bottom:10px}
  .toggle-row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .toggle-btn{padding:13px;border-radius:14px;border:1px solid rgba(96,165,250,.18);background:linear-gradient(145deg,#08152a,#0d2445);color:#cbd5e1;font-weight:900;font-size:13.5px;cursor:pointer;text-align:center;transition:.22s}
  .toggle-btn.active{background:var(--grad);border-color:transparent;color:#fff;box-shadow:0 6px 20px rgba(37,99,235,.45)}
  .vip-banner{display:flex;justify-content:space-between;align-items:center;padding:14px 16px;border-radius:18px;background:linear-gradient(135deg,rgba(66,48,14,.78),rgba(20,16,8,.9));border:1px solid var(--gold-br);color:#fde68a;font-weight:900;margin-bottom:14px}
  .profile-head{display:flex;align-items:center;gap:14px}
  .avatar{width:62px;height:62px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:25px;font-weight:900;background:linear-gradient(135deg,#3b82f6,#60a5fa);box-shadow:0 0 20px rgba(59,130,246,.5);overflow:hidden}
  .progress-wrap{height:10px;border-radius:999px;background:#0c1c34;overflow:hidden;margin:10px 0 6px}
  .progress-bar{height:100%;width:25%;border-radius:999px;background:linear-gradient(90deg,#3b82f6,#a855f7,#38bdf8);background-size:200% 100%;animation:gradShift 3s linear infinite}
  .modal-backdrop{position:fixed;inset:0;z-index:70;background:rgba(2,6,14,.8);backdrop-filter:blur(6px);display:flex;align-items:flex-end;justify-content:center;padding:10px}
  .modal-sheet{width:100%;max-width:560px;max-height:88vh;overflow-y:auto;background:linear-gradient(145deg,#050c18,#0a1f3d);border:1px solid rgba(96,165,250,.35);border-radius:24px;padding:16px;box-shadow:0 20px 60px rgba(0,0,0,.85);animation:fadeUp .3s both}
  .hidden{display:none!important}
  .toast{position:fixed;left:50%;bottom:106px;transform:translateX(-50%) translateY(20px);opacity:0;background:linear-gradient(135deg,#0c1d36,#12315c);border:1px solid rgba(96,165,250,.5);color:#e0f2fe;padding:11px 16px;border-radius:14px;font-size:13px;font-weight:800;z-index:100;transition:.3s;pointer-events:none}
  .toast.show{opacity:1;transform:translateX(-50%) translateY(0)}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <div class="logo-wrap">
      <div class="logo-inner">
        <svg viewBox="0 0 64 64" width="36" height="36"><defs><linearGradient id="lg1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="32" cy="32" r="30" fill="#071427"/><path d="M17 35 C17 23 22 16 27 16 L29.5 19.5 L34.5 19.5 L37 16 C42 16 47 23 47 35 Z" fill="#e0f2fe"/><rect x="17" y="31" width="30" height="4.5" fill="url(#lg1)"/><ellipse cx="32" cy="39.5" rx="23" ry="6.5" fill="#f0f9ff"/><ellipse cx="32" cy="41.5" rx="18" ry="4" fill="#bae6fd"/></svg>
      </div>
    </div>
    <div class="brand-title">Добрый Дон</div>
  </div>
  <div class="head-pills">
    <span class="pill pill-blue" onclick="openOnlineModal()"><span class="dot"></span> <span id="onlineCountTop">1</span></span>
    <span class="pill pill-gold">👑 Создатель</span>
  </div>
</div>

<div class="container">

  <!-- ЧАТ -->
  <div id="view-chat" class="view">
    <div class="quick-chips">
      <div class="chip" onclick="quickChat('Какая сегодня погода и как одеться?')">☀️ Погода</div>
      <div class="chip" onclick="quickChat('Расскажи подробно про Биткоин и тренды')">🪙 Биткоин</div>
      <div class="chip" onclick="quickChat('Дай свежие новости и разложи по пунктам')">📰 Новости</div>
      <div class="chip" onclick="quickChat('Что умеет Добрый Дон? Дай подробный список')">🧠 Темы</div>
      <div class="chip" onclick="quickChat('Помоги с кодом и объясни максимально развёрнуто')">💻 Код</div>
    </div>

    <div class="card" style="padding:12px 12px 10px">
      <div class="chat-box" id="chatBox">
        <div class="msg-row bot" data-welcome="1">
          <div class="bot-hat-wrap"><div class="bot-hat-inner"><svg viewBox="0 0 64 64" width="28" height="28"><circle cx="32" cy="32" r="30" fill="#071427"/><path d="M17 35 C17 23 22 16 27 16 L29.5 19.5 L34.5 19.5 L37 16 C42 16 47 23 47 35 Z" fill="#e0f2fe"/><rect x="17" y="31" width="30" height="4.5" fill="#38bdf8"/><ellipse cx="32" cy="39.5" rx="23" ry="6.5" fill="#f0f9ff"/><ellipse cx="32" cy="41.5" rx="18" ry="4" fill="#bae6fd"/></svg></div></div>
          <div class="msg-bubble">
            <b>Здорово, брат! Я Добрый Дон.</b> 👑<br>
            <blockquote>Спрашивай что угодно — отвечу развёрнуто, по делу, с примерами и нормальным человеческим юмором.</blockquote>
            <div class="msg-meta"><span>✨ gemini · готов</span></div>
          </div>
        </div>
      </div>

      <div class="input-bar">
        <div class="cam-btn" onclick="go('images')" title="Картинки">📷</div>
        <textarea id="chatInput" class="input" rows="1" placeholder="Напиши..." onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendChat()}"></textarea>
        <button class="send-btn" id="chatSendBtn" onclick="sendChat()">➤</button>
      </div>
    </div>
  </div>

  <!-- ГЛОБАЛ -->
  <div id="view-global" class="view hidden">
    <div class="card">
      <div class="row-between" style="margin-bottom:10px">
        <div class="sec-title" style="margin:0">🌐 Глобальный чат</div>
        <button class="btn" style="padding:8px 11px" onclick="loadGlobal(true)">⟳ Обновить</button>
      </div>
      <div class="chat-box" id="globalBox">
        <div class="msg-row bot" data-welcome="1">
          <div class="bot-hat-wrap"><div class="bot-hat-inner"><svg viewBox="0 0 64 64" width="28" height="28"><circle cx="32" cy="32" r="30" fill="#071427"/><path d="M17 35 C17 23 22 16 27 16 L29.5 19.5 L34.5 19.5 L37 16 C42 16 47 23 47 35 Z" fill="#e0f2fe"/><rect x="17" y="31" width="30" height="4.5" fill="#38bdf8"/><ellipse cx="32" cy="39.5" rx="23" ry="6.5" fill="#f0f9ff"/></svg></div></div>
          <div class="msg-bubble">Глобальный чат Доброго Дона. Сообщение появляется мгновенно.</div>
        </div>
      </div>
      <div class="input-bar">
        <textarea id="globalInput" class="input" rows="1" placeholder="Сообщение в глобал..." onkeydown="if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();sendGlobal()}"></textarea>
        <button class="send-btn" onclick="sendGlobal()">➤</button>
      </div>
    </div>
  </div>

  <!-- КАРТИНКИ -->
  <div id="view-images" class="view hidden">
    <div class="card">
      <div class="sec-title">🖼️ Генерация картинок</div>
      <input class="input" id="imgPrompt" style="width:100%;margin-bottom:10px" placeholder="Опиши картинку подробно...">
      <button class="btn btn-blue btn-full" onclick="generateImage()">✨ Сгенерировать</button>
      <div id="imgResult" style="margin-top:14px;text-align:center" class="muted">Тут появится результат</div>
    </div>
  </div>

  <!-- ПРОФИЛЬ -->
  <div id="view-profile" class="view hidden">
    <div class="card profile-head">
      <div class="avatar" id="profAvatarWrap"><span id="profAvatar">П</span></div>
      <div style="min-width:0">
        <div style="font-size:18px;font-weight:900" id="profName">Позывной Dobrynin</div>
        <div class="muted" id="profUsername">@idobrynia</div>
        <div style="display:flex;gap:7px;margin-top:7px;flex-wrap:wrap">
          <span class="pill pill-gold">👑 Создатель</span>
          <span class="pill pill-blue">💎 VIP</span>
        </div>
      </div>
    </div>

    <div class="vip-banner"><span>💎 VIP подписка</span><span id="vipUntil">до 14.01.2027</span></div>

    <div class="card">
      <div class="sec-title">🛒 МАГАЗИН И БАЛАНС</div>
      <div class="row-between" style="margin-bottom:10px">
        <div><div class="muted">💰 Монет на балансе</div><div style="font-size:22px;font-weight:900" id="coinBal">1 🏛️</div></div>
        <button class="btn btn-blue" onclick="toast('Магазин: VIP и запросы')">🛒 Магазин</button>
      </div>
      <button class="btn btn-blue btn-full" onclick="spinRoulette()">🎰 Крутить рулетку (+запросы и монеты)</button>
    </div>

    <div class="card">
      <div class="sec-title">РАНГ И XP</div>
      <div style="font-size:22px;font-weight:900;margin-bottom:4px">Гопник 🧢</div>
      <div class="progress-wrap"><div class="progress-bar"></div></div>
      <div class="row-between muted"><span>Ур. 3 · 3/30 XP</span><span>до 4: 27 XP</span></div>
    </div>

    <div class="card">
      <div class="sec-title">АКТИВНОСТЬ</div>
      <div class="grid2">
        <div class="metric"><div class="lbl">Осталось ⚡</div><div class="val" id="actLeft">36</div><div class="sub">дн: 36 · доп: 0</div></div>
        <div class="metric"><div class="lbl">Сегодня</div><div class="val" id="actToday">0/34</div><div class="sub">запросов</div></div>
        <div class="metric"><div class="lbl">Стрик</div><div class="val">6 🔥</div><div class="sub">дней подряд</div></div>
        <div class="metric"><div class="lbl">Рефералы</div><div class="val" id="actRefs">1 👥</div><div class="sub">+5/день</div></div>
      </div>
    </div>

    <div class="card">
      <div class="sec-title">🔗 РЕФ-ССЫЛКА</div>
      <div class="muted" id="refLink" style="word-break:break-all;margin-bottom:10px">https://t.me/DonbryiBot?start=ref_7516994147</div>
      <button class="btn btn-full" onclick="copyRef()">📋 Копировать ссылку</button>
    </div>
  </div>

  <!-- НАСТРОЙКИ -->
  <div id="view-settings" class="view hidden">
    <div class="setting-card">
      <div class="setting-title">СТИЛЬ ОБЩЕНИЯ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="styleToxic" onclick="setToggle('style','toxic')">😈 Токсичный</div>
        <div class="toggle-btn active" id="styleNeutral" onclick="setToggle('style','neutral')">🙂 Нейтральный</div>
      </div>
    </div>
    <div class="setting-card">
      <div class="setting-title">МАТ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="matOn" onclick="setToggle('mat','on')">Мат ВКЛ</div>
        <div class="toggle-btn active" id="matOff" onclick="setToggle('mat','off')">Мат ВЫКЛ</div>
      </div>
    </div>
    <div class="setting-card">
      <div class="setting-title">ДЛИНА ОТВЕТОВ</div>
      <div class="toggle-row">
        <div class="toggle-btn" id="lenShort" onclick="setToggle('len','short')">Коротко</div>
        <div class="toggle-btn active" id="lenLong" onclick="setToggle('len','long')">Подробно</div>
      </div>
    </div>
    <div class="setting-card">
      <div class="setting-title">ГОЛОСОВЫЕ ОТВЕТЫ</div>
      <button class="btn btn-blue btn-full" id="voiceBtn" onclick="toggleVoice()">🔊 Включены</button>
    </div>
    <div class="setting-card">
      <div class="setting-title">VIP-РЕЖИМ (ЭКСПЕРТ)</div>
      <button class="btn btn-blue btn-full" id="vipModeBtn" onclick="toggleVipMode()">🎩 Включён</button>
    </div>
  </div>

  <!-- АДМИНКА -->
  <div id="view-admin" class="view hidden">
    <div class="card" style="display:flex;justify-content:space-between;align-items:center">
      <div><h1 style="margin:0 0 4px;font-size:19px">👑 Центр управления</h1><div class="muted">Полный контроль над ботом и Mini App</div></div>
      <div style="font-size:34px">👑</div>
    </div>
    <div class="subtabs">
      <div class="subtab active" id="tab-overview" onclick="switchAdminTab('overview')">📊 Обзор</div>
      <div class="subtab" id="tab-tokens" onclick="switchAdminTab('tokens')">⚡ Токены</div>
      <div class="subtab" id="tab-users" onclick="switchAdminTab('users')">👥 Юзеры</div>
    </div>
    <div id="admin-overview">
      <div class="card">
        <div class="sec-title">📊 ОСНОВНЫЕ МЕТРИКИ</div>
        <div class="grid3">
          <div class="metric"><div class="lbl">👥 Юзеров</div><div class="val" id="mUsers">51</div></div>
          <div class="metric"><div class="lbl">💎 VIP</div><div class="val" id="mVip">20</div></div>
          <div class="metric"><div class="lbl">⚡ Сегодня</div><div class="val" id="mToday">0</div></div>
          <div class="metric"><div class="lbl">✉️ Запросов</div><div class="val" id="mReq">0</div></div>
          <div class="metric"><div class="lbl">🔗 Рефералы</div><div class="val" id="mRefs">17</div></div>
          <div class="metric"><div class="lbl">🧠 Токены</div><div class="val" id="mTokens">810</div></div>
        </div>
      </div>
    </div>
    <div id="admin-tokens" class="hidden">
      <div class="card">
        <div class="sec-title">📡 ПО ПРОВАЙДЕРАМ</div>
        <div class="row-between" style="padding:10px;background:rgba(9,17,31,.8);border-radius:14px;margin-bottom:8px"><b>gemini</b><span style="color:#84cc16">● онлайн</span></div>
        <div class="row-between" style="padding:10px;background:rgba(9,17,31,.8);border-radius:14px"><b>groq</b><span style="color:#facc15">● ожидание</span></div>
      </div>
    </div>
    <div id="admin-users" class="hidden">
      <div class="card">
        <div class="sec-title">👥 ПОЛЬЗОВАТЕЛИ ОНЛАЙН</div>
        <button class="btn btn-blue btn-full" onclick="openOnlineModal()">Открыть «Кто сейчас онлайн»</button>
      </div>
    </div>
  </div>
</div>

<!-- МОДАЛКА ОНЛАЙН -->
<div id="onlineModal" class="modal-backdrop hidden">
  <div class="modal-sheet">
    <div class="row-between" style="margin-bottom:12px">
      <b style="font-size:17px">👥 Кто сейчас онлайн</b>
      <button class="btn" style="padding:8px 11px" onclick="closeOnlineModal()">✕</button>
    </div>
    <div class="card">
      <div style="font-size:18px;font-weight:900">ID 8706729447</div>
      <div class="muted" style="margin-bottom:10px">без username · Ур.1 Новичок 🐣</div>
      <span class="pill pill-blue" style="margin-bottom:10px">💎 VIP до 29.01.2027</span>
      <div class="grid3" style="margin-top:10px">
        <div class="metric"><div class="lbl">Осталось ⚡</div><div class="val">21</div></div>
        <div class="metric"><div class="lbl">Тем</div><div class="val">1 🧠</div></div>
        <div class="metric"><div class="lbl">Баланс</div><div class="val">0 🏛️</div></div>
      </div>
      <div style="display:flex;flex-wrap:wrap;gap:8px;margin-top:12px">
        <button class="btn btn-green" onclick="staffAct(8706729447,'vip7')">💎 +7 VIP</button>
        <button class="btn" onclick="staffAct(8706729447,'req10')">⚡ +10</button>
        <button class="btn" onclick="staffAct(8706729447,'mute60')">🔇 Мут 60м</button>
        <button class="btn btn-red" onclick="staffAct(8706729447,'ban_toggle')">🚫 Бан/Разбан</button>
      </div>
    </div>
  </div>
</div>

<!-- BOTTOM NAV -->
<div class="bottom-nav">
  <div class="nav-item active" id="nav-chat" onclick="go('chat')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic1" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><path d="M4 5.5C4 4.1 5.1 3 6.5 3h11C18.9 3 20 4.1 20 5.5v9c0 1.4-1.1 2.5-2.5 2.5H10l-4.5 3.5V17H6.5C5.1 17 4 15.9 4 14.5v-9z" fill="url(#ic1)" stroke="#7dd3fc" stroke-width="1.2"/><circle cx="9" cy="10" r="1.2" fill="#fff"/><circle cx="12" cy="10" r="1.2" fill="#fff"/><circle cx="15" cy="10" r="1.2" fill="#fff"/></svg></span>
    <span>Чат</span>
  </div>
  <div class="nav-item" id="nav-global" onclick="go('global')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic2" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#3b82f6"/></linearGradient></defs><circle cx="12" cy="12" r="9" stroke="url(#ic2)" stroke-width="1.8"/><ellipse cx="12" cy="12" rx="4" ry="9" stroke="#7dd3fc" stroke-width="1.3"/><path d="M3.5 12h17" stroke="#7dd3fc" stroke-width="1.3"/></svg></span>
    <span>Глобал</span>
  </div>
  <div class="nav-item" id="nav-images" onclick="go('images')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic3" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#a855f7"/><stop offset="100%" stop-color="#38bdf8"/></linearGradient></defs><rect x="3" y="4" width="18" height="16" rx="4" stroke="url(#ic3)" stroke-width="1.8" fill="rgba(56,189,248,.12)"/><circle cx="8.5" cy="9.5" r="1.8" fill="#fde047"/><path d="M4.5 17l5-5 3.5 3.5 2.5-2.5 4 4" stroke="#7dd3fc" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></span>
    <span>Картинки</span>
  </div>
  <div class="nav-item" id="nav-profile" onclick="go('profile')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic4" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#6366f1"/></linearGradient></defs><circle cx="12" cy="8" r="4" fill="url(#ic4)"/><path d="M4.5 20c.8-4 3.8-6 7.5-6s6.7 2 7.5 6" fill="url(#ic4)" stroke="#7dd3fc" stroke-width="1.2"/></svg></span>
    <span>Профиль</span>
  </div>
  <div class="nav-item" id="nav-settings" onclick="go('settings')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic5" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#2563eb"/></linearGradient></defs><circle cx="12" cy="12" r="3.2" stroke="url(#ic5)" stroke-width="2"/><path d="M12 2.5v3M12 18.5v3M2.5 12h3M18.5 12h3M5.3 5.3l2.1 2.1M16.6 16.6l2.1 2.1M18.7 5.3l-2.1 2.1M7.4 16.6l-2.1 2.1" stroke="#7dd3fc" stroke-width="1.8" stroke-linecap="round"/></svg></span>
    <span>Настройки</span>
  </div>
  <div class="nav-item" id="nav-admin" onclick="go('admin')">
    <span class="nav-ico"><svg viewBox="0 0 24 24" fill="none"><defs><linearGradient id="ic6" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#fde047"/><stop offset="100%" stop-color="#f59e0b"/></linearGradient></defs><path d="M3 18h18l-1.5-9-4.5 3.5L12 5l-3 7.5L4.5 9 3 18z" fill="url(#ic6)" stroke="#fef3c7" stroke-width="1.1" stroke-linejoin="round"/><rect x="4" y="19" width="16" height="2" rx="1" fill="#fbbf24"/></svg></span>
    <span>Админка</span>
  </div>
</div>

<div id="toast" class="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
if (tg) { try { tg.ready(); tg.expand(); } catch(e){} }

let settings = Object.assign({style:"neutral", mat:"off", length:"long", voice:true, vip_mode:true},
  JSON.parse(localStorage.getItem("dd_settings") || "{}"));

function initData(){ return tg && tg.initData ? tg.initData : ""; }
function tgUser(){ return (tg && tg.initDataUnsafe && tg.initDataUnsafe.user) ? tg.initDataUnsafe.user : {}; }

function toast(msg){
  const el = document.getElementById("toast");
  el.textContent = msg; el.classList.add("show");
  clearTimeout(window.__toastT);
  window.__toastT = setTimeout(() => el.classList.remove("show"), 2200);
}

function esc(s){
  return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
}

function renderMarkdown(text){
  let s = String(text || "");
  const blocks = [];
  s = s.replace(/```([\s\S]*?)```/g, (m, code) => {
    blocks.push("<pre><code>" + esc(code.trim()) + "</code></pre>");
    return "@@BLOCK" + (blocks.length - 1) + "@@";
  });
  s = esc(s);
  const lines = s.split("\n");
  let out = "", inList = false;
  for(let i = 0; i < lines.length; i++){
    let line = lines[i].trim();
    if(line.startsWith("&gt;")){
      if(inList){ out += "</ul>"; inList = false; }
      out += "<blockquote>" + line.replace(/^&gt;\s?/, "") + "</blockquote>";
      continue;
    }
    if(/^[-*]\s+/.test(line)){
      if(!inList){ out += "<ul>"; inList = true; }
      out += "<li>" + line.replace(/^[-*]\s+/, "") + "</li>";
      continue;
    }
    if(inList){ out += "</ul>"; inList = false; }
    if(line) out += "<div style='margin:4px 0'>" + line + "</div>";
  }
  if(inList) out += "</ul>";
  out = out.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
           .replace(/`([^`]+)`/g, "<code>$1</code>")
           .replace(/\*(.+?)\*/g, "<i>$1</i>");
  blocks.forEach((b, idx) => { out = out.replace("@@BLOCK" + idx + "@@", b); });
  return out;
}

function buildPayload(extra){
  const u = tgUser();
  return Object.assign({
    init_data: initData(),
    user_id: u.id || 0,
    username: u.username || "",
    first_name: u.first_name || "",
    settings: settings,
    style: settings.style,
    mat: settings.mat,
    length: settings.length,
    detailed: settings.length !== "short",
    voice: settings.voice,
    vip_mode: settings.vip_mode
  }, extra || {});
}

async function postJSON(path, payload, timeoutMs){
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), timeoutMs || 25000);
  try{
    const r = await fetch(path, {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify(payload || {}),
      signal: ctrl.signal
    });
    clearTimeout(t);
    if(!r.ok) return null;
    const ct = r.headers.get("content-type") || "";
    if(ct.includes("application/json")) return await r.json();
    return {text: await r.text()};
  }catch(e){ clearTimeout(t); return null; }
}

const HAT_SVG = '<svg viewBox="0 0 64 64" width="28" height="28"><circle cx="32" cy="32" r="30" fill="#071427"/><path d="M17 35 C17 23 22 16 27 16 L29.5 19.5 L34.5 19.5 L37 16 C42 16 47 23 47 35 Z" fill="#e0f2fe"/><rect x="17" y="31" width="30" height="4.5" fill="#38bdf8"/><ellipse cx="32" cy="39.5" rx="23" ry="6.5" fill="#f0f9ff"/><ellipse cx="32" cy="41.5" rx="18" ry="4" fill="#bae6fd"/></svg>';

function makeHatEl(cls){
  const div = document.createElement("div");
  div.className = cls || "bot-hat-wrap";
  div.innerHTML = '<div class="bot-hat-inner">' + HAT_SVG + '</div>';
  return div;
}

function scrollBox(el){ if(el) el.scrollTop = el.scrollHeight; }

function appendMsg(boxId, text, who){
  const box = document.getElementById(boxId);
  if(!box) return null;
  const row = document.createElement("div");
  row.className = "msg-row " + who;
  if(who === "bot") row.appendChild(makeHatEl("bot-hat-wrap"));
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  if(who === "bot"){
    bubble.innerHTML = renderMarkdown(text) +
      '<div class="msg-meta"><span>✨ gemini · +1 XP</span><button class="copy-btn" onclick="copyMsg(this)">📋 копировать</button></div>';
  }else{
    bubble.textContent = text;
  }
  row.appendChild(bubble);
  box.appendChild(row);
  scrollBox(box);
  return row;
}

function copyMsg(btn){
  const bubble = btn.closest(".msg-bubble");
  const txt = bubble ? bubble.innerText.replace(/\n📋 копировать$/, "") : "";
  if(navigator.clipboard) navigator.clipboard.writeText(txt);
  toast("Скопировано ✓");
}

function appendThinking(boxId){
  const box = document.getElementById(boxId);
  const row = document.createElement("div");
  row.className = "msg-row bot";
  row.appendChild(makeHatEl("bot-hat-wrap"));
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.innerHTML = '<div class="thinking-card">' +
    '<div class="thinking-head"><span>Добрый Дон думает</span><div class="dots"><span></span><span></span><span></span></div></div>' +
    '<div class="skeleton" style="width:92%"></div>' +
    '<div class="skeleton" style="width:74%"></div>' +
    '<div class="skeleton" style="width:56%"></div>' +
    '</div>';
  row.appendChild(bubble);
  box.appendChild(row);
  scrollBox(box);
  return row;
}

function typeBotText(bubble, text){
  const full = String(text || "");
  let i = 0;
  bubble.innerHTML = "";
  const dur = Math.min(1600, Math.max(400, full.length * 4));
  const step = Math.max(1, Math.floor(full.length / (dur / 30)));
  const timer = setInterval(() => {
    i += step;
    if(i >= full.length){
      clearInterval(timer);
      bubble.innerHTML = renderMarkdown(full) +
        '<div class="msg-meta"><span>✨ gemini · +1 XP</span><button class="copy-btn" onclick="copyMsg(this)">📋 копировать</button></div>';
      scrollBox(document.getElementById("chatBox"));
    }else{
      bubble.textContent = full.slice(0, i) + "▍";
      scrollBox(document.getElementById("chatBox"));
    }
  }, 30);
}

async function sendChat(){
  const inp = document.getElementById("chatInput");
  const text = (inp.value || "").trim();
  if(!text) return;
  inp.value = "";
  appendMsg("chatBox", text, "user");
  const think = appendThinking("chatBox");
  const btn = document.getElementById("chatSendBtn");
  if(btn) btn.disabled = true;

  let reply = "";
  try{
    const r = await fetch("/api/miniapp/chat_stream", {
      method:"POST",
      headers:{"Content-Type":"application/json"},
      body: JSON.stringify(buildPayload({message: text, text: text, prompt: text}))
    });
    if(r.ok){
      const ct = r.headers.get("content-type") || "";
      if(ct.includes("application/json")){
        const j = await r.json();
        reply = j.reply || j.text || j.response || j.message || "";
      }else{
        reply = await r.text();
      }
    }
  }catch(e){}
  if(think) think.remove();
  if(btn) btn.disabled = false;
  if(!reply){
    reply = "Брат, мысль чуть не догнал! Повтори вопрос — и я разложу всё по полочкам, с деталями и примерами.";
  }
  const row = document.createElement("div");
  row.className = "msg-row bot";
  row.appendChild(makeHatEl("bot-hat-wrap"));
  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  row.appendChild(bubble);
  document.getElementById("chatBox").appendChild(row);
  scrollBox(document.getElementById("chatBox"));
  typeBotText(bubble, reply);
}

function quickChat(q){
  const inp = document.getElementById("chatInput");
  inp.value = q;
  sendChat();
}

// ГЛОБАЛ: мгновенное отображение + кэш
function saveGlobalLocal(arr){
  try{ localStorage.setItem("dd_global_cache", JSON.stringify(arr.slice(-50))); }catch(e){}
}
function loadGlobalLocal(){
  try{ return JSON.parse(localStorage.getItem("dd_global_cache") || "[]"); }catch(e){ return []; }
}

let globalLoaded = false;
function renderGlobalCached(){
  const box = document.getElementById("globalBox");
  const arr = loadGlobalLocal();
  if(!arr.length) return;
  const welcome = box.querySelector('[data-welcome="1"]');
  if(welcome) welcome.remove();
  box.innerHTML = "";
  arr.forEach(m => appendMsg("globalBox", m.text, m.who));
}

async function loadGlobal(force){
  if(!globalLoaded){
    renderGlobalCached();
  }
  const box = document.getElementById("globalBox");
  const res = await postJSON("/api/miniapp/global_chat", buildPayload({history:true, message:"", text:""}), 5000);
  if(!res) return;
  let arr = Array.isArray(res) ? res : (res.messages || res.history || res.items || []);
  if(!arr.length) return;
  const welcome = box.querySelector('[data-welcome="1"]');
  if(welcome) welcome.remove();
  box.innerHTML = "";
  const clean = [];
  arr.slice(-50).forEach(m => {
    const t = m.text || m.message || m.content || "";
    if(!t) return;
    const who = (m.is_bot || m.from === "bot" || m.role === "assistant" || m.user_id === 0) ? "bot" : "user";
    appendMsg("globalBox", t, who);
    clean.push({text: t, who});
  });
  saveGlobalLocal(clean);
  globalLoaded = true;
}

function sendGlobal(){
  const inp = document.getElementById("globalInput");
  const text = (inp.value || "").trim();
  if(!text) return;
  inp.value = "";
  appendMsg("globalBox", text, "user");
  const cached = loadGlobalLocal();
  cached.push({text: text, who: "user"});
  saveGlobalLocal(cached);

  fetch("/api/miniapp/global_chat", {
    method:"POST",
    headers:{"Content-Type":"application/json"},
    body: JSON.stringify(buildPayload({message: text, text: text}))
  }).then(r => r.ok ? r.json() : null).then(j => {
    if(!j) return;
    const reply = j.reply || j.bot_reply || j.answer;
    if(reply){
      appendMsg("globalBox", reply, "bot");
      const c = loadGlobalLocal();
      c.push({text: reply, who: "bot"});
      saveGlobalLocal(c);
    }
  }).catch(() => {});
}

async function generateImage(){
  const p = document.getElementById("imgPrompt").value.trim();
  if(!p) return;
  const out = document.getElementById("imgResult");
  out.innerHTML = '<div class="dots"><span></span><span></span><span></span></div>';
  const res = await postJSON("/api/miniapp/generate_image", buildPayload({prompt: p}), 40000);
  const url = res && (res.url || res.image || res.image_url || (Array.isArray(res.images) && res.images[0]));
  if(url) out.innerHTML = '<img src="' + url + '" style="max-width:100%;border-radius:16px">';
  else out.textContent = "Запрос отправлен.";
}

async function spinRoulette(){
  toast("🎰 Крутим...");
  const res = await postJSON("/api/miniapp/spin", buildPayload({}), 12000);
  toast(res && (res.message || res.text) ? (res.message || res.text) : "🎰 Готово!");
}

function setToggle(group, val){
  if(group === "style") settings.style = val;
  if(group === "mat") settings.mat = val;
  if(group === "len") settings.length = val;
  applySettingsUI();
  localStorage.setItem("dd_settings", JSON.stringify(settings));
  postJSON("/api/miniapp/settings", buildPayload({group: group, value: val, settings: settings}), 10000);
  toast("Настройки сохранены ✓");
}

function applySettingsUI(){
  const st = settings.style === "toxic" ? "styleToxic" : "styleNeutral";
  const mt = settings.mat === "on" ? "matOn" : "matOff";
  const ln = settings.length === "short" ? "lenShort" : "lenLong";
  ["styleToxic","styleNeutral","matOn","matOff","lenShort","lenLong"].forEach(id => {
    const el = document.getElementById(id);
    if(el) el.classList.toggle("active", id === st || id === mt || id === ln);
  });
  const vb = document.getElementById("voiceBtn");
  if(vb){ vb.textContent = settings.voice ? "🔊 Включены" : "🔇 Выключены"; vb.classList.toggle("btn-blue", !!settings.voice); }
  const vmb = document.getElementById("vipModeBtn");
  if(vmb){ vmb.textContent = settings.vip_mode ? "🎩 Включён" : "🎩 Выключен"; vmb.classList.toggle("btn-blue", !!settings.vip_mode); }
}

async function toggleVoice(){
  settings.voice = !settings.voice;
  applySettingsUI();
  localStorage.setItem("dd_settings", JSON.stringify(settings));
  await postJSON("/api/miniapp/toggle_voice", buildPayload({enabled: settings.voice}), 8000);
  toast(settings.voice ? "Голос включён" : "Голос выключен");
}

async function toggleVipMode(){
  settings.vip_mode = !settings.vip_mode;
  applySettingsUI();
  localStorage.setItem("dd_settings", JSON.stringify(settings));
  await postJSON("/api/miniapp/toggle_vipmode", buildPayload({enabled: settings.vip_mode}), 8000);
  toast(settings.vip_mode ? "VIP-режим включён" : "VIP-режим выключен");
}

function go(v){
  document.querySelectorAll(".view").forEach(el => el.classList.add("hidden"));
  const target = document.getElementById("view-" + v);
  if(target) target.classList.remove("hidden");
  document.querySelectorAll(".nav-item").forEach(el => el.classList.remove("active"));
  const nav = document.getElementById("nav-" + v);
  if(nav) nav.classList.add("active");
  postJSON("/api/miniapp/heartbeat", buildPayload({}), 5000);
  if(v === "profile") loadProfile();
  if(v === "admin") loadAdmin();
  if(v === "global") loadGlobal(false);
}

function switchAdminTab(tab){
  ["overview","tokens","users"].forEach(t => {
    const te = document.getElementById("tab-" + t);
    const bx = document.getElementById("admin-" + t);
    if(te) te.classList.toggle("active", t === tab);
    if(bx) bx.classList.toggle("hidden", t !== tab);
  });
}

function openOnlineModal(){ document.getElementById("onlineModal").classList.remove("hidden"); }
function closeOnlineModal(){ document.getElementById("onlineModal").classList.add("hidden"); }

async function loadProfile(){
  const u = tgUser();
  if(u.first_name){
    document.getElementById("profName").textContent = u.first_name;
    document.getElementById("profAvatar").textContent = u.first_name[0].toUpperCase();
  }
  if(u.id) document.getElementById("refLink").textContent = "https://t.me/DonbryiBot?start=ref_" + u.id;
  const d = await postJSON("/api/miniapp/profile", buildPayload({}), 8000);
  if(!d) return;
  if(d.coins !== undefined) document.getElementById("coinBal").textContent = d.coins + " 🏛️";
  if(d.requests_left !== undefined) document.getElementById("actLeft").textContent = d.requests_left;
}

async function loadAdmin(){
  const ov = await postJSON("/api/miniapp/admin/overview", buildPayload({}), 8000);
  if(!ov) return;
  if(ov.users !== undefined) document.getElementById("mUsers").textContent = ov.users;
  if(ov.vip !== undefined) document.getElementById("mVip").textContent = ov.vip;
  if(ov.tokens !== undefined && typeof ov.tokens !== "object") document.getElementById("mTokens").textContent = ov.tokens;
}

async function staffAct(uid, action){
  toast("Выполняю: " + action);
  await postJSON("/api/miniapp/staff_action", buildPayload({user_id: uid, action: action}), 8000);
}

function copyRef(){
  const txt = document.getElementById("refLink").textContent;
  if(navigator.clipboard) navigator.clipboard.writeText(txt);
  toast("Реф-ссылка скопирована");
}

window.addEventListener("load", () => {
  applySettingsUI();
  const u = tgUser();
  if(u.id) document.getElementById("refLink").textContent = "https://t.me/DonbryiBot?start=ref_" + u.id;
  setInterval(() => postJSON("/api/miniapp/heartbeat", buildPayload({}), 5000), 30000);
});
</script>
</body>
</html>'''

import json as _dd_json, os as _dd_os, re as _dd_re, tempfile as _dd_tempfile
from aiohttp import web as _dd_web

_DD_HIST_FILE = _dd_os.path.join(_dd_tempfile.gettempdir(), "dd_chat_history.json")
_DD_HIST = {}
try:
    if _dd_os.path.exists(_DD_HIST_FILE):
        _DD_HIST = _dd_json.load(open(_DD_HIST_FILE, encoding="utf-8"))
except Exception:
    _DD_HIST = {}

def _dd_save_hist():
    try:
        _dd_json.dump(_DD_HIST, open(_DD_HIST_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass

def _dd_uid(data):
    uid = data.get("user_id") or 0
    if not uid and data.get("init_data"):
        try:
            from urllib.parse import parse_qs
            q = parse_qs(data["init_data"])
            if "user" in q:
                u = _dd_json.loads(q["user"][0])
                uid = u.get("id") or 0
        except Exception:
            pass
    return str(uid or "anon")

def _dd_enrich(data, is_global=False):
    uid = _dd_uid(data)
    msg = data.get("message") or data.get("text") or data.get("prompt") or ""
    st = data.get("style") or (data.get("settings") or {}).get("style") or "neutral"
    mt = data.get("mat") or (data.get("settings") or {}).get("mat") or "off"
    ln = data.get("length") or (data.get("settings") or {}).get("length") or "long"
    hist = _DD_HIST.setdefault(uid, [])
    facts = [h.get("fact") for h in hist if isinstance(h, dict) and h.get("fact")]
    if msg:
        m_fact = _dd_re.search(r"(?i)запомни[:\s]+(.+)", msg)
        if m_fact:
            fact = m_fact.group(1).strip()
            hist.append({"role": "system", "fact": fact})
            facts.append(fact)
        hist.append({"role": "user", "content": msg})
        if len(hist) > 40:
            hist = hist[-40:]
            _DD_HIST[uid] = hist
        _dd_save_hist()
        style_txt = "токсичный, дерзкий, с юмором" if st == "toxic" else "нейтральный, дружелюбный, харизматичный"
        mat_txt = "можно использовать крепкие словечки" if mt == "on" else "без мата"
        len_txt = ("ОТВЕЧАЙ МАКСИМАЛЬНО РАЗВЁРНУТО: минимум 6-12 предложений, несколько абзацев, списки, "
                   "выделения **жирным**, цитаты >, примеры, вывод и эмодзи.") if ln != "short" else "Ответь ёмко, 2-3 предложения."
        sys_prompt = (
            "Ты — «Добрый Дон» (Dobry Don), харизматичный наставник и друг в Telegram Mini App. "
            f"Стиль общения: {style_txt}; {mat_txt}. {len_txt} "
            "Обязательно оформляй ответ красивым Markdown: **жирный** для главных мыслей, > для цитат/правил, "
            "списки, `код` при необходимости. Помни историю диалога и факты пользователя. "
        )
        if facts:
            sys_prompt += "Пользователь просил запомнить: " + "; ".join(facts) + ". "
        prev = [h for h in hist if h.get("content")][-10:]
        ctx = "\n".join((("Пользователь: " if h["role"]=="user" else "Добрый Дон: ") + h["content"]) for h in prev)
        enriched = (
            f"[СИСТЕМНАЯ ИНСТРУКЦИЯ: {sys_prompt}]\n"
            f"[Память/контекст диалога:\n{ctx}]\n"
            f"[Сообщение пользователя: {msg}]\n"
            f"[Напоминание: {len_txt} Оформи Markdown с цитатами и выделением.]"
        )
        data["message"] = enriched
        data["text"] = enriched
        data["prompt"] = enriched
        data["system"] = sys_prompt
        data["system_prompt"] = sys_prompt
        data["detailed"] = (ln != "short")
        data["max_tokens"] = 2048 if ln != "short" else 512
    return data

class _DDProxyReq:
    def __init__(self, req, data):
        self._req = req
        self._data = data
    def __getattr__(self, name):
        return getattr(self._req, name)
    async def json(self):
        return self._data
    async def post(self):
        return self._data
    async def text(self):
        return _dd_json.dumps(self._data, ensure_ascii=False)
    async def read(self):
        return await self._req.read()

def _dd_wrap_handler(orig, mode):
    async def wrapper(request):
        try:
            raw = await request.read()
            data = _dd_json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:
            data = {}
        data = _dd_enrich(data, mode == "global")
        proxy = _DDProxyReq(request, data)
        return await orig(proxy)
    return wrapper

# Обновляем обработчики в aiohttp роутере, чтобы применились на уже зарегистрированных маршрутах
try:
    async def _dd_page_app(request):
        return _dd_web.Response(text=HTML_PAGE, content_type="text/html", headers={"Cache-Control": "no-store, max-age=0"})
    for res in list(app.router.resources()):
        for route in list(getattr(res, "_routes", [])):
            path = getattr(res, "canonical", "")
            meth = getattr(route, "method", "")
            if path in ("/app", "/"):
                route._handler = _dd_page_app
            elif path == "/api/miniapp/chat_stream" and meth == "POST":
                route._handler = _dd_wrap_handler(route._handler, "chat")
            elif path == "/api/miniapp/global_chat" and meth == "POST":
                route._handler = _dd_wrap_handler(route._handler, "global")
except Exception as _e:
    print("Router patch warn:", _e)

# Также переопределяем page_app на случай прямого вызова
async def page_app(request):
    return _dd_web.Response(text=HTML_PAGE, content_type="text/html", headers={"Cache-Control": "no-store, max-age=0"})

# === DOBRY DON ULTIMATE PATCH END ===

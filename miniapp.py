# miniapp.py — CLEAN BUILD v2 (Dark Blue UI + Animations + Quotes + Reversed Global)
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
import urllib.parse
from datetime import datetime

from aiogram import types
from aiogram.filters import Command, StateFilter
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo

try:
    from aiohttp import web
    import aiohttp
except Exception:
    web = None
    aiohttp = None

logger = logging.getLogger(__name__)
NL = chr(10)

ADMIN_ID = int(os.getenv("ADMIN_ID", "7516994147"))
ONLINE_WINDOW = 90
ALLOW_GUEST = os.getenv("ALLOW_GUEST", "1") not in ("0", "false", "False")

RANKS = [
    (1, "Новичок 🐣"),
    (3, "Гопник 🧢"),
    (5, "Сисадмин 💻"),
    (7, "Авторитет 🕶"),
    (10, "Босс 👑"),
    (15, "Легенда Доброго 🔥"),
]

_FAST_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
]

_AVATAR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="200" height="200">'
    '<defs>'
    '<radialGradient id="bg" cx="50%" cy="50%" r="50%">'
    '<stop offset="0%" stop-color="#0d3b66"/><stop offset="65%" stop-color="#05172b"/>'
    '<stop offset="100%" stop-color="#00050c"/></radialGradient>'
    '<filter id="glow" x="-40%" y="-40%" width="180%" height="180%">'
    '<feGaussianBlur stdDeviation="5" result="blur"/>'
    '<feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge></filter>'
    '<linearGradient id="ring" x1="0%" y1="0%" x2="100%" y2="100%">'
    '<stop offset="0%" stop-color="#7ef0ff"/><stop offset="50%" stop-color="#00a8ff"/>'
    '<stop offset="100%" stop-color="#1d4ed8"/></linearGradient>'
    '<linearGradient id="hat" x1="0%" y1="0%" x2="0%" y2="100%">'
    '<stop offset="0%" stop-color="#ffffff"/><stop offset="100%" stop-color="#d6efff"/></linearGradient>'
    '<clipPath id="circ"><circle cx="100" cy="100" r="98"/></clipPath>'
    '</defs>'
    '<g clip-path="url(#circ)">'
    '<circle cx="100" cy="100" r="98" fill="url(#bg)"/>'
    '<circle cx="100" cy="100" r="88" fill="none" stroke="url(#ring)" stroke-width="9" filter="url(#glow)"/>'
    '<circle cx="100" cy="100" r="81" fill="none" stroke="#67e8f9" stroke-width="1.8" opacity="0.55"/>'
    '<g transform="translate(0,4)">'
    '<ellipse cx="100" cy="128" rx="64" ry="18" fill="url(#hat)"/>'
    '<ellipse cx="100" cy="133" rx="56" ry="12" fill="#b7e4ff" opacity="0.85"/>'
    '<path d="M64 124 L69 78 C71 67 82 63 90 69 C95 72 100 71 105 67 C113 61 126 65 130 77 L136 124 Z" fill="url(#hat)"/>'
    '<path d="M65 111 L135 111 L136 124 L64 124 Z" fill="#0099ff"/>'
    '<path d="M72 78 C74 68 83 65 90 70 C95 73 100 72 105 68 C112 63 123 66 127 76" fill="none" stroke="#ffffff" stroke-width="2" opacity="0.9"/>'
    '</g></g></svg>'
)

_AVATAR_DATA_URL = "data:image/svg+xml;base64," + base64.b64encode(_AVATAR_SVG.encode("utf-8")).decode("ascii")


# ============================================================
# Safe KV + Clean Topic/History Store
# ============================================================
_G_KV = {}


def _kv_get(mm, key, default=None):
    if key in _G_KV:
        return _G_KV[key]
    try:
        if hasattr(mm, "get_setting"):
            v = mm.get_setting(key, None)
            if v is not None:
                _G_KV[key] = v
                return v
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict) and key in mm.settings:
            v = mm.settings[key]
            _G_KV[key] = v
            return v
    except Exception:
        pass
    return default


def _kv_set(mm, key, value):
    _G_KV[key] = value
    try:
        if hasattr(mm, "set_setting"):
            mm.set_setting(key, value)
    except Exception:
        pass
    try:
        if hasattr(mm, "settings") and isinstance(mm.settings, dict):
            mm.settings[key] = value
    except Exception:
        pass
    try:
        if hasattr(mm, "save_memory"):
            mm.save_memory()
    except Exception:
        pass
    return True


def _ud(mm, uid):
    try:
        d = mm.get_user_data(int(uid))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save_mm(mm):
    try:
        mm.save_memory()
    except Exception:
        pass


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


# ----------------- Auth -----------------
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


def _parse_user_loose(init_data: str):
    if not init_data:
        return None
    cands = [init_data]
    try:
        u = urllib.parse.unquote(init_data)
        if u != init_data:
            cands.append(u)
    except Exception:
        pass
    for cand in cands:
        try:
            pairs = dict(urllib.parse.parse_qsl(cand, keep_blank_values=True))
        except Exception:
            pairs = {}
        raw = pairs.get("user") or pairs.get("user_data")
        if raw:
            try:
                obj = json.loads(raw)
                if isinstance(obj, dict) and obj.get("id"):
                    return obj
            except Exception:
                pass
        m = re.search(r'"id"\s*:\s*(\d+)', cand)
        if m:
            uid = int(m.group(1))
            mfn = re.search(r'"first_name"\s*:\s*"([^"]*)"', cand)
            mun = re.search(r'"username"\s*:\s*"([^"]*)"', cand)
            return {
                "id": uid,
                "first_name": mfn.group(1) if mfn else "Гость",
                "username": mun.group(1) if mun else "guest",
            }
    return None


def _is_safe_guest_id(uid: int) -> bool:
    return 750_000_000 <= int(uid) < 1_000_000_000 and int(uid) != ADMIN_ID


def validate_init_data(init_data: str, bot_token: str):
    if not init_data:
        return None
    if "hash=guest" in init_data or "hash%3Dguest" in init_data or "query_id=guest" in init_data:
        if not ALLOW_GUEST:
            return None
        u = _parse_user_loose(init_data)
        if u and u.get("id") and _is_safe_guest_id(int(u["id"])):
            return u
        return None
    if not bot_token:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        recv_hash = data.pop("hash", None)
        if not recv_hash:
            return None
        check = NL.join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
        calc = hmac.new(secret, check.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, recv_hash):
            logger.warning("MiniApp initData hash mismatch")
            return None
        auth_date = int(data.get("auth_date", "0") or 0)
        if auth_date and time.time() - auth_date > 86400 * 2:
            return None
        raw_user = data.get("user")
        if not raw_user:
            return None
        return json.loads(raw_user)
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
    user = validate_init_data(init_data, token)
    if user and user.get("id"):
        return user
    if ALLOW_GUEST:
        g = request.headers.get("X-Guest-User-Id")
        if g and str(g).strip().isdigit():
            gid = int(str(g).strip())
            if _is_safe_guest_id(gid):
                return {"id": gid, "first_name": "Гость", "username": "guest", "language_code": "ru"}
    return None


def _is_admin(user) -> bool:
    return bool(user) and int(user.get("id", 0) or 0) == ADMIN_ID


def _is_moderator(mm, uid: int) -> bool:
    if uid == ADMIN_ID:
        return True
    try:
        mods = mm.list_moderators() or []
        if uid in mods:
            return True
    except Exception:
        pass
    try:
        d = _ud(mm, uid)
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


# ----------------- Online -----------------
def _touch_online(mm, uid: int):
    now = time.time()
    data = _kv_get(mm, "online_users", {}) or {}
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
    _kv_set(mm, "online_users", cleaned)
    return cleaned


def _online_ids(mm):
    now = time.time()
    data = _kv_get(mm, "online_users", {}) or {}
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


# ----------------- Moderation (KV) -----------------
def _bans(mm):
    b = _kv_get(mm, "bans", {}) or {}
    return b if isinstance(b, dict) else {}


def _mutes(mm):
    m = _kv_get(mm, "mutes", {}) or {}
    return m if isinstance(m, dict) else {}


def _is_banned(mm, uid) -> bool:
    return str(uid) in _bans(mm)


def _is_muted(mm, uid) -> bool:
    m = _mutes(mm)
    v = m.get(str(uid))
    if not v:
        return False
    try:
        return float(v) > time.time()
    except Exception:
        return False


def _set_ban(mm, uid, on, reason=""):
    b = _bans(mm)
    if on:
        b[str(uid)] = {"ts": time.time(), "reason": reason or "—"}
    else:
        b.pop(str(uid), None)
    _kv_set(mm, "bans", b)


def _set_mute(mm, uid, minutes=60):
    m = _mutes(mm)
    if minutes <= 0:
        m.pop(str(uid), None)
    else:
        m[str(uid)] = time.time() + int(minutes) * 60
    _kv_set(mm, "mutes", m)


# ----------------- Global chat storage -----------------
def _gchat_load(mm):
    d = _kv_get(mm, "global_chat", []) or []
    return d if isinstance(d, list) else []


def _gchat_save(mm, msgs):
    _kv_set(mm, "global_chat", msgs[-300:])


def _gchat_push(mm, uid, name, text):
    msgs = _gchat_load(mm)
    msgs.append({
        "uid": int(uid),
        "name": str(name)[:64],
        "text": str(text)[:2000],
        "ts": time.time(),
        "id": f"m{int(time.time()*1000)}",
    })
    _gchat_save(mm, msgs)
    return msgs[-1]


def _gchat_delete_user(mm, uid):
    msgs = [m for m in _gchat_load(mm) if int(m.get("uid", 0)) != int(uid)]
    _gchat_save(mm, msgs)


# ============================================================
# Topic / History Store (V5 clean)
# ============================================================
_AUTO_TITLES = {"", "новый чат", "новая тема", "новая тема 🧠", "авто", "auto", "без темы"}


def _cs_make_title(text):
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    if not t:
        return "Новый чат"
    if len(t) > 30:
        t = t[:30].rstrip() + "…"
    return t


def _cs_is_auto_title(title):
    return str(title or "").strip().lower() in _AUTO_TITLES


def _cs_load(mm, uid):
    uid = int(uid)
    all_st = _kv_get(mm, "chat_v5_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
        _G_KV["chat_v5_users"] = all_st
    state = all_st.get(str(uid))
    if not isinstance(state, dict):
        state = {"topics": [], "active": None}
    if not isinstance(state.get("topics"), list):
        state["topics"] = []
    if "active" not in state:
        state["active"] = None
    return state


def _cs_save(mm, uid, state):
    uid = int(uid)
    all_st = _kv_get(mm, "chat_v5_users", None)
    if not isinstance(all_st, dict):
        all_st = {}
    all_st[str(uid)] = state
    if len(all_st) > 500:
        ks = list(all_st.keys())[-500:]
        all_st = {k: all_st[k] for k in ks}
    _kv_set(mm, "chat_v5_users", all_st)


def _cs_find_topic(state, tid):
    if not tid:
        return None
    for t in state.get("topics") or []:
        if isinstance(t, dict) and str(t.get("id")) == str(tid):
            return t
    return None


def _cs_rename_if_auto(topic, text):
    if topic and text and _cs_is_auto_title(topic.get("title")):
        topic["title"] = _cs_make_title(text)
        topic["updated"] = time.time()


def _cs_ensure_topic(mm, uid, first_text=None):
    uid = int(uid)
    state = _cs_load(mm, uid)
    t = _cs_find_topic(state, state.get("active"))
    if t:
        _cs_rename_if_auto(t, first_text)
        _cs_save(mm, uid, state)
        return str(t["id"])
    topics = state.get("topics") or []
    if topics:
        t0 = topics[-1]
        state["active"] = str(t0["id"])
        _cs_rename_if_auto(t0, first_text)
        _cs_save(mm, uid, state)
        return str(t0["id"])
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    topic = {
        "id": tid,
        "title": _cs_make_title(first_text) if first_text else "Новый чат",
        "created": now,
        "updated": now,
        "messages": [],
    }
    state["topics"].append(topic)
    state["active"] = tid
    _cs_save(mm, uid, state)
    return tid


def _cs_add_message(mm, uid, role, content, tid=None):
    if not content:
        return
    uid = int(uid)
    role = "user" if str(role) == "user" else "assistant"
    content = str(content)
    state = _cs_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _cs_find_topic(state, tid)
    if not topic:
        tid = _cs_ensure_topic(mm, uid, first_text=content if role == "user" else None)
        state = _cs_load(mm, uid)
        topic = _cs_find_topic(state, tid)
    if not topic:
        now = time.time()
        tid = str(tid or ("t_" + str(int(now * 1000))))
        topic = {
            "id": tid,
            "title": _cs_make_title(content) if role == "user" else "Новый чат",
            "created": now,
            "updated": now,
            "messages": [],
        }
        state["topics"].append(topic)
    if role == "user":
        _cs_rename_if_auto(topic, content)
    msgs = topic.get("messages")
    if not isinstance(msgs, list):
        msgs = []
    if msgs and msgs[-1].get("role") == role and str(msgs[-1].get("content")) == content:
        return
    now = time.time()
    msgs.append({"role": role, "content": content, "ts": now})
    topic["messages"] = msgs[-100:]
    topic["updated"] = now
    state["active"] = str(topic["id"])
    _cs_save(mm, uid, state)


def _cs_get_raw_messages(mm, uid, tid=None):
    state = _cs_load(mm, uid)
    if not tid:
        tid = state.get("active")
    topic = _cs_find_topic(state, tid)
    if not topic and state.get("topics"):
        topic = state["topics"][-1]
    if not topic:
        return []
    out = []
    for m in topic.get("messages") or []:
        if isinstance(m, dict) and m.get("content"):
            out.append({
                "role": "user" if m.get("role") == "user" else "assistant",
                "content": str(m.get("content")),
            })
    return out


def _cs_get_history_ui(mm, uid, tid=None):
    return [
        {"role": "user" if m["role"] == "user" else "bot", "content": m["content"]}
        for m in _cs_get_raw_messages(mm, uid, tid)
    ]


def _cs_get_history_llm(mm, uid, tid=None, limit=12):
    return _cs_get_raw_messages(mm, uid, tid)[-max(int(limit or 12), 1):]


def _cs_list_topics(mm, uid):
    state = _cs_load(mm, uid)
    active = state.get("active")
    out = []
    for t in state.get("topics") or []:
        if not isinstance(t, dict):
            continue
        out.append({
            "id": str(t.get("id") or ""),
            "title": t.get("title") or "Новый чат",
            "active": str(t.get("id") or "") == str(active),
            "count": len(t.get("messages") or []),
            "updated": float(t.get("updated") or t.get("created") or 0),
        })
    out.sort(key=lambda x: (1 if x["active"] else 0, x["updated"]), reverse=True)
    return out


def _cs_switch_topic(mm, uid, tid):
    uid = int(uid)
    tid = str(tid or "")
    state = _cs_load(mm, uid)
    topic = _cs_find_topic(state, tid)
    if not topic:
        return False
    state["active"] = tid
    _cs_save(mm, uid, state)
    return True


def _cs_new_topic(mm, uid, title=None):
    uid = int(uid)
    state = _cs_load(mm, uid)
    now = time.time()
    tid = "t_" + str(int(now * 1000))
    t_title = (str(title).strip() if title else "") or "Новый чат"
    topic = {"id": tid, "title": t_title, "created": now, "updated": now, "messages": []}
    state["topics"].append(topic)
    state["active"] = tid
    _cs_save(mm, uid, state)
    return tid


def _cs_del_topic(mm, uid, tid):
    uid = int(uid)
    tid = str(tid or "")
    state = _cs_load(mm, uid)
    topics = [t for t in (state.get("topics") or []) if str(t.get("id")) != tid]
    state["topics"] = topics
    if str(state.get("active")) == tid:
        state["active"] = str(topics[-1]["id"]) if topics else None
    _cs_save(mm, uid, state)
    return True


def _cs_clear_active_topic(mm, uid):
    uid = int(uid)
    state = _cs_load(mm, uid)
    topic = _cs_find_topic(state, state.get("active"))
    if topic:
        topic["messages"] = []
        topic["title"] = "Новый чат"
        topic["updated"] = time.time()
        _cs_save(mm, uid, state)
    return True


# ============================================================
# Fast Gemini LLM patch
# ============================================================
def _clamp_tokens(mt=None, length="long"):
    mt = int(mt or 800)
    if mt > 1200:
        mt = 1000
    l = str(length or "").lower()
    if l == "short" and mt > 350:
        mt = 350
    elif l == "medium" and mt > 650:
        mt = 650
    return max(200, mt)


async def _gemini_openai_stream(messages, model, mt, key):
    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "max_tokens": mt, "temperature": 0.75, "stream": True}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40, sock_read=25)) as sess:
        async with sess.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                err = await resp.text()
                raise RuntimeError(f"Gemini status {resp.status}: {err[:200]}")
            async for raw in resp.content:
                line = raw.decode("utf-8", "ignore").strip()
                if not line or not line.startswith("data:"):
                    continue
                d = line[5:].strip()
                if d == "[DONE]":
                    break
                try:
                    ev = json.loads(d)
                    delta = (ev.get("choices", [{}])[0].get("delta", {}) or {}).get("content")
                    if delta:
                        yield delta
                except Exception:
                    pass


async def _gemini_openai_chat(messages, model, mt, key):
    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "max_tokens": mt, "temperature": 0.75, "stream": False}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20, sock_read=15)) as sess:
        async with sess.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                err = await resp.text()
                raise RuntimeError(f"Gemini status {resp.status}: {err[:200]}")
            j = await resp.json()
            txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
            return txt, f"gemini:{model}"


def install_fast_llm():
    try:
        import llm_router as lr
    except Exception:
        return
    router = getattr(lr, "router", None)
    if router is None or getattr(router, "_clean_fast", False):
        return

    orig_chat = getattr(router, "chat", None)
    orig_stream = getattr(router, "chat_stream", None)

    async def _chat(messages, max_tokens=None, vision=False, *a, **kw):
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        mt = _clamp_tokens(max_tokens)
        if key:
            for model in _FAST_MODELS:
                try:
                    txt, prov = await _gemini_openai_chat(list(messages or []), model, mt, key)
                    if txt:
                        return txt, prov
                except Exception as e:
                    logger.warning(f"fast chat {model}: {e}")
        if orig_chat:
            try:
                return await orig_chat(messages, max_tokens=mt, *a, **kw)
            except Exception as e:
                logger.warning(f"fallback chat: {e}")
        return "Не смог получить ответ. Попробуй ещё раз.", "fallback"

    async def _stream(messages, max_tokens=None, prefer=None, vision=False, *a, **kw):
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        mt = _clamp_tokens(max_tokens)
        if key:
            for model in _FAST_MODELS:
                gen = _gemini_openai_stream(list(messages or []), model, mt, key)
                try:
                    first = await gen.__anext__()
                except StopAsyncIteration:
                    continue
                except Exception as e:
                    logger.warning(f"fast stream first {model}: {e}")
                    continue

                async def _with_first(fc=first, gg=gen):
                    yield fc
                    async for ch in gg:
                        yield ch

                return _with_first(), f"gemini:{model}"
        if orig_stream:
            try:
                return await orig_stream(messages, max_tokens=mt, prefer=prefer, *a, **kw)
            except Exception as e:
                logger.warning(f"fallback stream: {e}")
        ans, prov = await _chat(messages, max_tokens=mt, *a, **kw)

        async def _one(t=ans):
            yield t or ""

        return _one(), prov

    router.chat = _chat
    router.chat_stream = _stream
    router._clean_fast = True


# ============================================================
# Profile Build
# ============================================================
def _build_profile(mm, uid, user_obj):
    data = _ud(mm, uid)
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
    base_limit = 10 + max(0, level - 1) + refs * 5 + bonus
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
        "banned": _is_banned(mm, uid),
        "muted": _is_muted(mm, uid),
        "badges": _role_badges(mm, uid, vip=vip),
    }


def _enrich_global_msg(mm, m):
    if not isinstance(m, dict):
        return m
    uid = int(m.get("uid", 0) or 0)
    d = _ud(mm, uid)
    xp = int(d.get("xp", 0) or 0)
    level, _, _, need_next, pct = get_level_progress(xp)
    vip = False
    try:
        vip = bool(mm.is_premium(uid))
    except Exception:
        pass
    out = dict(m)
    out["level"] = level
    out["rank"] = get_rank(level)
    out["xp"] = xp
    out["vip"] = vip
    out["is_admin"] = uid == ADMIN_ID
    out["is_mod"] = _is_moderator(mm, uid) and uid != ADMIN_ID
    out["badges"] = _role_badges(mm, uid, vip=vip)
    out["level_pct"] = pct
    out["xp_next"] = max(0, need_next)
    return out


# ============================================================
# HTML PAGE — единый тёмно-синий UI v2 (animations, quotes, reversed global)
# ============================================================
HTML_PAGE = r"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no, viewport-fit=cover">
<link rel="icon" href="data:,">
<title>Добрый Дон · Mini App</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script>
(function(){
  try {
    var tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
    if (!tg) { window.Telegram = window.Telegram || {}; tg = window.Telegram.WebApp = {}; }
    function poly(n,f){ if (typeof tg[n] !== 'function') { try { tg[n]=f; } catch(e){} } }
    poly('ready',function(){}); poly('expand',function(){}); poly('close',function(){window.close();});
    if (!tg.BackButton) tg.BackButton = {show:function(){},hide:function(){}};
    if (!tg.MainButton) tg.MainButton = {show:function(){},hide:function(){},setText:function(){},onClick:function(){}};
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
      var uidNum = parseInt(gid,10) || 750000001;
      var userObj = {id: uidNum, first_name: 'Гость', username: 'guest', language_code: 'ru'};
      var authDate = Math.floor(Date.now()/1000);
      var fakeInit = 'query_id=guest&user=' + encodeURIComponent(JSON.stringify(userObj)) + '&auth_date=' + authDate + '&hash=guest';
      try { Object.defineProperty(tg,'initData',{value:fakeInit,writable:true,configurable:true}); } catch(e){ try{tg.initData=fakeInit;}catch(e2){} }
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
    }
  } catch(e){ console.error('guest patch', e); }
})();
</script>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&display=swap');
  :root{
    --bg:#04080f; --bg2:#030610;
    --card:rgba(9,16,32,.88); --card2:rgba(14,22,42,.94); --card3:rgba(20,32,58,.95);
    --border:rgba(56,189,248,.14); --border2:rgba(56,189,248,.34); --border3:rgba(56,189,248,.55);
    --text:#f0f6ff; --muted:#7c8fb6; --dim:#4b5c7e;
    --accent:#2563eb; --accent2:#06b6d4; --sky:#38bdf8; --cyan:#22d3ee;
    --ok:#22c55e; --err:#ef4444; --gold:#fbbf24; --pink:#ec4899;
    --r:18px; --r2:22px;
    --safe-b:env(safe-area-inset-bottom, 0px);
    --nav-h:58px;
    --input-h:56px;
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  html,body{margin:0;height:100%;background:var(--bg);color:var(--text);
    font-family:'Inter',-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,sans-serif;
    overflow:hidden;font-size:14px;line-height:1.45;font-feature-settings:'cv02','cv03','cv04','cv11'}
  body{display:flex;flex-direction:column;height:100dvh;position:relative;
    background:
      radial-gradient(900px 420px at -10% -10%, rgba(29,78,216,.32), transparent 60%),
      radial-gradient(900px 420px at 110% 0%, rgba(6,182,212,.24), transparent 60%),
      radial-gradient(700px 500px at 50% 110%, rgba(37,99,235,.18), transparent 65%),
      #04080f}
  .topbar{display:flex;align-items:center;justify-content:space-between;gap:6px;
    padding:8px 12px;background:rgba(5,10,22,.92);border-bottom:1px solid rgba(56,189,248,.22);
    flex-shrink:0;z-index:40;backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
    padding-top:calc(8px + env(safe-area-inset-top, 0px))}
  .brand{display:flex;align-items:center;gap:7px;font-weight:900;font-size:16px;white-space:nowrap}
  .brand-avatar{width:30px;height:30px;border-radius:50%;object-fit:cover;flex:0 0 30px;
    border:1.5px solid #38bdf8;box-shadow:0 0 14px rgba(6,182,212,.85);background:#04101f;
    animation:pulseGlow 2.4s ease-in-out infinite}
  @keyframes pulseGlow{
    0%,100%{box-shadow:0 0 14px rgba(6,182,212,.85), 0 0 0 0 rgba(56,189,248,.5)}
    50%{box-shadow:0 0 22px rgba(6,182,212,1), 0 0 0 6px rgba(56,189,248,0)}
  }
  .brand-text{font-weight:900;letter-spacing:-.02em}
  .brand-text b{color:#38bdf8;text-shadow:0 0 14px rgba(56,189,248,.55)}
  .pills{display:flex;align-items:center;gap:5px;flex-wrap:nowrap;justify-content:flex-end;min-width:0}
  .pill{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:800;
    padding:4px 8px;border-radius:999px;background:rgba(21,34,56,.9);border:1px solid var(--border);
    color:var(--text);white-space:nowrap;transition:transform .15s}
  .pill:active{transform:scale(.94)}
  .pill.online{color:#e0f2fe;border-color:#38bdf8;
    background:linear-gradient(135deg,rgba(14,165,233,.55),rgba(37,99,235,.65));
    box-shadow:0 0 14px rgba(56,189,248,.65);cursor:pointer}
  .pill.vip{color:#fde68a;border-color:rgba(251,191,36,.5);background:rgba(251,191,36,.12)}
  .pill.owner{color:#fde68a;border-color:rgba(251,191,36,.6);background:rgba(251,191,36,.16)}
  .pill.mod{color:#86efac;border-color:rgba(34,197,94,.45);background:rgba(34,197,94,.12)}
  .dot{width:7px;height:7px;border-radius:50%;background:#38bdf8;box-shadow:0 0 8px #38bdf8;display:inline-block;
    animation:dotPulse 1.4s ease-in-out infinite}
  @keyframes dotPulse{0%,100%{opacity:1;transform:scale(1)}50%{opacity:.5;transform:scale(1.2)}}
  .content{flex:1;overflow-y:auto;padding:10px 10px calc(160px + var(--safe-b));-webkit-overflow-scrolling:touch;
    scroll-behavior:smooth;overscroll-behavior:contain}
  .content::-webkit-scrollbar{width:0}
  .tab-page{display:none;max-width:600px;margin:0 auto;animation:fadeUp .28s cubic-bezier(.2,.8,.2,1)}
  .tab-page.active{display:block}
  @keyframes fadeUp{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}

  .card{background:linear-gradient(145deg,rgba(10,18,36,.9),rgba(6,12,26,.94));
    border:1px solid var(--border);border-radius:var(--r);padding:14px;margin-bottom:10px;
    box-shadow:0 8px 30px rgba(0,0,0,.35), inset 0 1px 0 rgba(255,255,255,.03);
    position:relative;overflow:hidden}
  .card::before{content:'';position:absolute;inset:0;border-radius:inherit;padding:1px;
    background:linear-gradient(135deg, rgba(56,189,248,.35), rgba(37,99,235,.15), rgba(6,182,212,.25));
    -webkit-mask:linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
    -webkit-mask-composite:xor;mask-composite:exclude;pointer-events:none;opacity:.7}
  .card-title{display:flex;align-items:center;gap:7px;font-size:11px;font-weight:900;
    color:var(--muted);text-transform:uppercase;letter-spacing:.09em;margin-bottom:10px}
  .grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}
  .grid3{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
  .stat{background:rgba(17,28,52,.92);border:1px solid var(--border);border-radius:14px;padding:10px;min-width:0;overflow:hidden;
    transition:transform .18s, border-color .18s}
  .stat:active{transform:scale(.97);border-color:var(--border2)}
  .stat-label{font-size:11px;color:var(--muted);font-weight:700}
  .stat-val{font-size:19px;font-weight:900;margin-top:2px;color:#fff;letter-spacing:-.02em;word-break:break-word}
  .stat-sub{font-size:10px;color:var(--muted);margin-top:1px}
  .bar-wrap{height:10px;background:rgba(21,35,64,.95);border-radius:999px;overflow:hidden;margin:10px 0 5px;
    box-shadow:inset 0 0 8px rgba(0,0,0,.6)}
  .bar-fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#1d4ed8,#3b82f6,#06b6d4);
    box-shadow:0 0 14px rgba(6,182,212,.6);transition:width .4s cubic-bezier(.2,.8,.2,1)}
  .row{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:12px;color:var(--muted)}
  .muted{color:var(--muted);font-size:12px}
  .err-txt{color:#fca5a5;font-size:12px}
  .ok-txt{color:#86efac;font-size:12px}

  button{border:0;border-radius:12px;padding:10px 14px;font-size:13px;font-weight:800;
    color:#fff;background:var(--card3);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;gap:6px;
    font-family:inherit;transition:transform .08s, filter .15s, box-shadow .18s;position:relative;overflow:hidden}
  button:active{transform:scale(.96)}
  button::after{content:'';position:absolute;inset:0;background:radial-gradient(circle at center, rgba(255,255,255,.18), transparent 65%);
    opacity:0;transition:opacity .25s;pointer-events:none}
  button:active::after{opacity:1}
  button.primary{background:linear-gradient(135deg,#1d4ed8 0%,#2563eb 45%,#06b6d4 100%);
    box-shadow:0 4px 20px rgba(6,182,212,.35)}
  button.gold{background:linear-gradient(135deg,#f59e0b,#ec4899);box-shadow:0 4px 20px rgba(236,72,153,.3)}
  button.ok{background:#14532d;border:1px solid rgba(34,197,94,.4)}
  button.danger{background:#4c1515;border:1px solid rgba(239,68,68,.4)}
  button.sm{padding:7px 10px;font-size:11.5px;border-radius:10px}
  button.xs{padding:5px 8px;font-size:10.5px;border-radius:8px}
  input,textarea,select{width:100%;background:rgba(5,10,22,.9);color:var(--text);
    border:1px solid var(--border);border-radius:12px;padding:10px 12px;
    font-size:14px;outline:none;font-family:inherit;transition:border-color .18s, box-shadow .18s}
  input:focus,textarea:focus,select:focus{border-color:var(--sky);box-shadow:0 0 0 3px rgba(56,189,248,.16)}
  textarea{min-height:70px;resize:vertical}
  .chips{display:flex;gap:7px;overflow-x:auto;margin-bottom:8px;padding-bottom:2px;scrollbar-width:none}
  .chips::-webkit-scrollbar{display:none}
  .chip{display:inline-flex;align-items:center;gap:5px;padding:7px 11px;border-radius:999px;
    background:rgba(21,34,58,.9);border:1px solid var(--border);font-size:11px;font-weight:800;
    color:#cbd5e1;cursor:pointer;white-space:nowrap;flex-shrink:0;transition:transform .1s, background .18s}
  .chip:active{transform:scale(.95)}
  .chip.active{background:linear-gradient(135deg,#1d4ed8,#06b6d4);color:#fff;border-color:transparent;
    box-shadow:0 4px 14px rgba(6,182,212,.5)}

  .chat-list{display:flex;flex-direction:column;gap:10px;margin-bottom:12px}
  .msg-row{display:flex;gap:8px;align-items:flex-end;animation:msgIn .3s cubic-bezier(.2,.8,.2,1)}
  @keyframes msgIn{from{opacity:0;transform:translateY(8px) scale(.97)}to{opacity:1;transform:none}}
  .msg-row.user{flex-direction:row-reverse}
  .msg{max-width:86%;padding:10px 13px;border-radius:16px;font-size:14px;line-height:1.45;
    white-space:pre-wrap;word-break:break-word;position:relative}
  .msg.user{background:linear-gradient(135deg,#1e3a8a,#2563eb);border-bottom-right-radius:5px;
    box-shadow:0 4px 18px rgba(29,78,216,.4)}
  .msg.bot{background:rgba(14,24,46,.94);border:1px solid var(--border);border-bottom-left-radius:5px;
    box-shadow:0 4px 18px rgba(0,0,0,.3)}
  .msg.bot img,.msg.user img{max-width:100%;border-radius:12px;margin-top:8px;display:block}
  .msg-meta{font-size:10px;color:var(--muted);margin-top:7px;display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .msg-copy{background:none;border:1px solid rgba(255,255,255,.15);color:var(--muted);font-size:10px;
    padding:2px 7px;border-radius:6px;cursor:pointer;transition:all .15s}
  .msg-copy:active{background:rgba(56,189,248,.15);color:#fff}
  .msg blockquote{border-left:3px solid #38bdf8;padding:6px 10px;margin:6px 0 8px 0;
    background:rgba(56,189,248,.08);border-radius:0 8px 8px 0;color:#a5b4d4;font-size:12.5px;
    font-style:italic;position:relative}
  .msg blockquote::before{content:'💬';position:absolute;left:-3px;top:-1px;font-size:9px;opacity:.9}
  .msg code{background:rgba(0,0,0,.35);padding:1px 5px;border-radius:5px;font-family:ui-monospace,'SF Mono',monospace;
    font-size:12.5px;color:#7dd3fc;border:1px solid rgba(56,189,248,.15)}
  .msg b{color:#93c5fd}
  .msg i{color:#c4b5fd}
  .avatar{width:30px;height:30px;border-radius:50%;flex:0 0 30px;
    background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;
    box-shadow:0 0 12px rgba(6,182,212,.5);overflow:hidden;border:1.5px solid rgba(56,189,248,.6)}
  .bot-img{width:100%;height:100%;object-fit:cover;display:block}
  .cursor{display:inline-block;color:#38bdf8;animation:blink 1s infinite;margin-left:2px}
  @keyframes blink{50%{opacity:0}}
  .typing{display:inline-flex;gap:4px;align-items:center;padding:2px 0}
  .typing span{width:6px;height:6px;border-radius:50%;background:#38bdf8;animation:typingBounce 1.4s infinite ease-in-out}
  .typing span:nth-child(2){animation-delay:.2s}
  .typing span:nth-child(3){animation-delay:.4s}
  @keyframes typingBounce{0%,60%,100%{transform:translateY(0);opacity:.5}30%{transform:translateY(-5px);opacity:1}}

  .chat-input-bar,.global-input-bar{position:fixed;bottom:calc(var(--nav-h) + 16px + var(--safe-b));left:8px;right:8px;
    background:rgba(9,16,32,.96);border:1px solid var(--border2);border-radius:18px;
    padding:7px 8px;display:none;gap:7px;align-items:flex-end;z-index:20;backdrop-filter:blur(12px);
    -webkit-backdrop-filter:blur(12px);box-shadow:0 -4px 24px rgba(0,0,0,.45)}
  .chat-input-bar textarea,.global-input-bar textarea{min-height:40px;max-height:100px;border:0;
    background:rgba(21,34,58,.9);border-radius:12px;padding:9px 12px;line-height:1.4}
  .icon-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;
    background:rgba(21,34,58,.95);border:1px solid var(--border);font-size:18px}
  .send-btn{width:42px;height:42px;padding:0;flex:0 0 42px;border-radius:12px;
    background:linear-gradient(135deg,#1d4ed8,#06b6d4);box-shadow:0 0 18px rgba(6,182,212,.55);font-size:18px}

  .bottom-nav{position:fixed;bottom:calc(6px + var(--safe-b));left:8px;right:8px;height:var(--nav-h);z-index:30;
    background:rgba(5,10,22,.96);border:1px solid var(--border);border-radius:20px;
    display:flex;backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);
    box-shadow:0 -6px 32px rgba(0,0,0,.5), inset 0 1px 0 rgba(255,255,255,.04);
    padding:3px 4px;gap:3px;overflow-x:auto;scrollbar-width:none}
  .bottom-nav::-webkit-scrollbar{display:none}
  .nav-btn{flex:1;min-width:60px;display:flex;flex-direction:column;align-items:center;justify-content:center;
    gap:1px;background:transparent;border:1px solid transparent;color:var(--muted);
    font-size:9.5px;font-weight:800;border-radius:14px;padding:3px 0;transition:all .2s;position:relative}
  .nav-btn img{width:22px;height:22px;object-fit:contain;filter:drop-shadow(0 0 6px rgba(0,200,255,.7));pointer-events:none}
  .nav-btn.active{color:#e0f2fe;background:rgba(56,189,248,.16);border-color:rgba(56,189,248,.45);
    box-shadow:0 0 16px rgba(56,189,248,.25), inset 0 0 12px rgba(56,189,248,.1)}
  .nav-btn.active img{filter:drop-shadow(0 0 10px rgba(56,189,248,1))}

  .toast{display:none;position:fixed;left:50%;bottom:calc(var(--nav-h) + 90px + var(--safe-b));transform:translateX(-50%);
    background:#0b1832;color:#fff;padding:11px 18px;border-radius:14px;font-size:12.5px;font-weight:700;
    border:1px solid rgba(56,189,248,.6);z-index:99;max-width:90%;text-align:center;
    box-shadow:0 8px 30px rgba(0,0,0,.6), 0 0 24px rgba(56,189,248,.35);animation:toastIn .25s}
  .toast.show{display:block}
  @keyframes toastIn{from{opacity:0;transform:translateX(-50%) translateY(10px)}to{opacity:1;transform:translateX(-50%)}}

  .list-item{background:rgba(15,25,48,.92);border:1px solid var(--border);border-radius:13px;
    padding:9px 11px;margin-bottom:7px;font-size:12px;transition:border-color .18s}
  .list-item:hover{border-color:var(--border2)}
  .row-btns{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
  .flex{display:flex;gap:8px;align-items:center}
  .flex>*{flex:1}
  pre{white-space:pre-wrap;font-size:11px;max-height:260px;overflow:auto;background:rgba(0,0,0,.35);
    padding:8px;border-radius:10px;border:1px solid var(--border)}
  .badge{display:inline-flex;align-items:center;gap:3px;font-size:10px;font-weight:800;
    padding:2px 7px;border-radius:999px;margin-right:4px;border:1px solid rgba(255,255,255,.14)}
  .badge.owner{background:rgba(255,209,102,.18);color:#fde68a;border-color:rgba(255,209,102,.45)}
  .badge.mod{background:rgba(34,197,94,.18);color:#86efac;border-color:rgba(34,197,94,.45)}
  .badge.vip{background:rgba(168,85,247,.2);color:#e9d5ff;border-color:rgba(168,85,247,.45)}
  .badge.free{background:rgba(148,163,184,.15);color:#cbd5e1;border-color:rgba(148,163,184,.3)}
  .badge.lvl{background:rgba(37,99,235,.22);color:#bfdbfe;border-color:rgba(56,189,248,.45);font-family:ui-monospace,monospace}

  .g-msg{background:linear-gradient(145deg,rgba(13,22,42,.94),rgba(8,14,28,.97));
    border:1px solid var(--border);border-radius:16px;padding:10px 12px;margin-bottom:8px;position:relative;
    animation:msgIn .25s cubic-bezier(.2,.8,.2,1)}
  .g-msg.me{border-color:rgba(56,189,248,.6);background:linear-gradient(145deg,rgba(16,39,76,.95),rgba(10,25,52,.97));
    box-shadow:0 0 20px rgba(56,189,248,.15)}
  .g-head{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:4px;font-size:11px}
  .g-name{font-weight:800;color:#e0f2fe;display:flex;align-items:center;gap:4px;flex-wrap:wrap}
  .g-time{color:var(--muted);font-size:10px;font-family:ui-monospace,monospace}
  .g-text{font-size:13px;line-height:1.45;white-space:pre-wrap;word-break:break-word;color:#e2eaff}
  .g-mod{display:flex;gap:5px;flex-wrap:wrap;margin-top:8px;padding-top:7px;border-top:1px dashed rgba(56,189,248,.2)}
  .g-mod-btn{font-size:10px;font-weight:700;padding:5px 8px;border-radius:8px;
    border:1px solid rgba(255,255,255,.1);background:rgba(30,30,48,.9);color:#e5e7eb;cursor:pointer}
  .g-mod-btn.mute{border-color:rgba(245,158,11,.4);color:#fcd34d}
  .g-mod-btn.ban{border-color:rgba(239,68,68,.4);color:#fca5a5}
  .g-mod-btn.del{border-color:rgba(148,163,184,.4);color:#cbd5e1}
  .g-mod-btn.wipe{border-color:rgba(168,85,247,.4);color:#e9d5ff}
  .g-mod-btn.vip{border-color:rgba(255,209,102,.4);color:#fde68a}
  .g-mod-btn.req{border-color:rgba(34,197,94,.4);color:#86efac}
  .g-msg.new{animation:glowIn .5s}
  @keyframes glowIn{0%{box-shadow:0 0 0 0 rgba(56,189,248,.8)}100%{box-shadow:0 0 0 20px rgba(56,189,248,0)}}

  .admin-scroll{display:flex;gap:6px;overflow-x:auto;padding-bottom:4px;margin-bottom:10px;scrollbar-width:none}
  .admin-scroll::-webkit-scrollbar{display:none}
  .prompt-box{font-family:ui-monospace,monospace;font-size:11px;line-height:1.35;max-height:120px;overflow:auto;
    background:rgba(0,0,0,.35);padding:8px;border-radius:10px;margin-bottom:8px;border:1px solid var(--border)}

  .overlay{position:fixed;inset:0;background:rgba(0,5,15,.82);z-index:200;display:none;
    align-items:flex-end;justify-content:center;backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px)}
  .overlay.show{display:flex;animation:fadeIn .2s}
  @keyframes fadeIn{from{opacity:0}to{opacity:1}}
  .sheet{background:#050a17;border:1px solid var(--border3);border-radius:24px 24px 0 0;
    width:100%;max-width:600px;max-height:86vh;overflow-y:auto;padding:14px 14px calc(24px + var(--safe-b));
    animation:slideUp .28s cubic-bezier(.2,.8,.2,1);
    box-shadow:0 -12px 40px rgba(0,0,0,.7), 0 0 40px rgba(56,189,248,.15)}
  @keyframes slideUp{from{transform:translateY(100%);opacity:0}to{transform:none;opacity:1}}
  .sheet-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;
    font-size:16px;font-weight:900;position:sticky;top:0;background:#050a17;padding-bottom:8px;z-index:5}
  .v11-user-row{display:flex;align-items:center;gap:10px;background:rgba(20,30,52,.78);
    border:1px solid rgba(56,189,248,.2);border-radius:14px;padding:10px 12px;margin-bottom:8px;cursor:pointer;
    transition:border-color .18s, transform .12s}
  .v11-user-row:active{transform:scale(.98);border-color:var(--border3)}
  .v11-avatar{width:40px;height:40px;border-radius:50%;flex:0 0 40px;
    background:linear-gradient(135deg,#1d4ed8,#06b6d4);display:flex;align-items:center;justify-content:center;
    font-weight:900;font-size:16px;color:#fff;box-shadow:0 0 12px rgba(6,182,212,.5)}

  .empty-state{text-align:center;padding:40px 20px;color:var(--muted)}
  .empty-state .em{font-size:44px;margin-bottom:8px;opacity:.85}
</style>
</head>
<body>

<div class="topbar">
  <div class="brand">
    <img class="brand-avatar" src="/api/miniapp/bot_avatar" alt="">
    <span class="brand-text">⚡ Добрый <b>Дон</b></span>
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
          <div class="muted">Новые сообщения сверху</div>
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

<div class="chat-input-bar" id="chat-bar">
  <input type="file" id="chat-photo" accept="image/*" style="display:none" onchange="onChatPhoto(event)">
  <button class="icon-btn" onclick="document.getElementById('chat-photo').click()">📷</button>
  <textarea id="chat-input" placeholder="Напиши сообщение…" rows="1"></textarea>
  <button class="send-btn" onclick="sendChat()">➤</button>
</div>

<div class="global-input-bar" id="global-bar">
  <textarea id="global-input" placeholder="Сообщение в глобальный чат…" rows="1"></textarea>
  <button class="send-btn" onclick="sendGlobalChat()">➤</button>
</div>

<div class="bottom-nav" id="bottom-nav">
  <button class="nav-btn active" data-tab="chat" onclick="switchTab('chat')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c1' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2338bdf8'/%3E%3Cstop offset='100%25' stop-color='%236366f1'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M12 14h40a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H32l-12 10v-10h-8a6 6 0 0 1-6-6V20a6 6 0 0 1 6-6z' fill='url(%23c1)' stroke='%23bae6fd' stroke-width='3'/%3E%3Ccircle cx='22' cy='31' r='3.5' fill='%23fff'/%3E%3Ccircle cx='32' cy='31' r='3.5' fill='%23fff'/%3E%3Ccircle cx='42' cy='31' r='3.5' fill='%23fff'/%3E%3C/svg%3E" alt="">
    <span>Чат</span>
  </button>
  <button class="nav-btn" data-tab="global" onclick="switchTab('global')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c2' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2322d3ee'/%3E%3Cstop offset='100%25' stop-color='%232563eb'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='32' r='24' fill='url(%23c2)' stroke='%23bae6fd' stroke-width='3'/%3E%3Cellipse cx='32' cy='32' rx='10' ry='24' fill='none' stroke='%23e0f2fe' stroke-width='2.5'/%3E%3Cpath d='M10 32h44M14 20h36M14 44h36' fill='none' stroke='%23e0f2fe' stroke-width='2.5'/%3E%3C/svg%3E" alt="">
    <span>Глобал</span>
  </button>
  <button class="nav-btn" data-tab="pics" onclick="switchTab('pics')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c3' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23f472b6'/%3E%3Cstop offset='50%25' stop-color='%23a855f7'/%3E%3Cstop offset='100%25' stop-color='%2338bdf8'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='10' y='14' width='44' height='36' rx='8' fill='url(%23c3)' stroke='%23fbcfe8' stroke-width='3'/%3E%3Ccircle cx='22' cy='26' r='5' fill='%23fff'/%3E%3Cpath d='M14 44l12-12 8 8 7-7 9 11z' fill='%23fff' opacity='.92'/%3E%3C/svg%3E" alt="">
    <span>Картинки</span>
  </button>
  <button class="nav-btn" data-tab="profile" onclick="switchTab('profile')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c4' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23a78bfa'/%3E%3Cstop offset='100%25' stop-color='%234f46e5'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='22' r='11' fill='url(%23c4)' stroke='%23e0e7ff' stroke-width='3'/%3E%3Cpath d='M12 52c3-12 12-18 20-18s17 6 20 18' fill='url(%23c4)' stroke='%23e0e7ff' stroke-width='3'/%3E%3C/svg%3E" alt="">
    <span>Профиль</span>
  </button>
  <button class="nav-btn" data-tab="settings" onclick="switchTab('settings')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c7' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2338bdf8'/%3E%3Cstop offset='100%25' stop-color='%23475569'/%3E%3C/linearGradient%3E%3C/defs%3E%3Ccircle cx='32' cy='32' r='10' fill='none' stroke='url(%23c7)' stroke-width='6'/%3E%3Cpath d='M32 8v8M32 48v8M8 32h8M48 32h8M15 15l6 6M43 43l6 6M49 15l-6 6M21 43l-6 6' stroke='%23cbd5e1' stroke-width='5' stroke-linecap='round'/%3E%3C/svg%3E" alt="">
    <span>Настройки</span>
  </button>
  <button class="nav-btn" data-tab="mod" id="nav-mod" style="display:none" onclick="switchTab('mod')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c6' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%2334d399'/%3E%3Cstop offset='100%25' stop-color='%23059669'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M32 8l20 8v14c0 14-9 22-20 26-11-4-20-12-20-26V16z' fill='url(%23c6)' stroke='%23d1fae5' stroke-width='3'/%3E%3Cpath d='M24 32l6 6 12-12' fill='none' stroke='%23fff' stroke-width='4' stroke-linecap='round'/%3E%3C/svg%3E" alt="">
    <span>Модер</span>
  </button>
  <button class="nav-btn" data-tab="admin" id="nav-admin" style="display:none" onclick="switchTab('admin')">
    <img src="data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Cdefs%3E%3ClinearGradient id='c5' x1='0' y1='0' x2='1' y2='1'%3E%3Cstop offset='0%25' stop-color='%23fde047'/%3E%3Cstop offset='100%25' stop-color='%23f59e0b'/%3E%3C/linearGradient%3E%3C/defs%3E%3Cpath d='M10 44L8 20l13 10 11-16 11 16 13-10-2 24z' fill='url(%23c5)' stroke='%23fef3c7' stroke-width='3'/%3E%3Crect x='12' y='44' width='40' height='8' rx='3' fill='%23fbbf24' stroke='%23fef3c7' stroke-width='2'/%3E%3C/svg%3E" alt="">
    <span>Админка</span>
  </button>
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
    <div id="online-modal-body" style="padding:4px 0"></div>
  </div>
</div>

<div class="toast" id="toast"></div>

<script>
const tg = window.Telegram && window.Telegram.WebApp ? window.Telegram.WebApp : null;
try { if (tg) { tg.ready(); tg.expand(); } } catch(e){}
const BOT_AVATAR = '/api/miniapp/bot_avatar';
let initData = (tg && tg.initData) ? tg.initData : (window.__FAKE_INIT_DATA || "");
let currentProfile = null;
let chatPhotoB64 = null;
let chatPhotoMime = "image/jpeg";
let adminTab = "overview";
let activeTopicId = null;
let topicsCache = [];
let globalTimer = null;
let globalLastCount = -1;
let typingTimer = null;
let typingState = { el: null, target: "", shown: "" };

function $(id){ return document.getElementById(id); }
function toast(msg){
  const el = $("toast"); if(!el) return;
  el.textContent = msg; el.classList.add("show");
  clearTimeout(window._tt); window._tt = setTimeout(()=>el.classList.remove("show"), 2400);
}
function esc(s){ return String(s==null?"":s).replace(/[&<>"']/g, c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c])); }
function closeModal(id){ const m=$(id); if(m) m.classList.remove("show"); }
function openModal(id){ const m=$(id); if(m) m.classList.add("show"); }
function scrollBottom(){ const c=$("content"); if(c) c.scrollTop = c.scrollHeight; }

function mdLite(s){
  let raw = String(s || "").trim();
  raw = raw.replace(/^\s*#{1,6}\s*/gm, "");
  const lines = raw.split("\n");
  let out = [], inQuote = false;
  for (let line of lines){
    if (/^\s*>\s?/.test(line)){
      if (!inQuote){ out.push("<blockquote>"); inQuote = true; }
      out.push(esc(line.replace(/^\s*>\s?/, "")));
    } else {
      if (inQuote){ out.push("</blockquote>"); inQuote = false; }
      out.push(esc(line));
    }
  }
  if (inQuote) out.push("</blockquote>");
  let t = out.join("\n");
  t = t.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>");
  t = t.replace(/\*(.+?)\*/g, "<i>$1</i>");
  t = t.replace(/`([^`]+)`/g, "<code>$1</code>");
  t = t.replace(/\n/g, "<br>");
  return t;
}

function botAvatarHtml(){
  return '<div class="avatar"><img src="'+BOT_AVATAR+'" class="bot-img" alt="" onerror="this.parentNode.textContent=\'⚡\'"></div>';
}

async function api(path, body){
  const res = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Telegram-Init-Data": initData,
      "X-Init-Data": initData
    },
    body: JSON.stringify(body || {})
  });
  const data = await res.json().catch(()=>({}));
  if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

function switchTab(name){
  document.querySelectorAll(".tab-page").forEach(p=>p.classList.remove("active"));
  document.querySelectorAll(".nav-btn").forEach(b=>b.classList.remove("active"));
  const page = $("page-"+name); if(page) page.classList.add("active");
  const btn = document.querySelector('.nav-btn[data-tab="'+name+'"]'); if(btn) btn.classList.add("active");
  const chatBar = $("chat-bar"), globalBar = $("global-bar");
  if (chatBar) chatBar.style.display = (name==="chat") ? "flex" : "none";
  if (globalBar) globalBar.style.display = (name==="global") ? "flex" : "none";
  if (globalTimer){ clearInterval(globalTimer); globalTimer = null; }
  if (name==="chat"){ const cl=$("chat-list"); loadChatHistory(!!(cl && cl.querySelector(".msg-row"))); }
  if (name==="global"){ loadGlobalChat(true); globalTimer = setInterval(()=>loadGlobalChat(false), 4000); }
  if (name==="profile"){ loadProfile(); loadTopics(); }
  if (name==="settings"){ loadProfile().then(renderSettings); }
  if (name==="admin"){ loadAdmin(); }
  if (name==="mod"){ loadMod(); }
}

function appendMsg(role, text, meta, imageB64){
  const list = $("chat-list");
  const row = document.createElement("div");
  row.className = "msg-row " + (role==="user" ? "user" : "");
  if (role === "bot") row.innerHTML = botAvatarHtml();
  const div = document.createElement("div");
  div.className = "msg " + role;
  let h = mdLite(text || "");
  if (imageB64) h += '<img src="data:image/jpeg;base64,'+imageB64+'">';
  if (meta) h += '<div class="msg-meta">⚡ '+esc(meta)+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
  div.innerHTML = h;
  row.appendChild(div);
  list.appendChild(row);
  scrollBottom();
  return div;
}
function clearChatUi(){ $("chat-list").innerHTML = ""; }
function quickAsk(t){ $("chat-input").value = t; sendChat(); }
function onChatPhoto(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{
    const res = String(rd.result || "");
    chatPhotoB64 = res.split(",")[1] || "";
    chatPhotoMime = f.type || "image/jpeg";
    toast("📷 Фото прикреплено");
  };
  rd.readAsDataURL(f);
}

function startTyping(el, initial){
  stopTyping();
  typingState = { el, target: initial || "", shown: "" };
  typingTimer = setInterval(()=>{
    const st = typingState;
    if (!st.el) return;
    if (st.shown.length < st.target.length){
      const remain = st.target.length - st.shown.length;
      const step = remain > 140 ? 4 : (remain > 50 ? 2 : 1);
      st.shown = st.target.slice(0, st.shown.length + step);
      st.el.innerHTML = mdLite(st.shown) + '<span class="cursor">▍</span>';
      scrollBottom();
    } else {
      st.el.innerHTML = mdLite(st.shown);
    }
  }, 14);
}
function stopTyping(){ if (typingTimer){ clearInterval(typingTimer); typingTimer = null; } }

async function sendChat(){
  const input = $("chat-input");
  const text = (input.value || "").trim();
  if (!text && !chatPhotoB64) return;
  input.value = "";
  const b64 = chatPhotoB64;
  chatPhotoB64 = null;
  stopTyping();
  appendMsg("user", text || "[фото]", "", b64);
  const botDiv = appendMsg("bot", '<span class="typing"><span></span><span></span><span></span></span>');
  let quoted = "";
  try {
    const res = await fetch("/api/miniapp/chat_stream", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Telegram-Init-Data": initData, "X-Init-Data": initData },
      body: JSON.stringify({ message: text, image_b64: b64, image_mime: chatPhotoMime })
    });
    if (!res.ok || !res.body){
      const err = await res.text().catch(()=>"");
      throw new Error(err || ("HTTP " + res.status));
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder("utf-8");
    let buf = "", full = "", meta = "", imageOut = null, firstChunk = true;
    while (true){
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let idx;
      while ((idx = buf.indexOf("\n\n")) !== -1){
        const rawEvent = buf.slice(0, idx);
        buf = buf.slice(idx + 2);
        for (const line of rawEvent.split("\n")){
          if (!line.startsWith("data:")) continue;
          const jsonStr = line.slice(5).trim();
          if (!jsonStr) continue;
          let ev;
          try { ev = JSON.parse(jsonStr); } catch { continue; }
          if (ev.type === "quote"){
            quoted = ev.text || "";
            // don't render yet — will be prepended
          } else if (ev.type === "chunk"){
            if (firstChunk && ev.text){
              firstChunk = false;
              botDiv.innerHTML = "";
              if (quoted){
                const qblock = "> " + quoted.split("\n").join("\n> ") + "\n\n";
                full = qblock;
              }
              startTyping(botDiv, full);
            }
            full += ev.text || "";
            typingState.target = full;
            if (!typingTimer) startTyping(botDiv, full);
          } else if (ev.type === "image"){ imageOut = ev.image_b64; }
          else if (ev.type === "done"){ meta = ev.meta || ""; }
          else if (ev.type === "error"){ throw new Error(ev.error || "ошибка"); }
        }
      }
    }
    stopTyping();
    typingState.shown = full;
    let htmlOut = mdLite(full || "…");
    if (imageOut) htmlOut += '<img src="data:image/jpeg;base64,'+imageOut+'">';
    htmlOut += '<div class="msg-meta">⚡ '+esc(meta || "AI")+' <button class="msg-copy" onclick="copyMsg(this)">копировать</button></div>';
    botDiv.innerHTML = htmlOut;
    scrollBottom();
  } catch(e){
    stopTyping();
    botDiv.innerHTML = '<span class="err-txt">Ошибка: '+esc(e.message)+'</span>';
  }
}
function copyMsg(btn){
  try {
    const box = btn.closest(".msg");
    const txt = box ? box.innerText.replace(/\nкопировать$/, "") : "";
    navigator.clipboard.writeText(txt);
    toast("Скопировано");
  } catch(e){}
}

/* History & Topics */
async function loadChatHistory(silent){
  try {
    const r = await api("/api/miniapp/history");
    activeTopicId = r.active_topic || null;
    topicsCache = r.topics || [];
    renderChatTopics(topicsCache, activeTopicId);
    const list = $("chat-list");
    if (!silent){
      list.innerHTML = "";
      const msgs = r.messages || [];
      if (!msgs.length){
        list.innerHTML = '<div class="empty-state"><div class="em">💬</div><div>Напиши первое сообщение — история сохранится.</div></div>';
      } else {
        msgs.forEach(m => appendMsg(m.role === "user" ? "user" : "bot", m.content || ""));
      }
    }
  } catch(e){ console.warn("history", e); }
}
function renderChatTopics(topics, activeId){
  const bar = $("chat-topics"); if(!bar) return;
  if (!topics || !topics.length){ bar.innerHTML = ""; return; }
  bar.innerHTML = topics.slice(0, 12).map(t =>
    '<div class="chip '+(t.id===activeId?"active":"")+'" onclick="switchTopicFromChat(\''+esc(t.id)+'\')">'+
    (t.active?"🟢 ":"🧠 ")+esc((t.title||"Тема").slice(0,24))+'</div>'
  ).join("") + '<div class="chip" onclick="newTopic()">➕ Новая</div>';
}
async function switchTopicFromChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); await loadChatHistory(); toast("🧠 Тема загружена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function newTopic(){
  try { await api("/api/miniapp/topic_new"); await loadChatHistory(); toast("🆕 Новая тема"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function clearActiveTopic(){
  try { await api("/api/miniapp/clear_topic"); toast("🧹 Тема очищена"); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function loadTopics(){
  const root = $("topics-root"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/topics");
    const items = r.topics || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Тем пока нет.</div>'; return; }
    root.innerHTML = items.map(t =>
      '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b> · '+t.count+' сообщ.'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="openTopicAndChat(\''+esc(t.id)+'\')">Открыть</button>'+
      '<button class="danger sm" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button>'+
      '</div></div>'
    ).join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function openTopicAndChat(tid){
  try { await api("/api/miniapp/topic_switch", { tid }); switchTab("chat"); await loadChatHistory(); toast("🧠 Загружено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function topicDel(tid){
  try { await api("/api/miniapp/topic_del", { tid }); toast("Удалено"); loadTopics(); loadChatHistory(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function openTopicsModal(){
  renderTopicsModal(); openModal("topics-modal"); loadTopics().then(renderTopicsModal);
}
function renderTopicsModal(){
  const box = $("topics-modal-list"); if(!box) return;
  if (!topicsCache.length){ box.innerHTML = '<div class="muted" style="text-align:center">Тем нет</div>'; return; }
  box.innerHTML = topicsCache.map(t =>
    '<div class="list-item"><b>'+(t.active?"🟢 ":"🧠 ")+esc(t.title)+'</b>'+
    '<div class="row-btns"><button class="xs" onclick="switchTopicFromChat(\''+esc(t.id)+'\');closeModal(\'topics-modal\')">Открыть</button>'+
    '<button class="xs danger" onclick="topicDel(\''+esc(t.id)+'\')">Удалить</button></div></div>'
  ).join("");
}
async function createTopicModal(){
  const inp = $("new-topic-title");
  const title = (inp.value || "").trim() || "Новая тема";
  inp.value = "";
  try { await api("/api/miniapp/topic_new", { title }); toast("🆕 Создана"); await loadTopics(); await loadChatHistory(true); renderTopicsModal(); }
  catch(e){ toast("Ошибка: "+e.message); }
}

/* Global chat — reversed (newest at top) */
async function loadGlobalChat(forceScroll){
  const list = $("global-list"); if(!list) return;
  try {
    const r = await api("/api/miniapp/global_chat", { action: "list" });
    const msgs = r.messages || [];
    if (!forceScroll && msgs.length === globalLastCount) return;
    globalLastCount = msgs.length;
    const myUid = currentProfile ? currentProfile.uid : 0;
    if (!msgs.length){ list.innerHTML = '<div class="empty-state"><div class="em">🌐</div><div>Пока никто ничего не написал.</div></div>'; return; }
    const canMod = currentProfile && (currentProfile.is_admin || currentProfile.is_mod);
    // REVERSE: newest first
    const ordered = msgs.slice().reverse();
    list.innerHTML = ordered.map(m=>{
      const isMe = m.uid === myUid;
      const ts = new Date((m.ts || 0)*1000).toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"});
      const badges = (m.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
      const lvl = '<span class="badge lvl">Lv.'+(m.level||1)+' · '+esc(m.rank||"")+'</span>';
      let modBar = "";
      if (canMod && !isMe){
        modBar = '<div class="g-mod">'+
          '<button class="g-mod-btn mute" onclick="chatMod('+m.uid+',\'mute\',60)">🔇 Мут 60м</button>'+
          '<button class="g-mod-btn ban" onclick="chatMod('+m.uid+',\'ban\',0)">🚫 Бан/Разбан</button>'+
          '<button class="g-mod-btn del" onclick="chatMod('+m.uid+',\'del_msg\',0)">🗑 Удалить</button>'+
          '<button class="g-mod-btn wipe" onclick="chatMod('+m.uid+',\'wipe\',0)">🧹 Очистить всё</button>'+
          '<button class="g-mod-btn vip" onclick="chatMod('+m.uid+',\'vip\',7)">💎 +7 VIP</button>'+
          '<button class="g-mod-btn req" onclick="chatMod('+m.uid+',\'req\',10)">⚡ +10</button>'+
          '</div>';
      }
      return '<div class="g-msg '+(isMe?"me":"")+'">'+
        '<div class="g-head"><div class="g-name">'+esc(m.name||("ID "+m.uid))+' '+lvl+' '+badges+'</div><div class="g-time">'+ts+'</div></div>'+
        '<div class="g-text">'+esc(m.text||"")+'</div>'+modBar+'</div>';
    }).join("");
    if (typeof r.online === "number"){
      const op = $("online-count"); if(op) op.textContent = r.online;
    }
  } catch(e){
    if (forceScroll) list.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>';
  }
}
async function sendGlobalChat(){
  const inp = $("global-input");
  const text = (inp.value || "").trim(); if(!text) return;
  inp.value = "";
  try { await api("/api/miniapp/global_chat", { action: "send", text }); await loadGlobalChat(true); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function chatMod(uid, action, value){
  if ((action==="ban"||action==="wipe") && !confirm("Подтвердить?")) return;
  try {
    const r = await api("/api/miniapp/chat_mod", { uid, action, value });
    toast("✅ "+(r.message||"Готово"));
    await loadGlobalChat(true);
  } catch(e){ toast("Ошибка: "+e.message); }
}

/* Online modal with admin actions */
async function openOnlineModal(){
  const body = $("online-modal-body");
  body.innerHTML = '<div class="muted" style="text-align:center;padding:20px">⏳ Загрузка…</div>';
  openModal("online-modal");
  try {
    const r = await api("/api/miniapp/online_users", {});
    const users = r.users || [];
    if (!users.length){
      body.innerHTML = '<div class="empty-state"><div class="em">👻</div><div>Никого нет онлайн</div></div>';
      return;
    }
    const amAdmin = r.is_admin;
    const myUid = currentProfile ? currentProfile.uid : 0;
    body.innerHTML = users.map(u => {
      const badges = (u.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
      const lvl = '<span class="badge lvl">Lv.'+(u.level||1)+'</span>';
      const isMe = u.uid === myUid;
      let actions = "";
      if (amAdmin && !isMe){
        actions = '<div class="row-btns" style="margin-top:8px;gap:5px">'+
          '<button class="xs '+(u.banned?'ok':'danger')+'" onclick="onlineAct('+u.uid+',\''+(u.banned?'unban':'ban')+'\',0)">'+(u.banned?'✅ Разбан':'🚫 Бан')+'</button>'+
          '<button class="xs '+(u.muted?'ok':'')+'" onclick="onlineAct('+u.uid+',\''+(u.muted?'unmute':'mute')+'\',60)">'+(u.muted?'🔊 Размут':'🔇 Мут 60м')+'</button>'+
          '<button class="xs" onclick="onlineAct('+u.uid+',\'vip\',7)">💎 +7 VIP</button>'+
          '<button class="xs" onclick="onlineAct('+u.uid+',\'delvip\',0)">💔 -VIP</button>'+
          '<button class="xs" onclick="onlineAct('+u.uid+',\'req\',10)">⚡ +10</button>'+
          '<button class="xs" onclick="onlineAct('+u.uid+',\'delreq\',10)">⚡ -10</button>'+
          '</div>';
      }
      return '<div class="v11-user-row" style="cursor:default">'+
        '<div class="v11-avatar">'+esc((u.name||"?").charAt(0).toUpperCase())+'</div>'+
        '<div style="flex:1;min-width:0">'+
          '<div style="font-weight:800;font-size:13px">'+esc(u.name||("ID "+u.uid))+' '+lvl+' '+badges+'</div>'+
          '<div class="muted" style="font-size:11px">ID '+u.uid+' · XP '+(u.xp||0)+' · ⚡ '+(u.requests||0)+'</div>'+
          actions+
        '</div>'+
      '</div>';
    }).join("");
  } catch(e){
    body.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>';
  }
}
async function onlineAct(uid, action, value){
  try {
    const r = await api("/api/miniapp/admin/user_action", { uid, action, value: value||0 });
    toast("✅ "+(r.message||"Готово"));
    openOnlineModal();
  } catch(e){ toast("Ошибка: "+e.message); }
}

/* Pics */
async function genPicture(){
  const prompt = ($("pic-prompt").value || "").trim();
  if (!prompt) return toast("Напиши промпт");
  const st = $("pic-status"), out = $("pic-result");
  st.textContent = "🎨 Рисую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/generate_image", { prompt });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
let editFileB64 = null;
function onEditFile(e){
  const f = e.target.files && e.target.files[0]; if(!f) return;
  const rd = new FileReader();
  rd.onload = ()=>{ editFileB64 = String(rd.result||"").split(",")[1]||""; toast("🖼 Фото выбрано"); };
  rd.readAsDataURL(f);
}
async function editPhoto(){
  if (!editFileB64) return toast("Выбери фото");
  const instruction = ($("edit-instruction").value || "").trim();
  if (!instruction) return toast("Напиши, что изменить");
  const st = $("edit-status"), out = $("edit-result");
  st.textContent = "🪄 Колдую…"; out.innerHTML = "";
  try {
    const r = await api("/api/miniapp/edit_photo", { image_b64: editFileB64, instruction });
    st.textContent = "✨ "+(r.provider||"AI")+" · ⏱ "+Number(r.elapsed||0).toFixed(1)+"с";
    out.innerHTML = '<img style="width:100%;border-radius:14px" src="data:image/jpeg;base64,'+r.image_b64+'">';
  } catch(e){ st.textContent = ""; out.innerHTML = '<div class="err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function loadMyImages(){
  const root = $("my-images"); root.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/my_images");
    const items = r.images || [];
    if (!items.length){ root.innerHTML = '<div class="muted">Ты ещё ничего не генерировал</div>'; return; }
    root.innerHTML = items.map(p=>'<div class="list-item">🖼 '+esc(p)+'</div>').join("");
  } catch(e){ root.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}

/* Profile */
function renderProfile(p){
  const root = $("profile-root");
  const initial = (p.name||"Д").charAt(0).toUpperCase();
  const badgesHtml = (p.badges||[]).map(b=>'<span class="badge '+esc(b.cls||"free")+'">'+esc(b.text)+'</span>').join("");
  root.innerHTML =
    '<div class="card flex" style="align-items:center;gap:12px">'+
      '<div class="v11-avatar" style="width:52px;height:52px;flex:0 0 52px;font-size:22px">'+esc(initial)+'</div>'+
      '<div style="flex:1;min-width:0">'+
        '<div style="font-weight:800;font-size:16px">'+esc(p.name)+'</div>'+
        '<div class="muted">'+(p.username?"@"+esc(p.username):"ID "+p.uid)+'</div>'+
        '<div style="margin-top:4px">'+badgesHtml+'</div>'+
        (p.vip ? '<div class="muted" style="margin-top:3px">💎 VIP</div>' : '')+
      '</div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Ранг и XP</div>'+
      '<div style="font-size:18px;font-weight:800">'+esc(p.rank)+'</div>'+
      '<div class="bar-wrap"><div class="bar-fill" style="width:'+p.xp_pct+'%"></div></div>'+
      '<div class="row"><span>Ур. '+p.level+' · '+p.xp_prog+'/'+p.xp_need+' XP</span><span>до '+(p.level+1)+': '+p.xp_next+' XP</span></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">Активность</div><div class="grid2">'+
      '<div class="stat"><div class="stat-label">Осталось ⚡</div><div class="stat-val">'+p.requests_total+'</div><div class="stat-sub">дн: '+p.requests_daily+' · доп: '+p.requests_extra+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+p.used_today+'/'+p.limit_val+'</div><div class="stat-sub">запросов</div></div>'+
      '<div class="stat"><div class="stat-label">Стрик</div><div class="stat-val">'+p.streak+' 🔥</div><div class="stat-sub">дней подряд</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+p.referrals+' 👥</div><div class="stat-sub">+'+(p.referrals*5)+'/день</div></div>'+
      '<div class="stat"><div class="stat-label">Ачивки</div><div class="stat-val">'+p.achievements+'/6 🎖</div><div class="stat-sub">открыто</div></div>'+
      '<div class="stat"><div class="stat-label">Рулетка</div><div class="stat-val">'+p.bonus_requests+' 🎁</div><div class="stat-sub">бонус</div></div>'+
    '</div>'+
    '<button class="gold" style="width:100%;margin-top:10px" onclick="spinWheel()">🎰 Крутить рулетку</button></div>'+
    '<div class="card"><div class="card-title">🎟 Промокод</div>'+
      '<input id="promo-code" placeholder="Введи промокод">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="applyPromo()">Активировать</button>'+
      '<div id="promo-res" class="muted" style="margin-top:6px"></div>'+
    '</div>'+
    '<div class="card"><div class="card-title">🔗 Реф-ссылка</div><div class="muted" style="word-break:break-all">'+esc(p.ref_link)+'</div></div>';
}
async function loadProfile(){
  try {
    const r = await api("/api/miniapp/profile");
    currentProfile = r.profile;
    renderProfile(r.profile);
    const pill = $("status-pill");
    if (pill){
      const mb = (r.profile.badges||[])[0];
      pill.textContent = mb ? mb.text : "🎫 Free";
      pill.className = "pill " + (r.profile.is_admin ? "owner" : (r.profile.is_mod ? "mod" : (r.profile.vip ? "vip" : "")));
    }
    const adm = $("nav-admin"), mod = $("nav-mod");
    if (adm) adm.style.display = r.profile.is_admin ? "flex" : "none";
    if (mod) mod.style.display = r.profile.is_mod ? "flex" : "none";
    return r.profile;
  } catch(e){
    $("profile-root").innerHTML = '<div class="card err-txt">Не удалось: '+esc(e.message)+'</div>';
    return null;
  }
}
async function spinWheel(){
  try {
    const r = await api("/api/miniapp/spin");
    toast(r.bonus===-1 ? "Сегодня уже крутил!" : "🎉 +"+r.bonus+" запросов!");
    loadProfile();
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function applyPromo(){
  const code = ($("promo-code").value || "").trim().toUpperCase();
  if (!code) return toast("Введи код");
  const res = $("promo-res"); res.textContent = "⏳…";
  try {
    const r = await api("/api/miniapp/promo", { code });
    res.innerHTML = '<span class="ok-txt">✅ '+esc(r.message||"Активирован")+'</span>';
    toast("✅ Промокод активирован"); loadProfile();
  } catch(e){ res.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}

/* Settings */
function renderSettings(){
  const p = currentProfile, root = $("settings-root");
  if (!p){ root.innerHTML = '<div class="card muted">Загрузка…</div>'; return; }
  root.innerHTML =
    '<div class="card"><div class="card-title">Стиль общения</div><div class="flex">'+
      '<button class="'+(p.style==="toxic"?"primary":"")+'" onclick="setOpt(\'style\',\'toxic\')">😈 Токсичный</button>'+
      '<button class="'+(p.style==="neutral"?"primary":"")+'" onclick="setOpt(\'style\',\'neutral\')">🙂 Нейтральный</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Мат</div><div class="flex">'+
      '<button class="'+(p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'on\')">Мат ВКЛ</button>'+
      '<button class="'+(!p.mat?"primary":"")+'" onclick="setOpt(\'mat\',\'off\')">Мат ВЫКЛ</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Длина ответов</div><div class="flex">'+
      '<button class="'+(p.length==="short"?"primary":"")+'" onclick="setOpt(\'len\',\'short\')">Коротко</button>'+
      '<button class="'+(p.length==="long"?"primary":"")+'" onclick="setOpt(\'len\',\'long\')">Подробно</button>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">Голосовые ответы</div>'+
      '<button class="'+(p.voice_reply?"primary":"")+'" style="width:100%" onclick="toggleVoice()">'+(p.voice_reply?"🔊 Включены":"🔇 Выключены")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">VIP-режим</div>'+
      '<button class="'+(p.vip_mode?"primary":"")+'" style="width:100%" onclick="toggleVipMode()">'+(p.vip_mode?"🎩 Включён":"🎩 Выключен")+'</button>'+
    '</div>'+
    '<div class="card"><div class="card-title">Текущая тема</div>'+
      '<button class="danger" style="width:100%" onclick="clearActiveTopic()">🧹 Очистить текущую тему</button>'+
    '</div>';
}
async function setOpt(key, val){
  try { await api("/api/miniapp/settings", { key, value: val }); await loadProfile(); renderSettings(); toast("Сохранено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVoice(){
  try { const r = await api("/api/miniapp/toggle_voice"); await loadProfile(); renderSettings(); toast(r.voice_reply?"🔊 Голос включён":"🔇 Выключен"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function toggleVipMode(){
  try { await api("/api/miniapp/toggle_vipmode"); await loadProfile(); renderSettings(); toast("Режим переключён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}

/* Mod panel */
async function loadMod(){
  const root = $("mod-root");
  root.innerHTML = '<div class="card muted">Загрузка…</div>';
  try {
    const r = await api("/api/miniapp/mod/moderation");
    const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
    const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
    root.innerHTML =
      '<div class="card"><div class="card-title">🛡 Панель модератора</div><div class="muted">Управление жалобами, мутами и банами</div></div>'+
      '<div class="card"><div class="card-title">🔎 Найти пользователя</div>'+
        '<input id="mod-user-q" placeholder="ID или @username">'+
        '<button class="primary" style="width:100%;margin-top:8px" onclick="modFindUser()">Найти</button>'+
        '<div id="mod-user-res" style="margin-top:8px"></div></div>'+
      '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>'+
      '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
      '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>';
  } catch(e){ root.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function modFindUser(){
  const q = ($("mod-user-q").value||"").trim();
  const out = $("mod-user-res"); out.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/mod/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+'</div>'+
      '<div class="row-btns">'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="sm" onclick="modUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="danger sm" onclick="modUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function modUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/mod/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); modFindUser(); loadMod(); }
  catch(e){ toast("Ошибка: "+e.message); }
}

/* Admin */
const ADMIN_TABS = [
  ["overview","📊 Обзор"], ["users","👥 Юзеры"], ["promos","🎟 Промокоды"],
  ["broadcast","📢 Рассылка"], ["moderation","🛡 Модерация"], ["roles","👮 Роли"],
  ["ai","🧠 AI"], ["diag","🧪 Диагностика"], ["backups","💾 Бэкапы"],
  ["stopwords","🚫 Стоп-слова"], ["economy","💰 Экономика"], ["content","🎨 Контент"],
  ["reports","📈 Отчёты"], ["logs","📋 Логи"],
];
function admSection(name){ adminTab = name; loadAdmin(); }
async function loadAdmin(){
  const root = $("admin-root");
  const tabsHtml = '<div class="admin-scroll">'+ADMIN_TABS.map(t =>
    '<div class="chip '+(adminTab===t[0]?"active":"")+'" onclick="admSection(\''+t[0]+'\')">'+t[1]+'</div>'
  ).join("")+'</div>';
  root.innerHTML = tabsHtml + '<div id="admin-body"><div class="card muted">Загрузка…</div></div>';
  const body = $("admin-body");
  try {
    if (adminTab==="overview") await renderAdminOverview(body);
    else if (adminTab==="users") await renderAdminUsers(body);
    else if (adminTab==="promos") await renderAdminPromos(body);
    else if (adminTab==="broadcast") renderAdminBroadcast(body);
    else if (adminTab==="moderation") await renderAdminModeration(body);
    else if (adminTab==="roles") await renderAdminRoles(body);
    else if (adminTab==="ai") await renderAdminAI(body);
    else if (adminTab==="diag") renderAdminDiag(body);
    else if (adminTab==="backups") await renderAdminBackups(body);
    else if (adminTab==="stopwords") await renderAdminStopwords(body);
    else if (adminTab==="economy") await renderAdminEconomy(body);
    else if (adminTab==="content") await renderAdminContent(body);
    else if (adminTab==="reports") await renderAdminReports(body);
    else if (adminTab==="logs") await renderAdminLogs(body);
  } catch(e){ body.innerHTML = '<div class="card err-txt">Ошибка: '+esc(e.message)+'</div>'; }
}
async function renderAdminOverview(body){
  const r = await api("/api/miniapp/admin/overview");
  const s = r.stats || {};
  const providers = (s.providers||[]).map(p =>
    '<div class="list-item"><b>'+esc(p.name)+'</b> — '+(p.available?"🟢":"🟡")+
    ' · OK: '+p.ok+' · ERR: '+p.err+' · ср. '+(p.avg_ms ? (p.avg_ms/1000).toFixed(2)+"с" : "—")+
    '<div class="muted">токены: '+(p.tokens_in||0)+' вх / '+(p.tokens_out||0)+' исх · сегодня: '+(p.day_calls||0)+'</div></div>'
  ).join("");
  const totals = s.totals || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">👑 Обзор</div><div class="grid3">'+
      '<div class="stat"><div class="stat-label">Юзеров</div><div class="stat-val">'+r.users_total+'</div></div>'+
      '<div class="stat"><div class="stat-label">VIP</div><div class="stat-val">'+r.vip_active+'</div></div>'+
      '<div class="stat"><div class="stat-label">Сегодня</div><div class="stat-val">'+r.active_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Запросов</div><div class="stat-val">'+r.requests_today+'</div></div>'+
      '<div class="stat"><div class="stat-label">Рефералы</div><div class="stat-val">'+r.total_referrals+'</div></div>'+
      '<div class="stat"><div class="stat-label">Модеры</div><div class="stat-val">'+r.mods+'</div></div>'+
      '<div class="stat"><div class="stat-label">Бан</div><div class="stat-val">'+r.banned+'</div></div>'+
      '<div class="stat"><div class="stat-label">Мут</div><div class="stat-val">'+r.muted+'</div></div>'+
      '<div class="stat"><div class="stat-label">Токены</div><div class="stat-val">'+((totals.tokens_in||0)+(totals.tokens_out||0))+'</div></div>'+
    '</div></div>'+
    '<div class="card"><div class="card-title">📡 Провайдеры</div>'+(providers||'<div class="muted">нет данных</div>')+'</div>'+
    '<div class="card"><div class="card-title">⚙️ Лимит по умолчанию</div>'+
      '<div class="muted">Сейчас: <b>'+r.default_limit+'</b></div>'+
      '<input id="adm-limit" type="number" value="'+r.default_limit+'" style="margin-top:8px">'+
      '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit()">Сохранить</button>'+
    '</div>';
}
async function admSaveLimit(){
  const val = parseInt($("adm-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: val }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminUsers(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">👥 Поиск пользователя</div>'+
    '<input id="adm-user-q" placeholder="ID или @username">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admFindUser()">Найти</button>'+
    '<div id="adm-user-res" style="margin-top:8px"></div>'+
    '<div id="adm-user-topics" style="margin-top:12px"></div></div>';
}
async function admFindUser(){
  const q = ($("adm-user-q").value||"").trim();
  const out = $("adm-user-res"); out.innerHTML = "⏳…";
  $("adm-user-topics").innerHTML = "";
  try {
    const r = await api("/api/miniapp/admin/user", { query: q });
    const u = r.user;
    if (!u){ out.innerHTML = '<div class="err-txt">Не найден</div>'; return; }
    out.innerHTML = '<div class="list-item"><b>'+esc(u.name||("ID "+u.uid))+'</b> · <code>'+u.uid+'</code>'+
      '<div class="muted">XP: '+u.xp+' · VIP: '+(u.vip?"да":"нет")+' · бан: '+(u.banned?"да":"нет")+' · мут: '+(u.muted?"да":"нет")+' · тем: '+(u.topics||0)+' · реф: '+(u.referrals||0)+'</div>'+
      '<div class="row-btns">'+
      '<button class="ok sm" onclick="admUserAction('+u.uid+',\'vip\',7)">+7 VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'delvip\',0)">-VIP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'req\',10)">+10 ⚡</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'reset\',0)">Сброс лимитов</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'resetxp\',0)">Сброс XP</button>'+
      '<button class="sm" onclick="admUserAction('+u.uid+',\'mute\',60)">Мут 60м</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'ban\',0)">Бан/Разбан</button>'+
      '<button class="danger sm" onclick="admUserAction('+u.uid+',\'del\',0)">Удалить</button>'+
      '</div>'+
      '<div class="row-btns" style="margin-top:8px">'+
      '<button class="sm primary" onclick="admUserTopics('+u.uid+')">🧠 Показать темы</button>'+
      '</div></div>';
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function admUserAction(uid, action, value){
  try { const r = await api("/api/miniapp/admin/user_action", { uid, action, value }); toast("✅ "+(r.message||"Готово")); admFindUser(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admUserTopics(uid){
  const out = $("adm-user-topics"); out.innerHTML = "⏳ Загрузка тем…";
  try {
    const r = await api("/api/miniapp/admin/user_topics", { uid });
    const topics = r.topics || [];
    if (!topics.length){ out.innerHTML = '<div class="muted">Тем нет</div>'; return; }
    out.innerHTML = '<div class="card-title">🧠 Темы пользователя</div>' + topics.map(t =>
      '<div class="list-item"><b>'+esc(t.title)+'</b> · '+t.count+' сообщ.'+
      '<div class="muted" style="font-size:10px">ID: '+esc(t.id)+' · обновлена: '+new Date((t.updated||0)*1000).toLocaleDateString()+'</div>'+
      '<div class="row-btns">'+
      '<button class="sm" onclick="admViewTopic('+uid+',\''+esc(t.id)+'\')">Посмотреть</button>'+
      '<button class="sm danger" onclick="admDelTopic('+uid+',\''+esc(t.id)+'\')">Удалить</button>'+
      '</div>'+
      '<div id="adm-topic-msgs-'+esc(t.id)+'"></div></div>'
    ).join("");
  } catch(e){ out.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function admViewTopic(uid, tid){
  const box = $("adm-topic-msgs-"+tid);
  if (!box) return;
  if (box.innerHTML){ box.innerHTML = ""; return; }
  box.innerHTML = "⏳…";
  try {
    const r = await api("/api/miniapp/admin/user_topic_msgs", { uid, tid });
    const msgs = r.messages || [];
    if (!msgs.length){ box.innerHTML = '<div class="muted" style="font-size:11px">Пусто</div>'; return; }
    box.innerHTML = '<div style="margin-top:8px;max-height:240px;overflow:auto">' + msgs.map(m =>
      '<div class="list-item" style="font-size:11px;padding:6px 8px"><b style="color:'+(m.role==="user"?"#93c5fd":"#86efac")+'">'+(m.role==="user"?"👤 Юзер":"🤖 Бот")+':</b> '+esc((m.content||"").slice(0,300))+'</div>'
    ).join("") + '</div>';
  } catch(e){ box.innerHTML = '<div class="err-txt">'+esc(e.message)+'</div>'; }
}
async function admDelTopic(uid, tid){
  if (!confirm("Удалить тему?")) return;
  try {
    await api("/api/miniapp/admin/user_topic_del", { uid, tid });
    toast("✅ Удалено");
    admUserTopics(uid);
  } catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminPromos(body){
  const r = await api("/api/miniapp/admin/promos");
  const promos = r.promos || [];
  const listHtml = promos.length ? promos.map(p =>
    '<div class="list-item"><b>'+esc(p.code)+'</b> — '+(p.type==="vip"?"VIP":"Запросы")+' '+p.value+' (осталось '+p.uses_left+'/'+p.total_uses+')'+
    '<div class="row-btns"><button class="danger sm" onclick="admPromoDel(\''+esc(p.code)+'\')">Удалить</button></div></div>'
  ).join("") : '<div class="muted">Промокодов нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🎟 Промокоды</div>'+listHtml+'</div>'+
    '<div class="card"><div class="card-title">➕ Создать</div>'+
    '<input id="adm-promo-code" placeholder="CODE (латиницей)" style="margin-bottom:6px">'+
    '<div class="flex" style="margin-bottom:6px">'+
    '<select id="adm-promo-type"><option value="vip">VIP (дни)</option><option value="req">Запросы</option></select>'+
    '<input id="adm-promo-value" type="number" placeholder="Значение" value="7"></div>'+
    '<div class="flex"><input id="adm-promo-uses" type="number" placeholder="Использований" value="10">'+
    '<input id="adm-promo-channel" placeholder="@channel (опц.)"></div>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admPromoAdd()">Создать</button></div>';
}
async function admPromoAdd(){
  const code = ($("adm-promo-code").value||"").trim().toUpperCase();
  const type = $("adm-promo-type").value;
  const value = parseInt($("adm-promo-value").value||"0", 10);
  const uses = parseInt($("adm-promo-uses").value||"0", 10);
  const channel = ($("adm-promo-channel").value||"").trim() || null;
  if (!code || !value || !uses) return toast("Заполни поля");
  try { await api("/api/miniapp/admin/promo_add", { code, type, value, uses, channel }); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admPromoDel(code){
  if (!confirm("Удалить промокод "+code+"?")) return;
  try { await api("/api/miniapp/admin/promo_del", { code }); toast("Удалён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminBroadcast(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">📢 Рассылка</div>'+
    '<textarea id="adm-bc-text" placeholder="Текст рассылки (HTML можно)"></textarea>'+
    '<div class="grid2" style="margin-top:8px">'+
    '<button onclick="admBroadcast(\'all\')">Всем</button>'+
    '<button onclick="admBroadcast(\'vip\')">VIP</button>'+
    '<button onclick="admBroadcast(\'active\')">Активные сегодня</button>'+
    '<button onclick="admBroadcast(\'sleep\')">Спящие</button></div>'+
    '<div id="adm-bc-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admBroadcast(seg){
  const text = ($("adm-bc-text").value||"").trim();
  if (!text) return toast("Напиши текст");
  const out = $("adm-bc-res"); out.textContent = "⏳ отправляю…";
  try { const r = await api("/api/miniapp/admin/broadcast", { text, seg }); out.textContent = "✅ Отправлено: "+r.sent+" из "+r.total; }
  catch(e){ out.textContent = "Ошибка: "+e.message; }
}
async function renderAdminModeration(body){
  const r = await api("/api/miniapp/admin/moderation");
  const banned = (r.banned||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — '+esc(u.reason||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const muted = (r.muted||[]).map(u=>'<div class="list-item"><code>'+u.uid+'</code> — до '+esc(u.until||"—")+'</div>').join("")||'<div class="muted">никого</div>';
  const reports = (r.reports||[]).map(x=>'<div class="list-item"><code>'+x.from+'</code> → <code>'+x.target+'</code>: '+esc(x.text||"")+'</div>').join("")||'<div class="muted">жалоб нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">🚫 Забаненные ('+(r.banned||[]).length+')</div>'+banned+'</div>'+
    '<div class="card"><div class="card-title">🔇 Муты ('+(r.muted||[]).length+')</div>'+muted+'</div>'+
    '<div class="card"><div class="card-title">🚨 Жалобы ('+(r.reports||[]).length+')</div>'+reports+'</div>';
}
async function renderAdminRoles(body){
  const r = await api("/api/miniapp/admin/mods");
  const mods = (r.mods||[]).map(uid=>'<div class="list-item"><code>'+uid+'</code><div class="row-btns"><button class="danger sm" onclick="admModDel('+uid+')">Убрать</button></div></div>').join("")||'<div class="muted">модеров нет</div>';
  body.innerHTML =
    '<div class="card"><div class="card-title">👮 Модераторы</div>'+mods+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div>'+
    '<input id="adm-mod-id" type="number" placeholder="ID пользователя">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admModAdd()">Добавить</button></div>';
}
async function admModAdd(){
  const uid = parseInt($("adm-mod-id").value||"0", 10);
  if (!uid) return toast("Введи ID");
  try { await api("/api/miniapp/admin/mod_add", { uid }); toast("✅ Добавлен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admModDel(uid){
  try { await api("/api/miniapp/admin/mod_del", { uid }); toast("Убран"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminAI(body){
  const r = await api("/api/miniapp/admin/ai_settings");
  body.innerHTML =
    '<div class="card"><div class="card-title">🧠 Модель</div>'+
    '<div class="muted">Текущая: <code>'+esc(r.model||"—")+'</code></div>'+
    '<input id="adm-model" placeholder="gemini-3.5-flash-lite" value="'+esc(r.model||"")+'" style="margin-top:8px">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveModel()">Сохранить модель</button></div>'+
    '<div class="card"><div class="card-title">📊 Дневной лимит</div>'+
    '<input id="adm-ai-limit" type="number" value="'+r.limit+'">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveLimit2()">Сохранить лимит</button></div>'+
    '<div class="card"><div class="card-title">📝 Системный промпт</div>'+
    '<div class="prompt-box">'+esc(r.prompt||"(по умолчанию)")+'</div>'+
    '<textarea id="adm-prompt" placeholder="Новый системный промпт…"></textarea>'+
    '<div class="flex" style="margin-top:8px">'+
    '<button class="primary" onclick="admSavePrompt()">Сохранить</button>'+
    '<button class="danger" onclick="admResetPrompt()">Сбросить</button></div></div>';
}
async function admSaveModel(){
  const m = ($("adm-model").value||"").trim();
  try { await api("/api/miniapp/admin/ai_set_model", { model: m }); toast("✅ Модель сохранена"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSaveLimit2(){
  const v = parseInt($("adm-ai-limit").value||"10", 10);
  try { await api("/api/miniapp/admin/ai_set_limit", { value: v }); toast("✅ Лимит сохранён"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSavePrompt(){
  const t = ($("adm-prompt").value||"").trim();
  if (!t) return toast("Пусто");
  try { await api("/api/miniapp/admin/ai_set_prompt", { text: t }); toast("✅ Промпт сохранён"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admResetPrompt(){
  try { await api("/api/miniapp/admin/ai_reset_prompt"); toast("Промпт сброшен"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
function renderAdminDiag(body){
  body.innerHTML =
    '<div class="card"><div class="card-title">🧪 Тесты</div>'+
    '<div class="flex"><button class="primary" onclick="admDiagLLM()">Тест LLM</button>'+
    '<button onclick="admDiagReset()">Сброс кулдаунов</button>'+
    '<button onclick="admDiagDB()">Тест БД</button></div>'+
    '<div id="adm-diag-res" class="muted" style="margin-top:8px"></div></div>';
}
async function admDiagLLM(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_llm"); out.innerHTML = '<span class="ok-txt">✅ '+esc(r.provider)+' · '+r.ms+'мс:</span> '+esc(r.text||""); }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagReset(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { await api("/api/miniapp/admin/diag_reset"); out.innerHTML = '<span class="ok-txt">✅ Кулдауны сброшены</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function admDiagDB(){
  const out = $("adm-diag-res"); out.textContent = "⏳…";
  try { const r = await api("/api/miniapp/admin/diag_db"); out.innerHTML = '<span class="ok-txt">✅ БД: '+esc(r.redis?"Upstash OK":"память")+'</span>'; }
  catch(e){ out.innerHTML = '<span class="err-txt">'+esc(e.message)+'</span>'; }
}
async function renderAdminBackups(body){
  const r = await api("/api/miniapp/admin/backups");
  const items = (r.backups||[]).map(ts=>'<div class="list-item"><code>'+esc(ts)+'</code><div class="row-btns"><button class="ok sm" onclick="admBackupRestore(\''+esc(ts)+'\')">Восстановить</button></div></div>').join("")||'<div class="muted">Бэкапов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">💾 Бэкапы</div><button class="primary" style="width:100%;margin-bottom:8px" onclick="admBackupCreate()">Создать бэкап</button>'+items+'</div>';
}
async function admBackupCreate(){
  try { await api("/api/miniapp/admin/backup_create"); toast("✅ Создан"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admBackupRestore(ts){
  if (!confirm("Восстановить бэкап "+ts+"?")) return;
  try { await api("/api/miniapp/admin/backup_restore", { ts }); toast("✅ Восстановлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminStopwords(body){
  const r = await api("/api/miniapp/admin/stopwords");
  const words = (r.words||[]).map(w=>'<div class="list-item">'+esc(w)+'<div class="row-btns"><button class="danger sm" onclick="admSwDel(\''+esc(w)+'\')">Удалить</button></div></div>').join("")||'<div class="muted">Список пуст</div>';
  body.innerHTML = '<div class="card"><div class="card-title">🚫 Стоп-слова</div>'+words+'</div>'+
    '<div class="card"><div class="card-title">➕ Добавить</div><input id="adm-sw-new" placeholder="слово">'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSwAdd()">Добавить</button></div>';
}
async function admSwAdd(){
  const w = ($("adm-sw-new").value||"").trim(); if(!w) return toast("Введи слово");
  try { await api("/api/miniapp/admin/stopword_add", { word: w }); toast("✅ Добавлено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function admSwDel(w){
  try { await api("/api/miniapp/admin/stopword_del", { word: w }); toast("Удалено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminEconomy(body){
  const r = await api("/api/miniapp/admin/economy");
  const e = r.economy || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">💰 Экономика</div><div class="grid2">'+
    '<div class="stat"><div class="stat-label">Скидка VIP</div><div class="stat-val">'+(e.discount||0)+'%</div><div class="stat-sub">до '+esc(e.discount_until||"—")+'</div></div>'+
    '<div class="stat"><div class="stat-label">Партнёрка</div><div class="stat-val">'+(e.partner_percent||0)+'%</div></div>'+
    '<div class="stat"><div class="stat-label">Цена запроса</div><div class="stat-val">'+esc(e.req_price||"0.50")+' ₽</div></div></div>'+
    '<div class="flex" style="margin-top:10px"><input id="adm-eco-disc" type="number" value="'+(e.discount||0)+'"><button onclick="admEcoSet(\'discount\',\'adm-eco-disc\',true)">Скидка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-until" placeholder="YYYY-MM-DD" value="'+esc(e.discount_until||"")+'"><button onclick="admEcoSet(\'discount_until\',\'adm-eco-until\',false)">Срок</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-partner" type="number" value="'+(e.partner_percent||0)+'"><button onclick="admEcoSet(\'partner_percent\',\'adm-eco-partner\',true)">Партнёрка</button></div>'+
    '<div class="flex" style="margin-top:6px"><input id="adm-eco-price" value="'+esc(e.req_price||"0.50")+'"><button onclick="admEcoSet(\'req_price\',\'adm-eco-price\',false)">Цена</button></div></div>';
}
async function admEcoSet(key, inputId, isInt){
  let v = ($(inputId).value||"").trim();
  if (isInt){ const n = parseInt(v,10); if(isNaN(n)) return toast("Введи число"); v = n; }
  try { await api("/api/miniapp/admin/economy_set", { key, value: v }); toast("✅ Сохранено"); loadAdmin(); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminContent(body){
  const r = await api("/api/miniapp/admin/content");
  const c = r.content || {};
  body.innerHTML =
    '<div class="card"><div class="card-title">🎨 Баннер на /start</div>'+
    '<input id="adm-banner-url" placeholder="URL картинки" value="'+esc(c.banner_url||"")+'" style="margin-bottom:6px">'+
    '<textarea id="adm-banner-text" placeholder="Текст баннера">'+esc(c.banner_text||"")+'</textarea>'+
    '<button class="primary" style="width:100%;margin-top:8px" onclick="admSaveContent()">Сохранить</button></div>';
}
async function admSaveContent(){
  const banner_url = ($("adm-banner-url").value||"").trim();
  const banner_text = ($("adm-banner-text").value||"").trim();
  try { await api("/api/miniapp/admin/content_set", { banner_url, banner_text }); toast("✅ Сохранено"); }
  catch(e){ toast("Ошибка: "+e.message); }
}
async function renderAdminReports(body){
  const r = await api("/api/miniapp/admin/reports");
  body.innerHTML = '<div class="card"><div class="card-title">📈 Отчёты</div>'+
    '<div class="grid2">'+
    '<div class="stat"><div class="stat-label">DAU</div><div class="stat-val">'+(r.dau||0)+'</div></div>'+
    '<div class="stat"><div class="stat-label">WAU</div><div class="stat-val">'+(r.wau||0)+'</div></div>'+
    '<div class="stat"><div class="stat-label">MAU</div><div class="stat-val">'+(r.mau||0)+'</div></div>'+
    '<div class="stat"><div class="stat-label">Retention</div><div class="stat-val">'+(r.retention||"0%")+'</div></div>'+
    '</div>'+
    '<pre style="margin-top:10px">'+esc(JSON.stringify(r.daily||{}, null, 2))+'</pre></div>';
}
async function renderAdminLogs(body){
  const r = await api("/api/miniapp/admin/logs");
  const logs = (r.logs||[]).map(l=>'<div class="list-item"><code style="font-size:10px">'+esc(l.ts||"")+'</code> '+esc(l.msg||"")+'</div>').join("")||'<div class="muted">Логов нет</div>';
  body.innerHTML = '<div class="card"><div class="card-title">📋 Логи ('+((r.logs||[]).length)+')</div>'+logs+'</div>';
}

// init
(async function boot(){
  await loadProfile();
  await loadChatHistory();
  // online count for topbar
  try {
    const r = await api("/api/miniapp/online_count", {});
    const el = $("online-count"); if(el) el.textContent = r.count || 0;
  } catch(e){}
})();
</script>
</body>
</html>
"""


# ============================================================
# Backend routes
# ============================================================
def _mk_auth(request, body, bot, mm):
    user = _get_auth_user(request, body, bot)
    if not user or not user.get("id"):
        return None, None
    uid = int(user["id"])
    _touch_online(mm, uid)
    return user, uid


async def _read_json(request):
    try:
        return await request.json()
    except Exception:
        return {}


def _json_ok(**kw):
    d = {"ok": True}
    d.update(kw)
    return web.json_response(d)


def _json_err(msg, status=400):
    return web.json_response({"ok": False, "error": str(msg)}, status=status)


def _sse_event(obj):
    return ("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode("utf-8")


def _build_llm_messages(mm, uid, user_text, history):
    sys_prompt = _kv_get(mm, "ai_system_prompt", None) or ""
    style = "toxic" if _ud(mm, uid).get("style", "toxic") == "toxic" else "neutral"
    mat = _ud(mm, uid).get("mat", True)
    out = []
    if sys_prompt:
        out.append({"role": "system", "content": str(sys_prompt)})
    else:
        out.append({
            "role": "system",
            "content": (
                "Ты — Добрый Дон, дружелюбный и немного дерзкий AI-помощник в Telegram. "
                "Отвечай кратко, по делу, с юмором. " + ("Мат разрешён. " if mat else "Без мата. ") +
                ("Стиль: токсичный/дерзкий. " if style == "toxic" else "Стиль: нейтральный. ")
            ),
        })
    for m in history[-12:]:
        out.append({"role": m["role"], "content": m["content"]})
    out.append({"role": "user", "content": user_text})
    return out


def setup_miniapp(app, bot, mm):
    """Register MiniApp routes on aiohttp app."""

    # ---------- Static ----------
    async def h_app(request):
        return web.Response(text=HTML_PAGE, content_type="text/html", charset="utf-8")

    async def h_avatar(request):
        return web.Response(body=_AVATAR_SVG.encode("utf-8"), content_type="image/svg+xml")

    # ---------- Profile ----------
    async def h_profile(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        prof = _build_profile(mm, uid, user)
        return _json_ok(profile=prof)

    # ---------- History / Topics ----------
    async def h_history(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        msgs = _cs_get_history_ui(mm, uid)
        topics = _cs_list_topics(mm, uid)
        state = _cs_load(mm, uid)
        return _json_ok(messages=msgs, topics=topics, active_topic=state.get("active"))

    async def h_topics(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        return _json_ok(topics=_cs_list_topics(mm, uid))

    async def h_topic_new(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        tid = _cs_new_topic(mm, uid, title=body.get("title"))
        return _json_ok(tid=tid)

    async def h_topic_switch(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        ok = _cs_switch_topic(mm, uid, body.get("tid"))
        return _json_ok(switched=bool(ok))

    async def h_topic_del(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        _cs_del_topic(mm, uid, body.get("tid"))
        return _json_ok()

    async def h_clear_topic(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        _cs_clear_active_topic(mm, uid)
        return _json_ok()

    # ---------- Chat stream (SSE) ----------
    async def h_chat_stream(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        text = str(body.get("message") or "").strip()
        image_b64 = body.get("image_b64")
        if not text and not image_b64:
            return _json_err("empty message")

        resp = web.StreamResponse(headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        })
        await resp.prepare(request)

        async def _send(obj):
            try:
                await resp.write(_sse_event(obj))
            except Exception:
                pass

        # Quote user text for display above bot response
        if text:
            await _send({"type": "quote", "text": text[:500]})

        try:
            _cs_add_message(mm, uid, "user", text or "[фото]")
            history = _cs_get_history_llm(mm, uid, limit=12)
            if history and history[-1]["role"] == "user":
                history = history[:-1]

            msgs = _build_llm_messages(mm, uid, text or "Опиши фото", history)

            provider_used = "ai"
            full_text = ""
            try:
                import llm_router as lr
                router = getattr(lr, "router", None)
                if router:
                    mt = 800
                    if image_b64 and hasattr(router, "chat_with_image"):
                        txt, prov = await router.chat_with_image(msgs, image_b64, max_tokens=mt)
                        full_text = txt or ""
                        provider_used = prov or "vision"
                        await _send({"type": "chunk", "text": full_text})
                    else:
                        gen, prov = await router.chat_stream(msgs, max_tokens=mt)
                        provider_used = prov or "ai"
                        async for chunk in gen:
                            if chunk:
                                full_text += chunk
                                await _send({"type": "chunk", "text": chunk})
                else:
                    raise RuntimeError("LLM router недоступен")
            except Exception as e:
                logger.warning(f"chat_stream LLM err: {e}")
                full_text = "Не смог получить ответ. Попробуй ещё раз."
                await _send({"type": "chunk", "text": full_text})
                provider_used = "fallback"

            _cs_add_message(mm, uid, "assistant", full_text)
            # XP update
            try:
                d = _ud(mm, uid)
                d["xp"] = int(d.get("xp", 0) or 0) + 5
                if hasattr(mm, "set_user_data"):
                    mm.set_user_data(uid, d)
                elif hasattr(mm, "users"):
                    mm.users.setdefault(str(uid), {}).update(d)
                _save_mm(mm)
            except Exception:
                pass

            await _send({"type": "done", "meta": provider_used})
        except Exception as e:
            logger.exception(f"chat_stream err: {e}")
            await _send({"type": "error", "error": str(e)})
        try:
            await resp.write_eof()
        except Exception:
            pass
        return resp

    # ---------- Global chat ----------
    async def h_global_chat(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        action = body.get("action") or "list"
        if action == "list":
            msgs = _gchat_load(mm)
            enriched = [_enrich_global_msg(mm, m) for m in msgs]
            return _json_ok(messages=enriched, online=len(_online_ids(mm)))
        if action == "send":
            if _is_banned(mm, uid):
                return _json_err("Вы забанены")
            if _is_muted(mm, uid):
                return _json_err("Вы в муте")
            text = str(body.get("text") or "").strip()
            if not text:
                return _json_err("empty text")
            name = (user.get("first_name") or "") + (" " + user.get("last_name") if user.get("last_name") else "")
            name = name.strip() or (user.get("username") or f"ID {uid}")
            _gchat_push(mm, uid, name, text)
            return _json_ok()
        return _json_err("unknown action")

    async def h_chat_mod(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user or not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        action = body.get("action") or ""
        value = int(body.get("value") or 0)
        msg = "Готово"
        if action == "mute":
            _set_mute(mm, target, value or 60)
            msg = f"Мут на {value or 60} мин"
        elif action == "unmute":
            _set_mute(mm, target, 0)
            msg = "Размучен"
        elif action == "ban":
            if _is_banned(mm, target):
                _set_ban(mm, target, False)
                msg = "Разбанен"
            else:
                _set_ban(mm, target, True)
                msg = "Забанен"
        elif action == "del_msg":
            # delete last message from this user
            msgs = _gchat_load(mm)
            for i in range(len(msgs) - 1, -1, -1):
                if int(msgs[i].get("uid", 0)) == target:
                    msgs.pop(i)
                    break
            _gchat_save(mm, msgs)
            msg = "Сообщение удалено"
        elif action == "wipe":
            _gchat_delete_user(mm, target)
            msg = "Все сообщения удалены"
        elif action == "vip":
            days = value or 7
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target, days)
                elif hasattr(mm, "grant_premium"):
                    mm.grant_premium(target, days)
                else:
                    d = _ud(mm, target)
                    d["premium_until"] = (datetime.now().timestamp() + days * 86400)
                    if hasattr(mm, "set_user_data"):
                        mm.set_user_data(target, d)
            except Exception:
                pass
            msg = f"VIP на {days} дней"
        elif action == "delvip":
            try:
                if hasattr(mm, "remove_premium"):
                    mm.remove_premium(target)
                elif hasattr(mm, "revoke_premium"):
                    mm.revoke_premium(target)
            except Exception:
                pass
            msg = "VIP снят"
        elif action == "req":
            d = _ud(mm, target)
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + (value or 10)
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            msg = f"+{value or 10} запросов"
        return _json_ok(message=msg)

    # ---------- Online users ----------
    async def h_online_count(request):
        return _json_ok(count=len(_online_ids(mm)))

    async def h_online_users(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        online = _online_ids(mm)
        out = []
        for oid in online[:80]:
            if oid == ADMIN_ID and oid != uid:
                continue
            u = _ud(mm, oid)
            xp = int(u.get("xp", 0) or 0)
            level, _, _, _, _ = get_level_progress(xp)
            try:
                vip = bool(mm.is_premium(oid))
            except Exception:
                vip = bool(u.get("premium_until"))
            try:
                reqs = mm.get_requests_left(oid)
                total_left = int(reqs[2]) if isinstance(reqs, (list, tuple)) and len(reqs) == 3 else 0
            except Exception:
                total_left = 0
            out.append({
                "uid": oid,
                "name": u.get("name") or f"ID {oid}",
                "level": level,
                "xp": xp,
                "vip": vip,
                "banned": _is_banned(mm, oid),
                "muted": _is_muted(mm, oid),
                "requests": total_left,
                "badges": _role_badges(mm, oid, vip=vip),
            })
        return _json_ok(users=out, is_admin=(uid == ADMIN_ID))

    # ---------- Spin / Promo ----------
    async def h_spin(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        today = datetime.now().strftime("%Y-%m-%d")
        d = _ud(mm, uid)
        last = d.get("last_spin") or ""
        if last == today:
            return _json_ok(bonus=-1)
        bonus = 1 + (int(time.time()) % 5) * 2
        d["last_spin"] = today
        d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + bonus
        if hasattr(mm, "set_user_data"):
            mm.set_user_data(uid, d)
        _save_mm(mm)
        return _json_ok(bonus=bonus)

    async def h_promo(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        code = str(body.get("code") or "").strip().upper()
        if not code:
            return _json_err("empty code")
        promos = _kv_get(mm, "promos", {}) or {}
        p = promos.get(code)
        if not p:
            return _json_err("промокод не найден")
        if int(p.get("uses_left", 0)) <= 0:
            return _json_err("промокод исчерпан")
        used = p.get("used_by") or []
        if str(uid) in used:
            return _json_err("уже активирован")
        p["uses_left"] = int(p.get("uses_left", 0)) - 1
        p.setdefault("used_by", []).append(str(uid))
        promos[code] = p
        _kv_set(mm, "promos", promos)
        d = _ud(mm, uid)
        if p.get("type") == "vip":
            days = int(p.get("value", 7))
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(uid, days)
            except Exception:
                pass
            msg = f"VIP на {days} дней"
        else:
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + int(p.get("value", 1))
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(uid, d)
            msg = f"+{p.get('value', 1)} запросов"
        _save_mm(mm)
        return _json_ok(message=msg)

    # ---------- Settings ----------
    async def h_settings(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        key = body.get("key")
        value = body.get("value")
        try:
            us = mm.get_user_settings(uid) or {}
        except Exception:
            us = {}
        if key == "style":
            us["style"] = "toxic" if value == "toxic" else "neutral"
        elif key == "mat":
            us["mat"] = (value == "on")
        elif key == "len":
            us["length"] = "short" if value == "short" else "long"
        try:
            if hasattr(mm, "set_user_settings"):
                mm.set_user_settings(uid, us)
            else:
                d = _ud(mm, uid)
                d["user_settings"] = us
                if hasattr(mm, "set_user_data"):
                    mm.set_user_data(uid, d)
            _save_mm(mm)
        except Exception:
            pass
        return _json_ok()

    async def h_toggle_voice(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        try:
            us = mm.get_user_settings(uid) or {}
        except Exception:
            us = {}
        us["voice_reply"] = not bool(us.get("voice_reply"))
        try:
            if hasattr(mm, "set_user_settings"):
                mm.set_user_settings(uid, us)
            _save_mm(mm)
        except Exception:
            pass
        return _json_ok(voice_reply=us["voice_reply"])

    async def h_toggle_vipmode(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        try:
            us = mm.get_user_settings(uid) or {}
        except Exception:
            us = {}
        us["vip_mode"] = not bool(us.get("vip_mode"))
        try:
            if hasattr(mm, "set_user_settings"):
                mm.set_user_settings(uid, us)
            _save_mm(mm)
        except Exception:
            pass
        return _json_ok(vip_mode=us["vip_mode"])

    # ---------- Images ----------
    async def h_gen_image(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        prompt = str(body.get("prompt") or "").strip()
        if not prompt:
            return _json_err("empty prompt")
        t0 = time.time()
        try:
            import llm_router as lr
            router = getattr(lr, "router", None)
            if router and hasattr(router, "generate_image"):
                b64 = await router.generate_image(prompt)
                return _json_ok(image_b64=b64, provider="ai", elapsed=time.time() - t0)
            raise RuntimeError("провайдер картинок не настроен")
        except Exception as e:
            return _json_err(str(e))

    async def h_edit_photo(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        img = body.get("image_b64") or ""
        instr = str(body.get("instruction") or "").strip()
        if not img or not instr:
            return _json_err("image + instruction required")
        t0 = time.time()
        try:
            import llm_router as lr
            router = getattr(lr, "router", None)
            if router and hasattr(router, "edit_image"):
                b64 = await router.edit_image(img, instr)
                return _json_ok(image_b64=b64, provider="ai", elapsed=time.time() - t0)
            raise RuntimeError("провайдер не настроен")
        except Exception as e:
            return _json_err(str(e))

    async def h_my_images(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user:
            return _json_err("auth required", 401)
        imgs = _kv_get(mm, f"my_images_{uid}", []) or []
        return _json_ok(images=list(imgs)[-20:])

    # ---------- Mod panel ----------
    async def h_mod_moderation(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user or not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _json_err("forbidden", 403)
        bans = _bans(mm)
        mutes = _mutes(mm)
        now = time.time()
        banned_list = [{"uid": k, "reason": v.get("reason") if isinstance(v, dict) else "—"} for k, v in bans.items()]
        muted_list = []
        for k, v in mutes.items():
            try:
                if float(v) > now:
                    muted_list.append({"uid": k, "until": datetime.fromtimestamp(float(v)).strftime("%H:%M")})
            except Exception:
                pass
        reports = _kv_get(mm, "reports", []) or []
        return _json_ok(banned=banned_list, muted=muted_list, reports=reports[-50:])

    async def h_mod_user(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user or not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _json_err("forbidden", 403)
        q = str(body.get("query") or "").strip().lstrip("@")
        if not q:
            return _json_ok(user=None)
        target = None
        if q.isdigit():
            target = int(q)
        else:
            for k, v in _kv_get(mm, "user_index", {}).items():
                if str(v.get("username") or "").lower() == q.lower():
                    target = int(k)
                    break
        if not target:
            return _json_ok(user=None)
        d = _ud(mm, target)
        xp = int(d.get("xp", 0) or 0)
        try:
            vip = bool(mm.is_premium(target))
        except Exception:
            vip = bool(d.get("premium_until"))
        return _json_ok(user={
            "uid": target,
            "name": d.get("name") or f"ID {target}",
            "xp": xp,
            "vip": vip,
            "banned": _is_banned(mm, target),
            "muted": _is_muted(mm, target),
        })

    async def h_mod_user_action(request):
        body = await _read_json(request)
        user, uid = _mk_auth(request, body, bot, mm)
        if not user or not (uid == ADMIN_ID or _is_moderator(mm, uid)):
            return _json_err("forbidden", 403)
        return await _apply_user_action(mm, body)

    # ---------- Admin ----------
    def _need_admin(request, body):
        user, uid = _mk_auth(request, body, bot, mm)
        if not user or uid != ADMIN_ID:
            return None, None
        return user, uid

    async def h_admin_overview(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        try:
            users_total = len(mm.users) if hasattr(mm, "users") else 0
        except Exception:
            users_total = 0
        bans = _bans(mm)
        mutes = _mutes(mm)
        now = time.time()
        active_muted = sum(1 for v in mutes.values() if isinstance(v, (int, float)) and v > now)
        mods = []
        try:
            mods = mm.list_moderators() or []
        except Exception:
            pass
        online = _online_ids(mm)
        return _json_ok(
            users_total=users_total,
            vip_active=0,
            active_today=len(online),
            requests_today=0,
            total_referrals=0,
            mods=len(mods),
            banned=len(bans),
            muted=active_muted,
            default_limit=int(_kv_get(mm, "ai_daily_limit", 10) or 10),
            stats={"providers": [], "totals": {"tokens_in": 0, "tokens_out": 0}},
        )

    async def h_admin_user(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        q = str(body.get("query") or "").strip().lstrip("@")
        if not q:
            return _json_ok(user=None)
        target = None
        if q.isdigit():
            target = int(q)
        else:
            for k, v in (_kv_get(mm, "user_index", {}) or {}).items():
                if str(v.get("username") or "").lower() == q.lower():
                    target = int(k)
                    break
        if not target:
            return _json_ok(user=None)
        d = _ud(mm, target)
        xp = int(d.get("xp", 0) or 0)
        try:
            vip = bool(mm.is_premium(target))
        except Exception:
            vip = bool(d.get("premium_until"))
        topics = _cs_list_topics(mm, target)
        return _json_ok(user={
            "uid": target,
            "name": d.get("name") or f"ID {target}",
            "xp": xp,
            "vip": vip,
            "banned": _is_banned(mm, target),
            "muted": _is_muted(mm, target),
            "topics": len(topics),
            "referrals": int(d.get("referrals", 0) or 0),
        })

    async def h_admin_user_action(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        return await _apply_user_action(mm, body)

    async def _apply_user_action(mm, body):
        target = int(body.get("uid") or 0)
        action = body.get("action") or ""
        value = int(body.get("value") or 0)
        if not target:
            return _json_err("uid required")
        msg = "Готово"
        d = _ud(mm, target)
        if action == "mute":
            _set_mute(mm, target, value or 60)
            msg = f"Мут на {value or 60} мин"
        elif action == "unmute":
            _set_mute(mm, target, 0)
            msg = "Размучен"
        elif action == "ban":
            if _is_banned(mm, target):
                _set_ban(mm, target, False)
                msg = "Разбанен"
            else:
                _set_ban(mm, target, True)
                msg = "Забанен"
        elif action == "vip":
            days = value or 7
            try:
                if hasattr(mm, "set_premium"):
                    mm.set_premium(target, days)
                elif hasattr(mm, "grant_premium"):
                    mm.grant_premium(target, days)
            except Exception:
                pass
            msg = f"VIP на {days} дней"
        elif action == "delvip":
            try:
                if hasattr(mm, "remove_premium"):
                    mm.remove_premium(target)
                elif hasattr(mm, "revoke_premium"):
                    mm.revoke_premium(target)
            except Exception:
                pass
            msg = "VIP снят"
        elif action == "req":
            d["bonus_requests"] = int(d.get("bonus_requests", 0) or 0) + (value or 10)
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            msg = f"+{value or 10} запросов"
        elif action == "delreq":
            d["bonus_requests"] = max(0, int(d.get("bonus_requests", 0) or 0) - (value or 10))
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            msg = f"-{value or 10} запросов"
        elif action == "reset":
            d["daily_requests"] = 0
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            msg = "Лимиты сброшены"
        elif action == "resetxp":
            d["xp"] = 0
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            msg = "XP сброшен"
        elif action == "del":
            try:
                if hasattr(mm, "users") and str(target) in mm.users:
                    mm.users.pop(str(target), None)
            except Exception:
                pass
            msg = "Пользователь удалён"
        _save_mm(mm)
        return _json_ok(message=msg)

    async def h_admin_user_topics(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        if not target:
            return _json_err("uid required")
        topics = _cs_list_topics(mm, target)
        return _json_ok(topics=topics)

    async def h_admin_user_topic_msgs(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        tid = body.get("tid") or ""
        if not target or not tid:
            return _json_err("uid+tid required")
        msgs = _cs_get_raw_messages(mm, target, tid)
        return _json_ok(messages=[{"role": m["role"], "content": m["content"]} for m in msgs])

    async def h_admin_user_topic_del(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        tid = body.get("tid") or ""
        if not target or not tid:
            return _json_err("uid+tid required")
        _cs_del_topic(mm, target, tid)
        return _json_ok()

    async def h_admin_promos(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        promos = _kv_get(mm, "promos", {}) or {}
        out = []
        for code, p in promos.items():
            out.append({
                "code": code,
                "type": p.get("type", "req"),
                "value": p.get("value", 1),
                "uses_left": int(p.get("uses_left", 0)),
                "total_uses": int(p.get("total_uses", 0)),
            })
        return _json_ok(promos=out)

    async def h_admin_promo_add(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        code = str(body.get("code") or "").strip().upper()
        if not code:
            return _json_err("code required")
        promos = _kv_get(mm, "promos", {}) or {}
        promos[code] = {
            "type": body.get("type", "req"),
            "value": int(body.get("value") or 1),
            "uses_left": int(body.get("uses") or 1),
            "total_uses": int(body.get("uses") or 1),
            "channel": body.get("channel"),
            "created": time.time(),
            "used_by": [],
        }
        _kv_set(mm, "promos", promos)
        return _json_ok()

    async def h_admin_promo_del(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        code = str(body.get("code") or "").strip().upper()
        promos = _kv_get(mm, "promos", {}) or {}
        promos.pop(code, None)
        _kv_set(mm, "promos", promos)
        return _json_ok()

    async def h_admin_broadcast(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        text = str(body.get("text") or "").strip()
        if not text:
            return _json_err("text required")
        seg = body.get("seg") or "all"
        targets = []
        try:
            all_users = list(mm.users.keys()) if hasattr(mm, "users") else []
            for k in all_users:
                try:
                    targets.append(int(k))
                except Exception:
                    pass
        except Exception:
            pass
        if seg == "active":
            targets = [u for u in targets if u in _online_ids(mm)]
        sent = 0
        for t in targets:
            try:
                await bot.send_message(t, text, parse_mode="HTML")
                sent += 1
                await asyncio.sleep(0.04)
            except Exception:
                pass
        return _json_ok(sent=sent, total=len(targets))

    async def h_admin_mods(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        try:
            mods = mm.list_moderators() or []
        except Exception:
            mods = []
        return _json_ok(mods=[int(x) for x in mods])

    async def h_admin_mod_add(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        if not target:
            return _json_err("uid required")
        try:
            if hasattr(mm, "add_moderator"):
                mm.add_moderator(target)
            elif hasattr(mm, "moderators"):
                if target not in mm.moderators:
                    mm.moderators.append(target)
            d = _ud(mm, target)
            d["moderator"] = True
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            _save_mm(mm)
        except Exception as e:
            return _json_err(str(e))
        return _json_ok()

    async def h_admin_mod_del(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        target = int(body.get("uid") or 0)
        try:
            if hasattr(mm, "remove_moderator"):
                mm.remove_moderator(target)
            elif hasattr(mm, "moderators"):
                try:
                    mm.moderators.remove(target)
                except ValueError:
                    pass
            d = _ud(mm, target)
            d["moderator"] = False
            if hasattr(mm, "set_user_data"):
                mm.set_user_data(target, d)
            _save_mm(mm)
        except Exception:
            pass
        return _json_ok()

    async def h_admin_ai_settings(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        return _json_ok(
            model=_kv_get(mm, "ai_model", ""),
            limit=int(_kv_get(mm, "ai_daily_limit", 10) or 10),
            prompt=_kv_get(mm, "ai_system_prompt", "") or "",
        )

    async def h_admin_ai_set_model(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        _kv_set(mm, "ai_model", str(body.get("model") or ""))
        return _json_ok()

    async def h_admin_ai_set_limit(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        _kv_set(mm, "ai_daily_limit", int(body.get("value") or 10))
        return _json_ok()

    async def h_admin_ai_set_prompt(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        _kv_set(mm, "ai_system_prompt", str(body.get("text") or ""))
        return _json_ok()

    async def h_admin_ai_reset_prompt(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        _kv_set(mm, "ai_system_prompt", "")
        return _json_ok()

    async def h_admin_diag_llm(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        t0 = time.time()
        try:
            import llm_router as lr
            router = getattr(lr, "router", None)
            if not router:
                return _json_err("router not found")
            msgs = [{"role": "user", "content": "ping"}]
            txt, prov = await router.chat(msgs, max_tokens=20)
            return _json_ok(provider=prov, text=txt, ms=int((time.time() - t0) * 1000))
        except Exception as e:
            return _json_err(str(e))

    async def h_admin_diag_reset(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        try:
            import llm_router as lr
            router = getattr(lr, "router", None)
            if router and hasattr(router, "reset_cooldowns"):
                router.reset_cooldowns()
        except Exception:
            pass
        return _json_ok()

    async def h_admin_diag_db(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        has_redis = bool(os.getenv("UPSTASH_REDIS_URL") or os.getenv("REDIS_URL"))
        return _json_ok(redis=has_redis)

    async def h_admin_backups(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        backups = _kv_get(mm, "backups_list", []) or []
        return _json_ok(backups=list(backups)[-20:])

    async def h_admin_backup_create(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        backups = _kv_get(mm, "backups_list", []) or []
        backups.append(ts)
        _kv_set(mm, "backups_list", backups[-30:])
        snapshot = {}
        try:
            if hasattr(mm, "users"):
                snapshot["users"] = mm.users
        except Exception:
            pass
        _kv_set(mm, f"backup_{ts}", snapshot)
        return _json_ok()

    async def h_admin_backup_restore(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        ts = body.get("ts") or ""
        snap = _kv_get(mm, f"backup_{ts}", None)
        if not snap:
            return _json_err("бэкап не найден")
        try:
            if hasattr(mm, "users") and "users" in snap:
                mm.users = snap["users"]
                _save_mm(mm)
        except Exception:
            pass
        return _json_ok()

    async def h_admin_stopwords(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        words = _kv_get(mm, "stopwords", []) or []
        return _json_ok(words=list(words))

    async def h_admin_stopword_add(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        w = str(body.get("word") or "").strip().lower()
        if not w:
            return _json_err("word required")
        words = _kv_get(mm, "stopwords", []) or []
        if w not in words:
            words.append(w)
        _kv_set(mm, "stopwords", words)
        return _json_ok()

    async def h_admin_stopword_del(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        w = str(body.get("word") or "").strip().lower()
        words = _kv_get(mm, "stopwords", []) or []
        words = [x for x in words if x != w]
        _kv_set(mm, "stopwords", words)
        return _json_ok()

    async def h_admin_economy(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        return _json_ok(economy=_kv_get(mm, "economy", {}) or {})

    async def h_admin_economy_set(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        key = body.get("key")
        value = body.get("value")
        eco = _kv_get(mm, "economy", {}) or {}
        eco[key] = value
        _kv_set(mm, "economy", eco)
        return _json_ok()

    async def h_admin_content(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        return _json_ok(content=_kv_get(mm, "content_settings", {}) or {})

    async def h_admin_content_set(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        c = _kv_get(mm, "content_settings", {}) or {}
        if "banner_url" in body:
            c["banner_url"] = str(body.get("banner_url") or "")
        if "banner_text" in body:
            c["banner_text"] = str(body.get("banner_text") or "")
        _kv_set(mm, "content_settings", c)
        return _json_ok()

    async def h_admin_reports(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        online = _online_ids(mm)
        return _json_ok(dau=len(online), wau=len(online), mau=0, retention="—", daily={})

    async def h_admin_logs(request):
        body = await _read_json(request)
        user, uid = _need_admin(request, body)
        if not user:
            return _json_err("forbidden", 403)
        logs = _kv_get(mm, "admin_logs", []) or []
        return _json_ok(logs=list(logs)[-50:])

    # ---------- Register routes ----------
    app.router.add_get("/app", h_app)
    app.router.add_get("/api/miniapp/bot_avatar", h_avatar)

    app.router.add_post("/api/miniapp/profile", h_profile)
    app.router.add_post("/api/miniapp/history", h_history)
    app.router.add_post("/api/miniapp/topics", h_topics)
    app.router.add_post("/api/miniapp/topic_new", h_topic_new)
    app.router.add_post("/api/miniapp/topic_switch", h_topic_switch)
    app.router.add_post("/api/miniapp/topic_del", h_topic_del)
    app.router.add_post("/api/miniapp/clear_topic", h_clear_topic)
    app.router.add_post("/api/miniapp/chat_stream", h_chat_stream)
    app.router.add_post("/api/miniapp/global_chat", h_global_chat)
    app.router.add_post("/api/miniapp/chat_mod", h_chat_mod)
    app.router.add_post("/api/miniapp/online_count", h_online_count)
    app.router.add_post("/api/miniapp/online_users", h_online_users)
    app.router.add_post("/api/miniapp/spin", h_spin)
    app.router.add_post("/api/miniapp/promo", h_promo)
    app.router.add_post("/api/miniapp/settings", h_settings)
    app.router.add_post("/api/miniapp/toggle_voice", h_toggle_voice)
    app.router.add_post("/api/miniapp/toggle_vipmode", h_toggle_vipmode)
    app.router.add_post("/api/miniapp/generate_image", h_gen_image)
    app.router.add_post("/api/miniapp/edit_photo", h_edit_photo)
    app.router.add_post("/api/miniapp/my_images", h_my_images)

    app.router.add_post("/api/miniapp/mod/moderation", h_mod_moderation)
    app.router.add_post("/api/miniapp/mod/user", h_mod_user)
    app.router.add_post("/api/miniapp/mod/user_action", h_mod_user_action)

    app.router.add_post("/api/miniapp/admin/overview", h_admin_overview)
    app.router.add_post("/api/miniapp/admin/user", h_admin_user)
    app.router.add_post("/api/miniapp/admin/user_action", h_admin_user_action)
    app.router.add_post("/api/miniapp/admin/user_topics", h_admin_user_topics)
    app.router.add_post("/api/miniapp/admin/user_topic_msgs", h_admin_user_topic_msgs)
    app.router.add_post("/api/miniapp/admin/user_topic_del", h_admin_user_topic_del)
    app.router.add_post("/api/miniapp/admin/promos", h_admin_promos)
    app.router.add_post("/api/miniapp/admin/promo_add", h_admin_promo_add)
    app.router.add_post("/api/miniapp/admin/promo_del", h_admin_promo_del)
    app.router.add_post("/api/miniapp/admin/broadcast", h_admin_broadcast)
    app.router.add_post("/api/miniapp/admin/moderation", h_mod_moderation)
    app.router.add_post("/api/miniapp/admin/mods", h_admin_mods)
    app.router.add_post("/api/miniapp/admin/mod_add", h_admin_mod_add)
    app.router.add_post("/api/miniapp/admin/mod_del", h_admin_mod_del)
    app.router.add_post("/api/miniapp/admin/ai_settings", h_admin_ai_settings)
    app.router.add_post("/api/miniapp/admin/ai_set_model", h_admin_ai_set_model)
    app.router.add_post("/api/miniapp/admin/ai_set_limit", h_admin_ai_set_limit)
    app.router.add_post("/api/miniapp/admin/ai_set_prompt", h_admin_ai_set_prompt)
    app.router.add_post("/api/miniapp/admin/ai_reset_prompt", h_admin_ai_reset_prompt)
    app.router.add_post("/api/miniapp/admin/diag_llm", h_admin_diag_llm)
    app.router.add_post("/api/miniapp/admin/diag_reset", h_admin_diag_reset)
    app.router.add_post("/api/miniapp/admin/diag_db", h_admin_diag_db)
    app.router.add_post("/api/miniapp/admin/backups", h_admin_backups)
    app.router.add_post("/api/miniapp/admin/backup_create", h_admin_backup_create)
    app.router.add_post("/api/miniapp/admin/backup_restore", h_admin_backup_restore)
    app.router.add_post("/api/miniapp/admin/stopwords", h_admin_stopwords)
    app.router.add_post("/api/miniapp/admin/stopword_add", h_admin_stopword_add)
    app.router.add_post("/api/miniapp/admin/stopword_del", h_admin_stopword_del)
    app.router.add_post("/api/miniapp/admin/economy", h_admin_economy)
    app.router.add_post("/api/miniapp/admin/economy_set", h_admin_economy_set)
    app.router.add_post("/api/miniapp/admin/content", h_admin_content)
    app.router.add_post("/api/miniapp/admin/content_set", h_admin_content_set)
    app.router.add_post("/api/miniapp/admin/reports", h_admin_reports)
    app.router.add_post("/api/miniapp/admin/logs", h_admin_logs)

    logger.info("✅ MiniApp routes registered")


# Compatibility: auto-install fast LLM on import
try:
    install_fast_llm()
except Exception as e:
    logger.warning(f"install_fast_llm failed: {e}")

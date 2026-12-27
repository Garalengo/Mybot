import logging
import re
import time

logger = logging.getLogger(__name__)
NL = chr(10)

STOP = {"и","в","на","я","ты","он","она","это","что","как","не","да","нет","а","но","с","у","к","по","за","из","от","до","о","об","же","ли","бы","то","так","вот","мне","меня","мой","моя","моё","мы","вы","они","его","её","их","там","тут","здесь","уже","ещё","еще","или","если","когда","где","почему","зачем"}


def _tokens(text):
    words = re.findall(r"[a-zA-Zа-яА-ЯёЁ0-9]{3,}", (text or "").lower())
    return [w for w in words if w not in STOP]


def get_memories(mm, uid, limit=80):
    try:
        arr = mm.get_user_data(uid).get("long_mem") or []
        if isinstance(arr, list):
            return arr[-limit:]
    except Exception:
        pass
    return []


def add_memory(mm, uid, text, kind="fact"):
    text = (text or "").strip()
    if not text or len(text) < 3:
        return False
    try:
        d = mm.get_user_data(uid)
        arr = d.get("long_mem")
        if not isinstance(arr, list):
            arr = []
        for it in arr[-80:]:
            if isinstance(it, dict) and it.get("text", "").lower() == text.lower():
                return False
        arr.append({"text": text[:400], "ts": time.time(), "kind": kind})
        d["long_mem"] = arr[-200:]
        mm.save_memory()
        return True
    except Exception as e:
        logger.warning(f"add_memory: {e}")
        return False


def search_memories(mm, uid, query, top_k=4):
    mems = get_memories(mm, uid)
    if not mems:
        return []
    q = set(_tokens(query))
    if not q:
        return []
    scored = []
    now = time.time()
    for it in mems:
        if not isinstance(it, dict):
            continue
        txt = it.get("text", "")
        t = set(_tokens(txt))
        if not t:
            continue
        overlap = len(q & t)
        if overlap == 0:
            continue
        rec = max(0.0, 1.0 - (now - it.get("ts", 0)) / (86400 * 30))
        score = overlap * 1.5 + rec * 0.5
        scored.append((score, txt))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [t for _, t in scored[:top_k]]


AUTO_PATTERNS = [
    (r"меня\s+зовут\s+([A-Za-zА-Яа-яЁё0-9_-]+)", "Зовут {}"),
    (r"я\s+из\s+([A-Za-zА-Яа-яЁё0-9_ -]{2,40})", "Из {}"),
    (r"я\s+работаю\s+(.{3,80})", "Работает: {}"),
    (r"я\s+живу\s+в\s+([A-Za-zА-Яа-яЁё0-9_ -]{2,40})", "Живёт в {}"),
    (r"мне\s+(\d{1,2})\s*(?:год|года|лет)", "Возраст: {}"),
    (r"я\s+учусь\s+(.{3,60})", "Учится: {}"),
]


def auto_extract(mm, uid, text):
    saved = 0
    t = (text or "").strip()
    if not t:
        return 0
    for pat, tpl in AUTO_PATTERNS:
        m = re.search(pat, t, re.IGNORECASE)
        if m:
            val = m.group(1).strip()
            if val and add_memory(mm, uid, tpl.format(val), kind="profile"):
                saved += 1
    return saved

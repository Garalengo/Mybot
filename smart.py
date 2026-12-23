import logging
import re

logger = logging.getLogger(__name__)

COMPLEX_MARKERS = (
    "код", "python", "javascript", "функция", "ошибка", "traceback", "sql",
    "алгоритм", "реши", "докажи", "анализ", "сравни", "почему", "объясни",
    "debug", "напиши код", "рефактор", "import ", "def ", "класс ", "класс,",
    "объясни подробно", "что такое", "как работает", "в чем разница",
)


def detect_mode(text: str, vision: bool = False) -> str:
    """Возвращает: 'vision' | 'smart' | 'fast'."""
    if vision:
        return "vision"
    t = (text or "").lower()
    if len(t) > 180:
        return "smart"
    if any(m in t for m in COMPLEX_MARKERS):
        return "smart"
    return "fast"


def smart_prefer(text: str, vision: bool = False) -> str:
    mode = detect_mode(text, vision)
    if mode in ("smart", "vision"):
        return "gemini"
    return "groq"


def smart_max_tokens(text: str, vision: bool = False) -> int:
    mode = detect_mode(text, vision)
    if mode == "vision":
        return 1000
    if mode == "smart":
        return 1500
    return 500


def record_metric(mm, provider: str, ms: int):
    if not getattr(mm, "redis", None):
        return
    try:
        key = f"metric:{provider}"
        mm.redis.hincrby(key, "count", 1)
        mm.redis.hincrby(key, "time_ms", int(ms))
        mm.redis.expire(key, 86400 * 7)
    except Exception:
        pass


def get_metrics(mm):
    out = {}
    for p in ("groq", "gemini", "pollinations"):
        try:
            d = mm.redis.hgetall(f"metric:{p}") or {}
            def _v(k):
                v = d.get(k) or d.get(k.encode())
                return int(v or 0)
            c = _v("count")
            t = _v("time_ms")
            out[p] = (c, (t / c if c else 0))
        except Exception:
            out[p] = (0, 0)
    return out

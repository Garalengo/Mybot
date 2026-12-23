import logging
import os
import time
from openai import AsyncOpenAI
import config

logger = logging.getLogger(__name__)


def _as_list(value, default):
    """Всегда возвращает список строк, даже если пришла одна строка."""
    if not value:
        return list(default)
    if isinstance(value, (list, tuple)):
        items = [str(x).strip() for x in value if str(x).strip()]
        return items or list(default)
    s = str(value).strip()
    if not s:
        return list(default)
    if "," in s:
        return [x.strip() for x in s.split(",") if x.strip()]
    return [s]



def _normalize_messages(messages):
    out = []
    for m in messages or []:
        role = m.get("role") or "user"
        content = m.get("content")
        if content is None:
            content = ""
        elif not isinstance(content, (str, list)):
            content = str(content)
        out.append({"role": role, "content": content})
    if not out:
        out = [{"role": "user", "content": "ping"}]
    return out

class LLMRouter:
    def __init__(self):
        groq_key = os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        poll_key = os.getenv("POLLINATIONS_API_KEY") or getattr(config, "POLLINATIONS_API_KEY", "") or "empty"

        self.clients = {
            "groq": AsyncOpenAI(
                api_key=groq_key,
                base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                timeout=60.0,
            ),
            "gemini": AsyncOpenAI(
                api_key=gemini_key,
                base_url=os.getenv(
                    "GEMINI_BASE_URL",
                    "https://generativelanguage.googleapis.com/v1beta/openai"
                ).rstrip("/"),
                timeout=60.0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv(
                    "POLLINATIONS_BASE_URL",
                    getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")
                ),
                timeout=60.0,
            ),
        }

        groq_models = _as_list(
            os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            ["openai/gpt-oss-120b"],
        )

        gemini_models = _as_list(
            os.getenv("GEMINI_MODEL", "gemini-2.0-flash"),
            ["gemini-2.0-flash"],
        )
        # запасные варианты, если основной вернёт 404
        for m in ("gemini-2.0-flash", "gemini-flash-latest", "gemini-2.0-flash"):
            if m not in gemini_models:
                gemini_models.append(m)
        # убираем всё, что не gemini (на случай, если в env попала модель Groq)
        gemini_models = ["gemini-3.8-flash", "gemini-flash-latest"]
        if not gemini_models:
            gemini_models = ["gemini-3.8-flash", "gemini-flash-latest"]

        poll_models = _as_list(
            os.getenv("POLLINATIONS_MODEL", getattr(config, "POLLINATIONS_MODEL", "openai")),
            ["openai"],
        )

        self.models = {
            "groq": groq_models,
            "gemini": gemini_models,
            "pollinations": poll_models,
        }
        self.order = ["groq", "gemini", "pollinations"]

        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.cooldown = self.cooldown_until  # алиас для совместимости
        self.fail_count = {k: 0 for k in self.clients}
        self.last_model = ""

    def _is_available(self, name):
        return time.time() >= self.cooldown_until[name]

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f"LLM {name} в кулдауне на {seconds} сек")

    def _prepare_messages(self, name, messages, vision=False):
        if vision and name == "pollinations":
            out = []
            for m in messages:
                if m.get("role") == "user" and isinstance(m.get("content"), list):
                    texts = [c.get("text", "") for c in m["content"] if c.get("type") == "text"]
                    out.append({
                        "role": "user",
                        "content": "Пользователь прислал изображение, но провайдер не поддерживает просмотр. Текст: " + " ".join(texts),
                    })
                else:
                    out.append(m)
            return out
        return messages

    async def _try_model(self, name, model, messages, max_tokens, vision=False):
        client = self.clients[name]
        msgs = _normalize_messages(self._prepare_messages(name, messages, vision))
        extra = {}
        mt = max_tokens

        if name == "groq":
            if "gpt-oss" in model.lower():
                extra["reasoning_effort"] = "low"
                mt = max(mt, 2000)
            else:
                mt = max(mt, 500)
        elif name == "gemini":
            mt = min(max(mt, 400), 800)

        response = await client.chat.completions.create(
            model=model,
            messages=msgs,
            max_tokens=mt,
            **extra,
        )
        text = response.choices[0].message.content
        if not text or not text.strip():
            raise Exception("empty response")
        self.last_model = model
        return text

    async def _try(self, name, messages, max_tokens, vision=False):
        models = self.models.get(name) or []
        if isinstance(models, str):
            models = [models]
        last_err = None
        for model in models:
            try:
                text = await self._try_model(name, model, messages, max_tokens, vision)
                self.fail_count[name] = 0
                self.cooldown_until[name] = 0
                return text
            except Exception as e:
                last_err = e
                status = getattr(e, "status_code", None)
                s = str(e).lower()
                logger.warning(f"LLM {name}/{model} ошибка: {e}")
                if status in (401, 403, 404, 503):
                    self._set_cooldown(name, 600)
                    raise
                if status == 429 or "rate limit" in s:
                    self._set_cooldown(name, 30 if name == "groq" else 60)
                    raise
                continue
        self._set_cooldown(name, 15)
        raise last_err or Exception(f"{name}: все модели недоступны")

    def _order(self, prefer=None, vision=False):
        order = self.order[:]
        if vision and "gemini" in order:
            order.remove("gemini")
            order.insert(0, "gemini")
        if prefer and prefer in self.clients:
            order.remove(prefer)
            order.insert(0, prefer)
        return order

    async def chat(self, messages, max_tokens=2000, prefer=None, vision=False):
        order = self._order(prefer, vision)
        last_err = None
        for name in order:
            if not self._is_available(name):
                continue
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name} ({self.last_model})")
                return text, name
            except Exception as e:
                last_err = e
                continue
        for name in order:
            if self._is_available(name):
                continue
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name} ({self.last_model}) после кулдауна")
                return text, name
            except Exception as e:
                last_err = e
                continue
        raise last_err or Exception("Все LLM недоступны")

    async def chat_stream(self, messages, max_tokens=1000, prefer=None, vision=False):
        order = self._order(prefer, vision)
        last_err = None
        for name in order:
            if not self._is_available(name):
                continue
            models = self.models.get(name) or []
            if isinstance(models, str):
                models = [models]
            for model in models:
                try:
                    client = self.clients[name]
                    msgs = _normalize_messages(self._prepare_messages(name, messages, vision))
                    extra = {}
                    mt = max_tokens
                    if name == "groq" and "gpt-oss" in model.lower():
                        extra["reasoning_effort"] = "low"
                        mt = max(mt, 2000)
                    elif name == "groq":
                        mt = max(mt, 500)
                    elif name == "gemini":
                        mt = max(mt, 1000)
                    resp = await client.chat.completions.create(
                        model=model,
                        messages=msgs,
                        max_tokens=mt,
                        stream=True,
                        **extra,
                    )
                    self.last_model = model
                    async def _gen(r=resp):
                        async for chunk in r:
                            delta = chunk.choices[0].delta.content if chunk.choices else None
                            if delta:
                                yield delta
                    return _gen(), name
                except Exception as e:
                    last_err = e
                    status = getattr(e, "status_code", None)
                    if status in (401, 403):
                        self._set_cooldown(name, 600)
                        break
                    if status == 429:
                        self._set_cooldown(name, 30 if name == "groq" else 60)
                        break
                    continue
        text, name = await self.chat(messages, max_tokens=max(max_tokens, 1000), prefer=prefer, vision=vision)
        async def _gen_single():
            yield text
        return _gen_single(), name


router = LLMRouter()


# ================= PATCHED ROUTER (22.12.2026) =================
def _parse_retry(s):
    i = s.find("try again in ")
    if i == -1:
        return 0
    part = s[i+13:].strip()
    mins = secs = 0
    if "m" in part:
        a, _, b = part.partition("m")
        try: mins = int(a)
        except Exception: mins = 0
        part = b
    if "s" in part:
        b = part.split("s")[0]
        try: secs = int(b)
        except Exception: secs = 0
    return mins * 60 + secs


async def _patched_try(self, name, messages, max_tokens, vision=False):
    last_err = None
    retry_after = 0
    for model in self.models[name]:
        try:
            text = await self._try_model(name, model, messages, max_tokens, vision)
            self.fail_count[name] = 0
            self.cooldown_until[name] = 0
            return text
        except Exception as e:
            last_err = e
            status = getattr(e, "status_code", None)
            s = str(e).lower()
            logger.warning(f"LLM {name}/{model} ошибка: {e}")
            if status in (401, 403):
                self._set_cooldown(name, 600)
                raise
            if status == 429 or "rate limit" in s:
                ra = _parse_retry(str(e))
                retry_after = max(retry_after, ra if ra else 60)
                continue
            if status in (400, 404):
                continue
            continue
    if retry_after:
        self._set_cooldown(name, retry_after)
    else:
        self._set_cooldown(name, 15)
    raise last_err or Exception(f"{name}: все модели недоступны")


async def _patched_chat_stream(self, messages, max_tokens=1000, prefer=None, vision=False):
    order = self._order(prefer, vision)
    last_err = None
    for name in order:
        if not self._is_available(name):
            continue
        models = self.models.get(name) or []
        if isinstance(models, str):
            models = [models]
        retry_after = 0
        for model in models:
            try:
                client = self.clients[name]
                msgs = self._prepare_messages(name, messages, vision)
                extra = {}
                mt = max_tokens
                if name == "groq" and "gpt-oss" in model.lower():
                    extra["reasoning_effort"] = "low"
                    mt = max(mt, 2000)
                elif name == "groq":
                    mt = max(mt, 500)
                elif name == "gemini":
                    mt = max(mt, 1000)
                resp = await client.chat.completions.create(
                    model=model, messages=msgs, max_tokens=mt, stream=True, **extra
                )
                self.last_model = model
                async def _gen(r=resp):
                    async for chunk in r:
                        delta = chunk.choices[0].delta.content if chunk.choices else None
                        if delta:
                            yield delta
                return _gen(), name
            except Exception as e:
                last_err = e
                status = getattr(e, "status_code", None)
                s = str(e).lower()
                logger.warning(f"LLM stream {name}/{model} ошибка: {e}")
                if status in (401, 403):
                    self._set_cooldown(name, 600)
                    break
                if status == 429 or "rate limit" in s:
                    ra = _parse_retry(str(e))
                    retry_after = max(retry_after, ra if ra else 60)
                    continue
                if status in (400, 404):
                    continue
                continue
        if retry_after:
            self._set_cooldown(name, retry_after)
    text, name = await self.chat(messages, max_tokens=max(max_tokens, 1000), prefer=prefer, vision=vision)
    async def _gen_single():
        yield text
    return _gen_single(), name


LLMRouter._try = _patched_try
LLMRouter.chat_stream = _patched_chat_stream

# Принудительно правим списки моделей
try:
    router.models["gemini"] = ["gemini-2.0-flash", "gemini-flash-latest"]
    groq_models = list(router.models.get("groq") or [])
    if "llama-3.1-8b-instant" not in groq_models:
        groq_models.append("llama-3.1-8b-instant")
    router.models["groq"] = groq_models
except Exception as _e:
    print("router models patch warn:", _e)

# BALANCE_PATCH_25 — умно + быстро
import asyncio as _asyncio
from openai import AsyncOpenAI as _AOAI

# Модели по приоритету
router.models["groq"] = ["llama-3.3-70b-versatile", "openai/gpt-oss-120b"]
router.models["gemini"] = ["gemini-2.5-flash", "gemini-flash-latest", "gemini-flash-lite-latest"]
router.models["pollinations"] = ["openai-fast"]

router.order = ["groq", "gemini", "pollinations"]

# Клиенты с жёсткими таймаутами и без ретраев SDK
router.clients["groq"] = _AOAI(
    api_key=os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY", ""),
    base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
    timeout=15.0, max_retries=0,
)
router.clients["gemini"] = _AOAI(
    api_key=os.getenv("GEMINI_API_KEY", ""),
    base_url=os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
    timeout=12.0, max_retries=0,
)
router.clients["pollinations"] = _AOAI(
    api_key=os.getenv("POLLINATIONS_API_KEY") or getattr(config, "POLLINATIONS_API_KEY", "") or "empty",
    base_url=os.getenv("POLLINATIONS_BASE_URL", getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")),
    timeout=10.0, max_retries=0,
)

# _order с учётом prefer
_orig_order = router._order
def _smart_order(prefer=None, vision=False):
    order = router.order[:]
    if vision and "gemini" in order:
        order.remove("gemini")
        order.insert(0, "gemini")
    if prefer and prefer in router.clients:
        order.remove(prefer)
        order.insert(0, prefer)
    return order
router._order = _smart_order

# Жёсткий wait_for поверх _try_model
_orig_try_model = router._try_model
async def _fast_try_model(name, model, messages, max_tokens, vision=False):
    t = 10.0 if name == "pollinations" else (12.0 if name == "gemini" else 15.0)
    return await _asyncio.wait_for(_orig_try_model(name, model, messages, max_tokens, vision), timeout=t)
router._try_model = _fast_try_model

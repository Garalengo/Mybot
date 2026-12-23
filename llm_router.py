import asyncio
import logging
import os
import time
from openai import AsyncOpenAI
import config

logger = logging.getLogger(__name__)


def _as_list(value, default):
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
        openai_key = os.getenv("OPENAI_API_KEY", "")

        self.clients = {
            "groq": AsyncOpenAI(
                api_key=groq_key,
                base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                timeout=600.0,
            ),
            "gemini": AsyncOpenAI(
                api_key=gemini_key,
                base_url=os.getenv(
                    "GEMINI_BASE_URL",
                    "https://generativelanguage.googleapis.com/v1beta/openai"
                ).rstrip("/"),
                timeout=600.0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv(
                    "POLLINATIONS_BASE_URL",
                    getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")
                ),
                timeout=600.0,
            ),
            "openai": AsyncOpenAI(
                api_key=openai_key,
                base_url=os.getenv("OPENAI_BASE_URL", "https://api.proxyapi.ru/openai/v1"),
                timeout=600.0,
            ),
        }

        self.models = {
            "groq": _as_list(os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"), ["openai/gpt-oss-120b"]),
            "gemini": ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-flash-latest"],
            "pollinations": _as_list(os.getenv("POLLINATIONS_MODEL", getattr(config, "POLLINATIONS_MODEL", "openai")), ["openai"]),
            "openai": [os.getenv("OPENAI_MODEL", getattr(config, "OPENAI_MODEL", "gpt-4o-mini"))],
        }

        self.order = ["groq", "gemini", "pollinations", "openai"]
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.cooldown = self.cooldown_until
        self.fail_count = {k: 0 for k in self.clients}
        self.last_model = ""

    def _is_available(self, name):
        return time.time() >= self.cooldown_until.get(name, 0.0)

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f"LLM {name} в кулдауне на {seconds} сек")

    def _prepare_messages(self, name, messages, vision=False):
        # 1. Groq не умеет vision в этой связке -> вырезаем картинки
        if vision and name == "groq":
            out = []
            for m in messages:
                c = m.get("content")
                if isinstance(c, list):
                    texts = [x.get("text", "") for x in c if x.get("type") == "text"]
                    out.append({"role": m["role"], "content": " ".join(texts).strip() or "[фото]"})
                else:
                    out.append({"role": m["role"], "content": c or ""})
            return out

        # 2. Pollinations -> тоже только текст
        if vision and name == "pollinations":
            out = []
            for m in messages:
                c = m.get("content")
                if isinstance(c, list):
                    texts = [x.get("text", "") for x in c if x.get("type") == "text"]
                    out.append({"role": m["role"], "content": " ".join(texts).strip() or "[фото]"})
                else:
                    out.append({"role": m["role"], "content": c or ""})
            return out

        return messages

    def _clean_error(self, e):
        s = str(e)
        return s[:300]

    async def _try_provider(self, name, messages, max_tokens, vision):
        client = self.clients[name]
        models = self.models.get(name) or []
        last_err = None

        for model in models:
            try:
                prep = self._prepare_messages(name, messages, vision=vision)
                kwargs = {
                    "model": model,
                    "messages": prep,
                    "max_tokens": max_tokens,
                }
                resp = await client.chat.completions.create(**kwargs)
                text = resp.choices[0].message.content or ""
                self.fail_count[name] = 0
                self.last_model = f"{name}:{model}"
                return text.strip()
            except Exception as e:
                last_err = e
                err_s = str(e)
                logger.warning(f"LLM {name}/{model} ошибка: {err_s[:200]}")
                if "429" in err_s or "rate limit" in err_s.lower():
                    self._set_cooldown(name, 60)
                    self.fail_count[name] += 1
                    break
                if "404" in err_s or "not found" in err_s.lower() or "invalid model" in err_s.lower():
                    continue
                self.fail_count[name] += 1
                self._set_cooldown(name, 15)
                break

        if last_err:
            raise last_err
        raise Exception(f"{name}: нет доступных моделей")

    async def chat(self, messages, max_tokens=1000, vision=False, prefer=None):
        messages = _normalize_messages(messages)
        providers = []
        if prefer and prefer in self.clients:
            providers.append(prefer)
        for p in self.order:
            if p not in providers:
                providers.append(p)

        last_error = None
        for name in providers:
            if not self._is_available(name):
                continue
            # Если vision=True, сначала пробуем только тех, кто реально умеет vision
            if vision and name in ("groq", "pollinations"):
                continue
            try:
                text = await self._try_provider(name, messages, max_tokens, vision)
                if text:
                    logger.info(f"LLM ответил через {name} ({self.last_model})")
                    return text, name
            except Exception as e:
                last_error = e
                logger.warning(f"Провайдер {name} не сработал: {self._clean_error(e)}")

        # Если vision был, но никто из vision-провайдеров не смог — пробуем текстовый фоллбэк
        if vision:
            for name in providers:
                if not self._is_available(name):
                    continue
                try:
                    text = await self._try_provider(name, messages, max_tokens, False)
                    if text:
                        return text, name
                except Exception as e:
                    last_error = e

        if last_error:
            raise last_error
        raise Exception("Все LLM-провайдеры в кулдауне или недоступны")

    async def chat_stream(self, messages, max_tokens=1000, vision=False, prefer=None):
        # Простое решение: получаем полный ответ и отдаём как генератор
        text, provider = await self.chat(messages, max_tokens=max_tokens, vision=vision, prefer=prefer)
        async def _gen():
            # Отдаём по частям, чтобы main.py мог обновлять сообщение
            step = max(1, len(text) // 8)
            for i in range(0, len(text), step):
                yield text[i:i+step]
                await asyncio.sleep(0.02)
        return _gen(), provider


router = LLMRouter()

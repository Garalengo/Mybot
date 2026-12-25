import asyncio
import logging
import os
import time
from openai import AsyncOpenAI
import config

logger = logging.getLogger(__name__)


def _as_list(value, default):
    """Гарантированно возвращает список строк."""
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
            "gemini": AsyncOpenAI(
                api_key=gemini_key,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                timeout=600.0,
            ),
            "groq": AsyncOpenAI(
                api_key=groq_key,
                base_url="https://api.groq.com/openai/v1",
                timeout=600.0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv("POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1"),
                timeout=600.0,
            ),
        }

        # ЖЁСТКИЕ СПИСКИ: никакие строки и env сюда не попадут
        self.models = {
            "gemini": [
                "gemini-3.5-flash-lite",
                "gemini-3.5-flash",
                "gemini-flash-latest",
            ],
            "groq": [
                "openai/gpt-oss-20b",
                "openai/gpt-oss-120b",
            ],
            "pollinations": ["openai"],
        }

        self.order = ["gemini", "groq", "pollinations"]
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
        if vision and name in ("groq", "pollinations"):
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

    async def _try_provider(self, name, messages, max_tokens, vision):
        client = self.clients[name]
        models = _as_list(self.models.get(name), [])
        last_err = None

        for model in models:
            try:
                prep = self._prepare_messages(name, messages, vision=vision)
                resp = await client.chat.completions.create(
                    model=model,
                    messages=prep,
                    max_tokens=max_tokens,
                )
                text = resp.choices[0].message.content or ""
                self.fail_count[name] = 0
                self.last_model = f"{name}:{model}"
                return text.strip()
            except Exception as e:
                last_err = e
                err_s = str(e)
                logger.warning(f"LLM {name}/{model} ошибка: {err_s[:200]}")

                # 429 на Groq — пробуем следующую модель, но не вешаем весь провайдер
                if "429" in err_s or "rate limit" in err_s.lower():
                    if name == "groq":
                        self._set_cooldown(name, 3600)
                        break
                    self._set_cooldown(name, 60)
                    break

                # 404 — просто берём следующую модель
                if "404" in err_s or "not found" in err_s.lower() or "invalid model" in err_s.lower():
                    continue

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
            if vision and name in ("groq", "pollinations"):
                continue
            try:
                text = await self._try_provider(name, messages, max_tokens, vision)
                if text:
                    return text, name
            except Exception as e:
                last_error = e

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
        text, provider = await self.chat(messages, max_tokens=max_tokens, vision=vision, prefer=prefer)
        async def _gen():
            step = max(1, len(text) // 8)
            for i in range(0, len(text), step):
                yield text[i:i+step]
                await asyncio.sleep(0.02)
        return _gen(), provider


router = LLMRouter()

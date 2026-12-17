import logging
import os
import time
from openai import AsyncOpenAI, RateLimitError, APIConnectionError, APITimeoutError
import config

logger = logging.getLogger(__name__)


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
                base_url=os.getenv("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai/"),
                timeout=60.0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv("POLLINATIONS_BASE_URL", getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")),
                timeout=60.0,
            ),
        }
        self.models = {
            "groq": os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            "gemini": os.getenv("GEMINI_MODEL", os.getenv("OPENAI_MODEL", "gemini-2.5-flash")),
            "pollinations": os.getenv("POLLINATIONS_MODEL", getattr(config, "POLLINATIONS_MODEL", "openai")),
        }
        self.order = ["groq", "gemini", "pollinations"]
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.fail_count = {k: 0 for k in self.clients}

    def _is_available(self, name):
        return time.time() >= self.cooldown_until[name]

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f"LLM {name} в кулдауне на {seconds} сек")

    def _prepare_messages(self, name, messages, vision=False):
        if vision and name == "pollinations":
            new_messages = []
            for m in messages:
                if m.get("role") == "user" and isinstance(m.get("content"), list):
                    texts = [c.get("text", "") for c in m["content"] if c.get("type") == "text"]
                    new_messages.append({
                        "role": "user",
                        "content": "Пользователь прислал изображение, но текущий провайдер не поддерживает просмотр. Текст: " + " ".join(texts)
                    })
                else:
                    new_messages.append(m)
            return new_messages
        return messages

    async def _try(self, name, messages, max_tokens, vision=False):
        client = self.clients[name]
        model = self.models[name]
        msgs = self._prepare_messages(name, messages, vision)
        try:
            response = await client.chat.completions.create(
                model=model,
                messages=msgs,
                max_tokens=max_tokens,
            )
            text = response.choices[0].message.content
            if not text:
                raise Exception("empty response")
            self.fail_count[name] = 0
            self.cooldown_until[name] = 0
            return text
        except Exception as e:
            status = getattr(e, "status_code", None)
            if isinstance(e, RateLimitError) or status == 429:
                self._set_cooldown(name, 120)
            elif status in (401, 403):
                self._set_cooldown(name, 600)
            elif status in (400, 404):
                self._set_cooldown(name, 120)
            elif isinstance(e, (APIConnectionError, APITimeoutError)) or "timeout" in str(e).lower():
                self._set_cooldown(name, 20)
            else:
                self._set_cooldown(name, 30)
            raise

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
        last_error = None
        for name in order:
            if not self._is_available(name):
                continue
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name}")
                return text, name
            except Exception as e:
                last_error = e
                logger.error(f"LLM {name} ошибка: {e}")
                continue

        for name in order:
            if self._is_available(name):
                continue
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name} (после кулдауна)")
                return text, name
            except Exception as e:
                last_error = e
                continue

        raise last_error or Exception("Все LLM недоступны")

    async def chat_stream(self, messages, max_tokens=1000, prefer=None, vision=False):
        order = self._order(prefer, vision)
        last_err = None
        for name in order:
            if not self._is_available(name):
                continue
            client = self.clients[name]
            model = self.models[name]
            msgs = self._prepare_messages(name, messages, vision)
            try:
                resp = await client.chat.completions.create(
                    model=model, messages=msgs, max_tokens=max_tokens, stream=True
                )
                async def _gen():
                    async for chunk in resp:
                        delta = chunk.choices[0].delta.content if chunk.choices else None
                        if delta:
                            yield delta
                return _gen(), name
            except Exception as e:
                last_err = e
                self._set_cooldown(name, 30)
                continue

        # Если стриминг не сработал ни у кого — пробуем обычный chat и отдаём одним куском
        text, name = await self.chat(messages, max_tokens=max_tokens, prefer=prefer, vision=vision)
        async def _gen_single():
            yield text
        return _gen_single(), name


router = LLMRouter()

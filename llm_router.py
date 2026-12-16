import logging
import time
from openai import AsyncOpenAI, RateLimitError, APIConnectionError, APITimeoutError
import config

logger = logging.getLogger(__name__)


class LLMRouter:
    def __init__(self):
        self.clients = {
            "gemini": AsyncOpenAI(
                api_key=config.OPENAI_API_KEY,
                base_url=config.OPENAI_BASE_URL,
                timeout=60.0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=getattr(config, "POLLINATIONS_API_KEY", "") or "empty",
                base_url=getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1"),
                timeout=60.0,
            ),
        }
        self.models = {
            "gemini": config.OPENAI_MODEL,
            "pollinations": getattr(config, "POLLINATIONS_MODEL", "openai/gpt-5.4-nano"),
        }
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.fail_count = {k: 0 for k in self.clients}

    def _is_available(self, name):
        return time.time() >= self.cooldown_until[name]

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f"LLM {name} в кулдауне на {seconds} сек")

    async def _try(self, name, messages, max_tokens, vision=False):
        client = self.clients[name]
        model = self.models[name]

        if vision and name == "pollinations":
            new_messages = []
            for m in messages:
                if m["role"] == "user" and isinstance(m["content"], list):
                    texts = [c.get("text", "") for c in m["content"] if c.get("type") == "text"]
                    new_messages.append({
                        "role": "user",
                        "content": "Пользователь прислал изображение, но текущий провайдер не поддерживает просмотр. Текст: " + " ".join(texts)
                    })
                else:
                    new_messages.append(m)
            messages = new_messages

        try:
            response = await client.chat.completions.create(
                model=model,
                messages=messages,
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


    async def chat_stream(self, messages, max_tokens=1000, prefer="gemini", vision=False):
        order = ["gemini", "pollinations"] if prefer == "gemini" else ["pollinations", "gemini"]
        last_err = None
        for name in order:
            if not self._is_available(name):
                continue
            client = self.clients[name]
            model = self.models[name]
            try:
                resp = await client.chat.completions.create(
                    model=model, messages=messages, max_tokens=max_tokens, stream=True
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
        raise last_err or Exception("Все LLM недоступны")


    async def chat(self, messages, max_tokens=2000, prefer="gemini", vision=False):
        order = ["gemini", "pollinations"] if prefer == "gemini" else ["pollinations", "gemini"]
        available = [n for n in order if self._is_available(n)]
        if not available:
            available = order[:1]

        last_error = None
        for name in available:
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name}")
                return text, name
            except Exception as e:
                last_error = e
                logger.error(f"LLM {name} ошибка: {e}")
                continue

        for name in order:
            if name in available:
                continue
            try:
                text = await self._try(name, messages, max_tokens, vision)
                logger.info(f"LLM ответил через {name} (после кулдауна)")
                return text, name
            except Exception as e:
                last_error = e
                continue

        raise last_error or Exception("Все LLM недоступны")


router = LLMRouter()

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

        groq_main = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
        groq_models = [groq_main]
        for m in ("llama-3.1-8b-instant", "llama-3.3-70b-versatile"):
            if m not in groq_models:
                groq_models.append(m)

        gemini_main = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
        gemini_models = [gemini_main]
        for m in ("gemini-flash-lite-latest", "gemini-flash-latest", "gemini-2.0-flash"):
            if m not in gemini_models:
                gemini_models.append(m)

        poll_model = os.getenv("POLLINATIONS_MODEL", getattr(config, "POLLINATIONS_MODEL", "openai"))

        self.models = {
            "groq": groq_models,
            "gemini": gemini_models,
            "pollinations": [poll_model],
        }
        self.order = ["groq", "gemini", "pollinations"]
        self.cooldown_until = {k: 0.0 for k in self.clients}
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
                    out.append({"role": "user", "content": "Пользователь прислал изображение, но провайдер не поддерживает просмотр. Текст: " + " ".join(texts)})
                else:
                    out.append(m)
            return out
        return messages

    def _is_refusal(self, text):
        low = (text or "").lower()
        markers = ("i'm sorry", "i can’t help", "i can't help", "не могу помочь", "sorry, but i can't", "can't assist with")
        return any(x in low for x in markers)

    async def _try_model(self, name, model, messages, max_tokens, vision=False):
        client = self.clients[name]
        msgs = self._prepare_messages(name, messages, vision)
        extra = {}
        mt = max_tokens
        if name == "groq":
            if "gpt-oss" in model:
                extra["reasoning_effort"] = "low"
                extra["include_reasoning"] = False
                mt = max(mt, 1000)
            else:
                mt = max(mt, 500)
        response = await client.chat.completions.create(
            model=model,
            messages=msgs,
            max_tokens=mt,
            **extra,
        )
        text = response.choices[0].message.content
        if not text or not text.strip():
            raise Exception("empty response")
        if name == "groq" and self._is_refusal(text):
            raise Exception("model refusal")
        self.last_model = model
        try:
            raw = getattr(response, "_raw_response", None)
            if raw is not None and hasattr(raw, "headers"):
                rem_t = raw.headers.get("x-ratelimit-remaining-tokens")
                rem_r = raw.headers.get("x-ratelimit-remaining-requests")
                if rem_t or rem_r:
                    logger.info(f"LLM {name} лимиты: tokens_left={rem_t}, requests_left={rem_r}")
        except Exception:
            pass
        return text

    async def _try(self, name, messages, max_tokens, vision=False):
        last_err = None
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
                    self._set_cooldown(name, 60 if name == "gemini" else 30)
                    raise
                # 404/400/empty/refusal — пробуем следующую модель этого же провайдера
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
            models = self.models[name]
            # Для стриминга Groq предпочитаем не-reasoning модель, если есть
            if name == "groq":
                non_reason = [m for m in models if "gpt-oss" not in m]
                if non_reason:
                    models = non_reason + [m for m in models if m not in non_reason]
            for model in models:
                try:
                    client = self.clients[name]
                    msgs = self._prepare_messages(name, messages, vision)
                    extra = {}
                    mt = max_tokens
                    if name == "groq" and "gpt-oss" in model:
                        extra["reasoning_effort"] = "low"
                        extra["include_reasoning"] = False
                        mt = max(mt, 1000)
                    elif name == "groq":
                        mt = max(mt, 500)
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
                        self._set_cooldown(name, 60 if name == "gemini" else 30)
                        break
                    continue
        # если стрим не сработал — пробуем обычный chat
        text, name = await self.chat(messages, max_tokens=max(max_tokens, 1000), prefer=prefer, vision=vision)
        async def _gen_single():
            yield text
        return _gen_single(), name


router = LLMRouter()

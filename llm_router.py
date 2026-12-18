import logging, os, time
from openai import AsyncOpenAI
import config

logger = logging.getLogger(__name__)

def _as_list(v, d):
    if not v: return list(d)
    s = str(v).strip()
    if "," in s: return [x.strip() for x in s.split(",") if x.strip()]
    return [s]

class LLMRouter:
    def __init__(self):
        self.clients = {
            "groq": AsyncOpenAI(api_key=os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY",""), base_url=os.getenv("GROQ_BASE_URL","https://api.groq.com/openai/v1"), timeout=60),
            "gemini": AsyncOpenAI(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY",""), base_url=os.getenv("GEMINI_BASE_URL","https://generativelanguage.googleapis.com/v1beta/openai").rstrip("/"), timeout=60),
            "pollinations": AsyncOpenAI(api_key=os.getenv("POLLINATIONS_API_KEY") or getattr(config,"POLLINATIONS_API_KEY","") or "empty", base_url=os.getenv("POLLINATIONS_BASE_URL", getattr(config,"POLLINATIONS_BASE_URL","https://gen.pollinations.ai/v1")), timeout=60),
        }
        g_models = _as_list(os.getenv("GEMINI_MODEL","gemini-2.5-flash"), ["gemini-2.5-flash"])
        g_models = [m for m in g_models if "gemini" in m.lower()] or ["gemini-2.5-flash"]
        self.models = {
            "groq": _as_list(os.getenv("GROQ_MODEL","openai/gpt-oss-120b"), ["openai/gpt-oss-120b"]),
            "gemini": g_models,
            "pollinations": _as_list(os.getenv("POLLINATIONS_MODEL", getattr(config,"POLLINATIONS_MODEL","openai")), ["openai"]),
        }
        self.order = ["groq", "gemini", "pollinations"]
        self.cooldown = {k:0.0 for k in self.clients}
        self.cooldown_until = self.cooldown
        self.fail_count = {k: 0 for k in self.clients}
        self.last_model = ""

    def _avail(self, n): return time.time() >= self.cooldown[n]
    def _cool(self, n, s): self.cooldown[n] = time.time()+s; logger.warning(f"{n} кулдаун {s}с")

    def _prep(self, name, messages, vision):
        if vision and name == "pollinations":
            out = []
            for m in messages:
                if m.get("role")=="user" and isinstance(m.get("content"), list):
                    txt = " ".join(c.get("text","") for c in m["content"] if c.get("type")=="text")
                    out.append({"role":"user","content":"Изображение не поддерживается. Текст: "+txt})
                else: out.append(m)
            return out
        return messages

    async def _try(self, name, messages, max_tokens, vision=False):
        last_err = None
        for model in self.models[name]:
            try:
                kw = {}
                if name=="groq" and "gpt-oss" in model.lower():
                    kw["reasoning_effort"] = "low"
                    max_tokens = max(max_tokens, 2000)
                r = await self.clients[name].chat.completions.create(
                    model=model, messages=self._prep(name, messages, vision),
                    max_tokens=max_tokens, **kw
                )
                txt = r.choices[0].message.content
                if not txt or not txt.strip(): raise Exception("empty")
                self.last_model = model
                self.cooldown[name] = 0
                return txt
            except Exception as e:
                last_err = e
                st = getattr(e,"status_code",None)
                logger.warning(f"{name}/{model}: {e}")
                if st in (401,403): self._cool(name, 600); raise
                if st == 429: self._cool(name, 30 if name=="groq" else 60); raise
        self._cool(name, 15)
        raise last_err or Exception(f"{name} fail")

    async def chat(self, messages, max_tokens=2000, prefer=None, vision=False):
        order = self.order[:]
        if vision and "gemini" in order: order.remove("gemini"); order.insert(0,"gemini")
        if prefer and prefer in self.clients: order.remove(prefer); order.insert(0,prefer)
        err = None
        for name in order:
            if not self._avail(name): continue
            try:
                txt = await self._try(name, messages, max_tokens, vision)
                logger.info(f"Ответ через {name} ({self.last_model})")
                return txt, name
            except Exception as e: err = e
        for name in order:
            if self._avail(name): continue
            try:
                txt = await self._try(name, messages, max_tokens, vision)
                logger.info(f"Ответ через {name} после кулдауна")
                return txt, name
            except Exception as e: err = e
        raise err or Exception("ALL FAIL")

    async def chat_stream(self, messages, max_tokens=1000, prefer=None, vision=False):
        order = self.order[:]
        if vision and "gemini" in order: order.remove("gemini"); order.insert(0,"gemini")
        if prefer and prefer in self.clients: order.remove(prefer); order.insert(0,prefer)
        err = None
        for name in order:
            if not self._avail(name): continue
            for model in self.models[name]:
                try:
                    kw = {}
                    mt = max_tokens
                    if name=="groq" and "gpt-oss" in model.lower():
                        kw["reasoning_effort"] = "low"
                        mt = max(mt, 2000)
                    r = await self.clients[name].chat.completions.create(
                        model=model, messages=self._prep(name, messages, vision),
                        max_tokens=mt, stream=True, **kw
                    )
                    self.last_model = model
                    async def gen(resp=r):
                        async for ch in resp:
                            d = ch.choices[0].delta.content if ch.choices else None
                            if d: yield d
                    return gen(), name
                except Exception as e:
                    err = e
                    st = getattr(e,"status_code",None)
                    if st in (401,403): self._cool(name,600); break
                    if st == 429: self._cool(name,30 if name=="groq" else 60); break
        txt, name = await self.chat(messages, max_tokens=max(max_tokens,1000), prefer=prefer, vision=vision)
        async def one(): yield txt
        return one(), name

router = LLMRouter()

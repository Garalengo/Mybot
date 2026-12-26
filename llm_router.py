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


GEMINI_FAST = [
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
    "gemini-3.5-flash",
]

GEMINI_SMART = [
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
]

GEMINI_VISION = [
    "gemini-3.5-flash",
    "gemini-flash-latest",
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-pro-preview",
]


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
                max_retries=0,
            ),
            "groq": AsyncOpenAI(
                api_key=groq_key,
                base_url=os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                timeout=600.0,
                max_retries=0,
            ),
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv("POLLINATIONS_BASE_URL", getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1")),
                timeout=600.0,
                max_retries=0,
            ),
        }

        self.models = {
            "gemini": list(GEMINI_FAST),
            "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
            "pollinations": _as_list(getattr(config, "POLLINATIONS_MODEL", "openai"), ["openai"]),
        }

        self.order = ["gemini", "groq", "pollinations"]
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.cooldown = self.cooldown_until
        self.fail_count = {k: 0 for k in self.clients}
        self.model_cooldown = {}
        self.last_model = ""

        self.model_cooldown = {}
        self.model_stats = {}
        self.stats = {}
        today = time.strftime("%Y-%m-%d", time.gmtime())
        for k in self.clients:
            self.stats[k] = {
                "total": 0,
                "ok": 0,
                "err": 0,
                "total_ms": 0,
                "day": today,
                "day_calls": 0,
                "last_used": 0.0,
                "last_err": "",
                "last_err_ts": 0.0,
            }

    def _today_utc(self):
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _touch_day(self, name):
        today = time.strftime('%Y-%m-%d', time.gmtime())
        st = self.stats[name]
        if st.get('day') != today:
            st['day'] = today
            st['day_calls'] = 0

    def _is_available(self, name):
        return time.time() >= self.cooldown_until.get(name, 0.0)

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f"LLM {name} в кулдауне на {seconds} сек")

    def _mkey(self, name, model):
        return f"{name}:{model}"

    def _is_model_available(self, name, model):
        if not self._is_available(name):
            return False
        cd = self.model_cooldown.get(self._mkey(name, model), 0.0)
        return time.time() >= cd

    def _set_model_cooldown(self, name, model, seconds):
        key = self._mkey(name, model)
        self.model_cooldown[key] = time.time() + seconds
        logger.warning(f"LLM {key} в кулдауне на {seconds} сек")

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

    def _record_success(self, name, model, ms):
        self._touch_day(name)
        st = self.stats[name]
        st["total"] += 1
        st["ok"] += 1
        st["total_ms"] += ms
        st["day_calls"] += 1
        st["last_used"] = time.time()
        st["last_err"] = ""
        msd = self.model_stats.setdefault(
            self._mkey(name, model),
            {
                "provider": name,
                "model": model,
                "total": 0,
                "ok": 0,
                "err": 0,
                "total_ms": 0,
                "last_err": "",
                "last_err_ts": 0.0,
            },
        )
        msd["total"] += 1
        msd["ok"] += 1
        msd["total_ms"] += ms
        self.fail_count[name] = 0
        self.cooldown_until[name] = 0.0
        self.model_cooldown.pop(self._mkey(name, model), None)
        self.last_model = f"{name}:{model}"

    def _record_error(self, name, model, err_s):
        now = time.time()
        self._touch_day(name)
        st = self.stats[name]
        st["total"] += 1
        st["err"] += 1
        st["last_used"] = now
        st["last_err"] = err_s[:200]
        st["last_err_ts"] = now
        msd = self.model_stats.setdefault(
            self._mkey(name, model),
            {
                "provider": name,
                "model": model,
                "total": 0,
                "ok": 0,
                "err": 0,
                "total_ms": 0,
                "last_err": "",
                "last_err_ts": 0.0,
            },
        )
        msd["total"] += 1
        msd["err"] += 1
        msd["last_err"] = err_s[:200]
        msd["last_err_ts"] = now

        low = err_s.lower()
        if "429" in err_s or "rate limit" in low or "quota" in low or "too many requests" in low:
            if name == "groq":
                # Вычисляем, сколько секунд осталось до полуночи UTC
                import datetime as _dt
                _now = _dt.datetime.now(_dt.timezone.utc)
                _midnight = (_now + _dt.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
                _wait_sec = int((_midnight - _now).total_seconds())
                self._set_cooldown("groq", _wait_sec)
                self.fail_count["groq"] += 1
                self._set_model_cooldown(name, model, 3600)
            elif name == "gemini":
                self._set_model_cooldown(name, model, 90)
            else:
                self._set_cooldown(name, 60)
                self._set_model_cooldown(name, model, 60)
        elif "404" in err_s or "not found" in low or "does not exist" in low or "invalid model" in low:
            self._set_model_cooldown(name, model, 86400)
        elif "403" in err_s or "unauthorized" in low or "payment required" in low or "402" in err_s:
            if name == "gemini":
                self._set_model_cooldown(name, model, 600)
            else:
                self._set_cooldown(name, 300)
                self._set_model_cooldown(name, model, 300)
        elif "503" in err_s or "500" in err_s or "unavailable" in low or "overloaded" in low:
            self._set_model_cooldown(name, model, 45)
        else:
            self._set_model_cooldown(name, model, 20)
            self.fail_count[name] += 1

    def _build_candidates(self, vision=False, prefer=None, max_tokens=1000, messages=None):
        candidates = []
        seen = set()

        def add(name, model):
            key = (name, model)
            if key not in seen:
                seen.add(key)
                candidates.append(key)

        override = _as_list(self.models.get("gemini"), [])
        if vision:
            tier = GEMINI_VISION
        elif prefer == "gemini_fast":
            tier = GEMINI_FAST
        elif prefer == "gemini_smart":
            tier = GEMINI_SMART
        else:
            text_len = 0
            for m in messages or []:
                c = m.get("content")
                if isinstance(c, str):
                    text_len += len(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get("type") == "text":
                            text_len += len(part.get("text", ""))
            if text_len > 350 or max_tokens >= 1200:
                tier = GEMINI_SMART
            else:
                tier = GEMINI_FAST + [m for m in GEMINI_SMART if m not in GEMINI_FAST]

        if vision:
            for m in GEMINI_VISION:
                add("gemini", m)
            for m in tier:
                add("gemini", m)
            return candidates

        if prefer == "groq":
            for m in _as_list(self.models.get("groq"), ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]):
                add("groq", m)
            for m in override:
                add("gemini", m)
            for m in tier:
                add("gemini", m)
            for m in _as_list(self.models.get("pollinations"), ["openai"]):
                add("pollinations", m)
            return candidates

        if prefer == "pollinations":
            for m in _as_list(self.models.get("pollinations"), ["openai"]):
                add("pollinations", m)
            for m in override:
                add("gemini", m)
            for m in tier:
                add("gemini", m)
            for m in _as_list(self.models.get("groq"), ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]):
                add("groq", m)
            return candidates

        if prefer in ("gemini_smart", "gemini_fast") or max_tokens >= 1200:
            for m in override:
                add("gemini", m)
            for m in tier:
                add("gemini", m)
        else:
            for m in tier:
                add("gemini", m)
            for m in override:
                add("gemini", m)
        for m in _as_list(self.models.get("groq"), ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]):
            add("groq", m)
        for m in _as_list(self.models.get("pollinations"), ["openai"]):
            add("pollinations", m)
        return candidates

    async def chat(self, messages, max_tokens=1000, vision=False, prefer=None):
        messages = _normalize_messages(messages)
        candidates = self._build_candidates(vision=vision, prefer=prefer, max_tokens=max_tokens, messages=messages)
        last_error = None
        gemini_tried = 0
        gemini_failed = 0
        for name, model in candidates:
            if name == "gemini":
                gemini_tried += 1
            if not self._is_model_available(name, model):
                if name == "gemini":
                    gemini_failed += 1
                continue
            try:
                prep = self._prepare_messages(name, messages, vision=vision)
                t0 = time.time()
                client = self.clients[name]
                req_max = max(int(max_tokens or 1000), 1000) if name == "gemini" else max_tokens
                resp = await client.chat.completions.create(
                    model=model,
                    messages=prep,
                    max_tokens=req_max,
                                    )
                ms = int((time.time() - t0) * 1000)
                text = (resp.choices[0].message.content or "").strip()
                if not text:
                    raise Exception("empty response")
                self._record_success(name, model, ms)
                logger.info(f"LLM ответил через {name}:{model} за {ms}мс")
                return text, name
            except Exception as e:
                last_error = e
                err_s = str(e)
                logger.warning(f"LLM {name}/{model} ошибка: {err_s[:200]}")
                self._record_error(name, model, err_s)
                if name == "gemini":
                    gemini_failed += 1
        if gemini_tried > 0 and gemini_failed >= gemini_tried:
            self._set_cooldown("gemini", 20)
        if last_error:
            raise last_error
        raise Exception("Все LLM-провайдеры в кулдауне или недоступны")

    async def chat_stream(self, messages, max_tokens=1000, vision=False, prefer=None):
        messages = _normalize_messages(messages)
        candidates = self._build_candidates(vision=vision, prefer=prefer, max_tokens=max_tokens, messages=messages)
        usable = [(n, m) for (n, m) in candidates if self._is_model_available(n, m)]
        if not usable:
            raise Exception('Все LLM-провайдеры в кулдауне или недоступны')

        opened = []

        async def _start_one(name, model):
            prep = self._prepare_messages(name, messages, vision=vision)
            t0 = time.time()
            client = self.clients[name]
            req_max = max(int(max_tokens or 900), 900) if name == 'gemini' else max_tokens
            stream_resp = await client.chat.completions.create(
                model=model,
                messages=prep,
                max_tokens=req_max,
                stream=True,
            )
            opened.append(stream_resp)
            it = stream_resp.__aiter__()
            first_text = ''
            while True:
                ch = await asyncio.wait_for(it.__anext__(), timeout=6.0)
                if ch.choices:
                    delta = ch.choices[0].delta
                    txt = getattr(delta, 'content', None)
                    if txt:
                        first_text = txt
                        break
            ms = int((time.time() - t0) * 1000)
            return {
                'name': name,
                'model': model,
                'ms': ms,
                'stream': stream_resp,
                'first': first_text,
            }

        tasks = []
        t_map = {}
        first_name, first_model = usable[0]
        t1 = asyncio.create_task(_start_one(first_name, first_model))
        tasks.append(t1)
        t_map[t1] = (first_name, first_model)

        done, pending = await asyncio.wait(tasks, timeout=0.8, return_when=asyncio.FIRST_COMPLETED)

        if not done:
            for name, model in usable[1:4]:
                if not self._is_model_available(name, model):
                    continue
                tk = asyncio.create_task(_start_one(name, model))
                tasks.append(tk)
                t_map[tk] = (name, model)
            done, pending = await asyncio.wait(tasks, timeout=5.5, return_when=asyncio.FIRST_COMPLETED)

        winner = None
        last_err = None
        for tk in list(done):
            try:
                winner = tk.result()
                break
            except Exception as e:
                last_err = e
                n, m = t_map.get(tk, ('unknown', 'unknown'))
                if n != 'gemini':
                    logger.info(f'hedged task {n}/{m} skipped: {e}')

        if winner is None and pending:
            done2, _ = await asyncio.wait(pending, timeout=4.0, return_when=asyncio.FIRST_COMPLETED)
            for tk in done2:
                try:
                    winner = tk.result()
                    break
                except Exception as e:
                    last_err = e
                    n, m = t_map.get(tk, ('unknown', 'unknown'))
                    self._record_error(n, m, str(e))

        for tk in tasks:
            if not tk.done():
                tk.cancel()

        if winner is None:
            for st in opened:
                try:
                    await st.close()
                except Exception:
                    pass
            text, prov = await self.chat(messages, max_tokens=max_tokens, vision=vision, prefer=prefer)
            async def _gen_fb(t=text):
                yield t
            return _gen_fb(), prov

        for st in opened:
            if st is not winner['stream']:
                try:
                    await st.close()
                except Exception:
                    pass

        self._record_success(winner['name'], winner['model'], winner['ms'])
        logger.info(f"LLM stream стартовал через {winner['name']}:{winner['model']} за {winner['ms']}мс")

        async def _gen(w=winner):
            yield w['first']
            try:
                async for ch in w['stream']:
                    if ch.choices:
                        delta = ch.choices[0].delta
                        txt = getattr(delta, 'content', None)
                        if txt:
                            yield txt
            except Exception as e:
                logger.warning(f"stream mid error {w['name']}/{w['model']}: {e}")

        return _gen(), winner['name']

    def get_stats_snapshot(self):
        now = time.time()
        providers = []
        for name in self.order:
            if name not in self.clients:
                continue
            self._touch_day(name)
            st = self.stats[name]
            cd = max(0, int(self.cooldown_until.get(name, 0.0) - now))
            ok = int(st["ok"])
            total = int(st["total"])
            err = int(st["err"])
            avg_ms = int(st["total_ms"] / ok) if ok > 0 else 0
            models_list = []
            for mk, mv in self.model_stats.items():
                if mv.get("provider") == name:
                    mcd = max(0, int(self.model_cooldown.get(mk, 0.0) - now))
                    mok = int(mv.get("ok", 0))
                    mavg = int(mv.get("total_ms", 0) / mok) if mok > 0 else 0
                    models_list.append({
                        "model": mv["model"],
                        "cooldown_sec": mcd,
                        "available": mcd <= 0,
                        "total": int(mv.get("total", 0)),
                        "ok": mok,
                        "err": int(mv.get("err", 0)),
                        "avg_ms": mavg,
                        "last_err": mv.get("last_err", ""),
                    })
            configured = []
            if name == "gemini":
                configured = _as_list(self.models.get("gemini"), []) + GEMINI_SMART
            else:
                configured = _as_list(self.models.get(name), [])
            seen_m = {m["model"] for m in models_list}
            for cm in configured:
                if cm not in seen_m:
                    mk = f"{name}:{cm}"
                    mcd = max(0, int(self.model_cooldown.get(mk, 0.0) - now))
                    models_list.append({
                        "model": cm,
                        "cooldown_sec": mcd,
                        "available": mcd <= 0,
                        "total": 0,
                        "ok": 0,
                        "err": 0,
                        "avg_ms": 0,
                        "last_err": "",
                    })
            providers.append({
                "name": name,
                "cooldown_sec": cd,
                "available": cd <= 0,
                "fail_count": int(self.fail_count.get(name, 0)),
                "total": total,
                "ok": ok,
                "err": err,
                "avg_ms": avg_ms,
                "day_calls": int(st.get("day_calls", 0)),
                "last_used": float(st.get("last_used", 0.0)),
                "last_err": st.get("last_err", ""),
                "models": models_list,
                "success_rate": (ok / total) if total > 0 else 0.0,
            })
        return {"providers": providers, "now": now, "last_model": self.last_model}


router = LLMRouter()

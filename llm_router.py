import asyncio
import datetime
import logging
import os
import time
from openai import AsyncOpenAI
import config

logger = logging.getLogger(__name__)

GEMINI_FAST = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
]

GEMINI_SMART = [
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-3.5-flash-lite",
]

GEMINI_VISION = [
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
]

GROQ_MODELS = [
    "openai/gpt-oss-20b",
    "openai/gpt-oss-120b",
]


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


def _parse_groq_keys():
    keys = []
    multi = os.getenv("GROQ_API_KEYS") or os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY", "")
    for k in str(multi).split(","):
        k = k.strip()
        if k and k not in keys:
            keys.append(k)
    for i in range(1, 10):
        k = (os.getenv(f"GROQ_API_KEY_{i}") or "").strip()
        if k and k not in keys:
            keys.append(k)
    return keys or [""]


def _estimate_messages_tokens(messages):
    total = 0
    for m in messages or []:
        c = m.get("content")
        if isinstance(c, str):
            total += len(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, dict):
                    if part.get("type") == "text":
                        total += len(part.get("text", ""))
                    elif part.get("type") == "image_url":
                        total += 800
    return max(1, total // 4)


class LLMRouter:
    def __init__(self):
        self.groq_keys = _parse_groq_keys()
        gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        poll_key = (
            os.getenv("POLLINATIONS_API_KEY")
            or getattr(config, "POLLINATIONS_API_KEY", "")
            or "empty"
        )

        self.groq_clients = []
        groq_base = os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
        for k in self.groq_keys:
            self.groq_clients.append(
                AsyncOpenAI(
                    api_key=k,
                    base_url=groq_base,
                    timeout=60.0,
                    max_retries=0,
                )
            )
        self.groq_key_cooldown = {i: 0.0 for i in range(len(self.groq_clients))}

        self.clients = {
            "gemini": AsyncOpenAI(
                api_key=gemini_key,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                timeout=60.0,
                max_retries=0,
            ),
            "groq": self.groq_clients[0],
            "pollinations": AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv(
                    "POLLINATIONS_BASE_URL",
                    getattr(config, "POLLINATIONS_BASE_URL", "https://gen.pollinations.ai/v1"),
                ),
                timeout=60.0,
                max_retries=0,
            ),
        }

        self.models = {
            "gemini": list(GEMINI_FAST),
            "groq": list(GROQ_MODELS),
            "pollinations": _as_list(getattr(config, "POLLINATIONS_MODEL", "openai"), ["openai"]),
        }

        self.order = ["gemini", "groq", "pollinations"]
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.cooldown = self.cooldown_until
        self.fail_count = {k: 0 for k in self.clients}
        self.last_model = ""

        self.model_cooldown = {}
        self.model_stats = {}
        self.stats = {}
        today = time.strftime("%Y-%m-%d", time.gmtime())
        for k in self.clients:
            self.stats[k] = {
                "total": 0, "ok": 0, "err": 0, "total_ms": 0,
                "day": today, "day_calls": 0,
                "last_used": 0.0, "last_err": "", "last_err_ts": 0.0,
                "tokens_in": 0, "tokens_out": 0,
            }

    def _today_utc(self):
        return time.strftime("%Y-%m-%d", time.gmtime())

    def _touch_day(self, name):
        st = self.stats[name]
        today = self._today_utc()
        if st.get("day") != today:
            st["day"] = today
            st["day_calls"] = 0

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
        return messages

    def _add_tokens(self, name, in_tok=0, out_tok=0):
        st = self.stats.get(name)
        if not st:
            return
        try:
            st["tokens_in"] = int(st.get("tokens_in", 0)) + int(in_tok or 0)
            st["tokens_out"] = int(st.get("tokens_out", 0)) + int(out_tok or 0)
        except Exception:
            pass

    def _record_success(self, name, model, ms, in_tok=0, out_tok=0):
        self._touch_day(name)
        st = self.stats[name]
        st["total"] += 1
        st["ok"] += 1
        st["total_ms"] += ms
        st["day_calls"] += 1
        st["last_used"] = time.time()
        st["last_err"] = ""
        st["tokens_in"] = int(st.get("tokens_in", 0)) + int(in_tok or 0)
        st["tokens_out"] = int(st.get("tokens_out", 0)) + int(out_tok or 0)
        msd = self.model_stats.setdefault(
            self._mkey(name, model),
            {"provider": name, "model": model, "total": 0, "ok": 0, "err": 0, "total_ms": 0, "last_err": "", "last_err_ts": 0.0},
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
        st["day_calls"] += 1
        st["last_used"] = now
        st["last_err"] = err_s[:200]
        st["last_err_ts"] = now
        msd = self.model_stats.setdefault(
            self._mkey(name, model),
            {"provider": name, "model": model, "total": 0, "ok": 0, "err": 0, "total_ms": 0, "last_err": "", "last_err_ts": 0.0},
        )
        msd["total"] += 1
        msd["err"] += 1
        msd["last_err"] = err_s[:200]
        msd["last_err_ts"] = now

        low = err_s.lower()
        if "429" in err_s or "rate limit" in low or "quota" in low or "too many requests" in low:
            self._set_model_cooldown(name, model, 45)
        elif "404" in err_s or "not found" in low or "does not exist" in low or "invalid model" in low:
            self._set_model_cooldown(name, model, 86400)
        elif "503" in err_s or "500" in err_s or "unavailable" in low or "overloaded" in low:
            self._set_model_cooldown(name, model, 20)
        else:
            self._set_model_cooldown(name, model, 10)
            self.fail_count[name] += 1

    async def _try_groq(self, messages, max_tokens=2048, vision=False):
        prep = self._prepare_messages("groq", messages, vision=vision)
        last_err = None
        now = time.time()
        any_tried = False
        for model in GROQ_MODELS:
            if time.time() < self.model_cooldown.get(self._mkey("groq", model), 0.0):
                continue
            for idx, client in enumerate(self.groq_clients):
                if now < self.groq_key_cooldown.get(idx, 0.0):
                    continue
                any_tried = True
                try:
                    t0 = time.time()
                    resp = await client.chat.completions.create(
                        model=model,
                        messages=prep,
                        max_tokens=max_tokens,
                    )
                    ms = int((time.time() - t0) * 1000)
                    text = (resp.choices[0].message.content or "").strip()
                    if not text:
                        raise Exception("empty response")
                    usage = getattr(resp, "usage", None)
                    if usage:
                        in_tok = getattr(usage, "prompt_tokens", 0) or 0
                        out_tok = getattr(usage, "completion_tokens", 0) or 0
                    else:
                        in_tok = _estimate_messages_tokens(messages)
                        out_tok = max(1, len(text) // 4)
                    self._record_success("groq", model, ms, in_tok, out_tok)
                    logger.info(f"LLM ответил через groq:{model} (key#{idx+1}) за {ms}мс")
                    return text, "groq"
                except Exception as e:
                    last_err = e
                    err_s = str(e)
                    low = err_s.lower()
                    logger.warning(f"LLM groq/{model} key#{idx+1} ошибка: {err_s[:180]}")
                    if "429" in err_s or "rate limit" in low or "quota" in low:
                        self.groq_key_cooldown[idx] = time.time() + 45
                        self._set_model_cooldown("groq", model, 45)
                        if len(self.groq_clients) == 1:
                            break
                        continue
                    if "404" in err_s or "not found" in low or "does not exist" in low:
                        self._set_model_cooldown("groq", model, 86400)
                        break
                    self.groq_key_cooldown[idx] = time.time() + 10
                    break

        if any_tried:
            if last_err:
                self._record_error("groq", GROQ_MODELS[0], str(last_err))
                self._set_cooldown("groq", 45)
                self.fail_count["groq"] += 1
                raise last_err
        raise Exception("Groq временно недоступен")

    def _build_candidates(self, vision=False, prefer=None, max_tokens=2048, messages=None):
        candidates = []
        seen = set()

        def add(name, model):
            key = (name, model)
            if key not in seen:
                seen.add(key)
                candidates.append(key)

        text_len = 0
        for m in messages or []:
            if m.get("role") == "user":
                c = m.get("content")
                if isinstance(c, str):
                    text_len += len(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get("type") == "text":
                            text_len += len(part.get("text", ""))

        if vision:
            tier = GEMINI_VISION
        elif prefer == "gemini_smart" or max_tokens >= 1100 or text_len > 400:
            tier = GEMINI_SMART
        else:
            tier = GEMINI_FAST

        if prefer == "groq":
            for m in GROQ_MODELS:
                add("groq", m)
            for m in tier:
                add("gemini", m)
            return candidates

        for m in tier:
            add("gemini", m)
        for m in GROQ_MODELS:
            add("groq", m)
        for m in _as_list(self.models.get("pollinations"), ["openai"]):
            add("pollinations", m)
        return candidates

    async def chat(self, messages, max_tokens=2048, vision=False, prefer=None):
        messages = _normalize_messages(messages)
        candidates = self._build_candidates(vision=vision, prefer=prefer, max_tokens=max_tokens, messages=messages)
        last_error = None
        groq_tried = False
        for name, model in candidates:
            if name == "groq":
                if not self._is_available("groq"):
                    continue
                if groq_tried:
                    continue
                groq_tried = True
                try:
                    return await self._try_groq(messages, max_tokens=max_tokens, vision=vision)
                except Exception as e:
                    last_error = e
                    continue
            if not self._is_model_available(name, model):
                continue
            try:
                prep = self._prepare_messages(name, messages, vision=vision)
                t0 = time.time()
                client = self.clients[name]
                req_max = max(int(max_tokens or 600), 600) if name == "gemini" else max_tokens
                resp = await client.chat.completions.create(
                    model=model,
                    messages=prep,
                    max_tokens=req_max,
                )
                ms = int((time.time() - t0) * 1000)
                text = (resp.choices[0].message.content or "").strip()
                if not text:
                    raise Exception("empty response")
                usage = getattr(resp, "usage", None)
                if usage:
                    in_tok = getattr(usage, "prompt_tokens", 0) or 0
                    out_tok = getattr(usage, "completion_tokens", 0) or 0
                else:
                    in_tok = _estimate_messages_tokens(messages)
                    out_tok = max(1, len(text) // 4)
                self._record_success(name, model, ms, in_tok, out_tok)
                logger.info(f"LLM ответил через {name}:{model} за {ms}мс")
                return text, name
            except Exception as e:
                last_error = e
                err_s = str(e)
                logger.warning(f"LLM {name}/{model} ошибка: {err_s[:200]}")
                self._record_error(name, model, err_s)
        if last_error:
            raise last_error
        raise Exception("Все LLM-провайдеры в кулдауне или недоступны")

    async def chat_stream(self, messages, max_tokens=2048, vision=False, prefer=None):
        messages = _normalize_messages(messages)
        candidates = self._build_candidates(vision=vision, prefer=prefer, max_tokens=max_tokens, messages=messages)
        usable = [(n, m) for (n, m) in candidates if (n == "groq" and self._is_available("groq")) or self._is_model_available(n, m)]
        if not usable:
            raise Exception("Все LLM-провайдеры в кулдауне или недоступны")

        est_in = _estimate_messages_tokens(messages)
        opened = []

        async def _start_one(name, model):
            if name == "groq":
                text, prov = await self._try_groq(messages, max_tokens=max_tokens, vision=vision)
                return {"name": prov, "model": model, "ms": 0, "stream": None, "first": text, "full_text": text, "in_tok": est_in}
            prep = self._prepare_messages(name, messages, vision=vision)
            t0 = time.time()
            client = self.clients[name]
            req_max = max(int(max_tokens or 600), 600) if name == "gemini" else max_tokens
            stream_resp = await client.chat.completions.create(
                model=model,
                messages=prep,
                max_tokens=req_max,
                stream=True,
            )
            opened.append(stream_resp)
            it = stream_resp.__aiter__()
            first_text = ""
            while True:
                ch = await asyncio.wait_for(it.__anext__(), timeout=3.5)
                if ch.choices:
                    delta = ch.choices[0].delta
                    txt = getattr(delta, "content", None)
                    if txt:
                        first_text = txt
                        break
            ms = int((time.time() - t0) * 1000)
            return {"name": name, "model": model, "ms": ms, "stream": stream_resp, "first": first_text, "full_text": None, "in_tok": est_in}

        gemini_usable = [(n, m) for (n, m) in usable if n == "gemini"]
        race_pool = gemini_usable[:2] if gemini_usable else usable[:2]

        tasks = []
        t_map = {}
        first_name, first_model = race_pool[0]
        t1 = asyncio.create_task(_start_one(first_name, first_model))
        tasks.append(t1)
        t_map[t1] = (first_name, first_model)

        done, pending = await asyncio.wait(tasks, timeout=0.55, return_when=asyncio.FIRST_COMPLETED)

        if not done and len(race_pool) > 1:
            second_name, second_model = race_pool[1]
            t2 = asyncio.create_task(_start_one(second_name, second_model))
            tasks.append(t2)
            t_map[t2] = (second_name, second_model)
            done, pending = await asyncio.wait(tasks, timeout=2.5, return_when=asyncio.FIRST_COMPLETED)

        winner = None
        for tk in list(done):
            try:
                winner = tk.result()
                break
            except Exception as e:
                n, m = t_map.get(tk, ("unknown", "unknown"))
                logger.warning(f"hedged task {n}/{m} err: {e}")

        if winner is None and pending:
            done2, _ = await asyncio.wait(pending, timeout=2.0, return_when=asyncio.FIRST_COMPLETED)
            for tk in done2:
                try:
                    winner = tk.result()
                    break
                except Exception as e:
                    n, m = t_map.get(tk, ("unknown", "unknown"))
                    logger.warning(f"hedged task {n}/{m} err: {e}")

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
            if st is not winner["stream"]:
                try:
                    await st.close()
                except Exception:
                    pass

        if winner.get("ms"):
            self._record_success(winner["name"], winner["model"], winner["ms"], winner.get("in_tok", est_in), 0)
            logger.info(f"LLM stream стартовал через {winner['name']}:{winner['model']} за {winner['ms']}мс")

        _wname = winner["name"]

        async def _gen(w=winner, _nm=_wname):
            out_chars = 0
            try:
                if w.get("full_text") is not None:
                    txt_full = w["full_text"] or ""
                    out_chars += len(txt_full)
                    if not w.get("ms"):
                        self._add_tokens(_nm, 0, max(1, out_chars // 4))
                    yield txt_full
                    return
                first = w.get("first") or ""
                out_chars += len(first)
                yield first
                async for ch in w["stream"]:
                    if ch.choices:
                        delta = ch.choices[0].delta
                        txt = getattr(delta, "content", None)
                        if txt:
                            out_chars += len(txt)
                            yield txt
            except Exception as e:
                logger.warning(f"stream mid error {w['name']}/{w['model']}: {e}")
            finally:
                try:
                    self._add_tokens(_nm, 0, max(1, out_chars // 4))
                except Exception:
                    pass

        return _gen(), winner["name"]

    def get_stats_snapshot(self):
        now = time.time()
        providers = []
        totals = {"tokens_in": 0, "tokens_out": 0}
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
            tin = int(st.get("tokens_in", 0))
            tout = int(st.get("tokens_out", 0))
            totals["tokens_in"] += tin
            totals["tokens_out"] += tout
            models_list = []
            for mk, mv in self.model_stats.items():
                if mv.get("provider") == name:
                    mcd = max(0, int(self.model_cooldown.get(mk, 0.0) - now))
                    mok = int(mv.get("ok", 0))
                    mavg = int(mv.get("total_ms", 0) / mok) if mok > 0 else 0
                    models_list.append({
                        "model": mv["model"], "cooldown_sec": mcd, "available": mcd <= 0,
                        "total": int(mv.get("total", 0)), "ok": mok, "err": int(mv.get("err", 0)),
                        "avg_ms": mavg, "last_err": mv.get("last_err", ""),
                    })
            configured = list(self.models.get(name, []))
            seen_m = {m["model"] for m in models_list}
            for cm in configured:
                if cm not in seen_m:
                    mk = f"{name}:{cm}"
                    mcd = max(0, int(self.model_cooldown.get(mk, 0.0) - now))
                    models_list.append({
                        "model": cm, "cooldown_sec": mcd, "available": mcd <= 0,
                        "total": 0, "ok": 0, "err": 0, "avg_ms": 0, "last_err": "",
                    })
            providers.append({
                "name": name, "cooldown_sec": cd, "available": cd <= 0,
                "fail_count": int(self.fail_count.get(name, 0)),
                "total": total, "ok": ok, "err": err, "avg_ms": avg_ms,
                "day_calls": int(st.get("day_calls", 0)),
                "last_used": float(st.get("last_used", 0.0)),
                "last_err": st.get("last_err", ""),
                "models": models_list,
                "success_rate": (ok / total) if total > 0 else 0.0,
                "tokens_in": tin, "tokens_out": tout,
            })
        return {"providers": providers, "now": now, "last_model": self.last_model, "totals": totals}


router = LLMRouter()

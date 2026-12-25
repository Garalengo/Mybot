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
    if ',' in s:
        return [x.strip() for x in s.split(',') if x.strip()]
    return [s]

def _normalize_messages(messages):
    out = []
    for m in messages or []:
        role = m.get('role') or 'user'
        content = m.get('content')
        if content is None:
            content = ''
        elif not isinstance(content, (str, list)):
            content = str(content)
        out.append({'role': role, 'content': content})
    if not out:
        out = [{'role': 'user', 'content': 'ping'}]
    return out

class LLMRouter:
    def __init__(self):
        groq_key = os.getenv('GROQ_API_KEY') or os.getenv('OPENAI_API_KEY', '')
        gemini_key = os.getenv('GEMINI_API_KEY') or os.getenv('OPENAI_API_KEY', '')
        poll_key = os.getenv('POLLINATIONS_API_KEY') or getattr(config, 'POLLINATIONS_API_KEY', '') or 'empty'

        self.clients = {
            'gemini': AsyncOpenAI(
                api_key=gemini_key,
                base_url='https://generativelanguage.googleapis.com/v1beta/openai/',
                timeout=600.0,
            ),
            'groq': AsyncOpenAI(
                api_key=groq_key,
                base_url=os.getenv('GROQ_BASE_URL', 'https://api.groq.com/openai/v1'),
                timeout=600.0,
            ),
            'pollinations': AsyncOpenAI(
                api_key=poll_key,
                base_url=os.getenv('POLLINATIONS_BASE_URL', getattr(config, 'POLLINATIONS_BASE_URL', 'https://gen.pollinations.ai/v1')),
                timeout=600.0,
            ),
        }

        self.models = {
            'gemini': ['gemini-3.5-flash-lite', 'gemini-flash-latest', 'gemini-3.8-flash', 'gemini-2.0-flash'],
            'groq': ['openai/gpt-oss-20b', 'openai/gpt-oss-120b'],
            'pollinations': ['openai'],
        }

        self.order = ['gemini', 'groq', 'pollinations']
        self.cooldown_until = {k: 0.0 for k in self.clients}
        self.cooldown = self.cooldown_until
        self.fail_count = {k: 0 for k in self.clients}
        self.last_model = ''
        self.stats = {}
        for k in self.clients:
            self.stats[k] = {
                'total': 0,
                'ok': 0,
                'err': 0,
                'total_ms': 0,
                'day': time.strftime('%Y-%m-%d', time.gmtime()),
                'day_calls': 0,
                'last_used': 0.0,
                'last_err': '',
                'last_err_ts': 0.0,
            }

    def _today_utc(self):
        return time.strftime('%Y-%m-%d', time.gmtime())

    def _touch_day(self, name):
        st = self.stats[name]
        today = self._today_utc()
        if st.get('day') != today:
            st['day'] = today
            st['day_calls'] = 0

    def _is_available(self, name):
        return time.time() >= self.cooldown_until.get(name, 0.0)

    def _set_cooldown(self, name, seconds):
        self.cooldown_until[name] = time.time() + seconds
        logger.warning(f'LLM {name} в кулдауне на {seconds} сек')

    def _prepare_messages(self, name, messages, vision=False):
        if vision and name in ('groq', 'pollinations'):
            out = []
            for m in messages:
                c = m.get('content')
                if isinstance(c, list):
                    texts = [x.get('text', '') for x in c if x.get('type') == 'text']
                    out.append({'role': m['role'], 'content': ' '.join(texts).strip() or '[фото]'})
                else:
                    out.append({'role': m['role'], 'content': c or ''})
            return out
        return messages

    async def _try_provider(self, name, messages, max_tokens, vision):
        client = self.clients[name]
        models = _as_list(self.models.get(name), [])
        last_err = None
        self._touch_day(name)
        st = self.stats[name]

        for model in models:
            t0 = time.time()
            try:
                prep = self._prepare_messages(name, messages, vision=vision)
                resp = await client.chat.completions.create(
                    model=model,
                    messages=prep,
                    max_tokens=max_tokens,
                )
                ms = int((time.time() - t0) * 1000)
                text = resp.choices[0].message.content or ''
                self.fail_count[name] = 0
                self.cooldown_until[name] = 0.0
                self.last_model = f'{name}:{model}'
                st['total'] += 1
                st['ok'] += 1
                st['total_ms'] += ms
                st['day_calls'] += 1
                st['last_used'] = time.time()
                return text.strip()
            except Exception as e:
                last_err = e
                err_s = str(e)
                st['total'] += 1
                st['err'] += 1
                st['last_used'] = time.time()
                st['last_err'] = err_s[:160]
                st['last_err_ts'] = time.time()
                logger.warning(f'LLM {name}/{model} ошибка: {err_s[:200]}')

                if '429' in err_s or 'rate limit' in err_s.lower():
                    if name == 'groq':
                        self._set_cooldown(name, 3600)
                        self.fail_count[name] += 1
                        break
                    self._set_cooldown(name, 60)
                    self.fail_count[name] += 1
                    break

                if '404' in err_s or 'not found' in err_s.lower() or 'invalid model' in err_s.lower():
                    continue

                self.fail_count[name] += 1
                self._set_cooldown(name, 15)
                break

        if last_err:
            raise last_err
        raise Exception(f'{name}: нет доступных моделей')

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
            if vision and name in ('groq', 'pollinations'):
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
        raise Exception('Все LLM-провайдеры в кулдауне или недоступны')

    async def chat_stream(self, messages, max_tokens=1000, vision=False, prefer=None):
        text, provider = await self.chat(messages, max_tokens=max_tokens, vision=vision, prefer=prefer)
        async def _gen():
            step = max(1, len(text) // 8)
            for i in range(0, len(text), step):
                yield text[i:i+step]
                await asyncio.sleep(0.02)
        return _gen(), provider

    def get_stats_snapshot(self):
        now = time.time()
        names = list(self.order)
        for k in self.clients:
            if k not in names:
                names.append(k)
        providers = []
        for name in names:
            if name not in self.clients:
                continue
            self._touch_day(name)
            st = self.stats.get(name, {})
            cd = max(0, int(self.cooldown_until.get(name, 0.0) - now))
            ok = int(st.get('ok', 0))
            total = int(st.get('total', 0))
            err = int(st.get('err', 0))
            avg_ms = int(st.get('total_ms', 0) / ok) if ok > 0 else 0
            providers.append({
                'name': name,
                'models': list(self.models.get(name, [])),
                'cooldown_sec': cd,
                'available': cd <= 0,
                'fail_count': int(self.fail_count.get(name, 0)),
                'total': total,
                'ok': ok,
                'err': err,
                'avg_ms': avg_ms,
                'day_calls': int(st.get('day_calls', 0)),
                'last_used': float(st.get('last_used', 0.0)),
                'last_err': st.get('last_err', ''),
            })
        return {'providers': providers, 'now': now, 'last_model': self.last_model}

router = LLMRouter()

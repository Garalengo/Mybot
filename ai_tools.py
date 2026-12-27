import json
import logging
import os
import re

from openai import AsyncOpenAI

from tools_lib import TOOLS, run_tool

logger = logging.getLogger(__name__)

_client = None


def _get_client():
    global _client
    if _client is None:
        key = os.getenv("GEMINI_API_KEY") or ""
        _client = AsyncOpenAI(
            api_key=key,
            base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
            timeout=40.0,
            max_retries=0,
        )
    return _client


TOOL_TRIGGERS = (
    "погод", "температур", "дожд", "снег", "ветер",
    "биткоин", "bitcoin", "btc", "эфир", "ethereum", "eth", "крипт",
    "найди", "поищи", "погугли", "загугли", "новости", "что нового",
    "посчитай", "вычисли", "сколько будет",
)

_MATH_RE = re.compile(r"^[\d\s\+\-\*/\.\(\)\^%]+$")


def needs_tools(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t or len(t) > 500:
        return False
    if _MATH_RE.match(t) and any(ch.isdigit() for ch in t):
        return True
    return any(k in t for k in TOOL_TRIGGERS)


async def ask_with_tools(messages, max_tokens=800):
    client = _get_client()
    models = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.5-flash"]
    for model in models:
        try:
            msgs_local = [dict(m) for m in messages]
            for _ in range(3):
                resp = await client.chat.completions.create(
                    model=model,
                    messages=msgs_local,
                    max_tokens=max_tokens,
                    tools=TOOLS,
                    tool_choice="auto",
                )
                msg = resp.choices[0].message
                tool_calls = getattr(msg, "tool_calls", None)
                if not tool_calls:
                    txt = (msg.content or "").strip()
                    return txt or None
                assistant_msg = {"role": "assistant", "content": msg.content or ""}
                assistant_msg["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                    }
                    for tc in tool_calls
                ]
                msgs_local.append(assistant_msg)
                for tc in tool_calls:
                    name = tc.function.name
                    raw = tc.function.arguments or "{}"
                    try:
                        args = json.loads(raw)
                    except Exception:
                        args = {}
                    result = await run_tool(name, args)
                    msgs_local.append({"role": "tool", "tool_call_id": tc.id, "content": str(result)[:2000]})
            resp = await client.chat.completions.create(model=model, messages=msgs_local, max_tokens=max_tokens)
            return (resp.choices[0].message.content or "").strip() or None
        except Exception as e:
            logger.warning(f"ask_with_tools {model} err: {e}")
            continue
    return None

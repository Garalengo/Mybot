import os
import base64
import random
import urllib.parse
import logging
import time
import aiohttp

logger = logging.getLogger(__name__)
_gemini_dead_until = 0.0


async def gemini_image(prompt: str):
    global _gemini_dead_until
    if time.time() < _gemini_dead_until:
        return None
    key = os.getenv("GEMINI_API_KEY") or ""
    if not key:
        return None
    models = ["gemini-2.5-flash-image"]
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"responseModalities": ["IMAGE"]}
        }
        headers = {"Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, headers=headers, timeout=30) as r:
                    if r.status == 429:
                        logger.warning(f"gemini image {model}: HTTP 429 — отключаю на 1ч")
                        _gemini_dead_until = time.time() + 3600
                        return None
                    if r.status != 200:
                        logger.warning(f"gemini image {model}: HTTP {r.status}")
                        continue
                    data = await r.json()
                    for cand in data.get("candidates", []):
                        content = cand.get("content") or {}
                        for part in content.get("parts", []):
                            inline = part.get("inlineData") or part.get("inline_data")
                            if inline and inline.get("data"):
                                return base64.b64decode(inline["data"])
        except Exception as e:
            logger.warning(f"gemini image {model} err: {e}")
    return None


async def pollinations_image(prompt: str, model="sana", width=768, height=768):
    """Бесплатный классический эндпоинт Pollinations. Модель sana, лимит 45 сек/IP."""
    params = {
        "width": width,
        "height": height,
        "model": model,
        "seed": str(random.randint(1, 999999)),
    }
    # nologo не передаём — в бесплатном режиме он может вызывать 400
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?{qs}"

    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=60) as r:
                if r.status == 200:
                    ct = r.headers.get("Content-Type", "")
                    if "image" in ct:
                        return await r.read()
                    else:
                        logger.warning(f"pollinations returned non-image: {ct}")
                        return None
                else:
                    logger.warning(f"pollinations HTTP {r.status}")
                    return None
    except Exception as e:
        logger.warning(f"pollinations err: {e}")
        return None


async def generate_image(prompt: str, model: str = "sana", width=768, height=768):
    # Сначала пробуем Pollinations (бесплатно)
    img = await pollinations_image(prompt, model=model, width=width, height=height)
    if img:
        return img
    # Если Pollinations не сработал — пробуем Gemini (если есть квота)
    return await gemini_image(prompt)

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
    models = ["gemini-2.5-flash-image", "gemini-2.0-flash-preview-image-generation"]
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {"contents": [{"parts": [{"text": prompt}]}],
                   "generationConfig": {"responseModalities": ["IMAGE"]}}
        headers = {"x-goog-api-key": key, "Content-Type": "application/json"}
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, headers=headers, timeout=15) as r:
                    if r.status in (404, 429, 403, 401):
                        logger.warning(f"gemini image {model}: HTTP {r.status} — отключаю на 1ч")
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


async def pollinations_image(prompt: str, model="flux", width=1024, height=1024):
    params = {"width": width, "height": height, "model": model,
              "nologo": "true", "seed": str(random.randint(1, 999999))}
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?{qs}"
    key = os.getenv("POLLINATIONS_API_KEY") or ""
    if key:
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=60) as r:
                    if r.status == 200:
                        return await r.read()
        except Exception as e:
            logger.warning(f"pollinations key err: {e}")
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=60) as r:
                if r.status == 200:
                    return await r.read()
    except Exception as e:
        logger.warning(f"pollinations anon err: {e}")
    return None


async def generate_image(prompt: str, model: str = "flux", width=1024, height=1024):
    img = await pollinations_image(prompt, model=model, width=width, height=height)
    if img:
        return img
    return await gemini_image(prompt)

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


async def pollinations_image(prompt: str, model=None, width=1024, height=1024):
    # Бесплатный эндпоинт Pollinations теперь отдаёт модель sana и имеет лимит 45 сек/IP
    # Если есть ключ — можно использовать authenticated endpoint и другие модели (flux, zimage и т.д.)
    key = os.getenv("POLLINATIONS_API_KEY") or ""
    params = {"width": width, "height": height, "nologo": "true", "seed": str(random.randint(1, 999999))}
    
    if key:
        # Платный/аутентифицированный режим
        params["model"] = model or "flux"
        base = "https://gen.pollinations.ai/image"
        headers = {"Authorization": f"Bearer {key}"}
    else:
        # Бесплатный режим — используем sana (или flux, если он ещё работает)
        params["model"] = model or "sana"
        base = "https://image.pollinations.ai/prompt"
        headers = {}

    url = f"{base}/{urllib.parse.quote(prompt)}?{'&'.join(f'{k}={v}' for k, v in params.items())}"
    
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, headers=headers, timeout=60) as r:
                if r.status == 200:
                    content_type = r.headers.get("Content-Type", "")
                    if "image" in content_type:
                        return await r.read()
                    else:
                        # Pollinations может вернуть JSON с ошибкой под видом JPEG
                        logger.warning(f"pollinations вернул не изображение: {content_type}")
                        return None
                else:
                    logger.warning(f"pollinations HTTP {r.status}")
                    return None
    except Exception as e:
        logger.warning(f"pollinations err: {e}")
        return None


async def generate_image(prompt: str, model: str = "flux", width=1024, height=1024):
    img = await pollinations_image(prompt, model=model, width=width, height=height)
    if img:
        return img
    return await gemini_image(prompt)

import os
import base64
import random
import urllib.parse
import logging
import time
import asyncio
import aiohttp

logger = logging.getLogger(__name__)
_gemini_dead_until = 0.0


async def cloudflare_image(prompt: str, steps: int = 4):
    account_id = os.getenv("CF_ACCOUNT_ID")
    token = os.getenv("CF_API_TOKEN")
    if not account_id or not token:
        return None
    model = "@cf/black-forest-labs/flux-1-schnell"
    url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {"prompt": prompt, "steps": steps}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(url, json=payload, headers=headers, timeout=90) as r:
                if r.status == 200:
                    ct = r.headers.get("Content-Type", "")
                    if "image" in ct:
                        return await r.read()
                    data = await r.json()
                    image_b64 = data.get("result", {}).get("image")
                    if image_b64:
                        return base64.b64decode(image_b64)
                    return None
                body = await r.text()
                logger.warning(f"CF HTTP {r.status}: {body[:200]}")
                return None
    except Exception as e:
        logger.warning(f"CF err: {e}")
        return None


async def pollinations_image(prompt: str, model="sana", width=768, height=768, retries=2):
    params = {
        "width": width,
        "height": height,
        "model": model,
        "seed": str(random.randint(1, 999999)),
    }
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?{qs}"
    for attempt in range(retries):
        try:
            async with aiohttp.ClientSession() as s:
                async with s.get(url, timeout=60) as r:
                    if r.status == 200:
                        ct = r.headers.get("Content-Type", "")
                        if "image" in ct:
                            return await r.read()
                        return None
                    if r.status == 503 and attempt + 1 < retries:
                        await asyncio.sleep(3)
                        continue
                    logger.warning(f"pollinations HTTP {r.status}")
                    return None
        except Exception as e:
            logger.warning(f"pollinations err: {e}")
            if attempt + 1 < retries:
                await asyncio.sleep(3)
    return None


async def ai_horde_image(prompt: str, width=512, height=512):
    api_key = os.getenv("AI_HORDE_KEY", "0000000000")
    base = "https://aihorde.net/api/v2"
    headers = {"apikey": api_key, "Content-Type": "application/json"}
    payload = {
        "prompt": prompt,
        "params": {
            "width": width,
            "height": height,
            "steps": 20,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
        },
        "models": ["stable_diffusion"],
        "nsfw": False,
        "censor_nsfw": True,
    }
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{base}/generate/async", json=payload, headers=headers, timeout=30) as r:
                if r.status != 202:
                    return None
                data = await r.json()
                job_id = data.get("id")
                if not job_id:
                    return None
            for _ in range(20):
                await asyncio.sleep(3)
                async with s.get(f"{base}/generate/check/{job_id}", headers=headers) as r2:
                    status = await r2.json()
                    if status.get("finished"):
                        async with s.get(f"{base}/generate/status/{job_id}", headers=headers) as r3:
                            result = await r3.json()
                            gens = result.get("generations", [])
                            if gens and gens[0].get("img"):
                                return base64.b64decode(gens[0]["img"])
                        break
    except Exception as e:
        logger.warning(f"Horde err: {e}")
    return None


async def gemini_image(prompt: str):
    global _gemini_dead_until
    if time.time() < _gemini_dead_until:
        return None
    key = os.getenv("GEMINI_API_KEY") or ""
    if not key:
        return None
    model = "gemini-2.5-flash-image"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    headers = {"Content-Type": "application/json"}
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(url, json=payload, headers=headers, timeout=30) as r:
                if r.status == 429:
                    _gemini_dead_until = time.time() + 3600
                    return None
                if r.status != 200:
                    return None
                data = await r.json()
                for cand in data.get("candidates", []):
                    content = cand.get("content") or {}
                    for part in content.get("parts", []):
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            return base64.b64decode(inline["data"])
    except Exception:
        pass
    return None


async def generate_image_meta(prompt: str, model=None, width=1024, height=1024):
    t0 = time.time()

    img = await cloudflare_image(prompt)
    if img:
        return img, "Cloudflare FLUX", time.time() - t0

    img = await pollinations_image(prompt, model="sana", width=768, height=768)
    if img:
        return img, "Pollinations", time.time() - t0

    img = await ai_horde_image(prompt, width=512, height=512)
    if img:
        return img, "AI Horde", time.time() - t0

    img = await gemini_image(prompt)
    if img:
        return img, "Gemini", time.time() - t0

    return None, None, time.time() - t0


async def generate_image(prompt: str, model=None, width=1024, height=1024):
    img, _, _ = await generate_image_meta(prompt, model=model, width=width, height=height)
    return img

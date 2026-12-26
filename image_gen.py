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
            async with s.post(url, json=payload, headers=headers, timeout=60) as r:
                if r.status == 200:
                    ct = r.headers.get("Content-Type", "")
                    if "image" in ct:
                        return await r.read()
                    data = await r.json()
                    image_b64 = (data.get("result") or {}).get("image")
                    if image_b64:
                        return base64.b64decode(image_b64)
                    return None
                body = await r.text()
                logger.warning(f"CF HTTP {r.status}: {body[:200]}")
                return None
    except Exception as e:
        logger.warning(f"CF err: {e}")
        return None


async def ai_horde_image(prompt: str, width=768, height=768):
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
        "models": [
            "Flux.1-Schnell fp8 (Compact)",
            "AlbedoBase XL (SDXL)",
            "stable_diffusion",
        ],
        "nsfw": False,
        "censor_nsfw": True,
    }
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{base}/generate/async", json=payload, headers=headers, timeout=20) as r:
                if r.status not in (200, 202):
                    logger.warning(f"Horde async HTTP {r.status}")
                    return None
                data = await r.json()
                job_id = data.get("id")
                if not job_id:
                    return None
            for _ in range(18):
                await asyncio.sleep(2.5)
                async with s.get(f"{base}/generate/check/{job_id}", headers=headers) as r2:
                    status = await r2.json()
                    if status.get("is_possible") is False:
                        logger.warning("Horde: is_possible=False")
                        return None
                    if status.get("faulted"):
                        return None
                    if status.get("finished") or status.get("done"):
                        async with s.get(f"{base}/generate/status/{job_id}", headers=headers) as r3:
                            result = await r3.json()
                            gens = result.get("generations", [])
                            if gens and gens[0].get("img"):
                                return base64.b64decode(gens[0]["img"])
                        return None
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
    models = ["gemini-3.1-flash-image", "gemini-2.5-flash-image"]
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    headers = {"Content-Type": "application/json"}
    all_429 = True
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, headers=headers, timeout=40) as r:
                    if r.status == 429:
                        logger.warning(f"Gemini image {model}: HTTP 429")
                        continue
                    all_429 = False
                    if r.status != 200:
                        logger.warning(f"Gemini image {model}: HTTP {r.status}")
                        continue
                    data = await r.json()
                    for cand in data.get("candidates", []):
                        content = cand.get("content") or {}
                        for part in content.get("parts", []):
                            inline = part.get("inlineData") or part.get("inline_data")
                            if inline and inline.get("data"):
                                return base64.b64decode(inline["data"])
        except Exception as e:
            logger.warning(f"Gemini image {model} err: {e}")
            all_429 = False
    if all_429:
        _gemini_dead_until = time.time() + 1800
        logger.warning("Gemini image в кулдауне на 30 мин (429)")
    return None


async def pollinations_image(prompt: str, model="sana", width=768, height=768):
    params = {
        "width": width,
        "height": height,
        "model": model,
        "seed": str(random.randint(1, 999999)),
        "nologo": "true",
        "referrer": "DonbryiBot",
    }
    qs = "&".join(f"{k}={urllib.parse.quote(str(v))}" for k, v in params.items())
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt)}?{qs}"
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get(url, timeout=50) as r:
                if r.status == 200:
                    ct = r.headers.get("Content-Type", "")
                    if "image" in ct:
                        return await r.read()
                    logger.warning(f"pollinations non-image: {ct}")
                    return None
                logger.warning(f"pollinations HTTP {r.status}")
                return None
    except Exception as e:
        logger.warning(f"pollinations err: {e}")
        return None


async def generate_image_meta(prompt: str, model=None, width=1024, height=1024):
    t0 = time.time()

    # 1. Cloudflare FLUX (лучшее качество, но 10k neurons/день)
    img = await cloudflare_image(prompt)
    if img:
        return img, "Cloudflare FLUX", time.time() - t0

    # 2. AI Horde (бесплатно, без водяного знака)
    img = await ai_horde_image(prompt, width=768, height=768)
    if img:
        return img, "AI Horde", time.time() - t0

    # 3. Gemini Image (если есть квота)
    img = await gemini_image(prompt)
    if img:
        return img, "Gemini", time.time() - t0

    # 4. Pollinations — крайний резерв
    img = await pollinations_image(prompt, model="sana", width=768, height=768)
    if img:
        return img, "Pollinations", time.time() - t0

    return None, None, time.time() - t0


async def generate_image(prompt: str, model=None, width=1024, height=1024):
    img, _, _ = await generate_image_meta(prompt, model=model, width=width, height=height)
    return img

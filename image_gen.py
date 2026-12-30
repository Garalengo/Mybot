import os
import time
import json
import base64
import asyncio
import logging
import aiohttp

logger = logging.getLogger(__name__)

PROMPT_SYSTEM = (
    "You are an expert AI image prompt engineer. Translate the user's request (even if Russian) "
    "into a rich, detailed English prompt for a high-end text-to-image model. Include: main subject, "
    "environment, composition, lighting, colors, camera angle, artistic style, fine details, "
    "high resolution, masterpiece. Output ONLY the English prompt without explanations or quotes."
)

FAST_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
    "gemini-2.0-flash-lite",
    "gemini-2.0-flash",
    "gemini-2.5-flash",
    "gemini-1.5-flash",
]

QUALITY_SUFFIX = ", highly detailed, sharp focus, cinematic lighting, 8k, masterpiece, best quality"
NEGATIVE_PROMPT = "low quality, blurry, deformed, extra limbs, bad anatomy, text, watermark, ugly"


def public_provider_name(provider):
    s = str(provider or "").lower()
    if "groq" in s:
        return "GROQ"
    if "gemini" in s or "google" in s or "imagen" in s:
        return "Gemini"
    return "Pollinations"


async def _expand_prompt(prompt: str) -> str:
    prompt = (prompt or "").strip()
    if not prompt:
        return prompt
    gkey = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if gkey:
        url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
        headers = {"Authorization": f"Bearer {gkey}", "Content-Type": "application/json"}
        for model in FAST_MODELS:
            try:
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": PROMPT_SYSTEM},
                        {"role": "user", "content": prompt},
                    ],
                    "max_tokens": 300,
                    "temperature": 0.4,
                    "stream": False,
                }
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12, sock_read=8)) as s:
                    async with s.post(url, json=payload, headers=headers) as r:
                        if r.status == 200:
                            j = await r.json()
                            txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                            if txt and len(txt) > 5:
                                return txt.replace("\n", " ")
            except Exception as e:
                logger.warning(f"expand {model} err: {e}")

    okey = os.getenv("OPENAI_API_KEY")
    if okey:
        try:
            payload = {
                "model": os.getenv("OPENAI_EXPAND_MODEL", "gpt-4o-mini"),
                "messages": [
                    {"role": "system", "content": PROMPT_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 300,
                "temperature": 0.4,
            }
            headers = {"Authorization": f"Bearer {okey}", "Content-Type": "application/json"}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=14)) as s:
                async with s.post("https://api.openai.com/v1/chat/completions", json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                        if txt and len(txt) > 5:
                            return txt.replace("\n", " ")
        except Exception as e:
            logger.warning(f"openai expand err: {e}")

    return prompt


async def _translate_pic_prompt(mm, prompt: str) -> str:
    return await _expand_prompt(prompt)


async def _img_gemini(prompt: str) -> bytes:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        return b""
    headers = {"Content-Type": "application/json"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
        for model in ("gemini-2.5-flash-image", "gemini-2.5-flash-image-preview",
                      "gemini-2.0-flash-exp-image-generation", "gemini-2.0-flash-preview-image-generation"):
            for modalities in (["TEXT", "IMAGE"], ["IMAGE"]):
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                    payload = {
                        "contents": [{"parts": [{"text": f"Generate a high quality image: {prompt}"}]}],
                        "generationConfig": {"responseModalities": modalities},
                    }
                    async with s.post(url, json=payload, headers=headers) as r:
                        if r.status == 200:
                            j = await r.json()
                            cands = j.get("candidates") or []
                            if cands:
                                parts = cands[0].get("content", {}).get("parts", []) or []
                                for p in parts:
                                    inline = p.get("inlineData") or p.get("inline_data")
                                    if inline:
                                        b64 = inline.get("data") or inline.get("bytesBase64Encoded")
                                        if b64:
                                            return base64.b64decode(b64)
                except Exception as e:
                    logger.warning(f"gemini-img {model} err: {e}")
        for model in ("imagen-3.0-generate-002", "imagen-3.0-generate-001"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:predict?key={key}"
                payload = {
                    "instances": [{"prompt": prompt}],
                    "parameters": {"sampleCount": 1, "aspectRatio": "1:1"},
                }
                async with s.post(url, json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        preds = j.get("predictions") or []
                        if preds:
                            b64 = preds[0].get("bytesBase64Encoded") or preds[0].get("image", {}).get("imageBytes")
                            if b64:
                                return base64.b64decode(b64)
            except Exception as e:
                logger.warning(f"imagen {model} err: {e}")
    return b""


async def _img_openai(prompt: str) -> bytes:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in (os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1"), "dall-e-3"):
        try:
            payload = {"model": model, "prompt": prompt, "n": 1, "size": "1024x1024"}
            if model.startswith("dall-e"):
                payload["response_format"] = "b64_json"
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
                async with s.post("https://api.openai.com/v1/images/generations", json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        data = j.get("data") or []
                        if data and data[0].get("b64_json"):
                            return base64.b64decode(data[0]["b64_json"])
                        if data and data[0].get("url"):
                            async with s.get(data[0]["url"]) as ir:
                                if ir.status == 200:
                                    return await ir.read()
        except Exception as e:
            logger.warning(f"openai {model} err: {e}")
    return b""


async def _img_together(prompt: str) -> bytes:
    key = os.getenv("TOGETHER_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in ("black-forest-labs/FLUX.1-schnell-Free", "black-forest-labs/FLUX.1-schnell"):
        try:
            payload = {
                "model": model, "prompt": prompt, "width": 1024, "height": 1024,
                "steps": 4, "n": 1, "response_format": "b64_json",
            }
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
                async with s.post("https://api.together.xyz/v1/images/generations", json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        data = j.get("data") or []
                        if data and data[0].get("b64_json"):
                            return base64.b64decode(data[0]["b64_json"])
                        if data and data[0].get("url"):
                            async with s.get(data[0]["url"]) as ir:
                                if ir.status == 200:
                                    return await ir.read()
        except Exception as e:
            logger.warning(f"together {model} err: {e}")
    return b""


async def _img_cloudflare(prompt: str) -> bytes:
    token = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")
    acc = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
    if not token or not acc:
        return b""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for model in ("@cf/black-forest-labs/flux-1-schnell", "@cf/stabilityai/stable-diffusion-xl-base-1.0"):
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
                async with s.post(url, json={"prompt": prompt}, headers=headers) as r:
                    if r.status == 200:
                        raw = await r.read()
                        ct = (r.headers.get("Content-Type") or "").lower()
                        if "image" in ct or raw[:3] == b"\xff\xd8\xff" or raw[:8] == b"\x89PNG\r\n\x1a\n":
                            return raw
                        try:
                            j = json.loads(raw.decode("utf-8", "ignore"))
                            if j.get("result", {}).get("image"):
                                return base64.b64decode(j["result"]["image"])
                        except Exception:
                            pass
        except Exception as e:
            logger.warning(f"cf {model} err: {e}")
    return b""


async def _img_hf(prompt: str) -> bytes:
    key = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
        try:
            url = f"https://api-inference.huggingface.co/models/{model}"
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
                async with s.post(url, json={"inputs": prompt}, headers=headers) as r:
                    if r.status == 200:
                        raw = await r.read()
                        if raw and not raw.lstrip().startswith(b"{"):
                            return raw
        except Exception as e:
            logger.warning(f"hf {model} err: {e}")
    return b""


async def _img_stability(prompt: str) -> bytes:
    key = os.getenv("STABILITY_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    payload = {
        "text_prompts": [{"text": prompt, "weight": 1}],
        "cfg_scale": 7, "height": 1024, "width": 1024, "samples": 1, "steps": 25,
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30, sock_read=20)) as s:
            async with s.post("https://api.stability.ai/v1/generation/stable-diffusion-xl-1024-v1-0/text-to-image", json=payload, headers=headers) as r:
                if r.status == 200:
                    j = await r.json()
                    arts = j.get("artifacts") or []
                    if arts and arts[0].get("base64"):
                        return base64.b64decode(arts[0]["base64"])
    except Exception as e:
        logger.warning(f"stability err: {e}")
    return b""


async def _img_horde(prompt: str) -> bytes:
    headers = {
        "apikey": os.getenv("AI_HORDE_KEY", "0000000000"),
        "Client-Agent": "dobryidon-miniapp:1.1:render",
        "Content-Type": "application/json",
    }
    payload = {
        "prompt": prompt + " ### " + QUALITY_SUFFIX,
        "params": {
            "width": 1024,
            "height": 1024,
            "steps": 25,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
            "n": 1,
            "karras": True,
        },
        "models": ["Flux.1-Schnell fp8 (Compact)", "AlbedoBase XL (SDXL)", "DreamShaper", "Juggernaut XL"],
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
        "shared": False,
    }
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=70, sock_read=30)) as s:
            async with s.post("https://aihorde.net/api/v2/generate/async", json=payload, headers=headers) as r:
                if r.status not in (200, 202):
                    logger.warning(f"horde async status {r.status}: {(await r.text())[:160]}")
                    return b""
                j = await r.json()
                job_id = j.get("id")
                if not job_id:
                    return b""
            for _ in range(24):
                await asyncio.sleep(2.5)
                async with s.get(f"https://aihorde.net/api/v2/generate/check/{job_id}", headers=headers) as cr:
                    if cr.status != 200:
                        continue
                    cj = await cr.json()
                    if cj.get("done"):
                        break
            async with s.get(f"https://aihorde.net/api/v2/generate/status/{job_id}", headers=headers) as sr:
                if sr.status == 200:
                    sj = await sr.json()
                    gens = sj.get("generations") or []
                    if gens and gens[0].get("img"):
                        async with s.get(gens[0]["img"]) as ir:
                            if ir.status == 200:
                                return await ir.read()
    except Exception as e:
        logger.warning(f"horde err: {e}")
    return b""


async def generate_image_meta(prompt: str, width: int = 1024, height: int = 1024, **kwargs):
    t0 = time.time()
    expanded = await _expand_prompt(prompt)
    if "highly detailed" not in expanded.lower():
        expanded = expanded.rstrip(", ") + QUALITY_SUFFIX
    logger.info(f"Expanded image prompt: {expanded[:300]}")

    providers = [
        ("gemini", _img_gemini),
        ("openai", _img_openai),
        ("together", _img_together),
        ("cloudflare", _img_cloudflare),
        ("huggingface", _img_hf),
        ("stability", _img_stability),
        ("ai_horde", _img_horde),
    ]
    for name, fn in providers:
        try:
            data = await fn(expanded)
            if data and len(data) > 1000:
                pub = public_provider_name(name)
                return data, pub, time.time() - t0
        except Exception as e:
            logger.warning(f"provider {name} failed: {e}")

    raise RuntimeError("Не удалось сгенерировать картинку. Попробуй ещё раз или проверь ключи Gemini/Pollinations.")


async def generate_image(prompt: str, width: int = 1024, height: int = 1024, **kwargs):
    data, _, _ = await generate_image_meta(prompt, width=width, height=height)
    return data

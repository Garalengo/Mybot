import os
import time
import json
import base64
import asyncio
import logging
import aiohttp

logger = logging.getLogger(__name__)

PROMPT_SYSTEM = (
    "You are an expert AI image prompt engineer. "
    "Translate the user's request (even if Russian) into a rich, detailed English prompt "
    "for a high-end text-to-image model. Include: main subject, environment, composition, "
    "lighting, colors, camera angle, artistic style, fine details, high resolution, masterpiece. "
    "Do not include any explanations, quotes or Russian text. Output ONLY the English prompt."
)


async def _llm_expand_prompt(prompt: str) -> str:
    prompt = (prompt or "").strip()
    if not prompt:
        return prompt
    # 1) Direct fast Gemini REST (no 503 slow model in llm_router)
    gkey = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if gkey:
        for gmodel in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-1.5-flash"):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{gmodel}:generateContent?key={gkey}"
                payload = {
                    "contents": [{"parts": [{"text": PROMPT_SYSTEM + "\n\nUser prompt: " + prompt}]}],
                    "generationConfig": {"temperature": 0.4, "maxOutputTokens": 300},
                }
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                    async with s.post(url, json=payload) as r:
                        if r.status == 200:
                            j = await r.json()
                            cands = j.get("candidates") or []
                            if cands:
                                txt = (cands[0].get("content", {}).get("parts", [{}])[0].get("text") or "").strip()
                                if txt:
                                    return txt.replace("\n", " ")
            except Exception as e:
                logger.warning(f"gemini expand {gmodel} err: {e}")
    # 2) Try llm_router as fallback
    try:
        import llm_router as lr
        msgs = [
            {"role": "system", "content": PROMPT_SYSTEM},
            {"role": "user", "content": prompt},
        ]
        if hasattr(lr, "router") and hasattr(lr.router, "chat"):
            ans, _ = await lr.router.chat(msgs, max_tokens=300)
            if ans and isinstance(ans, str) and len(ans.strip()) > 5:
                return ans.strip().replace("\n", " ")
    except Exception as e:
        logger.warning(f"llm_expand via llm_router err: {e}")

    # 3) Direct OpenAI
    okey = os.getenv("OPENAI_API_KEY")
    if okey:
        try:
            url = "https://api.openai.com/v1/chat/completions"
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
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
                async with s.post(url, json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        txt = (j.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
                        if txt:
                            return txt.replace("\n", " ")
        except Exception as e:
            logger.warning(f"openai expand err: {e}")

    return prompt


async def _translate_pic_prompt(mm, prompt: str) -> str:
    return await _llm_expand_prompt(prompt)


async def _from_gemini(prompt: str) -> bytes:
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        return b""
    headers = {"Content-Type": "application/json"}
    # Try Imagen 3
    imagen_models = ["imagen-3.0-generate-002", "imagen-3.0-generate-001"]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
        for model in imagen_models:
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

        # Try Gemini multimodal image generation
        for model in ["gemini-2.5-flash-image", "gemini-2.0-flash-exp-image-generation", "gemini-2.0-flash-preview-image-generation"]:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
                payload = {
                    "contents": [{"parts": [{"text": f"Generate a high quality image: {prompt}"}]}],
                    "generationConfig": {"responseModalities": ["IMAGE"]},
                }
                async with s.post(url, json=payload, headers=headers) as r:
                    if r.status == 200:
                        j = await r.json()
                        cands = j.get("candidates") or []
                        if cands:
                            parts = cands[0].get("content", {}).get("parts", [])
                            for p in parts:
                                inline = p.get("inlineData") or p.get("inline_data")
                                if inline and (inline.get("data") or inline.get("bytesBase64Encoded")):
                                    return base64.b64decode(inline.get("data") or inline["bytesBase64Encoded"])
            except Exception as e:
                logger.warning(f"gemini image {model} err: {e}")
    return b""


async def _from_openai(prompt: str, width=1024, height=1024) -> bytes:
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        return b""
    models = [os.getenv("OPENAI_IMAGE_MODEL", "gpt-image-1"), "dall-e-3"]
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in models:
        try:
            payload = {
                "model": model,
                "prompt": prompt,
                "n": 1,
                "size": "1024x1024",
                "response_format": "b64_json",
            }
            if model.startswith("gpt-image"):
                payload.pop("response_format", None)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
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
            logger.warning(f"openai image {model} err: {e}")
    return b""


async def _from_together(prompt: str) -> bytes:
    key = os.getenv("TOGETHER_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in ["black-forest-labs/FLUX.1-schnell-Free", "black-forest-labs/FLUX.1-schnell"]:
        try:
            payload = {"model": model, "prompt": prompt, "width": 1024, "height": 1024, "steps": 4, "n": 1, "response_format": "b64_json"}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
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


async def _from_cloudflare(prompt: str) -> bytes:
    token = os.getenv("CF_API_TOKEN") or os.getenv("CLOUDFLARE_API_TOKEN")
    acc = os.getenv("CF_ACCOUNT_ID") or os.getenv("CLOUDFLARE_ACCOUNT_ID")
    if not token or not acc:
        return b""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    for model in ["@cf/black-forest-labs/flux-1-schnell", "@cf/stabilityai/stable-diffusion-xl-base-1.0"]:
        try:
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc}/ai/run/{model}"
            payload = {"prompt": prompt}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
                async with s.post(url, json=payload, headers=headers) as r:
                    if r.status == 200:
                        ct = (r.headers.get("Content-Type") or "").lower()
                        raw = await r.read()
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


async def _from_hf(prompt: str) -> bytes:
    key = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    for model in ["black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"]:
        try:
            url = f"https://api-inference.huggingface.co/models/{model}"
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
                async with s.post(url, json={"inputs": prompt}, headers=headers) as r:
                    if r.status == 200:
                        raw = await r.read()
                        if raw and not raw.lstrip().startswith(b"{"):
                            return raw
        except Exception as e:
            logger.warning(f"hf {model} err: {e}")
    return b""


async def _from_stability(prompt: str) -> bytes:
    key = os.getenv("STABILITY_API_KEY")
    if not key:
        return b""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "Accept": "application/json"}
    payload = {"text_prompts": [{"text": prompt, "weight": 1}], "cfg_scale": 7, "height": 1024, "width": 1024, "samples": 1, "steps": 30}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as s:
            async with s.post("https://api.stability.ai/v1/generation/stable-diffusion-xl-1024-v1-0/text-to-image", json=payload, headers=headers) as r:
                if r.status == 200:
                    j = await r.json()
                    arts = j.get("artifacts") or []
                    if arts and arts[0].get("base64"):
                        return base64.b64decode(arts[0]["base64"])
    except Exception as e:
        logger.warning(f"stability err: {e}")
    return b""


async def generate_image_meta(prompt: str, width: int = 1024, height: int = 1024, **kwargs):
    t0 = time.time()
    expanded = await _llm_expand_prompt(prompt)
    logger.info(f"Expanded image prompt: {expanded[:300]}")
    providers = [
        ("gemini", _from_gemini(expanded)),
        ("openai", _from_openai(expanded, width, height)),
        ("together", _from_together(expanded)),
        ("cloudflare", _from_cloudflare(expanded)),
        ("huggingface", _from_hf(expanded)),
        ("stability", _from_stability(expanded)),
    ]
    # Run sequentially so if key not configured it returns fast, but stop at first success
    for name, coro in providers:
        try:
            data = await coro
            if data and len(data) > 1000:
                return data, name, time.time() - t0
        except Exception as e:
            logger.warning(f"provider {name} failed: {e}")
    raise RuntimeError("Не удалось сгенерировать картинку: проверь API-ключи (GEMINI_API_KEY / OPENAI_API_KEY / TOGETHER_API_KEY / CF_API_TOKEN / HF_TOKEN) в Render Environment")


async def generate_image(prompt: str, width: int = 1024, height: int = 1024, **kwargs):
    data, _, _ = await generate_image_meta(prompt, width=width, height=height)
    return data

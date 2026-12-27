import base64
import logging
import os
import tempfile

import aiohttp

logger = logging.getLogger(__name__)


async def gemini_transcribe(audio_bytes: bytes, mime="audio/ogg"):
    key = os.getenv("GEMINI_API_KEY") or ""
    if not key:
        return None
    models = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest", "gemini-3.5-flash"]
    b64 = base64.b64encode(audio_bytes).decode("utf-8")
    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": mime, "data": b64}},
                {"text": "Распознай речь дословно на языке оригинала. Верни только текст без пояснений."}
            ]
        }]
    }
    headers = {"Content-Type": "application/json"}
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, headers=headers, timeout=45) as r:
                    if r.status != 200:
                        logger.warning(f"gemini_transcribe {model}: HTTP {r.status}")
                        continue
                    data = await r.json()
                    for cand in data.get("candidates", []):
                        content = cand.get("content") or {}
                        for part in content.get("parts", []):
                            txt = part.get("text")
                            if txt and txt.strip():
                                return txt.strip()
        except Exception as e:
            logger.warning(f"gemini_transcribe {model} err: {e}")
    return None


async def tts_mp3_bytes(text: str):
    try:
        import edge_tts
        path = tempfile.mktemp(suffix=".mp3")
        communicate = edge_tts.Communicate((text or "")[:800], voice="ru-RU-DmitryNeural")
        await communicate.save(path)
        with open(path, "rb") as f:
            data = f.read()
        try:
            os.remove(path)
        except Exception:
            pass
        return data
    except Exception as e:
        logger.warning(f"tts err: {e}")
        return None

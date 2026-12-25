import base64
import html
import logging
import os
import time
import asyncio
import aiohttp

from aiogram import types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery, BufferedInputFile

import config
from llm_router import router as llm_router
from image_gen import generate_image_meta

logger = logging.getLogger(__name__)
ADMIN_ID = 7516994147
NL = chr(10)

_last_photo = {}
_last_desc = {}

EDIT_VERBS = (
    "добавь", "добавить", "пририсуй", "нарисуй", "измени", "поменяй",
    "убери", "удали", "преврати", "надень", "поставь", "вставь", "сделай",
    "перекрась", "замени", "дорисуй"
)


def is_edit_instruction(text: str) -> bool:
    t = (text or "").strip().lower()
    if not t:
        return False
    return any(t.startswith(v) or (" " + v + " ") in (" " + t + " ") for v in EDIT_VERBS)


class PhotoEditStates(StatesGroup):
    waiting_instruction = State()


async def gemini_edit_image(image_bytes: bytes, instruction: str):
    key = os.getenv("GEMINI_API_KEY") or ""
    if not key:
        return None
    img_b64 = base64.b64encode(image_bytes).decode("utf-8")
    models = [
        "gemini-3.1-flash-image",
        "gemini-3.1-flash-image-preview",
        "gemini-3-pro-image-preview",
        "gemini-2.5-flash-image",
    ]
    prompt_txt = (
        "Отредактируй это изображение по запросу: " + instruction +
        ". Сохрани лицо, человека, фон и композицию оригинала максимально точно. "
        "Просто добавь или измени то, что просят. Фотореалистично, высокое качество."
    )
    payload = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "image/jpeg", "data": img_b64}},
                {"text": prompt_txt}
            ]
        }],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    headers = {"Content-Type": "application/json"}
    for model in models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        try:
            async with aiohttp.ClientSession() as s:
                async with s.post(url, json=payload, headers=headers, timeout=60) as r:
                    if r.status in (429, 404, 403):
                        logger.warning(f"Gemini edit {model}: HTTP {r.status}")
                        continue
                    if r.status != 200:
                        logger.warning(f"Gemini edit {model}: HTTP {r.status}")
                        continue
                    data = await r.json()
                    for cand in data.get("candidates", []):
                        content = cand.get("content") or {}
                        for part in content.get("parts", []):
                            inline = part.get("inlineData") or part.get("inline_data")
                            if inline and inline.get("data"):
                                return base64.b64decode(inline["data"])
        except Exception as e:
            logger.warning(f"Gemini edit {model} err: {e}")
    return None


async def horde_img2img(image_bytes: bytes, prompt: str):
    api_key = os.getenv("AI_HORDE_KEY", "0000000000")
    base = "https://aihorde.net/api/v2"
    headers = {"apikey": api_key, "Content-Type": "application/json"}
    img_b64 = base64.b64encode(image_bytes).decode("utf-8")
    payload = {
        "prompt": prompt,
        "source_image": img_b64,
        "source_processing": "img2img",
        "params": {
            "width": 512,
            "height": 512,
            "steps": 20,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
            "denoising_strength": 0.55,
        },
        "models": ["stable_diffusion"],
        "nsfw": False,
        "censor_nsfw": True,
    }
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{base}/generate/async", json=payload, headers=headers, timeout=30) as r:
                if r.status not in (200, 202):
                    logger.warning(f"Horde img2img async HTTP {r.status}")
                    return None
                data = await r.json()
                job_id = data.get("id")
                if not job_id:
                    return None
            for _ in range(25):
                await asyncio.sleep(3)
                async with s.get(f"{base}/generate/check/{job_id}", headers=headers) as r2:
                    status = await r2.json()
                    if status.get("finished") or status.get("done"):
                        async with s.get(f"{base}/generate/status/{job_id}", headers=headers) as r3:
                            result = await r3.json()
                            gens = result.get("generations", [])
                            if gens and gens[0].get("img"):
                                return base64.b64decode(gens[0]["img"])
                        break
    except Exception as e:
        logger.warning(f"Horde img2img err: {e}")
    return None

async def hf_img2img(image_bytes: bytes, prompt: str):
    token = os.getenv("HF_TOKEN")
    if not token:
        return None
    url = "https://router.huggingface.co/models/stabilityai/stable-diffusion-xl-base-1.0"
    headers = {"Authorization": f"Bearer {token}"}
    form = aiohttp.FormData()
    form.add_field("inputs", prompt)
    form.add_field("image", image_bytes, filename="image.jpg", content_type="image/jpeg")
    try:
        async with aiohttp.ClientSession() as s:
            async with s.post(url, headers=headers, data=form, timeout=60) as r:
                if r.status == 200:
                    return await r.read()
                logger.warning(f"HF img2img HTTP {r.status}")
    except Exception as e:
        logger.warning(f"HF img2img err: {e}")
    return None


async def translate_instruction(text: str) -> str:
    try:
        ans, _ = await llm_router.chat([
            {"role": "system", "content": "Translate to English for image editing prompt. Keep it short, output only translation."},
            {"role": "user", "content": text}
        ], max_tokens=80)
        return (ans or text).strip()
    except Exception:
        return text


async def edit_photo_pipeline(image_bytes: bytes, instruction: str, uid: int):
    t0 = time.time()

    # 1. Gemini Image Edit (нативное редактирование фото)
    img = await gemini_edit_image(image_bytes, instruction)
    if img:
        return img, "Gemini Image Edit", time.time() - t0

    # 2. AI Horde Img2Img (берёт твоё фото за основу)
    en_instr = await translate_instruction(instruction)
    desc = _last_desc.get(uid, "")
    horde_prompt = (desc + ", " if desc else "") + en_instr + ", photorealistic, keep original subject, high detail"
    img = await hf_img2img(image_bytes, en_instr)
    if img:
        return img, "HF SDXL Img2Img", time.time() - t0

    img = await horde_img2img(image_bytes, horde_prompt)
    if img:
        return img, "AI Horde Img2Img", time.time() - t0

    # 3. Fallback: по описанию + FLUX/Pollinations
    base_desc = desc
    if not base_desc:
        try:
            b64 = base64.b64encode(image_bytes).decode("utf-8")
            base_desc, _ = await llm_router.chat([
                {"role": "system", "content": "Describe this image in English in one sentence for image generation."},
                {"role": "user", "content": [
                    {"type": "text", "text": "Describe photo"},
                    {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}}
                ]}
            ], max_tokens=120, vision=True)
        except Exception:
            base_desc = "a person photo"
    full_prompt = f"Photorealistic image: {base_desc}. Modification: {en_instr}, high quality, detailed."
    img, provider, elapsed = await generate_image_meta(full_prompt, width=1024, height=1024)
    if img:
        return img, f"{provider} (по мотивам)", time.time() - t0

    return None, None, time.time() - t0



async def send_edited_photo(bot, mm, chat_id, uid, image_bytes, instruction, status_msg):
    if not mm.check_and_increment_limit(uid, amount=2):
        txt = "⚠️ <b>Нужно 2 запроса на редактирование фото!</b>" + NL + "<blockquote>Крути рулетку 🎰 или купи запросы ⚡.</blockquote>"
        await status_msg.edit_text(txt, parse_mode="HTML")
        return
    img, provider, elapsed = await edit_photo_pipeline(image_bytes, instruction, uid)
    if not img:
        await status_msg.edit_text("😔 <i>Не удалось изменить фото. Попробуй ещё раз чуть позже.</i>", parse_mode="HTML")
        return
    try:
        from extras import build_footer
        footer = build_footer(mm, uid, 1)
    except Exception:
        footer = ""
    elapsed_txt = f"{elapsed:.1f}с" if elapsed < 10 else f"{elapsed:.0f}с"
    lines = [
        f"🪄 <b>{html.escape(instruction[:200])}</b>",
        "",
        f"<blockquote>✨ <b>{html.escape(str(provider))}</b> · ⏱ <b>{elapsed_txt}</b></blockquote>",
    ]
    if footer:
        lines.append(footer)
    caption = NL.join(lines)
    photo = BufferedInputFile(img, filename="edited.jpg")
    try:
        await status_msg.delete()
    except Exception:
        pass
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔁 Ещё раз", callback_data=f"editph:use:{uid}"),
         InlineKeyboardButton(text="📤 Поделиться", url="https://t.me/DonbryiBot")]
    ])
    await bot.send_photo(chat_id=chat_id, photo=photo, caption=caption, reply_markup=kb, parse_mode="HTML")
    d = mm.get_user_data(uid)
    d["xp"] = d.get("xp", 0) + 1
    mm.save_memory()


def register_photo_edit(dp, bot, mm):

    @dp.callback_query(F.data.startswith("editph:"))
    async def cb_edit_photo(cb: CallbackQuery, state: FSMContext):
        uid = cb.from_user.id
        if not _last_photo.get(uid):
            await cb.answer("Сначала пришли фото боту", show_alert=True)
            return
        await state.set_state(PhotoEditStates.waiting_instruction)
        txt = NL.join([
            "🪄 <b>Что сделать с фото?</b>",
            "<blockquote>Напиши, что добавить или изменить. Например: «добавь рыжего кота на колени» или «надень солнечные очки».</blockquote>",
        ])
        await cb.message.answer(txt, parse_mode="HTML")
        await cb.answer()

    @dp.message(PhotoEditStates.waiting_instruction, F.text, ~F.text.startswith("/"))
    async def on_edit_instruction(message: types.Message, state: FSMContext):
        await state.clear()
        uid = message.from_user.id
        instruction = (message.text or "").strip()
        file_id = _last_photo.get(uid)
        if not file_id:
            await message.answer("😔 Фото не найдено. Пришли фото заново.")
            return
        status = await message.answer("🪄 <i>Колдую над фото...</i>", parse_mode="HTML")
        try:
            file = await bot.get_file(file_id)
            fb = await bot.download_file(file.file_path)
            image_bytes = fb.read()
            await send_edited_photo(bot, mm, message.chat.id, uid, image_bytes, instruction, status)
        except Exception as e:
            logger.error(f"edit instruction err: {e}")
            await status.edit_text("😔 Ошибка при обработке фото.")

    logger.info("✅ Photo edit module loaded")

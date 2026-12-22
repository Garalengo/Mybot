import asyncio
import logging
import time

from llm_router import router as llm_router

logger = logging.getLogger(__name__)


async def _ping(name):
    try:
        await llm_router.chat(
            [{"role": "user", "content": "ping"}],
            max_tokens=5, prefer=name
        )
        return True
    except Exception:
        return False


async def sentinel_loop():
    """Раз в 10 минут проверяет живы ли провайдеры и обновляет кулдауны."""
    while True:
        try:
            await asyncio.sleep(600)
            for name in ("groq", "gemini"):
                if not llm_router._is_available(name):
                    continue
                ok = await _ping(name)
                if not ok:
                    llm_router._set_cooldown(name, 60)
                    logger.warning(f"sentinel: {name} сдох, ставлю кулдаун 60с")
        except Exception as e:
            logger.error(f"sentinel loop: {e}")


def register_sentinel():
    asyncio.create_task(sentinel_loop())
    logger.info("✅ Sentinel loop запущен")

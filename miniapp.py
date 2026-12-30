

def register_miniapp(dp, bot, mm):
    """Создаёт aiohttp-приложение и регистрирует в нём роуты Mini App."""
    from aiohttp import web
    app = web.Application()
    setup_routes(app, bot, mm)
    # Сохраняем app в модуле, чтобы main.py мог его использовать
    globals()["app"] = app
    return app

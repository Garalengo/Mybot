

def register_miniapp(dp, bot, mm):
    """Создаёт aiohttp-приложение и регистрирует в нём роуты Mini App."""
    from aiohttp import web
    app = web.Application()
    setup_routes(app, bot, mm)
    globals()["app"] = app
    return app

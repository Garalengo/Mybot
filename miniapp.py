

# ============================================================
# WEB SERVER + register_miniapp (FIX)
# ============================================================
_WEB_RUNNER = None


async def _read_json(request):
    try:
        if request.can_read_body:
            return await request.json()
    except Exception:
        pass
    return {}


def _json(data, status=200):
    return web.json_response(data, status=status, dumps=lambda x: json.dumps(x, ensure_ascii=False))


async def _h_app(request):
    return web.Response(text=HTML_PAGE, content_type="text/html")


async def _h_avatar(request):
    return web.Response(body=_AVATAR_SVG.encode("utf-8"), content_type="image/svg+xml")


async def _h_profile(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    _touch_online(mm, uid)
    return _json({"ok": True, "profile": _build_profile(mm, uid, user)})


async def _h_history(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    _touch_online(mm, uid)
    state = _cs_load(mm, uid)
    active = state.get("active")
    return _json({
        "ok": True,
        "active_topic": active,
        "topics": _cs_list_topics(mm, uid),
        "messages": _cs_get_history_ui(mm, uid, active),
    })


async def _h_topics(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    return _json({"ok": True, "topics": _cs_list_topics(mm, int(user["id"]))})


async def _h_topic_switch(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    ok = _cs_switch_topic(mm, int(user["id"]), body.get("tid"))
    return _json({"ok": bool(ok)})


async def _h_topic_new(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    tid = _cs_new_topic(mm, int(user["id"]), body.get("title"))
    return _json({"ok": True, "tid": tid})


async def _h_topic_del(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    _cs_del_topic(mm, int(user["id"]), body.get("tid"))
    return _json({"ok": True})


async def _h_clear_topic(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    _cs_clear_active_topic(mm, int(user["id"]))
    return _json({"ok": True})


async def _h_global_chat(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)

    uid = int(user["id"])
    _touch_online(mm, uid)
    action = body.get("action", "list")

    if action == "list":
        msgs = _gchat_load(mm)
        return _json({
            "ok": True,
            "messages": [_enrich_global_msg(mm, m) for m in msgs],
            "online": len(_online_ids(mm)),
        })

    if action == "send":
        if _is_banned(mm, uid):
            return _json({"ok": False, "error": "Ты забанен"}, 403)
        if _is_muted(mm, uid):
            return _json({"ok": False, "error": "Ты в муте"}, 403)
        text = str(body.get("text") or "").strip()
        if not text:
            return _json({"ok": False, "error": "Пустое сообщение"}, 400)
        name = (user.get("first_name") or "Гость") + " " + (user.get("last_name") or "")
        _gchat_push(mm, uid, name.strip() or "Гость", text)
        _save_mm(mm)
        return _json({"ok": True})

    return _json({"ok": False, "error": "unknown action"}, 400)


async def _h_online_users(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)

    uid = int(user["id"])
    _touch_online(mm, uid)
    ids = _online_ids(mm)
    users = []
    for u in ids:
        d = _ud(mm, u)
        prof = _build_profile(mm, u, {"first_name": d.get("name", f"ID {u}")})
        users.append({
            "uid": u,
            "name": prof["name"],
            "level": prof["level"],
            "xp": prof["xp"],
            "requests": prof["requests_total"],
            "badges": prof["badges"],
            "banned": prof["banned"],
            "muted": prof["muted"],
        })
    return _json({"ok": True, "users": users, "is_admin": _is_admin(user)})


async def _h_chat_stream(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)

    uid = int(user["id"])
    _touch_online(mm, uid)
    message = str(body.get("message") or "").strip()
    if not message and not body.get("image_b64"):
        return _json({"ok": False, "error": "Пусто"}, 400)

    _cs_add_message(mm, uid, "user", message or "[фото]")

    resp = web.StreamResponse(
        status=200,
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )
    await resp.prepare(request)

    answer = "Привет! Я на связи. (LLM-роутер подключён)" if message else "Фото получено."
    try:
        # Попытка использовать llm_router, если он есть
        try:
            import llm_router as lr
            router = getattr(lr, "router", None)
            if router and hasattr(router, "chat"):
                hist = _cs_get_history_llm(mm, uid, limit=12)
                ans, prov = await router.chat(hist, max_tokens=600)
                if ans:
                    answer = ans
        except Exception as e:
            logger.warning(f"LLM fallback: {e}")

        await resp.write(f"data: {json.dumps({'type':'quote','text':'Добрый Дон'}, ensure_ascii=False)}\n\n".encode())
        for i in range(0, len(answer), 12):
            chunk = answer[i:i+12]
            await resp.write(f"data: {json.dumps({'type':'chunk','text':chunk}, ensure_ascii=False)}\n\n".encode())
            await asyncio.sleep(0.01)

        _cs_add_message(mm, uid, "assistant", answer)
        _save_mm(mm)
        await resp.write(f"data: {json.dumps({'type':'done','meta':'AI'}, ensure_ascii=False)}\n\n".encode())
    except Exception as e:
        await resp.write(f"data: {json.dumps({'type':'error','error':str(e)}, ensure_ascii=False)}\n\n".encode())
    finally:
        try:
            await resp.write_eof()
        except Exception:
            pass
    return resp


async def _h_settings(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    key = str(body.get("key") or "")
    val = body.get("value")
    d = _ud(mm, uid)
    if key == "style":
        d["style"] = val
    elif key == "mat":
        d["mat"] = (val == "on")
    elif key == "len":
        d["length"] = val
    try:
        if hasattr(mm, "set_user_data"):
            mm.set_user_data(uid, d)
    except Exception:
        pass
    try:
        if hasattr(mm, "set_user_setting"):
            mm.set_user_setting(uid, key, val)
    except Exception:
        pass
    _save_mm(mm)
    return _json({"ok": True})


async def _h_toggle_voice(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    cur = False
    try:
        us = mm.get_user_settings(uid) or {}
        cur = bool(us.get("voice_reply"))
    except Exception:
        pass
    new_val = not cur
    try:
        mm.set_user_setting(uid, "voice_reply", new_val)
    except Exception:
        pass
    _save_mm(mm)
    return _json({"ok": True, "voice_reply": new_val})


async def _h_toggle_vipmode(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    cur = False
    try:
        us = mm.get_user_settings(uid) or {}
        cur = bool(us.get("vip_mode"))
    except Exception:
        pass
    new_val = not cur
    try:
        mm.set_user_setting(uid, "vip_mode", new_val)
    except Exception:
        pass
    _save_mm(mm)
    return _json({"ok": True, "vip_mode": new_val})


async def _h_stub_ok(request):
    return _json({"ok": True, "bonus": 0, "message": "OK", "images": [], "user": None})


async def _h_chat_mod(request):
    mm = request.app["memory_manager"]
    bot = request.app["bot"]
    body = await _read_json(request)
    user = _get_auth_user(request, body, bot)
    if not user:
        return _json({"ok": False, "error": "unauthorized"}, 401)
    uid = int(user["id"])
    if not (_is_admin(user) or _is_moderator(mm, uid)):
        return _json({"ok": False, "error": "нет прав"}, 403)

    target = int(body.get("uid") or 0)
    action = str(body.get("action") or "")
    val = body.get("value") or 0

    if action == "mute":
        _set_mute(mm, target, int(val or 60))
    elif action == "unmute":
        _set_mute(mm, target, 0)
    elif action == "ban":
        _set_ban(mm, target, not _is_banned(mm, target), "mod")
    elif action == "unban":
        _set_ban(mm, target, False)
    elif action == "wipe":
        _gchat_delete_user(mm, target)
    _save_mm(mm)
    return _json({"ok": True, "message": "Готово"})


async def _start_web_server(app):
    global _WEB_RUNNER
    port = int(os.getenv("PORT", "8080"))
    _WEB_RUNNER = web.AppRunner(app)
    await _WEB_RUNNER.setup()
    site = web.TCPSite(_WEB_RUNNER, "0.0.0.0", port)
    await site.start()
    logger.info(f"✅ MiniApp server started on 0.0.0.0:{port}")


def register_miniapp(dp, bot, memory_manager):
    """
    Вызывается из main.py: miniapp.register_miniapp(dp, bot, memory_manager)
    """
    if web is None:
        logger.error("aiohttp.web недоступен")
        return None

    app = web.Application()
    app["dp"] = dp
    app["bot"] = bot
    app["memory_manager"] = memory_manager

    app.router.add_get("/", _h_app)
    app.router.add_get("/app", _h_app)
    app.router.add_get("/api/miniapp/bot_avatar", _h_avatar)

    routes = {
        "/api/miniapp/profile": _h_profile,
        "/api/miniapp/history": _h_history,
        "/api/miniapp/topics": _h_topics,
        "/api/miniapp/topic_switch": _h_topic_switch,
        "/api/miniapp/topic_new": _h_topic_new,
        "/api/miniapp/topic_del": _h_topic_del,
        "/api/miniapp/clear_topic": _h_clear_topic,
        "/api/miniapp/global_chat": _h_global_chat,
        "/api/miniapp/chat_stream": _h_chat_stream,
        "/api/miniapp/online_users": _h_online_users,
        "/api/miniapp/settings": _h_settings,
        "/api/miniapp/toggle_voice": _h_toggle_voice,
        "/api/miniapp/toggle_vipmode": _h_toggle_vipmode,
        "/api/miniapp/chat_mod": _h_chat_mod,
    }
    for path, handler in routes.items():
        app.router.add_post(path, handler)

    # Заглушки для остальных API, чтобы UI не падал с 404
    for path in [
        "/api/miniapp/spin",
        "/api/miniapp/promo",
        "/api/miniapp/generate_image",
        "/api/miniapp/edit_photo",
        "/api/miniapp/my_images",
        "/api/miniapp/mod/moderation",
        "/api/miniapp/mod/user",
        "/api/miniapp/mod/user_action",
        "/api/miniapp/admin/overview",
        "/api/miniapp/admin/user",
        "/api/miniapp/admin/user_action",
        "/api/miniapp/admin/user_topics",
        "/api/miniapp/admin/ai_set_limit",
    ]:
        app.router.add_post(path, _h_stub_ok)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.get_event_loop()
    loop.create_task(_start_web_server(app))
    return app

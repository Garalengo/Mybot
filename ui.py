NL = chr(10)
DIV = "━━━━━━━━━━━━━━━━━"
DIV_LIGHT = "─" * 17
DIV_DOT = "┈" * 17

def div(kind="heavy"):
    return {"heavy": DIV, "light": DIV_LIGHT, "dot": DIV_DOT}.get(kind, DIV)

def progress_bar(pct, size=10):
    pct = max(0, min(100, pct))
    filled = int(round(pct / 100 * size))
    return "█" * filled + "░" * (size - filled)

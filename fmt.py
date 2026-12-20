import re
import html

TAGS = ("b", "i", "code", "blockquote", "tg-spoiler")


def format_text(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r'^\s{0,3}#{1,6}\s*', '', text, flags=re.MULTILINE)
    text = text.replace('```', '')
    text = re.sub(r'^\s*-{3,}\s*$', '', text, flags=re.MULTILINE)

    def _esc(s):
        return html.escape(s, quote=False)

    def _inline(s):
        s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s)
        s = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', s)
        s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
        s = re.sub(r'\|\|(.+?)\|\|', r'<tg-spoiler>\1</tg-spoiler>', s)
        return s

    out = []
    in_q = False
    for line in text.split('\n'):
        st = line.lstrip()
        if st.startswith('> '):
            if not in_q:
                out.append('<blockquote>')
                in_q = True
            out.append(_inline(_esc(st[2:])))
        else:
            if in_q:
                out.append('</blockquote>')
                in_q = False
            out.append(_inline(_esc(line)))
    if in_q:
        out.append('</blockquote>')
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(out))


def safe_format(text: str) -> str:
    """Возвращает валидный HTML. Если теги непарные — экранирует всё в plain."""
    res = format_text(text)
    for t in TAGS:
        if res.count(f"<{t}>") != res.count(f"</{t}>"):
            return html.escape(text or "", quote=False)
    return res

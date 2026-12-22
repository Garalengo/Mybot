import re
import html

_ALLOWED = ("b", "i", "code", "blockquote", "tg-spoiler")


def _parse_tags(s):
    return [(m.group(1), m.group(0).startswith("</")) for m in re.finditer(r"</?([a-zA-Z\-]+)>", s)]


def _valid(s: str) -> bool:
    stack = []
    for tag, is_close in _parse_tags(s):
        if tag not in _ALLOWED:
            return False
        if not is_close:
            stack.append(tag)
        else:
            if not stack or stack[-1] != tag:
                return False
            stack.pop()
    return not stack


def to_plain(text: str) -> str:
    return html.escape(text or "", quote=False)


def format_text(text: str) -> str:
    if not text:
        return ""
    raw = text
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
    res = re.sub(r'\n{3,}', '\n\n', '\n'.join(out))
    if not _valid(res):
        return _esc(raw)
    return res


def safe_format(text: str) -> str:
    return format_text(text)


def repair_html(html_text: str) -> str:
    """Проверяет готовый HTML. Если невалидный — возвращает plain."""
    if not html_text:
        return ""
    if _valid(html_text):
        return html_text
    # попытка: убрать html и вернуть plain
    plain = re.sub(r"<[^>]+>", "", html_text)
    return html.escape(plain, quote=False)

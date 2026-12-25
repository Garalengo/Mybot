import re
import html

_ALLOWED = ("b", "i", "code", "blockquote", "tg-spoiler")


def _tags(s):
    return [(m.group(1), m.group(0).startswith("</")) for m in re.finditer(r"</?([a-zA-Z\-]+)>", s)]


def _valid(s):
    stack = []
    for tag, is_close in _tags(s):
        if tag not in _ALLOWED:
            return False
        if not is_close:
            stack.append(tag)
        else:
            if not stack or stack[-1] != tag:
                return False
            stack.pop()
    return not stack


def format_text(text):
    if not text:
        return ""
    raw = text
    s = re.sub(r'^\s{0,3}#{1,6}\s*', '', s := raw, flags=re.MULTILINE)
    s = s.replace('```', '')
    s = re.sub(r'^\s*-{3,}\s*$', '', s, flags=re.MULTILINE)
    s = html.escape(s, quote=False)
    s = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', s, flags=re.S)
    s = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', s, flags=re.S)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s, flags=re.S)
    s = re.sub(r'\|\|(.+?)\|\|', r'<tg-spoiler>\1</tg-spoiler>', s, flags=re.S)

    out = []
    in_q = False
    for line in s.split('\n'):
        st = line.lstrip()
        if st.startswith('> '):
            if not in_q:
                out.append('<blockquote>')
                in_q = True
            out.append(st[2:])
        else:
            if in_q:
                out.append('</blockquote>')
                in_q = False
            out.append(line)
    if in_q:
        out.append('</blockquote>')
    res = re.sub(r'\n{3,}', '\n\n', '\n'.join(out))
    if not _valid(res):
        return html.escape(raw, quote=False)
    return res


def safe_format(text):
    return format_text(text)


def repair_html(html_text):
    if not html_text:
        return ""
    if _valid(html_text):
        return html_text
    plain = re.sub(r"<[^>]+>", "", html_text)
    return html.escape(plain, quote=False)


def to_plain(text):
    return html.escape(text or "", quote=False)


def safe_truncate_html(text: str, max_len: int = 3500) -> str:
    """Обрезает HTML-текст, не разрывая теги, и закрывает открытые теги."""
    if not text:
        return ""
    if len(text) <= max_len:
        return text

    # Обрезаем с запасом, чтобы не попасть в середину тега
    cut = text[:max_len]
    last_lt = cut.rfind("<")
    last_gt = cut.rfind(">")
    if last_lt > last_gt:
        cut = cut[:last_lt]

    # Собираем стек открытых тегов
    stack = []
    i = 0
    while i < len(cut):
        if cut[i] == "<":
            j = cut.find(">", i)
            if j == -1:
                break
            tag = cut[i+1:j].strip()
            if tag.startswith("/"):
                name = tag[1:].strip()
                if stack and stack[-1] == name:
                    stack.pop()
            elif tag and not tag.startswith("!"):
                name = tag.split()[0].strip("/")
                if name:
                    stack.append(name)
            i = j + 1
        else:
            i += 1

    # Закрываем оставшиеся теги в обратном порядке
    for name in reversed(stack):
        cut += f"</{name}>"

    return cut

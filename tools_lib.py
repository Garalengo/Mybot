import ast
import logging
import operator
import urllib.parse

import aiohttp

logger = logging.getLogger(__name__)

WEATHER_CODES = {
    0: "ясно", 1: "малооблачно", 2: "переменная облачность", 3: "пасмурно",
    45: "туман", 48: "туман с изморозью",
    51: "слабая морось", 53: "морось", 55: "сильная морось",
    56: "ледяная морось", 57: "сильная ледяная морось",
    61: "слабый дождь", 63: "дождь", 65: "сильный дождь",
    66: "ледяной дождь", 67: "сильный ледяной дождь",
    71: "слабый снег", 73: "снег", 75: "сильный снег", 77: "снежные зёрна",
    80: "слабый ливень", 81: "ливень", 82: "сильный ливень",
    85: "снегопад", 86: "сильный снегопад",
    95: "гроза", 96: "гроза с градом", 99: "сильная гроза с градом",
}

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "Текущая погода и прогноз на день в указанном городе",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "Город, например Минск"}},
                "required": ["city"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_crypto_price",
            "description": "Курс криптовалюты (биткоин, эфириум и т.п.) в USD и RUB",
            "parameters": {
                "type": "object",
                "properties": {"coin": {"type": "string", "description": "Название или тикер монеты"}},
                "required": ["coin"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Поиск в интернете свежих фактов и новостей",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": "Вычислить математическое выражение",
            "parameters": {
                "type": "object",
                "properties": {"expression": {"type": "string", "description": "Например 2+2*10 или sqrt(16)"}},
                "required": ["expression"],
            },
        },
    },
]


async def tool_weather(city: str) -> str:
    city = (city or "").strip()
    if not city:
        return "Город не указан."
    candidates = [city]
    if len(city) > 4 and city.endswith(("е", "и", "ы", "у", "ю")):
        candidates.append(city[:-1])
    if len(city) > 4 and city.endswith("ск"):
        candidates.append(city + "е")
    try:
        async with aiohttp.ClientSession() as s:
            res = []
            used_name = city
            for cand in candidates:
                async with s.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": cand, "count": 1, "language": "ru"},
                    timeout=8,
                ) as r:
                    g = await r.json(content_type=None)
                res = g.get("results") or []
                if res:
                    used_name = cand
                    break
            if not res:
                return f"Город '{city}' не найден."
            lat = res[0]["latitude"]
            lon = res[0]["longitude"]
            place = res[0].get("name", city)
            country = res[0].get("country")
            if country:
                place += ", " + country
            async with s.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                    "timezone": "auto",
                    "forecast_days": 1,
                },
                timeout=8,
            ) as r2:
                f = await r2.json(content_type=None)
        cur = f.get("current") or {}
        daily = f.get("daily") or {}
        desc = WEATHER_CODES.get(cur.get("weather_code"), "—")
        parts = [f"Погода {place}: {cur.get('temperature_2m')}°C, {desc}, влажность {cur.get('relative_humidity_2m')}%, ветер {cur.get('wind_speed_10m')} км/ч"]
        try:
            tmax = daily.get("temperature_2m_max", [None])[0]
            tmin = daily.get("temperature_2m_min", [None])[0]
            rain = daily.get("precipitation_probability_max", [None])[0]
            if tmax is not None:
                parts.append(f"днём до {tmax}°C, ночью до {tmin}°C, вероятность осадков {rain}%")
        except Exception:
            pass
        return ". ".join(parts)
    except Exception as e:
        return f"Не удалось получить погоду: {e}"


async def tool_crypto(coin: str) -> str:
    coin = (coin or "").strip()
    if not coin:
        return "Монета не указана."
    aliases = {"биткоин": "bitcoin", "биток": "bitcoin", "бтс": "bitcoin", "btc": "bitcoin", "эфир": "ethereum", "эфириум": "ethereum", "eth": "ethereum", "солана": "solana", "sol": "solana", "доги": "dogecoin", "doge": "dogecoin"}
    q = aliases.get(coin.lower(), coin)
    try:
        async with aiohttp.ClientSession() as s:
            async with s.get("https://api.coingecko.com/api/v3/search", params={"query": q}, timeout=8) as r:
                g = await r.json(content_type=None)
            coins = g.get("coins") or []
            if not coins:
                return f"Монета '{coin}' не найдена."
            cid = coins[0]["id"]
            name = coins[0].get("name", cid)
            async with s.get("https://api.coingecko.com/api/v3/simple/price", params={"ids": cid, "vs_currencies": "usd,rub"}, timeout=8) as r2:
                p = await r2.json(content_type=None)
        d = p.get(cid) or {}
        usd = d.get("usd")
        rub = d.get("rub")
        if usd is None:
            return f"Нет данных по цене для {name}."
        out = f"{name}: ${usd}"
        if rub is not None:
            out += f" · {rub} ₽"
        return out
    except Exception as e:
        return f"Не удалось получить курс: {e}"


async def tool_web_search(query: str) -> str:
    query = (query or "").strip()
    if not query:
        return "Пустой запрос."
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 10) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"}
        async with aiohttp.ClientSession() as s:
            async with s.post("https://html.duckduckgo.com/html/", data={"q": query}, headers=headers, timeout=10) as r:
                html_doc = await r.text()
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html_doc, "html.parser")
        items = []
        for res in soup.select(".result")[:5]:
            a = res.select_one(".result__a")
            sn = res.select_one(".result__snippet")
            if not a:
                continue
            title = a.get_text(" ", strip=True)
            snippet = sn.get_text(" ", strip=True) if sn else ""
            href = a.get("href", "")
            if "uddg=" in href:
                try:
                    qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
                    href = qs.get("uddg", [href])[0]
                except Exception:
                    pass
            items.append(f"{title} — {snippet[:220]} ({href})")
        if not items:
            return "Ничего не найдено."
        return "\n".join(items)
    except Exception as e:
        return f"Поиск не удался: {e}"


def _safe_calc(expr: str):
    allowed_bin = {
        ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
        ast.FloorDiv: operator.floordiv,
    }
    allowed_un = {ast.UAdd: operator.pos, ast.USub: operator.neg}
    import math
    funcs = {
        "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan,
        "log": math.log, "ln": math.log, "log10": math.log10, "abs": abs,
        "round": round, "pi": math.pi, "e": math.e,
    }

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in allowed_bin:
            return allowed_bin[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in allowed_un:
            return allowed_un[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Name) and node.id in funcs:
            return funcs[node.id]
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in funcs:
            return funcs[node.func.id](*[ev(a) for a in node.args])
        raise ValueError("unsupported expression")

    e2 = (expr or "").replace("^", "**").replace(",", ".").strip()
    return ev(ast.parse(e2, mode="eval"))


async def run_tool(name: str, args: dict) -> str:
    try:
        args = args or {}
        if name == "get_weather":
            return await tool_weather(str(args.get("city", "")))
        if name == "get_crypto_price":
            return await tool_crypto(str(args.get("coin", "")))
        if name == "web_search":
            return await tool_web_search(str(args.get("query", "")))
        if name == "calculate":
            expr = str(args.get("expression", ""))
            val = _safe_calc(expr)
            return f"{expr} = {val}"
        return "неизвестный инструмент"
    except Exception as e:
        return f"ошибка инструмента {name}: {e}"

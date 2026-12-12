"""
CURRENCIES.PY — новые валюты, которые создают страны, и их курс на бирже.

Курс = сколько единиц валюты стоит 1 РП-доллар (как у рубля: чем число больше, тем валюта слабее).
Курс тянется к «справедливому» уровню, который зависит от:
  • золотого запаса страны (больше золота — крепче валюта);
  • напряжённости вокруг страны и войн (чем хуже обстановка и действия в стране — тем слабее валюта);
плюс небольшие случайные колебания и мгновенная реакция на события в стране.
Хранится в настройках (JSON), отдельной таблицы не нужно.
"""
import json
import math
import random
import re

import database as db
import world
from auth import is_staff
from textutils import esc
from tg import safe_reply
from worldbank import ISO_RU, find_countries

KEY = "custom_currencies"
CODE_RE = re.compile(r"^[A-ZА-ЯЁ]{3,4}$")
RESERVED = {"USD", "EUR", "GBP", "RUB", "CNY", "JPY", "CHF", "TRY", "RPC", "NVC", "ETX", "BTC", "ETH", "GLD", "XAU", "XAG", "OIL",
            "CAD", "AUD", "SEK", "NOK", "PLN", "UAH", "KZT", "INR", "BRL", "KRW", "MXN", "ZAR"}
MAX_GOLD = 100_000.0

# Если в новости нет кода/названия — берём узнаваемое имя для крупных стран.
DEFAULT_CODES = {
    "DEU": ("DEM", "Немецкая марка"), "FRA": ("FRF", "Французский франк"),
    "ITA": ("ITL", "Итальянская лира"), "ESP": ("ESP", "Испанская песета"),
    "NLD": ("NLG", "Нидерландский гульден"), "BEL": ("BEF", "Бельгийский франк"),
    "AUT": ("ATS", "Австрийский шиллинг"), "GRC": ("GRD", "Греческая драхма"),
    "PRT": ("PTE", "Португальский эскудо"), "FIN": ("FIM", "Финская марка"),
    "IRL": ("IEP", "Ирландский фунт"), "GBR": ("GBX", "Британский фунт"),
    "USA": ("USN", "Доллар США"), "CHN": ("CNX", "Китайский юань"),
    "RUS": ("RUBX", "Российский рубль"), "JPN": ("JPX", "Японская йена"),
    "TUR": ("TRX", "Турецкая лира"), "IND": ("INX", "Индийская рупия"),
}

# Ввод новой валюты, а не просто упоминание валютного рынка.
INTRO_RE = re.compile(
    r"(?:(?:ввод|введ|вводит|введен|введён|объяв|представ|запуск|переход|замен|учреж|созда)\w*.{0,90}"
    r"(?:валют(?:а|у|ы|е|ой|ою)?\b|currency\b|денежн\w* единиц)|нов\w*\s+"
    r"(?:валют(?:а|у|ы|е|ой|ою)?\b|денежн\w* единиц)|"
    r"(?:валют(?:а|у|ы|е|ой|ою)?\b|currency\b).{0,70}"
    r"(?:ввод|введ|вводит|объяв|представ|запуск|переход|замен|учреж|созда))", re.I)
MONEY_RE = re.compile(r"валют|currency|денежн\w* единиц", re.I)


# ---------------------------------------------------------------- хранилище

def load() -> dict:
    raw = db.get_setting(KEY)
    try:
        d = json.loads(raw) if raw else {}
    except ValueError:
        d = {}
    return d if isinstance(d, dict) else {}


def _save(d: dict):
    db.set_setting(KEY, json.dumps(d, ensure_ascii=False))


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso)


def default_rate(gold: float) -> float:
    """Стартовый курс по золотому запасу: больше золота — крепче валюта (меньше единиц за доллар)."""
    return round(max(0.2, 40.0 / (1.0 + gold / 100.0)), 3)


def _target(c: dict) -> float:
    t = world.tension().get(c["iso"], 0.0)
    war = 0.25 if world.at_war(c["iso"]) else 0.0
    g = max(0.1, min(10.0, c["gold"] / max(1.0, c["gold0"])))
    return c["base"] * (g ** -0.35) * (1.0 + 0.006 * t + war)


# ---------------------------------------------------------------- операции (вызывать через db.arun)

def create(code: str, name: str, iso: str, creator: int, gold: float, base: float = None, year=None,
           auto: bool = False, source: str = "", source_author: int = 0, source_text: str = ""):
    """Возвращает (ok, сообщение или запись)."""
    code = code.upper()
    d = load()
    if not CODE_RE.match(code):
        return False, "Код валюты — 3–4 буквы (например, <code>НОВР</code> или <code>NVR</code>)."
    if code in RESERVED or code in d:
        return False, f"Код <b>{esc(code)}</b> уже занят."
    if any(c["iso"] == iso for c in d.values()):
        return False, f"У страны <b>{esc(_name(iso))}</b> уже есть своя валюта."
    gold = max(0.0, min(MAX_GOLD, gold))
    base = base if base and base > 0 else default_rate(gold)
    rec = {"code": code, "name": name, "iso": iso, "creator": creator, "year": year, "gold": gold,
           "gold0": max(1.0, gold), "base": round(base, 4), "rate": round(base, 4), "h": [round(base, 4)],
           "auto": bool(auto), "source": source, "source_author": int(source_author or 0),
           "source_text": (source_text or "")[:500]}
    d[code] = rec
    _save(d)
    return True, rec


def _auto_code(iso: str, d: dict):
    code, name = DEFAULT_CODES.get(iso, ("", ""))
    if not code or code in RESERVED or code in d:
        base = (iso or "XXX").upper()[:3]
        code, i = (base + "N")[:4], 2
        letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        while code in RESERVED or code in d:
            code = (base + letters[i % len(letters)])[:4]
            i += 1
    return code, name or f"Новая валюта {_name(iso)}"


def _text_name(text: str, iso: str, fallback: str) -> str:
    quoted = re.findall(r"[«\"“]([^»\"”]{2,40})[»\"”]", text or "")
    for q in quoted:
        q = re.sub(r"\s+", " ", q).strip(" .")
        if q and not MONEY_RE.fullmatch(q):
            return q[:30]
    m = re.search(r"валют[ауы]\s+([А-Яа-яЁёA-Za-z][^,.;!?]{2,35})", text or "", re.I)
    if m:
        cand = re.sub(r"\s+", " ", m.group(1)).strip(" .")
        if cand and not re.match(r"(?:на\s|в\s|для\s|страны|территории)", cand, re.I):
            return cand[:30]
    return fallback


def _text_num(text: str, word: str):
    m = re.search(rf"{word}\s*[:\-]?\s*(\d[\d.,]*)", text or "", re.I)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


def is_currency_news(text: str) -> bool:
    return bool(text and MONEY_RE.search(text) and INTRO_RE.search(text))


def observe(iso: str, text: str, author_id: int = 0, source: str = "fact", year=None):
    """Если новость объявляет новую валюту — создать её. Вызывать через db.arun."""
    if not iso or not is_currency_news(text):
        return None
    iso = iso.upper()
    d = load()
    if any(c.get("iso") == iso for c in d.values()):
        return None
    code, fallback = _auto_code(iso, d)
    cm = re.search(r"(?:код\w*|code\w*|тикер\w*|ticker\w*)\s*[:\-]?\s*([A-ZА-ЯЁ]{3,4})\b", text or "")
    if cm and cm.group(1) not in RESERVED and cm.group(1) not in d:
        code = cm.group(1)
    name = _text_name(text, iso, fallback)
    gold = _text_num(text, r"золот\w*") or 0.0
    rate = _text_num(text, r"курс\w*") or 1.0
    ok, rec = create(code, name, iso, author_id, gold, rate, year, auto=True, source=source,
                     source_author=author_id, source_text=text)
    return rec if ok and isinstance(rec, dict) else None


def delete_auto(code: str) -> bool:
    """Удалить только валюту, созданную ботом из новости (ручную не трогаем)."""
    d = load()
    c = d.get((code or "").upper())
    if not c or not c.get("auto"):
        return False
    del d[code.upper()]
    _save(d)
    return True


def delete_auto_for_source(author_id: int, text: str) -> int:
    """Откат поста/действия: убрать валюты, которые появились именно из этого текста."""
    d = load()
    needle = (text or "")[:500]
    codes = [code for code, c in d.items()
             if c.get("auto") and int(c.get("source_author") or 0) == int(author_id or 0)
             and (c.get("source_text") or "") == needle]
    for code in codes:
        del d[code]
    if codes:
        _save(d)
    return len(codes)


async def auto_observe(tags, text: str, author_id: int = 0):
    """Из факта/поста: если объявлена новая валюта, создать её у страны из тегов/текста."""
    if not is_currency_news(text):
        return None
    iso = next((i for tag in tags for i in find_countries(tag)), None) or next(iter(find_countries(text)), None)
    if not iso:
        return None
    return await db.arun(observe, iso, text, author_id, "fact")


def delete(code: str) -> bool:
    d = load()
    if code.upper() not in d:
        return False
    del d[code.upper()]
    _save(d)
    return True


def delete_by_iso(iso: str) -> bool:
    """Страну аннексировали — её валюта исчезает с биржи."""
    d = load()
    codes = [k for k, c in d.items() if c["iso"] == iso]
    for k in codes:
        del d[k]
    if codes:
        _save(d)
    return bool(codes)


def set_gold(iso: str, tons: float, relative: bool):
    """Меняет золотой запас валюты страны. Возвращает (код, было, стало) или None."""
    d = load()
    for code, c in d.items():
        if c["iso"] == iso:
            old = c["gold"]
            new = max(0.0, min(MAX_GOLD, old + tons if relative else tons))
            c["gold"] = new
            # мгновенная реакция курса: ровно половина того, что даст полный пересчёт
            k = (max(0.1, new / max(1.0, old)) if old else 1.0) ** -0.175
            c["rate"] = round(max(0.01, c["rate"] * k), 4)
            c["h"] = (c["h"] + [c["rate"]])[-24:]
            _save(d)
            return code, old, new
    return None


def tick():
    """Шаг рынка: курс тянется к справедливому уровню плюс немного случайности."""
    d = load()
    if not d:
        return
    for c in d.values():
        new = c["rate"] * math.exp(random.gauss(0, 0.006))
        new += (_target(c) - new) * 0.12
        c["rate"] = round(max(new, c["base"] * 0.02), 4)
        c["h"] = (c["h"] + [c["rate"]])[-24:]
    _save(d)


def react_all(deltas: dict):
    """События в стране: рост напряжённости ослабляет её валюту, спад — укрепляет."""
    d = load()
    changed = False
    for c in d.values():
        dt = deltas.get(c["iso"])
        if not dt:
            continue
        pct = max(-6.0, min(8.0, dt * 0.35))
        c["rate"] = round(max(c["rate"] * (1 + pct / 100), c["base"] * 0.02), 4)
        c["h"] = (c["h"] + [c["rate"]])[-24:]
        changed = True
    if changed:
        _save(d)


# ---------------------------------------------------------------- отображение

def _g(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ")


def _fmt(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") if x >= 1000 else (f"{x:.2f}" if x >= 10 else f"{x:.3f}")


def render_lines() -> list:
    """Строки для экрана биржи. Пусто, если новых валют нет."""
    d = load()
    if not d:
        return []
    out = ["", "🪙 <b>Новые валюты</b> <i>(единиц за $1)</i>"]
    for code, c in sorted(d.items()):
        h = c["h"]
        ch = (h[0] / h[-1] - 1) * 100 if len(h) > 1 and h[-1] else 0.0     # сила валюты: меньше единиц за $1 — крепче
        arrow = "🟢▲" if ch > 0.05 else "🔴▼" if ch < -0.05 else "⚪️▬"
        auto = " 🆕" if c.get("auto") else ""
        out.append(f"<b>{esc(code)}</b>{auto} · {esc(c['name'])} <i>({esc(_name(c['iso']))})</i>")
        out.append(f"   <b>{_fmt(c['rate'])}</b> {arrow} {ch:+.1f}% · 🥇 {_g(c['gold'])} т")
        out.append(f"   <code>{world.spark(h[-16:])}</code>")
    return out


def builtin_lines() -> list:
    """Короткая сводка базовых валютных пар для /currency."""
    m = world.market()["v"]
    out = ["💱 <b>Базовые пары</b>"]
    for asset in world.MARKET_CATS.get("fx", ("", []))[1]:
        if asset not in world.ASSETS or not world.asset_active(asset):
            continue
        out.append(f"{world.ASSETS[asset][0]} · <b>{world.fmt_price(asset, m.get(asset, world.ASSETS[asset][1]))}</b>")
    return out


# ---------------------------------------------------------------- команды

def _num(s: str):
    try:
        return float(s.replace(",", ".").replace(" ", ""))
    except ValueError:
        return None


async def newcurrency_command(update, context):
    """/newcurrency КОД Название [золото 500] [курс 12] [страна Франция] — создать валюту своей страны."""
    msg, user = update.effective_message, update.effective_user
    import persons
    blk = persons.block_text(user.id)
    if blk:
        await safe_reply(msg, blk)
        return
    args = context.args or []
    if len(args) < 2:
        await safe_reply(msg, "🪙 <b>Новая валюта</b>\n"
                              "<code>/newcurrency НОВР Новый рубль золото 500</code>\n"
                              "• <b>золото</b> — золотой запас в тоннах (от него зависит курс);\n"
                              "• <b>курс</b> — стартовая цена за $1 (по желанию, иначе посчитается по золоту);\n"
                              "• <b>страна</b> — только для админов (игрок создаёт валюту своей страны).\n"
                              "<i>У страны может быть одна валюта.</i>")
        return
    code, rest = args[0], " ".join(args[1:])
    gold = rate = None
    m = re.search(r"золот\w*\s+(\d[\d.,]*)(?:\s*(?:тонн\w*|т\b))?", rest, re.I)
    if m:
        gold = _num(m.group(1))
        rest = rest.replace(m.group(0), " ")
    m = re.search(r"курс\s+([\d.,]+)", rest, re.I)
    if m:
        rate = _num(m.group(1))
        rest = rest.replace(m.group(0), " ")
    iso = None
    m = re.search(r"страна\s+(.+)$", rest, re.I)
    if m:
        if not is_staff(user.id):
            await safe_reply(msg, "❌ Валюту другой страны создают только админы.")
            return
        found = find_countries(m.group(1))
        iso = found[0] if found else None
        rest = rest[:m.start()]
        if not iso:
            await safe_reply(msg, "❌ Не понял, какая страна.")
            return
    iso = iso or world.mycountry(user.id)
    if not iso:
        await safe_reply(msg, "❌ Сначала выбери свою страну (<code>/mycountry Страна</code>).")
        return
    name = re.sub(r"\s+", " ", rest).strip()[:30] or f"Валюта {code.upper()}"
    if gold is None:
        await safe_reply(msg, "❌ Укажи золотой запас: <code>золото 500</code> (в тоннах). От него зависит курс валюты.")
        return
    from rptime import get_rp_datetime
    ok, res = await db.arun(create, code, name, iso, user.id, gold, rate, get_rp_datetime().get("year"))
    if not ok:
        await safe_reply(msg, f"❌ {res}")
        return
    text = (f"🪙 <b>Новая валюта</b>\n━━━━━━━━━━━━━━━━\n"
            f"<b>{esc(_name(iso))}</b> вводит <b>{esc(name)}</b> (<code>{esc(code.upper())}</code>).\n"
            f"🥇 Золотой запас: <b>{_g(res['gold'])} т</b> · курс <b>{_fmt(res['rate'])}</b> за $1\n"
            "<i>Курс зависит от золотого запаса, напряжённости и событий в стране. Смотри в разделе «Биржа».</i>")
    await safe_reply(msg, text)
    try:                                                 # заодно в мировой чат
        from events import publish
        await publish(context.bot, text)
    except Exception:
        pass


async def goldreserve_command(update, context):
    """/goldreserve Страна 500 | +50 | -30 — админ меняет золотой запас валюты страны."""
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        await safe_reply(msg, "❌ Только для админов.")
        return
    text = " ".join(context.args or [])
    isos = find_countries(text)
    m = re.search(r"([+-]?)\s*(\d[\d.,]*)\s*(?:т\b|тонн\w*)?\s*$", text)
    if not isos or not m or _num(m.group(2)) is None:
        await safe_reply(msg, "Используй: <code>/goldreserve Франция 800</code> (задать), <code>/goldreserve Франция +50</code> или <code>-30</code>")
        return
    val = _num(m.group(2))
    rel = bool(m.group(1))
    res = await db.arun(set_gold, isos[0], -val if m.group(1) == "-" else val, rel)
    if not res:
        await safe_reply(msg, f"ℹ️ У страны {esc(_name(isos[0]))} нет своей валюты. Её создают командой /newcurrency.")
        return
    code, old, new = res
    await safe_reply(msg, f"🥇 Золотой запас <b>{esc(code)}</b> ({esc(_name(isos[0]))}): {_g(old)} → <b>{_g(new)} т</b>. Курс пересчитан.")


async def delcurrency_command(update, context):
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        await safe_reply(msg, "❌ Только для админов.")
        return
    code = (context.args or [""])[0]
    ok = await db.arun(delete, code) if code else False
    await safe_reply(msg, f"🗑 Валюта <b>{esc(code.upper())}</b> удалена." if ok else "ℹ️ Такой валюты нет. Пример: <code>/delcurrency НОВР</code>")


async def currency_command(update, context):
    lines = render_lines()
    base = builtin_lines()
    if lines:
        text = "\n".join(["🪙 <b>Валюты</b>"] + base + [""] + lines[1:])
    else:
        text = "\n".join(["🪙 <b>Валюты</b>"] + base +
                         ["", "Новых валют пока нет. Создать: <code>/newcurrency КОД Название золото 500</code>"])
    await safe_reply(update.effective_message, text)

"""
ANKETACHECK.PY — проверка данных в анкете игрока.

Что проверяется у государства:
• числа: «70 млрд», «9 млн», «60 тыс», «$1.2 trillion» разбираются в числа; текст вместо числа — ошибка;
• согласованность: ВВП на душу ≈ ВВП / население; армия и резерв — разумная доля населения; бюджет — разумная доля ВВП;
• деньги можно писать в долларах, рублях, евро, гривнах, тенге, юанях и других валютах — пересчёт в $ по текущему курсу мира/валют игроков;
• реальная страна — сверка со Всемирным банком на РП-год (население, ВВП, ВВП на душу, численность вооружённых сил),
  столица, континент, ядерное оружие (есть ли оно у страны на самом деле);
• выдуманная страна — столица не должна быть столицей другой страны, континент должен быть континентом.
У организации: численность и бюджет — числа, бюджет на человека не фантастический, штаб указан.
Везде: ссылки и @ники в полях, «юз» совпадает с автором.
Итог: ошибки (⛔ — анкета не проходит), предупреждения (⚠️ — решает админ), подтверждённое (✅).
"""
import asyncio
import logging
import re

import geo
from worldbank import ISO_RU, fetch_value

log = logging.getLogger(__name__)

_UNITS = (("трлн", 1e12), ("триллион", 1e12), ("trillion", 1e12), ("млрд", 1e9), ("миллиард", 1e9), ("billion", 1e9), ("bn", 1e9),
          ("млн", 1e6), ("миллион", 1e6), ("million", 1e6), ("mln", 1e6), ("тыс", 1e3), ("thousand", 1e3))
_SHORT = {"k": 1e3, "к": 1e3, "m": 1e6, "м": 1e6, "b": 1e9, "t": 1e12}
_NUM = r"(\d[\d \u00a0]*(?:[.,]\d+)?)"
_RANGE = re.compile(_NUM + r"\s*[-–—]\s*" + r"(\d[\d \u00a0]*(?:[.,]\d+)?)")
NUCLEAR = {"USA", "RUS", "GBR", "FRA", "CHN", "IND", "PAK", "PRK", "ISR"}
_NONE = re.compile(r"^(?:нет|не\s+имеет|отсутств\w*|без|0|никак\w*|-|—)\b", re.I)
_YES = re.compile(r"(?:есть|имеет|да\b|обладает|владеет)", re.I)
_LINK = re.compile(r"https?://|t\.me|www\.|@\w{3,}", re.I)

# регион из geo.py → континент
_CONT = {"NAM": "северная америка", "CAR": "северная америка", "SAM": "южная америка", "WEU": "европа", "NEU": "европа", "CEU": "европа",
         "BAL": "европа", "EEU": "европа", "CAU": "азия", "CAS": "азия", "ME": "азия", "SAS": "азия", "SEA": "азия", "EAS": "азия",
         "NAF": "африка", "SSA": "африка", "OCE": "океания"}
_TRANS = {"RUS": {"европа", "азия"}, "TUR": {"европа", "азия"}, "KAZ": {"азия", "европа"}, "EGY": {"африка", "азия"},
          "AZE": {"азия", "европа"}, "GEO": {"азия", "европа"}, "ARM": {"азия", "европа"}, "CYP": {"европа", "азия"}}


def parse_number(text) -> float | None:
    """«70 млрд» → 7e10, «9,2 млн» → 9.2e6, «60-70 тыс» → 65000, «$1.2 trillion» → 1.2e12, «7 500» → 7500. Нет числа — None."""
    t = (text or "").lower().replace("≈", " ").replace("~", " ").replace("$", " ").replace("€", " ").replace("около", " ")
    m = _RANGE.search(t)
    if m:
        a, b, tail = m.group(1), m.group(2), t[m.end():]
        va, vb = _to_float(a), _to_float(b)
        if va is None or vb is None:
            return None
        return (va + vb) / 2 * _unit(tail)
    m = re.search(_NUM, t)
    if not m:
        return None
    v = _to_float(m.group(1))
    return None if v is None else v * _unit(t[m.end():])


def _to_float(s: str):
    s = re.sub(r"[ \u00a0]", "", s).replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _unit(tail: str) -> float:
    tail = tail.strip()
    for name, mult in _UNITS:
        if tail.startswith(name):
            return mult
    m = re.match(r"([kmbtкмт])\b", tail)
    return _SHORT.get(m.group(1), 1.0) if m else 1.0


def _has_unit(text: str) -> bool:
    return any(n in (text or "").lower() for n, _m in _UNITS) or bool(re.search(r"\d\s*[kmbtкмт]\b", (text or "").lower()))


# Курс валют для денежных полей анкеты. Берём динамические котировки мира (world.market),
# а для валют игроков — текущий курс из currencies.load(). Всё считаем в РП-долларах.
_FX_PAIRS = {
    "RUB": ("usdrub", False), "EUR": ("eurusd", True), "GBP": ("gbpusd", True),
    "CNY": ("usdcny", False), "JPY": ("usdjpy", False), "CHF": ("usdchf", False),
    "TRY": ("usdtry", False), "INR": ("usdinr", False), "BRL": ("usdbrl", False),
    "KRW": ("usdkrw", False), "MXN": ("usdmxn", False), "ZAR": ("usdzar", False),
    "CAD": ("usdcad", False), "AUD": ("usdaud", False), "SEK": ("usdsek", False),
    "NOK": ("usdnok", False), "PLN": ("usdpln", False), "UAH": ("usduah", False),
    "KZT": ("usdkzt", False),
}
_DEFAULT_FX = {
    "usdrub": 30.0, "eurusd": 1.30, "gbpusd": 1.60, "usdcny": 6.80, "usdjpy": 100.0,
    "usdchf": 1.0, "usdtry": 1.5, "usdinr": 45.0, "usdbrl": 2.0, "usdkrw": 1100.0,
    "usdmxn": 12.0, "usdzar": 7.0, "usdcad": 1.0, "usdaud": 1.0, "usdsek": 7.0,
    "usdnok": 6.0, "usdpln": 3.0, "usduah": 5.0, "usdkzt": 150.0,
}
_KNOWN_CODES = {"USD", "RUB", "EUR", "GBP", "CNY", "JPY", "CHF", "TRY", "INR", "BRL",
                "KRW", "MXN", "ZAR", "CAD", "AUD", "SEK", "NOK", "PLN", "UAH", "KZT"}
_CURRENCY_PATTERNS = (
    (r"канадск\w*\s+доллар(?:а|ов|ы|ах|е|у)?|cad", "CAD"),
    (r"австралийск\w*\s+доллар(?:а|ов|ы|ах|е|у)?|aud", "AUD"),
    (r"доллар(?:а|ов|ы|ах|ам|ами|е|у)?|долл\.?|бакс\w*|usd", "USD"),
    (r"рубл(?:ь|я|ей|и|ю|ем|е|ях|ям|ями|ами)?|руб\.?|rur|rub|р\.", "RUB"),
    (r"евро|eur", "EUR"),
    (r"фунт(?:а|ов|ы|ах|е|у)?|стерлинг\w*|gbp", "GBP"),
    (r"юан(?:ь|я|ей|и|ях|е)?|yuan|rmb|cny", "CNY"),
    (r"иен(?:а|ы|у|е|ах)?|йен(?:а|ы|у|е|ах)?|jpy", "JPY"),
    (r"франк(?:а|ов|и|ах|е)?|chf", "CHF"),
    (r"лир(?:а|ы|у|е|ах)?|try", "TRY"),
    (r"гривн(?:а|ы|у|е|ах|ей|ен)?|uah", "UAH"),
    (r"тенге|kzt", "KZT"),
    (r"рупи(?:я|и|й|ю|ях)?|inr", "INR"),
    (r"реал(?:а|ов|ы|ах|е|у)?|brl", "BRL"),
    (r"вон(?:а|ы|у|е|ах)?|krw", "KRW"),
    (r"песо|mxn", "MXN"),
    (r"рэнд(?:а|ов|ы|е|ах)?|zar", "ZAR"),
    (r"злот(?:ый|ого|ые|ых|ом)?|pln", "PLN"),
    (r"шведск\w*\s+крон\w*|sek", "SEK"),
    (r"норвежск\w*\s+крон\w*|nok", "NOK"),
)
_CURRENCY_SYMBOLS = (("₽", "RUB"), ("€", "EUR"), ("£", "GBP"), ("₴", "UAH"),
                     ("₸", "KZT"), ("₺", "TRY"), ("$", "USD"), ("¥", "CNY"))


def _custom_currencies() -> dict:
    try:
        import currencies
        data = currencies.load()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def currency_of(text) -> str | None:
    """Код валюты в строке: рубли/доллары/евро/гривны/тенге/юани/иены... или валюта игрока."""
    raw = str(text or "")
    if not raw.strip():
        return None
    low = raw.lower().replace("ё", "е")
    custom = _custom_currencies()
    if custom:
        # имя валюты игрока проверяем раньше слов вроде «рубль»/«доллар»
        for code, rec in sorted(custom.items(), key=lambda kv: -len(str((kv[1] or {}).get("name") or ""))):
            name = str((rec or {}).get("name") or "").strip().lower().replace("ё", "е")
            if len(name) >= 3 and re.search(r"(?<![а-яa-z])" + re.escape(name) + r"(?![а-яa-z])", low):
                return str(code).upper()
        for code in custom:
            if re.search(r"(?<![a-zа-я])" + re.escape(str(code)) + r"(?![a-zа-я])", raw, re.I):
                return str(code).upper()
    for code in sorted(_KNOWN_CODES, key=len, reverse=True):
        if re.search(r"(?<![a-zа-я])" + re.escape(code) + r"(?![a-zа-я])", raw, re.I):
            return code
    for pattern, code in _CURRENCY_PATTERNS:
        if re.search(r"(?<![а-яa-z])(?:" + pattern + r")(?![а-яa-z])", low):
            return code
    for symbol, code in _CURRENCY_SYMBOLS:
        if symbol in raw:
            return code
    return None


def _fx_value(pair: str) -> float:
    try:
        import world
        m = world.market()
        v = m.get("v", {}) if isinstance(m, dict) else {}
        if pair in v:
            return float(v[pair])
    except Exception:
        pass
    try:
        import world
        return float(world.ASSETS[pair][1])
    except Exception:
        return float(_DEFAULT_FX.get(pair, 1.0))


def currency_rate(code: str) -> float | None:
    """Сколько РП-долларов стоит 1 единица валюты (динамический курс)."""
    code = str(code or "").upper()
    if code == "USD":
        return 1.0
    if code in _FX_PAIRS:
        pair, multiply = _FX_PAIRS[code]
        val = _fx_value(pair)
        if val <= 0:
            return None
        return val if multiply else 1.0 / val
    try:
        import currencies
        rec = currencies.load().get(code)
        rate = float((rec or {}).get("rate") or 0)
        if rate > 0:
            return 1.0 / rate                      # курс валюты игрока: единиц за $1
    except Exception:
        pass
    return None


def parse_money(text, default_currency: str = "USD"):
    """(сумма в РП-долларах, инфо о валюте/курсе). «100 млрд руб.» → USD по текущему курсу."""
    raw = str(text or "")
    value = parse_number(raw)
    if value is None:
        return None, {}
    code = currency_of(raw) or str(default_currency or "USD").upper()
    rate = currency_rate(code)
    if rate is None:
        return value, {"currency": code, "usd_per_unit": None, "units_per_usd": None,
                       "converted": False, "unknown": True, "raw": raw}
    return value * rate, {"currency": code, "usd_per_unit": rate,
                          "units_per_usd": (1.0 / rate if rate else None),
                          "converted": code != "USD", "unknown": False, "raw": raw}


def money_usd(text, default_currency: str = "USD") -> float | None:
    return parse_money(text, default_currency)[0]


def money_rate_note(info: dict) -> str:
    if not info or not info.get("converted") or info.get("unknown"):
        return ""
    code = info.get("currency") or ""
    if info.get("units_per_usd"):
        return f"1 $ = {info['units_per_usd']:.4g} {code}"
    return f"1 {code} = {info.get('usd_per_unit', 0):.4g} $"


def fmt(n: float) -> str:
    for lim, suf in ((1e12, "трлн"), (1e9, "млрд"), (1e6, "млн"), (1e3, "тыс")):
        if abs(n) >= lim:
            v = n / lim
            return f"{v:.1f}".rstrip("0").rstrip(".").replace(".", ",") + f" {suf}"
    return f"{n:.0f}"


def _norm(s: str) -> str:
    s = re.sub(r"\(.*?\)", " ", (s or "").lower().replace("ё", "е"))
    return re.sub(r"[^\w]+", " ", s).strip()


def continent_of(text: str):
    t = (text or "").lower()
    if "евраз" in t:
        return "евразия"
    if "европ" in t:
        return "европа"
    if "афри" in t:
        return "африка"
    if "австрал" in t or "океан" in t:
        return "океания"
    if "антаркт" in t:
        return "антарктида"
    if "америк" in t:
        if "южн" in t:
            return "южная америка"
        if "северн" in t:
            return "северная америка"
        return "америка"
    if "ази" in t:
        return "азия"
    return None


def _is_real(code) -> bool:
    return bool(code) and not str(code).startswith("X_") and code in ISO_RU


async def _wb(iso: str, code: str, year):
    try:
        res = await fetch_value(iso, code, year)
        return float(res[0]) if res and res[0] else None
    except Exception as e:
        log.info("Всемирный банк (%s, %s) недоступен: %s", iso, code, type(e).__name__)
        return None


def _cmp(label: str, claim: float, real: float, out: dict, err_x: float, warn_x: float = 1.5, unit: str = ""):
    """Сверка заявленного с реальным: в пределах warn_x — ✅, до err_x — ⚠️, дальше — ⛔."""
    if not claim or not real:
        return
    k = max(claim, real) / min(claim, real)
    word = "больше" if claim > real else "меньше"
    if k < warn_x:
        out["oks"].append(f"{label} совпадает с реальным (≈{fmt(real)}{unit})")
    elif k < err_x:
        out["warns"].append(f"{label}: в анкете {fmt(claim)}{unit}, в реальности ≈{fmt(real)}{unit} (в {k:.1f} раза {word})")
    else:
        out["errors"].append(f"{label}: в анкете {fmt(claim)}{unit}, в реальности ≈{fmt(real)}{unit} — расхождение в {k:.1f} раза")


async def check(kind: str, fields: dict, plan: dict, entry: dict, year=None) -> dict:
    """Возвращает {'errors': [...], 'warns': [...], 'oks': [...]}."""
    out = {"errors": [], "warns": [], "oks": []}
    f = {k: (v or "").strip() for k, v in fields.items()}
    # --- общее: ссылки и @ники в полях, юз
    for k, v in f.items():
        if k not in ("yuz",) and _LINK.search(v):
            out["warns"].append("в поле есть ссылка или @ник: " + v[:40])
            break
    yuz, nick = f.get("yuz", "").lstrip("@ ").lower(), (entry.get("username") or "").lower()
    if not yuz:
        out["warns"].append("не указан «юз»")
    elif nick and yuz != nick:
        out["warns"].append(f"юз в анкете «{f['yuz']}» не совпадает с ником автора @{entry['username']}")
    elif nick:
        out["oks"].append("юз совпадает с автором")
    extra_lines = [x.strip() for x in str(f.get("_extra") or "").splitlines() if x.strip()]
    if extra_lines:
        out["oks"].append(f"доп. сведения учтены: {len(extra_lines)}")
    if kind == "org":
        _check_org(f, out)
    elif kind == "person":
        _check_person(f, out)
    else:
        await _check_country(f, plan, out, year)
    return out


_STATELESS = re.compile(r"без гражданств|апатрид|нет", re.I)
_POOR = re.compile(r"студент|школьник|безработн|рабочий|уборщик|официант|пенсионер", re.I)


def _check_person(f: dict, out: dict):
    from persons import HEADS
    from worldbank import find_countries
    age_raw = f.get("age", "")
    age = parse_number(age_raw) if age_raw else None
    if age_raw and age is None:
        out["errors"].append(f"«Возраст» — не число: «{age_raw[:20]}»")
    elif age is not None:
        if age < 10 or age > 120:
            out["errors"].append(f"возраст {age:.0f} — так не бывает")
        elif age < 18 or age > 90:
            out["warns"].append(f"возраст {age:.0f} — необычный, нужно подтверждение админа")
        else:
            out["oks"].append(f"возраст {age:.0f}: нормально")
    cit = f.get("citizen", "")
    if cit and not _STATELESS.search(cit):
        found = find_countries(cit)
        if found:
            out["oks"].append(f"гражданство: {ISO_RU.get(found[0], found[0])}")
        else:
            out["warns"].append(f"не распознал страну в «Гражданство»: «{cit[:30]}»")
    elif not cit:
        out["warns"].append("не указано гражданство")
    role = f.get("role", "")
    if not role:
        out["warns"].append("не указана профессия или должность")
    elif HEADS.search(role):
        out["warns"].append(f"должность «{role[:30]}» — глава государства: решает админ (место может быть занято игроком или ИИ-страной)")
    cap_raw = f.get("capital", "")
    cap, capinfo = parse_money(cap_raw) if cap_raw else (None, {})
    if capinfo.get("converted"):
        out["oks"].append(f"Капитал: {cap_raw[:38]} → ≈${fmt(cap)} ({money_rate_note(capinfo)})")
    elif capinfo.get("unknown"):
        out["warns"].append(f"«Капитал»: не знаю курс {capinfo.get('currency')} — считаю число как доллары")
    if cap_raw and cap is None and not _NONE.match(cap_raw):
        out["errors"].append(f"«Капитал» — не число: «{cap_raw[:30]}»")
    elif cap is not None:
        if cap > 5e11:
            out["errors"].append(f"капитал {fmt(cap)} $ — больше состояния любого человека на планете")
        elif cap > 1e10:
            out["warns"].append(f"капитал {fmt(cap)} $ — уровень богатейших людей мира, нужно подтверждение админа")
        elif role and _POOR.search(role) and cap > 1e6:
            out["warns"].append(f"капитал {fmt(cap)} $ не вяжется с профессией «{role[:25]}»")
        else:
            out["oks"].append(f"капитал {fmt(cap)} $: правдоподобно")
        if cap_raw and not _has_unit(cap_raw) and cap < 1000:
            out["warns"].append(f"капитал «{cap_raw[:20]}» без единиц — укажи (тыс/млн/млрд)")
    bio = f.get("bio", "")
    if len(bio) < 40:
        out["warns"].append("биография слишком короткая (нужно хотя бы пара предложений)")
    name = f.get("name", "")
    if len(name.split()) < 2:
        out["warns"].append("укажи имя и фамилию персонажа")


def _check_org(f: dict, out: dict):
    size = parse_number(f.get("size")) if f.get("size") else None
    budget_raw = f.get("budget", "")
    budget, binfo = parse_money(budget_raw) if budget_raw else (None, {})
    if binfo.get("converted"):
        out["oks"].append(f"Бюджет: {budget_raw[:38]} → ≈${fmt(budget)} ({money_rate_note(binfo)})")
    elif binfo.get("unknown"):
        out["warns"].append(f"«Бюджет»: не знаю курс {binfo.get('currency')} — считаю число как доллары")
    if f.get("size") and size is None:
        out["errors"].append(f"«Численность» — не число: «{f['size'][:30]}»")
    elif size is not None:
        if size < 1:
            out["errors"].append("численность меньше одного человека")
        elif size > 1e7:
            out["errors"].append(f"численность {fmt(size)} — больше любой реальной организации")
        elif size > 2e6:
            out["warns"].append(f"численность {fmt(size)} — очень много, нужно подтверждение админа")
    if f.get("budget") and budget is None and not _NONE.match(f["budget"]):
        out["warns"].append(f"«Бюджет» без числа: «{f['budget'][:30]}»")
    if size and budget and size >= 1:
        per = budget / size
        if per > 5e6:
            out["warns"].append(f"бюджет на одного участника ≈{fmt(per)} — слишком щедро")
        elif per < 1 and budget > 0:
            out["warns"].append("бюджет на одного участника меньше доллара — нереалистично мало")
        else:
            out["oks"].append(f"бюджет на участника ≈{fmt(per)} — выглядит правдоподобно")
    if not f.get("hq"):
        out["warns"].append("не указана штаб-квартира")
    if not f.get("leader"):
        out["warns"].append("не указан руководитель")
    if not f.get("type"):
        out["warns"].append("не указан тип организации")
    if not f.get("flag"):
        out["warns"].append("не указан флаг / символика")


async def _check_country(f: dict, plan: dict, out: dict, year):
    code = plan.get("code") if plan else None
    real = _is_real(code)
    names = {"gdp": "ВВП", "gdp_pc": "ВВП на душу", "budget": "Гос. бюджет", "pop": "Население", "army": "Регулярная армия", "reserve": "Резерв"}
    n = {}
    money_keys = {"gdp", "gdp_pc", "budget"}
    for k, label in names.items():
        raw = f.get(k, "")
        if not raw or raw in ("-", "—", "–", "?"):
            continue
        if k in money_keys:
            v, minfo = parse_money(raw)
        else:
            v, minfo = parse_number(raw), {}
        if v is None:
            if k == "reserve" and _NONE.match(raw):
                n[k] = 0.0
                continue
            out["errors"].append(f"«{label}» — не число: «{raw[:30]}»")
            continue
        if minfo.get("converted"):
            out["oks"].append(f"{label}: {raw[:38]} → ≈${fmt(v)} ({money_rate_note(minfo)})")
        elif minfo.get("unknown"):
            out["warns"].append(f"«{label}»: не знаю курс {minfo.get('currency')} — считаю число как доллары")
        if v < 0:
            out["errors"].append(f"«{label}» отрицательное")
            continue
        if k in ("gdp", "budget") and v < 1e6 and not _has_unit(raw):
            out["warns"].append(f"«{label}»: {raw[:25]} — укажи единицы (тыс/млн/млрд/трлн)")
        if k == "pop" and v < 1000 and not _has_unit(raw):
            out["warns"].append(f"«{label}»: {raw[:25]} — укажи единицы (тыс/млн)")
        n[k] = v
    gdp, pc, bud, pop, army, res = (n.get(k) for k in ("gdp", "gdp_pc", "budget", "pop", "army", "reserve"))

    # --- согласованность внутри анкеты
    if pop:
        if pop > 1.6e9 and code not in ("CHN", "IND"):
            out["errors"].append(f"население {fmt(pop)} — больше любой страны мира")
        elif pop < 500:
            out["warns"].append(f"население всего {fmt(pop)} человек")
    if gdp and pop:
        calc = gdp / pop
        if pc:
            k = max(calc, pc) / min(calc, pc)
            if k > 3:
                out["errors"].append(f"ВВП на душу не сходится: ВВП / население = {fmt(calc)}, а указано {fmt(pc)}")
            elif k > 1.5:
                out["warns"].append(f"ВВП на душу немного не сходится: по расчёту ≈{fmt(calc)}, указано {fmt(pc)}")
            else:
                out["oks"].append(f"ВВП на душу сходится с ВВП и населением (≈{fmt(calc)})")
        else:
            out["oks"].append(f"ВВП на душу по расчёту ≈{fmt(calc)}")
    pcv = pc or (gdp / pop if gdp and pop else None)
    if pcv:
        if pcv < 50 or pcv > 500_000:
            out["errors"].append(f"ВВП на душу {fmt(pcv)} — таких значений в мире нет")
        elif pcv < 200 or pcv > 200_000:
            out["warns"].append(f"ВВП на душу {fmt(pcv)} — крайне необычно")
    if army and pop:
        share = army / pop
        if share > 0.06:
            out["errors"].append(f"регулярная армия {fmt(army)} — это {share:.0%} населения, так не бывает")
        elif share > 0.03:
            out["warns"].append(f"регулярная армия — {share:.1%} населения (очень милитаризованная страна)")
        else:
            out["oks"].append(f"регулярная армия — {share:.1%} населения: разумно")
        if res is not None:
            tot = (army + res) / pop
            if tot > 0.35:
                out["errors"].append(f"армия и резерв вместе — {tot:.0%} населения, так не бывает")
            elif tot > 0.15:
                out["warns"].append(f"армия и резерв вместе — {tot:.0%} населения, очень много")
    if bud and gdp:
        share = bud / gdp
        if share > 1.5:
            out["errors"].append(f"гос. бюджет {fmt(bud)} больше ВВП в {share:.1f} раза")
        elif share > 0.65 or share < 0.05:
            out["warns"].append(f"гос. бюджет — {share:.0%} от ВВП, обычно 15–50%")
        else:
            out["oks"].append(f"гос. бюджет — {share:.0%} от ВВП: разумно")
    mp_raw = f.get("military_pct", "")
    if mp_raw and mp_raw not in ("-", "—", "–", "?"):
        mp = parse_number(mp_raw)
        if mp is None:
            out["warns"].append(f"«Военные расходы (% ВВП)» — не число: «{mp_raw[:20]}»")
        elif mp < 0 or mp > 40:
            out["warns"].append(f"«Военные расходы (% ВВП)» {mp:g}% — необычная доля (обычно 1–15%)")
        elif mp > 15:
            out["warns"].append(f"военные расходы {mp:g}% ВВП — очень много")
        else:
            out["oks"].append(f"военные расходы {mp:g}% ВВП: разумно")
    for pkey, plabel in (("healthcare", "Медицина (% ВВП)"), ("education", "Образование (% ВВП)"),
                         ("transport", "Транспорт (% ВВП)")):
        raw_s = f.get(pkey, "")
        if raw_s and raw_s not in ("-", "—", "–", "?"):
            val_s = parse_number(raw_s)
            if val_s is None:
                out["warns"].append(f"«{plabel}» — не число: «{raw_s[:20]}»")
            elif val_s < 0 or val_s > 30:
                out["warns"].append(f"«{plabel}» {val_s:g}% — необычная доля ВВП (обычно 0–30%)")

    # --- ядерное оружие
    raw = f.get("nukes", "")
    if raw and raw not in ("-", "—", "?"):
        cnt = 0.0 if _NONE.match(raw) else parse_number(raw)
        has = (cnt or 0) > 0 or (cnt is None and bool(_YES.search(raw)))
        if cnt and cnt > 20000:
            out["errors"].append(f"боезарядов {fmt(cnt)} — больше арсеналов всех стран мира вместе")
        if has and real and code not in NUCLEAR:
            out["warns"].append("у этой страны в реальности нет ядерного оружия — нужно решение админа")
        elif has and not real:
            out["warns"].append("выдуманная страна заявляет ядерное оружие — нужно решение админа")
        elif not has and real and code in NUCLEAR:
            out["warns"].append("в реальности у страны есть ядерное оружие, а в анкете «нет»")
        elif real:
            out["oks"].append("ядерный статус совпадает с реальным")

    # --- столица и континент
    cap = f.get("capital", "")
    if cap:
        from wikiphoto import CAPITALS
        if real and CAPITALS.get(code):
            if _norm(cap) in _norm(CAPITALS[code]) or _norm(CAPITALS[code]) in _norm(cap):
                out["oks"].append("столица совпадает с реальной")
            else:
                out["warns"].append(f"в реальности столица — {CAPITALS[code].split(' (')[0]} (в анкете: {cap[:30]})")
        elif not real:
            other = next((i for i, c in CAPITALS.items() if _norm(c) == _norm(cap)), None)
            if other:
                out["warns"].append(f"{cap[:30]} — столица другой страны ({ISO_RU.get(other, other)})")
    cont_text = f.get("continent", "")
    if cont_text:
        cont = continent_of(cont_text)
        if not cont:
            out["warns"].append(f"«{cont_text[:25]}» не похоже на континент")
        elif real and code in geo.REGION:
            true = _TRANS.get(code) or {_CONT.get(geo.REGION[code])}
            if cont in true or cont == "евразия" and true & {"европа", "азия"} or cont == "америка" and true & {"северная америка", "южная америка"}:
                out["oks"].append("континент указан верно")
            else:
                out["warns"].append(f"континент: в реальности {' / '.join(sorted(x for x in true if x)).capitalize()}, в анкете «{cont_text[:25]}»")

    # --- реальные данные Всемирного банка
    if real:
        res_wb = await asyncio.gather(_wb(code, "SP.POP.TOTL", year), _wb(code, "NY.GDP.MKTP.CD", year),
                                      _wb(code, "NY.GDP.PCAP.CD", year), _wb(code, "MS.MIL.TOTL.P1", year))
        r_pop, r_gdp, r_pc, r_army = res_wb
        if not any(res_wb):
            out["warns"].append("не смог сверить числа со Всемирным банком (сервис недоступен или нет данных)")
        _cmp("Население", pop, r_pop, out, err_x=3.0)
        _cmp("ВВП", gdp, r_gdp, out, err_x=4.0)
        _cmp("ВВП на душу", pc, r_pc, out, err_x=4.0)
        _cmp("Регулярная армия", army, r_army, out, err_x=4.0, warn_x=2.0)

"""
RESOURCES.PY — ресурсы стран, экспортные цены и месторождения.

• У стран есть доли в мировом производстве ресурсов (нефть, газ, золото, металлы, зерно…).
• Игрок может зафиксировать свою экспортную цену: `/resource price золото 1500`.
  Если его доля в мире большая (гегемон), мировая цена постепенно пойдёт к его цене.
• ВВП получает дельту от отклонения цены от базовой и от работающих месторождений.
• Новое месторождение сначала строится (несколько РП-месяцев), только потом даёт ВВП и доходы.
"""
import json
import logging
import random
import re
from datetime import datetime

import database as db
import world
from rptime import get_rp_datetime
from textutils import esc

log = logging.getLogger(__name__)

VALUE_ADDED = 0.6             # доля выручки, попадающая в ВВП как добавленная стоимость
HEGEMON_SHARE = 0.10          # с какой доли страны её фикс. цена влияет на мировой рынок
BUILD_MONTHS = (3, 8)         # сколько РП-месяцев строится новое месторождение
DISCOVERY_SHARE = 0.01        # новое месторождение = 1% мирового рынка этого ресурса в год

# средняя годовая стоимость мирового рынка ресурса, USD (для расчёта вклада в ВВП)
WORLD_VALUE = {
    "oil": 2.4e12, "gas": 1.0e12, "gold": 2.5e11, "silver": 5e10,
    "iron": 4e11, "copper": 2e11, "aluminum": 2e11, "nickel": 6e10,
    "zinc": 4e10, "tin": 2e10, "platinum": 1e10, "steel": 9e11,
    "lithium": 3e10, "rare": 2e10, "coal": 1e12,
    "wheat": 3e11, "rice": 3e11, "corn": 2e11, "sugar": 1.5e11, "coffee": 1.5e11,
    "lead": 2.5e10, "cobalt": 1.5e10, "manganese": 3e10, "titanium": 2e10, "diamonds": 1.4e10,
    "uranium": 8e10, "bauxite": 1.2e11, "phosphate": 4e10, "potash": 2e10,
    "barley": 8e10, "cotton": 5e10, "cocoa": 1.5e10, "tea": 1e10, "fish": 1.5e11,
    "timber": 1.5e11, "rubber": 4e10,
}

ALIASES = {
    "нефт": "oil", "oil": "oil", "газ": "gas", "gas": "gas", "золот": "gold", "gold": "gold",
    "серебр": "silver", "silver": "silver", "желез": "iron", "iron": "iron", "мед": "copper",
    "copper": "copper", "алюмин": "aluminum", "aluminum": "aluminum", "никел": "nickel",
    "nickel": "nickel", "цинк": "zinc", "zinc": "zinc", "олов": "tin", "tin": "tin",
    "платин": "platinum", "platinum": "platinum", "стал": "steel", "steel": "steel",
    "лити": "lithium", "lithium": "lithium", "редкозем": "rare", "rare": "rare",
    "угол": "coal", "coal": "coal", "пшениц": "wheat", "wheat": "wheat", "рис": "rice",
    "rice": "rice", "кукуруз": "corn", "corn": "corn", "сахар": "sugar", "sugar": "sugar",
    "кофе": "coffee", "coffee": "coffee",
    "свинец": "lead", "свинц": "lead", "lead": "lead", "кобальт": "cobalt", "cobalt": "cobalt",
    "марган": "manganese", "manganese": "manganese", "титан": "titanium", "titanium": "titanium",
    "алмаз": "diamonds", "diamond": "diamonds", "уран": "uranium", "uranium": "uranium",
    "боксит": "bauxite", "bauxite": "bauxite", "фосфат": "phosphate", "phosphate": "phosphate",
    "поташ": "potash", "калий": "potash", "potash": "potash",
    "ячмен": "barley", "barley": "barley", "хлоп": "cotton", "cotton": "cotton",
    "какао": "cocoa", "cocoa": "cocoa", "чай": "tea", "tea": "tea", "рыб": "fish", "fish": "fish",
    "древес": "timber", "лес": "timber", "timber": "timber", "каучук": "rubber", "резин": "rubber",
    "rubber": "rubber",
}

_WORDS = {
    "oil": re.compile(r"нефт|нефтян|oil", re.I),
    "gas": re.compile(r"\bгаз|газов|gas", re.I),
    "gold": re.compile(r"золот|gold", re.I),
    "silver": re.compile(r"серебр|silver", re.I),
    "iron": re.compile(r"желез|iron", re.I),
    "copper": re.compile(r"\bмед[ьи]|медн|copper", re.I),
    "aluminum": re.compile(r"алюмин|aluminum", re.I),
    "nickel": re.compile(r"никел|nickel", re.I),
    "zinc": re.compile(r"цинк|zinc", re.I),
    "tin": re.compile(r"олов|tin", re.I),
    "platinum": re.compile(r"платин|platinum", re.I),
    "steel": re.compile(r"\bстал[ьи]|steel", re.I),
    "lithium": re.compile(r"лити|lithium", re.I),
    "rare": re.compile(r"редкозем|rare", re.I),
    "coal": re.compile(r"\bугол|угольн|coal", re.I),
    "wheat": re.compile(r"пшениц|wheat", re.I),
    "rice": re.compile(r"\bрис\b|rice", re.I),
    "corn": re.compile(r"кукуруз|corn", re.I),
    "sugar": re.compile(r"сахар|sugar", re.I),
    "coffee": re.compile(r"кофе|coffee", re.I),
    "lead": re.compile(r"свинец|свинц|lead", re.I),
    "cobalt": re.compile(r"кобальт|cobalt", re.I),
    "manganese": re.compile(r"марган|manganese", re.I),
    "titanium": re.compile(r"титан|titanium", re.I),
    "diamonds": re.compile(r"алмаз|diamond", re.I),
    "uranium": re.compile(r"уран|uranium", re.I),
    "bauxite": re.compile(r"боксит|bauxite", re.I),
    "phosphate": re.compile(r"фосфат|phosphate", re.I),
    "potash": re.compile(r"поташ|калий|potash", re.I),
    "barley": re.compile(r"ячмен|barley", re.I),
    "cotton": re.compile(r"хлоп|cotton", re.I),
    "cocoa": re.compile(r"какао|cocoa", re.I),
    "tea": re.compile(r"\bчай|tea", re.I),
    "fish": re.compile(r"\bрыб|fish", re.I),
    "timber": re.compile(r"древес|\bлес|timber", re.I),
    "rubber": re.compile(r"каучук|резин|rubber", re.I),
}


def alias(word: str):
    low = (word or "").lower().strip()
    if low in ALIASES:
        return ALIASES[low]
    for k, asset in ALIASES.items():
        if k in low:
            return asset
    return None


def _month_index() -> int:
    rp = get_rp_datetime()
    if rp.get("year") and rp.get("month"):
        return int(rp["year"]) * 12 + int(rp["month"]) - 1
    now = datetime.now()
    return now.year * 12 + now.month - 1


# доля страны в мировом производстве (0..1). Остаток — прочие страны.
SHARES = {
    "oil": {"SAU": .13, "RUS": .11, "USA": .09, "IRN": .05, "IRQ": .05, "CAN": .05, "ARE": .04,
            "KWT": .04, "CHN": .04, "NGA": .03, "VEN": .02, "NOR": .02, "BRA": .02, "DZA": .02,
            "KAZ": .02, "MEX": .02},
    "gas": {"RUS": .18, "USA": .16, "IRN": .06, "QAT": .05, "CAN": .05, "CHN": .04, "AUS": .04,
            "SAU": .03, "NOR": .03, "DZA": .02, "TKM": .02, "MYS": .02},
    "gold": {"CHN": .12, "AUS": .10, "RUS": .09, "USA": .07, "CAN": .06, "PER": .05, "ZAF": .04,
             "MEX": .03, "UZB": .03, "BRA": .02, "GHA": .02, "IDN": .02},
    "silver": {"MEX": .23, "PER": .15, "CHN": .14, "CHL": .07, "AUS": .06, "RUS": .05, "USA": .04,
               "POL": .04, "BOL": .03},
    "iron": {"AUS": .35, "BRA": .20, "CHN": .12, "IND": .07, "RUS": .05, "UKR": .03, "CAN": .02,
             "ZAF": .02},
    "copper": {"CHL": .25, "PER": .12, "COD": .08, "CHN": .08, "USA": .06, "RUS": .05, "AUS": .04,
               "ZMB": .04, "CAN": .03, "MEX": .02},
    "aluminum": {"CHN": .50, "IND": .10, "RUS": .07, "CAN": .05, "ARE": .04, "AUS": .03, "BRA": .02,
                 "NOR": .02},
    "nickel": {"IDN": .40, "PHL": .12, "RUS": .08, "AUS": .07, "CAN": .04, "BRA": .03, "CHN": .03},
    "zinc": {"CHN": .30, "PER": .12, "AUS": .10, "RUS": .05, "MEX": .04, "USA": .04, "IND": .03,
             "CAN": .03},
    "tin": {"CHN": .25, "IDN": .20, "MMR": .12, "PER": .08, "BOL": .06, "BRA": .05, "RUS": .03},
    "platinum": {"ZAF": .70, "RUS": .15, "ZWE": .04, "CAN": .03, "USA": .02},
    "steel": {"CHN": .50, "IND": .10, "JPN": .06, "USA": .05, "RUS": .04, "KOR": .04, "DEU": .03,
              "TUR": .03},
    "lithium": {"AUS": .45, "CHL": .25, "ARG": .10, "CHN": .10, "USA": .03, "ZWE": .02},
    "rare": {"CHN": .60, "USA": .10, "AUS": .08, "MMR": .05, "RUS": .04, "IND": .03},
    "coal": {"CHN": .45, "IND": .12, "IDN": .10, "USA": .07, "AUS": .07, "RUS": .05, "ZAF": .03,
             "COL": .02},
    "wheat": {"CHN": .17, "IND": .12, "RUS": .10, "USA": .08, "FRA": .05, "CAN": .04, "AUS": .04,
              "PAK": .03, "UKR": .03, "DEU": .03},
    "rice": {"CHN": .28, "IND": .24, "BGD": .07, "IDN": .07, "VNM": .06, "THA": .05, "MMR": .04,
             "PHL": .03},
    "corn": {"USA": .32, "CHN": .23, "BRA": .10, "ARG": .05, "MEX": .03, "UKR": .03, "IND": .03},
    "sugar": {"BRA": .20, "IND": .15, "THA": .10, "CHN": .07, "PAK": .05, "MEX": .04, "AUS": .03},
    "coffee": {"BRA": .35, "VNM": .17, "COL": .08, "IDN": .07, "ETH": .05, "HND": .04, "IND": .04,
               "UGA": .03},
    "lead": {"CHN": .40, "AUS": .12, "USA": .08, "PER": .07, "MEX": .05, "RUS": .04, "IND": .03},
    "cobalt": {"COD": .70, "RUS": .05, "AUS": .04, "PHL": .03, "CUB": .03, "CAN": .02},
    "manganese": {"ZAF": .35, "AUS": .20, "GAB": .12, "BRA": .08, "CHN": .07, "IND": .05},
    "titanium": {"CHN": .35, "JPN": .15, "RUS": .12, "KAZ": .08, "USA": .07, "UKR": .05},
    "diamonds": {"RUS": .30, "BWA": .20, "COD": .15, "ANG": .10, "CAN": .08, "ZAF": .05},
    "uranium": {"KAZ": .40, "CAN": .15, "AUS": .10, "RUS": .08, "NAM": .05, "NER": .04, "UZB": .03, "CHN": .03},
    "bauxite": {"AUS": .30, "GIN": .20, "BRA": .12, "CHN": .10, "IDN": .07, "IND": .05},
    "phosphate": {"CHN": .40, "MAR": .15, "USA": .10, "RUS": .07, "BRA": .05, "JOR": .04},
    "potash": {"CAN": .35, "RUS": .20, "BLR": .15, "CHN": .10, "DEU": .07, "ISR": .04},
    "barley": {"RUS": .15, "FRA": .12, "DEU": .10, "AUS": .08, "UKR": .07, "CAN": .06, "ESP": .05},
    "cotton": {"CHN": .25, "IND": .20, "USA": .15, "BRA": .10, "PAK": .07, "TUR": .04, "UZB": .03},
    "cocoa": {"CIV": .40, "GHA": .20, "IDN": .12, "NGA": .06, "ECU": .05, "CMR": .04},
    "tea": {"CHN": .35, "IND": .25, "KEN": .12, "LKA": .08, "TUR": .05, "VNM": .04},
    "fish": {"CHN": .35, "PER": .10, "IDN": .08, "IND": .07, "RUS": .05, "JPN": .04, "NOR": .03},
    "timber": {"RUS": .20, "BRA": .12, "CAN": .10, "USA": .09, "CHN": .08, "SWE": .05, "FIN": .04},
    "rubber": {"THA": .35, "IDN": .25, "VNM": .10, "IND": .07, "CHN": .06, "MYS": .04},
}


def load() -> dict:
    """Снимок ресурсной сцены из кэша настроек (без обращения к БД)."""
    return {"shares": SHARES, "prices": world._load("resource_prices", {}) or {},
            "projects": world._load("resource_projects", {}) or {},
            "market": world.market(), "month": _month_index()}


def shares_of(iso: str) -> dict:
    """Доли страны в мире с учётом аннексированных территорий."""
    out = {}
    for territory in world.territories(iso):
        for asset, m in SHARES.items():
            if territory in m:
                out[asset] = out.get(asset, 0.0) + m[territory]
    return out


def _project_value(asset: str, severity: int = 3) -> float:
    return WORLD_VALUE.get(asset, 0) * DISCOVERY_SHARE * (0.7 + 0.15 * max(1, min(5, severity)))


def add_project(iso: str, asset: str, severity: int = 3, months: int = None) -> dict:
    """Добавить строящееся месторождение (пишет в БД — вызывать через db.arun)."""
    if not iso or asset not in WORLD_VALUE:
        return {}
    projects = world._load("resource_projects", {}) or {}
    build = int(months or random.randint(*BUILD_MONTHS))
    start = _month_index()
    p = {"asset": asset, "value": _project_value(asset, severity), "start": start,
         "ready": start + max(1, build), "months": max(1, build)}
    projects.setdefault(iso, []).append(p)
    db.set_setting("resource_projects", json.dumps(projects, ensure_ascii=False))
    return p


def projects_for(iso: str, state: dict = None) -> list:
    st = state or load()
    return list(st["projects"].get(iso, []))


def _ready(project: dict, month: int) -> bool:
    return int(project.get("ready", 0)) <= month


def set_price(iso: str, asset: str, price: float):
    """Зафиксировать экспортную цену. Возвращает (ok, текст/ошибка). Вызывать через db.arun."""
    if asset not in WORLD_VALUE:
        return False, "Не знаю такой ресурс."
    share = shares_of(iso).get(asset, 0.0)
    if share <= 0:
        return False, "У твоей страны нет заметной доли в этом ресурсе."
    base = world.ASSETS.get(asset, ("", 1.0))[1]
    price = float(price or 0)
    if price < base * 0.5 or price > base * 2.5:
        return False, f"Цена должна быть от {world.fmt_price(asset, base * 0.5)} до {world.fmt_price(asset, base * 2.5)}."
    prices = world._load("resource_prices", {}) or {}
    prices.setdefault(iso, {})[asset] = round(price, 4)
    db.set_setting("resource_prices", json.dumps(prices, ensure_ascii=False))
    return True, f"Цена {world.ASSETS[asset][0]} зафиксирована на {world.fmt_price(asset, price)}."


def clear_price(iso: str, asset: str) -> bool:
    prices = world._load("resource_prices", {}) or {}
    if asset not in prices.get(iso, {}):
        return False
    prices[iso].pop(asset, None)
    if not prices[iso]:
        prices.pop(iso, None)
    db.set_setting("resource_prices", json.dumps(prices, ensure_ascii=False))
    return True


def apply_market(m: dict) -> bool:
    """Подтянуть мировые цены к фикс. ценам гегемонов. Вызывать в тике мира."""
    prices = world._load("resource_prices", {}) or {}
    if not prices:
        return False
    changed = False
    for asset in WORLD_VALUE:
        controls = [(shares_of(iso).get(asset, 0.0), float(p))
                    for iso, c in prices.items() for p in [c.get(asset)] if p is not None]
        controls = [(s, p) for s, p in controls if s >= HEGEMON_SHARE]
        if not controls:
            continue
        total = sum(s for s, _p in controls)
        target = sum(s * p for s, p in controls) / total
        base = world.ASSETS[asset][1]
        target = max(base * 0.5, min(base * 2.5, target))
        cur = float(m["v"].get(asset, base))
        influence = min(1.0, total * 2.0)
        step = (target - cur) * (0.03 + 0.12 * influence)
        if abs(step) > max(1e-6, cur * 1e-5):
            m["v"][asset] = round(max(base * 0.05, cur + step), 4)
            if m.get("h", {}).get(asset):
                m["h"][asset][-1] = m["v"][asset]
            changed = True
    return changed


def gdp_bonus(iso: str, state: dict = None, gdp_base: float = 0.0) -> float:
    """Дельта ВВП от ресурсов: отклонение цены от базовой + работающие месторождения."""
    st = state or load()
    market = (st.get("market") or {}).get("v") or world.market()["v"]
    prices = (st.get("prices") or {}).get(iso, {})
    bonus = 0.0
    for asset, share in shares_of(iso).items():
        base = world.ASSETS[asset][1]
        cur = float(market.get(asset, base))
        fixed = float(prices.get(asset, cur))
        eff = min(1.0, share / HEGEMON_SHARE)
        price = cur + (fixed - cur) * eff
        bonus += WORLD_VALUE.get(asset, 0) * share * (price / base - 1) * VALUE_ADDED
    for p in (st.get("projects") or {}).get(iso, []):
        if _ready(p, st.get("month", _month_index())):
            base = world.ASSETS[p["asset"]][1]
            cur = float(market.get(p["asset"], base))
            bonus += float(p.get("value", 0)) * (cur / base)
    if gdp_base > 0:
        bonus = max(-gdp_base * 0.3, min(gdp_base * 0.6, bonus))
    return bonus


def discover_from_text(iso: str, text: str, severity: int = 3):
    """Если в новости есть ресурс — создать строящееся месторождение. Вызывать через db.arun."""
    found = next((asset for asset, rx in _WORDS.items() if rx.search(text or "")), None)
    if not found:
        return None
    p = add_project(iso, found, severity)
    return {**p, "asset": found} if p else None


def project_line(project: dict, month: int = None) -> str:
    month = _month_index() if month is None else month
    asset = project.get("asset")
    name = world.ASSETS.get(asset, (asset,))[0] if asset else "ресурс"
    value = float(project.get("value", 0))
    if _ready(project, month):
        return f"✅ {name}: работает · +${value:,.0f}/год в ВВП".replace(",", " ")
    left = max(1, int(project.get("ready", month)) - month)
    return f"🏗 {name}: строится · готов через {left} РП-мес. · будущий вклад +${value:,.0f}/год".replace(",", " ")


def panel_text(iso: str) -> str:
    from worldbank import ISO_RU
    st = load()
    name = ISO_RU.get(iso, iso)
    shares = shares_of(iso)
    prices = st["prices"].get(iso, {})
    lines = [f"⛏ <b>РЕСУРСЫ · {esc(name)}</b>", "━━━━━━━━━━━━━━━━"]
    if not shares:
        lines.append("В модели у страны нет крупных ресурсов. Новые месторождения могут появиться из событий «Открытие».")
        return "\n".join(lines)
    for asset, share in sorted(shares.items(), key=lambda kv: -kv[1]):
        base = world.ASSETS[asset][1]
        cur = float(st["market"]["v"].get(asset, base))
        ctrl = prices.get(asset)
        mark = "👑" if share >= HEGEMON_SHARE else "•"
        line = (f"{mark} <b>{world.ASSETS[asset][0]}</b> · доля <b>{share * 100:.1f}%</b> мира · "
                f"рынок {world.fmt_price(asset, cur)}")
        if ctrl:
            line += f" · фикс. <b>{world.fmt_price(asset, float(ctrl))}</b>"
        lines.append(line)
    projects = projects_for(iso, st)
    if projects:
        lines += ["", "<b>Месторождения и стройки:</b>"]
        lines += [project_line(p, st["month"]) for p in projects[-8:]]
    lines += ["", "<i>Фикс. цена: /resource price золото 1500 · снять: /resource free золото</i>",
              "<i>Если твоя доля ≥10%, мировая цена будет постепенно идти к твоей.</i>"]
    return "\n".join(lines)




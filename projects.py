"""
PROJECTS.PY — оценка больших проектов страны (космос, ядерная программа, авиация и т.п.).

Бот определяет тип проекта по словам, смотрит опыт страны (известные программы + факты),
ВВП, напряжённость и войны, затем выдаёт ориентировочную цену и срок. Если у страны уже
есть такая программа (например, космос у России), проект дешевле и быстрее.
"""
import logging
import math
import re

import database as db
import economy
import geo
import world
from rptime import get_rp_datetime
from textutils import esc, shorten
from worldbank import ISO_RU

log = logging.getLogger(__name__)

# домен: (название, базовые $, базовые годы, ключевые слова, эталонный опыт стран 0..5)
DOMAINS = {
    "space": ("Космическая программа", 38_000_000_000, 8,
              r"косм|спутник|орбитал|ракет[аы]?[- ]?носител|космодром|лун[аы]|марс|space",
              {"RUS": 5, "USA": 5, "CHN": 4, "FRA": 3, "JPN": 3, "IND": 3, "UKR": 2,
               "DEU": 2, "GBR": 2, "ISR": 2, "KOR": 2, "PRK": 1, "IRN": 1}),
    "nuclear": ("Ядерная программа", 22_000_000_000, 7,
                r"ядерн|атомн|обогащ|реактор|уран|плутон|nuclear|манхэттен|манхетен|manhattan",
                {"USA": 5, "RUS": 5, "CHN": 4, "FRA": 4, "GBR": 4, "IND": 3, "PAK": 3,
                 "ISR": 3, "PRK": 3, "IRN": 2}),
    "missile": ("Ракетная программа", 12_000_000_000, 5,
                r"ракет|баллистич|гиперзвук|крылат[аы]|рельсотрон|электромагнитн|missile",
                {"RUS": 5, "USA": 5, "CHN": 5, "FRA": 3, "GBR": 3, "IND": 3, "PRK": 3,
                 "IRN": 3, "ISR": 3, "PAK": 2, "KOR": 2}),
    "aviation": ("Авиационная программа", 9_000_000_000, 5,
                 r"авиалайнер|самолет|самолёт|истребител|авиац|вертолет|вертолёт|aviation",
                 {"USA": 5, "RUS": 4, "FRA": 4, "CHN": 4, "GBR": 3, "DEU": 3, "JPN": 3,
                  "BRA": 2, "CAN": 2, "ITA": 2}),
    "armor": ("Сухопутная техника", 14_000_000_000, 5,
              r"сухопутн|танк|брон|бмп|бтр|артиллер|armor",
              {"RUS": 5, "USA": 4, "CHN": 4, "DEU": 4, "FRA": 3, "GBR": 3, "KOR": 3,
               "IND": 3, "ISR": 2}),
    "shipbuilding": ("Судостроительная программа", 8_000_000_000, 4,
                     r"авианосец|подводн|корабл|судостро|флот|крейсер|фрегат|эсминец|подлодк|ship",
                     {"CHN": 5, "KOR": 5, "JPN": 4, "USA": 4, "RUS": 3, "FRA": 3,
                      "GBR": 3, "IND": 2, "ITA": 2}),
    "cyber": ("Кибер/ИТ-программа", 2_500_000_000, 3,
              r"кибер|искусственн\w+ интеллект|\bии\b|суперкомпьютер|программн|квантов|cyber",
              {"USA": 5, "CHN": 4, "RUS": 4, "ISR": 3, "GBR": 3, "KOR": 3, "IND": 3,
               "DEU": 2, "JPN": 2}),
    "robotics": ("Робототехника", 5_000_000_000, 4,
                 r"экзоскелет|робот|беспилотн|дрон|робототех|robotics",
                 {"USA": 5, "CHN": 4, "JPN": 4, "KOR": 4, "DEU": 3, "RUS": 3, "ISR": 3}),
    "medicine": ("Медицинская программа", 2_000_000_000, 4,
                 r"вакцин|лекарств|медицин|фарма|госпитал|medicine",
                 {"USA": 5, "CHE": 4, "DEU": 4, "GBR": 4, "CHN": 3, "FRA": 3, "JPN": 3,
                  "RUS": 2, "IND": 2}),
    "energy": ("Энергетическая программа", 7_000_000_000, 4,
               r"электростанц|аэс|гэс|тэс|энергет|нефтеперераб|газопровод|energy",
               {"CHN": 5, "USA": 4, "RUS": 4, "FRA": 4, "DEU": 3, "JPN": 3, "IND": 3}),
    "industry": ("Промышленная программа", 4_000_000_000, 3,
                 r"завод|промышленн|машиностро|металлург|комбинат|производств",
                 {"CHN": 5, "USA": 4, "DEU": 4, "JPN": 4, "KOR": 3, "RUS": 3, "IND": 3}),
    "infrastructure": ("Инфраструктурный проект", 3_500_000_000, 3,
                       r"железн|дорог|мост|порт|тоннел|метро|инфраструктур|высокоскоростн|магистрал|железнодорожн",
                       {"CHN": 5, "USA": 3, "JPN": 4, "DEU": 3, "FRA": 3, "RUS": 2, "IND": 2}),
}
# Минимальный год РП для технологий проекта (раньше — физически/технологически недоступно).
DOMAIN_MIN_YEARS = {
    "space": 1945, "nuclear": 1942, "missile": 1944, "aviation": 1903,
    "armor": 1916, "shipbuilding": 1850, "cyber": 1970, "robotics": 1960,
    "medicine": 1900, "energy": 1900, "industry": 1900, "infrastructure": 1900,
}
PROJECT_RE = re.compile("|".join(v[3] for v in DOMAINS.values()), re.I)
INTENT_RE = re.compile(r"проект|программ|строительств|строит|постро|построй|сооруж|разработ|созда|запуск|производств|верф|возвед|введет|введёт|испытан|модерниз|реализ", re.I)
# «Украина начинает кампанию мобилизации» — это не проект. Такие формулировки
# не должны запускать оценку стоимости и срока.
ACTION_RE = re.compile(
    r"мобилизац|призыв|конскрипц|военн\w* (?:кампани|операц|положени)|"
    r"кампани\w* (?:мобилизац|призыв)|наступлен|учени|парад|протест|забастов", re.I)
MOBILIZATION_RE = re.compile(r"мобилизац|призыв|конскрипц|кампани\w* (?:мобилизац|призыв)", re.I)
STRONG_PROJECT_RE = re.compile(
    r"проект|строительств|строит|постро|построй|сооруж|разработ|созда|запуск|"
    r"производств|верф|возвед|модерниз|реализ", re.I)


# Коэффициент цен эпохи: 1.0 — современный (2020+), ниже — дешевле в старые годы РП.
# Танк/корабль/спутник 1930-х не должен стоить как современный аналог 2026 года.
ERA_PRICE_POINTS = (
    (1900, 0.005), (1917, 0.007), (1930, 0.010), (1940, 0.015), (1945, 0.020),
    (1960, 0.035), (1970, 0.055), (1980, 0.100), (1990, 0.180), (2000, 0.350),
    (2010, 0.600), (2020, 1.000), (2100, 1.000),
)


def era_factor(year=None) -> float:
    """Множитель цен для года РП (1930 ≈ 0.010, 2020+ = 1.0)."""
    try:
        y = int(year) if year is not None else int(get_rp_datetime().get("year") or 0)
    except Exception:
        y = 0
    if not y:
        y = 2026
    if y <= ERA_PRICE_POINTS[0][0]:
        return ERA_PRICE_POINTS[0][1]
    if y >= ERA_PRICE_POINTS[-1][0]:
        return ERA_PRICE_POINTS[-1][1]
    for (y0, f0), (y1, f1) in zip(ERA_PRICE_POINTS, ERA_PRICE_POINTS[1:]):
        if y0 <= y <= y1:
            t = (y - y0) / max(1, y1 - y0)
            return math.exp(math.log(f0) + (math.log(f1) - math.log(f0)) * t)
    return 1.0


def round_cost(value: float) -> int:
    """Округлить цену с шагом, подходящим для масштаба (мелкие цены старых эпох не теряются)."""
    try:
        v = max(0.0, float(value or 0))
    except (TypeError, ValueError):
        v = 0.0
    step = 100_000 if v >= 1_000_000 else 10_000 if v >= 100_000 else 1_000 if v >= 10_000 else 100
    return max(step, int(round(v / step) * step))


def detect(text: str):
    text = text or ""
    if MOBILIZATION_RE.search(text) and not STRONG_PROJECT_RE.search(text):
        return None
    if ACTION_RE.search(text) and not INTENT_RE.search(text):
        return None
    # «атомная подводная лодка» — это судостроение, а не ядерная программа;
    # «сухопутный крейсер» — сухопутная техника, а не флот.
    if re.search(r"сухопутн", text, re.I):
        return "armor"
    if re.search(r"подводн|авианосец|корабл|судостро|флот|крейсер|фрегат|эсминец|подлодк", text, re.I):
        return "shipbuilding"
    for key, (_label, _cost, _years, rx, _known) in DOMAINS.items():
        if re.search(rx, text, re.I):
            return key
    return None


def _base_exp(iso: str, domain: str) -> int:
    return int(DOMAINS[domain][4].get(iso, 0))


def _stored_exp(iso: str, domain: str) -> int:
    projects = world._load("country_projects", {})
    rows = projects.get(iso, []) if isinstance(projects, dict) else []
    return sum(1 for p in rows if p.get("domain") == domain and p.get("status") in ("done", "active"))


def _facts_exp(iso: str, domain: str) -> int:
    """Сколько фактов страны уже упоминают отрасль. Вызывать через db.arun."""
    name = ISO_RU.get(iso, iso).lower()
    try:
        rows = db.execute("SELECT text, tag FROM facts WHERE lower(tag) = ? OR lower(tag) LIKE ? LIMIT 200",
                          (name, f"%{name}%"))
    except Exception:
        return 0
    rx = re.compile(DOMAINS[domain][3], re.I)
    n = sum(1 for r in rows if rx.search((r.get("text") or "") + " " + (r.get("tag") or "")))
    return min(2, n // 4)


def _gdp(iso: str) -> float:
    try:
        from ranking import profile_values
        v = (profile_values().get(iso) or {}).get("gdp")
        if v:
            return float(v)
    except Exception:
        pass
    try:
        c = economy.cached_country(iso)
        if c and c.get("gdp"):
            return float(c["gdp"])
    except Exception:
        pass
    return 0.0


async def _gdp_live(iso: str) -> float:
    gdp = _gdp(iso)
    if gdp:
        return gdp
    try:
        from worldbank import fetch_value
        got = await fetch_value(iso, "NY.GDP.MKTP.CD", economy.anchor_year())
        if got and got[0]:
            return float(got[0])
    except Exception:
        pass
    return 0.0


def gdp_factor(gdp: float) -> float:
    """Множитель цены проекта от ВВП: бедной стране проект обходится дороже,
    богатой — дешевле (закупки, кадры, промышленная база)."""
    try:
        g = float(gdp or 0)
    except (TypeError, ValueError):
        g = 0.0
    if g <= 0:
        return 1.35
    return min(3.0, max(0.55, (100e9 / max(g, 1e9)) ** 0.28))


def risk_factors(iso: str) -> tuple:
    """(напряжённость, идёт_ли_война, надбавка_к_цене)."""
    try:
        tension = float(world.tension().get(iso, 0.0))
    except Exception:
        tension = 0.0
    try:
        war = bool(world.at_war(iso))
    except Exception:
        war = False
    risk = min(0.40, tension / 250.0 + (0.25 if war else 0.0))
    return tension, war, risk


async def country_price(iso: str, base_cost: float, domain: str = None, gdp: float = None,
                        extra_exp: int = 0, era: bool = True) -> dict:
    """Динамическая цена проекта для конкретной страны.

    Учитывает: опыт в отрасли (известные школы, уже построенные проекты, факты),
    ВВП, напряжённость и войну, а также эпоху РП (в 1930-е цены в разы ниже, чем в 2020-е).
    Возвращает словарь с ценой и множителями.
    """
    base_exp = _base_exp(iso, domain) if domain else 0
    stored = _stored_exp(iso, domain) if domain else 0
    facts = 0
    if domain:
        try:
            facts = int(await db.arun(_facts_exp, iso, domain) or 0)
        except Exception:
            facts = 0
    exp = max(0, min(5, base_exp + stored + facts + int(extra_exp or 0)))
    if gdp is None:
        gdp = await _gdp_live(iso)
    try:
        gdp_val = float(gdp or 0)
    except (TypeError, ValueError):
        gdp_val = 0.0
    gfactor = gdp_factor(gdp_val)
    tension, war, risk = risk_factors(iso)
    ef = era_factor() if era else 1.0
    cost = float(base_cost) * ef * (1.0 - 0.10 * exp) * gfactor * (1.0 + risk)
    cost = round_cost(cost)
    return {"cost": cost, "base_cost": float(base_cost), "exp": exp, "known": base_exp,
            "stored": stored, "facts": facts, "gdp": gdp_val, "gdp_factor": gfactor,
            "tension": tension, "war": war, "risk": risk, "era_factor": ef}


async def analyze(iso: str, text: str):
    domain = detect(text)
    if not domain:
        if MOBILIZATION_RE.search(text or "") and not STRONG_PROJECT_RE.search(text or ""):
            return None, ("Это похоже на военно-политическое действие или мобилизацию, "
                          "а не на проект. Такие новости учитываются в обществе и экономике.")
        if ACTION_RE.search(text or "") and not INTENT_RE.search(text or ""):
            return None, ("Это похоже на военно-политическое действие, а не на проект. "
                          "Такие новости учитываются в обществе и экономике.")
        return None, "Не понял тип проекта. Напиши, например: «космическая программа», «ядерная программа», «авиалайнер», «завод»."
    label, base_cost, base_years, _rx, _known = DOMAINS[domain]
    min_year = DOMAIN_MIN_YEARS.get(domain)
    if min_year:
        try:
            year = int(get_rp_datetime().get("year") or 0)
        except Exception:
            year = 0
        if year and year < min_year:
            return None, (f"В {year} году технологий для проекта «{label}» ещё нет — "
                          f"он станет доступен с {min_year} года РП.")
    if domain == "shipbuilding" and not geo.is_coastal(iso):
        return None, "У страны нет выхода к морю — подводные лодки и авианосцы ей недоступны."
    gdp = await _gdp_live(iso)
    price = await country_price(iso, base_cost, domain, gdp=gdp)
    exp, gfactor, risk = price["exp"], price["gdp_factor"], price["risk"]
    cost = price["cost"]
    years = base_years * (1 - 0.10 * exp) * (gfactor ** 0.5) * (1 + risk * 0.5)
    title = shorten(re.sub(r"\s+", " ", text).strip(), 90)
    return {
        "domain": domain, "label": label, "title": title, "cost": cost,
        "years": years, "months": max(1, round(years * 12)), "exp": exp,
        "gdp": price["gdp"], "tension": price["tension"], "war": price["war"], "known": price["known"],
        "stored": price["stored"], "facts": price["facts"], "gdp_factor": gfactor, "risk": risk,
        "era_factor": price.get("era_factor", 1.0),
    }, None


def format_estimate(iso: str, est: dict) -> str:
    exp = est["exp"]
    level = "нет своей школы" if exp <= 1 else "есть задел" if exp <= 3 else "сильная школа"
    known_note = ""
    if est["known"] >= 4:
        known_note = " · уже есть действующая программа"
    elif est["known"] == 3:
        known_note = " · есть опыт в отрасли"
    cost_line = f"💰 <b>Ориентировочная стоимость:</b> ${est['cost']:,.0f}".replace(",", " ")
    gdp_line = f"📊 <b>ВВП:</b> ${est['gdp']:,.0f}".replace(",", " ") if est["gdp"] else "📊 ВВП: нет данных"
    era = float(est.get("era_factor") or 1.0)
    era_line = (f"🏛 <i>Коэффициент цен эпохи: ×{era:.3f}"
                + (f" ({get_rp_datetime().get('year')} год РП)" if get_rp_datetime().get("year") else "")
                + "</i>\n") if abs(era - 1.0) > 0.01 else ""
    return (
        f"🏗 <b>ПРОЕКТ · {esc(ISO_RU.get(iso, iso))}</b>\n"
        f"<b>{esc(est['label'])}</b>\n"
        f"<i>{esc(est['title'])}</i>\n\n"
        f"{cost_line}\n"
        f"{era_line}"
        f"⏳ <b>Срок:</b> ~{est['years']:.1f} лет РП (~{est['years']:.0f} реальных дней)\n"
        f"🧠 <b>Опыт:</b> {exp}/5 — {level}{known_note}\n"
        f"{gdp_line}\n"
        f"🌡 Напряжённость: {est['tension']:.0f}/100" + (" · ⚔️ идёт война" if est["war"] else "") + "\n"
        "📌 Это ориентир: точную цену и срок может уточнить ГМ по деталям проекта."
    )


async def auto_reply(message, tags, text: str):
    """Если в факте/новости объявлен проект — сразу дать ориентир по стране из тегов."""
    text = text or ""
    if MOBILIZATION_RE.search(text) and not STRONG_PROJECT_RE.search(text):
        return
    if ACTION_RE.search(text) and not INTENT_RE.search(text):
        return
    if not PROJECT_RE.search(text) or not INTENT_RE.search(text):
        return
    from tg import safe_reply
    from worldbank import find_countries
    iso = next((i for tag in tags for i in find_countries(tag)), None)
    if not iso:
        return
    est, err = await analyze(iso, text)
    if not est:
        if err and "технологий для проекта" in err:
            await safe_reply(message, "🚫 " + esc(err))
        return
    await safe_reply(message, "🔎 <b>Разбор проекта</b>\n\n" + format_estimate(iso, est))



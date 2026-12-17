"""
NUCLEAR.PY — проект «Манхэттен», ядерный арсенал, полигоны и запуск.

Всё хранится в настройке nuclear (JSON), без новых таблиц. Игрок запускает
проект из /mycountry → «Экспериментальные проекты», выбирает полигон, ждёт
завершения, затем получает вкладку «Ядерная сила» с арсеналом и разделами:
оборона, наступление, мирный атом, испытания. Заряды можно собирать вручную:
0,1–10 000 Мт, цена/срок растут с мощностью, дальность зависит от носителя.
Удар по городу или АЭС сохраняется в nuclear_strikes; warmap рисует эпицентр,
область и шлейф осадков. У АЭС есть охлаждение: без воды мощный реактор может
расплавиться, как в Чернобыле.
"""
import json
import logging
import math
import random
import secrets
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import economy
import geo
import projects
import statebudget
import world
from rptime import get_rp_datetime
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)

KEY = "nuclear"
PROJECT_COST = 350_000_000.0
PROJECT_HOURS = 8.0
CODE_TTL = 15 * 60
THREAT_TTL = 24 * 3600
NUCLEAR_MIN_YEAR = 1942          # раньше цепной реакции и практической ядерной программы ещё нет
URANIUM_IMPORT_COST = 60_000_000.0   # закупка уранового сырья, если своей добычи нет

# известные ядерные державы: у них вкладка есть сразу, проект заново не начинается
KNOWN = {"USA", "RUS", "GBR", "FRA", "CHN", "IND", "PAK", "PRK", "ISR"}

SITES = {
    "steppe": ("🏜 Степь/пустыня", 1.0, "относительно безопасно"),
    "arctic": ("🧊 Арктика", 1.15, "дорого, но скрытно"),
    "ocean": ("🌊 Тихий океан", 1.25, "сложная логистика"),
    "capital": ("🏙 Прямо в столице", 0.55, "дёшево, но убытки и санкции (например, Москва)"),
}

ITEMS = {
    "b20": ("💣 Бомба 20 Мт", 80_000_000, "bomb", "20", "20 Мт"),
    "b100": ("💣 Бомба 100 Мт", 210_000_000, "bomb", "100", "100 Мт"),
    "mtac": ("🚀 Тактическая ракета", 120_000_000, "missile", "tactical", "тактическая"),
    "micbm": ("🚀 МБР", 420_000_000, "missile", "icbm", "межконтинентальная"),
    "abm": ("🛡 Противоракетный щит", 260_000_000, "defense", "abm", "ПРО"),
    "atom": ("🏭 Мирный атом", 300_000_000, "atom", "reactor", "реактор"),
}
ITEM_HOURS = {"b20": 2.0, "b100": 4.0, "mtac": 3.0, "micbm": 6.0, "abm": 5.0, "atom": 8.0}

# --- произвольные ядерные боезаряды ---
MAX_YIELD = 10_000
YIELD_PRESETS = (1, 5, 20, 50, 100, 250, 500, 1000)
DELIVERIES = {
    "bomb": ("✈️ Авиабомба", 1.00, 2_500, "сброс с самолёта"),
    "tactical": ("🚀 Тактическая ракета", 1.15, 600, "ближний театр"),
    "mrb": ("🚀 БРСД", 1.55, 5_500, "средняя дальность"),
    "icbm": ("🚀 МБР", 2.35, 12_000, "межконтинентальная"),
}

# АЭС: (название, эмодзи, стоимость, часы, МВт)
REACTORS = {
    "small": ("Малая АЭС 300 МВт", "🏭", 250_000_000, 8.0, 300),
    "medium": ("Средняя АЭС 1000 МВт", "⚛️", 650_000_000, 14.0, 1000),
    "large": ("Крупная АЭС 2000 МВт", "🔥", 1_200_000_000, 22.0, 2000),
}

# Регионы/страны с дефицитом воды: мощной АЭС там нечем охлаждаться.
DRY = {"EGY", "DZA", "LBY", "SAU", "ARE", "QAT", "KWT", "OMN", "JOR", "IRQ",
       "IRN", "KAZ", "UZB", "TKM", "MNG", "AFG", "PAK", "NER", "MLI", "TCD", "SDN", "LSO"}

# Известные АЭС для точечного удара (можно расширять).
PLANTS = {
    "UKR": [("Запорожская АЭС", 34.65, 47.51), ("Ровенская АЭС", 26.15, 51.30),
            ("Хмельницкая АЭС", 26.65, 50.60), ("Южно-Украинская АЭС", 31.00, 47.80),
            ("Чернобыльская АЭС", 30.10, 51.39)],
    "RUS": [("Курская АЭС", 35.60, 51.70), ("Смоленская АЭС", 33.20, 54.00),
            ("Ленинградская АЭС", 29.00, 59.00), ("Калининская АЭС", 35.00, 57.90),
            ("Балаковская АЭС", 47.00, 52.10), ("Ростовская АЭС", 42.10, 47.30),
            ("Нововоронежская АЭС", 39.20, 51.30), ("Белоярская АЭС", 61.40, 56.80)],
    "USA": [("Пало-Верде", -112.86, 33.39), ("Браунс-Ферри", -87.12, 34.70),
            ("Окони", -82.90, 34.79), ("Дэвис-Бесс", -83.09, 41.60)],
    "FRA": [("Гравлин", 2.13, 51.01), ("Каттеном", 6.22, 49.42), ("Бюже", 5.27, 45.80)],
    "GBR": [("Хинкли-Пойнт", -3.13, 51.21), ("Сайзвелл", 1.62, 52.21), ("Торнесс", -2.40, 55.97)],
    "DEU": [("Изар", 12.29, 48.61), ("Неккарвестхайм", 9.14, 49.04)],
    "CHN": [("Дая-Бей", 114.56, 22.60), ("Фуцин", 119.45, 25.45), ("Тяньвань", 119.46, 34.69)],
    "JPN": [("Фукусима", 141.03, 37.42), ("Касивадзаки", 138.60, 37.43), ("Сендай", 130.19, 31.83)],
    "IND": [("Куданкулам", 77.71, 8.17), ("Тарапур", 72.70, 19.85), ("Раджастан", 75.60, 24.87)],
}



def _add_item(st: dict, item: str):
    spec = ITEMS.get(item)
    if not spec:
        return
    _label, _cost, kind, key, _sub = spec
    if kind in ("bomb", "missile"):
        st.setdefault("arsenal", {}).setdefault(kind + "s", {})[key] = \
            int(st["arsenal"].get(kind + "s", {}).get(key) or 0) + 1
    elif kind == "defense":
        st.setdefault("arsenal", {})["defense"] = int(st.get("arsenal", {}).get("defense") or 0) + 1
    else:
        st.setdefault("arsenal", {})["atom"] = int(st.get("arsenal", {}).get("atom") or 0) + 1



def _name(iso):
    return ISO_RU.get(iso, iso or "—")


def _load() -> dict:
    raw = world._load(KEY, {})
    return raw if isinstance(raw, dict) else {}


def _blank() -> dict:
    return {"project": {}, "arsenal": {"bombs": {}, "missiles": {}, "defense": 0, "atom": 0},
            "warheads": [], "reactors": [], "site": "", "tested": False, "capital_test": False,
            "threat_until": 0, "opinion": {}, "pending": {}, "launches": [], "production": [], "confirm": {}}


def get(iso: str) -> dict:
    st = _load().get(iso) or _blank()
    st.setdefault("arsenal", {})
    st["arsenal"].setdefault("bombs", {})
    st["arsenal"].setdefault("missiles", {})
    st["arsenal"].setdefault("defense", 0)
    st["arsenal"].setdefault("atom", 0)
    st.setdefault("production", [])
    st.setdefault("confirm", {})
    st.setdefault("warheads", [])
    st.setdefault("reactors", [])
    return st


def set_confirm(iso: str, uid: int, target: str, stage: int, kind: str = "city", plant: dict = None):
    st = get(iso)
    st["confirm"] = {"uid": int(uid), "target": target, "stage": int(stage), "at": time.time(),
                     "kind": kind or "city", "plant": plant or None}
    _write(iso, st)


def get_confirm(iso: str, uid: int, target: str) -> dict:
    c = get(iso).get("confirm") or {}
    if int(c.get("uid") or 0) == int(uid) and c.get("target") == target:
        return c
    return {}


def confirm_ok(iso: str, uid: int, target: str, stage: int) -> bool:
    c = get(iso).get("confirm") or {}
    return (int(c.get("uid") or 0) == int(uid) and c.get("target") == target
            and int(c.get("stage") or 0) == int(stage))


def _write(iso: str, st: dict):
    data = _load()
    data[iso] = st
    db.set_setting(KEY, json.dumps(data, ensure_ascii=False))


def _seed(iso: str, st: dict) -> bool:
    """У известных ядерных держав вкладка есть с самого начала (но не раньше 1945 РП)."""
    if iso not in KNOWN or st.get("project"):
        return False
    try:
        year = int(get_rp_datetime().get("year") or 2026)
    except Exception:
        year = 2026
    if year < 1945:
        return False
    st["project"] = {"status": "done", "site": "историческая программа", "tested": True,
                     "finish": 0, "seeded": True}
    st["site"] = "историческая программа"
    st["tested"] = True
    st["arsenal"]["bombs"]["20"] = max(1, int(st["arsenal"]["bombs"].get("20") or 0))
    return True


def refresh(iso: str) -> dict:
    """Обновить проект; после срока он завершён. Вызывать через db.arun."""
    data = _load()
    st = data.get(iso) or _blank()
    st.setdefault("arsenal", {}).setdefault("bombs", {})
    st.setdefault("arsenal", {}).setdefault("missiles", {})
    st.setdefault("arsenal", {}).setdefault("defense", 0)
    st.setdefault("arsenal", {}).setdefault("atom", 0)
    st.setdefault("warheads", [])
    st.setdefault("reactors", [])
    st.setdefault("production", [])
    changed = _seed(iso, st)
    p = st.get("project") or {}
    if p and p.get("status") == "active" and float(p.get("finish") or 0) <= time.time():
        p["status"] = "done"
        p["done_at"] = time.time()
        st["arsenal"]["bombs"]["20"] = max(1, int(st["arsenal"]["bombs"].get("20") or 0))
        changed = True
    due = []
    for prod in st.get("production") or []:
        if float(prod.get("finish") or 0) <= time.time():
            due.append(prod)
    for prod in due:
        rec = _finish_production(st, prod)
        st["production"].remove(prod)
        if prod.get("item") == "abm":
            try:
                cs = world.cstate(iso)
                cs["sec"] = min(world.CAPS["sec"][1], cs["sec"] + 5)
                world.save_cstate(iso, cs)
            except Exception:
                log.exception("Не удалось усилить ПРО")
        elif prod.get("item") == "atom":
            try:
                db.bump_state(iso, 2, 0, 0)
            except Exception:
                log.exception("Не удалось применить эффект мирного атома")
        elif prod.get("kind") == "reactor" and rec:
            try:
                db.bump_state(iso, 2, 0, 0)
                _check_reactor(iso, st, rec)
            except Exception:
                log.exception("Не удалось проверить охлаждение реактора")
        changed = True
    if changed:
        data[iso] = st
        db.set_setting(KEY, json.dumps(data, ensure_ascii=False))
    return st


async def ready(iso: str) -> bool:
    st = await db.arun(refresh, iso)
    return bool((st.get("project") or {}).get("status") == "done")


def _add_warhead(st: dict, mt: float, delivery: str, count: int = 1):
    st.setdefault("warheads", []).append({"mt": round(float(mt), 1), "delivery": delivery,
                                          "label": DELIVERIES.get(delivery, DELIVERIES["bomb"])[0],
                                          "range": DELIVERIES.get(delivery, DELIVERIES["bomb"])[2],
                                          "count": max(1, int(count or 1))})


def _add_reactor(st: dict, key: str, cooling: str):
    spec = REACTORS.get(key)
    if not spec:
        return
    name, emoji, _cost, _hours, power = spec
    st.setdefault("reactors", []).append({"key": key, "name": name, "emoji": emoji,
                                          "power": power, "cooling": cooling,
                                          "status": "working"})


def _finish_production(st: dict, prod: dict):
    kind = prod.get("kind")
    if kind == "warhead":
        _add_warhead(st, prod.get("mt") or 1, prod.get("delivery") or "bomb")
    elif kind == "reactor":
        before = len(st.get("reactors") or [])
        _add_reactor(st, prod.get("reactor") or "small", prod.get("cooling") or "river")
        reactors = st.get("reactors") or []
        if len(reactors) > before:
            return reactors[-1]
    else:
        _add_item(st, prod.get("item"))
    return None


def _bombs(st: dict) -> int:
    return _warhead_count(st)


def _missiles(st: dict) -> int:
    return sum(max(0, int(n or 0)) for n in (st.get("arsenal") or {}).get("missiles", {}).values())


def can_launch(iso: str) -> tuple:
    st = get(iso)
    p = st.get("project") or {}
    if p.get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    if not st.get("tested"):
        return False, "Сначала проведи испытание на полигоне."
    if _bombs(st) <= 0:
        return False, "У страны нет ядерных боезарядов."
    return True, ""


def project_text(iso: str, st: dict = None) -> str:
    st = st or get(iso)
    p = st.get("project") or {}
    if not p:
        return "Проект «Манхэттен» не начат."
    if p.get("status") == "active":
        left = max(0, int((float(p.get("finish") or 0) - time.time()) / 3600 * 60))
        return f"🧪 Проект идёт · осталось ~{max(1, left)} мин (по реальному времени)"
    return f"✅ Проект завершён · полигон: {SITES.get(st.get('site'), (st.get('site') or '—'))[0]}"


def targets(iso: str) -> list:
    """Соседи/горячие страны для кнопок выбора цели."""
    out = []
    for x in sorted(geo.NB.get(iso, set())):
        if x != iso and x in ISO_RU:
            out.append(x)
    for x in sorted(world.tension(), key=lambda k: -world.tension().get(k, 0)):
        if x != iso and x in ISO_RU and x not in out:
            out.append(x)
    return out[:8]


def tech_status():
    """(можно_ли_начинать, год_РП, причина_отказа)."""
    try:
        year = int(get_rp_datetime().get("year") or 2026)
    except Exception:
        year = 2026
    if year < NUCLEAR_MIN_YEAR:
        return False, year, (
            f"В {year} году ядерной программы ещё не может быть: цепная реакция и технологии "
            f"для неё появятся только к {NUCLEAR_MIN_YEAR} году РП."
        )
    return True, year, ""


def uranium_supply(iso: str) -> dict:
    """Есть ли у страны уран: своя добыча или закупка на мировом рынке."""
    share = 0.0
    try:
        import resources
        share = float(resources.shares_of(iso).get("uranium", 0.0))
        for proj in resources.projects_for(iso):
            if str(proj.get("asset") or "") == "uranium":
                share = max(share, 0.01)                 # своё месторождение уже строят/есть
                break
    except Exception:
        share = 0.0
    if share > 0:
        return {"domestic": True, "share": share, "cost": 0.0,
                "source": f"своя добыча ({share * 100:.1f}% мира)"}
    return {"domestic": False, "share": 0.0, "cost": URANIUM_IMPORT_COST,
            "source": "закупка на мировом рынке"}


async def project_price(iso: str, mult: float = 1.0) -> dict:
    """Динамическая цена «Манхэттена» для страны (ВВП, опыт, риск) + уран."""
    # «Манхэттен» — стратегическая программа 1940-х; её базовая цена уже в историческом масштабе,
    # поэтому общий коэффициент цен эпохи к ней не применяем.
    price = await projects.country_price(iso, PROJECT_COST * float(mult), "nuclear", era=False)
    supply = uranium_supply(iso)
    price["project_cost"] = price["cost"]
    price["uranium"] = supply
    if supply["cost"]:
        price["cost"] = int(round((price["cost"] + supply["cost"]) / 100_000.0) * 100_000)
    return price


async def start(iso: str, site: str):
    """Начать Манхэттен. Возвращает (ok, текст)."""
    ready, _year, why = tech_status()
    if not ready:
        return False, why
    st = await db.arun(refresh, iso)
    if st.get("project"):
        return False, "У страны уже есть ядерная программа — повторно проект не начинается."
    try:
        import experiments
        if iso in experiments.MICRO:
            return False, "Слишком малая страна для собственной ядерной программы."
    except Exception:
        pass
    if site not in SITES:
        return False, "Выбери полигон для будущих испытаний."
    labels = SITES[site]
    price = await project_price(iso, labels[1])
    cost = price["cost"]
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "В бюджете страны недостаточно средств.") + \
            f"\nНужно <b>{statebudget.usd(cost)}</b>."
    if site == "capital":
        try:
            await db.arun(db.bump_state, iso, -8, 0, 0)
        except Exception:
            pass
    st["project"] = {"status": "active", "started": time.time(),
                     "finish": time.time() + PROJECT_HOURS * 3600,
                     "site": site, "cost": cost, "hours": PROJECT_HOURS,
                     "uranium": price.get("uranium") or {}}
    st["site"] = site
    _write(iso, st)
    uran_note = ("\n☢️ Уран: " + esc((price.get("uranium") or {}).get("source") or "—") +
                 (f" (+{statebudget.usd(price['uranium']['cost'])} в стоимости)" if (price.get("uranium") or {}).get("cost") else ""))
    return True, (f"☢️ <b>Проект «Манхэттен» запущен</b>\n"
                  f"Полигон: <b>{esc(labels[0])}</b> · {esc(labels[2])}\n"
                  f"Стоимость: <b>{statebudget.usd(cost)}</b> · срок ~{PROJECT_HOURS:.0f} реальных часов."
                  + uran_note + "\n"
                  "После завершения откроется «Ядерная сила».")


async def build_item(iso: str, item: str):
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    spec = ITEMS.get(item)
    if not spec:
        return False, "Неизвестный образец."
    label, cost, kind, key, _sub = spec
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "Недостаточно средств в бюджете.") + f"\nНужно <b>{statebudget.usd(cost)}</b>."
    hours = ITEM_HOURS.get(item, 1.0)
    st.setdefault("production", []).append({"item": item, "finish": time.time() + hours * 3600,
                                             "started": time.time()})
    _write(iso, st)
    return True, (f"🏭 Заказ принят: <b>{esc(label)}</b>\n"
                  f"💰 Стоимость: {statebudget.usd(cost)} · ⏳ срок ~{hours:.0f} ч реального времени.\n"
                  "Готовый образец появится в арсенале автоматически.")


async def build_warhead(iso: str, mt: float, delivery: str):
    """Заказать заряд произвольной мощности и носитель."""
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    spec = _yield_spec(mt, delivery)
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, spec["cost"])
    if not ok:
        return False, (err or "Недостаточно средств в бюджете.") + \
            f"\nНужно <b>{statebudget.usd(spec['cost'])}</b>."
    st.setdefault("production", []).append({"kind": "warhead", "mt": spec["mt"],
                                             "delivery": spec["delivery"],
                                             "cost": spec["cost"], "hours": spec["hours"],
                                             "finish": time.time() + spec["hours"] * 3600,
                                             "started": time.time()})
    _write(iso, st)
    return True, (f"☢️ <b>Заказ боезаряда принят</b>\n"
                  f"Мощность: <b>{spec['mt']} Мт</b> · носитель: <b>{esc(spec['label'])}</b>\n"
                  f"Дальность: <b>{spec['range']} км</b> · стоимость: {statebudget.usd(spec['cost'])}\n"
                  f"⏳ Срок: ~{spec['hours']:.1f} ч реального времени.\n"
                  "Готовый заряд появится в арсенале автоматически.")


async def build_reactor(iso: str, key: str, cooling: str = None):
    """Построить АЭС с учётом доступного охлаждения."""
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    spec = REACTORS.get(key)
    if not spec:
        return False, "Неизвестный тип реактора."
    name, _emoji, cost, hours, power = spec
    cooling = cooling if cooling in ("sea", "river", "dry") else cooling_for(iso)
    if cooling == "sea" and geo.LANDLOCKED and iso in geo.LANDLOCKED:
        return False, "У страны нет выхода к морю — морское охлаждение недоступно. Выбери реку/озеро или строй без воды."
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "Недостаточно средств в бюджете.") + \
            f"\nНужно <b>{statebudget.usd(cost)}</b>."
    st.setdefault("production", []).append({"kind": "reactor", "reactor": key,
                                             "cooling": cooling, "cost": cost, "hours": hours,
                                             "finish": time.time() + hours * 3600,
                                             "started": time.time()})
    _write(iso, st)
    risk = _reactor_risk(power, cooling)
    warn = ""
    if cooling == "dry":
        warn = "\n⚠️ В регионе нет крупных водоёмов для охлаждения: риск аварии повышен."
    elif power >= 2000:
        warn = "\n⚠️ Крупный реактор требует мощного охлаждения; следи за состоянием."
    return True, (f"🏭 <b>Строительство АЭС</b>\n"
                  f"{name} · охлаждение: <b>{cooling_text(cooling)}</b>\n"
                  f"Стоимость: {statebudget.usd(cost)} · ⏳ ~{hours:.0f} ч реального времени.\n"
                  f"Оценка риска аварии при вводе: ~{risk * 100:.0f}%." + warn)


async def test(iso: str, site: str, bot=None):
    """Провести испытание ядерного заряда на выбранном полигоне."""
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Испытание возможно только после завершения проекта."
    if site not in SITES:
        return False, "Выбери полигон."
    st["site"] = site
    st["tested"] = True
    st["capital_test"] = bool(site == "capital")
    # испытание не тратит боезаряд, но событие становится известно миру
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0)
                                               - (15 if site == "capital" else 5))
    try:
        t = world.tension()
        world.bump(t, iso, 12 if site != "capital" else 28)
        if site == "capital":
            await db.arun(db.bump_state, iso, -12, 0, -8)
            for x in geo.NB.get(iso, set()):
                world.bump(t, x, 8)
        else:
            for x in geo.NB.get(iso, set()):
                world.bump(t, x, 3)
        await db.arun(world.save_tension, t)
        economy.invalidate()
    except Exception:
        log.exception("Не удалось применить последствия испытания")
    _write(iso, st)
    label = SITES[site][0]
    if site == "capital":
        return True, ("☢️ <b>Испытание в столице</b>\n"
                      "Взрыв повредил инфраструктуру, вызвал панику и жёсткую реакцию соседей. "
                      "Санкции и падение стабильности неизбежны.")
    return True, f"☢️ <b>Испытание проведено</b>\nПолигон: <b>{esc(label)}</b>. Мир узнал о программе."


async def threaten(iso: str, bot=None):
    st = await db.arun(refresh, iso)
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    st["threat_until"] = time.time() + THREAT_TTL
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0) - 15)
    try:
        t = world.tension()
        world.bump(t, iso, 20)
        for x in geo.NB.get(iso, set()):
            world.bump(t, x, 10)
        await db.arun(world.save_tension, t)
        economy.invalidate()
    except Exception:
        log.exception("Не удалось применить ядерную угрозу")
    _write(iso, st)
    return True, ("☢️ <b>Ядерная угроза</b>\n"
                  "Соседи получили сигнал. Шанс уступок в переговорах вырос, но они могут "
                  "пожаловаться в ООН и попросить защиты у НАТО.")


def threat_active(iso: str) -> bool:
    st = get(iso)
    return float(st.get("threat_until") or 0) > time.time()


async def _ask_nato(bot, target: str, actor: str) -> str:
    """Сосед/цель после угрозы просит зонтик НАТО, если ещё не под защитой."""
    if not bot or not target or target == actor:
        return ""
    try:
        import blocs
        nato = blocs.all_blocs().get("nato") or {}
        if target in nato.get("members", []):
            return f"\n🛡 <i>{esc(_name(target))} уже в НАТО — сработает коллективная защита.</i>"
        if blocs.blocs_of(target):
            return f"\n🛡 <i>У {esc(_name(target))} есть военный блок — он может попросить защиты.</i>"
        note = await blocs.apply(bot, target, "nato", "защита от ядерной угрозы", threat=actor)
        return "\n" + note if note else ""
    except Exception:
        log.exception("Не удалось отправить заявку в НАТО после ядерной угрозы")
        return ""



def _yield_spec(mt: float, delivery: str) -> dict:
    """Стоимость/срок/дальность произвольного заряда в мегатоннах."""
    try:
        mt = max(0.1, min(float(MAX_YIELD), float(mt)))
    except (TypeError, ValueError):
        mt = 1.0
    if delivery not in DELIVERIES:
        delivery = "bomb"
    label, factor, rng, desc = DELIVERIES[delivery]
    base = 20_000_000 + 6_500_000 * (mt ** 0.65)
    cost = min(1_900_000_000, base * factor)
    hours = min(24.0, max(0.5, (0.75 + 0.35 * (mt ** 0.5)) * (1 + (factor - 1) * 0.45)))
    return {"mt": round(mt, 1), "delivery": delivery, "label": label, "range": int(rng),
            "desc": desc, "cost": int(cost), "hours": round(hours, 1)}


def _warhead_label(w: dict) -> str:
    return f"{w.get('mt', '?')} Мт · {w.get('label') or DELIVERIES.get(w.get('delivery'), ('носитель',))[0]}"


def _all_warheads(st: dict) -> list:
    out = [w for w in (st.get("warheads") or []) if int(w.get("count", 1) or 0) > 0]
    # старые фиксированные заряды показываем как авиабомбы, чтобы не потерялись
    for key, count in (st.get("arsenal", {}).get("bombs") or {}).items():
        try:
            mt = float(key)
            count = int(count or 0)
        except (TypeError, ValueError):
            continue
        if count > 0 and not any(abs(float(w.get("mt") or 0) - mt) < .01 for w in out):
            out.append({"mt": mt, "delivery": "bomb", "label": DELIVERIES["bomb"][0],
                        "range": DELIVERIES["bomb"][2], "legacy": True, "count": count})
    return out


def _warhead_count(st: dict) -> int:
    return sum(max(0, int(w.get("count", 1) or 0)) for w in (st.get("warheads") or [])) + \
        sum(max(0, int(n or 0)) for n in (st.get("arsenal", {}).get("bombs") or {}).values())


def _pick_warhead(st: dict):
    """Выбрать самый мощный доступный заряд; вернуть (record, legacy_key)."""
    best = None
    for w in st.get("warheads") or []:
        if int(w.get("count", 1) or 0) > 0:
            if best is None or float(w.get("mt") or 0) > float(best.get("mt") or 0):
                best = w
    if best:
        return best, None
    for key, n in (st.get("arsenal", {}).get("bombs") or {}).items():
        if int(n or 0) > 0:
            return {"mt": float(key), "delivery": "bomb", "range": DELIVERIES["bomb"][2],
                    "legacy": True}, key
    return None, None


def _consume_warhead(st: dict, rec: dict, legacy_key: str = None):
    if legacy_key is not None:
        st.setdefault("arsenal", {}).setdefault("bombs", {})[legacy_key] = \
            max(0, int(st["arsenal"]["bombs"].get(legacy_key) or 0) - 1)
        return
    for w in st.get("warheads") or []:
        if w is rec:
            w["count"] = max(0, int(w.get("count", 1) or 0) - 1)
            return


def cooling_for(iso: str) -> str:
    if iso in DRY:
        return "dry"
    try:
        import geo
        if geo.is_coastal(iso):
            return "sea"
    except Exception:
        pass
    return "river"


def cooling_text(cooling: str) -> str:
    return {"sea": "🌊 морская вода", "river": "🏞 река/озеро",
            "dry": "🏜 воды нет — риск перегрева"}.get(cooling, cooling)


def _reactor_risk(power: int, cooling: str) -> float:
    if cooling == "sea":
        return 0.01 + power / 100_000
    if cooling == "dry":
        return 0.18 + power / 3_500          # 300 МВт ≈ 27%, 2000 МВт ≈ 75%
    return 0.015 + power / 80_000


def plant_options(iso: str) -> list:
    return list(PLANTS.get(iso) or [])


def _distance_km(a: str, b: str) -> float:
    try:
        import warmap
        ca = warmap._capital(a)
        cb = warmap._capital(b)
        lon1, lat1, lon2, lat2 = map(float, (ca[0], ca[1], cb[0], cb[1]))
    except Exception:
        return 0.0
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, h ** .5))


def _warhead_for_target(st: dict, actor: str, target: str):
    dist = _distance_km(actor, target)
    candidates = []
    for w in st.get("warheads") or []:
        if int(w.get("count", 1) or 0) > 0 and int(w.get("range") or 0) >= dist:
            candidates.append((float(w.get("mt") or 0), w, None))
    for key, n in (st.get("arsenal", {}).get("bombs") or {}).items():
        if int(n or 0) > 0 and DELIVERIES["bomb"][2] >= dist:
            candidates.append((float(key), {"mt": float(key), "delivery": "bomb",
                                             "label": DELIVERIES["bomb"][0],
                                             "range": DELIVERIES["bomb"][2], "legacy": True}, key))
    if not candidates:
        return None, None, dist
    _mt, rec, legacy = max(candidates, key=lambda x: x[0])
    return rec, legacy, dist


def _missile_label(key: str) -> str:
    for _label, _cost, kind, k, _sub in ITEMS.values():
        if kind == "missile" and k == key:
            return _label
    return key


def arsenal_text(iso: str, st: dict = None) -> str:
    st = st or get(iso)
    ws = _all_warheads(st)
    bombs = ", ".join(f"{_fmt_mt(w.get('mt'))} Мт ({_short_delivery(w.get('delivery'))}, "
                      f"{int(w.get('range') or 0)} км) ×{int(w.get('count') or 1)}"
                      for w in ws) or "нет"
    m = st.get("arsenal", {}).get("missiles", {})
    missiles = ", ".join(f"{_missile_label(k)} ×{v}" for k, v in m.items() if int(v or 0) > 0) or "нет"
    prod = st.get("production") or []
    prod_line = ""
    if prod:
        left = max(1, int((min(float(x.get("finish") or 0) for x in prod) - time.time()) / 60))
        prod_line = f"\n🏭 <b>В производстве:</b> {len(prod)} · ближайший ~{left} мин"
    reactors = st.get("reactors") or []
    react = ""
    if reactors:
        react = "\n🏭 <b>АЭС:</b> " + ", ".join(
            f"{r.get('emoji') or '🏭'} {_short(r.get('name') or 'АЭС', 24)} "
            f"({int(r.get('power') or 0)} МВт, {cooling_text(r.get('cooling') or 'river')}"
            f"{', ⚠️ расплавлен' if r.get('status') == 'meltdown' else ''})"
            for r in reactors[-4:])
    return (f"💣 <b>Боезаряды:</b> {esc(bombs)}\n"
            f"🚀 <b>Носители:</b> {esc(missiles)}\n"
            f"🛡 <b>ПРО:</b> {int(st.get('arsenal', {}).get('defense') or 0)} · "
            f"🏭 <b>Мирный атом:</b> {int(st.get('arsenal', {}).get('atom') or 0)}" + react + prod_line)


def _short(text, n: int = 30) -> str:
    text = str(text or "")
    return text if len(text) <= n else text[:max(1, n - 1)] + "…"


def _fmt_mt(value) -> str:
    try:
        v = float(value)
        return f"{v:g}"
    except (TypeError, ValueError):
        return "?"


def _short_delivery(key: str) -> str:
    return {"bomb": "авиабомба", "tactical": "такт. ракета", "mrb": "БРСД", "icbm": "МБР"}.get(key, key or "носитель")


def _pick_bomb(st: dict):
    bombs = st.get("arsenal", {}).get("bombs", {})
    for key, n in sorted(bombs.items(), key=lambda kv: -int(kv[1] or 0)):
        if int(n or 0) > 0:
            return key
    return None


def _wind_dir(deg) -> str:
    dirs = ("север", "северо-восток", "восток", "юго-восток",
            "юг", "юго-запад", "запад", "северо-запад")
    try:
        return dirs[int((float(deg) + 22.5) // 45) % 8]
    except (TypeError, ValueError):
        return "неизвестно"


def _fallout_metrics(mt: float, plant: bool = False) -> tuple:
    """Радиусы в км: зона поражения и зона выпадения осадков."""
    mt = max(0.1, min(float(MAX_YIELD), float(mt or 1)))
    blast = max(1.2, 2.4 * (mt ** (1 / 3)))
    fallout = max(8.0, 11.5 * (mt ** (1 / 3)))
    if plant:
        blast *= 1.25
        fallout *= 2.3
    return round(blast, 1), round(fallout, 1)


def _record_strike(actor: str, target: str, mt: float, delivery: str = "bomb",
                   kind: str = "city", plant: dict = None, meltdown: bool = False) -> dict:
    """Сохранить след удара для карты: эпицентр, область, радиусы и направление осадков."""
    blast, fallout = _fallout_metrics(mt, plant or kind == "plant")
    site = None
    try:
        import warmap
        site = warmap.strike_site(target, plant=plant)
    except Exception:
        log.exception("Не удалось определить точку ядерного удара")
    if not site:
        try:
            import warmap
            cap = warmap._capital(target)
            site = {"lon": cap[0], "lat": cap[1], "place": cap[2] or target, "region": "столица"}
        except Exception:
            site = {"lon": 0.0, "lat": 0.0, "place": target or "—", "region": "регион"}
    rec = {"actor": actor, "target": target, "mt": float(mt or 1), "delivery": delivery,
           "kind": "plant" if (plant or kind == "plant") else "city",
           "place": site.get("place") or "город", "region": site.get("region") or "регион",
           "lon": float(site.get("lon") or 0.0), "lat": float(site.get("lat") or 0.0),
           "blast_km": blast, "fallout_km": fallout,
           "wind": round(random.uniform(0, 360), 1), "meltdown": bool(meltdown),
           "when": time.time()}
    try:
        data = world._load("nuclear_strikes", [])
        if not isinstance(data, list):
            data = []
        data.append(rec)
        db.set_setting("nuclear_strikes", json.dumps(data[-40:], ensure_ascii=False))
    except Exception:
        log.exception("Не удалось сохранить след ядерного удара для карты")
    return rec

def _check_reactor(iso: str, st: dict, reactor: dict):
    """Охлаждение АЭС: без воды мощный реактор может расплавиться."""
    power = int(reactor.get("power") or 0)
    cooling = reactor.get("cooling") or "river"
    risk = _reactor_risk(power, cooling)
    reactor["risk"] = round(min(.95, risk), 2)
    if random.random() >= risk:
        reactor["status"] = "working"
        return None
    reactor["status"] = "meltdown"
    site = None
    try:
        import warmap
        site = warmap.strike_site(iso)
    except Exception:
        pass
    plant = {"name": reactor.get("name") or "АЭС", "lon": (site or {}).get("lon"),
             "lat": (site or {}).get("lat")}
    mt = max(1.0, power / 100.0)
    _record_strike(iso, iso, mt, "reactor", "plant", plant=plant, meltdown=True)
    text = (f"☢️ <b>АВАРИЯ НА АЭС</b>\n"
            f"Реактор «{esc(reactor.get('name') or 'АЭС')}» расплавился: охлаждение "
            f"({esc(cooling_text(cooling))}) не справилось с мощностью {power} МВт. "
            f"Радиоактивное облако накрыло регион; нужна срочная эвакуация и помощь.")
    try:
        year = get_rp_datetime().get("year")
        db.add_world_event("nuclear", iso, 6, text, year, None)
        db.add_fact(f"world_{_name(iso).lower()}", text, 0, "rp_nuclear", year)
        db.bump_state(iso, -18, 0, -8)
        economy.invalidate()
    except Exception:
        log.exception("Не удалось применить последствия аварии на АЭС")
    return text


def _persist_launch(actor: str, target: str, mt: float = 20, delivery: str = "bomb",
                    kind: str = "city", plant: dict = None) -> str:
    """Последствия применения. Возвращает публичный текст."""
    try:
        mt = max(0.1, min(float(mt), MAX_YIELD))
    except (TypeError, ValueError):
        mt = 1.0
    year = get_rp_datetime().get("year")
    an, tn = _name(actor), _name(target)
    plant_hit = bool(plant or kind == "plant")
    meltdown = plant_hit and random.random() < .82
    strike = _record_strike(actor, target, mt, delivery, "plant" if plant_hit else "city",
                            plant=plant, meltdown=meltdown)
    blast = strike.get("blast_km", 0)
    fallout = strike.get("fallout_km", 0)
    wind = _wind_dir(strike.get("wind"))
    place = strike.get("place") or tn
    region = strike.get("region") or "регион"
    extra = ""
    if plant_hit:
        extra = (f"\n🏭 Удар пришёлся по <b>{esc(place)}</b>. "
                 f"{'Реактор разрушен — это повторение Чернобыля: радиоактивное облако идёт над регионом.' if meltdown else 'Повреждён контур охлаждения: утечка радиации, но катастрофы удалось избежать.'}")
    text = (f"☢️ <b>ЯДЕРНЫЙ УДАР</b>\n"
            f"{an} применила ядерное оружие против {tn}: <b>{mt:g} Мт</b>, "
            f"эпицентр — <b>{esc(place)}</b> ({esc(region)}).\n"
            f"🔥 Зона поражения: ~{blast:g} км · ☣️ осадки: ~{fallout:g} км, ветер на {wind}."
            + extra + "\n"
            "Мир в шоке; соседние страны созывают экстренные советы, ООН и НАТО обсуждают ответ.")
    try:
        t = world.tension()
        bump = min(70, 20 + float(mt or 1) * .45)
        world.bump(t, actor, bump)
        world.bump(t, target, 95)
        for x in set(geo.NB.get(actor, set())) | set(geo.NB.get(target, set())):
            if x not in (actor, target):
                world.bump(t, x, min(45, 12 + float(mt or 1) * .2))
        world.save_tension(t)
    except Exception:
        log.exception("Не удалось обновить напряжённость после ядерного удара")
    try:
        scale = min(2.5, max(.45, float(mt or 1) ** .22))
        db.bump_state(target, int(-35 * scale), 0, int(-15 * scale))
        for x in geo.NB.get(target, set()):
            db.bump_state(x, -4, 0, -2)
    except Exception:
        log.exception("Не удалось обновить стабильность после ядерного удара")
    try:
        db.add_world_event("nuclear", target, 5, text, year, None)
        db.add_fact(f"world_{tn.lower()}", text, 0, "rp_nuclear", year)
    except Exception:
        log.exception("Не удалось записать ядерный удар в ленту/факты")
    try:
        economy.invalidate()
    except Exception:
        pass
    return text


async def issue_code(iso: str, uid: int, target: str, bot, kind: str = "city", plant: dict = None):
    st = await db.arun(refresh, iso)
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    if target == iso or target not in ISO_RU:
        return False, "Неверная цель."
    rec, _legacy, dist = _warhead_for_target(st, iso, target)
    if not rec:
        ranges = [int(w.get("range") or 0) for w in st.get("warheads") or [] if int(w.get("count", 1) or 0) > 0]
        ranges += [DELIVERIES["bomb"][2] for _k, n in (st.get("arsenal", {}).get("bombs") or {}).items() if int(n or 0) > 0]
        return False, (f"Заряд не достаёт до цели: {dist:.0f} км, максимальная дальность "
                       f"{max(ranges or [0])} км. Построй носитель с большей дальностью.")
    st["pending"] = {"uid": int(uid), "target": target, "kind": kind or "city",
                     "plant": plant or None, "mt": rec.get("mt"), "delivery": rec.get("delivery"),
                     "range": rec.get("range"), "dist": round(dist),
                     "code": f"{secrets.randbelow(900000) + 100000}",
                     "expires": time.time() + CODE_TTL}
    _write(iso, st)
    code = st["pending"]["code"]
    target_label = _name(target)
    if plant:
        target_label += f" · {plant.get('name') or 'АЭС'}"
    try:
        await bot.send_message(
            uid,
            f"☢️ <b>КОД ЗАПУСКА</b>\n"
            f"Цель: <b>{esc(target_label)}</b>\n"
            f"Заряд: <b>{_fmt_mt(rec.get('mt'))} Мт</b> · {esc(rec.get('label') or DELIVERIES.get(rec.get('delivery'), ('носитель',))[0])}\n"
            f"Код: <code>{code}</code>\n"
            f"Действует {CODE_TTL // 60} минут. Введи в личке: <code>/nukecode {code}</code>\n"
            "<i>Никому не передавай код. Это последняя ступень подтверждения.</i>",
            parse_mode="HTML")
    except Exception:
        log.exception("Не удалось отправить код запуска в личку")
        return False, ("Не удалось отправить код в личку. Напиши боту /start в личные сообщения "
                       "и повтори.")
    st["confirm"] = {}
    _write(iso, st)
    return True, st["pending"]["code"]


async def authorize(uid: int, code: str, bot=None):
    """Проверить код из лички и применить удар. Возвращает (ok, text)."""
    code = (code or "").strip()
    if not code:
        return False, "Используй: <code>/nukecode 123456</code> (код приходит в личку)."
    data = _load()
    found = None
    for iso, st in data.items():
        p = st.get("pending") or {}
        if int(p.get("uid") or 0) == int(uid):
            found = (iso, st)
            break
    if not found:
        return False, "Нет активного запуска. Начни заново из «Ядерной силы»."
    iso, st = found
    p = st.get("pending") or {}
    if world.mycountry(uid) != iso:
        return False, "Ты больше не ведёшь эту страну — запуск отменён."
    if float(p.get("expires") or 0) < time.time():
        st["pending"] = {}
        _write(iso, st)
        return False, "Код истёк. Запроси новый запуск."
    if str(p.get("code")) != code:
        return False, "Неверный код запуска."
    target = p.get("target")
    kind = p.get("kind") or "city"
    plant = p.get("plant") or None
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    rec, legacy, dist = _warhead_for_target(st, iso, target)
    if not rec:
        return False, (f"Заряд не достаёт до цели ({dist:.0f} км). Нужен носитель большей дальности.")
    _consume_warhead(st, rec, legacy)
    mt = rec.get("mt") or 1
    delivery = rec.get("delivery") or "bomb"
    st["pending"] = {}
    st.setdefault("launches", []).append({"target": target, "bomb": f"{mt} Мт", "mt": mt,
                                          "delivery": delivery, "kind": kind,
                                          "plant": (plant or {}).get("name") if plant else "",
                                          "at": time.time()})
    st["launches"] = st["launches"][-20:]
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0) - 30)
    _write(iso, st)
    text = _persist_launch(iso, target, mt, delivery, kind, plant)
    try:
        from events import publish
        await publish(bot, text) if bot else None
    except Exception:
        log.exception("Не удалось опубликовать ядерный удар")
    try:
        import un
        reason = f"применение ядерного оружия против { _name(target) }"
        await un.appeal(bot, target, iso, "condemn", reason)
    except Exception:
        log.exception("Не удалось передать ядерный удар в ООН")
    nato_note = await _ask_nato(bot, target, iso)
    # отдельно предупреждаем игрока, если у цели есть западные союзники
    try:
        import aiwars
        west = aiwars.allies_of(target) & {"USA", "GBR", "FRA", "DEU", "CAN"}
        if west:
            text += "\n🛡 <i>У цели есть западные союзники — вероятен ответ НАТО и требование санкций.</i>"
    except Exception:
        pass
    return True, (f"✅ <b>Запуск подтверждён</b>\n"
                  f"Цель: <b>{esc(_name(target))}</b>. Боезаряд израсходован.\n"
                  "Последствия уже в новостях и в ООН. След удара (эпицентр, область и осадки) "
                  "появится на карте войны.\n\n" + text + nato_note)


async def experimental_view(iso: str):
    st = await db.arun(refresh, iso)
    p = st.get("project") or {}
    lines = ["🧪 <b>ЭКСПЕРИМЕНТАЛЬНЫЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             "<i>Кроме «Манхэттена» доступны сухопутный крейсер, атомные подлодки, "
             "авианосец и другие проекты.</i>", ""]
    if not p:
        ready, year, why = tech_status()
        price = await project_price(iso)
        supply = price.get("uranium") or {}
        lines += [
            "☢️ <b>Проект «Манхэттен»</b>",
            "Создание собственной ядерной программы. Открывает вкладку «Ядерная сила», "
            "где можно заказать заряд любой мощности (0,1–10 000 Мт), выбрать носитель "
            "с нужной дальностью, ударить по городу или АЭС и увидеть осадки на карте.",
            "",
            f"💰 Стоимость для <b>{esc(_name(iso))}</b>: <b>{statebudget.usd(price['cost'])}</b>",
            f"<i>Базовая: {statebudget.usd(PROJECT_COST)} · ВВП ×{price['gdp_factor']:.2f} · "
            f"опыт {price['exp']}/5 · риск +{price['risk'] * 100:.0f}%</i>",
            f"☢️ Уран: {esc(supply.get('source') or '—')}" +
            (f" · закупка +{statebudget.usd(supply['cost'])}" if supply.get("cost") else ""),
            f"⏳ Срок: <b>{PROJECT_HOURS:.0f} реальных часов</b>",
            "📍 Полигон нужно выбрать до начала. Испытание в столице возможно, но принесёт "
            "убытки и санкции.",
            "",
        ]
        if not ready:
            lines += [f"🚫 <b>Недоступно:</b> {esc(why)}",
                      "<i>Технологии и уран — обязательные условия ядерной программы.</i>"]
            return "\n".join(lines), M([[B("📚 Другие эксперименты", callback_data="exp:home")],
                                        [B("🔄 Обновить", callback_data="nuc:exp")],
                                        [B("🏠 Меню", callback_data="ui:home")]])
        if supply.get("cost"):
            lines.append("<i>Своего урана нет — в стоимость включена закупка сырья на рынке.</i>")
        lines.append("<i>Проект нельзя начать повторно, если программа уже есть.</i>")
        return "\n".join(lines), M([[B("☢️ Начать «Манхэттен»", callback_data="nuc:startmenu")],
                                    [B("📚 Другие эксперименты", callback_data="exp:home")],
                                    [B("🔄 Обновить", callback_data="nuc:exp")],
                                    [B("🏠 Меню", callback_data="ui:home")]])
    if p.get("status") == "active":
        lines += [project_text(iso, st), "",
                  f"📍 Полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b>",
                  "После завершения появится вкладка «Ядерная сила»."]
        return "\n".join(lines), M([[B("🔄 Проверить готовность", callback_data="nuc:exp")],
                                    [B("📚 Другие эксперименты", callback_data="exp:home")],
                                    [B("🏠 Моя страна", callback_data="ui:mc")]])
    lines += ["✅ <b>Программа завершена.</b>", project_text(iso, st), "",
              "Доступна вкладка «Ядерная сила»: арсенал, полигон, оборона, наступление и мирный атом."]
    return "\n".join(lines), M([[B("☢️ Открыть «Ядерную силу»", callback_data="nuc:force")],
                                [B("📚 Другие эксперименты", callback_data="exp:home")],
                                [B("🏠 Моя страна", callback_data="ui:mc")]])


async def startmenu_view(iso: str):
    st = await db.arun(refresh, iso)
    if st.get("project"):
        return await experimental_view(iso)
    ready, _year, why = tech_status()
    if not ready:
        return (f"☢️ <b>МАНХЭТТЕН</b>\n\n🚫 {esc(why)}\n"
                "<i>Сначала смените/дождитесь подходящего года РП.</i>",
                M([[B("⬅️ К проекту", callback_data="nuc:exp")]]))
    price = await project_price(iso)
    site_prices = []
    for label, mult, _note in SITES.values():
        cp = await project_price(iso, mult)
        site_prices.append(f"{label} — {statebudget.usd(cp['cost'])}")
    supply = price.get("uranium") or {}
    lines = ["☢️ <b>МАНХЭТТЕН · выбор полигона</b>", "",
             f"💰 Стоимость для <b>{esc(_name(iso))}</b>: <b>{statebudget.usd(price['cost'])}</b>",
             f"<i>Базовая: {statebudget.usd(PROJECT_COST)} · ВВП ×{price['gdp_factor']:.2f} · "
             f"опыт {price['exp']}/5 · риск +{price['risk'] * 100:.0f}%</i>",
             f"☢️ Уран: {esc(supply.get('source') or '—')}" +
             (f" · закупка +{statebudget.usd(supply['cost'])}" if supply.get("cost") else ""),
             "💸 По полигонам: " + " · ".join(site_prices),
             f"⏳ Срок: <b>{PROJECT_HOURS:.0f} реальных часов</b>", "",
             "Полигон обязателен: без него нельзя провести испытание. "
             "Можно выбрать столицу — дешевле, но это убытки, паника и санкции.", ""]
    rows = []
    for key, (label, _mult, note) in SITES.items():
        rows.append([B(f"{label} — {note}", callback_data=f"nuc:start:{key}")])
    rows.append([B("⬅️ Назад", callback_data="nuc:exp")])
    return "\n".join(lines), M(rows)


async def force_view(iso: str):
    st = await db.arun(refresh, iso)
    p = st.get("project") or {}
    if p.get("status") != "done":
        return await experimental_view(iso)
    ready, err = can_launch(iso)
    tested = "✅ проведено" if st.get("tested") else "❌ не проведено"
    threat = "⚠️ активна" if threat_active(iso) else "нет"
    lines = [f"☢️ <b>ЯДЕРНАЯ СИЛА · {esc(_name(iso))}</b>", "",
             f"📋 Программа: <b>{esc(project_text(iso, st))}</b>",
             f"📍 Полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b> · испытание: {tested}",
             f"🕶 Угроза: {threat} · 📰 Запусков: {len(st.get('launches') or [])}", "",
             arsenal_text(iso, st), ""]
    opinions = st.get("opinion") or {}
    if opinions:
        worst = sorted(opinions.items(), key=lambda kv: kv[1])[:4]
        lines.append("🙁 <b>Мнение соседей:</b> " + esc(", ".join(
            f"{_name(x)} {int(v):+d}" for x, v in worst)))
    if st.get("capital_test"):
        lines.append("⚠️ <i>Испытание в столице: страна несёт репутационные и инфраструктурные потери.</i>")
    if st.get("launches"):
        lines.append("🗺 <i>Последние удары отмечены на карте войны: эпицентр, область и шлейф осадков.</i>")
    if not ready:
        lines.append(f"🚫 <b>Запуск недоступен:</b> {esc(err)}")
    else:
        lines.append("🚀 <b>Запуск доступен.</b> Три подтверждения, затем код в личку.")
    lines += ["", "<i>Кнопки: арсенал, оборона, наступление, мирный атом, испытания.</i>"]
    rows = [[B("🚀 Запуск", callback_data="nuc:launch"), B("☢️ Ядерные", callback_data="nuc:sec:arms")],
            [B("🛡 Оборона", callback_data="nuc:sec:defense"), B("⚔️ Наступление", callback_data="nuc:sec:offense")],
            [B("🏭 Мирный атом", callback_data="nuc:sec:atom"), B("🧪 Испытания", callback_data="nuc:sec:test")],
            [B("☢️ Удар по АЭС", callback_data="nuc:plants"), B("⚠️ Пригрозить", callback_data="nuc:threat")],
            [B("🔄 Обновить", callback_data="nuc:force")],
            [B("🏠 Моя страна", callback_data="ui:mc")]]
    return "\n".join(lines), M(rows)


def _item_button(item, spec):
    label, cost, _kind, _key, _sub = spec
    hours = ITEM_HOURS.get(item, 1.0)
    return B(f"{label} · {statebudget.usd(cost)} · {hours:.0f}ч", callback_data=f"nuc:build:{item}")


async def section_view(iso: str, section: str):
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return await experimental_view(iso)
    if section == "arms":
        ws = _all_warheads(st)
        lines = [f"☢️ <b>ЯДЕРНЫЕ</b> · {esc(_name(iso))}",
                 "Мощность задаёшь сам: 1–10 000 Мт. Чем больше Мт, тем дороже и дольше заряд; "
                 "дальность зависит от носителя.", arsenal_text(iso, st), ""]
        if ws:
            lines.append("📦 <b>В арсенале:</b> " + esc(", ".join(
                f"{_fmt_mt(w.get('mt'))} Мт ({_short_delivery(w.get('delivery'))})" for w in ws)))
        lines += ["", "Выбери мощность нового заряда:"]
        rows = []
        row = []
        for mt in YIELD_PRESETS:
            row.append(B(f"{mt} Мт", callback_data=f"nuc:y:{mt}"))
            if len(row) == 3:
                rows.append(row)
                row = []
        if row:
            rows.append(row)
        rows += [[B("✍️ Своя мощность", callback_data="nuc:ycustom")],
                 [B("🚀 К запуску", callback_data="nuc:launch"),
                  B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "offense":
        lines = ["⚔️ <b>ЯДЕРНОЕ НАСТУПЛЕНИЕ</b>", arsenal_text(iso, st), "",
                 "Носители и боезаряды можно докупить. Запуск требует трёх подтверждений и кода из лички.",
                 "Дальность: авиабомба 2 500 км · тактическая 600 км · БРСД 5 500 км · МБР 12 000 км.",
                 "Удар по соседям резко ухудшает отношения и почти наверняка вызывает реакцию ООН/НАТО."]
        rows = [[B(f"{mt} Мт", callback_data=f"nuc:y:{mt}") for mt in (20, 100, 500)],
                [B(f"{mt} Мт", callback_data=f"nuc:y:{mt}") for mt in (1000, 2500, 5000)],
                [B("✍️ Своя мощность", callback_data="nuc:ycustom")],
                [B("🚀 Запуск", callback_data="nuc:launch")],
                [B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "defense":
        lines = ["🛡 <b>ОБОРОНА</b>", arsenal_text(iso, st), "",
                 "Противоракетный щит повышает защиту страны. Это не отменяет ответный удар, "
                 "но снижает ущерб от чужих ракет."]
        rows = [[_item_button("abm", ITEMS["abm"])],
                [B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "atom":
        cooling = cooling_for(iso)
        lines = ["🏭 <b>МИРНЫЙ АТОМ</b>", arsenal_text(iso, st), "",
                 f"Охлаждение по умолчанию: <b>{esc(cooling_text(cooling))}</b>.",
                 "Мощная АЭС без воды/озёр перегревается и может расплавиться. "
                 "Малая станция безопаснее, крупная даёт больше энергии, но требует охлаждения.",
                 "", "<b>Выбери мощность, затем площадку охлаждения:</b>"]
        rows = []
        for key, (name, emoji, cost, hours, power) in REACTORS.items():
            rows.append([B(f"{emoji} {name} · {statebudget.usd(cost)} · {hours:.0f}ч",
                           callback_data=f"nuc:rsel:{key}")])
        rows.append([B("⬅️ Назад", callback_data="nuc:force")])
        return "\n".join(lines), M(rows)
    if section == "test":
        lines = ["🧪 <b>ИСПЫТАНИЯ</b>",
                 f"Статус: {'✅ уже проведено' if st.get('tested') else '❌ ещё не проведено'}",
                 f"Текущий полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b>", "",
                 "Испытание необходимо до первого запуска. Оно не тратит боезаряд, но становится "
                 "известно миру. Столица — вариант с убытками и санкциями."]
        rows = [[B(f"{label} — {note}", callback_data=f"nuc:test:{key}")]
                for key, (label, _mult, note) in SITES.items()]
        rows.append([B("⬅️ Назад", callback_data="nuc:force")])
        return "\n".join(lines), M(rows)
    return await force_view(iso)


def reactor_site_view(iso: str, key: str) -> tuple:
    spec = REACTORS.get(key)
    if not spec:
        return ("❌ Неизвестный тип реактора.", M([[B("⬅️ К мирному атому", callback_data="nuc:sec:atom")]]))
    name, emoji, cost, hours, power = spec
    lines = [f"{emoji} <b>{esc(name)}</b>", "",
             f"Мощность: <b>{power} МВт</b> · стоимость: {statebudget.usd(cost)} · ~{hours:.0f} ч.",
             "Выбери, чем охлаждать контур. От этого зависит риск аварии и осадков:", ""]
    rows = []
    options = ["river", "dry"]
    if iso not in getattr(geo, "LANDLOCKED", set()):
        options.insert(0, "sea")
    for cooling in options:
        risk = _reactor_risk(power, cooling)
        lines.append(f"{cooling_text(cooling)} · риск ~{risk * 100:.0f}%")
        rows.append([B(f"{cooling_text(cooling)} · {risk * 100:.0f}%",
                       callback_data=f"nuc:reactor:{key}:{cooling}")])
    rows.append([B("⬅️ К мирному атому", callback_data="nuc:sec:atom")])
    return "\n".join(lines), M(rows)


def yield_view(mt) -> tuple:
    try:
        mt = max(0.1, min(float(MAX_YIELD), float(mt)))
    except (TypeError, ValueError):
        return ("❌ Неверная мощность.", M([[B("⬅️ Назад", callback_data="nuc:sec:arms")]]))
    lines = [f"☢️ <b>НОВЫЙ ЗАРЯД · {mt:g} Мт</b>", "",
             "Выбери носитель. Чем больше дальность, тем дороже и дольше производство.",
             f"<i>Базовая стоимость — от {statebudget.usd(_yield_spec(mt, 'bomb')['cost'])}; "
             "точная цена ниже.</i>", ""]
    rows = []
    for key, (label, _factor, rng, desc) in DELIVERIES.items():
        spec = _yield_spec(mt, key)
        lines.append(f"{label} · {statebudget.usd(spec['cost'])} · ~{spec['hours']:.1f} ч · {rng} км")
        rows.append([B(f"{label} · {rng} км", callback_data=f"nuc:mk:{mt:g}:{key}")])
    rows.append([B("✍️ Другая мощность", callback_data="nuc:ycustom")])
    rows.append([B("⬅️ Назад", callback_data="nuc:sec:arms")])
    return "\n".join(lines), M(rows)


def plants_view(iso: str) -> tuple:
    candidates = list(dict.fromkeys(list(targets(iso)) + list(PLANTS)))
    targets_with_plants = [x for x in candidates if x != iso and plant_options(x)]
    targets_with_plants.sort(key=lambda x: _distance_km(iso, x))
    lines = ["☢️ <b>УДАР ПО АЭС</b>", "",
             "Атака по действующему реактору может вызвать расплавление активной зоны, "
             "радиоактивное облако и осадки — как в Чернобыле.", ""]
    rows = []
    for target in targets_with_plants[:12]:
        dist = _distance_km(iso, target)
        rows.append([B(f"☢️ {_name(target)} · {dist:.0f} км", callback_data=f"nuc:pl:{target}")])
    if not rows:
        lines.append("У доступных целей нет известных АЭС.")
    rows.append([B("⬅️ В «Ядерную силу»", callback_data="nuc:force")])
    return "\n".join(lines), M(rows)


def plant_list_view(iso: str, target: str) -> tuple:
    plants = plant_options(target)
    lines = [f"☢️ <b>АЭС · {esc(_name(target))}</b>", "",
             "Выбери станцию. После удара возможны расплавление реактора и осадки.", ""]
    rows = []
    for idx, (name, lon, lat) in enumerate(plants[:10]):
        rows.append([B(f"☢️ {name}", callback_data=f"nuc:pp:{target}:{idx}")])
    rows.append([B("⬅️ Назад", callback_data="nuc:plants")])
    return "\n".join(lines), M(rows)


async def launch_view(iso: str):
    _st = await db.arun(refresh, iso)
    ready, err = can_launch(iso)
    if not ready:
        return (f"🚫 <b>Запуск невозможен</b>\n{esc(err)}\n\n"
                "Сначала заверши проект, проведи испытание и закупи боезаряд."), \
            M([[B("⬅️ В «Ядерную силу»", callback_data="nuc:force")]])
    ranges = [int(w.get("range") or 0) for w in _st.get("warheads") or [] if int(w.get("count", 1) or 0) > 0]
    ranges += [DELIVERIES["bomb"][2] for _k, n in (_st.get("arsenal", {}).get("bombs") or {}).items() if int(n or 0) > 0]
    rows = []
    for target in targets(iso):
        dist = _distance_km(iso, target)
        rows.append([B(f"🎯 {_name(target)} · {dist:.0f} км", callback_data=f"nuc:t:{target}")])
    if not rows:
        rows.append([B("Нет доступных целей", callback_data="nuc:force")])
    if any(plant_options(x) for x in targets(iso)):
        rows.append([B("☢️ Удар по АЭС", callback_data="nuc:plants")])
    rows.append([B("❌ Отмена", callback_data="nuc:force")])
    return (f"🎯 <b>ВЫБОР ЦЕЛИ</b>\n\n"
            f"Максимальная дальность арсенала: <b>{max(ranges or [0])} км</b>. "
            "Если цель дальше — заряд не долетит.\n"
            "Нажатие на страну запускает три ступени подтверждения. Отменить можно на любом шаге.\n\n"
            "☢️ Удар по АЭС выбирается отдельной кнопкой: возможны расплавление реактора и осадки.\n\n"
            "<i>Удар по стране с западными союзниками может привести к реакции НАТО.</i>"), M(rows)


def confirm_view(target: str, stage: int, kind: str = "city", plant: dict = None):
    name = _name(target)
    if plant:
        name += f" · {plant.get('name') or 'АЭС'} (АЭС)"
    warning = ""
    if plant:
        warning = ("\n\n🏭 Цель — действующий реактор. Возможны расплавление активной зоны, "
                   "радиоактивное облако и осадки; последствия могут затронуть соседние области.")
    if stage == 1:
        text = (f"⚠️ <b>ПОДТВЕРЖДЕНИЕ 1/3</b>\n\n"
                f"Ты собираешься применить ядерное оружие против <b>{esc(name)}</b>.\n"
                "Это необратимо: погибнут люди, будут разрушения, санкции и резкое ухудшение "
                "отношений с соседями." + warning)
        return text, M([[B("⚠️ Да, продолжить", callback_data=f"nuc:c1:{target}")],
                        [B("❌ Отмена", callback_data="nuc:force")]])
    if stage == 2:
        text = (f"⚠️ <b>ПОДТВЕРЖДЕНИЕ 2/3</b>\n\n"
                f"Цель: <b>{esc(name)}</b>.\n"
                "Бот ещё раз спрашивает: ты действительно готов отдать приказ о запуске? "
                "Отменить будет уже нельзя после следующего шага." + warning)
        return text, M([[B("⚠️ Да, я уверен", callback_data=f"nuc:c2:{target}")],
                        [B("❌ Отмена", callback_data="nuc:force")]])
    text = (f"🔥 <b>ПОДТВЕРЖДЕНИЕ 3/3 · ФИНАЛ</b>\n\n"
            f"Цель: <b>{esc(name)}</b>.\n"
            "Сейчас бот отправит код запуска тебе в личку. Без кода удар не состоится. "
            "Код действует 15 минут." + warning)
    return text, M([[B("🔥 ЗАПУСТИТЬ", callback_data=f"nuc:c3:{target}")],
                    [B("❌ Отмена", callback_data="nuc:force")]])


async def callback(update, context):
    q = update.callback_query
    if hasattr(q, "answer"):
        try:
            await q.answer()
        except Exception:
            pass
    user = q.from_user
    iso = world.mycountry(user.id)
    if not iso:
        await edit_html(q, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>", None)
        return
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    try:
        if action == "exp":
            text, markup = await experimental_view(iso)
        elif action == "startmenu":
            text, markup = await startmenu_view(iso)
        elif action == "start":
            site = parts[2] if len(parts) > 2 else ""
            ok, msg = await start(iso, site)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К проектам", callback_data="nuc:exp")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("🧪 Проект", callback_data="nuc:exp")],
                                                   [B("🏠 Моя страна", callback_data="ui:mc")]]))
                return
        elif action == "force":
            text, markup = await force_view(iso)
        elif action == "sec":
            text, markup = await section_view(iso, parts[2] if len(parts) > 2 else "arms")
        elif action == "y":
            text, markup = yield_view(parts[2] if len(parts) > 2 else "20")
        elif action == "ycustom":
            text = ("✍️ <b>СВОЯ МОЩНОСТЬ</b>\n\n"
                    "Напиши команду в чат:\n"
                    "<code>/nuke build 250 icbm</code>\n\n"
                    "Мощность: от 0,1 до 10 000 Мт. Носители:\n"
                    "• <code>bomb</code> — авиабомба, 2 500 км\n"
                    "• <code>tactical</code> — тактическая, 600 км\n"
                    "• <code>mrb</code> — БРСД, 5 500 км\n"
                    "• <code>icbm</code> — МБР, 12 000 км\n\n"
                    "Чем больше Мт и дальность, тем дороже и дольше производство.")
            markup = M([[B("⬅️ К зарядам", callback_data="nuc:sec:arms")]])
        elif action == "mk":
            mt = parts[2] if len(parts) > 2 else "20"
            delivery = parts[3] if len(parts) > 3 else "bomb"
            ok, msg = await build_warhead(iso, mt, delivery)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К зарядам", callback_data="nuc:sec:arms")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("💣 В арсенал", callback_data="nuc:sec:arms")],
                                                   [B("⬅️ К ядерной силе", callback_data="nuc:force")]]))
                return
        elif action == "rsel":
            key = parts[2] if len(parts) > 2 else ""
            text, markup = reactor_site_view(iso, key)
        elif action == "reactor":
            key = parts[2] if len(parts) > 2 else ""
            cooling = parts[3] if len(parts) > 3 else None
            ok, msg = await build_reactor(iso, key, cooling)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К мирному атому", callback_data="nuc:sec:atom")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("🏭 Мирный атом", callback_data="nuc:sec:atom")],
                                                   [B("⬅️ К ядерной силе", callback_data="nuc:force")]]))
                return
        elif action == "plants":
            text, markup = plants_view(iso)
        elif action == "pl":
            target = parts[2] if len(parts) > 2 else ""
            if target not in ISO_RU:
                text = "❌ Неверная цель."
                markup = M([[B("⬅️ Назад", callback_data="nuc:plants")]])
            else:
                text, markup = plant_list_view(iso, target)
        elif action == "pp":
            target = parts[2] if len(parts) > 2 else ""
            try:
                idx = int(parts[3])
                plant_name, lon, lat = plant_options(target)[idx]
                plant = {"name": plant_name, "lon": lon, "lat": lat}
            except (IndexError, ValueError, TypeError):
                plant = None
            ready, err = can_launch(iso)
            if not ready:
                text = "🚫 " + err
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            elif not plant or target == iso or target not in ISO_RU:
                text = "❌ Неверная цель."
                markup = M([[B("⬅️ Назад", callback_data="nuc:plants")]])
            else:
                set_confirm(iso, user.id, target, 1, "plant", plant)
                text, markup = confirm_view(target, 1, "plant", plant)
        elif action == "build":
            item = parts[2] if len(parts) > 2 else ""
            ok, msg = await build_item(iso, item)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ Назад", callback_data="nuc:sec:arms")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("💣 В арсенал", callback_data="nuc:sec:arms")],
                                                   [B("⬅️ К ядерной силе", callback_data="nuc:force")]]))
                return
        elif action == "test":
            site = parts[2] if len(parts) > 2 else ""
            ok, msg = await test(iso, site, context.bot)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ Назад", callback_data="nuc:sec:test")]])
            else:
                if site == "capital":
                    try:
                        import un
                        tgts = targets(iso)
                        await un.appeal(context.bot, tgts[0] if tgts else iso, iso, "sanctions",
                                        "ядерное испытание в столице: убытки и требование санкций")
                    except Exception:
                        pass
                text = "✅ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")],
                            [B("🏠 Моя страна", callback_data="ui:mc")]])
        elif action == "threat":
            ok, msg = await threaten(iso, context.bot)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")]])
            else:
                try:
                    import un
                    tgts = targets(iso)
                    if tgts:
                        await un.appeal(context.bot, tgts[0], iso, "condemn",
                                        "ядерный шантаж и угроза применения ядерного оружия")
                except Exception:
                    pass
                try:
                    tgts = targets(iso)
                    if tgts:
                        note = await _ask_nato(context.bot, tgts[0], iso)
                        if note:
                            msg += note
                except Exception:
                    pass
                text = "✅ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")],
                            [B("🏠 Моя страна", callback_data="ui:mc")]])
        elif action == "launch":
            text, markup = await launch_view(iso)
        elif action == "t":
            target = parts[2] if len(parts) > 2 else ""
            ready, err = can_launch(iso)
            if not ready:
                text = "🚫 " + err
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            elif target not in ISO_RU or target == iso:
                text = "❌ Неверная цель."
                markup = M([[B("⬅️ Назад", callback_data="nuc:launch")]])
            else:
                set_confirm(iso, user.id, target, 1, "city", None)
                text, markup = confirm_view(target, 1, "city", None)
        elif action in ("c1", "c2"):
            target = parts[2] if len(parts) > 2 else ""
            ready, err = can_launch(iso)
            if not ready:
                text = "🚫 " + err
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            elif not confirm_ok(iso, user.id, target, 1 if action == "c1" else 2):
                text = "⌛ Подтверждение устарело. Начни запуск заново из «Ядерной силы»."
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            else:
                c = get_confirm(iso, user.id, target)
                kind = c.get("kind") or "city"
                plant = c.get("plant") or None
                set_confirm(iso, user.id, target, 2 if action == "c1" else 3, kind, plant)
                text, markup = confirm_view(target, 2 if action == "c1" else 3, kind, plant)
        elif action == "c3":
            target = parts[2] if len(parts) > 2 else ""
            c = get_confirm(iso, user.id, target)
            if not confirm_ok(iso, user.id, target, 3):
                text = "⌛ Финальное подтверждение устарело. Начни запуск заново."
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            else:
                ok, msg = await issue_code(iso, user.id, target, context.bot,
                                           c.get("kind") or "city", c.get("plant") or None)
                if not ok:
                    text = "❌ " + msg
                    markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
                else:
                    await edit_html(q, "📨 <b>Код отправлен в личку.</b>\n\n"
                                       "Введи его командой <code>/nukecode 123456</code>. "
                                       "Код действует 15 минут.", M([[B("⬅️ В «Ядерную силу»",
                                                                         callback_data="nuc:force")]]))
                    return
        else:
            text, markup = await force_view(iso)
    except Exception:
        log.exception("Ошибка ядерного интерфейса")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")]])
    await edit_html(q, text, markup)


async def nuclear_command(update, context):
    user = update.effective_user
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(update.effective_message, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    args = list(context.args or [])
    if args and args[0].lower() in ("build", "yield", "создать"):
        if args[0].lower() == "yield":
            text, markup = yield_view(args[1] if len(args) > 1 else "20")
            await safe_reply(update.effective_message, text, reply_markup=markup)
            return
        if len(args) < 2:
            await safe_reply(update.effective_message,
                             "☢️ Использование: <code>/nuke build 250 icbm</code>\n"
                             "Носители: bomb, tactical, mrb, icbm.")
            return
        delivery = args[2].lower() if len(args) > 2 else "bomb"
        ok, msg = await build_warhead(iso, args[1], delivery)
        await safe_reply(update.effective_message, ("✅ " if ok else "❌ ") + msg)
        return
    text, markup = await experimental_view(iso)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def code_command(update, context):
    user = update.effective_user
    code = " ".join(context.args or []).strip()
    if not code:
        await safe_reply(update.effective_message,
                         "☢️ Используй: <code>/nukecode 123456</code> — код приходит в личку "
                         "после трёх подтверждений.")
        return
    ok, text = await authorize(user.id, code, context.bot)
    await safe_reply(update.effective_message, ("✅ " if ok else "❌ ") + text)


"""
TANKS.PY — танковые проекты страны с национальными школами.

Открывается из /mycountry → «Танковые проекты» или командой /tanks.
У каждой страны своя танковая школа: разные названия машин, наклонности
(броня, огневая мощь, скорость, надёжность, цена) и особая технология эпохи.
Можно заложить базовый танк класса (лёгкий, средний, тяжёлый, ОБТ) или
собрать свой: задать название, броню, калибр орудия и скорость.
"""
import json
import logging
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import economy
import experiments
import projects
import statebudget
import world
from rptime import get_rp_datetime
from textutils import esc, shorten
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)
KEY = "tanks"
MAX_TANKS = 60

CLASSES = {
    "light": {
        "emoji": "🛻", "name": "Лёгкий танк", "cost": 25_000_000, "hours": 2.0,
        "armor": 30.0, "gun": 45.0, "speed": 45.0,
        "effect": {"sec": 1, "stability": 1}, "min_year": 1916, "min_gdp": 0,
        "desc": "Быстрая машина для разведки, охранения и поддержки пехоты.",
    },
    "medium": {
        "emoji": "🚙", "name": "Средний танк", "cost": 60_000_000, "hours": 3.0,
        "armor": 55.0, "gun": 75.0, "speed": 40.0,
        "effect": {"sec": 3, "stability": 1}, "min_year": 1918, "min_gdp": 3_000_000_000,
        "desc": "Основная рабочая лошадка армии: баланс брони, огня и подвижности.",
    },
    "heavy": {
        "emoji": "🚛", "name": "Тяжёлый танк", "cost": 110_000_000, "hours": 5.0,
        "armor": 100.0, "gun": 100.0, "speed": 30.0,
        "effect": {"sec": 5, "stability": 1}, "min_year": 1917, "min_gdp": 15_000_000_000,
        "desc": "Тяжёлая машина прорыва: мощная броня и орудие ценой скорости.",
    },
    "mbt": {
        "emoji": "🛡", "name": "Основной боевой танк", "cost": 180_000_000, "hours": 6.0,
        "armor": 130.0, "gun": 120.0, "speed": 60.0,
        "effect": {"sec": 7, "stability": 1}, "min_year": 1960, "min_gdp": 80_000_000_000,
        "desc": "Современный универсальный танк: броня, огонь, скорость и электроника.",
    },
}
CLASS_ORDER = ("mbt", "heavy", "medium", "light")
EFFECT_LABELS = {"sec": "защита", "intel": "разведка", "stability": "стабильность",
                 "tension": "напряжённость"}
TRAIT_LABELS = {"cost": "цена", "armor": "броня", "firepower": "вооружение",
                "speed": "скорость", "reliability": "надёжность", "effect": "эффект"}

# Национальные танковые школы: сильные/слабые стороны, названия машин и особая технология.
SCHOOLS = {
    "soviet": {
        "emoji": "⭐", "name": "Советская школа",
        "desc": "Простые массовые танки с низким силуэтом и мощным вооружением; дешёвые и ремонтопригодные.",
        "traits": {"cost": 0.82, "armor": 1.08, "firepower": 1.05, "speed": 1.05, "reliability": 0.92, "effect": 1.0},
        "models": {"light": "БТ-7", "medium": "Т-34", "heavy": "КВ-1", "mbt": "Т-72"},
        "special": {"name": "Автомат заряжания", "min_year": 1960,
                    "desc": "Механизированная подача снарядов ускоряет огонь.", "traits": {"firepower": 1.12, "cost": 0.95}},
    },
    "ukrainian": {
        "emoji": "🇺🇦", "name": "Украинская школа",
        "desc": "Компактные танки с дизельными двигателями и хорошей подвижностью; сильны в модернизации.",
        "traits": {"cost": 0.90, "armor": 1.02, "firepower": 1.03, "speed": 1.10, "reliability": 1.02, "effect": 1.0},
        "models": {"light": "БТ-У", "medium": "Т-34-У", "heavy": "Т-64", "mbt": "Оплот"},
        "special": {"name": "Дизельная силовая установка", "min_year": 1938,
                    "desc": "Экономичный дизель повышает запас хода и надёжность.", "traits": {"speed": 1.10, "reliability": 1.08}},
    },
    "german": {
        "emoji": "🦅", "name": "Германская школа",
        "desc": "Точная оптика, мощные орудия и тяжёлая броня; машины дорогие и требовательные в обслуживании.",
        "traits": {"cost": 1.25, "armor": 1.15, "firepower": 1.15, "speed": 0.95, "reliability": 0.88, "effect": 1.0},
        "models": {"light": "Pz.Kpfw. II", "medium": "Pz.Kpfw. IV", "heavy": "Tiger I", "mbt": "Leopard 2"},
        "special": {"name": "Оптика и точность", "min_year": 1935,
                    "desc": "Прицелы и выверенное орудие повышают огневую мощь.", "traits": {"firepower": 1.12}},
    },
    "american": {
        "emoji": "🦅", "name": "Американская школа",
        "desc": "Надёжность, логистика и электроника; танки дороже, но удобны и живучи.",
        "traits": {"cost": 1.10, "armor": 1.00, "firepower": 1.00, "speed": 1.00, "reliability": 1.15, "effect": 1.0},
        "models": {"light": "M3 Stuart", "medium": "M4 Sherman", "heavy": "M26 Pershing", "mbt": "M1 Abrams"},
        "special": {"name": "Стабилизаторы и электроника", "min_year": 1950,
                    "desc": "Электроника и стабилизаторы повышают точность и живучесть.", "traits": {"firepower": 1.10, "reliability": 1.08}},
    },
    "british": {
        "emoji": "👑", "name": "Британская школа",
        "desc": "Тяжёлая броня и пехотные танки; медленные, но очень живучие.",
        "traits": {"cost": 1.10, "armor": 1.25, "firepower": 0.98, "speed": 0.85, "reliability": 1.00, "effect": 1.0},
        "models": {"light": "Vickers", "medium": "Cromwell", "heavy": "Churchill", "mbt": "Challenger"},
        "special": {"name": "Тяжёлое бронирование", "min_year": 1930,
                    "desc": "Усиленные бронеплиты повышают защиту экипажа.", "traits": {"armor": 1.12}},
    },
    "french": {
        "emoji": "⚜️", "name": "Французская школа",
        "desc": "Скорость, автоматика и необычные башни; хорошее вооружение ценой сложности.",
        "traits": {"cost": 1.10, "armor": 0.98, "firepower": 1.10, "speed": 1.12, "reliability": 0.92, "effect": 1.0},
        "models": {"light": "AMR 33", "medium": "SOMUA S35", "heavy": "B1 bis", "mbt": "Leclerc"},
        "special": {"name": "Качающаяся башня и автомат", "min_year": 1950,
                    "desc": "Автоматическая подача и лёгкая башня ускоряют огонь и манёвр.", "traits": {"firepower": 1.10, "speed": 1.05}},
    },
    "chinese": {
        "emoji": "🐉", "name": "Китайская школа",
        "desc": "Массовое производство и дешёвые машины; электроника догоняет со временем.",
        "traits": {"cost": 0.88, "armor": 0.95, "firepower": 1.00, "speed": 1.02, "reliability": 0.98, "effect": 1.0},
        "models": {"light": "Type 62", "medium": "Type 59", "heavy": "WZ-111", "mbt": "Type 99"},
        "special": {"name": "Массовая сборка", "min_year": 1950,
                    "desc": "Конвейерная сборка снижает стоимость новых машин.", "traits": {"cost": 0.88}},
    },
    "japanese": {
        "emoji": "🌸", "name": "Японская школа",
        "desc": "Лёгкие, быстрые и манёвренные машины; броня слабее, но подвижность высокая.",
        "traits": {"cost": 0.95, "armor": 0.85, "firepower": 0.98, "speed": 1.18, "reliability": 1.00, "effect": 1.0},
        "models": {"light": "Ha-Go", "medium": "Chi-Ha", "heavy": "Chi-To", "mbt": "Type 10"},
        "special": {"name": "Лёгкие моторы", "min_year": 1930,
                    "desc": "Облегчённая ходовая и моторы повышают скорость.", "traits": {"speed": 1.10}},
    },
    "israeli": {
        "emoji": "✡️", "name": "Израильская школа",
        "desc": "Глубокая модернизация и активная защита; дорогие, но очень живучие машины.",
        "traits": {"cost": 1.20, "armor": 1.15, "firepower": 1.05, "speed": 1.00, "reliability": 1.05, "effect": 1.0},
        "models": {"light": "PT-76", "medium": "Super Sherman", "heavy": "Sho't", "mbt": "Merkava"},
        "special": {"name": "Активная защита", "min_year": 1980,
                    "desc": "Комплексы активной защиты повышают живучесть и эффект.", "traits": {"armor": 1.10, "effect": 1.10}},
    },
}
SCHOOL_BY_ISO = {
    "RUS": "soviet", "BLR": "soviet", "KAZ": "soviet", "UKR": "ukrainian",
    "DEU": "german", "USA": "american", "GBR": "british", "FRA": "french",
    "CHN": "chinese", "JPN": "japanese", "ISR": "israeli",
}


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso or "—")


def _rp_year() -> int:
    try:
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def _load() -> dict:
    raw = world._load(KEY, {})
    return raw if isinstance(raw, dict) else {}


def _state(iso: str) -> dict:
    st = _load().get(iso) or {}
    if not isinstance(st, dict):
        st = {}
    if not isinstance(st.get("tanks"), list):
        st["tanks"] = []
    try:
        st["next_id"] = max(1, int(st.get("next_id") or 1))
    except (TypeError, ValueError):
        st["next_id"] = 1
    return st


def _write(iso: str, st: dict):
    data = _load()
    data[iso] = st
    db.set_setting(KEY, json.dumps(data, ensure_ascii=False))


def _trait_text(traits: dict) -> str:
    parts = []
    for key, label in TRAIT_LABELS.items():
        try:
            val = float((traits or {}).get(key, 1.0))
        except (TypeError, ValueError):
            val = 1.0
        delta = (val - 1.0) * 100.0
        if abs(delta) >= 0.5:
            sign = "−" if delta < 0 else "+"
            parts.append(f"{label} {sign}{abs(delta):.0f}%")
    return ", ".join(parts) or "без выраженных бонусов"


def _national_school(iso: str) -> dict:
    """Национальная школа для страны без готового шаблона: уникальные множители."""
    key = iso.upper()
    seed = sum((i + 1) * ord(ch) for i, ch in enumerate(key)) or 1
    r = (seed % 11) - 5
    exp = min(5, projects._base_exp(iso, "armor")) if iso else 0
    cost = round(max(0.78, min(1.22, 0.98 - 0.025 * exp + r * 0.01)), 2)
    armor = round(max(0.85, min(1.20, 0.94 + 0.035 * exp + ((r * 3) % 11 - 5) * 0.01)), 2)
    fire = round(max(0.85, min(1.20, 0.96 + 0.030 * exp + ((r * 7) % 11 - 5) * 0.01)), 2)
    speed = round(max(0.88, min(1.16, 1.00 + ((r * 5) % 11 - 5) * 0.01)), 2)
    rel = round(max(0.88, min(1.16, 0.97 + 0.020 * exp + ((r * 9) % 11 - 5) * 0.01)), 2)
    name = _name(iso)
    specials = (
        ("Национальная компоновка", "Собственные решения в броне и компоновке.", 1930, {"armor": 1.04, "speed": 1.04}),
        ("Национальный двигатель", "Свой двигатель и трансмиссия повышают надёжность.", 1930, {"reliability": 1.06, "speed": 1.05}),
        ("Национальная пушка", "Собственная танковая пушка повышает огневую мощь.", 1930, {"firepower": 1.06}),
        ("Национальная броня", "Своя броня и сварка корпуса повышают защиту.", 1930, {"armor": 1.06}),
    )
    sp_name, sp_desc, sp_year, sp_tr = specials[seed % len(specials)]
    return {
        "key": f"national:{key}", "emoji": "🏳", "name": f"{name} школа",
        "desc": f"Самостоятельная танковая школа {name}: свои конструкции, двигатели и подход к броне.",
        "traits": {"cost": cost, "armor": armor, "firepower": fire, "speed": speed,
                   "reliability": rel, "effect": 1.0},
        "models": {"light": f"{name}: лёгкий", "medium": f"{name}: средний",
                   "heavy": f"{name}: тяжёлый", "mbt": f"{name}: ОБТ"},
        "special": {"name": sp_name, "desc": sp_desc, "min_year": sp_year, "traits": dict(sp_tr)},
    }


def school_for(iso: str) -> dict:
    key = SCHOOL_BY_ISO.get((iso or "").upper())
    if key and key in SCHOOLS:
        return dict(SCHOOLS[key], key=key)
    return _national_school(iso or "")


def effective_traits(school: dict, year: int = None) -> tuple:
    """(итоговые множители, активна_ли_особая_технология)."""
    traits = dict((school or {}).get("traits") or {})
    special = (school or {}).get("special") or {}
    year = _rp_year() if year is None else year
    active = bool(special) and (not year or year >= int(special.get("min_year") or 0))
    if active:
        for k, v in (special.get("traits") or {}).items():
            traits[k] = float(traits.get(k, 1.0)) * float(v)
    return traits, active


async def _stats(iso: str) -> dict:
    try:
        return await experiments.country_stats(iso)
    except Exception:
        return {}


def reasons_for(iso: str, typ: str, stats: dict = None) -> list:
    spec = CLASSES.get(typ)
    if not spec:
        return ["неизвестный класс танка"]
    reasons = []
    year = _rp_year()
    min_year = spec.get("min_year")
    if year and min_year and year < min_year:
        reasons.append(f"технология появится в {min_year} году РП")
    min_gdp = spec.get("min_gdp")
    gdp = (stats or {}).get("gdp")
    if min_gdp and gdp and gdp < min_gdp:
        reasons.append(f"нужен ВВП ≥ {statebudget.usd(min_gdp)}")
    return reasons


def _apply_effect(iso: str, effect: dict):
    effect = effect or {}
    stab = int(effect.get("stability") or 0)
    tens = int(effect.get("tension") or 0)
    if stab or tens:
        db.bump_state(iso, stab, tens, 0)
    cs = world.cstate(iso)
    applied = world.apply_action(cs, {k: float(effect.get(k) or 0) for k in ("sec", "intel")
                                      if effect.get(k)})
    if applied:
        world.save_cstate(iso, cs)
    if tens:
        t = world.tension()
        world.bump(t, iso, tens)
        world.save_tension(t)
    try:
        economy.invalidate()
    except Exception:
        pass


def refresh(iso: str) -> dict:
    """Ввести в строй построенные танки. Вызывать через db.arun."""
    st = _state(iso)
    changed = False
    now = time.time()
    for tank in st.get("tanks") or []:
        if tank.get("status") == "building" and float(tank.get("finish") or 0) <= now:
            tank["status"] = "active"
            tank["commissioned"] = now
            if not tank.get("applied"):
                try:
                    _apply_effect(iso, tank.get("effect") or {})
                except Exception:
                    log.exception("Не удалось применить эффект танка %s", tank.get("name"))
                tank["applied"] = True
            changed = True
    if changed:
        _write(iso, st)
    return st


def base_draft(iso: str, typ: str, school: dict = None) -> dict:
    spec = CLASSES[typ]
    school = school or school_for(iso)
    return {"type": typ, "name": school.get("models", {}).get(typ) or spec["name"],
            "armor": spec["armor"], "gun": spec["gun"], "speed": spec["speed"]}


def _num_unit(low: str, pattern: str):
    m = re.search(pattern, low, re.I)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except (ValueError, IndexError):
        return None


def parse_custom(text: str, default_type: str = None):
    """Разобрать параметры танка из свободного текста. Возвращает (draft, error)."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if len(raw) < 2:
        return None, "Напиши параметры танка одним сообщением (тип, название, броня, орудие, скорость)."
    low = raw.lower().replace("ё", "е")
    typ = None
    for key, pat in (("mbt", r"\bобт\b|основн\w* боев|main battle|\bmbt\b"),
                     ("heavy", r"тяжел|heavy|\bтт\b"),
                     ("medium", r"средн|medium|\bст\b"),
                     ("light", r"легк|light|\bлт\b")):
        if re.search(pat, low, re.I):
            typ = key
            break
    if not typ:
        typ = default_type if default_type in CLASSES else "medium"
    spec = CLASSES[typ]
    armor = _num_unit(low, r"(?:брон\w*|armor)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(мм|mm)?")
    gun = _num_unit(low, r"(?:оруди\w*|пушк\w*|калибр\w*|gun)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(мм|mm)?")
    speed = _num_unit(low, r"(?:скорост\w*|speed)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(км/ч|km/h)?")
    armor = max(5.0, min(400.0, float(armor if armor is not None else spec["armor"])))
    gun = max(20.0, min(200.0, float(gun if gun is not None else spec["gun"])))
    speed = max(10.0, min(90.0, float(speed if speed is not None else spec["speed"])))
    m = re.search(r"(?:назван\w*|имя|name)\s*[:\-—]?\s*([^\n,;]+)", raw, re.I)
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip(" \"«»'")[:48]
    else:
        mq = re.search(r"[«\"']([^»\"']{2,48})[»\"']", raw)
        name = mq.group(1).strip() if mq else spec["name"]
    return {"type": typ, "name": name or spec["name"], "armor": round(armor, 1),
            "gun": round(gun, 1), "speed": round(speed, 1)}, None


async def estimate(iso: str, draft: dict, stats: dict = None, state: dict = None) -> dict:
    """Пересчитать цену/срок/эффект танка с учётом национальной школы и параметров."""
    typ = (draft or {}).get("type") if (draft or {}).get("type") in CLASSES else "medium"
    spec = CLASSES[typ]
    school = school_for(iso)
    traits, special_active = effective_traits(school)
    try:
        armor = max(5.0, min(400.0, float((draft or {}).get("armor") or spec["armor"])))
    except (TypeError, ValueError):
        armor = float(spec["armor"])
    try:
        gun = max(20.0, min(200.0, float((draft or {}).get("gun") or spec["gun"])))
    except (TypeError, ValueError):
        gun = float(spec["gun"])
    try:
        speed = max(10.0, min(90.0, float((draft or {}).get("speed") or spec["speed"])))
    except (TypeError, ValueError):
        speed = float(spec["speed"])
    name = str((draft or {}).get("name") or base_draft(iso, typ, school)["name"]).strip()[:48]
    school_armor = armor * float(traits.get("armor", 1.0))
    school_gun = gun * float(traits.get("firepower", 1.0))
    school_speed = speed * float(traits.get("speed", 1.0))
    reliability = float(traits.get("reliability", 1.0))
    if stats is None:
        stats = await _stats(iso)
    gdp = (stats or {}).get("gdp")
    own_exp = min(2, sum(1 for t in ((state or {}).get("tanks") or [])
                         if t.get("status") in ("active", "building")))
    armor_f = max(0.50, min(2.5, (armor / float(spec["armor"])) ** 0.60))
    gun_f = max(0.50, min(2.5, (gun / float(spec["gun"])) ** 0.50))
    speed_f = max(0.50, min(1.8, (speed / float(spec["speed"])) ** 0.50))
    base_adj = spec["cost"] * armor_f * gun_f * speed_f * float(traits.get("cost", 1.0))
    price = await projects.country_price(iso, base_adj, "armor", gdp=gdp, extra_exp=own_exp)
    cost = price["cost"]
    hours = (float(spec["hours"]) * (0.55 + 0.45 * armor_f) * (0.80 + 0.20 * gun_f)
             * (0.90 + 0.10 * speed_f) * (1.0 + max(0.0, 1.0 - reliability) * 0.8))
    hours = max(1.0, min(120.0, round(hours * 2.0) / 2.0))
    eff_scale = ((0.65 + 0.35 * min(2.5, armor_f ** 0.5)) * (0.75 + 0.25 * min(2.5, gun_f ** 0.5))
                 * (0.95 + 0.05 * speed_f) * float(traits.get("effect", 1.0)))
    eff_scale = max(0.5, min(2.6, eff_scale))
    effect = {}
    for k, v in (spec.get("effect") or {}).items():
        if v:
            effect[k] = max(1, int(round(float(v) * eff_scale)))
    return {"type": typ, "name": name or spec["name"], "armor": armor, "gun": gun, "speed": speed,
            "school_armor": school_armor, "school_gun": school_gun, "school_speed": school_speed,
            "reliability": reliability, "base_cost": base_adj, "cost": cost, "hours": hours,
            "effect": effect, "exp": price["exp"], "gdp": price["gdp"],
            "gdp_factor": price["gdp_factor"], "risk": price["risk"],
            "tension": price["tension"], "war": price["war"],
            "school": school, "traits": traits, "special_active": special_active,
            "armor_f": armor_f, "gun_f": gun_f, "speed_f": speed_f}


def _num_fmt(v) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = 0.0
    if abs(x - round(x)) > 0.05:
        return f"{x:,.1f}".rstrip("0").rstrip(".").replace(",", " ")
    return f"{int(round(x)):,}".replace(",", " ")


def _effect_text(effect: dict) -> str:
    parts = [f"{int(v):+d} {EFFECT_LABELS.get(k, k)}" for k, v in (effect or {}).items() if v]
    return ", ".join(parts) or "без прямого эффекта"


def format_draft(iso: str, est: dict) -> str:
    spec = CLASSES.get(est["type"]) or CLASSES["medium"]
    school = est.get("school") or school_for(iso)
    special = school.get("special") or {}
    sp_line = ""
    if special:
        status = "✅ активна" if est.get("special_active") else f"🔒 с {special.get('min_year')} года РП"
        sp_line = f"\n✨ <b>Особая технология:</b> {esc(special.get('name') or '—')} — {esc(special.get('desc') or '')} <i>({status})</i>"
    gdp_line = f"ВВП: {statebudget.usd(est['gdp'])}" if est.get("gdp") else "ВВП: нет данных"
    return (
        f"{school.get('emoji', '🏳')} <b>{esc(school.get('name') or 'Танковая школа')}</b>\n"
        f"<i>{esc(school.get('desc') or '')}</i>\n"
        f"🛠 <b>Школа:</b> {esc(_trait_text(est.get('traits') or {}))}{sp_line}\n\n"
        f"{spec['emoji']} <b>{esc(est['name'])}</b> · <b>{esc(spec['name'])}</b>\n"
        f"{esc(spec['desc'])}\n\n"
        f"🛡 Броня: <b>{_num_fmt(est['school_armor'])} мм</b> · "
        f"🎯 Орудие: <b>{_num_fmt(est['school_gun'])} мм</b> · "
        f"💨 Скорость: <b>{_num_fmt(est['school_speed'])} км/ч</b> · "
        f"🔧 Надёжность: <b>{est['reliability'] * 100:.0f}%</b>\n\n"
        f"💰 <b>Цена:</b> <b>{statebudget.usd(est['cost'])}</b>\n"
        f"⏳ <b>Постройка:</b> ~{est['hours']:.1f} ч\n"
        f"📈 <b>Эффект после ввода в строй:</b> {esc(_effect_text(est['effect']))}\n"
        f"🏭 Опыт в бронетехнике: <b>{est['exp']}/5</b> · {gdp_line} · 🌡 {est['tension']:.0f}/100"
        + (" · ⚔️ война" if est.get("war") else "") + "\n\n"
        f"<i>Цена: параметры ×{est['armor_f']:.2f}/{est['gun_f']:.2f}/{est['speed_f']:.2f}, "
        f"школа и ВВП ×{est['gdp_factor']:.2f}, опыт −{est['exp'] * 10}%, риск +{est['risk'] * 100:.0f}%.</i>"
    )


async def start_tank(iso: str, draft: dict, stats: dict = None):
    """Оплатить и заложить танк. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    typ = (draft or {}).get("type") if (draft or {}).get("type") in CLASSES else "medium"
    if stats is None:
        stats = await _stats(iso)
    reasons = reasons_for(iso, typ, stats)
    if reasons:
        return False, "Танк недоступен: " + "; ".join(reasons) + "."
    tanks_now = st.get("tanks") or []
    if len(tanks_now) >= MAX_TANKS:
        return False, "Достигнут лимит танковых проектов."
    est = await estimate(iso, draft, stats, st)
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, est["cost"])
    if not ok:
        return False, ((err or "В бюджете страны недостаточно средств.") +
                       f"\nНужно <b>{statebudget.usd(est['cost'])}</b>.")
    sid = f"t{int(st.get('next_id') or 1)}"
    st["next_id"] = int(st.get("next_id") or 1) + 1
    now = time.time()
    school = est.get("school") or school_for(iso)
    tank = {"id": sid, "type": est["type"], "name": est["name"], "armor": est["armor"],
            "gun": est["gun"], "speed": est["speed"], "school": school.get("key") or "national",
            "school_name": school.get("name") or "Национальная школа",
            "school_armor": est["school_armor"], "school_gun": est["school_gun"],
            "school_speed": est["school_speed"], "base_cost": est["base_cost"], "cost": est["cost"],
            "hours": est["hours"], "status": "building", "started": now,
            "finish": now + est["hours"] * 3600.0, "effect": dict(est["effect"]), "applied": False}
    tanks_now.append(tank)
    st["tanks"] = tanks_now[-MAX_TANKS:]
    _write(iso, st)
    spec = CLASSES[est["type"]]
    return True, (
        f"{spec['emoji']} <b>{esc(est['name'])}</b> — проект танка запущен!\n"
        f"Школа: <b>{esc(school.get('name') or '—')}</b> · класс: <b>{esc(spec['name'])}</b>\n"
        f"Броня: {_num_fmt(est['school_armor'])} мм · орудие: {_num_fmt(est['school_gun'])} мм · "
        f"скорость: {_num_fmt(est['school_speed'])} км/ч\n"
        f"💰 Оплачено: <b>{statebudget.usd(est['cost'])}</b> · ⏳ постройка ~{est['hours']:.1f} ч\n"
        f"📈 После ввода в строй: {esc(_effect_text(est['effect']))}\n"
        "Эффект применится автоматически после готовности."
    )


async def handle_custom_text(update, context, text: str, pending: dict):
    """Обработать сообщение с параметрами танка после кнопки «Свои параметры»."""
    msg = update.effective_message
    user = update.effective_user
    iso = world.mycountry(user.id) if user else None
    if not iso:
        await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    draft, err = parse_custom(text, (pending or {}).get("type"))
    if err:
        await safe_reply(msg, "❌ " + esc(err))
        return
    stats = await _stats(iso)
    st = await db.arun(refresh, iso)
    reasons = reasons_for(iso, draft.get("type"), stats)
    est = await estimate(iso, draft, stats, st)
    context.user_data["tank_draft"] = {"iso": iso, "draft": draft, "ts": time.time()}
    body = "🛡 <b>Предпросмотр танка</b>\n\n" + format_draft(iso, est)
    rows = []
    if reasons:
        body += "\n\n🚫 <b>Недоступно:</b> " + esc("; ".join(reasons))
        rows.append([B("✏️ Изменить параметры", callback_data=f"tnk:custom:{draft['type']}")])
    else:
        rows.append([B("🏗 Заложить танк", callback_data="tnk:build"),
                     B("✏️ Изменить", callback_data=f"tnk:custom:{draft['type']}")])
    rows.append([B("⬅️ К танкам", callback_data="tnk:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    await safe_reply(msg, body, reply_markup=M(rows))


async def home_view(iso: str):
    st = await db.arun(refresh, iso)
    stats = await _stats(iso)
    school = school_for(iso)
    traits, special_active = effective_traits(school)
    tanks = st.get("tanks") or []
    active = sum(1 for t in tanks if t.get("status") == "active")
    building = sum(1 for t in tanks if t.get("status") == "building")
    special = school.get("special") or {}
    sp_status = "✅ активна" if special_active else f"🔒 с {special.get('min_year')} года РП"
    lines = ["🛡 <b>ТАНКОВЫЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             f"{school.get('emoji', '🏳')} <b>{esc(school.get('name') or 'Танковая школа')}</b>",
             f"<i>{esc(school.get('desc') or '')}</i>",
             f"🛠 <b>Особенности:</b> {esc(_trait_text(traits))}",
             f"✨ <b>Особая технология:</b> {esc(special.get('name') or '—')} — {esc(special.get('desc') or '')} <i>({sp_status})</i>",
             "", f"В строю: <b>{active}</b> · строится: <b>{building}</b>", ""]
    if tanks:
        lines.append("<b>Твои танки:</b>")
        for tank in tanks[-8:]:
            if tank.get("status") == "building":
                left = max(0.0, float(tank.get("finish") or 0) - time.time())
                eta = f"~{left / 3600:.1f} ч" if left >= 3600 else f"~{max(1, int(left / 60))} мин"
                lines.append(f"  ⏳ {esc(tank.get('name') or '—')} — строится, {eta}")
            else:
                lines.append(f"  ✅ {esc(tank.get('name') or '—')} — {esc(_effect_text(tank.get('effect') or {}))}")
        lines.append("")
    lines += ["<b>Классы танков:</b>",
              "🔒 — технология ещё не появилась в эту эпоху. Выбери класс кнопкой или нажми "
              "«Собрать свой танк» — школа страны применит свои бонусы и штрафы.", ""]
    rows = []
    era = projects.era_factor()
    for key in CLASS_ORDER:
        spec = CLASSES[key]
        model = school.get("models", {}).get(key) or spec["name"]
        reasons = reasons_for(iso, key, stats)
        mark = "🔒 " if reasons else ""
        rows.append([B(f"{mark}{spec['emoji']} {model} · от {statebudget.usd(int(spec['cost'] * era))}",
                       callback_data=f"tnk:view:{key}")])
    rows.append([B("🛠 Собрать свой танк", callback_data="tnk:custom:any")])
    rows.append([B("🔄 Обновить", callback_data="tnk:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def detail_view(iso: str, key: str):
    if key not in CLASSES:
        return "❌ Неизвестный класс танка.", M([[B("⬅️ К танкам", callback_data="tnk:home")]])
    st = await db.arun(refresh, iso)
    stats = await _stats(iso)
    school = school_for(iso)
    draft = base_draft(iso, key, school)
    est = await estimate(iso, draft, stats, st)
    reasons = reasons_for(iso, key, stats)
    lines = [format_draft(iso, est), ""]
    if reasons:
        lines.append("🚫 <b>Недоступно:</b> " + esc("; ".join(reasons)))
    else:
        lines.append("✅ <b>Требования выполнены.</b>")
    lines.append("Можно заложить базовую машину или нажать «Свои параметры» — изменить броню, орудие, "
                 "скорость и название; школа страны пересчитает цену и характеристики.")
    rows = []
    if not reasons:
        rows.append([B("🏗 Заложить базовый", callback_data=f"tnk:start:{key}")])
    rows.append([B("✏️ Свои параметры", callback_data=f"tnk:custom:{key}")])
    rows.append([B("⬅️ К танкам", callback_data="tnk:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def _custom_prompt(update, context, iso: str, default_type: str):
    q = update.callback_query
    back = f"tnk:view:{default_type}" if default_type in CLASSES else "tnk:home"
    if getattr(q.message.chat, "type", "") != "private":
        await edit_html(q, "✏️ Свои параметры танка вводятся в <b>личке</b> с ботом — напиши ему туда.",
                        M([[B("⬅️ Назад", callback_data=back)]]))
        return
    context.user_data["pending_tank"] = {"type": default_type if default_type in CLASSES else "any",
                                         "ts": time.time(), "chat_id": q.message.chat.id}
    hint = (f"\nТип по умолчанию: <b>{esc(CLASSES[default_type]['name'])}</b>."
            if default_type in CLASSES else "")
    await edit_html(
        q,
        "✏️ <b>СВОИ ПАРАМЕТРЫ ТАНКА</b>\n\n"
        "Напиши одним сообщением, какой танк нужен. Можно указать:\n"
        "• класс: лёгкий, средний, тяжёлый или ОБТ;\n"
        "• название;\n"
        "• броню в мм;\n"
        "• калибр орудия в мм;\n"
        "• скорость в км/ч.\n\n"
        "Пример: <code>средний танк «Вихрь», броня 80 мм, орудие 100 мм, скорость 45 км/ч, "
        "название Вихрь</code>\n"
        "Национальная школа страны добавит свои сильные и слабые стороны, а цена и срок пересчитаются."
        + hint + "\n\n<i>Жду сообщение 10 минут.</i>",
        M([[B("⬅️ Назад", callback_data=back)]]),
    )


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
    action = parts[1] if len(parts) > 1 else "home"
    try:
        if action == "home":
            text, markup = await home_view(iso)
        elif action == "view":
            text, markup = await detail_view(iso, parts[2] if len(parts) > 2 else "")
        elif action == "custom":
            default_type = parts[2] if len(parts) > 2 and parts[2] in CLASSES else "any"
            await _custom_prompt(update, context, iso, default_type)
            return
        elif action == "start":
            key = parts[2] if len(parts) > 2 else ""
            if key not in CLASSES:
                text = "❌ Неизвестный класс танка."
                markup = M([[B("⬅️ К танкам", callback_data="tnk:home")]])
            else:
                ok, msg = await start_tank(iso, base_draft(iso, key))
                if ok:
                    await edit_html(q, "✅ " + msg, M([[B("🛡 Мои танки", callback_data="tnk:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("⬅️ К проекту", callback_data=f"tnk:view:{key}")],
                            [B("🛡 К танкам", callback_data="tnk:home")]])
        elif action == "build":
            wrap = context.user_data.get("tank_draft") or {}
            draft = wrap.get("draft") if isinstance(wrap, dict) and wrap.get("iso") == iso else None
            if not draft or time.time() - float(wrap.get("ts") or 0) > 1800:
                text = "⌛ Черновик танка устарел. Открой «Собрать свой танк» и введи параметры заново."
                markup = M([[B("✏️ Свои параметры", callback_data="tnk:custom:any")],
                            [B("⬅️ К танкам", callback_data="tnk:home")]])
            else:
                ok, msg = await start_tank(iso, draft)
                if ok:
                    context.user_data.pop("tank_draft", None)
                    await edit_html(q, "✅ " + msg, M([[B("🛡 Мои танки", callback_data="tnk:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("✏️ Изменить параметры", callback_data=f"tnk:custom:{draft.get('type') or 'any'}")],
                            [B("🛡 К танкам", callback_data="tnk:home")]])
        else:
            text, markup = await home_view(iso)
    except Exception:
        log.exception("Ошибка танковых проектов")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К танкам", callback_data="tnk:home")]])
    await edit_html(q, text, markup)


async def command(update, context):
    user = update.effective_user
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(update.effective_message,
                         "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    text, markup = await home_view(iso)
    await safe_reply(update.effective_message, text, reply_markup=markup)

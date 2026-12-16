"""
SHIPS.PY — флот страны: постройка кораблей, своя сборка и модернизация.

Открывается из /mycountry → «Флот и корабли» или командой /ships.
Можно заложить корабль одного из типов (катер, корвет, фрегат, эсминец,
крейсер, линкор, подлодка, атомная подлодка, авианосец, десантный корабль)
или собрать свой: задать водоизмещение, скорость, броню, вооружение и название
одним сообщением. Цена зависит от параметров, ВВП, опыта судостроения,
напряжённости и войны. Построенные корабли можно модернизировать.
"""
import json
import logging
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import economy
import experiments
import geo
import projects
import statebudget
import world
from rptime import get_rp_datetime
from textutils import esc, shorten
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)
KEY = "ships"
MAX_SHIPS = 40
MAX_LEVEL = 5

SHIP_TYPES = {
    "patrol": {
        "emoji": "🚤", "name": "Патрульный катер", "cost": 18_000_000, "hours": 1.5,
        "displacement": 150.0, "speed": 30.0, "armor": 10.0, "weapons": 2.0,
        "effect": {"sec": 1, "stability": 1}, "min_year": 1900, "min_gdp": 0,
        "desc": "Небольшой сторожевой катер для охраны берега и патрулирования.",
        "keywords": r"патруль|катер|сторожев\w*|patrol",
    },
    "corvette": {
        "emoji": "🛥", "name": "Корвет", "cost": 70_000_000, "hours": 3.0,
        "displacement": 1200.0, "speed": 28.0, "armor": 30.0, "weapons": 6.0,
        "effect": {"sec": 3, "stability": 1}, "min_year": 1900, "min_gdp": 5_000_000_000,
        "desc": "Компактный боевой корабль для ближней зоны и конвоев.",
        "keywords": r"корвет|corvette",
    },
    "frigate": {
        "emoji": "⚓", "name": "Фрегат", "cost": 180_000_000, "hours": 5.0,
        "displacement": 3500.0, "speed": 28.0, "armor": 50.0, "weapons": 12.0,
        "effect": {"sec": 5, "stability": 1}, "min_year": 1900, "min_gdp": 15_000_000_000,
        "desc": "Универсальный корабль сопровождения и дальней морской зоны.",
        "keywords": r"фрегат|frigate",
    },
    "destroyer": {
        "emoji": "🚢", "name": "Эсминец", "cost": 320_000_000, "hours": 7.0,
        "displacement": 5000.0, "speed": 32.0, "armor": 60.0, "weapons": 18.0,
        "effect": {"sec": 6, "stability": 1}, "min_year": 1900, "min_gdp": 35_000_000_000,
        "desc": "Быстрый многоцелевой корабль: удары, ПВО и охранение соединений.",
        "keywords": r"эсмин|эскадренн\w* минонос|destroyer",
    },
    "cruiser": {
        "emoji": "🛳", "name": "Крейсер", "cost": 650_000_000, "hours": 10.0,
        "displacement": 12000.0, "speed": 32.0, "armor": 100.0, "weapons": 30.0,
        "effect": {"sec": 8, "stability": 2}, "min_year": 1900, "min_gdp": 80_000_000_000,
        "desc": "Большой корабль для самостоятельных действий и прикрытия флота.",
        "keywords": r"крейсер|cruiser",
    },
    "battleship": {
        "emoji": "⚔️", "name": "Линкор", "cost": 950_000_000, "hours": 14.0,
        "displacement": 35000.0, "speed": 28.0, "armor": 250.0, "weapons": 50.0,
        "effect": {"sec": 10, "stability": 2, "tension": 1}, "min_year": 1900, "min_gdp": 150_000_000_000,
        "desc": "Тяжёлый линейный корабль: мощная броня и главный калибр.",
        "keywords": r"линкор|броненос|battleship",
    },
    "submarine": {
        "emoji": "🌊", "name": "Подводная лодка", "cost": 220_000_000, "hours": 6.0,
        "displacement": 1800.0, "speed": 20.0, "armor": 30.0, "weapons": 8.0,
        "effect": {"sec": 4, "intel": 3}, "min_year": 1900, "min_gdp": 8_000_000_000,
        "desc": "Скрытная подводная лодка для разведки и ударов по коммуникациям.",
        "keywords": r"подводн|субмарин|подлодк|submarine",
    },
    "nuclear_sub": {
        "emoji": "🔱", "name": "Атомная подводная лодка", "cost": 850_000_000, "hours": 14.0,
        "displacement": 7000.0, "speed": 30.0, "armor": 80.0, "weapons": 20.0,
        "effect": {"sec": 8, "intel": 5, "tension": 2}, "min_year": 1954, "min_gdp": 100_000_000_000,
        "desc": "Атомный подводный корабль с неограниченной дальностью и скрытностью.",
        "keywords": r"атомн\w*[^,.!?]{0,25}подводн|атомоход|ядерн\w*[^,.!?]{0,25}подводн|nuclear.?sub",
    },
    "carrier": {
        "emoji": "🛫", "name": "Авианосец", "cost": 1_250_000_000, "hours": 18.0,
        "displacement": 45000.0, "speed": 30.0, "armor": 120.0, "weapons": 40.0,
        "effect": {"sec": 11, "stability": 1, "tension": 2}, "min_year": 1918, "min_gdp": 250_000_000_000,
        "desc": "Плавающая авиабаза для проекции силы вдали от своих берегов.",
        "keywords": r"авианос|carrier",
    },
    "landing": {
        "emoji": "🪖", "name": "Десантный корабль", "cost": 110_000_000, "hours": 4.0,
        "displacement": 4000.0, "speed": 20.0, "armor": 40.0, "weapons": 4.0,
        "effect": {"sec": 3, "stability": 1, "intel": 1}, "min_year": 1900, "min_gdp": 8_000_000_000,
        "desc": "Корабль для переброски войск и высадки десанта.",
        "keywords": r"десантн|десант|landing",
    },
}
TYPE_ORDER = ("nuclear_sub", "carrier", "battleship", "cruiser", "destroyer",
              "frigate", "corvette", "submarine", "landing", "patrol")
EFFECT_LABELS = {"sec": "защита", "intel": "разведка", "stability": "стабильность",
                 "tension": "напряжённость"}


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso or "—")


def _load() -> dict:
    raw = world._load(KEY, {})
    return raw if isinstance(raw, dict) else {}


def _state(iso: str) -> dict:
    st = _load().get(iso) or {}
    if not isinstance(st, dict):
        st = {}
    if not isinstance(st.get("ships"), list):
        st["ships"] = []
    try:
        st["next_id"] = max(1, int(st.get("next_id") or 1))
    except (TypeError, ValueError):
        st["next_id"] = 1
    return st


def _write(iso: str, st: dict):
    data = _load()
    data[iso] = st
    db.set_setting(KEY, json.dumps(data, ensure_ascii=False))


def _effect_text(effect: dict) -> str:
    parts = []
    for key, label in EFFECT_LABELS.items():
        val = int((effect or {}).get(key) or 0)
        if val:
            parts.append(f"{val:+d} {label}")
    return ", ".join(parts) or "без прямого эффекта"


def _effect_at(base_effect: dict, level: int) -> dict:
    mult = 1.0 + 0.30 * max(0, int(level or 1) - 1)
    out = {}
    for key, val in (base_effect or {}).items():
        try:
            out[key] = max(1, int(round(float(val) * mult)))
        except (TypeError, ValueError):
            continue
    return out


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


async def _stats(iso: str) -> dict:
    try:
        return await experiments.country_stats(iso)
    except Exception:
        return {}


def reasons_for(iso: str, typ: str, stats: dict = None) -> list:
    spec = SHIP_TYPES.get(typ)
    if not spec:
        return ["неизвестный тип корабля"]
    reasons = []
    try:
        coastal = geo.is_coastal(iso)
    except Exception:
        coastal = True
    if not coastal:
        reasons.append("нужен выход к морю")
    try:
        year = int(get_rp_datetime().get("year") or 0)
    except Exception:
        year = 0
    min_year = spec.get("min_year")
    if year and min_year and year < min_year:
        reasons.append(f"технология появится в {min_year} году РП")
    min_gdp = spec.get("min_gdp")
    gdp = (stats or {}).get("gdp")
    if min_gdp and gdp and gdp < min_gdp:
        reasons.append(f"нужен ВВП ≥ {statebudget.usd(min_gdp)}")
    return reasons


def refresh(iso: str) -> dict:
    """Достроить корабли и завершить модернизацию. Вызывать через db.arun."""
    st = _state(iso)
    changed = False
    now = time.time()
    for ship in st.get("ships") or []:
        if ship.get("status") == "building" and float(ship.get("finish") or 0) <= now:
            ship["status"] = "active"
            ship["commissioned"] = now
            if not ship.get("applied"):
                try:
                    _apply_effect(iso, ship.get("effect") or {})
                except Exception:
                    log.exception("Не удалось применить эффект корабля %s", ship.get("name"))
                ship["applied"] = True
            changed = True
        refit = ship.get("refit")
        if isinstance(refit, dict) and float(refit.get("finish") or 0) <= now:
            new_level = min(MAX_LEVEL, int(refit.get("to_level") or int(ship.get("level") or 1) + 1))
            new_eff = _effect_at(ship.get("base_effect") or ship.get("effect") or {}, new_level)
            old_eff = ship.get("effect") or {}
            delta = {k: new_eff.get(k, 0) - old_eff.get(k, 0)
                     for k in set(new_eff) | set(old_eff) if new_eff.get(k, 0) != old_eff.get(k, 0)}
            if delta:
                try:
                    _apply_effect(iso, delta)
                except Exception:
                    log.exception("Не удалось применить модернизацию корабля %s", ship.get("name"))
            ship["level"] = new_level
            ship["effect"] = new_eff
            ship.pop("refit", None)
            changed = True
    if changed:
        _write(iso, st)
    return st


def base_draft(key: str) -> dict:
    spec = SHIP_TYPES[key]
    return {"type": key, "name": spec["name"], "displacement": spec["displacement"],
            "speed": spec["speed"], "armor": spec["armor"], "weapons": spec["weapons"]}


def _num_unit(low: str, pattern: str):
    m = re.search(pattern, low, re.I)
    if not m:
        return None, ""
    try:
        val = float(m.group(1).replace(",", "."))
    except (ValueError, IndexError):
        return None, ""
    unit = ""
    try:
        unit = (m.group(2) or "").lower()
    except (IndexError, AttributeError):
        unit = ""
    return val, unit


def parse_custom(text: str, default_type: str = None):
    """Разобрать параметры корабля из свободного текста. Возвращает (draft, error)."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if len(raw) < 2:
        return None, "Напиши параметры корабля одним сообщением (тип, название, водоизмещение, скорость, броня, вооружение)."
    low = raw.lower().replace("ё", "е")
    typ = None
    for key in TYPE_ORDER:
        if re.search(SHIP_TYPES[key]["keywords"], low, re.I):
            typ = key
            break
    if not typ:
        typ = default_type if default_type in SHIP_TYPES else "frigate"
    spec = SHIP_TYPES[typ]

    disp, unit = _num_unit(
        low,
        r"(?:водоизмещен\w*|водоизм\w*|тоннаж\w*|displacement)\s*(?:[:=]|—|-)?\s*"
        r"(\d+(?:[.,]\d+)?)\s*(т(?:онн\w*)?|кг|kg|kt)?",
    )
    if disp is None:
        disp, unit = _num_unit(low, r"(\d+(?:[.,]\d+)?)\s*(т(?:онн\w*)?|кг|kg|kt)\b")
    if disp is not None:
        if unit in ("кг", "kg"):
            disp /= 1000.0
        elif unit == "kt":
            disp *= 1000.0
    disp = max(50.0, min(120_000.0, float(disp if disp is not None else spec["displacement"])))

    spd, spd_unit = _num_unit(
        low,
        r"(?:скорост\w*|speed)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(узл\w*|узел\w*|kn|км/ч|km/h)?",
    )
    if spd is not None and spd_unit in ("км/ч", "km/h"):
        spd /= 1.852
    spd = max(5.0, min(45.0, float(spd if spd is not None else spec["speed"])))

    arm, _au = _num_unit(low, r"(?:брон\w*|armor)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(мм|mm)?")
    if arm is None:
        if re.search(r"тяж\w* брон|броня тяж", low):
            arm = 180.0
        elif re.search(r"средн\w* брон|броня сред", low):
            arm = 80.0
        elif re.search(r"легк\w* брон|броня легк", low):
            arm = 25.0
    arm = max(0.0, min(500.0, float(arm if arm is not None else spec["armor"])))

    wpn, _wu = _num_unit(
        low,
        r"(?:вооружен\w*|оруди\w*|орудий|ракет\w*|самолет\w*|самолёт\w*|авиакрыл\w*|weapons?|armament)"
        r"\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)",
    )
    wpn = max(1.0, min(200.0, float(wpn if wpn is not None else spec["weapons"])))

    m = re.search(r"(?:назван\w*|имя|name)\s*[:\-—]?\s*([^\n,;]+)", raw, re.I)
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip(" \"«»'")[:48]
    else:
        mq = re.search(r"[«\"']([^»\"']{2,48})[»\"']", raw)
        name = mq.group(1).strip() if mq else spec["name"]
    return {"type": typ, "name": name or spec["name"], "displacement": round(disp, 1),
            "speed": round(spd, 1), "armor": round(arm, 1), "weapons": round(wpn, 1)}, None


async def estimate(iso: str, draft: dict, stats: dict = None, state: dict = None) -> dict:
    """Пересчитать цену, срок и эффект корабля по параметрам и стране."""
    typ = (draft or {}).get("type") if (draft or {}).get("type") in SHIP_TYPES else "frigate"
    spec = SHIP_TYPES[typ]
    try:
        disp = max(50.0, min(120_000.0, float((draft or {}).get("displacement") or spec["displacement"])))
    except (TypeError, ValueError):
        disp = float(spec["displacement"])
    try:
        spd = max(5.0, min(45.0, float((draft or {}).get("speed") or spec["speed"])))
    except (TypeError, ValueError):
        spd = float(spec["speed"])
    try:
        raw_arm = (draft or {}).get("armor")
        arm = max(0.0, min(500.0, float(raw_arm if raw_arm is not None else spec["armor"])))
    except (TypeError, ValueError):
        arm = float(spec["armor"])
    try:
        wpn = max(1.0, min(200.0, float((draft or {}).get("weapons") or spec["weapons"])))
    except (TypeError, ValueError):
        wpn = float(spec["weapons"])
    name = str((draft or {}).get("name") or spec["name"]).strip()[:48] or spec["name"]
    if stats is None:
        stats = await _stats(iso)
    gdp = (stats or {}).get("gdp")
    ships_now = (state or {}).get("ships") or []
    own_exp = min(2, sum(1 for s in ships_now if s.get("status") in ("active", "building")))
    disp_f = max(0.40, min(4.0, (disp / float(spec["displacement"])) ** 0.55))
    speed_f = max(0.70, min(1.60, (spd / float(spec["speed"])) ** 0.70))
    armor_f = 1.0 + min(2.0, arm / 200.0)
    weapon_f = max(0.60, min(2.5, 1.0 + (wpn / float(spec["weapons"]) - 1.0) * 0.25))
    base_adj = float(spec["cost"]) * disp_f * speed_f * armor_f * weapon_f
    price = await projects.country_price(iso, base_adj, "shipbuilding", gdp=gdp, extra_exp=own_exp)
    cost = price["cost"]
    hours = (float(spec["hours"]) * (0.55 + 0.45 * disp_f) * (0.85 + 0.15 * weapon_f)
             * (1.0 + arm / 400.0) * (0.90 + 0.10 * speed_f))
    hours = max(1.0, min(120.0, round(hours * 2.0) / 2.0))
    eff_scale = ((0.65 + 0.35 * min(2.5, disp_f ** 0.5)) * (0.75 + 0.25 * min(2.5, weapon_f ** 0.5))
                 * (1.0 + min(1.0, arm / 300.0) * 0.25) * (0.95 + 0.05 * speed_f))
    eff_scale = max(0.5, min(2.6, eff_scale))
    effect = {}
    for k, v in (spec.get("effect") or {}).items():
        if v:
            effect[k] = max(1, int(round(float(v) * eff_scale)))
    return {"type": typ, "name": name, "displacement": disp, "speed": spd, "armor": arm,
            "weapons": wpn, "base_cost": base_adj, "cost": cost, "hours": hours, "effect": effect,
            "exp": price["exp"], "gdp": price["gdp"], "gdp_factor": price["gdp_factor"],
            "risk": price["risk"], "tension": price["tension"], "war": price["war"],
            "disp_f": disp_f, "speed_f": speed_f, "armor_f": armor_f, "weapon_f": weapon_f}


def _num_fmt(v: float) -> str:
    try:
        x = float(v)
    except (TypeError, ValueError):
        x = 0.0
    if abs(x - round(x)) > 0.05:
        return f"{x:,.1f}".rstrip("0").rstrip(".").replace(",", " ")
    return f"{int(round(x)):,}".replace(",", " ")


def format_draft(iso: str, est: dict) -> str:
    spec = SHIP_TYPES.get(est["type"]) or SHIP_TYPES["frigate"]
    gdp_line = f"ВВП: {statebudget.usd(est['gdp'])}" if est.get("gdp") else "ВВП: нет данных"
    return (
        f"{spec['emoji']} <b>{esc(est['name'])}</b>\n\n"
        f"{esc(spec['desc'])}\n\n"
        f"Тип: <b>{esc(spec['name'])}</b>\n"
        f"Водоизмещение: <b>{_num_fmt(est['displacement'])} т</b> · скорость: <b>{_num_fmt(est['speed'])} узл.</b>\n"
        f"Броня: <b>{_num_fmt(est['armor'])} мм</b> · вооружение/авиакрыло: <b>{_num_fmt(est['weapons'])}</b>\n\n"
        f"💰 <b>Цена:</b> <b>{statebudget.usd(est['cost'])}</b>\n"
        f"⏳ <b>Постройка:</b> ~{est['hours']:.1f} ч\n"
        f"📈 <b>Эффект после ввода в строй:</b> {esc(_effect_text(est['effect']))}\n"
        f"🛠 Опыт судостроения: <b>{est['exp']}/5</b> · {gdp_line} · 🌡 {est['tension']:.0f}/100"
        + (" · ⚔️ война" if est.get("war") else "") + "\n\n"
        f"<i>Цена зависит от параметров и страны: водоизмещение ×{est['disp_f']:.2f}, "
        f"скорость ×{est['speed_f']:.2f}, броня ×{est['armor_f']:.2f}, вооружение ×{est['weapon_f']:.2f}, "
        f"ВВП ×{est['gdp_factor']:.2f}, опыт −{est['exp'] * 10}%, риск +{est['risk'] * 100:.0f}%.</i>"
    )


async def start_ship(iso: str, draft: dict, stats: dict = None):
    """Оплатить и заложить корабль. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    typ = (draft or {}).get("type") if (draft or {}).get("type") in SHIP_TYPES else "frigate"
    if stats is None:
        stats = await _stats(iso)
    reasons = reasons_for(iso, typ, stats)
    if reasons:
        return False, "Корабль недоступен: " + "; ".join(reasons) + "."
    ships_now = st.get("ships") or []
    if len(ships_now) >= MAX_SHIPS:
        return False, "Достигнут лимит кораблей флота."
    est = await estimate(iso, draft, stats, st)
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, est["cost"])
    if not ok:
        return False, ((err or "В бюджете страны недостаточно средств.") +
                       f"\nНужно <b>{statebudget.usd(est['cost'])}</b>.")
    sid = f"sh{int(st.get('next_id') or 1)}"
    st["next_id"] = int(st.get("next_id") or 1) + 1
    now = time.time()
    ship = {"id": sid, "type": est["type"], "name": est["name"],
            "displacement": est["displacement"], "speed": est["speed"], "armor": est["armor"],
            "weapons": est["weapons"], "base_cost": est["base_cost"], "cost": est["cost"],
            "hours": est["hours"], "status": "building", "started": now,
            "finish": now + est["hours"] * 3600.0, "level": 1,
            "base_effect": dict(est["effect"]), "effect": dict(est["effect"]), "applied": False}
    ships_now.append(ship)
    st["ships"] = ships_now[-MAX_SHIPS:]
    _write(iso, st)
    spec = SHIP_TYPES[est["type"]]
    return True, (
        f"{spec['emoji']} <b>{esc(est['name'])}</b> — заложен на верфи!\n"
        f"Тип: <b>{esc(spec['name'])}</b> · {_num_fmt(est['displacement'])} т · "
        f"{_num_fmt(est['speed'])} узл. · броня {_num_fmt(est['armor'])} мм · вооружение {_num_fmt(est['weapons'])}\n"
        f"💰 Оплачено: <b>{statebudget.usd(est['cost'])}</b> · ⏳ постройка ~{est['hours']:.1f} ч\n"
        f"📈 После ввода в строй: {esc(_effect_text(est['effect']))}\n"
        "После постройки корабль можно модернизировать."
    )


async def upgrade_cost(iso: str, ship: dict, stats: dict = None) -> dict:
    level = max(1, int(ship.get("level") or 1))
    base = float(ship.get("base_cost") or ship.get("cost") or 0.0) * (0.20 + 0.08 * level)
    if stats is None:
        stats = await _stats(iso)
    price = await projects.country_price(iso, base, "shipbuilding", gdp=(stats or {}).get("gdp"))
    hours = (float(ship.get("hours") or 4.0) * (0.25 + 0.06 * level))
    hours = max(1.0, min(48.0, round(hours * 2.0) / 2.0))
    return {"cost": price["cost"], "hours": hours, "price": price}


async def upgrade_ship(iso: str, sid: str):
    """Начать модернизацию активного корабля. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    ship = next((s for s in st.get("ships") or [] if str(s.get("id")) == str(sid)), None)
    if not ship:
        return False, "Корабль не найден."
    if ship.get("status") != "active":
        return False, "Корабль ещё строится — модернизация будет доступна после ввода в строй."
    if ship.get("refit"):
        return False, "Этот корабль уже проходит модернизацию."
    level = int(ship.get("level") or 1)
    if level >= MAX_LEVEL:
        return False, f"Достигнут максимальный уровень модернизации ({MAX_LEVEL})."
    stats = await _stats(iso)
    up = await upgrade_cost(iso, ship, stats)
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, up["cost"])
    if not ok:
        return False, ((err or "В бюджете страны недостаточно средств.") +
                       f"\nНужно <b>{statebudget.usd(up['cost'])}</b>.")
    now = time.time()
    ship["refit"] = {"started": now, "finish": now + up["hours"] * 3600.0,
                     "cost": up["cost"], "hours": up["hours"], "to_level": level + 1}
    _write(iso, st)
    spec = SHIP_TYPES.get(ship.get("type")) or SHIP_TYPES["frigate"]
    return True, (
        f"🔧 <b>Модернизация началась:</b> {spec['emoji']} {esc(ship.get('name') or '—')}\n"
        f"Уровень: <b>{level} → {level + 1}</b> · оплачено {statebudget.usd(up['cost'])}\n"
        f"⏳ Срок: ~{up['hours']:.1f} ч. Эффект корабля вырастет после завершения."
    )


async def handle_custom_text(update, context, text: str, pending: dict):
    """Обработать сообщение с параметрами корабля после кнопки «Свои параметры»."""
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
    context.user_data["ship_draft"] = {"iso": iso, "draft": draft, "ts": time.time()}
    body = "🚢 <b>Предпросмотр корабля</b>\n\n" + format_draft(iso, est)
    rows = []
    if reasons:
        body += "\n\n🚫 <b>Недоступно:</b> " + esc("; ".join(reasons))
        rows.append([B("✏️ Изменить параметры", callback_data=f"shp:custom:{draft['type']}")])
    else:
        rows.append([B("🏗 Заложить корабль", callback_data="shp:build"),
                     B("✏️ Изменить", callback_data=f"shp:custom:{draft['type']}")])
    rows.append([B("⬅️ К кораблям", callback_data="shp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    await safe_reply(msg, body, reply_markup=M(rows))


def _eta_text(target_ts) -> str:
    left = max(0.0, float(target_ts or 0) - time.time())
    if left >= 3600:
        return f"~{left / 3600:.1f} ч"
    return f"~{max(1, int(left / 60))} мин"


def _ship_state_text(ship: dict) -> str:
    if ship.get("status") == "building":
        return f"строится, осталось {_eta_text(ship.get('finish'))}"
    refit = ship.get("refit")
    if isinstance(refit, dict):
        return f"модернизация до ур.{int(refit.get('to_level') or 0)}, осталось {_eta_text(refit.get('finish'))}"
    return f"в строю · ур.{int(ship.get('level') or 1)}/{MAX_LEVEL}"


async def home_view(iso: str):
    st = await db.arun(refresh, iso)
    stats = await _stats(iso)
    ships = st.get("ships") or []
    active = sum(1 for s in ships if s.get("status") == "active" and not s.get("refit"))
    building = sum(1 for s in ships if s.get("status") == "building")
    refitting = sum(1 for s in ships if s.get("refit"))
    lines = ["🚢 <b>ФЛОТ И КОРАБЛИ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             f"В строю: <b>{active}</b> · строится: <b>{building}</b> · модернизируется: <b>{refitting}</b>", ""]
    if ships:
        lines.append("<b>Твои корабли:</b>")
        for ship in ships[-8:]:
            spec = SHIP_TYPES.get(ship.get("type")) or {}
            lines.append(f"  {spec.get('emoji', '🚢')} {esc(ship.get('name') or '—')} — {esc(_ship_state_text(ship))}")
        lines.append("")
    lines += ["<b>Типы кораблей:</b>",
              "Выбери тип кнопкой или нажми «Собрать свой корабль» — можно задать водоизмещение, "
              "скорость, броню, вооружение и название, а цена пересчитается.", ""]
    rows = []
    for ship in ships[-8:]:
        spec = SHIP_TYPES.get(ship.get("type")) or {}
        rows.append([B(f"{spec.get('emoji', '🚢')} {ship.get('name') or '—'} · {_ship_state_text(ship)[:22]}",
                       callback_data=f"shp:ship:{ship.get('id')}")])
    era = projects.era_factor()
    for key, spec in SHIP_TYPES.items():
        reasons = reasons_for(iso, key, stats)
        mark = "🔒 " if reasons else ""
        rows.append([B(f"{mark}{spec['emoji']} {spec['name']} · от {statebudget.usd(int(spec['cost'] * era))}",
                       callback_data=f"shp:view:{key}")])
    rows.append([B("🛠 Собрать свой корабль", callback_data="shp:custom:any")])
    rows.append([B("🔄 Обновить", callback_data="shp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def detail_view(iso: str, key: str):
    if key not in SHIP_TYPES:
        return "❌ Неизвестный тип корабля.", M([[B("⬅️ К кораблям", callback_data="shp:home")]])
    st = await db.arun(refresh, iso)
    stats = await _stats(iso)
    draft = base_draft(key)
    est = await estimate(iso, draft, stats, st)
    reasons = reasons_for(iso, key, stats)
    lines = [format_draft(iso, est), ""]
    if reasons:
        lines.append("🚫 <b>Недоступно:</b> " + esc("; ".join(reasons)))
    else:
        lines.append("✅ <b>Требования выполнены.</b>")
    lines.append("Можно заложить базовый корабль или нажать «Свои параметры» — изменить характеристики; "
                 "цена и срок пересчитаются.")
    rows = []
    if not reasons:
        rows.append([B("🏗 Заложить базовый", callback_data=f"shp:start:{key}")])
    rows.append([B("✏️ Свои параметры", callback_data=f"shp:custom:{key}")])
    rows.append([B("⬅️ К кораблям", callback_data="shp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def ship_view(iso: str, sid: str):
    st = await db.arun(refresh, iso)
    ship = next((s for s in st.get("ships") or [] if str(s.get("id")) == str(sid)), None)
    if not ship:
        return "❌ Корабль не найден.", M([[B("⬅️ К кораблям", callback_data="shp:home")]])
    spec = SHIP_TYPES.get(ship.get("type")) or SHIP_TYPES["frigate"]
    level = int(ship.get("level") or 1)
    lines = [f"{spec['emoji']} <b>{esc(ship.get('name') or '—')}</b>",
             f"Тип: <b>{esc(spec['name'])}</b> · уровень модернизации: <b>{level}/{MAX_LEVEL}</b>", "",
             f"Водоизмещение: <b>{_num_fmt(ship.get('displacement'))} т</b> · "
             f"скорость: <b>{_num_fmt(ship.get('speed'))} узл.</b>",
             f"Броня: <b>{_num_fmt(ship.get('armor'))} мм</b> · "
             f"вооружение/авиакрыло: <b>{_num_fmt(ship.get('weapons'))}</b>",
             f"📈 Эффект: <b>{esc(_effect_text(ship.get('effect') or {}))}</b>",
             f"Статус: <b>{esc(_ship_state_text(ship))}</b>", ""]
    rows = []
    if ship.get("status") == "active" and not ship.get("refit"):
        if level < MAX_LEVEL:
            stats = await _stats(iso)
            up = await upgrade_cost(iso, ship, stats)
            next_eff = _effect_at(ship.get("base_effect") or ship.get("effect") or {}, level + 1)
            lines += [f"🔧 Следующая модернизация: <b>{statebudget.usd(up['cost'])}</b> · ~{up['hours']:.1f} ч",
                      f"Будет эффект: <b>{esc(_effect_text(next_eff))}</b>", ""]
            rows.append([B(f"🔧 Модернизировать · {statebudget.usd(up['cost'])} · {up['hours']:.1f}ч",
                           callback_data=f"shp:up:{ship.get('id')}")])
        else:
            lines.append("<i>Корабль прошёл максимальную модернизацию.</i>")
    elif ship.get("status") == "building":
        lines.append(f"<i>Корабль ещё на верфи. После постройки станет доступен для модернизации.</i>")
    elif ship.get("refit"):
        lines.append("<i>Идёт модернизация — характеристики улучшатся после завершения.</i>")
    rows.append([B("🔄 Обновить", callback_data=f"shp:ship:{ship.get('id')}"),
                 B("⬅️ К кораблям", callback_data="shp:home")])
    rows.append([B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def _custom_prompt(update, context, iso: str, default_type: str):
    q = update.callback_query
    back = f"shp:view:{default_type}" if default_type in SHIP_TYPES else "shp:home"
    if getattr(q.message.chat, "type", "") != "private":
        await edit_html(q, "✏️ Свои параметры корабля вводятся в <b>личке</b> с ботом — напиши ему туда.",
                        M([[B("⬅️ Назад", callback_data=back)]]))
        return
    context.user_data["pending_ship"] = {"type": default_type if default_type in SHIP_TYPES else "any",
                                         "ts": time.time(), "chat_id": q.message.chat.id}
    hint = f"\nТип по умолчанию: <b>{esc(SHIP_TYPES[default_type]['name'])}</b>." if default_type in SHIP_TYPES else ""
    await edit_html(
        q,
        "✏️ <b>СВОИ ПАРАМЕТРЫ КОРАБЛЯ</b>\n\n"
        "Напиши одним сообщением, какой корабль построить. Можно указать:\n"
        "• тип: катер, корвет, фрегат, эсминец, крейсер, линкор, подлодка, атомная подлодка, авианосец, десантный;\n"
        "• название;\n"
        "• водоизмещение в тоннах;\n"
        "• скорость в узлах;\n"
        "• броню в мм;\n"
        "• вооружение / авиакрыло (число орудий, ракет или самолётов).\n\n"
        "Пример: <code>эсминец «Быстрый», водоизмещение 4200 т, скорость 36 узлов, броня 70 мм, "
        "вооружение 16, название Быстрый</code>\n"
        "Цена, срок и эффект пересчитаются от параметров, опыта судостроения, ВВП и обстановки."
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
            default_type = parts[2] if len(parts) > 2 and parts[2] in SHIP_TYPES else "any"
            await _custom_prompt(update, context, iso, default_type)
            return
        elif action == "start":
            key = parts[2] if len(parts) > 2 else ""
            if key not in SHIP_TYPES:
                text = "❌ Неизвестный тип корабля."
                markup = M([[B("⬅️ К кораблям", callback_data="shp:home")]])
            else:
                ok, msg = await start_ship(iso, base_draft(key))
                if ok:
                    await edit_html(q, "✅ " + msg, M([[B("🚢 Мои корабли", callback_data="shp:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("⬅️ К кораблю", callback_data=f"shp:view:{key}")],
                            [B("🚢 К кораблям", callback_data="shp:home")]])
        elif action == "build":
            wrap = context.user_data.get("ship_draft") or {}
            draft = wrap.get("draft") if isinstance(wrap, dict) and wrap.get("iso") == iso else None
            if not draft or time.time() - float(wrap.get("ts") or 0) > 1800:
                text = "⌛ Черновик корабля устарел. Открой «Собрать свой корабль» и введи параметры заново."
                markup = M([[B("✏️ Свои параметры", callback_data="shp:custom:any")],
                            [B("⬅️ К кораблям", callback_data="shp:home")]])
            else:
                ok, msg = await start_ship(iso, draft)
                if ok:
                    context.user_data.pop("ship_draft", None)
                    await edit_html(q, "✅ " + msg, M([[B("🚢 Мои корабли", callback_data="shp:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("✏️ Изменить параметры", callback_data=f"shp:custom:{draft.get('type') or 'any'}")],
                            [B("🚢 К кораблям", callback_data="shp:home")]])
        elif action == "ship":
            text, markup = await ship_view(iso, parts[2] if len(parts) > 2 else "")
        elif action == "up":
            sid = parts[2] if len(parts) > 2 else ""
            ok, msg = await upgrade_ship(iso, sid)
            if ok:
                await edit_html(q, "✅ " + msg, M([[B("🚢 К кораблю", callback_data=f"shp:ship:{sid}")],
                                                   [B("⬅️ К кораблям", callback_data="shp:home")]]))
                return
            text = "❌ " + msg
            markup = M([[B("⬅️ К кораблю", callback_data=f"shp:ship:{sid}")],
                        [B("🚢 К кораблям", callback_data="shp:home")]])
        else:
            text, markup = await home_view(iso)
    except Exception:
        log.exception("Ошибка флота и кораблей")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К кораблям", callback_data="shp:home")]])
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

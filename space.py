"""
SPACE.PY — космические проекты страны: спутники разных типов и свои параметры.

Экран открывается из /mycountry → «Космические проекты» или командой /space.
Игрок выбирает тип спутника, может задать свои массу, орбиту, полезную
нагрузку и название одним сообщением. Цена и срок считаются от параметров,
опыта страны в космосе, ВВП, напряжённости и войны. Проект оплачивается из
бюджета страны и после завершения даёт эффект.
"""
import json
import logging
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import economy
import projects
import statebudget
import world
from rptime import get_rp_datetime
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)
KEY = "space_projects"
MAX_SATS = 30

ORBITS = {
    "LEO": ("Низкая орбита (LEO)", 1.00, 0.90, 0.95),
    "SSO": ("Солнечно-синхронная (SSO)", 1.08, 0.95, 1.08),
    "MEO": ("Средняя орбита (MEO)", 1.25, 1.05, 1.15),
    "GEO": ("Геостационарная (GEO)", 1.55, 1.15, 1.25),
    "HEO": ("Высокоэллиптическая (HEO)", 1.40, 1.10, 1.20),
}

# key: эмодзи, название, базовая цена $, базовые часы, масса кг, нагрузка кг, орбита, эффект, описание, слова
SAT_TYPES = {
    "cubesat": {
        "emoji": "🧊", "name": "Микроспутник / CubeSat",
        "cost": 30_000_000, "hours": 3.0, "mass": 5.0, "payload": 2.0, "orbit": "LEO",
        "effect": {"intel": 2, "stability": 1},
        "desc": "Дешёвый малый спутник для связи, учёбы, съёмки и проверки технологий.",
        "keywords": r"cube|кубсат|микроспут|наноспут|малый спутник|учебн",
        "min_year": 1998,
    },
    "comm": {
        "emoji": "📡", "name": "Спутник связи",
        "cost": 180_000_000, "hours": 8.0, "mass": 1500.0, "payload": 120.0, "orbit": "GEO",
        "effect": {"stability": 2, "sec": 2},
        "desc": "Телекоммуникации, телевидение и устойчивая связь для страны и союзников.",
        "keywords": r"связ|телеком|коммуникац|broadband|comms",
        "min_year": 1958,
    },
    "nav": {
        "emoji": "🧭", "name": "Навигационный спутник",
        "cost": 260_000_000, "hours": 10.0, "mass": 1800.0, "payload": 150.0, "orbit": "MEO",
        "effect": {"stability": 2, "sec": 2, "intel": 1},
        "desc": "Собственная навигационная группировка: точнее логистика, армия и флот.",
        "keywords": r"навигац|gps|глонасс|nav|наведен",
        "min_year": 1978,
    },
    "weather": {
        "emoji": "🌦", "name": "Метеорологический спутник",
        "cost": 120_000_000, "hours": 6.0, "mass": 900.0, "payload": 80.0, "orbit": "SSO",
        "effect": {"stability": 2},
        "desc": "Прогноз погоды, мониторинг стихий и предупреждение о катастрофах.",
        "keywords": r"метео|погод|weather|климат",
        "min_year": 1960,
    },
    "earth": {
        "emoji": "🗺", "name": "Спутник ДЗЗ и картографии",
        "cost": 140_000_000, "hours": 6.0, "mass": 800.0, "payload": 120.0, "orbit": "SSO",
        "effect": {"intel": 3, "stability": 1},
        "desc": "Дистанционное зондирование Земли: карты, ресурсы, наблюдение за территорией.",
        "keywords": r"дзз|дистанцион|картограф|earth|съемк|съёмк",
        "min_year": 1972,
    },
    "science": {
        "emoji": "🔬", "name": "Научный спутник",
        "cost": 160_000_000, "hours": 9.0, "mass": 1200.0, "payload": 300.0, "orbit": "LEO",
        "effect": {"stability": 3, "intel": 2},
        "desc": "Космическая наука, эксперименты и престиж страны на мировой арене.",
        "keywords": r"научн|исследоват|science|телескоп|эксперимент",
        "min_year": 1957,
    },
    "recon": {
        "emoji": "🛰", "name": "Разведывательный спутник",
        "cost": 320_000_000, "hours": 12.0, "mass": 2500.0, "payload": 400.0, "orbit": "SSO",
        "effect": {"intel": 6, "sec": 3, "tension": 1},
        "desc": "Оптическая и радиоэлектронная разведка в интересах государства.",
        "keywords": r"развед|оптическ|радиоэлектрон|recon|слежен|шпион",
        "min_year": 1960,
    },
    "early": {
        "emoji": "🚨", "name": "Спутник СПРН / раннего предупреждения",
        "cost": 450_000_000, "hours": 16.0, "mass": 3500.0, "payload": 600.0, "orbit": "HEO",
        "effect": {"sec": 5, "intel": 4, "tension": 2},
        "desc": "Раннее обнаружение пусков и контроль стратегических направлений.",
        "keywords": r"спрн|ранн\w* предупрежд|early|противоракет|предупрежд",
        "min_year": 1970,
    },
    "internet": {
        "emoji": "🌐", "name": "Интернет-узел / группировка",
        "cost": 220_000_000, "hours": 9.0, "mass": 1200.0, "payload": 200.0, "orbit": "LEO",
        "effect": {"stability": 3, "intel": 2},
        "desc": "Широкополосный доступ и связь в труднодоступных районах.",
        "keywords": r"интернет|группировк|starlink|internet|широкополос",
        "min_year": 1998,
    },
}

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
    if not isinstance(st.get("satellites"), list):
        st["satellites"] = []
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
        val = int(effect.get(key) or 0)
        if val:
            parts.append(f"{val:+d} {label}")
    return ", ".join(parts) or "без прямого эффекта"


def _kg(value) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        v = 0.0
    if abs(v - round(v)) > 0.05:
        return f"{v:,.1f}".rstrip("0").rstrip(".").replace(",", " ")
    return f"{int(round(v)):,}".replace(",", " ")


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
    """Завершить спутники, у которых вышел срок. Вызывать через db.arun."""
    st = _state(iso)
    changed = False
    now = time.time()
    for sat in st.get("satellites") or []:
        if sat.get("status") == "active" and float(sat.get("finish") or 0) <= now:
            sat["status"] = "done"
            sat["done_at"] = now
            if not sat.get("applied"):
                try:
                    _apply_effect(iso, sat.get("effect") or {})
                except Exception:
                    log.exception("Не удалось применить эффект спутника %s", sat.get("name"))
                sat["applied"] = True
            changed = True
    if changed:
        _write(iso, st)
    return st


def base_draft(key: str) -> dict:
    spec = SAT_TYPES[key]
    return {"type": key, "name": spec["name"], "mass": spec["mass"],
            "payload": spec["payload"], "orbit": spec["orbit"]}


def reasons_for(iso: str, typ: str) -> list:
    spec = SAT_TYPES.get(typ)
    if not spec:
        return ["неизвестный тип спутника"]
    reasons = []
    try:
        year = int(get_rp_datetime().get("year") or 0)
    except Exception:
        year = 0
    min_year = spec.get("min_year")
    if year and min_year and year < min_year:
        reasons.append(f"технология появится в {min_year} году РП")
    return reasons


async def _experience(iso: str, sats: list) -> int:
    base = projects._base_exp(iso, "space")
    own = min(3, sum(1 for s in (sats or []) if s.get("status") in ("done", "active")))
    try:
        facts = await db.arun(projects._facts_exp, iso, "space")
    except Exception:
        facts = 0
    return max(0, min(5, base + own + int(facts or 0)))


async def estimate(iso: str, draft: dict, sats: list = None) -> dict:
    """Пересчитать цену, срок и эффект спутника по параметрам и обстановке."""
    typ = (draft or {}).get("type") if (draft or {}).get("type") in SAT_TYPES else "comm"
    spec = SAT_TYPES[typ]
    orbit = (draft or {}).get("orbit") if (draft or {}).get("orbit") in ORBITS else spec["orbit"]
    try:
        mass = max(1.0, min(50_000.0, float((draft or {}).get("mass") or spec["mass"])))
    except (TypeError, ValueError):
        mass = float(spec["mass"])
    try:
        payload = max(0.1, min(15_000.0, float((draft or {}).get("payload") or spec["payload"])))
    except (TypeError, ValueError):
        payload = float(spec["payload"])
    if payload > mass * 0.85:
        payload = max(0.1, round(mass * 0.85, 1))
    name = str((draft or {}).get("name") or spec["name"]).strip()[:48] or spec["name"]
    exp = await _experience(iso, sats or [])
    try:
        gdp = await projects._gdp_live(iso)
    except Exception:
        gdp = 0.0
    gdp_factor = projects.gdp_factor(gdp)
    tension = float(world.tension().get(iso, 0.0))
    war = 1 if world.at_war(iso) else 0
    risk = min(0.35, tension / 300.0 + war * 0.22)
    mass_f = max(0.40, min(4.0, (mass / float(spec["mass"])) ** 0.55))
    payload_f = max(0.45, min(3.5, (payload / float(spec["payload"])) ** 0.40))
    _oname, orbit_f, orbit_t, orbit_e = ORBITS[orbit]
    era = projects.era_factor()
    cost = (float(spec["cost"]) * era * mass_f * payload_f * orbit_f
            * (1.0 - 0.08 * exp) * gdp_factor * (1.0 + risk))
    cost = projects.round_cost(cost)
    hours = (float(spec["hours"]) * (0.55 + 0.45 * mass_f) * (0.80 + 0.20 * payload_f)
             * orbit_t * (1.0 + risk * 0.35))
    hours = max(1.0, min(120.0, round(hours * 2) / 2.0))
    eff_scale = (0.70 + 0.30 * min(2.0, mass_f ** 0.5)) * (0.80 + 0.20 * min(2.5, payload_f ** 0.5)) * orbit_e
    eff_scale = max(0.5, min(2.6, eff_scale))
    effect = {}
    for k, v in (spec.get("effect") or {}).items():
        if v:
            effect[k] = max(1, int(round(float(v) * eff_scale)))
    return {"type": typ, "name": name, "mass": mass, "payload": payload, "orbit": orbit,
            "cost": cost, "hours": hours, "effect": effect, "exp": exp, "gdp": gdp,
            "tension": tension, "war": bool(war), "mass_f": mass_f, "payload_f": payload_f,
            "orbit_f": orbit_f, "gdp_f": gdp_factor, "risk": risk}


def parse_custom(text: str, default_type: str = None):
    """Разобрать параметры спутника из свободного текста игрока. Возвращает (draft, error)."""
    raw = re.sub(r"\s+", " ", (text or "").strip())
    if len(raw) < 2:
        return None, "Напиши параметры спутника одним сообщением (тип, масса, орбита, нагрузка, название)."
    low = raw.lower().replace("ё", "е")
    typ = None
    for key in ("internet", "early", "recon", "nav", "weather", "earth", "science", "comm", "cubesat"):
        if re.search(SAT_TYPES[key]["keywords"], low, re.I):
            typ = key
            break
    if not typ:
        typ = default_type if default_type in SAT_TYPES else "comm"
    spec = SAT_TYPES[typ]
    orbit = spec["orbit"]
    for code, pat in (("GEO", r"геостационар|\bgeo\b"), ("MEO", r"средн\w* орбит|\bmeo\b"),
                      ("SSO", r"солнечно|\bsso\b"), ("HEO", r"высокоэллипт|\bheo\b"),
                      ("LEO", r"низк\w* орбит|\bleo\b")):
        if re.search(pat, low, re.I):
            orbit = code
            break

    def _num(pattern):
        m = re.search(pattern, low, re.I)
        if not m:
            return None
        try:
            val = float(m.group(1).replace(",", "."))
        except (ValueError, IndexError):
            return None
        try:
            unit = (m.group(2) or "").lower()
        except (IndexError, AttributeError):
            unit = ""
        if unit.startswith("т"):
            val *= 1000.0
        return val

    mass = _num(r"(?:масс\w*|вес\w*|mass)\s*(?:[:=]|—|-)?\s*(\d+(?:[.,]\d+)?)\s*(тонн\w*|т\b|кг|kg)?")
    payload = _num(r"(?:полезн\w*\s+нагрузк\w*|нагрузк\w*|payload|пн)\s*(?:[:=]|—|-)?\s*"
                   r"(\d+(?:[.,]\d+)?)\s*(тонн\w*|т\b|кг|kg)?")
    if mass is None and payload is None:
        mass = _num(r"(\d+(?:[.,]\d+)?)\s*(тонн\w*|т\b|кг|kg)\b")
    mass = max(1.0, min(50_000.0, float(mass if mass is not None else spec["mass"])))
    payload = max(0.1, min(15_000.0, float(payload if payload is not None else spec["payload"])))
    if payload > mass * 0.85:
        payload = max(0.1, round(mass * 0.85, 1))
    m = re.search(r"(?:назван\w*|имя|name)\s*[:\-—]?\s*([^\n,;]+)", raw, re.I)
    if m:
        name = re.sub(r"\s+", " ", m.group(1)).strip(" \"«»'")[:48]
    else:
        mq = re.search(r"[«\"']([^»\"']{2,48})[»\"']", raw)
        name = mq.group(1).strip() if mq else spec["name"]
    return {"type": typ, "name": name or spec["name"], "mass": round(mass, 1),
            "payload": round(payload, 1), "orbit": orbit}, None


def format_draft(iso: str, est: dict) -> str:
    spec = SAT_TYPES.get(est["type"]) or SAT_TYPES["comm"]
    orbit_label = (ORBITS.get(est.get("orbit")) or ORBITS[spec["orbit"]])[0]
    gdp_line = f"ВВП: {statebudget.usd(est['gdp'])}" if est.get("gdp") else "ВВП: нет данных"
    return (
        f"{spec['emoji']} <b>{esc(est['name'])}</b>\n\n"
        f"{esc(spec['desc'])}\n\n"
        f"Тип: <b>{esc(spec['name'])}</b>\n"
        f"Орбита: <b>{esc(orbit_label)}</b>\n"
        f"Масса: <b>{_kg(est['mass'])} кг</b> · нагрузка: <b>{_kg(est['payload'])} кг</b>\n\n"
        f"💰 <b>Цена:</b> <b>{statebudget.usd(est['cost'])}</b>\n"
        f"⏳ <b>Срок:</b> ~{est['hours']:.1f} ч\n"
        f"📈 <b>Эффект после запуска:</b> {esc(_effect_text(est['effect']))}\n"
        f"🧠 Опыт в космосе: <b>{est['exp']}/5</b> · {gdp_line} · 🌡 {est['tension']:.0f}/100"
        + (" · ⚔️ война" if est.get("war") else "") + "\n\n"
        f"<i>Цена зависит от параметров: масса ×{est['mass_f']:.2f}, нагрузка ×{est['payload_f']:.2f}, "
        f"орбита ×{est['orbit_f']:.2f}, опыт −{est['exp'] * 8}%, ВВП ×{est['gdp_f']:.2f}, "
        f"риск +{est['risk'] * 100:.0f}%.</i>"
    )


async def start_draft(iso: str, draft: dict):
    """Оплатить и запустить спутник. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    typ = (draft or {}).get("type") if (draft or {}).get("type") in SAT_TYPES else "comm"
    reasons = reasons_for(iso, typ)
    if reasons:
        return False, "Спутник недоступен: " + "; ".join(reasons) + "."
    est = await estimate(iso, draft, st.get("satellites") or [])
    sats = st.get("satellites") or []
    if len(sats) >= MAX_SATS:
        return False, "Достигнут лимит спутниковых проектов страны."
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, est["cost"])
    if not ok:
        return False, ((err or "В бюджете страны недостаточно средств.") +
                       f"\nНужно <b>{statebudget.usd(est['cost'])}</b>.")
    sid = f"s{int(st.get('next_id') or 1)}"
    st["next_id"] = int(st.get("next_id") or 1) + 1
    now = time.time()
    sat = {"id": sid, "type": est["type"], "name": est["name"], "mass": est["mass"],
           "payload": est["payload"], "orbit": est["orbit"], "cost": est["cost"],
           "hours": est["hours"], "started": now, "finish": now + est["hours"] * 3600.0,
           "status": "active", "effect": est["effect"], "applied": False}
    sats.append(sat)
    st["satellites"] = sats[-MAX_SATS:]
    _write(iso, st)
    spec = SAT_TYPES[est["type"]]
    return True, (
        f"{spec['emoji']} <b>{esc(est['name'])}</b> — проект запущен!\n"
        f"Тип: <b>{esc(spec['name'])}</b> · орбита: <b>{esc(ORBITS[est['orbit']][0])}</b>\n"
        f"Масса: {_kg(est['mass'])} кг · нагрузка: {_kg(est['payload'])} кг\n"
        f"💰 Оплачено: <b>{statebudget.usd(est['cost'])}</b> · ⏳ срок ~{est['hours']:.1f} ч\n"
        f"📈 После завершения: {esc(_effect_text(est['effect']))}\n"
        "Эффект применится автоматически, когда спутник выйдет на орбиту."
    )


async def handle_custom_text(update, context, text: str, pending: dict):
    """Обработать сообщение игрока с параметрами спутника (после кнопки «Свои параметры»)."""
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
    st = await db.arun(refresh, iso)
    est = await estimate(iso, draft, st.get("satellites") or [])
    context.user_data["space_draft"] = {"iso": iso, "draft": draft, "ts": time.time()}
    reasons = reasons_for(iso, draft.get("type"))
    body = "🛰 <b>Предпросмотр спутника</b>\n\n" + format_draft(iso, est)
    rows = []
    if reasons:
        body += "\n\n🚫 <b>Недоступно:</b> " + esc("; ".join(reasons))
        rows.append([B("✏️ Изменить параметры", callback_data=f"sp:custom:{draft['type']}")])
    else:
        rows.append([B("🚀 Запустить", callback_data="sp:launch"), B("✏️ Изменить", callback_data=f"sp:custom:{draft['type']}")])
    rows.append([B("⬅️ К спутникам", callback_data="sp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    await safe_reply(msg, body, reply_markup=M(rows))


def _eta_text(sat: dict) -> str:
    left = max(0.0, float(sat.get("finish") or 0) - time.time())
    if left >= 3600:
        return f"~{left / 3600:.1f} ч"
    return f"~{max(1, int(left / 60))} мин"


async def home_view(iso: str):
    st = await db.arun(refresh, iso)
    sats = st.get("satellites") or []
    active = [s for s in sats if s.get("status") == "active"]
    done = [s for s in sats if s.get("status") == "done"]
    exp = await _experience(iso, sats)
    lines = ["🛰 <b>КОСМИЧЕСКИЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             f"Опыт в космосе: <b>{exp}/5</b> · на орбите: <b>{len(done)}</b> · в работе: <b>{len(active)}</b>", ""]
    if sats:
        lines.append("<b>Твои спутники:</b>")
        for sat in sats[-6:]:
            spec = SAT_TYPES.get(sat.get("type")) or {}
            emoji = spec.get("emoji", "🛰")
            if sat.get("status") == "active":
                lines.append(f"  ⏳ {emoji} {esc(sat.get('name') or '—')} — выход на орбиту через {_eta_text(sat)}")
            else:
                lines.append(f"  ✅ {emoji} {esc(sat.get('name') or '—')} — на орбите · {esc(_effect_text(sat.get('effect') or {}))}")
        lines.append("")
    lines += ["<b>Типы спутников:</b>",
              "🔒 — технология ещё не появилась в эту эпоху. Выбери тип кнопкой или нажми «Свой спутник» — "
              "можно задать массу, орбиту, нагрузку и название, а цена пересчитается автоматически.", ""]
    rows = []
    era = projects.era_factor()
    for key, spec in SAT_TYPES.items():
        mark = "🔒 " if reasons_for(iso, key) else ""
        rows.append([B(f"{mark}{spec['emoji']} {spec['name']} · от {statebudget.usd(int(spec['cost'] * era))}",
                       callback_data=f"sp:view:{key}")])
    rows.append([B("🛠 Свой спутник с параметрами", callback_data="sp:custom:any")])
    rows.append([B("🔄 Обновить", callback_data="sp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def detail_view(iso: str, key: str):
    if key not in SAT_TYPES:
        return "❌ Неизвестный тип спутника.", M([[B("⬅️ К спутникам", callback_data="sp:home")]])
    st = await db.arun(refresh, iso)
    draft = base_draft(key)
    est = await estimate(iso, draft, st.get("satellites") or [])
    reasons = reasons_for(iso, key)
    lines = [format_draft(iso, est), ""]
    if reasons:
        lines.append("🚫 <b>Недоступно:</b> " + esc("; ".join(reasons)))
    lines.append("Можно запустить с базовыми параметрами или нажать «Свои параметры» — "
                 "изменить название, массу, орбиту и полезную нагрузку; цена и срок пересчитаются.")
    rows = []
    if not reasons:
        rows.append([B("🚀 Запустить базовый", callback_data=f"sp:start:{key}")])
    rows += [[B("✏️ Свои параметры", callback_data=f"sp:custom:{key}")],
             [B("⬅️ К спутникам", callback_data="sp:home"), B("🏠 Моя страна", callback_data="ui:mc")]]
    return "\n".join(lines), M(rows)


async def _custom_prompt(update, context, iso: str, default_type: str):
    q = update.callback_query
    back = f"sp:view:{default_type}" if default_type in SAT_TYPES else "sp:home"
    if getattr(q.message.chat, "type", "") != "private":
        await edit_html(q, "✏️ Свои параметры спутника вводятся в <b>личке</b> с ботом — напиши ему туда.",
                        M([[B("⬅️ Назад", callback_data=back)]]))
        return
    context.user_data["pending_space"] = {"type": default_type, "ts": time.time(),
                                          "chat_id": q.message.chat.id}
    hint = ""
    if default_type in SAT_TYPES:
        hint = f"\nТип по умолчанию: <b>{esc(SAT_TYPES[default_type]['name'])}</b>."
    await edit_html(
        q,
        "✏️ <b>СВОИ ПАРАМЕТРЫ СПУТНИКА</b>\n\n"
        "Напиши одним сообщением, что хочешь построить. Можно указать:\n"
        "• тип: микроспутник, связи, навигационный, метео, научный, ДЗЗ, разведывательный, СПРН, интернет;\n"
        "• название;\n"
        "• массу в кг (можно в тоннах);\n"
        "• орбиту: LEO, SSO, MEO, GEO или HEO;\n"
        "• полезную нагрузку в кг.\n\n"
        "Пример: <code>разведывательный спутник «Око», масса 2200 кг, орбита SSO, нагрузка 350 кг, название Око-1</code>\n"
        "Цена, срок и эффект пересчитаются от параметров, опыта страны, ВВП и обстановки."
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
            default_type = parts[2] if len(parts) > 2 and parts[2] in SAT_TYPES else "any"
            await _custom_prompt(update, context, iso, default_type)
            return
        elif action == "start":
            key = parts[2] if len(parts) > 2 else ""
            if key not in SAT_TYPES:
                text = "❌ Неизвестный тип спутника."
                markup = M([[B("⬅️ К спутникам", callback_data="sp:home")]])
            else:
                ok, msg = await start_draft(iso, base_draft(key))
                if ok:
                    await edit_html(q, "✅ " + msg, M([[B("🛰 Мои спутники", callback_data="sp:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("⬅️ К проекту", callback_data=f"sp:view:{key}")],
                            [B("🛰 К спутникам", callback_data="sp:home")]])
        elif action == "launch":
            wrap = context.user_data.get("space_draft") or {}
            draft = wrap.get("draft") if isinstance(wrap, dict) and wrap.get("iso") == iso else None
            if not draft or time.time() - float(wrap.get("ts") or 0) > 1800:
                text = "⌛ Черновик спутника устарел. Открой «Свой спутник» и введи параметры заново."
                markup = M([[B("✏️ Свои параметры", callback_data="sp:custom:any")],
                            [B("⬅️ К спутникам", callback_data="sp:home")]])
            else:
                ok, msg = await start_draft(iso, draft)
                if ok:
                    context.user_data.pop("space_draft", None)
                    await edit_html(q, "✅ " + msg, M([[B("🛰 Мои спутники", callback_data="sp:home")],
                                                       [B("🏠 Моя страна", callback_data="ui:mc")]]))
                    return
                text = "❌ " + msg
                markup = M([[B("✏️ Изменить параметры", callback_data=f"sp:custom:{draft.get('type') or 'any'}")],
                            [B("🛰 К спутникам", callback_data="sp:home")]])
        else:
            text, markup = await home_view(iso)
    except Exception:
        log.exception("Ошибка космических проектов")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К спутникам", callback_data="sp:home")]])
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


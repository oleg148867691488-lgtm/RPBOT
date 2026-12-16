"""
EXPERIMENTS.PY — экспериментальные проекты страны, кроме ядерной программы.

Каталог доступен из /mycountry → «Экспериментальные проекты». Проекты хранятся
в настройке experiments (JSON), без новых таблиц. У каждого проекта своя цена,
реальный срок и эффект после завершения. «Манхэттен» остаётся в nuclear.py и
открывается отдельной кнопкой из этого же экрана.
"""
import json
import logging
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

KEY = "experiments"

# key: (эмодзи, название, БАЗОВАЯ цена $, реальные часы, эффект, описание)
# Итоговая цена считается для конкретной страны через projects.country_price().
PROJECTS = {
    "land_cruiser": (
        "🛡", "Тяжёлый сухопутный крейсер", 240_000_000, 6.0,
        {"sec": 8, "tension": 2},
        "Тяжёлая бронированная платформа для прорыва: дорогая, заметная, но очень живучая.",
    ),
    "nuclear_sub": (
        "🌊", "Атомная подводная лодка", 620_000_000, 12.0,
        {"sec": 7, "tension": 3},
        "Подводный корабль с ядерной установкой для долгого скрытного патрулирования.",
    ),
    "supercarrier": (
        "🛳", "Авианосец", 1_200_000_000, 18.0,
        {"sec": 9, "tension": 4},
        "Плавающая авиабаза для проекции силы; нужны верфи, экипаж и сопровождение.",
    ),
    "railgun": (
        "⚡", "Рельсотрон", 180_000_000, 8.0,
        {"sec": 6, "tension": 2},
        "Электромагнитная пушка для дальних ударов; сложная энергетика и перехват.",
    ),
    "hypersonic": (
        "🚀", "Гиперзвуковой комплекс", 450_000_000, 8.0,
        {"sec": 8, "tension": 4},
        "Гиперзвуковой комплекс: быстрый и трудноперехватываемый, но эскалационный.",
    ),
    "exosuit": (
        "🦾", "Экзоскелет пехоты", 90_000_000, 5.0,
        {"sec": 4, "stability": 1},
        "Лёгкий экзоскелет для штурмовых и инженерных частей.",
    ),
    "quantum": (
        "🧠", "Квантовый комплекс", 300_000_000, 10.0,
        {"stability": 3, "sec": 2},
        "Квантовые вычисления и защищённая связь для государства и науки.",
    ),
    "high_speed_rail": (
        "🚄", "Высокоскоростная магистраль", 700_000_000, 16.0,
        {"stability": 4, "tension": -1},
        "Скоростная магистраль между экономическими центрами; долго, но полезно.",
    ),
}

# Отрасль проекта для расчёта опыта страны (projects.DOMAINS).
EXPERIMENT_DOMAINS = {
    "land_cruiser": "armor",
    "nuclear_sub": "shipbuilding",
    "supercarrier": "shipbuilding",
    "railgun": "missile",
    "hypersonic": "missile",
    "exosuit": "robotics",
    "quantum": "cyber",
    "high_speed_rail": "infrastructure",
}

# Требования к стране. Даже с полной казной Ватикан не построит атомную подлодку.
REQUIREMENTS = {
    "land_cruiser": {"pop": 2_000_000, "army": 15_000, "gdp": 30_000_000_000},
    "nuclear_sub": {"coast": True, "pop": 5_000_000, "army": 20_000, "gdp": 100_000_000_000},
    "supercarrier": {"coast": True, "pop": 20_000_000, "army": 50_000, "gdp": 300_000_000_000},
    "railgun": {"pop": 10_000_000, "army": 30_000, "gdp": 80_000_000_000},
    "hypersonic": {"pop": 10_000_000, "army": 30_000, "gdp": 100_000_000_000},
    "exosuit": {"pop": 5_000_000, "army": 20_000, "gdp": 50_000_000_000},
    "quantum": {"pop": 5_000_000, "army": 5_000, "gdp": 50_000_000_000},
    "high_speed_rail": {"pop": 10_000_000, "gdp": 100_000_000_000},
}
# Минимальный год РП для технологии (чтобы в 1930-м не строили атомные лодки и гиперзвук).
MIN_YEARS = {
    "land_cruiser": 1917, "nuclear_sub": 1954, "supercarrier": 1918,
    "railgun": 2000, "hypersonic": 2000, "exosuit": 2000,
    "quantum": 1980, "high_speed_rail": 1964,
}

MICRO = {"VAT", "SMR", "MCO", "LIE", "AND", "MHL", "FSM", "NRU", "PLW", "TUV",
         "KIR", "STP", "SYC", "COM", "MDV"}


EFFECT_LABELS = {"sec": "защита", "stability": "стабильность", "tension": "напряжённость"}


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso or "—")


def _load() -> dict:
    raw = world._load(KEY, {})
    return raw if isinstance(raw, dict) else {}


def _state(iso: str) -> dict:
    st = _load().get(iso) or {}
    if not isinstance(st, dict):
        st = {}
    st.setdefault("projects", {})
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
    return ", ".join(parts) or "без прямых эффектов"


def _num(value):
    try:
        value = float(value)
        return value if value > 0 else None
    except (TypeError, ValueError):
        return None


def _cached_stats(iso: str) -> dict:
    d = economy.cached_country(iso) or {}
    try:
        from ranking import profile_values
        prof = profile_values().get(iso) or {}
    except Exception:
        prof = {}
    return {"gdp": _num(d.get("gdp")) or _num(prof.get("gdp")),
            "pop": _num(d.get("pop")) or _num(prof.get("pop")),
            "army": _num(d.get("army")) or _num(prof.get("army"))}


async def country_stats(iso: str) -> dict:
    """Население/армия/ВВП для проверки требований проекта."""
    stats = _cached_stats(iso)
    if any(v is None for v in stats.values()):
        try:
            snap = await economy.snapshot(economy.current_year())
            d = (snap.get("countries") or {}).get(iso) or {}
            for key in ("gdp", "pop", "army"):
                if stats.get(key) is None:
                    stats[key] = _num(d.get(key))
        except Exception:
            log.exception("Не удалось получить данные страны для требований проекта")
    return stats


def missing_requirements(iso: str, key: str, stats: dict) -> list:
    """Список причин, почему страна не может строить проект."""
    req = REQUIREMENTS.get(key) or {}
    reasons = []
    if req.get("coast") and not geo.is_coastal(iso):
        reasons.append("нужен выход к морю")
    if iso in MICRO:
        reasons.append("слишком малая страна для такого проекта")
    min_year = MIN_YEARS.get(key)
    if min_year:
        try:
            year = int(get_rp_datetime().get("year") or 0)
        except Exception:
            year = 0
        if year and year < min_year:
            reasons.append(f"технология появится в {min_year} году РП")
    for stat, need in req.items():
        if stat == "coast":
            continue
        actual = (stats or {}).get(stat)
        if actual is not None and actual < need:
            if stat == "gdp":
                reasons.append(f"нужен ВВП ≥ {statebudget.usd(need)}")
            elif stat == "pop":
                reasons.append(f"нужно население ≥ {int(need):,}".replace(",", " "))
            else:
                reasons.append(f"нужна армия ≥ {int(need):,}".replace(",", " "))
    return reasons


def requirements_line(iso: str, key: str, stats: dict) -> str:
    reasons = missing_requirements(iso, key, stats)
    if reasons:
        return "🚫 <b>Недоступно:</b> " + "; ".join(reasons)
    return "✅ <b>Требования выполнены.</b>"



def _apply_effect(iso: str, effect: dict):
    effect = effect or {}
    stab = int(effect.get("stability") or 0)
    tens = int(effect.get("tension") or 0)
    sec = int(effect.get("sec") or 0)
    if stab or tens:
        db.bump_state(iso, stab, tens, 0)
    if sec:
        cs = world.cstate(iso)
        cs["sec"] = max(world.CAPS["sec"][0], min(world.CAPS["sec"][1], cs["sec"] + sec))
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
    """Завершить проекты, срок которых вышел. Вызывать через db.arun."""
    st = _state(iso)
    changed = False
    now = time.time()
    for key, p in (st.get("projects") or {}).items():
        if p.get("status") == "active" and float(p.get("finish") or 0) <= now:
            p["status"] = "done"
            p["done_at"] = now
            if not p.get("applied"):
                spec = PROJECTS.get(key)
                try:
                    _apply_effect(iso, spec[4] if spec else {})
                except Exception:
                    log.exception("Не удалось применить эффект экспериментального проекта %s", key)
                p["applied"] = True
            changed = True
    if changed:
        _write(iso, st)
    return st


async def project_price(iso: str, key: str, stats: dict = None) -> dict:
    """Динамическая цена экспериментального проекта для страны."""
    spec = PROJECTS.get(key)
    if not spec:
        return {"cost": 0, "exp": 0, "gdp_factor": 1.0, "risk": 0.0, "gdp": 0.0}
    if stats is None:
        stats = await country_stats(iso)
    gdp = (stats or {}).get("gdp")
    return await projects.country_price(iso, spec[2], EXPERIMENT_DOMAINS.get(key), gdp=gdp)


async def start(iso: str, key: str):
    """Начать экспериментальный проект. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    if key not in PROJECTS:
        return False, "Неизвестный проект."
    if key in (st.get("projects") or {}):
        return False, "Этот проект уже есть или уже строится."
    hard = missing_requirements(iso, key, {})
    if hard:
        return False, "Проект недоступен: " + "; ".join(hard) + "."
    stats = await country_stats(iso)
    reasons = missing_requirements(iso, key, stats)
    if reasons:
        return False, "Проект недоступен: " + "; ".join(reasons) + "."
    emoji, name, _base_cost, hours, _effect, _desc = PROJECTS[key]
    price = await project_price(iso, key, stats)
    cost = price["cost"]
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "В бюджете страны недостаточно средств.") + \
            f"\nНужно <b>{statebudget.usd(cost)}</b>."
    st.setdefault("projects", {})[key] = {
        "status": "active", "started": time.time(), "finish": time.time() + hours * 3600,
        "cost": cost, "hours": hours,
    }
    _write(iso, st)
    return True, (f"{emoji} <b>{esc(name)}</b> — проект запущен.\n"
                  f"💰 {statebudget.usd(cost)} · ⏳ срок ~{hours:.0f} ч реального времени.\n"
                  f"<i>Цена для {esc(_name(iso))}: ВВП ×{price['gdp_factor']:.2f}, "
                  f"опыт {price['exp']}/5, риск +{price['risk'] * 100:.0f}%.</i>\n"
                  "После завершения эффект применится автоматически.")


def _status_line(key: str, p: dict) -> str:
    _emoji, name, _cost, _hours, effect, _desc = PROJECTS.get(key, ("", key, 0, 0, {}, ""))
    if p.get("status") == "active":
        left = max(1, int((float(p.get("finish") or 0) - time.time()) / 60))
        return f"⏳ <b>{esc(name)}</b> — в работе, ~{left} мин · {esc(_effect_text(effect))}"
    return f"✅ <b>{esc(name)}</b> — завершён · {esc(_effect_text(effect))}"


async def home_view(iso: str):
    st = await db.arun(refresh, iso)
    my_projects = st.get("projects") or {}
    stats = await country_stats(iso)
    active = sum(1 for p in my_projects.values() if p.get("status") == "active")
    done = sum(1 for p in my_projects.values() if p.get("status") == "done")
    lines = ["🧪 <b>ЭКСПЕРИМЕНТАЛЬНЫЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             f"В работе: <b>{active}</b> · завершено: <b>{done}</b>", ""]
    if my_projects:
        lines.append("<b>Твои проекты:</b>")
        for key, p in my_projects.items():
            if key in PROJECTS:
                lines.append("  " + _status_line(key, p))
        lines.append("")
    lines += ["<b>Доступные проекты:</b>",
              "🔒 — не хватает возможностей страны. Выбери проект кнопкой.", ""]
    rows = []
    lines.append("<i>Цены динамические: зависят от ВВП страны, опыта в отрасли, напряжённости и войны.</i>")
    lines.append("")
    for key, (emoji, name, _base_cost, hours, _effect, _desc) in PROJECTS.items():
        p = my_projects.get(key) or {}
        missing = missing_requirements(iso, key, stats)
        mark = "✅ " if p.get("status") == "done" else "⏳ " if p.get("status") == "active" else ("🔒 " if missing else "")
        price = await project_price(iso, key, stats)
        rows.append([B(f"{mark}{emoji} {name} · {statebudget.usd(price['cost'])} · {hours:.0f}ч",
                       callback_data=f"exp:view:{key}")])
    rows.append([B("☢️ Манхэттен / Ядерная сила", callback_data="nuc:exp")])
    rows.append([B("🔄 Обновить", callback_data="exp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def detail_view(iso: str, key: str):
    st = await db.arun(refresh, iso)
    if key not in PROJECTS:
        return "❌ Неизвестный проект.", M([[B("⬅️ Назад", callback_data="exp:home")]])
    stats = await country_stats(iso)
    emoji, name, base_cost, hours, effect, desc = PROJECTS[key]
    price = await project_price(iso, key, stats)
    p = (st.get("projects") or {}).get(key) or {}
    era = projects.era_factor()
    lines = [f"{emoji} <b>{esc(name)}</b>", "", esc(desc), "",
             f"💰 Стоимость для <b>{esc(_name(iso))}</b>: <b>{statebudget.usd(price['cost'])}</b>",
             f"<i>Базовая для эпохи: {statebudget.usd(int(base_cost * era))} (×{era:.3f}) · "
             f"ВВП ×{price['gdp_factor']:.2f} · опыт {price['exp']}/5 · риск +{price['risk'] * 100:.0f}%</i>",
             f"⏳ Срок: <b>{hours:.0f} ч</b>",
             f"📈 Эффект: <b>{esc(_effect_text(effect))}</b>",
             requirements_line(iso, key, stats), ""]
    rows = []
    reasons = missing_requirements(iso, key, stats)
    if not p and not reasons:
        lines.append("Статус: ещё не начат.")
        rows.append([B("🚀 Начать проект", callback_data=f"exp:start:{key}")])
    elif not p:
        lines.append("Статус: 🔒 страна пока не соответствует требованиям.")
    elif p.get("status") == "active":
        left = max(1, int((float(p.get("finish") or 0) - time.time()) / 60))
        lines.append(f"Статус: ⏳ в работе, осталось ~{left} мин.")
        rows.append([B("🔄 Обновить", callback_data=f"exp:view:{key}")])
    else:
        lines.append("Статус: ✅ завершён, эффект уже применён.")
    rows.append([B("⬅️ К экспериментам", callback_data="exp:home"),
                 B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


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
        if action == "home":
            text, markup = await home_view(iso)
        elif action == "view":
            text, markup = await detail_view(iso, parts[2] if len(parts) > 2 else "")
        elif action == "start":
            key = parts[2] if len(parts) > 2 else ""
            ok, msg = await start(iso, key)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К проекту", callback_data=f"exp:view:{key}")],
                            [B("⬅️ К экспериментам", callback_data="exp:home")]])
            else:
                await edit_html(q, "✅ " + msg,
                                M([[B("📋 Открыть проект", callback_data=f"exp:view:{key}")],
                                   [B("⬅️ К экспериментам", callback_data="exp:home")]]))
                return
        else:
            text, markup = await home_view(iso)
    except Exception:
        log.exception("Ошибка экспериментальных проектов")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К экспериментам", callback_data="exp:home")]])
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



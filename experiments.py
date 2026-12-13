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
import statebudget
import world
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)

KEY = "experiments"

# key: (эмодзи, название, цена $, реальные часы, эффект, описание)
PROJECTS = {
    "land_cruiser": (
        "🛡", "Тяжёлый сухопутный крейсер", 180_000_000, 6.0,
        {"sec": 8, "tension": 2},
        "Многосекционная бронированная платформа поддержки пехоты: тяжёлое вооружение, "
        "запас хода и ремонтная база в одном корпусе. Дорогая, заметная, но очень живучая.",
    ),
    "nuclear_sub": (
        "🌊", "Атомная подводная лодка", 420_000_000, 12.0,
        {"sec": 7, "tension": 3},
        "Подводный корабль с ядерной энергетической установкой и долгим автономным "
        "патрулированием. Даёт флоту скрытность и стратегическое присутствие.",
    ),
    "supercarrier": (
        "🛳", "Авианосец", 620_000_000, 18.0,
        {"sec": 9, "tension": 4},
        "Плавающая авиабаза с палубной авиацией и группой сопровождения. Сильный "
        "инструмент проекции силы, но требует огромного бюджета и экипажа.",
    ),
    "railgun": (
        "⚡", "Рельсотрон", 220_000_000, 8.0,
        {"sec": 6, "tension": 2},
        "Электромагнитная пушка для сверхдальних ударов. Сложная энергетика и "
        "расходные рельсы, зато практически невозможно перехватить обычной ПВО.",
    ),
    "hypersonic": (
        "🚀", "Гиперзвуковой комплекс", 300_000_000, 8.0,
        {"sec": 8, "tension": 4},
        "Ракетный комплекс с гиперзвуковым планирующим блоком. Быстрый и трудный "
        "для перехвата, но резко повышает напряжённость с соседями.",
    ),
    "exosuit": (
        "🦾", "Экзоскелет пехоты", 120_000_000, 5.0,
        {"sec": 4, "stability": 1},
        "Серийный лёгкий экзоскелет для штурмовых и инженерных частей. Уменьшает "
        "нагрузку на солдата и повышает мобильность пехоты.",
    ),
    "quantum": (
        "🧠", "Квантовый комплекс", 350_000_000, 10.0,
        {"stability": 3, "sec": 2},
        "Квантовые вычисления и защищённая связь для государственных и научных "
        "программ. Даёт промышленный и разведывательный задел на будущее.",
    ),
    "high_speed_rail": (
        "🚄", "Высокоскоростная магистраль", 500_000_000, 16.0,
        {"stability": 4, "tension": -1},
        "Скоростная железнодорожная линия между экономическими центрами. Долго "
        "строится, но связывает страну и снижает внутреннее напряжение.",
    ),
}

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


async def start(iso: str, key: str):
    """Начать экспериментальный проект. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    if key not in PROJECTS:
        return False, "Неизвестный проект."
    if key in (st.get("projects") or {}):
        return False, "Этот проект уже есть или уже строится."
    emoji, name, cost, hours, _effect, _desc = PROJECTS[key]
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
                  "После завершения эффект применится автоматически.")


def _status_line(key: str, p: dict) -> str:
    _emoji, name, _cost, _hours, effect, _desc = PROJECTS.get(key, ("", key, 0, 0, {}, ""))
    if p.get("status") == "active":
        left = max(1, int((float(p.get("finish") or 0) - time.time()) / 60))
        return f"⏳ <b>{esc(name)}</b> — в работе, ~{left} мин · {esc(_effect_text(effect))}"
    return f"✅ <b>{esc(name)}</b> — завершён · {esc(_effect_text(effect))}"


async def home_view(iso: str):
    st = await db.arun(refresh, iso)
    projects = st.get("projects") or {}
    active = sum(1 for p in projects.values() if p.get("status") == "active")
    done = sum(1 for p in projects.values() if p.get("status") == "done")
    lines = ["🧪 <b>ЭКСПЕРИМЕНТАЛЬНЫЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             f"В работе: <b>{active}</b> · завершено: <b>{done}</b>", ""]
    if projects:
        lines.append("<b>Твои проекты:</b>")
        for key, p in projects.items():
            if key in PROJECTS:
                lines.append("  " + _status_line(key, p))
        lines.append("")
    lines += ["<b>Доступные проекты:</b>",
              "Выбери проект кнопкой: внутри будут цена, срок и эффект.", ""]
    rows = []
    for key, (emoji, name, cost, hours, _effect, _desc) in PROJECTS.items():
        p = projects.get(key) or {}
        mark = "✅ " if p.get("status") == "done" else "⏳ " if p.get("status") == "active" else ""
        rows.append([B(f"{mark}{emoji} {name} · {statebudget.usd(cost)} · {hours:.0f}ч",
                       callback_data=f"exp:view:{key}")])
    rows.append([B("☢️ Манхэттен / Ядерная сила", callback_data="nuc:exp")])
    rows.append([B("🔄 Обновить", callback_data="exp:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def detail_view(iso: str, key: str):
    st = await db.arun(refresh, iso)
    if key not in PROJECTS:
        return "❌ Неизвестный проект.", M([[B("⬅️ Назад", callback_data="exp:home")]])
    emoji, name, cost, hours, effect, desc = PROJECTS[key]
    p = (st.get("projects") or {}).get(key) or {}
    lines = [f"{emoji} <b>{esc(name)}</b>", "", esc(desc), "",
             f"💰 Стоимость: <b>{statebudget.usd(cost)}</b>",
             f"⏳ Срок: <b>{hours:.0f} ч</b>",
             f"📈 Эффект: <b>{esc(_effect_text(effect))}</b>", ""]
    rows = []
    if not p:
        lines.append("Статус: ещё не начат.")
        rows.append([B("🚀 Начать проект", callback_data=f"exp:start:{key}")])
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



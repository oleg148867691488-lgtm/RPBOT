"""
SOCIETYUI.PY — ручная настройка мобилизации и законов страны.

Игрок открывает /mycountry → «Законы и мобилизация» и переключает уровни
мобилизации или политики. Каждое изменение сразу даёт баффы и дебаффы:
армия/защита, стабильность, напряжение, миграция и экономика.
"""
import logging

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import society
import world
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)

EFFECT_LABELS = {"stability": "стабильность", "tension": "напряжение",
                 "sec": "защита", "migration": "миграция"}


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso or "—")


def _effect_text(effect: dict) -> str:
    parts = []
    for key, label in EFFECT_LABELS.items():
        val = effect.get(key) or 0
        if val:
            if key == "migration":
                parts.append(f"{float(val) * 100:+.1f}% {label}")
            else:
                parts.append(f"{int(val):+d} {label}")
    return ", ".join(parts) or "без штрафов"


def _mob_line(iso: str, s: dict) -> str:
    mob = float(s.get("mobilization") or 0)
    mig = float(s.get("migration") or 0)
    gdp_penalty = min(25.0, mob * 150 + mig * 150)
    return (f"🪖 <b>Мобилизация:</b> {mob * 100:.0f}% · 🧳 миграция: {mig * 100:.1f}%\n"
            f"   армия: +<b>{mob * 100:.0f}%</b> населения · ВВП: <b>−{gdp_penalty:.1f}%</b>")


async def home_view(iso: str):
    s = society.get(iso)
    mob = float(s.get("mobilization") or 0)
    level = society._mob_level(mob)
    lines = [f"🏛 <b>ЗАКОНЫ И МОБИЛИЗАЦИЯ · {esc(_name(iso))}</b>", "",
             _mob_line(iso, s), "",
             f"Текущий уровень: <b>{level[1]} {esc(level[2])}</b>",
             f"<i>{esc(level[4])}</i>", ""]
    if s.get("laws"):
        lines.append("📜 <b>Законы:</b> " + esc("; ".join(s["laws"][-4:])))
    lines += ["", "Выбери уровень мобилизации — это сразу изменит армию, экономику и напряжение.", ""]
    rows = []
    mob_buttons = []
    for idx, (value, emoji, name, _sub, _eff) in enumerate(society.MOB_LEVELS):
        mob_buttons.append(B(f"{emoji} {name} · {value * 100:.0f}%", callback_data=f"soc:mob:{idx}"))
    rows.append(mob_buttons[:2])
    rows.append(mob_buttons[2:])
    lines += ["<b>Политики:</b>"]
    for key in society.POLICIES:
        code = (s.get("policies") or {}).get(key) or society.DEFAULT_POLICIES[key]
        item = society._policy_level(key, code)
        if item:
            rows.append([B(f"📜 {society.POLICY_TITLES[key]}: {item[1]}", callback_data=f"soc:pol:{key}")])
    rows.append([B("🔄 Обновить", callback_data="soc:home"), B("🏠 Моя страна", callback_data="ui:mc")])
    return "\n".join(lines), M(rows)


async def policy_view(iso: str, key: str):
    if key not in society.POLICIES:
        return "❌ Неизвестная политика.", M([[B("⬅️ Назад", callback_data="soc:home")]])
    s = society.get(iso)
    current = (s.get("policies") or {}).get(key) or society.DEFAULT_POLICIES[key]
    lines = [f"📜 <b>{esc(society.POLICY_TITLES[key])} · {esc(_name(iso))}</b>", ""]
    rows = []
    for code, name, effect, desc in society.POLICIES[key]:
        mark = "✅ " if code == current else ""
        lines.append(f"{mark}<b>{esc(name)}</b> — {esc(_effect_text(effect))}\n  <i>{esc(desc)}</i>")
        rows.append([B(f"{mark}{name}", callback_data=f"soc:set:{key}:{code}")])
    rows.append([B("⬅️ К законам", callback_data="soc:home"), B("🏠 Моя страна", callback_data="ui:mc")])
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
        elif action == "mob":
            idx = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else -1
            if 0 <= idx < len(society.MOB_LEVELS):
                await db.arun(society.set_mobilization, iso, society.MOB_LEVELS[idx][0])
            text, markup = await home_view(iso)
        elif action == "pol":
            text, markup = await policy_view(iso, parts[2] if len(parts) > 2 else "")
        elif action == "set":
            key = parts[2] if len(parts) > 2 else ""
            code = parts[3] if len(parts) > 3 else ""
            await db.arun(society.set_policy, iso, key, code)
            text, markup = await policy_view(iso, key)
        else:
            text, markup = await home_view(iso)
    except Exception:
        log.exception("Ошибка интерфейса законов")
        text = "⚠️ Не удалось изменить законы. Попробуй ещё раз."
        markup = M([[B("⬅️ К законам", callback_data="soc:home")]])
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


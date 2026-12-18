"""
SOCIETYUI.PY — ручная настройка политики, идеологии и расходов бюджета страны.

Игрок открывает /mycountry → «Политика и бюджет» и меняет:
• идеологию государства;
• доли ВВП на медицину, образование и транспорт;
• уровни мобилизации и политики (призыв, экономика, порядок, пресса).
Каждое изменение сразу сохраняется в карточке страны; политика и мобилизация
дают баффы и дебаффы армии/защиты, стабильности, напряжения, миграции и экономики.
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
IDEO_PAGE = 12          # идеологий на страницу (всего их много — листаем кнопками)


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
    editable = society.profile_editable(iso)
    fields = society.profile_fields(iso)
    ideology = str(fields.get("ideology") or "").strip() or "—"
    try:
        from rptime import get_rp_datetime
        rp_year = get_rp_datetime().get("year")
    except Exception:
        rp_year = 0
    lines = [f"🏛 <b>ПОЛИТИКА И БЮДЖЕТ · {esc(_name(iso))}</b>", "",
             f"🏛 <b>Идеология:</b> {esc(ideology)}", "",
             _mob_line(iso, s), "",
             f"Текущий уровень: <b>{level[1]} {esc(level[2])}</b>",
             f"<i>{esc(level[4])}</i>", ""]
    if rp_year:
        lines += [f"<i>Базовые идеология, политики и законы заполнены по эпохе ({rp_year}); их можно изменить кнопками.</i>", ""]
    ch = society.ideology_change_info(iso)
    if ch and float(ch.get("unrest") or 0) > 0:
        lines += [f"⚠️ <b>Волнения после смены идеологии:</b> {float(ch.get('unrest') or 0):.0f}/100 "
                  f"({esc(ch.get('from') or '—')} → {esc(ch.get('to') or '—')})",
                  "   <i>Подавляйте волнения действиями <code>/action</code>, военным положением или цензурой; "
                  "иначе начнётся восстание, а при новом восстании вернётся прежняя идеология.</i>", ""]
    if not editable:
        lines += ["<i>Идеологию и расходы ВВП можно менять только у государства, а не у организации/персонажа.</i>", ""]
    lines.append("<b>Расходы (% ВВП):</b>")
    for key, (label, _default) in society.SPENDING.items():
        val = society.spending_pct(iso, key)
        lines.append(f"{label}: <b>{val:g}%</b>")
    lines.append("")
    if s.get("laws"):
        lines.append("📜 <b>Законы:</b> " + esc("; ".join(s["laws"][-4:])))
    if s.get("policies"):
        lines.append("⚖️ <b>Политики:</b> " + esc(", ".join(
            f"{society.POLICY_TITLES[k]} — {society._policy_level(k, v)[1]}"
            for k, v in s["policies"].items() if society._policy_level(k, v))))

    lines += ["", "Выбери уровень мобилизации — это сразу изменит армию, экономику и напряжение.",
              "Идеология и доли ВВП меняются кнопками ниже и сохраняются в карточке страны.", ""]
    rows = []
    if editable:
        rows.append([B(f"🏛 Идеология: {ideology[:30]}", callback_data="soc:ideo")])
    for key, (label, _default) in society.SPENDING.items():
        val = society.spending_pct(iso, key)
        if editable:
            rows.append([B(f"{label} · {val:g}%", callback_data=f"soc:sp:{key}:0"),
                         B("−5", callback_data=f"soc:sp:{key}:-5"),
                         B("−1", callback_data=f"soc:sp:{key}:-1"),
                         B("+1", callback_data=f"soc:sp:{key}:1"),
                         B("+5", callback_data=f"soc:sp:{key}:5")])
        else:
            rows.append([B(f"{label} · {val:g}%", callback_data="soc:home")])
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


async def ideology_view(iso: str, page: int = 0):
    """Выбор идеологии кнопками (список разбит на страницы — идеологий много)."""
    if not society.profile_editable(iso):
        return "⚠️ Идеология доступна только для государств.", M([[B("⬅️ Назад", callback_data="soc:home")]])
    opts = society.ideology_options(iso)
    current = str(society.profile_fields(iso).get("ideology") or "").strip()
    pages = max(1, (len(opts) + IDEO_PAGE - 1) // IDEO_PAGE)
    try:
        page = max(0, min(pages - 1, int(page or 0)))
    except (TypeError, ValueError):
        page = 0
    start, end = page * IDEO_PAGE, min(len(opts), (page + 1) * IDEO_PAGE)
    lines = [f"🏛 <b>ИДЕОЛОГИЯ · {esc(_name(iso))}</b>", "",
             f"Сейчас: <b>{esc(current or '—')}</b>", "",
             "Выбери идеологию кнопкой — она сразу сохранится в карточке страны.",
             f"<i>Страница {page + 1}/{pages} · всего идеологий: {len(opts)}</i>", ""]
    ch = society.ideology_change_info(iso)
    if ch and float(ch.get("unrest") or 0) > 0:
        lines += [f"⚠️ <b>Волнения:</b> {float(ch.get('unrest') or 0):.0f}/100 после смены идеологии "
                  f"({esc(ch.get('from') or '—')} → {esc(ch.get('to') or '—')}).",
                  "   <i>Резкая смена идеологии даёт большой удар по стабильности; если не подавлять волнения "
                  "(<code>/action</code>, военное положение, цензура), может начаться восстание.</i>", ""]
    btns = []
    for idx in range(start, end):
        name, desc = opts[idx]
        mark = "✅ " if name == current else ""
        lines.append(f"{mark}<b>{esc(name)}</b> — <i>{esc(desc)}</i>")
        btns.append(B(f"{mark}{name}", callback_data=f"soc:ideoset:{idx}"))
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    nav = []
    if page > 0:
        nav.append(B("⬅️ Назад", callback_data=f"soc:videopage:{page - 1}"))
    if page < pages - 1:
        nav.append(B("Вперёд ➡️", callback_data=f"soc:videopage:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([B("⬅️ К политике", callback_data="soc:home"), B("🏠 Моя страна", callback_data="ui:mc")])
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
        elif action == "ideo":
            pg = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            text, markup = await ideology_view(iso, pg)
        elif action == "videopage":
            pg = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
            text, markup = await ideology_view(iso, pg)
        elif action == "ideoset":
            opts = society.ideology_options(iso)
            idx = int(parts[2]) if len(parts) > 2 and parts[2].lstrip("-").isdigit() else -1
            if 0 <= idx < len(opts):
                await db.arun(society.set_ideology, iso, opts[idx][0])
                text, markup = await ideology_view(iso, idx // IDEO_PAGE)
            else:
                text, markup = await ideology_view(iso, 0)
        elif action == "sp":
            key = parts[2] if len(parts) > 2 else ""
            try:
                delta = float(parts[3]) if len(parts) > 3 else 0.0
            except ValueError:
                delta = 0.0
            if key in society.SPENDING and delta:
                new_val = await db.arun(society.adjust_spending, iso, key, delta)
                if new_val is None:
                    text, markup = await home_view(iso)
                    await edit_html(q, "⚠️ Расходы ВВП можно менять только у государства.", markup)
                    return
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


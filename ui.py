"""
UI.PY — новый интерфейс бота прямо в Telegram: одно сообщение, которое «живёт» и перелистывается кнопками.

🏠 Главная (дашборд)  → 🌍 Страны · 🏆 Топы · ⚖️ Вердикт · 📅 Время РП · 📖 Помощь · 🛠 Админ-панель
Весь интерфейс использует callback_data с префиксом "ui:" (до 64 байт, поэтому теги передаются хэшем).
"""

import asyncio
import time
import hashlib
import logging
import re
from datetime import datetime, timezone

from telegram import InlineKeyboardButton as B
from telegram import InlineKeyboardMarkup as M
from telegram import Update
from telegram.ext import ContextTypes

import auth
import commands as cmd
import themes
import world
import config as C
import database as db
from auth import is_staff
from events import EMOJI, EVENTS, MODE_NAMES, PER_DAY, create_event
from handlers import facts_target, normal_tag_names, world_target
from rptime import get_rp_datetime, now_msk
from textutils import Cooldown, esc, match_tags, shorten
from tg import edit_html, safe_reply, thread_id_of
from worldbank import (
    ISO_RU, MAX_YEAR, VS_METRICS, fetch_top, fetch_value, find_countries, format_value,
)

log = logging.getLogger(__name__)
_ci_cd = Cooldown()
_vs_cd = Cooldown()

HOME = [B("🏠 Меню", callback_data="ui:home")]

# ключ: (код World Bank, тип значения, полное название, короткое название, эмодзи)
METRICS = {
    "g": ("NY.GDP.MKTP.CD", "usd", "ВВП", "ВВП", "💰"),
    "p": ("NY.GDP.PCAP.CD", "usd_pc", "ВВП на душу населения", "На душу", "👤"),
    "n": ("SP.POP.TOTL", "people", "Население", "Население", "👥"),
    "a": ("MS.MIL.TOTL.P1", "people", "Численность армии", "Армия", "🪖"),
    "e": ("MS.MIL.XPND.CD", "usd", "Военные расходы", "Расходы", "💵"),
    "d": ("RP.DEBT", "usd", "Госдолг", "Госдолг", "🧾"),
    "r": ("RP.DEBT_PCT", "pct", "Госдолг к ВВП", "Долг/ВВП", "📉"),
    "b": ("RP.BUDGET", "usd_signed", "Госбюджет за год", "Бюджет", "🏦"),
    "l": ("RP.LOSSES", "people", "Потери в войнах", "Потери", "⚔️"),
}


# =====================================================================
# МЕЛОЧИ
# =====================================================================

from style import LINE, dev_line, level, meter, quote, quote_html, title as hdr


def kb(*rows) -> M:
    return M([list(r) for r in rows if r])


def bar(frac: float, n: int = 10) -> str:
    k = max(0, min(n, round(frac * n)))
    return "▰" * k + "▱" * (n - k)


def tag_hash(tag: str) -> str:
    return hashlib.md5(tag.encode("utf-8")).hexdigest()[:8]


async def find_tag(h: str):
    for t in await db.arun(db.get_all_tags):
        if tag_hash(t["tag"]) == h:
            return t
    return None


def greeting() -> str:
    h = now_msk().hour
    if h < 5:
        return "🌙 Доброй ночи"
    if h < 12:
        return "🌅 Доброе утро"
    if h < 18:
        return "☀️ Добрый день"
    return "🌆 Добрый вечер"


# =====================================================================
# ЭКРАНЫ
# =====================================================================

async def home_screen(user):
    s = await db.arun(db.get_stats)
    rp = get_rp_datetime()
    role = auth.role_of(user.id)
    is_dev = role == "developer"
    panel = auth.can_use_owner_panel(user.id)
    theme_key = themes.use_for(user.id)
    theme = themes.theme_of(user.id)
    titles = {"developer": "RP BOT AI · режим разработчика",
              "owner": "RP BOT AI · режим владельца",
              "admin": "RP BOT AI · режим админа",
              "player": "RP BOT AI"}
    subtitles = {"developer": f"полный доступ везде · {C.DEVELOPER_LABEL}",
                 "owner": "управление на своём сервере",
                 "admin": "админ-доступ",
                 "player": "штаб мира"}
    if theme_key == "amethyst":
        head_emoji = "🔮"
    elif theme_key != "classic":
        head_emoji = theme["emoji"]
    else:
        head_emoji = "🛠" if is_dev else "👑"
    lines = []
    if theme_key == "amethyst":
        lines.append("✦ ✧ 💜 <b>AMETHYST · PREMIUM</b> 💜 ✧ ✦")
    try:
        import un as _un
        un_ok = _un.available()
    except Exception:
        un_ok = True
    lines += [hdr(head_emoji, titles[role], subtitles[role]),
              f"{greeting()}, <b>{esc(user.first_name or 'друг')}</b>!", ""]
    if rp["year"]:
        frac = 1 - (rp["days_to_new_year"] or 0) / 365
        lines += [f"📅 <b>{rp['full']}</b> <i>по РП</i>", f"<code>{bar(frac)}</code> {int(frac * 100)}% года", ""]
    else:
        lines += ["📅 <i>Год РП не задан</i>", ""]
    lines.append(quote_html(f"📚 <b>{s['total']}</b> фактов\n🏷 <b>{s['tags']}</b> тегов\n⚖️ <b>{s['verdicts']}</b> вердиктов"))
    last = await db.arun(db.get_world_events, 1, 0, None)
    if last:
        lines.append(f"📰 <i>{esc(shorten(last[0]['text'].split(chr(10))[0], 80))}</i>")
    lines += ["", "<i>Выбери раздел 👇</i>", dev_line()]
    rows = [
        [B("🌍 Страны", callback_data="ui:cs:0"), B("🏆 Топы", callback_data="ui:top")],
        [B("🗺 Занятые страны", callback_data="ui:busy:0"), B("🆕 Новые страны", callback_data="ui:newc:0")],
        [B("📰 Новости", callback_data="ui:nw:a:0"), B("📈 Биржа", callback_data="ui:mk")],
        [B("🌡 Напряжённость", callback_data="ui:tn"), B("🛡 Моя страна", callback_data="ui:mc")],
        [B("🕵️ Операции", callback_data="ui:op"), B("⚖️ Вердикт", callback_data="ui:vd")],
        *([[B("🔮 Панель разработчика" if theme_key == "amethyst" else "🛠 Панель разработчика",
               callback_data="ow:home")]] if panel else []),
        ([B("🏛 Экономика", callback_data="ui:ec")]
         + ([B("🇺🇳 ООН", callback_data="ui:un")] if un_ok else [])),
        [B("🕴 Агентство", callback_data="ag:h"), B("📅 Время РП", callback_data="ui:rp")],
        [B("📰 Автоновости", callback_data="anw:home"), B("📖 Помощь", callback_data="ui:hp")],
        [B(f"{theme['emoji'] if theme_key != 'classic' else '🎨'} Тема", callback_data="ui:th"),
         B("💸 Пожертвовать", callback_data="ui:don")],
    ]
    if is_dev or themes.is_donor(user.id):
        rows.append([B("🔔 Уведомления", callback_data="ui:ntf")])
    if is_staff(user.id):
        rows.append([B("🛠 Админ-панель", callback_data="ui:ad")])
    return "\n".join(lines), kb(*rows)


async def top_screen(m: str, n: int, y: int):
    import ranking
    import economy
    code, kind, label, short, emoji = METRICS[m]
    rows, used = await ranking.build_top(code, y, n)
    anchor = economy.data_base_year()
    if y < 1960:
        model_note = " · Maddison/OWID, ППС 2011$" if any(r.get("src") == "hist" for r in rows) else " · исторических данных нет"
    else:
        model_note = f" · РП-модель, база {anchor}" if code in economy.DYNAMIC_CODES else ""
        if anchor < 1960:
            model_note += " · историческая база"
        if y > MAX_YEAR:
            model_note += " · прогноз после 2026"
    lines = [hdr("🏆", f"Топ-{n}: {label}",
                  f"{used} год" + (f" (за {y} данных нет)" if used != y and code != ranking.LOSSES else "") + model_note), ""]
    if rows:
        mx = max((abs(r["value"]) for r in rows), default=1) or 1
        medals = ["🥇", "🥈", "🥉"]
        for i, r in enumerate(rows):
            medal = medals[i] if i < 3 else f"<b>{i + 1}.</b>"
            lines.append(f"{medal} {esc(r['name'])}{ranking.MARK[r['src']]}")
            lines.append(f"      <code>{bar(abs(r['value']) / mx, 8)}</code> {format_value(r['value'], kind)}")
        lines += ["", f"<i>{ranking.legend(rows)}</i>"]
    elif code == ranking.LOSSES:
        lines.append("📭 Пока нет вердиктов войн с потерями.")
    elif y < 1960:
        lines.append(f"📭 За {y} год нет исторических данных по этому показателю.")
        lines.append("До 1960 доступны только <b>ВВП</b>, <b>ВВП на душу</b> и <b>население</b> "
                     "по базе Maddison/OWID (кнопки показателей ниже).")
    else:
        lines.append("❌ Данные недоступны (World Bank не ответил или нет данных). Попробуй другой год.")

    metric_row = [B(("• " if k == m else "") + f"{v[4]} {v[3]}", callback_data=f"ui:top:{k}:{n}:{y}")
                  for k, v in METRICS.items()]
    count_row = [B(("• " if c == n else "") + f"Топ-{c}", callback_data=f"ui:top:{m}:{c}:{y}") for c in (5, 10, 20)]
    cur = max(datetime.now().year, get_rp_datetime().get("year") or 0)
    year_row = [B(f"⏪ {max(1917, y - 5)}", callback_data=f"ui:top:{m}:{n}:{max(1917, y - 5)}"),
                B(f"‹ {max(1917, y - 1)}", callback_data=f"ui:top:{m}:{n}:{max(1917, y - 1)}"),
                B(f"{min(cur, y + 1)} ›", callback_data=f"ui:top:{m}:{n}:{min(cur, y + 1)}"),
                B(f"{min(cur, y + 5)} ⏩", callback_data=f"ui:top:{m}:{n}:{min(cur, y + 5)}")]
    metric_rows = [metric_row[i:i + 3] for i in range(0, len(metric_row), 3)]
    return "\n".join(lines), kb(*metric_rows, count_row, year_row, HOME)


async def _player_nicks(bot, uids: list) -> str:
    """Ники игроков для меню занятых стран (без падений, если Telegram недоступен)."""
    import players
    nicks = []
    for uid in uids[:3]:
        try:
            nicks.append(await players.who(bot, int(uid)))
        except Exception:
            nicks.append(f"id{uid}")
    if len(uids) > 3:
        nicks.append(f"… ещё {len(uids) - 3}")
    return ", ".join(nicks)


def _occupied_by_code() -> dict:
    """{код страны/организации/персонажа: [id игроков]}."""
    out = {}
    raw = world._load("mycountry", {}) or {}
    if not isinstance(raw, dict):
        return out
    for uid, code in raw.items():
        if code:
            try:
                out.setdefault(str(code), []).append(int(uid))
            except (TypeError, ValueError):
                continue
    return out


async def occupied_screen(bot, page: int = 0):
    """Меню занятых стран: кто какой страной/организацией/персонажем управляет."""
    import players
    by_code = _occupied_by_code()
    items = sorted(by_code.items(), key=lambda kv: players.label(kv[0]).lower())
    per = 10
    pages = max(1, (len(items) + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    lines = [hdr("🗺", "Занятые страны", f"всего занято: {len(items)} · стр. {page + 1}/{pages}"), ""]
    if not items:
        lines.append("Пока никто не занял ни одной страны или организации.")
    for code, uids in items[page * per:(page + 1) * per]:
        label = players.label(code)
        if not (label.startswith("🏢") or label.startswith("👤")):
            label = "🌍 " + label
        nicks = await _player_nicks(bot, uids)
        lines.append(f"• {esc(label)} — {esc(nicks)}")
    if len(items) > per:
        lines += ["", "<i>Листай страницы кнопками ниже.</i>"]
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:busy:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:busy:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:busy:{page + 1}"))
    rows = [nav] if nav else []
    rows.append([B("🆕 Новые страны", callback_data="ui:newc:0"), B("🌍 Страны", callback_data="ui:cs:0")])
    rows.append(HOME)
    return "\n".join(lines), kb(*rows)


def _new_country_items() -> dict:
    """{код: название} новых/добавленных стран (без организаций и персонажей)."""
    import persons
    import players
    import worldbank as wb
    seen = {}
    for key, code in wb.custom_countries().items():
        if not code or code in seen or players.is_org(code) or persons.is_person(code):
            continue
        seen[code] = ISO_RU.get(code) or (str(key)[:1].upper() + str(key)[1:])
    return seen


async def add_custom_country(name: str):
    """Добавить новую страну (кнопка/команда). Возвращает (успех, сообщение)."""
    import json
    import worldbank as wb
    name = " ".join(str(name or "").split()).strip()
    if len(name) < 3:
        return False, "❌ Название слишком короткое — нужно минимум 3 символа."
    if len(name) > 60:
        return False, "❌ Слишком длинное название (до 60 символов)."
    if find_countries(name):
        return False, "ℹ️ Такая страна уже есть в списке."
    wb.register_country(name)
    await db.arun(db.set_setting, "custom_countries", json.dumps(wb.custom_countries()))
    return True, f"✅ Страна <b>{esc(name)}</b> добавлена. Бот будет учитывать её везде."


async def remove_custom_country(code: str):
    """Убрать новую страну. Возвращает (успех, сообщение)."""
    import json
    import worldbank as wb
    code = str(code or "").upper()
    name = wb.unregister_country(code)
    if not name:
        return False, "ℹ️ Такая новая страна не найдена."
    await db.arun(db.set_setting, "custom_countries", json.dumps(wb.custom_countries()))
    try:
        pairs = json.loads(db.get_setting("geo_custom") or "[]")
        if isinstance(pairs, list):
            kept = [p for p in pairs if not (isinstance(p, (list, tuple)) and p and str(p[0]) == code)]
            if len(kept) != len(pairs):
                await db.arun(db.set_setting, "geo_custom", json.dumps(kept))
    except (ValueError, TypeError):
        pass
    try:
        import geo
        geo.unregister(code)
    except Exception:
        pass
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass
    return True, f"🗑 Страна <b>{esc(name)}</b> убрана из новых стран."


async def new_countries_screen(bot, page: int = 0):
    """Меню новых/сгенерированных стран (не организации и не персонажи)."""
    import json
    by_code = _occupied_by_code()
    seen = _new_country_items()
    parents = {}
    try:
        for pair in json.loads(db.get_setting("geo_custom") or "[]"):
            if isinstance(pair, list) and len(pair) >= 2:
                parents[pair[0]] = pair[1]
    except (ValueError, TypeError):
        pass
    items = sorted(seen.items(), key=lambda kv: kv[1].lower())
    per = 10
    pages = max(1, (len(items) + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    lines = [hdr("🆕", "Новые страны", f"сгенерировано/добавлено: {len(items)} · стр. {page + 1}/{pages}"), ""]
    if not items:
        lines.append("Пока новых или сгенерированных стран нет.")
        lines.append("<i>Их создают через /addcountry, референдумы, анкеты и ИИ-события.</i>")
    for code, name in items[page * per:(page + 1) * per]:
        nicks = await _player_nicks(bot, by_code.get(code, []))
        tail = f" — {esc(nicks)}" if nicks else " — <i>свободна</i>"
        parent = parents.get(code)
        if parent:
            tail += f" · <i>родитель: {esc(ISO_RU.get(parent, parent))}</i>"
        lines.append(f"• <b>{esc(name)}</b>{tail}")
    if len(items) > per:
        lines += ["", "<i>Листай страницы кнопками ниже.</i>"]
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:newc:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:newc:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:newc:{page + 1}"))
    rows = [nav] if nav else []
    rows.append([B("➕ Добавить страну", callback_data="ui:newca"),
                 B("🗑 Убрать страну", callback_data="ui:newcr:0")])
    rows.append([B("🗺 Занятые страны", callback_data="ui:busy:0"), B("🌍 Страны", callback_data="ui:cs:0")])
    rows.append(HOME)
    return "\n".join(lines), kb(*rows)


async def new_countries_remove_screen(bot, page: int = 0):
    """Список новых стран с кнопками удаления."""
    seen = _new_country_items()
    items = sorted(seen.items(), key=lambda kv: kv[1].lower())
    per = 8
    pages = max(1, (len(items) + per - 1) // per)
    page = min(max(int(page or 0), 0), pages - 1)
    lines = [hdr("🗑", "Убрать новую страну", f"новых стран: {len(items)} · стр. {page + 1}/{pages}"), ""]
    if not items:
        lines.append("Новых или добавленных стран нет — удалять нечего.")
    rows = []
    for i, (code, name) in enumerate(items[page * per:(page + 1) * per], page * per):
        lines.append(f"• <b>{esc(name)}</b>")
        rows.append([B(f"🗑 Убрать: {name}"[:60], callback_data=f"ui:newcrm:{i}:{page}")])
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:newcr:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:newcr:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:newcr:{page + 1}"))
    if nav and items:
        rows.append(nav)
    rows.append([B("⬅️ К новым странам", callback_data="ui:newc:0"), HOME[0]])
    return "\n".join(lines), kb(*rows)


async def occupied_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /occupied — меню занятых стран."""
    themes.use_for(update.effective_user.id)
    text, markup = await occupied_screen(context.bot, 0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def new_countries_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Команда /newcountries — меню новых/сгенерированных стран."""
    themes.use_for(update.effective_user.id)
    text, markup = await new_countries_screen(context.bot, 0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def countries_screen(page: int):
    names = normal_tag_names(await db.arun(db.get_all_tags))
    per = 8
    pages = max(1, (len(names) + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    tags = {t["tag"]: t for t in await db.arun(db.get_all_tags)}
    chunk = names[page * per:(page + 1) * per]
    text = (f"🌍 <b>СТРАНЫ И ТЕМЫ</b>\n\nТегов в базе: <b>{len(names)}</b> · стр. {page + 1}/{pages}\n"
            "<i>Открой тег: сводка и таймлайн.</i>\n\n"
            "⚔️ Сравнить страны: <code>/vs Россия США</code>\n🕰 Хроника: <code>/timeline Россия</code>") if names else \
        "🌍 <b>СТРАНЫ И ТЕМЫ</b>\n\n📭 База пока пуста.\nДобавь факт: <code>#россия ВВП 250 млрд</code>"
    btns = [B(f"#{shorten(t, 14)} · {tags[t]['cnt']}", callback_data=f"ui:ct:{tag_hash(t)}") for t in chunk]
    rows = [btns[i:i + 2] for i in range(0, len(btns), 2)]
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:cs:{page - 1}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:cs:{page + 1}"))
    return text, kb(*rows, nav, [B("🗺 Занятые", callback_data="ui:busy:0"),
                                 B("🆕 Новые", callback_data="ui:newc:0")], HOME)


async def tag_screen(h: str, staff: bool):
    t = await find_tag(h)
    if not t:
        return "❌ Тег не найден (возможно, его удалили).", kb([B("⬅️ К списку", callback_data="ui:cs:0")], HOME)
    last = await db.arun(db.get_recent_facts, [t["tag"]], 1, False)
    lines = [f"🏷 <b>#{esc(t['tag'])}</b>", "",
             f"📚 Записей: <b>{t['cnt']}</b>  ·  ⚖️ вердиктов: <b>{t['verdicts']}</b>"]
    if last:
        lines += ["", "🕘 <b>Последний факт:</b>", f"<i>{esc(shorten(last[0]['text'], 300))}</i>"]
    rows = [[B("🧾 Сводка ИИ", callback_data=f"ui:ci:{h}"), B("🕰 Таймлайн", callback_data=f"ui:tl:{h}:0")]]
    if staff:
        rows.append([B("📄 Все факты", callback_data=f"ui:ft:{h}:0")])
    rows.append([B("⬅️ К списку", callback_data="ui:cs:0"), HOME[0]])
    return "\n".join(lines), kb(*rows)


async def facts_screen(h: str, page: int):
    t = await find_tag(h)
    if not t:
        return await countries_screen(0)
    per = 5
    total = t["cnt"]
    pages = max(1, (total + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    rows = await db.arun(db.get_facts_page, t["tag"], page * per, per)
    lines = [f"📄 <b>#{esc(t['tag'])}</b> · стр. {page + 1}/{pages}", ""]
    for i, r in enumerate(rows, 1):
        mark = "⚖️" if r["is_verdict"] else "▪️"
        year = f" <i>({r['year']})</i>" if r["year"] else ""
        lines.append(f"{mark} <b>{i}.</b> {esc(shorten(r['text'], 220))}{year}")
    del_row = [B(f"🗑 {i}", callback_data=f"ui:df:{r['id']}:{h}:{page}") for i, r in enumerate(rows, 1)]
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:ft:{h}:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:ft:{h}:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:ft:{h}:{page + 1}"))
    return "\n".join(lines), kb(del_row, nav, [B("⬅️ К тегу", callback_data=f"ui:ct:{h}"), HOME[0]])


async def verdict_screen(user):
    themes.use_for(user.id)
    staff = is_staff(user.id)
    limit = C.VERDICT_LIMIT_STAFF if staff else C.VERDICT_LIMIT_PLAYER
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used = await db.arun(db.get_usage, user.id, today, "verdict")
    pause = C.COOLDOWN_VERDICT_STAFF if staff else C.COOLDOWN_VERDICT_PLAYER
    text = (
        "⚖️ <b>ВЕРДИКТ ГЕЙМ-МАСТЕРА</b>\n\n"
        "Нейросеть сверяет заявку с базой фактов, прошлыми вердиктами и мировыми новостями "
        "и ищет NRP.\n\n"
        "<b>Как запросить:</b>\n"
        "▫️ <code>/verdict текст ситуации [год]</code>\n"
        "▫️ <code>/verdict</code> ответом на сообщение\n"
        "▫️ можно добавить <code>#теги</code> — бот возьмёт факты по ним\n\n"
        f"📊 <b>Сегодня:</b> <code>{bar(used / limit if limit else 1)}</code> {used}/{limit}\n"
        f"⏱ Пауза между вердиктами: {int(pause)} с"
    )
    return text, kb(HOME)


async def economy_screen(user):
    themes.use_for(user.id)
    import economy
    iso = world.mycountry(user.id)
    if not iso:
        return ("🏛 <b>ЭКОНОМИКА</b>\n\nСначала выбери страну: <code>/mycountry Россия</code>\n"
                "Потом здесь будут ВВП, место в мире, бюджет и госдолг.", kb(HOME))
    year = get_rp_datetime().get("year") or datetime.now().year
    text, data = await economy.panel(iso, year)
    y = data.get("year", year) if data else year
    rows = [
        [B("🏆 Топ ВВП", callback_data=f"ui:top:g:10:{y}"), B("🪖 Топ армий", callback_data=f"ui:top:a:10:{y}")],
        [B("🧾 Топ госдолга", callback_data=f"ui:top:d:10:{y}"), B("🏦 Топ бюджетов", callback_data=f"ui:top:b:10:{y}")],
        [B("⛏ Ресурсы и цены", callback_data="ui:res")],
        [B("🔄 Обновить", callback_data="ui:ec"), B("🏠 Меню", callback_data="ui:home")],
    ]
    return text, kb(*rows)


async def resources_screen(user):
    import resources
    iso = world.mycountry(user.id)
    if not iso:
        return ("⛏ <b>РЕСУРСЫ</b>\n\nСначала выбери страну: <code>/mycountry Россия</code>", kb(HOME))
    return resources.panel_text(iso), kb([B("⬅️ Экономика", callback_data="ui:ec"), B("🏠 Меню", callback_data="ui:home")])


async def un_screen(user):
    import un
    iso = world.mycountry(user.id)
    return un.panel_text(iso), un.panel_keyboard(un.latest_open())


def rp_screen():
    rp = get_rp_datetime()
    if not rp["year"]:
        return "📅 <b>ВРЕМЯ РП</b>\n\n⚠️ Год РП не установлен.\nАдмин: <code>/year 2010</code>", kb(HOME)
    frac = 1 - (rp["days_to_new_year"] or 0) / 365
    hours_left = (rp["days_to_new_year"] or 0) / C.RP_DAYS_PER_REAL_HOUR
    text = (
        "📅 <b>ВРЕМЯ РП</b>\n\n"
        f"🗓 <b>{rp['full']}</b>\n"
        f"<code>{bar(frac, 12)}</code> {int(frac * 100)}% года\n\n"
        f"🎯 До Нового года РП: <b>{rp['days_to_new_year']}</b> дн. (≈ {hours_left:.1f} ч реального времени)\n"
        f"🕐 Сейчас по МСК: {rp['real_msk']}\n"
        f"⏱ Прошло с запуска: {rp['elapsed_hours']:.1f} ч = {rp['rp_days']:.0f} дн. РП\n\n"
        "<i>24 реальных часа = 1 год РП</i>"
    )
    return text, kb([B("🔄 Обновить", callback_data="ui:rp")], HOME)


async def admin_screen(user):
    themes.use_for(user.id)
    s = await db.arun(db.get_stats)
    role = auth.role_title(user.id)
    fc, _ = facts_target()
    wc, _ = world_target()
    text = (
        f"🛠 <b>АДМИН-ПАНЕЛЬ</b>  ·  {role}\n\n"
        f"📚 Фактов: <b>{s['total']}</b>  ⚖️ Вердиктов: <b>{s['verdicts']}</b>  🏷 Тегов: <b>{s['tags']}</b>\n"
        f"💾 Тема фактов: {'✅' if fc else '❌'}   🌍 Тема мировых: {'✅' if wc else '❌'}"
    )
    rows = [
        [B("🏷 База по тегам", callback_data="ui:cs:0"), B("📊 Статистика", callback_data="ui:st")],
    ]
    if auth.is_developer(user.id):
        rows.append([B("💾 Эта тема = факты", callback_data="ui:sf"), B("🌍 Эта тема = мировые", callback_data="ui:sw")])
    rows += [
        [B("📍 Где храним?", callback_data="ui:wh"), B("👥 Админы", callback_data="ui:ads")],
        [B("🎖 Игроки: инфо и роли", callback_data="ap:l:0")],
        [B("🚪 Игроки (кик)", callback_data="pl:l:0")],
        [B("📥 Импорт", callback_data="ui:im"), B("📦 Экспорт", callback_data="ui:ex")],
        [B("🎲 События мира", callback_data="ui:ev"), B("📜 Журнал ГМ", callback_data="ui:ol")],
        [B("↩️ Откат новости", callback_data="ui:rb:0")],
        [B("🧹 Очистить мою историю", callback_data="ui:ch")],
    ]
    if auth.can_reset_world(user.id):
        rows.append([B("☢️ Опасная зона", callback_data="ui:dz")])
    rows.append(HOME)
    return text, kb(*rows)


def admins_text() -> str:
    dev = ", ".join(f"<code>{i}</code>" for i in auth.developer_ids()) or "—"
    owners = ", ".join(f"<code>{i}</code>" for i in auth.owner_ids()) or "—"
    staff = ", ".join(f"<code>{i}</code>" for i in auth.staff_list()) or "—"
    return (f"👥 <b>РОЛИ БОТА</b>\n\n🛠 Разработчик: {dev}\n"
            f"👑 Владелец: {owners}\n🛡 Админы: {staff}\n\n"
            "Владелец управляет только локальными админами и РП на своём сервере; "
            "панель, чаты, темы и очистка базы — только у разработчика.\n"
            "Роли и статистика игроков: <code>/player</code> или 🎖 <b>Игроки: инфо и роли</b>.\n"
            "Владелец: <code>/owner add @ник</code> / <code>/owner del @ник</code> (только разработчик) "
            "или кнопки в карточке игрока.\n"
            "Админы: <code>/addadmin ID</code> / <code>/deladmin ID</code> (владелец или разработчик).\n\n"
            f"<i>{esc(C.DEVELOPER_LABEL)}</i>")


IMPORT_TEXT = (
    "📥 <b>ИМПОРТ ФАКТОВ</b>\n\n"
    "▫️ Ответь командой <code>/bulk</code> на длинное сообщение — нейросеть разобьёт его на факты с тегами.\n"
    "▫️ Для мировых новостей: <code>/bulkworld</code>.\n"
    "▫️ Один факт вручную: <code>#тег текст (год)</code> в теме для фактов."
)


# =====================================================================
# ВХОД И МАРШРУТИЗАЦИЯ
# =====================================================================

async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("pending_un_resolution", None)
    text, markup = await home_screen(update.effective_user)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def ui_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    p = (q.data or "").split(":")
    kind = p[1] if len(p) > 1 else "home"
    user = q.from_user
    if kind != "unp":
        context.user_data.pop("pending_un_resolution", None)
    if kind != "newca":
        context.user_data.pop("pending_new_country", None)
    themes.use_for(user.id)
    staff = is_staff(user.id)

    toast = None
    if kind == "ci":
        wait = _ci_cd.hit(user.id, 20)
        if wait:
            await q.answer(f"⏳ Подожди {int(wait) + 1} с", show_alert=False)
            return
        toast = "⏳ Готовлю сводку, это займёт до минуты…"
    elif kind == "vs":
        wait = _vs_cd.hit(user.id, 4)
        if wait:
            await q.answer(f"⏳ Подожди {int(wait) + 1} с")
            return
    await q.answer(toast)

    staff_only = {"ad", "st", "wh", "sf", "sw", "ads", "ex", "im", "ch", "ft", "df", "dy", "ev", "evm", "evr", "evk", "evb", "evi", "ol", "rb", "rby", "rbn", "fb", "fby", "fbn", "rqa", "rqd", "rqn",
                  "newca", "newcr", "newcrm", "newcrmy"}
    if (kind in staff_only and not staff) or (kind in ("dz", "cy") and not auth.can_reset_world(user.id)):
        await edit_html(q, "❌ Доступ закрыт.", kb(HOME))
        return

    back_admin = kb([B("⬅️ В админ-панель", callback_data="ui:ad"), HOME[0]])

    if kind == "home":
        text, markup = await home_screen(user)
        await edit_html(q, text, markup)

    elif kind == "th":
        text, markup = themes.theme_screen(user.id)
        await edit_html(q, text, markup)

    elif kind == "ts":
        key = p[2] if len(p) > 2 else ""
        ok = await db.arun(themes.set_theme, user.id, key)
        themes.use_for(user.id)
        text, markup = themes.theme_screen(user.id)
        if not ok:
            text = ("❌ Эта тема недоступна. Темы открываются донатерам после подтверждения доната "
                    "(автоматически по коду в комментарии или разработчиком).\n\n" + text)
        await edit_html(q, text, markup)

    elif kind == "don":
        text, markup = themes.donate_screen(user.id)
        await edit_html(q, text, markup)

    elif kind == "donr":
        status = await themes.submit_request(context.bot, user)
        text, markup = themes.request_result_screen(user.id, status)
        await edit_html(q, text, markup)

    elif kind == "ec":
        text, markup = await economy_screen(user)
        await edit_html(q, text, markup)

    elif kind == "res":
        text, markup = await resources_screen(user)
        await edit_html(q, text, markup)

    elif kind == "un":
        text, markup = await un_screen(user)
        await edit_html(q, text, markup)

    elif kind == "unp":
        import un
        if un.can_propose(user.id):
            context.user_data["pending_un_resolution"] = (
                q.message.chat.id if getattr(q, "message", None) else user.id, time.time())
        text, markup = un.propose_screen(user.id)
        await edit_html(q, text, markup)

    elif kind == "ntf":
        import donorperks
        if len(p) > 3 and p[2] == "t":
            await db.arun(donorperks.toggle_kind, user.id, p[3])
            text, markup = donorperks.notify_screen(user.id)
        elif len(p) > 2 and p[2] == "log":
            text, markup = donorperks.mentions_screen(user.id)
        else:
            text, markup = donorperks.notify_screen(user.id)
        await edit_html(q, text, markup)

    elif kind == "top":
        rp = get_rp_datetime()
        m = p[2] if len(p) > 2 and p[2] in METRICS else "g"
        n = int(p[3]) if len(p) > 3 and p[3].isdigit() else 10
        y = int(p[4]) if len(p) > 4 and p[4].isdigit() else (rp["year"] or 2010)
        y = min(max(y, 1917), max(datetime.now().year, rp["year"] or 0))
        await edit_html(q, "⏳ <i>Загружаю данные World Bank…</i>")
        text, markup = await top_screen(m, n, y)
        await edit_html(q, text, markup)

    elif kind == "cs":
        text, markup = await countries_screen(int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "busy":
        text, markup = await occupied_screen(context.bot, int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "newc":
        text, markup = await new_countries_screen(context.bot, int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "newca":
        chat_id = q.message.chat.id if getattr(q, "message", None) else user.id
        context.user_data["pending_new_country"] = (chat_id, time.time())
        await edit_html(q, "➕ <b>Добавить новую страну</b>\n\nНапиши название страны одним сообщением "
                           "(от 3 до 60 символов, 10 минут).\n<i>Бот запомнит её для событий, войн, операций, "
                           "сравнений и карточек.</i>", kb([B("⬅️ К новым странам", callback_data="ui:newc:0")]))

    elif kind == "newcr":
        text, markup = await new_countries_remove_screen(context.bot, int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "newcrm":
        idx = int(p[2]) if len(p) > 2 and str(p[2]).isdigit() else -1
        page = int(p[3]) if len(p) > 3 and str(p[3]).isdigit() else 0
        items = sorted(_new_country_items().items(), key=lambda kv: kv[1].lower())
        if not (0 <= idx < len(items)):
            text, markup = await new_countries_remove_screen(context.bot, page)
            await edit_html(q, text, markup)
        else:
            code, name = items[idx]
            text = (f"🗑 <b>Убрать «{esc(name)}» из новых стран?</b>\n\n"
                    "Страна исчезнет из списков, поиска и подсказок; уже сохранённые факты и упоминания останутся в базе.")
            markup = kb([B("✅ Да, убрать", callback_data=f"ui:newcrmy:{idx}:{page}"),
                         B("❌ Отмена", callback_data=f"ui:newcr:{page}")])
            await edit_html(q, text, markup)

    elif kind == "newcrmy":
        idx = int(p[2]) if len(p) > 2 and str(p[2]).isdigit() else -1
        page = int(p[3]) if len(p) > 3 and str(p[3]).isdigit() else 0
        items = sorted(_new_country_items().items(), key=lambda kv: kv[1].lower())
        if 0 <= idx < len(items):
            ok, note = await remove_custom_country(items[idx][0])
        else:
            ok, note = False, "ℹ️ Такая новая страна не найдена."
        text, markup = await new_countries_remove_screen(context.bot, page)
        await edit_html(q, note + "\n\n" + text, markup)

    elif kind == "ct":
        text, markup = await tag_screen(p[2], staff)
        await edit_html(q, text, markup)

    elif kind == "ci":
        t = await find_tag(p[2])
        if t:
            context.args = [t["tag"]]
            await cmd.info_command(update, context)

    elif kind == "ft":
        text, markup = await facts_screen(p[2], int(p[3]))
        await edit_html(q, text, markup)

    elif kind == "df":
        fact = await db.arun(db.get_fact, int(p[2]))
        if not fact:
            text, markup = await facts_screen(p[3], int(p[4]))
        else:
            text = f"🗑 <b>Удалить эту запись?</b>\n\n<i>{esc(shorten(fact['text'], 400))}</i>"
            markup = kb([B("✅ Удалить", callback_data=f"ui:dy:{p[2]}:{p[3]}:{p[4]}"),
                         B("↩️ Отмена", callback_data=f"ui:ft:{p[3]}:{p[4]}")])
        await edit_html(q, text, markup)

    elif kind == "dy":
        await db.arun(db.delete_fact, int(p[2]))
        text, markup = await facts_screen(p[3], int(p[4]))
        await edit_html(q, text, markup)

    elif kind == "tl":
        text, markup = await timeline_screen(p[2], int(p[3]))
        await edit_html(q, text, markup)

    elif kind == "vs":
        await edit_html(q, "⏳ <i>Сравниваю страны…</i>")
        text, markup = await vs_screen(p[2], p[3], int(p[4]))
        await edit_html(q, text, markup)

    elif kind == "nw":
        text, markup = await news_screen(p[2] if len(p) > 2 else "a", int(p[3]) if len(p) > 3 and p[3].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "mk":
        text, markup = market_screen(p[2] if len(p) > 2 else "main")
        await edit_html(q, text, markup)

    elif kind == "mc":
        text, markup = await country_screen(user)
        await edit_html(q, text, markup)

    elif kind == "lv":
        text, markup = leavecountry_screen(user)
        await edit_html(q, text, markup)

    elif kind == "lvy":
        import players
        old = world.mycountry(user.id)
        old_label = esc(players.label(old)) if old else ""
        code, note = await db.arun(players.leave_role, user.id)
        if not code:
            text = "🏳️ Ты и так без роли.\nВыбери: <code>/mycountry Страна</code> или <code>/myorg Название</code>."
            markup = kb([B("🏳️ Моя страна", callback_data="ui:mc"), HOME[0]])
        else:
            tail = ""
            if note == "org_deleted":
                tail = "\n🗑 Организация была без других участников — она удалена."
            elif note == "org":
                tail = "\n🏢 Ты вышел из организации; она осталась у других участников."
            elif note == "person":
                tail = "\n👤 Персонаж больше не активен."
            log.info("Игрок %s сам покинул роль %s", user.id, code)
            text = (f"🚪 Ты покинул роль: <b>{old_label}</b>.\n{tail}\n\n"
                    "Выбери новую:\n"
                    "<code>/mycountry Страна</code> · <code>/myorg Название</code> · "
                    "<code>/myperson Имя, профессия, страна</code>")
            markup = kb([B("🏳️ Моя страна", callback_data="ui:mc"), B("🏠 Меню", callback_data="ui:home")])
        await edit_html(q, text, markup)

    elif kind == "tn":
        text, markup = tension_screen()
        await edit_html(q, text, markup)

    elif kind == "op":
        text, markup = await ops_screen(user)
        await edit_html(q, text, markup)

    elif kind == "ev":
        text, markup = events_admin_screen(user.id)
        await edit_html(q, text, markup)

    elif kind == "evm":
        if not auth.is_developer(user.id):
            await edit_html(q, "❌ Менять режим событий может только разработчик.",
                            kb([B("⬅️ Назад", callback_data="ui:ev")]))
            return
        if len(p) > 2 and p[2] in PER_DAY:
            await db.arun(db.set_setting, "events_mode", p[2])
        text, markup = events_admin_screen(user.id)
        await edit_html(q, text, markup)

    elif kind in ("evr", "evk", "evb"):
        if not world_target()[0]:
            await edit_html(q, "❌ Тема мировых новостей не задана. Открой нужную тему и нажми «🌍 Эта тема = мировые».",
                            kb([B("⬅️ Назад", callback_data="ui:ev")]))
        elif kind == "evb":
            await edit_html(q, "⏳ <i>Генерирую 3 события подряд…</i>")
            heads = []
            for _ in range(3):
                r = await create_event(context.bot)
                heads.append(f"✅ {esc(r['head'])}" if r else "❌ не получилось")
            await edit_html(q, "\n".join(heads), kb([B("🎲×3 ещё", callback_data="ui:evb")], [B("⬅️ Назад", callback_data="ui:ev")]))
        else:
            ev_kind = p[2] if kind == "evk" and len(p) > 2 and p[2] in EVENTS else None
            await edit_html(q, "⏳ <i>Генерирую событие…</i>")
            r = await create_event(context.bot, ev_kind)
            msg_text = f"✅ Опубликовано: <b>{esc(r['head'])}</b>" if r else "❌ Не получилось (нейросеть не ответила, попробуй ещё раз)."
            again = f"ui:evk:{ev_kind}" if ev_kind else "ui:evr"
            await edit_html(q, msg_text, kb([B("🎲 Ещё одно", callback_data=again)], [B("⬅️ Назад", callback_data="ui:ev")]))

    elif kind == "evi":
        if not world_target()[0]:
            await edit_html(q, "❌ Тема мировых новостей не задана. Открой нужную тему и нажми «🌍 Эта тема = мировые».",
                            kb([B("⬅️ Назад", callback_data="ui:ev")]))
        else:
            context.user_data["pending_news_idea"] = time.time()
            await edit_html(q, "💡 <b>Напиши идею новости</b> одним сообщением (10 минут) — бот сам оформит её в заметку, "
                               "подберёт вид события и страну, учтёт обстановку и эпоху.\n"
                               "Например: «в Германии нашли подделку выборов» или «обвал нефти из-за ОПЕК».",
                            kb([B("↩️ Отмена", callback_data="ui:ev")]))

    elif kind == "ol":
        text, markup = await ops_log_screen()
        await edit_html(q, text, markup)

    elif kind == "rb":
        text, markup = await rollback_screen(int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "fb":
        off = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
        aid = int(p[3]) if len(p) > 3 and p[3].lstrip("-").isdigit() else None
        text, markup = await post_rollback_screen(off, aid)
        await edit_html(q, text, markup)

    elif kind == "fbn":
        await edit_html(q, "↩️ Откат поста отменён.", kb([B("🏠 Меню", callback_data="ui:home")]))

    elif kind == "fby":                              # старая кнопка: теперь ведёт на второе подтверждение
        text, markup = await rq_screen("p", int(p[2]), 2)
        await edit_html(q, text, markup)

    elif kind == "rqa":                              # «Да» → просим подтвердить ещё раз
        text, markup = await rq_screen(p[2] if len(p) > 2 and p[2] in ("e", "p") else "e",
                                       int(p[3]) if len(p) > 3 and p[3].isdigit() else 0, 2)
        await edit_html(q, text, markup)

    elif kind == "rqd":                              # второе «Да» → откат
        k = p[2] if len(p) > 2 else ""
        rid = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
        if k == "e":
            result = await world.rollback_event(rid)
        elif k == "p":
            result = await world.rollback_post(rid)
        else:
            result = "❌ Непонятно, что откатывать."
        await edit_html(q, result, kb(HOME))

    elif kind == "rqn":
        await edit_html(q, "↩️ Откат отменён, ничего не тронуто.", kb(HOME))

    elif kind == "rbn":
        await edit_html(q, "↩️ Откат отменён.", kb([B("🏠 Меню", callback_data="ui:home")]))

    elif kind == "rby":                              # старая кнопка: теперь ведёт на второе подтверждение
        text, markup = await rq_screen("e", int(p[2]), 2)
        await edit_html(q, text, markup)

    elif kind == "vd":
        text, markup = await verdict_screen(user)
        await edit_html(q, text, markup)

    elif kind == "rp":
        text, markup = rp_screen()
        await edit_html(q, text, markup)

    elif kind == "hp":
        text, markup = cmd.help_view(context.bot.username or "", int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)

    elif kind == "ad":
        text, markup = await admin_screen(user)
        await edit_html(q, text, markup)

    elif kind == "st":
        await edit_html(q, await cmd.text_stats(), back_admin)

    elif kind == "wh":
        await edit_html(q, cmd.text_where_save(), back_admin)

    elif kind in ("sf", "sw"):
        if not auth.is_developer(user.id):
            await edit_html(q, "❌ Менять темы фактов и мировых может только разработчик.", back_admin)
            return
        text = await cmd._save_target("facts" if kind == "sf" else "world", q.message.chat,
                                      thread_id_of(q.message), context)
        await edit_html(q, text, back_admin)

    elif kind == "ads":
        await edit_html(q, admins_text(), back_admin)

    elif kind == "im":
        await edit_html(q, IMPORT_TEXT, back_admin)

    elif kind == "ex":
        await cmd.export_command(update, context)

    elif kind == "ch":
        await db.arun(db.clear_history, q.message.chat.id, user.id)
        await edit_html(q, "🧹 <b>Твоя история диалога очищена.</b>", back_admin)

    elif kind == "dz":
        await edit_html(
            q,
            "☢️ <b>ОПАСНАЯ ЗОНА</b>\n\nУдалить <b>ВСЕ</b> факты и вердикты? Это необратимо.\n"
            "<i>Сначала сделай экспорт (📦).</i>",
            kb([B("☢️ Да, стереть всё", callback_data="ui:cy")], [B("↩️ Отмена", callback_data="ui:ad")]),
        )

    elif kind == "cy":
        await db.arun(db.clear_all_facts)
        await db.arun(world.reset_players_and_wars)             # страны игроков и войны сбрасываются вместе с памятью
        await edit_html(q, "🗑 <b>База фактов полностью очищена, страны игроков и войны сброшены.</b>", back_admin)


# =====================================================================
# 🕰 ТАЙМЛАЙН
# =====================================================================

def _timeline_line(r: dict) -> str:
    if r["is_verdict"]:
        situation = r["text"].replace("[ВЕРДИКТ]", "").split("→")[0].strip()
        return f"⚖️ <i>{esc(shorten(situation, 110))}</i>"
    return f"▪️ {esc(shorten(r['text'], 170))}"


async def timeline_screen(h: str, page: int):
    t = await find_tag(h)
    if not t:
        return "❌ Тег не найден.", kb([B("⬅️ К списку", callback_data="ui:cs:0")], HOME)
    per = 12
    pages = max(1, (t["cnt"] + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    rows = await db.arun(db.get_timeline, t["tag"], page * per, per)
    lines = [f"🕰 <b>ТАЙМЛАЙН · #{esc(t['tag'])}</b>", f"<i>стр. {page + 1}/{pages} · записей: {t['cnt']}</i>"]
    last = object()
    for r in rows:
        if r["year"] != last:
            last = r["year"]
            lines.append(f"\n📅 <b>{last if last else 'Без даты'}</b>")
        lines.append(_timeline_line(r))
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:tl:{h}:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:tl:{h}:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:tl:{h}:{page + 1}"))
    return "\n".join(lines), kb(nav, [B("⬅️ К тегу", callback_data=f"ui:ct:{h}"), HOME[0]])


async def timeline_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    query = " ".join(context.args or []).strip().lower()
    if not query:
        await safe_reply(msg, "Используй: <code>/timeline Россия</code>")
        return
    names = normal_tag_names(await db.arun(db.get_all_tags))
    matched = match_tags(names, query)
    if not matched:
        hints = [n for n in names if query[:3] in n][:8]
        extra = ("\nПохожие теги: " + ", ".join(f"<code>#{esc(n)}</code>" for n in hints)) if hints else ""
        await safe_reply(msg, f"❌ По запросу «{esc(query)}» тегов нет.{extra}")
        return
    tag = query if query in matched else matched[0]
    text, markup = await timeline_screen(tag_hash(tag), 0)
    await safe_reply(msg, text, reply_markup=markup)


# =====================================================================
# ⚔️ СРАВНЕНИЕ СТРАН
# =====================================================================

async def vs_screen(a: str, b: str, y: int):
    y = min(max(y, 1917), max(datetime.now().year, get_rp_datetime().get("year") or 0))
    na, nb = ISO_RU.get(a, a), ISO_RU.get(b, b)
    res = await asyncio.gather(*[
        fetch_value(iso, code, y) for _, code, _, _ in VS_METRICS for iso in (a, b)
    ])
    if not any(res):
        return ("❌ World Bank не вернул данных для этих стран. Попробуй другой год.",
                kb([B(f"⏪ {y - 5}", callback_data=f"ui:vs:{a}:{b}:{max(1917, y - 5)}")], HOME))

    w = 12

    def cell(v, kind):
        if not v:
            return "—"
        return format_value(v[0], kind).replace(" чел.", "").replace(" лет", "")

    table = [f"{'':{w}} {shorten(na, 11):<{w}} {shorten(nb, 11):<{w}}"]
    wins = {a: 0, b: 0}
    for i, (label, _code, kind, better) in enumerate(VS_METRICS):
        va, vb = res[2 * i], res[2 * i + 1]
        ma = mb = ""
        if va and vb and va[0] != vb[0]:
            a_wins = (va[0] > vb[0]) if better == "high" else (va[0] < vb[0])
            if a_wins:
                ma, wins[a] = "▲", wins[a] + 1
            else:
                mb, wins[b] = "▲", wins[b] + 1
        table.append(f"{label:<{w}} {cell(va, kind) + ma:<{w}} {cell(vb, kind) + mb:<{w}}")

    if wins[a] == wins[b]:
        verdict = "🤝 Паритет по показателям"
    else:
        lead = a if wins[a] > wins[b] else b
        verdict = f"🏆 Впереди: <b>{esc(ISO_RU.get(lead, lead))}</b> — {max(wins.values())} из {len(VS_METRICS)}"

    names = normal_tag_names(await db.arun(db.get_all_tags))
    counts = {}
    tags = {t["tag"]: t["cnt"] for t in await db.arun(db.get_all_tags)}
    for iso, nm in ((a, na), (b, nb)):
        counts[iso] = sum(tags[t] for t in match_tags(names, nm.lower()))

    text = (
        f"⚔️ <b>{esc(na)} vs {esc(nb)}</b>  ·  📅 {y}\n"
        f"<pre>{esc(chr(10).join(table))}</pre>\n"
        f"{verdict}\n"
        f"📚 Фактов в базе РП: <b>{counts[a]}</b> — <b>{counts[b]}</b>\n"
        + ("<i>▲ — лучше. Историческая база-оценка до 1960.</i>" if y < 1960 else
           "<i>▲ — лучше. Данные World Bank, ближайший доступный год.</i>")
    )
    nav = [B(f"⏪ {max(1917, y - 5)}", callback_data=f"ui:vs:{a}:{b}:{max(1917, y - 5)}"),
           B(f"‹ {max(1917, y - 1)}", callback_data=f"ui:vs:{a}:{b}:{max(1917, y - 1)}"),
           B(f"{y + 1} ›", callback_data=f"ui:vs:{a}:{b}:{y + 1}"),
           B(f"{y + 5} ⏩", callback_data=f"ui:vs:{a}:{b}:{y + 5}")]
    return text, kb(nav, HOME)


async def vs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    text = " ".join(context.args or [])
    ym = re.search(r"\b(19\d{2}|20\d{2})\b", text)
    rp = get_rp_datetime()
    year = int(ym.group(1)) if ym else (rp["year"] or 2010)
    isos = find_countries(text.replace(ym.group(0), " ") if ym else text)
    if len(isos) < 2:
        await safe_reply(msg, "Используй: <code>/vs Россия США [год]</code>\nНужны две страны из списка World Bank.")
        return
    wait = _vs_cd.hit(update.effective_user.id, 4)
    if wait:
        await safe_reply(msg, f"⏳ Подожди {int(wait) + 1} с.")
        return
    status = await safe_reply(msg, "⏳ <i>Сравниваю страны…</i>")
    text_out, markup = await vs_screen(isos[0], isos[1], year)
    await safe_reply(msg, text_out, reply_markup=markup)
    try:
        await status.delete()
    except Exception:
        pass


# =====================================================================
# 📰 НОВОСТИ · 📈 БИРЖА · 🌡 НАПРЯЖЁННОСТЬ · 🕵️ ОПЕРАЦИИ · 🎲 СОБЫТИЯ
# =====================================================================

KIND_GROUPS = {
    "a": None,
    "t": ["terror", "incident", "shock", "attack", "military", "war", "spy", "coup", "mutiny", "drills", "separatism", "embassy", "leak", "infra_hit", "blockade", "referendum", "history"],
    "e": ["market", "cyber", "strike", "trade_war", "disaster", "pandemic", "energy", "harvest", "recession", "industrial", "blackout", "deposit"],
    "s": ["protest", "propaganda", "death", "decree", "corruption", "election", "refugees", "crime"],
    "p": ["diplomacy", "alliance", "discovery", "sport", "culture", "tech", "space", "boom", "aid", "holiday", "un", "peace"],
}


async def news_screen(f: str = "a", page: int = 0):
    f = f if f in KIND_GROUPS else "a"
    kinds = KIND_GROUPS[f]
    per = 4
    total = await db.arun(db.count_world_events, kinds)
    pages = max(1, (total + per - 1) // per)
    page = min(max(page, 0), pages - 1)
    rows = await db.arun(db.get_world_events, per, page * per, kinds)
    lines = [hdr("📰", "Мировые новости", f"страница {page + 1} из {pages} · всего {total}"), ""]
    if not rows:
        lines.append("📭 Пока тихо. Админ может включить события: 🛠 → 🎲 События мира.")
    for r in rows:
        head, _, body = r["text"].partition("\n")
        where = ISO_RU.get(r["country"], r["country"] or "")
        year = f", {r['rp_year']}" if r["rp_year"] else ""
        lines.append(f"{EMOJI.get(r['kind'], '📰')} <b>{esc(head)}</b>")
        lines.append(quote(shorten(body, 240)))
        lines.append(f"<i>📍 {esc(where)}{year}</i>\n")
    names = [("a", "Все"), ("t", "🔥 Конфликты"), ("e", "💹 Экономика"), ("s", "👥 Общество"), ("p", "🕊 Позитив")]
    filt = [B(("• " if k == f else "") + n, callback_data=f"ui:nw:{k}:0") for k, n in names]
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ui:nw:{f}:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ui:nw:{f}:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ui:nw:{f}:{page + 1}"))
    return "\n".join(lines), kb(filt[:3], filt[3:], nav, HOME)


def market_screen(cat: str = "main"):
    m = world.market()
    cat = cat if cat in world.MARKET_CATS or cat == "cur" else "main"
    lines = [hdr("📈", "Биржа", (world.MARKET_CATS[cat][0] if cat != "cur" else "🪙 Валюты стран") + " · игровые котировки"), ""]
    year = get_rp_datetime().get("year") or 2010
    for k in (world.MARKET_CATS[cat][1] if cat != "cur" else []):
        if k not in world.ASSETS or not world.asset_active(k, year):          # в 1918-м нет ни биткоина, ни EUR/USD
            continue
        name = world.ASSETS[k][0]
        h = m["h"][k]
        ch = world.change_pct(h)
        arrow = "🟢▲" if ch > 0.05 else "🔴▼" if ch < -0.05 else "⚪️▬"
        lines.append(f"{name}  <b>{world.fmt_price(k, h[-1])}</b>  {arrow} {ch:+.1f}%")
        lines.append(f"<code>{world.spark(h[-16:])}</code>")
    if cat == "cur":
        import currencies
        cl = currencies.render_lines()                 # валюты, которые создали страны (с курсом от золотого запаса)
        lines += cl[1:] if cl else ["Пока ни одна страна не ввела свою валюту.", "<i>Создать: /newcurrency КОД Название золото 500</i>"]
    lines.append("\n<i>Котировки живут сами и дёргаются от мировых событий. Металлы тянутся за фондовым рынком, газ и уголь за нефтью.</i>")
    tabs = [B(("• " if k == cat else "") + v[0], callback_data=f"ui:mk:{k}") for k, v in world.MARKET_CATS.items()]
    tabs.append(B(("• " if cat == "cur" else "") + "🪙 Валюты", callback_data="ui:mk:cur"))
    rows = [tabs[i:i + 2] for i in range(0, len(tabs), 2)]
    return "\n".join(lines), kb(*rows, [B("🔄 Обновить", callback_data=f"ui:mk:{cat}")], HOME)


def tension_screen():
    t = sorted(world.tension().items(), key=lambda kv: -kv[1])[:12]
    lines = [hdr("🌡", "Напряжённость стран", "чем выше шкала, тем ближе кризис"), ""]
    if world.wars():
        lines += ["⚔️ <b>Войны:</b> " + "; ".join(f"{esc(ISO_RU.get(a, a))} ↔ {esc(ISO_RU.get(b, b))}" for a, b in world.wars()), ""]
    if not t:
        lines.append("🟢 В мире спокойно.")
    for iso, v in t:
        icon, word = level(v)
        lines.append(f"{icon} <b>{esc(ISO_RU.get(iso, iso))}</b> · <i>{word}</i>\n      <code>{bar(v / 100, 10)}</code> {v:.0f}/100")
    lines.append("\n" + quote("Растёт от событий и операций, со временем остывает. Влияет на шансы событий и защиту целей."))
    return "\n".join(lines), kb([B("🔄 Обновить", callback_data="ui:tn")], HOME)


async def ops_screen(user):
    themes.use_for(user.id)
    role = auth.role_of(user.id)
    no_limit = role == "developer"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used = sum([await db.arun(db.get_usage, user.id, today, k) for k in ("attack", "terror", "op")])
    mine = world.mycountry(user.id)
    limit = C.ATTACK_LIMIT_DAILY
    if no_limit:
        usage_line = f"📊 Сегодня: {used} · лимит: <b>без лимита</b> (разработчик)"
    else:
        usage_line = f"📊 Сегодня: <code>{bar(used / limit if limit else 1)}</code> {used}/{limit} · общий лимит /terror и /op"
    text = (
        "🕵️ <b>ТАЙНЫЕ ОПЕРАЦИИ</b>\n\n"
        "Напиши команду и <b>опиши операцию своими словами</b> — формат не важен. ИИ-ГМ сам поймёт цель, "
        "место, заказчика и бюджет, оценит весь план (🟢 хороший · 🟡 средний · 🔴 слабый) и посчитает потери.\n"
        "💣 Теракт (в личке): <code>/terror</code>\n🎯 Покушение: <code>/op</code>\n"
        "⚔️ В странах, ведущих войну, шанс выше. В новостях — только должности, без имён.\n\n"
        "▫️ чем сильнее защита цели и меньше бюджет — тем ниже шанс\n"
        "▫️ сила страны цели и заказчика: короля/монарха/лидера сильной державы устранить крайне трудно, "
        "слабой страной — почти невозможно\n"
        "▫️ новости и факты: если цель прячется (бункер, укрытие), уехала/уволена/мертва или объект закрыт — "
        "покушение/теракт сорвётся\n"
        "▫️ при провале (и даже при успехе) исполнителей могут взять\n"
        "▫️ заказчика могут раскрыть, назвать чужую страну или не найти следов\n"
        "▫️ итог: отчёт тебе, новость в мировую ленту, журнал — ГМ\n"
        "🛡 Защита страны считается из новостей: напиши в теме фактов "
        "<code>#франция усилил охрану президента</code> — ИИ-ГМ сам оценит, шансы на тебя упадут\n"
        "\n"
        f"🏳️ Твоя страна: <b>{esc(ISO_RU.get(mine, mine)) if mine else 'не задана'}</b> "
        "<i>(/mycountry Россия)</i>\n"
        f"{usage_line}"
    )
    return text, kb([B("🌡 Напряжённость", callback_data="ui:tn")], HOME)


def events_admin_screen(viewer_id: int = 0):
    mode = db.get_setting("events_mode", "off")
    wc, _ = world_target()
    dev = auth.is_developer(viewer_id)
    text = (
        "🎲 <b>СОБЫТИЯ МИРА</b>\n\n"
        f"Режим: <b>{esc(MODE_NAMES.get(mode, mode))}</b>\n"
        f"Тема мировых: {'✅' if wc else '❌ не задана (разработчик: /saveworld)'}\n\n"
        "Бот сам публикует более 35 видов событий: от биржи, спорта, культуры и технологий до терактов, "
        "эпидемий, дипломатических скандалов и переворотов (самые тяжёлые — реже всего). "
        "В событиях участвуют не только страны с игроками, но и десятки других. Режимы — от тихого (~2 в день) до «Хаоса» (~30 в день).\n"
        "<i>Реальных людей по имени нет — только должности и вымышленные персонажи.</i>\n\n"
        "👇 Выбери вид для разовой генерации, запусти сразу несколько или дай свою идею — бот оформит её сам."
    )
    rows = []
    if dev:
        row = [B(("• " if k == mode else "") + MODE_NAMES[k].split(" (")[0], callback_data=f"ui:evm:{k}") for k in PER_DAY]
        rows += [row[:2], row[2:4], row[4:6], row[6:]]
    kinds = [B(f"{EVENTS[k]['emoji']} {EVENTS[k]['name']}", callback_data=f"ui:evk:{k}") for k in EVENTS]
    rows += [kinds[i:i + 3] for i in range(0, len(kinds), 3)]
    rows += [[B("🎲 Случайное", callback_data="ui:evr"), B("🎲×3", callback_data="ui:evb")],
             [B("💡 Своя идея", callback_data="ui:evi")],
             [B("⬅️ В админ-панель", callback_data="ui:ad"), HOME[0]]]
    return text, kb(*rows)


async def ops_log_screen():
    rows = await db.arun(db.get_ops, 10)
    lines = ["📜 <b>ЖУРНАЛ ГМ · операции</b>", ""]
    if not rows:
        lines.append("Пока пусто.")
    icons = {"killed": "✅", "wounded": "🩹", "failed": "❌", "major": "💥", "partial": "🔸", "foiled": "❌", "success": "✅", "fail": "❌"}
    for r in rows:
        lines.append(f"{icons.get(r['outcome'], '•')} <code>#{r['id']}</code> {esc(ISO_RU.get(r['actor'], r['actor']))} → "
                     f"{esc(ISO_RU.get(r['target'], r['target']))} · {esc(r['role'])} · ${r['budget']:,}\n"
                     f"      <i>{esc(shorten(r['summary'] or '', 90))}</i> · {esc(r['user_name'] or '')}")
    return "\n".join(lines), kb([B("⬅️ В админ-панель", callback_data="ui:ad"), HOME[0]])


def leavecountry_screen(user):
    """Экран подтверждения выхода из страны/организации/персонажа."""
    themes.use_for(user.id)
    iso = world.mycountry(user.id)
    if not iso:
        return ("🏳️ Ты и так без роли.\n\nВыбери страну: <code>/mycountry Страна</code> или организацию: "
                "<code>/myorg Название</code>.", kb([B("🏳️ Моя страна", callback_data="ui:mc"), HOME[0]]))
    import players
    label = esc(players.label(iso))
    extra = ""
    try:
        if players.is_org(iso):
            n = len(players.members(iso))
            if n <= 1:
                extra = "\n\n👥 В организации больше никого нет — при выходе она будет удалена."
            else:
                extra = f"\n\n👥 В организации ещё участников: <b>{n - 1}</b>."
        else:
            import persons
            if persons.is_person(iso):
                extra = "\n\n👤 Это персонаж: после выхода им нельзя будет играть, пока не выберешь его снова."
    except Exception:
        pass
    text = ("🚪 <b>Покинуть роль?</b>\n\n"
            f"Сейчас ты играешь за: <b>{label}</b>.\n"
            "После выхода ты потеряешь доступ к командам страны, пока не выберешь новую роль. "
            "Страна без других игроков станет свободной (под управлением ИИ)."
            f"{extra}")
    return text, kb([B("✅ Покинуть", callback_data="ui:lvy"), B("❌ Остаться", callback_data="ui:mc")])


async def country_screen(user):
    themes.use_for(user.id)
    iso = world.mycountry(user.id)
    if not iso:
        return ("🛡 <b>МОЯ СТРАНА</b>\n\nСтрана не задана.\nУкажи: <code>/mycountry Россия</code>", kb(HOME))
    st = world.cstate(iso)
    tens = world.tension().get(iso, 0.0)
    acts = await db.arun(db.get_player_actions, iso, 3)
    caps = world.CAPS
    prof = world._load("profiles", {}).get(iso) or {}
    try:
        import society as _society
        f = _society.profile_fields(iso)
    except Exception:
        f = prof.get("f") if prof.get("kind") == "country" else {}

    def pv(key, default="—"):
        v = (f or {}).get(key)
        ok = v and str(v).strip() not in ("", "-", "—", "–")
        if not ok and key == "conscription":
            try:
                import society as _s
                pol = (_s.get(iso).get("policies") or {}).get("conscription")
                item = _s._policy_level("conscription", pol)
                if item:
                    return str(item[1])
            except Exception:
                pass
        return str(v).strip() if ok else default

    try:
        stab = int((await db.arun(db.get_state, iso)).get("stability", 60))
    except Exception:
        stab = 60
    currency = "—"
    try:
        import currencies
        cur = next((c for c in currencies.load().values() if c.get("iso") == iso), None)
        if cur:
            currency = f"{esc(cur.get('code') or '?')} · 1 $ = <b>{cur['rate']:.3f}</b> · 🥇 {cur['gold']:.0f} т"
        elif iso == "USA":
            currency = "USD — базовая валюта мира ($1)"
        else:
            asset = world.CURRENCY_OF.get(iso)
            if asset:
                currency = f"{world.ASSETS[asset][0]}: {world.fmt_price(asset, world.market()['v'].get(asset, world.ASSETS[asset][1]))}"
            else:
                currency = "своя валюта не введена"
    except Exception:
        pass
    try:
        import society
        soc = society.get(iso)
    except Exception:
        soc = {"mobilization": 0, "migration": 0, "laws": []}
    ann = world.annexed_map()
    owned, owner = world.annexed_by(iso), ann.get(iso)
    econ = None
    try:
        import economy
        snap = await economy.snapshot(get_rp_datetime().get("year") or datetime.now().year)
        econ = (snap.get("countries") or {}).get(iso)
    except Exception:
        log.exception("Не удалось получить экономику страны для карточки")
    wars = [f"{ISO_RU.get(x, x)} ↔ {ISO_RU.get(y, y)}" for x, y in world.wars() if iso in (x, y)]
    try:
        import aiwars
        allies = sorted(ISO_RU.get(x, x) for x in aiwars.allies_of(iso))
        my_vassals = sorted(ISO_RU.get(x, x) for x in aiwars.vassals_of(iso))
    except Exception:
        allies, my_vassals = [], []
    rows = [("👑 Охрана высших лиц", "top"), ("🏛 Охрана чиновников", "gov"), ("👥 Охрана прочих", "civil"),
            ("🕵️ Разведка", "intel")]
    march = (world._load("army_march", {}) or {}).get(iso, {}) or {}
    try:
        import society as _soc
        spend_line = (f"🏥 <b>Медицина (% ВВП):</b> {_soc.spending_pct(iso, 'healthcare'):g}%  ·  "
                      f"🎓 <b>Образование (% ВВП):</b> {_soc.spending_pct(iso, 'education'):g}%  ·  "
                      f"🚚 <b>Транспорт (% ВВП):</b> {_soc.spending_pct(iso, 'transport'):g}%")
    except Exception:
        spend_line = (f"🏥 <b>Медицина (% ВВП):</b> {esc(pv('healthcare'))}  ·  "
                      f"🎓 <b>Образование (% ВВП):</b> {esc(pv('education'))}  ·  "
                      f"🚚 <b>Транспорт (% ВВП):</b> {esc(pv('transport'))}")
    lines = [hdr("🛡", f"Моя страна: {ISO_RU.get(iso, iso)}"), "",
             f"👤 <b>Президент:</b> {esc(pv('president'))}",
             f"🤝 <b>Зам:</b> {esc(pv('vice_president'))}",
             f"🏛 <b>Идеология:</b> {esc(pv('ideology'))}",
             f"🏙 <b>Столица:</b> {esc(pv('capital'))}  ·  🏛 <b>Премьер:</b> {esc(pv('pm'))}",
             f"📊 <b>Стабильность:</b> <code>{bar(stab / 100)}</code> {stab}/100",
             *([f"🏴 <b>Аннексирована:</b> {esc(ISO_RU.get(owner, owner))}"] if owner else []),
             *([f"🏴 <b>В составе:</b> {esc(', '.join(ISO_RU.get(x, x) for x in owned))}"] if owned else []),
             *([f"⚠️ <b>Мятеж:</b> части идут на <b>{esc(march.get('capital') or 'столицу')}</b> · "
                f"{int(march.get('progress') or 0)}%"] if march else []),
             f"🪖 <b>Военнообязанность:</b> {esc(pv('conscription'))}",
             f"💱 <b>Курс:</b> {currency}",
             spend_line,
             f"⚔️ <b>Военные расходы (% ВВП):</b> {esc(pv('military_pct'))}",
             f"🪖 <b>Мобилизация:</b> {soc['mobilization'] * 100:.0f}%  ·  🧳 <b>Миграция:</b> {soc['migration'] * 100:.1f}%",
             *([f"📜 <b>Законы:</b> {esc('; '.join(soc['laws'][-3:]))}"] if soc.get("laws") else []),
             *([f"⚖️ <b>Политики:</b> " + esc(", ".join(
                 f"{society.POLICY_TITLES[k]} — {society._policy_level(k, v)[1]}"
                 for k, v in (soc.get("policies") or {}).items() if society._policy_level(k, v)))]
               if soc.get("policies") else []),
             "",
             f"🏳️ Базовая защита (задаёт ГМ): <b>{world.security(iso)}</b>/100  ·  общее усиление: <b>{st['sec']:+.0f}</b>",
             f"🌡 Напряжённость: <code>{bar(tens / 100)}</code> {tens:.0f}/100", ""]
    for label, k in rows:
        extra = f" · уровень {world.intel_level(iso)}/5" if k == "intel" else ""
        lines.append(f"{label}{extra}\n      <code>{bar(st[k] / caps[k][1], 10)}</code> {st[k]:.0f}/{caps[k][1]:.0f}")
    if econ:
        lines += ["", "💰 <b>ЭКОНОМИКА И СИЛЫ</b>"]
        if econ.get("gdp"):
            lines.append(f"   ВВП: <b>{format_value(econ['gdp'], 'usd')}</b>")
        if econ.get("pop"):
            lines.append(f"   Население: <b>{format_value(econ['pop'], 'people')}</b>")
        if econ.get("army"):
            lines.append(f"   Армия: <b>{format_value(econ['army'], 'people')}</b>")
        if econ.get("budget") is not None:
            lines.append(f"   Бюджет: <b>{format_value(econ['budget'], 'usd_signed')}</b> · "
                         f"долг: <b>{format_value(econ.get('debt') or 0, 'usd')}</b>")
        if econ.get("forecast"):
            lines.append(f"   <i>После 2026 — РП-прогноз по вердиктам, событиям и решениям "
                         f"(база {econ.get('base_year')}).</i>")
        if econ.get("historical"):
            lines.append("   <i>1917–1959 — историческая опорная оценка; с 1960 — World Bank.</i>")
        try:
            import resources
            top_res = sorted(resources.shares_of(iso).items(), key=lambda kv: -kv[1])[:4]
            if top_res:
                lines.append("   ⛏ Ресурсы: " + esc(", ".join(
                    f"{world.ASSETS.get(a, (a,))[0]} {s * 100:.1f}%" for a, s in top_res)))
        except Exception:
            pass
    nuclear_ready = False
    try:
        import nuclear
        nst = await db.arun(nuclear.refresh, iso)
        if (nst.get("project") or {}).get("status") == "done":
            nuclear_ready = True
            bombs = nuclear._warhead_count(nst)
            tested = "✅" if nst.get("tested") else "❌"
            lines += ["", f"☢️ <b>Ядерная сила:</b> программа завершена · боезаряды: {bombs} · "
                          f"испытание: {tested}"]
        elif (nst.get("project") or {}).get("status") == "active":
            lines += ["", f"🧪 <b>Манхэттен:</b> {esc(nuclear.project_text(iso, nst))}"]
    except Exception:
        log.exception("Не удалось получить ядерный статус для карточки")
    try:
        import space
        sst = await db.arun(space.refresh, iso)
        sats = sst.get("satellites") or []
        if sats:
            sa = sum(1 for s in sats if s.get("status") == "active")
            sd = sum(1 for s in sats if s.get("status") == "done")
            lines += ["", f"🛰 <b>Космические спутники:</b> в работе {sa} · на орбите {sd}"]
    except Exception:
        log.exception("Не удалось получить космические проекты для карточки")
    try:
        import ships
        shst = await db.arun(ships.refresh, iso)
        fships = shst.get("ships") or []
        if fships:
            fact = sum(1 for s in fships if s.get("status") == "active" and not s.get("refit"))
            fb = sum(1 for s in fships if s.get("status") == "building")
            fr = sum(1 for s in fships if s.get("refit"))
            lines += ["", f"🚢 <b>Флот:</b> в строю {fact} · строится {fb}" +
                      (f" · модернизируется {fr}" if fr else "")]
    except Exception:
        log.exception("Не удалось получить флот для карточки")
    try:
        import tanks
        tnst = await db.arun(tanks.refresh, iso)
        ftanks = tnst.get("tanks") or []
        if ftanks:
            ta = sum(1 for t in ftanks if t.get("status") == "active")
            tb = sum(1 for t in ftanks if t.get("status") == "building")
            school = tanks.school_for(iso)
            lines += ["", f"🛡 <b>Танки:</b> школа «{esc(school.get('name') or '—')}» · в строю {ta} · строится {tb}"]
    except Exception:
        log.exception("Не удалось получить танковые проекты для карточки")
    if wars or allies or my_vassals or owned:
        lines += ["", "🌍 <b>МЕЖДУНАРОДНОЕ ПОЛОЖЕНИЕ</b>"]
        if wars:
            lines.append("   ⚔️ Войны: " + esc("; ".join(wars[:4])))
        if allies:
            lines.append("   🤝 Союзники: " + esc(", ".join(allies[:8])))
        if my_vassals:
            lines.append("   👑 Вассалы: " + esc(", ".join(my_vassals[:8])))
        if owned:
            lines.append("   🏴 Территории: " + esc(", ".join(ISO_RU.get(x, x) for x in owned[:8])))
    if acts:
        lines += ["", "📜 <b>Последние решения:</b>"] + [f"▪️ {esc(shorten(a['summary'] or '', 100))}" for a in acts]
    lines += ["", "<i>Экономика, бюджет и госдолг: <code>/economy</code>. Усилить охрану: <code>/action</code>. "
                  "Прокачать разведку: <code>/intel 300к</code>.</i>",
              "<i>🏛 Политика и бюджет — кнопка внизу: идеология, доли ВВП на медицину, образование и транспорт, "
              "законы и мобилизация.</i>",
              "<i>🛰 Космические проекты — кнопка внизу: спутники разных типов и свои параметры с пересчётом цены.</i>",
              "<i>🚢 Флот и корабли — кнопка внизу: постройка кораблей, своя сборка и модернизация.</i>",
              "<i>🛡 Танковые проекты — кнопка внизу: национальные школы танков, свои параметры и постройка.</i>",
              "<i>🧪 Экспериментальные проекты — кнопка внизу: «Манхэттен», сухопутный крейсер, "
              "атомные подводные лодки, авианосец и другие проекты.</i>"]
    leave_txt = "🚪 Покинуть страну"
    try:
        import players as _pl
        if _pl.is_org(iso):
            leave_txt = "🚪 Покинуть организацию"
        else:
            import persons as _ps
            if _ps.is_person(iso):
                leave_txt = "🚪 Покинуть персонажа"
    except Exception:
        pass
    nav = [B("🏛 Политика и бюджет", callback_data="soc:home"),
           B("🛰 Космические проекты", callback_data="sp:home"),
           B("🚢 Флот и корабли", callback_data="shp:home"),
           B("🛡 Танковые проекты", callback_data="tnk:home"),
           B("🧪 Экспериментальные проекты", callback_data="exp:home"),
           B(leave_txt, callback_data="ui:lv"),
           B("🔄 Обновить", callback_data="ui:mc")]
    try:
        import nuclear
        if nuclear_ready:
            nav.insert(0, B("☢️ Ядерная сила", callback_data="nuc:force"))
    except Exception:
        log.exception("Не удалось добавить ядерные кнопки в карточку страны")
    nav_rows = [nav[i:i + 2] for i in range(0, len(nav), 2)]
    return "\n".join(lines), kb(*nav_rows, HOME)


async def rollback_target_view(kind: str, rid: int):
    """Описание того, что откатываем: новость мира ('e') или пост игрока ('p'). None — уже нет в базе."""
    import json as _json
    if kind == "e":
        r = await db.arun(db.get_world_event, rid)
        if not r:
            return None
        head, _, body = r["text"].partition("\n")
        lines = [f"{EMOJI.get(r['kind'], '📰')} <b>{esc(head)}</b>", esc(shorten(body, 320)),
                 f"<i>📍 {esc(ISO_RU.get(r['country'], r['country'] or ''))} · {r['rp_year'] or ''} · новость #{r['id']}</i>"]
        try:
            eff = _json.loads(r.get("effects") or "{}")
        except ValueError:
            eff = {}
        lines.append("<i>Будут отменены: лента, мировой факт" + (", напряжённость, биржа и защита." if eff else
                     " (последствия старой новости не сохранялись).") + "</i>")
        return "\n".join(lines)
    r = await db.arun(db.get_fact, rid)
    if not r:
        return None
    tags = await db.arun(db.get_post_tags, r["author_id"], r["text"])
    return "\n".join([f"👤 <b>{esc(r['author_name'] or 'без ника')}</b> (<code>{r['author_id']}</code>)",
                      f"🏷 {esc(' '.join('#' + t for t in tags) or '#' + r['tag'])} · {r['year'] or 'год не указан'} · пост #{r['id']}",
                      esc(shorten(r["text"], 400)),
                      "<i>Пост исчезнет из базы фактов по всем тегам; если из-за него ГМ менял защиту страны — это тоже отменится.</i>"])


async def rq_screen(kind: str, rid: int, step: int):
    """Двойное подтверждение отката. Шаг 1: «Да/Нет». Шаг 2: «Точно?» — кнопки поменяны местами, чтобы не промахнуться."""
    body = await rollback_target_view(kind, rid)
    if not body:
        return "❌ Уже откачено или не найдено.", kb(HOME)
    if step == 1:
        return (hdr("↩️", "Откатить это?") + "\n" + body,
                kb([B("✅ Да", callback_data=f"ui:rqa:{kind}:{rid}"), B("❌ Нет", callback_data="ui:rqn")]))
    return (hdr("⚠️", "Точно откатить?", "это нельзя отменить") + "\n" + body,
            kb([B("❌ Отмена", callback_data="ui:rqn"), B("⚠️ ДА, ОТКАТИТЬ", callback_data=f"ui:rqd:{kind}:{rid}")]))


async def post_rollback_screen(offset: int = 0, author_id=None):
    """«Откатить этот пост игрока? Да / Нет» — листай кнопками к более старым постам, можно только посты одного автора."""
    offset = max(0, offset)
    rows = await db.arun(db.get_fact_log, 1, offset, author_id)
    who = f" · автор <code>{author_id}</code>" if author_id else ""
    if not rows:
        return f"↩️ <b>ОТКАТ ПОСТОВ</b>{who}\n\nОткатывать нечего — постов нет.", kb(HOME)
    r = rows[0]
    tags = await db.arun(db.get_post_tags, r["author_id"], r["text"])
    tag_line = " ".join("#" + t for t in tags) or "#" + r["tag"]
    lines = ["↩️ <b>Откатить этот пост?</b>" + who, "",
             f"👤 <b>{esc(r['author_name'] or 'без ника')}</b> (<code>{r['author_id']}</code>)",
             f"🏷 {esc(tag_line)} · {r['year'] or 'год не указан'} · #{r['id']}",
             esc(shorten(r["text"], 400)), "",
             "<i>Пост исчезнет из базы фактов по всем тегам. Если ГМ из-за него менял защиту страны — это тоже отменится "
             "(напряжённость не откатывается).</i>"]
    suf = f":{author_id}" if author_id else ""
    nav = []
    if offset > 0:
        nav.append(B("◀️ Новее", callback_data=f"ui:fb:{offset - 1}{suf}"))
    nav.append(B("Старше ▶️", callback_data=f"ui:fb:{offset + 1}{suf}"))
    rows_kb = [[B("✅ Да, откатить", callback_data=f"ui:rqa:p:{r['id']}"), B("❌ Нет", callback_data="ui:fbn")], nav]
    if not author_id and r["author_id"]:
        rows_kb.append([B("👤 Только посты этого автора", callback_data=f"ui:fb:0:{r['author_id']}")])
    return "\n".join(lines), kb(*rows_kb, HOME)


async def rollback_screen(offset: int = 0):
    """«Откатить эту новость? Да / Нет» — листай кнопками к более старым новостям."""
    import json as _json
    offset = max(0, offset)
    rows = await db.arun(db.get_world_events, 1, offset, None)
    if not rows:
        return "↩️ <b>ОТКАТ</b>\n\nОткатывать нечего — в ленте нет новостей.", kb(HOME)
    r = rows[0]
    head, _, body = r["text"].partition("\n")
    try:
        eff = _json.loads(r.get("effects") or "{}")
    except ValueError:
        eff = {}
    lines = ["↩️ <b>Откатить эту новость?</b>", "",
             f"{EMOJI.get(r['kind'], '📰')} <b>{esc(head)}</b>", esc(shorten(body, 320)),
             f"<i>📍 {esc(ISO_RU.get(r['country'], r['country'] or ''))} · {r['rp_year'] or ''} · #{r['id']}</i>", ""]
    if eff:
        bits = [f"🌡 {esc(ISO_RU.get(i, i))} {-d:+.0f}" for i, d in list(eff.get("tension", {}).items())[:4]]
        bits += [f"{world.ASSETS[a][0]} {(-s * 100):+.1f}%" for a, s in eff.get("market", {}).items() if a in world.ASSETS]
        lines.append("<b>Будет отменено:</b> " + (" · ".join(bits) or "—"))
    else:
        lines.append("<i>Для старой новости откатятся только лента и мировой факт.</i>")
    nav = []
    if offset > 0:
        nav.append(B("◀️ Новее", callback_data=f"ui:rb:{offset - 1}"))
    nav.append(B("Старше ▶️", callback_data=f"ui:rb:{offset + 1}"))
    return "\n".join(lines), kb([B("✅ Да, откатить", callback_data=f"ui:rqa:e:{r['id']}"),
                                 B("❌ Нет", callback_data="ui:rbn")], nav, HOME)

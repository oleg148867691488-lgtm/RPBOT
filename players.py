"""
PLAYERS.PY — организации игроков и меню «Игроки» (ник + страна) с киком для админов.

1. /myorg Название — игрок регистрирует организацию (или вступает в уже существующую) вместо страны.
   Организация работает как страна игрока (операции, войны, ответы и т.д.), но не попадает в случайные
   события мира и в ИИ-войны. Технически это «своя страна» (worldbank.register_country) + пометка в настройке «orgs».
2. Меню «Игроки» (/players, кнопка в админ-панели): список «ник · страна», нажатие → подтверждение → кик.
   Кик = игрок теряет страну/организацию и снова должен выбрать её (/mycountry или /myorg).
   Владельцев кикнуть нельзя, админов — только владелец.
"""
import hashlib
import json
import logging
import re

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import ContextTypes

import database as db
import world
import worldbank as wb
from auth import is_developer, is_owner, is_staff
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)

PAGE = 8                  # игроков на странице меню
MAX_ORGS = 300            # потолок числа организаций (чтобы не засорили мир)
NAME_MIN, NAME_MAX = 3, 80
_NAME_OK = re.compile(r"^[\w \-.,'’\"«»()№!+]+$")
_seen = {}                # user_id -> (username, full_name): чтобы не писать в БД на каждое сообщение


# ---------------------------------------------------------------- организации

def orgs() -> dict:
    """код → название организации."""
    raw = world._load("orgs", {})
    return raw if isinstance(raw, dict) else {}


def org_codes() -> set:
    return set(orgs())


def is_org(code) -> bool:
    return bool(code) and code in orgs()


def load_orgs():
    """При старте: вернуть организациям их точное написание (load_custom делает из ключа «Оон германии»)."""
    for code, name in orgs().items():
        ISO_RU[code] = name


def label(code: str) -> str:
    """Название для вывода: у организации — с пометкой."""
    name = ISO_RU.get(code, code)
    if is_org(code):
        return f"🏢 {name}"
    import persons
    return f"👤 {name}" if persons.is_person(code) else name


def check_name(raw: str):
    """(чистое имя, None) или (None, текст ошибки)."""
    name = re.sub(r"\s+", " ", raw or "").strip(" .,-—")
    if not (NAME_MIN <= len(name) <= NAME_MAX):
        return None, f"Название должно быть от {NAME_MIN} до {NAME_MAX} символов."
    if not _NAME_OK.match(name) or not re.search(r"[^\W\d_]", name):
        return None, "В названии только буквы, цифры, пробел и знаки <code>- . , ' \" « » ( ) № ! +</code> (без ссылок, @, #, эмодзи)."
    key = name.lower()
    taken = org_codes()
    if key in wb.COUNTRIES or any(v.lower() == key for c, v in ISO_RU.items() if c not in taken):
        return None, "Это название страны. Для страны используй <code>/mycountry</code>."
    if len(key.split()) == 1 and find_countries(name) and key not in wb.custom_countries():
        return None, "Название слишком похоже на название страны. Придумай другое (например, добавь слово: «Армия Х»)."
    return name, None


def register_org(name: str):
    """Пишет в БД (вызывать через db.arun). Возвращает (код, создана_ли_новая, ошибка)."""
    code = wb.register_country(name)
    known = orgs()
    if code in known:
        ISO_RU[code] = known[code]                           # register_country перетёр написание тем, как набрал вступающий
        if known[code].lower() != name.lower():
            return None, False, "Очень похожее название уже занято."
        return code, False, None
    if len(known) >= MAX_ORGS:
        return None, False, f"Достигнут предел организаций ({MAX_ORGS}). Обратись к админу."
    known[code] = name
    ISO_RU[code] = name
    db.set_setting("orgs", json.dumps(known, ensure_ascii=False))
    db.set_setting("custom_countries", json.dumps(wb.custom_countries()))
    return code, True, None


def reset_orgs():
    """При очистке мира организации исчезают вместе со странами игроков (пишет в БД)."""
    codes = org_codes()
    if codes:
        for key, code in list(wb._custom.items()):
            if code in codes:
                del wb._custom[key]
        for c in codes:
            ISO_RU.pop(c, None)
        wb._rebuild()
        db.set_setting("custom_countries", json.dumps(wb.custom_countries()))
    import persons
    persons.reset()                                         # персонажи тоже исчезают вместе со странами игроков
    db.set_setting("orgs", "{}")
    db.set_setting("player_names", "{}")
    db.set_setting("profiles", "{}")                        # анкеты и неразобранные заявки тоже
    db.set_setting("anketas", "{}")
    _seen.clear()


async def myorg_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    raw = " ".join(context.args or [])
    if not raw.strip():
        mine = world.mycountry(user.id)
        head = (f"🏢 Твоя организация: <b>{esc(ISO_RU.get(mine, mine))}</b>\n" if is_org(mine) else
                "🏢 Организация не задана.\n")
        await safe_reply(msg, head + "Создать или вступить: <code>/myorg Название</code>\n"
                                     "<i>Пример: /myorg Свободные шахтёры</i>")
        return
    name, err = check_name(raw)
    if err:
        await safe_reply(msg, f"❌ {err}")
        return
    code, created, err = await db.arun(register_org, name)
    if err:
        await safe_reply(msg, f"❌ {err}")
        return
    await db.arun(world.set_mycountry, user.id, code)
    await touch(user, force=True)
    nice = esc(ISO_RU.get(code, name))
    await safe_reply(msg, f"✅ Организация <b>{nice}</b> создана, ты в ней." if created else
                          f"✅ Ты вступил в организацию <b>{nice}</b>.")


# ---------------------------------------------------------------- ники игроков

def _save_name(uid: int, sig: tuple, force: bool):
    if not force and str(uid) not in world._load("mycountry", {}):
        return
    names = world._load("player_names", {})
    new = {"u": sig[0], "n": sig[1]}
    if names.get(str(uid)) != new:
        names[str(uid)] = new
        db.set_setting("player_names", json.dumps(names, ensure_ascii=False))


async def touch(user, force: bool = False):
    """Запоминает ник игрока для меню. Дёргает БД только если ник изменился (или force при регистрации)."""
    if not user or getattr(user, "is_bot", False):
        return
    sig = (user.username or "", user.full_name or "")
    if not force and _seen.get(user.id) == sig:
        return
    _seen[user.id] = sig
    try:
        await db.arun(_save_name, user.id, sig, force)
    except Exception:
        log.exception("Не удалось запомнить ник игрока")


def _name_from_db(uid: int) -> str:
    """Запасной путь для старых игроков: ник из их постов в базе фактов."""
    try:
        rows = db.execute("SELECT author_name FROM facts WHERE author_id = ? AND author_name <> '' "
                          "ORDER BY id DESC LIMIT 1", (uid,))
    except Exception:
        return ""
    return (rows[0]["author_name"] or "") if rows else ""


def _fmt_nick(username: str, full: str, uid: int) -> str:
    if username:
        return "@" + username.lstrip("@")
    return full or f"id{uid}"


async def who(bot, uid: int) -> str:
    saved = world._load("player_names", {}).get(str(uid))
    if saved and (saved.get("u") or saved.get("n")):
        return _fmt_nick(saved.get("u", ""), saved.get("n", ""), uid)
    old = await db.arun(_name_from_db, uid)
    if old:
        return _fmt_nick(old, "", uid)               # в фактах хранится username без @
    try:
        chat = await bot.get_chat(uid)
        return _fmt_nick(chat.username or "", chat.full_name or "", uid)
    except Exception:
        return f"id{uid}"


# ---------------------------------------------------------------- меню «Игроки» и кик

def can_kick(viewer_id: int, target_id: int) -> bool:
    """Разработчика и владельца не кикает никто. Владелец/разработчик кикает всех, кроме них;
    админы — только обычных игроков."""
    if is_owner(target_id):
        return False
    return is_owner(viewer_id) or not is_staff(target_id)


def clear_country(uid: int):
    """Пишет в БД (через db.arun). Возвращает код, который был у игрока, или None."""
    return world.clear_mycountry(uid)


def leave_role(uid: int):
    """Игрок сам выходит из страны/организации/персонажа. Пишет в БД (через db.arun).
    Возвращает (что было | None, пометка): 'org' | 'org_deleted' | 'person' | ''."""
    code = world.clear_mycountry(uid)
    if not code:
        return None, ""
    note = ""
    try:
        if is_org(code):
            if not members(code):
                delete_org(code, uid)
                note = "org_deleted"
            else:
                note = "org"
        else:
            import persons
            if persons.is_person(code):
                note = "person"
    except Exception:
        log.exception("Не удалось дочистить роль при выходе игрока")
    return code, note


# ---------------------------------------------------------------- участники, очистка и удаление организаций

def _hid(code: str) -> str:
    """Короткий id для callback_data (у кириллических кодов не влезает в 64 байта)."""
    return hashlib.sha1(code.encode("utf-8")).hexdigest()[:8]


def _by_hid(h: str):
    return next((c for c in list(ISO_RU) if _hid(c) == h), None)


def members(code: str) -> list:
    return [int(u) for u, c in world._load("mycountry", {}).items() if c == code]


def clear_members(code: str, viewer_id: int):
    """Пишет в БД (через db.arun). Убирает всех участников, кроме тех, кого viewer кикать не вправе."""
    s = world._load("mycountry", {})
    removed, skipped = [], 0
    for uid, c in list(s.items()):
        if c != code:
            continue
        if not can_kick(viewer_id, int(uid)):
            skipped += 1
            continue
        del s[uid]
        removed.append(int(uid))
    if removed:
        db.set_setting("mycountry", json.dumps(s))
    return removed, skipped


def delete_org(code: str, viewer_id: int):
    """Пишет в БД. Возвращает (убранные участники | None, ошибка)."""
    known = orgs()
    if code not in known:
        return None, "Это не организация."
    if any(not can_kick(viewer_id, u) for u in members(code)):
        return None, "В организации состоят админы/владелец, а их кикнуть нельзя. Пусть сначала перейдут в другую страну (/mycountry)."
    removed, _ = clear_members(code, viewer_id)
    known.pop(code, None)
    for key, c in list(wb._custom.items()):
        if c == code:
            del wb._custom[key]
    ISO_RU.pop(code, None)
    wb._rebuild()
    db.set_setting("orgs", json.dumps(known, ensure_ascii=False))
    db.set_setting("custom_countries", json.dumps(wb.custom_countries()))
    prof = world._load("profiles", {})
    if prof.pop(code, None) is not None:
        db.set_setting("profiles", json.dumps(prof, ensure_ascii=False))
    return removed, None


def find_code(text: str):
    """Организация по точному названию, иначе страна из списка."""
    t = (text or "").strip().lower()
    for c, n in orgs().items():
        if n.lower() == t:
            return c
    found = find_countries(text or "")
    return found[0] if found else None


async def _notify(bot, uids, text):
    for uid in list(uids)[:40]:
        try:
            await bot.send_message(uid, text, parse_mode="HTML")
        except Exception:
            pass                                        # не начинал диалог с ботом — ничего страшного


async def orgs_screen(page: int = 0):
    known = sorted(orgs().items(), key=lambda kv: kv[1].lower())
    pages = max(1, -(-len(known) // PAGE))
    page = min(max(page, 0), pages - 1)
    cnt = {}
    for c in world._load("mycountry", {}).values():
        cnt[c] = cnt.get(c, 0) + 1
    lines = ["🏢 <b>ОРГАНИЗАЦИИ</b>", f"<i>всего: {len(known)} из {MAX_ORGS} · нажми, чтобы открыть</i>", ""]
    rows = []
    for code, name in known[page * PAGE:(page + 1) * PAGE]:
        lines.append(f"• {esc(name)} — {cnt.get(code, 0)} чел.")
        rows.append([B(_short(f"🏢 {name} · {cnt.get(code, 0)} чел.", 56), callback_data=f"pl:v:{_hid(code)}")])
    if not known:
        lines.append("Пока нет ни одной. Игроки создают их командой /myorg или через анкету.")
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"pl:o:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"pl:o:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"pl:o:{page + 1}"))
    rows.append(nav)
    rows.append([B("👥 Игроки", callback_data="pl:l:0")])
    return "\n".join(lines), M(rows)


async def org_screen(bot, code: str):
    mem = members(code)
    lines = [f"{'🏢' if is_org(code) else '🏳️'} <b>{esc(ISO_RU.get(code, code))}</b>",
             f"Участников: <b>{len(mem)}</b>", ""]
    for uid in mem[:15]:
        lines.append(f"• {'🛡 ' if is_staff(uid) else ''}{esc(await who(bot, uid))}")
    if len(mem) > 15:
        lines.append(f"… и ещё {len(mem) - 15}")
    h = _hid(code)
    rows = [[B("🧹 Очистить участников", callback_data=f"pl:cc:{h}")]]
    if is_org(code):
        rows.append([B("🗑 Удалить организацию", callback_data=f"pl:dc:{h}")])
    rows.append([B("⬅️ К организациям", callback_data="pl:o:0")])
    return "\n".join(lines), M(rows)


def _confirm(kind: str, code: str):
    h, name, n = _hid(code), esc(ISO_RU.get(code, code)), len(members(code))
    if kind == "cc":
        return (f"🧹 <b>Очистить «{name}»?</b>\nИз неё уберут всех участников ({n}). Сама она останется.\n"
                "<i>Админов и владельца это не затронет.</i>",
                M([[B("✅ Очистить", callback_data=f"pl:cx:{h}"), B("❌ Отмена", callback_data=f"pl:v:{h}")]]))
    return (f"🗑 <b>Удалить организацию «{name}»?</b>\nВсе участники ({n}) будут убраны, организация исчезнет.\n"
            "<i>В старых записях (войны, операции) может остаться её внутренний код.</i>",
            M([[B("✅ Удалить", callback_data=f"pl:dx:{h}"), B("❌ Отмена", callback_data=f"pl:v:{h}")]]))


async def _org_callbacks(act: str, p: list, q, context, viewer: int) -> bool:
    """Ветки меню организаций. True — если callback обработан здесь."""
    if act == "o":
        await q.answer()
        text, markup = await orgs_screen(int(p[2]) if len(p) > 2 and p[2].isdigit() else 0)
        await edit_html(q, text, markup)
        return True
    if act not in ("v", "cc", "cx", "dc", "dx"):
        return False
    code = _by_hid(p[2]) if len(p) > 2 else None
    if not code:
        await q.answer("Не нашёл такую.", show_alert=True)
        return True
    if act == "v":
        await q.answer()
        text, markup = await org_screen(context.bot, code)
        await edit_html(q, text, markup)
    elif act in ("cc", "dc"):
        await q.answer()
        text, markup = _confirm(act, code)
        await edit_html(q, text, markup)
    elif act == "cx":
        removed, skipped = await db.arun(clear_members, code, viewer)
        await q.answer(f"Убрано: {len(removed)}")
        await _notify(context.bot, removed, f"🚪 Тебя убрали из «{esc(ISO_RU.get(code, code))}». Выбери заново: "
                                            "<code>/mycountry Страна</code> или <code>/myorg Название</code>")
        text, markup = await org_screen(context.bot, code)
        extra = f"\n⚠️ Не тронуты админы/владелец: {skipped}" if skipped else ""
        await edit_html(q, f"✅ Убрано участников: {len(removed)}{extra}\n\n" + text, markup)
    else:                                                                  # dx
        name = ISO_RU.get(code, code)
        removed, err = await db.arun(delete_org, code, viewer)
        if err:
            await q.answer("Нельзя", show_alert=True)
            await edit_html(q, f"⛔ {esc(err)}", M([[B("⬅️ Назад", callback_data=f"pl:v:{_hid(code)}")]]))
            return True
        await q.answer("Удалена")
        await _notify(context.bot, removed, f"🚪 Организация «{esc(name)}» удалена админом. Выбери заново: "
                                            "<code>/mycountry Страна</code> или <code>/myorg Название</code>")
        log.info("Орг %s удалена админом %s, убрано участников: %s", name, viewer, len(removed))
        text, markup = await orgs_screen(0)
        await edit_html(q, f"🗑 Организация «{esc(name)}» удалена (участников убрано: {len(removed)}).\n\n" + text, markup)
    return True


async def orgs_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_staff(update.effective_user.id):
        await safe_reply(update.effective_message, "❌ Только для админа/владельца.")
        return
    text, markup = await orgs_screen(0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def _by_name_command(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str):
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        await safe_reply(msg, "❌ Только для админа/владельца.")
        return
    arg = " ".join(context.args or [])
    code = find_code(arg) if arg.strip() else None
    if not code or (kind == "dc" and not is_org(code)):
        what = "организацию" if kind == "dc" else "организацию или страну"
        cmd = "/delorg" if kind == "dc" else "/clearorg"
        await safe_reply(msg, f"🤷 Не нашёл. Напиши {what}: <code>{cmd} Название</code>")
        return
    text, markup = _confirm(kind, code)
    await safe_reply(msg, text, reply_markup=markup)


async def clearorg_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _by_name_command(update, context, "cc")


async def delorg_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _by_name_command(update, context, "dc")


def _short(text: str, n: int = 40) -> str:
    return text if len(text) <= n else text[:n - 1] + "…"


async def list_screen(bot, viewer_id: int, page: int = 0):
    pl = world._load("mycountry", {})
    items = sorted(((u, c) for u, c in pl.items() if c),
                   key=lambda kv: (ISO_RU.get(kv[1], kv[1]).lower(), int(kv[0])))
    pages = max(1, -(-len(items) // PAGE))
    page = min(max(page, 0), pages - 1)
    chunk = items[page * PAGE:(page + 1) * PAGE]
    lines = ["👥 <b>ИГРОКИ</b>", f"<i>всего: {len(items)} · нажми на игрока, чтобы убрать его из страны</i>", ""]
    rows = []
    for uid, iso in chunk:
        nick = await who(bot, int(uid))
        mark = "🛡 " if is_staff(int(uid)) else ""
        lines.append(f"• {mark}{esc(nick)} — {esc(label(iso))}")
        rows.append([B(_short(f"{'🛡 ' if not can_kick(viewer_id, int(uid)) else '🚪 '}{nick} · {label(iso)}", 56),
                       callback_data=f"pl:k:{uid}:{page}")])
    if not items:
        lines.append("Пока никто не выбрал страну или организацию.")
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"pl:l:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"pl:l:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"pl:l:{page + 1}"))
    rows.append(nav)
    rows.append([B("🏢 Организации", callback_data="pl:o:0")])
    tail = [B("🎖 Игроки: инфо", callback_data="ap:l:0"), B("🛠 Админ-панель", callback_data="ui:ad")]
    if is_developer(viewer_id):
        tail.append(B("🛠 Панель разработчика", callback_data="ow:home"))
    rows.append(tail)
    return "\n".join(lines), M(rows)


async def players_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or not is_staff(user.id):
        await safe_reply(update.effective_message, "❌ Только для админа/владельца.")
        return
    text, markup = await list_screen(context.bot, user.id, 0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    viewer = q.from_user.id
    if not is_staff(viewer):
        await q.answer("Только для админов.", show_alert=True)
        return
    p = (q.data or "").split(":")
    act = p[1] if len(p) > 1 else "l"
    pi = 2 if act == "l" else 3                    # pl:l:<стр> · pl:k:<id>:<стр> · pl:y:<id>:<стр>
    page = int(p[pi]) if len(p) > pi and p[pi].isdigit() else 0
    try:
        if await _org_callbacks(act, p, q, context, viewer):
            return
        if act == "k" and len(p) > 2 and p[2].isdigit():
            uid = int(p[2])
            iso = world.mycountry(uid)
            if not iso:
                await q.answer("Он уже без страны.")
                text, markup = await list_screen(context.bot, viewer, page)
                await edit_html(q, text, markup)
                return
            if not can_kick(viewer, uid):
                reason = ("Владельца/разработчика и других админов кикнуть нельзя." if not is_owner(viewer)
                          else "Владельца/разработчика кикнуть нельзя.")
                await q.answer(reason, show_alert=True)
                return
            await q.answer()
            nick = await who(context.bot, uid)
            await edit_html(q, f"🚪 <b>Кикнуть игрока?</b>\n\n{esc(nick)} (<code>{uid}</code>)\n"
                               f"Страна: <b>{esc(label(iso))}</b>\n\n"
                               "<i>Он потеряет страну и не сможет пользоваться ботом, пока не выберет её заново.</i>",
                            M([[B("✅ Кикнуть", callback_data=f"pl:y:{uid}:{page}"),
                                B("❌ Отмена", callback_data=f"pl:l:{page}")]]))
            return
        if act == "y" and len(p) > 2 and p[2].isdigit():
            uid = int(p[2])
            if not can_kick(viewer, uid):
                await q.answer("Этого игрока кикнуть нельзя.", show_alert=True)
                return
            nick = await who(context.bot, uid)
            iso = await db.arun(clear_country, uid)
            await q.answer("Готово" if iso else "Он уже без страны.")
            if iso:
                log.info("Кик: админ %s убрал игрока %s из %s", viewer, uid, iso)
                try:
                    await context.bot.send_message(
                        uid, f"🚪 Админ убрал тебя из «{esc(ISO_RU.get(iso, iso))}». Выбери заново: "
                             "<code>/mycountry Страна</code> или <code>/myorg Название</code>", parse_mode="HTML")
                except Exception:
                    pass                                   # человек мог не начинать диалог с ботом
            text, markup = await list_screen(context.bot, viewer, page)
            if iso:
                text = f"✅ {esc(nick)} убран из «{esc(ISO_RU.get(iso, iso))}».\n\n" + text
            await edit_html(q, text, markup)
            return
        await q.answer()
        text, markup = await list_screen(context.bot, viewer, page)
        await edit_html(q, text, markup)
    except Exception:
        log.exception("Ошибка меню игроков")
        await edit_html(q, "❌ Что-то пошло не так.", M([[B("🛠 Админ-панель", callback_data="ui:ad")]]))

"""
THEMES.PY — темы оформления, донатеры и заявки на донат.

Разработчик (7184396483): фиолетовая тема «Аметист» по умолчанию + все темы.
Донатеры: 10 цветных тем. Обычные игроки — классика.
Кнопка «Я задонатил» создаёт заявку; доступ даёт только подтверждение разработчика.
"""
import json
import time
from contextvars import ContextVar

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import auth
import config as C
import database as db
import world
from tg import edit_html, safe_reply
from textutils import esc

CLASSIC_LINE = "━━━━━━━━━━━━━━━━"
THEMES = {
    "classic": {"name": "Классика", "emoji": "⚪", "decor": "", "line": CLASSIC_LINE},
    "red": {"name": "Алый", "emoji": "❤️", "decor": "✦", "line": "❤️━━━━━━━━━━━━❤️"},
    "orange": {"name": "Закат", "emoji": "🧡", "decor": "✧", "line": "🧡━━━━━━━━━━━━🧡"},
    "yellow": {"name": "Золото", "emoji": "💛", "decor": "✦", "line": "💛━━━━━━━━━━━━💛"},
    "green": {"name": "Изумруд", "emoji": "💚", "decor": "✧", "line": "💚━━━━━━━━━━━━💚"},
    "cyan": {"name": "Лазурь", "emoji": "🩵", "decor": "✦", "line": "🩵━━━━━━━━━━━━🩵"},
    "blue": {"name": "Океан", "emoji": "💙", "decor": "✧", "line": "💙━━━━━━━━━━━━💙"},
    "purple": {"name": "Фиалка", "emoji": "💜", "decor": "✦", "line": "💜━━━━━━━━━━━━💜"},
    "pink": {"name": "Сакура", "emoji": "🩷", "decor": "✧", "line": "🩷━━━━━━━━━━━━🩷"},
    "brown": {"name": "Бронза", "emoji": "🤎", "decor": "✦", "line": "🤎━━━━━━━━━━━━🤎"},
    "black": {"name": "Обсидиан", "emoji": "🖤", "decor": "✧", "line": "🖤━━━━━━━━━━━━🖤"},
    "amethyst": {"name": "Аметист", "emoji": "🔮", "decor": "✦", "line": "✦━━━━━━━━━━💜━━━━━━━━━━✦"},
}
DONOR_KEYS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "brown", "black")
DEV_KEY = "amethyst"
REQUEST_COOLDOWN = 600
_cur = ContextVar("ui_theme", default="classic")


def _read_map(key: str) -> dict:
    try:
        raw = json.loads(db.get_setting(key) or "{}")
        return raw if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def _read_ids(key: str) -> set:
    try:
        return {int(x) for x in json.loads(db.get_setting(key) or "[]")}
    except (ValueError, TypeError):
        return set()


def donor_ids() -> set:
    return _read_ids("donors")


def is_donor(user_id: int) -> bool:
    return int(user_id) in donor_ids()


def add_donor(user_id: int) -> bool:
    uid = int(user_id)
    ids = donor_ids()
    if uid in ids:
        return False
    ids.add(uid)
    db.set_setting("donors", json.dumps(sorted(ids)))
    return True


def remove_donor(user_id: int) -> bool:
    uid = int(user_id)
    ids = donor_ids()
    if uid not in ids:
        return False
    ids.discard(uid)
    db.set_setting("donors", json.dumps(sorted(ids)))
    prefs = _read_map("ui_themes")
    if prefs.pop(str(uid), None) is not None:
        db.set_setting("ui_themes", json.dumps(prefs))
    return True


def theme_key(user_id: int) -> str:
    chosen = _read_map("ui_themes").get(str(user_id))
    if auth.is_developer(user_id):
        return chosen if chosen in THEMES else DEV_KEY
    if is_donor(user_id):
        return chosen if chosen in DONOR_KEYS else "classic"
    return "classic"


def theme_of(user_id: int) -> dict:
    key = theme_key(user_id)
    return {**THEMES[key], "key": key}


def current() -> dict:
    key = _cur.get()
    if key not in THEMES:
        key = "classic"
    return {**THEMES[key], "key": key}


def use_for(user_id: int) -> str:
    key = theme_key(user_id)
    _cur.set(key)
    return key


def set_theme(user_id: int, key: str) -> bool:
    if key not in THEMES:
        return False
    if auth.is_developer(user_id):
        allowed = True
    elif is_donor(user_id):
        allowed = key in DONOR_KEYS
    else:
        allowed = False
    if not allowed:
        return False
    prefs = _read_map("ui_themes")
    prefs[str(user_id)] = key
    db.set_setting("ui_themes", json.dumps(prefs, ensure_ascii=False))
    return True


def pending_request(user_id: int) -> dict | None:
    rec = _read_map("donation_requests").get(str(user_id))
    return rec if rec and rec.get("status") == "pending" else None


def _register_request(uid: int, name: str, username: str) -> str:
    reqs = _read_map("donation_requests")
    rec = reqs.get(str(uid)) or {}
    now = time.time()
    if rec.get("status") == "pending":
        return "pending"
    if now - float(rec.get("ts") or 0) < REQUEST_COOLDOWN:
        return "wait"
    reqs[str(uid)] = {"ts": now, "name": name or "", "username": username or "", "status": "pending"}
    db.set_setting("donation_requests", json.dumps(reqs, ensure_ascii=False))
    return "sent"


def _finish_request(uid: int, approve: bool) -> dict:
    reqs = _read_map("donation_requests")
    rec = reqs.get(str(uid)) or {"ts": time.time(), "name": "", "username": ""}
    rec.update({"status": "approved" if approve else "rejected", "checked": time.time()})
    reqs[str(uid)] = rec
    db.set_setting("donation_requests", json.dumps(reqs, ensure_ascii=False))
    if approve:
        ids = donor_ids() | {int(uid)}
        db.set_setting("donors", json.dumps(sorted(ids)))
    return rec


async def _notify_developer(bot, uid: int, name: str, username: str):
    text = (
        "💸 <b>ЗАЯВКА НА ДОНАТ</b>\n"
        f"{THEMES[DEV_KEY]['line']}\n\n"
        f"👤 <b>{esc(name or '—')}</b>\n"
        f"🔗 @{esc(username or '—')} · 🆔 <code>{uid}</code>\n\n"
        "Проверь поступление в Tonkeeper и подтверди доступ к 10 темам. "
        "Простое нажатие кнопки тем не даёт."
    )
    markup = M([[B("✅ Подтвердить", callback_data=f"dn:a:{uid}"),
                 B("❌ Отклонить", callback_data=f"dn:r:{uid}")]])
    for dev_id in auth.developer_ids():
        try:
            await bot.send_message(dev_id, text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass


async def submit_request(bot, user) -> str:
    """Создать заявку (без выдачи темы). Статусы: sent/pending/wait/donor/dev."""
    if auth.is_developer(user.id):
        return "dev"
    if is_donor(user.id):
        return "donor"
    name = getattr(user, "full_name", None) or getattr(user, "first_name", "") or ""
    username = getattr(user, "username", "") or ""
    status = await db.arun(_register_request, user.id, name, username)
    if status == "sent":
        await _notify_developer(bot, user.id, name, username)
    return status


def _styled_header(title: str, viewer_id: int) -> str:
    th = theme_of(viewer_id)
    deco = th.get("decor") or "✦"
    return f"{deco} <b>{esc(title)}</b> {deco}\n{th['line']}"


def theme_screen(viewer_id: int):
    th = theme_of(viewer_id)
    dev = auth.is_developer(viewer_id)
    donor = is_donor(viewer_id)
    cur = th["key"]
    lines = [_styled_header("ТЕМЫ ОФОРМЛЕНИЯ", viewer_id), ""]
    if dev:
        lines.append("🛠 <b>Режим разработчика:</b> доступны все темы + особая фиолетовая «Аметист».")
    elif donor:
        lines.append("💜 <b>Донатер:</b> выбери одну из 10 цветных тем.")
    else:
        lines.append("🔒 <b>Темы доступны донатерам.</b>\n"
                     "Пожертвуй разработчику, нажми «✅ Я задонатил» — после проверки откроются 10 тем.")
    lines += ["", f"Текущая тема: <b>{esc(th['name'])}</b> {th['emoji']}"]
    if not dev and not donor:
        lines.append("Цвета: " + " ".join(THEMES[k]["emoji"] for k in DONOR_KEYS))
        rows = [[B("💸 Пожертвовать", callback_data="ui:don"), B("✅ Я задонатил", callback_data="ui:donr")],
                [B("🏠 Меню", callback_data="ui:home")]]
        return "\n".join(lines), M(rows)
    rows = []
    if dev:
        mark = " ✓" if cur == DEV_KEY else ""
        rows.append([B(f"🔮 {THEMES[DEV_KEY]['name']} · тема разработчика{mark}",
                       callback_data=f"ui:ts:{DEV_KEY}")])
    btns = []
    for k in DONOR_KEYS:
        t = THEMES[k]
        mark = " ✓" if cur == k else ""
        btns.append(B(f"{t['emoji']} {t['name']}{mark}", callback_data=f"ui:ts:{k}"))
    rows += [btns[i:i + 2] for i in range(0, len(btns), 2)]
    if dev:
        rows.append([B("🔮 Панель разработчика", callback_data="ow:home")])
    rows.append([B("🏠 Меню", callback_data="ui:home")])
    return "\n".join(lines), M(rows)


def donate_screen(viewer_id: int):
    lines = [_styled_header("ПОДДЕРЖАТЬ РАЗРАБОТЧИКА", viewer_id), ""]
    if is_donor(viewer_id) or auth.is_developer(viewer_id):
        lines.append("✅ Доступ к темам уже открыт — нажми «🎨 Темы».\n")
    if C.DONATION_TON_ADDRESS:
        lines += ["TON-кошелёк разработчика:", f"<code>{esc(C.DONATION_TON_ADDRESS)}</code>", ""]
    lines += [
        "Донат открывает доступ к <b>10 темам оформления</b>.",
        "",
        "1. Переведи TON по кнопке ниже (в комментарии можно указать @ник или ID).",
        "2. Нажми «✅ Я задонатил» — заявка уйдёт разработчику.",
        "3. Разработчик проверит поступление и подтвердит доступ к темам.",
        "",
        "<i>Простое нажатие кнопки темы не открывает — нужна проверка разработчиком.</i>",
    ]
    rows = []
    if C.DONATION_URL:
        rows.append([B("💸 Открыть Tonkeeper", url=C.DONATION_URL)])
    rows.append([B("✅ Я задонатил", callback_data="ui:donr"), B("🎨 Темы", callback_data="ui:th")])
    rows.append([B("🏠 Меню", callback_data="ui:home")])
    return "\n".join(lines), M(rows)


def request_result_screen(viewer_id: int, status: str):
    texts = {
        "sent": "✅ <b>Заявка отправлена разработчику.</b>\nОн проверит перевод и подтвердит доступ к 10 темам. "
                "После подтверждения придёт уведомление.",
        "pending": "⏳ Твоя заявка уже на проверке у разработчика. Подожди немного.",
        "wait": "⏳ Заявка уже отправлялась недавно. Попробуй позже.",
        "donor": "💜 Донат уже подтверждён — тебе доступны 10 тем.",
        "dev": "🛠 Ты разработчик — тебе доступны все темы.",
    }
    text = _styled_header("ДОНАТ", viewer_id) + "\n\n" + texts.get(status, texts["pending"])
    rows = [[B("🎨 Темы", callback_data="ui:th"), B("💸 Донат", callback_data="ui:don")],
            [B("🏠 Меню", callback_data="ui:home")]]
    return text, M(rows)


async def _resolve_target(update, context, offset: int = 0):
    msg = update.effective_message
    if msg and msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user.id
    args = context.args or []
    if len(args) <= offset:
        return None
    raw = args[offset].lstrip("@#")
    if raw.isdigit():
        return int(raw)
    uid = await db.arun(db.find_author_id, raw)
    if uid:
        return uid
    low = raw.lower()
    for key, rec in (world._load("player_names", {}) or {}).items():
        if low in ((rec.get("u") or "").lower(), (rec.get("n") or "").lower()):
            try:
                return int(key)
            except (TypeError, ValueError):
                continue
    try:
        chat = await context.bot.get_chat("@" + raw)
        if getattr(chat, "id", None):
            return chat.id
    except Exception:
        pass
    return None


async def callback(update, context):
    """Кнопки разработчика: подтвердить/отклонить заявку на донат."""
    q = update.callback_query
    if not auth.is_developer(q.from_user.id):
        await q.answer("Только разработчик может подтверждать донаты.", show_alert=True)
        return
    p = (q.data or "").split(":")
    act = p[1] if len(p) > 1 else ""
    try:
        uid = int(p[2])
    except (IndexError, ValueError):
        await q.answer("Не понял заявку.", show_alert=True)
        return
    if act == "a":
        rec = await db.arun(_finish_request, uid, True)
        await q.answer("✅ Донат подтверждён")
        uname = rec.get("username") or ""
        try:
            await edit_html(q, f"✅ <b>Донат подтверждён</b>\nПользователь <code>{uid}</code>"
                               f"{' (@' + esc(uname) + ')' if uname else ''} — теперь донатер, доступны 10 тем.")
        except Exception:
            pass
        try:
            await context.bot.send_message(
                uid,
                "💜 <b>Спасибо за поддержку разработчика!</b>\n"
                "Донат подтверждён — теперь тебе доступны 10 тем оформления.",
                parse_mode="HTML",
                reply_markup=M([[B("🎨 Выбрать тему", callback_data="ui:th")]]),
            )
        except Exception:
            pass
    elif act == "r":
        await db.arun(_finish_request, uid, False)
        await q.answer("❌ Заявка отклонена")
        try:
            await edit_html(q, f"❌ <b>Заявка отклонена</b>\nПользователь <code>{uid}</code> не получил доступ к темам.")
        except Exception:
            pass
        try:
            await context.bot.send_message(uid, "❌ Заявка на донат не подтверждена. Если перевод был — напиши разработчику.")
        except Exception:
            pass
    else:
        await q.answer("Неизвестное действие.")


async def command(update, context):
    """/theme — выбрать тему оформления."""
    user = update.effective_user
    text, markup = theme_screen(user.id)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def donor_command(update, context):
    """/donor add|del|list — ручное управление донатерами (только разработчик)."""
    user, msg = update.effective_user, update.effective_message
    if not user or not auth.is_developer(user.id):
        await safe_reply(msg, "❌ Управлять донатерами может только разработчик.")
        return
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("add", "добавить", "выдать"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/donor add @ник</code>, <code>/donor add ID</code> или ответом.")
            return
        ok = await db.arun(add_donor, uid)
        await safe_reply(msg, f"💜 <code>{uid}</code> теперь донатер — доступны 10 тем." if ok
                         else f"ℹ️ <code>{uid}</code> уже донатер.")
        return
    if sub in ("del", "remove", "снять", "убрать", "удалить"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/donor del @ник</code>, <code>/donor del ID</code> или ответом.")
            return
        ok = await db.arun(remove_donor, uid)
        await safe_reply(msg, f"✅ <code>{uid}</code> больше не донатер." if ok
                         else f"❌ <code>{uid}</code> не в списке донатеров.")
        return
    ids = sorted(donor_ids())
    listing = "\n".join(f"• <code>{i}</code>" for i in ids) if ids else "пока никого"
    await safe_reply(msg, f"💜 <b>ДОНАТЕРЫ</b>\n{THEMES[DEV_KEY]['line']}\n\n{listing}\n\n"
                          "<code>/donor add @ник</code> · <code>/donor del @ник</code>")

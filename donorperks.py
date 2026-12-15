"""
DONORPERKS.PY — не-P2W функции для донатеров:
автоуведомления об упоминании страны в новостях/мировых новостях/войнах,
личные ключевые слова, архив упоминаний (/mentions) и настройки (/notify).
Только удобство и оформление, без бонусов к игре. #saynotop2w
"""
import asyncio
import json
import logging
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import auth
import database as db
import themes
import world
from tg import safe_reply
from textutils import esc, shorten
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)
NOTIFY_KEY = "donor_notify_prefs"
MENTIONS_KEY = "donor_mentions"
KINDS = {
    "facts": ("📰", "Новости и факты"),
    "world": ("🌍", "Мировые новости"),
    "war": ("⚔️", "Войны"),
}
DEFAULT_TITLE = {
    "facts": "Упоминание в новости",
    "world": "Упоминание в мировой новости",
    "war": "Упоминание в войне",
}
MAX_KEYWORDS = 10
MAX_MENTIONS = 15
_bg = set()


def _read_map(key: str) -> dict:
    try:
        raw = json.loads(db.get_setting(key) or "{}")
        return raw if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def _write_map(key: str, data: dict):
    db.set_setting(key, json.dumps(data, ensure_ascii=False))


def allowed(user_id: int) -> bool:
    return themes.is_donor(user_id) or auth.is_developer(user_id)


def _prefs_record(uid: int, raw: dict = None) -> dict:
    raw = raw if isinstance(raw, dict) else _read_map(NOTIFY_KEY)
    rec = raw.get(str(uid))
    rec = dict(rec) if isinstance(rec, dict) else {}
    kws = rec.get("keywords")
    rec["keywords"] = ([str(x).strip().lower() for x in kws if str(x).strip()]
                       if isinstance(kws, list) else [])
    return rec


def get_prefs(user_id: int) -> dict:
    rec = _prefs_record(user_id)
    return {"facts": bool(rec.get("facts", True)), "world": bool(rec.get("world", True)),
            "war": bool(rec.get("war", True)), "keywords": list(rec.get("keywords") or [])}


def toggle_kind(user_id: int, kind: str) -> bool:
    if kind not in KINDS or not allowed(user_id):
        return False
    raw = _read_map(NOTIFY_KEY)
    rec = _prefs_record(user_id, raw)
    rec[kind] = not bool(rec.get(kind, True))
    raw[str(user_id)] = rec
    _write_map(NOTIFY_KEY, raw)
    return rec[kind]


def add_keyword(user_id: int, word: str):
    if not allowed(user_id):
        return False, "Ключевые слова доступны донатерам."
    w = re.sub(r"\s+", " ", str(word or "")).strip().lower()
    if len(w) < 2:
        return False, "Слово должно быть минимум 2 символа."
    if len(w) > 40:
        return False, "Слишком длинное ключевое слово (до 40 символов)."
    raw = _read_map(NOTIFY_KEY)
    rec = _prefs_record(user_id, raw)
    kws = rec["keywords"]
    if w in kws:
        return False, "Такое слово уже есть."
    if len(kws) >= MAX_KEYWORDS:
        return False, f"Можно добавить не больше {MAX_KEYWORDS} ключевых слов."
    kws.append(w)
    rec["keywords"] = kws
    raw[str(user_id)] = rec
    _write_map(NOTIFY_KEY, raw)
    return True, w


def del_keyword(user_id: int, word: str):
    if not allowed(user_id):
        return False, "Ключевые слова доступны донатерам."
    w = re.sub(r"\s+", " ", str(word or "")).strip().lower()
    raw = _read_map(NOTIFY_KEY)
    rec = _prefs_record(user_id, raw)
    kws = rec["keywords"]
    if w not in kws:
        return False, "Такого слова нет в списке."
    rec["keywords"] = [x for x in kws if x != w]
    raw[str(user_id)] = rec
    _write_map(NOTIFY_KEY, raw)
    return True, w


def _matched_uids(text: str, kind: str, extra_isos=None, tags=None, exclude=None) -> list:
    donors = themes.donor_ids()
    if not donors:
        return []
    low = (text or "").lower()
    codes = set()
    for iso in extra_isos or []:
        if iso:
            codes.add(str(iso).upper())
    for tag in tags or []:
        try:
            codes.update(str(x).upper() for x in find_countries(str(tag)))
        except Exception:
            pass
    if text:
        try:
            codes.update(str(x).upper() for x in find_countries(str(text)[:8000]))
        except Exception:
            pass
    raw = _read_map(NOTIFY_KEY)
    my = world._load("mycountry", {}) or {}
    by_uid = {}
    for uid_s, iso in my.items():
        try:
            by_uid[int(uid_s)] = str(iso or "").upper()
        except (TypeError, ValueError):
            continue
    out = []
    for uid in donors:
        if exclude and int(uid) in exclude:
            continue
        rec = _prefs_record(uid, raw)
        if not bool(rec.get(kind, True)):
            continue
        iso = by_uid.get(int(uid), "")
        hit = bool(iso and iso in codes)
        if not hit and rec.get("keywords"):
            hit = any(k in low for k in rec["keywords"])
        if hit:
            out.append(int(uid))
    return out


def _save_mentions(uids: list, kind: str, plain: str):
    """Пишет последние упоминания в архив донатеров (вызывать через db.arun)."""
    data = _read_map(MENTIONS_KEY)
    clean = re.sub(r"<[^>]+>", "", str(plain or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    rec = {"ts": time.time(), "kind": kind, "text": shorten(clean, 400)}
    for uid in uids:
        items = data.get(str(uid))
        items = items if isinstance(items, list) else []
        items.append(dict(rec))
        data[str(uid)] = items[-MAX_MENTIONS:]
    _write_map(MENTIONS_KEY, data)


async def notify(bot, text: str, kind: str = "world", html_text: str = "", tags=None,
                 extra_isos=None, exclude=None, title: str = "") -> list:
    """Разослать уведомления донатерам, чья страна или ключевое слово упомянуты."""
    if bot is None:
        return []
    plain = re.sub(r"<[^>]+>", "", text or html_text or "")
    plain = re.sub(r"[ \t]+", " ", plain).strip()
    if not plain or plain.lstrip().startswith("📈 Рынок"):
        return []
    kind = kind if kind in KINDS else "world"
    uids = _matched_uids(plain, kind, extra_isos=extra_isos, tags=tags, exclude=exclude)
    if not uids:
        return []
    emoji, _label = KINDS[kind]
    head = f"{emoji} <b>{esc(title or DEFAULT_TITLE[kind])}</b>"
    if html_text and len(html_text) <= 1600:
        body = html_text
    else:
        body = esc(shorten(plain, 1000))
    msg = (f"{head}\n\n{body}\n\n"
           "<i>Настроить уведомления: /notify · #saynotop2w</i>")
    markup = M([[B("⚙️ Настройки уведомлений", callback_data="ui:ntf")]])
    sent = []
    for uid in uids:
        try:
            await bot.send_message(uid, msg, parse_mode="HTML", reply_markup=markup)
            sent.append(uid)
        except Exception:
            log.debug("Не удалось отправить уведомление донатеру %s", uid, exc_info=True)
    if sent:
        try:
            await db.arun(_save_mentions, sent, kind, plain)
        except Exception:
            log.exception("Не удалось сохранить архив упоминаний донатеров")
    return sent


def _spawn(coro):
    try:
        task = asyncio.get_running_loop().create_task(coro)
    except RuntimeError:
        try:
            coro.close()
        except Exception:
            pass
        return
    _bg.add(task)
    task.add_done_callback(_bg.discard)


def schedule(bot, plain: str, kind: str = "world", html_text: str = "", tags=None,
             extra_isos=None, exclude=None, title: str = ""):
    """Запланировать уведомления в фоне, чтобы не задерживать публикацию новости."""
    if not themes.donor_ids():
        return
    _spawn(notify(bot, plain, kind=kind, html_text=html_text, tags=tags,
                  extra_isos=extra_isos, exclude=exclude, title=title))


def schedule_fact(bot, tags, fact_text: str, author_id: int = 0, is_world: bool = False):
    kind = "world" if is_world else "facts"
    schedule(bot, fact_text, kind=kind, tags=tags, exclude={int(author_id)} if author_id else None)


def schedule_war_move(bot, w: dict, author_id: int, user_name: str, text: str):
    a, b = w.get("a") or "", w.get("b") or ""
    na, nb = ISO_RU.get(a, a), ISO_RU.get(b, b)
    plain = f"{na} ↔ {nb}\n{user_name or 'игрок'}: {text}"
    schedule(bot, plain, kind="war", extra_isos=[a, b],
             exclude={int(author_id)} if author_id else None, title="Новый ход в войне")


def _styled_title(viewer_id: int, title: str) -> str:
    th = themes.theme_of(viewer_id)
    deco = th.get("decor") or "✦"
    return f"{deco} <b>{title}</b> {deco}\n{th['line']}"


def _locked_screen(viewer_id: int, title: str):
    lines = [_styled_title(viewer_id, title), "",
             "🔒 Функция доступна донатерам.",
             "Оформить: кнопка «💸 Пожертвовать» в меню или <code>/theme</code>.",
             "",
             "#saynotop2w — только удобство и оформление, без игровых преимуществ."]
    rows = [[B("💸 Пожертвовать", callback_data="ui:don"), B("🎨 Темы", callback_data="ui:th")],
            [B("🏠 Меню", callback_data="ui:home")]]
    return "\n".join(lines), M(rows)


def notify_screen(viewer_id: int):
    """Экран настроек автоуведомлений донатера."""
    if not allowed(viewer_id):
        return _locked_screen(viewer_id, "УВЕДОМЛЕНИЯ ДОНАТЕРА")
    iso = world.mycountry(viewer_id)
    prefs = get_prefs(viewer_id)
    tot = themes.donor_totals(viewer_id)
    tier = themes.donor_tier(viewer_id)
    lines = [_styled_title(viewer_id, "УВЕДОМЛЕНИЯ ДОНАТЕРА"), "",
             f"🏳️ Твоя страна: <b>{esc(ISO_RU.get(iso, iso)) if iso else 'не выбрана'}</b>",
             f"💵 Донаты: <b>${tot['usd']:.2f}</b> ({tot['ton']:.3f} TON)"
             + (" · 💎 уровень от $7" if tier else ""),
             "",
             "💜 Бот пришлёт в личку, если твою страну или ключевое слово упомянут:",
             "• в новости/факте;  • в мировой новости;  • в войне.",
             "", "<b>Что присылать:</b>"]
    rows = []
    for key, (emoji, label) in KINDS.items():
        on = prefs.get(key, True)
        lines.append(f"{'✅' if on else '⚪'} {emoji} {label}")
        rows.append([B(f"{'✅' if on else '⚪'} {emoji} {label}", callback_data=f"ui:ntf:t:{key}")])
    kws = prefs.get("keywords") or []
    lines += ["", "🔑 <b>Ключевые слова:</b> "
                  + (", ".join(f"<code>{esc(k)}</code>" for k in kws) if kws else "пока нет"),
              "<i>Добавить: /notify add слово · удалить: /notify del слово</i>",
              "🗂 Архив последних упоминаний: /mentions",
              "",
              "<i>#saynotop2w — только удобство и оформление, без игровых преимуществ.</i>"]
    rows.append([B("📜 Последние упоминания", callback_data="ui:ntf:log")])
    rows.append([B("🎨 Темы", callback_data="ui:th"), B("🏠 Меню", callback_data="ui:home")])
    return "\n".join(lines), M(rows)


def mentions_screen(viewer_id: int):
    """Последние упоминания страны/ключевых слов донатера."""
    if not allowed(viewer_id):
        return _locked_screen(viewer_id, "АРХИВ УПОМИНАНИЙ")
    items = _read_map(MENTIONS_KEY).get(str(viewer_id))
    items = items if isinstance(items, list) else []
    lines = [_styled_title(viewer_id, "ПОСЛЕДНИЕ УПОМИНАНИЯ"), ""]
    if not items:
        lines.append("Пока пусто. Когда твою страну или ключевое слово упомянут в новости, "
                     "мировой новости или войне — запись появится здесь.")
    else:
        for rec in reversed(items[-10:]):
            if not isinstance(rec, dict):
                continue
            emoji, label = KINDS.get(rec.get("kind"), ("•", "Упоминание"))
            lines.append(f"{emoji} <b>{esc(label)}</b>\n<i>{esc(shorten(str(rec.get('text') or ''), 300))}</i>")
    rows = [[B("⚙️ Настройки уведомлений", callback_data="ui:ntf"),
             B("🏠 Меню", callback_data="ui:home")]]
    return "\n".join(lines), M(rows)


async def notify_command(update, context):
    """/notify — настройки уведомлений донатера; /notify add|del слово; /notify list."""
    user, msg = update.effective_user, update.effective_message
    themes.use_for(user.id)
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("add", "добавить", "+"):
        word = " ".join(args[1:]).strip()
        if not word:
            await safe_reply(msg, "Используй: <code>/notify add слово</code>")
            return
        ok, res = await db.arun(add_keyword, user.id, word)
        await safe_reply(msg, f"✅ Ключевое слово добавлено: <code>{esc(res)}</code>" if ok
                         else f"❌ {esc(res)}")
        return
    if sub in ("del", "delete", "удалить", "-"):
        word = " ".join(args[1:]).strip()
        if not word:
            await safe_reply(msg, "Используй: <code>/notify del слово</code>")
            return
        ok, res = await db.arun(del_keyword, user.id, word)
        await safe_reply(msg, f"✅ Ключевое слово удалено: <code>{esc(res)}</code>" if ok
                         else f"❌ {esc(res)}")
        return
    if sub in ("list", "список"):
        if not allowed(user.id):
            await safe_reply(msg, "🔒 Ключевые слова доступны донатерам. Оформить: /theme")
            return
        kws = get_prefs(user.id).get("keywords") or []
        await safe_reply(msg, "🔑 <b>Ключевые слова:</b> "
                              + (", ".join(f"<code>{esc(k)}</code>" for k in kws) if kws else "пока нет")
                              + "\n\n<code>/notify add слово</code> · <code>/notify del слово</code>")
        return
    text, markup = notify_screen(user.id)
    await safe_reply(msg, text, reply_markup=markup)


async def mentions_command(update, context):
    """/mentions — архив последних упоминаний для донатера."""
    user, msg = update.effective_user, update.effective_message
    themes.use_for(user.id)
    text, markup = mentions_screen(user.id)
    await safe_reply(msg, text, reply_markup=markup)

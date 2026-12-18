"""
ACCESS.PY — кто может пользоваться ботом.

1. Личка: бот отвечает только тем, кто состоит в разрешённом чате (любом из списка) и НЕ ограничен там.
   Мут в группе = закрытый доступ в личке (чтобы наказанный не шёл спамить боту). Админы проходят всегда.
2. Антифлуд в личке: больше 8 сообщений за 10 секунд — пауза 10 минут, при повторе час, потом сутки.
3. Бан-лист: /ban, /unban — бот полностью игнорирует.
4. Группы и чаты: разрешёнными и запрещёнными чатами управляет ТОЛЬКО разработчик
   (/allowchat, /denychat, /access, панель разработчика). Если бота добавил кто-то другой —
   он выходит из чата (при включённом автовыходе). Запрещённый чат бот покидает и игнорирует.
   Если разрешённые чаты уже заданы, в остальных группах бот не работает.
   Доступ в личке даёт членство в ЛЮБОМ из разрешённых чатов (чатов может быть много).
Если проверить членство нельзя (сбой Telegram), доступ не закрывается. Если чаты вообще не настроены
(нет тем сбора, разрешённых и запрещённых чатов) — личка открыта всем; если все чаты запрещены — доступ закрыт.
"""
import json
import logging
import re
import time
from collections import defaultdict, deque

from telegram import Update
from telegram.error import BadRequest
from telegram.ext import ApplicationHandlerStop, ContextTypes

import config as C
import database as db
import players
import world
from auth import is_developer, is_staff, staff_ids
from handlers import facts_target, world_target
from textutils import esc
from tg import safe_reply

log = logging.getLogger(__name__)

FLOOD_N, FLOOD_SEC = 8, 10
BLOCK_STEPS = (600, 3600, 86400)             # паузы при повторных нарушениях
TTL_OK, TTL_BAD = 180, 45                     # как долго помним результат проверки членства (плохой — меньше, чтобы после размута быстро пустило)
_cache, _hits, _block, _strikes, _told = {}, defaultdict(lambda: deque(maxlen=30)), {}, defaultdict(int), {}
FREE_CMDS = {"start", "help", "menu", "mycountry", "myorg", "myperson", "theme",
             "leavecountry", "leave", "pokidat",
             "occupied", "busycountries", "newcountries", "newstates",
             "notify", "mentions", "autonews"}                                       # команды без выбранной страны
FREE_CALLBACKS = ("ui:home", "ui:hp", "ui:t", "ui:don", "ui:busy", "ui:newc", "ui:ntf", "ui:mc", "ui:lv", "anw:", "ow:")  # кнопки без выбранной страны
_CHAT_ADMIN_CMDS = {"allowchat", "denychat", "access"}      # что разработчик может выполнить даже в неразрешённом/запрещённом чате


def _dev() -> str:
    return getattr(C, "DEVELOPER_LABEL", "разраб Cakemogus")


def _ids(key: str) -> set:
    try:
        return {int(x) for x in json.loads(db.get_setting(key) or "[]")}
    except (ValueError, TypeError):
        return set()


def _save_ids(key: str, ids: set):
    db.set_setting(key, json.dumps(sorted(ids)))


def enabled() -> bool:
    return db.get_setting("access_on", "on") != "off"


def autoleave_on() -> bool:
    return db.get_setting("autoleave", "on") != "off"


def allowed_chats() -> set:
    return _ids("allowed_chats")


def denied_chats() -> set:
    return _ids("denied_chats")


def main_chats() -> list:
    """Группы, членство в которых даёт доступ в личке; запрещённые чаты сюда не входят."""
    ids = ({facts_target()[0], world_target()[0]} | allowed_chats()) - denied_chats()
    return sorted(i for i in ids if i)


def chats_policy_on() -> bool:
    """True, если ограничения по чатам уже действуют (есть темы сбора, разрешённые или запрещённые чаты)."""
    target_chats = {facts_target()[0], world_target()[0]} - {0}
    return bool(target_chats or allowed_chats() or denied_chats())


def _set_chat_state(cid: int, allow: bool):
    """Пишет оба списка чатов в БД (вызывать через db.arun)."""
    allowed, denied = _ids("allowed_chats"), _ids("denied_chats")
    if allow:
        allowed.add(cid)
        denied.discard(cid)
    else:
        allowed.discard(cid)
        denied.add(cid)
    _save_ids("allowed_chats", allowed)
    _save_ids("denied_chats", denied)


async def allow_chat(cid: int) -> bool:
    """Разрешить чат. True — чат был в запрещённых."""
    cid = int(cid)
    was_denied = cid in denied_chats()
    await db.arun(_set_chat_state, cid, True)
    _cache.clear()
    return was_denied


async def deny_chat(cid: int) -> bool:
    """Запретить чат. True — чат был разрешён/рабочим."""
    cid = int(cid)
    was_allowed = cid in main_chats()
    await db.arun(_set_chat_state, cid, False)
    _cache.clear()
    return was_allowed


async def leave_chat(bot, cid: int) -> bool:
    """Безопасно выйти из чата (если бот в нём не состоит — просто True/False без ошибки)."""
    cid = int(cid)
    try:
        await bot.leave_chat(cid)
        return True
    except Exception as e:
        log.info("Не удалось выйти из чата %s: %s", cid, e)
        return False


def banned() -> set:
    return _ids("banned_users")


async def member_state(bot, uid: int) -> str:
    """ok | muted | out. Достаточно состоять в любом разрешённом чате. Сбой проверки = ok."""
    now = time.time()
    c = _cache.get(uid)
    if c and now - c[0] < (TTL_OK if c[1] == "ok" else TTL_BAD):
        return c[1]
    chats = main_chats()
    if not chats:
        return "out" if chats_policy_on() else "ok"
    states = []
    for cid in chats:
        try:
            m = await bot.get_chat_member(cid, uid)
        except BadRequest as e:
            t = str(e).lower()
            states.append("out" if ("not found" in t or "participant" in t) else "unknown")
            continue
        except Exception:
            states.append("unknown")
            continue
        if m.status in ("creator", "administrator", "member"):
            states.append("ok")
        elif m.status == "restricted":                # мут: в группе, но писать нельзя
            states.append("ok" if getattr(m, "is_member", True) and getattr(m, "can_send_messages", True) else "muted")
        else:                                          # left, kicked
            states.append("out")
    real = [s for s in states if s != "unknown"]
    state = "ok" if (not real or "ok" in real) else "muted" if "muted" in real else "out"
    _cache[uid] = (now, state)
    return state


def _flooding(uid: int) -> int:
    """Секунд паузы, если человек флудит, иначе 0."""
    now = time.time()
    until = _block.get(uid, 0)
    if until > now:
        return int(until - now)
    q = _hits[uid]
    q.append(now)
    if sum(1 for t in q if now - t < FLOOD_SEC) > FLOOD_N:
        _strikes[uid] += 1
        pause = BLOCK_STEPS[min(_strikes[uid] - 1, len(BLOCK_STEPS) - 1)]
        _block[uid] = now + pause
        q.clear()
        return pause
    return 0


async def _deny(update: Update, text: str, reason: str = "x", loud: bool = True):
    """Один раз в 10 минут объясняем причину, дальше молчим."""
    key = (update.effective_user.id, reason)
    if loud and time.time() - _told.get(key, 0) > 600:
        _told[key] = time.time()
        try:
            if update.callback_query:
                await update.callback_query.answer(re.sub(r"<[^>]+>", "", text), show_alert=True)
            elif update.effective_message:
                await update.effective_message.reply_text(text, parse_mode="HTML")
        except Exception:
            pass
    raise ApplicationHandlerStop


def _text_of(update: Update) -> str:
    m = update.effective_message
    return ((m.text or m.caption or "") if m else "").strip()


def _cmd_of(text: str) -> str:
    return text[1:].split()[0].split("@")[0].lower() if text.startswith("/") and len(text) > 1 else ""


async def gate(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Идёт первым: решает, пускать ли обновление к остальным обработчикам."""
    if update.my_chat_member or update.chat_member:     # события состава участников обрабатывает on_my_chat_member/on_chat_member
        return
    chat, user = update.effective_chat, update.effective_user
    if not chat or not user or user.is_bot:
        return
    await players.touch(user)                            # запоминаем ник игрока для меню «Игроки»
    text = _text_of(update)
    cb = (update.callback_query.data or "") if update.callback_query else ""
    cmd = _cmd_of(text)
    dev_cmd = is_developer(user.id) and cmd in _CHAT_ADMIN_CMDS
    if chat.id in denied_chats():
        if not dev_cmd:
            raise ApplicationHandlerStop
    elif chat.type != "private":
        if chats_policy_on() and chat.id not in main_chats() and not dev_cmd:
            await _deny(update, "🔒 Этот чат не разрешён разработчиком бота.", "chat")
    if is_staff(user.id):
        return
    if user.id in banned():
        raise ApplicationHandlerStop
    no_country = (f"🏳️ Сначала выбери страну: <code>/mycountry Россия</code> или организацию: <code>/myorg Название</code> или человека: <code>/myperson Имя, профессия, страна</code>. "
                  f"Без этого бот не работает.\n"
                  f"<i>{esc(_dev())}</i>")
    if chat.type != "private":                          # в группах страна нужна для постов #тег и команд бота
        if (text.startswith("#") or (text.startswith("/") and cmd not in FREE_CMDS)) and not world.mycountry(user.id):
            await _deny(update, no_country, "country")
        return
    pause = _flooding(user.id)
    if pause:
        await _deny(update, f"🚫 Слишком много сообщений. Пауза {max(1, pause // 60)} мин.", "flood")
    if enabled():
        state = await member_state(context.bot, user.id)
        if state == "muted":
            await _deny(update, "🔇 В основной группе у тебя ограничения, поэтому доступ к боту в личке пока закрыт.", "muted")
        if state == "out":
            if chats_policy_on() and not main_chats():
                msg_out = f"🔒 Доступ к боту закрыт: пока нет разрешённых чатов.\n<i>{esc(_dev())}</i>"
            else:
                msg_out = f"🔒 Бот работает только для участников разрешённых чатов.\n<i>{esc(_dev())}</i>"
            await _deny(update, msg_out, "out")
    if text.startswith("#"):                            # новости и факты — только через группу
        await _deny(update, "📵 Новости и факты в личку не принимаются: пиши их в группе.", "news")
    if (text or cb) and not world.mycountry(user.id) and cmd not in FREE_CMDS and not cb.startswith(FREE_CALLBACKS):
        await _deny(update, no_country, "country")


async def on_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Мут, бан, выход и возвращение в группе: сбрасываем кэш, чтобы доступ изменился сразу."""
    cm = update.chat_member
    if cm:
        _cache.pop(cm.new_chat_member.user.id, None)


async def _leave_and_report(context, chat, who, reason: str):
    """Выйти из чата и сообщить владельцам, кто и почему добавил бота."""
    try:
        await context.bot.leave_chat(chat.id)
        left = "вышел"
    except Exception as e:
        left = f"не смог выйти ({e})"
    note = (f"🚪 Бота добавил в чат «{esc(chat.title or chat.id)}» (<code>{chat.id}</code>) "
            f"{esc(who.full_name or '—')} (@{esc(who.username or '—')}, <code>{who.id}</code>).\n"
            f"Причина: {reason} Бот {left}.")
    for uid in staff_ids():
        try:
            await context.bot.send_message(chat_id=uid, text=note, parse_mode="HTML")
        except Exception:
            pass


async def on_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Бота добавили в чат: только разработчик может разрешить чат; остальные — выходим."""
    cm = update.my_chat_member
    if not cm:
        return
    chat = cm.chat
    if chat.type == "private" or cm.new_chat_member.status not in ("member", "administrator"):
        return
    who = cm.from_user
    dev = is_developer(who.id)
    if chat.id in denied_chats():
        if dev:
            await allow_chat(chat.id)                   # разработчик добавил бота заново — снимаем запрет
            return
        await _leave_and_report(context, chat, who, "Чат в запрещённом списке.")
        return
    if dev or chat.id in main_chats():
        if chat.id not in main_chats():
            await db.arun(_save_ids, "allowed_chats", allowed_chats() | {chat.id})
            _cache.clear()
        return
    if not autoleave_on():
        return
    await _leave_and_report(context, chat, who, "Это не разработчик бота.")


# ---------------------------------------------------------------- команды админов

async def _target(update, context):
    msg = update.effective_message
    if msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user.id
    a = (context.args or [None, None])
    a = a[1] if a and a[0] in ("add", "del") and len(a) > 1 else (a[0] if a else None)
    if not a:
        return None
    return int(a) if a.lstrip("-").isdigit() else await db.arun(db.find_author_id, a)


async def ban_command(update, context):
    """/ban @ник|ID (или ответом) — бот игнорирует человека; /ban list; /unban."""
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        return
    if context.args and context.args[0].lower() in ("list", "список"):
        ids = sorted(banned())
        await safe_reply(msg, ("🚫 <b>Бан-лист</b>\n" + "\n".join(f"• <code>{i}</code>" for i in ids)) if ids else "🚫 Бан-лист пуст.")
        return
    uid = await _target(update, context)
    if not uid:
        await safe_reply(msg, "Пример: <code>/ban @ник</code>, <code>/ban 123456</code> или ответом на сообщение. Снять: <code>/unban</code>.")
        return
    if is_staff(uid):
        await safe_reply(msg, "❌ Админа забанить нельзя.")
        return
    await db.arun(_save_ids, "banned_users", banned() | {uid})
    await safe_reply(msg, f"🚫 <code>{uid}</code> в бане: бот его больше не слушает.")


async def unban_command(update, context):
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        return
    uid = await _target(update, context)
    if not uid:
        await safe_reply(msg, "Пример: <code>/unban @ник</code> или <code>/unban 123456</code>")
        return
    await db.arun(_save_ids, "banned_users", banned() - {uid})
    for d in (_block, _strikes, _cache):
        d.pop(uid, None)
    await safe_reply(msg, f"✅ <code>{uid}</code> разбанен.")


async def _dev_only(update) -> bool:
    """Управление чатами и доступом — только для разработчика."""
    if is_developer(update.effective_user.id):
        return True
    await safe_reply(update.effective_message,
                     "❌ Разрешать и запрещать чаты может только разработчик бота.")
    return False


def _chat_id_arg(msg, args) -> int:
    arg = args[0] if args else None
    if arg and arg.lstrip("-").isdigit():
        return int(arg)
    return msg.chat.id if msg.chat.type != "private" else 0


async def access_command(update, context):
    """/access on|off — проверка членства в группе для лички; /access leave on|off — автовыход из чужих чатов.
    /allowchat [ID] — разрешить чат; /denychat [ID] — запретить чат. Только разработчик."""
    msg = update.effective_message
    if not await _dev_only(update):
        return
    a = [x.lower() for x in (context.args or [])]
    if a[:1] in (["on"], ["off"]):
        await db.arun(db.set_setting, "access_on", a[0])
    elif a[:2] in (["leave", "on"], ["leave", "off"]):
        await db.arun(db.set_setting, "autoleave", a[1])
    chats = main_chats()
    denied = sorted(denied_chats())
    await safe_reply(msg, "🔐 <b>Доступ к боту</b> <i>(разработчик)</i>\n"
                          f"Проверка членства в группе для лички: <b>{'включена' if enabled() else 'выключена'}</b>\n"
                          f"Автовыход из чужих чатов: <b>{'включён' if autoleave_on() else 'выключен'}</b>\n"
                          f"Основные группы: {', '.join(f'<code>{c}</code>' for c in chats) or 'не заданы (личка открыта всем)'}\n"
                          f"Запрещённые чаты: {', '.join(f'<code>{c}</code>' for c in denied) or 'нет'}\n"
                          f"В бане: <b>{len(banned())}</b>\n\n"
                          "<code>/access on|off</code> · <code>/access leave on|off</code>\n"
                          "<code>/allowchat [ID]</code> — разрешить чат\n"
                          "<code>/denychat [ID]</code> — запретить чат и выйти из него\n"
                          "<code>/ban</code> · <code>/unban</code>")


async def allowchat_command(update, context):
    msg = update.effective_message
    if not await _dev_only(update):
        return
    cid = _chat_id_arg(msg, context.args or [])
    if not cid:
        await safe_reply(msg, "Выполни команду в нужной группе или укажи ID: <code>/allowchat -100123456</code>")
        return
    was_denied = await allow_chat(cid)
    extra = "\n♻️ Чат убран из запрещённых." if was_denied else ""
    await safe_reply(msg, f"✅ Чат <code>{cid}</code> разрешён: его участники смогут писать боту в личку, а бот не выйдет из него.{extra}")


async def denychat_command(update, context):
    """/denychat [ID] — запретить чат: бот выйдет из него и не будет отвечать. Только разработчик."""
    msg = update.effective_message
    if not await _dev_only(update):
        return
    cid = _chat_id_arg(msg, context.args or [])
    if not cid:
        await safe_reply(msg, "Выполни команду в нужной группе или укажи ID: <code>/denychat -100123456</code>")
        return
    await deny_chat(cid)
    warn = ""
    if cid in {facts_target()[0], world_target()[0]}:
        warn = "\n⚠️ Этот чат был темой фактов/мировых — сбор в нём остановлен."
    try:
        await safe_reply(msg, f"🚫 Чат <code>{cid}</code> запрещён: бот выйдет из него и не будет отвечать его участникам.{warn}")
    finally:
        if msg.chat.type != "private" or cid != msg.chat.id:
            await leave_chat(context.bot, cid)

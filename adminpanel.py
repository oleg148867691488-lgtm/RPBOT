"""
ADMINPANEL.PY — админ-панель игроков: карточка, статистика и роли.

Показывает по каждому игроку: ник, страну/организацию, роль, сколько фактов и вердиктов,
сколько NRP-замечаний, операции, решения, ходы в войнах и деньги.
Владелец или разработчик может повышать игроков до админов и понижать обратно, включать усиленный
фильтр НРП и кикать из страны. Владельца вручную назначает только разработчик (/owner или кнопка в панели).

Callback-префикс: "ap:".
"""
import logging
from datetime import datetime

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import ContextTypes

import auth
import config as C
import database as db
import players
import world
from auth import can_manage_admins, is_owner, is_staff
from textutils import esc
from tg import edit_html, safe_reply

log = logging.getLogger(__name__)

PAGE = 8                                   # игроков на странице списка
BACK_ADMIN = [B("🛠 Админ-панель", callback_data="ui:ad"), B("🏠 Меню", callback_data="ui:home")]


def _short(text: str, n: int = 56) -> str:
    return text if len(text) <= n else text[:n - 1] + "…"


def _money(value: float) -> str:
    return f"${value:,.0f}".replace(",", " ")


def _date(ts: str) -> str:
    if not ts:
        return "—"
    try:
        return datetime.fromisoformat(ts).strftime("%d.%m.%Y %H:%M")
    except (ValueError, TypeError):
        return ts[:16]


def _all_ids() -> list:
    """Все известные игроки: разработчик, владельцы, админы, страны/организации и авторы фактов.
    Вызывать через db.arun (обращается к БД)."""
    ids = auth.staff_ids()
    ids |= {int(u) for u in world._load("mycountry", {}) if str(u).lstrip("-").isdigit()}
    ids |= set(db.known_player_ids())

    def rank(uid: int) -> int:
        if auth.is_developer(uid):
            return 0
        if auth.is_db_owner(uid):
            return 1
        return 2 if auth.is_db_admin(uid) else 3

    return sorted(ids, key=lambda u: (rank(u), 0 if world.mycountry(u) else 1, u))


async def list_screen(bot, viewer: int, page: int = 0):
    ids = await db.arun(_all_ids)
    pages = max(1, -(-len(ids) // PAGE))
    page = min(max(page, 0), pages - 1)
    chunk = ids[page * PAGE:(page + 1) * PAGE]
    lines = ["🎖 <b>ИГРОКИ · РОЛИ И СТАТИСТИКА</b>",
             f"<i>всего: {len(ids)} · страница {page + 1}/{pages} · нажми на игрока</i>", ""]
    rows = []
    for uid in chunk:
        nick = await players.who(bot, uid)
        iso = world.mycountry(uid)
        icon = auth.role_icon(uid)
        where = players.label(iso) if iso else "без страны"
        lines.append(f"• {icon} {esc(nick)} — {esc(where)}")
        rows.append([B(_short(f"{icon} {nick} · {where}"), callback_data=f"ap:u:{uid}:{page}")])
    if not ids:
        lines.append("Пока никого нет: игроки появятся здесь после выбора страны или первого факта.")
    nav = []
    if page > 0:
        nav.append(B("◀️", callback_data=f"ap:l:{page - 1}"))
    nav.append(B(f"{page + 1}/{pages}", callback_data=f"ap:l:{page}"))
    if page < pages - 1:
        nav.append(B("▶️", callback_data=f"ap:l:{page + 1}"))
    rows.append(nav)
    rows.append([B("🔄 Обновить", callback_data=f"ap:l:{page}")])
    rows.append(BACK_ADMIN)
    return "\n".join(lines), M(rows)


async def player_card(bot, viewer: int, uid: int, page: int = 0):
    """Карточка игрока + кнопки действий (повысить/понизить/НРП/кик)."""
    st = await db.arun(db.player_overview, uid)
    nick = await players.who(bot, uid)
    iso = world.mycountry(uid)
    role = auth.role_of(uid)
    strict = auth.is_strict(uid)
    posts_note = (f" (постов: {st['fact_posts']})"
                  if st["fact_posts"] and st["fact_posts"] != st["facts"] else "")
    lines = [
        "🎖 <b>КАРТОЧКА ИГРОКА</b>",
        "━━━━━━━━━━━━━━━━",
        f"👤 <b>{esc(nick)}</b>",
        f"🆔 <code>{uid}</code>",
        f"🎭 Роль: <b>{auth.role_title(uid)}</b>",
        f"🏳️ Страна: <b>{esc(players.label(iso)) if iso else '—'}</b>",
        "",
        f"📚 Фактов: <b>{st['facts']}</b>{posts_note}  ·  ⚖️ Вердиктов: <b>{st['verdicts']}</b>",
        f"🚨 НРП: <b>{st['nrp']}</b>  ·  🛡 Фильтр НРП: {'🟢 вкл' if strict else '⚪️ выкл'}",
        f"🕵️ Операций: <b>{st['ops']}</b>  ·  🎬 Решений: <b>{st['actions']}</b>  ·  "
        f"⚔️ Ходов в войнах: <b>{st['moves']}</b>",
        f"💰 Деньги: <b>{_money(st['money'])}</b>",
        f"🕘 Последняя активность: {_date(st['last'])}",
        "",
        "<i>🛠 разработчик закреплён в коде; 👑 владельца назначает разработчик, "
        "🛡 админов — владелец или разработчик.</i>",
    ]
    rows = []
    if can_manage_admins(viewer):
        if role == "player":
            rows.append([B("⬆️ Повысить до админа", callback_data=f"ap:up:{uid}:{page}")])
        elif role == "admin" and auth.is_db_admin(uid):
            rows.append([B("⬇️ Понизить до игрока", callback_data=f"ap:dn:{uid}:{page}")])
        if not is_owner(uid):
            rows.append([B(f"🛡 {'Выключить' if strict else 'Включить'} фильтр НРП",
                           callback_data=f"ap:st:{uid}:{page}")])
    if auth.is_developer(viewer) and not auth.is_developer(uid):
        if auth.is_db_owner(uid):
            rows.append([B("⬇️ Снять владельца", callback_data=f"ap:unown:{uid}:{page}")])
        else:
            rows.append([B("👑 Сделать владельцем", callback_data=f"ap:own:{uid}:{page}")])
    if iso and players.can_kick(viewer, uid):
        rows.append([B("🚪 Кикнуть из страны", callback_data=f"ap:kick:{uid}:{page}")])
    rows.append([B("🔄 Обновить", callback_data=f"ap:u:{uid}:{page}"),
                 B("⬅️ К игрокам", callback_data=f"ap:l:{page}")])
    if auth.can_use_owner_panel(viewer):
        rows.append([B("🛠 Панель разработчика", callback_data="ow:home")])
    return "\n".join(lines), M(rows)


async def _kick_screen(bot, viewer: int, uid: int, page: int):
    if not players.can_kick(viewer, uid):
        return "⛔ Этого игрока кикнуть нельзя.", M([[B("⬅️ Назад", callback_data=f"ap:u:{uid}:{page}")]])
    iso = world.mycountry(uid)
    if not iso:
        return "ℹ️ У него уже нет страны.", M([[B("⬅️ Назад", callback_data=f"ap:u:{uid}:{page}")]])
    nick = await players.who(bot, uid)
    text = (f"🚪 <b>Кикнуть игрока?</b>\n\n{esc(nick)} (<code>{uid}</code>)\n"
            f"Страна: <b>{esc(players.label(iso))}</b>\n\n"
            "<i>Он потеряет страну и не сможет пользоваться ботом, пока не выберет её заново.</i>")
    return text, M([[B("✅ Кикнуть", callback_data=f"ap:ky:{uid}:{page}"),
                     B("❌ Отмена", callback_data=f"ap:u:{uid}:{page}")]])


async def _refresh(q, context, viewer: int, uid: int, page: int):
    text, markup = await player_card(context.bot, viewer, uid, page)
    await edit_html(q, text, markup)


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    viewer = q.from_user.id
    if not is_staff(viewer):
        await q.answer("Только для админов.", show_alert=True)
        return
    p = (q.data or "").split(":")
    act = p[1] if len(p) > 1 else "l"
    try:
        if act == "l":
            page = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
            await q.answer()
            text, markup = await list_screen(context.bot, viewer, page)
            await edit_html(q, text, markup)
            return

        uid = int(p[2]) if len(p) > 2 and p[2].isdigit() else 0
        page = int(p[3]) if len(p) > 3 and p[3].isdigit() else 0
        if not uid:
            await q.answer("Не понял, о ком речь.", show_alert=True)
            return

        if act == "u":
            await q.answer()
            await _refresh(q, context, viewer, uid, page)

        elif act == "up":
            if not can_manage_admins(viewer):
                await q.answer("Повышать игроков может только владелец.", show_alert=True)
                return
            if is_owner(uid):
                await q.answer("Это владелец/разработчик. Владельцев назначает только разработчик (/owner).",
                               show_alert=True)
                return
            if is_staff(uid):
                await q.answer("Он уже админ.")
            else:
                await db.arun(auth.add_bot_admins, [uid])
                await q.answer("⬆️ Повышен до админа")
            await _refresh(q, context, viewer, uid, page)

        elif act == "dn":
            if not can_manage_admins(viewer):
                await q.answer("Понижать админов может только владелец.", show_alert=True)
                return
            if is_owner(uid):
                await q.answer("Владельца/разработчика понизить нельзя.", show_alert=True)
                return
            if not is_staff(uid):
                await q.answer("Он уже не админ.")
            else:
                await db.arun(auth.remove_bot_admin, uid)
                await q.answer("⬇️ Понижен до игрока")
            await _refresh(q, context, viewer, uid, page)

        elif act in ("own", "unown"):
            if not auth.is_developer(viewer):
                await q.answer("Назначать владельцев может только разработчик.", show_alert=True)
                return
            if auth.is_developer(uid):
                await q.answer("Это разработчик — он всегда владелец.")
            elif act == "own":
                if auth.is_db_owner(uid):
                    await q.answer("Он уже владелец.")
                else:
                    await db.arun(auth.add_bot_owners, [uid])
                    await q.answer("👑 Назначен владельцем")
            else:
                if not auth.is_db_owner(uid):
                    await q.answer("Он не владелец.")
                else:
                    ok = await db.arun(auth.remove_bot_owner, uid)
                    await q.answer("⬇️ Владелец снят" if ok else "Не получилось снять владельца.")
            await _refresh(q, context, viewer, uid, page)

        elif act == "st":
            if not can_manage_admins(viewer):
                await q.answer("Менять фильтр НРП может только владелец.", show_alert=True)
                return
            if is_owner(uid):
                await q.answer("Владельцу/разработчику фильтр НРП не меняется.", show_alert=True)
                return
            on = not auth.is_strict(uid)
            await db.arun(auth.set_strict, uid, on)
            await q.answer("🛡 Усиленный фильтр НРП включён" if on else "Фильтр НРП выключен")
            await _refresh(q, context, viewer, uid, page)

        elif act == "kick":
            text, markup = await _kick_screen(context.bot, viewer, uid, page)
            await q.answer()
            await edit_html(q, text, markup)

        elif act == "ky":
            if not players.can_kick(viewer, uid):
                await q.answer("Кикать игроков может только владелец или админ (кроме владельцев и админов).",
                               show_alert=True)
                return
            iso = await db.arun(players.clear_country, uid)
            await q.answer("Готово" if iso else "Он уже без страны.")
            if iso:
                log.info("Кик из панели игроков: %s убрал %s из %s", viewer, uid, iso)
                try:
                    await context.bot.send_message(
                        uid, f"🚪 Админ убрал тебя из «{esc(players.label(iso))}». Выбери заново: "
                             "<code>/mycountry Страна</code> или <code>/myorg Название</code>",
                        parse_mode="HTML")
                except Exception:
                    pass
            await _refresh(q, context, viewer, uid, page)

        else:
            await q.answer()
            text, markup = await list_screen(context.bot, viewer, page)
            await edit_html(q, text, markup)
    except Exception:
        log.exception("Ошибка панели игроков")
        await edit_html(q, "❌ Что-то пошло не так.", M([BACK_ADMIN]))


# =====================================================================
# КОМАНДЫ: /player, /promote, /demote
# =====================================================================

async def _resolve_target(update: Update, context: ContextTypes.DEFAULT_TYPE, offset: int = 0):
    """ID из реплая, аргумента-числа, @ника (по постам) или сохранённого имени игрока."""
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
    try:                                      # если ник ещё не встречался — спросим Telegram
        chat = await context.bot.get_chat("@" + raw)
        if getattr(chat, "id", None):
            return chat.id
    except Exception:
        pass
    return None


async def player_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/player [ID|@ник] или реплаем — карточка игрока. Без аргумента — список игроков."""
    user, msg = update.effective_user, update.effective_message
    if not user or not is_staff(user.id):
        await safe_reply(msg, "❌ Только для админа/владельца.")
        return
    uid = await _resolve_target(update, context)
    if not uid:
        text, markup = await list_screen(context.bot, user.id, 0)
        await safe_reply(msg, text, reply_markup=markup)
        return
    text, markup = await player_card(context.bot, user.id, uid, 0)
    await safe_reply(msg, text, reply_markup=markup)


async def _role_command(update: Update, context: ContextTypes.DEFAULT_TYPE, promote: bool):
    user, msg = update.effective_user, update.effective_message
    if not user or not can_manage_admins(user.id):
        await safe_reply(msg, "❌ Менять роли может только владелец.")
        return
    uid = await _resolve_target(update, context)
    if not uid:
        cmd = "/promote" if promote else "/demote"
        await safe_reply(msg, f"Используй: <code>{cmd} ID</code>, <code>{cmd} @ник</code> или ответом на сообщение.")
        return
    if is_owner(uid):
        await safe_reply(msg, f"ℹ️ <code>{uid}</code> — владелец/разработчик. Владельцев назначает "
                              "только разработчик командой <code>/owner</code>.")
        return
    if promote:
        if is_staff(uid):
            await safe_reply(msg, f"ℹ️ <code>{uid}</code> уже админ.")
            return
        await db.arun(auth.add_bot_admins, [uid])
        await safe_reply(msg, f"⬆️ <code>{uid}</code> повышен до админа.")
    else:
        ok = await db.arun(auth.remove_bot_admin, uid)
        await safe_reply(msg, f"⬇️ <code>{uid}</code> понижен до игрока." if ok
                         else f"❌ <code>{uid}</code> не админ.")


async def promote_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/promote ID — повысить игрока до админа (только владелец)."""
    await _role_command(update, context, True)


async def demote_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/demote ID — понизить админа до игрока (только владелец)."""
    await _role_command(update, context, False)


async def owner_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/owner — список владельцев; /owner add|del @ник|ID (или ответом) — только разработчик."""
    user, msg = update.effective_user, update.effective_message
    if not user or not auth.is_developer(user.id):
        await safe_reply(msg, "❌ Назначать владельцев может только разработчик.")
        return
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("add", "добавить", "назначить", "set"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/owner add @ник</code>, <code>/owner add ID</code> "
                                  "или ответом на сообщение.")
            return
        if auth.is_developer(uid):
            await safe_reply(msg, "ℹ️ Это разработчик — он всегда владелец.")
            return
        if auth.is_owner(uid):
            await safe_reply(msg, f"ℹ️ <code>{uid}</code> уже владелец.")
            return
        await db.arun(auth.add_bot_owners, [uid])
        await safe_reply(msg, f"👑 <code>{uid}</code> назначен владельцем. Теперь он управляет "
                              "локальными админами и РП на этом сервере; панель, чаты и очистка базы — только у разработчика.")
        return
    if sub in ("del", "remove", "снять", "убрать", "удалить"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/owner del @ник</code>, <code>/owner del ID</code> "
                                  "или ответом на сообщение.")
            return
        if auth.is_developer(uid):
            await safe_reply(msg, "❌ Разработчика нельзя снять.")
            return
        ok = await db.arun(auth.remove_bot_owner, uid)
        await safe_reply(msg, f"✅ <code>{uid}</code> больше не владелец." if ok
                         else f"❌ <code>{uid}</code> не в списке владельцев.")
        return
    dev = ", ".join(f"<code>{i}</code>" for i in auth.developer_ids()) or "—"
    owners = ", ".join(f"<code>{i}</code>" for i in auth.owner_ids()) or "—"
    await safe_reply(msg, f"👥 <b>ВЛАДЕЛЬЦЫ</b>\n\n🛠 Разработчик: {dev}\n👑 Владельцы: {owners}\n\n"
                          "Назначить: <code>/owner add @ник</code> или <code>/owner add ID</code>. "
                          "Снять: <code>/owner del @ник</code>. Можно ответом на сообщение.")




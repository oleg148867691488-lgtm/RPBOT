"""
PEACE.PY — запросы мира в войне.

Игрок в карточке войны нажимает «Запросить мир». Если противник — ИИ, он решает
по обстановке (силы, ход войны). Если противник — игрок, ему приходит запрос:
принять, отклонить или выставить требования. Требования отправляются инициатору,
он может принять или отклонить их.
"""
import json
import logging
import random
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import world
from auth import is_staff
from rptime import get_rp_datetime
from textutils import esc, shorten
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)

TTL = 24 * 3600
MAX_OFFERS = 24


def _name(iso):
    return ISO_RU.get(iso, iso)


def players_of(iso: str) -> list:
    return [int(u) for u, c in world._load("mycountry", {}).items() if c == iso]


def _offers() -> dict:
    raw = world._load("peace_offers", {})
    return raw if isinstance(raw, dict) else {}


def _save(d: dict):
    while len(d) > MAX_OFFERS:
        d.pop(next(iter(d)))
    db.set_setting("peace_offers", json.dumps(d, ensure_ascii=False))


def get_offer(oid):
    return _offers().get(str(oid))


def for_war(wid: int):
    for o in reversed(list(_offers().values())):
        if int(o.get("war", 0)) == int(wid) and o.get("status") in ("pending", "terms"):
            return o
    return None


def status_for_war(wid: int) -> str:
    o = for_war(wid)
    if not o:
        return ""
    if o["status"] == "pending":
        return f"🕊 Запрос мира отправлен: <b>{esc(_name(o['from']))}</b> → <b>{esc(_name(o['to']))}</b>, ждёт ответа."
    return f"🕊 Идут переговоры о мире: <b>{esc(_name(o['to']))}</b> выставила требования."


def create_offer(wid: int, from_iso: str, uid: int):
    """Создать заявку. Вызывать через db.arun. Возвращает (offer, error)."""
    w = db.war_get(wid)
    if not w:
        return None, "Война не найдена."
    a, b = w["a"], w["b"]
    if from_iso not in (a, b):
        return None, "Твоя страна не участвует в этой войне."
    to = b if from_iso == a else a
    old = for_war(wid)
    if old and old.get("from") == from_iso and old.get("to") == to:
        return old, "Запрос мира уже отправлен."
    offers = _offers()
    oid = str(max([int(k) for k in offers if str(k).isdigit()] or [0]) + 1)
    offer = {"id": oid, "war": int(wid), "a": a, "b": b, "from": from_iso, "to": to,
             "status": "pending", "demands": "", "created": time.time(), "expires": time.time() + TTL,
             "by": uid}
    offers[oid] = offer
    _save(offers)
    return offer, None


def ai_decision(oid):
    """Решает ли ИИ-противник мир по силам и ходу войны. Вызывать через db.arun."""
    o = get_offer(oid)
    if not o or o.get("status") not in ("pending", "terms"):
        return None
    w = db.war_get(int(o["war"]))
    if not w:
        return False
    try:
        fnum = json.loads(w.get("fnum") or "{}")
    except ValueError:
        fnum = {}
    from_side = "A" if o["from"] == w["a"] else "B"
    to_side = "B" if from_side == "A" else "A"
    try:
        sf, st = float(fnum.get(from_side) or 0), float(fnum.get(to_side) or 0)
    except (TypeError, ValueError):
        sf, st = 0.0, 0.0
    ratio = st / sf if sf > 0 else 1.0
    turn = int(w.get("turn") or 0)
    if ratio < 0.55:
        p = 0.90
    elif ratio < 0.85:
        p = 0.72
    elif ratio < 1.15:
        p = 0.50
    elif ratio < 1.6:
        p = 0.30
    else:
        p = 0.15
    p = min(0.95, p + min(0.15, turn * 0.02))
    try:
        import nuclear
        if nuclear.threat_active(o["from"]):
            p = min(0.98, p + 0.25)          # ядерный шантаж повышает шанс уступок
    except Exception:
        pass
    return random.random() < p


def accept_offer(oid, by_uid: int = 0):
    o = get_offer(oid)
    if not o or o.get("status") not in ("pending", "terms"):
        return None
    offers = _offers()
    o = offers[str(oid)]
    o["status"] = "accepted"
    o["accepted_at"] = time.time()
    o["accepted_by"] = by_uid
    _save(offers)
    return o


def reject_offer(oid, by_uid: int = 0, reason: str = ""):
    o = get_offer(oid)
    if not o or o.get("status") not in ("pending", "terms"):
        return None
    offers = _offers()
    o = offers[str(oid)]
    o["status"] = "rejected"
    o["rejected_at"] = time.time()
    o["rejected_by"] = by_uid
    o["reason"] = reason
    _save(offers)
    return o


def set_demands(oid, text: str):
    o = get_offer(oid)
    if not o or o.get("status") not in ("pending", "terms"):
        return None
    offers = _offers()
    o = offers[str(oid)]
    o["status"] = "terms"
    o["demands"] = shorten(text.strip(), 700)
    _save(offers)
    return o


def _end_war_sync(a: str, b: str, text: str, year):
    world.end_war(a, b)
    world.end_war(b, a)
    st = world._load("aiwar_state", {})
    changed = False
    for k in [k for k in st if set(k.split("|")) == {a, b}]:
        st.pop(k)
        changed = True
    if changed:
        db.set_setting("aiwar_state", json.dumps(st, ensure_ascii=False))
    db.add_world_event("peace", a, 1, text, year, None)
    db.add_fact(f"world_{_name(a).lower()}", text, 0, "rp_peace", year)
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass


async def _notify(bot, iso: str, text: str, markup=None):
    for uid in players_of(iso):
        try:
            await bot.send_message(uid, text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass


async def finish_peace(bot, offer: dict, by_uid: int = 0) -> str:
    if not offer:
        return "⌛ Запрос мира уже закрыт."
    demands = (offer.get("demands") or "").strip()
    text = (f"🕊 <b>МИР ЗАКЛЮЧЁН</b>\n{_name(offer['from'])} ↔ {_name(offer['to'])}.\n"
            + (f"📋 Условия: {esc(demands)}" if demands else "Без предварительных условий."))
    try:
        from events import publish
        await db.arun(_end_war_sync, offer["a"], offer["b"], text, get_rp_datetime().get("year"))
        await publish(bot, text, notify_kind="war")
        await _notify(bot, offer["from"], text)
        await _notify(bot, offer["to"], text)
    except Exception:
        log.exception("Не удалось завершить войну миром")
    return text


async def request_peace(bot, wid: int, user) -> str:
    iso = world.mycountry(user.id)
    if not iso:
        return "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>"
    offer, err = await db.arun(create_offer, wid, iso, user.id)
    if not offer:
        return "❌ " + (err or "Не удалось создать запрос мира.")
    if err:
        return "🕊 " + err
    target_players = players_of(offer["to"])
    if target_players:
        markup = M([[B("✅ Принять мир", callback_data=f"pc:a:{offer['id']}")],
                    [B("📋 Выставить требования", callback_data=f"pc:d:{offer['id']}")],
                    [B("❌ Отклонить", callback_data=f"pc:n:{offer['id']}")]])
        text = (f"🕊 <b>Запрос мира</b>\n<b>{esc(_name(offer['from']))}</b> предлагает закончить войну.\n"
                f"Война: {esc(_name(offer['a']))} ↔ {esc(_name(offer['b']))}.\n\n"
                "Прими мир, отклони или выставь свои требования.")
        sent = 0
        for uid in target_players:
            try:
                await bot.send_message(uid, text, parse_mode="HTML", reply_markup=markup)
                sent += 1
            except Exception:
                pass
        extra = "" if sent else "\n⚠️ Не смог доставить в личку: игрок противника не начинал диалог с ботом."
        return f"🕊 Запрос мира отправлен стране <b>{esc(_name(offer['to']))}</b>." + extra
    accept = await db.arun(ai_decision, offer["id"])
    if accept:
        offer = await db.arun(accept_offer, offer["id"], 0)
        if not offer:
            return "⌛ Запрос мира уже закрыт."
        text = await finish_peace(bot, offer)
        return "✅ ИИ-страна согласилась на мир.\n\n" + text
    await db.arun(reject_offer, offer["id"], 0, "ИИ счёл продолжение войны выгоднее")
    return f"❌ <b>{esc(_name(offer['to']))}</b> отказалась от мира: по обстановке она считает, что может продолжать войну."


async def submit_demand(update, context, oid: str, text: str):
    user = update.effective_user
    offer = get_offer(oid)
    if not offer:
        await safe_reply(update.effective_message, "❌ Запрос мира уже неактуален.")
        return
    if user.id not in players_of(offer["to"]) and not is_staff(user.id):
        await safe_reply(update.effective_message, "❌ Требования выставляет страна, которой предложили мир.")
        return
    offer = await db.arun(set_demands, oid, text)
    if not offer:
        await safe_reply(update.effective_message, "❌ Запрос мира уже неактуален.")
        return
    markup = M([[B("✅ Принять условия", callback_data=f"pc:ta:{oid}")],
                [B("❌ Отклонить условия", callback_data=f"pc:tn:{oid}")]])
    msg = (f"📋 <b>Требования мира</b>\n<b>{esc(_name(offer['to']))}</b> выставила условия:\n"
           f"<blockquote>{esc(offer['demands'])}</blockquote>\n\n"
           f"<i>Запрос от {esc(_name(offer['from']))}.</i>")
    await _notify(context.bot, offer["from"], msg, markup)
    await safe_reply(update.effective_message, "✅ Требования отправлены противнику.")


async def callback(update, context):
    q = update.callback_query
    p = (q.data or "").split(":")
    act = p[1] if len(p) > 1 else ""
    oid = p[2] if len(p) > 2 else ""
    offer = get_offer(oid)
    if not offer or offer.get("status") not in ("pending", "terms"):
        await q.answer("Запрос мира уже закрыт.", show_alert=True)
        return
    uid = q.from_user.id
    staff = is_staff(uid)
    if act in ("a", "d", "n") and uid not in players_of(offer["to"]) and not staff:
        await q.answer("Это решает страна, которой предложили мир.", show_alert=True)
        return
    if act in ("ta", "tn") and uid not in players_of(offer["from"]) and not staff:
        await q.answer("Условия принимает страна-инициатор мира.", show_alert=True)
        return
    await q.answer()
    if act == "d":
        context.user_data["peace_demand"] = (oid, time.time())
        await edit_html(q, "📋 <b>Напиши требования одним сообщением</b> (10 минут).\n"
                           "Например: «вывод войск, репарации, признание границ».\n"
                           "<i>Потом их получит противник.</i>",
                        M([[B("↩️ Отмена", callback_data=f"pc:n:{oid}")]]))
        return
    if act == "a":
        offer = await db.arun(accept_offer, oid, uid)
        if not offer:
            await edit_html(q, "⌛ Запрос мира уже закрыт.", M([[B("🏠 Меню", callback_data="ui:home")]]))
            return
        text = await finish_peace(context.bot, offer, uid)
        await edit_html(q, "✅ " + text, M([[B("🏠 Меню", callback_data="ui:home")]]))
    elif act == "n":
        offer = await db.arun(reject_offer, oid, uid, "отклонено противником")
        if not offer:
            await edit_html(q, "⌛ Запрос мира уже закрыт.", M([[B("🏠 Меню", callback_data="ui:home")]]))
            return
        await _notify(context.bot, offer["from"], f"❌ <b>{esc(_name(offer['to']))}</b> отклонила запрос мира.")
        await edit_html(q, "❌ Запрос мира отклонён.", M([[B("🏠 Меню", callback_data="ui:home")]]))
    elif act == "ta":
        offer = await db.arun(accept_offer, oid, uid)
        if not offer:
            await edit_html(q, "⌛ Запрос мира уже закрыт.", M([[B("🏠 Меню", callback_data="ui:home")]]))
            return
        text = await finish_peace(context.bot, offer, uid)
        await edit_html(q, "✅ Условия приняты. " + text, M([[B("🏠 Меню", callback_data="ui:home")]]))
    elif act == "tn":
        offer = await db.arun(reject_offer, oid, uid, "условия отклонены")
        if not offer:
            await edit_html(q, "⌛ Запрос мира уже закрыт.", M([[B("🏠 Меню", callback_data="ui:home")]]))
            return
        await _notify(context.bot, offer["to"], f"❌ <b>{esc(_name(offer['from']))}</b> отклонила твои условия мира.")
        await edit_html(q, "❌ Условия отклонены.", M([[B("🏠 Меню", callback_data="ui:home")]]))


async def tick(bot):
    """Просроченные запросы мира закрываются."""
    changed = False
    offers = _offers()
    now = time.time()
    for o in offers.values():
        if o.get("status") in ("pending", "terms") and float(o.get("expires", 0)) < now:
            o["status"] = "expired"
            changed = True
            await _notify(bot, o["from"], f"⌛ Запрос мира с <b>{esc(_name(o['to']))}</b> истёк.")
            await _notify(bot, o["to"], f"⌛ Запрос мира от <b>{esc(_name(o['from']))}</b> истёк.")
    if changed:
        _save(offers)



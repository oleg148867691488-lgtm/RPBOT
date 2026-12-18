"""
GUARANTEES.PY — страны просят у демократической Британии гарантии безопасности (1938+).

Если Великобритания (GBR) придерживается демократической идеологии, с 1938 года
страны (Польша, Румыния, Греция, Турция и др.) периодически обращаются к ней за
гарантиями. Игрок-Британия получает запрос с кнопками; если Британией управляет
ИИ — решает бот. Выданная гарантия учитывается в aiwars.allies_of как защита.
"""
import json
import logging
import random
import secrets
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import world
from auth import is_staff
from histcountries import country_exists
from rptime import get_rp_datetime
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)

STATE_KEY = "guarantees_state"
GUARANTOR = "GBR"
DEMOCRATIC = {
    "Либеральная демократия", "Либерализм", "Социал-демократия", "Социал-либерализм",
    "Демократический социализм", "Консерватизм", "Неоконсерватизм", "Национал-либерализм",
    "Христианская демократия", "Республиканизм", "Прогрессивизм", "Либертарианство",
    "Экологизм", "Конституционная монархия", "Пацифизм",
}
SEEKERS = [
    ("H_CZECHOSLOVAKIA", 1938, 1939),
    ("POL", 1938, 1949),
    ("ROU", 1938, 1949),
    ("GRC", 1938, 1949),
    ("TUR", 1938, 1949),
]
GAP = 45 * 60
TTL = 6 * 3600
ACCEPT_P = 0.85


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso)


def _rp_year() -> int:
    try:
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def _state() -> dict:
    raw = world._load(STATE_KEY, {})
    st = raw if isinstance(raw, dict) else {}
    for k in ("given", "asked", "pending", "refused"):
        if not isinstance(st.get(k), dict):
            st[k] = {}
    return st


def _save(state: dict):
    db.set_setting(STATE_KEY, json.dumps(state, ensure_ascii=False))


def _players(iso: str = GUARANTOR) -> list:
    return [int(u) for u, c in world._load("mycountry", {}).items()
            if str(c or "").upper() == iso.upper()]


def occupied() -> set:
    return {str(c or "").upper() for c in world._load("mycountry", {}).values() if c}


def uk_is_democratic() -> bool:
    """ВБ идёт по демократии: либеральная/социал-демократия, консерватизм или конституционная монархия."""
    try:
        import society
        ideo = society.profile_fields(GUARANTOR).get("ideology")
        if not ideo:
            ideo = society.historical_defaults(GUARANTOR).get("ideology")
    except Exception:
        ideo = ""
    return str(ideo or "").strip() in DEMOCRATIC


def related(iso: str) -> set:
    """Кому страна дала гарантии / кто дал гарантии ей (для aiwars.allies_of)."""
    iso = str(iso or "").upper()
    if not iso:
        return set()
    st = _state()
    y = _rp_year()
    out = set()
    for target, rec in (st.get("given") or {}).items():
        if not isinstance(rec, dict):
            continue
        by = str(rec.get("by") or GUARANTOR).upper()
        target = str(target or "").upper()
        if not by or not target:
            continue
        if y and not (country_exists(by, y) and country_exists(target, y)):
            continue
        if iso == by:
            out.add(target)
        elif iso == target:
            out.add(by)
    return out


def list_given() -> list:
    """Список действующих гарантий: [(кто дал, кому дал, год)]."""
    st = _state()
    y = _rp_year()
    out = []
    for target, rec in (st.get("given") or {}).items():
        if not isinstance(rec, dict):
            continue
        by = str(rec.get("by") or GUARANTOR).upper()
        if y and not (country_exists(by, y) and country_exists(target, y)):
            continue
        out.append((by, str(target).upper(), int(rec.get("year") or 0)))
    return sorted(out)


def _already_protected(iso: str, year: int) -> bool:
    try:
        import aiwars
        if iso in aiwars.allies_of(GUARANTOR, with_blocs=False) or iso in aiwars.allies_of(GUARANTOR):
            return True
    except Exception:
        pass
    try:
        if any(GUARANTOR in pair and iso in pair for pair in world.wars()):
            return True
    except Exception:
        pass
    return False


def eligible(year: int, state: dict = None) -> list:
    """Кому в этом году имеет смысл просить гарантии у Британии."""
    y = int(year or 0)
    st = state or _state()
    given = st.get("given") or {}
    asked = st.get("asked") or {}
    occ = occupied()
    out = []
    for iso, y0, y1 in SEEKERS:
        iso = iso.upper()
        if not (y0 <= y <= y1):
            continue
        if iso in given or str(asked.get(iso) or "") == str(y):
            continue
        if not country_exists(iso, y) or iso in occ:
            continue
        if _already_protected(iso, y):
            continue
        out.append(iso)
    return out


def _bot_accept(iso: str, year: int) -> bool:
    if not uk_is_democratic():
        return False
    return random.random() < ACCEPT_P


def _result_text(iso: str, accepted: bool, year: int) -> str:
    if accepted:
        return (f"Великобритания предоставила гарантии безопасности стране {_name(iso)}: "
                f"в случае нападения на {_name(iso)} Британия обязуется помочь.")
    return f"Великобритания отказалась предоставить гарантии безопасности стране {_name(iso)}."


async def _publish_result(bot, iso: str, accepted: bool, year: int) -> str:
    text = _result_text(iso, accepted, year)
    try:
        await db.arun(db.add_fact, f"world_{_name(iso).lower()}", text, 0, "rp_guarantees", year)
    except Exception:
        log.debug("Не удалось сохранить факт о гарантиях", exc_info=True)
    try:
        import events
        head = "🛡 Гарантии безопасности" if accepted else "🚫 Отказ в гарантиях"
        await events.publish(bot, f"{head} · {esc(_name(iso))}\n{esc(text)}", notify_kind="war")
    except Exception:
        log.debug("Не удалось опубликовать новость о гарантиях", exc_info=True)
    return text


async def resolve(bot, rid: str, accepted: bool = None, how: str = "") -> str:
    """Закрыть запрос: принять/отклонить (None — решает бот) и опубликовать итог."""
    state = _state()
    req = (state.get("pending") or {}).get(str(rid))
    if not req:
        return "Запрос уже закрыт."
    iso = str(req.get("iso") or "").upper()
    year = int(req.get("year") or _rp_year() or 0)
    if accepted is None:
        accepted = _bot_accept(iso, year)
    state["pending"].pop(str(rid), None)
    if accepted:
        state.setdefault("given", {})[iso] = {"by": GUARANTOR, "year": year, "ts": time.time()}
    else:
        state.setdefault("refused", {})[iso] = {"year": year, "ts": time.time()}
    _save(state)
    text = await _publish_result(bot, iso, accepted, year)
    for uid, mid in req.get("msgs") or []:
        try:
            await bot.edit_message_text(chat_id=uid, message_id=mid, text=text)
        except Exception:
            pass
    return text


async def _create_request(bot, iso: str, year: int) -> str:
    rid = secrets.token_hex(4)
    state = _state()
    state.setdefault("pending", {})[rid] = {"iso": iso, "year": year, "ts": time.time(), "msgs": []}
    state.setdefault("asked", {})[iso] = year
    state["last_ts"] = time.time()
    _save(state)
    players = _players(GUARANTOR)
    if players:
        text = (f"🛡 <b>Просьба о гарантиях безопасности</b>\n\n"
                f"<b>{esc(_name(iso))}</b> просит <b>{esc(_name(GUARANTOR))}</b> предоставить гарантии "
                f"безопасности: в случае нападения на {esc(_name(iso))} Британия должна оказать помощь.\n\n"
                f"Год РП: <b>{year or '—'}</b>. Если не ответить за {TTL // 3600} ч, решит бот.")
        kb = M([[B("✅ Дать гарантии", callback_data=f"gt:y:{rid}"),
                 B("❌ Отклонить", callback_data=f"gt:n:{rid}")]])
        sent = []
        for uid in players:
            try:
                m = await bot.send_message(chat_id=uid, text=text, parse_mode="HTML", reply_markup=kb)
                sent.append([uid, m.message_id])
            except Exception as e:
                log.info("Игрок Британии %s не получил запрос гарантий: %s", uid, e)
        if sent:
            state = _state()
            if rid in (state.get("pending") or {}):
                state["pending"][rid]["msgs"] = sent
                _save(state)
            return f"📨 Запрос гарантий для {_name(iso)} отправлен игроку Британии."
    return await resolve(bot, rid, None, "решение бота")


async def callback(update, context):
    q = update.callback_query
    p = (q.data or "").split(":")
    if len(p) < 3 or p[1] not in ("y", "n"):
        await q.answer()
        return
    rid = p[2]
    state = _state()
    req = (state.get("pending") or {}).get(rid)
    if not req:
        await q.answer("Запрос уже закрыт.", show_alert=True)
        return
    if q.from_user.id not in _players(GUARANTOR) and not is_staff(q.from_user.id):
        await q.answer("Решает Великобритания.", show_alert=True)
        return
    await q.answer("Принято" if p[1] == "y" else "Отклонено")
    msg = await resolve(context.bot, rid, p[1] == "y", "решил игрок")
    try:
        await q.edit_message_text(msg)
    except Exception:
        pass


async def tick(bot):
    """Из events.tick: раз в ~45 мин страны просят у демократической Британии гарантии."""
    try:
        y = _rp_year()
        if not y or y < 1938 or not uk_is_democratic():
            return
        now = time.time()
        state = _state()
        for rid, req in list((state.get("pending") or {}).items()):
            if now - float(req.get("ts") or now) > TTL:
                try:
                    await resolve(bot, rid, None, "бот решил (нет ответа)")
                except Exception:
                    log.exception("Не удалось обработать просроченный запрос гарантий")
        state = _state()
        if state.get("pending"):
            return
        if now - float(state.get("last_ts") or 0) < GAP:
            return
        cands = eligible(y, state)
        if not cands:
            return
        await _create_request(bot, random.choice(cands), y)
    except Exception:
        log.exception("Тик гарантий безопасности не удался")

"""
UN.PY — Организация Объединённых Наций в РП-мире.

• ООН публикует новость о голосовании и ведёт мини-голосование стран.
• У стран есть вес голоса (в скобках в панели): крупные державы весят больше.
• Игроки голосуют: /un vote yes|no|abstain. Страны без игроков голосуют сами.
• Бот сам обращается в ООН, когда стране угрожают: война, ультиматум, агрессия.
"""
import json
import logging
import random
import re
import time

from telegram import InlineKeyboardButton as B
from telegram import InlineKeyboardMarkup as M

import database as db
import world
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)

VOTE_HOURS = 12                 # сколько реальных часов идёт мини-голосование
MAX_VOTES = 12                  # сколько последних голосований хранить
WEIGHTS = {
    "USA": 15, "CHN": 15, "RUS": 12, "GBR": 10, "FRA": 10, "DEU": 9, "IND": 9,
    "JPN": 8, "BRA": 7, "CAN": 7, "AUS": 7, "ITA": 6, "ESP": 6, "KOR": 6,
    "TUR": 6, "SAU": 6, "IRN": 4, "ISR": 4, "POL": 4, "UKR": 4, "PAK": 4,
    "EGY": 4, "MEX": 4, "IDN": 4, "NGA": 3, "ZAF": 3, "ARG": 3, "SWE": 3,
    "NOR": 3, "NLD": 3, "BEL": 3, "CHE": 3, "AUT": 3, "GRE": 3, "CZE": 3,
    "ROU": 3, "HUN": 3, "FIN": 3, "DNK": 3, "PRT": 3, "IRL": 3, "NZL": 3,
    "KAZ": 3, "UZB": 3, "AZE": 3, "VNM": 3, "THA": 3, "MYS": 3, "PHL": 3,
}
KIND_TITLE = {
    "condemn": "Осудить агрессию против {target}",
    "sanctions": "Ввести санкции против {against}",
    "aid": "Оказать помощь {target}",
    "peace": "Призвать к миру между {target} и {against}",
}


def active() -> bool:
    return db.get_setting("un_active", "on") != "off"


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso) if iso else "—"


def members() -> set:
    """Страны-члены ООН: реальные страны + страны, занятые игроками, без аннексированных."""
    out = {iso for iso in ISO_RU if iso and not iso.startswith("X_")}
    out |= {c for c in world._load("mycountry", {}).values() if c}
    out -= set(world.annexed_map())
    return out


def weight(iso: str) -> int:
    return int(WEIGHTS.get(iso, 1))


def occupied() -> set:
    return {c for c in world._load("mycountry", {}).values() if c}


def _votes() -> list:
    raw = world._load("un_votes", [])
    return raw if isinstance(raw, list) else []


def _save(votes: list):
    db.set_setting("un_votes", json.dumps(votes[-MAX_VOTES:], ensure_ascii=False))


def _open(v: dict) -> bool:
    return not v.get("closed") and float(v.get("ends", 0)) > time.time()


def vote_keyboard(vote: dict):
    """Три кнопки под новостью ООН: за / против / воздержаться."""
    if not vote or not _open(vote):
        return None
    vid = int(vote.get("id", 0))
    return M([[B("✅ За", callback_data=f"un:v:{vid}:yes"),
               B("❌ Против", callback_data=f"un:v:{vid}:no"),
               B("⚪ Воздержаться", callback_data=f"un:v:{vid}:abstain")]])


def _title(kind: str, target: str, against: str) -> str:
    return KIND_TITLE.get(kind, "Решение ООН по {target}").format(
        target=_name(target), against=_name(against))


def _default_kind(kind: str, target: str, against: str) -> str:
    return kind if kind in KIND_TITLE else "condemn"


def ai_choice(iso: str, vote: dict) -> str:
    """Как голосует страна без игрока: по союзам, вассалам и здравому смыслу."""
    target, against, kind = vote.get("target"), vote.get("against"), vote.get("kind", "condemn")
    if iso == against:
        return "no"
    if iso == target:
        return "yes"
    allies_t, allies_a, suz = set(), set(), {}
    try:
        import aiwars
        allies_t = aiwars.allies_of(target) if target else set()
        allies_a = aiwars.allies_of(against) if against else set()
        suz = aiwars.vassals()
    except Exception:
        pass
    if suz.get(iso) == against and against:
        return "no"
    if suz.get(iso) == target and target:
        return "yes"
    if iso in allies_t:
        return "yes"
    if iso in allies_a:
        return "no"
    probs = {"condemn": (.55, .25, .20), "sanctions": (.45, .30, .25),
             "aid": (.52, .18, .30), "peace": (.65, .10, .25)}.get(kind, (.5, .25, .25))
    r = random.random()
    return "yes" if r < probs[0] else "no" if r < probs[0] + probs[1] else "abstain"


def create_vote(target: str, against: str = "", kind: str = "condemn", reason: str = "") -> dict:
    """Создать голосование и сразу собрать голоса всех ИИ-стран. Вызывать через db.arun."""
    if not active() or not target:
        return {}
    kind = _default_kind(kind, target, against)
    votes = _votes()
    now = time.time()
    vid = max([int(v.get("id", 0)) for v in votes] or [0]) + 1
    mem = members() | {target, against} - {""}
    vote = {"id": vid, "kind": kind, "target": target, "against": against,
            "title": _title(kind, target, against), "reason": reason,
            "created": now, "ends": now + VOTE_HOURS * 3600,
            "votes": {}, "closed": False, "result": ""}
    pcs = occupied()
    for iso in mem:
        if iso and iso not in pcs:
            vote["votes"][iso] = ai_choice(iso, vote)
    votes.append(vote)
    _save(votes)
    return vote


def set_vote(vid: int, iso: str, choice: str):
    """Игрок меняет свой голос. Возвращает (голосование, ошибка). Вызывать через db.arun."""
    ch = (choice or "").lower()
    ch = ("yes" if ch in ("yes", "да", "за", "y", "1") else
          "no" if ch in ("no", "нет", "против", "n", "0") else
          "abstain" if ch in ("abstain", "воздержался", "воздержаться", "воздержание", "a") else "")
    if not ch:
        return None, "Голос: <code>yes</code>, <code>no</code> или <code>abstain</code>."
    votes = _votes()
    vote = next((v for v in votes if int(v.get("id", 0)) == int(vid)), None)
    if not vote:
        return None, "Голосование не найдено."
    if not _open(vote):
        return None, "Голосование уже закрыто."
    vote.setdefault("votes", {})[iso] = ch
    _save(votes)
    return vote, None


def tally(vote: dict) -> dict:
    groups = {"yes": [], "no": [], "abstain": []}
    valid = {i for i in (members() | {vote.get("target"), vote.get("against")}) if i}
    for iso, ch in (vote.get("votes") or {}).items():
        if iso in valid and ch in groups:
            groups[ch].append(iso)
    for ch in groups:
        groups[ch].sort(key=lambda i: (-weight(i), _name(i)))
    sums = {ch: sum(weight(i) for i in groups[ch]) for ch in groups}
    undecided = sorted((valid - set(groups["yes"]) - set(groups["no"]) - set(groups["abstain"])),
                       key=lambda i: (-weight(i), _name(i)))
    return {"groups": groups, "sums": sums, "undecided": undecided,
            "accepted": sums["yes"] > sums["no"]}


def _group_line(label: str, isos: list, total: int, limit: int = 16) -> str:
    if not isos:
        return f"{label}: <b>{total}</b>"
    shown = ", ".join(f"{esc(_name(i))} ({weight(i)})" for i in isos[:limit])
    more = f" … ещё {len(isos) - limit}" if len(isos) > limit else ""
    return f"{label}: <b>{total}</b>\n{shown}{more}"


def panel_text(user_iso: str = None) -> str:
    if not active():
        return ("⏸ <b>ООН отключена</b>\n\nАпеллировать некуда. Включить: <code>/bloc un on</code> (админ).")
    votes = _votes()
    active_votes = sorted([v for v in votes if _open(v)], key=lambda v: int(v.get("id", 0)))
    vote = active_votes[-1] if active_votes else (votes[-1] if votes else None)
    if not vote:
        return "🇺🇳 <b>ООН</b>\n\nПока голосований нет. Бот откроет голосование, когда кому-то будет угрожать война или ультиматум."
    t = tally(vote)
    lines = ["🇺🇳 <b>ООН · ГЕНЕРАЛЬНАЯ АССАМБЛЕЯ</b>",
             f"<i>В скобках — вес голоса страны</i>", "━━━━━━━━━━━━━━━━",
             f"<b>#{vote['id']} · {esc(vote.get('title', ''))}</b>"]
    if vote.get("reason"):
        lines.append(f"↳ {esc(str(vote['reason'])[:300])}")
    lines += [f"Цель: <b>{esc(_name(vote.get('target')))}</b>"
              + (f" · против: <b>{esc(_name(vote.get('against')))}</b>" if vote.get("against") else ""),
              f"За: <b>{t['sums']['yes']}</b> · Против: <b>{t['sums']['no']}</b> · "
              f"Воздержались: <b>{t['sums']['abstain']}</b>"]
    if _open(vote):
        left = max(1, int((float(vote.get("ends", 0)) - time.time()) // 3600))
        lines.append(f"⏳ До конца: ≈ {left} ч · голосов стран-игроков ждём: {len(t['undecided'])}")
    else:
        lines.append(vote.get("result_text") or "Голосование закрыто.")
    lines += ["", _group_line("✅ За", t["groups"]["yes"], t["sums"]["yes"]),
              "", _group_line("❌ Против", t["groups"]["no"], t["sums"]["no"]),
              "", _group_line("⚪ Воздержались", t["groups"]["abstain"], t["sums"]["abstain"])]
    if t["undecided"]:
        lines += ["", _group_line("❓ Ещё не голосовали", t["undecided"], len(t["undecided"]), 10)]
    if active_votes and len(active_votes) > 1:
        lines.append("\nЕщё активные: " + ", ".join(f"#{v['id']}" for v in active_votes[:-1]))
    if _open(vote):
        lines.append("\n🗳 <b>Голосовать:</b> кнопками ниже или <code>/un vote yes|no|abstain</code>")
        if user_iso:
            my = (vote.get("votes") or {}).get(user_iso)
            lines.append(f"Твой голос: <b>{ {'yes':'за','no':'против','abstain':'воздержался'}.get(my, 'ещё не голосовал') }</b>")
    return "\n".join(lines)


def news_text(vote: dict, closed: bool = False) -> str:
    t = tally(vote)
    head = "ГОЛОСОВАНИЕ ЗАВЕРШЕНО" if closed else "ООН ОТКРЫВАЕТ ГОЛОСОВАНИЕ"
    lines = [f"🇺🇳 <b>ООН · {head}</b>", "━━━━━━━━━━━━━━━━",
             f"<b>#{vote['id']} · {esc(vote.get('title', ''))}</b>"]
    if vote.get("reason"):
        lines.append(f"<blockquote>{esc(str(vote['reason'])[:500])}</blockquote>")
    lines.append(f"🎯 {esc(_name(vote.get('target')))}"
                 + (f" ↔ {esc(_name(vote.get('against')))}" if vote.get("against") else ""))
    if closed:
        lines.append(vote.get("result_text") or "")
        lines.append(f"За: <b>{t['sums']['yes']}</b> · Против: <b>{t['sums']['no']}</b> · "
                     f"Воздержались: <b>{t['sums']['abstain']}</b>")
    else:
        lines.append(f"За: <b>{t['sums']['yes']}</b> · Против: <b>{t['sums']['no']}</b> · "
                     f"Воздержались: <b>{t['sums']['abstain']}</b>")
        lines.append("🗳 Голосуй кнопками ниже: <b>За</b> · <b>Против</b> · <b>Воздержаться</b>")
        lines.append(f"<i>Или командой /un. Вес голоса — в скобках.</i>")
    return "\n".join(lines)


def _persist_news(vote: dict, text: str, closed: bool):
    """Пишет новость ООН в мировую ленту и факты (Турso/SQLite)."""
    from rptime import get_rp_datetime
    year = get_rp_datetime().get("year")
    target = vote.get("target") or ""
    plain = re.sub(r"<[^>]+>", "", text or "")
    db.add_world_event("un", target, 2, plain, year, None)
    if target:
        db.add_fact(f"world_{_name(target).lower()}", plain, 0, "rp_un", year)


def find_recent(target: str, kind: str, seconds: float):
    now = time.time()
    for v in reversed(_votes()):
        if v.get("target") == target and v.get("kind") == kind and not v.get("closed") \
                and now - float(v.get("created", 0)) < seconds:
            return v
    return None


def close_vote(vid: int) -> dict:
    """Закрыть голосование: добрать голоса стран и посчитать итог. Вызывать через db.arun."""
    votes = _votes()
    vote = next((v for v in votes if int(v.get("id", 0)) == int(vid)), None)
    if not vote or vote.get("closed"):
        return {}
    for iso in members():
        if iso and iso not in vote.get("votes", {}):
            vote.setdefault("votes", {})[iso] = ai_choice(iso, vote)
    vote["closed"] = True
    t = tally(vote)
    vote["result"] = "accepted" if t["accepted"] else "rejected"
    vote["result_text"] = (
        f"✅ <b>Принято</b>: за {t['sums']['yes']} против {t['sums']['no']}, "
        f"воздержались {t['sums']['abstain']}" if t["accepted"] else
        f"❌ <b>Не принято</b>: за {t['sums']['yes']} против {t['sums']['no']}, "
        f"воздержались {t['sums']['abstain']}")
    _save(votes)
    return vote


def latest_open():
    open_votes = [v for v in _votes() if _open(v)]
    return max(open_votes, key=lambda v: int(v.get("id", 0))) if open_votes else None


async def callback(update, context):
    """Кнопки под новостью ООН: un:v:<id>:yes|no|abstain."""
    q = update.callback_query
    p = (q.data or "").split(":")
    if len(p) < 4 or p[1] != "v":
        await q.answer()
        return
    try:
        vid = int(p[2])
    except ValueError:
        await q.answer("Некорректное голосование.", show_alert=True)
        return
    iso = world.mycountry(q.from_user.id)
    if not iso:
        await q.answer("Сначала выбери страну: /mycountry Россия", show_alert=True)
        return
    if iso not in members():
        await q.answer("Эта страна не участвует в голосовании ООН.", show_alert=True)
        return
    updated, err = await db.arun(set_vote, vid, iso, p[3])
    if err:
        await q.answer(err, show_alert=True)
        return
    choice = {"yes": "За", "no": "Против", "abstain": "Воздержался"}.get((updated.get("votes") or {}).get(iso), "")
    await q.answer(f"Голос учтён: {choice}")
    text = news_text(updated, closed=False)
    markup = vote_keyboard(updated)
    try:
        await q.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    except Exception:
        try:
            await q.edit_message_reply_markup(reply_markup=markup)
        except Exception:
            log.debug("Не удалось обновить сообщение ООН после голоса", exc_info=True)


async def appeal(bot, target: str, against: str = "", kind: str = "condemn", reason: str = ""):
    """Открыть голосование ООН и опубликовать новость в мировой ленте."""
    if not active() or not target:
        return {}
    already = await db.arun(find_recent, target, kind, 6 * 3600)
    if already:
        return already
    vote = await db.arun(create_vote, target, against, kind, reason)
    if not vote:
        return {}
    text = news_text(vote, closed=False)
    await db.arun(_persist_news, vote, text, False)
    try:
        from events import publish
        await publish(bot, text, reply_markup=vote_keyboard(vote))
    except Exception:
        log.exception("Не удалось опубликовать новость ООН")
    return vote


async def on_war(bot, victim: str, aggressor: str = "", reason: str = ""):
    if victim == aggressor:
        return {}
    return await appeal(bot, victim, aggressor, "condemn",
                        reason or f"На <b>{esc(_name(victim))}</b> напала <b>{esc(_name(aggressor))}</b>. ООН должна отреагировать.")


async def on_attack(bot, victim: str, aggressor: str = "", reason: str = ""):
    return await appeal(bot, victim, aggressor, "condemn",
                        reason or f"Против <b>{esc(_name(victim))}</b> совершена вооружённая акция. ООН должна отреагировать.")


async def tick(bot):
    """Закрыть истёкшие голосования и опубликовать результаты."""
    for v in list(_votes()):
        if v.get("closed") or float(v.get("ends", 0)) > time.time():
            continue
        try:
            closed = await db.arun(close_vote, int(v.get("id", 0)))
            if not closed:
                continue
            text = news_text(closed, closed=True)
            await db.arun(_persist_news, closed, text, True)
            from events import publish
            await publish(bot, text)
        except Exception:
            log.exception("Не удалось закрыть голосование ООН")




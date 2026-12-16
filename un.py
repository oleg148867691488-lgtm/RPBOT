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
from tg import safe_reply
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)

VOTE_HOURS = 12                 # сколько реальных часов идёт мини-голосование
MAX_VOTES = 12                  # сколько последних голосований хранить
RESOLUTION_COOLDOWN = 1200      # 20 минут между своими резолюциями
MAX_OPEN_RESOLUTIONS = 5        # сколько резолюций игроков может висеть одновременно
RES_TEXT_MIN, RES_TEXT_MAX = 8, 600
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


P5 = frozenset({"USA", "CHN", "RUS", "GBR", "FRA"})
UN_FOUNDED_YEAR = 1945


def rp_year() -> int:
    try:
        from rptime import get_rp_datetime
        y = get_rp_datetime().get("year")
        return int(y) if y else 0
    except Exception:
        return 0


def available() -> bool:
    """ООН существует только с 1945 года РП (если год ещё не задан — считаем современность)."""
    y = rp_year()
    return not y or y >= UN_FOUNDED_YEAR


def unavailable_reason() -> str:
    y = rp_year()
    if y and y < UN_FOUNDED_YEAR:
        return f"ООН ещё не создана: она основана в 1945 году, а сейчас идёт {y} год."
    return ""


def unavailable_text() -> str:
    y = rp_year()
    return ("🇺🇳 <b>ООН ещё не создана</b>\n\n"
            "Организация Объединённых Наций появится только в <b>1945 году</b>"
            + (f", а сейчас идёт <b>{y}</b> год." if y else ".")
            + "\n\nДо этого международные споры решаются дипломатией, союзами и войнами.")


def collapsed() -> bool:
    return db.get_setting("un_collapsed", "off") == "on"


def active() -> bool:
    return available() and not collapsed() and db.get_setting("un_active", "on") != "off"


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso) if iso else "—"


def left_members() -> set:
    """Страны, которые официально вышли из ООН (настройка un_left)."""
    try:
        raw = json.loads(db.get_setting("un_left") or "[]")
        return {str(x) for x in raw} if isinstance(raw, list) else set()
    except (ValueError, TypeError):
        return set()


def _save_left(ids: set):
    db.set_setting("un_left", json.dumps(sorted(ids)))


def leave_member(iso: str) -> bool:
    """Записать выход страны из ООН. Вызывать через db.arun. True — если вышла впервые."""
    iso = (iso or "").upper()
    if not iso:
        return False
    left = left_members()
    if iso in left:
        return False
    left.add(iso)
    _save_left(left)
    return True


def rejoin_member(iso: str) -> bool:
    """Вернуть страну в ООН. Вызывать через db.arun. True — если её не было в списке вышедших."""
    iso = (iso or "").upper()
    left = left_members()
    if iso not in left:
        return False
    left.discard(iso)
    _save_left(left)
    return True


def _collapse_un() -> bool:
    """Распустить ООН и закрыть открытые голосования. Вызывать через db.arun."""
    if collapsed():
        return False
    db.set_setting("un_active", "off")
    db.set_setting("un_collapsed", "on")
    votes = _votes()
    changed = False
    for v in votes:
        if not v.get("closed"):
            v["closed"] = True
            v["result"] = "cancelled"
            v["result_text"] = "💥 ООН распалась — голосование отменено."
            changed = True
    if changed:
        _save(votes)
    return True


def members() -> set:
    """Страны-члены ООН: реальные страны + страны, занятые игроками, без аннексированных и вышедших."""
    out = {iso for iso in ISO_RU if iso and not iso.startswith(("X_", "H_"))}
    out |= {c for c in world._load("mycountry", {}).values() if c}
    out -= set(world.annexed_map())
    out -= left_members()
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
    if not available() or not vote or not _open(vote):
        return None
    vid = int(vote.get("id", 0))
    return M([[B("✅ За", callback_data=f"un:v:{vid}:yes"),
               B("❌ Против", callback_data=f"un:v:{vid}:no"),
               B("⚪ Воздержаться", callback_data=f"un:v:{vid}:abstain")]])


def _title(kind: str, target: str, against: str) -> str:
    return KIND_TITLE.get(kind, "Решение ООН по {target}").format(
        target=_name(target), against=_name(against))


def _default_kind(kind: str, target: str, against: str) -> str:
    return kind if kind in KIND_TITLE or kind == "resolution" else "condemn"


def ai_choice(iso: str, vote: dict) -> str:
    """Как голосует страна без игрока: по союзам, вассалам и здравому смыслу."""
    target, against, kind = vote.get("target"), vote.get("against"), vote.get("kind", "condemn")
    author = vote.get("author") or ""
    if iso == against:
        return "no"
    if iso == target:
        return "yes"
    if author and iso == author:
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
    if kind == "resolution":
        if author and suz.get(iso) == author:
            return "yes"
        author_ally = False
        if author:
            try:
                import aiwars
                author_ally = iso in aiwars.allies_of(author)
            except Exception:
                pass
        probs = (.62, .18, .20) if author_ally else (.42, .35, .23)
        r = random.random()
        return "yes" if r < probs[0] else "no" if r < probs[0] + probs[1] else "abstain"
    probs = {"condemn": (.55, .25, .20), "sanctions": (.45, .30, .25),
             "aid": (.52, .18, .30), "peace": (.65, .10, .25)}.get(kind, (.5, .25, .25))
    r = random.random()
    return "yes" if r < probs[0] else "no" if r < probs[0] + probs[1] else "abstain"


def create_vote(target: str, against: str = "", kind: str = "condemn", reason: str = "",
                title: str = "", author: str = "") -> dict:
    """Создать голосование и сразу собрать голоса всех ИИ-стран. Вызывать через db.arun."""
    if not active() or (not target and not title):
        return {}
    kind = _default_kind(kind, target, against)
    votes = _votes()
    now = time.time()
    vid = max([int(v.get("id", 0)) for v in votes] or [0]) + 1
    mem = (members() | {target, against, author}) - {""}
    vote = {"id": vid, "kind": kind, "target": target, "against": against,
            "title": title or _title(kind, target, against), "reason": reason,
            "created": now, "ends": now + VOTE_HOURS * 3600,
            "votes": {}, "closed": False, "result": ""}
    if author:
        vote["author"] = author
    pcs = occupied()
    for iso in mem:
        if iso and iso not in pcs:
            vote["votes"][iso] = ai_choice(iso, vote)
    if author and author in members():
        vote["votes"][author] = "yes"           # автор резолюции автоматически голосует «За»
    votes.append(vote)
    _save(votes)
    return vote


def _res_cooldowns() -> dict:
    try:
        data = json.loads(db.get_setting("un_res_cooldown") or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def proposal_check(iso: str) -> str:
    """Проверить, может ли страна предлагать резолюцию. Пустая строка — можно."""
    iso = (iso or "").upper()
    if not available():
        return unavailable_reason()
    if collapsed():
        return "ООН распалась — резолюции больше не принимаются."
    if not active():
        return "ООН сейчас не работает."
    if not iso:
        return "Сначала выбери страну: /mycountry Россия"
    if iso not in members():
        return "Твоя страна не участвует в ООН (вышла из состава или аннексирована)."
    try:
        import players
        import persons
        if players.is_org(iso) or persons.is_person(iso):
            return "Резолюции ООН подаются только от имени страны, а не организации или персонажа."
    except Exception:
        pass
    return ""


def _res_limits_error(iso: str) -> str:
    iso = (iso or "").upper()
    if not iso:
        return ""
    for v in _votes():
        if v.get("kind") == "resolution" and v.get("author") == iso and _open(v):
            return "У твоей страны уже есть открытая резолюция — дождись окончания голосования."
    last = float(_res_cooldowns().get(iso) or 0)
    if last and time.time() - last < RESOLUTION_COOLDOWN:
        mins = max(1, int((RESOLUTION_COOLDOWN - (time.time() - last) + 59) // 60))
        return f"Новую резолюцию можно подать примерно через {mins} мин."
    open_count = sum(1 for v in _votes() if v.get("kind") == "resolution" and _open(v))
    if open_count >= MAX_OPEN_RESOLUTIONS:
        return f"Сейчас уже {open_count} открытых резолюций — дождись закрытия хотя бы одной."
    return ""


def create_resolution(iso: str, text: str):
    """Создать резолюцию игрока. Возвращает (голосование, ошибка). Вызывать через db.arun."""
    iso = (iso or "").upper()
    err = proposal_check(iso) or _res_limits_error(iso)
    if err:
        return {}, err
    raw = re.sub(r"[ \t]+", " ", (text or "").strip())
    raw = re.sub(r"\n{3,}", "\n\n", raw)
    if len(raw) < RES_TEXT_MIN:
        return {}, f"Слишком короткая резолюция: нужно минимум {RES_TEXT_MIN} символов."
    if len(raw) > RES_TEXT_MAX:
        return {}, (f"Слишком длинная резолюция: максимум {RES_TEXT_MAX} символов "
                    f"(сейчас {len(raw)}).")
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if not lines:
        return {}, "Текст резолюции пустой."
    title = lines[0][:140]
    if len(lines) > 1:
        body = "\n".join(lines[1:])[:500]
    else:
        body = raw[:500] if len(raw) > 140 else ""
    vote = create_vote("", "", "resolution", body, title=title, author=iso.upper())
    if not vote:
        return {}, "Не удалось создать резолюцию — ООН отключена или распущена."
    cooldowns = _res_cooldowns()
    cooldowns[iso.upper()] = time.time()
    db.set_setting("un_res_cooldown", json.dumps(cooldowns, ensure_ascii=False))
    return vote, ""


def can_propose(viewer_id: int) -> bool:
    iso = world.mycountry(viewer_id)
    return not (proposal_check(iso) or _res_limits_error(iso))


def propose_screen(viewer_id: int):
    """Экран подачи своей резолюции ООН."""
    if not available():
        rows = [[B("🏠 Меню", callback_data="ui:home")]]
        return unavailable_text(), M(rows)
    iso = world.mycountry(viewer_id)
    err = proposal_check(iso) or _res_limits_error(iso)
    lines = ["🇺🇳 <b>НОВАЯ РЕЗОЛЮЦИЯ ООН</b>", "━━━━━━━━━━━━━━━━", ""]
    if err:
        lines.append(f"❌ {esc(err)}")
        rows = [[B("🏛 К ООН", callback_data="ui:un"), B("🏠 Меню", callback_data="ui:home")]]
        return "\n".join(lines), M(rows)
    lines += [
        f"🏳️ Страна: <b>{esc(_name(iso))}</b>",
        "",
        "Ты можешь предложить свою резолюцию Генеральной Ассамблее ООН:",
        "• она появится в мировой ленте с кнопками голосования;",
        f"• голосование идёт {VOTE_HOURS} ч, твоя страна автоматически голосует «За»;",
        "• ИИ-страны и другие игроки смогут проголосовать «За», «Против» или «Воздержаться».",
        "",
        f"Напиши текст резолюции следующим сообщением ({RES_TEXT_MIN}–{RES_TEXT_MAX} символов).",
        "Первая строка станет заголовком, остальные — пояснением.",
        "",
        f"<i>Одна открытая резолюция от страны; новая — через {RESOLUTION_COOLDOWN // 60} мин после подачи.</i>",
        "<i>Отмена: /un cancel</i>",
    ]
    rows = [[B("🏛 К ООН", callback_data="ui:un"), B("🏠 Меню", callback_data="ui:home")]]
    return "\n".join(lines), M(rows)


async def submit_resolution(bot, iso: str, text: str):
    """Создать и опубликовать резолюцию игрока. Возвращает (голосование, ошибка)."""
    if not active():
        return {}, proposal_check(iso) or "ООН сейчас не работает."
    vote, err = await db.arun(create_resolution, iso, text)
    if err or not vote:
        return {}, err or "Не удалось создать резолюцию."
    text_news = news_text(vote, closed=False)
    await db.arun(_persist_news, vote, text_news, False)
    try:
        from events import publish
        await publish(bot, text_news, reply_markup=vote_keyboard(vote))
    except Exception:
        log.exception("Не удалось опубликовать резолюцию ООН")
    return vote, ""


async def resolution_from_text(update, context, text: str):
    """Обработать текст резолюции от игрока (из команды или следующего сообщения)."""
    msg, user = update.effective_message, update.effective_user
    if not msg or not user:
        return
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    vote, err = await submit_resolution(context.bot, iso, text)
    if err:
        await safe_reply(msg, "❌ " + esc(err))
        return
    await safe_reply(msg, f"🇺🇳 <b>Резолюция #{vote['id']} создана и выставлена на голосование.</b>\n\n"
                          + panel_text(iso), reply_markup=vote_keyboard(vote))


def set_vote(vid: int, iso: str, choice: str):
    """Игрок меняет свой голос. Возвращает (голосование, ошибка). Вызывать через db.arun."""
    if not available():
        return None, unavailable_reason()
    if not active():
        return None, "ООН сейчас не работает."
    ch = (choice or "").lower()
    ch = ("yes" if ch in ("yes", "да", "за", "y", "1") else
          "no" if ch in ("no", "нет", "против", "n", "0") else
          "abstain" if ch in ("abstain", "воздержался", "воздержаться", "воздержание", "a") else "")
    if not ch:
        return None, "Голос: <code>yes</code>, <code>no</code> или <code>abstain</code>."
    if iso not in members():
        return None, "Эта страна не участвует в голосованиях ООН (вышла из ООН или не состоит в ней)."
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
    valid = {i for i in (members() | {vote.get("target"), vote.get("against"), vote.get("author")}) if i}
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
    if not available():
        return unavailable_text()
    if collapsed():
        return ("💥 <b>ООН РАСПАЛАСЬ</b>\n\n"
                "Организация Объединённых Наций прекратила существование: голосования остановлены, "
                "Совет Безопасности не действует.\n\n"
                "<blockquote>«крах мира неизбежен»</blockquote>")
    if not active():
        return ("⏸ <b>ООН отключена</b>\n\nАпеллировать некуда. Включить: <code>/bloc un on</code> (админ).")
    votes = _votes()
    active_votes = sorted([v for v in votes if _open(v)], key=lambda v: int(v.get("id", 0)))
    vote = active_votes[-1] if active_votes else (votes[-1] if votes else None)
    if not vote:
        return ("🇺🇳 <b>ООН</b>\n\nПока голосований нет. Бот откроет голосование, когда кому-то "
                "будет угрожать война или ультиматум.\n\n"
                "📝 Свою резолюцию можно предложить кнопкой «Предложить резолюцию» в /un "
                "или командой <code>/un resolution текст</code>.")
    t = tally(vote)
    lines = ["🇺🇳 <b>ООН · ГЕНЕРАЛЬНАЯ АССАМБЛЕЯ</b>",
             f"<i>В скобках — вес голоса страны</i>", "━━━━━━━━━━━━━━━━",
             f"<b>#{vote['id']} · {esc(vote.get('title', ''))}</b>"]
    if vote.get("reason"):
        lines.append(f"↳ {esc(str(vote['reason'])[:300])}")
    if vote.get("kind") == "resolution" and vote.get("author"):
        lines.append(f"✍️ Автор: <b>{esc(_name(vote.get('author')))}</b>")
    else:
        lines.append(f"Цель: <b>{esc(_name(vote.get('target')))}</b>"
                     + (f" · против: <b>{esc(_name(vote.get('against')))}</b>" if vote.get("against") else ""))
    lines.append(f"За: <b>{t['sums']['yes']}</b> · Против: <b>{t['sums']['no']}</b> · "
                 f"Воздержались: <b>{t['sums']['abstain']}</b>")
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
    left = sorted(left_members())
    if left:
        lines += ["", "🚪 <b>Вышли из ООН:</b> " + ", ".join(esc(_name(i)) for i in left[:20])]
    return "\n".join(lines)


def panel_keyboard(vote=None):
    """Кнопки панели ООН: голосование (если открыто) + предложить резолюцию."""
    if not available():
        return M([[B("🔄 Обновить", callback_data="ui:un"), B("🏠 Меню", callback_data="ui:home")]])
    rows = []
    if vote and _open(vote):
        vid = int(vote.get("id", 0))
        rows.append([B("✅ За", callback_data=f"un:v:{vid}:yes"),
                     B("❌ Против", callback_data=f"un:v:{vid}:no"),
                     B("⚪ Воздержаться", callback_data=f"un:v:{vid}:abstain")])
    if active():
        rows.append([B("📝 Предложить резолюцию", callback_data="ui:unp")])
    rows.append([B("🔄 Обновить", callback_data="ui:un"), B("🏠 Меню", callback_data="ui:home")])
    return M(rows)


def news_text(vote: dict, closed: bool = False) -> str:
    t = tally(vote)
    if closed:
        head = "ГОЛОСОВАНИЕ ЗАВЕРШЕНО"
    elif vote.get("kind") == "resolution":
        head = "РЕЗОЛЮЦИЯ НА ГОЛОСОВАНИИ"
    else:
        head = "ООН ОТКРЫВАЕТ ГОЛОСОВАНИЕ"
    lines = [f"🇺🇳 <b>ООН · {head}</b>", "━━━━━━━━━━━━━━━━",
             f"<b>#{vote['id']} · {esc(vote.get('title', ''))}</b>"]
    if vote.get("reason"):
        lines.append(f"<blockquote>{esc(str(vote['reason'])[:500])}</blockquote>")
    if vote.get("kind") == "resolution" and vote.get("author"):
        lines.append(f"✍️ Автор: <b>{esc(_name(vote.get('author')))}</b>")
    else:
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
    target = vote.get("target") or vote.get("author") or ""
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
    if not available():
        return None
    open_votes = [v for v in _votes() if _open(v)]
    return max(open_votes, key=lambda v: int(v.get("id", 0))) if open_votes else None


async def callback(update, context):
    """Кнопки под новостью ООН: un:v:<id>:yes|no|abstain."""
    q = update.callback_query
    if not available():
        await q.answer(unavailable_reason() or "ООН ещё не создана", show_alert=True)
        return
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
    if not available():
        return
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


# ---------------------------------------------------------------- выход из ООН / крах ООН

_UN = r"(?:оон|организаци[яиюей]*\s+объедин[её]нных\s+наций)"
_NEG_UN_RE = re.compile(r"\bне\s+(?:выш\w*|выход\w*|покин\w*|распал\w*|распущ\w*|прекращ\w*|ликвидир\w*)", re.I)
_UN_LEAVE_RE = re.compile(
    r"(?:выш\w*|выходит|выходят|выйти|выход\w*|покин\w*|покида\w*|прекращ\w*|разорв\w*|разрыва\w*|отказ\w*)"
    r"[^.!?\n]{0,50}?(?:из\s+)?(?:состав\w*\s+)?" + _UN, re.I,
)
_UN_REJOIN_RE = re.compile(
    r"(?:вернул\w*|возвращ\w*|вступ\w*|восстанов\w*)[^.!?\n]{0,45}?(?:в\s+|во\s+)?" + _UN, re.I,
)
_UN_COLLAPSE_RE = re.compile(
    r"(?:" + _UN + r"[^.!?\n]{0,50}?(?:распал\w*|распущ\w*|прекрат\w*\s+существование|ликвидир\w*|"
    r"больше не существ\w*|развалил\w*|пал[аи]?|прекратил\w*\s+работ\w*)"
    r"|(?:распад|роспуск|ликвидаци\w*|крах|упразднен\w*|упразднён\w*)[^.!?\n]{0,25}?" + _UN + r")", re.I,
)


def _iso_from(tags, text: str) -> str:
    from worldbank import find_countries
    for tag in tags or []:
        found = find_countries(str(tag))
        if found:
            return found[0]
    found = find_countries(text or "")
    return found[0] if found else ""


def _persist_un_event(iso: str, sev: int, plain: str, year, fact_tag: str):
    db.add_world_event("un", iso or "", int(sev), plain, year, None)
    if fact_tag:
        db.add_fact(fact_tag, plain, 0, "rp_un", year)


async def _announce(bot, html: str, iso: str, sev: int, fact_tag: str, plain: str):
    try:
        from rptime import get_rp_datetime
        year = get_rp_datetime().get("year")
        await db.arun(_persist_un_event, iso, sev, plain, year, fact_tag)
    except Exception:
        log.exception("Не удалось сохранить новость ООН")
    try:
        from events import publish
        await publish(bot, html)
    except Exception:
        log.exception("Не удалось опубликовать новость ООН")


def _leave_news(iso: str, dramatic: bool):
    name = _name(iso)
    quote_html = "\n<blockquote>«крах мира неизбежен»</blockquote>" if dramatic else ""
    plain = f"ООН: {name} официально объявила о выходе из ООН."
    if dramatic:
        plain += " «крах мира неизбежен»."
    html = (
        "🇺🇳 <b>ООН · СТРАНА ВЫШЛА ИЗ СОСТАВА</b>\n"
        "━━━━━━━━━━━━━━━━\n"
        f"🏴 <b>{esc(name)}</b> официально объявила о выходе из ООН. "
        "Её представители больше не участвуют в голосованиях и работе Совета Безопасности."
        + quote_html
    )
    return html, plain


def _collapse_news():
    plain = "ООН распалась. «крах мира неизбежен»."
    html = (
        "🇺🇳 <b>ООН РАСПАЛАСЬ</b>\n"
        "━━━━━━━━━━━━━━━━\n"
        "Организация Объединённых Наций официально прекратила существование. "
        "Голосования остановлены, Совет Безопасности больше не действует.\n\n"
        "<blockquote>«крах мира неизбежен»</blockquote>"
    )
    return html, plain


async def auto_observe(bot, tags, text: str, user=None) -> str:
    """Реакция ООН на факт: страна вышла/вернулась в ООН или ООН распалась."""
    if not available():
        return ""
    text = (text or "").strip()
    if not text or _NEG_UN_RE.search(text):
        return ""
    if _UN_COLLAPSE_RE.search(text):
        if await db.arun(_collapse_un):
            html, plain = _collapse_news()
            await _announce(bot, html, "", 5, "world_оон", plain)
            return "collapse"
        return ""
    if _UN_LEAVE_RE.search(text):
        iso = _iso_from(tags, text)
        if not iso:
            return ""
        if not await db.arun(leave_member, iso):
            return ""
        left = left_members()
        if not (P5 - left):                       # все постоянные члены вышли — ООН распалась
            await db.arun(_collapse_un)
            html, plain = _collapse_news()
            await _announce(bot, html, iso, 5, f"world_{_name(iso).lower()}", plain)
            return "collapse"
        dramatic = iso in P5
        html, plain = _leave_news(iso, dramatic)
        await _announce(bot, html, iso, 4 if dramatic else 3, f"world_{_name(iso).lower()}", plain)
        return "leave"
    if _UN_REJOIN_RE.search(text):
        iso = _iso_from(tags, text)
        if not iso or not await db.arun(rejoin_member, iso):
            return ""
        name = _name(iso)
        html = (
            "🇺🇳 <b>ООН · СТРАНА ВЕРНУЛАСЬ</b>\n"
            "━━━━━━━━━━━━━━━━\n"
            f"🏴 <b>{esc(name)}</b> снова вступила в ООН. "
            "Её представители возвращаются в голосования и Совет Безопасности."
        )
        plain = f"ООН: {name} вернулась в состав ООН."
        await _announce(bot, html, iso, 2, f"world_{name.lower()}", plain)
        return "rejoin"
    return ""




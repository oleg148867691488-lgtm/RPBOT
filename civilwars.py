"""
CIVILWARS.PY — гражданские войны.

Правительство страны воюет с повстанцами внутри той же страны. Война хранится
в обычных таблицах war_state/war_moves: сторона A — код страны (правительство),
сторона B — синтетический код REB_<ISO> (повстанцы). Благодаря этому работают
ходы, вердикт ГМ, карточка войны и откаты.

Соседние страны (общая сухопутная граница) могут поддержать правительство или
повстанцев армией либо деньгами. Поддержка учитывается в вердикте: иностранные
части добавляются к силам стороны, деньги превращаются в пополнения и снабжение.
Свободные ИИ-соседи тоже иногда решают поддержать одну из сторон.
"""
import json
import logging
import random
import re
import time

from telegram import InlineKeyboardButton as B
from telegram import InlineKeyboardMarkup as M

import database as db
import geo
import world
from auth import is_staff
from rptime import get_rp_datetime
from textutils import esc, shorten
from tg import edit_html, safe_reply
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)
STATE_KEY = "civil_wars"
REBEL_PREFIX = "REB_"
SIDES = ("gov", "reb")
SIDE_TITLES = {"gov": "Правительство", "reb": "Повстанцы"}
AI_CHANCE = 0.04
AI_GAP = 3 * 3600
MAX_SUPPORT_RECORDS = 16


# =====================================================================
# СОСТОЯНИЕ
# =====================================================================

def is_rebel(iso) -> bool:
    return str(iso or "").upper().startswith(REBEL_PREFIX)


def gov_of(code) -> str:
    code = str(code or "").upper()
    return code[len(REBEL_PREFIX):] if code.startswith(REBEL_PREFIX) else ""


def rebel_code(gov: str) -> str:
    return REBEL_PREFIX + str(gov or "").upper()


def is_civil_pair(a, b) -> bool:
    return is_rebel(a) or is_rebel(b)


def load() -> dict:
    raw = world._load(STATE_KEY, {})
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for key, val in raw.items():
        if not isinstance(val, dict):
            continue
        code = str(val.get("rebel") or key or "").upper()
        gov = str(val.get("gov") or val.get("country") or gov_of(code) or "").upper()
        if not (is_rebel(code) and gov):
            continue
        meta = dict(val)
        meta["rebel"], meta["gov"], meta["country"] = code, gov, gov
        sup = val.get("support") if isinstance(val.get("support"), dict) else {}
        meta["support"] = {
            side: [dict(r) for r in (sup.get(side) if isinstance(sup.get(side), list) else []) if isinstance(r, dict)]
            for side in SIDES
        }
        out[code] = meta
    return out


def save(state: dict):
    db.set_setting(STATE_KEY, json.dumps(state, ensure_ascii=False))


def label_for(name: str) -> str:
    name = shorten(re.sub(r"\s+", " ", str(name or "")).strip(), 60) or "Повстанцы"
    if re.match(r"(?i)^(повстанц|мятежн|мятеж|ребел|оппозиц|сепарат)", name):
        return name
    return f"Повстанцы «{name}»"


def side_name(code: str) -> str:
    code = str(code or "").upper()
    if not is_rebel(code):
        return ISO_RU.get(code, code)
    meta = load().get(code)
    if meta:
        label = label_for(meta.get("name"))
        ISO_RU[code] = label
        return label
    return ISO_RU.get(code) or label_for("")


def _apply_labels(state: dict):
    for code, meta in state.items():
        ISO_RU[code] = label_for(meta.get("name"))


def ensure_labels():
    _apply_labels(load())


def sync_labels():
    state = load()
    for code in list(ISO_RU):
        if is_rebel(code) and code not in state:
            ISO_RU.pop(code, None)
    _apply_labels(state)


def clear_labels():
    for code in list(ISO_RU):
        if is_rebel(code):
            ISO_RU.pop(code, None)


def active_list() -> list:
    state = load()
    pairs = {frozenset(p) for p in world.wars() if len(p) == 2}
    out, changed = [], False
    for code, meta in list(state.items()):
        if frozenset((meta["gov"], code)) in pairs:
            out.append(meta)
        else:
            state.pop(code, None)
            changed = True
    if changed:
        save(state)
    _apply_labels(state)
    return out


def active_for(gov: str):
    gov = str(gov or "").upper()
    return next((m for m in active_list() if m["gov"] == gov), None)


def meta_for_pair(a, b):
    a, b = str(a or "").upper(), str(b or "").upper()
    if is_rebel(b):
        gov, code = a, b
    elif is_rebel(a):
        gov, code = b, a
    else:
        return None
    meta = load().get(code)
    if meta and meta.get("gov") == gov:
        return meta
    return None


def forget_pair(a, b):
    """Убрать метаданные завершённой гражданской войны (вызывать из world.end_war)."""
    meta = meta_for_pair(a, b)
    if not meta:
        return False
    state = load()
    state.pop(meta["rebel"], None)
    save(state)
    return True


def _set_ai_ts(gov: str, ts: float):
    state = load()
    meta = state.get(rebel_code(gov))
    if not meta:
        return
    meta["last_ai_ts"] = float(ts)
    save(state)


# =====================================================================
# РАЗБОР КОМАНД И ЧИСЕЛ
# =====================================================================

_AMT_RE = re.compile(
    r"(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*"
    r"(?:(трлн\w*|триллион\w*|trillion\w*|млрд\w*|миллиард\w*|billion\w*|bn\b|"
    r"млн\w*|миллион\w*|million\w*|mln\b|тыс\w*|thousand\w*|"
    r"k\b|m\b|b\b|t\b|к(?![а-яёa-z])|м(?![а-яёa-z])))?",
    re.I,
)


def _mult(unit: str) -> float:
    u = str(unit or "").lower().replace("ё", "е")
    if not u:
        return 1.0
    if u.startswith(("трлн", "триллион", "trillion")) or u == "t":
        return 1e12
    if u.startswith(("млрд", "миллиард", "billion")) or u in ("bn", "b"):
        return 1e9
    if u.startswith(("млн", "миллион", "million", "mln")) or u in ("m", "м"):
        return 1e6
    if u.startswith(("тыс", "thousand")) or u in ("k", "к"):
        return 1e3
    return 1.0


def parse_amount(text: str) -> float:
    """Число из текста: «20к» → 20000, «10 млн» → 1e7, «$1.5m» → 1.5e6."""
    t = str(text or "").replace("$", " ").replace("€", " ").replace("₽", " ")
    vals = []
    for m in _AMT_RE.finditer(t):
        raw = m.group(1).strip().replace("\u00a0", " ").replace(" ", "")
        unit = m.group(2) or ""
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
            raw = raw.replace(",", "").replace(".", "")
        else:
            raw = raw.replace(",", ".")
        try:
            val = float(raw) * _mult(unit)
        except ValueError:
            continue
        if val > 0:
            vals.append(val)
    return max(vals) if vals else 0.0


def _extract_army(text: str) -> int:
    m = re.search(
        r"(?:арми\w*|сил\w*|войск\w*|отряд\w*|численност\w*)\s*[:=\-—]?\s*"
        r"(\d[\d\s\u00a0]*(?:[.,]\d+)?\s*(?:тыс\w*|к(?![а-яёa-z])|k\b|млн\w*|m\b)?)",
        str(text or ""), re.I,
    )
    if not m:
        return 0
    try:
        return int(parse_amount(m.group(1)))
    except (TypeError, ValueError):
        return 0


def _clean_army_tail(text: str) -> str:
    return re.sub(
        r"[,;|]?\s*(?:арми\w*|сил\w*|войск\w*|отряд\w*)\s*[:=\-—]?\s*"
        r"\d[\d\s\u00a0]*(?:[.,]\d+)?\s*(?:тыс\w*|к(?![а-яёa-z])|k\b|млн\w*|m\b)?",
        "", str(text or ""), flags=re.I,
    ).strip(" .,-—;|")


def parse_start(text: str):
    """(iso, имя повстанцев, причина, стартовая армия) из «Страна | Имя | Причина | армия 30к»."""
    t = str(text or "").strip()
    if not t:
        return None, "", "", 0
    parts = [p.strip() for p in t.split("|")]
    name, cause = "", ""
    if len(parts) >= 2:
        country_part = parts[0]
        name = parts[1] if len(parts) > 1 else ""
        cause = parts[2] if len(parts) > 2 else ""
        extra = " ".join(parts[3:]) if len(parts) > 3 else ""
        if extra:
            cause = (cause + " " + extra).strip()
    else:
        words = t.split()
        idx = 0
        for n in range(1, min(len(words), 5) + 1):
            if find_countries(" ".join(words[:n])):
                idx = n
                break
        country_part = " ".join(words[:idx]) if idx else t
        name = " ".join(words[idx:]) if idx else ""
        if idx < len(words) and _extract_army(t):
            if not _clean_army_tail(name):
                name = ""
    iso = None
    found = find_countries(country_part) or find_countries(t)
    if found:
        iso = found[0]
    else:
        raw = country_part.strip().upper()
        if raw in ISO_RU and not is_rebel(raw):
            iso = raw
    army = _extract_army(t)
    name = shorten(_clean_army_tail(re.sub(r"\s+", " ", name)), 60) or "Повстанцы"
    cause = shorten(_clean_army_tail(re.sub(r"\s+", " ", cause)), 220)
    return iso, name, cause, army


def _known_army(iso: str) -> int:
    vals = []
    try:
        import ranking
        vals.append(ranking.war_forces().get(iso, 0))
        vals.append(ranking.profile_values().get(iso, {}).get("army", 0))
    except Exception:
        pass
    try:
        import economy
        d = economy.cached_country(iso) or {}
        vals.append(d.get("army") or 0)
    except Exception:
        pass
    return int(max([v or 0 for v in vals] or [0]))


def _army_limit(iso: str) -> int:
    avail = _known_army(iso)
    if avail > 0:
        return max(1000, min(150_000, int(avail * 0.35)))
    return 150_000


# =====================================================================
# ПОДДЕРЖКА: ХРАНЕНИЕ И ЭФФЕКТЫ
# =====================================================================

def _next_sid(state: dict) -> int:
    best = 0
    for meta in state.values():
        for side in SIDES:
            for rec in (meta.get("support") or {}).get(side) or []:
                try:
                    best = max(best, int(rec.get("id") or 0))
                except (TypeError, ValueError):
                    pass
    return best + 1


def _add_support_record(gov: str, side: str, rec: dict):
    state = load()
    code = rebel_code(gov)
    meta = state.get(code)
    if not meta:
        return None
    sup = meta.get("support") if isinstance(meta.get("support"), dict) else {}
    meta["support"] = {s: list(sup.get(s) or []) for s in SIDES}
    rec = dict(rec)
    rec["id"] = _next_sid(state)
    meta["support"].setdefault(side, []).append(rec)
    meta["last_support_ts"] = time.time()
    save(state)
    return rec


def support_effects(meta: dict) -> dict:
    """Неучтённая поддержка: армия/деньги по сторонам + id записей и новые записи."""
    out = {"army": {"gov": 0, "reb": 0}, "money": {"gov": 0.0, "reb": 0.0}, "ids": [], "new": []}
    if not isinstance(meta, dict):
        return out
    for side in SIDES:
        for rec in (meta.get("support") or {}).get(side) or []:
            if not isinstance(rec, dict) or rec.get("applied_turn"):
                continue
            try:
                amount = float(rec.get("amount") or 0)
            except (TypeError, ValueError):
                continue
            kind = str(rec.get("kind") or "")
            if kind == "army":
                out["army"][side] += int(amount)
            elif kind == "money":
                out["money"][side] += amount
            else:
                continue
            out["ids"].append(str(rec.get("id")))
            out["new"].append((side, rec))
    return out


def mark_support_applied(ids, turn: int):
    """Отметить поддержку учтённой в вердикте (вызывать в потоке БД)."""
    wanted = {str(x) for x in (ids or [])}
    if not wanted:
        return 0
    state = load()
    changed = 0
    for meta in state.values():
        for side in SIDES:
            for rec in (meta.get("support") or {}).get(side) or []:
                if isinstance(rec, dict) and str(rec.get("id")) in wanted:
                    rec["applied_turn"] = int(turn or 1)
                    changed += 1
    if changed:
        save(state)
    return changed


def unapply_support_ids(ids):
    """Откат вердикта: поддержка снова считается неучтённой."""
    wanted = {str(x) for x in (ids or [])}
    if not wanted:
        return 0
    state = load()
    changed = 0
    for meta in state.values():
        for side in SIDES:
            for rec in (meta.get("support") or {}).get(side) or []:
                if isinstance(rec, dict) and str(rec.get("id")) in wanted and rec.get("applied_turn"):
                    rec["applied_turn"] = 0
                    changed += 1
    if changed:
        save(state)
    return changed


def _usd(value: float) -> str:
    try:
        return f"${float(value):,.0f}".replace(",", " ")
    except (TypeError, ValueError):
        return "$0"


def _fmt_support_rec(rec: dict) -> str:
    iso = str(rec.get("iso") or "").upper()
    name = ISO_RU.get(iso, iso) if iso else "—"
    try:
        amount = float(rec.get("amount") or 0)
    except (TypeError, ValueError):
        amount = 0.0
    if str(rec.get("kind") or "") == "army":
        what = f"{int(amount):,} солдат".replace(",", " ")
    else:
        what = _usd(amount)
    mark = " (ИИ)" if rec.get("ai") else ""
    return f"{name}{mark} — {what}"


def support_lines(meta: dict, only_new: bool = False) -> list:
    lines = []
    if not isinstance(meta, dict):
        return lines
    for side in SIDES:
        recs = []
        for rec in (meta.get("support") or {}).get(side) or []:
            if not isinstance(rec, dict):
                continue
            if only_new and rec.get("applied_turn"):
                continue
            recs.append(rec)
        if recs:
            shown = "; ".join(_fmt_support_rec(r) for r in recs[:6])
            if len(recs) > 6:
                shown += f" и ещё {len(recs) - 6}"
            lines.append(f"• {SIDE_TITLES[side]}: {shorten(shown, 400)}")
    return lines


def support_prompt(meta: dict) -> str:
    all_lines = support_lines(meta)
    if not all_lines:
        return "нет"
    txt = "; ".join(x.lstrip("• ").strip() for x in all_lines)
    new_lines = support_lines(meta, only_new=True)
    if new_lines:
        txt += " | Новая поддержка с прошлого вердикта: " + "; ".join(x.lstrip("• ").strip() for x in new_lines)
    return shorten(txt, 750)


def support_new_prompt(meta: dict) -> str:
    new_lines = support_lines(meta, only_new=True)
    if not new_lines:
        return "нет"
    return shorten("; ".join(x.lstrip("• ").strip() for x in new_lines), 450)


# =====================================================================
# НАЧАЛО И ЗАВЕРШЕНИЕ
# =====================================================================

def _start_persist(gov: str, code: str, meta: dict, gov_army: int, reb_army: int, year, t):
    world.add_war(gov, code)
    allies = world.war_allies()
    allies[f"{gov}|{code}"] = {"a": [], "b": []}
    db.set_setting("war_allies", json.dumps(allies))
    wid = db.war_get_or_create(gov, code)
    state = load()
    state[code] = meta
    save(state)
    _apply_labels(state)
    fnum = {}
    if gov_army:
        fnum["A"] = int(gov_army)
    if reb_army:
        fnum["B"] = int(reb_army)
    if fnum:
        db.war_set_fnum(wid, json.dumps(fnum))
    forces = ""
    if gov_army or reb_army:
        forces = (f"{ISO_RU.get(gov, gov)}: {gov_army:,}\n{label_for(meta.get('name'))}: {reb_army:,}").replace(",", " ")
        db.war_update(wid, "", forces, "", 0, 0, "")
    name = ISO_RU.get(gov, gov)
    head = f"Гражданская война в {name}"
    body = (f"Правительство {name} против {label_for(meta.get('name'))}. "
            f"Причина: {meta.get('cause') or 'не указана'}.")
    db.add_world_event("cwar", gov, 4, f"{head}\n{body}", year, None)
    db.add_fact(f"world_{name.lower()}", f"{head}. {body}", 0, "rp_cwar", year)
    world.save_tension(t)
    return wid


async def start_from_text(update, context, text: str):
    """Начать гражданскую войну (только админ/владелец). Возвращает id войны или None."""
    msg = update.effective_message
    user = update.effective_user
    if not is_staff(user.id):
        await safe_reply(msg, "❌ Начать гражданскую войну может только админ/владелец. Меню: <code>/cwar</code>")
        return None
    iso, name, cause, army = parse_start(text)
    if not iso:
        await safe_reply(msg, "❓ Не понял страну. Пример: <code>/cwar Россия | Свободная Россия | против мобилизации</code>")
        return None
    iso = iso.upper()
    try:
        import aiwars
        if iso in aiwars.annexed():
            await safe_reply(msg, f"❌ {esc(ISO_RU.get(iso, iso))} аннексирована — отдельной гражданской войны там быть не может.")
            return None
    except Exception:
        pass
    existing = active_for(iso)
    if existing:
        await safe_reply(msg, f"❌ В {esc(ISO_RU.get(iso, iso))} уже идёт гражданская война с {esc(side_name(existing['rebel']))}.")
        return None
    rp = get_rp_datetime()
    gov_army = _known_army(iso)
    if not army:
        army = max(3000, min(150_000, int(gov_army * 0.15))) if gov_army else 20_000
    army = max(1000, min(300_000, int(army)))
    code = rebel_code(iso)
    meta = {
        "gov": iso, "country": iso, "rebel": code, "name": name, "cause": cause,
        "created": time.time(), "year": rp.get("year") or 0, "start_army": int(army),
        "support": {"gov": [], "reb": []}, "last_ai_ts": 0,
    }
    async with world.state_lock:
        t = world.tension()
        world.bump(t, iso, 20)
        wid = await db.arun(_start_persist, iso, code, meta, gov_army, army, rp.get("year"), t)
    label = label_for(name)
    name_ru = ISO_RU.get(iso, iso)
    text_out = (f"В {name_ru} началась гражданская война: правительство против {label}."
                + (f" Причина: {cause}." if cause else "")
                + " Часть армии и регионов перешла на сторону мятежников.")
    try:
        from events import publish
        await publish(context.bot, f"🎭 <b>РП-СОБЫТИЕ · ⚔️ Гражданская война</b>\n\n{esc(text_out)}", notify_kind="war")
    except Exception:
        log.exception("Не удалось опубликовать начало гражданской войны")
    lines = (f"✅ <b>Гражданская война началась</b>\n\n"
             f"🏴 <b>{esc(name_ru)}</b> · правительство ↔ <b>{esc(label)}</b>\n"
             + (f"📜 Причина: {esc(cause)}\n" if cause else "")
             + f"🪖 Силы повстанцев на старте: ≈ {army:,}".replace(",", " ") + "\n\n"
             "Ходы принимает <code>/war</code> (кнопка «Написать ход»). Соседние страны могут поддержать сторону: "
             "<code>/csupport Страна правительство|повстанцы армия|деньги сумма</code>.")
    markup = M([[B("⚔️ Открыть войну", callback_data=f"war:s:{wid}"),
                 B("🤝 Поддержать сторону", callback_data=f"cw:sup:{wid}")]])
    await safe_reply(msg, lines, reply_markup=markup)
    return wid


def _end_persist(gov: str, code: str, year, text: str):
    world.end_war(gov, code)
    db.add_world_event("cwar_end", gov, 3, text, year, None)
    db.add_fact(f"world_{ISO_RU.get(gov, gov).lower()}", text, 0, "rp_cwar", year)
    t = world.tension()
    world.bump(t, gov, -5)
    world.save_tension(t)


async def end_civil_war(bot, meta: dict, by_uid: int = 0) -> str:
    if not isinstance(meta, dict):
        return "❌ Гражданская война не найдена."
    gov, code = meta["gov"], meta["rebel"]
    name = ISO_RU.get(gov, gov)
    label = side_name(code)
    rp = get_rp_datetime()
    text = f"Гражданская война в {name} завершена: правительство {name} и {label} прекратили вооружённую борьбу."
    async with world.state_lock:
        await db.arun(_end_persist, gov, code, rp.get("year"), text)
    try:
        from events import publish
        await publish(bot, f"🕊 <b>ГРАЖДАНСКАЯ ВОЙНА · {esc(name)}</b>\n{esc(text)}", notify_kind="war")
    except Exception:
        log.exception("Не удалось опубликовать завершение гражданской войны")
    return f"🕊 {esc(text)}"


# =====================================================================
# ПОДДЕРЖКА: ПРИМЕНЕНИЕ
# =====================================================================

def _support_persist(gov: str, supporter: str, text: str, year):
    db.add_world_event("cwar_support", gov, 3, text, year, None)
    db.add_fact(f"world_{ISO_RU.get(gov, gov).lower()}", text, 0, "rp_cwar", year)
    db.add_fact(f"world_{ISO_RU.get(supporter, supporter).lower()}", text, 0, "rp_cwar", year)


async def apply_support(bot, supporter_iso: str, gov_iso: str, side: str, kind: str, amount: float,
                        ai: bool = False, by_uid: int = 0):
    """Оказать поддержку в гражданской войне. Возвращает (ok, текст ответа)."""
    supporter = str(supporter_iso or "").upper()
    gov = str(gov_iso or "").upper()
    side = "gov" if str(side or "").lower() in ("gov", "government", "правительство", "власть") else "reb"
    kind = "army" if str(kind or "").lower() in ("army", "армия", "войска", "солдаты") else "money"
    if not supporter:
        return False, "❌ Сначала выбери страну: <code>/mycountry Россия</code> — поддержку оказывает страна игрока."
    if supporter == gov:
        return False, "❌ Своя страна не может поддерживать сторону в собственной гражданской войне."
    meta = active_for(gov)
    if not meta:
        return False, f"❌ В {esc(ISO_RU.get(gov, gov))} нет активной гражданской войны."
    rel = geo.relation(supporter, gov)
    if rel != "border":
        return False, (f"❌ Поддержать могут только соседние страны с общей сухопутной границей. "
                       f"<b>{esc(ISO_RU.get(supporter, supporter))}</b> не граничит с "
                       f"<b>{esc(ISO_RU.get(gov, gov))}</b> ({esc(geo.how(supporter, gov))}).")
    opposite = "reb" if side == "gov" else "gov"
    for rec in (meta.get("support") or {}).get(opposite) or []:
        if str((rec or {}).get("iso") or "").upper() == supporter:
            return False, (f"❌ <b>{esc(ISO_RU.get(supporter, supporter))}</b> уже поддерживает противоположную "
                           "сторону в этой войне — перейти на другую сторону нельзя.")
    try:
        amount_f = float(amount or 0)
    except (TypeError, ValueError):
        amount_f = 0.0
    extra_note = ""
    if kind == "army":
        amount_i = int(amount_f)
        if amount_i < 100:
            return False, "❌ Слишком мало войск: укажи хотя бы 100 солдат (например, <code>армия 20к</code>)."
        limit = _army_limit(supporter)
        if amount_i > limit:
            return False, (f"❌ Слишком много: <b>{esc(ISO_RU.get(supporter, supporter))}</b> может отправить "
                           f"не более ≈ {limit:,} чел. (это ограничение по армии страны).".replace(",", " "))
        amount_val = amount_i
    else:
        amount_i = int(round(amount_f))
        if amount_i < 100_000:
            return False, "❌ Слишком маленькая сумма: минимум $100 000 (например, <code>деньги 10млн</code>)."
        try:
            import statebudget
        except Exception:
            return False, "❌ Не удалось проверить бюджет страны."
        try:
            ok, _iso, new_tr, err = await statebudget.pay_iso(supporter, amount_i)
        except Exception:
            log.exception("Не удалось списать бюджет на поддержку в гражданской войне")
            return False, "❌ Не удалось списать средства из бюджета страны — попробуй позже."
        if not ok:
            return False, "❌ " + (err or "В бюджете страны недостаточно средств.")
        amount_val = amount_i
        try:
            cur = float((new_tr or {}).get("cur") or 0)
        except (TypeError, ValueError):
            cur = 0.0
        extra_note = f"\n💰 Остаток бюджета {esc(ISO_RU.get(supporter, supporter))}: {esc(_usd(cur))}"
    rec = {"iso": supporter, "kind": kind, "amount": amount_val, "ts": time.time(),
           "applied_turn": 0, "ai": bool(ai)}
    saved = await db.arun(_add_support_record, gov, side, rec)
    if not saved:
        if kind == "money":
            try:
                await db.arun(world.add_treasury, supporter, float(amount_val))
            except Exception:
                log.exception("Не удалось вернуть деньги после отмены поддержки")
        return False, "❌ Гражданская война уже завершилась — поддержка не принята."
    if kind == "army":
        what = f"направила {int(amount_val):,} солдат".replace(",", " ")
    else:
        what = f"выделила {_usd(float(amount_val))}"
    side_txt = "правительству" if side == "gov" else "повстанцам"
    plain = (f"{ISO_RU.get(supporter, supporter)} {what} в поддержку {side_txt} в гражданской войне в "
             f"{ISO_RU.get(gov, gov)}.")
    year = get_rp_datetime().get("year")
    try:
        async with world.state_lock:
            t = world.tension()
            world.bump(t, supporter, 4)
            world.bump(t, gov, 2)
            world.save_tension(t)
        await db.arun(_support_persist, gov, supporter, plain, year)
    except Exception:
        log.exception("Не удалось сохранить новость о поддержке")
    try:
        from events import publish
        await publish(bot, f"🤝 <b>Иностранная поддержка · {esc(ISO_RU.get(gov, gov))}</b>\n{esc(plain)}",
                      notify_kind="war")
    except Exception:
        log.exception("Не удалось опубликовать новость о поддержке")
    confirm = (f"✅ <b>{esc(ISO_RU.get(supporter, supporter))}</b> {esc(what)} в поддержку {side_txt} "
               f"в гражданской войне в <b>{esc(ISO_RU.get(gov, gov))}</b>." + extra_note)
    return True, confirm


async def support_from_text(update, context, text: str):
    """Разобрать /csupport Страна правительство|повстанцы армия|деньги сумма."""
    msg, user = update.effective_message, update.effective_user
    supporter = world.mycountry(user.id)
    if not supporter:
        await safe_reply(msg, "❌ Сначала выбери свою страну: <code>/mycountry Россия</code> — "
                              "поддержку оказывает страна игрока.")
        return
    isos = find_countries(text)
    active = {m["gov"]: m for m in active_list()}
    target = next((i for i in isos if i in active and i != str(supporter).upper()), None)
    if not target:
        own = next((i for i in isos if i in active and i == str(supporter).upper()), None)
        if own:
            await safe_reply(msg, "❌ Своя страна не может поддерживать сторону в собственной гражданской войне.")
        elif isos:
            await safe_reply(msg, f"❌ В {esc(ISO_RU.get(isos[0], isos[0]))} нет активной гражданской войны.")
        else:
            await safe_reply(msg, "❓ Не понял страну. Пример: <code>/csupport Россия повстанцы армия 20к</code> "
                                  "или <code>/csupport Россия правительство деньги 10млн</code>.")
        return
    low = text.lower().replace("ё", "е")
    if re.search(r"повстан|мятеж|оппозиц|сепарат|бунт|\brebel", low):
        side = "reb"
    elif re.search(r"правительств|власт|режим|официал|\bgov", low):
        side = "gov"
    else:
        await safe_reply(msg, "❓ Укажи сторону: <b>правительство</b> или <b>повстанцы</b>.")
        return
    if re.search(r"деньг|денег|финанс|средств|\bmoney|бюджет|доллар|оружи|вооруж", low):
        kind = "money"
    elif re.search(r"арми|войск|солдат|отряд|\barmy|люд|штык", low):
        kind = "army"
    else:
        await safe_reply(msg, "❓ Укажи вид поддержки: <b>армия</b> или <b>деньги</b>.")
        return
    amount = parse_amount(text)
    if amount <= 0:
        await safe_reply(msg, "❓ Укажи количество: например, <code>армия 20к</code> или <code>деньги 10млн</code>.")
        return
    ok, res = await apply_support(context.bot, supporter, target, side, kind, amount)
    await safe_reply(msg, res)


async def support_from_pending(update, context, data: dict, text: str):
    """Ввод количества после кнопки «Поддержать»."""
    msg, user = update.effective_message, update.effective_user
    wid = int(data.get("wid") or 0)
    side = str(data.get("side") or "")
    kind = str(data.get("kind") or "")
    w = await db.arun(db.war_get, wid)
    meta = meta_for_pair(w["a"], w["b"]) if w else None
    if not meta:
        await safe_reply(msg, "❌ Эта гражданская война уже завершена.")
        return
    amount = parse_amount(text)
    if amount <= 0:
        await safe_reply(msg, "❓ Напиши количество числом: например, <code>20к</code> или <code>10млн</code>.")
        return
    supporter = world.mycountry(user.id)
    if not supporter:
        await safe_reply(msg, "❌ Сначала выбери свою страну: <code>/mycountry Россия</code>.")
        return
    ok, res = await apply_support(context.bot, supporter, meta["gov"], side, kind, amount)
    await safe_reply(msg, res)


def ai_side_choice(nb: str, gov: str) -> str:
    """Кого поддержать ИИ-соседу: gov или reb."""
    score = 0.0
    try:
        import aiwars
        if gov in aiwars.allies_of(nb):
            score += 3.0
    except Exception:
        pass
    try:
        import aid
        rv = aid.rivalry(nb, gov)
        if rv == "hard":
            score -= 3.0
        elif rv == "soft":
            score -= 1.5
        cn, cg = aid.camp(nb), aid.camp(gov)
        if cn and cg:
            score += 1.0 if cn == cg else -0.5
    except Exception:
        pass
    try:
        import society
        ideo_n = society.profile_fields(nb).get("ideology") or society.historical_defaults(nb).get("ideology") or ""
        ideo_g = society.profile_fields(gov).get("ideology") or society.historical_defaults(gov).get("ideology") or ""
        if ideo_n and ideo_g:
            fn, fg = society._ideo_family(ideo_n), society._ideo_family(ideo_g)
            if fn == fg:
                score += 0.8
            elif fn == "dem":
                score -= 0.6
    except Exception:
        pass
    p_gov = max(0.15, min(0.85, 0.5 + score * 0.12))
    return "gov" if random.random() < p_gov else "reb"


async def tick(bot):
    """Тик гражданских войн: свободные соседи иногда сами поддерживают сторону."""
    metas = await db.arun(active_list)
    if not metas:
        return
    now = time.time()
    try:
        import aiwars
        occ = {str(c or "").upper() for c in aiwars.occupied() if c}
        annexed = {str(c or "").upper() for c in aiwars.annexed() if c}
    except Exception:
        occ, annexed = set(), set()
    for meta in metas:
        try:
            gov = meta["gov"]
            if now - float(meta.get("last_ai_ts") or 0) < AI_GAP:
                continue
            total_support = sum(len(meta.get("support", {}).get(s, []) or []) for s in SIDES)
            if total_support >= MAX_SUPPORT_RECORDS:
                continue
            if random.random() >= AI_CHANCE:
                continue
            already = {str(r.get("iso") or "").upper()
                       for s in SIDES for r in (meta.get("support") or {}).get(s) or [] if isinstance(r, dict)}
            neighbors = sorted(nb for nb in geo.NB.get(gov, set())
                               if nb and nb != gov and nb in ISO_RU and nb not in occ
                               and nb not in annexed and nb not in already)
            if not neighbors:
                continue
            nb = random.choice(neighbors)
            side = ai_side_choice(nb, gov)
            tr = world.get_treasury(nb)
            try:
                cur_money = float((tr or {}).get("cur") or 0)
            except (TypeError, ValueError):
                cur_money = 0.0
            kind = "money" if cur_money >= 1_000_000 and random.random() < 0.4 else "army"
            if kind == "army":
                avail = _known_army(nb)
                if avail > 0:
                    amount = max(1000, min(30_000, int(avail * random.uniform(0.04, 0.10))))
                else:
                    amount = random.randint(3000, 12_000)
            else:
                amount = int(min(max(500_000, cur_money * random.uniform(0.03, 0.08)), 15_000_000))
                amount = max(100_000, (amount // 100_000) * 100_000)
            ok, _res = await apply_support(bot, nb, gov, side, kind, amount, ai=True)
            _set_ai_ts(gov, now)
            if not ok and kind == "money":
                fallback = random.randint(2000, 8000)
                await apply_support(bot, nb, gov, side, "army", fallback, ai=True)
            log.info("ИИ-сосед %s %s сторону %s в гражданской войне в %s (%s)",
                     nb, "поддержал" if ok else "попытался поддержать", side, gov, kind)
        except Exception:
            log.exception("Не удалось обработать ИИ-поддержку в гражданской войне")


# =====================================================================
# ЭКРАНЫ И КОМАНДЫ
# =====================================================================

def _kb(*rows) -> M:
    return M([list(r) for r in rows if r])


async def cwar_list_screen(staff: bool = False):
    metas = await db.arun(active_list)
    lines = ["🏴 <b>ГРАЖДАНСКИЕ ВОЙНЫ</b>", ""]
    rows = []
    if not metas:
        lines.append("Сейчас активных гражданских войн нет.")
        lines.append("Админ может начать: <code>/cwar Страна | Повстанцы | Причина</code>")
    else:
        lines.append("Выбери войну, чтобы открыть карточку, написать ход или поддержать сторону.")
        for meta in metas:
            gov, code = meta["gov"], meta["rebel"]
            wid = await db.arun(db.war_get_or_create, gov, code)
            n = await db.arun(db.war_pending_count, wid)
            name, label = ISO_RU.get(gov, gov), side_name(code)
            lines.append(f"• <b>{esc(name)}</b> ↔ {esc(label)} · ходов в очереди: {n}")
            rows.append([B(f"🏴 {shorten(name, 18)} ↔ {shorten(label, 22)} · ходов {n}",
                           callback_data=f"war:s:{wid}")])
    if staff:
        rows.append([B("➕ Начать гражданскую войну", callback_data="cw:new")])
    rows.append([B("🕊 Обычные войны", callback_data="war:l"), B("🏠 Меню", callback_data="ui:home")])
    lines += [
        "",
        "Ходы: <code>/war</code> · вердикт: <code>/war_verdict</code>",
        "Поддержка соседних стран (общая граница):",
        "<code>/csupport Страна правительство|повстанцы армия|деньги сумма</code>",
        "Например: <code>/csupport Россия повстанцы армия 20к</code>",
        "Свободные ИИ-соседи тоже могут сами поддержать сторону, а повстанцы действуют в вердикте автоматически.",
    ]
    return "\n".join(lines), _kb(*rows)


async def cwar_command(update, context):
    """/cwar — меню гражданских войн; /cwar текст — начать (админ); /cwar end Страна — завершить."""
    msg, user = update.effective_message, update.effective_user
    context.user_data.pop("pending_cwar_support", None)
    context.user_data.pop("pending_cwar_start", None)
    args = list(context.args or [])
    if args and args[0].lower() in ("end", "завершить", "стоп", "stop", "мир"):
        if not is_staff(user.id):
            await safe_reply(msg, "❌ Завершать гражданскую войну может только админ/владелец.")
            return
        await _end_from_args(update, context, args[1:])
        return
    if args:
        if not is_staff(user.id):
            await safe_reply(msg, "❌ Начать гражданскую войну может только админ/владелец. Меню: <code>/cwar</code>")
            return
        await start_from_text(update, context, " ".join(args))
        return
    text, markup = await cwar_list_screen(is_staff(user.id))
    await safe_reply(msg, text, reply_markup=markup)


async def _end_from_args(update, context, args):
    msg = update.effective_message
    if not args:
        await safe_reply(msg, "Используй: <code>/cwar end Страна</code> (или id войны).")
        return
    ref = " ".join(args).strip()
    metas = await db.arun(active_list)
    meta = None
    if ref.isdigit():
        w = await db.arun(db.war_get, int(ref))
        if w:
            meta = meta_for_pair(w["a"], w["b"])
    if not meta:
        isos = find_countries(ref)
        target = isos[0] if isos else (ref.upper() if ref.upper() in ISO_RU else None)
        if target:
            meta = next((m for m in metas if m["gov"] == target), None)
    if not meta:
        await safe_reply(msg, "❌ Активная гражданская война не найдена.")
        return
    text = await end_civil_war(context.bot, meta, update.effective_user.id)
    await safe_reply(msg, "✅ " + text)


async def csupport_command(update, context):
    """/csupport Страна правительство|повстанцы армия|деньги сумма — поддержка соседней страны."""
    msg = update.effective_message
    context.user_data.pop("pending_cwar_support", None)
    text = " ".join(context.args or []).strip()
    if not text:
        await safe_reply(msg, "🤝 <b>Поддержка в гражданской войне</b>\n\n"
                              "Поддержать могут только соседние страны (общая сухопутная граница).\n"
                              "Формат: <code>/csupport Страна правительство|повстанцы армия|деньги количество</code>\n"
                              "Примеры:\n"
                              "• <code>/csupport Россия повстанцы армия 20к</code>\n"
                              "• <code>/csupport Россия правительство деньги 10млн</code>")
        return
    await support_from_text(update, context, text)


async def support_screen(wid: int, user):
    w = await db.arun(db.war_get, wid)
    meta = meta_for_pair(w["a"], w["b"]) if w else None
    if not meta:
        return "❌ Это не активная гражданская война.", _kb([B("⬅️ К списку", callback_data="cw:l")])
    gov, code = meta["gov"], meta["rebel"]
    name, label = ISO_RU.get(gov, gov), side_name(code)
    supporter = world.mycountry(user.id)
    lines = [f"🤝 <b>ПОДДЕРЖКА · {esc(name)}</b>", "",
             f"Правительство: <b>{esc(name)}</b>",
             f"Повстанцы: <b>{esc(label)}</b>"]
    if meta.get("cause"):
        lines.append(f"📜 Причина: {esc(shorten(str(meta.get('cause')), 200))}")
    lines += ["", "<b>Уже оказывают поддержку:</b>"]
    sup = support_lines(meta)
    lines += sup if sup else ["пока никто"]
    can_help = False
    if not supporter:
        lines += ["", "❌ Сначала выбери страну: <code>/mycountry ...</code>"]
    else:
        rel = geo.relation(supporter, gov)
        lines += ["", f"Твоя страна: <b>{esc(ISO_RU.get(supporter, supporter))}</b> · "
                      f"{esc(geo.how(supporter, gov))}"]
        can_help = rel == "border" and supporter != gov
        if not can_help:
            lines.append("⚠️ Поддержать могут только соседние страны с общей сухопутной границей.")
        else:
            lines.append("Выбери, кому и чем помочь:")
    rows = []
    if can_help:
        rows += [
            [B("🪖 Армия правительству", callback_data=f"cw:sp:{wid}:gov:army"),
             B("💰 Деньги правительству", callback_data=f"cw:sp:{wid}:gov:money")],
            [B("🪖 Армия повстанцам", callback_data=f"cw:sp:{wid}:reb:army"),
             B("💰 Деньги повстанцам", callback_data=f"cw:sp:{wid}:reb:money")],
        ]
    rows.append([B("⬅️ К войне", callback_data=f"war:s:{wid}"), B("🏴 К списку", callback_data="cw:l")])
    return "\n".join(lines), _kb(*rows)


async def _support_prompt_screen(wid: int, user, side: str, kind: str, chat_id: int, context):
    w = await db.arun(db.war_get, wid)
    meta = meta_for_pair(w["a"], w["b"]) if w else None
    if not meta:
        return "❌ Это не активная гражданская война.", _kb([B("⬅️ К списку", callback_data="cw:l")])
    gov = meta["gov"]
    supporter = world.mycountry(user.id)
    back = _kb([B("⬅️ Назад", callback_data=f"cw:sup:{wid}")])
    if not supporter:
        return "❌ Сначала выбери свою страну: <code>/mycountry Россия</code>.", back
    if geo.relation(supporter, gov) != "border" or supporter == gov:
        return (f"❌ <b>{esc(ISO_RU.get(supporter, supporter))}</b> не может поддержать сторону в этой войне: "
                "нужна общая сухопутная граница с страной конфликта и нельзя поддерживать самого себя."), back
    context.user_data["pending_cwar_support"] = {
        "wid": wid, "side": side, "kind": kind, "chat_id": chat_id, "ts": time.time(),
    }
    whom = "правительству" if side == "gov" else "повстанцам"
    if kind == "army":
        limit = _army_limit(supporter)
        hint = (f"Напиши численность войск одним сообщением (10 минут).\n"
                f"Например: <code>20к</code> или <code>15000</code>.\n"
                f"Ограничение по армии <b>{esc(ISO_RU.get(supporter, supporter))}</b>: до ≈ {limit:,} чел."
                .replace(",", " "))
    else:
        hint = ("Напиши сумму одним сообщением (10 минут).\n"
                "Например: <code>10млн</code> или <code>$2 000 000</code>.\n"
                "Минимум $100 000; сумма спишется из бюджета страны.")
    return (f"🤝 <b>Поддержка {whom} · {esc(ISO_RU.get(gov, gov))}</b>\n\n{hint}\n"
            "<i>Передумал — просто отправь /cwar.</i>"), _kb([B("⬅️ Отмена", callback_data=f"cw:sup:{wid}")])


# =====================================================================
# КНОПКИ
# =====================================================================

async def callback(update, context):
    q = update.callback_query
    p = (q.data or "").split(":")
    kind = p[1] if len(p) > 1 else "l"
    staff = is_staff(q.from_user.id)
    if kind == "new":
        if not staff:
            await q.answer("Только для администрации/владельца.", show_alert=True)
            return
        await q.answer()
        context.user_data["pending_cwar_start"] = (q.message.chat.id, time.time())
        await edit_html(q, "🏴 <b>Новая гражданская война</b>\n\nНапиши одним сообщением (10 минут):\n"
                           "<code>Страна | Название повстанцев | Причина</code>\n"
                           "Например: <code>Россия | Свободная Россия | против мобилизации</code>\n"
                           "Можно добавить силу: <code>Россия | Свободная Россия | причина | армия 30к</code>.",
                        _kb([B("⬅️ Назад", callback_data="cw:l")]))
        return
    if kind in ("endq", "end") and not staff:
        await q.answer("Только для администрации/владельца.", show_alert=True)
        return
    await q.answer()
    if kind in ("l", "new_cancel"):
        context.user_data.pop("pending_cwar_support", None)
        text, markup = await cwar_list_screen(staff)
        await edit_html(q, text, markup)
        return
    wid = int(p[2]) if len(p) > 2 and str(p[2]).isdigit() else 0
    if kind == "sup":
        context.user_data.pop("pending_cwar_support", None)
        text, markup = await support_screen(wid, q.from_user)
        await edit_html(q, text, markup)
        return
    if kind == "sp":
        context.user_data.pop("pending_cwar_support", None)
        side = p[3] if len(p) > 3 else ""
        knd = p[4] if len(p) > 4 else ""
        if side not in SIDES or knd not in ("army", "money"):
            await edit_html(q, "❌ Неверный выбор.", _kb([B("⬅️ К войне", callback_data=f"war:s:{wid}")]))
            return
        text, markup = await _support_prompt_screen(wid, q.from_user, side, knd, q.message.chat.id, context)
        await edit_html(q, text, markup)
        return
    if kind in ("endq", "end"):
        w = await db.arun(db.war_get, wid)
        meta = meta_for_pair(w["a"], w["b"]) if w else None
        if not meta:
            await edit_html(q, "❌ Активная гражданская война не найдена.",
                            _kb([B("⬅️ К списку", callback_data="cw:l")]))
            return
        if kind == "endq":
            name, label = ISO_RU.get(meta["gov"], meta["gov"]), side_name(meta["rebel"])
            await edit_html(q, f"🛑 <b>Завершить гражданскую войну?</b>\n\n{esc(name)} ↔ {esc(label)}\n\n"
                               "Ходы и история останутся в архиве, война исчезнет из активных, а поддержка прекратится.",
                            _kb([B("✅ Да, завершить", callback_data=f"cw:end:{wid}"),
                                 B("⬅️ Назад", callback_data=f"war:s:{wid}")]))
        else:
            text = await end_civil_war(context.bot, meta, q.from_user.id)
            await edit_html(q, "✅ " + text, _kb([B("🏴 К гражданским войнам", callback_data="cw:l")]))
        return

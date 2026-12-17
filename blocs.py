"""
BLOCS.PY — военные блоки (НАТО и любые другие), которые влияют на ответы стран.

• Блок — это название, лидер и состав. Пока блок «жив» (не распущен, есть лидер и хотя бы 3 члена), его члены считаются
  союзниками друг друга (aiwars.allies_of) и прикрывают друг друга: Латвия в НАТО на ультиматум России скажет «нет».
  Если блок распался (/bloc dissolve НАТО), защиты нет — страна скорее уступит или обратится в ООН.
• Страна без защиты, на которую давит сильный сосед, подаёт заявку в подходящий блок. Лидер блока — игрок: ему приходит запрос
  с кнопками «принять / отклонить». Игрока нет (или не ответил сутки) — решает бот по расчёту. Принята — мировая новость.
• ООН: если в мире «работает» ООН (/bloc un on|off), слабая страна без защиты может обратиться в Совбез вместо уступки.
"""
import hashlib
import json
import logging
import random
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M
from telegram.ext import ContextTypes

import database as db
import world
from auth import is_staff
from textutils import esc, shorten
from tg import edit_html, safe_reply
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)

APP_TTL = 24 * 3600          # сколько ждём решения игрока-лидера, потом решает бот
MIN_MEMBERS = 3              # меньше трёх участников блок считается распавшимся

# (страна, год вступления): состав НАТО на нужный РП-год
NATO_SEED = [("USA", 1949), ("CAN", 1949), ("GBR", 1949), ("FRA", 1949), ("ITA", 1949), ("NLD", 1949), ("BEL", 1949),
             ("LUX", 1949), ("DNK", 1949), ("NOR", 1949), ("ISL", 1949), ("PRT", 1949), ("GRC", 1952), ("TUR", 1952),
             ("DEU", 1955), ("ESP", 1982), ("CZE", 1999), ("HUN", 1999), ("POL", 1999), ("BGR", 2004), ("EST", 2004),
             ("LVA", 2004), ("LTU", 2004), ("ROU", 2004), ("SVK", 2004), ("SVN", 2004), ("ALB", 2009), ("HRV", 2009),
             ("MNE", 2017), ("MKD", 2020), ("FIN", 2023), ("SWE", 2024)]


def _name(iso: str) -> str:
    return ISO_RU.get(iso, iso)


# ---------------------------------------------------------------- хранение

def _seed(year=None) -> dict:
    try:
        if year is None:
            from rptime import get_rp_datetime
            year = get_rp_datetime().get("year") or 2026
        year = int(year)
    except Exception:
        year = 2026
    members = [i for i, y in NATO_SEED if y <= year]
    if year < 1949 or len(members) < MIN_MEMBERS:
        return {}
    return {"nato": {"name": "НАТО", "members": members, "leader": "USA", "active": True, "former": []}}


def all_blocs() -> dict:
    raw = db.get_setting("blocs", None)
    if raw is None:
        blocs = _seed()
        db.set_setting("blocs", json.dumps(blocs, ensure_ascii=False))
        return blocs
    try:
        d = json.loads(raw)
        return d if isinstance(d, dict) else {}
    except (ValueError, TypeError):
        return {}


def save(blocs: dict):
    db.set_setting("blocs", json.dumps(blocs, ensure_ascii=False))


def sync_year(year, reset: bool = False) -> dict:
    """Привести блоки к эпохе: НАТО — по году вступления членов, несуществующие страны убрать.
    При вайпе/смене эпохи (reset=True) кастомные блоки стираются и остаётся исторический набор."""
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        y = 0
    if reset:
        seed = _seed(y if y else 2026)
        save(seed)
        db.set_setting("bloc_apps", "{}")
        return seed
    blocs = all_blocs()
    changed = False
    seed = _seed(y if y else 2026)
    old = blocs.get("nato")
    if seed:
        new = {"name": (old or {}).get("name") or "НАТО",
               "members": list(seed["nato"]["members"]), "leader": "USA",
               "active": bool((old or {}).get("active", True)),
               "former": [x for x in ((old or {}).get("former") or [])
                          if x not in seed["nato"]["members"]]}
        if old != new:
            blocs["nato"] = new
            changed = True
    elif old is not None:
        blocs.pop("nato", None)
        changed = True
    try:
        from histcountries import country_exists
        if y:
            for _k, b in list(blocs.items()):
                mem = list(b.get("members") or [])
                kept = [m for m in mem if country_exists(m, y)]
                if kept != mem:
                    b["members"] = kept
                    changed = True
                if b.get("leader") not in kept:
                    if b.get("active"):
                        b["active"] = False
                        changed = True
    except Exception:
        log.debug("Не удалось отфильтровать блоки по эпохе", exc_info=True)
    if changed:
        save(blocs)
    return blocs


def _key(name: str) -> str:
    low = name.strip().lower()
    if low in ("нато", "nato"):
        return "nato"
    return "b" + hashlib.sha1(low.encode("utf-8")).hexdigest()[:6]


def find(text: str):
    """(ключ, блок) по названию в начале текста; остаток текста возвращается третьим."""
    t = (text or "").strip()
    low = t.lower()
    best = None
    for k, b in all_blocs().items():
        for nm in {b["name"].lower(), k.lower()} | ({"nato"} if k == "nato" else set()):
            if low == nm or low.startswith(nm + " "):
                if best is None or len(nm) > best[0]:
                    best = (len(nm), k, b)
    if best:
        return best[1], best[2], t[best[0]:].strip()
    return None, None, t


def is_active(b: dict) -> bool:
    return bool(b.get("active")) and len(b.get("members", [])) >= MIN_MEMBERS and b.get("leader") in b.get("members", [])


def blocs_of(iso: str, active_only: bool = True) -> list:
    return [(k, b) for k, b in all_blocs().items() if iso in b.get("members", []) and (is_active(b) or not active_only)]


def allies(iso: str) -> set:
    """Союзники по живым блокам (все остальные члены)."""
    out = set()
    for _k, b in blocs_of(iso):
        out |= set(b["members"]) - {iso}
    return out


def war_allies(iso: str, limit: int = 5) -> set:
    """Кого блок реально втягивает в войну: лидер и несколько случайных членов (не всех сразу)."""
    out = set()
    for _k, b in blocs_of(iso):
        pool = [m for m in b["members"] if m != iso]
        lead = [b["leader"]] if b["leader"] != iso and b["leader"] in pool else []
        rest = [m for m in pool if m not in lead]
        out |= set(lead) | set(random.sample(rest, min(len(rest), max(0, limit - len(lead)))))
    return out


def describe_for(iso: str) -> str:
    """Строки для промпта: блоки страны, распавшиеся блоки, ООН."""
    lines = []
    for k, b in all_blocs().items():
        if iso in b.get("members", []):
            if is_active(b):
                lines.append(f"Состоит в блоке «{b['name']}» (лидер — {_name(b['leader'])}, участников: {len(b['members'])}): "
                             "взаимная защита действует.")
            else:
                lines.append(f"Блок «{b['name']}» распался или не работает: защиты от него у {_name(iso)} больше нет.")
    if not lines:
        lines.append("Ни в одном военном блоке не состоит.")
    if not un_active():
        try:
            import un
            year_note = "" if un.available() else "ООН ещё не создана (основана в 1945 году) — апеллировать некуда."
        except Exception:
            year_note = ""
        lines.append(year_note or "ООН в этом мире не работает: апеллировать некуда.")
    else:
        try:
            import un
            left = iso in un.left_members()
        except Exception:
            left = False
        lines.append("Страна вышла из ООН: апеллировать в Совбез нельзя." if left
                     else "ООН работает: можно обратиться в Совбез.")
    return "\n".join(lines)


def un_active() -> bool:
    try:
        import un
        if not un.available():
            return False
    except Exception:
        pass
    return db.get_setting("un_collapsed", "off") != "on" and db.get_setting("un_active", "on") != "off"


def players_of(iso: str) -> list:
    return [int(u) for u, c in world._load("mycountry", {}).items() if c == iso]


# ---------------------------------------------------------------- защита блока в расчёте ответа

async def shield(tgt: str, dem: str, p_dem: float, power) -> tuple:
    """(защита 0..0.6 или отрицательная при изоляции, пояснение, суммарная сила союзников по блоку).
    power(iso) -> (число, основа) — из ultimatum._power."""
    mine = blocs_of(tgt)
    if mine:
        best, note, best_sum = 0.0, "", 0.0
        for _k, b in mine:
            if dem in b["members"]:
                continue
            others = [m for m in b["members"] if m not in (tgt, dem)]
            lead = b["leader"] if b["leader"] in others else None
            pool = ([lead] if lead else []) + random.sample([m for m in others if m != lead], min(3, max(0, len(others) - (1 if lead else 0))))
            vals = [v for v, _x in [await power(m) for m in pool] if v]
            if tgt == b["leader"] and not vals:
                vals = [p_dem]
            ratio = (sum(vals) / p_dem) if (vals and p_dem) else 0.5
            s = 0.6 if ratio >= 1 else 0.4 if ratio >= 0.4 else 0.2
            if s > best:
                best, note, best_sum = s, f"состоит в блоке «{b['name']}»: союзники (совокупно ≈{ratio:.1f} от силы давящей стороны) прикроют", sum(vals)
        if best:
            return best, note, best_sum
        return 0.0, "в блоке вместе с давящей стороной — защиты от неё нет", 0.0
    former = [b["name"] for _k, b in all_blocs().items() if tgt in b.get("members", []) and not is_active(b)]
    if former:
        return -0.12, f"блок «{former[0]}» распался — защиты нет, помощи ждать неоткуда", 0.0
    from aiwars import allies_of
    if not allies_of(tgt):
        return -0.08, "союзников и блока нет — страна одна", 0.0
    return 0.0, "", 0.0


def candidates(iso: str, dem: str) -> list:
    """Блоки, куда страна может попроситься: живые, без неё и без давящей стороны, не враждебные ей."""
    import aid
    out = []
    for k, b in all_blocs().items():
        if not is_active(b) or iso in b["members"] or dem in b["members"] or iso == b["leader"]:
            continue
        if aid.rivalry(iso, b["leader"]) == "hard":
            continue
        if any((iso in pair and m in pair) for pair in world.wars() for m in b["members"]):
            continue                                      # воюет с членом блока
        out.append((len(b["members"]), k))
    return [k for _n, k in sorted(out, reverse=True)]


# ---------------------------------------------------------------- вступление

def join(key: str, iso: str) -> bool:
    blocs = all_blocs()
    b = blocs.get(key)
    if not b or iso in b["members"]:
        return False
    b["members"].append(iso)
    b["former"] = [x for x in b.get("former", []) if x != iso]
    save(blocs)
    return True


def leave(key: str, iso: str) -> bool:
    blocs = all_blocs()
    b = blocs.get(key)
    if not b or iso not in b["members"]:
        return False
    b["members"].remove(iso)
    save(blocs)
    return True


async def bot_decide(iso: str, key: str, threat: str = None) -> tuple:
    """Решение бота за блок, когда лидер — не игрок: (принять?, шанс, пояснения)."""
    import aid
    from ultimatum import _power
    b = all_blocs()[key]
    lead = b["leader"]
    p, notes = 0.55, []
    if aid.camp(iso) and aid.camp(iso) == aid.camp(lead):
        p += 0.2
        notes.append("страна и блок в одном лагере")
    rv = aid.rivalry(iso, lead)
    if rv == "hard":
        p -= 0.55
        notes.append("страна из враждебного лагеря")
    elif rv == "soft":
        p -= 0.2
        notes.append("отношения со страной холодные")
    if any((iso in pair and m in pair) for pair in world.wars() for m in b["members"]):
        p -= 0.9
        notes.append("страна воюет с членом блока")
    elif world.at_war(iso):
        p -= 0.30
        notes.append("страна уже в войне: принять её значит втянуть блок")
    if threat and aid.rivalry(lead, threat) == "hard":
        p += 0.15
        notes.append(f"блок заинтересован сдержать {_name(threat)}")
    (p_t, _a), (p_l, _b2) = await _power(iso, None), await _power(lead, None)
    if p_t and p_l:
        p += 0.15 * min(1.0, p_t / (0.2 * p_l))
        if threat:
            p_d, _c = await _power(threat, None)
            if p_d and p_d > 1.5 * p_l:
                p -= 0.15
                notes.append("давящая сторона сильнее лидера блока — боятся втягиваться")
    p = max(0.03, min(0.95, p + random.uniform(-0.05, 0.05)))
    return random.random() < p, p, notes


async def _announce_join(bot, iso: str, key: str, threat: str = None):
    """Мировая новость о вступлении + факт в базу (его видят вердикты и ответы стран)."""
    from aiwars import _blurb, _publish
    from rptime import get_rp_datetime
    b = all_blocs()[key]
    reason = f" на фоне давления со стороны {_name(threat)}" if threat else ""
    fb = f"{_name(iso)} принята в блок «{b['name']}»{reason}: теперь на неё распространяются гарантии коллективной обороны."
    text = await _blurb(f"{_name(iso)} вступает в военный блок «{b['name']}»{reason}. Напиши новость о принятии.", fb)
    html = f"🛡 <b>{esc(_name(iso))} вступает в «{esc(b['name'])}»</b>\n{esc(text)}"
    await _publish(bot, html)
    year = get_rp_datetime().get("year")
    await db.arun(db.add_fact, _name(iso).lower(), f"{_name(iso)} вступила в блок «{b['name']}»: {text}", 0, "rp_events", year)
    await db.arun(db.add_fact, b["name"].lower(), f"{_name(iso)} вступила в «{b['name']}» (теперь членов: {len(b['members'])}).",
                  0, "rp_events", year)


async def _finish(bot, app_id: str, accepted: bool, how: str):
    """Закрывает заявку: принимает/отклоняет, пишет новость, уведомляет."""
    apps = world._load("bloc_apps", {})
    app = apps.pop(str(app_id), None)
    if app is None:
        return None
    db.set_setting("bloc_apps", json.dumps(apps))
    key, iso = app["bloc"], app["iso"]
    b = all_blocs().get(key)
    if not b:
        return None
    if accepted and await db.arun(join, key, iso):
        await _announce_join(bot, iso, key, app.get("threat"))
        msg = f"✅ Заявка {_name(iso)} в «{b['name']}» принята ({how})."
    else:
        msg = f"❌ Заявка {_name(iso)} в «{b['name']}» отклонена ({how})."
        await db.arun(db.add_fact, _name(iso).lower(), f"{_name(iso)} подавала заявку в блок «{b['name']}», но получила отказ.", 0,
                      "rp_events", None)
    for d in app.get("dm", []):                              # убираем кнопки у ожидавших игроков
        try:
            await bot.edit_message_text(chat_id=d[0], message_id=d[1], text=msg + "\n(Решение принято.)")
        except Exception:
            pass
    for uid in players_of(iso):
        try:
            await bot.send_message(uid, msg)
        except Exception:
            pass
    return msg


async def apply(bot, iso: str, key: str, reason: str = "", threat: str = None) -> str:
    """Страна подаёт заявку в блок. Лидер-игрок решает кнопками, иначе — бот. Возвращает строку для ответа страны."""
    b = all_blocs().get(key)
    if not b or not is_active(b) or iso in b["members"]:
        return ""
    apps = world._load("bloc_apps", {})
    if any(a["iso"] == iso and a["bloc"] == key for a in apps.values()):
        return f"📨 Заявка {_name(iso)} в «{b['name']}» уже на рассмотрении."
    app_id = str(int(world._load("bloc_app_seq", 0)) + 1)
    db.set_setting("bloc_app_seq", json.dumps(int(app_id)))
    app = {"iso": iso, "bloc": key, "threat": threat, "reason": reason, "ts": int(time.time()), "dm": []}
    leaders = players_of(b["leader"])
    if leaders:
        text = (f"🛡 <b>Заявка в «{esc(b['name'])}»</b>\n{esc(_name(iso))} просит принять её в блок."
                + (f"\nПричина: {esc(reason)}" if reason else "") + f"\n\nТы ведёшь {esc(_name(b['leader']))} — решение за тобой. "
                f"Если не ответишь за {APP_TTL // 3600} ч, решит бот.")
        kb = M([[B("✅ Принять", callback_data=f"bl:y:{app_id}"), B("❌ Отклонить", callback_data=f"bl:n:{app_id}")]])
        for uid in leaders:
            try:
                m = await bot.send_message(uid, text, parse_mode="HTML", reply_markup=kb)
                app["dm"].append([uid, m.message_id])
            except Exception as e:
                log.info("Лидер блока %s не получил заявку: %s", uid, e)
    if app["dm"]:
        apps[app_id] = app
        db.set_setting("bloc_apps", json.dumps(apps))
        return (f"📨 {_name(iso)} подала заявку в «{b['name']}». Её рассматривает игрок ({_name(b['leader'])}); "
                f"нет ответа {APP_TTL // 3600} ч — решит бот.")
    apps[app_id] = app
    db.set_setting("bloc_apps", json.dumps(apps))
    ok, p, notes = await bot_decide(iso, key, threat)
    log.info("Заявка %s в %s: решил бот (шанс %.0f%%): %s", iso, key, p * 100, "; ".join(notes))
    msg = await _finish(bot, app_id, ok, f"решение бота, шанс {p:.0%}")
    return msg or ""


async def callback(update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    p = (q.data or "").split(":")
    if len(p) < 3 or p[1] not in ("y", "n"):
        await q.answer()
        return
    apps = world._load("bloc_apps", {})
    app = apps.get(p[2])
    if not app:
        await q.answer("Заявка уже закрыта.", show_alert=True)
        return
    b = all_blocs().get(app["bloc"]) or {}
    if q.from_user.id not in players_of(b.get("leader")) and not is_staff(q.from_user.id):
        await q.answer("Решает лидер блока.", show_alert=True)
        return
    await q.answer("Принято" if p[1] == "y" else "Отклонено")
    msg = await _finish(context.bot, p[2], p[1] == "y", f"решил {'игрок' if q.from_user.id in players_of(b.get('leader')) else 'админ'}")
    if msg:
        await edit_html(q, esc(msg))


async def tick(bot):
    """Заявки, на которые игрок не ответил за сутки, решает бот."""
    apps = world._load("bloc_apps", {})
    now = time.time()
    for app_id, app in list(apps.items()):
        if now - app.get("ts", now) < APP_TTL or app["bloc"] not in all_blocs():
            continue
        try:
            ok, p, _n = await bot_decide(app["iso"], app["bloc"], app.get("threat"))
            await _finish(bot, app_id, ok, f"игрок не ответил, решил бот, шанс {p:.0%}")
        except Exception:
            log.exception("Заявка в блок не обработана")


# ---------------------------------------------------------------- ООН

async def un_appeal(bot, iso: str, dem: str):
    """Страна обращается в Совбез ООН: новость + голосование (un.py)."""
    try:
        import un
        await un.appeal(bot, iso, dem, "condemn",
                        f"{_name(iso)} обратилась в ООН из-за угроз и давления со стороны {_name(dem)}. "
                        "Требуется реакция международного сообщества.")
    except Exception:
        log.exception("Не удалось открыть голосование ООН")


# ---------------------------------------------------------------- команда /bloc

_ACT = {"add": "add", "добавить": "add", "remove": "remove", "убрать": "remove", "исключить": "remove",
        "dissolve": "dissolve", "распустить": "dissolve", "распад": "dissolve", "restore": "restore", "восстановить": "restore",
        "create": "create", "создать": "create", "delete": "delete", "удалить": "delete", "leader": "leader", "лидер": "leader",
        "join": "join", "вступить": "join", "un": "un", "оон": "un"}


def _list_text() -> str:
    blocs = all_blocs()
    if not blocs:
        return "🛡 Военных блоков пока нет. Админ создаёт: <code>/bloc create Название Лидер</code>."
    lines = ["🛡 <b>ВОЕННЫЕ БЛОКИ</b>", ""]
    for _k, b in blocs.items():
        st = "✅ действует" if is_active(b) else "💥 распался"
        lines.append(f"• <b>{esc(b['name'])}</b> — {st}, лидер {esc(_name(b['leader']))}, членов: {len(b['members'])}")
    lines += ["", f"🇺🇳 ООН: {'работает' if un_active() else 'не работает'}",
              "<i>Подробности: /bloc НАТО · вступить: /bloc join НАТО (если твоя страна свободна от блока)</i>"]
    return "\n".join(lines)


async def bloc_command(update, context):
    msg, user = update.effective_message, update.effective_user
    text = " ".join(context.args or []).strip()
    staff = is_staff(user.id)
    if not text:
        await safe_reply(msg, _list_text())
        return
    first, _, rest = text.partition(" ")
    act = _ACT.get(first.lower())
    if not act:                                           # /bloc НАТО — карточка блока
        key, b, _r = find(text)
        if not b:
            await safe_reply(msg, "🤷 Не нашёл такой блок. Список: /bloc")
            return
        mem = ", ".join(esc(_name(m)) for m in sorted(b["members"], key=_name))
        await safe_reply(msg, f"🛡 <b>{esc(b['name'])}</b> — {'✅ действует' if is_active(b) else '💥 распался'}\n"
                              f"Лидер: {esc(_name(b['leader']))}\nЧлены ({len(b['members'])}): {mem}")
        return
    if act == "join":                                     # заявка от страны игрока
        mine = world.mycountry(user.id)
        key, b, _r = find(rest)
        if not mine:
            await safe_reply(msg, "🏳️ Сначала выбери страну: /mycountry")
        elif not b or not is_active(b):
            await safe_reply(msg, "🤷 Такого действующего блока нет. Список: /bloc")
        elif mine in b["members"]:
            await safe_reply(msg, "Твоя страна уже в этом блоке.")
        else:
            note = await apply(context.bot, mine, key, "заявка игрока")
            await safe_reply(msg, esc(note) or "Не получилось подать заявку.")
        return
    if not staff:
        await safe_reply(msg, "❌ Это только для админа/владельца.")
        return
    blocs = all_blocs()
    if act == "un":
        val = rest.strip().lower()
        if val not in ("on", "off", "вкл", "выкл"):
            await safe_reply(msg, f"🇺🇳 ООН сейчас: <b>{'работает' if un_active() else 'не работает'}</b>. Изменить: <code>/bloc un on|off</code>")
            return
        await db.arun(db.set_setting, "un_active", "on" if val in ("on", "вкл") else "off")
        if val in ("on", "вкл"):
            await db.arun(db.set_setting, "un_collapsed", "off")
        await safe_reply(msg, "🇺🇳 Готово: ООН " + ("работает." if val in ("on", "вкл") else "не работает, апеллировать некуда."))
        return
    if act == "create":
        isos = find_countries(rest)
        nm = re.sub(r"\s+", " ", rest).strip()
        if not isos:
            await safe_reply(msg, "Пример: <code>/bloc create ОДКБ Россия</code> (название и страна-лидер).")
            return
        for iso in isos:                                  # название — всё до первого упоминания страны
            idx = rest.lower().find(ISO_RU.get(iso, iso).lower()[:5])
            if idx > 0:
                nm = rest[:idx].strip()
                break
        if not (2 <= len(nm) <= 30):
            await safe_reply(msg, "Название блока 2–30 символов и страна-лидер после него.")
            return
        k = _key(nm)
        if k in blocs:
            await safe_reply(msg, "Такой блок уже есть.")
            return
        blocs[k] = {"name": nm, "members": list(dict.fromkeys(isos)), "leader": isos[0], "active": True, "former": []}
        await db.arun(save, blocs)
        await safe_reply(msg, f"✅ Блок <b>{esc(nm)}</b> создан, лидер — {esc(_name(isos[0]))}, членов: {len(blocs[k]['members'])}. "
                              "Добавить: <code>/bloc add Название Страна</code>")
        return
    key, b, rest2 = find(rest)
    b = blocs.get(key) if b else None                     # тот же словарь, что сохраняем (find читает заново)
    if not b:
        await safe_reply(msg, "🤷 Не нашёл такой блок. Список: /bloc")
        return
    if act in ("add", "remove", "leader"):
        isos = find_countries(rest2)
        if not isos:
            await safe_reply(msg, "Укажи страну: <code>/bloc add НАТО Финляндия</code>")
            return
        for iso in isos:
            if act == "add" and iso not in b["members"]:
                b["members"].append(iso)
            elif act == "remove" and iso in b["members"]:
                b["members"].remove(iso)
            elif act == "leader":
                if iso not in b["members"]:
                    b["members"].append(iso)
                b["leader"] = iso
                break
        await db.arun(save, blocs)
        await safe_reply(msg, f"✅ «{esc(b['name'])}»: {'добавлено' if act == 'add' else 'убрано' if act == 'remove' else 'лидер — ' + esc(_name(b['leader']))} "
                              f"{', '.join(esc(_name(i)) for i in isos) if act != 'leader' else ''}. Членов: {len(b['members'])}"
                              + ("" if is_active(b) else " ⚠️ блок неактивен (мало членов или нет лидера)."))
    elif act == "dissolve":
        b["active"] = False
        b["former"] = list(b["members"])
        await db.arun(save, blocs)
        from aiwars import _publish
        await _publish(context.bot, f"💥 <b>Блок «{esc(b['name'])}» распался</b>\nУчастники больше не связаны обязательствами взаимной защиты.")
        await db.arun(db.add_fact, b["name"].lower(), f"Блок «{b['name']}» распался: взаимной защиты больше нет.", 0, "rp_events", None)
        await safe_reply(msg, f"💥 «{esc(b['name'])}» распущен. Новость опубликована. Вернуть: <code>/bloc restore {esc(b['name'])}</code>")
    elif act == "restore":
        b["active"] = True
        await db.arun(save, blocs)
        await safe_reply(msg, f"✅ «{esc(b['name'])}» снова действует (членов: {len(b['members'])}).")
    elif act == "delete":
        blocs.pop(key, None)
        await db.arun(save, blocs)
        await safe_reply(msg, f"🗑 Блок «{esc(b['name'])}» удалён.")

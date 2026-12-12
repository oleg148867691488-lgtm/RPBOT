"""
ANKETA.PY — анкеты игроков.

Админ отвечает командой /anketa на сообщение игрока с анкетой (текст или фото с подписью).
Бот разбирает анкету (шаблон «государство» или «организация»), показывает сводку с предупреждениями
и кнопками ✅ Одобрить / ❌ Отклонить. После одобрения автор анкеты сам попадает в страну/организацию,
анкета сохраняется как «карточка» (/card), игрок получает уведомление.
"""
import json
import logging
import re
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M, Update
from telegram.ext import ContextTypes

import anketacheck
import database as db
import persons
import players
import world
import worldbank as wb
from auth import is_owner, is_staff
from textutils import esc
from rptime import get_rp_datetime
from tg import edit_html, safe_reply
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)

MAX_PENDING = 60          # сколько неразобранных анкет держим
FIELD_MAX = 300           # потолок длины одного поля

# ключ → (подписи для карточки, признаки в тексте анкеты). Порядок важен: первое совпадение побеждает.
COUNTRY_FIELDS = [
    ("gdp_pc",    "ВВП на душу",         ("на душу",)),
    ("name",      "Название",            ("назван",)),
    ("flag",      "Флаг",                ("флаг",)),
    ("vice_president", "Вице-президент / зам", ("вице", "заместител", "зам ", "зам.")),
    ("pm",        "Премьер-министр",     ("премьер", "примьер", "прем", "прим")),
    ("president", "Президент",           ("президент",)),
    ("capital",   "Столица",             ("столиц",)),
    ("ideology",  "Идеология",           ("идеолог",)),
    ("healthcare", "Медицина (% ВВП)",    ("медицин", "здравоохран")),
    ("education", "Образование (% ВВП)",  ("образован",)),
    ("military_pct", "Военные расходы (% ВВП)", ("военные расходы", "военный бюджет", "оборонные расходы", "расходы на оборону", "оборон")),
    ("conscription", "Военнообязанность", ("военнообяз", "призыв", "воинская обязан", "срочн")),
    ("gdp",       "ВВП",                 ("ввп",)),
    ("budget",    "Гос. бюджет",         ("бюджет",)),
    ("nukes",     "Ядерное оружие",      ("ядерн",)),
    ("pop",       "Население",           ("населен",)),
    ("army",      "Регулярная армия",    ("регуляр",)),
    ("reserve",   "Резерв",              ("резерв",)),
    ("continent", "Континент",           ("континент",)),
    ("yuz",       "Юз",                  ()),
]
ORG_FIELDS = [
    ("name",      "Название",            ("назван",)),
    ("flag",      "Символика",           ("флаг", "символик")),
    ("leader",    "Руководитель",        ("руковод",)),
    ("hq",        "Штаб-квартира",       ("штаб",)),
    ("type",      "Тип",                 ("тип",)),
    ("structure", "Структура",           ("структур",)),
    ("size",      "Численность",         ("численност",)),
    ("functions", "Функции",             ("функци",)),
    ("methods",   "Методы",              ("метод",)),
    ("budget",    "Бюджет",              ("бюджет",)),
    ("enemies",   "Противники",          ("противник",)),
    ("yuz",       "Юз",                  ()),
]
PERSON_FIELDS = [
    ("name",    "Имя",                ("имя", "фио", "персонаж")),
    ("age",     "Возраст",            ("возраст",)),
    ("citizen", "Гражданство",        ("гражданств", "страна", "национальн")),
    ("role",    "Профессия",          ("професс", "должност", "род занят", "занятие")),
    ("bio",     "Биография",          ("биограф", "история", "о себе")),
    ("capital", "Капитал",            ("капитал", "состояни", "ресурс", "деньги")),
    ("ties",    "Связи и влияние",    ("связи", "влияни", "знаком")),
    ("goals",   "Цели",               ("цел",)),
    ("yuz",     "Юз",                 ()),
]
RECOMMENDED = {"country": ("president", "capital", "pop", "army"),
               "org": ("leader", "hq", "type", "functions"),
               "person": ("age", "citizen", "role", "bio")}
_LINE = re.compile(r"^\s*(?:\d{1,2}\s*[.)]\s*)?([^:：\n]{2,45}?)\s*[:：]\s*(.*)$")
_YUZ = re.compile(r"\bюз", re.I)
_EMPTY = {"", "-", "—", "–", "?", "…", "..."}


_ORDER = {"country": ["name", "flag", "president", "vice_president", "pm", "capital", "ideology",
                      "gdp", "gdp_pc", "budget", "military_pct", "healthcare", "education", "conscription",
                      "nukes", "pop", "army", "reserve", "continent", "yuz"],
          "org": ["name", "flag", "leader", "hq", "type", "structure", "size", "functions", "methods",
                  "budget", "enemies", "yuz"],
          "person": ["name", "age", "citizen", "role", "bio", "capital", "ties", "goals", "yuz"]}


def _fields(kind):
    """Поля в порядке анкеты (для вывода)."""
    table = {"country": COUNTRY_FIELDS, "org": ORG_FIELDS, "person": PERSON_FIELDS}[kind]
    return sorted(table, key=lambda r: _ORDER[kind].index(r[0]))


def _match(label: str, table):
    low = label.lower().strip()
    if _YUZ.search(low):
        return "yuz"
    for key, _, marks in table:
        if any(m in low for m in marks):
            return key
    return None


def parse(text: str):
    """(вид, {ключ: значение}) или (None, {}) если это не похоже на анкету."""
    def run(table):  # table — в порядке приоритета совпадений
        out, cur = {}, None
        for line in (text or "").splitlines():
            m = _LINE.match(line)
            key = _match(m.group(1), table) if m else None
            if key and key not in out:
                cur = key
                out[cur] = m.group(2).strip()
            elif cur and line.strip():
                out[cur] = (out[cur] + " " + line.strip()).strip()        # продолжение значения на след. строках
        return out
    c, o, pe = run(COUNTRY_FIELDS), run(ORG_FIELDS), run(PERSON_FIELDS)
    kind = None
    for line in (text or "").splitlines():                    # вид берём по подписи первого пункта с названием/именем
        m = _LINE.match(line)
        if not m:
            continue
        lab = m.group(1).lower()
        if "назван" in lab:
            kind = "org" if "организац" in lab else "country" if "государств" in lab else None
            break
        if "персонаж" in lab or lab.strip(" .0123456789)") in ("имя", "фио") or "имя персонажа" in lab:
            kind = "person"
            break
    if kind is None:
        best = max((len(c), "country"), (len(o), "org"), (len(pe), "person"))
        kind = best[1]
    fields = {"country": c, "org": o, "person": pe}[kind]
    fields = {k: re.sub(r"\s+", " ", v).strip()[:FIELD_MAX] for k, v in fields.items()}
    if "name" not in fields or len(fields) < 4:
        return None, {}
    return kind, fields


def _filled(v) -> bool:
    return (v or "").strip() not in _EMPTY


def _norm(s: str) -> str:
    return re.sub(r"[^\w]+", " ", (s or "").lower().replace("ё", "е")).strip()


# ---------------------------------------------------------------- хранилище неразобранных анкет

def _pending() -> dict:
    raw = world._load("anketas", {})
    return raw if isinstance(raw, dict) else {}


def _save_pending(d: dict):
    while len(d) > MAX_PENDING:
        d.pop(next(iter(d)))
    db.set_setting("anketas", json.dumps(d, ensure_ascii=False))


def _put(entry: dict) -> str:
    d = _pending()
    tok = str(int(world._load("anketa_seq", 0)) + 1)
    db.set_setting("anketa_seq", json.dumps(int(tok)))
    d[tok] = entry
    _save_pending(d)
    return tok


def _take(tok: str):
    d = _pending()
    entry = d.pop(tok, None)
    if entry is not None:
        _save_pending(d)
    return entry


# ---------------------------------------------------------------- разбор намерения: куда зачислить

def _country_name_error(name: str):
    if not (3 <= len(name) <= 40) or not players._NAME_OK.match(name) or not re.search(r"[^\W\d_]", name):
        return "Название государства: 3–40 символов, только буквы/цифры/пробел и - . , ' « » ( ) № ! +"
    return None


_GENERIC = {"республика", "королевство", "княжество", "государство", "народная", "демократическая", "исламская",
            "социалистическая", "арабская", "великое", "герцогство", "султанат", "эмират", "федеративная", "союзная"}


def _same_name(label: str, name: str) -> bool:
    """Официальное длинное название («Республика Беларусь») — та же страна, что «Беларусь»; «Новая Россия» — нет."""
    core = " ".join(w for w in _norm(name).split() if w not in _GENERIC)
    return core == _norm(label) or _norm(name) == _norm(label)


def plan(kind: str, fields: dict):
    """Что сделаем при одобрении: dict(code|None, label, how, warn[], error|None, can_new)."""
    name = fields.get("name", "").strip()
    out = {"code": None, "label": name, "how": "", "warn": [], "error": None, "can_new": False}
    if kind == "person":
        clean, err = persons.check_name(name, None)
        known = {p["name"].lower(): c for c, p in persons.persons().items()}
        if err and clean is None and name.lower() in known:       # имя занято другим персонажем — заявка от владельца пройдёт при одобрении
            out.update(code=known[name.lower()], label=name, how="обновит существующего персонажа")
            out["warn"].append("персонаж с таким именем уже есть: если это не тот же игрок, одобрение будет отклонено")
        elif err:
            out["error"] = err
        else:
            out.update(label=clean, how="будет создан персонаж")
        return out
    if kind == "org":
        clean, err = players.check_name(name)
        if err:
            out["error"] = re.sub(r"</?code>", "", err)
            return out
        known = {v.lower(): c for c, v in players.orgs().items()}
        if clean.lower() in known:
            out.update(code=known[clean.lower()], label=clean, how="вступит в существующую организацию")
        else:
            out.update(label=clean, how="будет создана новая организация")
        return out
    err = _country_name_error(name)
    if err:
        out["error"] = err
        return out
    orgs = players.orgs()
    if any(v.lower() == name.lower() for v in orgs.values()):
        out["error"] = "Такое название уже занято организацией."
        return out
    found = find_countries(name)
    if found:
        iso = found[0]
        out.update(code=iso, label=ISO_RU.get(iso, iso), how="страна из списка")
        if not _same_name(ISO_RU.get(iso, ""), name):
            out["warn"].append(f"в анкете «{name}», бот распознал как «{ISO_RU.get(iso, iso)}». "
                               "Если это та же страна — жми «Одобрить», если другая — «🆕 Как новую страну».")
            out["can_new"] = True
    else:
        out.update(label=name, how="будет создана новая страна")
    return out


def _owner_of(code: str, except_uid: int):
    if not code:
        return []
    return [u for u, c in world._load("mycountry", {}).items() if c == code and int(u) != except_uid]


# ---------------------------------------------------------------- команда /anketa

def _summary(entry: dict, pl: dict, chk: dict = None) -> str:
    kind, f = entry["kind"], entry["fields"]
    head = {"country": "🏛 АНКЕТА · государство", "org": "🏢 АНКЕТА · организация", "person": "👤 АНКЕТА · персонаж"}[kind]
    lines = [f"📝 <b>{head}</b>",
             f"👤 Игрок: <b>{esc(entry['nick'])}</b> (<code>{entry['uid']}</code>)",
             f"➡️ {esc(pl['how'].capitalize())}: <b>{esc(pl['label'])}</b>", ""]
    for key, label, _ in _fields(kind):
        if key in f and key != "name":
            lines.append(f"• {label}: {esc(f[key][:120]) if _filled(f[key]) else '<i>—</i>'}")
    warn = list(pl["warn"])
    miss = [lab for key, lab, _ in _fields(kind) if key in RECOMMENDED[kind] and not _filled(f.get(key))]
    if miss:
        warn.append("не заполнено: " + ", ".join(miss))
    cur = world.mycountry(entry["uid"])
    if cur:
        warn.append(f"сейчас у игрока «{ISO_RU.get(cur, cur)}» — будет заменено")
    others = _owner_of(pl["code"], entry["uid"])
    if others:
        warn.append(f"в этой стране/организации уже есть игроков: {len(others)}")
    if pl["code"] and world._load("profiles", {}).get(pl["code"]):
        warn.append("у неё уже есть анкета — будет заменена")
    if chk:
        e, w, ok = chk["errors"], chk["warns"], chk["oks"]
        lines += ["", f"🔎 <b>Проверка данных</b>: ⛔ {len(e)} · ⚠️ {len(w) + len(warn)} · ✅ {len(ok)}"]
        lines += [f"⛔ {esc(x)}" for x in e[:8]]
        lines += [f"⚠️ {esc(x)}" for x in (w + warn)[:8]]
        lines += [f"✅ {esc(x)}" for x in ok[:5]]
    elif warn:
        lines += ["", "⚠️ " + "\n⚠️ ".join(esc(w) for w in warn)]
    if pl["error"]:
        lines += ["", f"⛔ {esc(pl['error'])}"]
    return "\n".join(lines)[:3900]


async def anketa_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, admin = update.effective_message, update.effective_user
    if not admin or not is_staff(admin.id):
        await safe_reply(msg, "❌ Только для админа/владельца.")
        return
    target = msg.reply_to_message
    if not target or not target.from_user or target.from_user.is_bot:
        await safe_reply(msg, "↩️ Ответь командой <code>/anketa</code> на сообщение игрока с анкетой.")
        return
    kind, fields = parse(target.text or target.caption or "")
    if not kind:
        await safe_reply(msg, "🤷 Не похоже на анкету: нужны пункты вида «1. Название государства: …» "
                              "или «1. Название организации: …».")
        return
    user = target.from_user
    entry = {"kind": kind, "fields": fields, "uid": user.id, "username": user.username or "",
             "nick": ("@" + user.username) if user.username else (user.full_name or f"id{user.id}"),
             "full": user.full_name or "", "chat": target.chat_id, "mid": target.message_id,
             "photo": target.photo[-1].file_id if target.photo else "", "by": admin.id, "ts": int(time.time())}
    pl = plan(kind, fields)
    chk = await anketacheck.check(kind, fields, pl, entry, get_rp_datetime().get("year"))
    entry["errors"], entry["warns"] = chk["errors"][:8], chk["warns"][:8]            # пригодятся в тексте отказа игроку
    tok = await db.arun(_put, entry)
    rows = []
    if not pl["error"]:
        if chk["errors"]:                                     # проверка не пройдена: основная кнопка — отказ
            rows.append([B("❌ Отклонить", callback_data=f"an:n:{tok}"), B("⚠️ Одобрить всё равно", callback_data=f"an:y:{tok}")])
        else:
            rows.append([B("✅ Одобрить", callback_data=f"an:y:{tok}"), B("❌ Отклонить", callback_data=f"an:n:{tok}")])
        if pl["can_new"]:
            rows.append([B("🆕 Как новую страну", callback_data=f"an:z:{tok}")])
    else:
        rows.append([B("❌ Отклонить", callback_data=f"an:n:{tok}")])
    await safe_reply(target, _summary(entry, pl, chk), reply_markup=M(rows))


# ---------------------------------------------------------------- применение

def _apply(entry: dict, as_new: bool):
    """Пишет в БД (через db.arun). Возвращает (код, название, ошибка)."""
    kind, f = entry["kind"], entry["fields"]
    pl = plan(kind, f)
    if pl["error"]:
        return None, None, pl["error"]
    if kind == "org":
        code, _, err = players.register_org(pl["label"])
        if err:
            return None, None, err
        label = ISO_RU.get(code, pl["label"])
    elif kind == "person":
        found = find_countries(f.get("citizen", ""))
        cap = anketacheck.parse_number(f.get("capital")) if f.get("capital") else None
        code, err = persons.register(pl["label"], f.get("role", ""), found[0] if found else "", entry["uid"], capital=cap,
                                     bio=f.get("bio", ""), extra={"goals": f.get("goals", ""), "ties": f.get("ties", ""), "age": f.get("age", "")})
        if err:
            return None, None, err
        label = ISO_RU.get(code, pl["label"])
    elif as_new or not pl["code"]:
        code = wb.register_country(f["name"].strip())
        db.set_setting("custom_countries", json.dumps(wb.custom_countries()))
        label = ISO_RU.get(code, f["name"])
    else:
        code, label = pl["code"], pl["label"]
    world.set_mycountry(entry["uid"], code)
    players._save_name(entry["uid"], (entry["username"], entry["full"]), True)
    profiles = world._load("profiles", {})
    profiles[code] = {"kind": kind, "f": f, "uid": entry["uid"], "flag_photo": entry.get("photo", ""),
                      "ts": int(time.time())}
    db.set_setting("profiles", json.dumps(profiles, ensure_ascii=False))
    return code, label, None


async def callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    if not is_staff(q.from_user.id):
        await q.answer("Только для админов.", show_alert=True)
        return
    p = (q.data or "").split(":")
    if len(p) < 3 or p[1] not in ("y", "n", "z"):
        await q.answer()
        return
    act, tok = p[1], p[2]
    entry = await db.arun(_take, tok)
    if not entry:
        await q.answer("Эта анкета уже обработана.", show_alert=True)
        try:
            await q.edit_message_reply_markup(None)
        except Exception:
            pass
        return
    admin = q.from_user.username and "@" + q.from_user.username or q.from_user.full_name
    bot = context.bot
    if act == "n":
        await q.answer("Отклонено")
        await edit_html(q, f"❌ Анкета <b>{esc(entry['nick'])}</b> отклонена ({esc(admin)}).")
        why = entry.get("errors") or entry.get("warns") or []
        text = ("❌ Анкета отклонена админом. Поправь её и отправь заново."
                + ("\n\n<b>Что не так:</b>\n" + "\n".join(f"• {esc(x)}" for x in why[:6]) if why else ""))
    else:
        code, label, err = await db.arun(_apply, entry, act == "z")
        if err:
            await q.answer("Не вышло", show_alert=True)
            await edit_html(q, f"⛔ Не получилось зачислить <b>{esc(entry['nick'])}</b>: {esc(err)}")
            return
        await q.answer("Одобрено")
        log.info("Анкета: %s одобрил %s → %s", q.from_user.id, entry["uid"], code)
        await edit_html(q, f"✅ Анкета <b>{esc(entry['nick'])}</b> одобрена ({esc(admin)}).\n"
                           f"Теперь он: <b>{esc(label)}</b>.")
        text = f"✅ Анкета одобрена! Ты — <b>{esc(label)}</b>. Открывай меню: /menu"
    try:
        await bot.send_message(entry["chat"], text, parse_mode="HTML", reply_to_message_id=entry["mid"])
    except Exception:
        try:
            await bot.send_message(entry["uid"], text, parse_mode="HTML")
        except Exception:
            pass                                   # не получилось уведомить — админ видит результат в сводке


# ---------------------------------------------------------------- карточка /card

def render_card(code: str):
    prof = world._load("profiles", {}).get(code)
    if not prof:
        return None
    lines = [f"🗂 <b>{esc(ISO_RU.get(code, code))}</b> · { {'country': 'государство', 'org': 'организация', 'person': 'персонаж'}[prof['kind']] }", ""]
    for key, label, _ in _fields(prof["kind"]):
        v = prof["f"].get(key)
        if v and key not in ("name", "yuz") and _filled(v):
            lines.append(f"• <b>{label}:</b> {esc(v)}")
    return "\n".join(lines), prof.get("flag_photo", "")


async def card_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    arg = " ".join(context.args or []).strip()
    code = None
    if arg:
        code = next((c for c, n in players.orgs().items() if n.lower() == arg.lower()), None)
        if not code:
            found = find_countries(arg)
            code = found[0] if found else None
    else:
        code = world.mycountry(user.id)
    if not code:
        await safe_reply(msg, "🤷 Не нашёл. Пример: <code>/card Россия</code> или просто <code>/card</code> — твоя.")
        return
    res = render_card(code)
    if not res:
        await safe_reply(msg, f"🗂 У «{esc(ISO_RU.get(code, code))}» нет анкеты.")
        return
    text, photo = res
    if photo and len(text) <= 1000:
        try:
            await msg.reply_photo(photo, caption=text, parse_mode="HTML")
            return
        except Exception:
            pass
    await safe_reply(msg, text)


async def checkanketa_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/checkanketa — любой игрок проверяет анкету заранее: ответом на сообщение с ней (или текст сразу после команды)."""
    msg, user = update.effective_message, update.effective_user
    src = msg.reply_to_message
    text = (src.text or src.caption or "") if src else ""
    if not text:
        raw = msg.text or msg.caption or ""
        text = raw.split(None, 1)[1] if len(raw.split(None, 1)) > 1 else ""
    author = src.from_user if (src and src.from_user and not src.from_user.is_bot) else user
    kind, fields = parse(text)
    if not kind:
        await safe_reply(msg, "↩️ Ответь командой <code>/checkanketa</code> на сообщение с анкетой (или вставь её текст после команды). "
                              "Бот проверит числа и данные, ничего не отправляя админам.")
        return
    entry = {"username": author.username or "", "uid": author.id}
    pl = plan(kind, fields)
    chk = await anketacheck.check(kind, fields, pl, entry, get_rp_datetime().get("year"))
    e, w, ok = chk["errors"], chk["warns"], chk["oks"]
    head = "⛔ Анкета не пройдёт проверку" if e else "⚠️ Есть замечания" if (w or pl["error"]) else "✅ Всё выглядит хорошо"
    lines = [f"🔎 <b>{head}</b>"] + ([f"⛔ {esc(pl['error'])}"] if pl["error"] else [])
    lines += [f"⛔ {esc(x)}" for x in e[:8]] + [f"⚠️ {esc(x)}" for x in w[:8]] + [f"✅ {esc(x)}" for x in ok[:4]]
    lines.append("\n<i>Это самопроверка: админу ничего не ушло. Отправь анкету в чат, админ ответит на неё командой /anketa.</i>")
    await safe_reply(msg, "\n".join(lines)[:3900])

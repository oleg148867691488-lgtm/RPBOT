"""
ANKETA.PY — анкеты игроков.

Админ отвечает командой /anketa на сообщение игрока с анкетой (текст или фото с подписью).
Бот разбирает анкету (шаблон «государство» или «организация»), показывает сводку с предупреждениями
и кнопками ✅ Одобрить / ❌ Отклонить. Подписи понимаются с номером/без, с двоеточием/тире/без него,
в том числе «1) государство», «1)государство: Дания», «Страна — Королевство Дания»; официальные формы
стран («Королевство Дания») сопоставляются с обычными названиями, а денежные поля
(ВВП, бюджет, капитал) понимаются в рублях/долларах/евро и пересчитываются по курсу.
"""
import html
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
from auth import is_staff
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
    ("transport", "Транспорт (% ВВП)",    ("транспорт", "инфраструктур")),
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
_YUZ = re.compile(r"\bюз", re.I)
_EMPTY = {"", "-", "—", "–", "?", "…", "..."}
_ORDER = {"country": ["name", "flag", "president", "vice_president", "pm", "capital", "ideology",

                      "gdp", "gdp_pc", "budget", "military_pct", "healthcare", "education", "transport",
                      "conscription", "nukes", "pop", "army", "reserve", "continent", "yuz"],
          "org": ["name", "flag", "leader", "hq", "type", "structure", "size", "functions", "methods",
                  "budget", "enemies", "yuz"],
          "person": ["name", "age", "citizen", "role", "bio", "capital", "ties", "goals", "yuz"]}
# --- терпимый разбор анкеты: подписи могут быть без пробела, без двоеточия и с синонимами ---
_NAME_LABELS = {
    "country": ("государство", "государства", "страна", "страны", "держава", "название",
                "название государства", "название страны", "наименование", "наименование государства",
                "официальное название"),
    "org": ("организация", "название", "название организации", "наименование",
            "наименование организации", "официальное название"),
    "person": ("имя", "фио", "полное имя", "имя персонажа", "персонаж", "название"),
}
_EXTRA_LABELS = {
    "country": {
        "флаг": "flag", "символика": "flag", "герб": "flag",
        "президент": "president", "глава государства": "president", "правитель": "president",
        "лидер": "president", "монарх": "president", "король": "president", "королева": "president",
        "вице президент": "vice_president", "заместитель президента": "vice_president",
        "премьер": "pm", "премьер министр": "pm", "глава правительства": "pm",
        "столица": "capital", "главный город": "capital",
        "идеология": "ideology", "политический строй": "ideology", "политический режим": "ideology",
        "форма правления": "ideology", "строй": "ideology", "режим": "ideology",
        "медицина": "healthcare", "здравоохранение": "healthcare",
        "образование": "education", "транспорт": "transport", "транспорт (% ввп)": "transport",
        "транспортная инфраструктура": "transport", "инфраструктура": "transport",
        "военные расходы": "military_pct", "военный бюджет": "military_pct",
        "оборонные расходы": "military_pct", "расходы на оборону": "military_pct", "оборона": "military_pct",
        "военнообязанность": "conscription", "призыв": "conscription", "воинская обязанность": "conscription",
        "ввп": "gdp", "валовой внутренний продукт": "gdp",
        "ввп на душу": "gdp_pc", "ввп на душу населения": "gdp_pc", "ввп на человека": "gdp_pc",
        "бюджет": "budget", "гос бюджет": "budget", "государственный бюджет": "budget",
        "ядерное оружие": "nukes", "ядерное": "nukes", "яо": "nukes", "атомное оружие": "nukes",
        "население": "pop", "численность населения": "pop", "жители": "pop",
        "армия": "army", "регулярная армия": "army", "вооруженные силы": "army",
        "вооружённые силы": "army", "резерв": "reserve", "резервы": "reserve",
        "континент": "continent", "часть света": "continent",
    },
    "org": {
        "организация": "name", "название организации": "name", "наименование организации": "name",
        "символика": "flag", "герб": "flag", "эмблема": "flag",
        "руководитель": "leader", "лидер": "leader", "глава": "leader", "директор": "leader",
        "командир": "leader", "глава организации": "leader",
        "штаб квартира": "hq", "штаб": "hq", "база": "hq", "резиденция": "hq",
        "тип": "type", "вид": "type", "структура": "structure", "состав": "structure",
        "численность": "size", "размер": "size", "функции": "functions", "цели": "functions",
        "задачи": "functions", "методы": "methods", "тактика": "methods",
        "бюджет": "budget", "противники": "enemies", "враги": "enemies",
    },
    "person": {
        "имя": "name", "фио": "name", "имя персонажа": "name", "персонаж": "name",
        "возраст": "age", "лет": "age", "гражданство": "citizen", "гражданская принадлежность": "citizen",
        "национальность": "citizen", "страна": "citizen", "подданство": "citizen",
        "профессия": "role", "должность": "role", "род занятий": "role", "занятие": "role",
        "биография": "bio", "история": "bio", "о себе": "bio",
        "капитал": "capital", "состояние": "capital", "ресурсы": "capital", "деньги": "capital",
        "связи": "ties", "влияние": "ties", "знакомства": "ties",
        "цели": "goals", "цель": "goals",
    },
}



def _fields(kind):
    """Поля в порядке анкеты (для вывода)."""
    table = {"country": COUNTRY_FIELDS, "org": ORG_FIELDS, "person": PERSON_FIELDS}[kind]
    return sorted(table, key=lambda r: _ORDER[kind].index(r[0]))
_FORM_WORDS = {
    "королевство", "королевства", "республика", "республики", "государство", "государства",
    "княжество", "герцогство", "султанат", "эмират", "федерация", "федеративная", "федеративный",
    "союз", "союзное", "содружество", "независимое", "независимая", "независимый",
    "демократическая", "народная", "исламская", "социалистическая", "арабская", "великое",
    "kingdom", "republic", "state", "principality", "federation", "commonwealth", "union",
    "united", "independent", "the", "of",
}
_COUNTRY_ALIASES = {
    "соединенное королевство": "GBR", "соединённое королевство": "GBR",
    "united kingdom": "GBR", "great britain": "GBR", "britain": "GBR",
    "королевство дания": "DNK", "kingdom of denmark": "DNK", "denmark": "DNK",
    "республика корея": "KOR", "republic of korea": "KOR", "korea": "KOR", "корея": "KOR",
    "кндр": "PRK", "северная корея": "PRK", "южная корея": "KOR",
    "чешская республика": "CZE", "czech republic": "CZE",
    "турецкая республика": "TUR", "turkish republic": "TUR",
    "итальянская республика": "ITA", "italian republic": "ITA",
    "французская республика": "FRA", "french republic": "FRA",
    "российская федерация": "RUS", "russian federation": "RUS",
    "соединенные штаты америки": "USA", "соединённые штаты америки": "USA",
    "united states of america": "USA", "united states": "USA",
    "китайская народная республика": "CHN", "people's republic of china": "CHN", "кнр": "CHN",
    "оаэ": "ARE", "эмираты": "ARE", "объединенные арабские эмираты": "ARE",
    "usa": "USA", "сша": "USA", "us": "USA", "uk": "GBR", "gb": "GBR",
    "russia": "RUS", "рф": "RUS", "rf": "RUS", "ru": "RUS",
    "uae": "ARE", "ksa": "SAU", "drc": "COD", "rok": "KOR", "dprk": "PRK",
    "королевство нидерландов": "NLD", "королевство бельгия": "BEL", "королевство испания": "ESP",
    "королевство швеция": "SWE", "королевство норвегия": "NOR", "королевство таиланд": "THA",
    "султанат оман": "OMN", "государство израиль": "ISR", "государство палестина": "PSE",
    "республика беларусь": "BLR", "республика казахстан": "KAZ", "республика узбекистан": "UZB",
    "республика молдова": "MDA", "республика армения": "ARM", "республика азербайджан": "AZE",
    "республика грузия": "GEO", "республика сербия": "SRB", "республика польша": "POL",
    "республика болгария": "BGR", "республика румыния": "ROU", "республика венгрия": "HUN",
    "республика греция": "GRC", "республика хорватия": "HRV", "республика словения": "SVN",
    "республика словакия": "SVK", "республика эстония": "EST", "республика латвия": "LVA",
    "республика литва": "LTU", "республика финляндия": "FIN", "республика индия": "IND",
    "республика индонезия": "IDN", "республика филиппины": "PHL", "королевство марокко": "MAR",
    "королевство саудовская аравия": "SAU", "королевство иордания": "JOR",
    "королевство камбоджа": "KHM", "королевство бутан": "BTN",
}
_TAG = re.compile(r"</?(?:b|strong|i|em|u|s|code|pre|a|blockquote|tg-spoiler)[^>]*>", re.I)
_SEP = re.compile(r"\s*(?::|：|=|\||—|–)\s*")
_DASH_SEP = re.compile(r"\s+-\s+")
_NUM_LEAD = re.compile(r"^\s*(?:(?:№|#|N)\s*)?\d{1,3}\s*(?:[.)\]:\-–—])?\s*", re.I)
_SYMBOL_LEAD = re.compile(r"^\s*(?:[^\w\s]+\s*)+")
_NEW_ITEM = re.compile(r"^\s*\d{1,3}\s*(?:\)|\.(?!\d)|:)\s*")


def _norm_label(s) -> str:
    s = str(s or "").lower().replace("ё", "е")
    s = re.sub(r"[^\w]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _table_kind(table) -> str:
    if table is COUNTRY_FIELDS:
        return "country"
    if table is ORG_FIELDS:
        return "org"
    return "person"


_LABEL_ALIASES, _LABEL_PREFIXES = {}, {}
for _kind, _table in (("country", COUNTRY_FIELDS), ("org", ORG_FIELDS), ("person", PERSON_FIELDS)):
    _d = {}
    for _key, _label, _marks in _table:
        _d[_norm_label(_label)] = _key
    for _n in _NAME_LABELS[_kind]:
        _d[_n] = "name"
    _d.update(_EXTRA_LABELS[_kind])
    _keys = {r[0] for r in _table}
    _LABEL_ALIASES[_kind] = {k: v for k, v in _d.items() if k and v in _keys}
    _LABEL_PREFIXES[_kind] = sorted(_LABEL_ALIASES[_kind], key=len, reverse=True)



def _match(label: str, table):
    low = _norm_label(label)
    if not low:
        return None
    kind = _table_kind(table)
    if low in _NAME_LABELS[kind]:
        return "name"
    if low in _LABEL_ALIASES[kind]:
        return _LABEL_ALIASES[kind][low]
    if _YUZ.search(low):
        return "yuz"
    for key, _, marks in table:
        if any(_norm_label(m) in low for m in marks):
            return key
    return None


def _clean_line(line) -> str:
    s = html.unescape(str(line or ""))
    s = _TAG.sub(" ", s)
    s = s.replace("\u00a0", " ").replace("\u200b", "").replace("\ufeff", "")
    s = _SYMBOL_LEAD.sub("", s)
    s = _NUM_LEAD.sub("", s)
    s = _SYMBOL_LEAD.sub("", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_value(line) -> str:
    s = html.unescape(str(line or ""))
    s = _TAG.sub(" ", s)
    s = s.replace("\u00a0", " ").replace("\u200b", "")
    s = re.sub(r"\s+", " ", s).strip()
    s = re.sub(r"^(?:[—–•·]\s*)+", "", s)
    s = re.sub(r"^(\*{1,3}|_{1,3})\s*", "", s)
    s = re.sub(r"\s*(\*{1,3}|_{1,3})$", "", s)
    return re.sub(r"^(\*{1,3}|_{1,3})(.*?)\1$", r"\2", s).strip()


def _label_text(s) -> str:
    s = re.sub(r"[*_`]+", " ", str(s or ""))
    s = s.strip(" \t.:：-—–|=")
    return re.sub(r"\s+", " ", s).strip()


def _camel_split(s: str) -> str:
    return re.sub(r"(?<=[а-яёa-z])(?=[А-ЯЁ])", " ", s)


def _exact_key(label: str, table):
    return _LABEL_ALIASES[_table_kind(table)].get(_norm_label(label))


def _prefix_key(clean: str, table):
    """Найти известную подпись в начале строки без двоеточия: «Государство Дания»."""
    kind = _table_kind(table)
    low = clean.lower().replace("ё", "е")
    for alias in _LABEL_PREFIXES[kind]:
        if not low.startswith(alias):
            continue
        if len(low) > len(alias) and low[len(alias)] not in " \t-—–:,.()[]«»*_/;":
            continue
        rest = clean[len(alias):].lstrip(" \t-—–:,.()[]«»*_/;")
        return _LABEL_ALIASES[kind][alias], rest, alias
    return None


def _parse_line(line, table):
    clean = _clean_line(line)
    if not clean:
        return None
    for pat in (_SEP, _DASH_SEP):
        m = pat.search(clean)
        if not m:
            continue
        label = _label_text(clean[:m.start()])
        key = _match(label, table)
        if key:
            return key, _clean_value(clean[m.end():]), label
    clean = _camel_split(clean)
    key = _exact_key(clean, table)
    if key:
        return key, "", clean
    got = _prefix_key(clean, table)
    if got:
        key, rest, label = got
        return key, _clean_value(rest), label
    return None


def _lines(text):
    text = re.sub(r"<br\s*/?>", "\n", str(text or ""), flags=re.I)
    for line in text.splitlines():
        # анкета может быть в одну строку: «1) Государство: Дания 2) Флаг: …»
        for part in re.split(r"(?=\s+\d{1,3}\s*[.)]\s+)", line):
            if part.strip():
                yield part


def _kind_of_label(label: str):
    low = _norm_label(label)
    if "организац" in low:
        return "org"
    if "государств" in low or "стран" in low or "держав" in low:
        return "country"
    if "имя" in low or "фио" in low or "персонаж" in low:
        return "person"
    return None


def _run(lines, table):
    out, cur, cur_cur, name_label = {}, None, "", ""
    for raw in lines:
        parsed = _parse_line(raw, table)
        if parsed:
            key, val, label = parsed
            try:
                lcur = anketacheck.currency_of(label) or ""
            except Exception:
                lcur = ""
            if val and lcur:
                try:
                    if not anketacheck.currency_of(val):
                        val = f"{val} {lcur}"          # «ВВП в рублях: 100 млрд» → валюта не теряется
                except Exception:
                    pass
            if key == "name" and not name_label:
                name_label = label
            if key not in out:
                out[key] = val
                cur, cur_cur = key, lcur
            elif not out.get(key) and val:
                out[key] = val
                cur, cur_cur = key, lcur
            else:
                cur, cur_cur = None, ""
            continue
        if cur:
            if _NEW_ITEM.match(raw) and (":" in raw or "：" in raw):
                cur, cur_cur = None, ""                          # это новый неизвестный пункт, не продолжение
                continue
            val = _clean_value(raw)
            if val:
                if cur_cur:
                    try:
                        if not anketacheck.currency_of(val):
                            val = f"{val} {cur_cur}"
                    except Exception:
                        pass
                out[cur] = (out[cur] + " " + val).strip()    # продолжение значения на след. строках
    return out, name_label


def parse(text: str):
    """(вид, {ключ: значение}) или (None, {}) если это не похоже на анкету."""
    lines = list(_lines(text))
    c, clabel = _run(lines, COUNTRY_FIELDS)
    o, olabel = _run(lines, ORG_FIELDS)
    pe, plabel = _run(lines, PERSON_FIELDS)
    kind = None
    labels = [label for label in (clabel, olabel, plabel) if label]
    # «Имя» важнее, чем «Страна» (в анкете персонажа это гражданство, а не название государства)
    for label in labels:
        if "организац" in _norm_label(label):
            kind = "org"
            break
    if kind is None:
        for label in labels:
            if _kind_of_label(label) == "person":
                kind = "person"
                break
    if kind is None:
        for label in labels:
            if _kind_of_label(label) == "country":
                kind = "country"
                break
    if kind is None:
        # если подпись нейтральная («Название») — смотрим, какие поля вообще нашлись
        unique = {
            "country": {"president", "capital", "pop", "army", "gdp", "budget", "continent", "nukes"},
            "org": {"leader", "hq", "type", "functions", "methods", "size"},
            "person": {"age", "citizen", "role", "bio", "ties", "goals"},
        }
        groups = {"country": c, "org": o, "person": pe}
        kind = max(groups, key=lambda k: len(groups[k]) + 3 * len(unique[k] & set(groups[k])))
    fields = {"country": c, "org": o, "person": pe}[kind]
    fields = {k: re.sub(r"\s+", " ", v).strip()[:FIELD_MAX] for k, v in fields.items()}
    if not fields.get("name") or len(fields) < 4:
        return None, {}
    return kind, fields


def _filled(v) -> bool:
    return (v or "").strip() not in _EMPTY
_COUNTRY_ALIASES_COMPACT = {_compact_k: _v for _compact_k, _v in
                            ((re.sub(r"[^\w]+", "", _k), _v) for _k, _v in _COUNTRY_ALIASES.items())}


def _country_key(name) -> str:
    s = html.unescape(str(name or ""))
    s = _TAG.sub(" ", s)
    s = _camel_split(s)
    s = s.lower().replace("ё", "е").replace("_", " ")
    s = re.sub(r"[^\w]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _compact(s: str) -> str:
    return re.sub(r"[^\w]+", "", s or "")


def _strip_country_form(key: str) -> str:
    words = [w for w in (key or "").split() if w]
    while words and words[0] in _FORM_WORDS:
        words.pop(0)
    while words and words[-1] in _FORM_WORDS:
        words.pop()
    return " ".join(words)


def _country_candidates(name):
    key = _country_key(name)
    out = []

    def add(value):
        if value and value not in out:
            out.append(value)

    add(key)
    add(_strip_country_form(key))
    # «королевстводания» / «республикакорея» — служебное слово слитно с названием
    for form in sorted(_FORM_WORDS, key=len, reverse=True):
        if key.startswith(form) and len(key) > len(form):
            tail = key[len(form):].strip()
            add(tail)
            add(_strip_country_form(tail))
    add(_compact(key))
    add(_compact(_strip_country_form(key)))
    return out


def _find_country_code(name):
    """ISO страны с учётом официальных форм, слитного написания и синонимов."""
    candidates = _country_candidates(name)
    for key in candidates:
        iso = _COUNTRY_ALIASES.get(key) or _COUNTRY_ALIASES_COMPACT.get(_compact(key))
        if iso:
            return iso
    for value in [name] + candidates:
        found = find_countries(value)
        if found:
            return found[0]
    return None


def _same_name(label: str, name: str, iso: str = None) -> bool:
    """«Королевство Дания» = «Дания»; «Новая Россия» — не «Россия»."""
    raw, lab = _country_key(name), _country_key(label)
    if not raw or not lab:
        return False
    if raw == lab:
        return True
    core = _strip_country_form(raw)
    lcore = _strip_country_form(lab)
    if (core and core == lab) or (core and core == lcore):
        return True
    if iso and (_COUNTRY_ALIASES.get(raw) == iso or _COUNTRY_ALIASES_COMPACT.get(_compact(raw)) == iso):
        return True
    # лишними могут быть только служебные слова: «Королевство», «Республика», «of»...
    return not [w for w in raw.split() if w not in lab.split() and w not in _FORM_WORDS]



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
    if not (2 <= len(name) <= 40) or not players._NAME_OK.match(name) or not re.search(r"[^\W\d_]", name):
        return "Название государства: 2–40 символов, только буквы/цифры/пробел и - . , ' « » ( ) № ! +"
    return None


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
    found = _find_country_code(name)
    if found:
        iso = found
        out.update(code=iso, label=ISO_RU.get(iso, iso), how="страна из списка")
        if not _same_name(ISO_RU.get(iso, ""), name, iso):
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
        await safe_reply(msg, "🤷 Не похоже на анкету. Подойдут, например: <code>1) Государство: Дания</code>, "
                              "<code>1. Страна — Дания</code> или <code>1) Государство</code> и значение следующей строкой. "
                              "Для организации — «Название организации», для персонажа — «Имя».")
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
        found = _find_country_code(f.get("citizen", ""))
        cap = anketacheck.money_usd(f.get("capital")) if f.get("capital") else None
        code, err = persons.register(pl["label"], f.get("role", ""), found or "", entry["uid"], capital=cap,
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
            if key in ("gdp", "gdp_pc", "budget", "capital"):
                try:
                    usd, info = anketacheck.parse_money(v)
                    if usd is not None and info.get("converted"):
                        v = f"{v} (≈${anketacheck.fmt(usd)})"
                except Exception:
                    pass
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

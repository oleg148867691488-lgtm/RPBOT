"""
SOCIETY.PY — законы, мобилизация и миграция страны из новостей.

Если в новости/факте сказано «Украина вводит мобилизацию 5%», бот запоминает это:
у страны растёт доступное войско, но падает экономика и начинается миграция.
Состояние хранится в настройках (Turso/SQLite) без новых таблиц.
"""
import json
import logging
import re
import time

import database as db
import world
from textutils import esc, shorten

log = logging.getLogger(__name__)

MOB_RE = re.compile(r"мобилизац|всеобщ\w* (?:призыв|мобилизац)|военное положени|военного положени|призыв\w* в арми|конскрипц", re.I)
MIG_RE = re.compile(r"беженц|эмиграц|миграц|выехали|переселен|уехали из страны", re.I)
LAW_RE = re.compile(r"закон\w*|запрет\w*|реформ\w*|указ\w*", re.I)

# Уровни мобилизации: (доля, эмодзи, название, подпись, эффект)
MOB_LEVELS = (
    (0.0, "🕊", "Мирное время", "призыва нет", "без штрафов"),
    (0.02, "🪖", "Ограниченная", "призыв 2%", "−1 стабильность · +2 напряжение"),
    (0.10, "🔥", "Всеобщая", "призыв 10%", "−4 стабильность · +8 напряжение · миграция"),
    (0.25, "💀", "Тотальная", "призыв 25%", "−10 стабильность · +20 напряжение · миграция"),
)

# Политики: key -> ((код, название, эффект, короткое описание), ...)
POLICY_TITLES = {"conscription": "Призыв", "economy": "Экономика", "order": "Порядок", "press": "Пресса"}
POLICIES = {
    "conscription": (
        ("volunteer", "Добровольческая", {}, "Армия комплектуется добровольцами."),
        ("limited", "Ограниченный призыв", {"stability": -1, "migration": 0.01}, "Небольшой призыв и резерв."),
        ("universal", "Всеобщая обязанность", {"stability": -3, "migration": 0.03, "tension": 2}, "Много людей в строю ценой общества."),
    ),
    "economy": (
        ("civil", "Гражданская", {}, "Обычная мирная экономика."),
        ("mixed", "Смешанная", {"stability": -1, "sec": 1}, "Часть заводов работает на оборону."),
        ("war", "Военная", {"stability": -3, "sec": 3, "tension": 4}, "Промышленность переведена на войну."),
        ("total", "Тотальная", {"stability": -6, "sec": 5, "tension": 8, "migration": 0.02}, "Всё подчинено фронту."),
    ),
    "order": (
        ("free", "Свободный", {}, "Обычные гражданские свободы."),
        ("restricted", "Ограничения", {"stability": 1, "sec": 2, "migration": -0.01}, "Комендантский час и проверки."),
        ("martial", "Военное положение", {"stability": -2, "sec": 5, "tension": 3}, "Власть у военных, порядок силой."),
    ),
    "press": (
        ("free", "Свободная", {}, "СМИ работают без ограничений."),
        ("censored", "Цензура", {"stability": 1, "tension": -1}, "Нежелательные темы закрываются."),
        ("state", "Государственная", {"stability": 2, "tension": 2, "sec": 1}, "Единая государственная повестка."),
    ),
}
DEFAULT_POLICIES = {"conscription": "volunteer", "economy": "civil", "order": "free", "press": "free"}

# Идеологии и доли ВВП, которые игрок может менять кнопками в /mycountry.
# Список сгруппирован по семьям: демократические/либеральные, левые, правые/авторитарные, прочие.
IDEOLOGIES = (
    # --- Базовые (первые 18 — в прежнем порядке, чтобы старые кнопки в чатах не сбивали выбор) ---
    ("Либеральная демократия", "Свобода, рынок и права человека."),
    ("Социал-демократия", "Социальные гарантии и смешанная экономика."),
    ("Консерватизм", "Традиции, порядок и стабильность."),
    ("Национализм", "Интересы нации и сильное государство."),
    ("Нацизм", "Крайне правая диктатура, культ вождя и государственная идеология."),
    ("Фашизм", "Корпоративное государство и сильная диктатура."),
    ("Коммунизм", "Общественная собственность и плановая экономика."),
    ("Сталинизм", "Однопартийная диктатура и форсированная индустриализация."),
    ("Социализм", "Социальная справедливость и госсектор."),
    ("Монархизм", "Власть монарха и преемственность."),
    ("Конституционная монархия", "Монарх ограничен конституцией и парламентом."),
    ("Абсолютная монархия", "Неограниченная власть монарха."),
    ("Авторитаризм", "Сильная власть и управляемая политика."),
    ("Военная диктатура", "Власть военных и жёсткий порядок."),
    ("Милитаризм", "Военное преобладание в политике и экономике."),
    ("Теократия", "Религиозные нормы в основе власти."),
    ("Либертарианство", "Минимальное государство и максимум свободы."),
    ("Экологизм", "Экология и устойчивое развитие."),
    # --- Демократические и либеральные ---
    ("Либерализм", "Классические свободы и частная собственность."),
    ("Неоконсерватизм", "Рынок, традиции и активная внешняя политика."),
    ("Национал-либерализм", "Национальные интересы и экономические свободы."),
    ("Христианская демократия", "Социальное учение церкви и умеренный центризм."),
    ("Республиканизм", "Гражданские добродетели и разделение властей."),
    ("Прогрессивизм", "Реформы, права меньшинств и социальные инновации."),
    ("Социал-либерализм", "Свобода личности и социальная поддержка."),
    ("Демократический социализм", "Социализм через выборы и гражданские свободы."),
    ("Пацифизм", "Отказ от войны и мирное решение споров."),
    # --- Левые ---
    ("Марксизм", "Классовая борьба и диктатура пролетариата."),
    ("Ленинизм", "Авангардная партия и государство рабочих."),
    ("Маоизм", "Крестьянская революция и народная война."),
    ("Троцкизм", "Мировая революция и интернационализм."),
    ("Титоизм", "Рыночный социализм и неприсоединение."),
    ("Экосоциализм", "Экология, равенство и общественный сектор."),
    ("Анархизм", "Упразднение государства и добровольные объединения."),
    # --- Правые и авторитарные ---
    ("Национал-консерватизм", "Суверенитет, традиции и приоритет нации."),
    ("Корпоративизм", "Государство, профсоюзы и корпорации вместе."),
    ("Империализм", "Экспансия и господство над другими странами."),
    ("Персональная диктатура", "Вся власть в руках одного лидера."),
    ("Олигархия", "Власть крупного капитала и элит."),
    ("Исламизм", "Политический ислам и законы шариата."),
    ("Панарабизм", "Объединение арабских народов и общая политика."),
    ("Панафриканизм", "Единство африканских народов и деколонизация."),
    # --- Прочие ---
    ("Технократия", "Власть учёных, инженеров и экспертов."),
    ("Меритократия", "Власть достойных по способностям."),
    ("Аграризм", "Опора на крестьянство и традиционную деревню."),
    ("Популизм", "Прямая связь лидера с народом против элит."),
    ("Изоляционизм", "Невмешательство и закрытые границы."),
)
# ключ профиля: (подпись, значение по умолчанию в % ВВП)
SPENDING = {
    "healthcare": ("🏥 Медицина", 5.0),
    "education": ("🎓 Образование", 4.0),
    "transport": ("🚚 Транспорт", 3.0),
}
SPENDING_MIN, SPENDING_MAX = 0.0, 30.0


def _current_year() -> int:
    try:
        from rptime import get_rp_datetime
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def historical_defaults(iso: str, year=None) -> dict:
    """Исторические идеология, политики и законы страны на год РП (значения по умолчанию)."""
    try:
        import histpolitics
        return histpolitics.defaults(iso, year if year is not None else _current_year())
    except Exception:
        return {"ideology": "", "policies": {}, "laws": []}


def _raw_profile_fields(iso: str) -> dict:
    prof = world._load("profiles", {}).get(iso) or {}
    if isinstance(prof, dict) and prof.get("kind") == "country":
        f = prof.get("f")
        return dict(f) if isinstance(f, dict) else {}
    return {}


def profile_fields(iso: str) -> dict:
    """Поля анкеты страны (идеология, военнообязанность, доли ВВП); пустые — исторические по умолчанию."""
    f = _raw_profile_fields(iso)
    d = historical_defaults(iso)
    if not str(f.get("ideology") or "").strip() and d.get("ideology"):
        f["ideology"] = d["ideology"]
    if not str(f.get("conscription") or "").strip():
        pol = (d.get("policies") or {}).get("conscription")
        item = _policy_level("conscription", pol)
        if item and item[1]:
            f["conscription"] = item[1]
    return f


def _base_policies(iso: str, st: dict = None) -> dict:
    base = dict(DEFAULT_POLICIES)
    d = historical_defaults(iso)
    base.update({k: v for k, v in (d.get("policies") or {}).items() if k in DEFAULT_POLICIES})
    base.update({k: v for k, v in ((st or {}).get("policies") or {}).items() if k in DEFAULT_POLICIES})
    return base


def profile_editable(iso: str) -> bool:
    """Можно ли менять анкету страны (не организацию/персонажа)."""
    prof = world._load("profiles", {}).get(iso) or {}
    return not isinstance(prof, dict) or not prof.get("kind") or prof.get("kind") == "country"


def _pct_value(raw, default: float) -> float:
    m = re.search(r"(\d+(?:[.,]\d+)?)", str(raw or ""))
    if not m:
        return float(default)
    try:
        return max(SPENDING_MIN, min(SPENDING_MAX, float(m.group(1).replace(",", "."))))
    except ValueError:
        return float(default)


def spending_from_fields(fields: dict, key: str) -> float:
    default = float((SPENDING.get(key) or ("", 0.0))[1])
    return _pct_value((fields or {}).get(key), default)


def spending_pct(iso: str, key: str) -> float:
    return spending_from_fields(profile_fields(iso), key)


def set_profile_field(iso: str, key: str, value: str):
    """Записать поле анкеты страны в settings.profiles. Вызывать через db.arun."""
    if not profile_editable(iso):
        return None
    profiles = world._load("profiles", {})
    if not isinstance(profiles, dict):
        profiles = {}
    rec = profiles.get(iso)
    if not isinstance(rec, dict):
        rec = {"kind": "country", "f": {}, "flag_photo": "", "ts": int(time.time())}
    else:
        rec = dict(rec)
        rec["f"] = dict(rec.get("f") or {})
    rec["kind"] = "country"
    rec["f"][key] = str(value)
    rec["ts"] = int(time.time())
    profiles[iso] = rec
    db.set_setting("profiles", json.dumps(profiles, ensure_ascii=False))
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass
    return rec["f"][key]


def set_spending(iso: str, key: str, value: float):
    """Установить долю ВВП на отрасль (0–30%). Возвращает новое значение или None."""
    if key not in SPENDING:
        return None
    try:
        val = float(value)
    except (TypeError, ValueError):
        return None
    val = round(max(SPENDING_MIN, min(SPENDING_MAX, val)), 1)
    txt = f"{val:g}%"
    if set_profile_field(iso, key, txt) is None:
        return None
    return val


def adjust_spending(iso: str, key: str, delta: float):
    """Изменить долю ВВП на отрасль на delta процентных пунктов."""
    if key not in SPENDING:
        return None
    return set_spending(iso, key, spending_pct(iso, key) + float(delta or 0))


_DEM_IDEOLOGIES = {
    "Либеральная демократия", "Либерализм", "Социал-демократия", "Социал-либерализм",
    "Демократический социализм", "Консерватизм", "Неоконсерватизм", "Национал-либерализм",
    "Христианская демократия", "Республиканизм", "Прогрессивизм", "Либертарианство",
    "Экологизм", "Конституционная монархия", "Пацифизм",
}
_LEFT_IDEOLOGIES = {
    "Коммунизм", "Сталинизм", "Социализм", "Марксизм", "Ленинизм", "Маоизм", "Троцкизм",
    "Титоизм", "Экосоциализм", "Анархизм",
}
_RIGHT_IDEOLOGIES = {
    "Национализм", "Национал-консерватизм", "Нацизм", "Фашизм", "Корпоративизм", "Империализм",
    "Авторитаризм", "Военная диктатура", "Милитаризм", "Персональная диктатура", "Олигархия",
    "Монархизм", "Абсолютная монархия", "Теократия", "Исламизм", "Панарабизм", "Панафриканизм",
}
_DEM_WORDS = ("демократ", "либерал", "консерват", "республик", "эколог", "прогресс",
              "христианск", "пациф", "парламент", "социал-демокр")
_LEFT_WORDS = ("коммун", "маркс", "ленин", "сталин", "мао", "троцк", "тито", "социал", "анарх", "лев")
_RIGHT_WORDS = ("наци", "фаш", "монарх", "диктат", "авторит", "милитар", "импер", "теократ",
                "ислам", "корпорат", "олигарх", "национал", "прав", "клерик", "араб", "африк")


def _ideo_family(name: str) -> str:
    n = str(name or "").strip()
    low = n.lower()
    if n in _DEM_IDEOLOGIES:
        return "dem"
    if n in _LEFT_IDEOLOGIES:
        return "left"
    if n in _RIGHT_IDEOLOGIES:
        return "right"
    # Своя/нестандартная идеология из анкеты — определяем семью по ключевым словам.
    if any(w in low for w in _DEM_WORDS):
        return "dem"
    if any(w in low for w in _LEFT_WORDS):
        return "left"
    if any(w in low for w in _RIGHT_WORDS):
        return "right"
    return "other"


def _ideo_severity(old: str, new: str) -> float:
    old, new = str(old or "").strip(), str(new or "").strip()
    if not old or not new or old == new:
        return 0.0
    fo, fn = _ideo_family(old), _ideo_family(new)
    if fo == fn:
        return 0.45
    if (fo == "dem" and fn in ("left", "right")) or (fn == "dem" and fo in ("left", "right")):
        return 1.0
    if {fo, fn} == {"left", "right"}:
        return 0.95
    return 0.7


def set_ideology(iso: str, name: str):
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:80]
    if not name:
        return None
    old = str(profile_fields(iso).get("ideology") or "").strip()
    saved = set_profile_field(iso, "ideology", name)
    if saved is None:
        return None
    if not old or old == name:
        return saved
    sev = _ideo_severity(old, name)
    if sev <= 0:
        return saved
    data = load()
    st = data.get(iso, {}) or {}
    policies = _base_policies(iso, st)
    prev = st.get("ideology_change") if isinstance(st.get("ideology_change"), dict) else {}
    returning = bool(prev and prev.get("from") == name)
    if returning:
        sev_eff = min(sev, 0.5)
        unrest = min(25.0, max(0.0, float(prev.get("unrest") or 0) - 25.0))
    else:
        sev_eff = sev
        unrest = min(100.0, float(prev.get("unrest") or 0) + 25.0 + 35.0 * sev)
    stab_hit = -int(round(12 + 16 * sev_eff))
    tens_hit = int(round(8 + 12 * sev_eff))
    sec_hit = -int(round(3 + 5 * sev_eff))
    laws = [x for x in (st.get("laws") or []) if not str(x).startswith("Смена идеологии:")]
    laws.append(f"Смена идеологии: {old} → {name}")
    if not returning and "волнения после смены идеологии" not in laws:
        laws.append("волнения после смены идеологии")
    st.update({
        "laws": laws[-8:], "policies": policies,
        "ideology_change": {"from": old, "to": name, "year": _current_year(),
                            "ts": time.time(), "last_ts": time.time(),
                            "severity": round(sev_eff, 2), "unrest": round(unrest, 1),
                            "uprisings": int(prev.get("uprisings") or 0)},
        "updated": time.time(),
    })
    data[iso] = st
    db.set_setting("society", json.dumps(data, ensure_ascii=False))
    _run_manual_effect(iso, {"stability": stab_hit, "tension": tens_hit, "sec": sec_hit})
    try:
        from worldbank import ISO_RU
        nm = ISO_RU.get(iso, iso)
        text = (f"В {nm} объявлена смена идеологии: «{old}» → «{name}». "
                "Общество расколото: начались волнения; если не стабилизировать обстановку, возможно восстание.")
        y = _current_year()
        db.add_world_event("society", iso, 4, text, y, None)
        db.add_fact(f"world_{nm.lower()}", text, 0, "rp_society", y)
    except Exception:
        log.debug("Не удалось записать новость о смене идеологии", exc_info=True)
    return saved


def ideology_change_info(iso: str, state: dict = None) -> dict:
    """Текущее состояние нестабильности после смены идеологии (или None)."""
    st = (state or load()).get(iso, {}) or {}
    rec = st.get("ideology_change")
    return dict(rec) if isinstance(rec, dict) else None


def ease_unrest(iso: str, amount: float = 15, reason: str = ""):
    """Снизить волнения после смены идеологии (действия /action, порядок, пропаганда)."""
    data = load()
    st = data.get(iso, {}) or {}
    rec = st.get("ideology_change")
    if not isinstance(rec, dict):
        return None
    before = float(rec.get("unrest") or 0)
    after = max(0.0, round(before - max(0.0, float(amount or 0)), 1))
    if abs(after - before) < 0.05:
        return None
    rec["unrest"] = after
    rec["last_ts"] = time.time()
    st["ideology_change"] = rec
    st["updated"] = time.time()
    data[iso] = st
    db.set_setting("society", json.dumps(data, ensure_ascii=False))
    return {"before": before, "after": after}


def ideology_options(iso: str):
    """Список идеологий для кнопок; если у страны своя — показываем её первой."""
    opts = list(IDEOLOGIES)
    current = str(profile_fields(iso).get("ideology") or "").strip()
    if current and current not in {x[0] for x in opts}:
        opts.insert(0, (current, "Текущая идеология страны."))
    return opts



def load() -> dict:
    raw = world._load("society", {})
    return raw if isinstance(raw, dict) else {}


def get(iso: str, state: dict = None) -> dict:
    st = (state or load()).get(iso, {}) or {}
    defaults = historical_defaults(iso)
    policies = _base_policies(iso, st)
    stored_ideo = str(_raw_profile_fields(iso).get("ideology") or "").strip()
    default_laws = defaults.get("laws") or []
    if stored_ideo and stored_ideo != str(defaults.get("ideology") or ""):
        default_laws = []                              # игрок сменил идеологию — исторические законы не навязываем
    laws = []
    for law in list(default_laws) + list(st.get("laws") or []):
        law = str(law or "").strip()
        if law and law not in laws:
            laws.append(law)
    rec = st.get("ideology_change") if isinstance(st.get("ideology_change"), dict) else {}
    return {"mobilization": float(st.get("mobilization") or 0),
            "migration": float(st.get("migration") or 0),
            "laws": laws[-8:],
            "policies": policies,
            "unrest": round(float(rec.get("unrest") or 0), 1),
            "ideology_change": dict(rec) if rec else None,
            "updated": st.get("updated") or 0}


def _mob_level(value: float):
    for item in MOB_LEVELS:
        if abs(float(item[0]) - float(value or 0)) < 1e-6:
            return item
    return min(MOB_LEVELS, key=lambda x: abs(float(x[0]) - float(value or 0)))


def _policy_level(key: str, code: str = None):
    levels = POLICIES.get(key) or ()
    for item in levels:
        if code is None or item[0] == code:
            return item
    return levels[0] if levels else None


def _policy_effect(key: str, code: str = None) -> dict:
    item = _policy_level(key, code)
    return dict(item[2] or {}) if item else {}


def _run_manual_effect(iso: str, effect: dict):
    """Применить разницу эффектов к государству. Вызывать через db.arun."""
    effect = effect or {}
    stab = int(effect.get("stability") or 0)
    tens = int(effect.get("tension") or 0)
    sec = int(effect.get("sec") or 0)
    if stab or tens:
        db.bump_state(iso, stab, tens, 0)
    if sec:
        cs = world.cstate(iso)
        cs["sec"] = max(world.CAPS["sec"][0], min(world.CAPS["sec"][1], cs["sec"] + sec))
        world.save_cstate(iso, cs)
    if tens:
        t = world.tension()
        world.bump(t, iso, tens)
        world.save_tension(t)
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass


def set_mobilization(iso: str, value: float) -> dict:
    """Вручную установить уровень мобилизации. Вызывать через db.arun."""
    valid = {round(float(x[0]), 4) for x in MOB_LEVELS}
    value = round(float(value or 0), 4)
    if value not in valid:
        return get(iso)
    data = load()
    st = data.get(iso, {}) or {}
    old = float(st.get("mobilization") or 0)
    if abs(old - value) < 1e-6:
        return get(iso, data)
    policies = _base_policies(iso, st)
    laws = list(st.get("laws") or [])
    law = f"мобилизация {value * 100:.0f}%"
    laws = [x for x in laws if not str(x).startswith("мобилизация ")]
    laws.append(law)
    mig = float(st.get("migration") or 0)
    delta = value - old
    mig = min(0.25, max(0.0, mig + max(0.0, delta) * 0.25))
    st.update({"mobilization": value, "migration": round(mig, 4), "laws": laws[-8:],
               "policies": policies, "updated": time.time()})
    data[iso] = st
    db.set_setting("society", json.dumps(data, ensure_ascii=False))
    _run_manual_effect(iso, {"stability": -int(delta * 40), "tension": int(delta * 80)})
    return get(iso, data)


def set_policy(iso: str, key: str, code: str) -> dict:
    """Вручную переключить закон/политику. Вызывать через db.arun."""
    if key not in POLICIES or not any(x[0] == code for x in POLICIES[key]):
        return get(iso)
    data = load()
    st = data.get(iso, {}) or {}
    policies = _base_policies(iso, st)
    old_code = policies.get(key) or DEFAULT_POLICIES[key]
    if old_code == code:
        return get(iso, data)
    old_eff = _policy_effect(key, old_code)
    new_eff = _policy_effect(key, code)
    delta = {}
    for name in set(old_eff) | set(new_eff):
        delta[name] = float(new_eff.get(name) or 0) - float(old_eff.get(name) or 0)
    policies[key] = code
    laws = [x for x in (st.get("laws") or []) if not str(x).startswith(f"{POLICY_TITLES[key]}:")]
    laws.append(f"{POLICY_TITLES[key]}: {_policy_level(key, code)[1]}")
    mig = float(st.get("migration") or 0) + float(delta.get("migration") or 0)
    st.update({"migration": round(min(0.25, max(0.0, mig)), 4), "laws": laws[-8:],
               "policies": policies, "updated": time.time()})
    data[iso] = st
    db.set_setting("society", json.dumps(data, ensure_ascii=False))
    _run_manual_effect(iso, {k: v for k, v in delta.items() if k == "stability" or k == "tension" or k == "sec"})
    if (key == "order" and code == "martial") or (key == "press" and code in ("state", "censored")):
        try:
            ease_unrest(iso, 8)
        except Exception:
            log.debug("Не удалось снизить волнения политикой", exc_info=True)
    return get(iso, data)



def _pct(text: str, near: str = ""):
    text = text or ""
    pats = []
    if near:
        pats += [rf"(?:{near})[^%]{{0,70}}?(\d{{1,2}}(?:[.,]\d+)?)\s*%",
                 rf"(\d{{1,2}}(?:[.,]\d+)?)\s*%[^.,%\n]{{0,30}}?(?:{near})"]
    pats.append(r"(\d{1,2}(?:[.,]\d+)?)\s*%")
    for p in pats:
        m = re.search(p, text, re.I)
        if m:
            try:
                return max(0.0, min(30.0, float(m.group(1).replace(",", ".")))) / 100
            except ValueError:
                pass
    return 0.0


def observe(iso: str, text: str) -> dict:
    """Разобрать новость и обновить законы/мобилизацию/миграцию. Вызывать через db.arun."""
    if not iso or not text:
        return {}
    data = load()
    st = data.get(iso, {}) or {}
    mob = float(st.get("mobilization") or 0)
    mig = float(st.get("migration") or 0)
    laws = list(st.get("laws") or [])
    changed = False
    if MOB_RE.search(text):
        p = _pct(text, r"мобилизац\w*")
        if not p:
            p = 0.10 if re.search(r"всеобщ", text, re.I) else 0.02
        mob = max(mob, min(0.25, p))
        law = f"мобилизация {mob * 100:.0f}%"
        if law not in laws:
            laws.append(law)
            mig = min(0.25, mig + mob * 0.08)      # часть людей уезжает
        if re.search(r"военн\w* положени", text, re.I) and "военное положение" not in laws:
            laws.append("военное положение")
        changed = True
    if MIG_RE.search(text):
        p = _pct(text, r"беженц\w*|эмиграц\w*|миграц\w*")
        mig = min(0.25, max(mig, p or mig + 0.01))
        law = "миграционный кризис"
        if law not in laws:
            laws.append(law)
        changed = True
    if LAW_RE.search(text) and not MOB_RE.search(text):
        law = shorten(re.sub(r"\s+", " ", text).strip(), 90)
        if law and law not in laws:
            laws.append(law)
            changed = True
    if not changed:
        return {}
    data[iso] = {"mobilization": round(mob, 4), "migration": round(mig, 4), "laws": laws[-8:],
                 "policies": st.get("policies") or {}, "updated": time.time()}
    db.set_setting("society", json.dumps(data, ensure_ascii=False))
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass
    return data[iso]


def text_for(iso: str, state: dict = None) -> str:
    s = get(iso, state)
    if not s["mobilization"] and not s["migration"] and not s["laws"]:
        return "без особых законов и мобилизации"
    parts = [f"мобилизация {s['mobilization'] * 100:.0f}%", f"миграция {s['migration'] * 100:.1f}%"]
    if s.get("policies"):
        parts.append("политики: " + ", ".join(f"{POLICY_TITLES[k]} — {_policy_level(k, v)[1]}"
                                              for k, v in s["policies"].items() if _policy_level(k, v)))
    if s.get("unrest", 0) > 0:
        parts.append(f"волнения {s['unrest']:.0f}/100 после смены идеологии")
    if s["laws"]:
        parts.append("законы: " + "; ".join(s["laws"][-3:]))
    return ", ".join(parts)


async def auto_observe(tags, text: str):
    """Если факт/новость меняет законы или мобилизацию — сохранить по стране из тегов."""
    if not text or not (MOB_RE.search(text) or MIG_RE.search(text) or LAW_RE.search(text)):
        return
    from worldbank import find_countries
    iso = next((i for tag in tags for i in find_countries(tag)), None) or next(iter(find_countries(text)), None)
    if iso:
        await db.arun(observe, iso, text)


def _ideology_tick_sync() -> list:
    """Рост/спад волнений после смены идеологии и восстания. Вызывать через db.arun."""
    data = load()
    now = time.time()
    out, changed = [], False
    for iso, st in list(data.items()):
        if not isinstance(st, dict):
            continue
        rec = st.get("ideology_change")
        if not isinstance(rec, dict):
            continue
        last = float(rec.get("last_ts") or rec.get("ts") or now)
        hours = max(0.0, min(4.0, (now - last) / 3600.0))
        rec["last_ts"] = now
        try:
            stab = int(db.get_state(iso).get("stability", 60) or 60)
        except Exception:
            stab = 60
        sev = max(0.2, min(1.5, float(rec.get("severity") or 0.6)))
        pol = st.get("policies") if isinstance(st.get("policies"), dict) else {}
        if stab < 35:
            rate = 14.0 * sev
        elif stab < 50:
            rate = 9.0 * sev
        elif stab < 60:
            rate = 4.0 * sev
        else:
            rate = -4.0
        if pol.get("order") == "martial":
            rate *= 0.45
        if pol.get("press") in ("state", "censored"):
            rate *= 0.75
        unrest = max(0.0, min(100.0, float(rec.get("unrest") or 0) + rate * hours))
        rec["unrest"] = round(unrest, 1)
        changed = True
        if unrest >= 100.0:
            n = int(rec.get("uprisings") or 0) + 1
            rec["uprisings"] = n
            rec["last_revolt"] = now
            rec["unrest"] = 40.0
            try:
                db.bump_state(iso, -25 if n == 1 else -35, 15, -8)
            except Exception:
                log.debug("Не удалось применить последствия восстания", exc_info=True)
            reverted = False
            if n >= 2 and rec.get("from") and rec.get("from") != rec.get("to"):
                try:
                    set_profile_field(iso, "ideology", rec["from"])
                    rec["reverted_to"] = rec["from"]
                    rec["unrest"] = 20.0
                    reverted = True
                except Exception:
                    log.exception("Не удалось вернуть прежнюю идеологию после восстания")
            laws = list(st.get("laws") or [])
            if "восстание против смены идеологии" not in laws:
                laws.append("восстание против смены идеологии")
            st["laws"] = laws[-8:]
            out.append({"iso": iso, "from": str(rec.get("from") or ""),
                        "to": str(rec.get("to") or ""), "n": n, "reverted": reverted,
                        "unrest": round(float(rec.get("unrest") or 0), 1)})
        if rec["unrest"] <= 0.0 and now - float(rec.get("ts") or now) > 12 * 3600:
            st.pop("ideology_change", None)
        data[iso] = st
    if changed:
        db.set_setting("society", json.dumps(data, ensure_ascii=False))
        try:
            import economy
            economy.invalidate()
        except Exception:
            pass
    return out


async def _publish_revolt(bot, ev: dict):
    try:
        from worldbank import ISO_RU
        from rptime import get_rp_datetime
        nm = ISO_RU.get(ev.get("iso"), ev.get("iso"))
        if ev.get("reverted"):
            text = (f"В {nm} вспыхнуло восстание против смены идеологии. Режим не удержался: "
                    f"страна вернулась к прежней идеологии «{ev.get('from') or '—'}».")
        else:
            text = (f"В {nm} вспыхнуло массовое восстание против навязанной идеологии "
                    f"«{ev.get('to') or '—'}»: власть теряет контроль над улицами, возможны новые волнения.")
        rp = get_rp_datetime()
        try:
            await db.arun(db.add_world_event, "revolt", ev.get("iso"), 5, text, rp.get("year"), None)
            await db.arun(db.add_fact, f"world_{str(nm).lower()}", text, 0, "rp_society", rp.get("year"))
        except Exception:
            log.debug("Не удалось сохранить событие восстания", exc_info=True)
        try:
            import events
            await events.publish(bot, f"🔥 <b>ВОССТАНИЕ · {esc(str(nm))}</b>\n{esc(text)}", notify_kind="war")
        except Exception:
            log.debug("Не удалось опубликовать восстание", exc_info=True)
    except Exception:
        log.exception("Не удалось обработать восстание")


async def ideology_tick(bot):
    """Из events.tick: волнения после смены идеологии и восстания, если ничего не делать."""
    try:
        events = await db.arun(_ideology_tick_sync)
        for ev in events or []:
            await _publish_revolt(bot, ev)
    except Exception:
        log.exception("Тик идеологической нестабильности не удался")


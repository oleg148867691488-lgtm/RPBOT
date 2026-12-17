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
from textutils import shorten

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
IDEOLOGIES = (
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
    """Поля анкеты страны (для идеологии и долей ВВП); идеология по умолчанию — историческая."""
    f = _raw_profile_fields(iso)
    if not str(f.get("ideology") or "").strip():
        d = historical_defaults(iso)
        if d.get("ideology"):
            f["ideology"] = d["ideology"]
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


def set_ideology(iso: str, name: str):
    name = re.sub(r"\s+", " ", str(name or "")).strip()[:80]
    return set_profile_field(iso, "ideology", name) if name else None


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
    return {"mobilization": float(st.get("mobilization") or 0),
            "migration": float(st.get("migration") or 0),
            "laws": laws[-8:],
            "policies": policies,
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


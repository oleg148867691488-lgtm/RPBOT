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



def load() -> dict:
    raw = world._load("society", {})
    return raw if isinstance(raw, dict) else {}


def get(iso: str, state: dict = None) -> dict:
    st = (state or load()).get(iso, {}) or {}
    policies = dict(DEFAULT_POLICIES)
    policies.update({k: v for k, v in (st.get("policies") or {}).items() if k in DEFAULT_POLICIES})
    return {"mobilization": float(st.get("mobilization") or 0),
            "migration": float(st.get("migration") or 0),
            "laws": list(st.get("laws") or [])[-8:],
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
    policies = dict(DEFAULT_POLICIES)
    policies.update({k: v for k, v in (st.get("policies") or {}).items() if k in DEFAULT_POLICIES})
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
    policies = dict(DEFAULT_POLICIES)
    policies.update({k: v for k, v in (st.get("policies") or {}).items() if k in DEFAULT_POLICIES})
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


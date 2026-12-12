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


def load() -> dict:
    raw = world._load("society", {})
    return raw if isinstance(raw, dict) else {}


def get(iso: str, state: dict = None) -> dict:
    st = (state or load()).get(iso, {}) or {}
    return {"mobilization": float(st.get("mobilization") or 0),
            "migration": float(st.get("migration") or 0),
            "laws": list(st.get("laws") or [])[-8:],
            "updated": st.get("updated") or 0}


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
                 "updated": time.time()}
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


"""
RANKING.PY — топ стран: реальные данные Всемирного банка + то, что случилось в РП-мире.

Источники, у каждого свой значок в строке топа:
  (без значка) 🌍 Всемирный банк на нужный год — основа;
  🧮 РП-модель (economy.py): ВВП, население, армия, военные расходы, бюджет и госдолг
     считаются от базы World Bank на стартовый год с учётом событий, решений, войн и напряжённости;
  📝 анкета игрока (население, ВВП, ВВП на душу, армия) — запасной источник, если банк не дал данных;
  📊 Maddison Project / OWID — реальные исторические ВВП, ВВП на душу и население до 1960 года;
  ⚔️ вердикты войн: текущая численность армий (после потерь и подкреплений), накопленные потери.
Для «потерь в войнах» своего реального аналога у банка нет — этот рейтинг строится только по вердиктам.
"""
import json
import logging

import database as db
import economy
import world
from worldbank import ISO_RU, fetch_top

log = logging.getLogger(__name__)

LOSSES = "RP.LOSSES"             # служебный код метрики: потери в войнах
ARMY = "MS.MIL.TOTL.P1"          # численность вооружённых сил (Всемирный банк)
BUDGET = economy.BUDGET          # РП-бюджет за год
DEBT = economy.DEBT              # РП-госдолг
DEBT_PCT = economy.DEBT_PCT      # РП-госдолг к ВВП
MARK = {"wb": "", "anketa": " 📝", "war": " ⚔️", "rp": " 🧮", "hist": " 📊"}
LEGEND = {"anketa": "📝 данные из анкеты игрока", "war": "⚔️ по вердиктам войн",
          "rp": "🧮 РП-модель: база World Bank + события, действия и войны",
          "hist": "📊 Maddison Project / OWID — исторические данные до 1960 (ВВП в ППС 2011$)"}


# ---------------------------------------------------------------- накопленные потери (пишет wars.run_verdict)

def record_losses(by_country: dict):
    """Накапливает потери стран по вердиктам: {iso: {killed, wounded, captured}} (вызывать через db.arun)."""
    raw = world._load("war_losses", {})
    raw = raw if isinstance(raw, dict) else {}
    for iso, l in by_country.items():
        cur = raw.setdefault(iso, {"killed": 0, "wounded": 0, "captured": 0, "turns": 0})
        for k in ("killed", "wounded", "captured"):
            cur[k] = int(cur.get(k, 0)) + int(l.get(k) or 0)
        cur["turns"] = int(cur.get("turns", 0)) + 1
    db.set_setting("war_losses", json.dumps(raw, ensure_ascii=False))


def revert_losses(by_country: dict):
    """Откатывает накопленные потери последнего вердикта (для отката войны)."""
    raw = world._load("war_losses", {})
    raw = raw if isinstance(raw, dict) else {}
    for iso, l in (by_country or {}).items():
        cur = raw.get(iso)
        if not isinstance(cur, dict):
            continue
        for k in ("killed", "wounded", "captured"):
            cur[k] = max(0, int(cur.get(k, 0)) - int((l or {}).get(k) or 0))
        cur["turns"] = max(0, int(cur.get("turns", 0)) - 1)
        if not any(int(cur.get(k, 0) or 0) for k in ("killed", "wounded", "captured")) and not int(cur.get("turns", 0)):
            raw.pop(iso, None)
    db.set_setting("war_losses", json.dumps(raw, ensure_ascii=False))


def losses() -> dict:
    raw = world._load("war_losses", {})
    return raw if isinstance(raw, dict) else {}


def war_forces() -> dict:
    """Текущая численность армии страны по последнему вердикту войны, где она участвует: {iso: число}."""
    best = {}
    try:
        rows = db.execute("SELECT a, b, fnum, last_verdict FROM war_state")
    except Exception:
        log.exception("Не удалось прочитать силы сторон из war_state")
        return {}
    for r in rows:
        try:
            fn = json.loads(r["fnum"] or "{}")
        except (ValueError, TypeError):
            continue
        ts = float(r.get("last_verdict") or 0)
        for side, iso in (("A", r["a"]), ("B", r["b"])):
            n = fn.get(side)
            if iso and isinstance(n, (int, float)) and n > 0 and ts >= best.get(iso, (0, 0))[1]:
                best[iso] = (int(n), ts)
    return {iso: v[0] for iso, v in best.items()}


def profile_values() -> dict:
    """Числа из одобренных анкет государств: {iso: {gdp, gdp_pc, pop, army}} (организации и персонажи в топ стран не входят)."""
    from anketacheck import parse_number, parse_money
    out = {}
    for code, prof in world._load("profiles", {}).items():
        if not isinstance(prof, dict) or prof.get("kind") != "country":
            continue
        f, vals = prof.get("f") or {}, {}
        for key in ("gdp", "gdp_pc", "pop", "army"):
            if not f.get(key):
                continue
            if key in ("gdp", "gdp_pc"):
                v = parse_money(f.get(key))[0]          # рубли/евро/кроны → текущий РП-курс в $
            else:
                v = parse_number(f.get(key))
            if v and v > 0:
                vals[key] = v
        if vals:
            out[code] = vals
    return out


# ---------------------------------------------------------------- сборка топа

def _name(iso: str, fallback: str = "") -> str:
    return ISO_RU.get(iso) or fallback or iso


async def build_top(code: str, year: int, count: int):
    """(строки, год данных). Строка: {'iso','name','value','src'}; src — wb | anketa | war | rp | hist."""
    if int(year) < 1960 and code != LOSSES:
        import historybase
        if historybase.hist_supported(code):
            return historybase.hist_top_rows(code, year, count), int(year)
        return [], int(year)
    if code in economy.DYNAMIC_CODES:
        return await economy.build_top(code, year, count)
    pool = max(count * 4, 40)
    base, used = ([], year) if code == LOSSES else await fetch_top(code, year, pool)
    vals = {}
    for r in base:
        iso = r.get("countryiso3code")
        if iso:
            vals[iso] = {"name": _name(iso, r["country"]["value"]), "value": float(r["value"]), "src": "wb"}
    prof, los = profile_values(), losses()

    def put(iso, value, src):
        if value and value > 0:
            vals[iso] = {"name": _name(iso, vals.get(iso, {}).get("name", "")), "value": float(value), "src": src}

    if code == "NY.GDP.MKTP.CD":
        for iso, p in prof.items():
            put(iso, p.get("gdp"), "anketa")
    elif code == "NY.GDP.PCAP.CD":
        for iso, p in prof.items():
            put(iso, p.get("gdp_pc") or (p["gdp"] / p["pop"] if p.get("gdp") and p.get("pop") else None), "anketa")
    elif code == "SP.POP.TOTL":
        for iso, p in prof.items():
            put(iso, p.get("pop"), "anketa")
        for iso, l in los.items():                        # погибшие в войнах вычитаются из населения
            k = int(l.get("killed", 0))
            if k and iso in vals:
                vals[iso]["value"] = max(0.0, vals[iso]["value"] - k)
                vals[iso]["src"] = "war"
    elif code == ARMY:
        for iso, p in prof.items():
            put(iso, p.get("army"), "anketa")
        for iso, n in war_forces().items():               # последний вердикт важнее анкеты и банка
            put(iso, n, "war")
    elif code == LOSSES:
        for iso, l in los.items():
            put(iso, int(l.get("killed", 0)) + int(l.get("wounded", 0)) + int(l.get("captured", 0)), "war")
    # аннексированные территории входят в показатель победителя, а не отдельной строкой
    for loser, winner in world.annexed_map().items():
        if not loser or not winner or loser == winner:
            continue
        if loser in vals:
            lv = vals.pop(loser)
            if winner:
                w = vals.setdefault(winner, {"name": _name(winner), "value": 0.0, "src": "rp"})
                w["value"] = float(w.get("value") or 0) + float(lv.get("value") or 0)
                w["src"] = "rp" if w.get("src") in ("rp", "wb") else w.get("src", "rp")
    rows = [{"iso": iso, **v} for iso, v in vals.items()]
    rows.sort(key=lambda r: r["value"], reverse=True)
    return rows[:count], used


def legend(rows: list) -> str:
    srcs = {r["src"] for r in rows}
    parts = ["🌍 Всемирный банк"] if "wb" in srcs else []
    parts += [text for key, text in LEGEND.items() if key in srcs]
    return " · ".join(parts)

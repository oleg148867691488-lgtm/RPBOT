"""
HISTALLIES.PY — исторические союзы по годам РП.

Реестр союзов (settings.alliances) и военные блоки (settings.blocs) должны
соответствовать эпохе: в 1937 году не может быть союза Британии с Германией
или Азербайджаном (которого тогда не существовало). Здесь хранится каталог
реальных союзов и синхронизация при /year, смене года и вайпе.
"""
import json
import logging

import database as db
import world
from histcountries import country_exists

log = logging.getLogger(__name__)

SEED_KEY = "hist_alliances_seeded"
YEAR_KEY = "hist_alliances_year"

# (страна A, страна B, год начала, год конца включительно)
PAIRS = []


def _pair(a, b, y0, y1=9999):
    a, b = sorted((str(a).upper(), str(b).upper()))
    if a and b and a != b:
        PAIRS.append((a, b, int(y0), int(y1)))


def _team(y0, y1, *isos):
    """Все пары внутри коалиции/блока, существовавшей в указанные годы."""
    codes = [str(x).upper() for x in isos if x]
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            _pair(codes[i], codes[j], y0, y1)


# --- долгосрочные / постоянные союзы и договоры ---
_pair("GBR", "PRT", 1386)                  # англо-португальский союз
_pair("GBR", "FRA", 1904, 1940)            # Антанта / союзники до падения Франции
_pair("FRA", "RUS", 1892, 1917)            # франко-русский союз
_pair("GBR", "RUS", 1907, 1917)            # Антанта
_pair("GBR", "JPN", 1902, 1923)            # англо-японский союз
_pair("RUS", "MNG", 1921, 1991)
_pair("RUS", "IND", 1971)
_pair("RUS", "SYR", 1971)
_pair("CHN", "PRK", 1961)
_pair("CHN", "PAK", 1960)
_pair("VNM", "LAO", 1977)

# --- Первая мировая война ---
_team(1914, 1918, "GBR", "FRA", "RUS")
_team(1915, 1918, "GBR", "FRA", "RUS", "ITA")
_team(1917, 1918, "GBR", "FRA", "ITA", "USA")
_team(1914, 1918, "DEU", "AUT", "TUR")
_team(1915, 1918, "DEU", "AUT", "TUR", "BGR")

# --- межвоенный период ---
_pair("FRA", "POL", 1921, 1939)
_pair("FRA", "H_CZECHOSLOVAKIA", 1924, 1938)
_pair("FRA", "ROU", 1926, 1939)
_pair("FRA", "H_YUGOSLAVIA", 1927, 1940)
_team(1921, 1938, "H_CZECHOSLOVAKIA", "ROU", "H_YUGOSLAVIA")      # Малая Антанта
_pair("RUS", "FRA", 1935, 1939)
_pair("RUS", "H_CZECHOSLOVAKIA", 1935, 1939)
_team(1934, 1940, "TUR", "GRC", "ROU", "H_YUGOSLAVIA")            # Балканский пакт
_team(1934, 1940, "EST", "LVA", "LTU")                            # Балтийская Антанта
_pair("GBR", "EGY", 1936, 1952)
_pair("GBR", "IRQ", 1930, 1958)
_pair("DEU", "ITA", 1936, 1943)            # ось Берлин–Рим
_pair("DEU", "JPN", 1936, 1945)            # Антикоминтерновский пакт
_pair("ITA", "JPN", 1937, 1943)            # Италия присоединилась к пакту
_pair("JPN", "H_MANCHUKUO", 1932, 1945)

# --- Вторая мировая война ---
_pair("GBR", "POL", 1939, 1945)
_pair("RUS", "CHN", 1937, 1941)
_team(1941, 1945, "GBR", "USA", "RUS", "CHN")
_pair("GBR", "CAN", 1939, 1945)
_pair("GBR", "AUS", 1939, 1945)
_pair("GBR", "NZL", 1939, 1945)
_pair("GBR", "ZAF", 1939, 1945)
_team(1941, 1943, "HUN", "ROU", "BGR", "ITA")
_team(1941, 1944, "DEU", "HUN", "ROU", "BGR")
_pair("DEU", "FIN", 1941, 1944)
_pair("JPN", "THA", 1941, 1945)

# --- холодная война ---
_team(1955, 1989, "RUS", "POL", "HUN", "ROU", "BGR", "H_CZECHOSLOVAKIA", "H_GDR")  # ОВД
_pair("RUS", "CHN", 1950, 1966)
_pair("RUS", "PRK", 1948, 1991)
_pair("RUS", "VNM", 1978, 1991)
_pair("RUS", "CUB", 1960, 1991)
_pair("RUS", "AFG", 1978, 1989)
_pair("USA", "KOR", 1953)
_pair("USA", "JPN", 1951)
_pair("USA", "PHL", 1951)
_pair("USA", "AUS", 1951)
_pair("USA", "NZL", 1951, 1986)
_pair("USA", "TWN", 1954, 1979)
_pair("USA", "IRN", 1955, 1979)
_pair("USA", "PAK", 1954, 1979)
_pair("USA", "THA", 1954, 1977)
_pair("USA", "ISR", 1962)
_pair("USA", "SAU", 1945)

# --- после холодной войны ---
_pair("RUS", "BLR", 1994)
_pair("RUS", "ARM", 1992)
_pair("RUS", "KAZ", 1992)
_pair("RUS", "KGZ", 1992)
_pair("RUS", "TJK", 1992)
_pair("RUS", "CHN", 2001)
_pair("TUR", "AZE", 2010)


def _rp_year() -> int:
    try:
        from rptime import get_rp_datetime
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


def active_pairs(year) -> list:
    """Союзы, которые реально существовали в указанном году (с проверкой существования стран)."""
    try:
        y = int(year)
    except (TypeError, ValueError):
        return []
    out = set()

    def add(a, b):
        a, b = str(a or "").upper(), str(b or "").upper()
        if not a or not b or a == b:
            return
        if not (country_exists(a, y) and country_exists(b, y)):
            return
        out.add(tuple(sorted((a, b))))

    for a, b, y0, y1 in PAIRS:
        if y0 <= y <= y1:
            add(a, b)
    try:                                        # союзники сторон исторических войн этого года
        import histwars
        for spec in histwars.active_wars(y):
            for main, key in ((spec["a"], "a_allies"), (spec["b"], "b_allies")):
                group = [main] + list(spec.get(key) or [])
                for i in range(len(group)):
                    for j in range(i + 1, len(group)):
                        add(group[i], group[j])
    except Exception:
        log.debug("Не удалось добавить союзников исторических войн", exc_info=True)
    return sorted(out)


def _load_pairs() -> list:
    raw = world._load("alliances", [])
    out = set()
    if isinstance(raw, list):
        for p in raw:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                a, b = str(p[0] or "").upper(), str(p[1] or "").upper()
                if a and b and a != b:
                    out.add(tuple(sorted((a, b))))
    return sorted(out)


def is_historical_pair(a, b, year=None) -> bool:
    y = int(year or _rp_year() or 0)
    if not y:
        return True
    return tuple(sorted((str(a or "").upper(), str(b or "").upper()))) in set(active_pairs(y))


def sync(year: int, reset: bool = False) -> dict:
    """Синхронизировать реестр союзов и блоков с годом РП. Вызывать через db.arun."""
    y = int(year)
    desired = active_pairs(y)
    old = _load_pairs()
    year_changed = db.get_setting(YEAR_KEY) != str(y)
    hard_reset = bool(reset or year_changed)
    if hard_reset:
        keep = list(desired)                 # при вайпе/смене года — только исторические союзы эпохи
    else:
        valid_old = [p for p in old if country_exists(p[0], y) and country_exists(p[1], y)]
        keep = sorted(set(desired) | set(valid_old))
    added = [p for p in keep if p not in old]
    removed = [p for p in old if p not in keep]
    db.set_setting("alliances", json.dumps([list(p) for p in keep], ensure_ascii=False))
    db.set_setting(SEED_KEY, json.dumps([list(p) for p in desired], ensure_ascii=False))
    db.set_setting(YEAR_KEY, str(y))
    try:
        import blocs
        blocs.sync_year(y, reset=hard_reset)
    except Exception:
        log.exception("Не удалось синхронизировать блоки с годом %s", y)
    return {"year": y, "alliances": keep, "added": added, "removed": removed,
            "reset": hard_reset, "desired": desired}


def tick():
    """Автосинхронизация при смене года РП (вызывается из events.tick)."""
    try:
        y = _rp_year()
        if not y:
            return
        if db.get_setting(YEAR_KEY) == str(y):
            return
        sync(y, reset=False)
    except Exception:
        log.exception("Исторические союзы: тик не удался")

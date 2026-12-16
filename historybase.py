"""
HISTORYBASE.PY — историческая опорная база для РП-экономики до 1960 года.

World Bank начинает большинство экономических рядов только с 1960 года. Для РП
этого мало: если игрок запускает мир в 1917–1959, бот должен иметь хотя бы
опорные значения ВВП, населения, армии, военных расходов и долга.

Внизу DATA — исторические ОЦЕНКИ для РП-модели экономики (порядок величины и
соотношения важнее точной цифры), между опорными годами они интерполируются.
Для ТОПОВ до 1960 используются реальные данные Maddison Project / Our World in
Data из history_econ.json.gz: ВВП на душу (ППС 2011$), население и ВВП
(рассчитывается как ВВП на душу × население) по годам 1917–1959.
"""
import gzip
import json
import math
import os

START_YEAR = 1917
END_YEAR = 1959
HIST_TOP_CODES = ("NY.GDP.MKTP.CD", "NY.GDP.PCAP.CD", "SP.POP.TOTL")
# Республики СССР в OWID идут отдельными строками — при наличии СССР не дублируем их в топе.
SOVIET_REPUBLICS = {
    "RUS", "UKR", "BLR", "KAZ", "UZB", "GEO", "ARM", "AZE", "MDA", "LVA", "LTU", "EST",
    "KGZ", "TJK", "TKM", "MNG",
}
_HERE = os.path.dirname(os.path.abspath(__file__))
_HIST_ECON_PATH = os.path.join(_HERE, "history_econ.json.gz")
_HIST_ECON = None

# ISO: {год: (ВВП USD, население, армия, военные расходы USD, госдолг % ВВП)}
# 1917 и 1960 — основные опоры; для крупнейших стран добавлены промежуточные.
DATA = {
    "USA": {1917: (60e9, 103e6, 0.25e6, 1.5e9, 30), 1930: (90e9, 123e6, 0.25e6, 2.0e9, 40),
            1940: (100e9, 132e6, 0.45e6, 3.0e9, 50), 1950: (300e9, 152e6, 1.5e6, 20e9, 80),
            1960: (543e9, 180e6, 2.5e6, 45e9, 55)},
    "RUS": {1917: (50e9, 180e6, 6.0e6, 4.5e9, 40), 1930: (60e9, 160e6, 1.0e6, 3.0e9, 30),
            1940: (100e9, 170e6, 4.0e6, 8.0e9, 35), 1950: (150e9, 180e6, 3.0e6, 12e9, 20),
            1960: (250e9, 214e6, 3.6e6, 25e9, 12)},
    "DEU": {1917: (45e9, 65e6, 7.0e6, 5.0e9, 50), 1930: (35e9, 65e6, 0.2e6, 1.0e9, 40),
            1940: (60e9, 70e6, 5.5e6, 10e9, 60), 1950: (50e9, 69e6, 0.4e6, 2.0e9, 30),
            1960: (90e9, 72e6, 0.5e6, 5e9, 20)},
    "GBR": {1917: (50e9, 45e6, 4.0e6, 5.0e9, 50), 1930: (45e9, 46e6, 0.4e6, 1.5e9, 170),
            1940: (70e9, 48e6, 3.0e6, 8.0e9, 150), 1950: (60e9, 50e6, 0.7e6, 5e9, 100),
            1960: (73e9, 52e6, 0.5e6, 5e9, 60)},
    "FRA": {1917: (30e9, 39e6, 4.0e6, 4.0e9, 45), 1930: (30e9, 41e6, 0.6e6, 1.2e9, 60),
            1940: (35e9, 41e6, 2.5e6, 5e9, 80), 1950: (40e9, 42e6, 0.6e6, 3e9, 55),
            1960: (62e9, 46e6, 0.8e6, 4e9, 30)},
    "ITA": {1917: (20e9, 36e6, 2.0e6, 2.0e9, 40), 1930: (25e9, 41e6, 0.5e6, 1.0e9, 35),
            1940: (30e9, 44e6, 2.0e6, 3e9, 50), 1950: (25e9, 47e6, 0.5e6, 1.5e9, 40),
            1960: (40e9, 50e6, 0.5e6, 2e9, 25)},
    "JPN": {1917: (20e9, 55e6, 0.5e6, 1.0e9, 30), 1930: (30e9, 64e6, 0.8e6, 2e9, 40),
            1940: (45e9, 72e6, 3.5e6, 5e9, 60), 1950: (30e9, 84e6, 0.3e6, 1e9, 30),
            1960: (44e9, 93e6, 0.25e6, 0.5e9, 10)},
    "CHN": {1917: (40e9, 450e6, 1.0e6, 1.0e9, 20), 1930: (40e9, 500e6, 1.5e6, 1.5e9, 25),
            1940: (30e9, 530e6, 2.5e6, 2.5e9, 35), 1950: (30e9, 550e6, 2.5e6, 3e9, 15),
            1960: (60e9, 667e6, 2.5e6, 5e9, 10)},
    "IND": {1917: (30e9, 250e6, 0.2e6, 0.5e9, 20), 1930: (35e9, 280e6, 0.2e6, 0.6e9, 25),
            1940: (40e9, 320e6, 0.5e6, 1.0e9, 30), 1950: (40e9, 360e6, 0.5e6, 1.5e9, 25),
            1960: (37e9, 445e6, 0.5e6, 2e9, 20)},
    "TUR": {1917: (10e9, 15e6, 0.8e6, 0.5e9, 30), 1930: (8e9, 17e6, 0.2e6, 0.2e9, 30),
            1940: (10e9, 19e6, 0.5e6, 0.5e9, 35), 1950: (12e9, 21e6, 0.4e6, 0.7e9, 30),
            1960: (15e9, 28e6, 0.5e6, 1e9, 25)},
    "AUT": {1917: (15e9, 7e6, 1.0e6, 1.0e9, 40), 1960: (6e9, 7e6, 0.05e6, 0.1e9, 20)},
    "HUN": {1917: (10e9, 8e6, 0.7e6, 0.6e9, 35), 1960: (4e9, 10e6, 0.1e6, 0.2e9, 15)},
    "POL": {1917: (10e9, 10e6, 0.5e6, 0.4e9, 30), 1960: (15e9, 30e6, 0.3e6, 1e9, 20)},
    "ESP": {1917: (15e9, 20e6, 0.2e6, 0.3e9, 25), 1960: (12e9, 30e6, 0.3e6, 0.8e9, 15)},
    "BRA": {1917: (10e9, 25e6, 0.1e6, 0.2e9, 25), 1960: (15e9, 72e6, 0.3e6, 1e9, 20)},
    "ARG": {1917: (8e9, 8e6, 0.05e6, 0.1e9, 20), 1960: (12e9, 20e6, 0.15e6, 0.4e9, 15)},
    "MEX": {1917: (7e9, 15e6, 0.1e6, 0.2e9, 25), 1960: (13e9, 38e6, 0.2e6, 0.5e9, 20)},
    "CAN": {1917: (8e9, 8e6, 0.1e6, 0.2e9, 25), 1960: (40e9, 18e6, 0.2e6, 1.5e9, 30)},
    "AUS": {1917: (5e9, 5e6, 0.1e6, 0.2e9, 25), 1960: (18e9, 10e6, 0.1e6, 0.5e9, 20)},
    "SWE": {1917: (7e9, 6e6, 0.1e6, 0.1e9, 20), 1960: (15e9, 7.5e6, 0.1e6, 0.4e9, 15)},
    "NOR": {1917: (3e9, 2.5e6, 0.03e6, 0.05e9, 20), 1960: (5e9, 3.6e6, 0.05e6, 0.2e9, 15)},
    "NLD": {1917: (8e9, 6e6, 0.05e6, 0.2e9, 25), 1960: (12e9, 11e6, 0.1e6, 0.5e9, 20)},
    "BEL": {1917: (7e9, 7e6, 0.1e6, 0.2e9, 30), 1960: (12e9, 9e6, 0.1e6, 0.5e9, 20)},
    "CHE": {1917: (5e9, 4e6, 0.03e6, 0.1e9, 15), 1960: (9e9, 5.4e6, 0.05e6, 0.2e9, 10)},
    "DNK": {1917: (4e9, 3e6, 0.03e6, 0.05e9, 20), 1960: (6e9, 4.6e6, 0.05e6, 0.2e9, 15)},
    "FIN": {1917: (3e9, 3e6, 0.05e6, 0.1e9, 20), 1960: (5e9, 4.4e6, 0.05e6, 0.2e9, 15)},
    "GRC": {1917: (3e9, 5e6, 0.1e6, 0.1e9, 25), 1960: (4e9, 8e6, 0.1e6, 0.2e9, 20)},
    "ROU": {1917: (5e9, 7e6, 0.2e6, 0.2e9, 30), 1960: (7e9, 18e6, 0.2e6, 0.5e9, 20)},
    "BGR": {1917: (3e9, 5e6, 0.15e6, 0.1e9, 25), 1960: (4e9, 8e6, 0.1e6, 0.3e9, 20)},
    "SRB": {1917: (2e9, 4e6, 0.2e6, 0.1e9, 30), 1960: (3e9, 7e6, 0.1e6, 0.2e9, 20)},
    "EGY": {1917: (5e9, 12e6, 0.05e6, 0.1e9, 30), 1960: (7e9, 26e6, 0.2e6, 0.4e9, 25)},
    "IRN": {1917: (5e9, 10e6, 0.1e6, 0.1e9, 25), 1960: (6e9, 21e6, 0.2e6, 0.5e9, 20)},
    "SAU": {1917: (2e9, 3e6, 0.02e6, 0.03e9, 10), 1960: (4e9, 4e6, 0.05e6, 0.2e9, 10)},
    "ZAF": {1917: (4e9, 6e6, 0.05e6, 0.1e9, 20), 1960: (10e9, 17e6, 0.1e6, 0.5e9, 25)},
    "KOR": {1917: (4e9, 15e6, 0.05e6, 0.1e9, 20), 1960: (4e9, 25e6, 0.6e6, 0.3e9, 15)},
    "IDN": {1917: (6e9, 50e6, 0.05e6, 0.1e9, 20), 1960: (5e9, 88e6, 0.3e6, 0.5e9, 20)},
    "VNM": {1917: (3e9, 20e6, 0.05e6, 0.05e9, 20), 1960: (3e9, 32e6, 0.3e6, 0.3e9, 15)},
    "UKR": {1917: (20e9, 30e6, 0.3e6, 0.2e9, 20), 1960: (30e9, 43e6, 0.5e6, 1.5e9, 15)},
    "BLR": {1917: (5e9, 6e6, 0.05e6, 0.05e9, 20), 1960: (10e9, 8e6, 0.15e6, 0.4e9, 15)},
    "KAZ": {1917: (3e9, 5e6, 0.02e6, 0.02e9, 15), 1960: (5e9, 10e6, 0.2e6, 0.4e9, 15)},
    "GEO": {1917: (2e9, 3e6, 0.03e6, 0.03e9, 15), 1960: (3e9, 4e6, 0.05e6, 0.1e9, 15)},
    "ARM": {1917: (1.5e9, 2e6, 0.02e6, 0.02e9, 15), 1960: (2e9, 2.5e6, 0.03e6, 0.08e9, 15)},
    "AZE": {1917: (2e9, 3e6, 0.03e6, 0.03e9, 15), 1960: (3e9, 4e6, 0.05e6, 0.1e9, 15)},
    "PAK": {1917: (8e9, 60e6, 0.1e6, 0.1e9, 20), 1960: (15e9, 90e6, 0.3e6, 0.6e9, 20)},
    "BGD": {1917: (5e9, 45e6, 0.02e6, 0.03e9, 20), 1960: (8e9, 55e6, 0.1e6, 0.2e9, 15)},
    "IRQ": {1917: (2e9, 7e6, 0.05e6, 0.05e9, 20), 1960: (4e9, 8e6, 0.1e6, 0.2e9, 15)},
    "SYR": {1917: (2e9, 3e6, 0.02e6, 0.02e9, 15), 1960: (3e9, 5e6, 0.08e6, 0.15e9, 15)},
    "ISR": {1917: (1e9, 0.8e6, 0.01e6, 0.02e9, 10), 1960: (3e9, 2e6, 0.1e6, 0.4e9, 20)},
    "CUB": {1917: (2e9, 3e6, 0.02e6, 0.02e9, 20), 1960: (3e9, 7e6, 0.1e6, 0.2e9, 15)},
    "PER": {1917: (3e9, 6e6, 0.04e6, 0.05e9, 20), 1960: (5e9, 10e6, 0.1e6, 0.2e9, 15)},
    "COL": {1917: (3e9, 6e6, 0.04e6, 0.05e9, 20), 1960: (5e9, 16e6, 0.1e6, 0.2e9, 15)},
    "CHL": {1917: (2e9, 4e6, 0.03e6, 0.03e9, 20), 1960: (4e9, 8e6, 0.08e6, 0.2e9, 15)},
    "VEN": {1917: (2e9, 2.5e6, 0.02e6, 0.02e9, 15), 1960: (4e9, 8e6, 0.08e6, 0.2e9, 15)},
}

WB_CODES = {
    "NY.GDP.MKTP.CD": 0, "SP.POP.TOTL": 1, "MS.MIL.TOTL.P1": 2,
    "MS.MIL.XPND.CD": 3, "GC.DOD.TOTL.GD.ZS": 4,
    "NY.GDP.PCAP.CD": "gdp_pc", "MS.MIL.XPND.GD.ZS": "mil_pct",
    "FP.CPI.TOTL.ZG": "inflation", "SL.UEM.TOTL.ZS": "unemployment",
    "SP.DYN.LE00.IN": "life",
}


def _extra(code: str, year: int):
    """Очень грубые ориентиры для показателей, которых нет в таблице."""
    if code == "FP.CPI.TOTL.ZG":
        return 15.0 if year <= 1921 else -3.0 if 1930 <= year <= 1934 else 5.0 if year >= 1940 else 2.5
    if code == "SL.UEM.TOTL.ZS":
        return 18.0 if 1930 <= year <= 1935 else 6.0 if year >= 1940 else 4.0
    if code == "SP.DYN.LE00.IN":
        return max(30.0, min(60.0, 35.0 + (year - 1917) * 0.35))
    return None



def _lerp(a, b, t):
    return a + (b - a) * t


def _interp(points: dict, year: int, field: int):
    years = sorted(points)
    if not years:
        return None
    if year <= years[0]:
        return points[years[0]][field]
    if year >= years[-1]:
        return points[years[-1]][field]
    lo, hi = years[0], years[-1]
    for y in years:
        if y <= year:
            lo = y
        if y >= year:
            hi = y
            break
    if lo == hi:
        return points[lo][field]
    t = (year - lo) / (hi - lo)
    a, b = points[lo][field], points[hi][field]
    if field in (0, 1, 2, 3) and a > 0 and b > 0:      # население/ВВП/армия растут ближе к геометрической
        return math.exp(_lerp(math.log(a), math.log(b), t))
    return _lerp(a, b, t)


def profile(iso: str, year: int) -> dict:
    """Исторический профиль страны на год: gdp/pop/army/milex/debt (может быть пустым)."""
    points = DATA.get((iso or "").upper())
    if not points:
        return {}
    return {"gdp": _interp(points, year, 0), "pop": _interp(points, year, 1),
            "army": _interp(points, year, 2), "milex": _interp(points, year, 3),
            "debt": _interp(points, year, 4)}


def values(code: str, year: int) -> dict:
    """{ISO: значение показателя} для исторического года."""
    field = WB_CODES.get(code)
    if field is None:
        return {}
    if field in ("inflation", "unemployment", "life"):
        v = _extra(code, year)
        return {iso: float(v) for iso in DATA} if v is not None else {}
    out = {}
    for iso, points in DATA.items():
        p = profile(iso, year)
        if field == "gdp_pc":
            v = (p.get("gdp") or 0) / p["pop"] if p.get("pop") else None
        elif field == "mil_pct":
            v = (p.get("milex") or 0) / p["gdp"] * 100 if p.get("gdp") else None
        else:
            v = p.get({0: "gdp", 1: "pop", 2: "army", 3: "milex", 4: "debt"}[field])
        if v is not None:
            out[iso] = float(v)
    return out


def value(iso: str, code: str, year: int):
    p = profile(iso, year)
    if not p:
        return None
    if code in ("FP.CPI.TOTL.ZG", "SL.UEM.TOTL.ZS", "SP.DYN.LE00.IN"):
        return _extra(code, year)
    if code == "NY.GDP.PCAP.CD":
        return (p["gdp"] / p["pop"]) if p.get("pop") else None
    if code == "MS.MIL.XPND.GD.ZS":
        return (p["milex"] / p["gdp"] * 100) if p.get("gdp") else None
    return p.get({4: "debt", 3: "milex", 2: "army", 1: "pop", 0: "gdp"}.get(WB_CODES.get(code), ""))


def _hist_econ() -> dict:
    """Реальные исторические данные Maddison/OWID (ВВП на душу в ППС 2011$ и население) по годам."""
    global _HIST_ECON
    if _HIST_ECON is not None:
        return _HIST_ECON
    try:
        with gzip.open(_HIST_ECON_PATH, "rt", encoding="utf-8") as fh:
            data = json.load(fh)
        _HIST_ECON = data if isinstance(data, dict) else {}
    except Exception:
        _HIST_ECON = {}
    return _HIST_ECON


def hist_supported(code: str) -> bool:
    """Есть ли для показателя реальные исторические данные до 1960 года."""
    return code in HIST_TOP_CODES and bool(_hist_econ())


def hist_available_year(year: int) -> bool:
    data = _hist_econ()
    return str(int(year)) in (data.get("gdp_pc") or {}) or str(int(year)) in (data.get("pop") or {})


def hist_top_rows(code: str, year: int, count: int = 400) -> list:
    """Топ стран до 1960 по реальным данным Maddison/OWID: строки для ranking.build_top."""
    if code not in HIST_TOP_CODES:
        return []
    data = _hist_econ()
    if not data:
        return []
    y = str(max(START_YEAR, int(year)))
    gdp_pc = (data.get("gdp_pc") or {}).get(y) or {}
    pop = (data.get("pop") or {}).get(y) or {}
    names = data.get("names") or {}
    skip = set(SOVIET_REPUBLICS) if ("SUN" in gdp_pc or "SUN" in pop) else set()
    vals = {}
    if code == "NY.GDP.PCAP.CD":
        vals = {iso: float(v) for iso, v in gdp_pc.items() if iso not in skip and v}
    elif code == "SP.POP.TOTL":
        vals = {iso: float(v) for iso, v in pop.items() if iso not in skip and v}
    elif code == "NY.GDP.MKTP.CD":
        for iso, pcv in gdp_pc.items():
            popv = pop.get(iso)
            if iso not in skip and pcv and popv:
                vals[iso] = float(pcv) * float(popv)
    if not vals:
        return []
    from worldbank import ISO_RU
    out = [{"iso": iso, "name": names.get(iso) or ISO_RU.get(iso, iso), "value": val, "src": "hist"}
           for iso, val in vals.items()]
    out.sort(key=lambda r: r["value"], reverse=True)
    return out[:count]


def rows(code: str, year: int, count: int = 400) -> list:
    """Строки в формате World Bank-топа: до 1960 — реальные Maddison/OWID для ВВП/населения."""
    if code in HIST_TOP_CODES:
        hist = hist_top_rows(code, year, count)
        return [{"countryiso3code": r["iso"], "country": {"value": r["name"]}, "date": str(year),
                 "value": r["value"]} for r in hist]
    return []


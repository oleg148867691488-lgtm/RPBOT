"""
WORLD.PY — состояние игрового мира: биржа, напряжённость стран, защита целей, «моя страна» игрока.
Всё хранится в таблице settings (JSON) и читается из кэша без обращения к сети.
Функции save_* пишут в БД — вызывать через db.arun().
"""

import asyncio
import json
import logging
import math
import random

import config as C
import database as db
from textutils import shorten

log = logging.getLogger(__name__)
state_lock = asyncio.Lock()   # общий замок на изменение состояния мира (события, операции, тики)

# ключ: (название, старт, волатильность за тик, число знаков)
ASSETS = {
    "oil": ("🛢 Нефть Brent", 80.0, 0.012, 1),
    "gold": ("🥇 Золото", 1200.0, 0.008, 0),
    "usdrub": ("💵 USD/RUB", 30.0, 0.006, 2),
    "eurusd": ("💶 EUR/USD", 1.30, 0.004, 3),
    "usdcny": ("💴 USD/CNY", 6.80, 0.002, 3),
    "crypto": ("₿ Криптобиржа", 100.0, 0.045, 1),
    "silver": ("🥈 Серебро", 18.0, 0.01, 2),
    "stocks": ("📈 Фондовый индекс", 100.0, 0.01, 0),
    # металлы и руды
    "iron": ("⛓ Железная руда", 100.0, 0.009, 1),
    "copper": ("🟠 Медь", 8000.0, 0.010, 0),
    "aluminum": ("⚪️ Алюминий", 2200.0, 0.009, 0),
    "nickel": ("🔘 Никель", 15000.0, 0.014, 0),
    "zinc": ("🔩 Цинк", 2500.0, 0.010, 0),
    "tin": ("🥫 Олово", 22000.0, 0.011, 0),
    "platinum": ("💍 Платина", 1300.0, 0.011, 0),
    "steel": ("🏗 Сталь", 600.0, 0.009, 0),
    "lithium": ("🔋 Литий", 15000.0, 0.020, 0),
    "rare": ("🧲 Редкоземельные металлы", 60.0, 0.022, 1),
    # энергия
    "gas": ("🔥 Природный газ", 3.5, 0.016, 2),
    "coal": ("⚫️ Уголь", 90.0, 0.011, 1),
    # сельское хозяйство
    "wheat": ("🌾 Пшеница", 250.0, 0.012, 0),
    "rice": ("🍚 Рис", 400.0, 0.010, 0),
    "corn": ("🌽 Кукуруза", 180.0, 0.012, 0),
    "sugar": ("🍬 Сахар", 0.20, 0.013, 3),
    "coffee": ("☕️ Кофе", 2.0, 0.014, 2),
    # валютные пары
    "gbpusd": ("💷 GBP/USD", 1.60, 0.004, 3),
    "usdjpy": ("💴 USD/JPY", 100.0, 0.004, 2),
    "usdchf": ("🇨🇭 USD/CHF", 1.00, 0.004, 3),
    "usdtry": ("🇹🇷 USD/TRY", 1.50, 0.012, 3),
    "usdinr": ("🇮🇳 USD/INR", 45.0, 0.005, 2),
    "usdbrl": ("🇧🇷 USD/BRL", 2.00, 0.008, 3),
    "usdkrw": ("🇰🇷 USD/KRW", 1100.0, 0.005, 1),
    "usdmxn": ("🇲🇽 USD/MXN", 12.0, 0.008, 2),
    "usdzar": ("🇿🇦 USD/ZAR", 7.0, 0.010, 3),
    "usdcad": ("🇨🇦 USD/CAD", 1.00, 0.004, 3),
    "usdaud": ("🇦🇺 USD/AUD", 1.00, 0.005, 3),
    "usdsek": ("🇸🇪 USD/SEK", 7.0, 0.006, 3),
    "usdnok": ("🇳🇴 USD/NOK", 6.0, 0.006, 3),
    "usdpln": ("🇵🇱 USD/PLN", 3.0, 0.006, 3),
    "usduah": ("🇺🇦 USD/UAH", 5.0, 0.010, 3),
    "usdkzt": ("🇰🇿 USD/KZT", 150.0, 0.006, 1),
    # дополнительные металлы и руды
    "lead": ("🔋 Свинец", 2000.0, 0.011, 0),
    "cobalt": ("🔵 Кобальт", 35000.0, 0.020, 0),
    "manganese": ("🧱 Марганец", 180.0, 0.012, 1),
    "titanium": ("⚙️ Титан", 6000.0, 0.018, 0),
    "diamonds": ("💎 Алмазы", 100.0, 0.018, 1),
    # энергия
    "uranium": ("☢️ Уран", 50.0, 0.015, 1),
    # агро
    "barley": ("🌾 Ячмень", 200.0, 0.012, 0),
    "cotton": ("☁️ Хлопок", 1.5, 0.013, 2),
    "cocoa": ("🍫 Какао", 3.0, 0.016, 2),
    "tea": ("🍵 Чай", 2.5, 0.014, 2),
    "fish": ("🐟 Рыба", 1.0, 0.013, 2),
    # сырьё и материалы
    "bauxite": ("🟤 Бокситы", 350.0, 0.010, 1),
    "phosphate": ("🧪 Фосфаты", 100.0, 0.010, 1),
    "potash": ("🧂 Поташ", 300.0, 0.010, 0),
    "timber": ("🌲 Древесина", 200.0, 0.011, 1),
    "rubber": ("🌳 Каучук", 1.5, 0.013, 2),
}
# разделы биржи
MARKET_CATS = {
    "main": ("📈 Главное", ["gold", "silver", "crypto", "stocks", "oil", "platinum"]),
    "fx": ("💱 Валюты", ["usdrub", "eurusd", "usdcny", "gbpusd", "usdjpy", "usdchf", "usdtry", "usdinr",
                        "usdbrl", "usdkrw", "usdmxn", "usdzar", "usdcad", "usdaud", "usdsek", "usdnok",
                        "usdpln", "usduah", "usdkzt"]),
    "metals": ("⛏ Металлы и руды", ["iron", "steel", "copper", "aluminum", "nickel", "zinc", "tin", "lithium",
                                      "rare", "lead", "cobalt", "manganese", "titanium", "diamonds"]),
    "energy": ("⚡ Энергия", ["oil", "gas", "coal", "uranium"]),
    "agro": ("🌾 Агро", ["wheat", "rice", "corn", "sugar", "coffee", "barley", "cotton", "cocoa", "tea", "fish"]),
    "materials": ("🧱 Сырьё", ["bauxite", "phosphate", "potash", "timber", "rubber"]),
}
# цены тянутся друг за другом: шок источника переходит на связанные активы (доля шока)
LINKS = {
    "oil": {"gas": 0.6, "coal": 0.3},
    "gas": {"coal": 0.3},
    "stocks": {"copper": 0.4, "iron": 0.4, "steel": 0.4, "aluminum": 0.3, "nickel": 0.3, "zinc": 0.3, "tin": 0.3,
               "lithium": 0.3, "cobalt": 0.2, "titanium": 0.2},
    "gold": {"platinum": 0.5, "silver": 0.4, "diamonds": 0.2},
    "wheat": {"corn": 0.5, "rice": 0.3, "barley": 0.3},
    "iron": {"steel": 0.7, "manganese": 0.3},
    "copper": {"bauxite": 0.2, "lead": 0.2},
}
# с какого года актив существует (в 1918-м не бывает биткоина и EUR/USD)
ASSET_FROM = {"oil": 1870, "gold": 0, "silver": 0, "stocks": 1896, "usdrub": 1992, "eurusd": 1999,
              "usdcny": 1994, "gbpusd": 1971, "usdjpy": 1971, "usdchf": 1971, "usdtry": 1980, "usdinr": 1975,
              "usdbrl": 1994, "usdkrw": 1962, "usdmxn": 1993, "usdzar": 1961, "usdcad": 1971, "usdaud": 1983,
              "usdsek": 1971, "usdnok": 1971, "usdpln": 1995, "usduah": 1996, "usdkzt": 1993,
              "crypto": 2009, "aluminum": 1890, "nickel": 1890, "platinum": 1900, "steel": 1870,
              "lithium": 1990, "rare": 1985, "gas": 1900, "sugar": 0, "coffee": 0,
              "iron": 1870, "copper": 1900, "zinc": 1900, "tin": 1900, "wheat": 0, "rice": 0, "corn": 0,
              "coal": 1870, "uranium": 1945, "lead": 1900, "cobalt": 1920, "manganese": 1900, "titanium": 1948,
              "diamonds": 1950, "bauxite": 1900, "phosphate": 1900, "potash": 1900, "timber": 0, "rubber": 1900,
              "barley": 0, "cotton": 0, "cocoa": 0, "tea": 0, "fish": 0}


def current_year() -> int:
    from rptime import get_rp_datetime
    return get_rp_datetime().get("year") or 2010


def asset_active(key: str, year: int = None) -> bool:
    return ASSET_FROM.get(key, 0) <= (year or current_year())
CURRENCY_OF = {"RUS": "usdrub", "CHN": "usdcny", "DEU": "eurusd", "FRA": "eurusd",
               "ITA": "eurusd", "ESP": "eurusd", "NLD": "eurusd", "FIN": "eurusd", "GRC": "eurusd",
               "GBR": "gbpusd", "JPN": "usdjpy", "CHE": "usdchf", "TUR": "usdtry", "IND": "usdinr",
               "BRA": "usdbrl", "KOR": "usdkrw", "MEX": "usdmxn", "ZAF": "usdzar", "CAN": "usdcad",
               "AUS": "usdaud", "SWE": "usdsek", "NOR": "usdnok", "POL": "usdpln", "UKR": "usduah",
               "KAZ": "usdkzt"}
SPARK = "▁▂▃▄▅▆▇█"


def _load(key: str, default):
    raw = db.get_setting(key)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


# ---------------- биржа ----------------

def market() -> dict:
    m = _load("market", None)
    if not isinstance(m, dict) or "v" not in m or "h" not in m:
        m = {"v": {}, "h": {}}
    for k, a in ASSETS.items():
        m["v"].setdefault(k, a[1])
        m["h"].setdefault(k, [a[1]])
    return m


def tick_market(m: dict, shocks: dict = None) -> dict:
    shocks = {a: v for a, v in (shocks or {}).items() if asset_active(a)}   # шоки только для существующих в эпоху активов
    for src, links in LINKS.items():                                         # связанные активы реагируют вслед за источником
        if src in shocks:
            for dst, share in links.items():
                if asset_active(dst):
                    shocks[dst] = shocks.get(dst, 0.0) + shocks[src] * share
    for k, (_n, start, vol, _d) in ASSETS.items():
        v = m["v"][k] * math.exp(random.gauss(0, vol)) * (1 + shocks.get(k, 0.0))
        v += (start - v) * 0.002          # слабая тяга к стартовому уровню
        m["v"][k] = round(max(v, start * 0.05), 4)
        m["h"][k].append(m["v"][k])
        del m["h"][k][:-24]
    return m


def spark(values: list) -> str:
    lo, hi = min(values), max(values)
    if hi == lo:
        return SPARK[3] * len(values)
    return "".join(SPARK[int((v - lo) / (hi - lo) * 7)] for v in values)


def change_pct(h: list) -> float:
    return (h[-1] / h[0] - 1) * 100 if len(h) > 1 and h[0] else 0.0


def fmt_price(key: str, v: float) -> str:
    return f"{v:,.{ASSETS[key][3]}f}".replace(",", " ")


def save_market(m: dict):
    db.set_setting("market", json.dumps(m))


# ---------------- напряжённость ----------------

def tension() -> dict:
    return {k: float(v) for k, v in _load("tension", {}).items()}


def bump(t: dict, iso: str, delta: float):
    t[iso] = round(max(0.0, min(100.0, t.get(iso, 0.0) + delta)), 2)


def decay(t: dict, factor: float = 0.995):
    for k in list(t):
        t[k] = round(t[k] * factor, 2)
        if t[k] < 0.5:
            del t[k]


def save_tension(t: dict):
    db.set_setting("tension", json.dumps(t))


# ---------------- защита и «моя страна» ----------------

def security(iso: str) -> int:
    return int(_load("security", {}).get(iso, C.DEFAULT_SECURITY))


def set_security(iso: str, value: int):
    s = _load("security", {})
    s[iso] = max(0, min(100, int(value)))
    db.set_setting("security", json.dumps(s))


def mycountry(user_id: int):
    return _load("mycountry", {}).get(str(user_id))


def annexed_map() -> dict:
    """Аннексии: {поглощённая страна: страна-победитель}."""
    raw = _load("annexed", {})
    return raw if isinstance(raw, dict) else {}


def annexed_by(iso: str) -> list:
    """Какие страны присоединены этой страной."""
    return [l for l, w in annexed_map().items() if w == iso]


def territories(iso: str) -> list:
    """Все территории под управлением страны: сама страна + аннексии."""
    return [iso] + [l for l in annexed_by(iso) if l and l != iso]



def set_mycountry(user_id: int, iso: str):
    s = _load("mycountry", {})
    s[str(user_id)] = iso
    db.set_setting("mycountry", json.dumps(s))


def clear_mycountry(user_id: int):
    """Кик: убирает страну/организацию игрока. Возвращает, что у него было (или None)."""
    s = _load("mycountry", {})
    old = s.pop(str(user_id), None)
    if old is not None:
        db.set_setting("mycountry", json.dumps(s))
    return old


# ---------------- усиления стран (результат /action) ----------------
# sec — общая защита, top/gov/civil — охрана высших лиц / чиновников / прочих, intel — разведка
CAPS = {"sec": (-20.0, 30.0), "top": (0.0, 40.0), "gov": (0.0, 40.0), "civil": (0.0, 30.0), "intel": (0.0, 30.0)}


def cstate_all() -> dict:
    return _load("cstate", {})


def cstate(iso: str) -> dict:
    st = {k: 0.0 for k in CAPS}
    st.update({k: float(v) for k, v in cstate_all().get(iso, {}).items() if k in CAPS})
    return st


def apply_action(st: dict, eff: dict) -> dict:
    """Применяет эффекты с убывающей отдачей и границами. Возвращает фактически применённое."""
    applied = {}
    for k, d in eff.items():
        lo, hi = CAPS[k]
        cur = st[k]
        if d > 0:
            d *= max(0.0, 1 - max(cur, 0.0) / hi)    # чем выше уровень, тем труднее расти
        new = round(max(lo, min(hi, cur + d)), 2)
        applied[k] = round(new - cur, 1)
        st[k] = new
    return applied


def save_cstate(iso: str, st: dict):
    allst = cstate_all()
    allst[iso] = st
    db.set_setting("cstate", json.dumps(allst))


def decay_cstate(allst: dict, factor: float = 0.998):
    for iso in list(allst):
        for k in list(allst[iso]):
            if k == "intel":                      # разведка — постоянное вложение, со временем не слабеет
                continue
            allst[iso][k] = round(allst[iso][k] * factor, 2)
        if all(abs(v) < 0.3 for v in allst[iso].values()):
            del allst[iso]


def save_cstate_all(allst: dict):
    db.set_setting("cstate", json.dumps(allst))


# ---------------- войны ----------------

def wars() -> list:
    return [tuple(p) for p in _load("wars", []) if len(p) == 2]


def war_allies() -> dict:
    """{'A|B': {'a': [союзники стороны A], 'b': [союзники стороны B]}}"""
    return _load("war_allies", {})


def at_war(iso: str) -> bool:
    if any(iso in p for p in wars()):
        return True
    return any(iso in v.get("a", []) + v.get("b", []) for v in war_allies().values())


def set_allies(a: str, b: str, al_a: list, al_b: list):
    d = war_allies()
    d[f"{a}|{b}"] = {"a": list(al_a), "b": list(al_b)}
    db.set_setting("war_allies", json.dumps(d))


def add_war(a: str, b: str) -> bool:
    w = wars()
    if (a, b) in w or (b, a) in w:
        return False
    w.append((a, b))
    db.set_setting("wars", json.dumps(w))
    return True


def end_war(a: str, b: str) -> bool:
    w = wars()
    new = [p for p in w if set(p) != {a, b}]
    if len(new) == len(w):
        return False
    db.set_setting("wars", json.dumps(new))
    d = war_allies()
    if d.pop(f"{a}|{b}", None) is not None or d.pop(f"{b}|{a}", None) is not None:
        db.set_setting("war_allies", json.dumps(d))
    try:
        import civilwars
        civilwars.forget_pair(a, b)                 # завершённая гражданская война больше не активна
    except Exception:
        log.debug("Не удалось очистить метаданные гражданской войны", exc_info=True)
    return True


# ---------------- эффекты события и откат ----------------

def effects_json(t0: dict, t1: dict, scaled: dict, cs_changes: dict, currency: str = "") -> str:
    """Что событие изменило в мире — чтобы его можно было откатить."""
    dt = {k: round(t1.get(k, 0) - t0.get(k, 0), 2) for k in set(t0) | set(t1) if abs(t1.get(k, 0) - t0.get(k, 0)) > 0.01}
    data = {"tension": dt, "market": {a: round(v, 4) for a, v in scaled.items()},
            "cstate": {i: {k: v for k, v in d.items() if v} for i, d in cs_changes.items()}}
    if currency:
        data["currency"] = currency
    return json.dumps(data, ensure_ascii=False)


def _rollback_db(row, fact_tag, fact_text, t, m, cs_all):
    db.delete_world_event(row["id"])
    if fact_tag:
        db.delete_fact_by_text(fact_tag, fact_text)
    save_tension(t)
    save_market(m)
    save_cstate_all(cs_all)


async def rollback_event(event_id: int) -> str:
    """Убирает новость из ленты и мировых фактов и отменяет её последствия (напряжённость, биржа, защита)."""
    from worldbank import ISO_RU
    row = await db.arun(db.get_world_event, event_id)
    if not row:
        return "❌ Новость уже удалена или не найдена."
    try:
        eff = json.loads(row.get("effects") or "{}")
    except ValueError:
        eff = {}
    head, _, body = (row["text"] or "").partition("\n")
    country = row.get("country") or ""
    fact_tag = f"world_{ISO_RU.get(country, country).lower()}" if country else ""
    async with state_lock:
        t = tension()
        for iso, d in eff.get("tension", {}).items():
            bump(t, iso, -d)
        m = market()
        for a, s in eff.get("market", {}).items():
            if a in m["v"] and s > -0.99:
                m["v"][a] = round(m["v"][a] / (1 + s), 4)
                m["h"][a][-1] = m["v"][a]
        cs_all = cstate_all()
        for iso, d in eff.get("cstate", {}).items():
            st = cstate(iso)
            for k, v in d.items():
                if k in CAPS:
                    lo, hi = CAPS[k]
                    st[k] = round(max(lo, min(hi, st[k] - v)), 2)
            cs_all[iso] = st
        await db.arun(_rollback_db, row, fact_tag, shorten(f"{head}. {body}", 600), t, m, cs_all)
    cur_note = ""
    if isinstance(eff.get("currency"), str) and eff["currency"]:
        try:
            import currencies
            if await db.arun(currencies.delete_auto, eff["currency"]):
                cur_note = "; авто-валюта удалена с биржи"
        except Exception:
            log.exception("Не удалось откатить авто-валюту")
    extra = ("отменены напряжённость, биржа и защита" if eff else
             "последствия не отменены — для старых новостей они не сохранялись")
    return f"✅ Новость откачена: удалена из ленты и мировых фактов; {extra}{cur_note}."


def _rollback_post_db(author_id, text, act, cs_all):
    n = db.delete_post(author_id, text)
    if act:
        db.delete_player_action(act["id"])
    if cs_all is not None:
        save_cstate_all(cs_all)
    return n


async def rollback_post(fact_id: int) -> str:
    """Откат ПОСТА игрока: пост удаляется из базы фактов (по всем тегам), а если из-за него ГМ менял защиту страны — это тоже отменяется."""
    row = await db.arun(db.get_fact, fact_id)
    if not row:
        return "❌ Пост уже удалён или не найден."
    author, text = row["author_id"], row["text"]
    act = await db.arun(db.find_player_action, author, text)
    applied = {}
    if act:
        try:
            applied = json.loads(act.get("effects") or "{}")
        except ValueError:
            applied = {}
    async with state_lock:
        cs_all = None
        if act and applied and act.get("country"):
            cs_all = cstate_all()
            st = cstate(act["country"])
            for k, v in applied.items():
                if k in CAPS:
                    lo, hi = CAPS[k]
                    st[k] = round(max(lo, min(hi, st[k] - v)), 2)
            cs_all[act["country"]] = st
        n = await db.arun(_rollback_post_db, author, text, act, cs_all)
    cur_note = ""
    try:
        import currencies
        removed = await db.arun(currencies.delete_auto_for_source, author, text)
        if removed:
            cur_note = f"; авто-валют удалено: {removed}"
    except Exception:
        log.exception("Не удалось откатить авто-валюту из поста")
    extra = "защита страны возвращена" if cs_all is not None else "на защиту страны пост не влиял"
    return f"✅ Пост откачен: удалён из базы фактов (записей: {n}); {extra}{cur_note}."


def reset_players_and_wars():
    """Очистка всей памяти: страны игроков и войны (вместе с союзами, вассалами и аннексиями) сбрасываются вместе с фактами."""
    for key, empty in (("mycountry", "{}"), ("wars", "[]"), ("war_allies", "{}"), ("aiwar_state", "{}"), ("aiwar_req", "{}"),
                       ("hist_wars_seeded", "[]"), ("hist_wars_closed", "[]"), ("hist_wars_year", ""),
                       ("hist_alliances_seeded", "[]"), ("hist_alliances_year", ""),
                       ("guarantees_state", "{}"), ("civil_wars", "{}"),
                       ("alliances", "[]"), ("vassals", "{}"), ("annexed", "{}"), ("war_losses", "{}"),
                       ("society", "{}"), ("army_march", "{}"), ("nuclear", "{}"), ("experiments", "{}"),
                       ("nuclear_strikes", "[]"), ("war_verdict_history", "{}")):
        db.set_setting(key, empty)
    try:
        import civilwars
        civilwars.clear_labels()                              # подписи повстанцев из старого вайпа не нужны
    except Exception:
        log.exception("Не удалось очистить подписи гражданских войн")
    for key in ("blocs", "bloc_apps", "bloc_app_seq"):
        db.delete_setting(key)                                # блоки пересоберутся под текущий год РП
    db.execute("DELETE FROM war_moves")
    db.execute("DELETE FROM war_state")
    import players
    players.reset_orgs()                                      # организации игроков и сохранённые ники тоже
    try:
        from rptime import get_rp_datetime
        y = int(get_rp_datetime().get("year") or 0)
        if y:
            import histallies
            histallies.sync(y, reset=True)                    # в новом вайпе — только союзы этой эпохи
    except Exception:
        log.exception("Не удалось засеять исторические союзы после сброса мира")


def intel_level(iso: str) -> int:
    """Уровень разведки 0-5 для отображения и сообщений (сырое значение — cstate(iso)['intel'], 0..30)."""
    return max(0, min(5, round(cstate(iso)["intel"] / 6)))


# ---------------- казна стран и «рычаги» (компромат) ----------------

def get_treasury(iso: str):
    return _load("treasury", {}).get(iso)


def set_treasury(iso: str, base: float, cur: float = None):
    d = _load("treasury", {})
    d[iso] = {"base": float(base), "cur": float(base if cur is None else cur)}
    db.set_setting("treasury", json.dumps(d))


def add_treasury(iso: str, delta: float):
    d = _load("treasury", {})
    if iso in d:
        d[iso]["cur"] = max(0.0, d[iso]["cur"] + delta)
        db.set_setting("treasury", json.dumps(d))


def spend_treasury(iso: str, amount: float):
    """Списать из казны, если хватает. Возвращает новый бюджет или None (вызывать через db.arun)."""
    d = _load("treasury", {})
    if iso not in d or d[iso]["cur"] + 1e-6 < amount:
        return None
    d[iso]["cur"] = max(0.0, d[iso]["cur"] - float(amount))
    db.set_setting("treasury", json.dumps(d))
    return d[iso]


def leverage(user_id: int, iso: str) -> int:
    return int(_load("leverage", {}).get(str(user_id), {}).get(iso, 0))


def add_leverage(user_id: int, iso: str, n: int = 1):
    d = _load("leverage", {})
    u = d.setdefault(str(user_id), {})
    u[iso] = max(0, min(5, u.get(iso, 0) + n))
    db.set_setting("leverage", json.dumps(d))

"""
HISTWARS.PY — автоматические исторические войны при выборе года РП.

Когда админ задаёт год (/year ...), бот поднимает межгосударственные войны,
которые уже шли в этом году в реальной истории: Первая и Вторая мировые,
Корейская, Вьетнамская, Ирано-иракская и т.д. В /wars они сразу доступны как
обычные войны: состояние war_state заполнено фронтом/силами/сводкой, союзники
прописаны, а свободные страны дальше ведут их сами через aiwars.

При переходе года (тик событий) старые исторические войны завершаются, новые —
появляются. Если игроки сами заключили мир, тик не возобновляет войну; повторный
/year снова включает исторические войны выбранного года.
"""
import json
import logging

import database as db
import world
from worldbank import ISO_RU

log = logging.getLogger(__name__)


def _allies(items, year):
    out = []
    for item in items or []:
        if isinstance(item, (list, tuple)):
            iso = item[0] if item else ""
            y0 = int(item[1]) if len(item) > 1 and item[1] is not None else 0
            y1 = int(item[2]) if len(item) > 2 and item[2] is not None else 9999
        else:
            iso, y0, y1 = item, 0, 9999
        iso = str(iso or "").upper()
        if iso and y0 <= year <= y1 and iso not in out:
            out.append(iso)
    return out


def _text(value, year):
    try:
        return value(year) if callable(value) else str(value or "")
    except Exception:
        return str(value or "")


def _ww2_front(year):
    parts = []
    if year <= 1940:
        parts.append("Западный фронт: бои во Франции, Бельгии и Нидерландах; Германия наступает в Европе.")
    else:
        parts.append("Западный фронт: бои за Францию, Бенилюкс и Германию; высадка союзников.")
    if year >= 1941:
        parts.append("Восточный фронт: тяжёлые бои от Балтики до Чёрного моря.")
    if year >= 1943:
        parts.append("Средиземноморье: бои в Италии и Северной Африке.")
    return " ".join(parts)


CATALOG = [
    {"id": "ww1", "y0": 1917, "y1": 1918, "a": "DEU", "b": "FRA",
     "a_allies": ["AUT", "TUR", "BGR"],
     "b_allies": ["GBR", "RUS", "ITA", "USA", "SRB", "BEL", "ROU"],
     "title": "Первая мировая война",
     "front": "Западный фронт во Франции и Бельгии и Восточный фронт в Прибалтике, Галиции и Румынии: позиционная война и крупные наступления.",
     "forces": "Массовые армии воюющих коалиций; миллионы солдат на фронтах.",
     "summary": "Германия и её союзники воюют против Франции, Британии, России и их союзников."},
    {"id": "pol_sov", "y0": 1919, "y1": 1921, "a": "POL", "b": "RUS",
     "title": "Польско-советская война",
     "front": "Бои идут на территории Украины, Белоруссии и в районе Варшавы.",
     "forces": "Польские и советские армии.",
     "summary": "Польша и Советская Россия спорят за Украину и Белоруссию."},
    {"id": "italo_ethiopian", "y0": 1935, "y1": 1936, "a": "ITA", "b": "ETH",
     "title": "Итало-эфиопская война",
     "front": "Итальянские войска наступают из Эритреи и Сомали на Аддис-Абебу.",
     "forces": "Итальянская экспедиционная армия против эфиопских войск.",
     "summary": "Италия ведёт войну за контроль над Эфиопией."},
    {"id": "sino_japanese", "y0": 1937, "y1": 1945, "a": "JPN", "b": "CHN",
     "title": "Японо-китайская война",
     "front": "Бои в Северном и Центральном Китае, на побережье и в Бирме; партизанская война.",
     "forces": "Японская армия и флот против китайских войск.",
     "summary": "Япония воюет против Китая на материке."},
    {"id": "ww2", "y0": 1939, "y1": 1945, "a": "DEU", "b": "GBR",
     "a_allies": [("ITA", 1940, 1943), ("HUN", 1941, 1944), ("ROU", 1941, 1944),
                  ("FIN", 1941, 1944), ("BGR", 1941, 1944)],
     "b_allies": ["FRA", "POL", ("RUS", 1941, 1945), ("USA", 1941, 1945)],
     "title": "Вторая мировая война",
     "front": _ww2_front,
     "forces": "Миллионы солдат на всех фронтах; тотальная мобилизация экономик.",
     "summary": "Германия и её союзники воюют против Британии, Франции, Польши, СССР и США."},
    {"id": "winter_war", "y0": 1939, "y1": 1940, "a": "RUS", "b": "FIN",
     "title": "Советско-финская война (Зимняя война)",
     "front": "Бои на Карельском перешейке и в северных районах Финляндии.",
     "forces": "Советские и финские войска.",
     "summary": "Советский Союз требует у Финляндии территорию и перешёл к войне."},
    {"id": "pacific_war", "y0": 1941, "y1": 1945, "a": "JPN", "b": "USA",
     "b_allies": ["GBR", "AUS", "CHN"],
     "title": "Война на Тихом океане",
     "front": "Морские сражения и десанты на Тихом океане, Филиппинах и в Юго-Восточной Азии.",
     "forces": "Флоты и армии США, Японии и союзников.",
     "summary": "Япония и США воюют на Тихом океане."},
    {"id": "arab_israel", "y0": 1948, "y1": 1949, "a": "ISR", "b": "EGY",
     "b_allies": ["SYR", "JOR", "IRQ", "LBN"],
     "title": "Арабо-израильская война 1948 года",
     "front": "Бои идут на Синае, в Галилее и вокруг Иерусалима.",
     "forces": "Израильские силы против армий арабских государств.",
     "summary": "После провозглашения Израиля соседние арабские страны вступили в войну."},
    {"id": "korea", "y0": 1950, "y1": 1953, "a": "PRK", "b": "KOR",
     "a_allies": ["CHN", "RUS"],
     "b_allies": ["USA", "GBR", "FRA", "TUR"],
     "title": "Корейская война",
     "front": "Бои идут на Корейском полуострове: Сеул, Пхеньян, линия фронта у 38-й параллели.",
     "forces": "Корейские армии и силы ООН против КНДР и её союзников.",
     "summary": "Север и Юг Кореи воюют при поддержке великих держав."},
    {"id": "vietnam", "y0": 1965, "y1": 1973, "a": "VNM", "b": "USA",
     "a_allies": ["RUS", "CHN"],
     "b_allies": ["KOR", "AUS", "THA"],
     "title": "Война во Вьетнаме",
     "front": "Бои в джунглях и дельтах Вьетнама; авиаудары и партизанская война.",
     "forces": "Армия Северного Вьетнама и партизаны против войск США и союзников.",
     "summary": "США и их союзники воюют против Северного Вьетнама."},
    {"id": "six_day", "y0": 1967, "y1": 1967, "a": "ISR", "b": "EGY",
     "b_allies": ["SYR", "JOR", "IRQ"],
     "title": "Шестидневная война",
     "front": "Быстрые бои на Синае, Западном берегу и Голанских высотах.",
     "forces": "Израильская армия против армий Египта, Сирии и Иордании.",
     "summary": "Израиль воюет против Египта, Сирии и Иордании."},
    {"id": "yom_kippur", "y0": 1973, "y1": 1973, "a": "ISR", "b": "EGY",
     "b_allies": ["SYR", "JOR", "IRQ"],
     "title": "Война Судного дня",
     "front": "Бои на Синае и Голанских высотах после внезапного наступления Египта и Сирии.",
     "forces": "Израиль против Египта, Сирии и их союзников.",
     "summary": "Египет и Сирия атаковали Израиль в день Судного дня."},
    {"id": "soviet_afghan", "y0": 1979, "y1": 1989, "a": "RUS", "b": "AFG",
     "title": "Война в Афганистане",
     "front": "Бои по всей стране: города, горные дороги и партизанские районы.",
     "forces": "Советские войска и правительственная армия против моджахедов.",
     "summary": "СССР ввёл войска в Афганистан и ведёт долгую войну."},
    {"id": "iran_iraq", "y0": 1980, "y1": 1988, "a": "IRQ", "b": "IRN",
     "title": "Ирано-иракская война",
     "front": "Позиционные бои на границе, у Персидского залива и вокруг городов.",
     "forces": "Армии Ирака и Ирана.",
     "summary": "Ирак и Иран ведут затяжную пограничную войну."},
    {"id": "falklands", "y0": 1982, "y1": 1982, "a": "ARG", "b": "GBR",
     "title": "Фолклендская война",
     "front": "Морские и сухопутные бои за Фолклендские острова в Южной Атлантике.",
     "forces": "Аргентинские гарнизоны и флот против британской оперативной группы.",
     "summary": "Аргентина и Британия воюют за Фолклендские острова."},
    {"id": "gulf_war", "y0": 1990, "y1": 1991, "a": "IRQ", "b": "KWT",
     "b_allies": ["USA", "GBR", "FRA", "SAU", "EGY", "SYR"],
     "title": "Война в Персидском заливе",
     "front": "Иракская оккупация Кувейта и контрнаступление коалиции в пустыне.",
     "forces": "Иракская армия против коалиции во главе с США.",
     "summary": "Ирак захватил Кувейт; коалиция требует вывода войск."},
    {"id": "yugoslavia", "y0": 1991, "y1": 1995, "a": "SRB", "b": "HRV",
     "b_allies": [("SVN", 1991, 1991), ("BIH", 1992, 1995)],
     "title": "Войны в Югославии",
     "front": "Бои и этнические конфликты в Хорватии, Боснии и Герцеговине и других республиках.",
     "forces": "Югославская армия и местные силы против республиканских армий.",
     "summary": "После распада Югославии начались войны между республиками."},
    {"id": "iraq_war", "y0": 2003, "y1": 2011, "a": "USA", "b": "IRQ",
     "a_allies": ["GBR", "AUS", "POL"],
     "title": "Иракская война",
     "front": "Вторжение коалиции в Ирак, взятие Багдада и последующая оккупация.",
     "forces": "Войска США и союзников против иракской армии и повстанцев.",
     "summary": "США и союзники вторглись в Ирак."},
]


def active_wars(year: int) -> list:
    """Список исторических войн, активных в указанном году (союзники — по годам)."""
    y = int(year)
    out = []
    for s in CATALOG:
        if not (int(s["y0"]) <= y <= int(s["y1"])):
            continue
        a, b = str(s["a"]).upper(), str(s["b"]).upper()
        if not a or not b or a == b:
            continue
        al_a = [x for x in _allies(s.get("a_allies"), y) if x not in (a, b)]
        al_b = [x for x in _allies(s.get("b_allies"), y) if x not in (a, b) and x not in al_a]
        out.append({
            "id": s["id"], "a": a, "b": b, "a_allies": al_a, "b_allies": al_b,
            "title": str(s.get("title") or s["id"]),
            "front": _text(s.get("front"), y),
            "forces": _text(s.get("forces"), y),
            "summary": _text(s.get("summary"), y),
        })
    return out


def _seeded() -> list:
    raw = world._load("hist_wars_seeded", [])
    return [dict(x) for x in raw if isinstance(x, dict)] if isinstance(raw, list) else []


def _save_seeded(rows: list):
    db.set_setting("hist_wars_seeded", json.dumps(rows, ensure_ascii=False))


def _closed() -> set:
    raw = world._load("hist_wars_closed", [])
    return {str(x) for x in raw} if isinstance(raw, list) else set()


def _save_closed(ids):
    db.set_setting("hist_wars_closed", json.dumps(sorted(ids), ensure_ascii=False))


def _clean_ai_state(a: str, b: str):
    try:
        st = world._load("aiwar_state", {})
        changed = False
        for k in list(st):
            if set(str(k).split("|")) == {a, b}:
                st.pop(k, None)
                changed = True
        if changed:
            db.set_setting("aiwar_state", json.dumps(st, ensure_ascii=False))
    except Exception:
        log.debug("Не удалось очистить aiwar_state", exc_info=True)


def _claim_text(spec: dict) -> str:
    na, nb = ISO_RU.get(spec["a"], spec["a"]), ISO_RU.get(spec["b"], spec["b"])
    parts = [f"Идёт {spec['title']}: {na} против {nb}."]
    if spec.get("a_allies"):
        parts.append(f"Союзники {na}: " + ", ".join(ISO_RU.get(x, x) for x in spec["a_allies"]) + ".")
    if spec.get("b_allies"):
        parts.append(f"Союзники {nb}: " + ", ".join(ISO_RU.get(x, x) for x in spec["b_allies"]) + ".")
    return " ".join(parts)


def spec_line(spec: dict) -> str:
    """Короткая HTML-строка для ответа /year и сводок."""
    na, nb = ISO_RU.get(spec["a"], spec["a"]), ISO_RU.get(spec["b"], spec["b"])
    extra = []
    if spec.get("a_allies"):
        extra.append("союзники " + na + ": " + ", ".join(ISO_RU.get(x, x) for x in spec["a_allies"]))
    if spec.get("b_allies"):
        extra.append("союзники " + nb + ": " + ", ".join(ISO_RU.get(x, x) for x in spec["b_allies"]))
    tail = (" — " + "; ".join(extra)) if extra else ""
    return f"<b>{spec['title']}</b>: {na} ↔ {nb}{tail}"


def sync(year: int, force: bool = False) -> dict:
    """Синхронизировать исторические войны с годом. Вызывать через db.arun."""
    y = int(year)
    desired = active_wars(y)
    desired_by_id = {s["id"]: s for s in desired}
    old = _seeded()
    closed = set() if force else _closed()
    keep, started, updated, ended, results = [], [], [], [], []

    for rec in old:
        rid = str(rec.get("id") or "")
        a, b = str(rec.get("a") or "").upper(), str(rec.get("b") or "").upper()
        spec = desired_by_id.get(rid)
        if spec and (spec["a"], spec["b"]) == (a, b):
            continue
        if a and b:
            if (a, b) in world.wars() or (b, a) in world.wars():
                world.end_war(a, b)
            db.war_delete_pair(a, b)
            _clean_ai_state(a, b)
            ended.append({"id": rid, "title": str(rec.get("title") or rid), "a": a, "b": b})

    for spec in desired:
        a, b = spec["a"], spec["b"]
        old_rec = next((r for r in old if str(r.get("id")) == spec["id"]
                        and str(r.get("a") or "").upper() == a
                        and str(r.get("b") or "").upper() == b), None)
        war_on = (a, b) in world.wars() or (b, a) in world.wars()
        if old_rec:
            if war_on:
                world.set_allies(a, b, spec["a_allies"], spec["b_allies"])
                wid = db.war_get_or_create(a, b)
                w = db.war_get(wid)
                if w and int(w.get("turn") or 0) == 0 and db.war_pending_count(wid) == 0:
                    db.war_restore(wid, spec["front"], spec["forces"], spec["summary"], 0, 0, "", "")
                keep.append({"id": spec["id"], "a": a, "b": b, "year": y, "title": spec["title"]})
                updated.append(spec)
                results.append({"action": "updated", **spec})
                continue
            db.war_delete_pair(a, b)
            _clean_ai_state(a, b)
            if not force:
                closed.add(spec["id"])
                ended.append({"id": spec["id"], "title": spec["title"], "a": a, "b": b})
                results.append({"action": "closed", **spec})
                continue
        elif war_on:
            results.append({"action": "existing", **spec})
            continue
        elif not force and spec["id"] in closed:
            results.append({"action": "closed", **spec})
            continue
        try:
            ann = world.annexed_map()
        except Exception:
            ann = {}
        if a in ann or b in ann:
            results.append({"action": "annexed", **spec})
            continue
        world.add_war(a, b)
        world.set_allies(a, b, spec["a_allies"], spec["b_allies"])
        wid = db.war_get_or_create(a, b)
        db.war_restore(wid, spec["front"], spec["forces"], spec["summary"], 0, 0, "", "")
        try:
            t = world.tension()
            for iso in [a, b, *spec["a_allies"], *spec["b_allies"]]:
                world.bump(t, iso, 18 if iso in (a, b) else 8)
            world.save_tension(t)
        except Exception:
            log.debug("Не удалось поднять напряжённость для исторической войны", exc_info=True)
        try:
            na = ISO_RU.get(a, a)
            db.add_fact(f"world_{na.lower()}", _claim_text(spec), 0, "rp_war", y)
        except Exception:
            log.debug("Не удалось записать факт исторической войны", exc_info=True)
        keep.append({"id": spec["id"], "a": a, "b": b, "year": y, "title": spec["title"]})
        started.append(spec)
        results.append({"action": "started", **spec})

    _save_seeded(keep)
    _save_closed(closed)
    db.set_setting("hist_wars_year", str(y))
    try:
        import economy
        economy.invalidate()
    except Exception:
        pass
    return {"year": y, "active": desired, "started": started, "updated": updated,
            "ended": ended, "results": results, "closed": sorted(closed)}


async def tick(bot=None):
    """Автосинхронизация при смене года РП (вызывается из events.tick)."""
    try:
        from rptime import get_rp_datetime
        year = get_rp_datetime().get("year")
        if not year:
            return
        y = int(year)
        if db.get_setting("hist_wars_year") == str(y):
            return
        res = await db.arun(sync, y, False)
        if bot is not None and res.get("started"):
            try:
                from events import publish
                lines = [f"🎭 <b>ИСТОРИЧЕСКИЕ ВОЙНЫ · {y}</b>", "━━━━━━━━━━━━━━━━", ""]
                lines += ["⚔️ " + spec_line(s) for s in res["started"]]
                await publish(bot, "\n".join(lines), notify_kind="war")
            except Exception:
                log.debug("Не удалось опубликовать сводку исторических войн", exc_info=True)
    except Exception:
        log.exception("Исторические войны: тик не удался")

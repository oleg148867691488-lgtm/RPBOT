"""
WIKIPHOTO.PY — главное фото из Википедии для исторических событий.

Бот берёт статью (название вписано вручную для надёжности), запрашивает у Википедии краткое описание и берёт картинку статьи.
Саму картинку Telegram скачивает по ссылке, бот её у себя не хранит. Результат запоминается, чтобы не дёргать Википедию снова.
Для терактов, нападений, войн и катастроф фото не ищется (там нужна сдержанность). Нет картинки или сбой — новость идёт просто текстом.
В подписи указывается источник.
"""
import json
import logging
import re
from urllib.parse import quote

import config as C
import database as db
import world
from netclient import get_client

log = logging.getLogger(__name__)
API = "https://ru.wikipedia.org/api/rest_v1/page/summary/"
# правила Викимедиа: «название/версия (контакт) библиотека». Без контакта часть запросов получает 403
UA = {"User-Agent": f"RPBOT/1.0 ({C.WIKI_CONTACT}) python-httpx", "Accept": "application/json"}
ACTION = "https://ru.wikipedia.org/w/api.php"
GOOD_EXT = re.compile(r"\.(?:jpe?g|png|webp)(?:\?|$)", re.I)

# id события → название статьи в русской Википедии
WIKI = {
    "revolution_1905": "Революция 1905—1907 годов в России", "young_turks": "Младотурецкая революция", "xinhai": "Синьхайская революция",
    "rev_1917": "Февральская революция", "armistice_1918": "Компьенское перемирие (1918)", "versailles": "Версальский договор",
    "league": "Лига Наций", "washington_conf": "Вашингтонская конференция (1921—1922)", "genoa": "Генуэзская конференция",
    "locarno": "Локарнские договоры", "crash_1929": "Великая депрессия", "london_naval": "Лондонская военно-морская конференция (1930)",
    "munich": "Мюнхенское соглашение", "tehran": "Тегеранская конференция", "bretton_woods": "Бреттон-Вудская конференция",
    "yalta": "Ялтинская конференция", "potsdam": "Потсдамская конференция", "un_founded": "Организация Объединённых Наций",
    "nuremberg": "Нюрнбергский процесс", "coldwar_start": "Холодная война", "india_partition": "Раздел Британской Индии",
    "marshall": "План Маршалла", "berlin_blockade": "Блокада Западного Берлина", "nato": "НАТО", "prc": "Китайская Народная Республика",
    "berlin_wall": "Берлинская стена", "cuba_1962": "Карибский кризис", "cultural_rev": "Культурная революция в Китае",
    "prague_spring": "Пражская весна", "may_68": "События мая 1968 года во Франции", "oil_1973": "Нефтяной кризис 1973 года",
    "iran_1979": "Исламская революция в Иране", "wall_fall": "Падение Берлинской стены", "yugoslavia": "Распад Югославии",
    "ussr_collapse": "Распад СССР", "asia_crisis": "Азиатский финансовый кризис", "russia_default": "Дефолт в России (1998)",
    "dotcom": "Пузырь доткомов", "crisis_2008": "Мировой финансовый кризис (2008—2009)", "arab_spring": "Арабская весна",
    "brexit": "Референдум о членстве Великобритании в Европейском союзе (2016)",
    # не кровавые сюжеты: берётся только главное фото статьи (его выбирает сама Википедия: общий вид, без пострадавших)
    "boxer": "Ихэтуаньское восстание", "carnation": "Революция гвоздик", "velvet": "Бархатная революция", "reunification": "Объединение Германии",
    "pearl": "Нападение на Пёрл-Харбор", "sept11": "Террористические акты 11 сентября 2001 года",
    "chernobyl": "Авария на Чернобыльской АЭС", "fukushima": "Авария на АЭС «Фукусима-1»", "katrina": "Ураган «Катрина»",
}
# теракты, нападения, войны и катастрофы: фото не ищем
NO_PHOTO = {"sarajevo", "mukden", "marco_polo", "korea_1950", "six_day", "israel_1948", "kuwait", "afghan_1979", "tonkin",
            "madrid", "paris_2015", "crocus", "tsunami_2004", "haiti_2010", "covid", "spanish_civil", "hungary_1956", "suez", "saigon"}


def enabled() -> bool:
    return db.get_setting("history_photo", "on") != "off"


def violent_enabled() -> bool:
    """Фото к терактам, войнам и катастрофам (по умолчанию включены). Берётся только главное фото статьи, а оно у Википедии обычно без пострадавших."""
    return db.get_setting("photo_violent", "on") != "off"


async def _fetch(title: str):
    """(HTTP-статус, ссылка на фото или None). Редиректы Википедии (переименованные статьи) обязательно проходим."""
    url = API + quote(title.replace(" ", "_"), safe="()_,—-")
    resp = await get_client().get(url, headers=UA, timeout=10.0, follow_redirects=True)
    if resp.status_code == 200:
        return 200, _pick(resp.json())
    if resp.status_code in (403, 429, 500, 502, 503):                 # запасной путь: обычный API Википедии (у него другие лимиты)
        r2 = await get_client().get(ACTION, headers=UA, timeout=10.0, follow_redirects=True, params={
            "action": "query", "format": "json", "prop": "pageimages", "piprop": "original|thumbnail", "pithumbsize": 960,
            "redirects": 1, "titles": title})
        if r2.status_code == 200:
            pages = (r2.json().get("query") or {}).get("pages") or {}
            for p in pages.values():
                if "missing" in p:
                    return 404, None
                for key in ("original", "thumbnail"):
                    src = (p.get(key) or {}).get("source") or ""
                    if src and GOOD_EXT.search(src) and not (key == "original" and (p[key].get("width") or 0) > 3000):
                        return 200, src
                return 200, None
            return 200, None
        return r2.status_code, None
    return resp.status_code, None


async def _lookup(key: str, title: str):
    """Фото по названию статьи с кэшем. Запоминаем только твёрдые ответы (есть фото или статьи/картинки нет); сбои не кэшируем."""
    cache = world._load("wiki_cache", {})
    if key in cache:
        return cache[key] or None
    try:
        status, url = await _fetch(title)
    except Exception as e:
        log.warning("Википедия: запрос «%s» не удался (%s)", title, type(e).__name__)
        return None
    if status not in (200, 404):
        log.warning("Википедия: «%s» вернула HTTP %s — попробуем позже", title, status)
        return None
    cache[key] = url or ""
    await db.arun(db.set_setting, "wiki_cache", json.dumps(cache, ensure_ascii=False))
    return url


def _pick(data: dict):
    """Лучшая ссылка на фото из ответа Википедии (без SVG, карт и схем)."""
    for key in ("originalimage", "thumbnail"):
        src = (data.get(key) or {}).get("source") or ""
        if src and GOOD_EXT.search(src):
            if key == "thumbnail":                              # миниатюра 320px мелковата — просим 960px
                src = re.sub(r"/(\d+)px-", "/960px-", src, count=1)
            elif (data.get(key) or {}).get("width", 0) > 3000:  # слишком огромный оригинал Telegram не примет — берём миниатюру
                continue
            return src
    return None


# статьи для событий «тяжёлых» сюжетов (теракты, войны, катастрофы) — используются, если включено /history photo violent on
WIKI_VIOLENT = {
    "sarajevo": "Сараевское убийство", "mukden": "Мукденский инцидент", "marco_polo": "Инцидент на мосту Марко Поло",
    "korea_1950": "Корейская война", "six_day": "Шестидневная война", "israel_1948": "Первая арабо-израильская война",
    "kuwait": "Вторжение Ирака в Кувейт", "afghan_1979": "Афганская война (1979—1989)", "tonkin": "Тонкинский инцидент",
    "madrid": "Террористические акты в Мадриде 11 марта 2004 года", "paris_2015": "Террористические акты в Париже 13 ноября 2015 года",
    "crocus": "Теракт в «Крокус Сити Холле»", "tsunami_2004": "Землетрясение в Индийском океане (2004)", "haiti_2010": "Землетрясение на Гаити (2010)",
    "covid": "Пандемия COVID-19", "spanish_civil": "Гражданская война в Испании", "hungary_1956": "Венгерское восстание 1956 года",
    "suez": "Суэцкий кризис", "saigon": "Падение Сайгона", "beirut_2020": "Взрыв в порту Бейрута", "flu_1918": "Испанский грипп",
    "ebola": "Эпидемия лихорадки Эбола в Западной Африке", "turkey_quake": "Землетрясение в Турции и Сирии (2023)",
    "deepwater": "Взрыв на нефтяной платформе Deepwater Horizon", "taliban_2021": "Взятие Кабула (2021)",
}
# виды обычных событий с насилием или бедствием: к ним прикладывается общий вид столицы (без людей), если включено violent
VIOLENT_KINDS = {"terror", "attack", "military", "war", "coup", "incident", "shock", "disaster", "pandemic", "refugees", "crime",
                 "infra_hit", "blockade", "drills", "spy", "death", "industrial"}


async def find(eid: str):
    """Ссылка на фото события или None."""
    if not enabled():
        return None
    if eid in WIKI and eid not in NO_PHOTO:
        return await _lookup(eid, WIKI[eid])
    if eid in WIKI_VIOLENT and violent_enabled():
        return await _lookup(eid, WIKI_VIOLENT[eid])
    return None


# ---------------------------------------------------------------- обычные события: фото столицы страны
# ISO → статья о столице в русской Википедии (нет фото или статьи — новость идёт текстом)
CAPITALS = {
    "AFG": "Кабул", "AGO": "Луанда", "ALB": "Тирана", "AND": "Андорра-ла-Велья", "ARE": "Абу-Даби", "ARG": "Буэнос-Айрес", "ARM": "Ереван",
    "ATG": "Сент-Джонс (Антигуа и Барбуда)", "AUS": "Канберра", "AUT": "Вена", "AZE": "Баку", "BEL": "Брюссель", "BEN": "Порто-Ново",
    "BFA": "Уагадугу", "BGD": "Дакка", "BGR": "София", "BHR": "Манама", "BHS": "Нассау", "BIH": "Сараево", "BLR": "Минск", "BLZ": "Бельмопан",
    "BOL": "Сукре", "BRA": "Бразилиа", "BRB": "Бриджтаун", "BRN": "Бандар-Сери-Бегаван", "BTN": "Тхимпху", "BWA": "Габороне", "CAF": "Банги",
    "CAN": "Оттава", "CHE": "Берн", "CHL": "Сантьяго", "CHN": "Пекин", "CIV": "Ямусукро", "CMR": "Яунде", "COD": "Киншаса", "COG": "Браззавиль",
    "COL": "Богота", "CPV": "Прая", "CRI": "Сан-Хосе (Коста-Рика)", "CUB": "Гавана", "CYP": "Никосия", "CZE": "Прага", "DEU": "Берлин",
    "DJI": "Джибути (город)", "DNK": "Копенгаген", "DOM": "Санто-Доминго", "DZA": "Алжир (город)", "ECU": "Кито", "EGY": "Каир", "ERI": "Асмэра",
    "ESP": "Мадрид", "EST": "Таллин", "ETH": "Аддис-Абеба", "FIN": "Хельсинки", "FJI": "Сува", "FRA": "Париж", "GAB": "Либревиль",
    "GBR": "Лондон", "GEO": "Тбилиси", "GHA": "Аккра", "GIN": "Конакри", "GMB": "Банжул", "GNB": "Бисау", "GNQ": "Малабо", "GRC": "Афины",
    "GRD": "Сент-Джорджес", "GTM": "Гватемала (город)", "GUY": "Джорджтаун", "HND": "Тегусигальпа", "HRV": "Загреб", "HTI": "Порт-о-Пренс",
    "HUN": "Будапешт", "IDN": "Джакарта", "IND": "Нью-Дели", "IRL": "Дублин", "IRN": "Тегеран", "IRQ": "Багдад", "ISL": "Рейкьявик",
    "ISR": "Иерусалим", "ITA": "Рим", "JAM": "Кингстон (Ямайка)", "JOR": "Амман", "JPN": "Токио", "KAZ": "Астана", "KEN": "Найроби",
    "KGZ": "Бишкек", "KHM": "Пномпень", "KOR": "Сеул", "KWT": "Эль-Кувейт", "LAO": "Вьентьян", "LBN": "Бейрут", "LBR": "Монровия",
    "LBY": "Триполи", "LCA": "Кастри", "LIE": "Вадуц", "LKA": "Шри-Джаяварденепура-Котте", "LSO": "Масеру", "LTU": "Вильнюс", "LUX": "Люксембург (город)",
    "LVA": "Рига", "MAR": "Рабат", "MCO": "Монако (город)", "MDA": "Кишинёв", "MDG": "Антананариву", "MDV": "Мале", "MEX": "Мехико",
    "MKD": "Скопье", "MLI": "Бамако", "MLT": "Валлетта", "MMR": "Нейпьито", "MNE": "Подгорица", "MNG": "Улан-Батор", "MOZ": "Мапуту",
    "MRT": "Нуакшот", "MUS": "Порт-Луи", "MWI": "Лилонгве", "MYS": "Куала-Лумпур", "NAM": "Виндхук", "NER": "Ниамей", "NGA": "Абуджа",
    "NIC": "Манагуа", "NLD": "Амстердам", "NOR": "Осло", "NPL": "Катманду", "NZL": "Веллингтон", "OMN": "Маскат", "PAK": "Исламабад",
    "PAN": "Панама (город)", "PER": "Лима", "PHL": "Манила", "PNG": "Порт-Морсби", "POL": "Варшава", "PRK": "Пхеньян", "PRT": "Лиссабон",
    "PRY": "Асунсьон", "PSE": "Рамалла", "QAT": "Доха", "ROU": "Бухарест", "RUS": "Москва", "RWA": "Кигали", "SAU": "Эр-Рияд", "SDN": "Хартум",
    "SEN": "Дакар", "SGP": "Сингапур", "SLE": "Фритаун", "SLV": "Сан-Сальвадор", "SMR": "Сан-Марино (город)", "SOM": "Могадишо",
    "SRB": "Белград", "SSD": "Джуба", "SUR": "Парамарибо", "SVK": "Братислава", "SVN": "Любляна", "SWE": "Стокгольм", "SWZ": "Мбабане",
    "SYC": "Виктория (Сейшельские Острова)", "SYR": "Дамаск", "TCD": "Нджамена", "TGO": "Ломе", "THA": "Бангкок", "TJK": "Душанбе",
    "TKM": "Ашхабад", "TLS": "Дили", "TTO": "Порт-оф-Спейн", "TUN": "Тунис (город)", "TUR": "Анкара", "TWN": "Тайбэй", "TZA": "Додома",
    "UGA": "Кампала", "UKR": "Киев", "URY": "Монтевидео", "USA": "Вашингтон", "UZB": "Ташкент", "VAT": "Ватикан", "VEN": "Каракас",
    "VNM": "Ханой", "VUT": "Порт-Вила", "YEM": "Сана", "ZAF": "Претория", "ZMB": "Лусака", "ZWE": "Хараре",
}
# виды событий, к которым уместно общее фото города (без насилия, пострадавших и толпы)
PHOTO_KINDS = {"diplomacy", "alliance", "market", "election", "trade_war", "sport", "culture", "tech", "space", "energy", "harvest",
               "boom", "recession", "aid", "holiday", "discovery", "deposit", "referendum", "embassy", "leak", "decree",
               "protest", "strike", "propaganda", "corruption", "cyber", "blackout", "separatism"}


def events_enabled() -> bool:
    return db.get_setting("events_photo", "on") != "off"


async def find_city(iso: str):
    """Фото столицы страны для обычного события (общий вид города). None — нет статьи, фото или Википедия недоступна."""
    title = CAPITALS.get(iso)
    if not title or not events_enabled():
        return None
    return await _lookup(f"cap_{iso}", title)


async def wikitest_command(update, context):
    """/wikitest Страна или id события — диагностика: где именно пропадает фото (Википедия, картинка, отправка в Telegram)."""
    from auth import is_staff
    from tg import safe_reply
    from worldbank import ISO_RU, find_countries
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        return
    arg = " ".join(context.args or []).strip()
    if arg in WIKI:
        title, kind = WIKI[arg], f"событие {arg}"
    else:
        iso = (find_countries(arg) or [None])[0]
        title, kind = CAPITALS.get(iso), f"столица: {ISO_RU.get(iso, arg)}"
    if not title:
        await safe_reply(msg, "Пример: <code>/wikitest Германия</code> или <code>/wikitest yalta</code>")
        return
    lines = [f"🔎 <b>{kind}</b>", f"Статья: {title}"]
    try:
        status, url = await _fetch(title)
        lines.append(f"Википедия: HTTP <b>{status}</b>")
        if status in (403, 429):
            lines.append("ℹ️ Википедия отклонила запрос и с запасного пути. Задай WIKI_CONTACT (твоя почта или сайт) в переменных окружения бота "
                         "и перезапусти; если не поможет, возможно, IP сервера у неё в блоке (частое дело у хостингов).")
        lines.append(f"Фото: {url or 'нет подходящей картинки (карта, схема или её нет)'}")
    except Exception as e:
        await safe_reply(msg, "\n".join(lines + [f"❌ Запрос не удался: {type(e).__name__}. Скорее всего с сервера бота нет доступа к wikipedia.org."]))
        return
    if url:
        try:
            await context.bot.send_photo(chat_id=msg.chat.id, photo=url, caption="Проверка отправки фото")
            lines.append("Telegram: ✅ фото отправилось")
        except Exception as e:
            lines.append(f"Telegram: ❌ не смог отправить ({type(e).__name__}: {e})")
    lines.append(f"Фото в новостях: <b>{'включены' if enabled() and events_enabled() else 'выключены'}</b>")
    await safe_reply(msg, "\n".join(lines))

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

import database as db
import world
from netclient import get_client

log = logging.getLogger(__name__)
API = "https://ru.wikipedia.org/api/rest_v1/page/summary/"
UA = {"User-Agent": "RPBOT/1.0 (hobby roleplay bot; Telegram)"}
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
    "pearl": "Нападение на Пёрл-Харбор", "sept11": "Террористические акты 11 сентября 2001 года",
    "chernobyl": "Авария на Чернобыльской АЭС", "fukushima": "Авария на АЭС «Фукусима-1»", "katrina": "Ураган «Катрина»",
}
# теракты, нападения, войны и катастрофы: фото не ищем
NO_PHOTO = {"sarajevo", "mukden", "marco_polo", "korea_1950", "six_day", "israel_1948", "kuwait", "afghan_1979", "tonkin",
            "madrid", "paris_2015", "crocus", "tsunami_2004", "haiti_2010", "covid", "spanish_civil", "hungary_1956", "suez", "saigon"}


def enabled() -> bool:
    return db.get_setting("history_photo", "on") != "off"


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


async def find(eid: str):
    """Ссылка на фото события или None."""
    if not enabled() or eid in NO_PHOTO or eid not in WIKI:
        return None
    cache = world._load("wiki_cache", {})
    if eid in cache:
        return cache[eid] or None
    url = None
    try:
        resp = await get_client().get(API + quote(WIKI[eid].replace(" ", "_"), safe="()_,—"), headers=UA, timeout=10.0)
        if resp.status_code == 200:
            url = _pick(resp.json())
    except Exception as e:
        log.warning("Википедия недоступна: %s", type(e).__name__)
        return None                                            # сбой не кэшируем — попробуем в другой раз
    cache[eid] = url or ""
    await db.arun(db.set_setting, "wiki_cache", json.dumps(cache, ensure_ascii=False))
    return url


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
               "boom", "recession", "aid", "holiday", "discovery", "deposit", "referendum", "embassy", "leak", "decree"}


def events_enabled() -> bool:
    return db.get_setting("events_photo", "on") != "off"


async def find_city(iso: str):
    """Фото столицы страны для обычного события (общий вид города). None — нет статьи, фото или Википедия недоступна."""
    title = CAPITALS.get(iso)
    if not title or not events_enabled():
        return None
    key = f"cap_{iso}"
    cache = world._load("wiki_cache", {})
    if key in cache:
        return cache[key] or None
    url = None
    try:
        resp = await get_client().get(API + quote(title.replace(" ", "_"), safe="()_,—-"), headers=UA, timeout=10.0)
        if resp.status_code == 200:
            url = _pick(resp.json())
    except Exception as e:
        log.warning("Википедия недоступна: %s", type(e).__name__)
        return None
    cache[key] = url or ""
    await db.arun(db.set_setting, "wiki_cache", json.dumps(cache, ensure_ascii=False))
    return url

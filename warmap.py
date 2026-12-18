"""
WARMAP.PY — реалистичная карта театра войны.

Использует локальные Natural Earth GeoJSON: world_countries.geojson, world_admin1.geojson
и world_places.geojson, а для исторических лет РП — упрощённые границы historical-basemaps
(1900–2010, world_historical.json.gz). Без интернета рисует контуры стран, настоящие границы областей,
столицы, малые города/посёлки, линию фронта, стрелки, ядерные эпицентры и шлейфы осадков,
понятную легенду. Pillow обязателен.
"""
import gzip
import io
import json
import logging
import math
import os
import random
import re
import unicodedata
from contextvars import ContextVar
from functools import lru_cache

import geo
import world
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)

W, H = 1600, 1000
MAP = (54, 150, 1546, 828)
OCEAN_TOP = (6, 16, 32)
OCEAN_BOTTOM = (10, 42, 68)
GRID = (34, 78, 105)
LAND = (42, 58, 58)
LAND_EDGE = (16, 34, 42)
NEUTRAL = (50, 72, 68)
A_FILL = (130, 45, 54)
A_EDGE = (255, 92, 96)
B_FILL = (34, 72, 126)
B_EDGE = (88, 164, 255)
A_OCC_FILL = (190, 62, 66)
B_OCC_FILL = (48, 108, 190)
GOLD = (255, 205, 103)
WHITE = (242, 247, 251)
MUTED = (167, 191, 207)
DARK = (7, 14, 25)
CAP = (255, 224, 129)

# русские подписи для частых городов Natural Earth (сам слой хранит латиницу)
CITY_RU = {
    "Kyiv": "Киев", "Kiev": "Киев", "Kharkiv": "Харьков", "Dnipro": "Днепр", "Donetsk": "Донецк",
    "Luhansk": "Луганск", "Mariupol": "Мариуполь", "Zaporizhzhya": "Запорожье",
    "Kherson": "Херсон", "Mykolayiv": "Николаев", "Odessa": "Одесса", "Lviv": "Львов",
    "Chernihiv": "Чернигов", "Sumy": "Сумы", "Poltava": "Полтава", "Kryvyy Rih": "Кривой Рог",
    "Kramatorsk": "Краматорск", "Lysychansk": "Лисичанск", "Kupyansk": "Купянск",
    "Izmayil": "Измаил", "Melitopol": "Мелитополь", "Berdyansk": "Бердянск",
    "Horlivka": "Горловка", "Makiyivka": "Макеевка", "Brovary": "Бровары",
    "Bila Tserkva": "Белая Церковь", "Uman": "Умань", "Konotop": "Конотоп",
    "Nizhyn": "Нежин", "Shostka": "Шостка", "Nikopol": "Никополь",
    "Kremenchuk": "Кременчуг", "Cherkasy": "Черкассы", "Vinnytsya": "Винница",
    "Zhytomyr": "Житомир", "Rivne": "Ровно", "Lutsk": "Луцк", "Ternopil": "Тернополь",
    "Ivano-Frankivsk": "Ивано-Франковск", "Chernivtsi": "Черновцы", "Uzhgorod": "Ужгород",
    "Khmelnytskyy": "Хмельницкий", "Khmelnytskyi": "Хмельницкий",
    "Drohobych": "Дрогобыч", "Kamyanets-Podilskyy": "Каменец-Подольский",
    "Belgorod": "Белгород", "Kursk": "Курск", "Bryansk": "Брянск", "Orel": "Орёл",
    "Voronezh": "Воронеж", "Rostov": "Ростов-на-Дону", "Lipetsk": "Липецк",
    "Stary Oskol": "Старый Оскол", "Starsy Oskol": "Старый Оскол", "Staryy Oskol": "Старый Оскол", "Shakhty": "Шахты",
    "Novoshakhtinsk": "Новошахтинск", "Kamensk-Shakhtinsky": "Каменск-Шахтинский",
    "Millerovo": "Миллерово", "Kantemirovka": "Кантемировка", "Rossosh": "Россошь",
    "Boguchar": "Богучар", "Taganrog": "Таганрог", "Azov": "Азов", "Bataysk": "Батайск",
    "Krasnyy Luch": "Красный Луч", "Sverdlovsk": "Свердловск", "Rovenky": "Ровеньки",
    "Antratsyt": "Антрацит", "Alchevsk": "Алчевск", "Stakhanov": "Стаханов",
    "Sievierodonetsk": "Северодонецк", "Sloviansk": "Славянск", "Druzhkivka": "Дружковка",
    "Kostiantynivka": "Константиновка", "Pokrovsk": "Покровск", "Myrnohrad": "Мирноград",
    "Avdiyivka": "Авдеевка", "Vuhledar": "Угледар", "Orikhiv": "Орехов", "Tokmak": "Токмак",
    "Polohy": "Пологи", "Hulyaypole": "Гуляйполе", "Enerhodar": "Энергодар",
    "Nova Kakhovka": "Новая Каховка", "Henichesk": "Геническ", "Bakhmut": "Бахмут",
    "Soledar": "Соледар", "Marinka": "Марьинка", "Kurakhove": "Курахово",
    "Velyka Novosilka": "Великая Новосёлка", "Balakliya": "Балаклея", "Chuhuyiv": "Чугуев",
    "Vovchansk": "Волчанск", "Svatove": "Сватово", "Kreminna": "Кременная",
    "Rubizhne": "Рубежное", "Valuyky": "Валуйки",

    "Pskov": "Псков", "Kaluga": "Калуга", "Tula": "Тула", "Ryazan": "Рязань",
    "Penza": "Пенза", "Saratov": "Саратов", "Volgograd": "Волгоград",

    # крупные города мира — чтобы бои/десанты и «где действия» находились по русским названиям
    "San Francisco": "Сан-Франциско", "Los Angeles": "Лос-Анджелес", "New York": "Нью-Йорк",
    "Washington,  D.C.": "Вашингтон", "Washington, D.C.": "Вашингтон", "Washington": "Вашингтон",
    "Chicago": "Чикаго", "Houston": "Хьюстон", "Miami": "Майами", "Seattle": "Сиэтл",
    "Boston": "Бостон", "Atlanta": "Атланта", "Dallas": "Даллас", "Denver": "Денвер",
    "Phoenix": "Финикс", "Philadelphia": "Филадельфия", "Detroit": "Детройт",
    "San Diego": "Сан-Диего", "Las Vegas": "Лас-Вегас", "New Orleans": "Новый Орлеан",
    "Honolulu": "Гонолулу", "Anchorage": "Анкоридж", "San Antonio": "Сан-Антонио",
    "Austin": "Остин", "Portland": "Портленд", "Sacramento": "Сакраменто",
    "Oakland": "Окленд", "San Jose": "Сан-Хосе",
    "Da Nang": "Дананг", "Hanoi": "Ханой", "Ho Chi Minh City": "Хошимин", "Saigon": "Сайгон",
    "Hue": "Хюэ", "Haiphong": "Хайфон", "Hai Phong": "Хайфон", "Nha Trang": "Нячанг",
    "Can Tho": "Кантхо", "Vinh": "Винь", "Quang Ngai": "Куангнгай", "Qui Nhon": "Куинён",
    "Buon Ma Thuot": "Буонметхуот", "Pleiku": "Плейку", "Bien Hoa": "Бьенхоа",
    "Vung Tau": "Вунгтау", "My Tho": "Мито", "Long Xuyen": "Лонгсюен",
    "Thai Nguyen": "Тхайнгуен", "Nam Dinh": "Намдинь", "Thanh Hoa": "Тханьхоа",
    "Dong Hoi": "Донгхой", "Dong Ha": "Донгха", "Quang Tri": "Куангчи", "Tam Ky": "Тамки",
    "Kon Tum": "Контум", "Tuy Hoa": "Туихоа", "Da Lat": "Далат", "Phan Thiet": "Фантьет",
    "London": "Лондон", "Paris": "Париж", "Berlin": "Берлин", "Tokyo": "Токио", "Seoul": "Сеул",
    "Beijing": "Пекин", "Warsaw": "Варшава", "Prague": "Прага", "Vienna": "Вена",
    "Rome": "Рим", "Madrid": "Мадрид", "Ottawa": "Оттава", "Canberra": "Канберра",
}

# небольшие населённые пункты, важные на восточном фронте, но отсутствующие в базовом слое
EXTRA_PLACES = {
    "UKR": [
        ("Бахмут", 38.00, 48.60, 72000), ("Соледар", 38.07, 48.68, 11000),
        ("Авдеевка", 37.75, 48.14, 31000), ("Марьинка", 37.50, 47.95, 9000),
        ("Курахово", 37.28, 47.98, 18000), ("Угледар", 37.49, 47.78, 14000),
        ("Великая Новосёлка", 36.69, 47.58, 6000), ("Орехов", 35.79, 47.57, 14000),
        ("Токмак", 35.71, 47.25, 30000), ("Пологи", 36.25, 47.48, 18000),
        ("Гуляйполе", 36.26, 47.65, 13000), ("Энергодар", 34.65, 47.50, 52000),
        ("Новая Каховка", 33.35, 46.75, 45000), ("Геническ", 34.80, 46.17, 19000),
        ("Северодонецк", 38.49, 48.95, 100000), ("Рубежное", 38.38, 49.01, 56000),
        ("Кременная", 38.22, 49.05, 18000), ("Сватово", 38.15, 49.40, 16000),
        ("Изюм", 37.25, 49.21, 45000), ("Балаклея", 36.86, 49.46, 26000),
        ("Чугуев", 36.68, 49.83, 31000), ("Волчанск", 37.50, 50.29, 17000),
        ("Купянск", 37.60, 49.72, 78000), ("Славянск", 37.60, 48.85, 105000),
        ("Краматорск", 37.53, 48.72, 184000), ("Константиновка", 37.72, 48.53, 70000),
        ("Покровск", 37.18, 48.28, 60000),
    ],
    "RUS": [
        ("Валуйки", 38.10, 50.20, 35000), ("Россошь", 39.57, 50.20, 62000),
        ("Миллерово", 40.40, 48.92, 36000), ("Каменск-Шахтинский", 40.27, 48.32, 88000),
        ("Новошахтинск", 39.93, 47.75, 105000), ("Шахты", 40.22, 47.71, 230000),
        ("Таганрог", 38.94, 47.24, 250000), ("Азов", 39.42, 47.11, 82000),
        ("Батайск", 39.75, 46.78, 120000), ("Кантемировка", 39.85, 49.70, 11000),
    ],
}


_HERE = os.path.dirname(os.path.abspath(__file__))
_GEO_FILE = os.path.join(_HERE, "world_countries.geojson")
_ADMIN1_FILE = os.path.join(_HERE, "world_admin1.geojson")
_PLACES_FILE = os.path.join(_HERE, "world_places.geojson")
_HIST_FILE = os.path.join(_HERE, "world_historical.json.gz")
_map_year = ContextVar("warmap_year", default=0)
_geo_override = ContextVar("warmap_geo_override", default=None)
HIST_ERA_BOUNDS = ((1907, 1900), (1919, 1914), (1929, 1920), (1937, 1930), (1944, 1938),
                   (1955, 1945), (1991, 1960), (1999, 1994), (2009, 2000))
# в карте 1930 года в датасете нет полигона СССР/России — берём его из соседней карты 1938 года
HIST_BORROW = {1930: (1938, ("RUS",))}

# Зависимые территории/колонии: historical-basemaps хранит их отдельными полигонами
# («Eritrea (Italy)», «Italian Somaliland», «Libya (IT)» и т.п.). Определяем владельца,
# чтобы на карте они закрашивались цветом метрополии, а не нейтральным серым.
_DEP_SUFFIX_TO_ISO = {
    "it": "ITA", "italy": "ITA", "italian": "ITA",
    "gb": "GBR", "uk": "GBR", "britain": "GBR", "great britain": "GBR", "british raj": "GBR",
    "england": "GBR", "british": "GBR",
    "france": "FRA", "french": "FRA", "belgium": "BEL", "belgian": "BEL",
    "portugal": "PRT", "portuguese": "PRT", "spain": "ESP", "spanish": "ESP",
    "netherlands": "NLD", "dutch": "NLD", "japan": "JPN", "japanese": "JPN",
    "usa": "USA", "united states": "USA", "american": "USA",
    "denmark": "DNK", "danish": "DNK", "norway": "NOR", "norwegian": "NOR",
    "sweden": "SWE", "swedish": "SWE", "soviet union": "RUS", "ussr": "RUS", "russia": "RUS",
    "germany": "DEU", "german": "DEU", "turkey": "TUR", "turkish": "TUR",
}
_DEP_PREFIX_TO_ISO = {
    "italian": "ITA", "british": "GBR", "french": "FRA", "portuguese": "PRT",
    "spanish": "ESP", "dutch": "NLD", "belgian": "BEL", "american": "USA",
    "japanese": "JPN", "danish": "DNK", "norwegian": "NOR", "swedish": "SWE",
    "soviet": "RUS", "german": "DEU", "turkish": "TUR", "australian": "AUS",
    "canadian": "CAN", "south african": "ZAF",
}
_HIST_DEP_CODES = {
    "H_ITALIAN_SOMALILAND": "ITA", "H_BRITISH_SOMALILAND": "GBR",
    "H_FRENCH_SOMALILAND": "FRA",
}
# современные зависимые территории Natural Earth (метрополия)
_MODERN_DEPENDENCIES = {
    "GRL": "DNK", "FRO": "DNK", "PRI": "USA", "GUM": "USA", "ASM": "USA", "MNP": "USA",
    "VIR": "USA", "AIA": "GBR", "BMU": "GBR", "VGB": "GBR", "CYM": "GBR", "FLK": "GBR",
    "GIB": "GBR", "MSR": "GBR", "SHN": "GBR", "TCA": "GBR", "PCN": "GBR", "IOT": "GBR",
    "SGS": "GBR", "WLF": "FRA", "PYF": "FRA", "NCL": "FRA", "SPM": "FRA", "ATF": "FRA",
    "BLM": "FRA", "MAF": "FRA", "ABW": "NLD", "CUW": "NLD", "SXM": "NLD", "BES": "NLD",
    "COK": "NZL", "NIU": "NZL", "TKL": "NZL", "HMD": "AUS", "NFK": "AUS", "CXR": "AUS",
    "CCK": "AUS",
}


def _dep_owner(iso: str, name: str = "", era: int = 0) -> str:
    """ISO метрополии для зависимой территории/колонии (или пустая строка)."""
    iso = str(iso or "").upper()
    if era:
        if iso in _HIST_DEP_CODES:
            return _HIST_DEP_CODES[iso]
        if era <= 1938 and iso in ("ERI", "LBY"):
            return "ITA"                 # итальянские Эритрея и Ливия до 1940-х
    elif iso in _MODERN_DEPENDENCIES:
        return _MODERN_DEPENDENCIES[iso]
    nm = str(name or "").strip()
    m = re.search(r"\(([^()]+)\)\s*$", nm)
    if m:
        tok = m.group(1).strip().casefold().replace("-", " ")
        code = _DEP_SUFFIX_TO_ISO.get(tok)
        if code:
            return code
    low = nm.casefold()
    for prefix, code in sorted(_DEP_PREFIX_TO_ISO.items(), key=lambda kv: -len(kv[0])):
        if low == prefix or low.startswith(prefix + " "):
            return code
    return ""


# координаты столиц для читаемых маркеров; если страны нет — берём центр страны
CAPITAL_COORDS = {
    "RUS": (37.62, 55.75), "UKR": (30.52, 50.45), "BLR": (27.56, 53.90), "MDA": (28.86, 47.01),
    "USA": (-77.04, 38.90), "CAN": (-75.70, 45.42), "MEX": (-99.13, 19.43), "BRA": (-47.93, -15.78),
    "ARG": (-58.38, -34.60), "CHL": (-70.67, -33.45), "PER": (-77.04, -12.05), "COL": (-74.07, 4.71),
    "VEN": (-66.90, 10.49), "GBR": (-0.13, 51.51), "IRL": (-6.26, 53.35), "FRA": (2.35, 48.86),
    "DEU": (13.40, 52.52), "ITA": (12.50, 41.90), "ESP": (-3.70, 40.42), "PRT": (-9.14, 38.72),
    "NLD": (4.90, 52.37), "BEL": (4.35, 50.85), "CHE": (7.45, 46.95), "AUT": (16.37, 48.21),
    "POL": (21.01, 52.23), "CZE": (14.42, 50.08), "SVK": (17.11, 48.15), "HUN": (19.04, 47.50),
    "ROU": (26.10, 44.43), "BGR": (23.32, 42.70), "SRB": (20.46, 44.79), "GRC": (23.73, 37.98),
    "SWE": (18.07, 59.33), "NOR": (10.75, 59.91), "FIN": (24.94, 60.17), "DNK": (12.57, 55.68),
    "TUR": (32.85, 39.93), "IRN": (51.39, 35.69), "IRQ": (44.36, 33.31), "ISR": (35.21, 31.77),
    "SAU": (46.72, 24.63), "EGY": (31.24, 30.04), "ZAF": (28.04, -26.20), "NGA": (7.49, 9.06),
    "ETH": (38.75, 9.03), "KEN": (36.82, -1.29), "IND": (77.21, 28.61), "PAK": (73.04, 33.68),
    "CHN": (116.40, 39.90), "JPN": (139.69, 35.69), "KOR": (126.98, 37.57), "PRK": (125.75, 39.03),
    "IDN": (106.85, -6.21), "AUS": (149.13, -35.28), "NZL": (174.78, -41.29), "KAZ": (71.43, 51.13),
    "UZB": (69.24, 41.31), "GEO": (44.83, 41.72), "ARM": (44.51, 40.18), "AZE": (49.87, 40.41),
    "CUB": (-82.38, 23.13), "TUN": (10.18, 36.81), "DZA": (3.06, 36.75), "MAR": (-6.85, 33.97),
    "LBY": (13.19, 32.89), "SYR": (36.29, 33.51), "JOR": (35.93, 31.95), "ARE": (54.37, 24.45),
}

# Исторические коды -> современный ISO: нужны, чтобы подпись и рамка страны
# считались по её настоящей столице, а не по самому большому куску (Синьцзян/Корея/Маньчжурия).
_CAPITAL_ALIAS = {
    "H_QING_EMPIRE": "CHN", "H_MANCHU_EMPIRE": "CHN", "H_REPUBLIC_OF_CHINA": "CHN",
    "H_CHINESE_WARLORDS": "CHN", "H_IMPERIAL_JAPAN": "JPN",
    "H_USSR": "RUS", "H_RSFSR": "RUS", "H_RUSSIAN_EMPIRE": "RUS",
    "H_THIRD_REICH": "DEU", "H_WEIMAR": "DEU", "H_GERMAN_EMPIRE": "DEU", "H_GDR": "DEU",
    "H_KINGDOM_ITALY": "ITA", "H_ITALIAN_SOCIAL": "ITA",
    "H_OTTOMAN": "TUR", "H_OTTOMAN_SULTANATE": "TUR",
    "H_AUSTRO_HUNGARY": "AUT", "H_AUSTRIA_HUNGARY": "AUT",
    "H_KINGDOM_HUNGARY": "HUN", "H_KINGDOM_ROMANIA": "ROU", "H_KINGDOM_BULGARIA": "BGR",
    "H_KINGDOM_GREECE": "GRC", "H_KINGDOM_SERBIA": "SRB", "H_YUGOSLAVIA": "SRB",
    "H_KINGDOM_EGYPT": "EGY", "H_KINGDOM_LIBYA": "LBY", "H_ABYSSINIA": "ETH",
    "H_PERSIA": "IRN", "H_SIAM": "THA",
}
# historical-basemaps хранит части одного государства отдельными фичами — склеиваем их.
_HIST_GEO_MERGE = {
    "H_CHINESE_WARLORDS": "CHN",       # собственно Китай в 1920–1938
    "H_MANCHU_EMPIRE": "CHN",          # Китай/Цин в 1900–1914
    "H_IMPERIAL_JAPAN": "JPN",         # Японская империя в 1900
}
# Если в войне указан исторический код, которого нет в геоданных, рисуем ему
# геометрию соответствующей страны (иначе карта остаётся без страны игрока).
_HIST_MAP_ALIAS = {
    **_HIST_GEO_MERGE,
    "H_QING_EMPIRE": "CHN", "H_REPUBLIC_OF_CHINA": "CHN",
    "H_USSR": "RUS", "H_RSFSR": "RUS", "H_RUSSIAN_EMPIRE": "RUS",
    "H_THIRD_REICH": "DEU", "H_WEIMAR": "DEU", "H_GERMAN_EMPIRE": "DEU", "H_GDR": "DEU",
    "H_KINGDOM_ITALY": "ITA", "H_ITALIAN_SOCIAL": "ITA", "H_OTTOMAN": "TUR",
    "H_OTTOMAN_SULTANATE": "TUR", "H_KINGDOM_EGYPT": "EGY", "H_KINGDOM_LIBYA": "LBY",
    "H_ABYSSINIA": "ETH", "H_PERSIA": "IRN", "H_SIAM": "THA",
}

_FONT_CANDIDATES = [
    "DejaVuSans.ttf", "DejaVuSans-Bold.ttf",
    r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf",
    r"C:\Windows\Fonts\segoeui.ttf", r"C:\Windows\Fonts\seguisb.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def _font(size: int, bold: bool = False):
    from PIL import ImageFont
    boldish = lambda n: any(x in n.lower() for x in ("bold", "bd", "semibold", "seguisb"))
    names = [n for n in _FONT_CANDIDATES if boldish(n) == bold]
    for name in names + [n for n in _FONT_CANDIDATES if n not in names]:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


HIST_NAME_RU = {
    "ussr": "СССР", "soviet union": "СССР", "russian empire": "Российская империя",
    "czechoslovakia": "Чехословакия", "yugoslavia": "Югославия",
    "ottoman empire": "Османская империя", "austria hungary": "Австро-Венгрия",
    "empire of japan": "Японская империя", "imperial japan": "Японская империя",
    "german empire": "Германская империя", "manchu empire": "Китай",
    "republic of china": "Китайская республика", "chinese warlords": "Китайские милитаристы",
    "korea": "Корея", "korea (ussr)": "Северная Корея", "korea (usa)": "Южная Корея",
    "british raj": "Британская Индия", "dutch east indies": "Голландская Ост-Индия",
    "french indo china": "Французский Индокитай",
    "eritrea": "Эритрея", "eritrea (italy)": "Эритрея (Италия)",
    "italian somaliland": "Итальянское Сомали", "british somaliland": "Британское Сомали",
    "french somaliland": "Французское Сомали", "ethiopia (italy)": "Эфиопия (Италия)",
    "libya (it)": "Ливия (Италия)", "libya (italy)": "Ливия (Италия)",
}


def _hist_rec_name(iso, orig):
    key = str(orig or "").strip().casefold().replace("-", " ")
    if key in HIST_NAME_RU:
        return HIST_NAME_RU[key]
    return ISO_RU.get(str(iso or "").upper()) or orig


def _name(iso):
    iso = str(iso or "").upper()
    if _map_year.get():
        rec = _geo().get(iso)
        if rec and rec.get("name"):
            return rec["name"]
    return ISO_RU.get(iso, iso)


def _place_name(name):
    return CITY_RU.get(str(name or ""), str(name or ""))



def _caption_safe(lines, limit: int = 950) -> str:
    """Собрать подпись под фото с запасом ниже лимита Telegram (1024 символа)."""
    out, total = [], 0
    for line in lines:
        line = str(line or "")
        if not line:
            continue
        if total + len(line) + (1 if out else 0) > limit:
            break
        out.append(line)
        total += len(line) + (1 if len(out) > 1 else 0)
    text = "\n".join(out)
    if len(text) > limit:
        text = text[:limit].rsplit("\n", 1)[0] + "\n<i>…</i>"
    return text


def _short(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[:max(1, n - 1)] + "…"


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _merc(lat):
    return math.log(math.tan(math.pi / 4 + math.radians(_clamp(lat, -85.0, 85.0)) / 2))


def _inv_merc(y):
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)


def _ring_area(ring):
    if len(ring) < 3:
        return 0.0
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1]
                   for i in range(len(ring))) / 2)


def _ring_bbox(ring):
    xs = [p[0] for p in ring]
    ys = [p[1] for p in ring]
    return min(xs), min(ys), max(xs), max(ys)


def _visible(rec, bounds):
    b = rec.get("all_bbox") or rec["bbox"]
    return not (b[2] < bounds[0] or b[0] > bounds[2] or b[3] < bounds[1] or b[1] > bounds[3])


def _pick_era(year) -> int:
    """Ближайшая эпоха исторической карты для года РП (0 — современная карта)."""
    try:
        y = int(year or 0)
    except (TypeError, ValueError):
        return 0
    if y <= 0:
        return 0
    if y < 1900:
        return 1900
    for cutoff, era in HIST_ERA_BOUNDS:
        if y <= cutoff:
            return era
    return 2010


def _point_in_ring(x: float, y: float, ring) -> bool:
    """Точка внутри полигона (луч вправо), без внешних библиотек."""
    inside = False
    n = len(ring)
    if n < 3:
        return False
    j = n - 1
    for i in range(n):
        xi, yi = float(ring[i][0]), float(ring[i][1])
        xj, yj = float(ring[j][0]), float(ring[j][1])
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-15) + xi):
            inside = not inside
        j = i
    return inside


def _seg_dist2(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if abs(dx) + abs(dy) < 1e-15:
        return (px - ax) ** 2 + (py - ay) ** 2
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return (px - (ax + dx * t)) ** 2 + (py - (ay + dy * t)) ** 2


def _ring_point_dist2(ring, x, y):
    if _point_in_ring(x, y, ring):
        return 0.0
    n = len(ring)
    best = 1e30
    for i in range(n):
        ax, ay = float(ring[i][0]), float(ring[i][1])
        bx, by = float(ring[(i + 1) % n][0]), float(ring[(i + 1) % n][1])
        best = min(best, _seg_dist2(x, y, ax, ay, bx, by))
    return best


def _ring_centroid(ring):
    """Центр тяжести кольца; если он вне полигона — центр его bbox."""
    n = len(ring)
    s = cx = cy = 0.0
    for i in range(n):
        x0, y0 = float(ring[i][0]), float(ring[i][1])
        x1, y1 = float(ring[(i + 1) % n][0]), float(ring[(i + 1) % n][1])
        cr = x0 * y1 - x1 * y0
        s += cr
        cx += (x0 + x1) * cr
        cy += (y0 + y1) * cr
    bb = _ring_bbox(ring)
    bc = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
    if abs(s) < 1e-12:
        return bc
    pt = (cx / (3 * s), cy / (3 * s))
    return pt if _point_in_ring(pt[0], pt[1], ring) else bc


def _capital_xy(iso: str):
    iso = str(iso or "").upper()
    return CAPITAL_COORDS.get(iso) or CAPITAL_COORDS.get(_CAPITAL_ALIAS.get(iso, ""))


def _geo_rel(a, b):
    """Отношение регионов; исторические коды (H_…) сравниваем как их современные аналоги."""
    aa = _HIST_MAP_ALIAS.get(str(a or "").upper(), str(a or "").upper())
    bb = _HIST_MAP_ALIAS.get(str(b or "").upper(), str(b or "").upper())
    try:
        return geo.relation(aa, bb)
    except Exception:
        return "unknown"


def _core_ring(iso: str, rings: list):
    """Главное кольцо страны: то, где столица (иначе — самое большое по площади)."""
    if not rings:
        return []
    pt = _capital_xy(iso)
    if pt:
        for ring in rings:
            if _point_in_ring(pt[0], pt[1], ring):
                return ring
        return min(rings, key=lambda r: _ring_point_dist2(r, pt[0], pt[1]))
    return max(rings, key=_ring_area)


def _bbox_gap(a, b):
    gx = max(0.0, a[0] - b[2], b[0] - a[2])
    gy = max(0.0, a[1] - b[3], b[1] - a[3])
    return gx, gy


def _core_bbox(core_bb, boxes, pad=2.5):
    """Рамка страны по главному кольцу и прилегающим частям (без далёких колоний/Аляски)."""
    out = list(core_bb)
    for bb in boxes:
        gx, gy = _bbox_gap(core_bb, bb)
        if gx <= pad and gy <= pad:
            out = [min(out[0], bb[0]), min(out[1], bb[1]),
                   max(out[2], bb[2]), max(out[3], bb[3])]
    return tuple(out)


def _make_geo_rec(iso: str, name: str, rings: list):
    clean = []
    for ring in rings or []:
        pts = [(float(p[0]), float(p[1])) for p in ring
               if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) >= 3:
            clean.append(pts)
    if not clean:
        return None
    main = max(clean, key=_ring_area)
    core = _core_ring(iso, clean)
    boxes = [_ring_bbox(r) for r in clean]
    core_bb = _ring_bbox(core)
    bbox = _core_bbox(core_bb, boxes)
    all_bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes))
    label = _ring_centroid(core)
    return {"iso": iso, "name": name, "rings": clean, "main": main,
            "bbox": bbox, "all_bbox": all_bbox, "label": label}


@lru_cache(maxsize=1)
def _neo_geo():
    """{ISO: {name, rings, main, bbox, label}} из локального Natural Earth GeoJSON."""
    try:
        with open(_GEO_FILE, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:
        log.exception("Не найден/не читается world_countries.geojson")
        return {}
    out = {}
    for feat in raw.get("features", []):
        props = feat.get("properties") or {}
        iso = str(props.get("ADM0_A3") or props.get("ISO_A3") or "").upper()
        if not iso or iso in ("-99", "UND", "UNK"):
            continue
        geom = feat.get("geometry") or {}
        kind = geom.get("type")
        if kind == "Polygon":
            rings = geom.get("coordinates") or []
        elif kind == "MultiPolygon":
            rings = [p[0] for p in (geom.get("coordinates") or []) if p and p[0]]
        else:
            continue
        clean = []
        for ring in rings:
            pts = [(float(p[0]), float(p[1])) for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
            if len(pts) >= 3:
                clean.append(pts)
        if not clean:
            continue
        main = max(clean, key=_ring_area)
        bb = _ring_bbox(main)
        name = ISO_RU.get(iso) or props.get("NAME_RU") or props.get("NAME") or iso
        lx, ly = props.get("LABEL_X"), props.get("LABEL_Y")
        try:
            label = (float(lx), float(ly)) if lx is not None and ly is not None else ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        except (TypeError, ValueError):
            label = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        boxes = [_ring_bbox(r) for r in clean]
        all_bbox = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                    max(b[2] for b in boxes), max(b[3] for b in boxes))
        rec = {"iso": iso, "name": name, "rings": clean, "main": main, "bbox": bb, "label": label,
               "all_bbox": all_bbox, "owner": _dep_owner(iso, str(props.get("NAME") or name or ""), 0)}
        old = out.get(iso)
        if not old or _ring_area(main) > _ring_area(old["main"]):
            out[iso] = rec
    log.info("Natural Earth: загружено стран %d", len(out))
    return out


@lru_cache(maxsize=1)
def _hist_maps_raw():
    try:
        with gzip.open(_HIST_FILE, "rt", encoding="utf-8") as fh:
            raw = json.load(fh)
        years = raw.get("years") if isinstance(raw, dict) else {}
        return years if isinstance(years, dict) else {}
    except Exception:
        log.exception("Не читается world_historical.json.gz — беру современную карту")
        return {}


@lru_cache(maxsize=16)
def _geo_for(era: int):
    """Геометрия стран: исторические границы из historical-basemaps или современный Natural Earth."""
    if not era:
        return _neo_geo()
    feats = _hist_maps_raw().get(str(int(era))) or []
    if not feats:
        log.warning("Историческая карта %s не найдена — беру современную", era)
        return _neo_geo()
    grouped = {}
    for feat in feats:
        if not isinstance(feat, dict):
            continue
        iso = str(feat.get("iso") or "").upper()
        if not iso:
            continue
        nm = str(feat.get("name") or iso)
        low = nm.casefold()
        if iso == "KOR" and any(k in low for k in ("ussr", "soviet", "dprk", "people's democratic",
                                                    "north korea", "демократ")):
            iso = "PRK"                    # 1945: северная зона оккупации — это КНДР, а не Южная Корея
        iso = _HIST_GEO_MERGE.get(iso, iso)
        rec = grouped.setdefault(iso, {"name": nm, "names": [], "rings": []})
        if nm and nm not in rec["names"]:
            rec["names"].append(nm)
        rec["rings"].extend(feat.get("rings") or [])
    out = {}
    for iso, item in grouped.items():
        rec = _make_geo_rec(iso, _hist_rec_name(iso, item["name"]), item["rings"])
        if rec:
            owner = ""
            for nm in item.get("names") or [item["name"]]:
                owner = _dep_owner(iso, nm, era)
                if owner:
                    break
            rec["owner"] = owner
            out[iso] = rec
    if era in HIST_BORROW:
        src_era, isos = HIST_BORROW[era]
        src = _geo_for(src_era)
        for iso in isos:
            if iso not in out and iso in src:
                out[iso] = dict(src[iso])
    if not out:
        log.warning("Историческая карта %s пуста — беру современную", era)
        return _neo_geo()
    log.info("Historical basemaps %s: образований %d", era, len(out))
    return out


def _geo():
    ov = _geo_override.get()
    if ov is not None:
        return ov
    return _geo_for(_map_year.get())


def _country(iso):
    iso = str(iso or "").upper()
    rec = _geo().get(iso)
    if not rec and _map_year.get():
        rec = _geo().get(_HIST_MAP_ALIAS.get(iso, "")) or _neo_geo().get(iso)
    return rec


def _game_owned(iso: str) -> set:
    """Свои территории страны в игре: она сама + аннексии + вассалы."""
    out = set()
    try:
        out.update(world.territories(iso))
    except Exception:
        pass
    try:
        vass = world._load("vassals", {})
        if isinstance(vass, dict):
            out.update(v for v, s in vass.items() if str(s or "").upper() == str(iso or "").upper())
    except Exception:
        pass
    iso = str(iso or "").upper()
    if iso:
        out.add(iso)
    return {str(x or "").upper() for x in out if str(x or "").strip()}


def _expand_map_owned(isos) -> set:
    """Добавить к списку стран зависимые территории/колонии с текущей карты."""
    owned = {str(x or "").upper() for x in (isos or []) if str(x or "").strip()}
    if not owned:
        return set()
    out = set(owned)
    for key, rec in _geo().items():
        owner = str(rec.get("owner") or "").upper()
        if owner and owner in owned:
            out.add(str(key).upper())
    return out


def _side_geometry(iso: str, owned: set):
    """Объединённая геометрия стороны: метрополия + зависимые/аннексированные территории."""
    owned = {str(x or "").upper() for x in (owned or []) if str(x or "").strip()}
    recs = []
    seen = set()
    for key, rec in _geo().items():
        key = str(key or "").upper()
        if key in owned and key not in seen:
            recs.append(rec)
            seen.add(key)
    base = _country(iso)
    if base and str(base.get("iso") or "").upper() not in seen:
        recs.append(base)
    if not recs:
        return base
    rings = []
    for rec in recs:
        rings.extend(rec.get("rings") or [])
    if not rings:
        return base or recs[0]
    main = max(rings, key=_ring_area)
    xs, ys = [], []
    for ring in rings:
        for p in ring:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                xs.append(float(p[0]))
                ys.append(float(p[1]))
    if not xs or not ys:
        return base or recs[0]
    bbox = (min(xs), min(ys), max(xs), max(ys))
    label = base.get("label") if base else ((bbox[0] + bbox[2]) / 2, (bbox[1] + bbox[3]) / 2)
    name = base.get("name") if base else (ISO_RU.get(str(iso or "").upper()) or iso)
    return {"iso": str(iso or "").upper(), "name": name, "rings": rings, "main": main,
            "bbox": bbox, "label": label}


def _geom_rings(geom):
    if not isinstance(geom, dict):
        return []
    kind = geom.get("type")
    if kind == "Polygon":
        src = geom.get("coordinates") or []
    elif kind == "MultiPolygon":
        src = [p[0] for p in (geom.get("coordinates") or []) if p and p[0]]
    else:
        return []
    out = []
    for ring in src:
        pts = [(float(p[0]), float(p[1])) for p in ring if isinstance(p, (list, tuple)) and len(p) >= 2]
        if len(pts) >= 3:
            out.append(pts)
    return out


@lru_cache(maxsize=1)
def _admin1():
    """{ISO: [{name, rings, bbox, label}]} из Natural Earth admin-1."""
    try:
        with open(_ADMIN1_FILE, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:
        log.info("Нет локального world_admin1.geojson — области будут по центрам городов")
        return {}
    out = {}
    for feat in raw.get("features", []):
        props = feat.get("properties") or {}
        iso = str(props.get("adm0_a3") or props.get("ADM0_A3") or "").upper()
        rings = _geom_rings(feat.get("geometry") or {})
        if not iso or not rings:
            continue
        main = max(rings, key=_ring_area)
        bb = _ring_bbox(main)
        name = props.get("name_ru") or props.get("NAME_RU") or props.get("name") or props.get("NAME") or "область"
        name_en = props.get("name") or props.get("NAME") or ""
        lon, lat = props.get("longitude"), props.get("latitude")
        try:
            label = (float(lon), float(lat)) if lon is not None and lat is not None else (
                (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        except (TypeError, ValueError):
            label = ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)
        out.setdefault(iso, []).append({"name": str(name), "name_en": str(name_en), "rings": rings, "bbox": bb, "label": label})
    log.info("Natural Earth admin-1: стран %d", len(out))
    return out


@lru_cache(maxsize=1)
def _places():
    """{ISO: [{name, lon, lat, pop, rank, adm1, kind}]} из Natural Earth populated places."""
    try:
        with open(_PLACES_FILE, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:
        log.info("Нет локального world_places.geojson — только столицы")
        return {}
    out = {}
    for feat in raw.get("features", []):
        props = feat.get("properties") or {}
        iso = str(props.get("adm0_a3") or props.get("ADM0_A3") or "").upper()
        try:
            lon, lat = float(props.get("longitude")), float(props.get("latitude"))
        except (TypeError, ValueError):
            continue
        if not iso or not (-180 <= lon <= 180 and -85 <= lat <= 85):
            continue
        name = str(props.get("name_ru") or props.get("NAME_RU") or props.get("name") or props.get("NAME") or "").strip()
        if not name:
            continue
        try:
            pop = int(float(props.get("pop_max") or props.get("POP_MAX") or 0))
        except (TypeError, ValueError):
            pop = 0
        out.setdefault(iso, []).append({
            "name": name, "lon": lon, "lat": lat, "pop": pop,
            "rank": int(props.get("rank_max") or props.get("RANK_MAX") or 0),
            "adm1": str(props.get("adm1name") or props.get("ADM1NAME") or ""),
            "kind": str(props.get("featurecla") or props.get("FEATURECLA") or ""),
        })
    for iso, rows in EXTRA_PLACES.items():
        for name, lon, lat, pop in rows:
            out.setdefault(iso, []).append({"name": name, "lon": lon, "lat": lat, "pop": pop,
                                            "rank": 8, "adm1": "", "kind": "Small settlement"})
    log.info("Natural Earth places: %d", sum(len(v) for v in out.values()))
    return out


def _region_centers(iso):
    """Центры областей: реальные admin-1, иначе группировка городов по adm1name."""
    rows = _admin1().get(iso) or []
    if rows:
        return [(r["label"][0], r["label"][1], r["name"]) for r in rows]
    groups = {}
    for p in _places().get(iso) or []:
        key = p.get("adm1") or ""
        if not key:
            continue
        groups.setdefault(key, []).append(p)
    out = []
    for key, ps in groups.items():
        lon = sum(float(x["lon"]) for x in ps) / len(ps)
        lat = sum(float(x["lat"]) for x in ps) / len(ps)
        out.append((lon, lat, key))
    return out



def _capital(iso):
    """(lon, lat, name, точная ли точка)."""
    cap = ""
    try:
        prof = world._load("profiles", {}).get(iso) or {}
        f = prof.get("f") if prof.get("kind") == "country" else {}
        cap = str((f or {}).get("capital") or "").strip()
    except Exception:
        pass
    alias = _CAPITAL_ALIAS.get(iso, "")
    if not cap:
        try:
            import wikiphoto
            cap = wikiphoto.CAPITALS.get(iso) or wikiphoto.CAPITALS.get(alias) or ""
        except Exception:
            pass
    xy = CAPITAL_COORDS.get(iso) or CAPITAL_COORDS.get(alias)
    rec = _country(iso)
    if xy:
        return xy[0], xy[1], cap or "столица", True
    if rec:
        return rec["label"][0], rec["label"][1], cap or "центр страны", False
    lon, lat = _region_point(iso)
    return lon, lat, cap or "столица", False


class _Proj:
    def __init__(self, bounds, rect):
        lon0, lat0, lon1, lat1 = bounds
        self.lon0, self.lon1 = lon0, lon1
        self.m0, self.m1 = _merc(lat0), _merc(lat1)
        self.rect = rect

    def xy(self, lon, lat):
        x0, y0, x1, y1 = self.rect
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        x = x0 + (float(lon) - self.lon0) / max(1e-6, self.lon1 - self.lon0) * w
        y = y0 + (self.m1 - _merc(float(lat))) / max(1e-6, self.m1 - self.m0) * h
        return int(x), int(y)

    def inv_xy(self, x, y):
        x0, y0, x1, y1 = self.rect
        w, h = max(1, x1 - x0), max(1, y1 - y0)
        lon = self.lon0 + (float(x) - x0) / w * (self.lon1 - self.lon0)
        m = self.m1 - (float(y) - y0) / h * (self.m1 - self.m0)
        return lon, _inv_merc(m)

    def ring(self, pts):
        ref = (self.lon0 + self.lon1) / 2
        out = []
        for lon, lat in pts:
            lon = float(lon) + 360.0 * round((ref - float(lon)) / 360.0)   # не растягиваем полигон через дату
            out.append(self.xy(lon, lat))
        return out


def _bounds_for(recs, fallback=None):
    boxes = [r["bbox"] for r in recs if r]
    if not boxes:
        return fallback or (-18.0, 36.0, 52.0, 62.0)
    lon0 = min(b[0] for b in boxes)
    lat0 = min(b[1] for b in boxes)
    lon1 = max(b[2] for b in boxes)
    lat1 = max(b[3] for b in boxes)
    if lon1 - lon0 > 320:
        lon0, lon1 = -180.0, 180.0
    mlon = max(6.0, (lon1 - lon0) * 0.32)
    mlat = max(5.0, (lat1 - lat0) * 0.30)
    return lon0 - mlon, lat0 - mlat, lon1 + mlon, lat1 + mlat


def _fit_bounds(bounds, aspect):
    lon0, lat0, lon1, lat1 = bounds
    lon0, lon1 = _clamp(lon0, -180, 180), _clamp(lon1, -180, 180)
    lat0, lat1 = _clamp(lat0, -78, 82), _clamp(lat1, -78, 82)
    if lon1 <= lon0:
        lon0, lon1 = -180, 180
    if lat1 <= lat0:
        lat0, lat1 = lat0 - 10, lat0 + 10
    m0, m1 = _merc(lat0), _merc(lat1)
    w, h = math.radians(lon1 - lon0), m1 - m0       # Mercator: ширина в радианах, высота в mercator-y
    if w / max(h, 1e-6) > aspect:
        need = w / aspect
        c = (m0 + m1) / 2
        lat0, lat1 = _inv_merc(c - need / 2), _inv_merc(c + need / 2)
    else:
        need = math.degrees(h * aspect)
        c = (lon0 + lon1) / 2
        lon0, lon1 = c - need / 2, c + need / 2
    return lon0, lat0, lon1, lat1


def _centroid(rec):
    return rec["label"] if rec else (0, 0)


def _boundary_points(rec, limit=520):
    if not rec:
        return []
    rings = [r for r in (rec.get("rings") or []) if len(r) >= 3]
    if not rings:
        src = rec.get("main") or []
        if len(src) < 3:
            return []
        rings = [src]
    budget = max(80, int(limit or 520))
    if len(rings) == 1:
        src = rings[0]
        step = max(1, len(src) // max(1, budget))
        return src[::step]
    pts = []
    per = max(24, budget // len(rings))
    for ring in rings:
        step = max(1, len(ring) // max(1, per))
        pts.extend(ring[::step])
    return pts


def _nearest(pa, pb):
    best = (None, None, 1e30)
    for p in pa:
        for q in pb:
            d = (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2
            if d < best[2]:
                best = (p, q, d)
    return best


def _text(draw, xy, text, font, fill, anchor=None, shadow=False):
    try:
        if shadow:
            draw.text((xy[0] + 2, xy[1] + 2), text, font=font, fill=(0, 0, 0), anchor=anchor)
        draw.text(xy, text, font=font, fill=fill, anchor=anchor)
    except Exception:
        draw.text(xy, text, font=font, fill=fill)


def _fit_text(draw, text, font, max_w):
    text = str(text or "")
    try:
        if draw.textlength(text, font=font) <= max_w:
            return text
    except Exception:
        pass
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…" if text else ""


def _pill(draw, xy, text, font, fg, bg=(7, 14, 25), pad=9):
    x, y = xy
    try:
        w = int(draw.textlength(text, font=font))
        b = draw.textbbox((0, 0), text, font=font)
        h = int(b[3] - b[1])
    except Exception:
        w, h = len(text) * 9, 15
    draw.rounded_rectangle([x - pad, y - pad // 2, x + w + pad, y + h + pad // 2], radius=7, fill=bg)
    _text(draw, (x, y), text, font, fg)


def _arrow(draw, p0, p1, color, width=5, head=14):
    draw.line([p0, p1], fill=color, width=width)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    ln = max(1.0, (dx * dx + dy * dy) ** 0.5)
    ux, uy = dx / ln, dy / ln
    px, py = -uy, ux
    tip = p1
    a = (int(tip[0] - ux * head + px * head * .45), int(tip[1] - uy * head + py * head * .45))
    b = (int(tip[0] - ux * head - px * head * .45), int(tip[1] - uy * head - py * head * .45))
    draw.polygon([tip, a, b], fill=color)


def _dashed(draw, pts, fill, width=3, dash=12, gap=9):
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        dist = max(1.0, (dx * dx + dy * dy) ** .5)
        n = max(1, int(dist // (dash + gap)))
        for k in range(n + 1):
            a = min(1.0, (k * (dash + gap)) / dist)
            b = min(1.0, (k * (dash + gap) + dash) / dist)
            draw.line([(x0 + dx * a, y0 + dy * a), (x0 + dx * b, y0 + dy * b)], fill=fill, width=width)


def _gradient(w, h, top, bottom):
    from PIL import Image
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        t = y / max(1, h - 1)
        c = tuple(int(top[i] * (1 - t) + bottom[i] * t) for i in range(3))
        for x in range(w):
            px[x, y] = c
    return img


def _multi_gradient(w, h, stops):
    """Вертикальный градиент через несколько цветов: объём вместо плоской заливки."""
    from PIL import Image
    stops = list(stops)
    if len(stops) < 2:
        stops = stops * 2
    img = Image.new("RGB", (w, h))
    px = img.load()
    n = len(stops) - 1
    for y in range(h):
        t = y / max(1, h - 1) * n
        i = min(n - 1, int(t))
        f = t - i
        top, bottom = stops[i], stops[i + 1]
        c = tuple(int(top[k] * (1 - f) + bottom[k] * f) for k in range(3))
        for x in range(w):
            px[x, y] = c
    return img


def _radial_glow(size, center, radius, color=(96, 152, 180), strength=30):
    """Мягкий световой ореол — море перестаёт быть плоским."""
    from PIL import Image, ImageDraw, ImageFilter
    overlay = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    cx, cy = center
    for r, a in ((radius, strength), (radius * 0.62, strength * 1.2), (radius * 0.30, strength * 1.1)):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*color, int(a)))
    return overlay.filter(ImageFilter.GaussianBlur(radius * 0.24))


def _ocean_backdrop():
    """Глубокое многослойное море: градиент + свет из верхнего угла + лёгкая рябь."""
    from PIL import Image
    img = _multi_gradient(W, H, (OCEAN_TOP, (11, 29, 47), (7, 20, 36), OCEAN_BOTTOM)).convert("RGBA")
    img = Image.alpha_composite(img, _radial_glow((W, H), (int(W * 0.20), int(H * 0.04)),
                                                  max(W, H) * 0.52, (110, 168, 196), 30))
    try:
        noise = Image.effect_noise((max(2, W // 6), max(2, H // 6)), 10).convert("RGB").resize((W, H))
        ripple = Image.merge("RGBA", (*noise.split(), Image.new("L", (W, H), 0).point(lambda v: 9)))
        img = Image.alpha_composite(img, ripple)
    except Exception:
        pass
    return img


def _final_polish(img):
    """Финальная магия: виньетка, контраст, цвет и киношное зерно."""
    from PIL import Image, ImageDraw, ImageFilter, ImageEnhance
    w, h = img.size
    vign = Image.new("L", (w, h), 0)
    vd = ImageDraw.Draw(vign)
    vd.ellipse([-w * 0.16, -h * 0.30, w * 1.16, h * 1.30], fill=255)
    vign = vign.filter(ImageFilter.GaussianBlur(max(w, h) // 11))
    dark = Image.new("RGBA", (w, h), (4, 9, 16, 0))
    dark.putalpha(vign.point(lambda v: int((255 - v) * 0.52)))
    img = Image.alpha_composite(img, dark)
    rgb = img.convert("RGB")
    rgb = ImageEnhance.Contrast(rgb).enhance(1.06)
    rgb = ImageEnhance.Color(rgb).enhance(1.13)
    try:
        noise = Image.effect_noise((max(2, w // 8), max(2, h // 8)), 13).convert("RGB").resize((w, h))
        grain = Image.merge("RGBA", (*noise.split(), Image.new("L", (w, h), 0).point(lambda v: 8)))
        rgb = Image.alpha_composite(rgb.convert("RGBA"), grain).convert("RGB")
    except Exception:
        pass
    return rgb


def _paste_band(img, box, stops, outline=None, radius=10, width=1):
    """Стеклянная панель с градиентом вместо плоской заливки."""
    from PIL import ImageDraw
    x0, y0, x1, y1 = box
    band = _multi_gradient(max(1, x1 - x0), max(1, y1 - y0), stops).convert("RGBA")
    img.paste(band, (x0, y0), band)
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([x0, y0, x1, y1], radius=radius,
                        outline=outline or (66, 92, 108, 200), width=width)
    return d


def _tangent_at(proj, rec, lon, lat):
    """Направление границы в ближайшей точке — линия фронта идёт вдоль неё, а не поперёк."""
    ring = rec.get("main") or []
    if len(ring) < 3:
        return 0.0, 0.0
    idx = min(range(len(ring)), key=lambda i: (ring[i][0] - lon) ** 2 + (ring[i][1] - lat) ** 2)
    a, b = ring[(idx - 2) % len(ring)], ring[(idx + 2) % len(ring)]
    x0, y0 = proj.xy(*a)
    x1, y1 = proj.xy(*b)
    dx, dy = x1 - x0, y1 - y0
    ln = max(1.0, (dx * dx + dy * dy) ** .5)
    return dx / ln, dy / ln


def _shared_border(ra, rb):
    """Общие/близкие точки границы — чтобы фронт шёл по реальной линии соприкосновения."""
    pa, pb = _boundary_points(ra, 620), _boundary_points(rb, 620)
    if not pa or not pb:
        return []
    mids = []
    for p in pa:
        q = min(pb, key=lambda z: (z[0] - p[0]) ** 2 + (z[1] - p[1]) ** 2)
        if (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 <= 0.35 ** 2:
            mids.append(((p[0] + q[0]) / 2, (p[1] + q[1]) / 2))
    # убираем дубли и сортируем вдоль главного направления границы
    uniq, seen = [], set()
    for p in mids:
        key = (round(p[0], 2), round(p[1], 2))
        if key not in seen:
            seen.add(key)
            uniq.append(p)
    if len(uniq) < 4:
        return []
    x0, y0 = uniq[0]
    far = max(uniq, key=lambda p: (p[0] - x0) ** 2 + (p[1] - y0) ** 2)
    ax, ay = far[0] - x0, far[1] - y0
    lats = [p[1] for p in uniq]
    lons = [p[0] for p in uniq]
    if max(lats) - min(lats) >= (max(lons) - min(lons)) * .55:
        uniq.sort(key=lambda p: p[1])                 # граница идёт в основном с севера на юг
    else:
        uniq.sort(key=lambda p: p[0])
    # ограничиваем длину и сглаживаем слишком частые точки
    step = max(1, len(uniq) // 18)
    return uniq[::step][:18]


def _front_points(proj, ra, rb, a, b):
    """Возвращает (points, adjacent, center) для линии фронта."""
    if not ra or not rb:
        return [], False, None
    adjacent = _geo_rel(a, b) in ("border", "region") if a and b else True
    if adjacent:
        shared = _shared_border(ra, rb)
        if len(shared) >= 4:
            pts = [proj.xy(*p) for p in shared]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            return pts, True, (int(cx), int(cy))
    pa, pb = _boundary_points(ra), _boundary_points(rb)
    p1, p2, d2 = _nearest(pa, pb)
    if p1 is None or p2 is None:
        return [], False, None
    x0, y0 = proj.xy(*p1)
    x1, y1 = proj.xy(*p2)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    adjacent = _geo_rel(a, b) in ("border", "region") if a and b else True
    if adjacent:
        ux, uy = _tangent_at(proj, ra, *p1)
        if not ux and not uy:
            ux, uy = _tangent_at(proj, rb, *p2)
        if not ux and not uy:                                # запасной вариант — поперёк оси столиц
            lon_a, lat_a, _ca, _ea = _capital(a)
            lon_b, lat_b, _cb, _eb = _capital(b)
            ca, cb = proj.xy(lon_a, lat_a), proj.xy(lon_b, lat_b)
            dx, dy = cb[0] - ca[0], cb[1] - ca[1]
            ln = max(1.0, (dx * dx + dy * dy) ** .5)
            ux, uy = -dy / ln, dx / ln
    else:
        lon_a, lat_a, _ca, _ea = _capital(a)
        lon_b, lat_b, _cb, _eb = _capital(b)
        ca, cb = proj.xy(lon_a, lat_a), proj.xy(lon_b, lat_b)
        dx, dy = cb[0] - ca[0], cb[1] - ca[1]
        ln = max(1.0, (dx * dx + dy * dy) ** .5)
        ux, uy = -dy / ln, dx / ln
        cx, cy = (ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2
        # далёкие страны: рисуем не «фронт поперёк Европы», а пунктирную ось ТВД между столицами
        mx, my = (ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2
        pts_far = [ca, (int(mx - uy * 30), int(my + ux * 30)), cb]
        return pts_far, False, (int(mx), int(my))
    side = (a or "A") + (b or "B")
    rnd = random.Random(sum(ord(c) for c in side))
    length = max(220, min(proj.rect[2] - proj.rect[0], proj.rect[3] - proj.rect[1]) * .58)
    pts = []
    for i in range(13):
        t = i / 12 - .5
        wob = rnd.uniform(-7, 7)
        x = cx + ux * t * length - uy * wob
        y = cy + uy * t * length + ux * wob
        pts.append((int(x), int(y)))
    return pts, adjacent, (int(cx), int(cy))


def _control(w):
    try:
        ctl = json.loads(w.get("control") or "{}")
    except (TypeError, ValueError):
        ctl = {}
    if not isinstance(ctl, dict):
        ctl = {}
    return ctl


def _norm_geo(value) -> str:
    """Нормализация названий провинций/городов из вердикта для сопоставления с Natural Earth."""
    text = str(value or "").casefold().replace("ё", "е")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s-]", " ", text)
    text = re.sub(r"[-_]+", " ", text)
    text = re.sub(r"\b(?:область|области|обл|регион|региона|район|района|провинция|провинции|"
                  r"штат|штата|губерния|губернии|край|края|республика|республики|округ|округа|"
                  r"город|города|г|district|province|region|state|county|city|prefecture|municipality|"
                  r"oblast|okrug|krai|raion)\b",
                  " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _compact_geo(value) -> str:
    return _norm_geo(value).replace(" ", "")


_REGION_SUFFIX_RE = re.compile(
    r"област|обл\b|регион|район|провинц|штат|губерн|кра[йя]\b|республик|округ|district|province|region|state|county|oblast|okrug|krai|raion",
    re.I)
_BIG_REGION_RE = re.compile(r"област|обл\b|регион|провинц|штат|губерн|кра[йя]\b|республик|округ|province|region|state|oblast|krai|republic|okrug",
                             re.I)
_CONTROL_ALIASES = {
    "днр": "Донецкая область", "лнр": "Луганская область",
    "донецкая народная": "Донецкая область", "луганская народная": "Луганская область",
    "донецкая народная республика": "Донецкая область",
    "луганская народная республика": "Луганская область",
    "южный вьетнам": "Южный Вьетнам",
}


@lru_cache(maxsize=32)
def _geo_index(iso: str):
    """Индекс регионов и городов страны: варианты названий -> запись Natural Earth."""
    out = []
    for row in _admin1().get(iso) or []:
        variants = set()
        for name in (row.get("name"), row.get("name_en")):
            n = _norm_geo(name)
            if len(n) >= 2:
                variants.add(n)
                variants.add(n.replace(" ", ""))
                if len(n) >= 7:
                    variants.add(n[:6])
        out.append({"kind": "region", "iso": iso, "name": row.get("name") or "область",
                    "row": row, "variants": variants})
    for place in _places().get(iso) or []:
        variants = set()
        for name in (place.get("name"), _place_name(place.get("name"))):
            n = _norm_geo(name)
            if len(n) >= 2:
                variants.add(n)
                variants.add(n.replace(" ", ""))
                if len(n) >= 7:
                    variants.add(n[:6])
        out.append({"kind": "city", "iso": iso, "name": _place_name(place.get("name")) or place.get("name"),
                    "place": place, "variants": variants})
    return out


def _region_for_point(iso, lon, lat):
    rows = _admin1().get(iso) or []
    inside = []
    for row in rows:
        b = row.get("bbox") or (0, 0, 0, 0)
        if b[0] <= lon <= b[2] and b[1] <= lat <= b[3]:
            inside.append(row)
    if inside:
        return min(inside, key=lambda r: (r["bbox"][2] - r["bbox"][0]) * (r["bbox"][3] - r["bbox"][1]))
    if rows:
        return min(rows, key=lambda r: (r["label"][0] - lon) ** 2 + (r["label"][1] - lat) ** 2)
    return None


def _match_control_name(raw, a: str, b: str):
    """Найти регион/город из списка контроля. Возвращает запись индекса или None."""
    norm = _norm_geo(raw)
    raw = _CONTROL_ALIASES.get(norm, raw)
    norm, compact = _norm_geo(raw), _compact_geo(raw)
    if len(norm) < 3:
        return None
    region_hint = bool(_REGION_SUFFIX_RE.search(str(raw or "")))
    best = None
    for iso in dict.fromkeys((a, b)):
        if not iso:
            continue
        for entry in _geo_index(iso):
            score = 0
            for variant in entry.get("variants") or ():
                vcompact = variant.replace(" ", "")
                if norm == variant:
                    score = 120
                elif compact and compact == vcompact:
                    score = 112
                elif len(variant) >= 5 and (variant in norm or norm in variant):
                    score = 72 + min(20, len(variant))
                elif len(vcompact) >= 7 and (vcompact in compact or compact in vcompact):
                    score = 62 + min(18, len(vcompact))
                if score:
                    break
            if score:
                if entry["kind"] == "region" and region_hint:
                    score += 25
                if entry["kind"] == "city" and not region_hint:
                    score += 16
                if entry["kind"] == "region" and not region_hint:
                    score -= 4
                if best is None or score > best[0]:
                    best = (score, entry)
    if not best:
        return None
    entry = best[1]
    if region_hint and _BIG_REGION_RE.search(str(raw or "")) and entry.get("kind") == "city" and entry.get("place"):
        p = entry["place"]
        row = _region_for_point(entry["iso"], float(p["lon"]), float(p["lat"]))
        if row:
            return {"kind": "region", "iso": entry["iso"], "name": row.get("name") or "область",
                    "row": row, "variants": set()}
    return entry


def _resolve_control(a: str, b: str, ctl: dict):
    """Сопоставить A/B-контроль вердикта с реальными областями и городами."""
    out, unresolved, seen = [], {"A": [], "B": []}, set()
    for side in ("A", "B"):
        own_iso = a if side == "A" else b
        names = ctl.get(side) if isinstance(ctl.get(side), list) else []
        for raw in names:
            raw = str(raw or "").strip()
            if not raw:
                continue
            entry = _match_control_name(raw, a, b)
            if not entry:
                if raw not in unresolved[side]:
                    unresolved[side].append(raw)
                continue
            if entry.get("iso") == own_iso:
                continue                                   # своя территория — не «захват»
            key = (side, entry["kind"], entry["iso"], _norm_geo(entry["name"]))
            if key in seen:
                continue
            seen.add(key)
            out.append({"side": side, "kind": entry["kind"], "iso": entry["iso"],
                        "name": entry["name"], "row": entry.get("row"),
                        "place": entry.get("place"), "raw": raw})
    # одна и та же область/город не должны одновременно быть закрашены двумя цветами
    if out:
        counts = {s: len(ctl.get(s) or []) for s in ("A", "B")}
        chosen = {}
        for e in out:
            key = (e["kind"], e["iso"], _norm_geo(e["name"]))
            old = chosen.get(key)
            if old is None or counts.get(e["side"], 0) > counts.get(old["side"], 0):
                chosen[key] = e
        out = list(chosen.values())
    return out, unresolved


def _filter_owned(resolved, owned_a, owned_b, a=None, b=None):
    """Убрать из контроля записи, которые на самом деле являются своей/аннексированной территорией."""
    out = []
    for e in resolved or []:
        side, iso = e.get("side"), e.get("iso")
        own = owned_a if side == "A" else owned_b
        own_iso = a if side == "A" else b
        if iso == own_iso or (iso and iso in own):
            continue
        out.append(e)
    return out


def _same_geo(a: dict, b: dict) -> bool:
    return (a.get("kind") == b.get("kind") and a.get("iso") == b.get("iso")
            and _norm_geo(a.get("name")) == _norm_geo(b.get("name")))


def _looks_partial(text: str) -> bool:
    return bool(re.search(r"юго-запад|юго-восток|северо-запад|северо-восток|"
                          r"юге|севере|западе|востоке|км|километ", str(text or "").lower()))


def _partial_entries(a: str, b: str, ctl: dict, resolved: list, front_text: str = ""):
    """Пометить/добавить частичное продвижение, если вердикт дал небольшой advance_km."""
    try:
        km = int(float(ctl.get("advance_km") or 0))
    except (TypeError, ValueError):
        km = 0
    side = str(ctl.get("advance_side") or "").upper()
    if side not in ("A", "B") or not (0 < km <= 60):
        return resolved
    own_iso = a if side == "A" else b
    took = ctl.get("took") if isinstance(ctl.get("took"), dict) else {}
    names = []
    for v in took.values():
        if isinstance(v, list):
            names.extend(str(x) for x in v if str(x).strip())
    # уже существующий контроль, который в этом ходе взят только частично
    for raw in names:
        entry = _match_control_name(raw, a, b)
        if not entry:
            continue
        if entry.get("iso") == own_iso:
            continue
        found = None
        for e in resolved:
            if e.get("side") == side and e.get("iso") != own_iso and _same_geo(e, entry):
                found = e
                e["partial"] = True
                e["advance_km"] = km
                break
        if found is None:
            resolved.append({"side": side, "kind": entry["kind"], "iso": entry["iso"],
                             "name": entry["name"], "row": entry.get("row"),
                             "place": entry.get("place"), "raw": raw,
                             "partial": True, "advance_km": km})
        # если назван город — родительская область из контроля тоже не должна закрашиваться целиком
        if entry.get("kind") == "city" and entry.get("place"):
            p = entry["place"]
            parent = _region_for_point(entry["iso"], float(p["lon"]), float(p["lat"]))
            if parent:
                for e in resolved:
                    if (e.get("side") == side and e.get("iso") == entry["iso"]
                            and e.get("kind") == "region" and e.get("row") is parent):
                        e["partial"] = True
                        e["advance_km"] = km
    front_points = _text_geo_points(front_text, a, b, limit=8)
    front_partial = _looks_partial(front_text)
    if front_partial:
        front_keys = set()
        for _lon, _lat, name in front_points:
            ent = _match_control_name(name, a, b)
            if ent:
                front_keys.add((ent["kind"], ent["iso"], _norm_geo(ent["name"])))
        for e in resolved:
            if (e.get("side") == side and e.get("iso") != own_iso and not e.get("partial")
                    and (e.get("kind"), e.get("iso"), _norm_geo(e.get("name"))) in front_keys):
                e["partial"] = True
                e["advance_km"] = km
    # сам текст контроля мог быть «юго-запад области на 5 км»
    for e in resolved:
        if (e.get("side") == side and e.get("iso") != own_iso and not e.get("partial")
                and _looks_partial(e.get("raw") or e.get("name") or "")):
            e["partial"] = True
            e["advance_km"] = km
    # если во фронте написано «5 км», а в контроле ровно одна новая цель — это она
    enemy_res = [e for e in resolved if e.get("side") == side and e.get("iso") != own_iso]
    if front_partial and not any(e.get("partial") for e in enemy_res) and len(enemy_res) == 1:
        enemy_res[0]["partial"] = True
        enemy_res[0]["advance_km"] = km
    # фронт может прямо назвать область/город, даже если provinces пуст
    seen = {(e.get("kind"), e.get("iso"), _norm_geo(e.get("name"))) for e in resolved}
    for _lon, _lat, name in _text_geo_points(front_text, a, b, limit=6):
        entry = _match_control_name(name, a, b)
        if not entry:
            continue
        key = (entry.get("kind"), entry.get("iso"), _norm_geo(entry.get("name")))
        if key in seen:
            continue
        if entry.get("iso") == own_iso:
            continue
        seen.add(key)
        resolved.append({"side": side, "kind": entry["kind"], "iso": entry["iso"],
                         "name": entry["name"], "row": entry.get("row"),
                         "place": entry.get("place"), "raw": name,
                         "partial": True, "advance_km": km})
    # если область уже частичная, её город не дублируем отдельной «частичной» записью
    partial_regions = {(e.get("iso"), id(e.get("row"))) for e in resolved
                       if e.get("partial") and e.get("kind") == "region" and e.get("row")}
    keep = []
    for e in resolved:
        if e.get("kind") == "city" and e.get("partial") and e.get("place"):
            p = e["place"]
            parent = _region_for_point(e.get("iso"), float(p["lon"]), float(p["lat"]))
            if parent and (e.get("iso"), id(parent)) in partial_regions:
                continue
        keep.append(e)
    return keep


def _control_boxes(resolved) -> list:
    boxes = []
    for e in resolved or []:
        if e.get("kind") == "region" and e.get("row"):
            boxes.append(tuple(e["row"]["bbox"]))
        elif e.get("kind") == "city" and e.get("place"):
            p = e["place"]
            lon, lat = float(p["lon"]), float(p["lat"])
            boxes.append((lon - 1.2, lat - 1.0, lon + 1.2, lat + 1.0))
    return boxes


def _text_geo_points(text, a: str, b: str, limit: int = 10):
    """Города/регионы, явно названные во фронте/боях — чтобы не терять район боёв."""
    norm = _norm_geo(text)
    if not norm:
        return []
    points, seen = [], set()
    for iso in dict.fromkeys((a, b)):
        for entry in _geo_index(iso):
            for variant in entry.get("variants") or ():
                if len(variant) < 4 or variant not in norm:
                    continue
                key = (entry["kind"], entry["iso"], entry["name"])
                if key in seen:
                    continue
                seen.add(key)
                if entry["kind"] == "city":
                    p = entry["place"]
                    points.append((float(p["lon"]), float(p["lat"]), entry["name"]))
                else:
                    row = entry["row"]
                    points.append((float(row["label"][0]), float(row["label"][1]), entry["name"]))
                break
            if len(points) >= limit:
                return points
    return points


def _km_per_px(proj, bounds):
    lon0, lat0, lon1, lat1 = bounds
    mid = (lat0 + lat1) / 2
    km = 111.32 * max(0.1, math.cos(math.radians(_clamp(mid, -80, 80)))) * max(1e-6, lon1 - lon0)
    return km / max(1.0, proj.rect[2] - proj.rect[0])


def _bbox_span(box):
    return max(0.0, box[2] - box[0]), max(0.0, box[3] - box[1])


def _union_boxes(boxes, fallback=None):
    boxes = [tuple(b) for b in boxes if b and len(b) == 4]
    if not boxes:
        return fallback or (-18.0, 36.0, 52.0, 62.0)
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _pad_box(box, pad_lon=2.0, pad_lat=1.5):
    return (box[0] - pad_lon, box[1] - pad_lat, box[2] + pad_lon, box[3] + pad_lat)


def _box_near(box, base, pad=12.0):
    return not (box[2] < base[0] - pad or box[0] > base[2] + pad or
                box[3] < base[1] - pad or box[1] > base[3] + pad)


def _capital_gap(a, b):
    try:
        ca, cb = _capital(a), _capital(b)
        dx = abs(float(ca[0]) - float(cb[0]))
        dx = min(dx, 360 - dx)
        dy = abs(float(ca[1]) - float(cb[1]))
        return (dx * 111.0 * math.cos(math.radians((ca[1] + cb[1]) / 2)) ** 2 +
                (dy * 111.0) ** 2) ** .5
    except Exception:
        return 0.0


def _side_count(resolved, iso):
    return sum(1 for e in resolved or [] if e.get("iso") == iso)


def _is_european(rec) -> bool:
    """Грубая проверка: метрополия в Европе (нужна для экспедиционных войн вроде Италия ↔ Эфиопия)."""
    if not rec:
        return False
    try:
        x0, y0, x1, y1 = rec["bbox"]
        lon, lat = (x0 + x1) / 2, (y0 + y1) / 2
        return -25 <= lon <= 45 and 34 <= lat <= 72 and (x1 - x0) <= 65
    except Exception:
        return False


def _focus_geo_points(a, b, ctl, text=""):
    """Точки из текста фронта, боёв и достигнутых рубежей — для кадра и меток."""
    pts, seen = [], set()
    candidates = [text, str(ctl.get("front") or "")]
    for key in ("battles", "reached", "took"):
        val = ctl.get(key)
        if isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    candidates.append(str(item.get("place") or item.get("name") or ""))
                else:
                    candidates.append(str(item or ""))
    for word in candidates:
        for lon, lat, name in _text_geo_points(word, a, b, limit=8):
            key = (round(lon, 3), round(lat, 3))
            if key not in seen:
                seen.add(key)
                pts.append((lon, lat, name))
    return pts
def _iso_for_point(a, b, lon, lat):
    """Страна из пары, к которой относится точка (по bbox, иначе по близости)."""
    for iso in (a, b):
        rec = _country(iso)
        if not rec:
            continue
        x0, y0, x1, y1 = rec["bbox"]
        if x0 - 1.0 <= lon <= x1 + 1.0 and y0 - 1.0 <= lat <= y1 + 1.0:
            return iso
    best, best_d = None, 1e18
    for iso in (a, b):
        rec = _country(iso)
        if not rec:
            continue
        lx, ly = rec.get("label") or ((rec["bbox"][0] + rec["bbox"][2]) / 2,
                                      (rec["bbox"][1] + rec["bbox"][3]) / 2)
        d = (lx - lon) ** 2 + (ly - lat) ** 2
        if d < best_d:
            best, best_d = iso, d
    return best


def _action_points(a, b, ctl, resolved, front_text=""):
    """Все реальные точки боевых действий: контроль, бои, рубежи, названные во фронте места."""
    by = {}

    def add(lon, lat, iso, weight, kind, name=""):
        if iso not in (a, b):
            return
        key = (round(float(lon), 3), round(float(lat), 3))
        old = by.get(key)
        if old is None or weight > old["weight"]:
            by[key] = {"lon": float(lon), "lat": float(lat), "iso": iso,
                       "weight": weight, "kind": kind, "name": name}

    for e in resolved or []:
        if e.get("kind") == "region" and e.get("row") and e.get("iso") in (a, b):
            lon, lat = e["row"]["label"]
            add(lon, lat, e["iso"], 4, "control", e.get("name") or "")
        elif e.get("kind") == "city" and e.get("place") and e.get("iso") in (a, b):
            p = e["place"]
            add(p["lon"], p["lat"], e["iso"], 4, "control", e.get("name") or "")
    for st in _battle_entries(a, b, ctl, resolved):
        iso = _iso_for_point(a, b, st["lon"], st["lat"])
        add(st["lon"], st["lat"], iso, 3 if st.get("kind") == "battle" else 2,
            st.get("kind") or "battle", st.get("name") or "")
    for lon, lat, name in _text_geo_points(front_text, a, b, limit=10):
        iso = _iso_for_point(a, b, lon, lat)
        add(lon, lat, iso, 1, "text", name)
    return list(by.values())


def _at_least_span(box, min_lon=6.0, min_lat=4.0):
    lon0, lat0, lon1, lat1 = box
    cx, cy = (lon0 + lon1) / 2, (lat0 + lat1) / 2
    w, h = max(min_lon, lon1 - lon0), max(min_lat, lat1 - lat0)
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def _text_country_focus(a, b, front_text=""):
    """Упоминание страны во фронте — только запасной ориентир, если нет реальных точек боёв."""
    text_norm = _norm_geo(front_text)
    for iso in (a, b):
        name_norm = _norm_geo(_name(iso))
        stem = name_norm[:6] if len(name_norm) >= 6 else name_norm
        if stem and ((len(stem) >= 4 and stem in text_norm) or
                     (len(name_norm) >= 3 and name_norm in text_norm)):
            return iso
    return None





def _theater_geometry(ra, rb, a, b, ctl, resolved, front_text="", extra_boxes=None):
    """Выбрать кадр: все реальные точки боёв, а не середина океана и не просто упоминание страны."""
    rel = _geo_rel(a, b) if a and b else "unknown"
    adj = rel in ("border", "region", "near")
    gap = _capital_gap(a, b)
    far = (not adj) or gap > 6000
    actions = _action_points(a, b, ctl, resolved, front_text)
    cboxes = _control_boxes(resolved)
    action_boxes = list(cboxes)
    for ac in actions:
        action_boxes.append((ac["lon"] - 1.5, ac["lat"] - 1.0,
                             ac["lon"] + 1.5, ac["lat"] + 1.0))
    extra_boxes = [tuple(box) for box in (extra_boxes or []) if box]

    if ra and rb:
        box_a, box_b = tuple(ra["bbox"]), tuple(rb["bbox"])
    else:
        box_a = tuple(ra["bbox"]) if ra else None
        box_b = tuple(rb["bbox"]) if rb else None

    if not far:
        combined = _union_boxes([box_a, box_b])
        span_lon, span_lat = _bbox_span(combined)
        if span_lon <= 36 and span_lat <= 26:
            boxes = [combined]
            boxes += [box for box in cboxes if _box_near(box, combined, 12)]
            boxes += [box for box in action_boxes if _box_near(box, combined, 14)]
            boxes += [box for box in extra_boxes if _box_near(box, combined, 6)]
            theater = b if _side_count(resolved, b) >= _side_count(resolved, a) else a
            return _pad_box(_union_boxes(boxes), 2.0, 1.6), theater, far, adj
        small_rec = ra if (box_a and (not box_b or _bbox_span(box_a)[0] * _bbox_span(box_a)[1] <
                                      _bbox_span(box_b)[0] * _bbox_span(box_b)[1])) else rb
        # для экспедиционной войны (через море/соседний регион) кадр — по цели/обороне b,
        # а не по меньшей стране (иначе война Италии с Эфиопией показывалась в Италии)
        chosen_rec = (rb if (rel == "near" and rb) else small_rec) or rb or ra
        if rel == "near" and rb and ra and _is_european(rb) and not _is_european(ra):
            chosen_rec = ra                    # европейская метрополия не должна заслонять колонию/театр
        base_box = tuple(chosen_rec["bbox"]) if chosen_rec else combined
        boxes = [base_box]
        boxes += [box for box in cboxes if _box_near(box, base_box, 14)]
        boxes += [box for box in action_boxes if _box_near(box, base_box, 18)]
        boxes += [box for box in extra_boxes if _box_near(box, base_box, 6)]
        shared = _shared_border(ra, rb) if ra and rb else []
        if shared and rel == "border":
            boxes.append(_union_boxes([(p[0], p[1], p[0], p[1]) for p in shared]))
        theater = chosen_rec.get("iso") if chosen_rec else b
        return _pad_box(_union_boxes(boxes), 2.2, 1.8), theater, far, adj

    # далёкая война: театр — по реальным control/боям/рубежам, иначе цель/оборона b
    scores = {}
    for ac in actions:
        scores[ac["iso"]] = scores.get(ac["iso"], 0.0) + ac["weight"]
    focus_iso = max(scores, key=scores.get) if scores and max(scores.values()) else None
    if not focus_iso:
        text_focus = _text_country_focus(a, b, front_text)
        if text_focus and text_focus == b:
            focus_iso = text_focus
    theater_rec = _country(focus_iso) if focus_iso and _country(focus_iso) else None
    if theater_rec is None:
        # если одна сторона — европейская метрополия, а другая нет (Италия ↔ Эфиопия, Британия ↔ Индия),
        # показываем театр в неевропейской стране, даже если сообщение с фронтом ещё пустое
        if rb and ra and _is_european(rb) and not _is_european(ra):
            theater_rec = ra
        else:
            theater_rec = rb or ra
    theater = theater_rec.get("iso") if theater_rec else (b or a)

    if action_boxes:
        boxes = list(action_boxes)
        around = _union_boxes(boxes)
        boxes += [box for box in extra_boxes if _box_near(box, around, 8)]
        return _pad_box(_at_least_span(_union_boxes(boxes), 6.0, 4.0), 2.4, 1.8), theater, far, adj

    base = tuple(theater_rec["bbox"]) if theater_rec else _union_boxes([box_a, box_b])
    boxes = [base]
    boxes += [box for box in extra_boxes if _box_near(box, base, 5)]
    return _pad_box(_at_least_span(_union_boxes(boxes), 8.0, 5.0), 2.4, 1.8), theater, far, adj


def _front_shift(proj, ra, rb, a, b, ctl):
    """Сдвиг фронта в пикселях и накопленное продвижение по данным вердикта."""
    adv = ctl.get("adv") if isinstance(ctl.get("adv"), dict) else {}
    occ_a = [x for x in (ctl.get("A") or []) if str(x).strip()]
    occ_b = [x for x in (ctl.get("B") or []) if str(x).strip()]

    def num(x):
        try:
            return float(x or 0)
        except (TypeError, ValueError):
            return 0.0

    km_a, km_b = num(adv.get("A")), num(adv.get("B"))
    if not km_a and not km_b and (occ_a or occ_b):
        km_a, km_b = len(occ_a) * 7.0, len(occ_b) * 7.0
    net = km_a - km_b
    # на карте километры подчёркиваем визуально, но не даём фронту уехать за пределы театра
    kmpp = _km_per_px(proj, (proj.lon0, _inv_merc(proj.m1), proj.lon1, _inv_merc(proj.m0)))
    ppk = max(.65, min(4.0, 1.0 / max(.25, kmpp)))
    px = int(max(-120, min(120, net * ppk * 1.35)))
    if not px and (occ_a or occ_b):
        px = 10 if len(occ_a) > len(occ_b) else -10 if len(occ_b) > len(occ_a) else 0
    dx = dy = 0.0
    if ra and rb:
        ca, cb = proj.xy(*_centroid(ra)), proj.xy(*_centroid(rb))
        dx, dy = cb[0] - ca[0], cb[1] - ca[1]
        ln = max(1.0, (dx * dx + dy * dy) ** .5)
        dx, dy = dx / ln, dy / ln
    return px, dx, dy, km_a, km_b


def _shift_points(pts, dx, dy, px):
    return [(int(x + dx * px), int(y + dy * px)) for x, y in pts]

def _draw_land(base, proj, bounds, a, b, allies_a, allies_b, owned_a=None, owned_b=None):
    """Рисует воду, контуры стран, фактуру и границы."""
    from PIL import Image, ImageDraw, ImageFilter, ImageChops
    owned_a = set(owned_a or [a])
    owned_b = set(owned_b or [b])
    Wm, Hm = base.size
    land = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
    d = ImageDraw.Draw(land)
    visible = []
    for rec in _geo().values():
        if not _visible(rec, bounds):
            continue
        visible.append(rec)
        iso = rec["iso"]
        if iso in owned_a:
            fill = (*A_FILL, 228)
        elif iso in owned_b:
            fill = (*B_FILL, 228)
        elif iso in allies_a:
            fill = (154, 72, 75, 205)
        elif iso in allies_b:
            fill = (55, 97, 150, 205)
        else:
            fill = (*NEUTRAL, 218)
        for ring in rec["rings"]:
            pts = proj.ring(ring)
            if len(pts) >= 3:
                d.polygon(pts, fill=fill)
    # тёмная береговая линия и границы: у участников войны — чётче, у нейтралов — тоньше
    border = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    primary = set(owned_a) | set(owned_b) | set(allies_a) | set(allies_b)
    for rec in visible:
        iso = rec["iso"]
        is_primary = iso in primary
        line_w = 4 if is_primary else 1
        line_col = (8, 20, 28, 235) if is_primary else (63, 93, 98, 145)
        for ring in rec["rings"]:
            pts = proj.ring(ring)
            if len(pts) >= 2:
                bd.line(pts + [pts[0]], fill=line_col, width=line_w, joint="curve")
                if is_primary:
                    bd.line(pts + [pts[0]], fill=(157, 181, 174, 165), width=1, joint="curve")
    # фактура рельефа, мягко приглушённая
    noise = Image.effect_noise((max(2, Wm // 5), max(2, Hm // 5)), 26).convert("RGB").resize((Wm, Hm))
    mask = land.getchannel("A")
    grain = Image.merge("RGBA", (*noise.split(), mask.point(lambda v: int(v * .12))))
    land = Image.alpha_composite(land, grain)

    # прибрежный шельф: море вокруг суши светлеет — карта перестаёт быть плоской
    shelf_mask = mask.filter(ImageFilter.MaxFilter(17))
    shelf_ring = ImageChops.subtract(shelf_mask, mask)
    shelf = Image.new("RGBA", (Wm, Hm), (22, 78, 108, 0))
    shelf.putalpha(shelf_ring.point(lambda v: int(v * .26)))
    base = Image.alpha_composite(base.convert("RGBA"), shelf)

    # мягкая тень под воюющими странами: суша «приподнимается» над морем
    clip = Image.new("L", (Wm, Hm), 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
    try:
        shadow = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
        shd = ImageDraw.Draw(shadow)
        for rec in visible:
            if rec["iso"] in owned_a or rec["iso"] in owned_b:
                for ring in rec["rings"]:
                    pts = proj.ring(ring)
                    if len(pts) >= 3:
                        shd.polygon(pts, fill=(0, 0, 0, 82))
        shadow = shadow.filter(ImageFilter.GaussianBlur(8))
        off = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
        off.paste(shadow, (6, 8))
        off.putalpha(ImageChops.multiply(off.getchannel("A"), clip))
        base = Image.alpha_composite(base, off)
    except Exception:
        log.debug("Не удалось нарисовать тень участников", exc_info=True)
    land = Image.alpha_composite(land, border)
    # подсветка участников: несколько контуров с прозрачностью
    glow = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    for rec in visible:
        if rec["iso"] in owned_a:
            color = A_EDGE
        elif rec["iso"] in owned_b:
            color = B_EDGE
        else:
            continue
        for ring in rec["rings"]:
            pts = proj.ring(ring)
            if len(pts) >= 2:
                for width, alpha in ((14, 24), (7, 52), (3, 205)):
                    gd.line(pts + [pts[0]], fill=(*color, alpha), width=width, joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(2))
    land = Image.alpha_composite(land, glow)
    # внутренний световой ореол участников — как блик на поверхности
    shine = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
    snd = ImageDraw.Draw(shine)
    for rec in visible:
        if rec["iso"] in owned_a:
            col = A_EDGE
        elif rec["iso"] in owned_b:
            col = B_EDGE
        else:
            continue
        for ring in rec["rings"]:
            pts = proj.ring(ring)
            if len(pts) >= 3:
                snd.polygon(pts, fill=(*col, 14))
    shine.putalpha(ImageChops.multiply(shine.getchannel("A"), land.getchannel("A")))
    land = Image.alpha_composite(land, shine)
    land.putalpha(ImageChops.multiply(land.getchannel("A"), clip))
    return Image.alpha_composite(base.convert("RGBA"), land), visible


def _country_mask(size, proj, rec):
    from PIL import Image, ImageDraw
    mask = Image.new("L", size, 0)
    if not rec:
        return mask
    md = ImageDraw.Draw(mask)
    for ring in rec["rings"]:
        pts = proj.ring(ring)
        if len(pts) >= 3:
            md.polygon(pts, fill=255)
    return mask


def _clip_halfplane(poly, a, b, c):
    """Оставить часть полигона, где a*x + b*y <= c (координаты lon/lat)."""
    if len(poly) < 3:
        return []
    out = []
    prev = poly[-1]
    fprev = a * prev[0] + b * prev[1] - c
    for cur in poly:
        fcur = a * cur[0] + b * cur[1] - c
        pin, cin = fprev <= 1e-9, fcur <= 1e-9
        if cin != pin:
            den = fprev - fcur
            t = fprev / den if abs(den) > 1e-12 else 0.0
            out.append((prev[0] + (cur[0] - prev[0]) * t, prev[1] + (cur[1] - prev[1]) * t))
        if cin:
            out.append(cur)
        prev, fprev = cur, fcur
    return out


def _subtract_box_from_ring(ring, box):
    """Кольцо минус прямоугольник (4 полуплоскости): вырезает Корею из Японской империи."""
    x0, y0, x1, y1 = box
    poly = [(float(p[0]), float(p[1])) for p in (ring or [])
            if isinstance(p, (list, tuple)) and len(p) >= 2]
    if len(poly) < 3:
        return []
    out = []
    for a, b, c in ((1.0, 0.0, x0), (-1.0, 0.0, -x1), (0.0, 1.0, y0), (0.0, -1.0, -y1)):
        part = _clip_halfplane(poly, a, b, c)
        if len(part) >= 3 and _ring_area(part) > 1e-4:
            out.append(part)
    return out


def _voronoi_cells(iso: str, rec: dict):
    """Приблизительные области по центрам городов, если нет реального admin-1."""
    centers = _region_centers(iso)
    if not rec or len(centers) < 2:
        return []
    poly = rec.get("main") or []
    cells = []
    for i, (lon, lat, name) in enumerate(centers):
        part = poly
        for j, (olon, olat, _oname) in enumerate(centers):
            if i == j:
                continue
            dx, dy = olon - lon, olat - lat
            if abs(dx) + abs(dy) < 1e-9:
                continue
            mx, my = (lon + olon) / 2, (lat + olat) / 2
            part = _clip_halfplane(part, dx, dy, dx * mx + dy * my)
            if len(part) < 3:
                break
        if len(part) >= 3:
            cells.append((name, part))
    return cells


def strike_site(iso, plant=None):
    """Точка ядерного удара: выбранная АЭС или город/областной центр страны."""
    name = ""
    lon = lat = None
    if isinstance(plant, dict):
        name = str(plant.get("name") or "АЭС")
        try:
            lon, lat = float(plant.get("lon")), float(plant.get("lat"))
        except (TypeError, ValueError):
            lon = lat = None
    if lon is None or lat is None:
        rows = _places().get(iso) or []
        # для удара берём заметный город, но не обязательно столицу: область важнее
        choices = [p for p in rows if int(p.get("pop") or 0) >= 50_000]
        if not choices:
            choices = rows
        if choices:
            weights = [max(1, int(p.get("pop") or 0)) for p in choices]
            place = random.choices(choices, weights=weights, k=1)[0]
            name = str(place.get("name") or "")
            name = CITY_RU.get(name, name)
            lon, lat = float(place["lon"]), float(place["lat"])
        else:
            lon, lat, name, _exact = _capital(iso)
    region = ""
    if lon is not None and lat is not None:
        region = _region_name(iso, lon, lat)
    if not region:
        try:
            cap = _capital(iso)
            region = str(cap[2] or "")
        except Exception:
            region = ""
    return {"place": name or _name(iso), "region": region or "регион",
            "lon": float(lon if lon is not None else 0.0), "lat": float(lat if lat is not None else 0.0)}


def _region_name(iso, lon, lat):
    rows = _admin1().get(iso) or []
    best = None
    for r in rows:
        try:
            rx, ry = r.get("label") or (0, 0)
            d = (float(rx) - lon) ** 2 + (float(ry) - lat) ** 2
        except (TypeError, ValueError):
            continue
        if best is None or d < best[0]:
            best = (d, str(r.get("name") or ""))
    if best and best[1]:
        return best[1]
    for p in _places().get(iso) or []:
        try:
            if abs(float(p["lon"]) - lon) < .35 and abs(float(p["lat"]) - lat) < .35:
                return str(p.get("adm1") or "")
        except (TypeError, ValueError, KeyError):
            continue
    return ""


def _mt_text(value) -> str:
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return "?"


def _draw_strikes(img, proj, bounds, a, b):
    """Рисует ядерные удары по текущему театру: вспышка, зона поражения и шлейф осадков."""
    try:
        data = world._load("nuclear_strikes", [])
    except Exception:
        data = []
    if not isinstance(data, list):
        return img, []
    relevant = [s for s in data if isinstance(s, dict) and
                (s.get("target") in (a, b) or s.get("actor") in (a, b))]
    if not relevant:
        return img, []
    from PIL import Image, ImageDraw
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay, "RGBA")
    kmpp = max(.05, _km_per_px(proj, bounds))
    used = []
    for s in relevant[-8:]:
        try:
            lon, lat = float(s.get("lon")), float(s.get("lat"))
            if abs(lon) < .01 and abs(lat) < .01:
                continue
            x, y = proj.xy(lon, lat)
        except (TypeError, ValueError):
            continue
        if not (MAP[0] - 80 < x < MAP[2] + 80 and MAP[1] - 80 < y < MAP[3] + 80):
            continue
        blast = max(2.0, float(s.get("blast_km") or 4.0))
        fall = max(6.0, float(s.get("fallout_km") or 12.0))
        br = max(4, min(120, int(blast / kmpp)))
        fr = max(8, min(230, int(fall / kmpp)))
        wind = math.radians(float(s.get("wind") or 0.0))
        ux, uy = math.sin(wind), -math.cos(wind)
        vx, vy = -uy, ux
        length = fr * 2.5
        width0, width1 = fr * .75, fr * .12
        left, right = [], []
        for i in range(13):
            t = i / 12
            cx, cy = x + ux * length * t, y + uy * length * t
            w = width0 * (1 - t) + width1 * t
            left.append((cx - vx * w, cy - vy * w))
            right.append((cx + vx * w, cy + vy * w))
        plume = left + list(reversed(right))
        d.polygon(plume, fill=(225, 115, 40, 42), outline=(255, 171, 74, 90))
        # зона поражения и эпицентр
        d.ellipse([x - fr, y - fr, x + fr, y + fr], outline=(255, 150, 68, 70), width=2)
        d.ellipse([x - br, y - br, x + br, y + br], fill=(255, 112, 50, 50),
                  outline=(255, 208, 120, 185), width=max(2, br // 8))
        d.line([(x - br * 1.4, y), (x + br * 1.4, y)], fill=(255, 231, 171, 210), width=2)
        d.line([(x, y - br * 1.4), (x, y + br * 1.4)], fill=(255, 231, 171, 210), width=2)
        d.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(255, 250, 210, 255))
        mtxt = _mt_text(s.get("mt"))
        if s.get("kind") == "plant":
            label = f"АЭС · {s.get('place') or 'реактор'}"
        else:
            label = f"ЯДЕРНЫЙ УДАР · {mtxt} Мт · {s.get('place') or 'город'}"
        lx, ly = int(x + 14), int(y - 18)
        if ly < MAP[1] + 28:
            ly = int(y + 26)
        if ly > MAP[3] - 46:
            ly = int(y - 58)
        if lx > MAP[2] - 250:
            lx = int(x - 235)
        lx = max(MAP[0] + 8, lx)
        ly = max(MAP[1] + 20, min(MAP[3] - 30, ly))
        _label(d, (lx, ly), label, _font(13, True), (255, 220, 140), used,
               anchor="lm", bg=(52, 17, 12))
        reg = str(s.get("region") or "").strip()
        sub = f"осадки: {reg} · ~{s.get('fallout_km', '?')} км" if reg else f"осадки: ~{s.get('fallout_km', '?')} км"
        sy = ly + 24
        if sy > MAP[3] - 18:
            sy = ly - 23
        _label(d, (lx, sy), sub, _font(11), (255, 174, 114),
               used, anchor="lm", bg=(38, 14, 12))
    img = Image.alpha_composite(img, overlay)
    return img, relevant


def _draw_regions(img, proj, a, b):
    """Тонкие границы областей для воюющих сторон. Не забивает карту."""
    from PIL import Image, ImageDraw, ImageChops
    if not a and not b:
        return img, []
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    labels = []
    for iso in (a, b):
        rec = _country(iso)
        if not rec:
            continue
        rows = _admin1().get(iso) or []
        if rows:
            for row in rows:
                lon, lat = row["label"][0], row["label"][1]
                if not _point_in_rec(lon, lat, rec):
                    continue                      # провинции занятой/чужой территории не подписываем
                for ring in row.get("rings") or []:
                    pts = proj.ring(ring)
                    if len(pts) >= 3:
                        _dashed(od, pts + [pts[0]], (128, 166, 172, 105), width=1, dash=4, gap=6)
                labels.append((lon, lat, row["name"]))
        else:
            for name, poly in _voronoi_cells(iso, rec):
                pts = proj.ring(poly)
                if len(pts) >= 3:
                    _dashed(od, pts + [pts[0]], (128, 166, 172, 105), width=1, dash=4, gap=6)
                if not any(x[2] == name for x in labels):
                    lon = sum(p[0] for p in poly) / len(poly)
                    lat = sum(p[1] for p in poly) / len(poly)
                    labels.append((lon, lat, name))
    clip = Image.new("L", img.size, 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
    overlay.putalpha(ImageChops.multiply(overlay.getchannel("A"), clip))
    return Image.alpha_composite(img, overlay), labels


def _place_label(draw, x, y, text, font, color, used):
    text = _short(text, 24)
    try:
        bb = draw.textbbox((0, 0), text, font=font)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
    except Exception:
        tw, th = len(text) * 7, 13
    box = (x + 7, y - th // 2 - 3, x + 13 + tw, y + th // 2 + 4)
    for a, b, c, d in used:
        if not (box[2] < a or box[0] > c or box[3] < b or box[1] > d):
            return False
    draw.rounded_rectangle(box, radius=3, fill=(5, 12, 20, 190))
    _text(draw, (x + 10, y), text, font, color, anchor="lm", shadow=True)
    used.append(box)
    return True


def _control_fill_color(side):
    return A_OCC_FILL if side == "A" else B_OCC_FILL


def _control_edge_color(side):
    return A_EDGE if side == "A" else B_EDGE


def _paint_region(img, proj, rings, color, alpha=150, hatch=True, outline=None):
    """Залить реальную область контролем и добавить лёгкую штриховку, не «полосу сдвига»."""
    from PIL import Image, ImageDraw, ImageChops
    size = img.size
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    drew = False
    for ring in rings or []:
        pts = proj.ring(ring)
        if len(pts) >= 3:
            md.polygon(pts, fill=255)
            drew = True
    if not drew:
        return img
    clip = Image.new("L", size, 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
    mask = ImageChops.multiply(mask, clip)
    fill = Image.new("RGBA", size, (*color, 0))
    fill.putalpha(mask.point(lambda v: int(v * alpha / 255)))
    img = Image.alpha_composite(img, fill)
    if hatch:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        hd = ImageDraw.Draw(layer)
        for off in range(-size[1], size[0] + size[1], 14):
            hd.line([(off, 0), (off + size[1], size[1])], fill=(8, 14, 18, 105), width=2)
        layer.putalpha(ImageChops.multiply(layer.getchannel("A"), mask.point(lambda v: int(v * .38))))
        img = Image.alpha_composite(img, layer)
    if outline:
        od = ImageDraw.Draw(img, "RGBA")
        for ring in rings or []:
            pts = proj.ring(ring)
            if len(pts) >= 2:
                od.line(pts + [pts[0]], fill=(*outline, 235), width=3, joint="curve")
    return img


def _draw_control_areas(img, proj, resolved, a=None, b=None):
    """Закрасить именно области/города из вердикта. Своя территория не штрихуется."""
    from PIL import ImageDraw
    if not resolved:
        return img
    for e in resolved:
        side, iso = e.get("side"), e.get("iso")
        own_iso = a if side == "A" else b
        if e.get("partial"):
            continue                                      # рисуем поверх линии фронта, чтобы 5-км отрезок был виден
        if e.get("kind") == "region" and e.get("row"):
            rings = e["row"].get("rings") or []
            if iso != own_iso:
                img = _paint_region(img, proj, rings, _control_fill_color(side),
                                    alpha=238, hatch=True, outline=_control_edge_color(side))
            else:
                od = ImageDraw.Draw(img, "RGBA")
                for ring in rings:
                    pts = proj.ring(ring)
                    if len(pts) >= 2:
                        od.line(pts + [pts[0]], fill=(*_control_edge_color(side), 125), width=2, joint="curve")
        elif e.get("kind") == "city" and e.get("place"):
            p = e["place"]
            x, y = proj.xy(float(p["lon"]), float(p["lat"]))
            if not (MAP[0] - 20 < x < MAP[2] + 20 and MAP[1] - 20 < y < MAP[3] + 20):
                continue
            od = ImageDraw.Draw(img, "RGBA")
            r = 20 if int(p.get("pop") or 0) >= 500000 else 15
            if iso != own_iso:
                od.ellipse([x - r, y - r, x + r, y + r], fill=(*_control_fill_color(side), 230),
                           outline=(*_control_edge_color(side), 245), width=3)
                od.line([(x - r * .7, y), (x + r * .7, y)], fill=(255, 235, 190, 230), width=2)
                od.line([(x, y - r * .7), (x, y + r * .7)], fill=(255, 235, 190, 230), width=2)
            else:
                od.ellipse([x - 8, y - 8, x + 8, y + 8], outline=(*_control_edge_color(side), 230), width=2)
    return img


def _region_mask(size, proj, row):
    from PIL import Image, ImageDraw
    mask = Image.new("L", size, 0)
    if not row:
        return mask
    md = ImageDraw.Draw(mask)
    for ring in row.get("rings") or []:
        pts = proj.ring(ring)
        if len(pts) >= 3:
            md.polygon(pts, fill=255)
    return mask


def _partial_geometry(size, proj, bounds, ra, rb, a, b, ctl, e):
    """Геометрия частичного продвижения: узкая полоса от реального фронта в глубь района."""
    from PIL import Image, ImageDraw, ImageChops
    try:
        km = float(e.get("advance_km") or ctl.get("advance_km") or 0)
    except (TypeError, ValueError):
        km = 0
    if km <= 0:
        return None
    depth = max(7, min(90, int(round(km / max(.05, _km_per_px(proj, bounds))))))
    side = e.get("side")
    attacker, defender = (ra, rb) if side == "A" else (rb, ra)
    if not attacker or not defender:
        return None
    ax, ay = proj.xy(*_centroid(attacker))
    dx, dy = proj.xy(*_centroid(defender))
    ux, uy = dx - ax, dy - ay
    ln = max(1.0, (ux * ux + uy * uy) ** .5)
    ux, uy = ux / ln, uy / ln
    vx, vy = -uy, ux
    p = e.get("place")
    row = e.get("row")
    if p:
        focus = proj.xy(float(p["lon"]), float(p["lat"]))
    elif row:
        lon, lat = row["label"]
        # если в боях/рубежах назван город внутри этой области — полоса 5 км идёт у него,
        # а не у географического центра всей области
        raw_items = []
        if isinstance(ctl.get("battles"), list):
            raw_items += [it.get("place") if isinstance(it, dict) else it for it in ctl["battles"]]
        if isinstance(ctl.get("reached"), list):
            raw_items += list(ctl["reached"])
        if isinstance(ctl.get("took"), dict):
            for v in ctl["took"].values():
                if isinstance(v, list):
                    raw_items += list(v)
        for raw in raw_items:
            ent = _match_control_name(raw, a, b)
            if not ent or ent.get("iso") != e.get("iso"):
                continue
            if ent.get("kind") == "city" and ent.get("place"):
                pp = ent["place"]
                parent = _region_for_point(e["iso"], float(pp["lon"]), float(pp["lat"]))
                if parent is row:
                    lon, lat = float(pp["lon"]), float(pp["lat"])
                    break
            elif ent.get("kind") == "region" and ent.get("row") is row:
                lon, lat = row["label"]
                break
        focus = proj.xy(float(lon), float(lat))
    else:
        return None
    polys = []
    if e.get("kind") == "city":
        # город — небольшой плацдарм вокруг названного пункта, а не вся область
        r = max(10, min(40, depth + 5))
        x, y = focus
        mask = _circle_mask(size, (x, y), r)
        if row:
            mask = ImageChops.multiply(mask, _region_mask(size, proj, row))
        mask = ImageChops.multiply(mask, _country_mask(size, proj, defender))
        clip = Image.new("L", size, 0)
        ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
        mask = ImageChops.multiply(mask, clip)
        return {"mask": mask, "polys": [], "center": focus, "depth": r} if mask.getbbox() else None
    border = _shared_border(ra, rb) if ra and rb else []
    if row:
        bb = row.get("bbox") or (0, 0, 0, 0)
        border = [q for q in border if bb[0] - .5 <= q[0] <= bb[2] + .5 and bb[1] - .5 <= q[1] <= bb[3] + .5]
    imgpts = [proj.xy(*q) for q in border]
    if len(imgpts) >= 2:
        idx = min(range(len(imgpts)), key=lambda i: (imgpts[i][0] - focus[0]) ** 2 + (imgpts[i][1] - focus[1]) ** 2)
        lo, hi = max(0, idx - 1), min(len(imgpts), idx + 2)
        seq = imgpts[lo:hi]
        for p1, p2 in zip(seq, seq[1:]):
            polys.append([p1, p2, (p2[0] + ux * depth, p2[1] + uy * depth),
                          (p1[0] + ux * depth, p1[1] + uy * depth)])
    if not polys:
        # не нашли участок границы — показываем узкий плацдарм у самого ориентира
        width = max(18, min(70, depth * 3))
        x, y = focus
        polys = [[(x - vx * width / 2, y - vy * width / 2),
                  (x + vx * width / 2, y + vy * width / 2),
                  (x + vx * width / 2 + ux * depth, y + vy * width / 2 + uy * depth),
                  (x - vx * width / 2 + ux * depth, y - vy * width / 2 + uy * depth)]]
    zone = Image.new("L", size, 0)
    zd = ImageDraw.Draw(zone)
    for poly in polys:
        zd.polygon(poly, fill=255)
    if row:
        zone = ImageChops.multiply(zone, _region_mask(size, proj, row))
    zone = ImageChops.multiply(zone, _country_mask(size, proj, defender))
    clip = Image.new("L", size, 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
    zone = ImageChops.multiply(zone, clip)
    if not zone.getbbox():
        return None
    allpts = [p for poly in polys for p in poly]
    cx = sum(p[0] for p in allpts) / len(allpts)
    cy = sum(p[1] for p in allpts) / len(allpts)
    return {"mask": zone, "polys": polys, "center": (int(cx), int(cy)), "depth": depth}


def _prepare_partial_geometry(size, proj, bounds, resolved, ra, rb, a, b, ctl):
    for e in resolved or []:
        if e.get("partial"):
            e["_geom"] = _partial_geometry(size, proj, bounds, ra, rb, a, b, ctl, e)
    return resolved


def _paint_partial(img, e):
    geom = e.get("_geom")
    if not geom:
        return img
    from PIL import Image, ImageDraw, ImageChops
    mask = geom["mask"]
    color = _control_fill_color(e["side"])
    fill = Image.new("RGBA", img.size, (*color, 0))
    fill.putalpha(mask.point(lambda v: int(v * .86)))
    img = Image.alpha_composite(img, fill)
    hatch = Image.new("RGBA", img.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hatch)
    for off in range(-img.size[1], img.size[0] + img.size[1], 12):
        hd.line([(off, 0), (off + img.size[1], img.size[1])], fill=(8, 14, 18, 120), width=2)
    hatch.putalpha(ImageChops.multiply(hatch.getchannel("A"), mask.point(lambda v: int(v * .42))))
    img = Image.alpha_composite(img, hatch)
    if geom.get("polys"):
        d = ImageDraw.Draw(img, "RGBA")
        for poly in geom["polys"]:
            if len(poly) >= 2:
                d.line(list(poly) + [poly[0]], fill=(*_control_edge_color(e["side"]), 235), width=2)
    cx, cy = geom.get("center") or (0, 0)
    if cx and cy:
        rr = max(4, min(10, int(geom.get("depth") or 6) // 2))
        d = ImageDraw.Draw(img, "RGBA")
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=(*_control_edge_color(e["side"]), 220), width=2)
        d.line([(cx - rr * 1.4, cy), (cx + rr * 1.4, cy)], fill=(*_control_edge_color(e["side"]), 180), width=1)
    return img


def _circle_mask(size, center, radius):
    from PIL import Image, ImageDraw
    mask = Image.new("L", size, 0)
    x, y = center
    ImageDraw.Draw(mask).ellipse([x - radius, y - radius, x + radius, y + radius], fill=255)
    return mask


def _control_masks(size, proj, ra, rb, resolved):
    """Маски фактического контроля A/B; занятые районы вычитаются у обороняющейся стороны."""
    from PIL import Image, ImageDraw, ImageChops
    masks = {"A": _country_mask(size, proj, ra), "B": _country_mask(size, proj, rb)}
    for e in resolved or []:
        side = e.get("side")
        if side not in masks:
            continue
        other = "B" if side == "A" else "A"
        own_iso = (ra or {}).get("iso") if side == "A" else (rb or {}).get("iso")
        if e.get("iso") == own_iso:
            continue
        if e.get("partial") and e.get("_geom"):
            mask = e["_geom"].get("mask")
            if mask:
                masks[side] = ImageChops.lighter(masks[side], mask)
                masks[other] = Image.composite(Image.new("L", size, 0), masks[other], mask)
            continue
        if e.get("kind") == "region" and e.get("row"):
            own_d = ImageDraw.Draw(masks[side])
            other_d = ImageDraw.Draw(masks[other])
            for ring in e["row"].get("rings") or []:
                pts = proj.ring(ring)
                if len(pts) >= 3:
                    own_d.polygon(pts, fill=255)
                    other_d.polygon(pts, fill=0)
        elif e.get("kind") == "city" and e.get("place"):
            p = e["place"]
            x, y = proj.xy(float(p["lon"]), float(p["lat"]))
            r = 18 if int(p.get("pop") or 0) >= 500000 else 12
            circle = _circle_mask(size, (x, y), r)
            masks[side] = Image.composite(Image.new("L", size, 255), masks[side], circle)
            masks[other] = Image.composite(Image.new("L", size, 0), masks[other], circle)
    return masks


def _draw_control_front(img, proj, masks, adjacent=True):
    """Нарисовать реальную линию соприкосновения по границе зон контроля."""
    from PIL import Image, ImageDraw, ImageFilter, ImageChops
    if not adjacent:
        return img, None, None
    a_mask, b_mask = masks.get("A"), masks.get("B")
    if not a_mask or not b_mask or not a_mask.getbbox() or not b_mask.getbbox():
        return img, None, None
    meet = ImageChops.multiply(a_mask.filter(ImageFilter.MaxFilter(11)),
                               b_mask.filter(ImageFilter.MaxFilter(11)))
    if not meet.getbbox():
        return img, None, None
    line = ImageChops.subtract(meet, meet.filter(ImageFilter.MinFilter(9)))
    if not line.getbbox():
        return img, None, None
    clip = Image.new("L", img.size, 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
    line = ImageChops.multiply(line, clip)
    glow = line.filter(ImageFilter.GaussianBlur(4))
    glow_layer = Image.new("RGBA", img.size, (255, 173, 58, 0))
    glow_layer.putalpha(glow.point(lambda v: int(v * .62)))
    img = Image.alpha_composite(img, glow_layer)
    layer = Image.new("RGBA", img.size, (255, 218, 111, 0))
    layer.putalpha(line.point(lambda v: min(255, int(v * 1.25))))
    img = Image.alpha_composite(img, layer)
    bbox = line.getbbox()
    return img, bbox, line


def _battle_entries(a, b, ctl, resolved=None):
    out, seen = [], set()
    partial = {(e.get("iso"), _norm_geo(e.get("name"))) for e in (resolved or []) if e.get("partial")}
    partial_regions = {(e.get("iso"), id(e.get("row"))) for e in (resolved or [])
                       if e.get("partial") and e.get("kind") == "region" and e.get("row")}

    def is_partial(entry):
        if (entry.get("iso"), _norm_geo(entry.get("name"))) in partial:
            return True
        if entry.get("kind") == "city" and entry.get("place"):
            p = entry["place"]
            parent = _region_for_point(entry.get("iso"), float(p["lon"]), float(p["lat"]))
            return bool(parent and (entry.get("iso"), id(parent)) in partial_regions)
        return False

    def add(entry, kind, what="", result=""):
        if entry["kind"] == "city":
            p = entry["place"]
            lon, lat = float(p["lon"]), float(p["lat"])
        else:
            row = entry["row"]
            lon, lat = float(row["label"][0]), float(row["label"][1])
        key = (round(lon, 3), round(lat, 3), entry["name"])
        if key in seen:
            return
        seen.add(key)
        out.append({"name": entry["name"], "lon": lon, "lat": lat, "kind": kind,
                    "iso": entry["iso"], "what": what, "result": result})

    items = ctl.get("battles") if isinstance(ctl.get("battles"), list) else []
    for item in items:
        if isinstance(item, dict):
            raw = item.get("place") or item.get("name") or ""
            what, result = str(item.get("what") or ""), str(item.get("result") or "")
        else:
            raw, what, result = str(item or ""), "", ""
        entry = _match_control_name(raw, a, b)
        if not entry:
            continue
        add(entry, "battle", what, result)
    vals = ctl.get("reached")
    if isinstance(vals, list):
        for raw in vals:
            entry = _match_control_name(raw, a, b)
            if not entry or is_partial(entry):
                continue
            add(entry, "reached")
    vals = ctl.get("took")
    if isinstance(vals, dict):
        for side, items in vals.items():
            if not isinstance(items, list):
                continue
            own_iso = a if side == "A" else b
            for raw in items:
                entry = _match_control_name(raw, a, b)
                if not entry or entry.get("iso") == own_iso or is_partial(entry):
                    continue
                add(entry, "reached")
    return out[:6]


def _draw_battle_entries(img, proj, battles):
    from PIL import ImageDraw
    if not battles:
        return img
    d = ImageDraw.Draw(img, "RGBA")
    for b in battles:
        x, y = proj.xy(b["lon"], b["lat"])
        if not (MAP[0] + 8 < x < MAP[2] - 8 and MAP[1] + 8 < y < MAP[3] - 8):
            continue
        reached = b.get("kind") == "reached"
        for r, color in ((18, (255, 120, 62, 75)), (10, (255, 173, 76, 180)), (4, (255, 245, 185, 245))):
            d.ellipse([x - r, y - r, x + r, y + r], fill=color)
        if reached:
            d.polygon([(x, y - 10), (x + 10, y), (x, y + 10), (x - 10, y)],
                      outline=(255, 244, 205, 235), fill=(255, 190, 90, 160))
            label = "РУБЕЖ · " + b["name"]
        else:
            d.line([(x - 13, y), (x + 13, y)], fill=(255, 244, 205, 235), width=2)
            d.line([(x, y - 13), (x, y + 13)], fill=(255, 244, 205, 235), width=2)
            label = "БОИ · " + b["name"]
        _label(d, (x + 14, y - 18), label, _font(11, True),
               (255, 210, 142), [], anchor="lm", bg=(58, 24, 12))
    return img


def _draw_control_labels(draw, proj, resolved):
    used, n = [], 0
    for e in resolved or []:
        if n >= 14:
            break
        geom = e.get("_geom") if e.get("partial") else None
        if geom and geom.get("center"):
            x, y = geom["center"]
        elif e.get("kind") == "region":
            if not e.get("row"):
                continue
            lon, lat = e["row"]["label"]
            x, y = proj.xy(lon, lat)
        elif e.get("place"):
            p = e["place"]
            lon, lat = float(p["lon"]), float(p["lat"])
            x, y = proj.xy(lon, lat)
        else:
            continue
        if e.get("kind") == "region":
            text = f"{e['side']} · {_short(e.get('name') or 'область', 22)}"
        else:
            text = f"{e['side']} · {_short(e.get('name') or 'город', 20)}"
        if e.get("partial"):
            text += f" · ≈{int(e.get('advance_km') or 0)} км"
        if not (MAP[0] + 16 < x < MAP[2] - 16 and MAP[1] + 16 < y < MAP[3] - 16):
            continue
        ly = y - 26 if e.get("partial") and y > MAP[1] + 48 else y
        if _label(draw, (x, ly), text, _font(11, True), _control_edge_color(e["side"]),
                  used, bg=(16, 20, 25)):
            n += 1


def _draw_offensive_arrows(draw, proj, ra, rb, a, b, ctl, adjacent):
    """Стрелки наступления — отдельно от заливки контроля, чтобы не выдумывать «полосу»."""
    if not adjacent or not ra or not rb:
        return []
    adv = ctl.get("adv") if isinstance(ctl.get("adv"), dict) else {}
    atk = str(ctl.get("attacker") or "").upper()
    if atk not in ("A", "B"):
        try:
            av = {k: float(adv.get(k) or 0) for k in ("A", "B")}
        except (TypeError, ValueError):
            av = {"A": 0, "B": 0}
        atk = max(av, key=av.get) if max(av.values()) > 0 else ""
    if atk not in ("A", "B"):
        return []
    try:
        km = max(0.0, float(adv.get(atk) or 0))
    except (TypeError, ValueError):
        km = 0.0
    border = _shared_border(ra, rb)
    if len(border) < 2:
        return []
    ca, cb = proj.xy(*_centroid(ra)), proj.xy(*_centroid(rb))
    sx, sy = (cb[0] - ca[0], cb[1] - ca[1]) if atk == "A" else (ca[0] - cb[0], ca[1] - cb[1])
    ln = max(1.0, (sx * sx + sy * sy) ** .5)
    ux, uy = sx / ln, sy / ln
    color = _control_edge_color(atk)
    length = max(34, min(120, 34 + km * 1.8))
    arrows = []
    for frac in ((.34, .62) if km >= 1 else (.5,)):
        p = border[int(len(border) * frac)]
        x, y = proj.xy(*p)
        start = (int(x - ux * 28), int(y - uy * 28))
        end = (int(x + ux * length), int(y + uy * length))
        _arrow(draw, start, end, color, width=5, head=16)
        arrows.append((start, end, color))
    label = f"{atk} +{km:.0f} км" if km >= 1 else f"{atk} · атака"
    p = border[len(border) // 2]
    x, y = proj.xy(*p)
    _pill(draw, (x + 12, y - 34), label, _font(12, True), color, bg=(10, 17, 26))
    return arrows


def _draw_world_inset(img, a, b, theater="", theater_iso=None, owned_a=None, owned_b=None):
    """Вставка мира: где находятся стороны, их зависимые территории и активный театр."""
    from PIL import Image, ImageDraw
    x0, y0, x1, y1 = MAP[0] + 16, MAP[1] + 16, MAP[0] + 296, MAP[1] + 174
    panel = Image.new("RGBA", img.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=(0, 0, 0, 0),
                         outline=(255, 205, 100, 150), width=2)
    inner = (x0 + 7, y0 + 27, x1 - 7, y1 - 7)
    world = _Proj((-180, -58, 180, 78), inner)
    oa = {str(x or "").upper() for x in (owned_a or [a]) if x}
    ob = {str(x or "").upper() for x in (owned_b or [b]) if x}
    for rec in _geo().values():
        iso = str(rec.get("iso") or "").upper()
        fill = (62, 83, 86, 210)
        if iso in oa:
            fill = (*A_FILL, 245)
        elif iso in ob:
            fill = (*B_FILL, 245)
        elif theater_iso and iso == str(theater_iso).upper():
            fill = (112, 92, 54, 235)
        for ring in rec["rings"]:
            pts = world.ring(ring)
            if len(pts) >= 3:
                pd.polygon(pts, fill=fill)
    try:
        pa = world.xy(*_capital(a)[:2])
        pb = world.xy(*_capital(b)[:2])
        _dashed(pd, [pa, pb], (166, 185, 198, 120), width=1, dash=4, gap=5)
        pd.ellipse([pa[0] - 4, pa[1] - 4, pa[0] + 4, pa[1] + 4], fill=A_EDGE)
        pd.ellipse([pb[0] - 4, pb[1] - 4, pb[0] + 4, pb[1] + 4], fill=B_EDGE)
        if theater_iso:
            trec = _country(theater_iso)
            if trec:
                tx, ty = world.xy(*trec["label"])
                for r in (9, 15):
                    pd.ellipse([tx - r, ty - r, tx + r, ty + r], outline=(255, 214, 120, 230), width=2)
    except Exception:
        pass
    band_mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(band_mask).rounded_rectangle([x0, y0, x1, y1], radius=8, fill=255)
    band = _multi_gradient(x1 - x0, y1 - y0, ((10, 20, 33), (5, 12, 21))).convert("RGBA")
    band.putalpha(band_mask.crop((x0, y0, x1, y1)))
    img.paste(band, (x0, y0), band)
    img = Image.alpha_composite(img, panel)
    d = ImageDraw.Draw(img, "RGBA")
    _text(d, (x0 + 12, y0 + 6), "МИР · СТОРОНЫ И ТЕАТР", _font(12, True), GOLD, shadow=True)
    _text(d, (x0 + 12, y1 - 20), _short(f"A {_name(a)}  ↔  B {_name(b)}", 44),
          _font(10, True), WHITE)
    tnote = f"театр: {theater}" if theater else ""
    if tnote:
        _text(d, (x1 - 10, y0 + 6), _short(tnote, 16), _font(10, True), MUTED, anchor="ra")
    return img


def _theater_marker_point(rec, front_text=""):
    lon = (rec["bbox"][0] + rec["bbox"][2]) / 2
    lat = (rec["bbox"][1] + rec["bbox"][3]) / 2
    text = str(front_text or "").lower()
    if any(w in text for w in ("юж", "сайгон", "хошимин", "дельта")):
        lat = rec["bbox"][1] + (rec["bbox"][3] - rec["bbox"][1]) * .28
    elif any(w in text for w in ("север", "ханой", "северн")):
        lat = rec["bbox"][1] + (rec["bbox"][3] - rec["bbox"][1]) * .72
    if any(w in text for w in ("запад", "западн")):
        lon = rec["bbox"][0] + (rec["bbox"][2] - rec["bbox"][0]) * .30
    elif any(w in text for w in ("восток", "восточн")):
        lon = rec["bbox"][0] + (rec["bbox"][2] - rec["bbox"][0]) * .70
    return lon, lat


def _draw_theater_marker(draw, proj, theater_iso, ctl, resolved, front_text="", far=False, battles=None):
    """Для далёкой войны без названных провинций показать сам район боевых действий."""
    if not far or resolved or battles:
        return
    rec = _country(theater_iso)
    if not rec:
        return
    pts = _focus_geo_points(theater_iso, theater_iso, ctl, front_text)
    if pts:
        lon, lat = pts[0][0], pts[0][1]
    else:
        lon, lat = _theater_marker_point(rec, front_text)
    x, y = proj.xy(lon, lat)
    if not (MAP[0] + 20 < x < MAP[2] - 20 and MAP[1] + 20 < y < MAP[3] - 20):
        return
    for r, alpha in ((34, 48), (22, 100), (11, 220)):
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(255, 194, 89, alpha), width=2)
    draw.line([(x - 18, y), (x + 18, y)], fill=(255, 232, 161, 230), width=2)
    draw.line([(x, y - 18), (x, y + 18)], fill=(255, 232, 161, 230), width=2)
    _label(draw, (x + 20, y - 18), "РАЙОН БОЕВ", _font(13, True), (255, 226, 143), [],
           anchor="lm", bg=(58, 30, 8))
    note = _short(front_text or "боевые действия", 42)
    _label(draw, (x + 20, y + 14), note, _font(11), (255, 187, 126), [],
           anchor="lm", bg=(45, 20, 10))


_COMBAT_WORDS_RE = re.compile(r"бой|бр[оа]н|наступ|атак|штурм|фронт|оборон|прорыв|боев", re.I)


def _front_battle_entries(points, front_text="", a=None, b=None):
    if not points or not _COMBAT_WORDS_RE.search(str(front_text or "")):
        return []
    pts = []
    for lon, lat, name in points:
        ent = _match_control_name(name, a, b) if (a and b) else None
        kind = (ent or {}).get("kind") or ""
        pts.append((0 if kind == "city" else 1, lon, lat, name))
    pts.sort(key=lambda z: z[0])
    out = []
    for _pri, lon, lat, name in pts:
        if any((lon - x) ** 2 + (lat - y) ** 2 < 2.0 ** 2 for x, y, _n in out):
            continue
        out.append((lon, lat, name))
        if len(out) >= 4:
            break
    return [{"name": name, "lon": lon, "lat": lat, "kind": "battle",
             "what": "упомянуто в сводке", "result": ""}
            for lon, lat, name in out]


def _draw_places(draw, proj, bounds, used, a, b, center=None):
    """Малые населённые пункты: точки + подписи без превращения карты в кашу."""
    lon0, lat0, lon1, lat1 = bounds
    if (lon1 - lon0) > 34 or (lat1 - lat0) > 24:
        return
    capital_names, capital_points = set(), []
    for iso in (a, b):
        try:
            lon, lat, cap, _exact = _capital(iso)
            capital_names.add(str(cap))
            capital_names.add(_place_name(cap))
            capital_points.append(proj.xy(lon, lat))
        except Exception:
            pass
    capital_lc = {str(x).lower() for x in capital_names}
    candidates = []
    for iso in (a, b):
        for p in _places().get(iso) or []:
            if not (lon0 < p["lon"] < lon1 and lat0 < p["lat"] < lat1):
                continue
            if p["pop"] < 4000 and p.get("rank", 0) < 6:
                continue
            pname = _place_name(p["name"])
            if pname in capital_names or str(p["name"]).lower() in capital_lc:
                continue
            x, y = proj.xy(p["lon"], p["lat"])
            if not (MAP[0] + 8 < x < MAP[2] - 8 and MAP[1] + 8 < y < MAP[3] - 8):
                continue
            if any((x - cx) ** 2 + (y - cy) ** 2 < 22 ** 2 for cx, cy in capital_points):
                continue
            if center:
                dist = ((x - center[0]) ** 2 + (y - center[1]) ** 2) ** .5
            else:
                dist = 0
            candidates.append((dist, p, x, y))
    # сначала крупные и близкие к фронту; подписи — не более 18
    candidates.sort(key=lambda z: (z[1]["pop"] < 200000, z[0] - min(300, z[1]["pop"] / 1500), -z[1]["pop"]))
    labelled = 0
    shown_names = set()
    for _dist, p, x, y in candidates:
        major = p["pop"] >= 250000
        r = 5 if major else 3
        draw.ellipse([x - r - 1, y - r - 1, x + r + 1, y + r + 1], fill=(10, 20, 29, 230))
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(234, 224, 176) if major else (204, 218, 218))
        if labelled >= 18:
            continue
        if not major and p["pop"] < 15000:
            continue
        pname = _place_name(p["name"])
        if _place_label(draw, x, y, pname, _font(12, True) if major else _font(10),
                        (255, 235, 178) if major else (207, 224, 228), used):
            labelled += 1
            shown_names.add(str(pname).strip().lower())
            shown_names.add(str(p["name"]).strip().lower())
    return shown_names


def _draw_occupation(img, proj, enemy_rec, old_pts, new_pts, color, pockets=()):
    """Занятая полоса: цвет наступающего + чёрная диагональная штриховка, обрезанная по территории врага."""
    from PIL import Image, ImageDraw, ImageChops, ImageFilter
    if not enemy_rec or len(old_pts) < 2:
        return img
    size = img.size
    zone = Image.new("L", size, 0)
    zd = ImageDraw.Draw(zone)
    n = min(len(old_pts), len(new_pts))
    for i in range(n - 1):
        quad = [old_pts[i], old_pts[i + 1], new_pts[i + 1], new_pts[i]]
        zd.polygon(quad, fill=255)
    for (x, y) in pockets:
        zd.ellipse([x - 13, y - 9, x + 13, y + 9], fill=255)
    zone = ImageChops.multiply(zone, _country_mask(size, proj, enemy_rec))
    if not zone.getbbox():
        return img
    fill = Image.new("RGBA", size, (*color, 205))
    fill.putalpha(zone.point(lambda v: int(v * .78)))
    img = Image.alpha_composite(img, fill)
    hatch = Image.new("RGBA", size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hatch)
    for off in range(-size[1], size[0] + size[1], 15):
        hd.line([(off, 0), (off + size[1], size[1])], fill=(5, 13, 20, 190), width=2)
    hatch.putalpha(ImageChops.multiply(hatch.getchannel("A"), zone.point(lambda v: int(v * .72))))
    img = Image.alpha_composite(img, hatch)
    edge = ImageChops.subtract(zone, zone.filter(ImageFilter.MinFilter(5)))
    outline = Image.new("RGBA", size, (10, 18, 24, 0))
    outline.putalpha(edge.point(lambda v: int(v * .9)))
    return Image.alpha_composite(img, outline)


def _known_place_names(*isos):
    names = set()
    for iso in isos:
        for p in _places().get(iso) or []:
            raw = str(p.get("name") or "").strip()
            if raw:
                names.add(raw.lower())
                names.add(_place_name(raw).strip().lower())
    return names


def _battle_marks(draw, pts, color_a=A_EDGE, color_b=B_EDGE):
    """Вспышки/бои на линии фронта, чтобы карта не выглядела пустой схемой."""
    if len(pts) < 4:
        return
    for k in (len(pts) // 4, len(pts) // 2, len(pts) * 3 // 4):
        x, y = pts[k]
        for r, col in ((16, (255, 115, 55, 80)), (9, (255, 174, 70, 180)), (4, (255, 238, 170, 245))):
            draw.ellipse([x - r, y - r, x + r, y + r], fill=col)
        draw.line([(x - 12, y), (x + 12, y)], fill=(255, 235, 180, 230), width=2)
        draw.line([(x, y - 12), (x, y + 12)], fill=(255, 235, 180, 230), width=2)


def _draw_front(draw, pts, adjacent=True):
    """Светящаяся линия фронта и насечки."""
    if len(pts) < 2:
        return
    if adjacent:
        draw.line(pts, fill=(6, 5, 2, 90), width=30, joint="curve")     # глубокая тень под фронтом
        draw.line(pts, fill=(46, 20, 2, 110), width=20, joint="curve")
    for width, alpha, color in ((22, 25, (255, 155, 65)), (13, 55, (255, 178, 70)),
                                (7, 100, (255, 204, 100)), (3, 235, (255, 237, 184)),
                                (1, 255, (255, 252, 224))):
        mix = tuple(int(color[i] * alpha / 255 + 9 * (1 - alpha / 255)) for i in range(3))
        if adjacent:
            draw.line(pts, fill=mix, width=width, joint="curve")
        else:
            _dashed(draw, pts, mix, width=width, dash=max(8, width * 1.5), gap=max(5, width))
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        if i % 2 == 0:
            draw.line([(x - 7, y), (x + 7, y)], fill=(255, 140, 120), width=2)
        else:
            draw.line([(x, y - 7), (x, y + 7)], fill=(120, 190, 255), width=2)


def _capital_marker(draw, x, y, color, exact=True):
    for r, alpha in ((24, 26), (16, 70), (10, 130)):
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(*color, alpha), width=2)
    draw.ellipse([x - 5, y - 5, x + 5, y + 5], fill=(12, 20, 28, 220))
    if exact:
        draw.polygon([(x, y - 11), (x + 4, y - 3), (x + 12, y), (x + 4, y + 3), (x, y + 11),
                      (x - 4, y + 3), (x - 12, y), (x - 4, y - 3)], fill=CAP, outline=(255, 236, 170))
    else:
        draw.ellipse([x - 7, y - 7, x + 7, y + 7], fill=CAP, outline=(255, 236, 170), width=2)


def _label(draw, xy, text, font, fg, used, anchor="mm", bg=(6, 13, 23)):
    text = _short(text, 34)
    try:
        bb = draw.textbbox(xy, text, font=font, anchor=anchor)
    except Exception:
        bb = (xy[0], xy[1], xy[0] + len(text) * 9, xy[1] + 16)
    w, h = bb[2] - bb[0] + 12, bb[3] - bb[1] + 8
    x0 = bb[0] - 6
    y0 = bb[1] - 4
    for a, b, c, d in used:
        if not (x0 + w < a or x0 > c or y0 + h < b or y0 > d):
            return False
    draw.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=5, fill=(*bg, 205))
    _text(draw, xy, text, font, fg, anchor=anchor, shadow=True)
    used.append((x0, y0, x0 + w, y0 + h))
    return True


def _draw_grid(draw, proj, bounds):
    x0, y0, x1, y1 = proj.rect
    lon0, lat0, lon1, lat1 = bounds
    span = lon1 - lon0
    step = 30 if span > 90 else 20 if span > 40 else 10 if span > 18 else 5 if span > 8 else 2 if span > 3 else 1
    lon = math.ceil(lon0 / step) * step
    while lon < lon1:
        x, _ = proj.xy(lon, lat0)
        draw.line([(x, y0), (x, y1)], fill=(*GRID, 52), width=1)
        _text(draw, (x + 4, y1 - 5), f"{int(lon)}°", _font(12), (104, 140, 158), anchor="ls")
        lon += step
    lat = math.ceil(lat0 / step) * step
    while lat < lat1:
        _, y = proj.xy(lon0, lat)
        draw.line([(x0, y), (x1, y)], fill=(*GRID, 52), width=1)
        _text(draw, (x0 + 5, y - 3), f"{int(lat)}°", _font(12), (104, 140, 158), anchor="ls")
        lat += step


def _wrap(text, n=80):
    words, lines, cur = str(text or "").split(), [], ""
    for word in words:
        if len(cur) + len(word) + 1 > n and cur:
            lines.append(cur)
            cur = word
        else:
            cur = (cur + " " + word).strip()
    if cur:
        lines.append(cur)
    return lines


def _theater_bounds(ra, rb, a, b):
    """Для соседних стран — крупный план участка границы, а не вся Евразия."""
    if ra and rb:
        rel = _geo_rel(a, b) if a and b else "unknown"
        if rel in ("border", "region"):
            shared = _shared_border(ra, rb)
            if shared:
                lons = [p[0] for p in shared]
                lats = [p[1] for p in shared]
                lon0, lon1 = min(lons), max(lons)
                lat0, lat1 = min(lats), max(lats)
                cx, cy = (lon0 + lon1) / 2, (lat0 + lat1) / 2
                # «чуть ближе»: граница занимает заметную часть кадра, но не весь континент
                half_lon = max(3.2, min(4.8, (lon1 - lon0) * 0.65 + 2.3))
                half_lat = max(2.4, min(2.8, (lat1 - lat0) * 0.70 + 2.1))
                return cx - half_lon, cy - half_lat, cx + half_lon, cy + half_lat
            p1, p2, _d = _nearest(_boundary_points(ra), _boundary_points(rb))
            if p1 and p2:
                cx, cy = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
                return cx - 5.2, cy - 4.0, cx + 5.2, cy + 4.0
    # далёкие страны: не показываем весь мир, а держим в кадре ось ТВД
    if a and b:
        ca = _capital(a)
        cb = _capital(b)
        cx, cy = (ca[0] + cb[0]) / 2, (ca[1] + cb[1]) / 2
        half_lon = max(6.0, min(14.0, abs(ca[0] - cb[0]) * 0.35 + 4.0))
        half_lat = max(4.0, min(9.0, abs(ca[1] - cb[1]) * 0.35 + 3.0))
        return cx - half_lon, cy - half_lat, cx + half_lon, cy + half_lat
    return _bounds_for([ra or _fake_rec(a), rb or _fake_rec(b)])


def _strike_points(a, b, theater=None):
    """Точки ядерных ударов, относящихся к этому театру."""
    try:
        data = world._load("nuclear_strikes", [])
    except Exception:
        return []
    if not isinstance(data, list):
        return []
    out = []
    for s in data[-12:]:
        if not isinstance(s, dict):
            continue
        if s.get("target") not in (a, b) and s.get("actor") not in (a, b):
            continue
        if theater and theater not in (s.get("target"), s.get("actor")):
            continue
        try:
            lon, lat = float(s.get("lon")), float(s.get("lat"))
            if not (-180 <= lon <= 180 and -85 <= lat <= 85):
                continue
            if abs(lon) < .01 and abs(lat) < .01:
                continue
            out.append((lon, lat))
        except (TypeError, ValueError):
            continue
    return out


def _expand_for_strikes(bounds, a, b, theater=None):
    """Если удар пришёлся вдали от фронта, не даём ему потеряться за кадром."""
    pts = _strike_points(a, b, theater)
    if not pts:
        return bounds
    lon0, lat0, lon1, lat1 = bounds
    orig_lon, orig_lat = lon1 - lon0, lat1 - lat0
    for lon, lat in pts:
        if not _box_near((lon, lat, lon, lat), bounds, 16):
            continue
        lon0, lon1 = min(lon0, lon - 1.8), max(lon1, lon + 1.8)
        lat0, lat1 = min(lat0, lat - 1.5), max(lat1, lat + 1.5)
    span_lon, span_lat = lon1 - lon0, lat1 - lat0
    if span_lon > 42 and orig_lon <= 42:
        mid = (lon0 + lon1) / 2
        lon0, lon1 = mid - 21, mid + 21
    if span_lat > 28 and orig_lat <= 28:
        mid = (lat0 + lat1) / 2
        lat0, lat1 = mid - 14, mid + 14
    return lon0, lat0, lon1, lat1


def _bbox_area(box) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _boxes_intersect(a, b) -> bool:
    return a[2] > b[0] and a[0] < b[2] and a[3] > b[1] and a[1] < b[3]


def _is_manchuria_ring(ring) -> bool:
    """Кусок Маньчжурии в карте 1930 года (северо-восток Китая)."""
    try:
        x0, y0, x1, y1 = _ring_bbox(ring)
    except Exception:
        return False
    return x1 > 128.0 and x0 > 110.0 and y0 > 35.0 and y1 > 48.0


def _point_in_rec(lon: float, lat: float, rec: dict) -> bool:
    """Точка внутри геометрии страны (с запасом по bbox, если контур упрощён)."""
    if not rec:
        return False
    rings = [r for r in (rec.get("rings") or []) if len(r) >= 3]
    if not rings:
        return False
    if any(_point_in_ring(lon, lat, r) for r in rings):
        return True
    bb = rec.get("bbox") or (0, 0, 0, 0)
    return bb[0] - 0.35 <= lon <= bb[2] + 0.35 and bb[1] - 0.35 <= lat <= bb[3] + 0.35 and \
        any(_ring_point_dist2(r, lon, lat) < 0.6 ** 2 for r in rings)


def _prepare_render_geo(w: dict, era: int, rp_year: int = 0):
    """Копия геометрии на один рендер: алиасы, Маньчжурия 1932–1937 и Корея без наложения на Японию."""
    if not era:
        return None
    try:
        geo_map = dict(_geo_for(era))
        neo = _neo_geo()
        sides = {str(w.get("a") or "").upper(), str(w.get("b") or "").upper()} - {""}
        # 1932–1937: Маньчжурия уже Маньчжоу-го под контролем Японии, а не Китай.
        try:
            y_rp = int(rp_year or 0)
        except (TypeError, ValueError):
            y_rp = 0
        if era == 1930 and 1932 <= y_rp <= 1937:
            chn = geo_map.get("CHN")
            if chn:
                rings = list(chn.get("rings") or [])
                manch = [r for r in rings if _is_manchuria_ring(r)]
                rest = [r for r in rings if not _is_manchuria_ring(r)]
                if manch and rest:
                    rec_chn = _make_geo_rec("CHN", chn.get("name") or ISO_RU.get("CHN", "Китай"), rest)
                    if rec_chn:
                        rec_chn["owner"] = chn.get("owner", "")
                        geo_map["CHN"] = rec_chn
                    if "H_MANCHUKUO" in sides:
                        rec_m = _make_geo_rec("H_MANCHUKUO", ISO_RU.get("H_MANCHUKUO", "Маньчжоу-го"), manch)
                        if rec_m:
                            geo_map["H_MANCHUKUO"] = rec_m
                    else:
                        jpn = geo_map.get("JPN")
                        j_rings = list((jpn or {}).get("rings") or []) + manch
                        rec_jpn = _make_geo_rec("JPN", (jpn or {}).get("name") or ISO_RU.get("JPN", "Япония"), j_rings)
                        if rec_jpn:
                            rec_jpn["owner"] = (jpn or {}).get("owner", "")
                            geo_map["JPN"] = rec_jpn
        for iso in list(sides):
            if iso in geo_map:
                continue
            target = _HIST_MAP_ALIAS.get(iso)
            if target and target in geo_map:
                rec = dict(geo_map[target])
                rec["iso"] = iso
                rec["name"] = ISO_RU.get(iso) or rec.get("name") or iso
                geo_map[iso] = rec
                if target not in sides:
                    geo_map.pop(target, None)      # не дублируем ту же территорию под другим кодом
            elif iso in neo:
                geo_map[iso] = neo[iso]
        kside = sides & {"KOR", "PRK"}
        if kside and era != 1900:
            for iso in ("KOR", "PRK"):
                if iso not in geo_map and iso in neo:
                    geo_map[iso] = neo[iso]
            boxes = []
            for iso in ("KOR", "PRK"):
                rec = geo_map.get(iso) or neo.get(iso)
                if rec and rec.get("rings"):
                    core = _core_ring(iso, rec["rings"])
                    if core:
                        boxes.append(_ring_bbox(core))
            jrec = geo_map.get("JPN")
            if boxes and jrec:
                kbox = (min(b[0] for b in boxes), min(b[1] for b in boxes),
                        max(b[2] for b in boxes), max(b[3] for b in boxes))
                karea = max(1.0, _bbox_area(kbox))
                new_rings, changed = [], False
                for ring in jrec.get("rings") or []:
                    rb = _ring_bbox(ring)
                    if not _boxes_intersect(rb, kbox):
                        new_rings.append(ring)
                        continue
                    changed = True
                    cx, cy = (rb[0] + rb[2]) / 2, (rb[1] + rb[3]) / 2
                    inside_c = kbox[0] <= cx <= kbox[2] and kbox[1] <= cy <= kbox[3]
                    if (inside_c and _bbox_area(rb) <= karea * 1.35) or _bbox_area(rb) > karea * 2.5:
                        continue            # Корея или огромный кусок империи (Корея+Маньчжурия+Китай)
                    new_rings.extend(_subtract_box_from_ring(ring, kbox))
                if changed:
                    rec = _make_geo_rec("JPN", jrec.get("name") or ISO_RU.get("JPN", "Япония"), new_rings)
                    if rec:
                        rec["owner"] = jrec.get("owner", "")
                        geo_map["JPN"] = rec
        return geo_map
    except Exception:
        log.exception("Не удалось подготовить геометрию карты")
        return None


def build(w: dict, year=None):
    """Карта войны для эпохи года РП. Возвращает (PNG bytes, caption) или (None, причина)."""
    rp_year = 0
    try:
        rp_year = int(year or 0)
    except (TypeError, ValueError):
        rp_year = 0
    if not rp_year:
        try:
            from rptime import get_rp_datetime
            rp_year = int(get_rp_datetime().get("year") or 0)
        except Exception:
            rp_year = 0
    era = _pick_era(rp_year)
    token = _map_year.set(era)
    geo_token = None
    try:
        geo_map = _prepare_render_geo(w, era, rp_year)
        if geo_map is not None:
            geo_token = _geo_override.set(geo_map)
        return _build_render(w, era, rp_year)
    finally:
        if geo_token is not None:
            _geo_override.reset(geo_token)
        _map_year.reset(token)


_LANDING_HINT_RE = re.compile(
    r"десант|высадк|плацдарм|морск|с моря|амфибий|высади|форсирован|переправ",
    re.I,
)
_LANDING_STAGES = {"высадка", "плацдарм"}
_LANDING_LIKELY_STAGES = {"переход", "закрепление", "подготовка"}


def _landing_ops(a, b, ctl, front_text=""):
    """Десанты/высадки из вердикта (ctl['ops']) и явные упоминания в тексте фронта."""
    out, seen = [], set()

    def add(lon, lat, name, side, stage="высадка", iso=""):
        try:
            lon, lat = float(lon), float(lat)
        except (TypeError, ValueError):
            return
        key = (round(lon, 3), round(lat, 3))
        if key in seen:
            return
        seen.add(key)
        out.append({"lon": lon, "lat": lat, "name": _short(str(name or ""), 24),
                    "side": side if side in ("A", "B") else "",
                    "stage": str(stage or "высадка"),
                    "iso": str(iso or _iso_for_point(a, b, lon, lat) or "")})

    for op in (ctl.get("ops") if isinstance(ctl.get("ops"), list) else [])[:6]:
        if not isinstance(op, dict):
            continue
        side = str(op.get("side") or "").upper()
        if side not in ("A", "B"):
            continue
        stage = str(op.get("stage") or "").strip().casefold()
        name = str(op.get("name") or "").strip()
        note = str(op.get("note") or "").strip()
        is_landing = stage in _LANDING_STAGES
        likely = stage in _LANDING_LIKELY_STAGES and _LANDING_HINT_RE.search(name + " " + note)
        if not is_landing and not likely:
            continue
        entry = _match_control_name(name, a, b) if name else None
        if entry:
            if entry.get("kind") == "city" and entry.get("place"):
                p = entry["place"]
                add(p["lon"], p["lat"], entry["name"], side, stage or "высадка", entry["iso"])
            elif entry.get("row"):
                r = entry["row"]
                add(r["label"][0], r["label"][1], entry["name"], side, stage or "высадка", entry["iso"])
            continue
        for lon, lat, nm in _text_geo_points(name, a, b, limit=1):
            add(lon, lat, nm, side, stage or "высадка")
    if _LANDING_HINT_RE.search(str(front_text or "")):
        attacker = str(ctl.get("attacker") or "").upper()
        side = attacker if attacker in ("A", "B") else ""
        for lon, lat, nm in _text_geo_points(str(front_text or ""), a, b, limit=6):
            add(lon, lat, nm, side, "высадка")
    return out


def _sea_vector(proj, iso, lon, lat):
    """Единичный вектор от точки высадки в сторону моря (или None, если берег не найден)."""
    rec = _country(iso)
    if not rec:
        return None
    rings = [r for r in (rec.get("rings") or []) if len(r) >= 3]
    if not rings:
        return None
    cx, cy = proj.xy(lon, lat)
    for R in (46.0, 72.0, 100.0):
        for k in range(24):
            th = 2 * math.pi * k / 24
            tx, ty = cx + R * math.cos(th), cy + R * math.sin(th)
            tlon, tlat = proj.inv_xy(tx, ty)
            if not any(_point_in_ring(tlon, tlat, r) for r in rings):
                return math.cos(th), math.sin(th)
    return None


def _draw_landing_anchors(img, proj, landings):
    from PIL import ImageDraw
    if not landings:
        return img
    d = ImageDraw.Draw(img, "RGBA")
    used = []
    for L in landings:
        x, y = L["x"], L["y"]
        color = _control_edge_color(L["side"]) if L["side"] in ("A", "B") else GOLD
        fill = _control_fill_color(L["side"]) if L["side"] in ("A", "B") else (255, 205, 103)
        for r, alpha in ((16, 60), (10, 150)):
            d.ellipse([x - r, y - r, x + r, y + r], outline=(*color, alpha), width=2)
        d.ellipse([x - 6, y - 6, x + 6, y + 6], fill=(*fill, 255), outline=(255, 244, 205, 240), width=2)
        d.line([(x - 9, y), (x + 9, y)], fill=(255, 244, 205, 235), width=2)
        d.line([(x, y - 9), (x, y + 9)], fill=(255, 244, 205, 235), width=2)
        ux, uy = L.get("ux"), L.get("uy")
        if ux or uy:
            ox, oy = int(x + (ux or 0) * 44), int(y + (uy or 0) * 44)
            _arrow(d, (ox, oy), (int(x), int(y)), color, width=4, head=12)
        label = ("ВЫСАДКА" if L.get("stage") == "высадка"
                 else "ПЛАЦДАРМ" if L.get("stage") == "плацдарм" else "ДЕСАНТ")
        _label(d, (int(x) + 14, int(y) - 16), f"{label} · {L['name']}", _font(11, True),
               (255, 224, 150), used, anchor="lm", bg=(52, 20, 8))
    return img


def _sample_polyline(pts, spacing=4.0):
    if not pts or len(pts) < 2:
        return []
    out = []
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        L = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** .5
        if L < 1e-6:
            continue
        n = int(L // max(1.0, spacing))
        for k in range(n):
            t = k * spacing / L
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    if pts:
        out.append(pts[-1])
    return out


def _line_path(mask, max_pts=220):
    """Упорядоченная ломаная по линии фронта из бинарной маски."""
    try:
        bbox = mask.getbbox()
    except Exception:
        return None
    if not bbox:
        return None
    px = mask.load()
    pts = []
    for y in range(bbox[1], bbox[3], 3):
        for x in range(bbox[0], bbox[2], 3):
            if px[x, y]:
                pts.append((x, y))
    if len(pts) < 5:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if (max(ys) - min(ys)) >= (max(xs) - min(xs)) * 0.6:
        pts.sort(key=lambda p: (p[1], p[0]))
    else:
        pts.sort(key=lambda p: (p[0], p[1]))
    if len(pts) > max_pts:
        pts = pts[::max(1, len(pts) // max_pts)][:max_pts]
    return pts


def _marching_ticks(d, pts, color, offset, step=18, width=3, length=9):
    """Бегущие засечки вдоль линии фронта — фронт выглядит «движущимся»."""
    samples = _sample_polyline(pts, 4.0)
    n = len(samples)
    if n < 3:
        return
    offset = int(offset) % max(1, step)
    for i in range(n):
        if (i + offset) % step != 0:
            continue
        p = samples[i]
        p0 = samples[max(0, i - 2)]
        p1 = samples[min(n - 1, i + 2)]
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        L = (dx * dx + dy * dy) ** .5
        if L < 1e-3:
            continue
        ux, uy = -dy / L, dx / L
        d.line([(p[0] - ux * length, p[1] - uy * length),
                (p[0] + ux * length, p[1] + uy * length)], fill=color, width=width)


def _animated_gif(base_rgb, anim, frames=6, duration=300):
    """Анимированная карта: пульс боёв/десантов, бегущий фронт, стрелки наступления."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    front = anim.get("front")
    battles = anim.get("battles") or []
    landings = anim.get("landings") or []
    arrows = anim.get("arrows") or []
    if not (front or battles or landings or arrows):
        return None
    n = max(3, min(12, int(frames or 6)))
    rendered = []
    for ph in range(n):
        t = ph / n
        fr = base_rgb.convert("RGBA")
        d = ImageDraw.Draw(fr, "RGBA")
        for (x, y) in battles:
            pulse = 0.5 + 0.5 * math.sin(2 * math.pi * t)
            x, y = int(x), int(y)
            for r, col in ((int(8 + 10 * pulse) + 6, (255, 120, 62, 40)),
                           (int(8 + 10 * pulse), (255, 200, 120, 95)),
                           (max(2, int(8 + 10 * pulse) // 2), (255, 246, 190, 210))):
                d.ellipse([x - r, y - r, x + r, y + r], outline=col, width=2)
        for L in landings:
            x, y = int(L["x"]), int(L["y"])
            color = L.get("color") or (255, 214, 120)
            pulse = 0.5 + 0.5 * math.sin(2 * math.pi * t)
            for r, alpha in ((int(14 + 8 * pulse), 120), (int(8 + 6 * pulse), 210)):
                d.ellipse([x - r, y - r, x + r, y + r], outline=(*color, alpha), width=2)
            ux, uy = L.get("ux"), L.get("uy")
            if ux or uy:
                s = (t * 1.25) % 1.0
                R = 44.0
                hx = x + ux * R * (1 - s)
                hy = y + uy * R * (1 - s)
                _arrow(d, (int(hx), int(hy)), (int(hx + ux * 15), int(hy + uy * 15)),
                       color, width=3, head=9)
        if front:
            _marching_ticks(d, front, (255, 237, 184), int(t * n * 2) * 2, step=18, width=3, length=9)
        for idx, (start, end, color) in enumerate(arrows):
            s = (t + idx * 0.33) % 1.0
            x = start[0] + (end[0] - start[0]) * s
            y = start[1] + (end[1] - start[1]) * s
            dx, dy = end[0] - start[0], end[1] - start[1]
            L = max(1.0, (dx * dx + dy * dy) ** .5)
            _arrow(d, (int(x), int(y)), (int(x + dx / L * 18), int(y + dy / L * 18)),
                   color, width=4, head=10)
        rendered.append(fr)
    try:
        ref = rendered[0].convert("RGB").convert("P", palette=Image.ADAPTIVE, colors=255)
    except Exception:
        return None
    gif_frames = []
    for fr in rendered:
        gif_frames.append(fr.convert("RGB").quantize(palette=ref))
    out = io.BytesIO()
    gif_frames[0].save(out, format="GIF", save_all=True, append_images=gif_frames[1:],
                       duration=int(duration or 300), loop=0, disposal=2)
    return out.getvalue()


def _build_render(w: dict, era: int = 0, rp_year: int = 0):
    """Отрисовка карты; era — год исторических границ (0 — современные)."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except Exception as exc:
        log.warning("Pillow недоступен: %s", exc)
        return None, "Для карты нужен Pillow. Добавь <code>Pillow</code> в requirements.txt и перезапусти бота."

    a, b = w.get("a"), w.get("b")
    if era:
        geo_map, neo = _geo(), _neo_geo()
        for iso in (a, b):
            iso = str(iso or "").upper()
            if iso and iso not in geo_map and iso in neo:
                geo_map[iso] = neo[iso]     # сторона войны, которой нет на исторической карте
    na, nb = _name(a), _name(b)
    ra, rb = _country(a), _country(b)
    if not ra and not rb:
        return _fallback(w)
    ctl = _control(w)
    # Свои территории: метрополия + аннексии + вассалы + зависимые/колониальные земли с карты.
    game_a, game_b = _game_owned(a), _game_owned(b)
    owned_a, owned_b = _expand_map_owned(game_a), _expand_map_owned(game_b)
    try:
        ann = world.annexed_map()
    except Exception:
        ann = {}
    aa, bb = str(a or "").upper(), str(b or "").upper()
    b_by_a = bool(bb and str(ann.get(bb) or "").upper() == aa)
    a_by_b = bool(aa and str(ann.get(aa) or "").upper() == bb)
    if not b_by_a:
        owned_a.discard(bb)
        owned_a -= game_b
    else:
        owned_b.discard(bb)
        owned_a.add(bb)
    if not a_by_b:
        owned_b.discard(aa)
        owned_b -= game_a
    else:
        owned_b.add(aa)
    side_ra = _side_geometry(a, owned_a)
    side_rb = _side_geometry(b, owned_b)
    extra_boxes = [tuple(rec["bbox"]) for key, rec in _geo().items()
                   if key in owned_a or key in owned_b]
    resolved, unresolved = _resolve_control(a, b, ctl)
    resolved = _filter_owned(resolved, owned_a, owned_b, a, b)
    resolved = _partial_entries(a, b, ctl, resolved, str(w.get("front") or ""))
    resolved = _filter_owned(resolved, owned_a, owned_b, a, b)
    battles = _battle_entries(a, b, ctl, resolved)
    focus_points = _focus_geo_points(a, b, ctl, str(w.get("front") or ""))
    if not battles:
        battles = _front_battle_entries(focus_points, str(w.get("front") or ""), a, b)
    landing_ops = _landing_ops(a, b, ctl, str(w.get("front") or ""))
    aspect = (MAP[2] - MAP[0]) / max(1, (MAP[3] - MAP[1]))
    bounds, theater_iso, is_far, adjacent = _theater_geometry(
        ra, rb, a, b, ctl, resolved, str(w.get("front") or ""), extra_boxes=extra_boxes)
    bounds = _fit_bounds(bounds, aspect)
    bounds = _fit_bounds(_expand_for_strikes(bounds, a, b, theater_iso), aspect)
    theater_name = _name(theater_iso) if theater_iso else (nb if is_far else "театр")
    show_inset = bool(is_far)
    legend_left = False
    map_adjacent = bool(adjacent or (side_ra and side_rb and _shared_border(side_ra, side_rb)))
    proj = _Proj(bounds, MAP)
    _prepare_partial_geometry((W, H), proj, bounds, resolved, side_ra, side_rb, a, b, ctl)

    battle_px = []
    for bt in battles:
        x, y = proj.xy(bt["lon"], bt["lat"])
        if MAP[0] - 20 < x < MAP[2] + 20 and MAP[1] - 20 < y < MAP[3] + 20:
            battle_px.append((int(x), int(y)))
    landings = []
    for L in landing_ops:
        x, y = proj.xy(L["lon"], L["lat"])
        if not (MAP[0] - 30 < x < MAP[2] + 30 and MAP[1] - 30 < y < MAP[3] + 30):
            continue
        sea = _sea_vector(proj, L.get("iso") or theater_iso or b, L["lon"], L["lat"])
        color = _control_edge_color(L["side"]) if L["side"] in ("A", "B") else GOLD
        landings.append({"x": int(x), "y": int(y), "ux": sea[0] if sea else None,
                         "uy": sea[1] if sea else None, "color": color,
                         "name": L["name"], "side": L["side"], "stage": L["stage"]})

    img = _ocean_backdrop()
    d = ImageDraw.Draw(img, "RGBA")
    _draw_grid(d, proj, bounds)
    d.rectangle(MAP, outline=(91, 132, 148, 200), width=2)

    al = world.war_allies()
    pair = al.get(f"{a}|{b}") or al.get(f"{b}|{a}") or {}
    allies_a, allies_b = set(pair.get("a") or []), set(pair.get("b") or [])
    allies_a_map = _expand_map_owned(allies_a) - owned_a - owned_b
    allies_b_map = _expand_map_owned(allies_b) - owned_a - owned_b
    img, visible = _draw_land(img, proj, bounds, a, b, allies_a_map, allies_b_map, owned_a, owned_b)
    img = _draw_control_areas(img, proj, resolved, a, b)
    img, region_labels = _draw_regions(img, proj, a, b)
    masks = _control_masks(img.size, proj, side_ra, side_rb, resolved)
    img, front_bbox, front_mask = _draw_control_front(img, proj, masks, map_adjacent)
    front_path = _line_path(front_mask) if front_mask is not None else None
    # частичные плацдармы — поверх линии фронта, иначе 5-км отрезок теряется под жёлтой линией
    for e in resolved:
        if e.get("partial") and e.get("_geom"):
            img = _paint_partial(img, e)
    d = ImageDraw.Draw(img, "RGBA")

    # названия морей — чтобы карта читалась как географическая
    for sea, lon, lat in (("ЧЁРНОЕ МОРЕ", 34, 43), ("БАЛТИЙСКОЕ МОРЕ", 19, 57),
                          ("СРЕДИЗЕМНОЕ МОРЕ", 18, 35), ("КАСПИЙСКОЕ МОРЕ", 51, 42),
                          ("СЕВЕРНОЕ МОРЕ", 3, 56), ("ЭГЕЙСКОЕ МОРЕ", 25, 38),
                          ("ЮЖНО-КИТАЙСКОЕ МОРЕ", 113, 15), ("ТИХИЙ ОКЕАН", 155, 20)):
        x, y = proj.xy(lon, lat)
        if MAP[0] + 30 < x < MAP[2] - 30 and MAP[1] + 30 < y < MAP[3] - 30:
            _text(d, (x + 1, y + 1), sea, _font(14), (3, 10, 18), anchor="mm")
            _text(d, (x, y), sea, _font(14), (116, 163, 178), anchor="mm")

    adv = ctl.get("adv") if isinstance(ctl.get("adv"), dict) else {}
    try:
        km_a, km_b = float(adv.get("A") or 0), float(adv.get("B") or 0)
    except (TypeError, ValueError):
        km_a = km_b = 0.0
    arrows = _draw_offensive_arrows(d, proj, side_ra, side_rb, a, b, ctl, map_adjacent) or []

    center = None
    if front_bbox:
        center = ((front_bbox[0] + front_bbox[2]) // 2, (front_bbox[1] + front_bbox[3]) // 2)
    else:
        target = _country(theater_iso) if theater_iso else (rb or ra)
        if target:
            center = proj.xy(*target["label"])
    legend_left = bool(not show_inset and center and center[0] > (MAP[0] + MAP[2]) / 2)

    # маркеры столиц
    used = []
    for iso, color in ((a, A_EDGE), (b, B_EDGE)):
        if not iso:
            continue
        lon, lat, cap_name, exact = _capital(iso)
        x, y = proj.xy(lon, lat)
        if MAP[0] + 8 < x < MAP[2] - 8 and MAP[1] + 8 < y < MAP[3] - 8:
            _capital_marker(d, x, y, color, exact)
            _label(d, (x, y - 31), f"{cap_name}", _font(18, True), WHITE, used)
            rec = _country(iso)
            if rec:
                lx, ly = proj.xy(*rec["label"])
                if abs(lx - x) + abs(ly - y) > 45:
                    _label(d, (lx, ly), _name(iso), _font(19, True), color, used)
        if iso == a and not show_inset and not legend_left:
            d.rectangle([MAP[0] + 22, MAP[1] + 20, MAP[0] + 55, MAP[1] + 53], fill=(*A_FILL, 245), outline=A_EDGE, width=2)
            _text(d, (MAP[0] + 38, MAP[1] + 36), "A", _font(23, True), WHITE, anchor="mm")
        if iso == b and not show_inset and not legend_left:
            d.rectangle([MAP[0] + 62, MAP[1] + 20, MAP[0] + 95, MAP[1] + 53], fill=(*B_FILL, 245), outline=B_EDGE, width=2)
            _text(d, (MAP[0] + 78, MAP[1] + 36), "B", _font(23, True), WHITE, anchor="mm")

    # подписи соседних стран; аннексированные территории помечаем флагом
    neutral_shown = 0
    for rec in visible:
        iso = rec["iso"]
        if iso in (a, b):
            continue
        lx, ly = proj.xy(*rec["label"])
        if not (MAP[0] + 12 < lx < MAP[2] - 12 and MAP[1] + 12 < ly < MAP[3] - 12):
            continue
        if iso in owned_a:
            _label(d, (lx, ly), f"🏴 {_short(rec['name'], 20)}", _font(14, True), A_EDGE, used)
        elif iso in owned_b:
            _label(d, (lx, ly), f"🏴 {_short(rec['name'], 20)}", _font(14, True), B_EDGE, used)
        elif neutral_shown < 7:
            neutral_shown += 1
            _label(d, (lx, ly), _short(rec["name"], 22), _font(13), (151, 175, 183), used)

    # небольшие города и посёлки вокруг фронта (сначала они, затем — свободные места для областей)
    shown_places = _draw_places(d, proj, bounds, used, a, b, center) or set()
    for iso in (a, b):
        try:
            _lon, _lat, cap, _exact = _capital(iso)
            shown_places.add(str(cap).strip().lower())
            shown_places.add(_place_name(cap).lower())
        except Exception:
            pass

    # названия областей (по admin-1 или по центрам городов) — мелко и только в кадре
    region_shown = 0
    for lon, lat, name in region_labels:
        lname = str(name).strip().lower()
        if lname in shown_places or lname in ("киев", "kiev", "kyiv"):
            continue
        x, y = proj.xy(lon, lat)
        if not (MAP[0] + 16 < x < MAP[2] - 16 and MAP[1] + 16 < y < MAP[3] - 16):
            continue
        if region_shown >= 12:
            break
        if _label(d, (x, y), _short(name, 20), _font(10), (157, 193, 194), used,
                  bg=(7, 17, 24)):
            region_shown += 1

    # подписи реальных областей/городов из контроля вердикта
    img = _draw_battle_entries(img, proj, battles)
    img = _draw_landing_anchors(img, proj, landings)
    d = ImageDraw.Draw(img, "RGBA")
    _draw_theater_marker(d, proj, theater_iso, ctl, resolved, str(w.get("front") or ""), is_far, battles)
    _draw_control_labels(d, proj, resolved)
    if front_bbox:
        _pill(d, (MAP[0] + 18, MAP[3] - 30), "ЖЁЛТАЯ ЛИНИЯ — ЛИНИЯ СОПРИКОСНОВЕНИЯ",
              _font(11, True), (255, 226, 137), bg=(60, 35, 8))

    # ядерные удары — поверх подписей, чтобы эпицентр и осадки не терялись
    img, strike_info = _draw_strikes(img, proj, bounds, a, b)
    d = ImageDraw.Draw(img, "RGBA")
    if show_inset:
        img = _draw_world_inset(img, a, b, theater_name, theater_iso,
                                owned_a=owned_a, owned_b=owned_b)
        d = ImageDraw.Draw(img, "RGBA")

    # компас и масштаб
    _compass(d, MAP[2] - 70, MAP[1] + 270)
    _scale(d, proj, bounds)

    # легенда: у далёкого театра — справа, у соседнего — слева, чтобы не закрывать фронт
    if legend_left:
        lx0, lx1 = MAP[0] + 18, MAP[0] + 368
    else:
        lx0, lx1 = MAP[2] - 368, MAP[2] - 18
    ly0, ly1 = MAP[1] + 18, MAP[1] + 355
    d = _paste_band(img, (lx0, ly0, lx1, ly1), ((10, 20, 33), (6, 13, 23), (5, 11, 20)),
                    outline=(255, 205, 100, 110), radius=10, width=1)
    _text(d, (lx0 + 16, ly0 + 12), "ЛЕГЕНДА", _font(17, True), GOLD, shadow=True)
    d.line([(lx0 + 16, ly0 + 40), (lx1 - 16, ly0 + 40)], fill=(*GOLD, 120), width=1)
    front_item = (GOLD, "линия соприкосновения", "граница зон контроля") if map_adjacent else \
        (GOLD, "экспедиционный театр", "стороны и район — во вставке")
    items = [(A_EDGE, f"A · {_short(na, 16)}", "своя территория A"), (B_EDGE, f"B · {_short(nb, 16)}", "своя территория B"),
             front_item, (CAP, "столица", "звезда"),
             (A_FILL, "оккупировано", "цвет + штриховка"), ((255, 166, 86), "бои", "эпизоды из вердикта")]
    if strike_info:
        items.append(((255, 166, 86), "ядерный удар", "эпицентр и осадки"))
    if any(e.get("partial") for e in resolved):
        items.append((A_OCC_FILL, "частичное продвижение", "полоса ≈км от фронта"))
    if landings:
        items.append(((255, 214, 120), "десант/высадка", "плацдарм и стрелка с моря"))
    yy = ly0 + 52
    for color, title, sub in items:
        if title == "столица":
            _capital_marker(d, lx0 + 25, yy + 6, color, True)
        elif title == "линия соприкосновения":
            d.line([(lx0 + 14, yy + 6), (lx0 + 37, yy + 6)], fill=(6, 5, 2, 160), width=7)
            d.line([(lx0 + 14, yy + 6), (lx0 + 37, yy + 6)], fill=GOLD, width=4)
            d.line([(lx0 + 14, yy + 1), (lx0 + 37, yy + 11)], fill=(255, 145, 100), width=1)
        elif title == "оккупировано":
            d.rounded_rectangle([lx0 + 14, yy - 2, lx0 + 37, yy + 14], radius=3, fill=(*A_OCC_FILL, 255),
                                outline=(*A_EDGE, 150), width=1)
            for off in range(lx0 + 12, lx0 + 40, 6):
                d.line([(off, yy + 15), (off + 10, yy - 3)], fill=(5, 13, 20, 220), width=2)
        elif title == "бои":
            for r, c in ((10, (255, 120, 62, 80)), (5, (255, 220, 130, 240))):
                d.ellipse([lx0 + 25 - r, yy + 6 - r, lx0 + 25 + r, yy + 6 + r], fill=c)
        elif title == "частичное продвижение":
            d.rounded_rectangle([lx0 + 14, yy - 2, lx0 + 37, yy + 14], radius=3, fill=(*A_OCC_FILL, 255),
                                outline=(*A_EDGE, 150), width=1)
            for off in range(lx0 + 12, lx0 + 40, 6):
                d.line([(off, yy + 15), (off + 8, yy - 3)], fill=(5, 13, 20, 220), width=2)
        else:
            d.rounded_rectangle([lx0 + 14, yy - 2, lx0 + 37, yy + 14], radius=4, fill=(*color, 255),
                                outline=(230, 240, 245, 110), width=1)
        _text(d, (lx0 + 50, yy - 2), title, _font(14, True), WHITE)
        _text(d, (lx0 + 50, yy + 15), sub, _font(12), MUTED)
        yy += 37

    # шапка: градиентное знамя с эмблемой скрещённых клинков
    d.rectangle([0, 0, W, 144], fill=(4, 11, 21, 255))
    d = _paste_band(img, (0, 0, W, 144), ((12, 24, 40), (16, 34, 54), (8, 17, 29)),
                    outline=(255, 205, 100, 90), radius=0, width=1)
    d.rectangle([0, 140, W, 144], fill=(*GOLD, 195))
    d.rectangle([0, 0, 10, 142], fill=(*A_EDGE, 235))
    d.rectangle([W - 10, 0, W, 142], fill=(*B_EDGE, 235))
    ex, ey = 38, 38
    d.line([(ex - 13, ey + 11), (ex + 13, ey - 11)], fill=(255, 213, 120), width=5)
    d.line([(ex - 13, ey - 11), (ex + 13, ey + 11)], fill=(228, 236, 242), width=5)
    d.ellipse([ex - 5, ey - 5, ex + 5, ey + 5], fill=(255, 238, 176), outline=(90, 68, 20))
    _text(d, (66, 21), "ВОЕННАЯ КАРТА", _font(42, True), WHITE, shadow=True)
    _text(d, (66, 76), _fit_text(d, f"{na}  ↔  {nb}", _font(29, True), 740), _font(29, True), GOLD, shadow=True)
    mode_note = " · ЭКСПЕДИЦИОННЫЙ ТЕАТР" if is_far else ""
    _text(d, (68, 119), f"ТЕАТР: {_short(theater_name, 28)}{mode_note} · ХОД {w.get('turn') or 0} · "
                       f"области и населённые пункты", _font(16), MUTED)
    try:
        fnum = json.loads(w.get("fnum") or "{}")
    except ValueError:
        fnum = {}
    chip_x = W - 510
    for label, value, color in (("A · силы", _fmt_int(fnum.get("A")), A_EDGE),
                                 ("B · силы", _fmt_int(fnum.get("B")), B_EDGE)):
        d.rounded_rectangle([chip_x, 24, chip_x + 220, 65], radius=9, fill=(10, 21, 33, 242),
                            outline=(*color, 205), width=2)
        d.rounded_rectangle([chip_x + 2, 24, chip_x + 5, 65], radius=2, fill=(*color, 170))
        _text(d, (chip_x + 16, 31), label, _font(13, True), color)
        _text(d, (chip_x + 16, 48), value, _font(17, True), WHITE)
        chip_x += 236
    source_note = (f"ГРАНИЦЫ · {era} ГОД · HISTORICAL-BASEMAPS" if era else
                   "NATURAL EARTH · ГРАНИЦЫ · ADMIN-1 · PLACES")
    _text(d, (W - 510, 104), source_note, _font(13, True), MUTED)

    # нижние панели
    fy = MAP[3] + 20
    front_txt = str(w.get("front") or "Фронт ещё не определён.")
    forces_txt = str(w.get("forces") or "Силы не заданы.")
    shift_txt = f"Продвижение: A +{km_a:.0f} км · B +{km_b:.0f} км"
    strike_line = ""
    if strike_info:
        strike_line = " · ".join(
            f"{s.get('place') or 'удар'} ({_mt_text(s.get('mt'))} Мт, осадки ~{s.get('fallout_km', '?')} км)"
            for s in strike_info[-3:])
        strike_line = "ЯДЕРНЫЕ УДАРЫ: " + strike_line
    control = ctl if isinstance(ctl, dict) else {}
    def _ctrl_names(side):
        vals = []
        for e in resolved:
            if e.get("side") != side:
                continue
            name = str(e.get("name") or "").strip()
            if e.get("partial"):
                name += f" (≈{int(e.get('advance_km') or 0)} км)"
            if name and name not in vals:
                vals.append(name)
        return ", ".join(vals[:6]) or "—"
    ca, cb = _ctrl_names("A"), _ctrl_names("B")
    unresolved_txt = ""
    if any(unresolved.values()):
        unresolved_txt = "не сопоставлено: " + "; ".join(
            f"{s}: {', '.join(v[:3])}" for s, v in unresolved.items() if v)
    front_lines = [(_short(x, 72), _font(15), MUTED) for x in _wrap(front_txt, 70)[:2]]
    front_lines += [(shift_txt, _font(14, True), GOLD)]
    if unresolved_txt:
        front_lines.append((_short(unresolved_txt, 76), _font(11), (255, 174, 104)))
    if strike_line:
        front_lines.append((_short(strike_line, 76), _font(12, True), (255, 166, 86)))
    _panel(d, (MAP[0], fy, MAP[0] + 620, H - 22), "ФРОНТ · ПРОДВИЖЕНИЕ", front_lines, GOLD)
    _panel(d, (MAP[0] + 636, fy, MAP[0] + 1060, H - 22), "СИЛЫ НА ФРОНТЕ",
           [(f"A · {_name(a)}: {_fmt_int(fnum.get('A'))}", _font(15, True), A_EDGE),
            (f"B · {_name(b)}: {_fmt_int(fnum.get('B'))}", _font(15, True), B_EDGE),
            (_short(forces_txt.replace(chr(10), ' · '), 72), _font(13), MUTED)], GOLD)
    _panel(d, (MAP[0] + 1076, fy, MAP[2], H - 22), "КОНТРОЛЬ ИЗ ВЕРДИКТА",
           [(f"A: {_short(ca, 55)}", _font(13), A_EDGE), (f"B: {_short(cb, 55)}", _font(13), B_EDGE)]
           +([(_short(unresolved_txt, 55), _font(11), (255, 174, 104))] if unresolved_txt else []),
           GOLD)
    footer_src = (f"Границы: {era} · Historical Basemaps (aourednik)" if era else "Natural Earth")
    _text(d, (MAP[2], H - 4), f"{footer_src} · контроль и бои — из вердикта · фронт — граница зон контроля",
          _font(12), (103, 132, 145), anchor="rs")

    out = io.BytesIO()
    base_rgb = _final_polish(img)
    anim = {"front": front_path, "battles": battle_px, "landings": landings, "arrows": arrows}
    gif = None
    try:
        gif = _animated_gif(base_rgb, anim)
    except Exception:
        gif = None
    animated = bool(gif and len(gif) < 9_000_000)
    if not animated:
        base_rgb.save(out, format="PNG")
    lines = [f"🗺 <b>Карта войны · {esc(na)} ↔ {esc(nb)}</b>",
             f"🔁 Ход: <b>{w.get('turn') or 0}</b> · 🎯 <b>Театр:</b> {esc(_short(theater_name, 28))}"
             f"{' · экспедиционный' if is_far else ''}"]
    if era:
        era_line = f"🗓 Границы: <b>{era} год</b>"
        if rp_year and rp_year != era:
            era_line += f" <i>(эпоха {rp_year})</i>"
        lines.append(era_line + " · historical-basemaps")
    lines += [f"🧭 <b>Фронт:</b> {esc(_short(front_txt, 110))}",
              f"📈 <b>{esc(shift_txt)}</b>"]
    if ca != "—" or cb != "—":
        parts = []
        if ca != "—":
            parts.append(f"A — {esc(_short(ca, 60))}")
        if cb != "—":
            parts.append(f"B — {esc(_short(cb, 60))}")
        lines.append("🏴 <b>Контроль:</b> " + "; ".join(parts))
    if unresolved_txt:
        lines.append(f"⚠️ {esc(_short(unresolved_txt, 100))}")
    if ctl.get("advance_km"):
        lines.append(f"↪️ Последний прорыв: <b>≈{int(ctl.get('advance_km') or 0)} км</b>")
    if battles:
        lines.append("💥 <b>Бои:</b> " + esc(_short(", ".join(b["name"] for b in battles[:3]), 90)))
    lines.append("<i>Подробности — на карте; подпись сокращена под лимит Telegram.</i>")
    if animated:
        lines.append("🎞 <i>Анимированная карта: фронт, бои и десанты в движении.</i>")
    caption = _caption_safe(lines)
    data = gif if animated else out.getvalue()
    return data, caption


def _panel(draw, box, title, lines, accent=GOLD):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0, y0, x1, y1], radius=12, fill=(8, 17, 29, 242),
                           outline=(54, 82, 100, 200), width=1)
    draw.rounded_rectangle([x0 + 2, y0 + 2, x1 - 2, y0 + 11], radius=5, fill=(*accent, 42))
    draw.rectangle([x0, y0, x0 + 4, y1], fill=accent)
    _text(draw, (x0 + 18, y0 + 12), title, _font(18, True), accent, shadow=True)
    draw.line([(x0 + 18, y0 + 42), (x1 - 18, y0 + 42)], fill=(*accent, 90), width=1)
    yy = y0 + 54
    for line, font, color in lines:
        _text(draw, (x0 + 18, yy), _fit_text(draw, line, font, x1 - x0 - 36), font, color)
        yy += 25


def _fallback(w):
    """Если GeoJSON не установлен: хотя бы читаемая схема с морской подложкой и маркерами."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None, "Для карты нужен Pillow."
    a, b = w.get("a"), w.get("b")
    na, nb = _name(a), _name(b)
    img = _gradient(W, H, OCEAN_TOP, OCEAN_BOTTOM).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    proj = _Proj(_fit_bounds((-180, -55, 180, 78), (MAP[2] - MAP[0]) / (MAP[3] - MAP[1])), MAP)
    _draw_grid(d, proj, (-180, -55, 180, 78))
    d.rectangle(MAP, outline=(91, 132, 148, 200), width=2)
    p0 = proj.xy(*_region_point(a))
    p1 = proj.xy(*_region_point(b))
    _draw_front(d, [p0, ((p0[0] + p1[0]) // 2, (p0[1] + p1[1]) // 2 + 22), p1], False)
    for (x, y), color, nm in ((p0, A_EDGE, na), (p1, B_EDGE, nb)):
        _capital_marker(d, x, y, color, False)
        _label(d, (x, y - 30), nm, _font(20, True), WHITE, [])
    d.rectangle([0, 0, W, 142], fill=(4, 11, 21, 248))
    d.rectangle([0, 140, W, 144], fill=(*GOLD, 190))
    _text(d, (52, 24), "ВОЕННАЯ КАРТА", _font(42, True), WHITE, shadow=True)
    _text(d, (52, 79), f"{na}  ↔  {nb}", _font(29, True), GOLD, shadow=True)
    _text(d, (54, 119), "СХЕМАТИЧЕСКИЙ РЕЖИМ · установите world_countries.geojson", _font(15), MUTED)
    _text(d, (MAP[0], H - 40), "Файл контуров не найден: карта показывает только театр и стороны.",
          _font(15), MUTED)
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    caption = (f"🗺 <b>Карта войны · {esc(na)} ↔ {esc(nb)}</b>\n"
               f"🔁 Ход: <b>{w.get('turn') or 0}</b>\n"
               f"🧭 <b>Фронт:</b> {esc(_short(str(w.get('front') or 'не определён'), 250))}\n"
               "<i>Файл world_countries.geojson не найден — карта схематическая.</i>")
    return out.getvalue(), caption





def _scale(draw, proj, bounds):
    lon0, lat0, lon1, lat1 = bounds
    x0, y0, x1, y1 = proj.rect
    midlat = (lat0 + lat1) / 2
    km_per_deg = 111.32 * max(0.1, math.cos(math.radians(_clamp(midlat, -80, 80))))
    px_per_deg = (x1 - x0) / max(1e-6, lon1 - lon0)
    km_per_px = km_per_deg / max(1e-6, px_per_deg)
    raw = km_per_px * 180
    nice = 100 if raw <= 100 else 250 if raw <= 250 else 500 if raw <= 500 else 1000 if raw <= 1000 else 2000
    length = int(nice / max(1e-6, km_per_px))
    x, y = x1 - length - 34, y1 - 26
    draw.rounded_rectangle([x - 18, y - 28, x + length + 18, y + 24], radius=9,
                           fill=(7, 15, 26, 215), outline=(120, 150, 165, 130), width=1)
    draw.line([(x, y - 1), (x + length, y - 1)], fill=(6, 12, 20, 220), width=5)
    draw.line([(x, y), (x + length, y)], fill=(255, 213, 120), width=3)
    draw.line([(x, y - 6), (x, y + 6)], fill=(255, 213, 120), width=3)
    draw.line([(x + length, y - 6), (x + length, y + 6)], fill=(255, 213, 120), width=3)
    _text(draw, (x + length / 2, y - 14), f"{nice} км", _font(14, True), WHITE, anchor="mm", shadow=True)


def _fmt_int(v):
    try:
        return f"{int(float(v)):,}".replace(",", " ")
    except (TypeError, ValueError):
        return "—"


REGION_POS = {
    "NAM": (-100, 42), "CAR": (-75, 18), "SAM": (-58, -12), "WEU": (4, 47), "NEU": (16, 61),
    "CEU": (19, 49), "BAL": (23, 42), "EEU": (45, 52), "CAU": (45, 41), "CAS": (65, 43),
    "ME": (45, 29), "NAF": (12, 27), "SSA": (25, 5), "SAS": (78, 21), "SEA": (110, 5),
    "EAS": (115, 32), "OCE": (145, -27),
}


def _region_point(iso):
    return REGION_POS.get(geo.REGION.get(iso), (35, 50))


def _fake_rec(iso):
    lon, lat = _region_point(iso)
    return {"bbox": (lon - 7, lat - 6, lon + 7, lat + 6), "label": (lon, lat), "iso": iso}


def _compass(draw, x, y):
    draw.ellipse([x - 36, y - 36, x + 36, y + 36], fill=(7, 16, 28, 235),
                 outline=(255, 205, 100, 190), width=2)
    draw.ellipse([x - 29, y - 29, x + 29, y + 29], outline=(190, 212, 224, 90), width=1)
    draw.line([(x - 33, y), (x - 15, y)], fill=(212, 228, 235, 150), width=1)
    draw.line([(x + 15, y), (x + 33, y)], fill=(212, 228, 235, 150), width=1)
    draw.line([(x, y - 33), (x, y - 15)], fill=(212, 228, 235, 150), width=1)
    draw.line([(x, y + 15), (x, y + 33)], fill=(212, 228, 235, 150), width=1)
    draw.polygon([(x, y - 27), (x - 9, y + 5), (x, y), (x + 9, y + 5)], fill=(255, 211, 116))
    draw.polygon([(x, y + 27), (x - 9, y - 5), (x, y), (x + 9, y - 5)], fill=(111, 137, 151))
    _text(draw, (x, y - 46), "С", _font(18, True), GOLD, anchor="mm")







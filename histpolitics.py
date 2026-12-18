"""
HISTPOLITICS.PY — исторические законы, идеологии и политики стран по эпохам.

Используется как значения по умолчанию для /laws и карточки страны, если игрок
ещё не менял идеологию/политику. Например, Германия 1936 года — «Нацизм»,
всеобщая воинская повинность, государственная пресса и т.п.
"""


def _cur_year(year=None) -> int:
    if year is not None:
        try:
            return int(year)
        except (TypeError, ValueError):
            return 0
    try:
        from rptime import get_rp_datetime
        return int(get_rp_datetime().get("year") or 0)
    except Exception:
        return 0


_CLIQUES = {
    "H_GUANGXI_CLIQUE", "H_YUNNAN_CLIQUE", "H_SICHUAN_CLIQUE", "H_SHANXI_CLIQUE",
    "H_FENGTIAN_CLIQUE", "H_ZHILI_CLIQUE", "H_ANHUI_CLIQUE", "H_MA_CLIQUE",
    "H_XINJIANG_CLIQUE", "H_CHINESE_WARLORDS",
}
_WARSAW = {"POL", "HUN", "ROU", "BGR", "CZE", "SVK", "ALB", "H_GDR", "MNG"}


def _ideology(iso: str, y: int) -> str:
    iso = str(iso or "").upper()
    if iso in _CLIQUES:
        return "Военная диктатура"
    if iso in ("H_QING_EMPIRE", "H_RUSSIAN_EMPIRE", "H_AUSTRO_HUNGARY",
               "H_OTTOMAN", "H_PERSIA", "H_ABYSSINIA", "H_GERMAN_EMPIRE", "H_PRUSSIA"):
        return "Монархизм"
    if iso in ("H_USSR", "H_RSFSR"):
        return "Сталинизм" if 1927 <= y <= 1953 else "Коммунизм"
    if iso == "H_GDR" or (iso in _WARSAW and 1945 <= y <= 1990):
        return "Коммунизм"
    if iso == "H_YUGOSLAVIA":
        return "Коммунизм" if 1945 <= y <= 2000 else "Конституционная монархия"
    if iso == "H_CZECHOSLOVAKIA":
        return "Коммунизм" if 1948 <= y <= 1989 else "Либеральная демократия"
    if iso == "H_WEIMAR":
        return "Либеральная демократия"
    if iso == "H_THIRD_REICH":
        return "Нацизм"
    if iso in ("H_VICHY_FRANCE", "H_FRANCO_SPAIN", "H_MANDATORY_PALESTINE", "H_TRANSJORDAN"):
        return "Авторитаризм"
    if iso in ("H_KINGDOM_ITALY", "H_ITALIAN_LIBYA", "H_ITALIAN_SOMALILAND"):
        return "Фашизм" if 1922 <= y <= 1943 else "Конституционная монархия"
    if iso == "H_REPUBLIC_OF_CHINA":
        return "Национализм"
    if iso in ("H_MANCHUKUO", "H_MENGJIANG"):
        return "Авторитаризм"
    if iso == "H_BRITISH_RAJ" or iso == "H_CEYLON":
        return "Конституционная монархия"
    if iso in ("H_BELGIAN_CONGO", "H_DUTCH_EAST_INDIES", "H_FRENCH_INDOCHINA"):
        return "Авторитаризм"
    if iso == "H_SIAM":
        return "Абсолютная монархия" if y <= 1932 else "Конституционная монархия"
    if iso in ("H_KINGDOM_EGYPT", "H_KINGDOM_LIBYA"):
        return "Конституционная монархия"
    if iso in ("H_MESOPOTAMIA", "H_NORTHERN_RHODESIA", "H_SOUTHERN_RHODESIA", "H_RHODESIA",
               "H_NYASALAND", "H_TANGANYIKA", "H_GOLD_COAST", "H_UPPER_VOLTA", "H_DAHOMEY",
               "H_ZAIRE", "H_ANGLO_EGYPTIAN_SUDAN"):
        return "Авторитаризм"
    if iso == "DEU":
        if y <= 1918:
            return "Монархизм"
        if 1919 <= y <= 1932:
            return "Либеральная демократия"
        if 1933 <= y <= 1945:
            return "Нацизм"
        return "Либеральная демократия"
    if iso == "ITA":
        if 1861 <= y <= 1921:
            return "Конституционная монархия"
        if 1922 <= y <= 1943:
            return "Фашизм"
        if 1944 <= y <= 1945:
            return "Авторитаризм"
        return "Либеральная демократия"
    if iso == "JPN":
        if y <= 1930:
            return "Конституционная монархия"
        if 1931 <= y <= 1945:
            return "Милитаризм"
        return "Конституционная монархия"
    if iso == "RUS":
        if y <= 1917:
            return "Монархизм"
        if 1918 <= y <= 1991:
            return "Сталинизм" if 1927 <= y <= 1953 else "Коммунизм"
        return "Авторитаризм" if y >= 2000 else "Либеральная демократия"
    if iso in ("UKR", "BLR", "KAZ", "UZB", "TJK", "TKM", "KGZ", "GEO", "ARM", "AZE",
               "EST", "LVA", "LTU", "MDA"):
        if 1922 <= y <= 1991:
            return "Коммунизм"
        if iso in ("BLR", "KAZ", "UZB", "TJK", "TKM", "AZE"):
            return "Авторитаризм"
        return "Либеральная демократия"
    if iso in ("USA", "CAN", "GBR", "IRL", "AUS", "NZL", "NLD", "BEL", "LUX", "CHE",
               "DNK", "NOR", "SWE", "FIN", "ISL"):
        if iso in ("GBR", "CAN", "AUS", "NZL", "NLD", "BEL", "DNK", "NOR", "SWE"):
            return "Конституционная монархия"
        return "Либеральная демократия"
    if iso == "AUT":
        if 1938 <= y <= 1945:
            return "Нацизм"
        return "Авторитаризм" if 1934 <= y <= 1937 else "Либеральная демократия"
    if iso == "FRA":
        return "Авторитаризм" if 1940 <= y <= 1944 else "Либеральная демократия"
    if iso == "ESP":
        return "Авторитаризм" if 1939 <= y <= 1975 else "Либеральная демократия"
    if iso == "PRT":
        return "Авторитаризм" if 1926 <= y <= 1974 else "Либеральная демократия"
    if iso == "GRC":
        if 1936 <= y <= 1941:
            return "Авторитаризм"
        if 1967 <= y <= 1974:
            return "Военная диктатура"
        return "Конституционная монархия" if y <= 1974 else "Либеральная демократия"
    if iso == "TUR":
        if y <= 1922:
            return "Монархизм"
        if 1923 <= y <= 1945:
            return "Авторитаризм"
        return "Либеральная демократия"
    if iso == "POL":
        if 1947 <= y <= 1989:
            return "Коммунизм"
        return "Авторитаризм" if 1926 <= y <= 1939 else "Либеральная демократия"
    if iso == "HUN":
        if 1949 <= y <= 1989:
            return "Коммунизм"
        return "Авторитаризм" if 1920 <= y <= 1944 else "Либеральная демократия"
    if iso == "ROU":
        if 1947 <= y <= 1989:
            return "Коммунизм"
        if 1938 <= y <= 1944:
            return "Авторитаризм"
        return "Конституционная монархия" if y <= 1947 else "Либеральная демократия"
    if iso == "BGR":
        if 1946 <= y <= 1989:
            return "Коммунизм"
        if 1934 <= y <= 1944:
            return "Авторитаризм"
        return "Конституционная монархия" if y <= 1946 else "Либеральная демократия"
    if iso in ("CZE", "SVK"):
        return "Коммунизм" if 1948 <= y <= 1989 else "Либеральная демократия"
    if iso == "ALB":
        if 1944 <= y <= 1990:
            return "Коммунизм"
        if 1939 <= y <= 1943:
            return "Фашизм"
        return "Монархизм" if 1928 <= y <= 1938 else "Либеральная демократия"
    if iso == "CHN":
        if y <= 1911:
            return "Монархизм"
        if 1912 <= y <= 1949:
            return "Национализм"
        return "Коммунизм"
    if iso == "PRK":
        return "Коммунизм"
    if iso == "KOR":
        return "Авторитаризм" if 1948 <= y <= 1987 else "Либеральная демократия"
    if iso == "IND":
        return "Либеральная демократия" if y >= 1947 else "Конституционная монархия"
    if iso == "PAK":
        if y <= 1956:
            return "Конституционная монархия"
        if 1958 <= y <= 1971 or 1977 <= y <= 1988:
            return "Военная диктатура"
        return "Либеральная демократия"
    if iso == "IDN":
        return "Авторитаризм" if 1945 <= y <= 1998 else "Либеральная демократия"
    if iso == "THA":
        if y <= 1932:
            return "Абсолютная монархия"
        if 1938 <= y <= 1944 or 1947 <= y <= 1973 or 1976 <= y <= 1988 or 2014 <= y <= 2019:
            return "Военная диктатура"
        return "Конституционная монархия"
    if iso == "VNM":
        return "Коммунизм" if y >= 1945 else "Монархизм"
    if iso == "MNG":
        return "Коммунизм" if 1924 <= y <= 1990 else "Либеральная демократия"
    if iso == "TWN":
        return "Авторитаризм" if 1949 <= y <= 1995 else "Либеральная демократия"
    if iso == "IRN":
        return "Теократия" if y >= 1979 else "Монархизм"
    if iso in ("SAU", "ARE", "QAT", "KWT", "BHR", "OMN"):
        return "Абсолютная монархия"
    if iso in ("JOR", "MAR"):
        return "Конституционная монархия"
    if iso == "EGY":
        return "Конституционная монархия" if 1922 <= y <= 1952 else "Авторитаризм"
    if iso == "LBY" and y <= 1969:
        return "Конституционная монархия"
    if iso == "IRQ" and y <= 1958:
        return "Конституционная монархия"
    if iso in ("SYR", "LBY", "DZA", "IRQ"):
        return "Авторитаризм"
    if iso == "ISR":
        return "Либеральная демократия"
    if iso == "ZAF":
        if y <= 1948:
            return "Конституционная монархия"
        return "Авторитаризм" if y <= 1994 else "Либеральная демократия"
    if iso == "ETH":
        if y <= 1974:
            return "Монархизм"
        if y <= 1991:
            return "Коммунизм"
        return "Либеральная демократия"
    if iso == "CUB":
        return "Коммунизм" if y >= 1961 else "Авторитаризм"
    if iso == "LAO":
        return "Коммунизм" if y >= 1975 else "Монархизм"
    if iso == "MEX":
        return "Авторитаризм" if 1917 <= y <= 2000 else "Либеральная демократия"
    if iso == "BRA":
        if 1930 <= y <= 1945:
            return "Авторитаризм"
        if 1964 <= y <= 1985:
            return "Военная диктатура"
        return "Либеральная демократия"
    if iso == "ARG":
        if 1976 <= y <= 1983:
            return "Военная диктатура"
        if 1946 <= y <= 1955:
            return "Авторитаризм"
        return "Либеральная демократия"
    if iso == "CHL":
        return "Военная диктатура" if 1973 <= y <= 1990 else "Либеральная демократия"
    if iso == "VEN":
        return "Авторитаризм" if y >= 2000 else "Либеральная демократия"
    if y <= 1918:
        return "Монархизм"
    if y <= 1945:
        return "Авторитаризм"
    if y <= 1990:
        if iso in ("CHN", "PRK", "VNM", "CUB", "LAO", "MNG", "YUG", "ROU", "BGR", "HUN",
                   "POL", "CZE", "SVK", "ALB"):
            return "Коммунизм"
        return "Авторитаризм"
    if iso in ("CHN", "PRK", "VNM", "CUB", "LAO"):
        return "Коммунизм"
    if iso in ("IRN", "SAU", "ARE", "QAT", "KWT", "BHR", "OMN", "EGY", "SYR", "DZA", "LBY",
               "SDN", "ERI", "TCD", "ZWE", "VEN", "NIC", "BLR", "RUS", "KAZ", "UZB", "TJK",
               "TKM", "AZE"):
        return "Авторитаризм"
    return "Либеральная демократия"


_DEM = {
    "Либеральная демократия", "Либерализм", "Социал-демократия", "Социал-либерализм",
    "Демократический социализм", "Консерватизм", "Неоконсерватизм", "Национал-либерализм",
    "Христианская демократия", "Республиканизм", "Прогрессивизм", "Либертарианство",
    "Экологизм", "Конституционная монархия", "Пацифизм",
}
_LEFT = {"Коммунизм", "Сталинизм", "Марксизм", "Ленинизм", "Маоизм", "Троцкизм", "Титоизм", "Экосоциализм"}
_FASC = {"Нацизм", "Фашизм"}

# Политики по умолчанию для идеологий, которые не попадают в крупные семьи.
_CUSTOM_POLICIES = {
    "Корпоративизм": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "state"},
    "Империализм": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "state"},
    "Национал-консерватизм": {"conscription": "limited", "economy": "civil", "order": "restricted", "press": "censored"},
    "Персональная диктатура": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "state"},
    "Олигархия": {"conscription": "limited", "economy": "civil", "order": "restricted", "press": "censored"},
    "Исламизм": {"conscription": "limited", "economy": "civil", "order": "restricted", "press": "censored"},
    "Панарабизм": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "censored"},
    "Панафриканизм": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "censored"},
    "Технократия": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "censored"},
    "Меритократия": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "censored"},
    "Анархизм": {"conscription": "volunteer", "economy": "civil", "order": "free", "press": "free"},
    "Аграризм": {"conscription": "limited", "economy": "civil", "order": "restricted", "press": "censored"},
    "Популизм": {"conscription": "limited", "economy": "mixed", "order": "restricted", "press": "censored"},
    "Изоляционизм": {"conscription": "limited", "economy": "civil", "order": "restricted", "press": "censored"},
}

# Законы по умолчанию для новых идеологий (старые обрабатываются ветками ниже).
_LAWS_BY_IDEO = {
    "Либерализм": ["Гражданские свободы", "Частная собственность", "Свобода прессы"],
    "Неоконсерватизм": ["Традиционные ценности", "Рыночная экономика", "Сильная внешняя политика"],
    "Национал-либерализм": ["Национальные интересы", "Экономические свободы", "Свобода прессы"],
    "Христианская демократия": ["Социальное учение церкви", "Парламентская система", "Свобода прессы"],
    "Республиканизм": ["Республиканская конституция", "Разделение властей", "Гражданские добродетели"],
    "Прогрессивизм": ["Гражданские права", "Социальные реформы", "Свобода прессы"],
    "Социал-либерализм": ["Свобода личности", "Социальные гарантии", "Свобода прессы"],
    "Демократический социализм": ["Социальные гарантии", "Парламентская система", "Свобода прессы"],
    "Либертарианство": ["Минимальное государство", "Свободный рынок", "Свобода прессы"],
    "Экологизм": ["Экологические нормы", "Устойчивое развитие", "Свобода прессы"],
    "Пацифизм": ["Мирная внешняя политика", "Гражданские свободы", "Свобода прессы"],
    "Марксизм": ["Классовое равенство", "Плановая экономика", "Государственная пропаганда"],
    "Ленинизм": ["Авангардная партия", "Плановая экономика", "Государственная пропаганда"],
    "Маоизм": ["Народная партия", "Плановая экономика", "Государственная пропаганда"],
    "Троцкизм": ["Мировая революция", "Плановая экономика", "Государственная пропаганда"],
    "Титоизм": ["Рабочее самоуправление", "Рыночный социализм", "Неприсоединение"],
    "Экосоциализм": ["Экологические нормы", "Общественный сектор", "Социальная справедливость"],
    "Анархизм": ["Отмена государства", "Свободные объединения", "Прямая демократия"],
    "Национал-консерватизм": ["Суверенитет", "Традиционные ценности", "Цензура"],
    "Корпоративизм": ["Корпоративная система", "Классовый мир", "Государственная пропаганда"],
    "Империализм": ["Экспансия", "Военная доктрина", "Государственная пропаганда"],
    "Персональная диктатура": ["Культ личности", "Однопартийная система", "Цензура"],
    "Олигархия": ["Власть элит", "Свободный рынок", "Цензура"],
    "Исламизм": ["Шариат", "Религиозные суды", "Цензура"],
    "Панарабизм": ["Единство арабов", "Общая политика", "Цензура"],
    "Панафриканизм": ["Единство Африки", "Деколонизация", "Свобода прессы"],
    "Технократия": ["Власть экспертов", "Рациональное управление", "Цензура"],
    "Меритократия": ["Власть достойных", "Конкурсный отбор", "Свобода прессы"],
    "Аграризм": ["Опора на крестьян", "Традиционная община", "Цензура"],
    "Популизм": ["Прямая связь с народом", "Антиэлитная риторика", "Цензура"],
    "Изоляционизм": ["Невмешательство", "Закрытые границы", "Цензура"],
}


def _is_war(iso: str, y: int) -> bool:
    try:
        import world
        if world.at_war(iso):
            return True
    except Exception:
        pass
    if 1939 <= y <= 1945 and iso in ("DEU", "ITA", "JPN", "GBR", "FRA", "RUS", "USA", "CHN",
                                      "CAN", "AUS", "NZL", "POL", "NLD", "BEL", "GRC", "YUG"):
        return True
    if 1914 <= y <= 1918 and iso in ("DEU", "AUT", "HUN", "TUR", "GBR", "FRA", "RUS", "ITA",
                                      "USA", "SER", "SRB", "BGR", "ROU"):
        return True
    return False


def _conscription_for(iso: str, y: int, ideology: str) -> str:
    """Историческая воинская обязанность/призыв по стране и году: volunteer | limited | universal."""
    iso = str(iso or "").upper()
    if iso == "USA":
        return "limited" if (1917 <= y <= 1918 or 1940 <= y <= 1973) else "volunteer"
    if iso == "GBR":
        return "limited" if (1916 <= y <= 1918 or 1939 <= y <= 1960) else "volunteer"
    if iso in ("CAN", "AUS", "NZL", "ZAF", "IRL"):
        if 1939 <= y <= 1945 and iso in ("CAN", "NZL", "AUS"):
            return "limited"
        return "volunteer"
    if iso == "FRA":
        return "universal" if y <= 2001 else "volunteer"
    if iso == "DEU":
        if 1914 <= y <= 1918 or 1935 <= y <= 1945 or 1955 <= y <= 2010:
            return "universal"
        return "limited" if 1919 <= y <= 1934 else "volunteer"
    if iso == "ITA":
        return "universal" if y <= 2004 else "volunteer"
    if iso == "JPN":
        return "universal" if y <= 1945 else "volunteer"
    if iso == "RUS":
        return "universal" if y <= 1991 else "limited"
    if iso in ("UKR", "BLR", "KAZ", "UZB", "KGZ", "TJK", "TKM", "ARM", "AZE", "GEO", "MDA"):
        return "universal" if y <= 1991 else "limited"
    if iso in ("EST", "LVA", "LTU"):
        return "limited"
    if iso == "CHN":
        return "limited" if y >= 1933 else "volunteer"
    if iso == "PRK":
        return "universal"
    if iso == "KOR":
        return "limited"
    if iso == "ISR":
        return "universal" if y >= 1948 else "volunteer"
    if iso in ("POL", "HUN", "ROU", "BGR", "GRC", "TUR", "H_YUGOSLAVIA", "SRB", "HRV", "SVN",
               "BIH", "MKD", "MNE", "CZE", "SVK", "AUT", "ESP", "PRT", "NLD", "BEL", "DNK",
               "NOR", "SWE", "FIN", "CHE"):
        early_vol = {"ESP": 2002, "PRT": 2004, "NLD": 1997, "BEL": 1995, "AUT": 2006,
                     "CZE": 2005, "SVK": 2006, "HUN": 2004, "ROU": 2007, "BGR": 2007, "POL": 2009}
        if iso in early_vol and y >= early_vol[iso]:
            return "volunteer"
        if iso == "SWE":
            if y >= 2018:
                return "limited"
            if y >= 2010:
                return "volunteer"
            return "universal"
        if iso in ("DNK", "NOR", "FIN", "CHE", "GRC", "TUR"):
            return "limited" if y >= 1991 else "universal"
        return "universal" if y <= 1991 else "limited"
    if iso in ("IRN", "IRQ", "SYR", "EGY", "SAU", "LBY", "DZA", "MAR", "TUN", "JOR", "LBN", "YEM",
               "ARE", "QAT", "KWT", "BHR", "OMN", "AFG", "PAK", "BGD", "LKA", "NPL", "MMR",
               "THA", "IDN", "PHL", "VNM", "LAO", "KHM", "MYS", "SGP"):
        if iso in ("IRN", "IRQ", "SYR", "EGY", "KOR") and y <= 1991:
            return "universal"
        return "limited"
    if iso in ("BRA", "ARG", "CHL", "COL", "PER", "MEX", "VEN", "ECU", "BOL", "PRY", "URY"):
        return "limited"
    if ideology in ("Анархизм", "Пацифизм"):
        return "volunteer"
    if ideology in ("Нацизм", "Фашизм", "Коммунизм", "Сталинизм", "Милитаризм",
                    "Марксизм", "Ленинизм", "Маоизм", "Троцкизм", "Корпоративизм",
                    "Империализм", "Персональная диктатура"):
        return "universal"
    if y <= 1945:
        return "limited"
    if ideology in _DEM:
        return "limited" if y <= 1995 else "volunteer"
    return "limited"


def _policies_for(iso: str, y: int, ideology: str) -> dict:
    war = _is_war(iso, y)
    p = {"conscription": "volunteer", "economy": "civil", "order": "free", "press": "free"}
    if ideology in _DEM:
        p.update(conscription="limited" if war else "volunteer",
                 economy="mixed" if war else "civil",
                 order="restricted" if war else "free",
                 press="censored" if war else "free")
    elif ideology in _FASC:
        p.update(conscription="universal", economy="war" if (war or y >= 1939) else "mixed",
                 order="martial" if war else "restricted", press="state")
    elif ideology in _LEFT:
        p.update(conscription="universal" if y >= 1925 else "limited",
                 economy="war" if war else "mixed",
                 order="martial" if war else "restricted", press="state")
    elif ideology in ("Монархизм", "Абсолютная монархия"):
        p.update(conscription="limited" if y >= 1914 else "volunteer", economy="civil",
                 order="restricted", press="censored")
    elif ideology == "Конституционная монархия":
        p.update(conscription="limited" if war else "volunteer",
                 economy="mixed" if war else "civil",
                 order="restricted" if war else "free",
                 press="censored" if war else "free")
    elif ideology == "Военная диктатура":
        p.update(conscription="universal", economy="mixed", order="martial", press="censored")
    elif ideology == "Милитаризм":
        p.update(conscription="universal", economy="war" if war else "mixed",
                 order="restricted", press="state")
    elif ideology == "Теократия":
        p.update(conscription="limited", economy="civil", order="restricted", press="censored")
    elif ideology == "Социализм":
        p.update(conscription="limited", economy="mixed", order="restricted", press="censored")
    elif ideology in _CUSTOM_POLICIES:
        p.update(_CUSTOM_POLICIES[ideology])
    else:
        p.update(conscription="universal" if war else "limited",
                 economy="war" if war else "mixed",
                 order="restricted", press="censored")
    p["conscription"] = _conscription_for(iso, y, ideology)
    if war:
        if p["conscription"] == "volunteer":
            p["conscription"] = "limited"
        if p["economy"] == "civil":
            p["economy"] = "mixed"
    return p


def _laws_for(iso: str, y: int, ideology: str) -> list:
    iso = str(iso or "").upper()
    if iso == "DEU" and 1933 <= y <= 1945:
        laws = ["Нацистская диктатура", "Однопартийная система", "Государственная пропаганда"]
        if y >= 1935:
            laws += ["Всеобщая воинская повинность", "Нюрнбергские расовые законы"]
        if 1936 <= y <= 1942:
            laws.append("Четырёхлетний план")
        return laws[-6:]
    if iso == "ITA" and 1922 <= y <= 1943:
        return ["Фашистская диктатура", "Однопартийная система", "Корпоративная система", "Государственная пропаганда"]
    if (iso in ("H_USSR", "H_RSFSR", "RUS")) and 1918 <= y <= 1991:
        laws = ["Однопартийная система", "Плановая экономика", "Государственная пропаганда"]
        if 1928 <= y <= 1953:
            laws += ["Индустриализация", "Коллективизация"]
        return laws[-5:]
    if iso == "CHN" and y >= 1949:
        laws = ["Однопартийная система", "Плановая экономика", "Государственная пропаганда"]
        if y >= 1978:
            laws.append("Реформы и открытость")
        return laws[-4:]
    if iso == "JPN" and 1931 <= y <= 1945:
        return ["Императорское правление", "Милитаризация экономики", "Цензура"]
    if iso == "DEU" and 1919 <= y <= 1932:
        return ["Веймарская конституция", "Парламентская республика", "Свобода прессы"]
    if iso == "DEU" and y >= 1949:
        return ["Основной закон", "Парламентская демократия", "Свобода прессы"]
    if ideology == "Нацизм":
        return ["Нацистская диктатура", "Однопартийная система", "Государственная пропаганда"]
    if ideology in _LAWS_BY_IDEO:
        return list(_LAWS_BY_IDEO[ideology])
    if ideology == "Фашизм":
        return ["Фашистская диктатура", "Однопартийная система", "Корпоративная система"]
    if ideology in _LEFT:
        return ["Однопартийная система", "Плановая экономика", "Государственная пропаганда"]
    if ideology == "Либеральная демократия":
        if iso == "USA":
            return ["Конституционная республика", "Свобода прессы", "Гражданские права"]
        if iso in ("GBR", "CAN", "AUS", "NZL", "NLD", "BEL", "DNK", "NOR", "SWE"):
            return ["Конституционная монархия", "Парламентская система", "Свобода прессы"]
        return ["Республиканская конституция", "Свобода прессы", "Гражданские права"]
    if ideology == "Социал-демократия":
        return ["Социальные гарантии", "Свобода прессы", "Парламентская система"]
    if ideology == "Консерватизм":
        return ["Традиционные институты", "Свобода прессы", "Парламентская система"]
    if ideology == "Конституционная монархия":
        return ["Конституционная монархия", "Парламентская система", "Свобода прессы"]
    if ideology == "Абсолютная монархия":
        return ["Абсолютная монархия", "Сословные привилегии", "Цензура"]
    if ideology == "Монархизм":
        return ["Монархия", "Сословные привилегии", "Цензура"]
    if ideology == "Военная диктатура":
        return ["Военная диктатура", "Военное положение", "Цензура"]
    if ideology == "Милитаризм":
        return ["Милитаризм", "Военизация общества", "Цензура"]
    if ideology == "Теократия":
        return ["Религиозное право", "Религиозные суды", "Цензура"]
    if ideology == "Социализм":
        return ["Социальная справедливость", "Государственный сектор", "Цензура"]
    return ["Ограничение свобод", "Цензура", "Сильная исполнительная власть"]


def defaults(iso: str, year=None) -> dict:
    iso = str(iso or "").upper()
    y = _cur_year(year) or 2026
    ideology = _ideology(iso, y)
    return {"ideology": ideology, "policies": _policies_for(iso, y, ideology),
            "laws": _laws_for(iso, y, ideology)}

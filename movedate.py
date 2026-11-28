"""
MOVEDATE.PY — РП-дата хода в войне.

Чтобы игроки не играли со временем, каждый ход получает РП-дату:
  • если в тексте хода названы сезон, месяц, число или год («летом», «в июне 1941», «15 марта»), берётся она;
  • сезон или месяц без года — ближайшее такое время НЕ РАНЬШЕ момента публикации (так «летом наступаю» и «зимой обороняюсь»
    встают в порядке «лето, потом зима»);
  • дат нет — берётся РП-время в момент публикации хода.
Вердикт потом применяет ходы строго по этим датам, а не по времени запуска команды.
Сдвинуть ход в уже обработанное прошлое нельзя: такой ход считается совершённым после последних обработанных событий.
"""
import re

_MONTHS = [("январ", 1), ("феврал", 2), ("март", 3), ("апрел", 4), (r"ма[йяе]", 5), ("июн", 6), ("июл", 7), ("август", 8),
           ("сентябр", 9), ("октябр", 10), ("ноябр", 11), ("декабр", 12)]
_MONTH_NAMES = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь"]
_MONTH_RE = re.compile(r"(?:(\d{1,2})\s+)?(?<!\w)(" + "|".join(p for p, _ in _MONTHS) + r")\w*", re.I)
_SEASONS = [(r"зим\w*", "зима", (12, 1, 2), 1), (r"весн\w*", "весна", (3, 4, 5), 4),
            (r"лет(?:ом|о|а|ний|ним|ние|нее|ней|нею|няя|нюю|нем|них)(?!\w)", "лето", (6, 7, 8), 7), (r"осен\w*", "осень", (9, 10, 11), 10)]
_YEAR_RE = re.compile(r"(?<!\d)(1\d{3}|2\d{3})(?!\d)\s*(?:г\.|г(?!\w)|год\w*)|(?<!\d)(1\d{3}|2\d{3})(?!\d)")


def _month_of(token: str) -> int:
    for pat, num in _MONTHS:
        if re.match(pat, token.lower()):
            return num
    return 0


def _find_year(text: str, near: int = None):
    """Год: «1941 году», «июнь 1941». Просто четырёхзначное число (1500 солдат) годом не считаем."""
    m = re.search(r"(?<!\d)(1\d{3}|2\d{3})(?!\d)\s*(?:г\.|г(?!\w)|год\w*)", text)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:" + "|".join(p for p, _ in _MONTHS) + r"|зим\w*|весн\w*|лет(?:ом|о|а)|осен\w*)\w*\s+(?:в\s+)?(1\d{3}|2\d{3})(?!\d)", text, re.I)
    return int(m.group(1)) if m else None


def _next_in(months: tuple, cur: tuple):
    """Ближайший месяц из набора, начиная с текущего. Возвращает (год, месяц, день)."""
    y, m, d = cur
    for k in range(13):
        mm = (m - 1 + k) % 12 + 1
        yy = y + (m - 1 + k) // 12
        if mm in months:
            return yy, mm, (d if k == 0 else 1)
    return cur


def parse(text: str, base: dict):
    """(ключ ГГГГММДД, подпись, откуда). base — РП-дата в момент публикации: {'year','month','day'}."""
    cur = (int(base.get("year") or 0), int(base.get("month") or 1), int(base.get("day") or 1))
    if not cur[0]:
        return 0, "", ""
    low = text.lower()
    year = _find_year(low)
    mon = _MONTH_RE.search(low)
    if mon and _month_of(mon.group(2)):
        mm, dd = _month_of(mon.group(2)), (int(mon.group(1)) if mon.group(1) and 1 <= int(mon.group(1)) <= 31 else 0)
        if year:
            y = year
        else:
            y = cur[0] if mm >= cur[1] else cur[0] + 1
        d = dd or (cur[2] if (y, mm) == (cur[0], cur[1]) else 15)
        return y * 10000 + mm * 100 + min(d, 28 if mm == 2 else 30 if mm in (4, 6, 9, 11) else 31), \
            (f"{dd:02d}.{mm:02d}.{y}" if dd else f"{_MONTH_NAMES[mm - 1]} {y}"), "из текста"
    for pat, name, months, center in _SEASONS:
        if re.search(pat, low):
            if year:
                y, mm, d = year, center, 15
            else:
                y, mm, d = _next_in(months, cur)
            return y * 10000 + mm * 100 + d, f"{name} {y}", "из текста"
    if year:
        if year == cur[0]:
            return year * 10000 + cur[1] * 100 + cur[2], f"{cur[2]:02d}.{cur[1]:02d}.{year}", "из текста"
        return year * 10000 + 101, f"{year} год", "из текста"
    return cur[0] * 10000 + cur[1] * 100 + cur[2], f"{cur[2]:02d}.{cur[1]:02d}.{cur[0]}", "по часам РП"


def label_of(key: int) -> str:
    if not key:
        return "без даты"
    return f"{key % 100:02d}.{key // 100 % 100:02d}.{key // 10000}"


def season_of(month: int) -> str:
    return {12: "зима", 1: "зима", 2: "зима", 3: "весна", 4: "весна", 5: "весна", 6: "лето", 7: "лето", 8: "лето"}.get(month, "осень")

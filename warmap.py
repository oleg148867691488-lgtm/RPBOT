"""
WARMAP.PY — реалистичная карта театра войны.

Использует локальный Natural Earth GeoJSON (world_countries.geojson), поэтому карта
рисуется без интернета: настоящие контуры стран, моря, рельефная подложка,
столицы, линия фронта, стрелки наступления и понятная легенда. Pillow обязателен.
"""
import io
import json
import logging
import math
import os
import random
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
GOLD = (255, 205, 103)
WHITE = (242, 247, 251)
MUTED = (167, 191, 207)
DARK = (7, 14, 25)
CAP = (255, 224, 129)

_HERE = os.path.dirname(os.path.abspath(__file__))
_GEO_FILE = os.path.join(_HERE, "world_countries.geojson")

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


def _name(iso):
    return ISO_RU.get(iso, iso)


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
    b = rec["bbox"]
    return not (b[2] < bounds[0] or b[0] > bounds[2] or b[3] < bounds[1] or b[1] > bounds[3])


@lru_cache(maxsize=1)
def _geo():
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
        rec = {"iso": iso, "name": name, "rings": clean, "main": main, "bbox": bb, "label": label}
        old = out.get(iso)
        if not old or _ring_area(main) > _ring_area(old["main"]):
            out[iso] = rec
    log.info("Natural Earth: загружено стран %d", len(out))
    return out


def _country(iso):
    return _geo().get(str(iso or "").upper())


def _capital(iso):
    """(lon, lat, name, точная ли точка)."""
    cap = ""
    try:
        prof = world._load("profiles", {}).get(iso) or {}
        f = prof.get("f") if prof.get("kind") == "country" else {}
        cap = str((f or {}).get("capital") or "").strip()
    except Exception:
        pass
    if not cap:
        try:
            import wikiphoto
            cap = wikiphoto.CAPITALS.get(iso) or ""
        except Exception:
            pass
    xy = CAPITAL_COORDS.get(iso)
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
    src = rec["main"] if len(rec["main"]) >= 12 else max(rec["rings"], key=len)
    step = max(1, len(src) // max(1, limit))
    return src[::step]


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
    adjacent = geo.relation(a, b) in ("border", "region") if a and b else True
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
    adjacent = geo.relation(a, b) in ("border", "region") if a and b else True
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


def _km_per_px(proj, bounds):
    lon0, lat0, lon1, lat1 = bounds
    mid = (lat0 + lat1) / 2
    km = 111.32 * max(0.1, math.cos(math.radians(_clamp(mid, -80, 80)))) * max(1e-6, lon1 - lon0)
    return km / max(1.0, proj.rect[2] - proj.rect[0])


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
    from PIL import Image, ImageDraw, ImageFilter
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
    # тёмная береговая линия и границы
    border = Image.new("RGBA", (Wm, Hm), (0, 0, 0, 0))
    bd = ImageDraw.Draw(border)
    for rec in visible:
        for ring in rec["rings"]:
            pts = proj.ring(ring)
            if len(pts) >= 2:
                bd.line(pts + [pts[0]], fill=(7, 18, 25, 210), width=3, joint="curve")
                bd.line(pts + [pts[0]], fill=(105, 132, 128, 155), width=1, joint="curve")
    # фактура рельефа, мягко приглушённая
    noise = Image.effect_noise((max(2, Wm // 5), max(2, Hm // 5)), 26).convert("RGB").resize((Wm, Hm))
    mask = land.getchannel("A")
    grain = Image.merge("RGBA", (*noise.split(), mask.point(lambda v: int(v * .16))))
    land = Image.alpha_composite(land, grain)

    # прибрежный шельф: море вокруг суши светлеет — карта перестаёт быть плоской
    from PIL import ImageChops
    shelf_mask = mask.filter(ImageFilter.MaxFilter(17))
    shelf_ring = ImageChops.subtract(shelf_mask, mask)
    shelf = Image.new("RGBA", (Wm, Hm), (22, 78, 108, 0))
    shelf.putalpha(shelf_ring.point(lambda v: int(v * .26)))
    base = Image.alpha_composite(base.convert("RGBA"), shelf)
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
                for width, alpha in ((13, 22), (7, 50), (3, 200)):
                    gd.line(pts + [pts[0]], fill=(*color, alpha), width=width, joint="curve")
    glow = glow.filter(ImageFilter.GaussianBlur(2))
    land = Image.alpha_composite(land, glow)
    from PIL import ImageChops
    clip = Image.new("L", (Wm, Hm), 0)
    ImageDraw.Draw(clip).rectangle(proj.rect, fill=255)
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
    # тонкий тёмный контур у зоны
    edge = ImageChops.subtract(zone, zone.filter(ImageFilter.MinFilter(5)))
    outline = Image.new("RGBA", size, (10, 18, 24, 0))
    outline.putalpha(edge.point(lambda v: int(v * .9)))
    return Image.alpha_composite(img, outline)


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
    for width, alpha, color in ((22, 25, (255, 155, 65)), (13, 55, (255, 178, 70)),
                                (7, 100, (255, 204, 100)), (3, 235, (255, 237, 184))):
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
    for r, alpha in ((20, 40), (13, 110)):
        draw.ellipse([x - r, y - r, x + r, y + r], outline=(*color, alpha), width=2)
    if exact:
        draw.polygon([(x, y - 11), (x + 4, y - 3), (x + 12, y), (x + 4, y + 3), (x, y + 11),
                      (x - 4, y + 3), (x - 12, y), (x - 4, y - 3)], fill=CAP, outline=(90, 68, 20))
    else:
        draw.ellipse([x - 7, y - 7, x + 7, y + 7], fill=CAP, outline=(90, 68, 20), width=2)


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
    step = 30 if span > 90 else 20 if span > 40 else 10 if span > 18 else 5
    lon = math.ceil(lon0 / step) * step
    while lon < lon1:
        x, _ = proj.xy(lon, lat0)
        draw.line([(x, y0), (x, y1)], fill=(*GRID, 65), width=1)
        _text(draw, (x + 4, y1 - 5), f"{int(lon)}°", _font(13), (104, 140, 158), anchor="ls")
        lon += step
    lat = math.ceil(lat0 / step) * step
    while lat < lat1:
        _, y = proj.xy(lon0, lat)
        draw.line([(x0, y), (x1, y)], fill=(*GRID, 65), width=1)
        _text(draw, (x0 + 5, y - 3), f"{int(lat)}°", _font(13), (104, 140, 158), anchor="ls")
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
    """Для соседних стран показываем театр у их границы, а не всю Евразию."""
    if ra and rb:
        rel = geo.relation(a, b) if a and b else "unknown"
        if rel in ("border", "region"):
            pts = []
            for iso in (a, b):
                lon, lat, _cap, _exact = _capital(iso)
                pts.append((lon, lat))
            p1, p2, _d = _nearest(_boundary_points(ra), _boundary_points(rb))
            if p1 and p2:
                pts += [p1, p2]
            lons = [p[0] for p in pts]
            lats = [p[1] for p in pts]
            lon0, lon1 = min(lons), max(lons)
            lat0, lat1 = min(lats), max(lats)
            if lon1 - lon0 < 16:
                c = (lon0 + lon1) / 2
                lon0, lon1 = c - 8, c + 8
            if lat1 - lat0 < 12:
                c = (lat0 + lat1) / 2
                lat0, lat1 = c - 6, c + 6
            mx = max(4.0, (lon1 - lon0) * .20)
            my = max(3.0, (lat1 - lat0) * .20)
            return lon0 - mx, lat0 - my, lon1 + mx, lat1 + my
    return _bounds_for([ra or _fake_rec(a), rb or _fake_rec(b)])


def build(w: dict):
    """Вернуть (PNG bytes, caption) или (None, причина)."""
    try:
        from PIL import Image, ImageDraw, ImageFilter
    except Exception as exc:
        log.warning("Pillow недоступен: %s", exc)
        return None, "Для карты нужен Pillow. Добавь <code>Pillow</code> в requirements.txt и перезапусти бота."

    a, b = w.get("a"), w.get("b")
    na, nb = _name(a), _name(b)
    ra, rb = _country(a), _country(b)
    if not ra and not rb:
        return _fallback(w)
    fa, fb = ra or _fake_rec(a), rb or _fake_rec(b)
    aspect = (MAP[2] - MAP[0]) / max(1, (MAP[3] - MAP[1]))
    bounds = _fit_bounds(_theater_bounds(ra, rb, a, b), aspect)
    proj = _Proj(bounds, MAP)

    img = _gradient(W, H, OCEAN_TOP, OCEAN_BOTTOM).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    _draw_grid(d, proj, bounds)
    d.rectangle(MAP, outline=(91, 132, 148, 200), width=2)

    al = world.war_allies()
    pair = al.get(f"{a}|{b}") or al.get(f"{b}|{a}") or {}
    allies_a, allies_b = set(pair.get("a") or []), set(pair.get("b") or [])
    owned_a, owned_b = set(world.territories(a)), set(world.territories(b))
    img, visible = _draw_land(img, proj, bounds, a, b, allies_a, allies_b, owned_a, owned_b)
    d = ImageDraw.Draw(img, "RGBA")

    # названия морей — чтобы карта читалась как географическая
    for sea, lon, lat in (("ЧЁРНОЕ МОРЕ", 34, 43), ("БАЛТИЙСКОЕ МОРЕ", 19, 57),
                          ("СРЕДИЗЕМНОЕ МОРЕ", 18, 35), ("КАСПИЙСКОЕ МОРЕ", 51, 42),
                          ("СЕВЕРНОЕ МОРЕ", 3, 56), ("ЭГЕЙСКОЕ МОРЕ", 25, 38)):
        x, y = proj.xy(lon, lat)
        if MAP[0] + 30 < x < MAP[2] - 30 and MAP[1] + 30 < y < MAP[3] - 30:
            _text(d, (x + 1, y + 1), sea, _font(14), (3, 10, 18), anchor="mm")
            _text(d, (x, y), sea, _font(14), (116, 163, 178), anchor="mm")

    ctl = _control(w)
    pts, adjacent, center = _front_points(proj, ra, rb, a, b)
    shift_px, shx, shy, km_a, km_b = _front_shift(proj, ra, rb, a, b, ctl)
    shifted = _shift_points(pts, shx, shy, shift_px) if pts else []
    if pts:
        # призрачная прежняя линия и текущая линия после сдвига фронта
        if abs(shift_px) >= 2:
            _dashed(d, pts, (176, 188, 192, 110), width=2, dash=8, gap=8)
        if adjacent and abs(shift_px) >= 2:
            depth = max(22, min(110, abs(shift_px) * 2 + 16))
            sign = 1 if shift_px > 0 else -1
            zone_pts = _shift_points(pts, shx, shy, depth if shift_px > 0 else -depth)
            occupied_side = "A" if shift_px > 0 else "B"
            names = [str(x) for x in (ctl.get(occupied_side) or []) if str(x).strip()]
            pockets = []
            for j, _nm in enumerate(names[:4]):
                idx = int((j + .5) / max(1, len(names)) * (len(pts) - 1))
                px_, py_ = pts[max(0, min(len(pts) - 1, idx))]
                pockets.append((px_ + shx * depth * .65 * sign, py_ + shy * depth * .65 * sign))
            if shift_px > 0 and _country(b):
                img = _draw_occupation(img, proj, _country(b), pts, zone_pts, A_FILL, pockets)
            elif shift_px < 0 and _country(a):
                img = _draw_occupation(img, proj, _country(a), pts, zone_pts, B_FILL, pockets)
            d = ImageDraw.Draw(img, "RGBA")
            for j, nm in enumerate(names[:4]):
                try:
                    px_, py_ = pockets[j]
                    _label(d, (int(px_), int(py_ - 18)), f"⚑ {nm}", _font(12, True),
                           A_EDGE if shift_px > 0 else B_EDGE, [])
                except (IndexError, TypeError):
                    pass
            if abs(shift_px) >= 2:
                _dashed(d, pts, (176, 188, 192, 135), width=2, dash=8, gap=8)
        _draw_front(d, shifted or pts, adjacent)
        _battle_marks(d, shifted or pts)
        if center:
            cx, cy = center[0] + int(shx * shift_px), center[1] + int(shy * shift_px)
            d.ellipse([cx - 14, cy - 14, cx + 14, cy + 14], outline=GOLD, width=3)
            d.line([(cx - 9, cy), (cx + 9, cy)], fill=GOLD, width=2)
            d.line([(cx, cy - 9), (cx, cy + 9)], fill=GOLD, width=2)
            _pill(d, (cx + 19, cy - 10), "БОИ" if adjacent else "ОСЬ ТВД", _font(13, True), GOLD)
            center = (cx, cy)

    # стрелки наступления из накопленного продвижения
    adv = ctl.get("adv") if isinstance(ctl.get("adv"), dict) else {}
    for side, rec, color, nm in (("A", ra, A_EDGE, na), ("B", rb, B_EDGE, nb)):
        try:
            km = float((adv or {}).get(side) or 0)
        except (TypeError, ValueError):
            km = 0
        if km >= 1 and rec and center:
            lon, lat, _cap, _exact = _capital(rec["iso"])
            start = proj.xy(lon, lat)
            end = (center[0] + (-16 if side == "B" else 16), center[1])
            _arrow(d, start, end, color, width=5, head=17)
            _pill(d, (int((start[0] + end[0]) / 2) - 22, int((start[1] + end[1]) / 2) - 28),
                  f"+{int(km)} км", _font(13, True), color)

    # маркеры столиц
    used = []
    for iso, color in ((a, A_EDGE), (b, B_EDGE)):
        if not iso:
            continue
        lon, lat, cap_name, exact = _capital(iso)
        x, y = proj.xy(lon, lat)
        if MAP[0] + 8 < x < MAP[2] - 8 and MAP[1] + 8 < y < MAP[3] - 8:
            _capital_marker(d, x, y, color, exact)
            _label(d, (x, y - 31), f"★ {cap_name}", _font(18, True), WHITE, used)
            rec = _country(iso)
            if rec:
                lx, ly = proj.xy(*rec["label"])
                if abs(lx - x) + abs(ly - y) > 45:
                    _label(d, (lx, ly), _name(iso), _font(19, True), color, used)
        if iso == a:
            d.rectangle([MAP[0] + 22, MAP[1] + 20, MAP[0] + 55, MAP[1] + 53], fill=(*A_FILL, 245), outline=A_EDGE, width=2)
            _text(d, (MAP[0] + 38, MAP[1] + 36), "A", _font(23, True), WHITE, anchor="mm")
        if iso == b:
            d.rectangle([MAP[0] + 62, MAP[1] + 20, MAP[0] + 95, MAP[1] + 53], fill=(*B_FILL, 245), outline=B_EDGE, width=2)
            _text(d, (MAP[0] + 78, MAP[1] + 36), "B", _font(23, True), WHITE, anchor="mm")

    # подписи соседних стран; аннексированные территории помечаем флагом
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
        else:
            _label(d, (lx, ly), _short(rec["name"], 22), _font(14), (151, 175, 183), used)

    # компас и масштаб
    _compass(d, MAP[2] - 70, MAP[1] + 270)
    _scale(d, proj, bounds)

    # легенда
    lx0, ly0, lx1, ly1 = MAP[2] - 390, MAP[1] + 18, MAP[2] - 18, MAP[1] + 228
    d.rounded_rectangle([lx0, ly0, lx1, ly1], radius=9, fill=(6, 14, 24, 225), outline=(74, 105, 120, 220), width=1)
    _text(d, (lx0 + 16, ly0 + 11), "ЛЕГЕНДА", _font(16, True), GOLD)
    items = [(A_EDGE, f"A · {_short(na, 16)}", "сторона A"), (B_EDGE, f"B · {_short(nb, 16)}", "сторона B"),
             (GOLD, "линия фронта", "бои / соприкосновение"), (CAP, "столица", "звезда"),
             (A_FILL, "занято", "цвет + чёрная штриховка")]
    yy = ly0 + 40
    for color, title, sub in items:
        if title == "столица":
            _capital_marker(d, lx0 + 25, yy + 6, color, True)
        elif title == "линия фронта":
            d.line([(lx0 + 14, yy + 6), (lx0 + 37, yy + 6)], fill=GOLD, width=4)
            d.line([(lx0 + 14, yy + 1), (lx0 + 37, yy + 11)], fill=(255, 145, 100), width=1)
        elif title == "занято":
            d.rectangle([lx0 + 14, yy - 2, lx0 + 37, yy + 14], fill=(*A_FILL, 255))
            for off in range(lx0 + 12, lx0 + 40, 5):
                d.line([(off, yy + 15), (off + 10, yy - 3)], fill=(5, 13, 20, 220), width=2)
        else:
            d.rectangle([lx0 + 14, yy - 2, lx0 + 37, yy + 14], fill=color)
        _text(d, (lx0 + 50, yy - 2), title, _font(14, True), WHITE)
        _text(d, (lx0 + 50, yy + 15), sub, _font(12), MUTED)
        yy += 37

    # шапка
    d.rectangle([0, 0, W, 142], fill=(4, 11, 21, 248))
    d.rectangle([0, 140, W, 144], fill=(*GOLD, 190))
    d.rectangle([0, 0, 10, 142], fill=(*A_EDGE, 230))
    d.rectangle([W - 10, 0, W, 142], fill=(*B_EDGE, 230))
    _text(d, (52, 21), "ВОЕННАЯ КАРТА", _font(42, True), WHITE, shadow=True)
    _text(d, (52, 76), _fit_text(d, f"{na}  ↔  {nb}", _font(29, True), 760), _font(29, True), GOLD, shadow=True)
    _text(d, (54, 119), f"ТЕАТР ВОЕННЫХ ДЕЙСТВИЙ · ХОД {w.get('turn') or 0} · {len(visible)} стран в кадре",
          _font(16), MUTED)
    try:
        fnum = json.loads(w.get("fnum") or "{}")
    except ValueError:
        fnum = {}
    chip_x = W - 510
    for label, value, color in (("A · силы", _fmt_int(fnum.get("A")), A_EDGE),
                                 ("B · силы", _fmt_int(fnum.get("B")), B_EDGE)):
        d.rounded_rectangle([chip_x, 24, chip_x + 220, 65], radius=8, fill=(10, 21, 33, 240), outline=(*color, 200), width=2)
        _text(d, (chip_x + 12, 31), label, _font(13, True), color)
        _text(d, (chip_x + 12, 48), value, _font(17, True), WHITE)
        chip_x += 236
    _text(d, (W - 510, 104), "NATURAL EARTH · ТЕАТР ВОЕННЫХ ДЕЙСТВИЙ", _font(13, True), MUTED)

    # нижние панели
    fy = MAP[3] + 20
    front_txt = str(w.get("front") or "Фронт ещё не определён.")
    forces_txt = str(w.get("forces") or "Силы не заданы.")
    shift_txt = f"Сдвиг: A +{km_a:.0f} км · B +{km_b:.0f} км"
    control = ctl if isinstance(ctl, dict) else {}
    ca = ", ".join(str(x) for x in (control.get("A") or [])[:6]) or "—"
    cb = ", ".join(str(x) for x in (control.get("B") or [])[:6]) or "—"
    _panel(d, (MAP[0], fy, MAP[0] + 620, H - 22), "ЛИНИЯ ФРОНТА",
           [(_short(x, 72), _font(15), MUTED) for x in _wrap(front_txt, 70)[:2]]
           + [(shift_txt, _font(14, True), GOLD)], GOLD)
    _panel(d, (MAP[0] + 636, fy, MAP[0] + 1060, H - 22), "СИЛЫ НА ФРОНТЕ",
           [(f"A · {_name(a)}: {_fmt_int(fnum.get('A'))}", _font(15, True), A_EDGE),
            (f"B · {_name(b)}: {_fmt_int(fnum.get('B'))}", _font(15, True), B_EDGE),
            (_short(forces_txt.replace(chr(10), ' · '), 72), _font(13), MUTED)], GOLD)
    _panel(d, (MAP[0] + 1076, fy, MAP[2], H - 22), "КОНТРОЛЬ",
           [(f"A: {_short(ca, 55)}", _font(13), A_EDGE), (f"B: {_short(cb, 55)}", _font(13), B_EDGE)],
           GOLD)
    _text(d, (MAP[2], H - 4), "Natural Earth · реальные контуры · линия фронта условная",
          _font(12), (103, 132, 145), anchor="rs")

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    caption = (f"🗺 <b>Карта войны · {esc(na)} ↔ {esc(nb)}</b>\n"
               f"🔁 Ход: <b>{w.get('turn') or 0}</b> · 🎯 Театр военных действий\n"
               f"🧭 <b>Фронт:</b> {esc(_short(front_txt, 220))}\n"
               f"📈 <b>{esc(shift_txt)}</b>\n")
    ann_a, ann_b = world.annexed_by(a), world.annexed_by(b)
    if ann_a:
        caption += f"🏴 <b>В составе A:</b> {esc(', '.join(_name(x) for x in ann_a[:8]))}\n"
    if ann_b:
        caption += f"🏴 <b>В составе B:</b> {esc(', '.join(_name(x) for x in ann_b[:8]))}\n"
    if ca != "—" or cb != "—":
        caption += f"🏴 <b>Контроль:</b> A — {esc(_short(ca, 120))}; B — {esc(_short(cb, 120))}\n"
    if forces_txt:
        caption += f"👥 <b>Силы:</b> {esc(_short(forces_txt.replace(chr(10), ' · '), 180))}\n"
    caption += "<i>Контуры стран — Natural Earth. Линия фронта и стрелки — игровая схема.</i>"
    return out.getvalue(), caption


def _panel(draw, box, title, lines, accent=GOLD):
    x0, y0, x1, y1 = box
    draw.rounded_rectangle([x0, y0, x1, y1], radius=10, fill=(8, 17, 29, 238),
                           outline=(42, 69, 86, 230), width=1)
    draw.rectangle([x0, y0, x0 + 4, y1], fill=accent)
    _text(draw, (x0 + 18, y0 + 12), title, _font(18, True), accent)
    yy = y0 + 42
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
    draw.line([(x, y), (x + length, y)], fill=WHITE, width=3)
    draw.line([(x, y - 5), (x, y + 5)], fill=WHITE, width=3)
    draw.line([(x + length, y - 5), (x + length, y + 5)], fill=WHITE, width=3)
    _text(draw, (x + length / 2, y - 9), f"{nice} км", _font(14, True), WHITE, anchor="mm", shadow=True)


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
    draw.ellipse([x - 32, y - 32, x + 32, y + 32], fill=(7, 16, 28, 220), outline=(184, 207, 220, 180), width=2)
    draw.polygon([(x, y - 25), (x - 8, y + 4), (x, y), (x + 8, y + 4)], fill=(255, 211, 116))
    draw.polygon([(x, y + 25), (x - 8, y - 4), (x, y), (x + 8, y - 4)], fill=(111, 137, 151))
    _text(draw, (x, y - 48), "С", _font(18, True), WHITE, anchor="mm")







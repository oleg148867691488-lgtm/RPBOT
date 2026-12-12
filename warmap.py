"""
WARMAP.PY — схематическая карта войны.

Это не точная географическая карта, а понятная схема: регионы воюющих стран,
линия фронта, занятые территории и подписи. Рисуется через Pillow и отправляется
фотографией в Telegram. Если Pillow нет — возвращает None и текст ошибки.
"""
import io
import json
import logging

import geo
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)

W, H = 1000, 620
BG = (10, 17, 28)
GRID = (24, 38, 56)
LAND = (26, 42, 58)
LAND_EDGE = (48, 70, 92)
RED = (235, 87, 87)
BLUE = (70, 150, 235)
WHITE = (235, 242, 250)
MUTED = (150, 170, 190)
GOLD = (235, 190, 90)

# очень грубая схема континентов в координатах 0..1
WORLD = [
    [(0.05, 0.18), (0.19, 0.13), (0.29, 0.18), (0.30, 0.31), (0.24, 0.39), (0.16, 0.34), (0.08, 0.39)],
    [(0.26, 0.47), (0.36, 0.43), (0.39, 0.57), (0.33, 0.80), (0.26, 0.62)],
    [(0.43, 0.23), (0.53, 0.18), (0.58, 0.22), (0.57, 0.31), (0.49, 0.34), (0.43, 0.29)],
    [(0.45, 0.37), (0.58, 0.35), (0.62, 0.48), (0.56, 0.73), (0.47, 0.56)],
    [(0.57, 0.19), (0.76, 0.14), (0.90, 0.22), (0.92, 0.37), (0.83, 0.48), (0.64, 0.46), (0.57, 0.31)],
    [(0.77, 0.68), (0.90, 0.65), (0.93, 0.77), (0.81, 0.80)],
]
REGION_POS = {
    "NAM": (0.17, 0.27), "CAR": (0.23, 0.40), "SAM": (0.31, 0.62),
    "WEU": (0.48, 0.27), "NEU": (0.53, 0.16), "CEU": (0.53, 0.28), "BAL": (0.55, 0.34),
    "EEU": (0.61, 0.25), "CAU": (0.64, 0.34), "CAS": (0.69, 0.29), "ME": (0.62, 0.42),
    "NAF": (0.53, 0.44), "SSA": (0.55, 0.60), "SAS": (0.71, 0.47), "SEA": (0.78, 0.54),
    "EAS": (0.81, 0.34), "OCE": (0.85, 0.71),
}


def _font(draw, size):
    from PIL import ImageFont
    try:
        return ImageFont.truetype("DejaVuSans.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _text(draw, xy, text, font, fill, anchor=None):
    try:
        draw.text(xy, text, font=font, fill=fill, anchor=anchor)
    except Exception:
        draw.text(xy, text, font=font, fill=fill)


def _name(iso):
    return ISO_RU.get(iso, iso)


def _short(s, n):
    return s if len(s) <= n else s[:n - 1] + "…"


def build(w: dict):
    """Вернуть (PNG bytes, caption) или (None, причина)."""
    try:
        from PIL import Image, ImageDraw
    except Exception as exc:
        log.warning("Pillow недоступен: %s", exc)
        return None, "Для карты нужен Pillow. Добавь <code>Pillow</code> в requirements.txt и перезапусти бота."
    a, b = w.get("a"), w.get("b")
    na, nb = _name(a), _name(b)
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    f_big, f_mid, f_small, f_tiny = _font(d, 34), _font(d, 22), _font(d, 17), _font(d, 14)

    for x in range(0, W, 50):
        d.line([(x, 0), (x, H)], fill=GRID, width=1)
    for y in range(0, H, 50):
        d.line([(0, y), (W, y)], fill=GRID, width=1)
    for poly in WORLD:
        pts = [(x * W, y * H) for x, y in poly]
        d.polygon(pts, fill=LAND, outline=LAND_EDGE)

    ra, rb = geo.REGION.get(a, ""), geo.REGION.get(b, "")
    pa, pb = REGION_POS.get(ra, (0.47, 0.45)), REGION_POS.get(rb, (0.55, 0.45))
    if pa == pb:
        pa = (pa[0] - 0.035, pa[1])
        pb = (pb[0] + 0.035, pb[1])

    def px(p):
        return int(p[0] * W), int(p[1] * H)

    ax, ay = px(pa)
    bx, by = px(pb)
    for cx, cy, col, nm in ((ax, ay, RED, na), (bx, by, BLUE, nb)):
        for r, width in ((70, 3), (52, 6), (30, 12)):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=width)
        d.ellipse([cx - 9, cy - 9, cx + 9, cy + 9], fill=col)
        _text(d, (cx, cy + 80), _short(nm, 22), f_small, WHITE, anchor="mm")

    # линия фронта — ломаная между центрами стран
    mx, my = (ax + bx) // 2, (ay + by) // 2
    dx, dy = bx - ax, by - ay
    nx, ny = -dy, dx
    length = max(1, (nx * nx + ny * ny) ** 0.5)
    nx, ny = nx / length, ny / length
    pts = [(ax, ay)]
    for k in range(1, 6):
        t = k / 6
        x = ax + dx * t + nx * (28 if k % 2 else -28)
        y = ay + dy * t + ny * (28 if k % 2 else -28)
        pts.append((int(x), int(y)))
    pts.append((bx, by))
    d.line(pts, fill=GOLD, width=5)
    for x, y in pts[1:-1]:
        d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=GOLD)

    # занятые территории
    try:
        ctl = json.loads(w.get("control") or "{}")
    except ValueError:
        ctl = {}
    prov_lines = []
    for side, color, yoff in (("A", RED, -18), ("B", BLUE, 18)):
        items = [str(x) for x in (ctl.get(side) or []) if str(x).strip()][:5]
        if items:
            prov_lines.append(f"{_name(a if side == 'A' else b)}: " + ", ".join(items))
            for i, item in enumerate(items):
                x = mx + (i - 2) * 42
                y = my + yoff
                d.rectangle([x - 3, y - 3, x + 3, y + 3], fill=color)
                _text(d, (x, y + (12 if side == "A" else -12)), item[:12], f_tiny, MUTED, anchor="mm")

    _text(d, (28, 24), "КАРТА ВОЙНЫ", f_big, WHITE)
    _text(d, (30, 68), _short(f"{na}  ↔  {nb}", 46), f_mid, GOLD)
    _text(d, (30, 100), f"Ход {w.get('turn') or 0} · схематическая карта · линия фронта между регионами",
          f_tiny, MUTED)
    _text(d, (28, H - 86), "Сторона A", f_small, RED)
    _text(d, (180, H - 86), "Сторона B", f_small, BLUE)
    _text(d, (335, H - 86), "— линия фронта", f_small, GOLD)
    _text(d, (28, H - 50), _short(str(w.get("front") or "Фронт ещё не определён."), 105), f_tiny, MUTED)
    _text(d, (W - 30, H - 24), "не точная география", f_tiny, MUTED, anchor="rs")

    out = io.BytesIO()
    img.save(out, format="PNG")
    forces = str(w.get("forces") or "")
    caption = (f"🗺 <b>Карта войны · {esc(na)} ↔ {esc(nb)}</b>\n"
               f"🔁 Ход: <b>{w.get('turn') or 0}</b>\n"
               f"🧭 <b>Фронт:</b> {esc(_short(str(w.get('front') or 'не определён'), 250))}\n")
    if prov_lines:
        caption += "🏴 <b>Контроль:</b> " + esc(" · ".join(prov_lines[:2])[:300]) + "\n"
    if forces:
        caption += f"👥 <b>Силы:</b> {esc(_short(forces, 200))}\n"
    caption += "<i>Схема: регионы и линия фронта, а не точная географическая карта.</i>"
    return out.getvalue(), caption


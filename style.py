"""
STYLE.PY — единый визуальный язык бота: заголовки, цитаты-блоки, шкалы и уровни.
Только то, что понимает Telegram в HTML: <b>, <i>, <code>, <blockquote>, <blockquote expandable>.
"""
import themes
from textutils import esc

LINE = themes.THEMES["classic"]["line"]
THIN = "┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈┈"


def title(emoji: str, text: str, sub: str = "") -> str:
    """Заголовок экрана: эмодзи, жирный текст, подпись курсивом и линия темы."""
    th = themes.current()
    if th["key"] == "classic":
        out = f"{emoji} <b>{esc(text)}</b>"
    else:
        deco = th.get("decor") or "✦"
        out = f"{deco} {emoji} <b>{esc(text)}</b> {deco}"
    if sub:
        out += f"\n<i>{esc(sub)}</i>"
    return out + f"\n{th['line']}"


def quote(text: str, expandable: bool = False) -> str:
    """Цитата-блок (текст экранируется здесь)."""
    tag = "blockquote expandable" if expandable else "blockquote"
    return f"<{tag}>{esc(text)}</blockquote>"


def quote_html(html: str, expandable: bool = False) -> str:
    """Цитата-блок из уже готового HTML (экранировать нужно самому)."""
    tag = "blockquote expandable" if expandable else "blockquote"
    return f"<{tag}>{html}</blockquote>"


def meter(value: float, hi: float = 100.0, n: int = 10) -> str:
    k = max(0, min(n, round((value / hi if hi else 0) * n)))
    return "▰" * k + "▱" * (n - k)


def level(v: float):
    """Уровень напряжённости 0–100: (значок, слово)."""
    if v < 25:
        return "🟢", "спокойно"
    if v < 50:
        return "🟡", "тревожно"
    if v < 75:
        return "🟠", "опасно"
    return "🔴", "критично"


def dev_line() -> str:
    import config as C
    label = esc(C.DEVELOPER_LABEL)
    th = themes.current()
    if th["key"] == "classic":
        return f"<i>{label}</i>"
    emoji = th.get("emoji") or "✦"
    return f"<i>{emoji} {label} {emoji}</i>"


def hdr_agency(text: str) -> str:
    return title("🕴", text)

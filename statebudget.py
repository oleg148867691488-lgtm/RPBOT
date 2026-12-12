"""
STATEBUDGET.PY — бюджет страны для разведки и шпионажа.

Деньги на агентство и операции берутся из казны/бюджета страны игрока, а не из
фиксированного «стартового 3 млн». Стартовый доступный бюджет считается от ВВП
(0,1% ВВП, но не меньше 5 млн) и дальше уменьшается при найме, обучении, штабе
и шпионских операциях. Админ может задать бюджет вручную через /treasury.
"""
import logging

import database as db
import world
from worldbank import ISO_RU

log = logging.getLogger(__name__)

DEFAULT = 20_000_000.0
MIN_BUDGET = 5_000_000.0
MAX_BUDGET = 2_000_000_000.0
GDP_SHARE = 0.001                       # 0,1% ВВП — стартовый разведывательный бюджет страны


def usd(value: float) -> str:
    return f"${value:,.0f}".replace(",", " ")


def _label(iso: str) -> str:
    return ISO_RU.get(iso, iso)


async def _gdp(iso: str) -> float:
    """ВВП страны на стартовый год РП — один лёгкий запрос к World Bank."""
    try:
        import economy
        from worldbank import fetch_value
        got = await fetch_value(iso, "NY.GDP.MKTP.CD", economy.anchor_year())
        if got and got[0]:
            return float(got[0])
    except Exception:
        log.warning("Не удалось получить ВВП для бюджета %s", iso)
    return 0.0


def base_from_gdp(gdp: float) -> float:
    return min(MAX_BUDGET, max(MIN_BUDGET, gdp * GDP_SHARE)) if gdp else DEFAULT


async def ensure(iso: str):
    """Существующий бюджет страны или новый, рассчитанный от ВВП. Вызывать в async-коде."""
    tr = world.get_treasury(iso)
    if tr:
        # старый фиксированный бюджет 20 млн мягко переводим на расчёт от ВВП
        if abs(float(tr.get("base") or 0) - DEFAULT) < 1 and not db.get_setting(f"budget_manual_{iso}"):
            gdp = await _gdp(iso)
            if gdp:
                base = base_from_gdp(gdp)
                await db.arun(world.set_treasury, iso, base)
                tr = world.get_treasury(iso)
        return tr
    gdp = await _gdp(iso)
    base = base_from_gdp(gdp)
    await db.arun(world.set_treasury, iso, base)
    return world.get_treasury(iso)


async def available(user_id: int):
    """(ISO, бюджет, ошибка) для страны игрока."""
    iso = world.mycountry(user_id)
    if not iso:
        return None, None, "Сначала выбери страну: <code>/mycountry Россия</code> — бюджет разведки берётся из страны."
    tr = await ensure(iso)
    return iso, tr, None


async def total(user_id: int) -> float:
    _iso, tr, _err = await available(user_id)
    return float((tr or {}).get("cur") or 0.0)


async def line(user_id: int) -> str:
    iso, tr, err = await available(user_id)
    if err:
        return "🏛 Бюджет страны: ❌"
    return f"🏛 Бюджет {_label(iso)}: <b>{usd(float(tr['cur']))}</b> / {usd(float(tr['base']))}"


async def pay(user_id: int, amount: float, iso: str = None):
    """Списать из бюджета страны. (ok, iso, новый бюджет, ошибка)."""
    iso = iso or world.mycountry(user_id)
    if not iso:
        return False, None, None, "Сначала выбери страну: <code>/mycountry Россия</code>."
    amount = float(amount or 0)
    if amount < 1:
        return True, iso, await ensure(iso), None
    tr = await ensure(iso)
    new = await db.arun(world.spend_treasury, iso, amount)
    if new is None:
        return False, iso, tr, (f"В бюджете <b>{_label(iso)}</b> недостаточно средств: "
                                f"нужно <b>{usd(amount)}</b>, доступно <b>{usd(float(tr['cur']))}</b>.")
    return True, iso, new, None


async def pay_iso(iso: str, amount: float):
    """То же, но по коду страны (например, заказчик шпионской операции)."""
    return await pay(0, amount, iso=iso)

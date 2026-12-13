"""
NUCLEAR.PY — проект «Манхэттен», ядерный арсенал, полигоны и запуск.

Всё хранится в настройке nuclear (JSON), без новых таблиц. Игрок запускает
проект из /mycountry → «Экспериментальные проекты», выбирает полигон, ждёт
завершения, затем получает вкладку «Ядерная сила» с арсеналом и разделами:
оборона, наступление, мирный атом, испытания. Запуск требует трёх подтверждений
и код, который приходит в личку; без зарядов запуск невозможен.
"""
import json
import logging
import secrets
import time

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import database as db
import economy
import geo
import statebudget
import world
from rptime import get_rp_datetime
from textutils import esc
from tg import edit_html, safe_reply
from worldbank import ISO_RU

log = logging.getLogger(__name__)

KEY = "nuclear"
PROJECT_COST = 350_000_000.0
PROJECT_HOURS = 8.0
CODE_TTL = 15 * 60
THREAT_TTL = 24 * 3600

# известные ядерные державы: у них вкладка есть сразу, проект заново не начинается
KNOWN = {"USA", "RUS", "GBR", "FRA", "CHN", "IND", "PAK", "PRK", "ISR"}

SITES = {
    "steppe": ("🏜 Степь/пустыня", 1.0, "относительно безопасно"),
    "arctic": ("🧊 Арктика", 1.15, "дорого, но скрытно"),
    "ocean": ("🌊 Тихий океан", 1.25, "сложная логистика"),
    "capital": ("🏙 Прямо в столице", 0.55, "дёшево, но убытки и санкции (например, Москва)"),
}

ITEMS = {
    "b20": ("💣 Бомба 20 Мт", 80_000_000, "bomb", "20", "20 Мт"),
    "b100": ("💣 Бомба 100 Мт", 210_000_000, "bomb", "100", "100 Мт"),
    "mtac": ("🚀 Тактическая ракета", 120_000_000, "missile", "tactical", "тактическая"),
    "micbm": ("🚀 МБР", 420_000_000, "missile", "icbm", "межконтинентальная"),
    "abm": ("🛡 Противоракетный щит", 260_000_000, "defense", "abm", "ПРО"),
    "atom": ("🏭 Мирный атом", 300_000_000, "atom", "reactor", "реактор"),
}
ITEM_HOURS = {"b20": 2.0, "b100": 4.0, "mtac": 3.0, "micbm": 6.0, "abm": 5.0, "atom": 8.0}


def _add_item(st: dict, item: str):
    spec = ITEMS.get(item)
    if not spec:
        return
    _label, _cost, kind, key, _sub = spec
    if kind in ("bomb", "missile"):
        st.setdefault("arsenal", {}).setdefault(kind + "s", {})[key] = \
            int(st["arsenal"].get(kind + "s", {}).get(key) or 0) + 1
    elif kind == "defense":
        st.setdefault("arsenal", {})["defense"] = int(st.get("arsenal", {}).get("defense") or 0) + 1
    else:
        st.setdefault("arsenal", {})["atom"] = int(st.get("arsenal", {}).get("atom") or 0) + 1



def _name(iso):
    return ISO_RU.get(iso, iso or "—")


def _load() -> dict:
    raw = world._load(KEY, {})
    return raw if isinstance(raw, dict) else {}


def _blank() -> dict:
    return {"project": {}, "arsenal": {"bombs": {}, "missiles": {}, "defense": 0, "atom": 0},
            "site": "", "tested": False, "capital_test": False, "threat_until": 0,
            "opinion": {}, "pending": {}, "launches": [], "production": [], "confirm": {}}


def get(iso: str) -> dict:
    st = _load().get(iso) or _blank()
    st.setdefault("arsenal", {})
    st["arsenal"].setdefault("bombs", {})
    st["arsenal"].setdefault("missiles", {})
    st["arsenal"].setdefault("defense", 0)
    st["arsenal"].setdefault("atom", 0)
    st.setdefault("production", [])
    st.setdefault("confirm", {})
    return st


def set_confirm(iso: str, uid: int, target: str, stage: int):
    st = get(iso)
    st["confirm"] = {"uid": int(uid), "target": target, "stage": int(stage), "at": time.time()}
    _write(iso, st)


def confirm_ok(iso: str, uid: int, target: str, stage: int) -> bool:
    c = get(iso).get("confirm") or {}
    return (int(c.get("uid") or 0) == int(uid) and c.get("target") == target
            and int(c.get("stage") or 0) == int(stage))


def _write(iso: str, st: dict):
    data = _load()
    data[iso] = st
    db.set_setting(KEY, json.dumps(data, ensure_ascii=False))


def _seed(iso: str, st: dict) -> bool:
    """У известных ядерных держав вкладка есть с самого начала (но не раньше 1945 РП)."""
    if iso not in KNOWN or st.get("project"):
        return False
    try:
        year = int(get_rp_datetime().get("year") or 2026)
    except Exception:
        year = 2026
    if year < 1945:
        return False
    st["project"] = {"status": "done", "site": "историческая программа", "tested": True,
                     "finish": 0, "seeded": True}
    st["site"] = "историческая программа"
    st["tested"] = True
    st["arsenal"]["bombs"]["20"] = max(1, int(st["arsenal"]["bombs"].get("20") or 0))
    return True


def refresh(iso: str) -> dict:
    """Обновить проект; после срока он завершён. Вызывать через db.arun."""
    data = _load()
    st = data.get(iso) or _blank()
    st.setdefault("arsenal", {}).setdefault("bombs", {})
    st.setdefault("arsenal", {}).setdefault("missiles", {})
    st.setdefault("arsenal", {}).setdefault("defense", 0)
    st.setdefault("arsenal", {}).setdefault("atom", 0)
    st.setdefault("production", [])
    changed = _seed(iso, st)
    p = st.get("project") or {}
    if p and p.get("status") == "active" and float(p.get("finish") or 0) <= time.time():
        p["status"] = "done"
        p["done_at"] = time.time()
        st["arsenal"]["bombs"]["20"] = max(1, int(st["arsenal"]["bombs"].get("20") or 0))
        changed = True
    due = []
    for prod in st.get("production") or []:
        if float(prod.get("finish") or 0) <= time.time():
            due.append(prod)
    for prod in due:
        _add_item(st, prod.get("item"))
        st["production"].remove(prod)
        if prod.get("item") == "abm":
            try:
                cs = world.cstate(iso)
                cs["sec"] = min(world.CAPS["sec"][1], cs["sec"] + 5)
                world.save_cstate(iso, cs)
            except Exception:
                log.exception("Не удалось усилить ПРО")
        elif prod.get("item") == "atom":
            try:
                db.bump_state(iso, 2, 0, 0)
            except Exception:
                log.exception("Не удалось применить эффект мирного атома")
        changed = True
    if changed:
        data[iso] = st
        db.set_setting(KEY, json.dumps(data, ensure_ascii=False))
    return st


async def ready(iso: str) -> bool:
    st = await db.arun(refresh, iso)
    return bool((st.get("project") or {}).get("status") == "done")


def _bombs(st: dict) -> int:
    return sum(max(0, int(n or 0)) for n in (st.get("arsenal") or {}).get("bombs", {}).values())


def _missiles(st: dict) -> int:
    return sum(max(0, int(n or 0)) for n in (st.get("arsenal") or {}).get("missiles", {}).values())


def can_launch(iso: str) -> tuple:
    st = get(iso)
    p = st.get("project") or {}
    if p.get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    if not st.get("tested"):
        return False, "Сначала проведи испытание на полигоне."
    if _bombs(st) <= 0:
        return False, "У страны нет ядерных боезарядов."
    return True, ""


def project_text(iso: str, st: dict = None) -> str:
    st = st or get(iso)
    p = st.get("project") or {}
    if not p:
        return "Проект «Манхэттен» не начат."
    if p.get("status") == "active":
        left = max(0, int((float(p.get("finish") or 0) - time.time()) / 3600 * 60))
        return f"🧪 Проект идёт · осталось ~{max(1, left)} мин (по реальному времени)"
    return f"✅ Проект завершён · полигон: {SITES.get(st.get('site'), (st.get('site') or '—'))[0]}"


def targets(iso: str) -> list:
    """Соседи/горячие страны для кнопок выбора цели."""
    out = []
    for x in sorted(geo.NB.get(iso, set())):
        if x != iso and x in ISO_RU:
            out.append(x)
    for x in sorted(world.tension(), key=lambda k: -world.tension().get(k, 0)):
        if x != iso and x in ISO_RU and x not in out:
            out.append(x)
    return out[:8]


async def start(iso: str, site: str):
    """Начать Манхэттен. Возвращает (ok, текст)."""
    st = await db.arun(refresh, iso)
    if st.get("project"):
        return False, "У страны уже есть ядерная программа — повторно проект не начинается."
    if site not in SITES:
        return False, "Выбери полигон для будущих испытаний."
    labels = SITES[site]
    cost = PROJECT_COST * labels[1]
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "В бюджете страны недостаточно средств.") + \
            f"\nНужно <b>{statebudget.usd(cost)}</b>."
    if site == "capital":
        try:
            await db.arun(db.bump_state, iso, -8, 0, 0)
        except Exception:
            pass
    st["project"] = {"status": "active", "started": time.time(),
                     "finish": time.time() + PROJECT_HOURS * 3600,
                     "site": site, "cost": cost, "hours": PROJECT_HOURS}
    st["site"] = site
    _write(iso, st)
    return True, (f"☢️ <b>Проект «Манхэттен» запущен</b>\n"
                  f"Полигон: <b>{esc(labels[0])}</b> · {esc(labels[2])}\n"
                  f"Стоимость: <b>{statebudget.usd(cost)}</b> · срок ~{PROJECT_HOURS:.0f} реальных часов.\n"
                  "После завершения откроется «Ядерная сила».")


async def build_item(iso: str, item: str):
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Сначала заверши проект «Манхэттен»."
    spec = ITEMS.get(item)
    if not spec:
        return False, "Неизвестный образец."
    label, cost, kind, key, _sub = spec
    ok, _iso, _tr, err = await statebudget.pay_iso(iso, cost)
    if not ok:
        return False, (err or "Недостаточно средств в бюджете.") + f"\nНужно <b>{statebudget.usd(cost)}</b>."
    hours = ITEM_HOURS.get(item, 1.0)
    st.setdefault("production", []).append({"item": item, "finish": time.time() + hours * 3600,
                                             "started": time.time()})
    _write(iso, st)
    return True, (f"🏭 Заказ принят: <b>{esc(label)}</b>\n"
                  f"💰 Стоимость: {statebudget.usd(cost)} · ⏳ срок ~{hours:.0f} ч реального времени.\n"
                  "Готовый образец появится в арсенале автоматически.")


async def test(iso: str, site: str, bot=None):
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return False, "Испытание возможно только после завершения проекта."
    if site not in SITES:
        return False, "Выбери полигон."
    st["site"] = site
    st["tested"] = True
    st["capital_test"] = bool(site == "capital")
    # испытание не тратит боезаряд, но событие становится известно миру
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0)
                                               - (15 if site == "capital" else 5))
    try:
        t = world.tension()
        world.bump(t, iso, 12 if site != "capital" else 28)
        if site == "capital":
            await db.arun(db.bump_state, iso, -12, 0, -8)
            for x in geo.NB.get(iso, set()):
                world.bump(t, x, 8)
        else:
            for x in geo.NB.get(iso, set()):
                world.bump(t, x, 3)
        await db.arun(world.save_tension, t)
        economy.invalidate()
    except Exception:
        log.exception("Не удалось применить последствия испытания")
    _write(iso, st)
    label = SITES[site][0]
    if site == "capital":
        return True, ("☢️ <b>Испытание в столице</b>\n"
                      "Взрыв повредил инфраструктуру, вызвал панику и жёсткую реакцию соседей. "
                      "Санкции и падение стабильности неизбежны.")
    return True, f"☢️ <b>Испытание проведено</b>\nПолигон: <b>{esc(label)}</b>. Мир узнал о программе."


async def threaten(iso: str, bot=None):
    st = await db.arun(refresh, iso)
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    st["threat_until"] = time.time() + THREAT_TTL
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0) - 15)
    try:
        t = world.tension()
        world.bump(t, iso, 20)
        for x in geo.NB.get(iso, set()):
            world.bump(t, x, 10)
        await db.arun(world.save_tension, t)
        economy.invalidate()
    except Exception:
        log.exception("Не удалось применить ядерную угрозу")
    _write(iso, st)
    return True, ("☢️ <b>Ядерная угроза</b>\n"
                  "Соседи получили сигнал. Шанс уступок в переговорах вырос, но они могут "
                  "пожаловаться в ООН и попросить защиты у НАТО.")


def threat_active(iso: str) -> bool:
    st = get(iso)
    return float(st.get("threat_until") or 0) > time.time()


async def _ask_nato(bot, target: str, actor: str) -> str:
    """Сосед/цель после угрозы просит зонтик НАТО, если ещё не под защитой."""
    if not bot or not target or target == actor:
        return ""
    try:
        import blocs
        nato = blocs.all_blocs().get("nato") or {}
        if target in nato.get("members", []):
            return f"\n🛡 <i>{esc(_name(target))} уже в НАТО — сработает коллективная защита.</i>"
        if blocs.blocs_of(target):
            return f"\n🛡 <i>У {esc(_name(target))} есть военный блок — он может попросить защиты.</i>"
        note = await blocs.apply(bot, target, "nato", "защита от ядерной угрозы", threat=actor)
        return "\n" + note if note else ""
    except Exception:
        log.exception("Не удалось отправить заявку в НАТО после ядерной угрозы")
        return ""



def _missile_label(key: str) -> str:
    for _label, _cost, kind, k, _sub in ITEMS.values():
        if kind == "missile" and k == key:
            return _label
    return key


def arsenal_text(iso: str, st: dict = None) -> str:
    st = st or get(iso)
    b = st.get("arsenal", {}).get("bombs", {})
    m = st.get("arsenal", {}).get("missiles", {})
    bombs = ", ".join(f"{k} Мт ×{v}" for k, v in b.items() if int(v or 0) > 0) or "нет"
    missiles = ", ".join(f"{_missile_label(k)} ×{v}" for k, v in m.items() if int(v or 0) > 0) or "нет"
    prod = st.get("production") or []
    prod_line = ""
    if prod:
        left = max(1, int((min(float(x.get("finish") or 0) for x in prod) - time.time()) / 60))
        prod_line = f"\n🏭 <b>В производстве:</b> {len(prod)} · ближайший ~{left} мин"
    return (f"💣 <b>Боезаряды:</b> {esc(bombs)}\n"
            f"🚀 <b>Носители:</b> {esc(missiles)}\n"
            f"🛡 <b>ПРО:</b> {int(st.get('arsenal', {}).get('defense') or 0)} · "
            f"🏭 <b>Мирный атом:</b> {int(st.get('arsenal', {}).get('atom') or 0)}" + prod_line)


def _pick_bomb(st: dict):
    bombs = st.get("arsenal", {}).get("bombs", {})
    for key, n in sorted(bombs.items(), key=lambda kv: -int(kv[1] or 0)):
        if int(n or 0) > 0:
            return key
    return None


def _persist_launch(actor: str, target: str) -> str:
    """Последствия применения. Возвращает публичный текст."""
    year = get_rp_datetime().get("year")
    an, tn = _name(actor), _name(target)
    text = (f"☢️ <b>ЯДЕРНЫЙ УДАР</b>\n"
            f"{an} применила ядерное оружие против {tn}. Мир в шоке; "
            f"соседние страны созывают экстренные советы, ООН и НАТО обсуждают ответ.")
    try:
        t = world.tension()
        world.bump(t, actor, 35)
        world.bump(t, target, 95)
        for x in set(geo.NB.get(actor, set())) | set(geo.NB.get(target, set())):
            if x not in (actor, target):
                world.bump(t, x, 25)
        world.save_tension(t)
    except Exception:
        log.exception("Не удалось обновить напряжённость после ядерного удара")
    try:
        db.bump_state(target, -35, 0, -15)
        for x in geo.NB.get(target, set()):
            db.bump_state(x, -4, 0, -2)
    except Exception:
        log.exception("Не удалось обновить стабильность после ядерного удара")
    try:
        db.add_world_event("nuclear", target, 5, text, year, None)
        db.add_fact(f"world_{tn.lower()}", text, 0, "rp_nuclear", year)
    except Exception:
        log.exception("Не удалось записать ядерный удар в ленту/факты")
    try:
        economy.invalidate()
    except Exception:
        pass
    return text


async def issue_code(iso: str, uid: int, target: str, bot):
    st = await db.arun(refresh, iso)
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    if target == iso or target not in ISO_RU:
        return False, "Неверная цель."
    st["pending"] = {"uid": int(uid), "target": target,
                     "code": f"{secrets.randbelow(900000) + 100000}",
                     "expires": time.time() + CODE_TTL}
    _write(iso, st)
    code = st["pending"]["code"]
    try:
        await bot.send_message(
            uid,
            f"☢️ <b>КОД ЗАПУСКА</b>\n"
            f"Цель: <b>{esc(_name(target))}</b>\n"
            f"Код: <code>{code}</code>\n"
            f"Действует {CODE_TTL // 60} минут. Введи в личке: <code>/nukecode {code}</code>\n"
            "<i>Никому не передавай код. Это последняя ступень подтверждения.</i>",
            parse_mode="HTML")
    except Exception:
        log.exception("Не удалось отправить код запуска в личку")
        return False, ("Не удалось отправить код в личку. Напиши боту /start в личные сообщения "
                       "и повтори.")
    st["confirm"] = {}
    _write(iso, st)
    return True, st["pending"]["code"]


async def authorize(uid: int, code: str, bot=None):
    """Проверить код из лички и применить удар. Возвращает (ok, text)."""
    code = (code or "").strip()
    if not code:
        return False, "Используй: <code>/nukecode 123456</code> (код приходит в личку)."
    data = _load()
    found = None
    for iso, st in data.items():
        p = st.get("pending") or {}
        if int(p.get("uid") or 0) == int(uid):
            found = (iso, st)
            break
    if not found:
        return False, "Нет активного запуска. Начни заново из «Ядерной силы»."
    iso, st = found
    p = st.get("pending") or {}
    if world.mycountry(uid) != iso:
        return False, "Ты больше не ведёшь эту страну — запуск отменён."
    if float(p.get("expires") or 0) < time.time():
        st["pending"] = {}
        _write(iso, st)
        return False, "Код истёк. Запроси новый запуск."
    if str(p.get("code")) != code:
        return False, "Неверный код запуска."
    target = p.get("target")
    ok, err = can_launch(iso)
    if not ok:
        return False, err
    bomb = _pick_bomb(st)
    if not bomb:
        return False, "У страны нет ядерных боезарядов."
    st["arsenal"]["bombs"][bomb] = int(st["arsenal"]["bombs"].get(bomb) or 0) - 1
    st["pending"] = {}
    st.setdefault("launches", []).append({"target": target, "bomb": bomb, "at": time.time()})
    st["launches"] = st["launches"][-20:]
    for x in geo.NB.get(iso, set()):
        st.setdefault("opinion", {})[x] = max(-100, int(st.get("opinion", {}).get(x) or 0) - 30)
    _write(iso, st)
    text = _persist_launch(iso, target)
    try:
        from events import publish
        await publish(bot, text) if bot else None
    except Exception:
        log.exception("Не удалось опубликовать ядерный удар")
    try:
        import un
        reason = f"применение ядерного оружия против { _name(target) }"
        await un.appeal(bot, target, iso, "condemn", reason)
    except Exception:
        log.exception("Не удалось передать ядерный удар в ООН")
    nato_note = await _ask_nato(bot, target, iso)
    # отдельно предупреждаем игрока, если у цели есть западные союзники
    try:
        import aiwars
        west = aiwars.allies_of(target) & {"USA", "GBR", "FRA", "DEU", "CAN"}
        if west:
            text += "\n🛡 <i>У цели есть западные союзники — вероятен ответ НАТО и требование санкций.</i>"
    except Exception:
        pass
    return True, (f"✅ <b>Запуск подтверждён</b>\n"
                  f"Цель: <b>{esc(_name(target))}</b>. Боезаряд израсходован.\n"
                  "Последствия уже в новостях и в ООН." + nato_note)


async def experimental_view(iso: str):
    st = await db.arun(refresh, iso)
    p = st.get("project") or {}
    lines = ["🧪 <b>ЭКСПЕРИМЕНТАЛЬНЫЕ ПРОЕКТЫ</b>", f"Страна: <b>{esc(_name(iso))}</b>",
             "<i>Кроме «Манхэттена» доступны сухопутный крейсер, атомные подлодки, "
             "авианосец и другие проекты.</i>", ""]
    if not p:
        lines += [
            "☢️ <b>Проект «Манхэттен»</b>",
            "Создание собственной ядерной программы. Открывает вкладку «Ядерная сила», "
            "арсенал, полигоны и ядерное сдерживание.",
            "",
            f"💰 Стоимость: <b>{statebudget.usd(PROJECT_COST)}</b>",
            f"⏳ Срок: <b>{PROJECT_HOURS:.0f} реальных часов</b>",
            "📍 Полигон нужно выбрать до начала. Испытание в столице возможно, но принесёт "
            "убытки и санкции.",
            "",
            "<i>Проект нельзя начать повторно, если программа уже есть.</i>",
        ]
        return "\n".join(lines), M([[B("☢️ Начать «Манхэттен»", callback_data="nuc:startmenu")],
                                    [B("📚 Другие эксперименты", callback_data="exp:home")],
                                    [B("🔄 Обновить", callback_data="nuc:exp")],
                                    [B("🏠 Меню", callback_data="ui:home")]])
    if p.get("status") == "active":
        lines += [project_text(iso, st), "",
                  f"📍 Полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b>",
                  "После завершения появится вкладка «Ядерная сила»."]
        return "\n".join(lines), M([[B("🔄 Проверить готовность", callback_data="nuc:exp")],
                                    [B("📚 Другие эксперименты", callback_data="exp:home")],
                                    [B("🏠 Моя страна", callback_data="ui:mc")]])
    lines += ["✅ <b>Программа завершена.</b>", project_text(iso, st), "",
              "Доступна вкладка «Ядерная сила»: арсенал, полигон, оборона, наступление и мирный атом."]
    return "\n".join(lines), M([[B("☢️ Открыть «Ядерную силу»", callback_data="nuc:force")],
                                [B("📚 Другие эксперименты", callback_data="exp:home")],
                                [B("🏠 Моя страна", callback_data="ui:mc")]])


async def startmenu_view(iso: str):
    st = await db.arun(refresh, iso)
    if st.get("project"):
        return await experimental_view(iso)
    lines = ["☢️ <b>МАНХЭТТЕН · выбор полигона</b>", "",
             f"💰 Базовая стоимость: <b>{statebudget.usd(PROJECT_COST)}</b>",
             "💸 По полигонам: " + " · ".join(f"{label} — {statebudget.usd(PROJECT_COST * mult)}"
                                              for label, mult, _note in SITES.values()),
             f"⏳ Срок: <b>{PROJECT_HOURS:.0f} реальных часов</b>", "",
             "Полигон обязателен: без него нельзя провести испытание. "
             "Можно выбрать столицу — дешевле, но это убытки, паника и санкции.", ""]
    rows = []
    for key, (label, _mult, note) in SITES.items():
        rows.append([B(f"{label} — {note}", callback_data=f"nuc:start:{key}")])
    rows.append([B("⬅️ Назад", callback_data="nuc:exp")])
    return "\n".join(lines), M(rows)


async def force_view(iso: str):
    st = await db.arun(refresh, iso)
    p = st.get("project") or {}
    if p.get("status") != "done":
        return await experimental_view(iso)
    ready, err = can_launch(iso)
    tested = "✅ проведено" if st.get("tested") else "❌ не проведено"
    threat = "⚠️ активна" if threat_active(iso) else "нет"
    lines = [f"☢️ <b>ЯДЕРНАЯ СИЛА · {esc(_name(iso))}</b>", "",
             f"📋 Программа: <b>{esc(project_text(iso, st))}</b>",
             f"📍 Полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b> · испытание: {tested}",
             f"🕶 Угроза: {threat} · 📰 Запусков: {len(st.get('launches') or [])}", "",
             arsenal_text(iso, st), ""]
    opinions = st.get("opinion") or {}
    if opinions:
        worst = sorted(opinions.items(), key=lambda kv: kv[1])[:4]
        lines.append("🙁 <b>Мнение соседей:</b> " + esc(", ".join(
            f"{_name(x)} {int(v):+d}" for x, v in worst)))
    if st.get("capital_test"):
        lines.append("⚠️ <i>Испытание в столице: страна несёт репутационные и инфраструктурные потери.</i>")
    if not ready:
        lines.append(f"🚫 <b>Запуск недоступен:</b> {esc(err)}")
    else:
        lines.append("🚀 <b>Запуск доступен.</b> Три подтверждения, затем код в личку.")
    lines += ["", "<i>Кнопки: арсенал, оборона, наступление, мирный атом, испытания.</i>"]
    rows = [[B("🚀 Запуск", callback_data="nuc:launch"), B("☢️ Ядерные", callback_data="nuc:sec:arms")],
            [B("🛡 Оборона", callback_data="nuc:sec:defense"), B("⚔️ Наступление", callback_data="nuc:sec:offense")],
            [B("🏭 Мирный атом", callback_data="nuc:sec:atom"), B("🧪 Испытания", callback_data="nuc:sec:test")],
            [B("⚠️ Пригрозить", callback_data="nuc:threat"), B("🔄 Обновить", callback_data="nuc:force")],
            [B("🏠 Моя страна", callback_data="ui:mc")]]
    return "\n".join(lines), M(rows)


def _item_button(item, spec):
    label, cost, _kind, _key, _sub = spec
    hours = ITEM_HOURS.get(item, 1.0)
    return B(f"{label} · {statebudget.usd(cost)} · {hours:.0f}ч", callback_data=f"nuc:build:{item}")


async def section_view(iso: str, section: str):
    st = await db.arun(refresh, iso)
    if (st.get("project") or {}).get("status") != "done":
        return await experimental_view(iso)
    if section == "arms":
        lines = ["☢️ <b>ЯДЕРНЫЕ</b>", arsenal_text(iso, st), "",
                 "Бомбы в мегатоннах и ядерные ракеты: у каждого образца указаны стоимость и срок.",
                 "Закупка идёт из бюджета страны; для запуска нужен боезаряд и испытание."]
        rows = [[_item_button("b20", ITEMS["b20"])], [_item_button("b100", ITEMS["b100"])],
                [_item_button("mtac", ITEMS["mtac"])], [_item_button("micbm", ITEMS["micbm"])],
                [B("🚀 К запуску", callback_data="nuc:launch"), B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "offense":
        lines = ["⚔️ <b>ЯДЕРНОЕ НАСТУПЛЕНИЕ</b>", arsenal_text(iso, st), "",
                 "Носители и боезаряды можно докупить. Запуск требует трёх подтверждений и кода из лички.",
                 "Удар по соседям резко ухудшает отношения и почти наверняка вызывает реакцию ООН/НАТО."]
        rows = [[_item_button("b20", ITEMS["b20"]), _item_button("b100", ITEMS["b100"])],
                [_item_button("mtac", ITEMS["mtac"]), _item_button("micbm", ITEMS["micbm"])],
                [B("🚀 Запуск", callback_data="nuc:launch")],
                [B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "defense":
        lines = ["🛡 <b>ОБОРОНА</b>", arsenal_text(iso, st), "",
                 "Противоракетный щит повышает защиту страны. Это не отменяет ответный удар, "
                 "но снижает ущерб от чужих ракет."]
        rows = [[_item_button("abm", ITEMS["abm"])],
                [B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "atom":
        lines = ["🏭 <b>МИРНЫЙ АТОМ</b>", arsenal_text(iso, st), "",
                 "Реакторы дают энергию и промышленный задел. Это гражданский раздел: "
                 "он не увеличивает число боезарядов, но укрепляет экономику."]
        rows = [[_item_button("atom", ITEMS["atom"])],
                [B("⬅️ Назад", callback_data="nuc:force")]]
        return "\n".join(lines), M(rows)
    if section == "test":
        lines = ["🧪 <b>ИСПЫТАНИЯ</b>",
                 f"Статус: {'✅ уже проведено' if st.get('tested') else '❌ ещё не проведено'}",
                 f"Текущий полигон: <b>{esc(SITES.get(st.get('site'), (st.get('site') or '—'))[0])}</b>", "",
                 "Испытание необходимо до первого запуска. Оно не тратит боезаряд, но становится "
                 "известно миру. Столица — вариант с убытками и санкциями."]
        rows = [[B(f"{label} — {note}", callback_data=f"nuc:test:{key}")]
                for key, (label, _mult, note) in SITES.items()]
        rows.append([B("⬅️ Назад", callback_data="nuc:force")])
        return "\n".join(lines), M(rows)
    return await force_view(iso)


async def launch_view(iso: str):
    _st = await db.arun(refresh, iso)
    ready, err = can_launch(iso)
    if not ready:
        return (f"🚫 <b>Запуск невозможен</b>\n{esc(err)}\n\n"
                "Сначала заверши проект, проведи испытание и закупи боезаряд."), \
            M([[B("⬅️ В «Ядерную силу»", callback_data="nuc:force")]])
    rows = []
    for target in targets(iso):
        rows.append([B(f"🎯 {ISO_RU.get(target, target)}", callback_data=f"nuc:t:{target}")])
    if not rows:
        rows.append([B("Нет доступных целей", callback_data="nuc:force")])
    rows.append([B("❌ Отмена", callback_data="nuc:force")])
    return ("🎯 <b>ВЫБОР ЦЕЛИ</b>\n\n"
            "Цели — соседи и самые напряжённые страны. Нажатие на страну запускает "
            "три ступени подтверждения. Отменить можно на любом шаге.\n\n"
            "<i>Удар по стране с западными союзниками может привести к реакции НАТО.</i>"), M(rows)


def confirm_view(target: str, stage: int):
    name = _name(target)
    if stage == 1:
        text = (f"⚠️ <b>ПОДТВЕРЖДЕНИЕ 1/3</b>\n\n"
                f"Ты собираешься применить ядерное оружие против <b>{esc(name)}</b>.\n"
                "Это необратимо: погибнут люди, будут разрушения, санкции и резкое ухудшение "
                "отношений с соседями.")
        return text, M([[B("⚠️ Да, продолжить", callback_data=f"nuc:c1:{target}")],
                        [B("❌ Отмена", callback_data="nuc:force")]])
    if stage == 2:
        text = (f"⚠️ <b>ПОДТВЕРЖДЕНИЕ 2/3</b>\n\n"
                f"Цель: <b>{esc(name)}</b>.\n"
                "Бот ещё раз спрашивает: ты действительно готов отдать приказ о запуске? "
                "Отменить будет уже нельзя после следующего шага.")
        return text, M([[B("⚠️ Да, я уверен", callback_data=f"nuc:c2:{target}")],
                        [B("❌ Отмена", callback_data="nuc:force")]])
    text = (f"🔥 <b>ПОДТВЕРЖДЕНИЕ 3/3 · ФИНАЛ</b>\n\n"
            f"Цель: <b>{esc(name)}</b>.\n"
            "Сейчас бот отправит код запуска тебе в личку. Без кода удар не состоится. "
            "Код действует 15 минут.")
    return text, M([[B("🔥 ЗАПУСТИТЬ", callback_data=f"nuc:c3:{target}")],
                    [B("❌ Отмена", callback_data="nuc:force")]])


async def callback(update, context):
    q = update.callback_query
    if hasattr(q, "answer"):
        try:
            await q.answer()
        except Exception:
            pass
    user = q.from_user
    iso = world.mycountry(user.id)
    if not iso:
        await edit_html(q, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>", None)
        return
    parts = (q.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""
    try:
        if action == "exp":
            text, markup = await experimental_view(iso)
        elif action == "startmenu":
            text, markup = await startmenu_view(iso)
        elif action == "start":
            site = parts[2] if len(parts) > 2 else ""
            ok, msg = await start(iso, site)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К проектам", callback_data="nuc:exp")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("🧪 Проект", callback_data="nuc:exp")],
                                                   [B("🏠 Моя страна", callback_data="ui:mc")]]))
                return
        elif action == "force":
            text, markup = await force_view(iso)
        elif action == "sec":
            text, markup = await section_view(iso, parts[2] if len(parts) > 2 else "arms")
        elif action == "build":
            item = parts[2] if len(parts) > 2 else ""
            ok, msg = await build_item(iso, item)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ Назад", callback_data="nuc:sec:arms")]])
            else:
                await edit_html(q, "✅ " + msg, M([[B("💣 В арсенал", callback_data="nuc:sec:arms")],
                                                   [B("⬅️ К ядерной силе", callback_data="nuc:force")]]))
                return
        elif action == "test":
            site = parts[2] if len(parts) > 2 else ""
            ok, msg = await test(iso, site, context.bot)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ Назад", callback_data="nuc:sec:test")]])
            else:
                if site == "capital":
                    try:
                        import un
                        tgts = targets(iso)
                        await un.appeal(context.bot, tgts[0] if tgts else iso, iso, "sanctions",
                                        "ядерное испытание в столице: убытки и требование санкций")
                    except Exception:
                        pass
                text = "✅ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")],
                            [B("🏠 Моя страна", callback_data="ui:mc")]])
        elif action == "threat":
            ok, msg = await threaten(iso, context.bot)
            if not ok:
                text = "❌ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")]])
            else:
                try:
                    import un
                    tgts = targets(iso)
                    if tgts:
                        await un.appeal(context.bot, tgts[0], iso, "condemn",
                                        "ядерный шантаж и угроза применения ядерного оружия")
                except Exception:
                    pass
                try:
                    tgts = targets(iso)
                    if tgts:
                        note = await _ask_nato(context.bot, tgts[0], iso)
                        if note:
                            msg += note
                except Exception:
                    pass
                text = "✅ " + msg
                markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")],
                            [B("🏠 Моя страна", callback_data="ui:mc")]])
        elif action == "launch":
            text, markup = await launch_view(iso)
        elif action == "t":
            target = parts[2] if len(parts) > 2 else ""
            ready, err = can_launch(iso)
            if not ready:
                text = "🚫 " + err
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            elif target not in ISO_RU or target == iso:
                text = "❌ Неверная цель."
                markup = M([[B("⬅️ Назад", callback_data="nuc:launch")]])
            else:
                set_confirm(iso, user.id, target, 1)
                text, markup = confirm_view(target, 1)
        elif action in ("c1", "c2"):
            target = parts[2] if len(parts) > 2 else ""
            ready, err = can_launch(iso)
            if not ready:
                text = "🚫 " + err
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            elif not confirm_ok(iso, user.id, target, 1 if action == "c1" else 2):
                text = "⌛ Подтверждение устарело. Начни запуск заново из «Ядерной силы»."
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            else:
                set_confirm(iso, user.id, target, 2 if action == "c1" else 3)
                text, markup = confirm_view(target, 2 if action == "c1" else 3)
        elif action == "c3":
            target = parts[2] if len(parts) > 2 else ""
            if not confirm_ok(iso, user.id, target, 3):
                text = "⌛ Финальное подтверждение устарело. Начни запуск заново."
                markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
            else:
                ok, msg = await issue_code(iso, user.id, target, context.bot)
                if not ok:
                    text = "❌ " + msg
                    markup = M([[B("⬅️ Назад", callback_data="nuc:force")]])
                else:
                    await edit_html(q, "📨 <b>Код отправлен в личку.</b>\n\n"
                                       "Введи его командой <code>/nukecode 123456</code>. "
                                       "Код действует 15 минут.", M([[B("⬅️ В «Ядерную силу»",
                                                                         callback_data="nuc:force")]]))
                    return
        else:
            text, markup = await force_view(iso)
    except Exception:
        log.exception("Ошибка ядерного интерфейса")
        text = "⚠️ Не удалось выполнить действие. Попробуй ещё раз."
        markup = M([[B("⬅️ К ядерной силе", callback_data="nuc:force")]])
    await edit_html(q, text, markup)


async def nuclear_command(update, context):
    user = update.effective_user
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(update.effective_message, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    text, markup = await experimental_view(iso)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def code_command(update, context):
    user = update.effective_user
    code = " ".join(context.args or []).strip()
    if not code:
        await safe_reply(update.effective_message,
                         "☢️ Используй: <code>/nukecode 123456</code> — код приходит в личку "
                         "после трёх подтверждений.")
        return
    ok, text = await authorize(user.id, code, context.bot)
    await safe_reply(update.effective_message, ("✅ " if ok else "❌ ") + text)


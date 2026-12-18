"""GAMECMDS.PY — команды «живого мира»: /op /news /market /tension /mycountry /security /event /ops."""

import json
import logging
import math
import re
import time
from datetime import datetime, timezone

from telegram import Update
from telegram.ext import ContextTypes

import config as C
import database as db
import actions
import opsai
import persons
import players
import ops
import spy
import ui
import world
from auth import is_developer, is_owner, is_staff
from commands import staff_only
from events import ALIASES, create_event
from handlers import world_target
from textutils import Cooldown, esc, shorten
from tg import safe_reply, thread_id_of
from worldbank import ISO_RU, find_countries

log = logging.getLogger(__name__)
_op_cd = Cooldown()
_act_cd = Cooldown()
_intel_cd = Cooldown()
ATTACK_USAGE_KEYS = ("attack", "terror", "op")


async def _attack_used(user_id: int, today: str) -> int:
    """Сколько терактов/покушений уже было сегодня (общий счётчик + старые ключи)."""
    total = 0
    for key in ATTACK_USAGE_KEYS:
        total += await db.arun(db.get_usage, user_id, today, key)
    return total

OP_USAGE = ("Используй: <code>/op президент США 100к от Франции</code>\n"
            "должность цели · страна цели · бюджет · «от» страна-заказчик\n"
            "(заказчика можно не писать, если задан <code>/mycountry</code>)")


async def news_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = await ui.news_screen("a", 0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def market_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = ui.market_screen()
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def tension_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = ui.tension_screen()
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def project_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/project описание — оценить стоимость и срок большого проекта для страны."""
    import projects
    msg, user = update.effective_message, update.effective_user
    text = " ".join(context.args or []).strip()
    if len(text) < 3:
        await safe_reply(msg, "🏗 Используй: <code>/project космическая программа</code>\n"
                              "Можно указать страну: <code>/project Беларусь космическая программа</code>.\n"
                              "Бот учтёт ВВП, опыт страны, существующие программы, войны и напряжённость.")
        return
    isos = find_countries(text)
    iso = isos[0] if isos else world.mycountry(user.id)
    if not iso:
        await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    est, err = await projects.analyze(iso, text)
    if err:
        await safe_reply(msg, "🏗 " + err)
        return
    await safe_reply(msg, projects.format_estimate(iso, est))


async def resource_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/resource — ресурсы страны; price ЦЕНА; free; find (админ) — новое месторождение."""
    import resources
    import economy
    msg, user = update.effective_message, update.effective_user
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(msg, "⛏ Сначала выбери страну: <code>/mycountry Россия</code>")
        return
    args = context.args or []
    sub = (args[0].lower() if args else "")
    if sub in ("price", "цена", "fix", "фикс") and len(args) >= 3:
        asset = resources.alias(args[1])
        try:
            price = float(args[2].replace(",", "."))
        except ValueError:
            price = 0
        if not asset or price <= 0:
            await safe_reply(msg, "Используй: <code>/resource price золото 1500</code>")
            return
        ok, note = await db.arun(resources.set_price, iso, asset, price)
        if not ok:
            await safe_reply(msg, "❌ " + note)
            return
        economy.invalidate()
        m = world.market()
        changed = resources.apply_market(m)
        if changed:
            await db.arun(world.save_market, m)
        share = resources.SHARES.get(asset, {}).get(iso, 0.0)
        extra = ("\n👑 Твоя доля большая — мировая цена будет постепенно идти к твоей."
                 if share >= resources.HEGEMON_SHARE else
                 f"\nℹ️ Твоя доля {share * 100:.1f}% — на мировую цену это почти не влияет; в своём ВВП цена учитывается частично.")
        await safe_reply(msg, f"✅ {note}{extra}")
        return
    if sub in ("free", "снять", "unfix", "отпустить") and len(args) >= 2:
        asset = resources.alias(args[1])
        if not asset or not await db.arun(resources.clear_price, iso, asset):
            await safe_reply(msg, "Не нашёл такую зафиксированную цену.")
            return
        economy.invalidate()
        await safe_reply(msg, f"✅ Фиксация цены на {world.ASSETS[asset][0]} снята.")
        return
    if sub in ("find", "найти", "месторождение"):
        if not is_staff(user.id):
            await safe_reply(msg, "❌ Искать месторождения может только админ/владелец (для теста и событий).")
            return
        target, asset = iso, None
        if len(args) >= 3:
            isos = find_countries(args[1])
            target = isos[0] if isos else iso
            asset = resources.alias(args[2])
        elif len(args) >= 2:
            asset = resources.alias(args[1])
        if not asset:
            await safe_reply(msg, "Используй: <code>/resource find золото</code> или <code>/resource find Россия золото</code>")
            return
        p = await db.arun(resources.add_project, target, asset, 3)
        economy.invalidate()
        await safe_reply(msg, f"⛏ Новое месторождение: {resources.project_line(p)}\n"
                              f"Страна: <b>{esc(ISO_RU.get(target, target))}</b>. ВВП вырастет после завершения стройки.")
        return
    await safe_reply(msg, resources.panel_text(iso))


async def un_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/un — панель ООН; /un vote yes|no|abstain [id]; /un appeal — попросить ООН отреагировать."""
    import un
    msg, user = update.effective_message, update.effective_user
    iso = world.mycountry(user.id)
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("cancel", "отмена"):
        context.user_data.pop("pending_un_resolution", None)
        await safe_reply(msg, "❎ Создание резолюции ООН отменено.")
        return
    if not un.available():
        await safe_reply(msg, un.unavailable_text())
        return
    if sub in ("resolution", "резолюция", "propose", "предложить"):
        if not iso:
            await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
            return
        res_text = " ".join(args[1:]).strip()
        if res_text:
            context.user_data.pop("pending_un_resolution", None)
            await un.resolution_from_text(update, context, res_text)
            return
        if un.can_propose(user.id):
            context.user_data["pending_un_resolution"] = (msg.chat.id, time.time())
        text_screen, markup = un.propose_screen(user.id)
        await safe_reply(msg, text_screen, reply_markup=markup)
        return
    if sub in ("vote", "голос", "голосовать", "г"):
        if not iso:
            await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
            return
        vote = un.latest_open()
        if not vote:
            await safe_reply(msg, "🇺🇳 Сейчас нет открытых голосований. Смотри /un")
            return
        choice = args[1] if len(args) > 1 else ""
        if not choice:
            await safe_reply(msg, "Используй: <code>/un vote yes</code>, <code>/un vote no</code> или <code>/un vote abstain</code>")
            return
        vid = int(args[2]) if len(args) > 2 and args[2].isdigit() else int(vote["id"])
        updated, err = await db.arun(un.set_vote, vid, iso, choice)
        if err:
            await safe_reply(msg, "❌ " + err)
            return
        await safe_reply(msg, f"🗳 Голос <b>{esc(ISO_RU.get(iso, iso))}</b> учтён: "
                              f"<b>{ {'yes':'за','no':'против','abstain':'воздержался'}.get(updated['votes'].get(iso), choice) }</b>\n\n"
                              + un.panel_text(iso), reply_markup=un.vote_keyboard(updated))
        return
    if sub in ("appeal", "обратиться", "помощь", "помогите"):
        if not iso:
            await safe_reply(msg, "🏳️ Сначала выбери страну: <code>/mycountry Россия</code>")
            return
        against = next(iter(find_countries(" ".join(args[1:]))), "") if len(args) > 1 else ""
        vote = await un.appeal(context.bot, iso, against, "condemn",
                               "Страна просит ООН отреагировать на угрозу, давление или агрессию.")
        if not vote:
            await safe_reply(msg, "🇺🇳 ООН сейчас не работает или уже есть свежее голосование по этой стране.")
            return
        await safe_reply(msg, f"🇺🇳 Обращение принято. Голосование <b>#{vote['id']}</b> открыто.\n\n" + un.panel_text(iso))
        return
    await safe_reply(msg, un.panel_text(iso), reply_markup=un.panel_keyboard(un.latest_open()))


async def economy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/economy — панель экономики своей страны; /economy start 2000 — база World Bank (админ)."""
    import economy
    msg, user = update.effective_message, update.effective_user
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("start", "base", "база", "anchor", "статус", "status"):
        if not is_staff(user.id):
            await safe_reply(msg, "❌ Менять базу экономики может только админ/владелец.")
            return
        if sub in ("статус", "status") or len(args) < 2:
            await safe_reply(msg, economy.status_text())
            return
        if not args[1].isdigit() or not 1917 <= int(args[1]) <= 2100:
            await safe_reply(msg, "Используй: <code>/economy start 1917</code> (год от 1917 до 2100).")
            return
        year = int(args[1])
        await db.arun(db.set_setting, "econ_start_year", str(year))
        economy.invalidate()
        await safe_reply(msg, f"🏛 Стартовая база РП-экономики: <b>{year}</b>.\n"
                              "Для 1917–1959 используется историческая база-оценка, с 1960 — World Bank; "
                              "дальше ВВП/население/армия/бюджет/долг живут по событиям, решениям и войнам.\n\n"
                              + economy.status_text())
        return
    text, markup = await ui.economy_screen(user)
    await safe_reply(msg, text, reply_markup=markup)


async def mycountry_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    text = " ".join(context.args or [])
    if text.strip().lower() in ("leave", "quit", "exit", "выйти", "покинуть", "нет", "сброс", "reset"):
        q_text, q_markup = ui.leavecountry_screen(user)
        await safe_reply(msg, q_text, reply_markup=q_markup)
        return
    if not text:
        mine = world.mycountry(user.id)
        if not mine:
            await safe_reply(msg, "🏳️ Страна не задана. Пример: <code>/mycountry Россия</code>")
            return
        card, markup = await ui.country_screen(user)
        await safe_reply(msg, card, reply_markup=markup)
        return
    isos = find_countries(text)
    if not isos:
        await safe_reply(msg, "❌ Не нашёл такую страну в списке.\n"
                              "<i>Хочешь не страну, а организацию? <code>/myorg Название</code></i>")
        return
    await db.arun(world.set_mycountry, user.id, isos[0])
    await players.touch(user, force=True)
    card, markup = await ui.country_screen(user)
    await safe_reply(msg, f"✅ Твоя страна: <b>{esc(ISO_RU.get(isos[0], isos[0]))}</b>\n\n{card}",
                     reply_markup=markup)


async def leavecountry_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Выйти из страны/организации/персонажа и выбрать другую роль."""
    msg, user = update.effective_message, update.effective_user
    q_text, q_markup = ui.leavecountry_screen(user)
    await safe_reply(msg, q_text, reply_markup=q_markup)


@staff_only
async def security_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    text = " ".join(context.args or [])
    isos = find_countries(text)
    if not isos:
        await safe_reply(msg, "Используй: <code>/security Россия 80</code> (0–100, по умолчанию 50)")
        return
    m = re.search(r"\b(\d{1,3})\b", text)
    name = esc(ISO_RU.get(isos[0], isos[0]))
    if not m:
        await safe_reply(msg, f"🛡 Защита страны <b>{name}</b>: {world.security(isos[0])}/100")
        return
    await db.arun(world.set_security, isos[0], int(m.group(1)))
    await safe_reply(msg, f"🛡 Защита страны <b>{name}</b> теперь {world.security(isos[0])}/100")


@staff_only
async def event_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    text = " ".join(context.args or []).lower()
    kind = next((v for k, v in ALIASES.items() if k in text), None)
    isos = find_countries(text)
    if not world_target()[0]:
        await safe_reply(msg, "❌ Сначала разработчик должен задать тему мировых новостей: <code>/saveworld</code> в нужной теме.")
        return
    status = await safe_reply(msg, "⏳ <i>Генерирую событие…</i>")
    r = await create_event(context.bot, kind, isos)
    if r:
        await safe_reply(msg, f"✅ Опубликовано: <b>{esc(r['head'])}</b>")
    else:
        await safe_reply(msg, "❌ Не получилось (нейросеть не ответила). Проверь ключи и лимиты Groq.")
    try:
        await status.delete()
    except Exception:
        pass


@staff_only
async def ops_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text, markup = await ui.ops_log_screen()
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def action_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    text = " ".join(context.args or []).strip()
    if len(text) < 8:
        await safe_reply(msg, "Используй: <code>/action усилил охрану президента</code>\n"
                              "Опиши словами, что делает твоя страна — нейросеть-ГМ сама оценит эффект.")
        return
    iso = world.mycountry(user.id)
    if not iso:
        await safe_reply(msg, "🏳️ Сначала задай свою страну: <code>/mycountry Россия</code>")
        return
    staff = is_staff(user.id)
    wait = _act_cd.hit(user.id, C.ACTION_COOLDOWN_STAFF if staff else C.ACTION_COOLDOWN_PLAYER)
    if wait:
        await safe_reply(msg, f"⏳ ГМ ещё занят. Подожди {int(wait) + 1} с.")
        return
    limit = C.ACTION_LIMIT_STAFF if staff else C.ACTION_LIMIT_PLAYER
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if await db.arun(db.get_usage, user.id, today, "act") >= limit:
        _act_cd.reset(user.id)
        await safe_reply(msg, f"⏳ Лимит решений на сегодня исчерпан ({limit}/{limit}).")
        return
    status = await safe_reply(msg, "⚖️ <i>ГМ рассматривает решение…</i>")
    try:
        report, ok = await actions.run_action(context.bot, user, iso, text[:500], msg.chat.id, thread_id_of(msg))
    except Exception:
        _act_cd.reset(user.id)
        raise
    if ok:
        await db.arun(db.inc_usage, user.id, today, "act")
    else:
        _act_cd.reset(user.id)
    await safe_reply(msg, report)
    try:
        await status.delete()
    except Exception:
        pass


ORDER_PROMPT = {
    "terror": ("💣 <b>Теракт</b>\n\nОпиши операцию <b>своими словами</b>, одним сообщением: что и где задумано, "
               "кто исполнители, чем располагаете, от лица какой страны действуешь. Формат не важен.\n"
               "ИИ-ГМ сам поймёт весь план и оценит его: 🟢 хороший · 🟡 средний · 🔴 слабый. "
               "Чем лучше проработан план, тем выше шанс.\n<i>Жду твоё сообщение (10 минут).</i>"),
    "assassination": ("🎯 <b>Покушение</b>\n\nОпиши операцию <b>своими словами</b>, одним сообщением: на кого, "
                      "где, как задумано, чем располагаете, от лица какой страны действуешь. Формат не важен.\n"
                      "ИИ-ГМ сам поймёт весь план и оценит его: 🟢 хороший · 🟡 средний · 🔴 слабый. "
                      "Чем лучше проработан план, тем выше шанс.\n"
                      "Учитывается сила страны цели и заказчика: устранить монарха или главу сильного государства "
                      "крайне сложно.\n<i>Жду твоё сообщение (10 минут).</i>"),
}


async def _start_order(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: str):
    """Команда /terror или /op: с текстом — сразу в работу, без текста — ждём описание следующим сообщением."""
    msg = update.effective_message
    if mode in ("terror", "spy") and msg.chat.type != "private":
        await safe_reply(msg, "🔒 Такие заказы принимаются только в <b>личке</b> с ботом — напиши мне туда.")
        return
    text = " ".join(context.args or []).strip()
    if text:
        await order_from_text(update, context, mode, text)
    elif msg.chat.type == "private":
        context.user_data["pending_order"] = (mode, time.time(), "")
        await safe_reply(msg, ORDER_PROMPT[mode])
    else:
        await safe_reply(msg, "✍️ Напиши <code>/op</code> мне в <b>личку</b> и опиши операцию своими словами "
                              "(или сразу в чате: <code>/op текст</code>).")


async def order_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: str, text: str):
    """Описание операции получено (аргументом команды или следующим сообщением)."""
    msg, user = update.effective_message, update.effective_user
    blk = persons.block_text(user.id)
    if blk:
        await safe_reply(msg, blk)
        return
    if mode == "spy":
        await _spy_from_text(update, context, text)
        return
    terror = mode == "terror"
    if terror and not world_target()[0]:
        await safe_reply(msg, "❌ Тема мировых новостей не задана (разработчик: <code>/saveworld</code> в нужной теме).")
        return
    no_limit = is_developer(user.id)
    staff = is_staff(user.id)
    kind = "terror" if terror else "op"
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if not no_limit:
        cd = (C.TERROR_COOLDOWN_STAFF if staff else C.TERROR_COOLDOWN_PLAYER) if terror \
            else (C.OP_COOLDOWN_STAFF if staff else C.OP_COOLDOWN_PLAYER)
        wait = _op_cd.hit((user.id, kind), cd)
        if wait:
            await safe_reply(msg, f"⏳ Агенты ещё не вернулись. Подожди {int(wait) // 60 + 1} мин.")
            return
        limit = C.ATTACK_LIMIT_DAILY
        used = await _attack_used(user.id, today)
        if limit and used >= limit:
            _op_cd.reset((user.id, kind))
            await safe_reply(msg, f"⏳ Лимит терактов и покушений на сегодня исчерпан ({used}/{limit}).\n"
                                  "<i>Он общий для /terror и /op. Лимит не ставится только разработчику.</i>")
            return

    status = await safe_reply(msg, "🕵️ <i>ГМ изучает план…</i>")
    try:
        spec, err = await opsai.parse_order(mode, text[:1800], world.mycountry(user.id))
        if err:                                    # уточняем и ждём дополнение — всё сказанное сохраняется
            _op_cd.reset((user.id, kind))
            if msg.chat.type == "private":
                context.user_data["pending_order"] = (mode, time.time(), text[:1800])
            await safe_reply(msg, f"❓ {esc(err)}.\nДопиши недостающее одним сообщением — я учту всё сказанное.")
            return
        report = await opsai.execute_attack(context.bot, user, spec, msg.chat.id, thread_id_of(msg))
    except Exception:
        _op_cd.reset((user.id, kind))
        raise
    finally:
        try:
            await status.delete()
        except Exception:
            pass
    if not no_limit:
        await db.arun(db.inc_usage, user.id, today, "attack")

    if msg.chat.type == "private":
        await safe_reply(msg, report)
        return
    try:
        await context.bot.send_message(user.id, report, parse_mode="HTML")
        await safe_reply(msg, "🕵️ Операция завершена. Отчёт отправлен тебе в личку, итог — в мировых новостях.")
    except Exception:
        await safe_reply(msg, report + "\n\n<i>(Напиши боту в личку /start — тогда отчёты приходят лично.)</i>")


async def op_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _start_order(update, context, "assassination")


async def terror_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _start_order(update, context, "terror")


# ---------------- войны ----------------

def _war_persist(a, b, start, year, t):
    ok = world.add_war(a, b) if start else world.end_war(a, b)
    if ok:
        na, nb = ISO_RU.get(a, a), ISO_RU.get(b, b)
        text = f"Идёт война между {na} и {nb}." if start else f"Война между {na} и {nb} завершена, заключён мир."
        db.add_fact(f"world_{na.lower()}", text, 0, "rp_war", year)
        world.save_tension(t)
        try:
            import economy
            economy.invalidate()
        except Exception:
            pass
    return ok


async def _war_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE, start: bool):
    from events import publish
    from rptime import get_rp_datetime
    msg = update.effective_message
    isos = find_countries(" ".join(context.args or []))
    if len(isos) < 2:
        await safe_reply(msg, f"Используй: <code>/{'war' if start else 'peace'} Россия Украина</code>")
        return
    a, b = isos[0], isos[1]
    rp = get_rp_datetime()
    async with world.state_lock:
        t = world.tension()
        world.bump(t, a, 15 if start else -20)
        world.bump(t, b, 15 if start else -20)
        ok = await db.arun(_war_persist, a, b, start, rp.get("year"), t)
    na, nb = esc(ISO_RU.get(a, a)), esc(ISO_RU.get(b, b))
    if not ok:
        await safe_reply(msg, "ℹ️ Такая война уже идёт." if start else "ℹ️ Между этими странами войны нет.")
        return
    title = "⚔️ Война" if start else "🕊 Мир"
    text = (f"Между странами {na} и {nb} началась война. Вероятность терактов, диверсий и протестов растёт."
            if start else f"Война между {na} и {nb} завершена.")
    await publish(context.bot, f"🎭 <b>РП-СОБЫТИЕ · {title}</b>\n📍 {na} ↔ {nb}\n\n{text}")
    await safe_reply(msg, f"✅ {title}: {na} ↔ {nb}")


@staff_only
async def war_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _war_toggle(update, context, True)


@staff_only
async def peace_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await _war_toggle(update, context, False)


async def wars_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    w = world.wars()

    def _nm(iso):
        try:
            import civilwars
            if civilwars.is_rebel(iso):
                return civilwars.side_name(iso)
        except Exception:
            pass
        return ISO_RU.get(iso, iso)

    text = ("⚔️ <b>ВОЙНЫ</b>\n\n" + "\n".join(f"• {esc(_nm(a))} ↔ {esc(_nm(b))}" for a, b in w)
            if w else "🕊 Сейчас никто ни с кем не воюет.")
    await safe_reply(update.effective_message, text)


@staff_only
async def addcountry_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    import worldbank as wb
    msg = update.effective_message
    name = " ".join(context.args or []).strip()
    if len(name) < 3:
        await safe_reply(msg, "Используй: <code>/addcountry Новороссия</code> — бот запомнит новую страну "
                              "(для событий, операций, войн, сравнений).")
        return
    if find_countries(name):
        await safe_reply(msg, "ℹ️ Такая страна уже есть в списке.")
        return
    wb.register_country(name)
    await db.arun(db.set_setting, "custom_countries", json.dumps(wb.custom_countries()))
    await safe_reply(msg, f"✅ Страна <b>{esc(name)}</b> добавлена. Бот будет учитывать её везде.")


async def _reply_target(msg):
    """Что откатываем, если «откат» написан ОТВЕТОМ на сообщение: новость бота ('e') или пост игрока ('p'). None — не нашли."""
    r = msg.reply_to_message
    txt = (r.text or r.caption or "") if r else ""
    if not txt:
        return None
    norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
    if r.from_user and r.from_user.is_bot:                   # опубликованная новость мира
        nt = norm(txt)
        for ev in await db.arun(db.get_world_events, 300, 0, None):
            head, _, body = ev["text"].partition("\n")
            if head.strip() and norm(head) in nt and (not body.strip() or norm(body)[:60] in nt):
                return "e", ev["id"]
        return None
    from textutils import parse_fact_line                    # пост игрока «#тег текст (год)»
    parsed = parse_fact_line(txt)
    if not parsed or not r.from_user:
        return None
    fact_text = parsed[1].strip()
    for f in await db.arun(db.get_fact_log, 300, 0, r.from_user.id):
        if f["text"] == fact_text:
            return "p", f["id"]
    return None


async def rollback_by_reply(update: Update) -> bool:
    """«Откат» ответом на пост: находим его в базе и спрашиваем «откатить? да/нет» (дальше ещё одно подтверждение)."""
    msg = update.effective_message
    if not msg.reply_to_message:
        return False
    found = await _reply_target(msg)
    if not found:
        await safe_reply(msg, "❌ Не нашёл этот пост в базе. Ответь «откат» на новость бота или на пост игрока с #тегом.")
        return True
    text, markup = await ui.rq_screen(found[0], found[1], 1)
    await safe_reply(msg, text, reply_markup=markup)
    return True


@staff_only
async def rollback_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if await rollback_by_reply(update):                      # «откат» в ответ на пост
        return
    text, markup = await ui.rollback_screen(0)
    await safe_reply(update.effective_message, text, reply_markup=markup)


@staff_only
async def strict_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/strict add|del @ник|ID (или ответом) — особые личности с усиленным фильтром НРП; /strict list — список."""
    from auth import set_strict, strict_ids
    msg = update.effective_message
    args = context.args or []
    sub = args[0].lower() if args else "list"
    if sub in ("list", "список", ""):
        ids = sorted(strict_ids())
        await safe_reply(msg, ("🛡 <b>Усиленный фильтр НРП</b>\n" + "\n".join(f"• <code>{i}</code>" for i in ids)) if ids else
                         "🛡 Усиленный фильтр НРП пока ни для кого не включён.\n<i>Добавить: /strict add @ник (или ответом на сообщение)</i>")
        return
    if sub not in ("add", "del", "добавить", "убрать", "удалить"):
        await safe_reply(msg, "Используй: <code>/strict add @ник</code>, <code>/strict del @ник</code> или <code>/strict list</code>")
        return
    target = None
    if msg.reply_to_message and msg.reply_to_message.from_user:
        target = msg.reply_to_message.from_user.id
    elif len(args) > 1:
        a = args[1]
        target = int(a) if a.lstrip("-").isdigit() else await db.arun(db.find_author_id, a)
    if not target:
        await safe_reply(msg, "❌ Не нашёл игрока. Укажи ID, @ник (он должен был писать посты) или ответь на его сообщение.")
        return
    if is_owner(target):
        await safe_reply(msg, "⛔ Владельцу/разработчику фильтр НРП не меняется.")
        return
    on = sub in ("add", "добавить")
    changed = await db.arun(set_strict, target, on)
    await safe_reply(msg, (f"🛡 Для <code>{target}</code> включена усиленная проверка НРП: проверяются все его факты, "
                           "а NRP-посты не остаются в базе." if on else f"✅ С <code>{target}</code> усиленная проверка снята.")
                     + ("" if changed else "\n<i>Так уже было.</i>"))


async def otvet_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/otvet Страна или актор (компания, лаборатория, учёные...) — ответ на обращение (решает ИИ-ГМ, ответ запоминается)."""
    from ultimatum import answer_ultimatum
    await answer_ultimatum(update, context, update.effective_message.text or "")


@staff_only
async def autosecret_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/autosecret on|off — автосекретность: ИИ прячет «секретные» новости и удаляет сообщение. По умолчанию выключено."""
    msg = update.effective_message
    arg = (context.args[0].lower() if context.args else "")
    if arg in ("on", "вкл", "1"):
        await db.arun(db.set_setting, "auto_secret", "on")
    elif arg in ("off", "выкл", "0"):
        await db.arun(db.set_setting, "auto_secret", "off")
    on = db.get_setting("auto_secret", "off") == "on"
    await safe_reply(msg, "🔒 Автосекретность: <b>включена</b> — ИИ прячет секретные новости и удаляет сообщение." if on else
                     "🔓 Автосекретность: <b>выключена</b> — новости остаются в базе и в чате, ничего не удаляется.\n"
                     "<i>Включить: /autosecret on</i>")


@staff_only
async def rollbackpost_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """/rollbackpost — откат постов игроков; /rollbackpost @ник или ID — только посты этого игрока."""
    if await rollback_by_reply(update):                      # в ответ на пост — откат именно его
        return
    author_id = None
    if context.args:
        arg = context.args[0]
        author_id = int(arg) if arg.lstrip("-").isdigit() else await db.arun(db.find_author_id, arg)
        if not author_id:
            await safe_reply(update.effective_message, "ℹ️ Не нашёл такого автора среди постов.")
            return
    text, markup = await ui.post_rollback_screen(0, author_id)
    await safe_reply(update.effective_message, text, reply_markup=markup)


ORDER_PROMPT["spy"] = ("🕶 <b>Шпионаж</b>\n\nОпиши операцию <b>своими словами</b>, одним сообщением: у какой страны и что крадём "
                       "— красть чертежи и секретные новости (даже если о них не писали: ИИ знает историю эпохи), шпионить за страной "
                       "(выяснить, что готовит), внедрять агентов в правительство и действовать через них (слив, саботаж, доступ). "
                       "Напиши, от лица какой страны, чем располагаете. Формат не важен.\n"
                       "💰 Стоимость операции списывается из бюджета твоей страны (смотри /agents или /economy). ИИ-ГМ оценит план (🟢 хороший · 🟡 средний · 🔴 слабый). Чем сильнее зашифрован секрет и крепче "
                       "контрразведка цели, тем сложнее.\n<i>Жду твоё сообщение (10 минут).</i>")


async def spy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg.chat.type != "private":
        await safe_reply(msg, "🔒 Шпионские операции — только в <b>личке</b> с ботом.")
        return
    text = " ".join(context.args or []).strip()
    if text:
        await _spy_from_text(update, context, text)
    else:
        context.user_data["pending_order"] = ("spy", time.time(), "")
        await safe_reply(msg, ORDER_PROMPT["spy"])


async def _spy_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE, text: str):
    msg, user = update.effective_message, update.effective_user
    blk = persons.block_text(user.id)
    if blk:
        await safe_reply(msg, blk)
        return
    staff = is_staff(user.id)
    wait = _op_cd.hit((user.id, "spy"), C.SPY_COOLDOWN_STAFF if staff else C.SPY_COOLDOWN_PLAYER)
    if wait:
        await safe_reply(msg, f"⏳ Агенты ещё не вернулись. Подожди {int(wait) // 60 + 1} мин.")
        return
    limit = C.SPY_LIMIT_STAFF if staff else C.SPY_LIMIT_PLAYER
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if await db.arun(db.get_usage, user.id, today, "spy") >= limit:
        _op_cd.reset((user.id, "spy"))
        await safe_reply(msg, f"⏳ Лимит шпионских операций на сегодня исчерпан ({limit}/{limit}).")
        return
    status = await safe_reply(msg, "🕶 <i>ГМ изучает план…</i>")
    try:
        spec, err = await spy.parse_spy(text[:1800], world.mycountry(user.id))
        if err:
            _op_cd.reset((user.id, "spy"))
            context.user_data["pending_order"] = ("spy", time.time(), text[:1800])
            await safe_reply(msg, f"❓ {esc(err)}.\nДопиши недостающее одним сообщением — я учту всё сказанное.")
            return
        if not staff:
            own_iso = world.mycountry(user.id)
            if own_iso:
                spec["actor"] = own_iso          # бюджет и заказчик — только своя страна
        import statebudget
        if spec.get("action") == "infiltrate" and not await db.arun(db.list_recruits, user.id):
            _op_cd.reset((user.id, "spy"))
            await safe_reply(msg, "🕴 Нет свободных агентов для внедрения. Сначала <code>/hire</code>, потом снова <code>/spy</code>.")
            return
        if spec.get("action") == "agent":
            agents = [a for a in await db.arun(db.list_agents, user.id)
                      if a["active"] and a["target"] == spec["target"]]
            if not agents:
                _op_cd.reset((user.id, "spy"))
                await safe_reply(msg, f"🕴 У тебя нет активных агентов в правительстве "
                                      f"<b>{esc(ISO_RU.get(spec['target'], spec['target']))}</b>. Сначала внедри агента.")
                return
        ok, _budget_iso, _tr, pay_err = await statebudget.pay_iso(spec["actor"], spec["budget"])
        if not ok:
            _op_cd.reset((user.id, "spy"))
            await safe_reply(msg, f"❌ {pay_err}\n<i>Шпионская операция оплачивается из бюджета страны.</i>")
            return
        spec["budget_paid"] = True
        report = await spy.execute_spy(context.bot, user, spec)
    except Exception:
        _op_cd.reset((user.id, "spy"))
        raise
    finally:
        try:
            await status.delete()
        except Exception:
            pass
    await db.arun(db.inc_usage, user.id, today, "spy")
    await safe_reply(msg, report)


async def loot_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    if msg.chat.type != "private":
        await safe_reply(msg, "🔒 Добыча показывается только в личке с ботом.")
        return
    rows = await db.arun(db.get_loot, user.id, 6)
    if not rows:
        await safe_reply(msg, "📦 У тебя пока нет добычи. Шпионаж: <code>/spy</code>")
        return
    parts = ["📦 <b>ТВОЯ ДОБЫЧА</b>"]
    for r in rows:
        parts.append(f"\n🏴 <b>{esc(ISO_RU.get(r['country'], r['country']))}</b> · {spy.KIND_RU.get(r['kind'], '')} · "
                     f"«{esc(r['title'])}»\n<blockquote>{esc(shorten(r['text'], 700))}</blockquote>")
    await safe_reply(msg, "\n".join(parts))


@staff_only
async def secrets_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    isos = find_countries(" ".join(context.args or []))
    rows = await db.arun(db.list_secrets, isos[0] if isos else None, 30)
    if not rows:
        await safe_reply(msg, "🔒 Секретов нет. Создать: <code>#франция #секрет3 текст</code> или <code>#франция #чертёж4 название: описание</code>")
        return
    lines = ["🔒 <b>СЕКРЕТЫ</b> (степень шифрования 1–5)\n"]
    lines += [f"<code>{r['id']}</code> · {esc(ISO_RU.get(r['country'], r['country']))} · {spy.KIND_RU.get(r['kind'], '')} · "
              f"ур. {r['level']} · {esc(r['title'] or '')}" for r in rows]
    lines.append("\nУдалить: <code>/delsecret id</code>")
    await safe_reply(msg, "\n".join(lines))


@staff_only
async def delsecret_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, args = update.effective_message, context.args or []
    if not args or not args[0].isdigit():
        await safe_reply(msg, "Используй: <code>/delsecret id</code> (id — в /secrets)")
        return
    ok = await db.arun(db.delete_secret, int(args[0]))
    await safe_reply(msg, "🗑 Секрет удалён." if ok else "❌ Секрет с таким id не найден.")


async def agents_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    if msg.chat.type != "private":
        await safe_reply(msg, "🔒 Список агентов — только в личке с ботом.")
        return
    rows = await db.arun(db.list_agents, user.id)
    if not rows:
        await safe_reply(msg, "🕴 У тебя нет агентов. Внедрить: <code>/spy</code> и опиши, что внедряешь агента в правительство страны.")
        return
    lines = ["🕴 <b>ТВОИ АГЕНТЫ</b>\n"]
    lines += [f"{'✅' if a['active'] else '☠️'} {esc(ISO_RU.get(a['target'], a['target']))} · {spy.RANK_RU.get(a['rank'], '')} "
              f"(уровень {a['rank']}/3){'' if a['active'] else ' — раскрыт'}" for a in rows]
    await safe_reply(msg, "\n".join(lines))


async def newsidea_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE, idea: str):
    msg = update.effective_message
    if not world_target()[0]:
        await safe_reply(msg, "❌ Тема мировых новостей не задана: разработчик должен открыть нужную тему и нажать «🌍 Эта тема = мировые» (/saveworld).")
        return
    status = await safe_reply(msg, "💡 <i>Оформляю идею в новость…</i>")
    from events import create_event
    isos = find_countries(idea)
    r = await create_event(context.bot, isos=isos[:2] if isos else None, idea=idea[:600])
    await safe_reply(msg, f"✅ Опубликовано: <b>{esc(r['head'])}</b>" if r else "❌ Не получилось (нейросеть не ответила), попробуй переформулировать.")
    try:
        await status.delete()
    except Exception:
        pass


@staff_only
async def newsidea_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    idea = " ".join(context.args or []).strip()
    if not idea:
        context.user_data["pending_news_idea"] = time.time()
        await safe_reply(update.effective_message, "💡 Напиши идею новости одним сообщением (10 минут) — бот оформит её сам, "
                                                    "подберёт вид события, страну, учтёт обстановку и эпоху.")
        return
    await newsidea_from_text(update, context, idea)


INTEL_HELP = (
    "🕵️ <b>РАЗВЕДКА</b>\n\n"
    "Вложи бюджет в разведслужбу своей страны: <code>/intel 300к</code>\n\n"
    "Чем выше уровень разведки — тем легче:\n"
    "▫️ 🗝 украсть чужие секреты и внедрить агентов (<code>/spy</code>)\n"
    "▫️ 🛡 защитить СВОИ секреты и агентов в своём правительстве от чужой разведки\n"
    "▫️ 🎯 точнее планировать операции (влияет на оценку плана)\n\n"
    "Вложения действуют с убывающей отдачей и со временем слабеют, как и другие усиления."
)


async def intel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, user = update.effective_message, update.effective_user
    iso = world.mycountry(user.id)
    text = " ".join(context.args or []).strip()
    if not text:
        if not iso:
            await safe_reply(msg, INTEL_HELP + "\n\n🏳️ Сначала задай страну: <code>/mycountry Россия</code>")
            return
        lvl = world.intel_level(iso)
        raw = world.cstate(iso)["intel"]
        await safe_reply(msg, INTEL_HELP + f"\n\n🏳️ {esc(ISO_RU.get(iso, iso))}: уровень <b>{lvl}/5</b> "
                                           f"(<code>{'▰' * lvl}{'▱' * (5 - lvl)}</code>, {raw:.0f}/30)")
        return
    if not iso:
        await safe_reply(msg, "🏳️ Сначала задай страну: <code>/mycountry Россия</code>")
        return
    budget = ops.parse_budget(text)
    if not budget or budget < 1000:
        await safe_reply(msg, "❌ Укажи бюджет, например: <code>/intel 300к</code>")
        return
    budget = min(budget, 50_000_000)
    staff = is_staff(user.id)
    wait = _intel_cd.hit(user.id, C.INTEL_COOLDOWN_STAFF if staff else C.INTEL_COOLDOWN_PLAYER)
    if wait:
        await safe_reply(msg, f"⏳ Разведка уже работает над прошлым вложением. Подожди {int(wait) + 1} с.")
        return
    limit = C.INTEL_LIMIT_STAFF if staff else C.INTEL_LIMIT_PLAYER
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if await db.arun(db.get_usage, user.id, today, "intel") >= limit:
        _intel_cd.reset(user.id)
        await safe_reply(msg, f"⏳ Лимит вложений в разведку на сегодня исчерпан ({limit}/{limit}).")
        return

    bf = min(1.0, math.log10(budget / 1e4 + 1) / 2.2)   # 1 000$ → почти 0, 1 млн$ → близко к максимуму
    delta = 1 + 9 * bf
    before = world.intel_level(iso)
    async with world.state_lock:
        st = world.cstate(iso)
        applied = world.apply_action(st, {"intel": delta})
        await db.arun(world.save_cstate, iso, st)
    await db.arun(db.inc_usage, user.id, today, "intel")
    after = world.intel_level(iso)
    level_line = f"\n🎉 <b>Новый уровень разведки: {after}/5!</b>" if after > before else ""
    await safe_reply(msg, f"🕵️ <b>Вложено ${budget:,} в разведку {esc(ISO_RU.get(iso, iso))}.</b>\n"
                          f"Прирост: {applied.get('intel', 0):+.1f} → <b>{st['intel']:.1f}</b>/30 "
                          f"(уровень {after}/5){level_line}")


@staff_only
async def treasury_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    import finance
    msg = update.effective_message
    text = " ".join(context.args or [])
    isos = find_countries(text)
    if not isos:
        await safe_reply(msg, "Используй: <code>/treasury Россия</code> (посмотреть) или "
                              "<code>/treasury Россия 50млн</code> (задать бюджет разведки вручную)")
        return
    iso = isos[0]
    budget = ops.parse_budget(text)
    name = esc(ISO_RU.get(iso, iso))
    if not budget:
        tr = await finance.treasury(iso)
        await safe_reply(msg, f"💰 Бюджет <b>{name}</b>: <code>${tr['cur']:,.0f}</code> / {tr['base']:,.0f}".replace(",", " ")
                              + "\n<i>Это бюджет страны для разведки: из него платят за агентов, обучение, штаб и шпионские операции.</i>")
        return
    await db.arun(db.set_setting, f"budget_manual_{iso}", "1")
    await db.arun(world.set_treasury, iso, budget)
    await safe_reply(msg, f"💰 Бюджет <b>{name}</b> установлен вручную: <code>${budget:,.0f}</code>".replace(",", " "))

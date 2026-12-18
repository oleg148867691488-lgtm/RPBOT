"""
BOT.PY — точка входа РП-бота.
Запуск: python bot.py   (Flask поднимается рядом для health-check на Render)

Что нового по сравнению со старой версией:
- concurrent_updates=True: бот обрабатывает сообщения параллельно. Раньше одно долгое обращение
  к нейросети (до 2 минут) вешало бота для ВСЕХ пользователей.
- Инициализация БД при старте с повторами, а не при импорте с «проглоченной» ошибкой.
- Keep-alive для бесплатного Render, меню команд, уведомление владельца о серьёзных ошибках.
"""

import asyncio
import logging
import os
import time
from threading import Thread

from flask import Flask
from telegram import BotCommand, Update
from telegram.error import Conflict, NetworkError
from telegram.ext import (
    Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler, ContextTypes, MessageHandler, TypeHandler, filters,
)

import commands as cmd
import config as C
import themes
import donorperks
import autonews
import countryreply
import database as db
import events
import agency
import access
import adminpanel
import civilwars
import guarantees
import agencyui
import ownerpanel
import peace
import anketa
import blocs
import warsim
import persons
import players
import history
import wikiphoto
import referendum
import aiwars
import currencies
import finance
import gamecmds as gc
import ui
import un
import nuclear
import experiments
import societyui
import space
import ships
import tanks
import wars
import worldbank
from handlers import handle_media, handle_message, verdict_command
from netclient import close_client, get_client

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
log = logging.getLogger("rpbot")


# =====================================================================
# FLASK (health check)
# =====================================================================

web = Flask(__name__)


@web.route("/")
@web.route("/health")
def health():
    return "✅ RP Bot жив и здоров!", 200


def run_web():
    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    web.run(host="0.0.0.0", port=int(os.environ.get("PORT", "10000")))


# =====================================================================
# ФОНОВЫЕ ЗАДАЧИ И ЗАПУСК
# =====================================================================

async def keepalive():
    """Раз в 10 минут пингует собственный URL, чтобы бесплатный Render не засыпал."""
    while True:
        await asyncio.sleep(600)
        try:
            await get_client().get(C.KEEPALIVE_URL, timeout=15)
        except Exception as e:
            log.debug("keepalive: %s", type(e).__name__)


async def post_init(app: Application):
    last_err = None
    for attempt in range(1, 4):
        try:
            await db.arun(db.init_db)
            last_err = None
            break
        except Exception as e:
            last_err = e
            log.error("Не удалось инициализировать БД (попытка %d/3): %s", attempt, e)
            await asyncio.sleep(3 * attempt)
    if last_err:
        raise RuntimeError("База данных недоступна — запуск остановлен") from last_err

    worldbank.load_custom(db.get_setting("custom_countries"))
    players.load_orgs()                                                  # точные названия организаций игроков
    persons.load()                                                       # и имён персонажей
    import geo
    geo.load_dynamic(db.get_setting("geo_custom"))                       # новые государства после референдумов
    try:
        civilwars.sync_labels()                                          # подписи повстанцев из активных гражданских войн
    except Exception:
        log.exception("Не удалось загрузить подписи гражданских войн")
    try:
        import histallies
        await db.arun(histallies.tick)                                   # союзы и блоки — по году РП
    except Exception:
        log.exception("Не удалось синхронизировать исторические союзы при запуске")
    await app.bot.set_my_commands([
        BotCommand("menu", "Главное меню"),
        BotCommand("help", "Помощь"),
        BotCommand("theme", "Темы оформления"),
        BotCommand("notify", "Уведомления об упоминаниях (донат)"),
        BotCommand("mentions", "Архив упоминаний (донат)"),
        BotCommand("autonews", "Автоновости про свою страну (донатерам от $7)"),
        BotCommand("verdict", "Вердикт по ситуации"),
        BotCommand("otvet", "Ответ страны на любое обращение"),
        BotCommand("autoreply", "Автоответы свободных стран на посты"),
        BotCommand("info", "Сводка по стране"),
        BotCommand("top", "Топ стран"),
        BotCommand("occupied", "Занятые страны: кто ими управляет"),
        BotCommand("newcountries", "Новые и сгенерированные страны"),
        BotCommand("vs", "Сравнить две страны"),
        BotCommand("news", "Мировые новости"),
        BotCommand("market", "Биржа"),
        BotCommand("economy", "Экономика страны и рейтинги"),
        BotCommand("resource", "Ресурсы, цены и месторождения"),
        BotCommand("project", "Оценка стоимости и срока проекта"),
        BotCommand("un", "ООН: голосования, резолюции и панель"),
        BotCommand("nuclear", "Ядерный проект и арсенал"),
        BotCommand("nukecode", "Подтвердить запуск кодом из лички"),
        BotCommand("experiments", "Экспериментальные проекты страны"),
        BotCommand("space", "Космические проекты и спутники"),
        BotCommand("ships", "Флот: постройка и модернизация кораблей"),
        BotCommand("tanks", "Танковые проекты и национальные школы"),
        BotCommand("laws", "Политика, идеология и бюджет страны"),
        BotCommand("op", "Тайная операция"),
        BotCommand("spy", "Шпионаж: кража секретов"),
        BotCommand("intel", "Прокачать разведку страны"),
        BotCommand("divert", "Вывести деньги через агента"),
        BotCommand("launder", "Отмыть деньги"),
        BotCommand("funds", "Твои счета"),
        BotCommand("hire", "Нанять агента"),
        BotCommand("hq", "Штаб агентства"),
        BotCommand("war", "Войны: ходы и меню"),
        BotCommand("war_verdict", "Вердикт по войне"),
        BotCommand("cwar", "Гражданские войны: меню и создание"),
        BotCommand("csupport", "Поддержать сторону в гражданской войне"),
        BotCommand("action", "Решение своей страны"),
        BotCommand("timeline", "Хроника страны/темы"),
        BotCommand("year", "Дата в РП"),
        BotCommand("myorg", "Создать организацию / вступить"),
        BotCommand("myperson", "Играть за человека-персонажа"),
        BotCommand("do", "Действие персонажа (есть кнопки-идеи)"),
        BotCommand("skills", "Навыки персонажа"),
        BotCommand("learn", "Прокачать навык за деньги"),
        BotCommand("me", "Карточка персонажа"),
        BotCommand("bloc", "Военные блоки: НАТО и др., вступление"),
        BotCommand("card", "Карточка страны/организации (анкета)"),
        BotCommand("myid", "Мой ID"),
    ])
    if C.KEEPALIVE_URL:
        app.bot_data["keepalive_task"] = asyncio.create_task(keepalive())
        log.info("Keep-alive включён: %s", C.KEEPALIVE_URL)
    app.bot_data["events_task"] = asyncio.create_task(events.scheduler(app.bot))
    app.bot_data["donation_task"] = asyncio.create_task(themes.donation_scheduler(app.bot))
    app.bot_data["autonews_task"] = asyncio.create_task(autonews.scheduler(app.bot))
    try:
        moved = await db.arun(themes.backfill_donor_totals)
        if moved:
            log.info("Учтены старые донаты для уровней: %d перевод(ов)", moved)
    except Exception:
        log.exception("Не удалось досчитать старые суммы донатов")
    if C.DONATION_TON_ADDRESS:
        log.info("Автопроверка донатов TON: %s (интервал %s с, вкл=%s)",
                 C.DONATION_TON_ADDRESS, C.DONATION_POLL_SEC, C.DONATION_AUTOCHECK)
    me = await app.bot.get_me()
    log.info("✅ RP Bot запущен как @%s", me.username)


async def post_shutdown(app: Application):
    for name in ("keepalive_task", "events_task", "donation_task", "autonews_task"):
        task = app.bot_data.get(name)
        if task:
            task.cancel()
    await close_client()
    await db.arun(db.close_conn)


_last_notify = 0.0


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    global _last_notify
    err = context.error
    if isinstance(err, Conflict):
        log.error("Conflict: запущено два экземпляра бота с одним токеном!")
        return
    if isinstance(err, NetworkError):  # включает TimedOut — временные сетевые сбои
        log.warning("Сетевая ошибка Telegram: %s", err)
        return
    log.error("Необработанная ошибка", exc_info=err)

    if isinstance(update, Update) and update.effective_message and update.effective_chat:
        text = update.effective_message.text or ""
        if update.effective_chat.type == "private" or text.startswith("/"):
            try:
                await update.effective_message.reply_text("⚠️ Что-то пошло не так. Попробуй ещё раз чуть позже.")
            except Exception:
                pass

    notify = sorted(C.DEVELOPER_IDS)[:1]
    if notify and time.time() - _last_notify > 300:
        _last_notify = time.time()
        try:
            await context.bot.send_message(notify[0], f"⚠️ Ошибка бота:\n{type(err).__name__}: {str(err)[:400]}")
        except Exception:
            pass


def main():
    if not C.BOT_TOKEN:
        log.error("❌ BOT_TOKEN не задан в переменных окружения!")
        return

    Thread(target=run_web, daemon=True).start()
    log.info("✅ Flask запущен на порту %s", os.environ.get("PORT", "10000"))

    app = (
        Application.builder()
        .token(C.BOT_TOKEN)
        .concurrent_updates(True)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    # --- Публичные ---
    app.add_handler(CommandHandler(["start", "menu"], ui.menu_command))
    app.add_handler(CommandHandler("help", cmd.help_command))
    app.add_handler(CommandHandler("timeline", ui.timeline_command))
    app.add_handler(CommandHandler("vs", ui.vs_command))
    app.add_handler(CommandHandler(["occupied", "busycountries"], ui.occupied_command))
    app.add_handler(CommandHandler(["newcountries", "newstates"], ui.new_countries_command))
    app.add_handler(CommandHandler("op", gc.op_command))
    app.add_handler(CommandHandler(["action", "do"], gc.action_command))
    app.add_handler(CommandHandler("terror", gc.terror_command))
    app.add_handler(CommandHandler("war", wars.war_command))
    app.add_handler(CommandHandler("war_verdict", wars.verdict_command))
    app.add_handler(CommandHandler("cwar", civilwars.cwar_command))
    app.add_handler(CommandHandler("csupport", civilwars.csupport_command))
    app.add_handler(CommandHandler("spy", gc.spy_command))
    app.add_handler(CommandHandler("loot", gc.loot_command))
    app.add_handler(CommandHandler(["agents", "agency"], agencyui.agents_ui_command))      # агентство с кнопками
    app.add_handler(CommandHandler("hire", agency.hire_command))
    app.add_handler(CommandHandler("train", agency.train_command))
    app.add_handler(CommandHandler("hq", agency.hq_command))
    app.add_handler(CommandHandler("fire", agency.fire_command))
    app.add_handler(CommandHandler("givefunds", agency.givefunds_command))
    app.add_handler(CommandHandler("intel", gc.intel_command))
    app.add_handler(CommandHandler("divert", finance.divert_command))
    app.add_handler(CommandHandler("launder", finance.launder_command))
    app.add_handler(CommandHandler("funds", finance.funds_command))
    app.add_handler(CommandHandler("compromise", finance.compromise_command))
    app.add_handler(CommandHandler("agent", finance.agent_manage_command))
    app.add_handler(CommandHandler("treasury", gc.treasury_command))
    app.add_handler(CommandHandler("secrets", gc.secrets_command))
    app.add_handler(CommandHandler("delsecret", gc.delsecret_command))
    app.add_handler(CommandHandler("peace", gc.peace_command))
    app.add_handler(CommandHandler("wars", gc.wars_command))
    app.add_handler(CommandHandler("addcountry", gc.addcountry_command))
    app.add_handler(CommandHandler(["rollback", "otkat"], gc.rollback_command))
    app.add_handler(CommandHandler(["rollbackpost", "otkatpost"], gc.rollbackpost_command))
    app.add_handler(CommandHandler("autosecret", gc.autosecret_command))
    app.add_handler(TypeHandler(Update, access.gate), group=-1)                       # сначала проверка: бан, флуд, мут/членство в группе
    app.add_handler(ChatMemberHandler(access.on_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    app.add_handler(ChatMemberHandler(access.on_chat_member, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(CommandHandler("ban", access.ban_command))
    app.add_handler(CommandHandler("unban", access.unban_command))
    app.add_handler(CommandHandler("access", access.access_command))
    app.add_handler(CommandHandler("allowchat", access.allowchat_command))
    app.add_handler(CommandHandler("denychat", access.denychat_command))
    app.add_handler(CommandHandler("history", history.history_command))
    app.add_handler(CommandHandler("wikitest", wikiphoto.wikitest_command))
    app.add_handler(CommandHandler("photos", wikiphoto.photos_command))
    app.add_handler(CommandHandler("warloss", warsim.warloss_command))
    app.add_handler(CommandHandler("bloc", blocs.bloc_command))
    app.add_handler(CommandHandler("strict", gc.strict_command))
    app.add_handler(CommandHandler("aiwar", aiwars.aiwar_command))
    app.add_handler(CommandHandler("reach", aiwars.reach_command))
    app.add_handler(CommandHandler("alliance", aiwars.alliance_command))
    app.add_handler(CommandHandler("unalliance", aiwars.unalliance_command))
    app.add_handler(CommandHandler("alliances", aiwars.alliances_command))
    app.add_handler(CommandHandler("vassal", aiwars.vassal_command))
    app.add_handler(CommandHandler("referendum", referendum.referendum_command))
    app.add_handler(CommandHandler("unvassal", aiwars.unvassal_command))
    app.add_handler(CommandHandler("vassals", aiwars.vassals_command))
    app.add_handler(CommandHandler("annex", aiwars.annex_command))
    app.add_handler(CommandHandler("unannex", aiwars.unannex_command))
    app.add_handler(CommandHandler(["newcurrency", "newvaluta"], currencies.newcurrency_command))
    app.add_handler(CommandHandler("goldreserve", currencies.goldreserve_command))
    app.add_handler(CommandHandler("delcurrency", currencies.delcurrency_command))
    app.add_handler(CommandHandler(["currency", "valuty"], currencies.currency_command))
    app.add_handler(CommandHandler(["otvet", "ultimatum"], gc.otvet_command))
    app.add_handler(CommandHandler("autoreply", countryreply.autoreply_command))
    app.add_handler(CommandHandler("news", gc.news_command))
    app.add_handler(CommandHandler("market", gc.market_command))
    app.add_handler(CommandHandler("tension", gc.tension_command))
    app.add_handler(CommandHandler(["economy", "budget", "ekonomika"], gc.economy_command))
    app.add_handler(CommandHandler(["resource", "resources"], gc.resource_command))
    app.add_handler(CommandHandler(["project", "proekt"], gc.project_command))
    app.add_handler(CommandHandler(["un", "oon"], gc.un_command))
    app.add_handler(CommandHandler(["nuclear", "nuke"], nuclear.nuclear_command))
    app.add_handler(CommandHandler("nukecode", nuclear.code_command))
    app.add_handler(CommandHandler(["experiments", "experimental", "exp", "projects"], experiments.command))
    app.add_handler(CommandHandler(["space", "cosmos", "satellite", "satellites", "kosmos"], space.command))
    app.add_handler(CommandHandler(["ships", "fleet", "flot", "korabli"], ships.command))
    app.add_handler(CommandHandler(["tanks", "tank", "bronya"], tanks.command))
    app.add_handler(CommandHandler(["laws", "society", "mobilization"], societyui.command))
    app.add_handler(CommandHandler("mycountry", gc.mycountry_command))
    app.add_handler(CommandHandler(["leavecountry", "leave", "pokidat"], gc.leavecountry_command))
    app.add_handler(CommandHandler("myorg", players.myorg_command))
    app.add_handler(CommandHandler("myperson", persons.myperson_command))
    app.add_handler(CommandHandler("me", persons.me_command))
    app.add_handler(CommandHandler("do", persons.do_command))
    app.add_handler(CommandHandler("skills", persons.skills_command))
    app.add_handler(CommandHandler("learn", persons.learn_command))
    app.add_handler(CommandHandler("players", players.players_command))
    app.add_handler(CommandHandler("player", adminpanel.player_command))
    app.add_handler(CommandHandler(["promote", "povysit"], adminpanel.promote_command))
    app.add_handler(CommandHandler(["demote", "ponizit"], adminpanel.demote_command))
    app.add_handler(CommandHandler(["owner", "owners"], adminpanel.owner_command))
    app.add_handler(CommandHandler("theme", themes.command))
    app.add_handler(CommandHandler("donor", themes.donor_command))
    app.add_handler(CommandHandler(["notify", "notifications"], donorperks.notify_command))
    app.add_handler(CommandHandler(["mentions", "mentionlog"], donorperks.mentions_command))
    app.add_handler(CommandHandler(["autonews", "autonews_write"], autonews.autonews_command))
    app.add_handler(CommandHandler("orgs", players.orgs_command))
    app.add_handler(CommandHandler("clearorg", players.clearorg_command))
    app.add_handler(CommandHandler("delorg", players.delorg_command))
    app.add_handler(CommandHandler("anketa", anketa.anketa_command))
    app.add_handler(CommandHandler("checkanketa", anketa.checkanketa_command))
    app.add_handler(CommandHandler("card", anketa.card_command))
    app.add_handler(CommandHandler("security", gc.security_command))
    app.add_handler(CommandHandler("event", gc.event_command))
    app.add_handler(CommandHandler("newsidea", gc.newsidea_command))
    app.add_handler(CommandHandler("ops", gc.ops_command))
    app.add_handler(CommandHandler("verdict", verdict_command))
    app.add_handler(CommandHandler("info", cmd.info_command))
    app.add_handler(CommandHandler("top", cmd.top_command))
    app.add_handler(CommandHandler("year", cmd.year_command))
    app.add_handler(CommandHandler("myid", cmd.myid_command))

    # --- Админские ---
    app.add_handler(CommandHandler("stats", cmd.stats_command))
    app.add_handler(CommandHandler("tags", cmd.tags_command))
    app.add_handler(CommandHandler("facts", cmd.facts_command))
    app.add_handler(CommandHandler("find", cmd.find_command))
    app.add_handler(CommandHandler("delfact", cmd.delfact_command))
    app.add_handler(CommandHandler("export", cmd.export_command))
    app.add_handler(CommandHandler("savechat", cmd.savechat_command))
    app.add_handler(CommandHandler("saveworld", cmd.saveworld_command))
    app.add_handler(CommandHandler("bulk", cmd.bulk_command))
    app.add_handler(CommandHandler("bulkworld", cmd.bulkworld_command))
    app.add_handler(CommandHandler("clear_history", cmd.clear_history_command))
    app.add_handler(CommandHandler("admins", cmd.admins_command))

    # --- Только владельцы ---
    app.add_handler(CommandHandler("clear_facts", cmd.clear_facts_command))
    app.add_handler(CommandHandler("deltag", cmd.deltag_command))
    app.add_handler(CommandHandler("addadmin", cmd.addadmin_command))
    app.add_handler(CommandHandler("deladmin", cmd.deladmin_command))

    # --- Обычные сообщения (вопросы + #теги) и кнопки меню ---
    app.add_handler(MessageHandler((filters.TEXT | filters.CAPTION) & ~filters.COMMAND, handle_message))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.ALL, handle_media), group=1)
    app.add_handler(CallbackQueryHandler(ui.ui_callback, pattern=r"^ui:"))
    app.add_handler(CallbackQueryHandler(un.callback, pattern=r"^un:"))
    app.add_handler(CallbackQueryHandler(nuclear.callback, pattern=r"^nuc:"))
    app.add_handler(CallbackQueryHandler(experiments.callback, pattern=r"^exp:"))
    app.add_handler(CallbackQueryHandler(space.callback, pattern=r"^sp:"))
    app.add_handler(CallbackQueryHandler(ships.callback, pattern=r"^shp:"))
    app.add_handler(CallbackQueryHandler(tanks.callback, pattern=r"^tnk:"))
    app.add_handler(CallbackQueryHandler(societyui.callback, pattern=r"^soc:"))
    app.add_handler(CallbackQueryHandler(agencyui.callback, pattern=r"^ag:"))
    app.add_handler(CallbackQueryHandler(aiwars.callback, pattern=r"^aw:"))
    app.add_handler(CallbackQueryHandler(ownerpanel.callback, pattern=r"^ow:"))
    app.add_handler(CallbackQueryHandler(players.callback, pattern=r"^pl:"))
    app.add_handler(CallbackQueryHandler(adminpanel.callback, pattern=r"^ap:"))
    app.add_handler(CallbackQueryHandler(peace.callback, pattern=r"^pc:"))
    app.add_handler(CallbackQueryHandler(autonews.callback, pattern=r"^anw:"))
    app.add_handler(CallbackQueryHandler(anketa.callback, pattern=r"^an:"))
    app.add_handler(CallbackQueryHandler(blocs.callback, pattern=r"^bl:"))
    app.add_handler(CallbackQueryHandler(guarantees.callback, pattern=r"^gt:"))
    app.add_handler(CallbackQueryHandler(persons.callback, pattern=r"^pd:"))
    app.add_handler(CallbackQueryHandler(civilwars.callback, pattern=r"^cw:"))
    app.add_handler(CallbackQueryHandler(wars.war_callback, pattern=r"^war:"))
    app.add_handler(CallbackQueryHandler(cmd.menu_callback, pattern=r"^menu_"))
    app.add_handler(CallbackQueryHandler(themes.callback, pattern=r"^dn:"))
    app.add_error_handler(error_handler)

    app.run_polling(allowed_updates=["message", "callback_query", "my_chat_member", "chat_member"], drop_pending_updates=True)


if __name__ == "__main__":
    main()

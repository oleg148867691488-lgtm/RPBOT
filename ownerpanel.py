"""
OWNERPANEL.PY — панель разработчика: только для разработчика (DEVELOPER_ID).
Показывает состояние мира и бота, переключает режимы одним нажатием (события, войны ИИ, история, фото, доступ, автосекретность)
и умеет сбросить мир (факты, страны игроков, войны) с двойным подтверждением.
"""
import logging

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import access
import aiwars
import themes
import config as C
import currencies
import database as db
import world
from auth import can_use_owner_panel
from style import dev_line
from tg import edit_html
from textutils import esc
from worldbank import ISO_RU

log = logging.getLogger(__name__)
GOLD = themes.THEMES["amethyst"]["line"]
EV_ORDER = ["off", "calm", "normal", "hot", "lively", "intense", "storm", "chaos"]
AW_ORDER = ["off", "approve", "auto"]
TOGGLES = {            # ключ → (подпись, настройка, значение по умолчанию)
    "hs": ("📜 История", "history_on", "on"),
    "ph": ("📷 Фото", "history_photo", "on"),
    "pv": ("🩸 Фото тяжёлых сюжетов", "photo_violent", "on"),
    "ac": ("🔐 Доступ в личке", "access_on", "on"),
    "al": ("🚪 Автовыход из чужих чатов", "autoleave", "on"),
    "as": ("🔒 Автосекретность", "auto_secret", "off"),
    "dc": ("💸 Автодонаты", "donation_autocheck", "on" if C.DONATION_AUTOCHECK else "off"),
}
BACK = [B("◀️ Панель", callback_data="ow:home")]


def _on(key: str, default: str) -> bool:
    return db.get_setting(key, default) != "off"


def _lamp(v: bool) -> str:
    return "🟢" if v else "⚪️"


async def home_screen():
    import events
    st = await db.arun(db.get_stats)
    ev_mode = db.get_setting("events_mode", "off")
    aw_mode = aiwars.mode()
    players = len(world._load("mycountry", {}))
    lines = ["✦ ✧ 💜 <b>AMETHYST · DEVELOPER</b> 💜 ✧ ✦", f"{GOLD}", "🔮 <b>ПАНЕЛЬ РАЗРАБОТЧИКА</b> 🔮",
             f"<i>полный доступ · {esc(C.DEVELOPER_LABEL)}</i>", GOLD, "",
             f"🎲 События мира: <b>{esc(events.MODE_NAMES.get(ev_mode, ev_mode))}</b>",
             f"⚔️ Войны ИИ-стран: <b>{esc(aiwars.MODES.get(aw_mode, aw_mode))}</b>"]
    for key, (label, setting, default) in TOGGLES.items():
        lines.append(f"{label}: {_lamp(_on(setting, default))}")
    lines += ["", "<b>Мир сейчас</b>",
              f"👥 Игроков со страной: <b>{players}</b> · 📚 фактов: <b>{st['total']}</b> · ⚖️ вердиктов: <b>{st['verdicts']}</b>",
              f"⚔️ Войн: <b>{len(world.wars())}</b> · 🤝 союзов: <b>{len(aiwars.alliances())}</b> · 👑 вассалов: <b>{len(aiwars.vassals())}</b> · "
              f"🏴 аннексий: <b>{len(aiwars.annexed())}</b> · 🪙 валют: <b>{len(currencies.load())}</b> · 🚫 в бане: <b>{len(access.banned())}</b>",
              f"💬 Чаты: ✅ разрешено <b>{len(access.main_chats())}</b> · ⛔ запрещено <b>{len(access.denied_chats())}</b>",
              "", dev_line()]
    rows = [[B(f"🎲 События: {events.MODE_NAMES.get(ev_mode, ev_mode).split(' (')[0]} ▶", callback_data="ow:ev")],
            [B(f"⚔️ Войны ИИ: {aw_mode} ▶", callback_data="ow:aw")]]
    row = []
    for key, (label, setting, default) in TOGGLES.items():
        row.append(B(f"{_lamp(_on(setting, default))} {label.split(' ', 1)[1]}", callback_data=f"ow:t:{key}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows += [[B("💬 Чаты: разрешить / запретить", callback_data="ow:chats")],
             [B("👥 Игроки и страны", callback_data="pl:l:0"), B("🔄 Обновить", callback_data="ow:home")],
             [B("🧹 Сбросить мир", callback_data="ow:rs")], [B("🏠 Меню", callback_data="ui:home")]]
    return "\n".join(lines), M(rows)


async def players_screen():
    pl = world._load("mycountry", {})
    lines = ["👥 <b>Игроки и страны</b>", GOLD]
    for uid, iso in list(pl.items())[:40]:
        lines.append(f"• <code>{uid}</code> — {esc(ISO_RU.get(iso, iso))}")
    if not pl:
        lines.append("Пока никто не выбрал страну.")
    elif len(pl) > 40:
        lines.append(f"… и ещё {len(pl) - 40}")
    return "\n".join(lines), M([BACK])


async def chats_screen():
    """Список разрешённых и запрещённых чатов с кнопками управления (только разработчик)."""
    allowed = access.main_chats()
    denied = sorted(access.denied_chats())
    limit = 20
    lines = [GOLD, "💬 <b>ЧАТЫ: ДОСТУП</b>",
             f"<i>управляет только разработчик · {esc(C.DEVELOPER_LABEL)}</i>", GOLD, ""]
    lines.append("✅ <b>Разрешённые чаты</b>")
    if allowed:
        lines += [f"• <code>{cid}</code>" for cid in allowed[:limit]]
        if len(allowed) > limit:
            lines.append(f"… и ещё {len(allowed) - limit}")
    else:
        lines.append("• пока нет — ограничение по чатам выключено, личка открыта всем"
                     if not access.chats_policy_on()
                     else "• пока нет — доступ к боту закрыт для всех, кроме админов/владельцев")
    lines.append("")
    lines.append("⛔ <b>Запрещённые чаты</b>")
    if denied:
        lines += [f"• <code>{cid}</code>" for cid in denied[:limit]]
        if len(denied) > limit:
            lines.append(f"… и ещё {len(denied) - limit}")
    else:
        lines.append("• нет")
    lines += ["", "<i>Нажми на чат кнопкой ниже, чтобы запретить его или снова разрешить. "
                  "Запрещённый чат бот покинет и будет игнорировать.</i>",
              "<i>Добавить новый: <code>/allowchat ID</code> в личке или <code>/allowchat</code> в группе.</i>"]
    rows = []
    for cid in allowed[:limit]:
        rows.append([B(f"❌ Запретить {cid}", callback_data=f"ow:cd:{cid}")])
    for cid in denied[:limit]:
        rows.append([B(f"✅ Разрешить {cid}", callback_data=f"ow:ca:{cid}")])
    rows.append([B("🔄 Обновить", callback_data="ow:chats")])
    rows.append(BACK)
    return "\n".join(lines), M(rows)


def _confirm(step: int):
    body = ("факты, вердикты, страны игроков, войны, союзы, вассалов и аннексии" if step == 1 else "ВСЁ это без возможности вернуть")
    if step == 1:
        return (f"🧹 <b>Сбросить мир?</b>\nБудут удалены: {body}.",
                M([[B("✅ Да", callback_data="ow:rs2"), B("❌ Нет", callback_data="ow:home")]]))
    return (f"⚠️ <b>ТОЧНО?</b> Будет удалено {body}.",
            M([[B("❌ Отмена", callback_data="ow:home"), B("⚠️ ДА, СБРОСИТЬ", callback_data="ow:rsd")]]))


async def callback(update, context):
    q = update.callback_query
    if not can_use_owner_panel(q.from_user.id):
        await q.answer("Панель только для разработчика.", show_alert=True)
        return
    await q.answer()
    themes.use_for(q.from_user.id)
    p = q.data.split(":")
    act = p[1] if len(p) > 1 else "home"
    try:
        if act == "chats":
            text, markup = await chats_screen()
            await edit_html(q, text, markup)
            return
        elif act in ("ca", "cd") and len(p) > 2:
            try:
                cid = int(p[2])
            except ValueError:
                cid = 0
            if not cid:
                await edit_html(q, "❌ Неверный ID чата.", M([BACK]))
                return
            if act == "ca":
                await access.allow_chat(cid)
                text, markup = await chats_screen()
                await edit_html(q, text, markup)
            else:
                await access.deny_chat(cid)
                text, markup = await chats_screen()
                try:
                    await edit_html(q, text, markup)
                except Exception:
                    pass
                await access.leave_chat(context.bot, cid)
            return
        elif act == "ev":
            cur = db.get_setting("events_mode", "off")
            nxt = EV_ORDER[(EV_ORDER.index(cur) + 1) % len(EV_ORDER)] if cur in EV_ORDER else "normal"
            await db.arun(db.set_setting, "events_mode", nxt)
        elif act == "aw":
            cur = aiwars.mode()
            await db.arun(db.set_setting, "aiwar_mode", AW_ORDER[(AW_ORDER.index(cur) + 1) % len(AW_ORDER)])
        elif act == "t" and len(p) > 2 and p[2] in TOGGLES:
            _label, setting, default = TOGGLES[p[2]]
            new = "off" if _on(setting, default) else "on"
            await db.arun(db.set_setting, setting, new)
            if p[2] == "ph":                                  # фото: история и обычные события вместе
                await db.arun(db.set_setting, "events_photo", new)
        elif act == "pl":
            text, markup = await players_screen()
            await edit_html(q, text, markup)
            return
        elif act == "rs":
            text, markup = _confirm(1)
            await edit_html(q, text, markup)
            return
        elif act == "rs2":
            text, markup = _confirm(2)
            await edit_html(q, text, markup)
            return
        elif act == "rsd":
            await db.arun(db.clear_all_facts)
            await db.arun(world.reset_players_and_wars)
            await edit_html(q, "🧹 Мир сброшен: факты, страны игроков и войны очищены.", M([BACK]))
            return
        text, markup = await home_screen()
        await edit_html(q, text, markup)
    except Exception:
        log.exception("Ошибка панели управления")
        await edit_html(q, "❌ Что-то пошло не так.", M([BACK]))

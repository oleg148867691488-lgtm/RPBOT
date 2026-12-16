"""
THEMES.PY — темы оформления, донатеры и заявки на донат.

Разработчик (7184396483): фиолетовая тема «Аметист» по умолчанию + все темы.
Донатеры: 10 цветных тем. Обычные игроки — классика.
Кнопка «Я задонатил» создаёт заявку и запускает автопроверку TON-переводов.
У каждого игрока свой код вида RP-XXXXXX: если указать его в комментарии к переводу,
бот сам найдёт платёж через TON API и откроет темы. Ручное подтверждение разработчиком остаётся запасным вариантом.
"""
import asyncio
import base64
import json
import logging
import re
import secrets
import time
from contextvars import ContextVar
from urllib.parse import quote

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as M

import auth
import config as C
import database as db
import world
from netclient import get_client
from tg import edit_html, safe_reply
from textutils import esc

log = logging.getLogger(__name__)
CLASSIC_LINE = "━━━━━━━━━━━━━━━━"
THEMES = {
    "classic": {"name": "Классика", "emoji": "⚪", "decor": "", "line": CLASSIC_LINE},
    "red": {"name": "Алый", "emoji": "❤️", "decor": "✦", "line": "❤️━━━━━━━━━━━━❤️"},
    "orange": {"name": "Закат", "emoji": "🧡", "decor": "✧", "line": "🧡━━━━━━━━━━━━🧡"},
    "yellow": {"name": "Золото", "emoji": "💛", "decor": "✦", "line": "💛━━━━━━━━━━━━💛"},
    "green": {"name": "Изумруд", "emoji": "💚", "decor": "✧", "line": "💚━━━━━━━━━━━━💚"},
    "cyan": {"name": "Лазурь", "emoji": "🩵", "decor": "✦", "line": "🩵━━━━━━━━━━━━🩵"},
    "blue": {"name": "Океан", "emoji": "💙", "decor": "✧", "line": "💙━━━━━━━━━━━━💙"},
    "purple": {"name": "Фиалка", "emoji": "💜", "decor": "✦", "line": "💜━━━━━━━━━━━━💜"},
    "pink": {"name": "Сакура", "emoji": "🩷", "decor": "✧", "line": "🩷━━━━━━━━━━━━🩷"},
    "brown": {"name": "Бронза", "emoji": "🤎", "decor": "✦", "line": "🤎━━━━━━━━━━━━🤎"},
    "black": {"name": "Обсидиан", "emoji": "🖤", "decor": "✧", "line": "🖤━━━━━━━━━━━━🖤"},
    "amethyst": {"name": "Аметист", "emoji": "🔮", "decor": "✦", "line": "✦━━━━━━━━━━💜━━━━━━━━━━✦"},
}
DONOR_KEYS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple", "pink", "brown", "black")
DEV_KEY = "amethyst"
REQUEST_COOLDOWN = 600
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_RE = re.compile(r"^RP-[A-Z0-9]{6}$")
_TX_USED_LIMIT = 500
_TON_API_TIMEOUT = 12.0
_last_check_info = {}
_cur = ContextVar("ui_theme", default="classic")


def _read_map(key: str) -> dict:
    try:
        raw = json.loads(db.get_setting(key) or "{}")
        return raw if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def _read_ids(key: str) -> set:
    try:
        return {int(x) for x in json.loads(db.get_setting(key) or "[]")}
    except (ValueError, TypeError):
        return set()


def donor_ids() -> set:
    return _read_ids("donors")


def is_donor(user_id: int) -> bool:
    return int(user_id) in donor_ids()


def add_donor(user_id: int) -> bool:
    uid = int(user_id)
    ids = donor_ids()
    if uid in ids:
        return False
    ids.add(uid)
    db.set_setting("donors", json.dumps(sorted(ids)))
    return True


def remove_donor(user_id: int) -> bool:
    uid = int(user_id)
    ids = donor_ids()
    if uid not in ids:
        return False
    ids.discard(uid)
    db.set_setting("donors", json.dumps(sorted(ids)))
    prefs = _read_map("ui_themes")
    if prefs.pop(str(uid), None) is not None:
        db.set_setting("ui_themes", json.dumps(prefs))
    return True


# ---------------------------------------------------------------- сумма донатов и уровень от $7

_ton_rate_cache = {"ts": 0.0, "rate": 0.0}


def donor_totals(user_id: int) -> dict:
    rec = _read_map("donor_totals").get(str(int(user_id)))
    rec = rec if isinstance(rec, dict) else {}
    return {"ton": float(rec.get("ton") or 0.0), "usd": float(rec.get("usd") or 0.0),
            "count": int(rec.get("count") or 0), "last": float(rec.get("last") or 0.0)}


def _add_donation_total(uid: int, ton: float = 0.0, usd: float = 0.0) -> dict:
    """Учесть подтверждённый донат (вызывать через db.arun или из потока БД)."""
    data = _read_map("donor_totals")
    key = str(int(uid))
    rec = data.get(key) if isinstance(data.get(key), dict) else {}
    add_ton, add_usd = max(0.0, float(ton or 0.0)), max(0.0, float(usd or 0.0))
    rec["ton"] = round(float(rec.get("ton") or 0.0) + add_ton, 6)
    rec["usd"] = round(float(rec.get("usd") or 0.0) + add_usd, 2)
    if add_ton > 0 or add_usd > 0:
        rec["count"] = int(rec.get("count") or 0) + 1
        rec["last"] = time.time()
    data[key] = rec
    db.set_setting("donor_totals", json.dumps(data, ensure_ascii=False))
    return dict(rec)


def record_donation_usd(user_id: int, usd: float) -> dict:
    """Ручной учёт суммы доната в USD (например, /donor add @ник 7)."""
    rec = _add_donation_total(int(user_id), 0.0, max(0.0, float(usd or 0.0)))
    add_donor(int(user_id))
    return rec


def donor_tier(user_id: int) -> int:
    threshold = float(getattr(C, "DONOR_TIER_USD", 7.0) or 0.0)
    if threshold <= 0:
        return 0
    return 1 if donor_totals(user_id).get("usd", 0.0) >= threshold else 0


def tier_donor_ids() -> set:
    """Донатеры, накопившие сумму от DONOR_TIER_USD (по курсу на момент каждого перевода)."""
    threshold = float(getattr(C, "DONOR_TIER_USD", 7.0) or 0.0)
    if threshold <= 0:
        return set()
    out = set()
    for uid in donor_ids():
        if donor_totals(uid).get("usd", 0.0) >= threshold:
            out.add(int(uid))
    return out


def backfill_donor_totals() -> int:
    """Один раз досчитать суммы старых подтверждённых переводов (у которых нет отметки counted)."""
    used = _read_map("donation_tx_used")
    if not used:
        return 0
    fallback = float(getattr(C, "TON_USD_FALLBACK", 5.0) or 5.0)
    changed = 0
    for _h, rec in used.items():
        if not isinstance(rec, dict) or rec.get("counted"):
            continue
        try:
            uid, value = int(rec.get("uid") or 0), float(rec.get("value") or 0)
        except (TypeError, ValueError):
            continue
        if not uid or value <= 0:
            continue
        ton = value / 10 ** 9
        usd = float(rec.get("usd") or round(ton * fallback, 2))
        _add_donation_total(uid, ton, usd)
        rec["counted"] = True
        changed += 1
    if changed:
        db.set_setting("donation_tx_used", json.dumps(used, ensure_ascii=False))
    return changed


async def ton_usd_rate() -> float:
    """Курс TON/USD на момент подтверждения доната: env-фиксация, кэш API или запасной курс."""
    override = float(getattr(C, "TON_USD_RATE", 0.0) or 0.0)
    if override > 0:
        return override
    now = time.time()
    if _ton_rate_cache["rate"] > 0 and now - float(_ton_rate_cache["ts"] or 0) < int(getattr(C, "TON_PRICE_TTL", 600)):
        return float(_ton_rate_cache["rate"])
    rate = 0.0
    try:
        resp = await get_client().get(
            C.TON_PRICE_URL,
            params={"ids": "the-open-network", "vs_currencies": "usd"},
            timeout=6.0,
        )
        resp.raise_for_status()
        data = resp.json()
        rate = float(((data.get("the-open-network") or {}) if isinstance(data, dict) else {}).get("usd") or 0.0)
    except Exception as e:
        log.warning("Не удалось получить курс TON/USD (%s) — использую запасной", type(e).__name__)
    if rate <= 0:
        rate = float(getattr(C, "TON_USD_FALLBACK", 5.0) or 5.0)
    _ton_rate_cache.update({"ts": now, "rate": rate})
    return rate


def theme_key(user_id: int) -> str:
    chosen = _read_map("ui_themes").get(str(user_id))
    if auth.is_developer(user_id):
        return chosen if chosen in THEMES else DEV_KEY
    if is_donor(user_id):
        return chosen if chosen in DONOR_KEYS else "classic"
    return "classic"


def theme_of(user_id: int) -> dict:
    key = theme_key(user_id)
    return {**THEMES[key], "key": key}


def current() -> dict:
    key = _cur.get()
    if key not in THEMES:
        key = "classic"
    return {**THEMES[key], "key": key}


def use_for(user_id: int) -> str:
    key = theme_key(user_id)
    _cur.set(key)
    return key


def set_theme(user_id: int, key: str) -> bool:
    if key not in THEMES:
        return False
    if auth.is_developer(user_id):
        allowed = True
    elif is_donor(user_id):
        allowed = key in DONOR_KEYS
    else:
        allowed = False
    if not allowed:
        return False
    prefs = _read_map("ui_themes")
    prefs[str(user_id)] = key
    db.set_setting("ui_themes", json.dumps(prefs, ensure_ascii=False))
    return True


def pending_request(user_id: int) -> dict | None:
    rec = _read_map("donation_requests").get(str(user_id))
    return rec if rec and rec.get("status") == "pending" else None


# ---------------------------------------------------------------- автопроверка донатов в TON

def _norm_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(raw or "").upper())


def payment_code(user_id: int) -> str:
    """Личный код пользователя для комментария к переводу (RP-XXXXXX)."""
    uid = int(user_id)
    codes = _read_map("donation_codes")
    rec = codes.get(str(uid))
    code = str(rec.get("code") if isinstance(rec, dict) else rec or "").strip().upper()
    if _CODE_RE.match(code):
        if not isinstance(rec, dict):
            codes[str(uid)] = {"code": code, "ts": time.time()}
            db.set_setting("donation_codes", json.dumps(codes, ensure_ascii=False))
        return code
    used = {_norm_code(v.get("code") if isinstance(v, dict) else v) for v in codes.values()}
    while True:
        code = "RP-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))
        if _norm_code(code) not in used:
            break
    codes[str(uid)] = {"code": code, "ts": time.time()}
    db.set_setting("donation_codes", json.dumps(codes, ensure_ascii=False))
    return code


def donation_deeplink(user_id: int) -> str:
    """Ссылка на перевод в Tonkeeper; если возможно — с уже подставленным кодом в комментарии."""
    base = (C.DONATION_URL or "").strip()
    if not base and C.DONATION_TON_ADDRESS:
        base = f"https://app.tonkeeper.com/transfer/{C.DONATION_TON_ADDRESS}"
    if not base:
        return ""
    code = payment_code(user_id)
    if C.DONATION_TON_ADDRESS and "tonkeeper.com/transfer/" in base and "?" not in base:
        return f"{base}?text={quote(code)}"
    return base


def autocheck_enabled() -> bool:
    default = "on" if getattr(C, "DONATION_AUTOCHECK", True) else "off"
    return db.get_setting("donation_autocheck", default) != "off"


def _decode_comment(in_msg: dict) -> str:
    """Комментарий из входящего сообщения Toncenter v2."""
    if not isinstance(in_msg, dict):
        return ""
    text = in_msg.get("message")
    if isinstance(text, str) and text.strip():
        return text
    md = in_msg.get("msg_data") or {}
    if isinstance(md, dict) and md.get("@type") == "msg.dataText":
        raw = md.get("text") or ""
        if isinstance(raw, str) and raw:
            try:
                raw += "=" * (-len(raw) % 4)
                return base64.b64decode(raw).decode("utf-8", "ignore")
            except Exception:
                return ""
    return ""


def _normalize_toncenter_tx(tx) -> dict | None:
    if not isinstance(tx, dict):
        return None
    in_msg = tx.get("in_msg") or {}
    try:
        value = int(in_msg.get("value") or 0)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    tid = tx.get("transaction_id") or {}
    tx_hash = str(tid.get("hash") or tx.get("hash") or "")
    if not tx_hash:
        return None
    try:
        utime = int(tx.get("utime") or 0)
    except (TypeError, ValueError):
        utime = 0
    return {"hash": tx_hash, "utime": utime, "value": value,
            "source": str(in_msg.get("source") or ""), "comment": _decode_comment(in_msg)}


def _normalize_tonapi_tx(tx) -> dict | None:
    if not isinstance(tx, dict):
        return None
    in_msg = tx.get("in_msg") or {}
    try:
        value = int(in_msg.get("value") or 0)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    tx_hash = str(tx.get("hash") or in_msg.get("hash") or "")
    if not tx_hash:
        return None
    try:
        utime = int(tx.get("utime") or in_msg.get("created_at") or 0)
    except (TypeError, ValueError):
        utime = 0
    source = in_msg.get("source")
    if isinstance(source, dict):
        source = source.get("address") or ""
    body = in_msg.get("decoded_body")
    comment = str(body.get("text") or "") if isinstance(body, dict) else ""
    return {"hash": tx_hash, "utime": utime, "value": value,
            "source": str(source or ""), "comment": comment}


async def _fetch_ton_transactions(limit: int = 50) -> list:
    """Входящие переводы на TON-кошелёк: сначала Toncenter v2, при сбое — TonAPI v2."""
    address = (C.DONATION_TON_ADDRESS or "").strip()
    if not address:
        return []
    limit = max(1, min(100, int(limit)))
    errors = []
    try:
        url = f"{C.TONCENTER_API_URL}/getTransactions"
        params = {"address": address, "limit": limit}
        if getattr(C, "TONCENTER_API_KEY", ""):
            params["api_key"] = C.TONCENTER_API_KEY
        resp = await get_client().get(url, params=params, timeout=_TON_API_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
            raise RuntimeError(str(data.get("error") if isinstance(data, dict) else data)[:200])
        out = []
        for raw in data.get("result") or []:
            item = _normalize_toncenter_tx(raw)
            if item:
                out.append(item)
        _last_check_info.update({"provider": "toncenter", "errors": [], "at": time.time()})
        return out
    except Exception as e:
        errors.append(f"toncenter: {type(e).__name__}: {e}")
    try:
        url = f"{C.TONAPI_URL}/blockchain/accounts/{quote(address, safe='')}/transactions"
        resp = await get_client().get(url, params={"limit": limit}, timeout=_TON_API_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        out = []
        for raw in (data.get("transactions") if isinstance(data, dict) else []) or []:
            item = _normalize_tonapi_tx(raw)
            if item:
                out.append(item)
        _last_check_info.update({"provider": "tonapi", "errors": [], "at": time.time()})
        return out
    except Exception as e:
        errors.append(f"tonapi: {type(e).__name__}: {e}")
    _last_check_info.update({"provider": "", "errors": errors, "at": time.time()})
    log.warning("Автопроверка донатов: не удалось получить TON-переводы (%s)", "; ".join(errors))
    return []


def _codes_by_code() -> dict:
    out = {}
    for raw_uid, rec in _read_map("donation_codes").items():
        code = rec.get("code") if isinstance(rec, dict) else rec
        norm = _norm_code(code)
        if not norm:
            continue
        try:
            out[norm] = int(raw_uid)
        except (TypeError, ValueError):
            continue
    return out


def _comment_fallback_maps():
    """Запасное сопоставление перевода без кода: @ник или ID из комментария."""
    by_nick, known = {}, set()
    names = world._load("player_names", {}) or {}
    if isinstance(names, dict):
        for uid_s, rec in names.items():
            if not isinstance(rec, dict):
                continue
            try:
                uid = int(uid_s)
            except (TypeError, ValueError):
                continue
            known.add(uid)
            uname = str(rec.get("u") or "").strip().lower().lstrip("@")
            if uname:
                by_nick[uname] = uid
    reqs = _read_map("donation_requests")
    for uid_s, rec in reqs.items():
        try:
            uid = int(uid_s)
        except (TypeError, ValueError):
            continue
        known.add(uid)
        if isinstance(rec, dict):
            uname = str(rec.get("username") or "").strip().lower().lstrip("@")
            if uname:
                by_nick[uname] = uid
    for uid_s in (world._load("mycountry", {}) or {}):
        try:
            known.add(int(uid_s))
        except (TypeError, ValueError):
            continue
    return by_nick, known


def _match_uid(comment: str, by_code: dict, by_nick: dict = None, known_ids=None):
    """Вернуть (uid, способ): code | nick | id или (None, '')."""
    norm = _norm_code(comment or "")
    for code_norm, candidate in by_code.items():
        if code_norm and code_norm in norm:
            return candidate, "code"
    low = (comment or "").lower()
    if by_nick:
        for m in re.finditer(r"@([a-z0-9_]{3,})", low):
            uid = by_nick.get(m.group(1))
            if uid:
                return uid, "nick"
    if known_ids:
        for m in re.finditer(r"\b(\d{5,15})\b", comment or ""):
            uid = int(m.group(1))
            if uid in known_ids:
                return uid, "id"
    return None, ""


def _process_donations(transactions: list, usd_rate: float = None) -> list:
    """Сверить переводы с кодами (или @ником/ID в комментарии), учесть TON/USD и подтвердить донаты."""
    by_code = _codes_by_code()
    if not transactions:
        return []
    used = _read_map("donation_tx_used")
    donors = donor_ids()
    by_nick, known_ids = _comment_fallback_maps()
    if not by_code and not by_nick and not known_ids:
        return []
    min_nano = int(float(getattr(C, "DONATION_MIN_TON", 0.0) or 0.0) * 10 ** 9)
    rate = float(usd_rate or getattr(C, "TON_USD_FALLBACK", 5.0) or 5.0)
    threshold = float(getattr(C, "DONOR_TIER_USD", 7.0) or 0.0)
    matched, changed = [], False
    for tx in sorted(transactions, key=lambda x: int(x.get("utime") or 0)):
        tx_hash = str(tx.get("hash") or "")
        if not tx_hash or tx_hash in used:
            continue
        try:
            value = int(tx.get("value") or 0)
        except (TypeError, ValueError):
            continue
        if value <= 0 or (min_nano and value < min_nano):
            continue
        uid, method = _match_uid(tx.get("comment") or "", by_code, by_nick, known_ids)
        if not uid:
            continue
        ton = value / 10 ** 9
        usd = round(ton * rate, 2)
        prev_usd = donor_totals(uid).get("usd", 0.0)
        rec = _add_donation_total(uid, ton, usd)
        total_usd = float(rec.get("usd") or 0.0)
        was_donor = uid in donors
        used[tx_hash] = {"uid": uid, "ts": int(tx.get("utime") or 0) or time.time(), "value": value,
                         "usd": usd, "counted": True, "match": method,
                         "source": str(tx.get("source") or "")[:100],
                         "comment": str(tx.get("comment") or "")[:200]}
        changed = True
        if not was_donor:
            _finish_request(uid, True)
            donors.add(uid)
        matched.append({"uid": uid, "tx": tx_hash, "value": value, "ton": round(ton, 6),
                        "usd": usd, "new": not was_donor, "total_usd": round(total_usd, 2),
                        "match": method, "utime": int(tx.get("utime") or 0),
                        "comment": str(tx.get("comment") or ""),
                        "tier": 1 if threshold > 0 and total_usd >= threshold else 0,
                        "tier_up": threshold > 0 and total_usd >= threshold and prev_usd < threshold})
    if changed:
        ordered = sorted(used.items(), key=lambda kv: float((kv[1] or {}).get("ts") or 0))[-_TX_USED_LIMIT:]
        db.set_setting("donation_tx_used", json.dumps(dict(ordered), ensure_ascii=False))
    return matched


def _register_request(uid: int, name: str, username: str) -> str:
    reqs = _read_map("donation_requests")
    rec = reqs.get(str(uid)) or {}
    now = time.time()
    if rec.get("status") == "pending":
        return "pending"
    if now - float(rec.get("ts") or 0) < REQUEST_COOLDOWN:
        return "wait"
    reqs[str(uid)] = {"ts": now, "name": name or "", "username": username or "", "status": "pending"}
    db.set_setting("donation_requests", json.dumps(reqs, ensure_ascii=False))
    return "sent"


def _finish_request(uid: int, approve: bool) -> dict:
    reqs = _read_map("donation_requests")
    rec = reqs.get(str(uid)) or {"ts": time.time(), "name": "", "username": ""}
    rec.update({"status": "approved" if approve else "rejected", "checked": time.time()})
    reqs[str(uid)] = rec
    db.set_setting("donation_requests", json.dumps(reqs, ensure_ascii=False))
    if approve:
        ids = donor_ids() | {int(uid)}
        db.set_setting("donors", json.dumps(sorted(ids)))
    return rec


async def _notify_auto_success(bot, ev: dict):
    uid, ton = int(ev["uid"]), int(ev["value"]) / 10 ** 9
    usd = float(ev.get("usd") or 0.0)
    is_new, tier = bool(ev.get("new")), int(ev.get("tier") or 0)
    try:
        lines = ["💜 <b>Спасибо за поддержку разработчика!</b>",
                 f"Найден перевод на <b>{ton:g} TON</b> (≈ ${usd:.2f})."]
        if is_new:
            lines.append("Доступ к 10 темам, автоуведомлениям и ключевым словам открыт.")
        else:
            lines.append(f"Сумма донатов учтена: <b>${float(ev.get('total_usd') or 0):.2f}</b>.")
        if tier:
            lines.append("💎 Уровень от $7: <b>автоновости 5/день</b> и ежедневный автопост (/autonews).")
        await bot.send_message(
            uid, "\n".join(lines), parse_mode="HTML",
            reply_markup=M([[B("🎨 Выбрать тему", callback_data="ui:th"),
                             B("📰 Автоновости", callback_data="anw:home")]]),
        )
    except Exception:
        pass
    text = (f"✅ <b>Донат подтверждён автоматически</b>\n"
            f"💰 {ton:g} TON ≈ ${usd:.2f} · всего ${float(ev.get('total_usd') or 0):.2f}"
            f"{' · 💎 от $7' if tier else ''}\n"
            f"🆔 <code>{uid}</code>\n"
            f"🧾 TX <code>{esc(str(ev['tx'])[:20])}…</code>")
    for dev_id in auth.developer_ids():
        try:
            await bot.send_message(dev_id, text, parse_mode="HTML")
        except Exception:
            pass


async def check_donations(bot=None, force: bool = False) -> list:
    """Найти новые TON-переводы с кодами/@ником/ID и автоматически подтвердить донаты."""
    if not C.DONATION_TON_ADDRESS:
        return []
    if not force and not autocheck_enabled():
        return []
    if not _read_map("donation_codes") and not _read_map("donation_requests"):
        _last_check_info.update({"provider": "", "errors": [], "tx_count": 0, "samples": [],
                                 "checked_at": time.time(), "skipped": "нет кодов и заявок"})
        return []
    txs = await _fetch_ton_transactions(50)
    _last_check_info.update({
        "tx_count": len(txs),
        "checked_at": time.time(),
        "samples": [{"ton": round(int(t.get("value") or 0) / 10 ** 9, 4),
                     "comment": str(t.get("comment") or "")[:140],
                     "utime": int(t.get("utime") or 0)} for t in txs[:5]],
    })
    if not txs:
        return []
    rate = await ton_usd_rate()
    matched = await db.arun(_process_donations, txs, rate)
    if bot:
        for ev in matched:
            await _notify_auto_success(bot, ev)
    return matched


async def donation_scheduler(bot):
    """Фоновая автопроверка донатов (запускается при старте бота)."""
    await asyncio.sleep(25)
    while True:
        try:
            await check_donations(bot)
        except Exception:
            log.exception("Ошибка автопроверки донатов")
        await asyncio.sleep(max(15, int(getattr(C, "DONATION_POLL_SEC", 60) or 60)))


async def _notify_developer(bot, uid: int, name: str, username: str):
    code = payment_code(uid)
    text = (
        "💸 <b>ЗАЯВКА НА ДОНАТ</b>\n"
        f"{THEMES[DEV_KEY]['line']}\n\n"
        f"👤 <b>{esc(name or '—')}</b>\n"
        f"🔗 @{esc(username or '—')} · 🆔 <code>{uid}</code>\n"
        f"🏷 Код в комментарии: <code>{esc(code)}</code>\n\n"
        "Бот сам проверяет TON-переводы по этому коду (автопроверка). "
        "Кнопки ниже — ручное подтверждение/отклонение, если автопроверка не сработала.\n"
        "Сумму для уровня от $7 можно учесть вручную: <code>/donor add ID 7</code>."
    )
    markup = M([[B("✅ Подтвердить", callback_data=f"dn:a:{uid}"),
                 B("❌ Отклонить", callback_data=f"dn:r:{uid}")]])
    for dev_id in auth.developer_ids():
        try:
            await bot.send_message(dev_id, text, parse_mode="HTML", reply_markup=markup)
        except Exception:
            pass


async def submit_request(bot, user) -> str:
    """Создать заявку и сразу проверить TON. Статусы: sent/pending/wait/donor/dev/auto."""
    if auth.is_developer(user.id):
        return "dev"
    if is_donor(user.id):
        return "donor"
    await db.arun(payment_code, user.id)
    name = getattr(user, "full_name", None) or getattr(user, "first_name", "") or ""
    username = getattr(user, "username", "") or ""
    status = await db.arun(_register_request, user.id, name, username)
    if status in ("sent", "pending", "wait"):
        try:
            await check_donations(bot)
        except Exception:
            log.exception("Не удалось выполнить автопроверку доната при заявке")
        if is_donor(user.id):
            return "auto"
    if status == "sent":
        await _notify_developer(bot, user.id, name, username)
    return status


def _styled_header(title: str, viewer_id: int) -> str:
    th = theme_of(viewer_id)
    deco = th.get("decor") or "✦"
    return f"{deco} <b>{esc(title)}</b> {deco}\n{th['line']}"


def theme_screen(viewer_id: int):
    th = theme_of(viewer_id)
    dev = auth.is_developer(viewer_id)
    donor = is_donor(viewer_id)
    cur = th["key"]
    lines = [_styled_header("ТЕМЫ ОФОРМЛЕНИЯ", viewer_id), ""]
    if dev:
        lines.append("🛠 <b>Режим разработчика:</b> доступны все темы + особая фиолетовая «Аметист».")
    elif donor:
        lines.append("💜 <b>Донатер:</b> выбери одну из 10 цветных тем. 🔔 Уведомления: /notify")
    else:
        lines.append("🔒 <b>Темы доступны донатерам.</b>\n"
                     "Пожертвуй разработчику, укажи код из раздела «💸 Пожертвовать» в комментарии "
                     "и нажми «✅ Я задонатил» — бот проверит перевод и откроет 10 тем.\n"
                     "Донатерам также доступны автоуведомления об упоминаниях страны. #saynotop2w — без P2W.")
    lines += ["", f"Текущая тема: <b>{esc(th['name'])}</b> {th['emoji']}"]
    if not dev and not donor:
        lines.append("Цвета: " + " ".join(THEMES[k]["emoji"] for k in DONOR_KEYS))
        rows = [[B("💸 Пожертвовать", callback_data="ui:don"), B("✅ Я задонатил", callback_data="ui:donr")],
                [B("🏠 Меню", callback_data="ui:home")]]
        return "\n".join(lines), M(rows)
    rows = []
    if dev:
        mark = " ✓" if cur == DEV_KEY else ""
        rows.append([B(f"🔮 {THEMES[DEV_KEY]['name']} · тема разработчика{mark}",
                       callback_data=f"ui:ts:{DEV_KEY}")])
    btns = []
    for k in DONOR_KEYS:
        t = THEMES[k]
        mark = " ✓" if cur == k else ""
        btns.append(B(f"{t['emoji']} {t['name']}{mark}", callback_data=f"ui:ts:{k}"))
    rows += [btns[i:i + 2] for i in range(0, len(btns), 2)]
    if donor or dev:
        rows.append([B("🔔 Уведомления", callback_data="ui:ntf")])
    if dev:
        rows.append([B("🔮 Панель разработчика", callback_data="ow:home")])
    rows.append([B("🏠 Меню", callback_data="ui:home")])
    return "\n".join(lines), M(rows)


def donate_screen(viewer_id: int):
    lines = [_styled_header("ПОДДЕРЖАТЬ РАЗРАБОТЧИКА", viewer_id), ""]
    is_open = is_donor(viewer_id) or auth.is_developer(viewer_id)
    if is_open:
        lines.append("✅ Доступ к темам уже открыт — нажми «🎨 Темы».\n")
    if C.DONATION_TON_ADDRESS:
        lines += ["TON-кошелёк разработчика:", f"<code>{esc(C.DONATION_TON_ADDRESS)}</code>"]
        lines.append("🔎 Автопроверка: " + ("✅ включена" if autocheck_enabled() else "⚪ выключена"))
        lines.append("")
    code = payment_code(viewer_id) if (C.DONATION_TON_ADDRESS and autocheck_enabled()) else ""
    perks = [
        "Донат открывает:",
        "• <b>10 цветных тем оформления</b>;",
        "• <b>автоуведомления</b> — если твою страну упомянут в новости, мировой новости или войне;",
        "• личные ключевые слова и архив упоминаний (<code>/notify</code>, <code>/mentions</code>);",
        "• <b>автоновости</b>: платно для донатеров от $7 — 5/день + ежедневный автопост и автоответ от страны (<code>/autonews</code>); разработчику — бесплатно и без лимита.",
        "<b>#saynotop2w</b> — никаких игровых преимуществ: только оформление и удобство.",
    ]
    if code:
        lines += perks + [
            "",
            "💸 <b>Автопроверка перевода:</b>",
            f"1. Переведи TON на кошелёк выше и обязательно укажи в комментарии код: <code>{esc(code)}</code>",
            "2. Нажми «✅ Я задонатил» — бот сам найдёт перевод и откроет доступ (обычно 1–2 минуты).",
            "3. Если код не указать — заявка уйдёт разработчику на ручную проверку.",
            "",
            "<i>Код привязан к твоему аккаунту; его можно использовать и для следующих донатов.</i>",
        ]
    else:
        lines += perks + [
            "",
            "1. Переведи TON по кнопке ниже (в комментарии можно указать @ник или ID).",
            "2. Нажми «✅ Я задонатил» — заявка уйдёт разработчику.",
            "3. Разработчик проверит поступление и подтвердит доступ.",
            "",
            "<i>Простое нажатие кнопки темы не открывает — нужна проверка разработчиком.</i>",
        ]
    rows = []
    url = donation_deeplink(viewer_id) if code else (C.DONATION_URL or "")
    if url:
        label = "💸 Открыть Tonkeeper (код в комментарии)" if "?text=" in url else "💸 Открыть Tonkeeper"
        rows.append([B(label, url=url)])
    rows.append([B("✅ Я задонатил", callback_data="ui:donr"), B("🎨 Темы", callback_data="ui:th")])
    rows.append([B("🏠 Меню", callback_data="ui:home")])
    return "\n".join(lines), M(rows)


def request_result_screen(viewer_id: int, status: str):
    texts = {
        "auto": "✅ <b>Донат подтверждён автоматически!</b>\n"
                "Перевод с твоим кодом найден в TON — доступ к 10 темам, "
                "автоуведомлениям и ключевым словам открыт. #saynotop2w",
        "sent": "✅ <b>Заявка создана, проверяю перевод.</b>\n"
                "Если в комментарии был код — бот откроет темы автоматически в течение 1–2 минут. "
                "Если кода нет, заявку проверит разработчик.",
        "pending": "⏳ Заявка уже на проверке. Если перевод был с кодом, бот подтвердит его автоматически; "
                   "иначе ждём разработчика.",
        "wait": "⏳ Заявка уже отправлялась недавно. Попробуй позже — или проверь, что в комментарии был код.",
        "donor": "💜 Донат уже подтверждён — тебе доступны 10 тем и донатерские уведомления (/notify).",
        "dev": "🛠 Ты разработчик — тебе доступны все темы.",
    }
    text = _styled_header("ДОНАТ", viewer_id) + "\n\n" + texts.get(status, texts["pending"])
    rows = [[B("🎨 Темы", callback_data="ui:th"), B("🔔 Уведомления", callback_data="ui:ntf")],
            [B("💸 Донат", callback_data="ui:don"), B("🏠 Меню", callback_data="ui:home")]]
    return text, M(rows)


async def _resolve_target(update, context, offset: int = 0):
    msg = update.effective_message
    if msg and msg.reply_to_message and msg.reply_to_message.from_user:
        return msg.reply_to_message.from_user.id
    args = context.args or []
    if len(args) <= offset:
        return None
    raw = args[offset].lstrip("@#")
    if raw.isdigit():
        return int(raw)
    uid = await db.arun(db.find_author_id, raw)
    if uid:
        return uid
    low = raw.lower()
    for key, rec in (world._load("player_names", {}) or {}).items():
        if low in ((rec.get("u") or "").lower(), (rec.get("n") or "").lower()):
            try:
                return int(key)
            except (TypeError, ValueError):
                continue
    try:
        chat = await context.bot.get_chat("@" + raw)
        if getattr(chat, "id", None):
            return chat.id
    except Exception:
        pass
    return None


async def callback(update, context):
    """Кнопки разработчика: подтвердить/отклонить заявку на донат."""
    q = update.callback_query
    if not auth.is_developer(q.from_user.id):
        await q.answer("Только разработчик может подтверждать донаты.", show_alert=True)
        return
    p = (q.data or "").split(":")
    act = p[1] if len(p) > 1 else ""
    try:
        uid = int(p[2])
    except (IndexError, ValueError):
        await q.answer("Не понял заявку.", show_alert=True)
        return
    was_donor = is_donor(uid)
    if act == "a":
        if was_donor:
            await q.answer("Донат уже подтверждён")
            try:
                await edit_html(q, f"✅ <b>Донат уже подтверждён</b>\nПользователь <code>{uid}</code> — "
                                   "донатер (автопроверка или ручное подтверждение).")
            except Exception:
                pass
            return
        rec = await db.arun(_finish_request, uid, True)
        await q.answer("✅ Донат подтверждён")
        uname = rec.get("username") or ""
        try:
            await edit_html(q, f"✅ <b>Донат подтверждён</b>\nПользователь <code>{uid}</code>"
                               f"{' (@' + esc(uname) + ')' if uname else ''} — теперь донатер, доступны 10 тем.")
        except Exception:
            pass
        try:
            await context.bot.send_message(
                uid,
                "💜 <b>Спасибо за поддержку разработчика!</b>\n"
                "Донат подтверждён — теперь тебе доступны 10 тем оформления.",
                parse_mode="HTML",
                reply_markup=M([[B("🎨 Выбрать тему", callback_data="ui:th")]]),
            )
        except Exception:
            pass
    elif act == "r":
        if was_donor:
            await q.answer("Донат уже подтверждён — отклонение недоступно", show_alert=True)
            return
        await db.arun(_finish_request, uid, False)
        await q.answer("❌ Заявка отклонена")
        try:
            await edit_html(q, f"❌ <b>Заявка отклонена</b>\nПользователь <code>{uid}</code> не получил доступ к темам.")
        except Exception:
            pass
        try:
            await context.bot.send_message(uid, "❌ Заявка на донат не подтверждена. Если перевод был — напиши разработчику.")
        except Exception:
            pass
    else:
        await q.answer("Неизвестное действие.")


async def command(update, context):
    """/theme — выбрать тему оформления."""
    user = update.effective_user
    text, markup = theme_screen(user.id)
    await safe_reply(update.effective_message, text, reply_markup=markup)


async def donor_command(update, context):
    """/donor add|del|list|check — донатеры и проверка TON (только разработчик)."""
    user, msg = update.effective_user, update.effective_message
    if not user or not auth.is_developer(user.id):
        await safe_reply(msg, "❌ Управлять донатерами может только разработчик.")
        return
    args = context.args or []
    sub = args[0].lower() if args else ""
    if sub in ("add", "добавить", "выдать"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/donor add @ник [сумма_$]</code>, "
                                  "<code>/donor add ID [сумма_$]</code> или ответом. "
                                  "Например: <code>/donor add @ник 7</code> — донатер + учёт $7.")
            return
        amount = 0.0
        raw_amt = args[1] if (msg.reply_to_message and len(args) > 1) else (args[2] if len(args) > 2 else "")
        if raw_amt:
            try:
                amount = float(str(raw_amt).replace(",", ".").replace("$", "").replace("usd", "").strip())
            except ValueError:
                await safe_reply(msg, "❌ Сумма должна быть числом: <code>/donor add @ник 7</code> (в USD).")
                return
            if amount < 0 or amount > 1_000_000:
                await safe_reply(msg, "❌ Некорректная сумма.")
                return
        ok = await db.arun(add_donor, uid)
        if amount > 0:
            await db.arun(record_donation_usd, uid, amount)
        rec = donor_totals(uid)
        tier = donor_tier(uid)
        status = "теперь донатер" if ok else "уже донатер"
        await safe_reply(msg, f"💜 <code>{uid}</code> — {status}. Всего донатов: <b>${rec['usd']:.2f}</b>"
                              f" ({rec['ton']:.3f} TON){' · 💎 уровень от $7' if tier else ''}")
        return
    if sub in ("del", "remove", "снять", "убрать", "удалить"):
        uid = await _resolve_target(update, context, 1)
        if not uid:
            await safe_reply(msg, "Используй: <code>/donor del @ник</code>, <code>/donor del ID</code> или ответом.")
            return
        ok = await db.arun(remove_donor, uid)
        await safe_reply(msg, f"✅ <code>{uid}</code> больше не донатер." if ok
                         else f"❌ <code>{uid}</code> не в списке донатеров.")
        return
    if sub in ("check", "проверить", "scan"):
        if not C.DONATION_TON_ADDRESS:
            await safe_reply(msg, "❌ TON-кошелёк не задан (<code>DONATION_TON_ADDRESS</code>).")
            return
        if not _read_map("donation_codes") and not _read_map("donation_requests"):
            await safe_reply(msg, "ℹ️ Пока нет ни кодов донатов, ни заявок — проверять нечего. "
                                  "Игрок должен открыть «💸 Пожертвовать» или нажать «✅ Я задонатил».")
            return
        matched = await check_donations(context.bot, force=True)
        if not matched:
            info = dict(_last_check_info)
            lines = ["🔍 Проверил TON-кошелёк: новых совпадений нет.",
                     f"Кошелёк: <code>{esc(C.DONATION_TON_ADDRESS)}</code>",
                     f"API: {esc(info.get('provider') or 'не ответил')} · "
                     f"переводов получено: {info.get('tx_count', '—')} · "
                     f"кодов в базе: {len(_read_map('donation_codes'))} · "
                     f"авторежим: {'вкл' if autocheck_enabled() else 'выкл'}"]
            errs = info.get("errors") or []
            if errs:
                lines.append("⚠️ Ошибки API: " + esc("; ".join(errs)[:400]))
            samples = info.get("samples") or []
            if samples:
                lines.append("\n<b>Последние входящие переводы:</b>")
                for s in samples[:5]:
                    lines.append(f"• {s.get('ton')} TON · комментарий: {esc(s.get('comment') or '—')}")
                lines.append("\n<i>Если в переводе нет кода RP-XXXXXX, @ника или ID — автопроверка не знает, "
                             "кому его засчитать. Подтверди вручную или попроси игрока указать код.</i>")
            else:
                lines.append("<i>API не видит входящих переводов на этот кошелёк. Проверь "
                             "<code>DONATION_TON_ADDRESS</code> и что перевод был именно на него "
                             "(и прошёл в блокчейне).</i>")
            await safe_reply(msg, "\n".join(lines))
            return
        lines = [f"✅ <b>Автоподтверждено донатов: {len(matched)}</b>"]
        for ev in matched:
            lines.append(f"• <code>{ev['uid']}</code> — {ev['value'] / 10 ** 9:g} TON ≈ ${float(ev.get('usd') or 0):.2f}"
                         f" · всего ${float(ev.get('total_usd') or 0):.2f}"
                         f"{' · 💎' if ev.get('tier') else ''} · "
                         f"{esc(ev.get('match') or 'code')} · <code>{esc(str(ev['tx'])[:16])}…</code>")
        await safe_reply(msg, "\n".join(lines))
        return
    ids = sorted(donor_ids())
    if ids:
        rows = []
        for i in ids:
            tot = donor_totals(i)
            extra = f" — ${tot['usd']:.2f}" if tot["usd"] > 0 else ""
            rows.append(f"• <code>{i}</code>{' 💎' if donor_tier(i) else ''}{extra}")
        listing = "\n".join(rows)
    else:
        listing = "пока никого"
    await safe_reply(msg, f"💜 <b>ДОНАТЕРЫ</b>\n{THEMES[DEV_KEY]['line']}\n\n{listing}\n\n"
                          "<code>/donor add @ник [сумма_$]</code> · <code>/donor del @ник</code> · "
                          "<code>/donor check</code>\n"
                          "<i>Сумма донатов считается по курсу TON/USD на момент подтверждения перевода; "
                          "💎 — уровень от $7.</i>")

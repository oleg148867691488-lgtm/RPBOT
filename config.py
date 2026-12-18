"""
CONFIG.PY — настройки РП-бота.
Все секреты берутся ТОЛЬКО из переменных окружения (см. .env.example).
Имена переменных окружения те же, что были раньше (BOT_TOKEN, GEMINI_KEY/GEMINI_KEYS — основной ИИ,
GROQ_KEY_1..3 — только аварийный запас, TURSO_URL, TURSO_KEY, OLLAMA_KEY, ...).
Роли: разработчик закреплён в коде (7184396483), владельцы и админы назначаются
вручную в боте (/owner, /addadmin) и хранятся в БД — ID в окружении не нужны.
"""

import os


def _int(name: str, default: int = 0) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _csv(name: str, default) -> list:
    raw = os.getenv(name)
    if not raw:
        return list(default)
    return [x.strip() for x in raw.split(",") if x.strip()]


# === TELEGRAM ===
BOT_TOKEN = os.getenv("BOT_TOKEN")

# === РОЛИ ===
# Разработчик закреплён в коде — Cakemogus (7184396483), полный доступ везде.
# Владельцы и админы назначаются вручную в боте (/owner, /addadmin) и хранятся в БД.
DEVELOPER_ID = 7184396483
DEVELOPER_IDS = frozenset({DEVELOPER_ID})
DEVELOPER_USERNAME = (os.getenv("DEVELOPER_USERNAME", "cakemogus").lstrip("@") or "cakemogus")
# Отображаемая подпись разработчика: без @, чтобы не создавать упоминание/пинг в Telegram.
_DEV_DISPLAY = DEVELOPER_USERNAME[:1].upper() + DEVELOPER_USERNAME[1:]
DEVELOPER_LABEL = f"разраб {_DEV_DISPLAY}"

# Пожертвование разработчику: TON-адрес и ссылка для кнопки в главном меню.
DONATION_TON_ADDRESS = os.getenv(
    "DONATION_TON_ADDRESS", "UQBUP-D_-ptuGjSqhns1dkyi-B8ZhNo_NFWEnmFT_8tPB9sj"
).strip()
DONATION_URL = os.getenv(
    "DONATION_URL",
    f"https://app.tonkeeper.com/transfer/{DONATION_TON_ADDRESS}" if DONATION_TON_ADDRESS else "",
).strip()

# Автопроверка донатов в TON: бот сам смотрит входящие переводы на кошелёк.
# Комментарий к переводу содержит личный код пользователя (RP-XXXXXX) — по нему донат привязывается к игроку.
# Публичный Toncenter работает без ключа (лимит ~1 запрос/сек); TONCENTER_API_KEY не обязателен, но надёжнее.
TONCENTER_API_URL = os.getenv("TONCENTER_API_URL", "https://toncenter.com/api/v2").strip().rstrip("/")
TONCENTER_API_KEY = os.getenv("TONCENTER_API_KEY", "").strip()
TONAPI_URL = os.getenv("TONAPI_URL", "https://tonapi.io/v2").strip().rstrip("/")
DONATION_AUTOCHECK = os.getenv("DONATION_AUTOCHECK", "on").strip().lower() not in ("off", "0", "false", "no")
DONATION_POLL_SEC = max(15, _int("DONATION_POLL_SEC", 60))
DONATION_MIN_TON = max(0.0, _float("DONATION_MIN_TON", 0.0))   # 0 — принимать любой положительный перевод
# Учёт суммы донатов: TON-курс фиксируется на момент подтверждения перевода (USD-эквивалент).
DONOR_TIER_USD = max(0.0, _float("DONOR_TIER_USD", 7.0))       # порог $7: темы, уведомления, автоновости 5/день + ежедневный автопост
TON_USD_RATE = _float("TON_USD_RATE", 0.0)                     # 0 — брать курс из API; >0 — жёстко зафиксировать
TON_USD_FALLBACK = max(0.1, _float("TON_USD_FALLBACK", 5.0))   # если API курса недоступен
TON_PRICE_URL = os.getenv("TON_PRICE_URL", "https://api.coingecko.com/api/v3/simple/price").strip()
TON_PRICE_TTL = max(60, _int("TON_PRICE_TTL", 600))
# Автоновости: платная функция для донатеров от $7 (суточный лимит); разработчику — бесплатно и без лимита.
# AUTONEWS_BASE_QUOTA=0 — обычным игрокам бесплатного доступа нет (если >0 — можно задать бесплатную квоту).
AUTONEWS_BASE_QUOTA = max(0, _int("AUTONEWS_BASE_QUOTA", 0))
AUTONEWS_TIER_QUOTA = _int("AUTONEWS_TIER_QUOTA", 5)   # лимит автоновостей в день для донатеров от $7
if AUTONEWS_TIER_QUOTA <= 0:
    AUTONEWS_TIER_QUOTA = 5
AUTONEWS_LLM_TIMEOUT = max(10.0, min(60.0, _float("AUTONEWS_LLM_TIMEOUT", 25.0)))
AUTONEWS_DAILY_HOUR = max(0, min(23, _int("AUTONEWS_DAILY_HOUR", 12)))
AUTONEWS_DAILY_ENABLED = os.getenv("AUTONEWS_DAILY_ENABLED", "on").strip().lower() not in ("off", "0", "false", "no")
# Автоответ «Разбор проекта» на каждую новость/факт: по умолчанию выключен, чтобы не спамить под новостями.
PROJECT_AUTO_REPLY = os.getenv("PROJECT_AUTO_REPLY", "off").strip().lower() in ("on", "1", "true", "yes")
# Автоответы свободных стран на посты (#страна упоминает другую свободную страну): бот отвечает от её лица.
COUNTRY_REPLY_ENABLED = os.getenv("COUNTRY_REPLY_ENABLED", "on").strip().lower() not in ("off", "0", "false", "no")
COUNTRY_REPLY_COOLDOWN = max(5, _int("COUNTRY_REPLY_COOLDOWN", 25))

# Чат для сбора фактов (запасной вариант, если не сохранён через /savechat)
FACTS_CHAT_ID = _int("FACTS_CHAT_ID", 0)

# === GROQ (до 3 ключей с разных аккаунтов) ===
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_KEY_MAIN = os.getenv("GROQ_KEY_1")      # основной диалог
GROQ_KEY_VERDICT = os.getenv("GROQ_KEY_2")   # вердикты
GROQ_KEY_SUMMARY = os.getenv("GROQ_KEY_3")   # сжатие истории
GROQ_KEYS = [k for k in (GROQ_KEY_MAIN, GROQ_KEY_VERDICT, GROQ_KEY_SUMMARY) if k]
PRIMARY_KEY = {"main": GROQ_KEY_MAIN, "verdict": GROQ_KEY_VERDICT, "summary": GROQ_KEY_SUMMARY}

# Цепочки моделей: пробуем по порядку. Можно переопределить через env (через запятую).
# Если модели не существует, бот запомнит это на 30 минут и не будет долбиться в неё.
MODELS = {
    "main": _csv("MODELS_MAIN", ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]),
    "verdict": _csv("MODELS_VERDICT", ["openai/gpt-oss-120b", "qwen/qwen3.8-27b"]),
    "summary": _csv("MODELS_SUMMARY", ["openai/gpt-oss-20b"]),
}

# === GEMINI (основной провайдер) ===
# Лучшая доступная модель Gemini — Gemini 4 Hydrogen; быстрая — Gemini 3.8 Flash.
# Цепочки по ролям перечислены ниже: сначала лучшая модель, затем быстрая, затем резерв.
GEMINI_BEST_MODEL = (os.getenv("GEMINI_BEST_MODEL", "gemini-4-hydrogen").strip() or "gemini-4-hydrogen")
GEMINI_FAST_MODEL = (os.getenv("GEMINI_FAST_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash")
GEMINI_FALLBACK_MODEL = (os.getenv("GEMINI_FALLBACK_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", GEMINI_BEST_MODEL)
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
GEMINI_KEY = os.getenv("GEMINI_KEY")
# Несколько ключей Gemini: GEMINI_KEY, GEMINI_KEY_1..3 или список GEMINI_KEYS через запятую.
_GEMINI_KEYS = []
for _gk in (GEMINI_KEY, os.getenv("GEMINI_KEY_1"), os.getenv("GEMINI_KEY_2"), os.getenv("GEMINI_KEY_3")):
    _gk = (_gk or "").strip()
    if _gk and _gk not in _GEMINI_KEYS:
        _GEMINI_KEYS.append(_gk)
for _gk in (os.getenv("GEMINI_KEYS", "") or "").split(","):
    _gk = _gk.strip()
    if _gk and _gk not in _GEMINI_KEYS:
        _GEMINI_KEYS.append(_gk)
GEMINI_KEYS = _GEMINI_KEYS
if not GEMINI_KEY and GEMINI_KEYS:
    GEMINI_KEY = GEMINI_KEYS[0]
# Отдельный ключ и быстрая бесплатная модель Gemini только для автоновостей.
# Поддерживаются имена: GEMINI_AUTONEWS_KEY, GEMINI_AUTONEWS_KEY_1/2, AUTONEWS_GEMINI_KEY, GEMINI_NEWS_KEY, GEMINI_KEY_AUTONEWS.
_GEMINI_AUTONEWS_KEYS = []
for _gname in ("GEMINI_AUTONEWS_KEY", "GEMINI_AUTONEWS_KEY_1", "GEMINI_AUTONEWS_KEY_2",
               "GEMINI_AUTO_NEWS_KEY", "AUTONEWS_GEMINI_KEY", "GEMINI_NEWS_KEY", "GEMINI_KEY_AUTONEWS"):
    for _gk in (os.getenv(_gname, "") or "").split(","):
        _gk = _gk.strip()
        if _gk and _gk not in _GEMINI_AUTONEWS_KEYS:
            _GEMINI_AUTONEWS_KEYS.append(_gk)
GEMINI_AUTONEWS_KEYS = _GEMINI_AUTONEWS_KEYS
GEMINI_AUTONEWS_KEY = GEMINI_AUTONEWS_KEYS[0] if GEMINI_AUTONEWS_KEYS else None
# Основная модель автоновостей — быстрая (gemini-3.8-flash); можно переопределить через
# GEMINI_AUTONEWS_MODEL, запасные — через GEMINI_AUTONEWS_MODELS (через запятую).
GEMINI_AUTONEWS_MODEL = (os.getenv("GEMINI_AUTONEWS_MODEL", "").strip() or GEMINI_FAST_MODEL)
GEMINI_AUTONEWS_FALLBACK_MODEL = (os.getenv("GEMINI_AUTONEWS_FALLBACK_MODEL", "").strip() or GEMINI_FALLBACK_MODEL)
GEMINI_AUTONEWS_MODELS = list(dict.fromkeys(
    m.strip() for m in _csv("GEMINI_AUTONEWS_MODELS", [
        GEMINI_AUTONEWS_MODEL, GEMINI_AUTONEWS_FALLBACK_MODEL,
        GEMINI_FAST_MODEL, GEMINI_FALLBACK_MODEL, "gemini-2.5-flash-lite",
    ]) if m.strip()
))
# Отдельный ключ для вердиктов по войнам (если задан — используется первым; иначе берутся обычные GEMINI_KEYS).
# Ключи для войн: GEMINI_WAR_KEY, GEMINI_WAR_KEY_2, GEMINI_WAR_KEY_3 (или несколько через запятую). Первый основной, остальные — резерв.
GEMINI_WAR_KEYS = [k.strip() for v in (os.getenv("GEMINI_WAR_KEY", ""), os.getenv("GEMINI_WAR_KEY_2", ""), os.getenv("GEMINI_WAR_KEY_3", ""))
                   for k in v.split(",") if k.strip()]
GEMINI_WAR_KEY = GEMINI_WAR_KEYS[0] if GEMINI_WAR_KEYS else None
GEMINI_WAR_MODEL = (os.getenv("GEMINI_WAR_MODEL", "").strip() or GEMINI_BEST_MODEL)
GEMINI_WAR_TIMEOUT = _float("GEMINI_WAR_TIMEOUT", 60.0)   # максимум на один запрос военной Gemini (общий лимит ниже)
GEMINI_WAR_THINKING = os.getenv("GEMINI_WAR_THINKING", "")   # low | medium | high | xhigh; пусто — по умолчанию модели
# Цепочки моделей Gemini по ролям: лучшая модель -> быстрая -> резерв.
GEMINI_MODEL_CHAINS = {
    "main": _csv("GEMINI_MODELS_MAIN", [GEMINI_BEST_MODEL, GEMINI_MODEL, GEMINI_FAST_MODEL, GEMINI_FALLBACK_MODEL]),
    "verdict": _csv("GEMINI_MODELS_VERDICT", [GEMINI_BEST_MODEL, GEMINI_MODEL, GEMINI_FAST_MODEL, GEMINI_FALLBACK_MODEL]),
    "summary": _csv("GEMINI_MODELS_SUMMARY", [GEMINI_FAST_MODEL, GEMINI_FALLBACK_MODEL, GEMINI_BEST_MODEL]),
    "war": _csv("GEMINI_MODELS_WAR", [GEMINI_WAR_MODEL, GEMINI_BEST_MODEL, GEMINI_FAST_MODEL, GEMINI_FALLBACK_MODEL]),
}
for _role_key in list(GEMINI_MODEL_CHAINS):
    GEMINI_MODEL_CHAINS[_role_key] = list(dict.fromkeys(
        str(m or "").strip() for m in GEMINI_MODEL_CHAINS[_role_key] if str(m or "").strip()
    ))
# Вердикт по войне не должен ждать нейросеть минутами: общий дедлайн и фора военной модели до запуска запасной цепочки.
WAR_LLM_TIMEOUT = max(20.0, min(120.0, _float("WAR_LLM_TIMEOUT", 90.0)))   # максимум ожидания ответа ИИ на вердикт войны (сек)
WAR_FAST_GRACE = max(0.0, min(30.0, _float("WAR_FAST_GRACE", 10.0)))     # сколько ждать военную Gemini, прежде чем подключить быструю запасную
# Быстрое подробное описание боёв после основного вердикта: короткий промпт + быстрая модель, отдельный лимит времени.
WAR_DETAIL_ENABLED = os.getenv("WAR_DETAIL_ENABLED", "on").strip().lower() not in ("off", "0", "false", "no")
WAR_DETAIL_TIMEOUT = max(5.0, min(45.0, _float("WAR_DETAIL_TIMEOUT", 20.0)))

# === OLLAMA (веб-поиск) ===
OLLAMA_KEY = os.getenv("OLLAMA_KEY")
OLLAMA_URL = "https://ollama.com/api/web_search"

# === TURSO (если не заданы — локальный SQLite-файл facts.db) ===
TURSO_URL = os.getenv("TURSO_URL")
TURSO_KEY = os.getenv("TURSO_KEY")

# === ПОВЕДЕНИЕ ===
COOLDOWN_DIALOG = _float("COOLDOWN_DIALOG", 3.0)
COOLDOWN_VERDICT_STAFF = _float("COOLDOWN_VERDICT_STAFF", 15.0)
COOLDOWN_VERDICT_PLAYER = _float("COOLDOWN_VERDICT_PLAYER", 30.0)
VERDICT_LIMIT_STAFF = _int("VERDICT_LIMIT_STAFF", 100)
VERDICT_LIMIT_PLAYER = _int("VERDICT_LIMIT_PLAYER", 25)
BULK_COOLDOWN = _float("BULK_COOLDOWN", 180.0)

MAX_INPUT_CHARS = 3000               # обрезка входного текста (бесплатный Groq: лимит 7-8 тыс. токенов/мин)
HISTORY_CONTEXT_LIMIT = 15           # сколько последних сообщений идёт в промпт
HISTORY_SUMMARIZE_THRESHOLD = 30     # при скольких сообщениях запускать сжатие
HISTORY_SUMMARIZE_BATCH = 20         # сколько старых сообщений сжимать за раз

# === ВРЕМЯ РП: 24 реальных часа = 365 дней РП (2 часа ≈ 1 месяц) ===
RP_DAYS_PER_REAL_HOUR = 365 / 24
# Стартовый год РП-экономики (база World Bank). 0 — взять из /economy start или /year.
RP_START_YEAR = _int("RP_START_YEAR", 0)

# Keep-alive для бесплатного Render (пингует сам себя). Обычно берётся автоматически.
KEEPALIVE_URL = os.getenv("KEEPALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL")

# === МИРОВЫЕ СОБЫТИЯ И ОПЕРАЦИИ ===
EVENTS_TICK = _int("EVENTS_TICK", 600)               # как часто «тикает» мир (сек)
OP_COOLDOWN_PLAYER = _float("OP_COOLDOWN_PLAYER", 600.0)
OP_COOLDOWN_STAFF = _float("OP_COOLDOWN_STAFF", 60.0)
OP_LIMIT_PLAYER = _int("OP_LIMIT_PLAYER", 3)         # операций в сутки
OP_LIMIT_STAFF = _int("OP_LIMIT_STAFF", 20)

# === ДЕЙСТВИЯ СТРАН (/action) ===
ACTION_COOLDOWN_PLAYER = _float("ACTION_COOLDOWN_PLAYER", 90.0)
ACTION_COOLDOWN_STAFF = _float("ACTION_COOLDOWN_STAFF", 10.0)
ACTION_LIMIT_PLAYER = _int("ACTION_LIMIT_PLAYER", 8)     # принятых действий в сутки
ACTION_LIMIT_STAFF = _int("ACTION_LIMIT_STAFF", 50)

# === ТЕРАКТЫ И ПОКУШЕНИЯ (/terror, /op) ===
# Общий суточный лимит на /terror и /op (включая военные удары/диверсии в этих заказах).
# Для владельца и разработчика лимит не действует.
ATTACK_LIMIT_DAILY = _int("ATTACK_LIMIT_DAILY", 3)
TERROR_COOLDOWN_PLAYER = _float("TERROR_COOLDOWN_PLAYER", 1800.0)
TERROR_COOLDOWN_STAFF = _float("TERROR_COOLDOWN_STAFF", 60.0)
TERROR_LIMIT_PLAYER = _int("TERROR_LIMIT_PLAYER", 1)     # старые отдельные лимиты (для совместимости)
TERROR_LIMIT_STAFF = _int("TERROR_LIMIT_STAFF", 10)

# === ШПИОНАЖ (/spy, только в личке) ===
SPY_COOLDOWN_PLAYER = _float("SPY_COOLDOWN_PLAYER", 900.0)
SPY_COOLDOWN_STAFF = _float("SPY_COOLDOWN_STAFF", 30.0)
SPY_LIMIT_PLAYER = _int("SPY_LIMIT_PLAYER", 2)           # попыток в сутки
SPY_LIMIT_STAFF = _int("SPY_LIMIT_STAFF", 20)

# === ВОЙНЫ (/war, /war_verdict) ===
WAR_VERDICT_COOLDOWN = _float("WAR_VERDICT_COOLDOWN", 600.0)   # пауза между вердиктами по одной войне
WAR_IDLE_VERDICT_HOURS = _float("WAR_IDLE_VERDICT_HOURS", 2.0) # через сколько реальных часов можно подвести итог без новых ходов

# === БАЛАНС ЗАЩИТЫ (меняется переменными окружения на Render, без правки кода) ===
DEFAULT_SECURITY = _int("DEFAULT_SECURITY", 35)       # базовая защита страны (0-100), если админ не задал /security
SECURITY_FACTOR = _float("SECURITY_FACTOR", 0.7)      # общий множитель защиты в операциях: меньше — атаки чаще удаются
JUDGE_OVERRIDE = _float("JUDGE_OVERRIDE", 0.85)       # как часто расчёт вероятностей перебивает «предотвращено» от нейросети

# === РАЗВЕДКА (/intel) — прокачка без нейросети, быстро и предсказуемо ===
INTEL_COOLDOWN_PLAYER = _float("INTEL_COOLDOWN_PLAYER", 300.0)
INTEL_COOLDOWN_STAFF = _float("INTEL_COOLDOWN_STAFF", 20.0)
INTEL_LIMIT_PLAYER = _int("INTEL_LIMIT_PLAYER", 5)
INTEL_LIMIT_STAFF = _int("INTEL_LIMIT_STAFF", 30)

# Википедия требует в User-Agent контакт (сайт или почту), иначе отвечает 403. Можно задать свой: WIKI_CONTACT=you@example.com
WIKI_CONTACT = os.getenv("WIKI_CONTACT", "https://github.com/oleg148867691488-lgtm/RPBOT")

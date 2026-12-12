"""
AUTH.PY — права доступа.

Три роли:
- ГЛАВНЫЙ ВЛАДЕЛЕЦ (main): MAIN_OWNER_ID / ADMIN_ID из окружения (по умолчанию 7184396483).
  Может всё: панель разработчика, сброс мира, /clear_facts, /deltag, /addadmin, /deladmin,
  повышение/понижение игроков и кик из страны.
- ВЛАДЕЛЕЦ С ОГРАНИЧЕНИЯМИ (limited): RP_OWNER_ID (по умолчанию 7598252516) и IDs из
  LIMITED_OWNER_IDS. Считается владельцем (его нельзя кикнуть/забанить), но ему запрещены
  панель разработчика (ow:*), управление админами, опасные действия с базой и кик игроков.
- АДМИН (staff): владельцы + список bot_admins (добавляется через /addadmin или /savechat).
  Может: /menu, /stats, /tags, /facts, /find, /delfact, /export, /bulk, /year <год>,
  /savechat, /saveworld, писать #факты в любом месте, лимиты вердиктов выше.

Раньше админом бота становился ЛЮБОЙ админ ЛЮБОЙ группы, куда добавили бота, и мог стереть общую
базу. Теперь это невозможно. Проверки по @username тоже убраны (ник можно перехватить) — только ID.
"""

import json

import config as C
import database as db


def _bot_admin_ids() -> set:
    ids = set()
    for key in ("bot_admins", "saved_admin_ids"):  # saved_admin_ids — наследие старой версии
        raw = db.get_setting(key)
        if not raw:
            continue
        try:
            ids.update(int(x) for x in json.loads(raw))
        except (ValueError, TypeError):
            pass
    return ids - set(C.REMOVED_ADMIN_IDS)


def strict_ids() -> set:
    """Особые личности: для них включён усиленный фильтр НРП."""
    raw = db.get_setting("strict_nrp")
    try:
        return {int(x) for x in json.loads(raw)} if raw else set()
    except (ValueError, TypeError):
        return set()


def is_strict(user_id: int) -> bool:
    return user_id in strict_ids()


def set_strict(user_id: int, on: bool) -> bool:
    """Пишет в БД (вызывать через db.arun). Возвращает True, если список изменился."""
    ids = strict_ids()
    before = set(ids)
    (ids.add if on else ids.discard)(int(user_id))
    db.set_setting("strict_nrp", json.dumps(sorted(ids)))
    return ids != before


def is_owner(user_id: int) -> bool:
    return user_id in C.OWNER_IDS


def is_main_owner(user_id: int) -> bool:
    """Главный владелец: полный доступ (панель разработчика, роли, сброс мира, кик)."""
    return user_id in C.OWNER_IDS and user_id not in C.LIMITED_OWNER_IDS


def is_limited_owner(user_id: int) -> bool:
    """Владелец с ограниченными правами: без панели, без управления админами и без кика игроков."""
    return user_id in C.OWNER_IDS and user_id in C.LIMITED_OWNER_IDS


def can_use_owner_panel(user_id: int) -> bool:
    """Панель разработчика (ow:*) — только главному владельцу."""
    return is_main_owner(user_id)


def can_manage_admins(user_id: int) -> bool:
    """Повышение/понижение игроков и раздача админки — только главному владельцу."""
    return is_main_owner(user_id)


def can_reset_world(user_id: int) -> bool:
    """Опасные действия (очистка базы, сброс мира) — только главному владельцу."""
    return is_main_owner(user_id)


ROLE_ICONS = {"main": "👑", "limited": "🛡", "staff": "🛡", "player": "🎮"}
ROLE_TITLES = {"main": "👑 Главный владелец", "limited": "🛡 Владелец (ограничен)",
               "staff": "🛡 Админ", "player": "🎮 Игрок"}


def role_of(user_id: int) -> str:
    if is_main_owner(user_id):
        return "main"
    if is_limited_owner(user_id):
        return "limited"
    if user_id in _bot_admin_ids():
        return "staff"
    return "player"


def role_title(user_id: int) -> str:
    return ROLE_TITLES[role_of(user_id)]


def role_icon(user_id: int) -> str:
    return ROLE_ICONS[role_of(user_id)]


def is_staff(user_id: int) -> bool:
    return user_id in C.OWNER_IDS or user_id in _bot_admin_ids()


def staff_list() -> list:
    return sorted(_bot_admin_ids() - set(C.OWNER_IDS))


# --- Следующие функции пишут в БД: вызывать через db.arun(...) ---

def _save(ids: set):
    db.set_setting("bot_admins", json.dumps(sorted(ids)))
    if db.get_setting("saved_admin_ids"):
        db.delete_setting("saved_admin_ids")  # перенесено в bot_admins


def add_bot_admins(new_ids) -> int:
    ids = _bot_admin_ids()
    before = len(ids)
    ids.update(int(i) for i in new_ids if int(i) not in C.OWNER_IDS)
    _save(ids)
    return len(ids) - before


def remove_bot_admin(user_id: int) -> bool:
    ids = _bot_admin_ids()
    if user_id not in ids:
        return False
    ids.discard(user_id)
    _save(ids)
    return True

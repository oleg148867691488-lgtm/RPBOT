"""
AUTH.PY — роли и права. Владельцы и админы назначаются вручную в боте и хранятся в БД.

Роли:
- РАЗРАБОТЧИК (developer): 7184396483 (Cakemogus), закреплён в коде. Полный доступ везде:
  панель разработчика, чаты (/allowchat, /denychat, /access), темы сбора (/savechat, /saveworld),
  сброс мира и базы, управление ролями, кик игроков; лимиты /op и /terror не действуют.
  Не понижается.
- ВЛАДЕЛЕЦ (owner): назначается разработчиком вручную (/owner add или кнопкой в /player).
  Управляет только своим сервером и не на 100%: локальные админы (/addadmin, /deladmin,
  /promote, /demote), кик игроков, RP-модерация. НЕТ доступа к панели разработчика, чатам,
  темам сбора, очистке базы и сбросу мира.
- АДМИН (admin): назначается владельцем или разработчиком (/addadmin, /promote).
  Может: /menu, /stats, /tags, /facts, /find, /delfact, /export, /bulk, /year <год>,
  /clear_history, писать #факты в любом месте, лимиты вердиктов выше.
- ИГРОК (player): обычный участник.

Роли хранятся в настройках БД: bot_owners (владельцы) и bot_admins (админы).
"""

import json

import config as C
import database as db


def _read_ids(key: str) -> set:
    raw = db.get_setting(key)
    if not raw:
        return set()
    try:
        return {int(x) for x in json.loads(raw)}
    except (ValueError, TypeError):
        return set()


def _bot_owner_ids() -> set:
    """Владельцы, назначенные разработчиком вручную (без самого разработчика)."""
    return _read_ids("bot_owners") - set(C.DEVELOPER_IDS)


def _bot_admin_ids() -> set:
    """Админы из БД (без разработчика и владельцев)."""
    ids = _read_ids("bot_admins") | _read_ids("saved_admin_ids")
    return ids - _bot_owner_ids() - set(C.DEVELOPER_IDS)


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


def is_developer(user_id: int) -> bool:
    """Разработчик: полный доступ везде, не понижается и не кикается."""
    return user_id in C.DEVELOPER_IDS


def is_owner(user_id: int) -> bool:
    """Разработчик или владелец, назначенный вручную через /owner."""
    return is_developer(user_id) or user_id in _bot_owner_ids()


def is_db_owner(user_id: int) -> bool:
    """Владелец, назначенный вручную (не разработчик)."""
    return user_id in _bot_owner_ids()


def can_use_owner_panel(user_id: int) -> bool:
    """Панель разработчика (ow:*): только разработчик."""
    return is_developer(user_id)


def can_manage_chats(user_id: int) -> bool:
    """Разрешение/запрет чатов и доступ: только разработчик."""
    return is_developer(user_id)


def can_manage_admins(user_id: int) -> bool:
    """Повышение/понижение игроков и раздача локальной админки: владелец и разработчик."""
    return is_owner(user_id)


def can_reset_world(user_id: int) -> bool:
    """Опасные действия (очистка базы, сброс мира): только разработчик."""
    return is_developer(user_id)


def is_db_admin(user_id: int) -> bool:
    return user_id in _bot_admin_ids()


ROLE_ICONS = {"developer": "🛠", "owner": "👑", "admin": "🛡", "player": "🎮"}
ROLE_TITLES = {"developer": "🛠 Разработчик", "owner": "👑 Владелец",
               "admin": "🛡 Админ", "player": "🎮 Игрок"}


def role_of(user_id: int) -> str:
    if is_developer(user_id):
        return "developer"
    if is_db_owner(user_id):
        return "owner"
    if is_db_admin(user_id):
        return "admin"
    return "player"


def role_title(user_id: int) -> str:
    return ROLE_TITLES[role_of(user_id)]


def role_icon(user_id: int) -> str:
    return ROLE_ICONS[role_of(user_id)]


def is_staff(user_id: int) -> bool:
    return is_owner(user_id) or is_db_admin(user_id)


def developer_ids() -> list:
    return sorted(C.DEVELOPER_IDS)


def owner_ids() -> list:
    """Владельцы, назначенные вручную (без разработчика)."""
    return sorted(_bot_owner_ids())


def owner_all_ids() -> set:
    """Все владельцы + разработчик (для уведомлений)."""
    return set(C.DEVELOPER_IDS) | _bot_owner_ids()


def staff_ids() -> set:
    """Все, кому приходят служебные уведомления: разработчик, владельцы, админы."""
    return owner_all_ids() | _bot_admin_ids()


def staff_list() -> list:
    return sorted(_bot_admin_ids())


# --- Следующие функции пишут в БД: вызывать через db.arun(...) ---

def _save(ids: set):
    db.set_setting("bot_admins", json.dumps(sorted(ids)))
    if db.get_setting("saved_admin_ids"):
        db.delete_setting("saved_admin_ids")  # перенесено в bot_admins


def _save_owners(ids: set):
    db.set_setting("bot_owners", json.dumps(sorted(ids)))


def add_bot_owners(new_ids) -> int:
    """Назначить владельцев (только вручную разработчиком). Возвращает число новых."""
    owners = _bot_owner_ids()
    before = len(owners)
    owners.update(int(i) for i in new_ids if int(i) not in C.DEVELOPER_IDS)
    if owners == _bot_owner_ids():
        return 0
    _save_owners(owners)
    raw_admins = _read_ids("bot_admins") | _read_ids("saved_admin_ids")
    if raw_admins & owners:                   # владелец не дублируется в админах
        _save(raw_admins - owners)
    return len(owners) - before


def remove_bot_owner(user_id: int) -> bool:
    """Снять владельца (разработчика снять нельзя)."""
    uid = int(user_id)
    if uid in C.DEVELOPER_IDS:
        return False
    owners = _bot_owner_ids()
    if uid not in owners:
        return False
    owners.discard(uid)
    _save_owners(owners)
    return True


def add_bot_admins(new_ids) -> int:
    ids = _bot_admin_ids()
    before = len(ids)
    ids.update(int(i) for i in new_ids if int(i) not in C.DEVELOPER_IDS and int(i) not in _bot_owner_ids())
    _save(ids)
    return len(ids) - before


def remove_bot_admin(user_id: int) -> bool:
    if user_id in C.DEVELOPER_IDS or user_id in _bot_owner_ids():
        return False
    ids = _bot_admin_ids()
    if user_id not in ids:
        return False
    ids.discard(user_id)
    _save(ids)
    return True

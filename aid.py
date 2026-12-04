"""
AID.PY — как свободная страна (ИИ) отвечает на ПРОСЬБУ О ПОМОЩИ: гуманитарную, финансовую, военную (оружие, техника).

Решение считается игрой, а не только моделью (ИИ потом лишь пишет ответ под него), как у ультиматумов. Учитывается:
• кто просит и против кого воюет: слабый, на которого напали, получает охотнее; агрессор и тот, кто сильнее врага, — нет;
• отношения отвечающей страны с просящей: союз из реестра, один лагерь, жёсткое соперничество (Германия никогда не даст РФ танки),
  союзник врага, прямая война между ними;
• тип помощи: гуманитарную дают охотнее всего, деньги — реже, оружие — реже всего, и его дают не всем;
• возможности и страх: слабой стране нечем делиться, а сильный враг у границы отпугивает от оружия;
• агрессивность врага и общая безопасность соседей просящей.
"""
import random
import re

import aiwars
import geo
import world
from worldbank import ISO_RU

# ---------------------------------------------------------------- лагеря и соперничество (базовая картина мира)
WEST = set("USA CAN GBR FRA DEU ITA ESP PRT NLD BEL LUX DNK NOR ISL POL CZE SVK HUN ROU BGR GRC TUR HRV SVN EST LVA LTU "
           "ALB MKD MNE FIN SWE JPN KOR AUS NZL UKR MDA GEO IRL".split())
RUSSIA = set("RUS BLR PRK IRN SYR".split())
CHINA = {"CHN"}
CAMP = {**{i: "west" for i in WEST}, **{i: "ru" for i in RUSSIA}, **{i: "cn" for i in CHINA}}
# жёсткое соперничество: оружие исключено, даже гуманитарная помощь маловероятна; мягкое: оружие исключено (эмбарго), остальное можно
HARD_RIVAL = {("west", "ru"), ("ru", "west")}
SOFT_RIVAL = {("west", "cn"), ("cn", "west")}

KINDS = (
    ("военная", re.compile(r"оруж|вооруж|танк|снаряд|боеприпас|патрон|пво|зенитн|истребител|самол[её]т|вертол[её]т|ракет|дрон|беспилотн|"
                           r"артиллер|гаубиц|броне|бронетехник|техник\w* для армии|военн\w+ (?:помощ|поддержк|техник|поставк)|"
                           r"отправьте войска|пришлите войска|военн\w+ советник|разведданн", re.I)),
    ("финансовая", re.compile(r"кредит|заём|займ|деньги|денег|финанс\w+ (?:помощ|поддержк)|средств[ао]? на|инвестиц|транш|субсиди", re.I)),
    ("гуманитарная", re.compile(r"гуманитарн|продовольств|еда\b|еды\b|продукт|лекарств|медицин|медикамент|врач|госпитал|беженц|эвакуац|"
                                r"палатк|одеял|вода\b|воды\b|топлив|жильё|пострадавш|землетряс|наводнен|голод", re.I)),
)
_ENEMY_RE = re.compile(r"(?:против|от агрессии|агрессии со стороны|агрессор\w*|атак\w+ со стороны|нападени\w+)\s+(.{0,60})", re.I)


def aid_kind(text: str) -> str:
    """военная / финансовая / гуманитарная / общая (если не уточнено). Военная перекрывает остальные: просят оружие — это оружие."""
    for name, pat in KINDS:
        if pat.search(text or ""):
            return name
    return "общая"


def camp(iso: str):
    return CAMP.get(iso)


def rivalry(a: str, b: str) -> str:
    """'hard' / 'soft' / ''."""
    pair = (camp(a), camp(b))
    if pair in HARD_RIVAL:
        return "hard"
    if pair in SOFT_RIVAL:
        return "soft"
    return ""


def enemies_of(iso: str) -> list:
    """Страны, с которыми iso сейчас воюет (прямо, по списку войн)."""
    return [(b if a == iso else a) for a, b in world.wars() if iso in (a, b)]


def attacker_of(a: str, b: str):
    """Кто начал войну (в списке войн пара хранится как «объявивший, цель»); None — войны между ними нет."""
    for x, y in world.wars():
        if (x, y) == (a, b):
            return a
        if (x, y) == (b, a):
            return b
    return None


def requester_and_enemy(tgt: str, text: str, find_countries, my_country: str = None, author_country: str = None):
    """(просящая страна, враг | None). Просит — страна игрока/автора, иначе та, что воюет, иначе первая другая из текста."""
    others = [c for c in find_countries(text) if c != tgt]
    req = None
    for cand in (my_country, author_country):
        if cand and cand != tgt and (cand in others or not others):
            req = cand
            break
    enemy = None
    m = _ENEMY_RE.search(text or "")
    if m:
        named = [c for c in find_countries(m.group(1)) if c != tgt]
        enemy = named[0] if named else None
    if req is None:
        pool = [c for c in others if c != enemy]
        warring = [c for c in pool if enemies_of(c)]
        req = (warring or pool or [None])[0]
    if enemy == req:
        enemy = None
    if enemy is None and req:
        pool = [e for e in enemies_of(req) if e != tgt]
        enemy = pool[0] if pool else next((c for c in others if c != req), None)
    return req, enemy


def stance(tgt: str, req: str, enemy: str, kind: str):
    """Отношение отвечающей страны к просящей: (поправка к шансу, жёсткий_запрет, пояснения[])."""
    delta, why = 0.0, []
    if req in enemies_of(tgt):
        return 0.0, True, [f"{ISO_RU.get(tgt, tgt)} сама воюет с {ISO_RU.get(req, req)}"]
    rv = rivalry(tgt, req)
    if rv == "hard":
        why.append(f"жёсткое соперничество ({ISO_RU.get(tgt, tgt)} и {ISO_RU.get(req, req)} в противоборствующих лагерях)")
        return -0.5, kind in ("военная", "общая"), why
    if rv == "soft":
        why.append("эмбарго и холодные отношения")
        delta -= 0.1
        if kind == "военная":
            return delta, True, why
    allies = aiwars.allies_of(tgt)
    if req in allies:
        delta += 0.35
        why.append("союзник по реестру игры")
    elif camp(tgt) and camp(tgt) == camp(req):
        delta += 0.15
        why.append("один политический лагерь")
    if enemy:
        if enemy in allies:
            delta -= 0.6
            why.append(f"{ISO_RU.get(enemy, enemy)} — союзник отвечающей страны")
        else:
            re_rv = rivalry(tgt, enemy)
            if re_rv == "hard":
                delta += 0.22
                why.append(f"противник ({ISO_RU.get(enemy, enemy)}) — главный соперник отвечающей страны")
            elif re_rv == "soft":
                delta += 0.08
                why.append(f"противник ({ISO_RU.get(enemy, enemy)}) — соперник отвечающей страны")
            elif camp(tgt) and camp(tgt) == camp(enemy):
                delta -= 0.15
                why.append(f"противник из того же лагеря, что и отвечающая страна")
    return delta, False, why


def roll(kind: str, p_req, p_enemy, p_tgt, req, tgt, enemy, agg: int, stretched: bool):
    """Решение по расчёту: (решение, шанс, пояснение для ИИ и статистики)."""
    base = {"гуманитарная": 0.72, "финансовая": 0.5, "военная": 0.38}.get(kind, 0.55)
    delta, banned, why = stance(tgt, req, enemy, kind)
    if banned:                                                   # вражда/война/эмбарго: помощи не будет, остальные факторы неважны
        return "отклонено", 0.0, why
    p = base + delta
    notes = list(why)

    ratio = (p_enemy / p_req) if (p_req and p_enemy) else None        # во сколько раз враг сильнее просящей
    if enemy and ratio:
        if ratio >= 8:
            p += 0.25
            notes.append(f"просящая слабее врага примерно в {ratio:.0f} раз — её жалко")
        elif ratio >= 3:
            p += 0.18
            notes.append(f"враг сильнее просящей примерно в {ratio:.0f} раз")
        elif ratio >= 1.5:
            p += 0.08
        elif ratio <= 0.8:
            p -= 0.18 if kind != "гуманитарная" else 0.09
            notes.append("просящая сильнее врага — справится сама")
    elif not enemy:
        notes.append("войны с конкретным врагом не видно")
        if kind == "военная":
            p -= 0.15                                            # оружие «просто так» дают неохотно
    if enemy and agg:
        p += min(agg, 5) * 0.03
        notes.append(f"враг агрессивен (очки агрессии {agg})")
    if enemy:
        who = attacker_of(req, enemy)
        if who == req:
            p -= 0.30
            notes.append(f"просящая сама напала на {ISO_RU.get(enemy, enemy)} — помогать агрессору не хотят")
        elif who == enemy:
            p += 0.08
            notes.append("просящую атаковали первой")
        if geo.relation(tgt, req) == "border":
            p += 0.08
            notes.append("просящая — сосед, её падение опасно для отвечающей страны")
    if kind in ("военная", "общая") and p_tgt and p_enemy and p_enemy / p_tgt >= 3 and req not in aiwars.allies_of(tgt):
        p -= 0.22 if p_enemy / p_tgt >= 8 else 0.12
        notes.append("враг намного сильнее отвечающей страны — боятся его мести")
    if kind == "военная" and stretched:
        p -= 0.10
        notes.append("отвечающая страна сама воюет, оружие нужно ей")
    if kind == "военная" and p_tgt and p_req and p_tgt < 0.05 * p_req:
        p -= 0.15
        notes.append("у отвечающей страны мало чем делиться")
    if kind in ("военная", "общая") and camp(tgt) is None and not (req in aiwars.allies_of(tgt)):
        p -= 0.25                                                # нейтральные страны оружие в чужие войны не шлют
        notes.append("отвечающая страна нейтральна и оружие в чужие войны не шлёт")
    p = max(0.02, min(0.93 if kind == "гуманитарная" else 0.85, p))
    u = random.random()
    if u < p * 0.55:
        return "принято", p, notes
    if u < p:
        return "принято с условиями", p, notes
    if kind == "военная" and rivalry(tgt, req) != "hard" and p >= 0.15 and random.random() < 0.45:
        return "встречное предложение", p, notes + ["вместо оружия предложат гуманитарную помощь"]
    return ("отклонено" if random.random() < 0.65 else "затягивание"), p, notes

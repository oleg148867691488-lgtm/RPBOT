"""
WARSIM.PY — движок, который стоит ПОВЕРХ вердикта ИИ по войне.

1. Потери: доля участвовавших за ~10 дней боёв зависит от интенсивности (1–5), множитель /warloss и случайный разброс у каждой
   стороны (потери не бывают симметричными и «ровными»).
2. Случайные происшествия хода: взрыв склада, огонь по своим, засада на колонну, дезертирство, болезнь, разрушенный мост,
   сдача окружённых, прорыв в тыл и т. д. Бросок делает движок ДО обращения к ИИ: ИИ обязан вписать их в хронологию,
   а цифры (потери, замедление, напряжение) применяет код — нейросеть их не подменит.
"""
import random

import database as db

# доля участвовавших, которую сторона теряет за ~10 дней боёв (убитые + раненые + пленные) при интенсивности 1–5
LOSS_BASE = {1: 0.010, 2: 0.030, 3: 0.075, 4: 0.140, 5: 0.240}
KILLED_SHARE, WOUNDED_SHARE = 0.27, 0.58          # остальное — пленные и пропавшие


def loss_scale() -> float:
    """Множитель потерь для всего мира (настройка /warloss, 1.0 — как задано таблицей)."""
    try:
        return max(0.3, min(5.0, float(db.get_setting("war_loss_scale", "1.0"))))
    except (TypeError, ValueError):
        return 1.0


def base_rate(intensity: int) -> float:
    return LOSS_BASE[max(1, min(5, int(intensity)))]


def noise(rng=random) -> float:
    """Случайный разброс потерь стороны: ±20–30%, изредка до ×1.6 (неудачный день) или ×0.65 (удачный)."""
    return max(0.65, min(1.6, rng.lognormvariate(0.0, 0.22)))


# ---------------------------------------------------------------- происшествия
# role: att — случается с наступающим, def — с обороняющимся, any — с любой стороной, both — с обеими
# frac — доля личного состава стороны (общей численности); kind: combat | sick | missing | none
# mod — множитель боевых потерь стороны в этом ходе; adv — множитель продвижения наступающего;
# opp — потери противника той же стороны (доля его численности); tension — рост напряжения у «виновной» стороны
INCIDENTS = [
    dict(id="depot", w=8, role="any", text="Взрыв и пожар на складе боеприпасов в тылу стороны «{s}»",
         frac=(0.004, 0.010), kind="combat", adv=0.90, equip="склад боеприпасов и часть запасов", min_int=1),
    dict(id="friendly", w=7, role="any", text="Огонь по своим из-за ошибки координации у стороны «{s}»",
         frac=(0.002, 0.006), kind="combat", adv=1.0, min_int=2),
    dict(id="convoy", w=8, role="any", text="Колонна снабжения стороны «{s}» попала в засаду на тыловой дороге",
         frac=(0.001, 0.004), kind="combat", adv=0.85, equip="грузовики и снабжение колонны", min_int=1),
    dict(id="fuel", w=6, role="att", text="У наступающей стороны «{s}» перебои с топливом и боеприпасами: части встали",
         frac=0, kind="none", adv=0.70, min_int=2),
    dict(id="desert", w=5, role="any", text="Массовое дезертирство и самовольный отход частей стороны «{s}»",
         frac=(0.004, 0.012), kind="missing", adv=0.95, min_int=2),
    dict(id="disease", w=5, role="any", text="Вспышка болезни в войсках стороны «{s}» (антисанитария, холод или жара)",
         frac=(0.003, 0.009), kind="sick", adv=0.95, min_int=1),
    dict(id="bridge", w=6, role="att", text="Разрушена ключевая переправа на пути наступления стороны «{s}»",
         frac=0, kind="none", adv=0.75, min_int=2),
    dict(id="shootdown", w=5, role="any", text="Собственная ПВО стороны «{s}» по ошибке сбила свой самолёт",
         frac=(0.0005, 0.0015), kind="combat", adv=1.0, equip="самолёт с экипажем", min_int=2),
    dict(id="commander", w=4, role="any", text="Потерян командир крупного соединения стороны «{s}», управление нарушено",
         frac=(0.001, 0.003), kind="combat", mod=1.15, adv=0.90, min_int=3),
    dict(id="surrender", w=5, role="def", text="Окружённая группировка обороняющейся стороны «{s}» сложила оружие",
         frac=(0.008, 0.025), kind="missing", adv=1.10, min_int=3, need_att=True),
    dict(id="breakthrough", w=5, role="att", text="Штурмовая группа стороны «{s}» прорвалась в тыл и сорвала управление обороной",
         frac=0, kind="none", adv=1.25, opp=(0.003, 0.008), min_int=3),
    dict(id="storm", w=5, role="both", text="Шторм, ливень или метель сорвали действия обеих сторон",
         frac=(0.001, 0.003), kind="sick", adv=0.80, min_int=1),
    dict(id="sabotage", w=5, role="any", text="Диверсия на железной дороге в тылу стороны «{s}»: снабжение нарушено",
         frac=(0.0005, 0.002), kind="combat", adv=0.85, min_int=1),
    dict(id="cyber", w=4, role="any", text="Кибератака нарушила связь и управление у стороны «{s}»",
         frac=0, kind="none", mod=1.10, adv=0.90, min_int=2),
    dict(id="defector", w=3, role="any", text="Перебежчик передал противнику планы стороны «{s}»",
         frac=(0.002, 0.006), kind="missing", mod=1.15, adv=1.0, min_int=2),
    dict(id="raid", w=4, role="any", text="Удачный рейд стороны «{s}» по тылам противника: захвачены склады",
         frac=0, kind="none", adv=1.0, opp=(0.002, 0.006), opp_equip="склады и запасы", min_int=2),
    dict(id="civilians", w=4, role="any", text="Инцидент с гражданским населением в зоне действий стороны «{s}»: международная реакция",
         frac=0, kind="none", adv=0.95, tension=(2.0, 4.0), min_int=2),
    dict(id="reserves", w=4, role="any", text="Резервы стороны «{s}» прибыли раньше срока",
         frac=0, kind="none", adv=1.0, reinf=(0.01, 0.03), min_int=1),
]


def _split(kind: str) -> tuple:
    """Как делятся потери происшествия: (убитые, раненые, пленные/пропавшие)."""
    return {"combat": (0.35, 0.60, 0.05), "sick": (0.08, 0.92, 0.0), "missing": (0.0, 0.0, 1.0)}.get(kind, (0.0, 0.0, 0.0))


def roll(names: dict, atk, intensity_guess: int, days: int, rng=random) -> list:
    """Бросок происшествий хода. names={'A': ..., 'B': ...}; atk — 'A'|'B'|None (догадка по ходам игроков).
    Возвращает список готовых происшествий: {id, side('A'|'B'|'both'), text, eff} — eff считается позже, по численности."""
    p = min(0.90, 0.28 + 0.12 * intensity_guess)              # шанс хотя бы одного происшествия
    p *= min(1.25, 0.8 + days / 40)                           # долгий ход — больше шансов
    chances = [p, p * 0.40, p * 0.15]
    out, used = [], set()
    for ch in chances:
        if rng.random() >= min(0.95, ch):
            break
        pool = [i for i in INCIDENTS if i["id"] not in used and intensity_guess >= i.get("min_int", 1)
                and (atk in ("A", "B") or (i["role"] in ("any", "both") and not i.get("need_att")))]
        if not pool:
            break
        inc = rng.choices(pool, weights=[i["w"] for i in pool], k=1)[0]
        used.add(inc["id"])
        if inc["role"] == "both":
            side = "both"
        elif inc["role"] == "att":
            side = atk
        elif inc["role"] == "def":
            side = "B" if atk == "A" else "A"
        else:
            side = rng.choice(["A", "B"])
        text = inc["text"].format(s=names.get(side, "")) if side != "both" else inc["text"]
        out.append({"id": inc["id"], "side": side, "text": text, "spec": inc})
    return out


def effects(inc: dict, S: dict, rng=random) -> dict:
    """Числа происшествия по численности сторон S={'A': N, 'B': N}:
    loss[A|B] = {killed, wounded, captured}, mod[A|B], adv (множитель продвижения), tension[A|B], reinf[A|B], equip[A|B]."""
    spec, side = inc["spec"], inc["side"]
    eff = {"loss": {"A": {"killed": 0, "wounded": 0, "captured": 0}, "B": {"killed": 0, "wounded": 0, "captured": 0}},
           "mod": {"A": 1.0, "B": 1.0}, "adv": spec.get("adv", 1.0), "tension": {"A": 0.0, "B": 0.0},
           "reinf": {"A": 0, "B": 0}, "equip": {"A": "", "B": ""}}
    sides = ["A", "B"] if side == "both" else [side]

    def add(k, frac_rng, kind):
        n = int(max(S.get(k) or 0, 0) * rng.uniform(*frac_rng))
        ks, ws, cs = _split(kind)
        eff["loss"][k]["killed"] += int(n * ks)
        eff["loss"][k]["wounded"] += int(n * ws)
        eff["loss"][k]["captured"] += int(n * cs)

    for k in sides:
        if spec.get("frac"):
            add(k, spec["frac"], spec["kind"])
        eff["mod"][k] = spec.get("mod", 1.0)
        if spec.get("equip"):
            eff["equip"][k] = spec["equip"]
        if spec.get("tension"):
            eff["tension"][k] = round(rng.uniform(*spec["tension"]), 1)
        if spec.get("reinf"):
            eff["reinf"][k] = int(max(S.get(k) or 0, 0) * rng.uniform(*spec["reinf"]))
    if spec.get("opp") and side in ("A", "B"):
        other = "B" if side == "A" else "A"
        add(other, spec["opp"], "combat")
        if spec.get("opp_equip"):
            eff["equip"][other] = spec["opp_equip"]
    return eff


def numbers(eff: dict, names: dict) -> str:
    """Цифры происшествия для отчёта (считает движок): потери, темп, подкрепления, напряжение."""
    parts = []
    for k in ("A", "B"):
        l = eff["loss"][k]
        n = l["killed"] + l["wounded"] + l["captured"]
        if n:
            parts.append(f"{names[k]}: −{n:,}".replace(",", " "))
    if abs(eff["adv"] - 1) > 0.05:
        parts.append(f"темп наступления ×{eff['adv']:.2f}".replace(".00", "").rstrip("0"))
    for k in ("A", "B"):
        if eff["reinf"][k]:
            parts.append(f"{names[k]}: подкрепления +{eff['reinf'][k]:,}".replace(",", " "))
        if eff["tension"][k]:
            parts.append(f"напряжение {names[k]} +{eff['tension'][k]:g}")
    return "; ".join(parts)


def prompt_block(incs: list) -> str:
    """Текст для ИИ: происшествия, которые обязаны попасть в хронологию."""
    if not incs:
        return ""
    lines = [f"{i}. {x['text']}" for i, x in enumerate(incs, 1)]
    return ("СЛУЧАЙНЫЕ ПРОИСШЕСТВИЯ ХОДА (их бросил движок игры; ты их НЕ придумываешь, НЕ отменяешь и НЕ меняешь сторону; вплети каждое в "
            "хронологию turn_summary и в incidents — одной фразой с местом и обстоятельствами, подходящими театру и эпохе; "
            "цифры потерь от них добавит движок, в losses их не дублируй):\n" + "\n".join(lines) + "\n")


def estimate(moves: list, iso_of, atk_re) -> tuple:
    """Догадка до обращения к ИИ: (кто наступает 'A'|'B'|None, интенсивность 1–3) по ходам игроков."""
    cnt = {"A": 0, "B": 0}
    for m in moves:
        k = iso_of(m)
        if k in cnt and atk_re.search(m["text"] or ""):
            cnt[k] += 1
    atk = None if cnt["A"] == cnt["B"] else ("A" if cnt["A"] > cnt["B"] else "B")
    return atk, (3 if (cnt["A"] or cnt["B"]) else 1)


# ---------------------------------------------------------------- команда /warloss

async def warloss_command(update, context):
    """/warloss — показать множитель потерь; /warloss 1.5 — изменить (0.3–5)."""
    from auth import is_staff
    from tg import safe_reply
    msg = update.effective_message
    if not is_staff(update.effective_user.id):
        return
    if context.args:
        try:
            v = float(context.args[0].replace(",", "."))
            if not 0.3 <= v <= 5:
                raise ValueError
        except ValueError:
            await safe_reply(msg, "Пример: <code>/warloss 1.5</code> (от 0.3 до 5; 1 — по умолчанию).")
            return
        await db.arun(db.set_setting, "war_loss_scale", str(v))
    k = loss_scale()
    ex = 120_000                                              # 200 тыс. в строю → около 120 тыс. участвуют в боях
    rows = "\n".join(f"• интенсивность {i}: ≈ {int(ex * LOSS_BASE[i] * k):,} с каждой стороны".replace(",", " ") for i in (2, 3, 4, 5))
    await safe_reply(msg, f"⚔️ <b>Множитель потерь в войнах: ×{k:g}</b> (<code>/warloss 0.3–5</code>)\n"
                          f"<i>Пример: 200 тыс. против 200 тыс., в боях участвует ≈ 120 тыс., 10 дней РП:</i>\n{rows}\n"
                          "<i>Плюс случайный разброс у каждой стороны. Роль «нападающий/обороняющийся» сама по себе не даёт "
                          "постоянного бонуса к потерям: они зависят от сил, укреплений, местности, снабжения, погоды и окружения.</i>")

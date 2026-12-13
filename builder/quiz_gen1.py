"""The Gen 1 question bank for Quiz for All.

142 templates in Stadium 2's three pools (23 Easy, 47 Normal, 72 Hard).  Each
one takes the place of the Stadium 2 template with the same position and keeps
its shape: the same kind of key (text, picture, silhouette, cry or none), the
same answer style (words or Pokemon icons) and about the same difficulty.  The
comment above each one names the Stadium 2 template id it stands in for.

Only the original 151 Pokemon appear.  Facts follow Pokemon Red, Blue and
Yellow: a question is only asked where all three agree, unless it names the
version.  Pokemon, move and type facts come from tables/quiz/gen1_facts.json,
which tools/quiz_gen1_facts.py extracts from the pret/pokered and
pret/pokeyellow disassemblies; the rest (gyms, gifts, prizes, trades, marts)
is written out below with the disassembly file it was checked against.

The sentences are this project's own words.  Names and numbers that Stadium 2
already has are taken from the user's ROM at build time (builder/quiz.py).
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path

from .quiz import KIND_CRY, KIND_NONE, KIND_PICTURE, KIND_SILHOUETTE, KIND_TEXT, Ref, Template

FACTS_PATH = Path(__file__).resolve().parent.parent / "tables" / "quiz" / "gen1_facts.json"

# Stadium 2's type names, in its text bank 12 order.
S2_TYPES = [
    "NORMAL",
    "FIGHTING",
    "FLYING",
    "POISON",
    "GROUND",
    "ROCK",
    "BUG",
    "GHOST",
    "STEEL",
    "???",
    "FIRE",
    "WATER",
    "GRASS",
    "ELECTRIC",
    "PSYCHIC",
    "ICE",
    "DRAGON",
]
GEN1_TYPES = [t for t in S2_TYPES if t not in ("STEEL", "???")]

# Stadium 2's own quiz never shows these as a picture or silhouette (its
# picture key list leaves them out), nor these by cry; the Gen 1 bank does the same.
NO_PICTURE = {4, 5, 6, 7, 8, 15, 49, 92, 93, 109, 110, 126, 134, 144, 146}
NO_CRY = {81, 82, 92, 93, 94}

VERSIONS = ("red_blue", "yellow")


@cache
def facts() -> dict:
    return json.loads(FACTS_PATH.read_text(encoding="utf-8"))


def _p(version: str, d: int) -> dict:
    return facts()[version]["pokemon"][str(d)]


@cache
def dex_of() -> dict[str, int]:
    return {_p("red_blue", d)["name"]: d for d in range(1, 152)}


def M(name: str) -> int:
    """Pokemon number from the disassembly's constant name (NIDORAN_F, MR_MIME)."""
    return dex_of()[name]


def mons(*names: str) -> list[int]:
    return [M(n) for n in names]


ALL = list(range(1, 152))


def same(field: str, d: int):
    a, b = (_p(v, d)[field] for v in VERSIONS)
    if a != b:
        raise ValueError("Red/Blue and Yellow differ on %s of #%d" % (field, d))
    return a


def type_names(d: int) -> list[str]:
    return ["PSYCHIC" if t == "PSYCHIC_TYPE" else t for t in same("types", d)]


def type_text(d: int) -> str:
    return "/".join(type_names(d))


def T(name: str) -> Ref:
    return ("type", S2_TYPES.index(name))


def move_id(name: str) -> int:
    return facts()["red_blue"]["moves"][name]["id"]


def MV(name: str) -> Ref:
    return ("move", move_id(name))


def move(name: str) -> dict:
    a, b = (facts()[v]["moves"][name] for v in VERSIONS)
    if a != b:
        raise ValueError("move %s differs between versions" % name)
    return a


def height_in(d: int) -> int:
    ft, inch = same("height", d)
    return 12 * ft + inch


def height_text(d: int) -> str:
    ft, inch = same("height", d)
    return "%d' %d\"" % (ft, inch)


def weight_text(d: int) -> str:
    return "%.1f " % (same("weight10", d) / 10)


def weight(d: int) -> int:
    return same("weight10", d)


def evolutions(d: int) -> list[dict]:
    return same("evolves", d)


@cache
def prevo() -> dict[int, int]:
    out = {}
    for d in ALL:
        for e in evolutions(d):
            out[e["to"]] = d
    return out


def family(d: int) -> set[int]:
    root = d
    while root in prevo():
        root = prevo()[root]
    out, todo = set(), [root]
    while todo:
        x = todo.pop()
        out.add(x)
        todo += [e["to"] for e in evolutions(x)]
    return out


def stage_after(d: int, steps: int) -> int | None:
    cur = d
    for _ in range(steps):
        ev = evolutions(cur)
        if len(ev) != 1:
            return None
        cur = ev[0]["to"]
    return cur


def level_moves(d: int, version: str) -> set[str]:
    """Moves learned on levelling up, counting the moves it starts with."""
    p = _p(version, d)
    return {m for _, m in p["learnset"]} | set(p["start_moves"])


def any_moves(d: int, version: str) -> set[str]:
    p = _p(version, d)
    return level_moves(d, version) | set(p["tmhm"])


def family_can_learn(d: int, mv: str) -> bool:
    """d, or a Pokemon it evolves from, learns mv in any version by any means."""
    chain = [d]
    while chain[-1] in prevo():
        chain.append(prevo()[chain[-1]])
    return any(mv in any_moves(x, v) for x in chain for v in VERSIONS)


def wild_in(version: str, *maps: str) -> set[int]:
    w = facts()["wild"][version]
    out: set[int] = set()
    for name, mons_ in w.items():
        if any(name.startswith(m) for m in maps):
            out |= set(mons_)
    return out


def wild_all(*maps: str) -> set[int]:
    """Found there in Red, Blue and Yellow."""
    return wild_in("red", *maps) & wild_in("blue", *maps) & wild_in("yellow", *maps)


def wild_any(*maps: str) -> set[int]:
    return wild_in("red", *maps) | wild_in("blue", *maps) | wild_in("yellow", *maps)


def everywhere() -> set[int]:
    return wild_all("")


def names(ds) -> set[str]:
    """Display names are resolved from the ROM; for checker predicates we
    compare Pokemon by number, so return the numbers as text keys."""
    return {"#%d" % d for d in ds}


# -- template helpers ---------------------------------------------------------------


def picture(
    kind: str, keys: list[int], answer=None, pool=None, icons=False, q="What is this POKéMON?"
):
    keys = (
        [k for k in keys if k not in NO_PICTURE]
        if kind != KIND_CRY
        else [k for k in keys if k not in NO_CRY]
    )
    true = [answer(k) for k in keys] if answer else list(keys)
    return Template(q, kind, true=true, false=pool or list(true), keys=keys, icons=icons)


def parallel(q, code, keys, true, false=None, icons=False, correct=None, note=""):
    return Template(
        q,
        KIND_TEXT,
        true=list(true),
        false=list(false if false is not None else true),
        keys=list(keys),
        code=code,
        icons=icons,
        correct=correct,
        note=note,
    )


def hidden(q, true, false, icons=True, correct=None, note=""):
    """A question without a visible key: the drawn key picks the answer.  The
    keys are the answers themselves (their text is never shown)."""
    return Template(
        q,
        KIND_TEXT,
        true=list(true),
        false=list(false),
        keys=list(true),
        code=15,
        icons=icons,
        correct=correct,
        note=note,
        hidden=True,
    )


def single(q, answer, pool, icons=True, note=""):
    return Template(
        q, KIND_NONE, true=[answer], false=[x for x in pool if x != answer], icons=icons, note=note
    )


def mon_correct(fn):
    """Wrap a key-index -> set of Pokemon numbers predicate for the checker,
    which compares display text: numbers are turned into names later."""
    fn.mon_numbers = True
    return fn


# -- shared lists --------------------------------------------------------------------

BADGES = [
    "BOULDERBADGE",
    "CASCADEBADGE",
    "THUNDERBADGE",
    "RAINBOWBADGE",
    "SOULBADGE",
    "MARSHBADGE",
    "VOLCANOBADGE",
    "EARTHBADGE",
]
# Gym order and facts: scripts/*Gym.asm (TMs), data/trainers/parties.asm.
GYMS = [
    ("PEWTER GYM", "BROCK", "ROCK", "BOULDER", "BIDE"),
    ("CERULEAN GYM", "MISTY", "WATER", "CASCADE", "BUBBLEBEAM"),
    ("VERMILION GYM", "LT. SURGE", "ELECTRIC", "THUNDER", "THUNDERBOLT"),
    ("CELADON GYM", "ERIKA", "GRASS", "RAINBOW", "MEGA_DRAIN"),
    ("FUCHSIA GYM", "KOGA", "POISON", "SOUL", "TOXIC"),
    ("SAFFRON GYM", "SABRINA", "PSYCHIC", "MARSH", "PSYWAVE"),
    ("CINNABAR GYM", "BLAINE", "FIRE", "VOLCANO", "FIRE_BLAST"),
    ("VIRIDIAN GYM", "GIOVANNI", "GROUND", "EARTH", "FISSURE"),
]
LEADERS = [g[1] for g in GYMS]
ELITE_FOUR = [("LORELEI", "ICE"), ("BRUNO", "FIGHTING"), ("AGATHA", "GHOST"), ("LANCE", "DRAGON")]
# Gym teams (the Viridian team is Giovanni's third party) in Red/Blue and in
# Yellow, from pret/pokered and pret/pokeyellow data/trainers/parties.asm.
GYM_TEAMS = {
    "BROCK": ({"GEODUDE", "ONIX"}, {"GEODUDE", "ONIX"}),
    "MISTY": ({"STARYU", "STARMIE"}, {"STARYU", "STARMIE"}),
    "LT. SURGE": ({"VOLTORB", "PIKACHU", "RAICHU"}, {"RAICHU"}),
    "ERIKA": ({"VICTREEBEL", "TANGELA", "VILEPLUME"}, {"TANGELA", "WEEPINBELL", "GLOOM"}),
    "KOGA": ({"KOFFING", "MUK", "WEEZING"}, {"VENONAT", "VENOMOTH"}),
    "SABRINA": ({"KADABRA", "MR_MIME", "VENOMOTH", "ALAKAZAM"}, {"ABRA", "KADABRA", "ALAKAZAM"}),
    "BLAINE": (
        {"GROWLITHE", "PONYTA", "RAPIDASH", "ARCANINE"},
        {"NINETALES", "RAPIDASH", "ARCANINE"},
    ),
    "GIOVANNI": (
        {"RHYHORN", "DUGTRIO", "NIDOQUEEN", "NIDOKING", "RHYDON"},
        {"DUGTRIO", "PERSIAN", "NIDOQUEEN", "NIDOKING", "RHYDON"},
    ),
}
E4_TEAMS = {  # identical in Red/Blue and Yellow
    "LORELEI": {"DEWGONG", "CLOYSTER", "SLOWBRO", "JYNX", "LAPRAS"},
    "BRUNO": {"ONIX", "HITMONCHAN", "HITMONLEE", "MACHAMP"},
    "AGATHA": {"GENGAR", "GOLBAT", "HAUNTER", "ARBOK"},
    "LANCE": {"GYARADOS", "DRAGONAIR", "AERODACTYL", "DRAGONITE"},
}
# Version exclusives (wild, Game Corner and gifts all counted): Red/Blue data/wild, prizes.asm.
ONLY_RED = mons(
    "EKANS",
    "ARBOK",
    "ODDISH",
    "GLOOM",
    "VILEPLUME",
    "MANKEY",
    "PRIMEAPE",
    "GROWLITHE",
    "ARCANINE",
    "SCYTHER",
    "ELECTABUZZ",
)
ONLY_BLUE = mons(
    "SANDSHREW",
    "SANDSLASH",
    "VULPIX",
    "NINETALES",
    "MEOWTH",
    "PERSIAN",
    "BELLSPROUT",
    "WEEPINBELL",
    "VICTREEBEL",
    "MAGMAR",
    "PINSIR",
)
# Celadon Game Corner Pokemon prizes, data/events/prizes.asm.
PRIZES = {
    "red": mons("ABRA", "CLEFAIRY", "NIDORINA", "DRATINI", "SCYTHER", "PORYGON"),
    "blue": mons("ABRA", "CLEFAIRY", "NIDORINO", "PINSIR", "DRATINI", "PORYGON"),
    "yellow": mons("ABRA", "VULPIX", "WIGGLYTUFF", "SCYTHER", "PINSIR", "PORYGON"),
}
# In-game trades in Red/Blue (data/events/trades.asm): nickname, you get, where.
TRADES_RB = [
    ("MARCEL", "MR_MIME", "ROUTE 2"),
    ("DUX", "FARFETCHD", "VERMILION CITY"),
    ("LOLA", "JYNX", "CERULEAN CITY"),
    ("DORIS", "ELECTRODE", "CINNABAR ISLAND"),
    ("CRINKLES", "TANGELA", "CINNABAR ISLAND"),
    ("SAILOR", "SEEL", "CINNABAR ISLAND"),
    ("MARC", "LICKITUNG", "ROUTE 18"),
    ("TERRY", "NIDORINA", "ROUTE 11"),
]
STONES = ["MOON STONE", "FIRE STONE", "THUNDERSTONE", "WATER STONE", "LEAF STONE"]
STONE_TEXT = {
    "MOON_STONE": "MOON STONE",
    "FIRE_STONE": "FIRE STONE",
    "THUNDER_STONE": "THUNDERSTONE",
    "WATER_STONE": "WATER STONE",
    "LEAF_STONE": "LEAF STONE",
}
TM_TEXT = ["TM%02d" % (i + 1) for i in range(50)] + ["HM%02d" % (i + 1) for i in range(5)]

PLACES = [
    "MT. MOON",
    "ROCK TUNNEL",
    "DIGLETT's CAVE",
    "POWER PLANT",
    "SEAFOAM ISLANDS",
    "VICTORY ROAD",
    "CERULEAN CAVE",
    "VIRIDIAN FOREST",
    "SAFARI ZONE",
    "POKéMON TOWER",
    "POKéMON MANSION",
    "SILPH CO.",
    "S.S. ANNE",
    "CINNABAR ISLAND",
]
CITIES = [
    "PALLET TOWN",
    "VIRIDIAN CITY",
    "PEWTER CITY",
    "CERULEAN CITY",
    "VERMILION CITY",
    "LAVENDER TOWN",
    "CELADON CITY",
    "FUCHSIA CITY",
    "SAFFRON CITY",
    "CINNABAR ISLAND",
]


# -- the colour and body-part questions (Stadium 2's own key words where it has them) --

COLOURS_A = (
    ["brown", "silver", "pink", "light blue"],
    mons("EEVEE", "MAGNEMITE", "EXEGGCUTE", "ARTICUNO"),
)
COLOURS_B = (["red", "yellow", "blue", "green"], mons("MAGIKARP", "PIKACHU", "POLIWAG", "CATERPIE"))
COLOURS_B2 = (
    ["red", "yellow", "blue", "green"],
    mons("CHARMELEON", "HYPNO", "VAPOREON", "SCYTHER"),
)
COLOURS_C = (
    ["white", "gray", "brown", "yellow", "green"],
    mons("DEWGONG", "ONIX", "KABUTOPS", "PSYDUCK", "METAPOD"),
)


def colour_q(q, colours, n=None):
    keys, true = colours
    if n:
        keys, true = keys[:n], true[:n]
    return parallel(q, 47, keys, true, icons=True)


BODY = [  # Stadium 2's key strings, Gen 1 answers
    ("is big and sleeps a lot", "SNORLAX"),
    ("has a flame on the tip of its\ntail", "CHARMANDER"),
    ("has a swirl on its stomach", "POLIWAG"),
    ("has mushrooms growing from\nit", "PARAS"),
    ("carries an egg on its\nstomach", "CHANSEY"),
    ("holds a child in its pouch", "KANGASKHAN"),
    ("has a long tongue", "LICKITUNG"),
    ("has a hard shell", "CLOYSTER"),
    ("has a big pair of pincers", "KINGLER"),
    ("always holds a stick", "FARFETCHD"),
    ("has a bud on its back", "IVYSAUR"),
    ("has a coin on its forehead", "MEOWTH"),
]
BODY_EXTRA = mons("PSYDUCK", "DIGLETT", "MAGIKARP", "ZUBAT")


def body_q():
    keys = [k for k, _ in BODY]
    true = [M(n) for _, n in BODY]
    return parallel("Which POKéMON #15?", 15, keys, true, true + BODY_EXTRA, icons=True)


MINIGAMES = [  # Stadium 1 mini-games, plus Stadium 2 games played by a Gen 1 Pokemon
    ("jumps using SPLASH", "MAGIKARP"),
    ("races on a track", "RATTATA"),
    ("uses HYPNOSIS", "DROWZEE"),
    ("eats sushi", "LICKITUNG"),
    ("is thrown at DIGLETT", "EKANS"),
    ("digs a hole", "SANDSHREW"),
    ("explores a cave", "GOLBAT"),
    ("uses CUT", "PINSIR"),
    ("plays BARRIER BALL", "MR_MIME"),
    ("catches eggs", "CHANSEY"),
    ("dashes toward fruit", "EEVEE"),
]


def minigame_q():
    return parallel(
        "Which POKéMON #15\nin a Mini-Game?",
        15,
        [k for k, _ in MINIGAMES],
        [M(n) for _, n in MINIGAMES],
        icons=True,
    )


# -- facts-driven templates ------------------------------------------------------------


def evolves_once_keys() -> list[int]:
    return [d for d in ALL if len(evolutions(d)) == 1]


def evolves_twice_keys() -> list[int]:
    return [d for d in ALL if d not in prevo() and stage_after(d, 2)]


def type_all_q():
    keys = ALL
    return parallel("#64 is which type of POKéMON?", 64, keys, [type_text(d) for d in keys])


def single_type_q():
    picks = {}
    for d in ALL:
        ts = type_names(d)
        if len(ts) == 1 and ts[0] not in picks:
            picks[ts[0]] = d
    want = [
        "BUG",
        "NORMAL",
        "FIGHTING",
        "DRAGON",
        "ELECTRIC",
        "PSYCHIC",
        "GRASS",
        "POISON",
        "WATER",
        "FIRE",
        "GROUND",
    ]
    keys = [picks[t] for t in want]
    return parallel("What type is #64?", 64, keys, [T(t) for t in want], [T(t) for t in GEN1_TYPES])


def category_q():
    keys = ALL
    return parallel(
        "What category is #64 listed as\nin the POKéDEX?",
        64,
        keys,
        [same("category", d) for d in keys],
    )


def category_icon_q():
    by: dict[str, list[int]] = {}
    for d in ALL:
        by.setdefault(same("category", d), []).append(d)
    keys = [c for c, ds in sorted(by.items(), key=lambda x: x[1][0]) if len(ds) == 1]
    true = [by[c][0] for c in keys]
    return parallel("In the POKéDEX, which of these is a\n#65 POKéMON?", 65, keys, true, icons=True)


def stone_result_q():
    keys, true = [], []
    for d in ALL:
        for e in evolutions(d):
            if e["how"] == "item" and d != M("EEVEE"):
                keys.append(e["to"])
                true.append(STONE_TEXT[e["item"]])
    for d, stone in (
        (M("VAPOREON"), "WATER STONE"),
        (M("JOLTEON"), "THUNDERSTONE"),
        (M("FLAREON"), "FIRE STONE"),
    ):
        keys.append(d)
        true.append(stone)
    return parallel(
        "Which of these items is required for a\nPOKéMON to evolve into #64?",
        64,
        keys,
        true,
        STONES,
    )


def stone_user_q():
    keys, true = [], []
    for d in ALL:
        ev = evolutions(d)
        if ev and all(e["how"] == "item" for e in ev) and len(ev) == 1:
            keys.append(d)
            true.append(STONE_TEXT[ev[0]["item"]])
    return parallel("Which item makes #64 evolve?", 64, keys, true, STONES)


def stone_users_q():
    """Which POKEMON evolves with a <stone>?"""
    keys, true = [], []
    users = set()
    for d in ALL:
        for e in evolutions(d):
            if e["how"] == "item":
                keys.append(STONE_TEXT[e["item"]])
                true.append(d)
                users.add(d)
    pool = [d for d in ALL if d not in users and evolutions(d)]

    def correct(k):
        return {
            "#%d" % d
            for d in ALL
            for e in evolutions(d)
            if e["how"] == "item" and STONE_TEXT[e["item"]] == keys[k]
        }

    return parallel(
        "Which POKéMON evolves when you use\na #65 on it?",
        65,
        keys,
        true,
        pool,
        icons=True,
        correct=mon_correct(correct),
    )


def dual_type_q():
    picks: dict[str, int] = {}
    for d in ALL:
        if len(type_names(d)) == 2:
            picks.setdefault(type_text(d), d)
    keys = list(picks)
    true = [picks[k] for k in keys]

    def correct(k):
        return {"#%d" % d for d in ALL if type_text(d) == keys[k]}

    return parallel(
        "Which of the following is a\n#15-type POKéMON?",
        15,
        keys,
        true,
        icons=True,
        correct=mon_correct(correct),
    )


def dual_type_easy_q():
    want = ["CHARIZARD", "GENGAR", "CLOYSTER", "EXEGGUTOR", "DRAGONITE", "GOLEM"]
    keys = [type_text(M(n)) for n in want]

    def correct(k):
        return {"#%d" % d for d in ALL if type_text(d) == keys[k]}

    return parallel(
        "Which of the following is a\n#15-type POKéMON?",
        15,
        keys,
        mons(*want),
        icons=True,
        correct=mon_correct(correct),
    )


def other_type_q(known: str):
    keys = [d for d in ALL if len(type_names(d)) == 2 and known in type_names(d)]
    # one Pokemon per other type keeps it varied
    seen, ks = set(), []
    for d in keys:
        other = [t for t in type_names(d) if t != known][0]
        if other not in seen:
            seen.add(other)
            ks.append(d)
    true = [T([t for t in type_names(d) if t != known][0]) for d in ks]
    return parallel(
        "#64 has two types. One is\n%s. What is the other type?" % known,
        64,
        ks,
        true,
        [T(t) for t in GEN1_TYPES if t != known],
    )


def size_sets():
    big = sorted(
        (d for d in ALL if height_in(d) >= 6 * 12 + 7 and weight(d) >= 2000),
        key=height_in,
        reverse=True,
    )
    small = sorted((d for d in ALL if height_in(d) <= 12 + 4 and weight(d) <= 200), key=height_in)
    mid = [d for d in ALL if 3 * 12 <= height_in(d) <= 4 * 12 + 11 and 300 <= weight(d) < 2000]
    return big, small, mid


def biggest_q(smallest=False):
    big, small, _ = size_sets()
    big, small = big[:14], small[:33]
    if smallest:
        return hidden("Which of these is the smallest POKéMON?", small, big)
    return hidden("Which of these is the biggest POKéMON?", big, small)


def larger_q(smaller=False):
    big, small, mid = size_sets()
    keys = mid[::3][:12]
    t = small if smaller else big
    f = big if smaller else small
    true = [t[i % len(t)] for i in range(len(keys))]
    word = "smaller" if smaller else "larger"
    return parallel("Which POKéMON is %s than\n#64?" % word, 64, keys, true, f[:14], icons=True)


def dex_number_q():
    return parallel("What is #64's\nPOKéDEX number?", 64, ALL, [str(d) for d in ALL])


def weight_q():
    return parallel("How many pounds does\n#64 weigh?", 64, ALL, [weight_text(d) for d in ALL])


def height_q():
    keys = mons("DRATINI", "DRAGONAIR", "DRAGONITE", "ONIX", "GYARADOS", "SNORLAX")
    return parallel("What is #64's height?", 64, keys, [height_text(d) for d in keys])


def evo_level_q():
    picks: dict[int, int] = {}
    for d in ALL:
        ev = evolutions(d)
        if len(ev) == 1 and ev[0]["how"] == "level":
            picks.setdefault(ev[0]["level"], d)
    want = [16, 18, 20, 22, 25, 28, 30, 31, 32, 34, 36, 38, 40, 42]
    keys = [picks[lv] for lv in want if lv in picks]
    true = [str(evolutions(d)[0]["level"]) for d in keys]
    return parallel("At what level does #64 evolve?", 64, keys, true)


def trade_evo_q():
    users = [d for d in ALL if any(e["how"] == "trade" for e in evolutions(d))]
    pool = [d for d in ALL if d not in users]
    return hidden("Which POKéMON evolves when it is\ntraded?", users, pool)


def no_evolution_q():
    loners = [d for d in ALL if family(d) == {d}]
    evolvers = [d for d in ALL if evolutions(d)]
    return hidden("Which of these POKéMON never\nevolves?", loners[:16], evolvers)


def signature_move_q():
    """Moves only one Pokemon family can learn; answers the Pokemon."""
    keys, true = [], []
    for name, _mv in sorted(facts()["red_blue"]["moves"].items(), key=lambda x: x[1]["id"]):
        if name in ("STRUGGLE", "STRUGGLE_"):
            continue
        learners = [d for d in ALL if family_can_learn(d, name)]
        fams = {min(family(d)) for d in learners}
        if len(fams) == 1 and len(learners) == 1:
            keys.append(MV(name))
            true.append(learners[0])
    learners_of = {}
    for k in keys:
        learners_of[k] = {"#%d" % d for d in ALL if family_can_learn(d, _move_name(k))}

    def correct(k):
        return learners_of[keys[k]]

    return parallel(
        "Which POKéMON can learn\n#65?",
        65,
        keys[:14],
        true[:14],
        icons=True,
        correct=mon_correct(correct),
    )


def _move_name(ref) -> str:
    for name, mv in facts()["red_blue"]["moves"].items():
        if mv["id"] == ref[1]:
            return name
    raise KeyError(ref)


def level_move_q():
    """Moves that exactly one Pokemon learns by levelling up (in every version)."""
    keys, true = [], []
    for name in sorted(facts()["red_blue"]["moves"], key=lambda n: move_id(n)):
        lv = [d for d in ALL if any(name in level_moves(d, v) for v in VERSIONS)]
        both = [d for d in lv if all(name in level_moves(d, v) for v in VERSIONS)]
        if len(lv) == 1 and both:
            keys.append(name)
            true.append(both[0])
    learners = {n: {d for d in ALL if any(n in level_moves(d, v) for v in VERSIONS)} for n in keys}
    all_learners = set().union(*learners.values())
    pool = [d for d in ALL if d not in all_learners][::7]

    def correct(k):
        return {"#%d" % d for d in learners[keys[k]]}

    return parallel(
        "Which POKéMON can learn\n#65 by leveling up?",
        65,
        [MV(n) for n in keys],
        true,
        pool,
        icons=True,
        correct=mon_correct(correct),
    )


def skull_bash_q():
    learners = {d for d in ALL if any("SKULL_BASH" in level_moves(d, v) for v in VERSIONS)}
    answer = M("SQUIRTLE")
    pool = [d for d in ALL if d not in learners]
    t = single("Which POKéMON can learn SKULL BASH\nby leveling up?", answer, pool)
    return t


def tm_q():
    tms = facts()["red_blue"]["tms"] + facts()["red_blue"]["hms"]
    return parallel(
        "Which of the following moves can be\nlearned using #67?", 67, TM_TEXT, [MV(n) for n in tms]
    )


def move_power_q():
    want = [
        "BUBBLE",
        "CLAMP",
        "WATER_GUN",
        "BUBBLEBEAM",
        "KARATE_CHOP",
        "ROLLING_KICK",
        "SUBMISSION",
        "HI_JUMP_KICK",
        "SURF",
        "HYDRO_PUMP",
    ]
    return parallel(
        "What is #65's power?", 65, [MV(n) for n in want], [str(move(n)["power"]) for n in want]
    )


def move_pp_q(preamble=""):
    want = ["KARATE_CHOP", "ROLLING_KICK", "HI_JUMP_KICK", "DOUBLE_KICK", "MEGA_KICK"]
    q = (preamble + "How much PP\ndoes #65 have?") if preamble else "How much PP does\n#65 have?"
    return parallel(q, 65, [MV(n) for n in want], [str(move(n)["pp"]) for n in want])


def pp_all_q():
    want = [
        "SPIKE_CANNON",
        "TACKLE",
        "VICEGRIP",
        "HORN_ATTACK",
        "SLAM",
        "HYPER_BEAM",
        "BLIZZARD",
        "THUNDER_WAVE",
    ]
    return parallel(
        "How much PP does\n#65 have?", 65, [MV(n) for n in want], [str(move(n)["pp"]) for n in want]
    )


def no_effect_q():
    # data/types/type_matchups.asm, NO_EFFECT rows (Ghost on Psychic is the Gen 1 quirk)
    keys = ["NORMAL", "FIGHTING", "ELECTRIC", "GROUND"]
    true = ["GHOST", "GHOST", "GROUND", "FLYING"]
    return parallel(
        "#47-type moves have no effect on\nwhich type of POKéMON?",
        47,
        [T(k) for k in keys],
        [T(t) for t in true],
        [T(t) for t in GEN1_TYPES],
    )


def size_rank_q(which: str):
    group = mons("ELECTABUZZ", "MAGMAR", "JYNX", "MR_MIME")
    if which == "heaviest":
        ans = max(group, key=weight)
    elif which == "lightest":
        ans = min(group, key=weight)
    elif which == "tallest":
        ans = max(group, key=height_in)
    else:
        ans = min(group, key=height_in)
    vals = [weight(d) if which in ("heaviest", "lightest") else height_in(d) for d in group]
    if (
        len(set(vals)) != len(vals)
        and vals.count(weight(ans) if which in ("heaviest", "lightest") else height_in(ans)) > 1
    ):
        raise ValueError("tie in " + which)
    return single("Which of these is the %s POKéMON?" % which, ans, group)


def wild_q(keys_maps):
    """Which POKEMON can be caught in <place>?  Answers are there in every
    version; the wrong pool is found in none of the places in any version."""
    keys, true = [], []
    every = set()
    for text, maps in keys_maps:
        there = sorted(wild_all(*maps))
        every |= wild_any(*maps)
        for d in there:
            keys.append(text)
            true.append(d)
    pool = [d for d in sorted(wild_all("Route")) if d not in every]

    def correct(k):
        maps = dict(keys_maps)[keys[k]]
        return {"#%d" % d for d in wild_any(*maps)}

    return parallel(
        "Which POKéMON can be caught in\n#15?",
        15,
        keys,
        true,
        pool,
        icons=True,
        correct=mon_correct(correct),
    )


# -- the bank ---------------------------------------------------------------------------


def build_bank() -> dict[str, list[Template]]:
    pic, sil, cry = KIND_PICTURE, KIND_SILHOUETTE, KIND_CRY
    once = evolves_once_keys()
    twice = evolves_twice_keys()

    def evo1(kind):
        return picture(
            kind,
            once,
            answer=lambda d: evolutions(d)[0]["to"],
            icons=True,
            q="If this POKéMON evolves once,\nwhat will it be?",
        )

    def evo2(kind):
        return picture(
            kind,
            twice,
            answer=lambda d: stage_after(d, 2),
            icons=True,
            q="If this POKéMON evolves twice,\nwhat does it become?",
        )

    leaders_gym = parallel("Who is the #15 LEADER?", 15, [g[0] for g in GYMS], LEADERS)

    def leader_q(pre, skip):
        keys = [g[0] for g in GYMS if g[0] != skip]
        true = [g[1] for g in GYMS if g[0] != skip]
        return parallel(pre + "\nWho is the #15 LEADER?", 15, keys, true, LEADERS)

    gym_of = parallel("#15 is the GYM LEADER of\nwhich GYM?", 15, LEADERS, [g[0] for g in GYMS])
    badge_giver = parallel(
        "Who gives you the #65BADGE\nafter being defeated?", 65, [g[3] for g in GYMS], LEADERS
    )
    tails = parallel(
        "How many tails does\n#64 have?",
        64,
        mons("RATTATA", "TAUROS", "VULPIX", "NINETALES"),
        ["1", "3", "6", "9"],
    )

    def tails_pre(pre):
        return parallel(
            pre + " How many tails\ndoes #64 have?",
            64,
            mons("RATTATA", "TAUROS", "VULPIX", "NINETALES"),
            ["1", "3", "6", "9"],
        )

    def leaves(pre=""):
        q = (pre + " How many leaves\ndoes #64 have?") if pre else "How many leaves does\n#64 have?"
        return parallel(
            q, 64, mons("BELLSPROUT", "WEEPINBELL", "ODDISH"), ["2", "2", "5"], ["1", "2", "3", "5"]
        )

    def heads(pre=""):
        q = (pre + " How many heads\ndoes #64 have?") if pre else "How many heads does #64\nhave?"
        return parallel(
            q, 64, mons("PIKACHU", "DODUO", "DODRIO", "EXEGGCUTE"), ["1", "2", "3", "6"]
        )

    gym_team_keys, gym_team_true = [], []
    for leader in LEADERS:
        rb, y = GYM_TEAMS[leader]
        for n in sorted(rb & y):
            gym_team_keys.append(M(n))
            gym_team_true.append(leader)

    def gym_user_correct(k):
        d = gym_team_keys[k]
        return {lead for lead, (rb, y) in GYM_TEAMS.items() if _name(d) in rb | y}

    gym_user = parallel(
        "Which GYM LEADER uses #64\nin a GYM battle?",
        64,
        gym_team_keys,
        gym_team_true,
        LEADERS,
        correct=gym_user_correct,
    )
    e4_keys, e4_true = [], []
    for member, team in E4_TEAMS.items():
        for n in sorted(team):
            if sum(n in t for t in E4_TEAMS.values()) == 1:
                e4_keys.append(M(n))
                e4_true.append(member)
    e4_user = parallel(
        "Which ELITE FOUR member uses\n#64?", 64, e4_keys, e4_true, [m for m, _ in ELITE_FOUR]
    )

    def e4_user_pre(pre):
        return parallel(
            pre + " Which\nELITE FOUR member uses #64?",
            64,
            e4_keys,
            e4_true,
            [m for m, _ in ELITE_FOUR],
        )

    leader_type = parallel(
        "Which type of POKéMON does the\nGYM LEADER, #47, use?",
        47,
        LEADERS,
        [T(g[2]) for g in GYMS],
        [T(t) for t in GEN1_TYPES],
    )
    # AGATHA's team is mostly part POISON and LANCE's part FLYING: leave
    # those out of the wrong answers.
    e4_type = parallel(
        "Which type does #47 of the\nELITE FOUR specialize in?",
        47,
        [m for m, _ in ELITE_FOUR],
        [T(t) for _, t in ELITE_FOUR],
        [T(t) for t in GEN1_TYPES if t not in ("POISON", "FLYING")],
    )
    leader_tm = parallel(
        "You get a TM\nby defeating #47.\nWhich move is inside?",
        47,
        LEADERS,
        [MV(g[4]) for g in GYMS],
    )
    buildings = [
        ("POKéMON FAN CLUB", "VERMILION CITY"),
        ("SILPH CO. building", "SAFFRON CITY"),
        ("POKéMON TOWER", "LAVENDER TOWN"),
        ("GAME CORNER", "CELADON CITY"),
        ("SAFARI ZONE", "FUCHSIA CITY"),
        ("MUSEUM", "PEWTER CITY"),
        ("BIKE SHOP", "CERULEAN CITY"),
        ("POKéMON MANSION", "CINNABAR ISLAND"),
        ("FIGHTING DOJO", "SAFFRON CITY"),
        ("DEPT. STORE", "CELADON CITY"),
        ("POKéMON LAB", "CINNABAR ISLAND"),
    ]
    building_q_easy = parallel(
        "The #15 is\nlocated in which city?",
        15,
        [b for b, _ in buildings[:9]],
        [c for _, c in buildings[:9]],
        CITIES,
    )
    building_q = parallel(
        "The #15 is\nlocated in which city?",
        15,
        [b for b, _ in buildings],
        [c for _, c in buildings],
        CITIES,
    )
    where = PLACES

    def where_q(q, answer):
        return single(q, answer, where, icons=False)

    badge_keys = [
        ("Which of these makes POKéMON up to\nLevel 30 obey", "CASCADEBADGE"),
        ("Which of these makes POKéMON up to\nLevel 50 obey", "RAINBOWBADGE"),
        ("Which of these makes POKéMON up to\nLevel 70 obey", "MARSHBADGE"),
        ("Which of these makes POKéMON of\nany level obey", "EARTHBADGE"),
        ("Which of these lets POKéMON use\nFLY outside of battle", "THUNDERBADGE"),
        ("Which of these lets POKéMON use\nSURF outside of battle", "SOULBADGE"),
        ("Which of these lets POKéMON use\nSTRENGTH outside of battle", "RAINBOWBADGE"),
        ("Which of these lets POKéMON use\nFLASH outside of battle", "BOULDERBADGE"),
        ("Which of these raises SPECIAL", "VOLCANOBADGE"),
    ]
    badge_q = parallel("#15?", 15, [k for k, _ in badge_keys], [b for _, b in badge_keys], BADGES)
    gifts = [
        ("SILPH CO.", "LAPRAS"),
        ("CELADON MANSION", "EEVEE"),
        ("the FIGHTING DOJO", "HITMONLEE"),
    ]
    gift_q = parallel(
        "Which POKéMON can you be given\nin #15?",
        15,
        [k for k, _ in gifts],
        mons(*[n for _, n in gifts]),
        [
            d
            for d in ALL
            if d not in mons("LAPRAS", "EEVEE", "HITMONLEE", "HITMONCHAN")
            and d not in set(PRIZES["red"] + PRIZES["blue"] + PRIZES["yellow"])
            and d
            not in mons(
                "BULBASAUR",
                "CHARMANDER",
                "SQUIRTLE",
                "PIKACHU",
                "MAGIKARP",
                "OMANYTE",
                "KABUTO",
                "AERODACTYL",
            )
        ][::5],
        icons=True,
    )
    fossils = [("HELIX FOSSIL", "OMANYTE"), ("DOME FOSSIL", "KABUTO"), ("OLD AMBER", "AERODACTYL")]
    fossil_mon = parallel(
        "Which POKéMON comes back to life\nfrom the #65?",
        65,
        [f for f, _ in fossils],
        mons(*[n for _, n in fossils]),
        mons("OMANYTE", "KABUTO", "AERODACTYL", "OMASTAR", "KABUTOPS", "ONIX", "GEODUDE"),
        icons=True,
    )
    fossil_item = parallel(
        "Which item brings #64\nback to life?",
        64,
        mons(*[n for _, n in fossils]),
        [f for f, _ in fossils],
        [f for f, _ in fossils] + ["MOON STONE", "NUGGET"],
    )
    prize_pool = [d for d in ALL if d not in set().union(*map(set, PRIZES.values()))]
    prize_red = parallel(
        "Which POKéMON is a prize at the\nCELADON GAME CORNER in POKéMON Red?",
        15,
        ["prize"] * 6,
        PRIZES["red"],
        prize_pool[::4],
        icons=True,
    )
    prize_red.question = "Which POKéMON is a #15 at the\nGAME CORNER in POKéMON Red?"
    prize_blue = parallel(
        "Which POKéMON is a #15 at the\nGAME CORNER in POKéMON Blue?",
        15,
        ["prize"] * 6,
        PRIZES["blue"],
        prize_pool[::4][1:] + mons("NIDORINA", "SCYTHER"),
        icons=True,
    )
    prize_tm = parallel(
        "Which of the following #65s\ncan be won at the GAME CORNER?",
        65,
        ["TM"] * 3,
        ["TM23", "TM15", "TM50"],
        [t for t in TM_TEXT[:50] if t not in ("TM23", "TM15", "TM50")],
    )
    mart_tms = ["TM32", "TM33", "TM02", "TM07", "TM37", "TM01", "TM05", "TM09", "TM17"]
    mart_tm = parallel(
        "Which of the following #65s\ncan be bought in CELADON CITY?",
        65,
        ["TM"] * 9,
        mart_tms,
        [t for t in TM_TEXT[:50] if t not in mart_tms],
    )
    prices = [
        ("POKé BALL", 200),
        ("GREAT BALL", 600),
        ("ULTRA BALL", 1200),
        ("POTION", 300),
        ("SUPER POTION", 700),
        ("HYPER POTION", 1500),
        ("ANTIDOTE", 100),
        ("REPEL", 350),
        ("ESCAPE ROPE", 550),
    ]
    price_q = parallel(
        "What does #65 cost at a\nPOKéMON MART?",
        65,
        [p for p, _ in prices],
        ["¥%d" % v for _, v in prices],
    )
    givers = [
        ("BILL", "S.S.TICKET"),
        ("MR. FUJI", "POKé FLUTE"),
        ("the S.S. ANNE's CAPTAIN", "HM01"),
        ("the SAFARI ZONE WARDEN", "HM04"),
        ("the COPYCAT", "TM31"),
    ]
    giver_q = parallel(
        "Which item does\n#47 give you?",
        47,
        [g for g, _ in givers],
        [i for _, i in givers],
        [i for _, i in givers] + ["SILPH SCOPE", "CARD KEY", "LIFT KEY"],
    )
    routes = [
        ("PALLET TOWN and\nVIRIDIAN CITY", "ROUTE 1"),
        ("VIRIDIAN CITY and\nPEWTER CITY", "ROUTE 2"),
        ("CERULEAN CITY and\nSAFFRON CITY", "ROUTE 5"),
        ("SAFFRON CITY and\nVERMILION CITY", "ROUTE 6"),
        ("CELADON CITY and\nSAFFRON CITY", "ROUTE 7"),
        ("SAFFRON CITY and\nLAVENDER TOWN", "ROUTE 8"),
        ("PALLET TOWN and\nCINNABAR ISLAND", "ROUTE 21"),
    ]
    route_q = parallel(
        "Which ROUTE connects #15?",
        15,
        [k for k, _ in routes],
        [r for _, r in routes],
        [r for _, r in routes] + ["ROUTE 3", "ROUTE 22"],
    )
    trade_name = parallel(
        "In POKéMON Red and Blue, which\ntraded POKéMON is nicknamed #47?",
        47,
        [t[0] for t in TRADES_RB],
        mons(*[t[1] for t in TRADES_RB]),
        icons=True,
    )
    trade_place = parallel(
        "In POKéMON Red and Blue, where can\nyou get #64 in a trade?",
        64,
        mons(*[t[1] for t in TRADES_RB]),
        [t[2] for t in TRADES_RB],
        [t[2] for t in TRADES_RB] + ["PEWTER CITY", "FUCHSIA CITY"],
    )
    cups = [
        ("Levels 25 to 30", "PETIT CUP"),
        ("Levels 15 to 20", "PIKA CUP"),
        ("Levels 50 to 55", "POKé CUP"),
        ("Levels 1 to 100", "PRIME CUP"),
    ]
    cup_q = parallel(
        "In POKéMON Stadium, which CUP is\nfor POKéMON of #15?",
        15,
        [c for c, _ in cups],
        [c for _, c in cups],
    )
    connect_q = parallel(
        "CYCLING ROAD runs between\n#65 and which city?",
        65,
        ["CELADON CITY", "FUCHSIA CITY"],
        ["FUCHSIA CITY", "CELADON CITY"],
        ["FUCHSIA CITY", "CELADON CITY", "SAFFRON CITY", "VERMILION CITY"],
    )
    underground = parallel(
        "An UNDERGROUND PATH links\n#65 and which city?",
        65,
        ["CERULEAN CITY", "VERMILION CITY", "CELADON CITY", "LAVENDER TOWN"],
        ["VERMILION CITY", "CERULEAN CITY", "LAVENDER TOWN", "CELADON CITY"],
        ["VERMILION CITY", "CERULEAN CITY", "LAVENDER TOWN", "CELADON CITY", "SAFFRON CITY"],
    )
    old_rod = parallel(
        "Which POKéMON can be caught with an\n#65?",
        65,
        ["OLD ROD"],
        [M("MAGIKARP")],
        [d for d in ALL if "WATER" not in type_names(d)][::6],
        icons=True,
    )
    elite = hidden(
        "Who is a member of the\nELITE FOUR?",
        [m for m, _ in ELITE_FOUR],
        [x for x in LEADERS if x != "KOGA"],
        icons=False,
    )
    cant_red = parallel(
        "Which POKéMON can't be caught in\nPOKéMON #47?",
        47,
        ["Red"] * len(ONLY_BLUE),
        ONLY_BLUE,
        sorted(wild_all("Route", "Viridian", "MtMoon", "Rock", "Seafoam")),
        icons=True,
    )
    cant_blue = parallel(
        "Which POKéMON can't be caught in\nPOKéMON #47?",
        47,
        ["Blue"] * len(ONLY_RED),
        ONLY_RED,
        sorted(wild_all("Route", "Viridian", "MtMoon", "Rock", "Seafoam")),
        icons=True,
    )
    # Not in any wild encounter table and not a one-off encounter on the map
    # (the legendary birds, MEWTWO and the sleeping SNORLAX count as wild).
    static = set(mons("SNORLAX", "ARTICUNO", "ZAPDOS", "MOLTRES", "MEWTWO"))
    never_wild = [
        d for d in ALL if d not in wild_any("") and d not in static and not prevo().get(d)
    ]
    never_wild_q = hidden(
        "Which POKéMON is never found in the\nwild in Red, Blue or Yellow?",
        never_wild,
        sorted(everywhere()),
    )
    starters = hidden(
        "Which POKéMON can be your first\nPOKéMON in POKéMON Red and Blue?",
        mons("BULBASAUR", "CHARMANDER", "SQUIRTLE"),
        [
            d
            for d in ALL
            if d not in mons("BULBASAUR", "CHARMANDER", "SQUIRTLE", "PIKACHU", "EEVEE")
        ][::4],
    )

    easy = [
        picture(sil, ALL),  # 126
        parallel(
            "Which of these POKéMON has a long\n#47?",
            47,
            ["tongue", "pair of ears", "neck", "horn"],
            mons("LICKITUNG", "PIKACHU", "LAPRAS", "SEAKING"),
            icons=True,
        ),  # 127
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_A),  # 128
        picture(pic, ALL),  # 129
        minigame_q(),  # 130
        dual_type_easy_q(),  # 131
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_B),  # 132
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_C),  # 133
        evo1(sil),  # 134
        parallel("Which POKéMON is #64?", 64, ALL, ALL, icons=True),  # 135
        body_q(),  # 136
        biggest_q(),  # 137
        biggest_q(smallest=True),  # 138
        single(
            "Which POKéMON is red on top and white on\nbottom?",
            M("VOLTORB"),
            mons("VOLTORB", "ELECTRODE", "EXEGGCUTE", "KOFFING"),
        ),  # 139
        picture(sil, ALL),  # 140
        picture(pic, ALL, icons=True),  # 141
        parallel("Which POKéMON is #64?", 64, ALL, ALL, icons=True),  # 142
        parallel("Which POKéMON is #64?", 64, ALL, ALL, icons=True),  # 143
        picture(sil, ALL),  # 144
        larger_q(),  # 145
        larger_q(smaller=True),  # 146
        single(
            "Which POKéMON is white on top and red on\nbottom?",
            M("ELECTRODE"),
            mons("ELECTRODE", "VOLTORB", "EXEGGCUTE", "KOFFING"),
        ),  # 147
        single(
            "Which POKéMON is pink and round?",
            M("JIGGLYPUFF"),
            mons("JIGGLYPUFF", "VOLTORB", "GEODUDE", "MAGNEMITE"),
        ),  # 148
    ]

    normal = [
        where_q("Where can MOLTRES be caught?", "VICTORY ROAD"),  # 149
        picture(cry, ALL, icons=True, q="This is the cry of which POKéMON?"),  # 150
        type_all_q(),  # 151
        category_q(),  # 152
        signature_move_q(),  # 153
        connect_q,  # 154
        underground,  # 155
        where_q("Where can ZAPDOS be caught?", "POWER PLANT"),  # 156
        where_q("Where can ARTICUNO be caught?", "SEAFOAM ISLANDS"),  # 157
        where_q("Where can MEWTWO be caught?", "CERULEAN CAVE"),  # 158
        single("Which POKéMON blocks ROUTE 12?", M("SNORLAX"), ALL),  # 159
        badge_giver,  # 160
        single_type_q(),  # 161
        type_all_q(),  # 162
        stone_result_q(),  # 163
        category_icon_q(),  # 164
        wild_q([("the SAFARI ZONE", ("SafariZone",))]),  # 165
        dual_type_q(),  # 166
        gym_of,  # 167
        tails,  # 168
        level_move_q(),  # 169
        gift_q,  # 170
        larger_q(),  # 171
        larger_q(smaller=True),  # 172
        picture(pic, ALL, icons=True),  # 173
        old_rod,  # 174
        building_q_easy,  # 175
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_C, n=4),  # 176
        colour_q("DIGLETT is a brown POKéMON. Which\nPOKéMON is #47?", COLOURS_C, n=4),  # 177
        colour_q("SEEL is a white POKéMON. Which\nPOKéMON is #47?", COLOURS_C, n=4),  # 178
        picture(pic, ALL, icons=True),  # 179
        evo1(pic),  # 180
        picture(cry, ALL, icons=True, q="This is the cry of which POKéMON?"),  # 181
        minigame_q(),  # 182
        dual_type_q(),  # 183
        trade_evo_q(),  # 184
        no_evolution_q(),  # 185
        elite,  # 186
        leaders_gym,  # 187
        colour_q("KOFFING is a purple POKéMON. Which\nPOKéMON is #47?", COLOURS_A),  # 188
        colour_q("CLEFAIRY is a pink POKéMON. Which\nPOKéMON is #47?", COLOURS_A),  # 189
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_A),  # 190
        evo1(sil),  # 191
        evo2(sil),  # 192
        gym_user,  # 193
        leader_type,  # 194
        body_q(),  # 195
    ]

    hard = [
        tm_q(),  # 196
        trade_name,  # 197
        trade_place,  # 198
        picture(cry, ALL, icons=True, q="This is the cry of which POKéMON?"),  # 199
        leaves(),  # 200
        tails_pre("ODDISH has five leaves."),  # 201
        tails,  # 202
        leaves("TAUROS has three tails."),  # 203
        skull_bash_q(),  # 204
        evo1(pic),  # 205
        colour_q("Which of the following POKéMON is\n#47?", COLOURS_B),  # 206
        colour_q("PIKACHU is a yellow POKéMON. Which\nPOKéMON is #47?", COLOURS_B2),  # 207
        colour_q("ODDISH is a blue POKéMON. Which\nPOKéMON is #47?", COLOURS_B),  # 208
        evo2(pic),  # 209
        heads(),  # 210
        heads("VULPIX has six tails."),  # 211
        heads("WEEPINBELL has two leaves."),  # 212
        building_q,  # 213
        size_rank_q("heaviest"),  # 214
        size_rank_q("lightest"),  # 215
        size_rank_q("tallest"),  # 216
        size_rank_q("shortest"),  # 217
        move_pp_q("SPIKE CANNON's power is 20. "),  # 218
        type_all_q(),  # 219
        height_q(),  # 220
        badge_q,  # 221
        picture(cry, ALL, icons=True, q="This is the cry of which POKéMON?"),  # 222
        prize_red,  # 223
        prize_blue,  # 224
        never_wild_q,  # 225
        stone_users_q(),  # 226
        single(
            "Whose ghost haunts the top of the\nPOKéMON TOWER?",
            M("MAROWAK"),
            [d for d in ALL if d not in mons("MAROWAK", "GASTLY", "HAUNTER", "GENGAR")],
        ),  # 227
        hidden(
            "Which move always knocks out the\ntarget in one hit if it lands?",
            [MV("FISSURE"), MV("HORN_DRILL"), MV("GUILLOTINE")],
            [
                MV(n)
                for n in facts()["red_blue"]["moves"]
                if n not in ("FISSURE", "HORN_DRILL", "GUILLOTINE", "STRUGGLE")
            ][::3],
            icons=False,
        ),  # 228
        hidden(
            "Which move makes the user faint?",
            [MV("SELFDESTRUCT"), MV("EXPLOSION")],
            [MV(n) for n in facts()["red_blue"]["moves"] if n not in ("SELFDESTRUCT", "EXPLOSION")][
                1::3
            ],
            icons=False,
        ),  # 229
        wild_q(
            [
                ("MT. MOON", ("MtMoon",)),
                ("ROCK TUNNEL", ("RockTunnel",)),
                ("DIGLETT's CAVE", ("DiglettsCave",)),
                ("the POWER PLANT", ("PowerPlant",)),
            ]
        ),  # 230
        route_q,  # 231
        cup_q,  # 232
        leaders_gym,  # 233
        leader_q("The PEWTER GYM LEADER is BROCK.", "PEWTER GYM"),  # 234
        leader_q("The CERULEAN GYM LEADER is MISTY.", "CERULEAN GYM"),  # 235
        single(
            "In POKéMON Red and Blue, GHOST-type\nmoves have no effect on which type?",
            T("PSYCHIC"),
            [T(t) for t in GEN1_TYPES if t not in ("NORMAL",)],
            icons=False,
        ),  # 236
        no_effect_q(),  # 237
        evo2(sil),  # 238
        dex_number_q(),  # 239
        e4_type,  # 240
        giver_q,  # 241
        badge_giver,  # 242
        single(
            "Which TEAM ROCKET boss is also a\nGYM LEADER?", "GIOVANNI", LEADERS, icons=False
        ),  # 243
        move_power_q(),  # 244
        type_all_q(),  # 245
        cant_red,  # 246
        cant_blue,  # 247
        prize_tm,  # 248
        starters,  # 249
        single(
            "Which POKéMON does your rival choose\nin POKéMON Yellow?",
            M("EEVEE"),
            [d for d in ALL if d not in mons("EEVEE", "PIKACHU")][::3],
        ),  # 250
        fossil_mon,  # 251
        fossil_item,  # 252
        leader_tm,  # 253
        e4_user,  # 254
        weight_q(),  # 255
        mart_tm,  # 256
        price_q,  # 257
        stone_user_q(),  # 258
        pp_all_q(),  # 259
        other_type_q("FLYING"),  # 260
        evo_level_q(),  # 261
        other_type_q("WATER"),  # 262
        single(
            "Which POKéMON does a man sell in the\nPOKéMON CENTER near MT. MOON?",
            M("MAGIKARP"),
            [d for d in ALL if d != M("MAGIKARP")][::2],
        ),  # 263
        e4_user_pre("LORELEI uses ICE-type POKéMON."),  # 264
        single(
            "Which POKéMON does a SILPH CO.\nworker give you?",
            M("LAPRAS"),
            [d for d in ALL if d != M("LAPRAS")][1::2],
        ),  # 265
        single(
            "How much does it cost to enter the\nSAFARI ZONE?",
            "¥500",
            ["¥500", "¥100", "¥300", "¥1000", "¥200"],
            icons=False,
        ),  # 266
        single(
            "How many kinds of POKéMON are in the\nPOKéDEX of POKéMON Red and Blue?",
            "151",
            ["151", "150", "152", "251", "149"],
            icons=False,
        ),  # 267
    ]
    return {"easy": easy, "normal": normal, "hard": hard}


def _name(d: int) -> str:
    return _p("red_blue", d)["name"]

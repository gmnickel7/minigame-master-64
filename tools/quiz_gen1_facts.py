"""Extract the Gen 1 facts the quiz bank uses (builder/quiz_gen1.py) from
checkouts of the pret/pokered and pret/pokeyellow disassemblies:

    python3 tools/quiz_gen1_facts.py pokered pokeyellow tables/quiz/gen1_facts.json

Per version: each Pokemon's types, Pokedex category, height, weight,
evolutions, level-up learnset, starting moves, TM/HM list and base stats; each
move's power, type, accuracy and PP; the TM and HM order; and per version the
species in each map's wild encounter table.
"""

import json
import re
import sys
from pathlib import Path


def consts(path, start=0):
    out = {}
    n = start
    for line in Path(path).read_text().splitlines():
        line = line.split(";")[0].strip()
        m = re.match(r"const_def\s*(\d+)?", line)
        if m:
            n = int(m.group(1) or 0)
            continue
        if line.startswith("const_skip"):
            n += 1
            continue
        m = re.match(r"const\s+(\w+)", line)
        if m:
            out[m.group(1)] = n
            n += 1
    return out


def load(root):
    root = Path(root)
    mon = consts(root / "constants/pokemon_constants.asm")
    dex = consts(root / "constants/pokedex_constants.asm")
    moves = consts(root / "constants/move_constants.asm")
    # internal id -> dex
    order = re.findall(r"db (\w+)", (root / "data/pokemon/dex_order.asm").read_text())
    int2dex = {i + 1: dex[n] for i, n in enumerate(order) if n in dex}
    name2dex = {n: dex["DEX_" + n] for n in mon if "DEX_" + n in dex}
    # tm list
    ic = (root / "constants/item_constants.asm").read_text()
    tms = re.findall(r"^\s*add_tm\s+(\w+)\s*;", ic, re.M)
    hms = re.findall(r"^\s*add_hm\s+(\w+)\s*;", ic, re.M)
    P = {}
    for f in sorted((root / "data/pokemon/base_stats").glob("*.asm")):
        t = f.read_text()
        d = dex["DEX_" + re.search(r"db DEX_(\w+)", t).group(1)]
        ty = re.search(r"db (\w+), (\w+) ; type", t).groups()
        st = [
            int(x)
            for x in re.search(r"db\s+(\d+),\s+(\d+),\s+(\d+),\s+(\d+),\s+(\d+)\s*\n", t).groups()
        ]
        catch = int(re.search(r"db (\d+) ; catch rate", t).group(1))
        l1 = [
            m
            for m in re.search(r"db (.*) ; level 1 learnset", t)
            .group(1)
            .replace(" ", "")
            .split(",")
            if m != "NO_MOVE"
        ]
        tm = (
            re.search(r"tmhm(.*?); end", t, re.S)
            .group(1)
            .replace("\\", " ")
            .replace(",", " ")
            .split()
        )
        P[d] = dict(
            dex=d,
            types=sorted(set(ty), key=ty.index),
            stats=st,
            catch=catch,
            start_moves=l1,
            tmhm=tm,
        )
    # dex entries
    de = (root / "data/pokemon/dex_entries.asm").read_text()
    ptrs = re.findall(r"dw (\w+)DexEntry", de.split("PokedexEntryPointers:")[1].split("\n\n")[0])
    for i, p in enumerate(ptrs):
        if p == "MissingNo":
            continue
        m = re.search(
            p + r'DexEntry:\s*\n\s*db "(.*?)@"\s*\n\s*db (\d+),\s*(\d+)\s*\n\s*dw (\d+)', de
        )
        d = int2dex[i + 1]
        P[d].update(
            category=m.group(1), height=[int(m.group(2)), int(m.group(3))], weight10=int(m.group(4))
        )
    # evos and learnsets
    em = (root / "data/pokemon/evos_moves.asm").read_text()
    ptrs = re.findall(r"dw (\w+)EvosMoves", em.split("EvosMovesPointerTable:")[1].split("\n\n")[0])
    inv = {v: k for k, v in mon.items()}
    for i, p in enumerate(ptrs):
        body = em.split(p + "EvosMoves:")[1].split("\n\n")[0]
        evo, learn = body.split("; Learnset")
        ev = []
        for m in re.finditer(r"db EVOLVE_(\w+), (.*)", evo):
            a = [x.strip() for x in m.group(2).split(",")]
            if m.group(1) == "LEVEL":
                ev.append(dict(how="level", level=int(a[0]), to=name2dex[a[1]]))
            elif m.group(1) == "ITEM":
                ev.append(dict(how="item", item=a[0], to=name2dex[a[2]]))
            else:
                ev.append(dict(how="trade", to=name2dex[a[1]]))
        lv = [[int(a), b] for a, b in re.findall(r"db (\d+), (\w+)", learn)]
        nm = inv.get(i + 1)
        if nm not in name2dex:
            continue
        P[name2dex[nm]].update(evolves=ev, learnset=lv)
    # moves
    M = {}
    for m in re.finditer(
        r"move (\w+),\s*(\w+),\s*(\d+),\s*(\w+),\s*(\d+),\s*(\d+)",
        (root / "data/moves/moves.asm").read_text(),
    ):
        M[m.group(1)] = dict(
            id=moves[m.group(1)],
            effect=m.group(2),
            power=int(m.group(3)),
            type=m.group(4),
            acc=int(m.group(5)),
            pp=int(m.group(6)),
        )
    for n, d in name2dex.items():
        P[d]["name"] = n
    return dict(pokemon={str(k): P[k] for k in sorted(P)}, moves=M, tms=tms, hms=hms)


def wild(root, version):
    """map name -> sorted species (dex) seen wild in grass/water/super rod for a version."""
    root = Path(root)
    mon = consts(root / "constants/pokemon_constants.asm")
    dex = consts(root / "constants/pokedex_constants.asm")
    out = {}

    def scan(text, key):
        active = [True]
        for line in text.splitlines():
            s = line.split(";")[0].strip()
            m = re.match(r"IF DEF\(_(\w+)\)", s)
            if m:
                active.append(m.group(1) == version)
                continue
            if s == "ENDC":
                active.pop()
                continue
            if s.startswith("ELSE"):
                active[-1] = not active[-1]
                continue
            if not all(active):
                continue
            for n in re.findall(r"\b([A-Z][A-Z_0-9]+)\b", s):
                if "DEX_" + n in dex and n in mon:
                    out.setdefault(key, set()).add(dex["DEX_" + n])

    for f in sorted((root / "data/wild/maps").glob("*.asm")):
        scan(f.read_text(), f.stem)
    for f in ("super_rod.asm",):
        p = root / "data/wild" / f
        if p.exists():
            scan(p.read_text(), "SUPER_ROD")
    return {k: sorted(v) for k, v in out.items()}


KEEP = (
    "name",
    "types",
    "category",
    "height",
    "weight10",
    "evolves",
    "learnset",
    "start_moves",
    "tmhm",
    "stats",
)


def dump(f):
    """One Pokemon, move or map per line, keys sorted."""

    def c(o):
        return json.dumps(o, separators=(",", ":"), sort_keys=True, ensure_ascii=False)

    secs = []
    for g in ("red_blue", "yellow"):
        d = f[g]
        s = ['  "%s": {' % g, '   "hms": %s,' % c(d["hms"]), '   "moves": {']
        s.append(",\n".join('    "%s": %s' % (k, c(v)) for k, v in sorted(d["moves"].items())))
        s += ["   },", '   "pokemon": {']
        s.append(
            ",\n".join(
                '    "%s": %s' % (k, c({x: v[x] for x in KEEP}))
                for k, v in sorted(d["pokemon"].items(), key=lambda x: int(x[0]))
            )
        )
        s += ["   },", '   "tms": %s' % c(d["tms"]), "  }"]
        secs.append("\n".join(s))
    w = ['  "wild": {']
    w.append(
        ",\n".join(
            '   "%s": {\n%s\n   }'
            % (v, ",\n".join('    "%s": %s' % (k, c(x)) for k, x in sorted(m.items())))
            for v, m in f["wild"].items()
        )
    )
    w.append("  }")
    secs.append("\n".join(w))
    return "{\n" + ",\n".join(secs) + "\n}\n"


if __name__ == "__main__":
    out = {"red_blue": load(sys.argv[1]), "yellow": load(sys.argv[2])}
    out["wild"] = {
        "red": wild(sys.argv[1], "RED"),
        "blue": wild(sys.argv[1], "BLUE"),
        "yellow": wild(sys.argv[2], "YELLOW"),
    }
    Path(sys.argv[3]).write_text(dump(out), encoding="utf-8")

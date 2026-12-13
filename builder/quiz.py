"""Stadium 2's quiz question file: read, write, check, and the Gen 1 bank.

Worked out from the user's ROM (docs/findings/quiz.md).  The quiz module 0x8AB
reads one archive, ROM 0x47D310-0x48B920 in Stadium 2 (USA), whole:

    u32 0, u32 0, u32 data size, u32 member count (598, hard-coded in the module)
    member table, 16 bytes each: u32 offset from the archive start, u32 size, 0, 0
    members, each padded with 0xFF to 16 bytes

Members 0-329 are lists and members 330-597 are question templates 0-267.  The
module picks templates from fixed ranges: Easy 126-148, Normal 149-195 and Hard
196-267 for 1P Quiz, Quiz for All and the Champion tie-break; 0-125 belong to
Earl's Academy.

A list is (text bank, string number) pairs of big-endian u16, ended by
FFFF FFFF.  A template is a script of u16 words: an opcode >= 0x8000 followed
by its arguments (< 0x8000), ended by FFFF:

    8000 bank, id      question sentence
    8001 code, list    keys for a text question; one key is drawn and replaces
                       the placeholder "#<code>" in the sentence
    800E list          keys shown as a colour picture of the Pokemon
    8010 list          keys shown as a silhouette
    800F list          keys whose cry is played
    8003 list          correct answers, parallel to the keys (entry 0 when
                       there are no keys)
    8004 list          wrong-answer pool: three are drawn, and any whose text
                       equals the right answer or another pick is drawn again
    8008/8009/800A n   leave entry n out of the key/correct/wrong list
    800B/800C/800D n, bank, id   replace entry n of the key/correct/wrong list
    8011               the answers are Pokemon icons (lists of text bank 0)

The Gen 1 bank (builder/quiz_gen1.py) is compiled into a second archive with
the same member count and pool ranges.  New sentences and answers go into an
extended copy of message file 57: Stadium 2's 823 strings unchanged, ours
appended, so the original quiz reads exactly what it read before.  Answers that
Stadium 2 already has (Pokemon, move, item and type names, numbers, places) are
referenced where they are, in the text banks the quiz module loads.

Nothing here edits the original archive.  The builder stores the Gen 1 archive
in free ROM space; the payload's hook s2_quiz_file (tables/s2_quiz_hooks.json)
reads it for Quiz for All when payload variable s2_quiz_gen1_rom holds its
range.  Champion's tie-break quiz keeps Stadium 2's archive.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from . import art_assets, art_text

ARCHIVE_ROM = 0x47D310  # Stadium 2 (USA)
ARCHIVE_END = 0x48B920
MEMBER_COUNT = 598  # hard-coded in the quiz module (0x8AB056E8)
LIST_COUNT = 330
TEMPLATE_BASE = LIST_COUNT

# Template ranges the module picks from (template ids, not member indices).
POOLS = {
    "earl": (0, 84),
    "lecture": (84, 42),
    "easy": (126, 23),
    "normal": (149, 47),
    "hard": (196, 72),
}
PLAYED_POOLS = ("easy", "normal", "hard")

OP_TEXT = 0x8000
OP_KEYS = 0x8001
OP_TRUE = 0x8003
OP_FALSE = 0x8004
OP_SKIP_KEY = 0x8008
OP_SKIP_TRUE = 0x8009
OP_SKIP_FALSE = 0x800A
OP_SET_KEY = 0x800B
OP_SET_TRUE = 0x800C
OP_SET_FALSE = 0x800D
OP_PICTURE = 0x800E
OP_CRY = 0x800F
OP_SILHOUETTE = 0x8010
OP_ICONS = 0x8011
END = 0xFFFF

# Text banks the quiz module loads when it starts (0x8AB05728..0x8AB0578C).
# Lists may only point into these.
LOADED_BANKS = (58, 12, 0, 8, 9, 57, 6, 1, 2, 3, 14, 49, 42)
QUIZ_TEXT_ENTRY = 57  # message file extended with the Gen 1 strings
QUIZ_TEXT_COUNT = 823  # strings in Stadium 2's copy
POKEMON_BANK = 0
MOVE_BANK = 6
TYPE_BANK = 12
# Placeholder codes Stadium 2's templates use.  The engine replaces "#<code>"
# in the sentence with the drawn key.
PLACEHOLDERS = (15, 38, 47, 64, 65, 67)

# Fit limits, measured on Stadium 2's own quiz text (see measure_width).
MAX_QUESTION_LINES = 3
MAX_ANSWER_CHARS = 16


class QuizError(ValueError):
    pass


# -- archive -------------------------------------------------------------------


def split_archive(data: bytes) -> list[bytes]:
    """Members of a question archive, each with its padding."""
    zero1, zero2, total, count = struct.unpack_from(">4I", data, 0)
    if zero1 or zero2 or total != len(data) or count == 0:
        raise QuizError("not a question archive")
    out = []
    expect = 16 + 16 * count
    for i in range(count):
        off, size, z1, z2 = struct.unpack_from(">4I", data, 16 + 16 * i)
        if off != expect or z1 or z2 or size % 16 or off + size > len(data):
            raise QuizError("question archive member %d is not where expected" % i)
        out.append(data[off : off + size])
        expect = off + size
    if expect != len(data):
        raise QuizError("question archive has trailing data")
    return out


def join_archive(members: Sequence[bytes]) -> bytes:
    """Archive bytes for padded members (see pad)."""
    head = bytearray(16 + 16 * len(members))
    body = bytearray()
    for i, m in enumerate(members):
        if len(m) % 16:
            raise QuizError("member %d is not padded to 16 bytes" % i)
        struct.pack_into(">4I", head, 16 + 16 * i, len(head) + len(body), len(m), 0, 0)
        body += m
    struct.pack_into(">4I", head, 0, 0, 0, len(head) + len(body), len(members))
    return bytes(head + body)


def pad(words: Sequence[int]) -> bytes:
    raw = struct.pack(">%dH" % len(words), *words)
    return raw + b"\xff" * (-len(raw) % 16)


def _words(raw: bytes) -> list[int]:
    return list(struct.unpack(">%dH" % (len(raw) // 2), raw))


def parse_list(raw: bytes) -> list[tuple[int, int]]:
    w = _words(raw)
    out = []
    for k in range(0, len(w) - 1, 2):
        if w[k] == END and w[k + 1] == END:
            return out
        out.append((w[k], w[k + 1]))
    raise QuizError("list without its FFFF FFFF end")


def build_list(entries: Sequence[tuple[int, int]]) -> bytes:
    words: list[int] = []
    for bank, idx in entries:
        if not (0 <= bank < 0x8000 and 0 <= idx < 0x8000):
            raise QuizError("list entry (%d, %d) out of range" % (bank, idx))
        words += [bank, idx]
    return pad(words + [END, END])


def parse_template(raw: bytes) -> list[tuple[int, list[int]]]:
    w = _words(raw)
    ops: list[tuple[int, list[int]]] = []
    k = 0
    while k < len(w) and w[k] != END:
        op = w[k]
        if op < 0x8000:
            raise QuizError("template word %d is not an opcode" % k)
        k += 1
        args = []
        while k < len(w) and w[k] < 0x8000:
            args.append(w[k])
            k += 1
        ops.append((op, args))
    if k >= len(w):
        raise QuizError("template without its FFFF end")
    return ops


def build_template(ops: Sequence[tuple[int, Sequence[int]]]) -> bytes:
    words: list[int] = []
    for op, args in ops:
        if op < 0x8000 or any(not 0 <= a < 0x8000 for a in args):
            raise QuizError("bad template op %04X %r" % (op, list(args)))
        words += [op, *args]
    return pad(words + [END])


def decode(data: bytes) -> tuple[list[list[tuple[int, int]]], list[list[tuple[int, list[int]]]]]:
    """(lists, templates) of a question archive."""
    members = split_archive(data)
    if len(members) != MEMBER_COUNT:
        raise QuizError("question archive has %d members, not %d" % (len(members), MEMBER_COUNT))
    lists = [parse_list(m) for m in members[:LIST_COUNT]]
    templates = [parse_template(m) for m in members[LIST_COUNT:]]
    return lists, templates


def encode(lists: Sequence[Sequence[tuple[int, int]]], templates: Sequence) -> bytes:
    if len(lists) != LIST_COUNT or len(lists) + len(templates) != MEMBER_COUNT:
        raise QuizError(
            "a question archive needs %d lists and %d templates"
            % (LIST_COUNT, MEMBER_COUNT - LIST_COUNT)
        )
    return join_archive([build_list(x) for x in lists] + [build_template(t) for t in templates])


def original_archive(s2: bytes) -> bytes:
    return s2[ARCHIVE_ROM:ARCHIVE_END]


def round_trip(s2: bytes) -> bytes:
    """Decode Stadium 2's archive and encode it again; raises unless identical."""
    data = original_archive(s2)
    again = encode(*decode(data))
    if again != data:
        raise QuizError("re-encoding Stadium 2's question archive changed it")
    return again


# -- text ------------------------------------------------------------------------


def load_banks(s2: bytes) -> dict[int, list[bytes]]:
    return {b: art_text.load(s2, b) for b in LOADED_BANKS}


def measure_width(text: bytes) -> float:
    """Rough on-screen width of one line in the quiz font (proportional):
    capitals and digits are wider than lower case, spaces and punctuation
    narrower.  Only used relative to Stadium 2's own longest lines."""
    w = 0.0
    for c in text:
        ch = chr(c)
        if ch in " .,'!:;":
            w += 0.5
        elif ch in "iIl1|":
            w += 0.55
        elif ch.isupper() or ch.isdigit() or c in (0xE9, 0xA5, 0xA9, 0xBE):
            w += 1.15
        else:
            w += 1.0
    return w


@dataclass
class TextTable:
    """Resolves answer and question text to (bank, id) references."""

    banks: dict[int, list[bytes]]
    new: list[bytes] = field(default_factory=list)
    _index: dict[bytes, tuple[int, int]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if len(self.banks[QUIZ_TEXT_ENTRY]) != QUIZ_TEXT_COUNT:
            raise QuizError(
                "message file %d has %d strings, expected %d"
                % (QUIZ_TEXT_ENTRY, len(self.banks[QUIZ_TEXT_ENTRY]), QUIZ_TEXT_COUNT)
            )
        # Prefer the quiz's own banks, then names, then the rest.
        order = (57, 58, 0, 6, 12, 8) + tuple(
            b for b in LOADED_BANKS if b not in (57, 58, 0, 6, 12, 8)
        )
        for b in reversed(order):
            for i, s in reversed(list(enumerate(self.banks[b]))):
                self._index[s] = (b, i)

    def text(self, ref: tuple[int, int]) -> bytes:
        bank, idx = ref
        if bank == QUIZ_TEXT_ENTRY and idx >= QUIZ_TEXT_COUNT:
            return self.new[idx - QUIZ_TEXT_COUNT]
        return self.banks[bank][idx]

    def find(self, s: bytes) -> tuple[int, int]:
        """An existing string, or a new one appended to message file 57."""
        if s in self._index:
            return self._index[s]
        ref = (QUIZ_TEXT_ENTRY, QUIZ_TEXT_COUNT + len(self.new))
        self.new.append(s)
        self._index[s] = ref
        return ref

    def file(self) -> bytes:
        return art_text.serialise(list(self.banks[QUIZ_TEXT_ENTRY]) + self.new)


# -- the Gen 1 bank's model ------------------------------------------------------------

# A reference to answer or key text:
#   int n            Pokemon number n (text bank 0, string n - 1)
#   ("move", id)     move number id (text bank 6, string id - 1)
#   ("type", i)      type i in Stadium 2's order (text bank 12)
#   str              any text; an existing string is reused, else it is added
Ref = int | tuple[str, int] | str

KIND_TEXT = "text"
KIND_NONE = "none"
KIND_PICTURE = "picture"
KIND_SILHOUETTE = "silhouette"
KIND_CRY = "cry"
KEY_OPS = {KIND_PICTURE: OP_PICTURE, KIND_SILHOUETTE: OP_SILHOUETTE, KIND_CRY: OP_CRY}


@dataclass
class Template:
    """One question template of the Gen 1 bank.

    question  the sentence; "\\n" breaks lines; "#<code>" is where the key goes
    kind      text, none (no keys), picture, silhouette or cry
    keys      key list (Pokemon numbers for picture, silhouette and cry)
    true      correct answer per key (one entry for kind none)
    false     wrong-answer pool
    icons     answers are shown as Pokemon icons (all answers Pokemon numbers)
    correct   optional: key index -> every answer text that is right for that
              key; the checker proves no wrong-pool entry is among them
    note      shown in the review list
    hidden    the keys are never shown (the sentence has no placeholder):
              drawing a key just picks one of several right answers, as in
              Stadium 2's "Which of these is the biggest POKeMON?"
    """

    question: str
    kind: str
    true: list[Ref]
    false: list[Ref]
    keys: list[Ref] = field(default_factory=list)
    code: int | None = None
    icons: bool = False
    correct: Callable[[int], set[str]] | None = None
    note: str = ""
    hidden: bool = False  # keys only pick the answer; the sentence has no placeholder


def _ref(table: TextTable, r: Ref) -> tuple[int, int]:
    if isinstance(r, bool):
        raise QuizError("bad reference %r" % (r,))
    if isinstance(r, int):
        if not 1 <= r <= 151:
            raise QuizError("Pokemon number %d is not one of the original 151" % r)
        return (POKEMON_BANK, r - 1)
    if isinstance(r, tuple):
        kind, n = r
        if kind == "move":
            if not 1 <= n <= 165:
                raise QuizError("move %d is not a Gen 1 move" % n)
            return (MOVE_BANK, n - 1)
        if kind == "type":
            return (TYPE_BANK, n)
        raise QuizError("bad reference %r" % (r,))
    return table.find(art_text.encode(r))


@dataclass
class Compiled:
    lists: list[list[tuple[int, int]]]
    templates: list[list[tuple[int, list[int]]]]
    table: TextTable
    archive: bytes
    text_file: bytes


def compile_bank(bank: dict[str, list[Template]], banks: dict[int, list[bytes]]) -> Compiled:
    """Lists and templates for the played pools; Earl's ranges get copies of
    the Easy templates so that every member is a valid question."""
    for name in PLAYED_POOLS:
        want = POOLS[name][1]
        if len(bank[name]) != want:
            raise QuizError("pool %s has %d templates, needs %d" % (name, len(bank[name]), want))
    table = TextTable(banks)
    lists: list[list[tuple[int, int]]] = []
    index: dict[tuple, int] = {}

    def list_id(refs: list[Ref]) -> int:
        entries = tuple(_ref(table, r) for r in refs)
        if not entries:
            raise QuizError("empty list")
        if entries not in index:
            if len(lists) >= LIST_COUNT:
                raise QuizError("more than %d distinct lists" % LIST_COUNT)
            index[entries] = len(lists)
            lists.append(list(entries))
        return index[entries]

    def ops_for(t: Template) -> list[tuple[int, list[int]]]:
        bank_id = _ref(table, t.question)
        ops: list[tuple[int, list[int]]] = [(OP_TEXT, list(bank_id))]
        if t.kind == KIND_TEXT:
            if t.code not in PLACEHOLDERS:
                raise QuizError("placeholder code %r is not one Stadium 2 uses" % t.code)
            ops.append((OP_KEYS, [t.code, list_id(t.keys)]))
        elif t.kind in KEY_OPS:
            ops.append((KEY_OPS[t.kind], [list_id(t.keys)]))
        elif t.kind != KIND_NONE:
            raise QuizError("unknown template kind " + t.kind)
        ops.append((OP_TRUE, [list_id(t.true)]))
        ops.append((OP_FALSE, [list_id(t.false)]))
        if t.icons:
            ops.append((OP_ICONS, []))
        return ops

    played = {name: [ops_for(t) for t in bank[name]] for name in PLAYED_POOLS}
    templates: list[list[tuple[int, list[int]]]] = []
    easy = played["easy"]
    for k in range(POOLS["easy"][0]):
        templates.append(easy[k % len(easy)])
    for name in PLAYED_POOLS:
        templates += played[name]
    while len(lists) < LIST_COUNT:
        lists.append(lists[-1])
    archive = encode(lists, templates)
    return Compiled(lists, templates, table, archive, table.file())


# -- checks ------------------------------------------------------------------------


@dataclass
class Question:
    """One concrete question a template can produce."""

    template: Template
    key: str | None
    text: str
    answer: str
    wrong: list[str]


def _txt(table: TextTable, r: Ref) -> str:
    return table.text(_ref(table, r)).decode("latin-1")


def _named(table: TextTable, x: str) -> str:
    """'#25' (a Pokemon number from a checker predicate) -> its display name."""
    if x.startswith("#") and x[1:].isdigit():
        return _txt(table, int(x[1:]))
    return x


def expand(t: Template, table: TextTable) -> list[Question]:
    """Every question of a template, with the wrong-answer texts the game can draw."""
    q = t.question
    false = [_txt(table, r) for r in t.false]
    out = []
    n = len(t.keys) if t.kind != KIND_NONE else 1
    if len(t.true) < n:
        raise QuizError("%r: fewer answers than keys" % q)
    for k in range(n):
        ans = _txt(table, t.true[k])
        key = _txt(table, t.keys[k]) if t.kind != KIND_NONE else None
        text = q.replace("#%d" % t.code, key) if t.kind == KIND_TEXT and not t.hidden else q
        right = {ans} | {_named(table, x) for x in (t.correct(k) if t.correct else set())}
        wrong = sorted({f for f in false if f != ans})
        bad = [f for f in wrong if f in right]
        if bad:
            raise QuizError("%r key %r: wrong pool holds right answers %r" % (q, key, bad))
        if len(wrong) < 3:
            raise QuizError("%r key %r: fewer than 3 wrong answers" % (q, key))
        out.append(Question(t, None if t.hidden else key, text, ans, wrong))
    return out


def check_template(t: Template, table: TextTable, max_width: float) -> list[Question]:
    if t.kind == KIND_TEXT and ("#%d" % t.code in t.question) == t.hidden:
        raise QuizError("%r: placeholder #%s missing or unexpected" % (t.question, t.code))
    if t.kind in KEY_OPS and any(not isinstance(k, int) for k in t.keys):
        raise QuizError("%r: picture, silhouette and cry keys must be Pokemon" % t.question)
    if t.icons and any(not isinstance(r, int) for r in t.true + t.false):
        raise QuizError("%r: icon answers must be Pokemon" % t.question)
    qs = expand(t, table)
    for q in qs:
        lines = q.text.split("\n")
        if len(lines) > MAX_QUESTION_LINES:
            raise QuizError("%r: more than %d lines" % (q.text, MAX_QUESTION_LINES))
        for line in lines:
            if measure_width(line.encode("latin-1")) > max_width:
                raise QuizError("%r: line %r is too wide" % (q.text, line))
        for a in [q.answer, *q.wrong]:
            if len(a) > MAX_ANSWER_CHARS or "\n" in a:
                raise QuizError("%r: answer %r is too long" % (q.text, a))
    return qs


def stadium2_max_width(s2_archive: bytes, banks: dict[int, list[bytes]]) -> float:
    """Widest question line Stadium 2's own easy/normal/hard templates show
    (with keys filled in)."""
    lists, templates = decode(s2_archive)
    widest = 0.0
    for t in templates[POOLS["easy"][0] :]:
        ops = dict((op, a) for op, a in t)
        q = banks[ops[OP_TEXT][0]][ops[OP_TEXT][1]]
        keys = [b"#"]
        if OP_KEYS in ops:
            code, lst = ops[OP_KEYS]
            keys = [q.replace(b"#%d" % code, banks[b][i]) for b, i in lists[lst] if b in banks]
        else:
            keys = [q]
        for s in keys:
            for line in s.split(b"\n"):
                widest = max(widest, measure_width(line))
    return widest


def check_bank(
    bank: dict[str, list[Template]], table: TextTable, max_width: float
) -> dict[str, list[list[Question]]]:
    return {
        name: [check_template(t, table, max_width) for t in bank[name]] for name in PLAYED_POOLS
    }


# -- build-time entry points ---------------------------------------------------------------

GEN1_ARCHIVE_NAME = "s2 quiz question file (Gen 1 bank)"


@dataclass(frozen=True)
class QuizAssets:
    archive: bytes  # the Gen 1 question archive, padded to 16 bytes
    text: art_assets.Asset  # message file 57 with the Gen 1 strings appended


def gen1_assets(s2: bytes) -> QuizAssets:
    """The Gen 1 question archive and the extended message file, checked.

    Store `text` like the other menu assets (art_assets.install) and the
    archive anywhere in free ROM (install_archive)."""
    from . import quiz_gen1

    round_trip(s2)
    banks = load_banks(s2)
    bank = quiz_gen1.build_bank()
    comp = compile_bank(bank, banks)
    check_bank(bank, comp.table, stadium2_max_width(original_archive(s2), banks))
    decode(comp.archive)  # well-formed
    return QuizAssets(
        comp.archive,
        art_assets.Asset(
            "s2 message file %d (quiz, Gen 1 strings)" % QUIZ_TEXT_ENTRY,
            art_text.TEXT_ARCHIVE_ROM,
            QUIZ_TEXT_ENTRY,
            comp.text_file,
        ),
    )


def install_archive(image: bytearray, archive: bytes, rom_offset: int) -> tuple[int, int]:
    """Store the Gen 1 archive at `rom_offset` (2-byte aligned for the PI DMA;
    16 keeps it tidy) and return (start, end): the two words of payload
    variable s2_quiz_gen1_rom."""
    if rom_offset % 16:
        raise QuizError("store the question archive 16-byte aligned")
    image[rom_offset : rom_offset + len(archive)] = archive
    return rom_offset, rom_offset + len(archive)


# -- review list -----------------------------------------------------------------------

KIND_LABEL = {
    KIND_TEXT: "text",
    KIND_NONE: "one fixed question",
    KIND_PICTURE: "colour picture",
    KIND_SILHOUETTE: "silhouette",
    KIND_CRY: "cry",
}


def review_markdown(
    bank: dict[str, list[Template]], table: TextTable, max_width: float, full: bool = False
) -> str:
    """A readable list of every template: its sentence, every key with its
    right answer (or a sample for Pokedex-wide ones) and the wrong-answer pool."""
    out = ["# Gen 1 Quiz for All: question list", ""]
    total = {name: 0 for name in PLAYED_POOLS}
    sections = []
    for name in PLAYED_POOLS:
        first = POOLS[name][0]
        sec = ["## %s (%d templates)" % (name.capitalize(), len(bank[name])), ""]
        for i, t in enumerate(bank[name]):
            qs = check_template(t, table, max_width)
            total[name] += len(qs)
            style = KIND_LABEL[t.kind] + (", Pokemon icon answers" if t.icons else "")
            sec.append("### %d. %s" % (i + 1, t.question.replace("\n", " ")))
            sec.append("")
            sec.append(
                "Slot %d, %s, %d question%s."
                % (first + i, style, len(qs), "" if len(qs) == 1 else "s")
            )
            sec.append("")
            show = qs if full or len(qs) <= 16 else qs[:10]
            for q in show:
                if t.kind == KIND_NONE or t.hidden:
                    sec.append("- Answer: **%s**" % q.answer)
                elif t.kind == KIND_TEXT:
                    sec.append("- %s → **%s**" % (q.text.replace("\n", " "), q.answer))
                else:
                    sec.append("- (%s of %s) → **%s**" % (KIND_LABEL[t.kind], q.key, q.answer))
            if len(show) < len(qs):
                sec.append("- ... and %d more of the same kind" % (len(qs) - len(show)))
            pool = sorted({_txt(table, r) for r in t.false})
            if len(pool) > 24:
                sec.append(
                    "- Wrong answers drawn from %d entries, e.g. %s"
                    % (len(pool), ", ".join(pool[:12]))
                )
            else:
                sec.append("- Wrong answers drawn from: %s" % ", ".join(pool))
            if t.note:
                sec.append("- Note: " + t.note)
            sec.append("")
        sections.append(sec)
    out.append(
        "Questions the game can generate: Easy %d, Normal %d, Hard %d."
        % (total["easy"], total["normal"], total["hard"])
    )
    out.append("")
    for sec in sections:
        out += sec
    text = "\n".join(out).rstrip() + "\n"
    # Stadium 2 draws the gender signs with these code points.
    return text.replace("\u00be", "\u2640").replace("\u00a9", "\u2642")

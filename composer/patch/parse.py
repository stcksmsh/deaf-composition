"""Patch DSL text to statements. Syntax only: what the words mean is checked in compile.py.

Top-level statements start in column 0; an indented line belongs to the voice above it.
"""
import re
from dataclasses import dataclass, field

NAME = re.compile(r"[a-z][a-z0-9_-]*")
MACRO = re.compile(r"m[1-8]")
BANKS = ("A", "B", "C")
# kabl routes a macro output to any number of params (builtins/macros.rs: "as many controls as
# you like"); 16 keeps a macro line readable and is kabl's per-launch macro-target cap.
MAX_MACRO_TARGETS = 16


@dataclass(frozen=True, order=True)
class Diag:
    line: int
    field: str
    reason: str

    def __str__(self):
        return f"line {self.line}, field '{self.field}': {self.reason}"


@dataclass
class Voice:
    name: str
    line: int
    composite: str | None  # None for a raw voice
    level: str = "0dB"
    level_line: int = 0
    row: str | None = None
    sets: list = field(default_factory=list)  # (key, value, line)
    rate: tuple | None = None  # (text, line)
    gate: tuple | None = None  # (text, line)
    patterns: dict = field(default_factory=dict)  # bank -> (tokens, motif (name, shift) | None, line)
    snapshots: list = field(default_factory=list)  # (name, [(key, value)], line)
    modules: dict = field(default_factory=dict)  # raw: n -> (kind, line)
    cables: list = field(default_factory=list)  # raw: (from, to, line)
    inputs: dict = field(default_factory=dict)  # raw: pitch|gate -> (ref, line)
    out: tuple | None = None  # raw: (ref, line)


@dataclass
class Source:
    track: tuple | None = None  # (name, line)
    tempo: tuple | None = None  # (text, line)
    motifs: dict = field(default_factory=dict)  # name -> (tokens, line)
    voices: list = field(default_factory=list)
    macros: list = field(default_factory=list)  # (mK, [(target, lo, hi)], line)
    banks: list = field(default_factory=list)  # (cue, voice, bank, line)
    buses: list = field(default_factory=list)  # (bus, key, value, line)


def parse(text, diags):
    src = Source()
    voice = None
    for n, raw in enumerate(text.splitlines(), 1):
        body = raw.split("#", 1)[0]
        words = body.split()
        if not words:
            continue
        indented = body[0] in " \t"
        if indented:
            if voice is None:
                diags.append(Diag(n, words[0], "indented line outside a voice"))
            else:
                voice_line(voice, words, n, diags)
            continue
        voice = None
        head, args = words[0], words[1:]
        if head == "track":
            if len(args) != 1 or not NAME.fullmatch(args[0]):
                diags.append(Diag(n, "track", "expected 'track <name>' with a lowercase name"))
            elif src.track:
                diags.append(Diag(n, "track", f"track already named on line {src.track[1]}"))
            else:
                src.track = (args[0], n)
        elif head == "tempo":
            if len(args) != 1:
                diags.append(Diag(n, "tempo", "expected 'tempo <bpm>'"))
            elif src.tempo:
                diags.append(Diag(n, "tempo", f"tempo already set on line {src.tempo[1]}"))
            else:
                src.tempo = (args[0], n)
        elif head == "motif":
            if len(args) < 2 or not NAME.fullmatch(args[0]):
                diags.append(Diag(n, "motif", "expected 'motif <name> <steps...>'"))
            elif src.motifs:
                first = next(iter(src.motifs.values()))[1]
                diags.append(Diag(n, "motif", f"a patch has one motif; it is defined on line {first}"))
            else:
                src.motifs[args[0]] = (args[1:], n)
        elif head == "voice":
            voice = voice_head(src, args, n, diags)
        elif head == "macro":
            macro_line(src, args, n, diags)
        elif head == "bank":
            if len(args) != 3:
                diags.append(Diag(n, "bank", "expected 'bank <cue> <voice> <A|B|C>'"))
            else:
                src.banks.append((args[0], args[1], args[2], n))
        elif head == "bus":
            if len(args) != 3:
                diags.append(Diag(n, "bus", "expected 'bus <glue|space|sum> <control> <value>'"))
            else:
                src.buses.append((args[0], args[1], args[2], n))
        else:
            diags.append(Diag(n, head, "unknown statement; expected track, tempo, motif, voice, macro, bank or bus"))
    return src


def voice_head(src, args, n, diags):
    if len(args) < 2 or not NAME.fullmatch(args[0]):
        diags.append(Diag(n, "voice", "expected 'voice <name> <composite|raw> [level <dB>] [row <drum row>]'"))
        return None
    if any(v.name == args[0] for v in src.voices):
        diags.append(Diag(n, "voice", f"voice '{args[0]}' is already defined"))
        return None
    v = Voice(args[0], n, None if args[1] == "raw" else args[1], level_line=n)
    rest = args[2:]
    while rest:
        if len(rest) < 2 or rest[0] not in ("level", "row"):
            diags.append(Diag(n, rest[0], "expected 'level <dB>' or 'row <drum row>'"))
            break
        if rest[0] == "level":
            v.level = rest[1]
        else:
            v.row = rest[1]
        rest = rest[2:]
    src.voices.append(v)
    return v


def voice_line(v, words, n, diags):
    head, args = words[0], words[1:]
    if head in BANKS:
        if head in v.patterns:
            diags.append(Diag(n, head, f"bank {head} already set on line {v.patterns[head][2]}"))
        elif args[:1] == ["motif"]:
            if len(args) not in (2, 3):
                diags.append(Diag(n, head, "expected '<bank> motif <name> [+/-semitones]'"))
            else:
                v.patterns[head] = (None, (args[1], args[2] if len(args) == 3 else "0"), n)
        else:
            v.patterns[head] = (args, None, n)
    elif head == "D":
        diags.append(Diag(n, "D", "bank D is the reserved rest bank; patterns go in A, B or C"))
    elif head == "set":
        if len(args) != 2:
            diags.append(Diag(n, "set", "expected 'set <control> <value>'"))
        else:
            v.sets.append((args[0], args[1], n))
    elif head in ("rate", "gate"):
        if len(args) != 1:
            diags.append(Diag(n, head, f"expected '{head} <value>'"))
        else:
            setattr(v, head, (args[0], n))
    elif head == "snapshot":
        if len(args) < 3 or len(args) % 2 == 0:
            diags.append(Diag(n, "snapshot", "expected 'snapshot <name> <control> <value> ...'"))
        else:
            pairs = list(zip(args[1::2], args[2::2]))
            v.snapshots.append((args[0], pairs, n))
    elif head == "module":
        if len(args) != 2 or not args[0].isdigit():
            diags.append(Diag(n, "module", "expected 'module <number> <kind>'"))
        elif int(args[0]) in v.modules:
            diags.append(Diag(n, "module", f"module {args[0]} already defined"))
        else:
            v.modules[int(args[0])] = (args[1], n)
    elif head == "cable":
        if len(args) != 2:
            diags.append(Diag(n, "cable", "expected 'cable <n.port> <n.port>'"))
        else:
            v.cables.append((args[0], args[1], n))
    elif head == "in":
        if len(args) != 2 or args[0] not in ("pitch", "gate"):
            diags.append(Diag(n, "in", "expected 'in <pitch|gate> <n.port>'"))
        else:
            v.inputs[args[0]] = (args[1], n)
    elif head == "out":
        if len(args) != 1:
            diags.append(Diag(n, "out", "expected 'out <n.port>'"))
        else:
            v.out = (args[0], n)
    else:
        diags.append(Diag(n, head, "unknown voice statement; expected A, B, C, set, rate, gate, snapshot, module, cable, in or out"))


def macro_line(src, args, n, diags):
    if len(args) < 3 or not MACRO.fullmatch(args[0]):
        diags.append(Diag(n, "macro", "expected 'macro <m1-m8> <target> <lo..hi> ...'"))
        return
    if any(m[0] == args[0] for m in src.macros):
        diags.append(Diag(n, args[0], f"macro {args[0]} is already mapped"))
        return
    pairs = args[1:]
    if len(pairs) % 2 or not 1 <= len(pairs) // 2 <= MAX_MACRO_TARGETS:
        diags.append(Diag(n, args[0], f"a macro maps 1 to {MAX_MACRO_TARGETS} '<target> <lo..hi>' pairs"))
        return
    targets = []
    for target, rng in zip(pairs[::2], pairs[1::2]):
        lo, sep, hi = rng.partition("..")
        if not sep or not lo or not hi:
            diags.append(Diag(n, target, f"'{rng}' is not a range; expected <lo>..<hi>"))
            return
        targets.append((target, lo, hi))
    src.macros.append((args[0], targets, n))

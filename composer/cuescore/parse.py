"""Parse the cue-score DSL into a Score. Nothing raises: every problem becomes a Diagnostic.

The syntax is documented in docs/cue-score.md. Lines are split like a shell would split
them (shlex): `#` starts a comment, double quotes group a hard_cut reason.
"""
import re
import shlex
from dataclasses import dataclass, field
from decimal import Decimal

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_\-]*\Z")
INT = re.compile(r"-?\d+\Z")
DEC = re.compile(r"-?\d+(\.\d+)?\Z")
MACRO = re.compile(r"m(\d+)\Z")
CURVES = ("lin", "exp", "log", "smooth")
HEADER = ("tempo", "meter", "bars", "seed", "roster")
TEMPO_RANGE = (Decimal(20), Decimal(300))
MAX_VOICES = 8
MAX_CUES = 32
MAX_MACROS = 8
# Per-voice automation lanes: `fade` moves the voice's mixer level, `tone` its tone control.
LANES = ("fade", "tone")


@dataclass(frozen=True)
class Diagnostic:
    code: str
    line: int
    message: str
    field: str | None = None

    def __str__(self):
        where = f"line {self.line}" + (f", field '{self.field}'" if self.field else "")
        return f"{where}: {self.message} [{self.code}]"


@dataclass
class Cue:
    index: int
    name: str
    voices: tuple
    line: int


@dataclass
class Section:
    name: str
    start: int
    bars: int
    line: int


@dataclass
class Event:
    bar: int
    kind: str  # cue | macro | fade | tone | morph | hard_cut
    line: int
    cue: str | None = None
    macro: int | None = None
    start: Decimal | None = None
    end: Decimal | None = None
    length: int | None = None  # ramp length in bars
    curve: str | None = None
    voice: str | None = None
    snapshot: str | None = None
    beats: int | None = None
    reason: str | None = None


@dataclass
class Score:
    tempo: Decimal | None = None
    meter: tuple | None = None
    bars: int | None = None
    seed: int | None = None
    roster: list = field(default_factory=list)
    header_lines: dict = field(default_factory=dict)
    cues: dict = field(default_factory=dict)
    sections: list = field(default_factory=list)
    events: list = field(default_factory=list)
    empty: bool = False


def _split(raw):
    lex = shlex.shlex(raw, posix=True)
    lex.whitespace_split = True
    lex.commenters = "#"
    return list(lex)


def parse(text):
    """Return (Score, diagnostics). An empty score gives exactly one E00 diagnostic."""
    s = Score()
    out = []

    def err(code, line, message, fld=None):
        out.append(Diagnostic(code, line, message, fld))

    def int_arg(tok, line, fld, lo=None):
        if not INT.match(tok):
            err("S01", line, f"expected a whole number, got '{tok}'", fld)
            return None
        v = int(tok)
        if lo is not None and v < lo:
            err("S05", line, f"must be at least {lo}, got {v}", fld)
            return None
        return v

    def name_arg(tok, line, fld):
        if not NAME.match(tok):
            err("S01", line, f"'{tok}' is not a valid name (letters, digits, _ and -, not starting with a digit)", fld)
            return None
        return tok

    seen_any = False
    for n, raw in enumerate(text.splitlines(), 1):
        try:
            toks = _split(raw)
        except ValueError as e:
            seen_any = True
            err("S01", n, f"cannot read the line: {e}")
            continue
        if not toks:
            continue
        seen_any = True
        head, args = toks[0], toks[1:]

        if head in HEADER and head in s.header_lines:
            err("S03", n, f"'{head}' is already set on line {s.header_lines[head]}", head)
            continue

        if head in ("tempo", "bars", "seed", "meter"):
            if len(args) != 1:
                err("S01", n, f"'{head}' takes exactly one value", head)
                continue
            s.header_lines[head] = n
            v = args[0]
            if head == "tempo":
                if not DEC.match(v):
                    err("S01", n, f"expected a number in bpm, got '{v}'", head)
                elif not TEMPO_RANGE[0] <= Decimal(v) <= TEMPO_RANGE[1]:
                    err("S05", n, f"tempo must be {TEMPO_RANGE[0]}-{TEMPO_RANGE[1]} bpm, got {v}", head)
                else:
                    s.tempo = Decimal(v)
            elif head == "bars":
                s.bars = int_arg(v, n, head, lo=1)
            elif head == "seed":
                s.seed = int_arg(v, n, head, lo=0)
            else:
                m = re.fullmatch(r"(\d+)/(\d+)", v)
                if not m:
                    err("S01", n, f"expected a meter like 4/4, got '{v}'", head)
                elif (int(m[1]), int(m[2])) != (4, 4):
                    err("S04", n, f"only 4/4 is supported, got {v}", head)
                else:
                    s.meter = (4, 4)

        elif head == "roster":
            s.header_lines[head] = n
            if not 1 <= len(args) <= MAX_VOICES:
                err("S05", n, f"the roster needs 1-{MAX_VOICES} voices, got {len(args)}", head)
            for v in args:
                if name_arg(v, n, head) is None:
                    continue
                if v in s.roster:
                    err("S03", n, f"voice '{v}' is listed twice", head)
                    continue
                s.roster.append(v)

        elif head == "cue":
            if args and args[0].endswith(":") and len(args[0]) > 1:
                name, voices = args[0][:-1], args[1:]
            elif len(args) >= 2 and args[1] == ":":
                name, voices = args[0], args[2:]
            else:
                err("S01", n, "expected 'cue <name>: <voices>' (events go after 'at <bar>')")
                continue
            if name_arg(name, n, "name") is None:
                continue
            if name in s.cues:
                err("S03", n, f"cue '{name}' is already declared on line {s.cues[name].line}", "name")
                continue
            if len(s.cues) >= MAX_CUES:
                err("S05", n, f"at most {MAX_CUES} cues", "name")
                continue
            kept = []
            for v in voices:
                if name_arg(v, n, "voices") is None:
                    continue
                if v in kept:
                    err("S03", n, f"voice '{v}' is listed twice", "voices")
                    continue
                kept.append(v)
            s.cues[name] = Cue(len(s.cues) + 1, name, tuple(kept), n)

        elif head == "section":
            if len(args) != 3:
                err("S01", n, "expected 'section <name> <start_bar> <bars>'")
                continue
            name = name_arg(args[0], n, "name")
            start = int_arg(args[1], n, "start_bar", lo=0)
            bars = int_arg(args[2], n, "bars", lo=1)
            if None in (name, start, bars):
                continue
            prev = next((x for x in s.sections if x.name == name), None)
            if prev:
                err("S03", n, f"section '{name}' is already declared on line {prev.line}", "name")
                continue
            s.sections.append(Section(name, start, bars, n))

        elif head == "at":
            ev = _parse_event(args, n, err, int_arg, name_arg)
            if ev is not None:
                s.events.append(ev)

        else:
            err("S01", n, f"unknown statement '{head}'")

    if not seen_any:
        s.empty = True
        return s, [Diagnostic("E00", 1, "empty score")]
    return s, out


def _parse_event(args, n, err, int_arg, name_arg):
    if len(args) < 2:
        err("S01", n, "expected 'at <bar> <event>'")
        return None
    if not INT.match(args[0]):
        err("S01", n, f"expected a bar number, got '{args[0]}'", "bar")
        return None
    bar = int(args[0])
    kind, rest = args[1], args[2:]

    if kind == "cue":
        if len(rest) != 1:
            err("S01", n, "expected 'at <bar> cue <name>'")
            return None
        return Event(bar, "cue", n, cue=rest[0])

    if kind == "hard_cut":
        if len(rest) > 1:
            err("S01", n, 'the reason must be one quoted string: hard_cut "<reason>"', "reason")
            return None
        reason = rest[0].strip() if rest else ""
        if not reason:
            err("R2a", n, "hard_cut needs a non-empty reason", "reason")
        return Event(bar, "hard_cut", n, reason=reason)

    if kind == "morph":
        if len(rest) != 5 or rest[2] != "over" or rest[4] not in ("beat", "beats"):
            err("S01", n, "expected 'at <bar> morph <voice> <snapshot> over <n> beats'")
            return None
        voice = name_arg(rest[0], n, "voice")
        snap = name_arg(rest[1], n, "snapshot")
        beats = int_arg(rest[3], n, "over", lo=1)
        if None in (voice, snap, beats):
            return None
        return Event(bar, "morph", n, voice=voice, snapshot=snap, beats=beats)

    m = MACRO.match(kind)
    if m:
        macro = int(m[1])

        def in_range():
            if not 1 <= macro <= MAX_MACROS:
                err("S05", n, f"macros are m1-m{MAX_MACROS}, got {kind}", "macro")
                return False
            return True

        ramp = _parse_ramp(rest, n, err, int_arg, "mK", "macro values", in_range)
        if ramp is None:
            return None
        return Event(bar, "macro", n, macro=macro, **ramp)

    if kind in LANES:
        usage = f"expected 'at <bar> {kind} <voice> <from>-><to> over <n> bars <lin|exp|log|smooth>'"
        if not rest:
            err("S01", n, usage)
            return None
        voice = name_arg(rest[0], n, "voice")
        ramp = _parse_ramp(rest[1:], n, err, int_arg, f"{kind} <voice>", f"{kind} values")
        if voice is None or ramp is None:
            return None
        return Event(bar, kind, n, voice=voice, **ramp)

    err("S01", n, f"unknown event '{kind}' (cue, mK, fade, tone, morph, hard_cut)")
    return None


def _parse_ramp(rest, n, err, int_arg, what, values_are, check=lambda: True):
    """'<from>-><to> over <n> bars <curve>' to Event fields, or None after reporting. `check`
    runs once the shape is right and reports its own error."""
    usage = f"expected 'at <bar> {what} <from>-><to> over <n> bars <lin|exp|log|smooth>'"
    if "over" not in rest:
        err("S01", n, usage)
        return None
    k = rest.index("over")
    tail = rest[k + 1:]
    values = "".join(rest[:k]).split("->")
    if len(values) != 2 or len(tail) != 3 or tail[1] not in ("bar", "bars"):
        err("S01", n, usage)
        return None
    ok = check()
    vals = []
    for fld, v in zip(("from", "to"), values):
        if not DEC.match(v):
            err("S01", n, f"expected a number, got '{v}'", fld)
            ok = False
        elif not 0 <= Decimal(v) <= 1:
            err("S05", n, f"{values_are} are 0-1, got {v}", fld)
            ok = False
        else:
            vals.append(Decimal(v))
    length = int_arg(tail[0], n, "over", lo=1)
    if tail[2] not in CURVES:
        err("S01", n, f"curve must be one of {', '.join(CURVES)}, got '{tail[2]}'", "curve")
        ok = False
    if not ok or length is None:
        return None
    return {"start": vals[0], "end": vals[1], "length": length, "curve": tail[2]}

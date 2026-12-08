"""Patch DSL statements plus a cue score's meta to a kabl patch, its stems and its binding."""
import copy
import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path

from . import kabl, units
from .parse import Diag, parse

VOICE_COMPOSITES = ("analog-voice", "drum-kit", "sequenced-part", "sequenced-part-sub")
BUSES = {"glue": "glue-bus", "space": "space", "sum": "stereo-sum"}
# glue-bus's factory Tone is a 4-pole lowpass at 1600 Hz across the whole mix, which buried
# every hat in Phase 1. A patch that does not set `bus glue tone` gets it fully open.
GLUE_TONE_HZ = 20000.0
# The space bus is in series after the mixer, so every voice, drums included, goes through it.
# Its factory echo (12%, free 310 ms, 40% feedback) and room (10%) smeared every kick and hat
# off the beat grid. A patch that does not set a control here gets this value instead. Sync 3
# is a dotted 1/8 of the clock (kabl delay: 0 free, 1 1/16, 2 1/8, 3 1/8D, 4 1/4); it is left
# off when the patch sets `time`, so a free time is heard as written.
SPACE_DEFAULTS = {"echo": 0.0, "room": 0.0, "sync": 3.0}
DRUM_ROWS = ("kick", "snare", "clap", "chat", "ohat", "tom", "perc1", "perc2")
# drum.grid has 8 rows, but kabl's drum-kit composite (3443dc64) cables only the first six to
# a voice: rows perc1 and perc2 trigger nothing and render silence (QUESTIONS.md).
UNWIRED_ROWS = ("perc1", "perc2")
DRUM_CHANCES = (100, 75, 50, 25)  # drum.grid's CHANCE table, by code index
RATES = {"1/16": 1, "1/8": 2, "1/4": 4, "1/2": 8}  # clock.div of the 16th-note clock
STEP_COUNTS = (8, 16)
BANK_PREFIX = {"A": "", "B": "b.", "C": "c.", "D": "d."}
BANK_INDEX = {"A": 0, "B": 1, "C": 2, "D": 3}
MAX_CUES = 32  # kabl_modules::builtins::cues::CUES
MAX_SNAPSHOTS = 16
STEP = re.compile(r"(\.|x|[+-]?\d+)(?:\?(\d+))?")
# kabl's route amount (panels::ROUTE_AMOUNT): a CableParam control's raw range.
ROUTE_AMOUNT = (-1.0, 1.0, 0.25, "", "Linear")
X_STEP = 210.0
# The control a cue score's `tone` lane moves, per voice composite.
TONE = {"analog-voice": "cutoff", "drum-kit": "bus-tone", "sequenced-part": "tone", "sequenced-part-sub": "tone"}
# Where a `tone` lane at 0 leaves the control, when not at the bottom of its knob travel. The
# drum-kit's bus-tone is a lowpass over its clap, hats and snare: at 20 Hz a closed hat
# rendered at -96.7 dBFS peak (-28.7 at 20 kHz); at 4 kHz, -40.3.
TONE_FLOOR = {"drum-kit": 4000.0}
LANES = ("fade", "tone")  # composer.cuescore's lanes, driven by outputs m1 and m2 of a voice's lane macro
HELD_GAIN = "the output vca's gain is 0 so the rest bank D is silent; the compiler sets it, open the vca through its cv"


class StepError(ValueError):
    pass


def f32(v):
    """A computed value written with the precision kabl stores (f32), so files stay short."""
    return float(f"{v:.7g}")


def parse_steps(tokens, drum):
    """Step tokens to [(on, pitch, probability)]. Melodic: '.', '<semitones>', '<st>?<prob%>'.
    Drum: '.', 'x', 'x?<prob%>' with prob one of drum.grid's chances."""
    if len(tokens) not in STEP_COUNTS:
        raise StepError(f"{len(tokens)} steps; a pattern has 8 or 16 steps")
    steps = []
    for n, tok in enumerate(tokens, 1):
        m = STEP.fullmatch(tok)
        if not m:
            raise StepError(f"step {n} '{tok}' is not a step; expected '.', {'x' if drum else 'a semitone number'} or with '?<prob>'")
        head, prob = m.group(1), m.group(2)
        if head == ".":
            if prob is not None:
                raise StepError(f"step {n} '{tok}': a rest has no probability")
            steps.append((False, 0, 100))
            continue
        if drum and head != "x":
            raise StepError(f"step {n} '{tok}': a drum step is 'x' or '.', not a pitch")
        if not drum and head == "x":
            raise StepError(f"step {n} '{tok}': a melodic step is a semitone number, not 'x'")
        p = 100 if prob is None else int(prob)
        if drum and p not in DRUM_CHANCES:
            raise StepError(f"step {n} '{tok}': drum probability is one of 100, 75, 50, 25")
        if not 1 <= p <= 100:
            raise StepError(f"step {n} '{tok}': probability {p} is out of range 1..100")
        pitch = 0 if drum else int(head)
        if not -24 <= pitch <= 24:
            raise StepError(f"step {n} '{tok}': pitch {pitch} is out of range -24..24 st")
        steps.append((True, pitch, p))
    return steps


def transpose(steps, shift):
    out = []
    for n, (on, pitch, p) in enumerate(steps, 1):
        if on and not -24 <= pitch + shift <= 24:
            raise StepError(f"step {n}: pitch {pitch} {shift:+d} is out of range -24..24 st")
        out.append((on, pitch + shift if on else 0, p))
    return out


def osc2_follows(v):
    """`v` with octave-2 set wherever octave-1 is, when the voice never names octave-2.
    analog-voice's osc 2 otherwise stays at kabl's factory 261.63 Hz (C4) under a voice
    rooted elsewhere by octave-1: phase1b s1/6 played a C4 osc 2 under bass B1 and lead B3,
    a minor 9th and a minor 2nd above every note."""
    named = any(k == "octave-2" for k, _, _ in v.sets) or any(k == "octave-2" for _, pairs, _ in v.snapshots
                                                             for k, _ in pairs)
    if named:
        return v
    return replace(v, sets=v.sets + [("octave-2", t, line) for k, t, line in v.sets if k == "octave-1"],
                   snapshots=[(name, pairs + [("octave-2", t) for k, t in pairs if k == "octave-1"], line)
                              for name, pairs, line in v.snapshots])


def grid_cells(steps):
    """One drum.grid row as its four packed chunks: 5-bit codes, 4 steps per chunk."""
    chunks = [0, 0, 0, 0]
    for n, (on, _, p) in enumerate(steps):
        if on:
            code = 1 + 3 + 4 * DRUM_CHANCES.index(p)  # velocity index 3 = full
            chunks[n // 4] |= code << (5 * (n % 4))
    return chunks


def meta_lines(text, key):
    """Line numbers of the string items of top-level array `key` in indent-2 JSON text, and
    of the array itself."""
    lines = text.splitlines()
    head = next((i for i, ln in enumerate(lines, 1) if ln.strip() == f'"{key}": ['), 0)
    items = {}
    for i in range(head, len(lines)):
        s = lines[i].strip().rstrip(",")
        if s.startswith("]"):
            break
        if s.startswith('"'):
            items.setdefault(json.loads(s), i + 1)
    return head, items


def cue_lines(text):
    """Cue name -> line of its "name" in the "cues" array of indent-2 score.meta.json text."""
    lines = text.splitlines()
    out = {}
    inside = False
    for i, ln in enumerate(lines, 1):
        if ln == '  "cues": [':
            inside = True
        elif inside and ln.startswith("  ]"):
            break
        elif inside:
            m = re.fullmatch(r'\s*"name": (".*"),?', ln)
            if m:
                out.setdefault(json.loads(m.group(1)), i)
    return out


class PatternParams:
    """A seq's or drum.grid's params as the step patterns write them; a param a `set` also
    wrote is an error on that set's line."""

    def __init__(self, c, mid):
        self.c, self.mid = c, mid

    def __setitem__(self, name, value):
        line = self.c.owner.get(("Param", self.mid, name))
        if line is not None:
            self.c.err(line, name, "is written by the step patterns; set it there")
        self.c.patch.modules[self.mid]["params"][name] = value


@dataclass
class Built:
    name: str
    line: int
    composite: int | None = None  # composite id in the patch
    package: str = "raw"
    modules: list = field(default_factory=list)
    seq: int = 0  # the seq or drum.grid the cues switch
    out: dict = None
    banks: set = field(default_factory=set)
    controls: dict = field(default_factory=dict)  # slug -> (exposure id, exposure)
    raw_ids: dict = field(default_factory=dict)  # raw: n -> module id
    snapshots: dict = field(default_factory=dict)
    mixer: tuple = None
    held: tuple = None  # raw: ref_id of the output vca's gain, which the compiler owns


class Compiler:
    def __init__(self, kabl_dir, kinds, diags):
        self.kabl_dir = kabl_dir
        self.kinds = kinds
        self.diags = diags
        self.patch = kabl.Patch()
        self.owner = {}  # (module or cable, id, param) -> line that set it

    def err(self, line, fld, reason):
        self.diags.append(Diag(line, fld, reason))

    # ---- values -------------------------------------------------------------------------

    def info(self, ref):
        kind, rid, name = kabl.ref_id(ref)
        if kind == "CableParam":
            return ROUTE_AMOUNT, None
        mkind = self.patch.modules[rid]["kind"]
        return self.kinds[mkind]["params"].get(name), mkind

    def convert(self, ref, text):
        (lo, hi, _, unit, taper), mkind = self.info(ref)
        _, _, name = kabl.ref_id(ref)
        return units.to_raw(text, unit, lo, hi, taper == "Stepped", units.CHOICES.get((mkind, name)))

    def control_writes(self, e, text):
        """[(target, raw)] for setting control exposure `e` to `text`. A mapped control takes
        its display units and moves each target along its scale, as kabl's knob does."""
        targets = [e["target"]] + e.get("also", [])
        m = e.get("mapping")
        if not m:
            v = self.convert(e["target"], text)
            return [(t, v) for t in targets]
        d = m["display"]
        shown = units.to_raw(text, m.get("unit", ""), min(d["lo"], d["hi"]), max(d["lo"], d["hi"]))
        t = units.scale_position(d, shown)
        return [(tgt, f32(units.scale_at(s, t))) for tgt, s in zip(targets, m["scales"])]

    def write(self, ref, value, line, what):
        kind, rid, name = kabl.ref_id(ref)
        key = (kind, rid, name)
        if key in self.owner:
            self.err(line, what, f"already set on line {self.owner[key]}")
            return
        self.owner[key] = line
        if kind == "CableParam":
            self.patch.cables[rid]["params"][name] = value
        else:
            self.patch.modules[rid]["params"][name] = value

    # ---- voices -------------------------------------------------------------------------

    def voice(self, v, y, motif, clock_out):
        b = Built(v.name, v.line, package=v.composite or "raw")
        if v.composite is None:
            self.raw_voice(v, b, y)
            if b.seq:
                self.patch.connect(clock_out(v), {"Module": {"id": b.seq, "port": "clock"}})
        else:
            if v.composite not in VOICE_COMPOSITES:
                self.err(v.line, "composite", f"'{v.composite}' is not a voice; use raw or one of {', '.join(VOICE_COMPOSITES)}")
                return None
            try:
                pkg = kabl.load_package(self.kabl_dir, v.composite, self.kinds)
            except kabl.PackageError as e:
                self.err(v.line, "composite", str(e))
                return None
            b.composite, mmap, _ = self.patch.insert(pkg, y)
            b.modules = sorted(mmap.values())
            c = self.patch.composites[b.composite]
            b.controls = {kabl.slug(e["label"]): (int(k), e) for k, e in sorted(c["controls"].items(), key=lambda kv: int(kv[0]))}
            ports = {kabl.slug(e["label"]): e for e in c["ports"].values()}
            b.out = ports["out"]["target"]
            drum = v.composite == "drum-kit"
            if drum:
                b.seq = next(m for m in b.modules if self.patch.modules[m]["kind"] == "drum.grid")
            elif v.composite.startswith("sequenced-part"):
                b.seq = next(m for m in b.modules if self.patch.modules[m]["kind"] == "seq")
            else:
                b.seq = self.add_seq(b, y, ports["pitch"], ports["gate"])
            clock_in = ports.get("clock")
            if clock_in:
                for t in [clock_in["target"]] + clock_in.get("also", []):
                    self.patch.connect(clock_out(v), t)
            else:
                self.patch.connect(clock_out(v), {"Module": {"id": b.seq, "port": "clock"}})
            for key, text, line in v.sets:
                if key not in b.controls:
                    self.err(line, key, f"'{v.composite}' has no control '{key}'; it has {', '.join(b.controls)}")
                    continue
                try:
                    for t, raw in self.control_writes(b.controls[key][1], text):
                        self.write(t, raw, line, key)
                except units.UnitError as e:
                    self.err(line, key, str(e))
        if b.seq == 0:
            return None
        drum = v.composite == "drum-kit"
        if drum and v.row not in DRUM_ROWS:
            self.err(v.line, "row", f"a drum-kit voice names its row: one of {', '.join(DRUM_ROWS)}")
        elif drum and v.row in UNWIRED_ROWS:
            playable = ", ".join(r for r in DRUM_ROWS if r not in UNWIRED_ROWS)
            self.err(v.line, "row", f"row {v.row} has no drum voice in the drum-kit composite and would "
                                    f"render silence; use one of {playable}")
        if not drum and v.row is not None:
            self.err(v.line, "row", "only a drum-kit voice has a row")
        if v.gate:
            text, line = v.gate
            if drum:
                self.err(line, "gate", "a drum voice has no gate length")
            else:
                try:
                    pct = units.to_raw(text, "%", 1, 100)
                    self.write({"Param": {"id": b.seq, "param": "gate_len"}}, pct, line, "gate")
                    self.write({"Param": {"id": b.seq, "param": "gate_mode"}}, 1.0, line, "gate")
                except units.UnitError as e:
                    self.err(line, "gate", str(e))
        self.patterns(v, b, drum, motif)
        self.snapshots(v, b, y)
        return b

    def add_seq(self, b, y, pitch, gate):
        seq = self.patch.add("seq", 1400, y)
        b.modules.append(seq)
        for port, e in (("pitch", pitch), ("gate", gate)):
            for t in [e["target"]] + e.get("also", []):
                self.patch.connect({"Module": {"id": seq, "port": port}}, t)
        return seq

    def raw_voice(self, v, b, y):
        for k, (n, (kind, line)) in enumerate(sorted(v.modules.items())):
            if kind not in self.kinds:
                self.err(line, "module", f"unknown module kind '{kind}'")
                continue
            b.raw_ids[n] = self.patch.add(kind, 24 + X_STEP * k, y)
        b.modules = sorted(b.raw_ids.values())
        if not v.modules:
            self.err(v.line, "voice", "a raw voice lists its modules with 'module <n> <kind>'")
            return
        if v.out is None:
            self.err(v.line, "out", "a raw voice names its audio output with 'out <n.port>'")
            return
        b.out = self.raw_ref(b, v.out[0], v.out[1], "Output")
        vca = None
        if b.out is not None:
            vca = b.out["Module"]["id"]
            if self.patch.modules[vca]["kind"] != "vca":
                self.err(v.out[1], "out", f"a raw voice's out is a vca's out, so the rest bank D is silent; this is a {self.patch.modules[vca]['kind']}")
                vca = None
            else:
                b.held = ("Param", vca, "gain")
                self.write({"Param": {"id": vca, "param": "gain"}}, 0.0, v.out[1], "out")
        for key, text, line in v.sets:
            ref = self.raw_ref(b, key, line, "Param")
            if ref is None:
                continue
            if kabl.ref_id(ref) == b.held:
                self.err(line, key, HELD_GAIN)
                continue
            try:
                self.write(ref, self.convert(ref, text), line, key)
            except units.UnitError as e:
                self.err(line, key, str(e))
        cables = []
        for frm, to, line in v.cables:
            a, z = self.raw_ref(b, frm, line, "Output"), self.raw_ref(b, to, line, "Input")
            if a and z:
                self.patch.connect(a, z)
                cables.append((a, z, line))
        ins = {}
        for port in ("pitch", "gate"):
            if port in v.inputs:
                ref = self.raw_ref(b, v.inputs[port][0], v.inputs[port][1], "Input")
                ins[port] = {"target": ref} if ref else {"target": None}
        if vca is not None:
            self.check_gated(v, vca, cables, ins)
        if b.out is None or any(e["target"] is None for e in ins.values()):
            return
        seq = self.patch.add("seq", 24 + X_STEP * len(v.modules), y)
        b.modules.append(seq)
        for port, e in ins.items():
            self.patch.connect({"Module": {"id": seq, "port": port}}, e["target"])
        b.seq = seq

    def check_gated(self, v, vca, cables, ins):
        """A raw voice is silent on the rest bank D: its output vca (gain 0) opens only by
        env.* outputs whose gate is the voice's `in gate`."""
        cv = {"Module": {"id": vca, "port": "cv"}}
        for port, e in ins.items():
            if e["target"] == cv:
                self.err(v.inputs[port][1], "in", f"the output vca's cv takes only env.* outputs; route {port} through an env")
        feeds = [(a, line) for a, z, line in cables if z == cv]
        if not feeds and not any(e["target"] == cv for e in ins.values()):
            self.err(v.out[1], "out", "nothing opens the output vca; cable an env.* out to its cv")
        gate_in = ins.get("gate", {}).get("target")
        for a, line in feeds:
            src = a["Module"]["id"]
            kind = self.patch.modules[src]["kind"]
            env_gate = {"Module": {"id": src, "port": "gate"}}
            if not kind.startswith("env."):
                self.err(line, "cable", f"the output vca's cv takes only env.* outputs, so the rest bank D is silent; this is a {kind}")
            elif gate_in != env_gate or any(z == env_gate for _, z, _ in cables) or ins.get("pitch", {}).get("target") == env_gate:
                self.err(line, "cable", "the env opening the output vca takes its gate from the voice's 'in gate' only")

    def raw_ref(self, b, text, line, want):
        """'<n>.<port or param>' of a raw voice to a PortRef; `want` is Param, Input or Output."""
        n, _, name = text.partition(".")
        if not n.isdigit() or not name:
            self.err(line, text, "expected '<module number>.<name>'")
            return None
        mid = b.raw_ids.get(int(n))
        if mid is None:
            self.err(line, text, f"no module {n} in this voice")
            return None
        kind = self.patch.modules[mid]["kind"]
        if want == "Param":
            if name not in self.kinds[kind]["params"]:
                self.err(line, text, f"'{kind}' has no param '{name}'; it has {', '.join(self.kinds[kind]['params'])}")
                return None
            return {"Param": {"id": mid, "param": name}}
        port = self.kinds[kind]["ports"].get(name)
        if port is None or port[1] != want:
            have = [p for p, (_, d, _) in self.kinds[kind]["ports"].items() if d == want]
            self.err(line, text, f"'{kind}' has no {want.lower()} port '{name}'; it has {', '.join(have) or 'none'}")
            return None
        return {"Module": {"id": mid, "port": name}}

    def patterns(self, v, b, drum, motif):
        banks = {}
        for bank, (tokens, ref, line) in sorted(v.patterns.items()):
            try:
                if ref is not None:
                    name, shift = ref
                    if drum:
                        raise StepError("a drum voice cannot play the motif")
                    if motif is None or motif[0] != name:
                        raise StepError(f"no motif '{name}'")
                    if not re.fullmatch(r"[+-]?\d+", shift):
                        raise StepError(f"'{shift}' is not a whole number of semitones")
                    steps = transpose(motif[1], int(shift))
                else:
                    steps = parse_steps(tokens, drum)
            except StepError as e:
                self.err(line, bank, str(e))
                continue
            banks[bank] = (steps, line)
        if "A" not in v.patterns:
            self.err(v.line, "A", "every voice has a bank A pattern")
            return
        lengths = {len(s) for s, _ in banks.values()}
        if len(lengths) > 1:
            first = banks[min(banks)]
            for bank, (steps, line) in sorted(banks.items()):
                if len(steps) != len(first[0]):
                    self.err(line, bank, f"{len(steps)} steps, but bank {min(banks)} on line {first[1]} has {len(first[0])}; a voice's banks share one length")
            return
        if not banks:
            return
        length = lengths.pop()
        b.banks = set(banks)
        rest = [(False, 0, 100)] * length
        params = PatternParams(self, b.seq)
        if drum:
            row = DRUM_ROWS.index(v.row) + 1 if v.row in DRUM_ROWS else 1
            for bank in "ABCD":
                letter = bank.lower()
                for r in range(1, 9):
                    cells = grid_cells(banks[bank][0]) if r == row and bank in banks else [0, 0, 0, 0]
                    for c, value in enumerate(cells, 1):
                        params[f"{letter}{r}{c}"] = float(value)
            params[f"len{row}"] = float(length)
            params["pattern"] = 0.0
            return
        for bank in "ABCD":
            pre = BANK_PREFIX[bank]
            steps = banks[bank][0] if bank in banks else rest
            params[f"{pre}length"] = float(length)
            for n, (on, pitch, p) in enumerate(steps, 1):
                params[f"{pre}g{n}"] = 1.0 if on else 0.0
                params[f"{pre}p{n}"] = float(pitch)
                params[f"{pre}r{n}"] = float(p)
                params[f"{pre}v{n}"] = 100.0
                params[f"{pre}k{n}"] = 1.0
        params["bank"] = 0.0

    def mirror_gate(self, b):
        """kabl's seq reads gate_len and gate_mode per bank, but `gate`, `set gate` and the
        composites' own values write bank A's: copy them to B, C and D."""
        m = self.patch.modules[b.seq]
        if m["kind"] != "seq":
            return
        for name in ("gate_len", "gate_mode"):
            value = m["params"].get(name, self.kinds["seq"]["params"][name][2])
            for bank in "BCD":
                m["params"][BANK_PREFIX[bank] + name] = value

    def per_bank_gate(self, b, ref):
        """Why moving `ref` at runtime would desync the banks, or None: kabl reads gate length
        and mode per bank, a control moves bank A's only, and this voice also plays B or C."""
        kind, rid, name = kabl.ref_id(ref)
        played = sorted(b.banks & {"B", "C"})
        if kind == "Param" and rid == b.seq and name in ("gate_len", "gate_mode") and played:
            return (f"moves bank A's gate only, and this voice also plays bank {' and '.join(played)}; "
                    "set the gate with 'gate' or 'set gate' instead")
        return None

    def snapshots(self, v, b, y):
        if not v.snapshots:
            return
        if b.composite is None:
            for _, _, line in v.snapshots:
                self.err(line, "snapshot", "a snapshot belongs to a composite voice, not a raw one")
            return
        c = self.patch.composites[b.composite]
        if len(v.snapshots) > MAX_SNAPSHOTS:
            self.err(v.snapshots[MAX_SNAPSHOTS][2], "snapshot", f"a composite holds at most {MAX_SNAPSHOTS} snapshots")
            return
        for name, pairs, line in v.snapshots:
            if name in b.snapshots or not 1 <= len(name) <= 40:
                self.err(line, "snapshot", f"snapshot name '{name}' is repeated or not 1-40 characters")
                continue
            values = {}
            for key, text in pairs:
                if key not in b.controls:
                    self.err(line, key, f"'{v.composite}' has no control '{key}'; it has {', '.join(b.controls)}")
                    continue
                xid, e = b.controls[key]
                why = self.per_bank_gate(b, e["target"])
                if why:
                    self.err(line, key, f"a snapshot of '{key}' {why}")
                    continue
                if str(xid) in values:
                    self.err(line, key, "control named twice in one snapshot")
                    continue
                try:
                    values[str(xid)] = self.control_writes(e, text)[0][1]
                except units.UnitError as err:
                    self.err(line, key, str(err))
            sid = c["next_interface"]
            c["next_interface"] = sid + 1
            c.setdefault("snapshots", []).append({"id": sid, "name": name, "values": dict(sorted(values.items(), key=lambda kv: int(kv[0]))), "morph_beats": 0.0, "clock": 1})
            b.snapshots[name] = (sid, line, pairs)


class MetaError(Exception):
    """score.meta.json is not what composer.cuescore writes."""


def load_meta(meta_text):
    """Parse score.meta.json and check the fields the compiler reads."""
    try:
        meta = json.loads(meta_text)
    except json.JSONDecodeError as e:
        raise MetaError(f"not JSON: {e}") from None
    if not isinstance(meta, dict):
        raise MetaError("not a JSON object")
    regen = "regenerate it with 'python -m composer.cuescore meta'"
    for key in ("roster", "cues"):
        if not isinstance(meta.get(key), list):
            raise MetaError(f"missing or malformed field '{key}'; {regen}")
    if not all(isinstance(v, str) for v in meta["roster"]):
        raise MetaError("field 'roster' must list voice names")
    for cue in meta["cues"]:
        if not (isinstance(cue, dict) and isinstance(cue.get("index"), int) and isinstance(cue.get("name"), str)
                and isinstance(cue.get("voices"), list)):
            raise MetaError("field 'cues' must list objects with index, name and voices")
    first = meta.get("first_cue")
    if type(first) is not int or first not in [cue["index"] for cue in meta["cues"]]:
        raise MetaError(f"missing or malformed field 'first_cue' (the index of the cue launched at bar 0); {regen}")
    lanes = meta.get("automation", [])
    if not isinstance(lanes, list) or not all(
            isinstance(e, dict) and e.get("voice") in meta["roster"] and e.get("lane") in LANES
            and type(e.get("line")) is int and type(e.get("rest")) in (int, float) and 0 <= e["rest"] <= 1
            for e in lanes) or len({(e["voice"], e["lane"]) for e in lanes}) != len(lanes):
        raise MetaError(f"field 'automation' must list distinct roster voice lanes (voice, lane fade or tone, rest 0-1, line); {regen}")
    return meta


def compile_source(text, meta_text, kabl_dir, kabl_commit, diags):
    """Compile DSL `text` against a cue score's score.meta.json text.
    Appends every problem to `diags`, sorted by line; returns the outputs only when there are none:
    (patch, stems {voice: patch}, binding, patch_meta). Raises MetaError for a malformed meta."""
    pinned, kinds = kabl.load_modules()
    bpm = None
    src = parse(text, diags)
    meta = load_meta(meta_text)
    track_line = src.track[1] if src.track else 1
    if src.track is None:
        diags.append(Diag(1, "track", "the patch names its track with 'track <name>'"))
    if kabl_commit != pinned:
        diags.append(Diag(track_line, "kabl", f"kabl checkout is {kabl_commit}; the module table is pinned to {pinned}"))
    if src.tempo is None:
        diags.append(Diag(track_line, "tempo", "the patch sets 'tempo <bpm>'"))
    else:
        text_bpm, line = src.tempo
        try:
            bpm = units.to_raw(text_bpm, "bpm", *kinds["clock"]["params"]["bpm"][:2])
            if "tempo_bpm" not in meta:
                diags.append(Diag(line, "tempo", "score.meta.json has no tempo_bpm; regenerate it with 'python -m composer.cuescore meta'"))
            elif bpm != float(meta["tempo_bpm"]):
                diags.append(Diag(line, "tempo", f"{text_bpm} does not match the cue score's tempo {meta['tempo_bpm']:g}"))
        except units.UnitError as e:
            diags.append(Diag(line, "tempo", str(e)))
            bpm = None
    if not 1 <= len(src.voices) <= 8:
        diags.append(Diag(track_line, "voice", f"{len(src.voices)} voices; a patch has 1 to 8"))

    motif = None
    for name, (tokens, line) in src.motifs.items():
        try:
            motif = (name, parse_steps(tokens, drum=False))
        except StepError as e:
            diags.append(Diag(line, "motif", str(e)))

    c = Compiler(kabl_dir, kinds, diags)
    p = c.patch
    clock = p.add("clock", 24, 10, {"bpm": bpm if src.tempo and bpm else 120.0})
    divs = {}

    def clock_out(v):
        if v.rate is None:
            return {"Module": {"id": clock, "port": "gate"}}
        text, line = v.rate
        if text not in RATES:
            diags.append(Diag(line, "rate", f"'{text}' is not a rate; expected one of {', '.join(RATES)}"))
            return {"Module": {"id": clock, "port": "gate"}}
        div = RATES[text]
        if div == 1:
            return {"Module": {"id": clock, "port": "gate"}}
        if div not in divs:
            divs[div] = p.add("clock.div", 24 + X_STEP * (1 + len(divs)), 10, {"div": float(div)})
            p.connect({"Module": {"id": clock, "port": "gate"}}, {"Module": {"id": divs[div], "port": "clock"}})
        return {"Module": {"id": divs[div], "port": "gate"}}

    built = []
    for i, v in enumerate(src.voices):
        if v.composite == "analog-voice":
            v = osc2_follows(v)
        b = c.voice(v,10 + kabl.ROW_HEIGHT * (i + 1), motif, clock_out)
        if b is not None:
            built.append((v, b))

    # ---- mix: voices -> mixer(s) -> glue-bus -> space -> stereo-sum -> out ----------------
    bus_y = 10 + kabl.ROW_HEIGHT * (len(src.voices) + 1)
    mixers = [p.add("mixer", 24 + X_STEP * k, bus_y) for k in range((len(built) + 3) // 4)]
    if len(mixers) > 1:
        top = p.add("mixer", 24 + X_STEP * len(mixers), bus_y)
        for k, m in enumerate(mixers, 1):
            p.connect({"Module": {"id": m, "port": "out"}}, {"Module": {"id": top, "port": f"in{k}"}})
        mixers_out = top
    else:
        mixers_out = mixers[0] if mixers else None
    for k, (v, b) in enumerate(built):
        m, slot = mixers[k // 4], k % 4 + 1
        b.mixer = (m, f"level{slot}")
        if b.out:
            p.connect(b.out, {"Module": {"id": m, "port": f"in{slot}"}})
        try:
            db = units.to_raw(v.level, "dB", -60.0, 0.0)
            c.write({"Param": {"id": m, "param": f"level{slot}"}}, f32(units.db_to_level(db)), v.level_line, "level")
        except units.UnitError as e:
            diags.append(Diag(v.level_line, "level", str(e)))
    bus = {}
    for k, (key, name) in enumerate(BUSES.items()):
        try:
            pkg = kabl.load_package(kabl_dir, name, kinds)
        except kabl.PackageError as e:
            diags.append(Diag(track_line, "composite", str(e)))
            continue
        gid, _, _ = p.insert(pkg, bus_y + kabl.ROW_HEIGHT * (k + 1))
        comp = p.composites[gid]
        bus[key] = (gid, {kabl.slug(e["label"]): e for e in comp["ports"].values()},
                    {kabl.slug(e["label"]): (int(x), e) for x, e in comp["controls"].items()})
    out = p.add("out", 24 + X_STEP * 4, bus_y)
    if len(bus) == 3 and mixers_out:
        chain = [{"Module": {"id": mixers_out, "port": "out"}}]
        for key in ("glue", "space", "sum"):
            ports = bus[key][1]
            p.connect(chain[-1], ports["in"]["target"])
            chain.append(ports["out"]["target"])
        p.connect(chain[-1], {"Module": {"id": out, "port": "in"}})
        p.connect({"Module": {"id": clock, "port": "gate"}}, bus["space"][1]["clock"]["target"])
    for key, ctl, text, line in src.buses:
        if key not in BUSES:
            diags.append(Diag(line, "bus", f"'{key}' is not a bus; expected {', '.join(BUSES)}"))
        elif key in bus:
            controls = bus[key][2]
            if ctl not in controls:
                diags.append(Diag(line, ctl, f"'{BUSES[key]}' has no control '{ctl}'; it has {', '.join(controls)}"))
                continue
            try:
                for t, raw in c.control_writes(controls[ctl][1], text):
                    c.write(t, raw, line, ctl)
            except units.UnitError as e:
                diags.append(Diag(line, ctl, str(e)))

    # ---- macros ------------------------------------------------------------------------
    voices = {v.name: b for v, b in built}
    failed = {v.name for v in src.voices} - set(voices)  # already reported; skip follow-on errors
    macro_meta = {}
    macro = p.add("macro", 24 + X_STEP * 5, bus_y) if src.macros else None
    snap_targets = {}
    for v, b in built:
        for name, (sid, line, pairs) in b.snapshots.items():
            for key, _ in pairs:
                if key in b.controls:
                    snap_targets.setdefault(kabl.ref_id(b.controls[key][1]["target"]), line)
    for mk, targets, line in sorted(src.macros):
        entries = []
        for target, lo_t, hi_t in targets:
            if target.partition(".")[0] in failed:
                continue
            ref = macro_target(c, voices, bus, target, line)
            if ref is None:
                continue
            key = kabl.ref_id(ref)
            owner = voices.get(target.partition(".")[0])
            why = owner and c.per_bank_gate(owner, ref)
            if why:
                diags.append(Diag(line, target, f"a macro on '{target}' {why}"))
                continue
            if key in snap_targets:
                diags.append(Diag(line, target, f"a snapshot on line {snap_targets[key]} also sets this control; a macro owns its param"))
                continue
            (lo, hi, _, unit, taper), _ = c.info(ref)
            try:
                a, z = c.convert(ref, lo_t), c.convert(ref, hi_t)
            except units.UnitError as e:
                diags.append(Diag(line, target, str(e)))
                continue
            amount = f32(units.to_norm(z, lo, hi, taper) - units.to_norm(a, lo, hi, taper))
            c.write(ref, a, line, target)
            cable = p.connect({"Module": {"id": macro, "port": mk}}, ref, {"amount": amount})
            entries.append({"target": target, "module": key[1], "param": key[2], "lo": a, "hi": z, "amount": amount, "cable": cable})
        macro_meta[mk] = entries
    for v, b in built:
        c.mirror_gate(b)
    if "glue" in bus:
        ref = bus["glue"][2]["tone"][1]["target"]
        if kabl.ref_id(ref) not in c.owner:
            _, mid, param = kabl.ref_id(ref)
            p.modules[mid]["params"][param] = GLUE_TONE_HZ
    if "space" in bus:
        controls = bus["space"][2]
        owned = {ctl for ctl, (_, e) in controls.items() if kabl.ref_id(e["target"]) in c.owner}
        for ctl, value in SPACE_DEFAULTS.items():
            if ctl not in owned and not (ctl == "sync" and "time" in owned):
                _, mid, param = kabl.ref_id(controls[ctl][1]["target"])
                p.modules[mid]["params"][param] = value

    # ---- roster and cues ---------------------------------------------------------------
    roster_line, roster = meta_lines(meta_text, "roster")
    cue_names = cue_lines(meta_text)
    names = {v.name: v.line for v in src.voices}
    for name in meta["roster"]:
        if name not in names:
            diags.append(Diag(track_line, "voice", f"score.meta.json line {roster.get(name, roster_line)} has voice '{name}', which this patch does not define"))
    for v in src.voices:
        if v.name not in meta["roster"]:
            diags.append(Diag(v.line, "voice", f"voice '{v.name}' is not in the roster on score.meta.json line {roster_line}"))
    if len(meta["cues"]) > MAX_CUES:
        diags.append(Diag(track_line, "cue", f"the score has {len(meta['cues'])} cues; kabl holds {MAX_CUES}"))
    picked = {}
    by_name = {cue["name"]: cue for cue in meta["cues"]}
    by_index = {str(cue["index"]): cue for cue in meta["cues"]}
    for cue_t, voice, bank, line in src.banks:
        cue = by_name.get(cue_t) or by_index.get(cue_t)
        if voice in failed:
            continue
        if cue is None:
            diags.append(Diag(line, "cue", f"the score has no cue '{cue_t}'; it has {', '.join(by_name)}"))
        elif voice not in voices:
            diags.append(Diag(line, "voice", f"no voice '{voice}'"))
        elif voice not in cue["voices"]:
            diags.append(Diag(line, "voice", f"voice '{voice}' is silent in cue '{cue['name']}' (score.meta.json line {cue_names.get(cue['name'], 0)}); a silent voice plays the rest bank"))
        elif bank not in ("A", "B", "C"):
            diags.append(Diag(line, "bank", f"'{bank}' is not a bank; expected A, B or C (D is the rest bank)"))
        elif bank not in voices[voice].banks:
            diags.append(Diag(line, "bank", f"voice '{voice}' has no bank {bank} pattern"))
        elif (cue["index"], voice) in picked:
            diags.append(Diag(line, "bank", f"cue '{cue['name']}' voice '{voice}' already set on line {picked[(cue['index'], voice)][1]}"))
        else:
            picked[(cue["index"], voice)] = (bank, line)
    cues = p.add("cues", 24 + X_STEP * 6, bus_y)
    for cue in meta["cues"][:MAX_CUES]:
        n = cue["index"]
        params = p.modules[cues]["params"]
        params[f"cue{n}.on"] = 1.0
        params[f"cue{n}.clock"] = float(clock)
        for v, b in built:
            bank = picked.get((n, v.name), ("A",))[0] if v.name in cue["voices"] else "D"
            params[f"cue{n}.seq.{b.seq}"] = float(BANK_INDEX[bank])
        p.label(cues, f"cue{n}", cue["name"])
    first = next(cue for cue in meta["cues"] if cue["index"] == meta["first_cue"])
    for v, b in built:
        bank = picked.get((first["index"], v.name), ("A",))[0] if v.name in first["voices"] else "D"
        p.modules[b.seq]["params"]["pattern" if p.modules[b.seq]["kind"] == "drum.grid" else "bank"] = float(BANK_INDEX[bank])
    for v, b in built:
        for snap in p.composites.get(b.composite, {}).get("snapshots", []):
            snap["clock"] = clock
    lanes = automate(c, voices, meta, snap_targets, bus_y)

    if diags:
        diags.sort()
        return None
    name = src.track[0]
    binding = {"morph": {v.name: {"composite": str(b.composite), "snapshots": {s: str(sid) for s, (sid, _, _) in b.snapshots.items()}}
                         for v, b in built if b.composite is not None}}
    if lanes:
        binding["automation"] = {voice: {"module": str(e["module"]), **{k: LANES.index(k) + 1 for k in LANES if k in e}}
                                 for voice, e in lanes.items()}
        binding["macro"] = str(macro) if macro else None
    stems = {}
    for v, b in built:
        stem = copy.deepcopy(p)
        for w, other in built:
            if w is not v:
                m, param = other.mixer
                stem.modules[m]["params"][param] = 0.0
                if "fade" in lanes.get(w.name, {}):  # the fade's route carries the level
                    stem.cables[lanes[w.name]["fade"]]["params"]["amount"] = 0.0
        stems[v.name] = stem
    patch_meta = {
        "schema": "kabl-patch-meta/1",
        "track": name,
        "tempo_bpm": bpm,
        "kabl_commit": kabl_commit,
        "clock": clock,
        "cues": cues,
        "macro": macro,
        "macros": macro_meta,
        "voices": {v.name: {"package": b.package, "composite": b.composite, "modules": b.modules, "seq": b.seq,
                            "mixer": {"module": b.mixer[0], "param": b.mixer[1]}, "line": v.line} for v, b in built},
    }
    if lanes:
        patch_meta["automation"] = lanes
    return p, stems, binding, patch_meta


def automate(c, voices, meta, snap_targets, y):
    """Give every voice the cue score ramps a lane macro: output m1 routed to its mixer level
    (fade), m2 to its tone control (tone). A fade scales the voice's level, 0 silent to 1 its
    `level`; a tone ramp sweeps the control's knob travel from its TONE_FLOOR (else the
    bottom) at 0 to the top at 1. Each knob rests at the
    score's first `from` for its lane. Returns {voice: {"module": id, lane: route cable id}}."""
    p = c.patch
    lanes = {}
    for entry in meta.get("automation", []):
        name, lane, line = entry["voice"], entry["lane"], entry["line"]
        b = voices.get(name)
        if b is None:  # not built or not in this patch: reported already
            continue
        what = f"the cue score's {lane} ramp (score line {line})"
        if lane == "fade":
            m, param = b.mixer
            ref = {"Param": {"id": m, "param": param}}
            amount = p.modules[m]["params"].get(param, 0.0)
            p.modules[m]["params"][param] = 0.0
        else:
            ctl = TONE.get(b.package)
            if ctl is None:
                c.err(b.line, "voice", f"{what} needs a tone control, which a {b.package} voice has not; use a macro")
                continue
            ref = b.controls[ctl][1]["target"]
            key = kabl.ref_id(ref)
            first = c.owner.get(key) or snap_targets.get(key)
            if first is not None:
                c.err(first, ctl, f"{what} also drives '{name}.{ctl}'; a param is set in one place only")
                continue
            lo, hi, _, _, taper = c.info(ref)[0]
            floor = TONE_FLOOR.get(b.package, lo)
            c.write(ref, floor, b.line, ctl)
            # Modulation adds in knob travel: this amount takes the lane's 1 to the top.
            amount = 1.0 - units.to_norm(floor, lo, hi, taper)
        e = lanes.get(name)
        if e is None:
            e = lanes[name] = {"module": p.add("macro", 24 + X_STEP * (7 + len(lanes)), y)}
        knob = f"m{LANES.index(lane) + 1}"
        p.modules[e["module"]]["params"][knob] = f32(entry["rest"])
        e[lane] = p.connect({"Module": {"id": e["module"], "port": knob}}, ref, {"amount": f32(amount)})
    return lanes


def macro_target(c, voices, bus, target, line):
    """A macro target string to a Param PortRef: <voice>.<control>, <voice>.<n>.<param> (raw),
    or <glue|space|sum>.<control>."""
    head, _, rest = target.partition(".")
    if head in bus:
        controls = bus[head][2]
    elif head in voices and voices[head].composite is None:
        ref = c.raw_ref(voices[head], rest, line, "Param")
        if ref and kabl.ref_id(ref) == voices[head].held:
            c.err(line, target, HELD_GAIN)
            return None
        return ref
    elif head in voices:
        controls = voices[head].controls
    else:
        c.err(line, target, f"'{head}' is not a voice or bus")
        return None
    if rest not in controls:
        c.err(line, target, f"'{head}' has no control '{rest}'; it has {', '.join(controls)}")
        return None
    e = controls[rest][1]
    if "Param" not in e["target"] or e.get("also") or e.get("mapping"):
        c.err(line, target, "a macro drives one module param; this control drives a cable or several targets")
        return None
    return e["target"]


def write_outputs(out, name, patch, stems, binding, patch_meta):
    out = Path(out)
    fields = {"name": name, "category": "Piece", "tags": ["composer"], "description": f"Compiled by composer.patch from {name}.patch.", "keys": False, "sequence": True}
    patch.write(out / "patch", fields)
    for voice, stem in stems.items():
        stem.write(out / "stems" / voice, dict(fields, name=f"{name} ({voice} stem)"))
    for fname, data in (("binding.json", binding), ("patch.meta.json", patch_meta)):
        (out / fname).write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")

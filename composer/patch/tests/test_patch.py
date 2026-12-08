"""Patch DSL compiler tests. Run: python3 -m unittest discover -s composer/patch/tests -t .

The composite packages under data/kabl are copies of kabl's factory composites at the pinned
commit, so these tests need no kabl checkout.
"""
import contextlib
import io
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from composer.cuescore.compile import compile_score, dumps, meta_only
from composer.patch import __main__ as cli, kabl, units
from composer.patch.catalogue import catalogue
from composer.patch.compile import (VOICE_COMPOSITES, MetaError, StepError, compile_source, f32, grid_cells, parse_steps,
                                    transpose, write_outputs)
from composer.patch.parse import parse

DATA = Path(__file__).resolve().parent / "data"
KABL = DATA / "kabl"
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"
PIN, KINDS = kabl.load_modules()


def score_meta(name):
    return (DATA / "score" / f"{name}.score.meta.json").read_text(encoding="utf-8")


def build(text, name="mini_120", kabl_dir=KABL):
    diags = []
    return compile_source(text, score_meta(name), kabl_dir, PIN, diags), diags


def mini():
    return (DATA / "valid" / "mini_120.patch").read_text(encoding="utf-8")


class Units(unittest.TestCase):
    def test_musical_units_convert_to_kabl_units(self):
        self.assertAlmostEqual(units.note_hz("A4"), 440.0)
        self.assertAlmostEqual(units.note_hz("A1"), 55.0)
        self.assertAlmostEqual(units.note_hz("C#4"), 277.1826, places=3)
        self.assertEqual(units.to_raw("2kHz", "Hz", 20, 20000), 2000.0)
        self.assertAlmostEqual(units.to_raw("A2", "Hz", 20, 20000), 110.0)
        self.assertEqual(units.to_raw("1.5s", "ms", 0.1, 10000), 1500.0)
        self.assertEqual(units.to_raw("-6dB", "dB", -60, 24), -6.0)
        self.assertEqual(units.to_raw("35%", "", 0, 1), 0.35)
        self.assertEqual(units.to_raw("saw", "", 0, 3, True, ["sine", "triangle", "saw", "square"]), 2.0)
        self.assertAlmostEqual(units.db_to_level(-6.0), 0.501187, places=5)
        self.assertEqual(units.db_to_level(None), 0.0)

    def test_out_of_range_is_an_error_not_a_clamp(self):
        with self.assertRaisesRegex(units.UnitError, "out of range 20Hz..20kHz"):
            units.to_raw("30kHz", "Hz", 20, 20000)
        with self.assertRaisesRegex(units.UnitError, "out of range"):
            units.to_raw("120%", "", 0, 1)

    def test_wrong_or_missing_unit_is_an_error(self):
        with self.assertRaisesRegex(units.UnitError, "needs a unit"):
            units.to_raw("400ms", "Hz", 20, 20000)
        with self.assertRaisesRegex(units.UnitError, "whole number"):
            units.to_raw("2.5", "", 1, 16, stepped=True)

    def test_macro_depth_follows_the_param_taper(self):
        # Exponential: 200 Hz..2 kHz is one decade of the three from 20 Hz to 20 kHz.
        n = units.to_norm(2000, 20, 20000, "Exponential") - units.to_norm(200, 20, 20000, "Exponential")
        self.assertAlmostEqual(n, 1 / 3)
        self.assertAlmostEqual(units.to_norm(6, 0, 24, "Linear"), 0.25)


class Patterns(unittest.TestCase):
    def test_steps_rests_and_probability(self):
        steps = parse_steps("0 . 3?50 . -12 . 24?100 .".split(), drum=False)
        self.assertEqual(steps[0], (True, 0, 100))
        self.assertEqual(steps[1], (False, 0, 100))
        self.assertEqual(steps[2], (True, 3, 50))
        self.assertEqual(steps[4], (True, -12, 100))
        self.assertEqual(steps[6], (True, 24, 100))

    def test_drum_steps(self):
        steps = parse_steps("x . x?75 . x?25 . . .".split(), drum=True)
        self.assertEqual([s[0] for s in steps], [True, False, True, False, True, False, False, False])
        self.assertEqual(steps[2][2], 75)
        with self.assertRaisesRegex(StepError, "one of 100, 75, 50, 25"):
            parse_steps("x?60 . . . . . . .".split(), drum=True)
        with self.assertRaisesRegex(StepError, "not a pitch"):
            parse_steps("3 . . . . . . .".split(), drum=True)

    def test_step_count_error(self):
        with self.assertRaisesRegex(StepError, "7 steps; a pattern has 8 or 16 steps"):
            parse_steps("0 . 3 . 7 . 5".split(), drum=False)
        self.assertEqual(len(parse_steps(["."] * 16, drum=False)), 16)

    def test_bad_tokens(self):
        with self.assertRaisesRegex(StepError, "a rest has no probability"):
            parse_steps(". .?50 . . . . . .".split(), drum=False)
        with self.assertRaisesRegex(StepError, "out of range -24..24"):
            parse_steps("25 . . . . . . .".split(), drum=False)
        with self.assertRaisesRegex(StepError, "out of range -24..24"):
            transpose(parse_steps("20 . . . . . . .".split(), drum=False), 5)

    def test_drum_grid_packing(self):
        # drum.grid packs four 5-bit codes per chunk; a full-velocity certain hit is code 4,
        # a 75 % one is 8.
        steps = parse_steps("x . . x?75 . x . . . . . . . . . x?25".split(), drum=True)
        self.assertEqual(grid_cells(steps), [4 | 8 << 15, 4 << 5, 0, 16 << 15])


class Composites(unittest.TestCase):
    def test_insert_matches_the_package(self):
        pkg = kabl.load_package(KABL, "analog-voice", KINDS)
        src = pkg.patch
        p = kabl.Patch()
        p.add("clock", 0, 0)
        gid, mmap, cmap = p.insert(pkg, 400)
        self.assertEqual(len(p.modules), 1 + len(src["modules"]))
        self.assertEqual(sorted(mmap), sorted(int(k) for k in src["modules"]))
        self.assertEqual(sorted(mmap.values()), list(range(2, 2 + len(src["modules"]))))
        for old, new in mmap.items():
            self.assertEqual(p.modules[new]["kind"], src["modules"][str(old)]["kind"])
        self.assertEqual(len(p.cables), len(src["cables"]))
        for old, new in cmap.items():
            a, z = src["cables"][str(old)], p.cables[new]
            self.assertEqual(kabl.ref_id(z["from"])[1], mmap[kabl.ref_id(a["from"])[1]])
        c = p.composites[gid]
        self.assertEqual(c["members"], [mmap[m] for m in pkg.composite["members"]])
        out = c["ports"]["3"]["target"] if "3" in c["ports"] else None
        for k, e in c["controls"].items():
            old = pkg.composite["controls"][k]["target"]
            kind, rid, name = kabl.ref_id(old)
            new = mmap[rid] if kind != "CableParam" else cmap[rid]
            self.assertEqual(kabl.ref_id(e["target"]), (kind, new, name))
        self.assertIsNotNone(out)

    def test_compiled_voice_holds_the_package_modules(self):
        (p, _, _, meta), diags = build(mini())
        self.assertEqual(diags, [])
        for voice, package in (("kick", "drum-kit"), ("bass", "analog-voice")):
            pkg = json.loads((KABL / "composites" / package / "v1.json").read_text())
            mods = meta["voices"][voice]["modules"]
            added = 1 if package == "analog-voice" else 0  # the compiler's own seq
            self.assertEqual(len(mods), len(pkg["patch"]["modules"]) + added)
            kinds = sorted(p.modules[m]["kind"] for m in mods)
            want = sorted([m["kind"] for m in pkg["patch"]["modules"].values()] + ["seq"] * added)
            self.assertEqual(kinds, want)

    def test_unknown_member_kind_names_the_composite(self):
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copytree(KABL, tmp, dirs_exist_ok=True)
            f = Path(tmp) / "composites" / "analog-voice" / "v1.json"
            data = json.loads(f.read_text())
            data["patch"]["modules"]["4"]["kind"] = "osc.nope"
            f.write_text(json.dumps(data))
            out, diags = build(mini(), kabl_dir=tmp)
        self.assertIsNone(out)
        self.assertEqual([(d.line, d.field) for d in diags], [(10, "composite")])
        self.assertIn("composite 'analog-voice' has member module 4 of unknown kind 'osc.nope'", diags[0].reason)


class Cues(unittest.TestCase):
    def test_cue_banks_follow_the_score(self):
        (p, stems, binding, meta), diags = build(mini())
        self.assertEqual(diags, [])
        cues = p.modules[meta["cues"]]["params"]
        kick, bass = meta["voices"]["kick"]["seq"], meta["voices"]["bass"]["seq"]
        # cue one: kick plays A, bass is silent (D); cue two: kick A, bass B as the DSL says.
        self.assertEqual(cues[f"cue1.seq.{kick}"], 0.0)
        self.assertEqual(cues[f"cue1.seq.{bass}"], 3.0)
        self.assertEqual(cues[f"cue2.seq.{kick}"], 0.0)
        self.assertEqual(cues[f"cue2.seq.{bass}"], 1.0)
        self.assertEqual(cues["cue1.clock"], float(meta["clock"]))
        self.assertEqual(p.labels[meta["cues"]], {"cue1": "one", "cue2": "two"})
        # Bank D is all rests; B is the motif an octave down.
        seq = p.modules[bass]["params"]
        self.assertEqual([seq[f"d.g{n}"] for n in range(1, 9)], [0.0] * 8)
        self.assertEqual(seq["b.p3"], -9.0)
        self.assertEqual(seq["r3"], 50.0)

    def test_binding_names_composite_and_snapshot(self):
        (p, _, binding, meta), _ = build(mini())
        bass = binding["morph"]["bass"]
        c = p.composites[int(bass["composite"])]
        self.assertEqual(c["name"], "Analog Voice")
        snap = next(s for s in c["snapshots"] if s["name"] == "dark")
        self.assertEqual(bass["snapshots"]["dark"], str(snap["id"]))
        self.assertEqual(list(snap["values"].values()), [300.0])

    def test_macro_routes_to_its_param(self):
        (p, _, _, meta), _ = build(mini())
        (m1,) = meta["macros"]["m1"]
        cable = p.cables[m1["cable"]]
        self.assertEqual(cable["from"], {"Module": {"id": meta["macro"], "port": "m1"}})
        self.assertEqual(cable["to"], {"Param": {"id": m1["module"], "param": "drive_db"}})
        self.assertEqual(p.modules[m1["module"]]["params"]["drive_db"], 0.0)
        lo, hi = KINDS["drive"]["params"]["drive_db"][:2]
        self.assertAlmostEqual(cable["params"]["amount"], 12 / (hi - lo), places=6)

    def test_stems_silence_every_other_voice(self):
        (p, stems, _, meta), _ = build(mini())
        for voice, stem in stems.items():
            for other, v in meta["voices"].items():
                level = stem.modules[v["mixer"]["module"]]["params"][v["mixer"]["param"]]
                self.assertEqual(level == 0.0, other != voice, (voice, other))

    def test_voice_mismatch_names_both_files_lines(self):
        text = mini().replace("voice kick", "voice snare")
        _, diags = build(text)
        meta = score_meta("mini_120")
        lines = meta.splitlines()
        roster_line = lines.index('  "roster": [') + 1
        self.assertEqual(lines[roster_line].strip().rstrip(","), '"kick"')
        got = {(d.line, d.field): d.reason for d in diags}
        self.assertEqual(sorted(got), [(2, "voice"), (7, "voice")])
        self.assertIn(f"score.meta.json line {roster_line + 1} has voice 'kick'", got[(2, "voice")])
        self.assertIn(f"score.meta.json line {roster_line}", got[(7, "voice")])
        self.assertIn("'snare' is not in the roster", got[(7, "voice")])

    def test_every_error_is_reported_in_line_order(self):
        text = mini().replace("tempo 120", "tempo 121").replace("rate 1/8", "rate 1/3").replace("-6dB", "+3dB")
        _, diags = build(text)
        self.assertEqual([(d.line, d.field) for d in diags], [(3, "tempo"), (10, "level"), (11, "rate")])
        self.assertEqual(str(diags[0]), "line 3, field 'tempo': 121 does not match the cue score's tempo 120")

    def test_meta_without_tempo_is_an_error(self):
        meta = json.loads(score_meta("mini_120"))
        del meta["tempo_bpm"]
        diags = []
        self.assertIsNone(compile_source(mini(), json.dumps(meta), KABL, PIN, diags))
        self.assertEqual([(d.line, d.field) for d in diags], [(3, "tempo")])
        self.assertIn("no tempo_bpm", diags[0].reason)


SEQ_PART = """track mini
tempo 120
voice kick drum-kit row kick
  A x . . . x . . .
voice bass sequenced-part
  A 0 . 3 . 7 . 5 .
  B 0 . . . 7 . . .
bank two bass B
"""


def seq_params(text, voice="bass", meta=None):
    diags = []
    out = compile_source(text, meta or score_meta("mini_120"), KABL, PIN, diags)
    assert diags == [], diags
    p, _, _, pm = out
    return p.modules[pm["voices"][voice]["seq"]]["params"]


class Banks(unittest.TestCase):
    def test_gate_line_reaches_every_bank(self):
        params = seq_params(mini().replace("gate 50%", "gate 45%"))
        for pre in ("", "b.", "c.", "d."):
            self.assertEqual((params[pre + "gate_len"], params[pre + "gate_mode"]), (45.0, 1.0), pre)

    def test_sequenced_part_keeps_length_mode_in_every_bank(self):
        params = seq_params(SEQ_PART)
        self.assertEqual(params["gate_mode"], 1.0)  # v1.json sets bank A's only
        for pre in ("b.", "c.", "d."):
            self.assertEqual((params[pre + "gate_len"], params[pre + "gate_mode"]), (params["gate_len"], 1.0), pre)

    def test_set_gate_reaches_every_bank(self):
        params = seq_params(SEQ_PART.replace("  A 0 .", "  set gate 30%\n  A 0 ."))
        for pre in ("", "b.", "c.", "d."):
            self.assertEqual(params[pre + "gate_len"], 30.0, pre)

    def test_voices_start_on_the_bar_0_cue_bank(self):
        text = mini()
        # Bar 0 launches cue 'one' (kick only): kick starts on A, bass on the rest bank D.
        self.assertEqual(seq_params(text, "kick")["pattern"], 0.0)
        self.assertEqual(seq_params(text, "bass")["bank"], 3.0)
        # A score opening on cue 'two' starts bass on the bank it names there, B.
        meta = json.loads(score_meta("mini_120"))
        meta["first_cue"] = 2
        self.assertEqual(seq_params(text, "bass", json.dumps(meta))["bank"], 1.0)
        # A drum voice's startup pattern follows its named bank too.
        kick_b = text.replace("row kick\n", "row kick\n  B x . x . x . x . x . x . x . x .\n") + "bank one kick B\n"
        self.assertEqual(seq_params(kick_b, "kick")["pattern"], 1.0)

    def test_runtime_gate_on_a_multi_bank_voice_is_an_error(self):
        # A control moves bank A's gate only; on a voice that also plays B it would desync.
        text = SEQ_PART.replace("bank two", "  snapshot short gate 20%\nbank two") + "macro m1 bass.gate 10%..90%\n"
        diags = []
        self.assertIsNone(compile_source(text, score_meta("mini_120"), KABL, PIN, diags))
        self.assertEqual([(d.line, d.field) for d in diags], [(8, "gate"), (10, "bass.gate")])
        self.assertIn("also plays bank B", diags[0].reason)
        self.assertIn("also plays bank B", diags[1].reason)
        # A bank-A-only voice may still move its gate at runtime.
        one_bank = SEQ_PART.replace("  B 0 . . . 7 . . .\n", "").replace("bank two bass B\n", "")
        seq_params(one_bank + "macro m1 bass.gate 10%..90%\n")


RAW = """track mini
tempo 120
voice kick drum-kit row kick
  A x . . . x . . .
voice bass raw
  module 1 osc.va
  module 2 env.adsr
  module 3 vca
  cable 1.out 3.in
  cable 2.out 3.cv
  in pitch 1.pitch
  in gate 2.gate
  out 3.out
  A 0 . 3 . 7 . 5 .
"""


class RawSilence(unittest.TestCase):
    """A raw voice must be silent on the rest bank D: its out is a vca the compiler holds at
    gain 0, opened only by env.* outputs gated from the voice's `in gate`."""

    def errors(self, text):
        out, diags = build(text)
        self.assertIsNone(out)
        return [(d.line, d.field, d.reason) for d in diags]

    def test_compiler_holds_the_output_vca_at_gain_0(self):
        p, _, _, pm = build(RAW)[0]
        vca = pm["voices"]["bass"]["modules"][2]
        self.assertEqual((p.modules[vca]["kind"], p.modules[vca]["params"]["gain"]), ("vca", 0.0))

    def test_out_must_be_a_vca(self):
        [(line, fld, why)] = self.errors(RAW.replace("cable 1.out 3.in\n  cable 2.out 3.cv\n", "").replace("out 3.out", "out 1.out"))
        self.assertEqual((line, fld), (11, "out"))
        self.assertIn("is a vca's out", why)

    def test_set_or_macro_on_the_held_gain_is_an_error(self):
        errs = self.errors(RAW.replace("  out 3.out", "  set 3.gain 1\n  out 3.out") + "macro m1 bass.3.gain 0..1\n")
        self.assertEqual([e[:2] for e in errs], [(13, "3.gain"), (16, "bass.3.gain")])
        self.assertTrue(all("the compiler sets it" in e[2] for e in errs), errs)

    def test_vca_cv_takes_only_envs_gated_by_the_voice(self):
        cases = (
            (RAW.replace("cable 2.out 3.cv", "cable 1.out 3.cv"), (10, "cable"), "only env.* outputs"),
            (RAW.replace("cable 2.out 3.cv\n", ""), (12, "out"), "nothing opens the output vca"),
            (RAW.replace("in gate 2.gate", "in gate 1.sync"), (10, "cable"), "'in gate' only"),
            (RAW.replace("in gate 2.gate", "in gate 3.cv"), (12, "in"), "takes only env.* outputs"),
            (RAW.replace("  in pitch", "  cable 1.out 2.gate\n  in pitch"), (10, "cable"), "'in gate' only"),
        )
        for text, at, why in cases:
            errs = self.errors(text)
            self.assertIn(at, [e[:2] for e in errs], (text, errs))
            self.assertTrue(any(why in e[2] for e in errs), (errs, why))


def silent_on_rest(pkg):
    """Problems that would let a composite voice sound while its sequencer rests: walk upstream
    from its Out port through module inputs; every path must end at an env-gated vca held at
    gain 0, a drum voice fed only by drum.grid, or a processor between them."""
    patch = pkg["patch"]
    comp = next(iter(patch["composites"].values()))
    mods = {int(k): m for k, m in patch["modules"].items()}
    into = {}
    for cable in patch["cables"].values():
        if "Module" in cable["to"]:
            into.setdefault(cable["to"]["Module"]["id"], []).append(cable)
    ports = {e["label"]: e for e in comp["ports"].values()}
    outside = [t for e in ports.values() for t in [e["target"]] + e.get("also", [])  # module inputs only
               if "Module" in t and KINDS[mods[t["Module"]["id"]]["kind"]]["ports"][t["Module"]["port"]][1] == "Input"]
    gate_in = [ports["Gate"]["target"]] + ports["Gate"].get("also", []) if "Gate" in ports else []
    held = {(t["Param"]["id"], t["Param"]["param"]) for e in comp["controls"].values()
            for t in [e["target"]] + e.get("also", []) if "Param" in t}
    problems, seen = [], set()
    todo = [ports["Out"]["target"]["Module"]["id"]]
    while todo:
        mid = todo.pop()
        if mid in seen:
            continue
        seen.add(mid)
        kind, feeds = mods[mid]["kind"], into.get(mid, [])
        if any(t.get("Module", {}).get("id") == mid and kind != "vca" for t in outside):
            problems.append(f"{kind} {mid} takes an outside input that bypasses the gates")
        if kind == "vca":
            if mods[mid]["params"].get("gain", 1.0) != 0.0 or (mid, "gain") in held:
                problems.append(f"vca {mid} gain is not held at 0")
            if any(t.get("Module") == {"id": mid, "port": "cv"} for t in outside):
                problems.append(f"vca {mid} cv takes an outside input")
            cv = [c["from"]["Module"]["id"] for c in feeds if c["to"]["Module"]["port"] == "cv"]
            if not cv:
                problems.append(f"vca {mid} has nothing on its cv")
            for env in cv:
                gates = [c["from"]["Module"] for c in into.get(env, []) if c["to"]["Module"]["port"] == "gate"]
                from_port = {"Module": {"id": env, "port": "gate"}} in gate_in
                from_seq = gates and all(mods[g["id"]]["kind"] == "seq" and g["port"] == "gate" for g in gates)
                if not mods[env]["kind"].startswith("env.") or from_port == bool(gates) or (gates and not from_seq):
                    problems.append(f"vca {mid} cv module {env} is not an env gated by the voice")
        elif kind.startswith("drum.") and kind != "drum.grid":
            if not feeds or any(mods[c["from"]["Module"]["id"]]["kind"] != "drum.grid" for c in feeds):
                problems.append(f"{kind} {mid} is triggered by something other than drum.grid")
        elif kind in ("mixer", "gain", "drive") or kind.startswith("filter."):
            todo += [c["from"]["Module"]["id"] for c in feeds]
        else:
            problems.append(f"{kind} {mid} reaches the output ungated")
    return problems


class CompositeSilence(unittest.TestCase):
    """Each composite the DSL allows is silent while its sequencer rests (bank D), so a
    factory package that breaks this fails here rather than in a render."""

    def load(self, name):
        return json.loads((KABL / "composites" / name / "v1.json").read_text(encoding="utf-8"))

    def test_every_voice_composite_is_silent_on_the_rest_bank(self):
        for name in VOICE_COMPOSITES:
            self.assertEqual(silent_on_rest(self.load(name)), [], name)

    def test_the_check_catches_an_ungated_voice(self):
        pkg = self.load("analog-voice")
        for m in pkg["patch"]["modules"].values():
            if m["kind"] == "vca":
                m["params"]["gain"] = 1.0
        self.assertIn("gain is not held at 0", " ".join(silent_on_rest(pkg)))
        pkg = self.load("sequenced-part")
        osc = next(k for k, m in pkg["patch"]["modules"].items() if m["kind"].startswith("osc."))
        filt = next(k for k, m in pkg["patch"]["modules"].items() if m["kind"].startswith("filter."))
        pkg["patch"]["cables"]["999"] = ({"from": {"Module": {"id": int(osc), "port": "out"}},
                                       "to": {"Module": {"id": int(filt), "port": "in"}}})
        self.assertIn("reaches the output ungated", " ".join(silent_on_rest(pkg)))


class Meta(unittest.TestCase):
    def test_malformed_meta_is_a_meta_error(self):
        meta = json.loads(score_meta("mini_120"))
        for text, want in (("{not json", "not JSON"), ("[]", "not a JSON object"),
                           (json.dumps({k: v for k, v in meta.items() if k != "roster"}), "'roster'"),
                           (json.dumps({k: v for k, v in meta.items() if k != "cues"}), "'cues'"),
                           (json.dumps(dict(meta, cues=[{"name": "one"}])), "index, name and voices"),
                           (json.dumps({k: v for k, v in meta.items() if k != "first_cue"}), "'first_cue'"),
                           (json.dumps(dict(meta, first_cue=9)), "'first_cue'")):
            with self.assertRaises(MetaError, msg=want) as cm:
                compile_source(mini(), text, KABL, PIN, [])
            self.assertIn(want, str(cm.exception))

    def test_catalogue_in_docs_is_generated(self):
        doc = (Path(__file__).resolve().parents[3] / "docs" / "patch-dsl.md").read_text(encoding="utf-8")
        self.assertIn(catalogue(KABL), doc)
        self.assertIn("`return-level` 0..1 (scaled)", doc)
        self.assertNotIn("`glue` and `space`", doc)


class Invalid(unittest.TestCase):
    EXPECTED = {
        "step_count.patch": (9, "A", "7 steps"),
        "out_of_range.patch": (9, "cutoff", "out of range 20Hz..20kHz"),
        "tempo_mismatch.patch": (3, "tempo", "does not match"),
        "not_in_roster.patch": (11, "voice", "not in the roster"),
        "silent_bank.patch": (12, "voice", "silent in cue 'one'"),
    }

    def test_each_invalid_file_is_rejected_at_its_line_and_field(self):
        files = sorted(p.name for p in (DATA / "invalid").glob("*.patch"))
        self.assertEqual(files, sorted(self.EXPECTED))
        for name, (line, fld, reason) in self.EXPECTED.items():
            out, diags = build((DATA / "invalid" / name).read_text(encoding="utf-8"))
            self.assertIsNone(out, name)
            self.assertEqual([(d.line, d.field) for d in diags], [(line, fld)], name)
            self.assertIn(reason, diags[0].reason, name)


class Cli(unittest.TestCase):
    def run_cli(self, out, *extra, meta=DATA / "score" / "mini_120.score.meta.json"):
        """main() against the vendored packages, with git reporting the pinned kabl commit."""
        pinned = subprocess.CompletedProcess([], 0, stdout=PIN + "\n", stderr="")
        err = io.StringIO()
        with mock.patch.object(cli.subprocess, "run", return_value=pinned), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            rc = cli.main(["compile", str(DATA / "valid" / "mini_120.patch"),
                           "--score-meta", str(meta),
                           "--kabl", str(KABL), "--out", str(out), *extra])
        return rc, err.getvalue()

    def test_compiles_into_a_new_or_empty_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.run_cli(Path(tmp) / "new"), (0, ""))
            self.assertTrue((Path(tmp) / "new" / "binding.json").is_file())
            empty = Path(tmp) / "empty"
            empty.mkdir()
            self.assertEqual(self.run_cli(empty), (0, ""))

    def test_refuses_a_non_empty_out_without_force(self):
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "stems" / "snare" / "meta.toml"
            stale.parent.mkdir(parents=True)
            stale.write_text("stale")
            rc, err = self.run_cli(tmp)
            self.assertEqual(rc, 2)
            self.assertIn("exists and is not empty; pass --force", err)
            self.assertEqual(stale.read_text(), "stale")
            self.assertFalse((Path(tmp) / "binding.json").exists())

    def test_force_replaces_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            stale = Path(tmp) / "stems" / "snare" / "meta.toml"
            stale.parent.mkdir(parents=True)
            stale.write_text("stale")
            self.assertEqual(self.run_cli(tmp, "--force"), (0, ""))
            self.assertFalse(stale.exists())
            self.assertEqual(sorted(p.name for p in (Path(tmp) / "stems").iterdir()), ["bass", "kick"])

    def test_malformed_meta_exits_2_naming_file_and_field(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text, want in (("bad.json", "{", "not JSON"),
                                     ("noroster.json", json.dumps({"cues": [], "first_cue": 1}), "'roster'")):
                meta = Path(tmp) / name
                meta.write_text(text)
                rc, err = self.run_cli(Path(tmp) / "out", meta=meta)
                self.assertEqual(rc, 2, name)
                self.assertIn(f"error: {meta}: ", err)
                self.assertIn(want, err)
                self.assertFalse((Path(tmp) / "out").exists())


TWO_KICKS = """track mini
tempo 120
voice kick drum-kit level -3dB row kick
  A x . . . x . . . x . . . x . . .
voice bass drum-kit level -6dB row kick
  set kick-tune 70Hz
  A x . x . x . x . x . x . x . x .
"""


class Automation(unittest.TestCase):
    """The cue score's `fade` and `tone` lanes: one macro module per automated voice."""

    def compile(self, patch, *events):
        cue = (DATA / "score" / "mini_120.cue").read_text(encoding="utf-8") + "".join(f"at {e}\n" for e in events)
        meta, diags = meta_only(cue)
        self.assertEqual(diags, [])
        errs = []
        out = compile_source(patch, dumps(meta), KABL, PIN, errs)
        if out is None:
            return None, None, errs
        score, _, diags = compile_score(cue, json.loads(json.dumps(out[2])))
        self.assertEqual(diags, [])
        return out, score, errs

    def test_fade_and_tone_route_a_lane_macro(self):
        text = mini().replace("  snapshot dark cutoff 300Hz\n", "")
        (p, stems, binding, pm), score, errs = self.compile(
            text, "0 fade bass 0->1 over 4 bars lin", "4 tone bass 0.1->0.9 over 4 bars smooth", "8 m1 0->1 over 2 bars lin")
        self.assertEqual(errs, [])
        bass = pm["voices"]["bass"]
        lane = pm["automation"]["bass"]
        self.assertEqual(p.modules[lane["module"]]["kind"], "macro")
        self.assertEqual(p.modules[lane["module"]]["params"], {"m1": 0.0, "m2": f32(0.1)})
        self.assertGreater(lane["module"], max(p.modules) - 1)  # added last: earlier ids are unchanged
        # fade: m1 -> the voice's mixer level, which rests at 0 and reaches its -6dB at m1 = 1
        mixer = bass["mixer"]
        fade = p.cables[lane["fade"]]
        self.assertEqual(fade["from"], {"Module": {"id": lane["module"], "port": "m1"}})
        self.assertEqual(fade["to"], {"Param": {"id": mixer["module"], "param": mixer["param"]}})
        self.assertEqual(fade["params"]["amount"], f32(units.db_to_level(-6.0)))
        self.assertEqual(p.modules[mixer["module"]]["params"][mixer["param"]], 0.0)
        # tone: m2 -> the analog voice's cutoff, from the bottom of its travel over all of it
        tone = p.cables[lane["tone"]]
        controls = p.composites[bass["composite"]]["controls"].values()
        ref = next(e["target"] for e in controls if e["label"] == "Cutoff")
        self.assertEqual(tone["to"], ref)
        self.assertEqual(tone["params"]["amount"], 1.0)
        filt = p.modules[ref["Param"]["id"]]
        self.assertEqual(filt["params"]["cutoff_hz"], KINDS[filt["kind"]]["params"]["cutoff_hz"][0])
        # the score names the lane module, and the patch's own macro module for m1
        self.assertEqual(binding["automation"], {"bass": {"module": str(lane["module"]), "fade": 1, "tone": 2}})
        self.assertEqual(binding["macro"], str(pm["macro"]))
        ramps = [e for e in score["events"] if e["type"] == "macro"]
        self.assertEqual([(e["bar"], e["module"], e["macro"]) for e in ramps],
                         [(0, str(lane["module"]), 1), (4, str(lane["module"]), 2), (8, str(pm["macro"]), 1)])
        # the kick stem silences bass through its fade route too
        self.assertEqual(stems["kick"].cables[lane["fade"]]["params"]["amount"], 0.0)
        self.assertEqual(stems["bass"].cables[lane["fade"]]["params"]["amount"], fade["params"]["amount"])

    def test_no_lanes_no_new_keys(self):
        (_, _, binding, pm), _, _ = self.compile(mini())
        self.assertEqual(set(binding), {"morph"})
        self.assertNotIn("automation", pm)

    def test_tone_on_a_param_set_elsewhere_is_an_error(self):
        lane = "0 tone bass 0->1 over 4 bars lin"
        for patch, line in ((mini(), 16),  # snapshot dark cutoff 300Hz
                            (mini().replace("  snapshot dark cutoff 300Hz\n", "  set cutoff 2kHz\n"), 16),
                            (mini().replace("  snapshot dark cutoff 300Hz\n", "").replace(
                                "macro m1 bass.drive 0dB..12dB", "macro m1 bass.cutoff 200Hz..2kHz"), 17)):
            with self.subTest(line=line):
                out, _, errs = self.compile(patch, lane)
                self.assertIsNone(out)
                self.assertEqual([(d.line, d.field) for d in errs], [(line, "cutoff")])
                self.assertIn("the cue score's tone ramp (score line 15) also drives 'bass.cutoff'", errs[0].reason)

    def test_tone_on_a_raw_voice_is_an_error(self):
        out, _, errs = self.compile(RAW, "0 tone bass 0->1 over 4 bars lin")
        self.assertIsNone(out)
        self.assertEqual([(d.line, d.field) for d in errs], [(5, "voice")])

    def test_malformed_automation_is_a_meta_error(self):
        meta = json.loads(score_meta("mini_120"))
        for bad in ({}, [{"voice": "lead", "lane": "fade", "rest": 0, "line": 3}],
                    [{"voice": "bass", "lane": "pan", "rest": 0, "line": 3}],
                    [{"voice": "bass", "lane": "fade", "rest": 2, "line": 3}],
                    [{"voice": "bass", "lane": "fade", "rest": 0, "line": 3}] * 2):
            with self.subTest(bad), self.assertRaisesRegex(MetaError, "'automation'"):
                compile_source(mini(), json.dumps(dict(meta, automation=bad)), KABL, PIN, [])

    def test_two_kick_voices_crossfade(self):
        (_, _, binding, pm), score, errs = self.compile(
            TWO_KICKS, "0 fade kick 1->0 over 8 bars lin", "0 fade bass 0->1 over 8 bars lin")
        self.assertEqual(errs, [])
        self.assertEqual([pm["voices"][v]["package"] for v in ("kick", "bass")], ["drum-kit", "drum-kit"])
        self.assertEqual([(e["module"], e["from"], e["to"]) for e in score["events"] if e["type"] == "macro"],
                         [(binding["automation"]["kick"]["module"], 1.0, 0.0),
                          (binding["automation"]["bass"]["module"], 0.0, 1.0)])
        self.assertIsNone(binding["macro"])

    def test_drum_kit_tone_lane_at_0_stays_at_its_floor(self):
        (p, _, _, pm), _, errs = self.compile(TWO_KICKS, "0 tone bass 0->1 over 8 bars lin")
        self.assertEqual(errs, [])
        tone = p.cables[pm["automation"]["bass"]["tone"]]
        rid, param = tone["to"]["Param"]["id"], tone["to"]["Param"]["param"]
        lo, hi, _, _, taper = KINDS[p.modules[rid]["kind"]]["params"][param]
        self.assertEqual((param, lo, hi), ("cutoff_hz", 20.0, 20000.0))
        # lane 0 leaves the bus lowpass at 4 kHz, not 20 Hz; lane 1 still reaches the top
        self.assertEqual(p.modules[rid]["params"][param], 4000.0)
        floor = units.to_norm(4000.0, lo, hi, taper)
        self.assertAlmostEqual(floor, 0.7670, places=4)
        self.assertEqual(tone["params"]["amount"], f32(1.0 - floor))
        self.assertAlmostEqual(floor + tone["params"]["amount"], 1.0, places=6)


class UnwiredRows(unittest.TestCase):
    def test_the_pinned_drum_kit_cables_no_voice_to_perc1_or_perc2(self):
        pkg = json.loads((KABL / "composites" / "drum-kit" / "v1.json").read_text(encoding="utf-8"))
        grid = next(m for m, e in pkg["patch"]["modules"].items() if e["kind"] == "drum.grid")
        cables = pkg["patch"]["cables"]
        rows = {c["from"]["Module"]["port"] for c in (cables.values() if isinstance(cables, dict) else cables)
                if c["from"].get("Module", {}).get("id") == int(grid)}
        self.assertEqual(rows, {"kick", "snare", "clap", "chat", "ohat", "tom"})

    def test_perc_rows_are_rejected(self):
        for row in ("perc1", "perc2"):
            with self.subTest(row=row):
                out, diags = build(TWO_KICKS.replace("bass drum-kit level -6dB row kick", f"bass drum-kit level -6dB row {row}"))
                self.assertIsNone(out)
                self.assertEqual([(d.line, d.field) for d in diags], [(5, "row")])
                self.assertIn(f"row {row} has no drum voice in the drum-kit composite and would render silence",
                              diags[0].reason)
        out, diags = build(TWO_KICKS.replace("bass drum-kit level -6dB row kick", "bass drum-kit level -6dB row tom"))
        self.assertEqual(diags, [])
        self.assertIsNotNone(out)


class GlueTone(unittest.TestCase):
    def tone(self, text):
        (p, stems, _, _), diags = build(text)
        self.assertEqual(diags, [])
        glue = next(c for c in p.composites.values() if c["name"] == "Glue Bus")
        ref = next(e["target"] for e in glue["controls"].values() if e["label"] == "Tone")
        _, mid, param = kabl.ref_id(ref)
        return [x.modules[mid]["params"][param] for x in [p, *stems.values()]]

    def test_open_unless_the_patch_sets_it(self):
        self.assertEqual(self.tone(mini()), [20000.0] * 3)
        self.assertEqual(self.tone(mini() + "bus glue tone 8kHz\n"), [8000.0] * 3)
        self.assertEqual(self.tone(mini().replace("macro m1 bass.drive 0dB..12dB", "macro m1 glue.tone 1kHz..4kHz")),
                         [1000.0] * 3)


class Osc2Root(unittest.TestCase):
    """analog-voice's osc 2 plays the voice's octave-1 root unless the voice sets octave-2."""

    def osc_hz(self, text):
        (p, _, _, meta), diags = build(text)
        self.assertEqual(diags, [])
        c = p.composites[meta["voices"]["bass"]["composite"]]
        hz = {}
        for e in c["controls"].values():
            if e["label"] in ("Octave 1", "Octave 2"):
                _, mid, param = kabl.ref_id(e["target"])
                hz[e["label"]] = p.modules[mid]["params"].get(param, KINDS["osc.va"]["params"][param][2])
        return hz["Octave 1"], hz["Octave 2"], c.get("snapshots", [])

    def test_osc2_follows_octave_1(self):
        # s1/6's bass: `set octave-1 B1` alone left osc 2 at the factory C4 (261.63 Hz).
        one, two, _ = self.osc_hz(mini().replace("octave-1 A1", "octave-1 B1"))
        self.assertAlmostEqual(one, units.note_hz("B1"), places=3)
        self.assertAlmostEqual(two, units.note_hz("B1"), places=3)

    def test_an_explicit_octave_2_is_kept(self):
        one, two, _ = self.osc_hz(mini().replace("set octave-1 A1", "set octave-1 A1\n  set octave-2 E2"))
        self.assertAlmostEqual(one, 55.0, places=3)
        self.assertAlmostEqual(two, units.note_hz("E2"), places=3)

    def test_a_snapshot_of_octave_1_moves_osc_2_too(self):
        _, _, snaps = self.osc_hz(mini().replace("snapshot dark cutoff 300Hz", "snapshot dark cutoff 300Hz octave-1 B1"))
        self.assertEqual(len(snaps), 1)
        self.assertEqual(sorted(snaps[0]["values"].values()), sorted([300.0, units.note_hz("B1"), units.note_hz("B1")]))


def space_refs(p):
    """{control: (module id, param)} of the space bus in a compiled patch."""
    space = next(c for c in p.composites.values() if c["name"] == "Space")
    return {e["label"].lower(): kabl.ref_id(e["target"])[1:] for e in space["controls"].values()}


class SpaceBus(unittest.TestCase):
    """The space bus is dry and tempo-synced unless the patch sets it."""

    def space(self, text):
        (p, stems, _, _), diags = build(text)
        self.assertEqual(diags, [])
        refs = space_refs(p)
        values = [{k: x.modules[mid]["params"][param] for k, (mid, param) in refs.items()} for x in [p, *stems.values()]]
        self.assertTrue(all(v == values[0] for v in values), "stems carry the same space settings")
        return values[0]

    def test_no_space_lines_is_dry_and_synced_to_a_dotted_eighth(self):
        v = self.space(mini())
        self.assertEqual((v["echo"], v["room"], v["sync"]), (0.0, 0.0, 3.0))
        self.assertEqual(v["time"], 310.0)  # factory, unused while synced
        self.assertEqual(v["feedback"], 40.0)

    def test_echo_alone_is_synced_and_room_stays_dry(self):
        v = self.space(mini() + "bus space echo 20%\n")
        self.assertEqual((v["echo"], v["room"], v["sync"]), (20.0, 0.0, 3.0))

    def test_a_time_line_plays_free(self):
        v = self.space(mini() + "bus space echo 20%\nbus space time 375ms\n")
        self.assertEqual((v["echo"], v["time"], v["sync"]), (20.0, 375.0, 0.0))

    def test_explicit_sync_and_room_are_kept(self):
        v = self.space(mini() + "bus space sync 4\nbus space room 15%\n")
        self.assertEqual((v["echo"], v["room"], v["sync"]), (0.0, 15.0, 4.0))

    def test_a_macro_lo_sets_the_rest_value(self):
        v = self.space(mini().replace("macro m1 bass.drive 0dB..12dB", "macro m1 space.echo 10%..30%"))
        self.assertEqual((v["echo"], v["room"], v["sync"]), (10.0, 0.0, 3.0))

    def test_a_macro_ramped_in_the_score_brings_the_echo_in(self):
        text = mini().replace("macro m1 bass.drive 0dB..12dB", "macro m1 space.echo 0%..30%")
        (p, _, _, pm), score, errs = Automation.compile(self, text, "8 m1 0->1 over 4 bars lin")
        self.assertEqual(errs, [])
        mid, param = space_refs(p)["echo"]
        self.assertEqual(p.modules[mid]["params"][param], 0.0)
        (m1,) = pm["macros"]["m1"]
        cable = p.cables[m1["cable"]]
        self.assertEqual(cable["from"], {"Module": {"id": pm["macro"], "port": "m1"}})
        self.assertEqual(cable["to"], {"Param": {"id": mid, "param": param}})
        lo, hi = KINDS["delay"]["params"][param][:2]
        self.assertAlmostEqual(cable["params"]["amount"], 30 / (hi - lo), places=6)
        ramps = [e for e in json.loads(dumps(score))["events"] if e.get("type") == "macro"]
        self.assertEqual([(e["bar"], e["macro"], e["from"], e["to"], e["bars"]) for e in ramps], [(8, 1, 0.0, 1.0, 4)])


class MacroTargets(unittest.TestCase):
    def test_a_macro_drives_up_to_16_params(self):
        def macro(n):
            diags = []
            src = parse("macro m1 " + " ".join(f"bass.{k} 0..1" for k in range(n)) + "\n", diags)
            return [len(t) for _, t, _ in src.macros], [(d.line, d.field, d.reason) for d in diags]
        self.assertEqual(macro(16), ([16], []))
        self.assertEqual(macro(17), ([], [(1, "m1", "a macro maps 1 to 16 '<target> <lo..hi>' pairs")]))
        self.assertEqual(macro(0)[0], [])


class Determinism(unittest.TestCase):
    def test_recompiling_gives_identical_bytes(self):
        text = (EXAMPLES / "techno_132.patch").read_text(encoding="utf-8")
        trees = []
        with tempfile.TemporaryDirectory() as tmp:
            for run in ("a", "b"):
                (p, stems, binding, meta), diags = build(text, "techno_132")
                self.assertEqual(diags, [])
                write_outputs(Path(tmp) / run, "techno_132", p, stems, binding, meta)
                root = Path(tmp) / run
                trees.append({str(f.relative_to(root)): f.read_bytes() for f in sorted(root.rglob("*")) if f.is_file()})
        self.assertEqual(trees[0], trees[1])
        self.assertIn("patch/log.jsonl", trees[0])
        self.assertEqual(len([k for k in trees[0] if k.startswith("stems/")]), 6 * 4)

    def test_examples_compile(self):
        for name in ("techno_132", "ambient_80"):
            out, diags = build((EXAMPLES / f"{name}.patch").read_text(encoding="utf-8"), name)
            self.assertEqual(diags, [], name)


if __name__ == "__main__":
    unittest.main()

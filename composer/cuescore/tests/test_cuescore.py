"""Tests for the cue-score parser, validator and compiler.

Run: python3 -m unittest discover -s composer/cuescore/tests -t .
"""
import json
import re
import tempfile
import unittest
from pathlib import Path

from composer.cuescore.__main__ import main
from composer.cuescore.compile import compile_score, dumps, load_binding
from composer.cuescore.validate import check

DATA = Path(__file__).resolve().parent / "data"
BINDING = json.loads((DATA / "binding.json").read_text())
DOC = Path(__file__).resolve().parents[3] / "docs" / "cue-score.md"


def codes(text):
    """(code, line) of every diagnostic, in report order."""
    return [(d.code, d.line) for d in check(text)[1]]


def track(*events, sections=((0, 16), (16, 16)), bars=32):
    """A small valid-by-default track with the given event lines (each 'at ...' without the 'at')."""
    lines = ["tempo 132", "meter 4/4", f"bars {bars}", "seed 1", "roster kick bass hat pad",
             "cue a: kick bass", "cue b: kick bass hat", "cue c: kick bass hat pad", "cue d: kick"]
    lines += [f"section s{start} {start} {n}" for start, n in sections]
    lines += ["at 0 cue a"] + [f"at {e}" for e in events]
    return "\n".join(lines) + "\n"


SECTION_LINE = 11  # line of the second section in track(); its events start on line 13
# A patch binding with a fade and tone lane for bass and a fade lane for kick, as the patch compiler writes it.
LANED = dict(BINDING, macro="40", automation={"bass": {"module": "41", "fade": 1, "tone": 2},
                                              "kick": {"module": "42", "fade": 1}})


class DataFiles(unittest.TestCase):
    def test_valid_scores_compile(self):
        files = sorted((DATA / "valid").glob("*.cue"))
        self.assertGreaterEqual(len(files), 10)
        for f in files:
            with self.subTest(f.name):
                score, _, diags = compile_score(f.read_text(), BINDING)
                self.assertEqual([str(d) for d in diags], [])
                self.assertEqual(score["schema"], "kabl-score/1")

    def test_expected_outputs(self):
        files = sorted((DATA / "expected").glob("*.score.json"))
        self.assertGreaterEqual(len(files), 3)
        for f in files:
            name = f.name[:-len(".score.json")]
            with self.subTest(name):
                score, meta, _ = compile_score((DATA / "valid" / f"{name}.cue").read_text(), BINDING)
                self.assertEqual(dumps(score), f.read_text())
                self.assertEqual(dumps(meta), (DATA / "expected" / f"{name}.score.meta.json").read_text())

    def test_invalid_scores_rejected_with_code_and_line(self):
        files = sorted((DATA / "invalid").glob("*.cue"))
        seen = set()
        for f in files:
            text = f.read_text()
            expect = [(c, int(n)) for c, n in re.findall(r"^# expect: (\S+) (\d+)$", text, re.MULTILINE)]
            with self.subTest(f.name):
                self.assertTrue(expect, "file has no '# expect: CODE LINE' line")
                self.assertEqual(codes(text), expect)
                seen.update(c for c, _ in expect)
        for code in ("R1", "R2a", "R2b", "R2c", "R3", "R4a", "R4b", "R4c", "R4d", "S01", "E00"):
            self.assertIn(code, seen)
        r1 = [f.name for f in files if f.name.startswith("r1")]
        for kind in ("r1a", "r1b", "r1c"):
            self.assertTrue(any(n.startswith(kind) for n in r1), kind)

    def test_doc_examples_are_checked_in(self):
        doc = DOC.read_text()
        blocks = re.findall(r"```cue\n# example: (\S+)\n(.*?)```", doc, re.DOTALL)
        self.assertEqual(sorted(n for n, _ in blocks), ["ambient_80.cue", "techno_132.cue"])
        for name, body in blocks:
            with self.subTest(name):
                self.assertEqual(body, (DATA / "valid" / name).read_text())
                self.assertEqual(codes(body), [])


class R1LeadIn(unittest.TestCase):
    def test_no_lead_in(self):
        self.assertEqual(codes(track()), [("R1", SECTION_LINE)])

    def test_ramp_delta(self):
        self.assertEqual(codes(track("12 m1 0.3->0.5 over 4 bars lin")), [])
        self.assertEqual(codes(track("12 m1 0.5->0.3 over 4 bars lin")), [])
        self.assertEqual(codes(track("12 m1 0.3->0.49 over 4 bars lin")), [("R1", SECTION_LINE)])

    def test_ramp_length(self):
        self.assertEqual(codes(track("14 m1 0.0->1.0 over 2 bars exp")), [])
        self.assertEqual(codes(track("15 m1 0.0->1.0 over 1 bars exp")), [("R1", SECTION_LINE)])

    def test_ramp_must_end_on_the_boundary(self):
        self.assertEqual(codes(track("10 m1 0.0->1.0 over 4 bars exp")), [("R1", SECTION_LINE)])
        self.assertEqual(codes(track("14 m1 0.0->1.0 over 4 bars exp")), [("R1", SECTION_LINE)])

    def test_morph_length(self):
        self.assertEqual(codes(track("14 morph pad dark over 8 beats")), [])
        self.assertEqual(codes(track("14 morph pad dark over 7 beats")), [("R1", SECTION_LINE)])
        self.assertEqual(codes(track("12 morph pad dark over 16 beats")), [])

    def test_staged_entry(self):
        # hat enters at 14 (= b-2), pad at 16
        self.assertEqual(codes(track("14 cue b", "16 cue c")), [])
        # first change at 15 (= b-1)
        self.assertEqual(codes(track("15 cue b", "16 cue c")), [("R1", SECTION_LINE)])
        # exits count too, and the change need not be on b itself
        self.assertEqual(codes(track("8 cue b", "12 cue a")), [])
        # only one changing bar in the window
        self.assertEqual(codes(track("12 cue b")), [("R1", SECTION_LINE)])
        # a change before b-8 is outside the window
        self.assertEqual(codes(track("7 cue b", "16 cue c")), [("R1", SECTION_LINE)])

    def test_ramp_serves_only_the_boundary_it_ends_on(self):
        secs = ((0, 8), (8, 8), (16, 16))
        # the ramp starts on boundary 8 and ends on 16: 8 still needs its own lead-in
        self.assertEqual(codes(track("8 m1 0.0->1.0 over 8 bars lin", sections=secs)), [("R1", 11)])
        self.assertEqual(codes(track("6 m2 0.0->1.0 over 2 bars lin", "8 m1 0.0->1.0 over 8 bars lin",
                                     sections=secs)), [])

    def test_one_section_has_no_boundary(self):
        self.assertEqual(codes(track(sections=((0, 32),))), [])


class R2HardCut(unittest.TestCase):
    def test_cut_on_boundary(self):
        self.assertEqual(codes(track('16 hard_cut "slam"')), [])

    def test_missing_reason(self):
        self.assertEqual(codes(track('16 hard_cut ""')), [("R2a", 13)])
        self.assertEqual(codes(track("16 hard_cut")), [("R2a", 13)])
        self.assertEqual(codes(track('16 hard_cut "   "')), [("R2a", 13)])

    def test_unquoted_reason(self):
        self.assertEqual(codes(track("16 hard_cut drop falls")), [("R1", SECTION_LINE), ("S01", 13)])

    def test_off_boundary(self):
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", '8 hard_cut "x"')), [("R2c", 14)])

    def test_at_most_two(self):
        secs = ((0, 8), (8, 8), (16, 8), (24, 8))
        t = track('8 hard_cut "1"', '16 hard_cut "2"', '24 hard_cut "3"', sections=secs)
        self.assertEqual(codes(t), [("R2b", 17)])


class R3Simultaneous(unittest.TestCase):
    def test_two_voices_mid_section(self):
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", "20 cue c")), [("R3", 14)])

    def test_two_voices_with_lead_in(self):
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", "18 m1 0.0->1.0 over 2 bars lin",
                                     "20 cue c")), [])

    def test_one_voice_is_fine(self):
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", "20 cue b")), [])

    def test_hard_cut_mid_section_does_not_excuse(self):
        t = track("12 m1 0.0->1.0 over 4 bars lin", "20 cue c", '20 hard_cut "x"')
        self.assertEqual(codes(t), [("R3", 14), ("R2c", 15)])

    def test_hard_cut_on_boundary_excuses(self):
        self.assertEqual(codes(track("16 cue d", '16 hard_cut "x"')), [])

    def test_same_cue_twice(self):
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", "20 cue a", "21 cue a")), [])

    def test_same_bar_cues_use_the_last(self):
        # a -> c -> b on bar 20: only hat changes against bar 19
        self.assertEqual(codes(track("12 m1 0.0->1.0 over 4 bars lin", "20 cue c", "20 cue b")), [])


class R4SectionLength(unittest.TestCase):
    def test_lengths(self):
        lead = "12 m1 0.0->1.0 over 4 bars lin"
        self.assertEqual(codes(track(lead, sections=((0, 16), (16, 10)), bars=26)), [("R4a", SECTION_LINE)])
        self.assertEqual(codes(track(lead, sections=((0, 16), (16, 4)), bars=20)), [("R4b", SECTION_LINE)])
        self.assertEqual(codes(track(sections=((0, 68),), bars=68)), [("R4c", 10)])
        self.assertEqual(codes(track(lead, sections=((0, 16), (16, 8)), bars=24)), [])
        self.assertEqual(codes(track("32 cue b", sections=((0, 64),), bars=64)), [("R4d", 10), ("R4d", 10)])

    def test_windows(self):
        secs, bars = ((0, 40),), 40
        self.assertEqual(codes(track("16 cue b", "32 m1 0.0->0.1 over 2 bars lin", sections=secs, bars=bars)), [])
        # the clipped last window (bars 32-39) needs an event too
        self.assertEqual(codes(track("16 cue b", sections=secs, bars=bars)), [("R4d", 10)])
        # morphs do not count
        self.assertEqual(codes(track("16 morph pad dark over 8 beats", "32 cue b", sections=secs, bars=bars)),
                         [("R4d", 10)])
        # 32 bars has no window rule
        self.assertEqual(codes(track(sections=((0, 32),))), [])


class Structural(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(codes(""), [("E00", 1)])
        self.assertEqual(codes("# nothing\n\n   # here\n"), [("E00", 1)])

    def test_every_error_sorted_by_line(self):
        t = track("12 m1 0.0->1.0 over 4 bars lin", "14 m1 1.0->0.0 over 4 bars lin", "40 cue a", "3 cue zz",
                  "8 m9 0.0->1.0 over 2 bars lin", "9 m2 0.0->1.5 over 2 bars lin")
        self.assertEqual(codes(t), [("S10", 14), ("S08", 15), ("S11", 16), ("S05", 17), ("S05", 18)])

    def test_message_names_line_and_field(self):
        _, diags = check(track("28 m1 0.0->1.0 over 8 bars lin", '16 hard_cut "x"'))
        self.assertEqual(str(diags[0]), "line 13, field 'over': ramp runs past the last bar (32) [S09]")

    def test_header(self):
        self.assertIn(("S03", 2), codes("tempo 120\ntempo 130\n"))
        self.assertIn(("S05", 1), codes("tempo 900\n"))
        self.assertIn(("S05", 1), codes("roster a b c d e f g h i\n"))
        self.assertIn(("S11", 2), codes("roster a\ncue x: a b\n"))
        self.assertIn(("S01", 1), codes("cue x a b\n"))

    def test_morph_at_most_16_beats(self):
        lead_in = "14 m1 0.3->0.5 over 2 bars lin"
        self.assertEqual(codes(track(lead_in, "20 morph pad dark over 16 beats")), [])
        _, diags = check(track(lead_in, "20 morph pad dark over 17 beats"))
        self.assertEqual([(d.code, d.line, d.field) for d in diags], [("S12", 14, "over")])
        # A 16-beat morph is still a lead-in on its own.
        self.assertEqual(codes(track("12 morph pad dark over 16 beats")), [])

    def test_unknown_morph_voice(self):
        self.assertIn(("S11", 13), codes(track("14 morph lead open over 8 beats")))


class Compile(unittest.TestCase):
    SRC = track("14 morph pad dark over 8 beats", "16 cue b")

    def test_unbound_morph(self):
        _, _, diags = compile_score(track("14 morph hat dark over 8 beats"), BINDING)
        self.assertEqual([(d.code, d.line) for d in diags], [("B01", 13)])
        _, _, diags = compile_score(track("14 morph pad nope over 8 beats"), BINDING)
        self.assertEqual([(d.code, d.line) for d in diags], [("B02", 13)])

    def test_bad_binding(self):
        for bad in ([], {"morph": []}, {"morph": {"pad": {"composite": 1, "snapshots": {}}}}):
            with self.assertRaises(TypeError):
                load_binding(bad)

    def test_output_shape(self):
        score, meta, diags = compile_score(self.SRC, BINDING)
        self.assertEqual(diags, [])
        self.assertEqual(set(score), {"schema", "tempo_bpm", "meter", "total_bars", "seed", "sections", "events"})
        self.assertEqual(score["events"], [
            {"bar": 0, "type": "cue", "cue": 1},
            {"bar": 14, "type": "morph", "composite": "pad-1", "snapshot": "pad-1/dark", "beats": 8},
            {"bar": 16, "type": "cue", "cue": 2},
        ])
        self.assertEqual(meta["tempo_bpm"], 132.0)  # the patch compiler checks its tempo against this
        self.assertEqual(meta["first_cue"], 1)  # the patch compiler's startup banks follow it
        self.assertEqual(meta["activity"][15], ["kick", "bass"])
        self.assertEqual(meta["activity"][16], ["kick", "bass", "hat"])
        _, meta, diags = compile_score(track("0 cue b", "14 morph pad dark over 8 beats", "16 cue c"), BINDING)
        self.assertEqual(diags, [])
        self.assertEqual(meta["first_cue"], 2)  # of two cues at bar 0 the later one plays

    def test_cli_byte_identical(self):
        src = DATA / "valid" / "techno_132.cue"
        with tempfile.TemporaryDirectory() as tmp:
            outs = []
            for run in ("a", "b"):
                out = Path(tmp) / run / "score.json"
                out.parent.mkdir()
                rc = main(["compile", str(src), "--binding", str(DATA / "binding.json"), "--out", str(out)])
                self.assertEqual(rc, 0)
                outs.append((out.read_bytes(), (out.parent / "score.meta.json").read_bytes()))
            self.assertEqual(outs[0], outs[1])

    def test_cli_meta_matches_compile_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("techno_132", "ambient_80", "spec_example"):
                with self.subTest(name):
                    src = str(DATA / "valid" / f"{name}.cue")
                    out = Path(tmp) / f"{name}.score.json"
                    self.assertEqual(main(["compile", src, "--binding", str(DATA / "binding.json"), "--out", str(out)]), 0)
                    alone = Path(tmp) / f"{name}.alone.meta.json"
                    self.assertEqual(main(["meta", src, "--out", str(alone)]), 0)
                    self.assertEqual(alone.read_bytes(), (Path(tmp) / f"{name}.score.meta.json").read_bytes())
            bad = Path(tmp) / "bad.cue"
            bad.write_text(track())
            self.assertEqual(main(["meta", str(bad), "--out", str(Path(tmp) / "bad.meta.json")]), 1)
            self.assertFalse((Path(tmp) / "bad.meta.json").exists())

    def test_cli_check_fails_on_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "bad.cue"
            f.write_text(track())
            self.assertEqual(main(["check", str(f)]), 1)
            self.assertEqual(main(["check", str(DATA / "valid" / "ambient_80.cue")]), 0)


class Lanes(unittest.TestCase):
    """`fade <voice>` and `tone <voice>` ramps: one line, no macro."""

    def test_parse_and_compile(self):
        src = track("0 fade bass 0->1 over 4 bars lin", "12 tone bass 0.2->0.8 over 4 bars smooth",
                    "16 fade kick 1->0.5 over 2 bars exp", "20 m3 0->1 over 2 bars log")
        score, meta, diags = compile_score(src, LANED)
        self.assertEqual(diags, [])
        self.assertEqual(score["events"][1:], [
            {"bar": 0, "type": "macro", "macro": 1, "module": "41", "from": 0.0, "to": 1.0, "bars": 4, "curve": "lin"},
            {"bar": 12, "type": "macro", "macro": 2, "module": "41", "from": 0.2, "to": 0.8, "bars": 4, "curve": "smooth"},
            {"bar": 16, "type": "macro", "macro": 1, "module": "42", "from": 1.0, "to": 0.5, "bars": 2, "curve": "exp"},
            {"bar": 20, "type": "macro", "macro": 3, "module": "40", "from": 0.0, "to": 1.0, "bars": 2, "curve": "log"},
        ])
        self.assertEqual(meta["automation"], [
            {"voice": "kick", "lane": "fade", "rest": 1.0, "line": 15},
            {"voice": "bass", "lane": "fade", "rest": 0.0, "line": 13},
            {"voice": "bass", "lane": "tone", "rest": 0.2, "line": 14},
        ])

    def test_no_lanes_no_new_keys(self):
        score, meta, _ = compile_score(track("12 m1 0.3->0.5 over 4 bars lin"), BINDING)
        self.assertNotIn("automation", meta)
        self.assertNotIn("module", score["events"][1])

    def test_rest_is_the_first_ramps_from(self):
        _, meta, _ = compile_score(track("14 m1 0->1 over 2 bars lin", "20 fade bass 0.5->1 over 2 bars lin",
                                         "2 fade bass 0->0.5 over 4 bars lin"),
                                   LANED)
        self.assertEqual(meta["automation"], [{"voice": "bass", "lane": "fade", "rest": 0.0, "line": 15}])

    def test_lead_in(self):
        self.assertEqual(codes(track("12 fade bass 0->1 over 4 bars lin")), [])
        self.assertEqual(codes(track("12 tone pad 0.9->0.1 over 4 bars lin")), [])
        self.assertEqual(codes(track("12 fade bass 0.9->1 over 4 bars lin")), [("R1", SECTION_LINE)])

    def test_errors(self):
        self.assertEqual(codes(track("14 m1 0->1 over 2 bars lin", "4 fade lead 0->1 over 4 bars lin")), [("S11", 14)])
        self.assertEqual(codes(track("14 m1 0->1 over 2 bars lin", "4 tone bass 0->1.5 over 4 bars lin")), [("S05", 14)])
        self.assertEqual(codes(track("14 m1 0->1 over 2 bars lin", "30 fade bass 1->0 over 4 bars lin")), [("S09", 14)])
        self.assertEqual(codes(track("14 m1 0->1 over 2 bars lin", "4 fade bass 0->1")), [("S01", 14)])
        self.assertEqual(codes(track("14 m1 0->1 over 2 bars lin", "4 fade")), [("S01", 14)])

    def test_overlap_follows_the_macro_rule(self):
        # S10 per lane: the same voice's fade twice overlaps; its tone, another voice or an m1 does not.
        lead = "14 m1 0->1 over 2 bars lin"
        self.assertEqual(codes(track(lead, "2 fade bass 0->1 over 4 bars lin", "5 fade bass 1->0 over 2 bars lin")),
                         [("S10", 15)])
        self.assertEqual(codes(track(lead, "2 fade bass 0->1 over 4 bars lin", "6 fade bass 1->0 over 2 bars lin")), [])
        self.assertEqual(codes(track(lead, "2 fade bass 0->1 over 4 bars lin", "3 tone bass 1->0 over 2 bars lin",
                                     "3 fade kick 1->0 over 2 bars lin", "3 m1 1->0 over 2 bars lin")), [])
        _, diags = check(track(lead, "2 tone bass 0->1 over 4 bars lin", "5 tone bass 1->0 over 2 bars lin"))
        self.assertEqual(diags[0].message, "tone bass is still ramping (line 14, bars 2-6)")

    def test_binding(self):
        _, _, diags = compile_score(track("12 fade bass 0->1 over 4 bars lin"), BINDING)
        self.assertEqual([(d.code, d.line) for d in diags], [("B03", 13)])
        _, _, diags = compile_score(track("12 tone kick 0->1 over 4 bars lin"), LANED)
        self.assertEqual([(d.code, d.line) for d in diags], [("B03", 13)])
        _, _, diags = compile_score(track("12 m1 0->1 over 4 bars lin"), dict(LANED, macro=None))
        self.assertEqual([(d.code, d.line) for d in diags], [("B03", 13)])
        for bad in ({"morph": {}, "automation": []}, {"morph": {}, "automation": {"bass": {"fade": 1}}},
                    {"morph": {}, "automation": {"bass": {"module": "4", "fade": 9}}},
                    {"morph": {}, "automation": {"bass": {"module": "4", "pan": 1}}},
                    {"morph": {}, "automation": {"bass": {"module": "4"}}, "macro": 3}):
            with self.subTest(bad), self.assertRaises(TypeError):
                load_binding(bad)


if __name__ == "__main__":
    unittest.main()

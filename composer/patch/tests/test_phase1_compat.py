"""The committed Phase 1 attempts compile to the same bytes as when they were made, except
for the glue-bus Tone the compiler now opens and the space controls it now defaults.

phase1_sha256.json holds the sha256 of every file the cue score and patch compilers wrote for
each runs/phase1-first/<brief>/<seed> pair, taken with the compilers on master before the
level/tone automation was added. Those compilers left glue-bus's factory Tone at 1600 Hz and
the space bus at its factory echo, room and sync. The test compiles with those values put back
and expects the recorded hashes, then compiles with the current defaults and expects the same
patch and stems with only those params changed. Every Phase 1 patch sets the space echo (a
macro) and room; the eight without a `bus space time` line now sync their echo to a
dotted 1/8 instead of playing kabl's free 310 ms.
Regenerate the hashes only when a change to the output is intended:
python3 -m composer.patch.tests.test_phase1_compat
"""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from composer.cuescore.compile import compile_score, dumps, meta_only
from composer.patch import compile as patch_compile
from composer.patch import kabl
from composer.patch.compile import compile_source, write_outputs

DATA = Path(__file__).resolve().parent / "data"
KABL = DATA / "kabl"
RUNS = Path(__file__).resolve().parents[3] / "runs" / "phase1-first"
EXPECTED = DATA / "phase1_sha256.json"
FACTORY_GLUE_TONE_HZ = 1600.0


def pairs():
    return sorted(p.parent for p in RUNS.glob("*/*/track.patch") if (p.parent / "track.cue").is_file())


def build(run):
    """(patch, stems, binding, patch_meta, score, score meta, track score meta) for one attempt."""
    cue = (run / "track.cue").read_text(encoding="utf-8")
    meta, diags = meta_only(cue)
    if diags:
        raise AssertionError(f"{run}: cue score: {diags}")
    pin, _ = kabl.load_modules()
    errs = []
    result = compile_source((run / "track.patch").read_text(encoding="utf-8"), dumps(meta), KABL, pin, errs)
    if result is None:
        raise AssertionError(f"{run}: patch: {errs}")
    p, stems, binding, patch_meta = result
    score, meta2, diags = compile_score(cue, json.loads(json.dumps(binding)))
    if diags:
        raise AssertionError(f"{run}: score: {diags}")
    return p, stems, binding, patch_meta, score, meta2, meta


def hashes(built):
    """{relative path: sha256} of everything the three compile steps write for one attempt."""
    p, stems, binding, patch_meta, score, meta2, meta = built
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        write_outputs(out / "build", patch_meta["track"], p, stems, binding, patch_meta)
        (out / "score.json").write_text(dumps(score), encoding="utf-8")
        (out / "score.meta.json").write_text(dumps(meta2), encoding="utf-8")
        (out / "track.score.meta.json").write_text(dumps(meta), encoding="utf-8")
        return {str(f.relative_to(out)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(out.rglob("*")) if f.is_file()}


def factory(run):
    with mock.patch.object(patch_compile, "GLUE_TONE_HZ", FACTORY_GLUE_TONE_HZ), \
            mock.patch.object(patch_compile, "SPACE_DEFAULTS", {}):
        return build(run)


def snapshot():
    return {str(run.relative_to(RUNS)): hashes(factory(run)) for run in pairs()}


def glue_tone(p):
    """(module id, param) of the glue-bus Tone in a compiled patch."""
    glue = next(c for c in p.composites.values() if c["name"] == "Glue Bus")
    ref = next(e["target"] for e in glue["controls"].values() if e["label"] == "Tone")
    _, mid, param = kabl.ref_id(ref)
    return mid, param


def space_defaults(p):
    """{(module id, param): default} of the space controls SPACE_DEFAULTS covers."""
    space = next(c for c in p.composites.values() if c["name"] == "Space")
    refs = {e["label"].lower(): kabl.ref_id(e["target"])[1:] for e in space["controls"].values()}
    return {refs[k]: v for k, v in patch_compile.SPACE_DEFAULTS.items()}


class Phase1Compat(unittest.TestCase):
    def test_all_twenty_attempts_compile_byte_identically_with_the_factory_glue_tone(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        runs = pairs()
        self.assertEqual(len(runs), 20)
        self.assertEqual(sorted(expected), sorted(str(r.relative_to(RUNS)) for r in runs))
        for run in runs:
            key = str(run.relative_to(RUNS))
            with self.subTest(run=key):
                self.assertEqual(hashes(factory(run)), expected[key])

    def test_the_open_glue_tone_and_space_defaults_are_the_only_changes(self):
        changed = []
        for run in pairs():
            with self.subTest(run=str(run.relative_to(RUNS))):
                old, new = factory(run), build(run)
                mid, param = glue_tone(new[0])
                self.assertEqual(old[0].modules[mid]["params"][param], FACTORY_GLUE_TONE_HZ)
                self.assertEqual(new[0].modules[mid]["params"][param], 20000.0)
                moved = {}
                for (sid, sparam), value in space_defaults(new[0]).items():
                    now = new[0].modules[sid]["params"][sparam]
                    if now != old[0].modules[sid]["params"][sparam]:
                        self.assertEqual(now, value)  # a change is only ever to the default
                        moved[(sid, sparam)] = now
                if moved:
                    changed.append(str(run.relative_to(RUNS)))
                for a, b in [(old[0], new[0])] + [(old[1][v], new[1][v]) for v in new[1]]:
                    self.assertEqual(b.modules[mid]["params"][param], 20000.0)  # stems too
                    opened = copy.deepcopy(a)
                    opened.modules[mid]["params"][param] = 20000.0
                    for (sid, sparam), value in moved.items():
                        opened.modules[sid]["params"][sparam] = value
                    self.assertEqual(opened.ops(), b.ops())
                    self.assertEqual(opened.state(), b.state())
                self.assertEqual(old[2:], new[2:])
        # Every Phase 1 patch drives space echo with a macro; these eight set no `time`, so
        # their echo now syncs to the clock.
        self.assertEqual(changed, ["ambient-pulse/2", "ambient-pulse/4", "ambient-pulse/5", "electro-acid/1",
                                   "electro-acid/4", "filter-house/1", "filter-house/2", "techno/4"])


if __name__ == "__main__":
    EXPECTED.write_text(json.dumps(snapshot(), sort_keys=True, indent=2) + "\n", encoding="utf-8")

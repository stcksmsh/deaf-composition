"""The committed Phase 1 attempts compile to the same bytes as when they were made.

phase1_sha256.json holds the sha256 of every file the cue score and patch compilers wrote for
each runs/phase1-first/<brief>/<seed> pair, taken with the compilers on master before the
level/tone automation was added. Regenerate it only when a change to the output is intended:
python3 -m composer.patch.tests.test_phase1_compat
"""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from composer.cuescore.compile import compile_score, dumps, meta_only
from composer.patch import kabl
from composer.patch.compile import compile_source, write_outputs

DATA = Path(__file__).resolve().parent / "data"
KABL = DATA / "kabl"
RUNS = Path(__file__).resolve().parents[3] / "runs" / "phase1-first"
EXPECTED = DATA / "phase1_sha256.json"


def pairs():
    return sorted(p.parent for p in RUNS.glob("*/*/track.patch") if (p.parent / "track.cue").is_file())


def outputs(run):
    """{relative path: sha256} of everything the three compile steps write for one attempt."""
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
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        write_outputs(out / "build", patch_meta["track"], p, stems, binding, patch_meta)
        (out / "score.json").write_text(dumps(score), encoding="utf-8")
        (out / "score.meta.json").write_text(dumps(meta2), encoding="utf-8")
        (out / "track.score.meta.json").write_text(dumps(meta), encoding="utf-8")
        return {str(f.relative_to(out)): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in sorted(out.rglob("*")) if f.is_file()}


def snapshot():
    return {str(run.relative_to(RUNS)): outputs(run) for run in pairs()}


class Phase1Compat(unittest.TestCase):
    def test_all_twenty_attempts_compile_byte_identically(self):
        expected = json.loads(EXPECTED.read_text(encoding="utf-8"))
        runs = pairs()
        self.assertEqual(len(runs), 20)
        self.assertEqual(sorted(expected), sorted(str(r.relative_to(RUNS)) for r in runs))
        for run in runs:
            key = str(run.relative_to(RUNS))
            with self.subTest(run=key):
                self.assertEqual(outputs(run), expected[key])


if __name__ == "__main__":
    EXPECTED.write_text(json.dumps(snapshot(), sort_keys=True, indent=2) + "\n", encoding="utf-8")

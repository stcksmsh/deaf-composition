"""Run afekt_adapter over the slice 2 corpus: the 25 clean originals (manifest negatives) and the faulted versions. Existing outputs are kept.

  /secondary/hyst-env/brain/bin/python critic/k1_run.py --seed 0 [--clean-only]

Beats for the model's grid input, on both sides: each manifest bar (bars_s, madmom downbeats, all tracks 4/4) split into 4 equal beats
(k1_analyze.bar_beats), on the file's own timeline.
"""
import argparse
import json
import sys
from pathlib import Path

import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import afekt_adapter  # noqa: E402
from k1_analyze import K1, MANIFEST, bar_beats  # noqa: E402


def write(wav, out, beats, seed):
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    d = afekt_adapter.run(wav, beats, seed)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, separators=(",", ":")))
    tmp.rename(out)
    print(f"{out.name}: {d['seconds']} s", flush=True)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--clean-only", action="store_true")
    a = ap.parse_args(argv)
    print(f"seed={a.seed}", flush=True)
    m = json.loads(MANIFEST.read_text())
    for n in m["negatives"]:
        dur = sf.info(n["path"]).duration
        write(n["path"], K1 / "clean" / f"{n['track_id']}.json", bar_beats(n["bars_s"], dur), a.seed)
    if not a.clean_only:
        for v in m["versions"]:
            write(v["path"], K1 / "faulted" / f"{v['id']}.json", bar_beats(v["bars_s"], v["duration_s"]), a.seed)


if __name__ == "__main__":
    main()

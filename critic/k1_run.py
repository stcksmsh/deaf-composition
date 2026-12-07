"""Run afekt_adapter over the 25 clean references (and, with --faulted, the slice 2 faulted corpus). Existing outputs are kept.

  /secondary/hyst-env/brain/bin/python critic/k1_run.py --seed 0 [--faulted]
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import afekt_adapter  # noqa: E402

RAW = Path("/secondary/Programming/Github/ai-album/references/_raw")
CRITIC = Path("/secondary/deaf-composition-data/critic")
OUT = CRITIC / "k1"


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
    ap.add_argument("--faulted", action="store_true")
    a = ap.parse_args(argv)
    print(f"seed={a.seed}", flush=True)
    for wav in sorted(RAW.glob("*.wav")):
        write(wav, OUT / "clean" / f"{wav.stem}.json", None, a.seed)
    if a.faulted:
        for e in json.loads((CRITIC / "manifest.json").read_text())["files"]:
            wav = CRITIC / e["path"]
            beats = CRITIC / e["beats"] if e.get("beats") else None
            write(wav, OUT / "faulted" / f"{wav.stem}.json", beats, a.seed)


if __name__ == "__main__":
    main()

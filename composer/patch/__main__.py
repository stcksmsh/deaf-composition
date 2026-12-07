"""python -m composer.patch compile <track.patch> --score-meta <score.meta.json> --kabl <dir> --out <dir>"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

from .compile import compile_source, write_outputs


def score_path(meta_path):
    """score.json written next to its meta by composer.cuescore: X.meta.json -> X.json."""
    name = meta_path.name
    if not name.endswith(".meta.json"):
        return None
    return meta_path.with_name(name[: -len(".meta.json")] + ".json")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m composer.patch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile", help="compile a patch file to a kabl patch, stems and a binding")
    c.add_argument("patch")
    c.add_argument("--score-meta", required=True)
    c.add_argument("--kabl", required=True, help="kabl checkout at the pinned commit")
    c.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    patch, meta = Path(args.patch), Path(args.score_meta)
    score = score_path(meta)
    for f in (patch, meta, score):
        if f is None or not f.is_file():
            print(f"error: {f or meta}: not found (the score's X.meta.json needs its X.json beside it)", file=sys.stderr)
            return 2
    head = subprocess.run(["git", "-C", args.kabl, "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode != 0:
        print(f"error: {args.kabl}: not a kabl git checkout", file=sys.stderr)
        return 2
    diags = []
    result = compile_source(patch.read_text(encoding="utf-8"), meta.read_text(encoding="utf-8"),
                            json.loads(score.read_text(encoding="utf-8")), args.kabl, head.stdout.strip(), diags)
    if result is None:
        for d in diags:
            print(f"{patch}: {d}", file=sys.stderr)
        return 1
    p, stems, binding, patch_meta = result
    write_outputs(args.out, patch_meta["track"], p, stems, binding, patch_meta)
    print(f"wrote {args.out}: patch, {len(stems)} stems, binding.json, patch.meta.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

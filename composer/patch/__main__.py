"""python -m composer.patch compile <track.patch> --score-meta <score.meta.json> --kabl <dir> --out <dir> [--force]

--out must not exist or be empty; --force deletes it once the patch has compiled without errors.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from .compile import MetaError, compile_source, write_outputs


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m composer.patch")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compile", help="compile a patch file to a kabl patch, stems and a binding")
    c.add_argument("patch")
    c.add_argument("--score-meta", required=True)
    c.add_argument("--kabl", required=True, help="kabl checkout at the pinned commit")
    c.add_argument("--out", required=True)
    c.add_argument("--force", action="store_true", help="replace --out if it exists and is not empty")
    args = ap.parse_args(argv)

    patch, meta, out = Path(args.patch), Path(args.score_meta), Path(args.out)
    taken = out.exists() and (not out.is_dir() or any(out.iterdir()))
    if taken and not args.force:
        print(f"error: {out}: exists and is not empty; pass --force to replace it", file=sys.stderr)
        return 2
    for f in (patch, meta):
        if not f.is_file():
            print(f"error: {f}: not found", file=sys.stderr)
            return 2
    head = subprocess.run(["git", "-C", args.kabl, "rev-parse", "HEAD"], capture_output=True, text=True)
    if head.returncode != 0:
        print(f"error: {args.kabl}: not a kabl git checkout", file=sys.stderr)
        return 2
    diags = []
    try:
        result = compile_source(patch.read_text(encoding="utf-8"), meta.read_text(encoding="utf-8"),
                                args.kabl, head.stdout.strip(), diags)
    except MetaError as e:
        print(f"error: {meta}: {e}", file=sys.stderr)
        return 2
    if result is None:
        for d in diags:
            print(f"{patch}: {d}", file=sys.stderr)
        return 1
    p, stems, binding, patch_meta = result
    if taken and out.is_dir() and not out.is_symlink():
        shutil.rmtree(out)
    elif taken:
        out.unlink()
    write_outputs(out, patch_meta["track"], p, stems, binding, patch_meta)
    print(f"wrote {args.out}: patch, {len(stems)} stems, binding.json, patch.meta.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())

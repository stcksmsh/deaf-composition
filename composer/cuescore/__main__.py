"""python -m composer.cuescore check <track.cue>
python -m composer.cuescore meta <track.cue> --out <score.meta.json>
python -m composer.cuescore compile <track.cue> --binding <binding.json> --out <score.json>

Exit 0 when the score is valid, 1 when it has errors (printed one per line), 2 when a file
cannot be read. compile writes score.meta.json next to --out; meta writes only that sidecar,
needs no binding, and is what the patch compiler reads before a binding exists.
"""
import argparse
import json
import sys
from pathlib import Path

from .compile import compile_score, dumps, load_binding, meta_only
from .validate import check


def meta_path(out):
    """score.json -> score.meta.json, in the same directory."""
    out = Path(out)
    stem = out.name.removesuffix(".json")
    return out.with_name(stem + ".meta.json")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m composer.cuescore")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="validate only")
    c.add_argument("cue")
    m = sub.add_parser("meta", help="validate and write score.meta.json only (no binding)")
    m.add_argument("cue")
    m.add_argument("--out", required=True)
    k = sub.add_parser("compile", help="validate and write score.json and score.meta.json")
    k.add_argument("cue")
    k.add_argument("--binding", required=True)
    k.add_argument("--out", required=True)
    a = ap.parse_args(argv)

    try:
        text = Path(a.cue).read_text(encoding="utf-8")
        binding = json.loads(Path(a.binding).read_text(encoding="utf-8")) if a.cmd == "compile" else None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if a.cmd == "check":
        _, diags = check(text)
    elif a.cmd == "meta":
        meta, diags = meta_only(text)
    else:
        try:
            load_binding(binding)
        except TypeError as e:
            print(f"error: {a.binding}: {e}", file=sys.stderr)
            return 2
        score, meta, diags = compile_score(text, binding)
    for d in diags:
        print(f"{a.cue}: {d}")
    if diags:
        return 1
    if a.cmd == "compile":
        Path(a.out).write_text(dumps(score), encoding="utf-8")
        meta_path(a.out).write_text(dumps(meta), encoding="utf-8")
    elif a.cmd == "meta":
        Path(a.out).write_text(dumps(meta), encoding="utf-8")
    print(f"ok: {a.cue}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

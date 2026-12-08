"""python -m composer.mix <stems dir> --spec <spec.json> --out <wav> [--voices <dir>]
python -m composer.mix --default-spec <patch.meta.json>"""
import argparse
import json
import sys
from pathlib import Path

from composer import mix


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m composer.mix", description=__doc__)
    ap.add_argument("stems", nargs="?", type=Path, help="directory of <voice>.wav stems")
    ap.add_argument("--spec", type=Path, help="mix spec JSON (docs/mix.md)")
    ap.add_argument("--out", type=Path, help="mastered WAV to write; its REAPER project goes next to it")
    ap.add_argument("--voices", type=Path, help="also write each voice's post-FX track output here as <voice>.wav")
    ap.add_argument("--default-spec", type=Path, metavar="PATCH_META",
                    help="print the default spec for a compiled patch.meta.json and exit")
    a = ap.parse_args(argv)
    try:
        if a.default_spec:
            meta = json.loads(a.default_spec.read_text(encoding="utf-8"))
            voices = {v: d.get("package") for v, d in meta["voices"].items()}
            print(json.dumps(mix.default_spec(voices), indent=2))
            return 0
        if not (a.stems and a.spec and a.out):
            ap.error("stems, --spec and --out are required")
        report = mix.render(a.stems, mix.load_spec(a.spec), a.out, voices=a.voices)
    except (mix.SpecError, mix.MixFailed, OSError, KeyError, json.JSONDecodeError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())

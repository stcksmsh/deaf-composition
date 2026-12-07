"""Rewrite composer/patch/data/modules.json from dump_module_info.rs output.

    python3 -m composer.patch.tools.import_module_info modules.jsonl <kabl commit>

Per-step params of `seq` and the packed cells of `drum.grid` are left out: the compiler
writes those itself from the step patterns.
"""
import json
import re
import sys
from pathlib import Path

STEP = re.compile(r"([bcd]\.)?([pgvrk]\d+|length|gate_len|gate_mode)")
CELL = re.compile(r"[abcd]\d\d")


def convert(lines, commit):
    modules = {}
    for line in lines:
        if not line.strip():
            continue
        m = json.loads(line)
        kind = m["kind"]
        params = {}
        for p in m["params"]:
            name = p["name"]
            if kind == "seq" and STEP.fullmatch(name) and name not in ("length", "gate_len", "gate_mode"):
                continue
            if kind == "drum.grid" and CELL.fullmatch(name):
                continue
            params[name] = [p["min"], p["max"], p["default"], p["unit"], p["taper"]]
        ports = {p["name"]: [p["type"], p["dir"], p["width"]] for p in m["ports"]}
        modules[kind] = {"ports": ports, "params": params}
    return {"kabl_commit": commit, "modules": modules}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    src, commit = argv
    data = convert(Path(src).read_text(encoding="utf-8").splitlines(), commit)
    out = Path(__file__).resolve().parent.parent / "data" / "modules.json"
    out.write_text(json.dumps(data, sort_keys=True, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out}: {len(data['modules'])} module kinds")


if __name__ == "__main__":
    main()

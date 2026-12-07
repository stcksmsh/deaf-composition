"""Print the composite catalogue of docs/patch-dsl.md from a kabl checkout's v1.json packages.

    python3 -m composer.patch.catalogue <kabl dir>
"""
import sys

from composer.patch import kabl, units
from composer.patch.compile import BUSES, ROUTE_AMOUNT, VOICE_COMPOSITES


def control_range(pkg, e, kinds):
    """'lo..hi' in DSL units for a control exposure, with a mark for mapped or multi-target ones."""
    m = e.get("mapping")
    if m:
        d = m["display"]
        unit = m.get("unit", "")
        text = f"{units.show(min(d['lo'], d['hi']), unit)}..{units.show(max(d['lo'], d['hi']), unit)} (scaled)"
    else:
        kind, rid, name = kabl.ref_id(e["target"])
        if kind == "CableParam":
            lo, hi, _, unit, _ = ROUTE_AMOUNT
        else:
            mkind = pkg.patch["modules"][str(rid)]["kind"]
            lo, hi, _, unit, _ = kinds[mkind]["params"][name]
            choices = units.CHOICES.get((mkind, name))
            if choices:
                return " / ".join(choices)
        text = f"{units.show(lo, unit)}..{units.show(hi, unit)}"
    return text + (f" (+{len(e['also'])} more)" if e.get("also") else "")


def catalogue(kabl_dir):
    _, kinds = kabl.load_modules()
    lines = []
    names = list(VOICE_COMPOSITES) + [f"{name} (bus `{key}`)" for key, name in BUSES.items()]
    for name in names:
        pkg = kabl.load_package(kabl_dir, name.split(" ")[0], kinds)
        lines.append(f"**{name}** ({len(pkg.patch['modules'])} modules): "
                     + ", ".join(f"`{key}` {control_range(pkg, e, kinds)}" for key, (_, e) in pkg.controls().items()))
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__.strip())
    print(catalogue(sys.argv[1]), end="")

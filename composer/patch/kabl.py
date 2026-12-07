"""kabl's patch model, as far as the compiler needs it: the pinned module table, factory
composite packages, and a patch built in memory and written as a source patch directory
(log.jsonl replayed on load, checkpoint.json, meta.toml)."""
import copy
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "modules.json"
SCHEMA_VERSION = 11  # v11: controls with a mapping (stereo-sum's levels)
# Gap between composite instances on the canvas, as kabl leaves below an insert.
ROW_HEIGHT = 340.0


def load_modules():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    return data["kabl_commit"], data["modules"]


class PackageError(ValueError):
    pass


def ref_id(ref):
    """(kind, id, name) of a PortRef: ('Module', 3, 'out'), ('Param', 3, 'cutoff_hz'),
    ('CableParam', 8, 'amount')."""
    kind, body = next(iter(ref.items()))
    if kind == "CableParam":
        return kind, body["cable"], body["param"]
    return kind, body["id"], body.get("port", body.get("param"))


def slug(label):
    return label.lower().replace(" ", "-")


class Package:
    """A factory composite package `composites/<name>/v1.json`: one composite, no nesting."""

    def __init__(self, name, data):
        self.name = name
        self.patch = data["patch"]
        self.root = data["root"]
        self.composite = self.patch["composites"][str(self.root)]

    def ports(self):
        return {slug(e["label"]): e for e in self.composite["ports"].values()}

    def controls(self):
        """slug -> (exposure id, exposure), in exposure id order."""
        items = sorted(self.composite["controls"].items(), key=lambda kv: int(kv[0]))
        return {slug(e["label"]): (int(k), e) for k, e in items}


def load_package(kabl_dir, name, kinds):
    path = Path(kabl_dir) / "composites" / name / "v1.json"
    if not path.is_file():
        raise PackageError(f"no composite '{name}' in {Path(kabl_dir) / 'composites'}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") not in (1, 2, 3, 4) or len(data["patch"]["composites"]) != 1:
        raise PackageError(f"composite '{name}' is not a single-composite package of schema 1-4")
    for mid in sorted(data["patch"]["modules"], key=int):
        kind = data["patch"]["modules"][mid]["kind"]
        if kind not in kinds:
            raise PackageError(f"composite '{name}' has member module {mid} of unknown kind '{kind}'")
    return Package(name, data)


def packages(kabl_dir):
    root = Path(kabl_dir) / "composites"
    return sorted(p.parent.name for p in root.glob("*/v1.json"))


class Patch:
    """A patch state with kabl's id rules: modules, cables and composites numbered from 1."""

    def __init__(self):
        self.modules = {}
        self.cables = {}
        self.composites = {}
        self.labels = {}

    def add(self, kind, x, y, params=None):
        mid = len(self.modules) + 1
        self.modules[mid] = {"kind": kind, "pos": {"x": float(x), "y": float(y)}, "params": dict(params or {})}
        return mid

    def connect(self, frm, to, params=None):
        cid = len(self.cables) + 1
        self.cables[cid] = {"from": frm, "to": to, "params": dict(params or {}), "steps": []}
        return cid

    def label(self, mid, key, text):
        self.labels.setdefault(mid, {})[key] = text

    def insert(self, pkg, y):
        """Copy `pkg` in with fresh ids, as kabl's composite insert does. Returns the new
        composite id and the package-to-patch module and cable id maps."""
        src = pkg.patch
        modules = {int(k): len(self.modules) + 1 + n for n, k in enumerate(sorted(src["modules"], key=int))}
        cables = {int(k): len(self.cables) + 1 + n for n, k in enumerate(sorted(src["cables"], key=int))}

        def remap(ref):
            kind, old, name = ref_id(ref)
            if kind == "CableParam":
                return {kind: {"cable": cables[old], "param": name}}
            return {kind: {"id": modules[old], ("port" if kind == "Module" else "param"): name}}

        top = min(m["pos"]["y"] for m in src["modules"].values())
        offset = y - top
        for old in sorted(modules):
            m = copy.deepcopy(src["modules"][str(old)])
            m["pos"]["y"] += offset
            m["params"] = {k: v for k, v in m["params"].items() if not k.startswith(("cc.", "btn.", "pin."))}
            self.modules[modules[old]] = m
        for old in sorted(cables):
            c = copy.deepcopy(src["cables"][str(old)])
            c["from"], c["to"] = remap(c["from"]), remap(c["to"])
            c.setdefault("params", {})
            c.setdefault("steps", [])
            self.cables[cables[old]] = c
        c = copy.deepcopy(pkg.composite)
        c["members"] = [modules[m] for m in c["members"]]
        c["pos"]["y"] += offset
        for e in list(c["ports"].values()) + list(c["controls"].values()):
            e["target"] = remap(e["target"])
            if "also" in e:
                e["also"] = [remap(t) for t in e["also"]]
        for pl in ((c.get("panel") or {}).get("placements") or {}).values():
            src_ref = pl.get("source") or {}
            if "module" in src_ref:
                src_ref["module"]["id"] = modules[src_ref["module"]["id"]]
        gid = len(self.composites) + 1
        self.composites[gid] = c
        return gid, modules, cables

    def state(self):
        out = {}
        if self.composites:
            out["composites"] = {str(k): self.composites[k] for k in sorted(self.composites)}
        out["modules"] = {str(k): self.modules[k] for k in sorted(self.modules)}
        out["cables"] = {str(k): self.cables[k] for k in sorted(self.cables)}
        if self.labels:
            out["labels"] = {str(k): dict(sorted(self.labels[k].items())) for k in sorted(self.labels)}
        return out

    def ops(self):
        """The op log that rebuilds this state on replay: modules, their params, cables, cable
        params, labels, composites. Each entry carries its inverse, as kabl's own log does."""
        ops = []
        for mid in sorted(self.modules):
            m = self.modules[mid]
            ops.append(({"AddModule": {"id": mid, "kind": m["kind"], "pos": m["pos"]}}, {"RemoveModule": {"id": mid}}))
        for mid in sorted(self.modules):
            for param, value in sorted(self.modules[mid]["params"].items()):
                t = {"Module": {"id": mid, "param": param}}
                ops.append(({"SetParam": {"target": t, "value": value}}, {"UnsetParam": {"target": t}}))
        for cid in sorted(self.cables):
            c = self.cables[cid]
            ops.append(({"Connect": {"id": cid, "from": c["from"], "to": c["to"]}}, {"Disconnect": {"id": cid}}))
        for cid in sorted(self.cables):
            for param, value in sorted(self.cables[cid]["params"].items()):
                t = {"Cable": {"id": cid, "param": param}}
                ops.append(({"SetParam": {"target": t, "value": value}}, {"UnsetParam": {"target": t}}))
        for mid in sorted(self.labels):
            for key, text in sorted(self.labels[mid].items()):
                ops.append(({"SetLabel": {"id": mid, "key": key, "text": text}}, {"SetLabel": {"id": mid, "key": key, "text": None}}))
        for gid in sorted(self.composites):
            ops.append(({"SetComposite": {"id": gid, "value": self.composites[gid]}}, {"SetComposite": {"id": gid, "value": None}}))
        return ops

    def write(self, out, meta):
        """Write the source patch directory `out`. `meta` holds meta.toml's descriptive fields."""
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        lines = []
        for seq, (op, inverse) in enumerate(self.ops()):
            entry = {"seq": seq, "t_ms": 0, "op": op, "inverse": inverse, "source": "User"}
            lines.append(json.dumps(entry, separators=(",", ":"), ensure_ascii=False))
        (out / "log.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
        (out / "checkpoint.json").write_text(json.dumps(self.state(), indent=2, ensure_ascii=False), encoding="utf-8")
        sound = toml(meta)
        (out / "meta.toml").write_text(f"schema_version = {SCHEMA_VERSION}\n" + sound, encoding="utf-8")
        (out / "sound.toml").write_text(sound, encoding="utf-8")


def toml(fields):
    """Flat TOML of strings, bools and string lists, in the given order."""
    out = []
    for key, v in fields.items():
        if isinstance(v, bool):
            out.append(f"{key} = {'true' if v else 'false'}")
        elif isinstance(v, list):
            out.append(f"{key} = [" + ", ".join(json.dumps(s) for s in v) + "]")
        else:
            out.append(f"{key} = {json.dumps(v, ensure_ascii=False)}")
    return "\n".join(out) + "\n"

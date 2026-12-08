"""Phase 1b: one Opus call writes a slate of 8 briefs that spread across tempo, groove family,
key/mode, form and roster. Run through `python -m composer.run slate`.

Every brief goes through run.check_brief (with the Haiku concept check). A slate that is not
8 parseable, rule-abiding briefs gets one repair call, then fails with the errors recorded.
A brief too close to an earlier one (distance() below TOO_CLOSE) is written again once by
Opus; if the new one is still too close it is kept and its distance recorded. Everything
goes to runs/phase1b-slate/<slate id>/: slate.json (the briefs) and checks.json.
"""
import json
from collections import Counter

from composer import run

N = 8
RUNS = run.REPO / "runs" / "phase1b-slate"
# Mean of five components in 0..1 (see distance()). Same groove, form and roster with the
# tempo 10 bpm and the root 4 semitones apart scores 0.13; a different groove family alone
# adds 0.2. Below 0.3 two briefs share most of their structure.
TOO_CLOSE = 0.3
TEMPO_SPAN = 30  # bpm apart that counts as fully different
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_MODE = {"aeolian": "minor", "ionian": "major"}


def next_id(runs=RUNS):
    i = 1
    while (runs / f"s{i}").exists():
        i += 1
    return f"s{i}"


def _key(b):
    """(pitch class, mode) of a checked brief's key."""
    root, mode = b["key"].split()
    pc = _PC[root[0]] + {"#": 1, "b": -1}.get(root[1:], 0)
    mode = mode.lower()
    return pc % 12, _MODE.get(mode, mode)


def _roster(b):
    return Counter(v["composite"] + (f"/{v['row']}" if v["composite"] == "drum-kit" else "") for v in b["roster"])


def distance(a, b):
    """{component: 0..1, "total": mean} between two checked briefs, from structured fields only:
    tempo: |difference| / TEMPO_SPAN, capped at 1
    groove: 0 for the same groove family, else 1
    key: semitones between the roots, the short way round (0..6), / 12, plus 0.5 if the modes
         differ (aeolian counts as minor, ionian as major)
    form: sum of |difference| of section lengths, in order and padded with 0, over the longer
          track's bars, capped at 1 (so a different section count weighs in)
    roster: 1 - the multiset Jaccard index of composites (drum-kit voices by row)"""
    (pa, ma), (pb, mb) = _key(a), _key(b)
    la, lb = [s["bars"] for s in a["sections"]], [s["bars"] for s in b["sections"]]
    n = max(len(la), len(lb))
    la, lb = la + [0] * (n - len(la)), lb + [0] * (n - len(lb))
    ra, rb = _roster(a), _roster(b)
    d = {
        "tempo": min(abs(a["tempo_bpm"] - b["tempo_bpm"]) / TEMPO_SPAN, 1.0),
        "groove": float(a["groove"] != b["groove"]),
        "key": min(abs(pa - pb), 12 - abs(pa - pb)) / 12 + (0.5 if ma != mb else 0.0),
        "form": min(sum(abs(x - y) for x, y in zip(la, lb, strict=True)) / max(sum(la), sum(lb)), 1.0),
        "roster": 1 - sum((ra & rb).values()) / sum((ra | rb).values()),
    }
    d["total"] = sum(d.values()) / len(d)
    return {k: round(v, 3) for k, v in d.items()}


def close_to_earlier(briefs, i):
    """(index of the nearest earlier brief, its distance) if that is below TOO_CLOSE, else None."""
    near = min(((j, distance(briefs[j], briefs[i])) for j in range(i)), key=lambda x: x[1]["total"], default=None)
    return near if near and near[1]["total"] < TOO_CLOSE else None


def matrix(briefs):
    """Total distance of every pair, as {"i-j": d} with 1-based indices."""
    return {f"{i + 1}-{j + 1}": distance(briefs[i], briefs[j])["total"]
            for i in range(len(briefs)) for j in range(i + 1, len(briefs))}


def parse(text):
    """(list of brief dicts, []) or (None, [errors]) for an answer holding one JSON array of N."""
    try:
        got = json.loads(run.blocks(text, ["json"])["json"])
    except ValueError as e:
        return None, [f"answer is not one parseable ```json block: {e}"]
    if not isinstance(got, list) or not all(isinstance(b, dict) for b in got):
        return None, ["the JSON is not an array of brief objects"]
    if len(got) != N:
        return None, [f"{len(got)} briefs, not {N}"]
    return got, []


def _ask(client, user, purpose, out, name):
    """One Opus call; its answer is saved as <out>/<name>.answer.txt at once, so nothing that
    fails later can lose a paid answer."""
    text = client.call(system=run.system_block(), user=user, model=run.OPUS, max_tokens=run.MAX_TOKENS,
                       purpose=purpose, run_id=f"phase1b-slate/{out.name}")
    (out / f"{name}.answer.txt").write_text(text, encoding="utf-8")
    return text


def _checked(client, sid, briefs):
    """{1-based index: errors} for every brief, the concept check included."""
    return {i + 1: run.check_brief(b, client, f"phase1b-slate/{sid}/{i + 1}") for i, b in enumerate(briefs)}


def _first_valid(client, out, rec):
    """The slate call and at most one repair; the N briefs, or None with the errors in rec."""
    prompt = run.fill("slate", PREVIOUS="")
    text = _ask(client, prompt, "slate", out, "slate")
    for attempt in ("first", "repair"):
        briefs, errs = parse(text)
        checks = _checked(client, out.name, briefs) if briefs else {}
        rec["calls"].append({"call": attempt, "errors": errs, "checks": checks})
        bad = errs + [f"brief {i}: {e}" for i, es in checks.items() for e in es]
        if not bad:
            return briefs
        if attempt == "repair":
            return None
        prev = ("Your previous answer:\n\n" + text + "\n\nIt was refused for these errors:\n"
                + "\n".join(f"- {e}" for e in bad) + f"\n\nAnswer again with all {N} briefs, fixing every error.")
        text = _ask(client, run.fill("slate", PREVIOUS=prev), "slate-repair", out, "slate-repair")


def _retry_close(client, out, briefs, rec):
    """Write each brief that is too close to an earlier one again, once."""
    for i in range(1, len(briefs)):
        near = close_to_earlier(briefs, i)
        if near is None:
            continue
        j, d = near
        slate_json = json.dumps(briefs, indent=2)
        text = _ask(client, run.fill("brief", SLATE=slate_json, INDEX=str(i + 1), CLOSE=str(j + 1),
                                     DISTANCE=json.dumps(d), THRESHOLD=str(TOO_CLOSE)),
                    "slate-retry", out, f"retry-{i + 1}")
        retry = {"index": i + 1, "close_to": j + 1, "distance": d, "old": briefs[i]}
        try:
            new = json.loads(run.blocks(text, ["json"])["json"])
            errs = [] if isinstance(new, dict) else ["the JSON is not one brief object"]
        except ValueError as e:
            new, errs = None, [f"answer is not one parseable ```json block: {e}"]
        errs = errs or run.check_brief(new, client, f"phase1b-slate/{out.name}/{i + 1}")
        retry["new"], retry["errors"] = new, errs
        if not errs:
            briefs[i] = new
            after = close_to_earlier(briefs, i)
            retry["kept"] = "new"
            retry["still_close"] = {"close_to": after[0] + 1, "distance": after[1]} if after else None
        else:
            retry["kept"] = "old: the new brief breaks the rules"
        rec["retries"].append(retry)


def make_slate(client, sid, runs=RUNS):
    """Write and check one slate; returns the record (status "ok" or "failed"), also written
    to <runs>/<sid>/checks.json, with the briefs in slate.json when the slate is valid. Each
    Opus answer is saved as it arrives, and a valid slate before its distances are computed."""
    out = runs / sid
    if out.exists():
        raise FileExistsError(f"{out} exists: slate ids are not reused")
    out.mkdir(parents=True)
    rec = {"slate": sid, "run_id": f"phase1b-slate/{sid}", "too_close": TOO_CLOSE, "calls": [], "retries": []}
    briefs = _first_valid(client, out, rec)
    rec["status"] = "failed" if briefs is None else "ok"
    if briefs is not None:
        _write_briefs(out, briefs)
        rec["distances_first"] = matrix(briefs)
        _retry_close(client, out, briefs, rec)
        rec["distances"] = matrix(briefs)
        rec["close_pairs"] = {k: d for k, d in rec["distances"].items() if d < TOO_CLOSE}
        briefs = _write_briefs(out, briefs)
    (out / "checks.json").write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
    rec["briefs"] = briefs
    return rec


def _write_briefs(out, briefs):
    sid = out.name
    briefs = [{"id": f"{sid}-{i + 1}", "slate": sid, "index": i + 1, "run_id": f"phase1b-slate/{sid}/{i + 1}",
               **{k: v for k, v in b.items() if k not in run.RECORD_KEYS}} for i, b in enumerate(briefs)]
    (out / "slate.json").write_text(json.dumps(briefs, indent=2) + "\n", encoding="utf-8")
    return briefs


def report(rec):
    """A few lines for the terminal."""
    lines = [f"slate {rec['slate']}: {rec['status']}"]
    for c in rec["calls"]:
        bad = sum(bool(e) for e in c["checks"].values())
        what = "; ".join(c["errors"]) or f"{bad} of {len(c['checks'])} briefs refused"
        lines.append(f"  {c['call']}: {what}")
    for r in rec["retries"]:
        lines.append(f"  retry brief {r['index']} (distance {r['distance']['total']} to {r['close_to']}): "
                     f"kept {r['kept']}")
    for b in rec.get("briefs") or []:
        lines.append(f"  {b['id']}: {b['tempo_bpm']} bpm, {b['groove']}, {b['key']}, "
                     f"{len(b['sections'])} sections / {sum(s['bars'] for s in b['sections'])} bars, "
                     f"{len(b['roster'])} voices")
    if rec.get("close_pairs") is not None:
        lines.append(f"  pairs under {TOO_CLOSE}: {rec['close_pairs'] or 'none'}")
    return "\n".join(lines) + "\n"

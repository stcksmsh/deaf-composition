"""Phase 1b critic loop (docs/composer.md, docs/intent.md): one track from a slate brief,
revised against the critic's measurements of its own intent table.

    python -m composer.run loop <slate> <i>                    # runs/phase1b-dry/<slate>/<i>/
    python -m composer.run rerender-loop <slate> <i> <round>   # render a round again, compare sha256

Round 0: Sonnet writes the patch, the cue score, an intent table and a mix spec. The intent
table is then frozen: rounds 1..3 change the patch, the cue score and the mix spec only, and
every round's gaps are measured against round 0's intent, so a gap closes only when the
music moves toward its target. An intent table in a revision is ignored (recorded when it
differs). Each round is built, rendered, mixed, gated and scored with the stems. Rounds 1..3
revise from the previous answer, the full report, the gap list and the last revision's diff.
A round that fails to parse, check or pass the gate gets one Haiku repair. Stops: (a) the
composer says done and every gap is within tolerance; (b) 3 revisions have run; (c) a round
reduces neither the gap count nor the total gap (or fails after its repair), and the
previous round is kept; the track's ledger spend would pass CAP_USD (cap); or a revision's
API call fails (failed), and the previous round is kept.
"""
import difflib
import json
import math
import random
import re
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from composer import export, intent, run
from composer.gate import read_wav
from composer.llm import BudgetExceeded, CallFailed
from composer.pricing import worst_case_usd

DEFAULT_NAME = "phase1b-dry"
RUNS = run.REPO / "runs" / DEFAULT_NAME
DATA = Path("/secondary/deaf-composition-data/runs") / DEFAULT_NAME
LISTEN = Path("/secondary/deaf-composition-data/listen")
SLATES = run.REPO / "runs" / "phase1b-slate"
ROUNDS = 3          # revisions after round 0
CAP_USD = 0.80      # per track, from the ledger
SEED = 1
ANSWER = ("patch", "cue", "intent", "mix")
ROW_KEYS = ("round", "outcome", "repaired", "stage", "gaps_outside", "gap_total", "done_declared", "usd",
            "mix_sha256", "intent_edit_ignored")
REVISE = ("addressing", "patch", "cue", "mix")  # the blocks a revision answers with
_DONE = re.compile(r"(?im)^status:\s*done\s*$")


class CapReached(Exception):
    """The track's next call could take its ledger spend over CAP_USD, or the phase budget."""


def loop_run_id(slate, i, name=DEFAULT_NAME):
    return f"{name}/{slate}/{i}"


def check_name(name):
    """A run name is one plain path component: it becomes a directory and a run id prefix."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or ".." in name:
        raise ValueError(f"bad run name {name!r}: letters, digits, . _ - only, no slash, no ..")
    return name


def system_block():
    """run.system_block() plus the intent and mix references, byte-identical across calls."""
    return run.system_block() + "".join(
        (run.REPO / "docs" / n).read_text(encoding="utf-8") for n in ("intent.md", "mix.md"))


def load_brief(slate, i, slates=None):
    slates = slates or SLATES
    for b in json.loads((slates / slate / "slate.json").read_text(encoding="utf-8")):
        if b["index"] == i:
            return b
    raise ValueError(f"slate {slate} has no brief {i}")


def _flat(x, path=""):
    if isinstance(x, dict):
        return {k: v for n, y in x.items() for k, v in _flat(y, f"{path}.{n}" if path else n).items()}
    if isinstance(x, list):
        return {k: v for j, y in enumerate(x) for k, v in _flat(y, f"{path}[{j}]").items()}
    return {path: x}


def intent_edit(old, new):
    """What `new` changes in the intent table `old`: one line per field, [] if nothing."""
    a, b = _flat(old), _flat(new)
    return [f"{k}: {json.dumps(a[k]) if k in a else '-'} -> {json.dumps(b[k]) if k in b else '-'}"
            for k in sorted(a.keys() | b.keys()) if k not in a or k not in b or a[k] != b[k]]


def parse_answer(text, frozen=None):
    """{patch, cue, intent (parsed), mix (dict), raw {block: text}, done, intent_edit};
    ValueError (an IntentError for the intent table) or TypeError names the problem.
    frozen: round 0's parsed answer, in a revision. A revision answers with ```addressing
    instead of ```intent and carries round 0's intent table; an intent block it writes
    anyway is ignored, and intent_edit lists what it would have changed (None if nothing)."""
    edit = None
    if frozen is None:
        raw = run.blocks(text, ANSWER)
        it = intent.parse(raw["intent"])
    else:
        raw = run.blocks(text, REVISE)
        it = frozen["intent"]
        written = [body for lang, body in run._FENCE.findall(text) if lang == "intent"]
        if written:
            try:
                edit = intent_edit(it, intent.parse(written[0])) or None
            except ValueError as e:
                edit = [f"not a valid intent table: {e}"]
        raw["intent"] = frozen["raw"]["intent"]
    try:
        over = json.loads(raw["mix"])
    except json.JSONDecodeError as e:
        raise ValueError(f"the ```mix block is not JSON: {e}") from None
    if not isinstance(over, dict):
        raise TypeError("the ```mix block must be a JSON object ({} for the default mix)")
    return {"patch": raw["patch"], "cue": raw["cue"], "intent": it, "mix": over, "raw": raw,
            "done": bool(_DONE.search(text)), "intent_edit": edit}


def answer_text(a):
    """The four files of a parsed answer as fenced blocks."""
    return "\n".join(f"```{n}\n{a['raw'][n]}```\n" for n in ANSWER)


def _sections(m):
    return [(s["name"], s["start_bar"], s["bars"]) for s in m["sections"]]


def decide(k, r, kept):
    """(rule, reason) when the loop stops after round k, else None. kept: the round kept
    before this one (None in round 0)."""
    s = r["summary"]
    if s is None:
        why = f"{r['res']['stage']}: " + "; ".join(r["res"]["errors"][:3])
        if kept is None:
            return "failed", f"round 0 failed after its repair ({why}); there is no round to keep"
        return "c", (f"round {k} failed after its repair ({why}); counted as no improvement, "
                     f"round {kept['round']} kept")
    if kept is not None:
        p = kept["summary"]
        if not (s["count"] < p["count"] or s["total"] < p["total"]):
            return "c", (f"round {k} has {s['count']} gaps outside tolerance, total {s['total']}, against "
                         f"{p['count']} and {p['total']} in round {kept['round']}: neither went down, "
                         f"round {kept['round']} kept")
    if r["answer"]["done"] and s["count"] == 0:
        return "a", f"round {k}: the composer declared done and every gap is within its tolerance"
    if k == ROUNDS:
        return "b", (f"{ROUNDS} revision rounds have run; round {k} kept with {s['count']} gaps outside "
                     f"tolerance, total {s['total']}")
    return None


def _moved(before, after, keys=None):
    """Per gap key (every key of `after` by default): whether the measured value moved toward
    the frozen target between two rounds. Both rounds are measured against round 0's intent,
    so the target is the same and the gap is the measured value's distance from it."""
    old, new = {g["key"]: g for g in before}, {g["key"]: g for g in after}
    out = []
    for key in [g["key"] for g in after] if keys is None else keys:
        if key not in old or key not in new:
            out.append({"key": key, "state": "not in both rounds' gap lists"})
            continue
        o, n = old[key], new[key]
        a, b = (math.inf if g["gap"] is None else g["gap"] for g in (o, n))
        state = (("within" if o["within"] else "now within") if n["within"] else
                 "moved toward the target" if b < a else "moved away from the target" if b > a else "did not move")
        out.append({"key": key, "target": n["intended"], "measured": [o["measured"], n["measured"]],
                    "gap": [o["gap"], n["gap"]], "state": state})
    return out


def _moved_text(moved):
    def m(v):
        return "-" if v is None else v
    return [f"- {d['key']}: {d['state']}" if "target" not in d else
            f"- {d['key']}: target {d['target']}, measured {m(d['measured'][0])} -> {m(d['measured'][1])}, "
            f"gap {m(d['gap'][0])} -> {m(d['gap'][1])}, {d['state']}" for d in moved]


def last_diff(prev, cur):
    """What the revision from round `prev` to `cur` changed and whether the gaps it named
    moved; the first revision has none."""
    if prev is None:
        return "None: this is the first revision.\n"
    diff = difflib.unified_diff(answer_text(prev["answer"]).splitlines(), answer_text(cur["answer"]).splitlines(),
                                f"round {prev['round']}", f"round {cur['round']}", lineterm="", n=1)
    named = cur["answer"]["raw"].get("addressing", "")
    keys = [g["key"] for g in cur["gaps"] if re.search(rf"(?<![\w/]){re.escape(g['key'])}(?![\w/])", named)]
    notes = sorted(set(re.findall(r"\bL[1-7]\b", named)))
    return ("Your addressing block:\n" + named + "\nDiff:\n" + "\n".join(diff)
            + "\n\nThe gaps you named:\n" + ("\n".join(_moved_text(_moved(prev["gaps"], cur["gaps"], keys)))
                                               or "- none")
            + f"\nListener notes you named: {', '.join(notes) or 'none'} (not measured as gaps).\n")


class Track:
    """One loop: the client, the brief and where its files go."""

    def __init__(self, client, brief, slate, i, runs, data, build_kw, name):
        self.client, self.brief, self.build_kw = client, brief, build_kw
        self.run_id = loop_run_id(slate, i, name)
        self.rec_dir, self.data = runs / slate / str(i), data / slate / str(i)
        self.btxt = json.dumps(brief, indent=2)
        self.system = system_block()
        self.extras = {"TOOLS": run.fill("loop-tools"), "NOTES": run.fill("loop-notes")}

    def spent(self):
        return run.ledger_costs(self.client.ledger).get(self.run_id, 0.0)

    def call(self, user, model, purpose):
        worst = worst_case_usd(model, len(json.dumps([self.system, user])) // 2 + 1, run.MAX_TOKENS)
        spent = self.spent()
        if spent + worst > CAP_USD:
            raise CapReached(f"spent ${spent:.4f} + worst case ${worst:.4f} of the next {purpose} call "
                             f"> cap ${CAP_USD:.2f}")
        try:
            return self.client.call(system=self.system, user=user, model=model, max_tokens=run.MAX_TOKENS,
                                    purpose=purpose, run_id=self.run_id, seed=SEED)
        except BudgetExceeded as e:
            raise CapReached(f"phase budget: {e}") from None

    def prompt(self, k, rounds):
        if k == 0:
            return run.fill("loop-compose", BRIEF=self.btxt, **self.extras)
        p = rounds[-1]
        s = p["summary"]
        return run.fill("loop-revise", ROUND=str(k), ROUNDS=str(ROUNDS), BRIEF=self.btxt,
                        PREVIOUS=answer_text(p["answer"]), REPORT=p["res"]["report_text"],
                        SUMMARY=f"{s['count']} gaps outside tolerance, total {s['total']}.",
                        GAPS=intent.gap_text(p["gaps"]), METRICS=json.dumps(p["metrics"]),
                        DIFF=last_diff(rounds[-2] if len(rounds) > 1 else None, p), **self.extras)

    def build(self, text, work, frozen):
        """(parsed answer or None, build result) of one answer. frozen: round 0's answer, in
        a revision."""
        try:
            a = parse_answer(text, frozen)
        except (ValueError, TypeError) as e:
            return None, {"stage": "parse", "errors": [f"answer: {e}"]}

        def check(m, _pm):
            roster = m["roster"]
            if frozen is not None:
                # a voice of the frozen intent that a revision drops from the score is not an
                # error: its gaps stay in the list, measured as absent
                it = a["intent"]
                roster = sorted(set(roster) | {v for s in it["sections"] for v in s["voices"]}
                                | {v["voice"] for v in it["voices"]})
            return intent.check(a["intent"], roster, _sections(m), max(s + n for _, s, n in _sections(m)))
        return a, run.build(a["patch"], a["cue"], work, mix_over=a["mix"], check=check, **self.build_kw)

    def round(self, k, rounds):
        """Round k: one Sonnet answer, one Haiku repair if it fails. A cap hit before the
        repair is kept in the round as `cap`."""
        before = self.spent()
        frozen = rounds[0]["answer"] if k else None
        text = self.call(self.prompt(k, rounds), run.SONNET, "loop-compose" if k == 0 else "loop-revise")
        a, res = self.build(text, self.data / f"r{k}" / "first", frozen)
        r = {"round": k, "text": text, "answer": a, "res": res, "repaired": False,
             "first": {"stage": res["stage"], "errors": res["errors"]}, "pre": None, "cap": None}
        if res["errors"]:
            r["pre"] = text
            names = REVISE if k else ANSWER
            user = run.fill("loop-repair", BRIEF=self.btxt, ERRORS="\n".join(res["errors"]), PREVIOUS=text,
                            BLOCKS=", ".join(f"```{n}" for n in names))
            try:
                text = self.call(user, run.HAIKU, "loop-repair")
                a, res = self.build(text, self.data / f"r{k}" / "repair", frozen)
                r.update(text=text, answer=a, res=res, repaired=True)
            except CapReached as e:
                r["cap"] = str(e)
        self.score(r)
        r["usd"] = round(self.spent() - before, 6)
        return r

    def score(self, r):
        res, a = r["res"], r["answer"]
        r["gaps"] = r["summary"] = r["metrics"] = None
        if not res["errors"] and res.get("features"):
            r["gaps"] = intent.gaps(a["intent"], res["features"])
            r["summary"] = intent.summary(r["gaps"])
            r["metrics"] = intent.metrics(res["features"], a["intent"])

    def save(self, r):
        d = self.rec_dir / f"r{r['round']}"
        d.mkdir(parents=True)
        if r["pre"] is not None:
            (d / "pre-repair").mkdir()
            (d / "pre-repair" / "answer.txt").write_text(r["pre"], encoding="utf-8")
        (d / "answer.txt").write_text(r["text"], encoding="utf-8")
        a, res = r["answer"], r["res"]
        if a is not None:
            for name, fn in (("patch", "track.patch"), ("cue", "track.cue"), ("intent", "intent.json"),
                             ("mix", "mix.json"), ("addressing", "addressing.txt")):
                if name in a["raw"]:
                    (d / fn).write_text(a["raw"][name], encoding="utf-8")
        _dump(d / "round.json", self.round_row(r) | {
            "first": r["first"], "final": {"stage": res["stage"], "errors": res["errors"]},
            "gate": res.get("gate"), "master": res.get("master"), "mix": res.get("mix"),
            "tolerance_flags": None if a is None else intent.tolerance_flags(a["intent"]), "cap": r["cap"],
            "metrics": r["metrics"], "intent_edit": a and a["intent_edit"], "moved": r.get("moved")})
        if r["gaps"] is not None:
            _dump(d / "gaps.json", r["gaps"])
            _dump(d / "report.json", res["report"])
            (d / "report.txt").write_text(res["report_text"], encoding="utf-8")
        spec = self.data / f"r{r['round']}" / ("repair" if r["repaired"] else "first") / "mix.spec.json"
        if a is not None and spec.exists():
            shutil.copy(spec, d / "mix.spec.json")

    @staticmethod
    def round_row(r):
        s, a = r["summary"], r["answer"]
        return {"round": r["round"], "outcome": "scored" if s else "failed", "repaired": r["repaired"],
                "stage": r["res"]["stage"], "gaps_outside": s and s["count"], "gap_total": s and s["total"],
                "done_declared": bool(a and a["done"]), "usd": r.get("usd"),
                "mix_sha256": r["res"].get("mix_sha256"), "intent_edit_ignored": bool(a and a["intent_edit"])}


def _dump(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def loop(client, brief, slate, i, *, runs=RUNS, data=DATA, name=DEFAULT_NAME, **build_kw):
    """Run the loop for one brief; write runs/<slate>/<i>/ (brief.json, record.json, r<k>/)
    and return the record. name is the run id's first part; the ledger spend that counts
    against the cap is that of <name>/<slate>/<i> only. Every round's render stays under data/<slate>/<i>/r<k>/. The new
    record is written next to the old one and replaces it when the run ends. An exception
    once round 0 is kept (a revision's CallFailed, a crash, Ctrl-C) still ends with a record
    of the rounds paid for, stop rule "failed" or "interrupted"; CallFailed then returns the
    record and anything else is raised again. An exception before that leaves the previous
    record as it was."""
    t = Track(client, brief, slate, i, runs, data, build_kw, name)
    final, t.rec_dir = t.rec_dir, t.rec_dir.with_name(t.rec_dir.name + ".new")
    if t.rec_dir.exists():  # left by a run that was killed
        shutil.rmtree(t.rec_dir)
    t.rec_dir.mkdir(parents=True)
    _dump(t.rec_dir / "brief.json", brief)
    state, err = {"k": 0, "kept": None, "rounds": []}, None
    try:
        stop = _rounds(t, state)
    except BaseException as e:
        if state["kept"] is None:
            shutil.rmtree(t.rec_dir)
            raise
        err, k, kept = e, state["k"], state["kept"]["round"]
        if isinstance(e, CallFailed):
            stop = ("failed", f"round {k}: the API call failed ({e}); round {kept} kept")
        else:
            stop = ("interrupted" if isinstance(e, KeyboardInterrupt) else "failed",
                    f"round {k} stopped by {type(e).__name__}: {e}; round {kept} kept")
    rec = _record(t, brief, slate, i, state["kept"], stop, state["rounds"])
    if final.exists():
        shutil.rmtree(final)
    t.rec_dir.rename(final)
    t.rec_dir = final
    if err is not None and not isinstance(err, CallFailed):
        raise err
    return rec


def _rounds(t, state):
    """Run the rounds, keeping state {k, kept, rounds} current; return the stop (rule, reason)."""
    rounds = state["rounds"]
    for k in range(ROUNDS + 1):
        state["k"] = k
        kept = state["kept"]
        try:
            r = t.round(k, rounds)
        except CapReached as e:
            return "cap", f"stopped before round {k}: {e}"
        r["moved"] = None if kept is None or r["gaps"] is None else _moved(kept["gaps"], r["gaps"])
        t.save(r)
        rule = decide(k, r, kept)
        if r["cap"] is not None and r["summary"] is None:
            rule = ("cap", f"stopped in round {k} before its repair: {r['cap']}")
        if rule is None or rule[0] in ("a", "b"):
            state["kept"] = r
            rounds.append(r)
        if rule is not None:  # decide always stops after round ROUNDS
            return rule


def _record(t, brief, slate, i, kept, stop, rounds):
    # a round the exception cut short has no round.json
    rows = [json.loads((d / "round.json").read_text(encoding="utf-8"))
            for d in sorted(t.rec_dir.glob("r[0-9]*")) if (d / "round.json").exists()]
    rec = {"slate": slate, "index": i, "brief": brief["id"], "run_id": t.run_id, "cap_usd": CAP_USD,
           "rounds": [{k: row[k] for k in ROW_KEYS} for row in rows],
           "stop": {"rule": stop[0], "reason": stop[1]}, "kept_round": kept and kept["round"],
           "tolerance_flags": kept and intent.tolerance_flags(kept["answer"]["intent"]),
           "metrics": {"round0": rows[0]["metrics"] if rows else None, "kept": kept and kept["metrics"]},
           "moved_since_round0": _moved(rounds[0]["gaps"], kept["gaps"]) if kept and kept["round"] else None,
           "spend_usd": round(t.spent(), 6)}
    _dump(t.rec_dir / "record.json", rec)
    return rec


def rerender(slate, i, k, *, runs=RUNS, data=DATA, **build_kw):
    """Render round k's committed files again; store {sha256, match} in its round.json and
    return it."""
    d = runs / slate / str(i) / f"r{k}"
    row = json.loads((d / "round.json").read_text(encoding="utf-8"))
    if not row.get("mix_sha256"):
        raise ValueError(f"{slate}/{i} round {k} has no gate-passing render to compare")
    res = run.build((d / "track.patch").read_text(encoding="utf-8"), (d / "track.cue").read_text(encoding="utf-8"),
                    data / "rerender" / slate / str(i) / f"r{k}", critic=None,
                    mix_over=json.loads((d / "mix.json").read_text(encoding="utf-8")), **build_kw)
    got = res.get("mix_sha256")
    row["rerender"] = {"sha256": got, "match": got == row["mix_sha256"]}
    _dump(d / "round.json", row)
    Path(res["mix"]).unlink(missing_ok=True)
    return row["rerender"]


def loop_all(client, slate, *, jobs, slates=None, **kw):
    """Every brief of the slate through loop() on `jobs` threads; kw is loop()'s (name, runs,
    data, build settings). Each track has its own run id and so its own cap. Once a track
    stops on the phase budget the tracks not yet started are skipped. Returns
    [(index, record or None, exception or None)] in slate order; both None: skipped."""
    slates = slates or SLATES
    indices = sorted(b["index"] for b in json.loads((slates / slate / "slate.json").read_text(encoding="utf-8")))
    broke = threading.Event()

    def one(i):
        if broke.is_set():
            return None
        rec = loop(client, load_brief(slate, i, slates), slate, i, **kw)
        if "phase budget" in rec["stop"]["reason"]:
            broke.set()
        return rec
    with ThreadPoolExecutor(jobs) as ex:  # a future keeps its track's exception; the others run on
        futures = [(i, ex.submit(one, i)) for i in indices]
    return [(i, None if f.exception() else f.result(), f.exception()) for i, f in futures]


def _kept_wav(data, rec, k):
    row = next(r for r in rec["rounds"] if r["round"] == k)
    return data / rec["slate"] / str(rec["index"]) / f"r{k}" / ("repair" if row["repaired"] else "first") / "mix.wav"


def _mp3(wav, out, gain_db=0.0):
    af = ["-af", f"volume={gain_db:.4f}dB"] if gain_db else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(wav), *af, "-b:a", "320k", str(out)], check=True)


def listen(name, *, runs=None, data=None, out=None):
    """Blind pairs of the run's tracks into out (default LISTEN/<name>/): <i>-a.mp3 and <i>-b.mp3
    are round 0 and the kept round in a random order, level-matched to the quieter by plain
    gain (<i>-only.mp3 when round 0 is kept), finals/<i>.mp3 the kept round as mastered, and
    key.json the order. Returns ([file names], [failed track names])."""
    runs, data = runs or RUNS.with_name(name), data or DATA.with_name(name)
    out = out or LISTEN / name
    recs = sorted((json.loads(p.read_text(encoding="utf-8")) for p in runs.glob("*/*/record.json")),
                  key=lambda r: r["index"])
    if len({r["index"] for r in recs}) < len(recs):
        raise ValueError(f"{runs}: two slates share a track index")
    (out / "finals").mkdir(parents=True, exist_ok=True)
    key, files, failed = {}, [], []
    for rec in recs:
        i, k = rec["index"], rec["kept_round"]
        if k is None:
            failed.append(f"{rec['slate']}/{i}")
            continue
        final = _kept_wav(data, rec, k)
        _mp3(final, out / "finals" / f"{i}.mp3")
        files.append(f"finals/{i}.mp3")
        if k == 0:
            _mp3(final, out / f"{i}-only.mp3")
            key[str(i)] = {"only": "r0", "note": "the kept round is round 0: no pair"}
            files.append(f"{i}-only.mp3")
            continue
        wavs = {"r0": _kept_wav(data, rec, 0), "final": final}
        lufs = {w: export.integrated_lufs(*read_wav(p)) for w, p in wavs.items()}
        order = ["r0", "final"]
        random.Random(f"listen/{name}/{i}").shuffle(order)
        key[str(i)] = dict(zip("ab", order, strict=True)) | {"final_round": k}
        for tag, label in zip("ab", order, strict=True):
            _mp3(wavs[label], out / f"{i}-{tag}.mp3", min(lufs.values()) - lufs[label])
            files.append(f"{i}-{tag}.mp3")
    _dump(out / "key.json", key)
    return files, failed


def line(rec):
    rows = ", ".join(f"r{r['round']} {r['gaps_outside']}/{r['gap_total']}" for r in rec["rounds"])
    return (f"{rec['brief']}: stop ({rec['stop']['rule']}) {rec['stop']['reason']}; kept round {rec['kept_round']}; "
            f"rounds (outside/total): {rows}; spend ${rec['spend_usd']:.4f}")

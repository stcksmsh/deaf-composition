"""Phase 1b critic loop (docs/composer.md, docs/intent.md): one track from a slate brief,
revised against the critic's measurements of its own intent table.

    python -m composer.run loop <slate> <i>                    # runs/phase1b-dry/<slate>/<i>/
    python -m composer.run rerender-loop <slate> <i> <round>   # render a round again, compare sha256

Round 0: Sonnet writes the patch, the cue score, an intent table and a mix spec. Each round
is built, rendered, mixed, gated and scored with the stems; the gaps between the intent and
the critic's features are the signal. Rounds 1..3 revise from the previous answer, the full
report, the gap list and the last revision's diff. A round that fails to parse, check or
pass the gate gets one Haiku repair. Stops: (a) the composer says done and every gap is
within tolerance; (b) 3 revisions have run; (c) a round reduces neither the gap count nor
the total gap (or fails after its repair), and the previous round is kept; or the track's
ledger spend would pass CAP_USD.
"""
import difflib
import json
import re
import shutil
from pathlib import Path

from composer import intent, run
from composer.llm import BudgetExceeded
from composer.pricing import worst_case_usd

RUNS = run.REPO / "runs" / "phase1b-dry"
DATA = Path("/secondary/deaf-composition-data/runs/phase1b-dry")
SLATES = run.REPO / "runs" / "phase1b-slate"
ROUNDS = 3          # revisions after round 0
CAP_USD = 0.80      # per track, from the ledger
SEED = 1
ANSWER = ("patch", "cue", "intent", "mix")
ROW_KEYS = ("round", "outcome", "repaired", "stage", "gaps_outside", "gap_total", "done_declared", "usd",
            "mix_sha256")
_DONE = re.compile(r"(?im)^status:\s*done\s*$")


class CapReached(Exception):
    """The track's next call could take its ledger spend over CAP_USD, or the phase budget."""


def loop_run_id(slate, i):
    return f"phase1b-dry/{slate}/{i}"


def system_block():
    """run.system_block() plus the intent and mix references, byte-identical across calls."""
    return run.system_block() + "".join(
        (run.REPO / "docs" / n).read_text(encoding="utf-8") for n in ("intent.md", "mix.md"))


def load_brief(slate, i, slates=SLATES):
    for b in json.loads((slates / slate / "slate.json").read_text(encoding="utf-8")):
        if b["index"] == i:
            return b
    raise ValueError(f"slate {slate} has no brief {i}")


def parse_answer(text, revision):
    """{patch, cue, intent (parsed), mix (dict), raw {block: text}, done}; ValueError (an
    IntentError for the intent table) or TypeError names the problem. A revision also needs ```addressing."""
    raw = run.blocks(text, (["addressing"] if revision else []) + list(ANSWER))
    it = intent.parse(raw["intent"])
    try:
        over = json.loads(raw["mix"])
    except json.JSONDecodeError as e:
        raise ValueError(f"the ```mix block is not JSON: {e}") from None
    if not isinstance(over, dict):
        raise TypeError("the ```mix block must be a JSON object ({} for the default mix)")
    return {"patch": raw["patch"], "cue": raw["cue"], "intent": it, "mix": over, "raw": raw,
            "done": bool(_DONE.search(text))}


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


def _moved(before, after, keys):
    lines = []
    old, new = {g["key"]: g for g in before}, {g["key"]: g for g in after}
    for key in keys:
        if key not in old or key not in new:
            lines.append(f"- {key}: not in both rounds' gap lists")
            continue
        a, b = intent.excess(old[key]), intent.excess(new[key])
        state = "now within" if new[key]["within"] else ("moved closer" if b < a else
                                                         "moved away" if b > a else "did not move")
        lines.append(f"- {key}: gap {old[key]['gap']} -> {new[key]['gap']}, {state}")
    return lines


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
            + "\n\nThe gaps you named:\n" + ("\n".join(_moved(prev["gaps"], cur["gaps"], keys)) or "- none")
            + f"\nListener notes you named: {', '.join(notes) or 'none'} (not measured as gaps).\n")


class Track:
    """One loop: the client, the brief and where its files go."""

    def __init__(self, client, brief, slate, i, runs, data, build_kw):
        self.client, self.brief, self.build_kw = client, brief, build_kw
        self.run_id = loop_run_id(slate, i)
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

    def build(self, text, k, work):
        """(parsed answer or None, build result) of one answer."""
        try:
            a = parse_answer(text, k > 0)
        except (ValueError, TypeError) as e:
            return None, {"stage": "parse", "errors": [f"answer: {e}"]}
        res = run.build(a["patch"], a["cue"], work, mix_over=a["mix"], **self.build_kw,
                        check=lambda m, _pm: intent.check(a["intent"], m["roster"], _sections(m),
                                                          max(s + n for _, s, n in _sections(m))))
        return a, res

    def round(self, k, rounds):
        """Round k: one Sonnet answer, one Haiku repair if it fails. A cap hit before the
        repair is kept in the round as `cap`."""
        before = self.spent()
        text = self.call(self.prompt(k, rounds), run.SONNET, "loop-compose" if k == 0 else "loop-revise")
        a, res = self.build(text, k, self.data / f"r{k}" / "first")
        r = {"round": k, "text": text, "answer": a, "res": res, "repaired": False,
             "first": {"stage": res["stage"], "errors": res["errors"]}, "pre": None, "cap": None}
        if res["errors"]:
            r["pre"] = text
            names = (["addressing"] if k else []) + list(ANSWER)
            user = run.fill("loop-repair", BRIEF=self.btxt, ERRORS="\n".join(res["errors"]), PREVIOUS=text,
                            BLOCKS=", ".join(f"```{n}" for n in names))
            try:
                text = self.call(user, run.HAIKU, "loop-repair")
                a, res = self.build(text, k, self.data / f"r{k}" / "repair")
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
            "metrics": r["metrics"]})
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
                "mix_sha256": r["res"].get("mix_sha256")}


def _dump(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def loop(client, brief, slate, i, *, runs=RUNS, data=DATA, **build_kw):
    """Run the loop for one brief; write runs/<slate>/<i>/ (brief.json, record.json, r<k>/)
    and return the record. Every round's render stays under data/<slate>/<i>/r<k>/."""
    t = Track(client, brief, slate, i, runs, data, build_kw)
    if t.rec_dir.exists():
        shutil.rmtree(t.rec_dir)
    t.rec_dir.mkdir(parents=True)
    _dump(t.rec_dir / "brief.json", brief)
    rounds, kept, stop = [], None, None
    for k in range(ROUNDS + 1):
        try:
            r = t.round(k, rounds)
        except CapReached as e:
            stop = ("cap", f"stopped before round {k}: {e}")
            break
        t.save(r)
        rule = decide(k, r, kept)
        if r["cap"] is not None and r["summary"] is None:
            rule = ("cap", f"stopped in round {k} before its repair: {r['cap']}")
        if rule is None or rule[0] in ("a", "b"):
            kept = r
            rounds.append(r)
        if rule is not None:
            stop = rule
            break
    return _record(t, brief, slate, i, kept, stop)


def _record(t, brief, slate, i, kept, stop):
    rows = [json.loads((t.rec_dir / d.name / "round.json").read_text(encoding="utf-8"))
            for d in sorted(t.rec_dir.glob("r[0-9]*"))]
    rec = {"slate": slate, "index": i, "brief": brief["id"], "run_id": t.run_id, "cap_usd": CAP_USD,
           "rounds": [{k: row[k] for k in ROW_KEYS} for row in rows],
           "stop": {"rule": stop[0], "reason": stop[1]}, "kept_round": kept and kept["round"],
           "tolerance_flags": kept and intent.tolerance_flags(kept["answer"]["intent"]),
           "metrics": {"round0": rows[0]["metrics"] if rows else None, "kept": kept and kept["metrics"]},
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


def line(rec):
    rows = ", ".join(f"r{r['round']} {r['gaps_outside']}/{r['gap_total']}" for r in rec["rounds"])
    return (f"{rec['brief']}: stop ({rec['stop']['rule']}) {rec['stop']['reason']}; kept round {rec['kept_round']}; "
            f"rounds (outside/total): {rows}; spend ${rec['spend_usd']:.4f}")

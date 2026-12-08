"""The intent table: what the composer says its track does, in quantities the critic measures.

The composer writes it as JSON in an ```intent block next to its patch and cue score
(docs/intent.md). `parse` and `check` read it; `gaps` compares it with the critic's features
(critic-features/1, with stems) and is deterministic: the same intent and features give the
same gap list. `metrics` gives the informational per-track numbers, which are not the loop
signal. Nothing here judges a musical choice: the composer sets every target and tolerance.
"""
import json
import math

BANDS = ("sub", "low", "lowmid", "mid", "high", "air")
PAYOFF_BARS = 8   # the payoff compares the 8 bars from its bar with the 8 bars before
GRID_BARS = 8     # the phrase grid the alignment metric counts against
EVOLUTION_BARS = 16
MISSING_UNITS = 4  # a quantity the critic could not measure counts as this many scale units

# quantity: (unit, scale, wide). scale: the size of one unit of gap in the total gap, so
# quantities in bars, LU and dB add up; wide: a tolerance above this is flagged in the
# record as absurdly wide (allowed, but shown to the owner). A tolerance of 0 is flagged too.
QUANTITIES = {
    "plays": ("bars", 4, 8),
    "loudness_lu": ("LU", 1, 6),
    "density": ("onsets per bar", 2, 8),
    "emphasis_db": ("dB", 3, 20),
    "enter_bar": ("bars", 4, 8),
    "exit_bar": ("bars", 4, 8),
    "rise_bars": ("bars", 1, 8),
    "fall_bars": ("bars", 1, 8),
    "payoff_lu": ("LU", 1, 6),
    "payoff_density": ("onsets per bar", 2, 8),
    "payoff_band_db": ("dB", 3, 20),
}

# Every field the composer may write, with the measured feature it is compared against
# (paths in critic-features/1) and the quantity whose tolerance applies. docs/intent.md
# shows the same table; a field with no measured counterpart is not allowed.
FIELDS = {
    "sections[].name": ("mix.sections[].name", None),
    "sections[].voices": ("stems.entries[voice][].on_bar/off_bar: bars sounding inside the section", "plays"),
    "sections[].loudness_lu": ("mix.sections[].lufs - mix.track.lufs", "loudness_lu"),
    "sections[].density": ("mix.sections[].onsets_per_bar", "density"),
    "sections[].emphasis": ("mix.sections[].bands_db: loudest band - this band, dB", "emphasis_db"),
    "voices[].voice": ("stems.voices", None),
    "voices[].runs[].enter": ("stems.entries[voice][].on_bar", "enter_bar"),
    "voices[].runs[].exit": ("stems.entries[voice][].off_bar", "exit_bar"),
    "voices[].runs[].rise_bars": ("stems.entries[voice][].rise_bars", "rise_bars"),
    "voices[].runs[].fall_bars": ("stems.entries[voice][].fall_bars", "fall_bars"),
    "payoff.bar": ("mix.blocks[].bar", None),
    "payoff.loudness_lu": ("mix.blocks[].lufs: 8 bars from the payoff - the 8 bars before", "payoff_lu"),
    "payoff.density": ("mix.blocks[].onsets_per_bar: the same two spans", "payoff_density"),
    "payoff.band": ("mix.blocks[].bands_db: the band the payoff changes", None),
    "payoff.band_db": ("mix.blocks[].bands_db[band]: the same two spans", "payoff_band_db"),
    "tolerance.<quantity>": ("the quantity's gap", None),
}
TOP_KEYS = {"sections", "voices", "payoff", "tolerance"}
SECTION_KEYS = {"name", "voices", "loudness_lu", "density", "emphasis"}
RUN_KEYS = {"enter", "exit", "rise_bars", "fall_bars"}
PAYOFF_KEYS = {"bar", "loudness_lu", "density", "band", "band_db"}


class IntentError(ValueError):
    pass


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _keys(d, allowed, required, where):
    if not isinstance(d, dict):
        raise IntentError(f"{where} must be an object")
    extra = sorted(set(d) - allowed)
    if extra:
        raise IntentError(f"{where}: unknown fields {extra}; allowed {sorted(allowed)}")
    missing = sorted(required - set(d))
    if missing:
        raise IntentError(f"{where}: missing {missing}")


def _section(s, w):
    _keys(s, SECTION_KEYS, {"name", "voices"}, w)
    if not isinstance(s["name"], str):
        raise IntentError(f"{w}.name must be a section name")
    if not isinstance(s["voices"], list) or not all(isinstance(v, str) for v in s["voices"]):
        raise IntentError(f"{w}.voices must be a list of voice names")
    for k in ("loudness_lu", "density"):
        if k in s and not _num(s[k]):
            raise IntentError(f"{w}.{k} must be a number")
    if s.get("density", 0) < 0:
        raise IntentError(f"{w}.density must be at least 0")
    if "emphasis" in s and s["emphasis"] not in BANDS:
        raise IntentError(f"{w}.emphasis must be one of {BANDS}")


def _voice(v, w):
    _keys(v, {"voice", "runs"}, {"voice", "runs"}, w)
    if not isinstance(v["voice"], str) or not isinstance(v["runs"], list) or not v["runs"]:
        raise IntentError(f"{w} needs a voice name and a non-empty list of runs")
    for j, r in enumerate(v["runs"]):
        wr = f"{w}.runs[{j}]"
        _keys(r, RUN_KEYS, {"enter", "exit"}, wr)
        for k in sorted(RUN_KEYS & set(r)):
            if not _num(r[k]) or r[k] < 0:
                raise IntentError(f"{wr}.{k} must be a number of bars, at least 0")
        if r["exit"] <= r["enter"]:
            raise IntentError(f"{wr}: exit {r['exit']} must be after enter {r['enter']}")


def _payoff(p):
    _keys(p, PAYOFF_KEYS, {"bar"}, "intent.payoff")
    if not isinstance(p["bar"], int) or isinstance(p["bar"], bool) or p["bar"] % 4:
        raise IntentError("intent.payoff.bar must be a whole bar on the 4-bar grid")
    for k in ("loudness_lu", "density", "band_db"):
        if k in p and not _num(p[k]):
            raise IntentError(f"intent.payoff.{k} must be a number")
    if ("band" in p) != ("band_db" in p):
        raise IntentError("intent.payoff: band and band_db go together")
    if "band" in p and p["band"] not in BANDS:
        raise IntentError(f"intent.payoff.band must be one of {BANDS}")


def parse(text):
    """The intent dict from the ```intent block's JSON; IntentError for anything that does
    not have the documented shape. Roster and sections are checked by `check`."""
    try:
        it = json.loads(text)
    except json.JSONDecodeError as e:
        raise IntentError(f"intent: not JSON: {e}") from None
    _keys(it, TOP_KEYS, TOP_KEYS, "intent")
    if not isinstance(it["sections"], list) or not it["sections"]:
        raise IntentError("intent.sections must be a non-empty list")
    for i, s in enumerate(it["sections"]):
        _section(s, f"intent.sections[{i}]")
    if not isinstance(it["voices"], list):
        raise IntentError("intent.voices must be a list")
    for i, v in enumerate(it["voices"]):
        _voice(v, f"intent.voices[{i}]")
    _payoff(it["payoff"])
    _keys(it["tolerance"], set(QUANTITIES), set(QUANTITIES), "intent.tolerance")
    for k, v in it["tolerance"].items():
        if not _num(v) or v < 0:
            raise IntentError(f"intent.tolerance.{k} must be a number, at least 0")
    return it


def check(it, roster, sections, total_bars):
    """Errors of a parsed intent against the score: [] if usable. sections: [(name, start,
    bars)] in order."""
    errs = []
    names = [s[0] for s in sections]
    got = [s["name"] for s in it["sections"]]
    if got != names:
        errs.append(f"intent.sections must name the score's sections in order: {names}, not {got}")
    for i, s in enumerate(it["sections"]):
        bad = sorted(set(s["voices"]) - set(roster))
        if bad:
            errs.append(f"intent.sections[{i}].voices: {bad} not in the roster {roster}")
    seen = [v["voice"] for v in it["voices"]]
    bad = sorted(set(seen) - set(roster))
    if bad:
        errs.append(f"intent.voices: {bad} not in the roster {roster}")
    if len(set(seen)) != len(seen):
        errs.append("intent.voices: a voice is listed more than once")
    errs += [f"intent.voices {v['voice']}: exit {r['exit']} is past the last bar ({total_bars})"
             for v in it["voices"] for r in v["runs"] if r["exit"] > total_bars]
    bar = it["payoff"]["bar"]
    if not PAYOFF_BARS <= bar <= total_bars - PAYOFF_BARS:
        errs.append(f"intent.payoff.bar {bar} needs {PAYOFF_BARS} bars before and after it "
                    f"(bars {PAYOFF_BARS}..{total_bars - PAYOFF_BARS})")
    return errs


def tolerance_flags(it):
    """[{quantity, tolerance, why}] for tolerances of 0 or wider than QUANTITIES says."""
    out = []
    for q, (unit, _, wide) in QUANTITIES.items():
        t = it["tolerance"][q]
        if t == 0:
            out.append({"quantity": q, "tolerance": t, "why": "zero: only an exact match is within"})
        elif t > wide:
            out.append({"quantity": q, "tolerance": t, "why": f"wide: over {wide} {unit}"})
    return out


def _power_mean(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return 10 * math.log10(sum(10 ** (v / 10) for v in vals) / len(vals))


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _span(f, b0, b1, pick):
    """`pick` over the 4-bar blocks inside [b0, b1)."""
    return [pick(b) for b in f["mix"]["blocks"] if b0 <= b["bar"] < b1]


def _delta(x, y):
    return None if x is None or y is None else round(y - x, 2)


def payoff_delta(f, bar, band=None):
    """{loudness_lu, density, <band>_db}: the PAYOFF_BARS from `bar` against those before.
    Loudness and band levels are power means of the 4-bar blocks; every band without `band`."""
    a, b = (bar - PAYOFF_BARS, bar), (bar, bar + PAYOFF_BARS)
    out = {"loudness_lu": _delta(_power_mean(_span(f, *a, lambda r: r["lufs"])),
                                 _power_mean(_span(f, *b, lambda r: r["lufs"]))),
           "density": _delta(_mean(_span(f, *a, lambda r: r["onsets_per_bar"])),
                             _mean(_span(f, *b, lambda r: r["onsets_per_bar"])))}
    for bn in ([band] if band else BANDS):
        out[f"{bn}_db"] = _delta(_power_mean(_span(f, *a, lambda r, bn=bn: r["bands_db"][bn])),
                                 _power_mean(_span(f, *b, lambda r, bn=bn: r["bands_db"][bn])))
    return out


def _bars_on(runs, s0, s1):
    return sum(max(0, min(r["off_bar"], s1) - max(r["on_bar"], s0)) for r in runs)


def _nearest(runs, key, target):
    return min(runs, key=lambda r: (abs(r[key] - target), r[key])) if runs else None


def _diff(a, b):
    return None if a is None or b is None else abs(a - b)


class _Gaps:
    """Collects the gaps of one intent against one features dict."""

    def __init__(self, it, f):
        self.it, self.f, self.tol, self.out = it, f, it["tolerance"], []
        self.secs = {s["name"]: s for s in f["mix"]["sections"]}
        stems = f.get("stems")
        self.entries = stems["entries"] if stems else {}
        # with stems measured, a voice with no runs is measured as absent, not unmeasurable
        self.measured = bool(stems)

    def add(self, key, section, voice, q, intended, measured, gap):
        within = gap is not None and gap <= self.tol[q] + 1e-9
        self.out.append({"key": key, "section": section, "voice": voice, "quantity": q, "intended": intended,
                         "measured": measured, "tolerance": self.tol[q],
                         "gap": None if gap is None else round(gap, 2), "within": within})

    def section_at(self, bar):
        secs = self.f["mix"]["sections"]
        return next((s["name"] for s in secs if s["start_bar"] <= bar < s["start_bar"] + s["bars"]),
                    secs[-1]["name"] if secs else None)

    def section(self, s, voices):
        m = self.secs.get(s["name"], {})
        s0, n = m.get("start_bar", 0), m.get("bars", 0)
        for v in voices:
            want = n if v in s["voices"] else 0
            got = _bars_on(self.entries.get(v, []), s0, s0 + n) if self.measured else None
            if want or got:
                self.add(f"{s['name']}/{v}/plays", s["name"], v, "plays", want, got, _diff(want, got))
        track = self.f["mix"]["track"]["lufs"]
        if "loudness_lu" in s:
            got = None if m.get("lufs") is None or track is None else round(m["lufs"] - track, 2)
            self.add(f"{s['name']}/loudness_lu", s["name"], None, "loudness_lu", s["loudness_lu"], got,
                     _diff(s["loudness_lu"], got))
        if "density" in s:
            got = m.get("onsets_per_bar")
            self.add(f"{s['name']}/density", s["name"], None, "density", s["density"], got,
                     _diff(s["density"], got))
        if "emphasis" in s:
            bands = m.get("bands_db")
            top = max(BANDS, key=lambda b: bands[b]) if bands else None
            self.add(f"{s['name']}/emphasis", s["name"], None, "emphasis_db", s["emphasis"], top,
                     None if top is None else bands[top] - bands[s["emphasis"]])

    def run(self, name, j, r):
        have = self.entries.get(name, [])
        on = _nearest(have, "on_bar", r["enter"])
        # the exit is read from the measured run that overlaps the intended run and ends
        # nearest its exit, so a voice that drops out for a bar mid-run still has its end
        overlap = [x for x in have if x["on_bar"] < r["exit"] and x["off_bar"] > r["enter"]]
        off = _nearest(overlap or have, "off_bar", r["exit"])
        at_in, at_out = self.section_at(r["enter"]), self.section_at(r["exit"] - 1)
        for q, m, field, want, where in (("enter_bar", on, "on_bar", r["enter"], at_in),
                                         ("exit_bar", off, "off_bar", r["exit"], at_out),
                                         ("rise_bars", on, "rise_bars", r.get("rise_bars"), at_in),
                                         ("fall_bars", off, "fall_bars", r.get("fall_bars"), at_out)):
            if want is not None:
                got = None if m is None else m[field]
                gap = _diff(want, got)
                if m is None and self.measured:
                    # an absent voice scores the largest gap any run inside the track could
                    # have, so removing a voice never closes a gap
                    bars = self.f["mix"]["track"]["bars"]
                    gap = max(want, bars - want)
                self.add(f"{name}/run{j + 1}/{q}", where, name, q, want, got, gap)

    def payoff(self):
        p = self.it["payoff"]
        d = payoff_delta(self.f, p["bar"], p.get("band"))
        where = self.section_at(p["bar"])
        for field, q in (("loudness_lu", "payoff_lu"), ("density", "payoff_density")):
            if field in p:
                self.add(f"payoff/{field}", where, None, q, p[field], d[field], _diff(p[field], d[field]))
        if "band" in p:
            got = d[f"{p['band']}_db"]
            self.add(f"payoff/{p['band']}_db", where, None, "payoff_band_db", p["band_db"], got,
                     _diff(p["band_db"], got))


def gaps(it, f):
    """Every intended quantity against what the critic measured, in a fixed order: per
    section (bars played per voice, loudness, density, emphasis), per voice run (enter, exit,
    rise, fall), then the payoff. Each gap: key (stable across rounds), section, voice,
    quantity, intended, measured, tolerance, gap (|intended - measured|, None if not
    measurable) and within."""
    g = _Gaps(it, f)
    voices = sorted({v for s in it["sections"] for v in s["voices"]} | set(g.entries))
    for s in it["sections"]:
        g.section(s, voices)
    for v in it["voices"]:
        for j, r in enumerate(v["runs"]):
            g.run(v["voice"], j, r)
    g.payoff()
    return g.out


def excess(g):
    """A gap outside its tolerance in scale units of its quantity (0 when within)."""
    if g["within"]:
        return 0.0
    if g["gap"] is None:
        return float(MISSING_UNITS)
    return (g["gap"] - g["tolerance"]) / QUANTITIES[g["quantity"]][1]


def summary(gs):
    """{count, total}: gaps outside tolerance, and their summed excess in scale units."""
    out = [g for g in gs if not g["within"]]
    return {"count": len(out), "total": round(sum(excess(g) for g in out), 3)}


def gap_text(gs):
    """One line per gap, outside-tolerance first (largest excess first), as the composer reads them."""
    lines = []
    for g in sorted(gs, key=lambda g: (g["within"], -excess(g))):
        unit = QUANTITIES[g["quantity"]][0]
        gap = "not measurable" if g["gap"] is None else f"gap {g['gap']:g} {unit}"
        lines.append(f"- {'within' if g['within'] else 'OUTSIDE'} {g['key']}: intended {g['intended']}, "
                     f"measured {'-' if g['measured'] is None else g['measured']}, {gap}, "
                     f"tolerance {g['tolerance']:g}")
    return "\n".join(lines) + "\n"


def _round_mean(vals, nd):
    m = _mean(vals)
    return None if m is None else round(m, nd)


def _kick(stems):
    """{voice: mean duck_db and low_vs_kick_db over the sections where it sounds}."""
    acc = {}
    for s in stems.get("sections") or []:
        for v, d in (s.get("kick_ducking") or {}).items():
            for k in ("duck_db", "low_vs_kick_db"):
                acc.setdefault(v, {"duck_db": [], "low_vs_kick_db": []})[k].append(d[k])
    return {v: {k: _round_mean(x, 1) for k, x in d.items()} for v, d in sorted(acc.items())}


def metrics(f, it=None):
    """The informational per-track numbers (docs/intent.md): not the loop signal."""
    stems = f.get("stems") or {}
    entries = stems.get("entries") or {}
    bars = f["mix"]["track"]["bars"]
    runs = [(v, r) for v, rs in sorted(entries.items()) for r in rs]
    starts = sorted((r["on_bar"], v) for v, r in runs)
    events = [r["on_bar"] for _, r in runs] + [r["off_bar"] for _, r in runs if r["off_bar"] < bars]
    on_grid = sum(e % GRID_BARS == 0 for e in events)
    change = f["mix"].get("change") or []
    evo = [{"bar": b0, "change_db": _round_mean([c["change_db"] for c in change
                                                 if b0 <= c["bar"] < b0 + EVOLUTION_BARS], 2)}
           for b0 in range(0, bars, EVOLUTION_BARS)]
    return {"sharpness": {v: [{"on": r["on_bar"], "off": r["off_bar"], "rise": r["rise_bars"],
                               "fall": r["fall_bars"]} for r in rs] for v, rs in sorted(entries.items())},
            "entry_spacing": [{"bar": b, "voice": v, "after": b - starts[i - 1][0]}
                              for i, (b, v) in enumerate(starts) if i],
            "grid8": {"events": len(events), "on_grid": on_grid,
                      "share": round(on_grid / len(events), 2) if events else None},
            "payoff": None if it is None else {"bar": it["payoff"]["bar"], **payoff_delta(f, it["payoff"]["bar"])},
            "evolution": evo, "evolution_mean_db": _round_mean([e["change_db"] for e in evo], 2),
            "kick": {"voice": stems.get("kick"), "per_voice": _kick(stems)}}

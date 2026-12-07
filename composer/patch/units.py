"""Musical units to kabl's raw parameter values, and back for the catalogue."""
import math
import re

NUMBER = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))([A-Za-z%]*|:1)")
NOTE = re.compile(r"([A-G])([#b]?)(-?\d)")
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
# Named choices of stepped params, by (module kind, param).
CHOICES = {
    ("osc.va", "waveform"): ["sine", "triangle", "saw", "square"],
}


class UnitError(ValueError):
    pass


def note_hz(text):
    """'A4' -> 440.0, 'C#3' -> 138.59..., None when `text` is not a note name."""
    m = NOTE.fullmatch(text)
    if not m:
        return None
    letter, acc, octave = m.groups()
    midi = 12 * (int(octave) + 1) + SEMITONE[letter] + {"#": 1, "b": -1, "": 0}[acc]
    return 440.0 * 2.0 ** ((midi - 69) / 12)


# Accepted suffixes per kabl unit, with the factor to the kabl unit.
SUFFIXES = {
    "Hz": {"Hz": 1.0, "kHz": 1000.0},
    "ms": {"ms": 1.0, "s": 1000.0},
    "s": {"s": 1.0, "ms": 0.001},
    "dB": {"dB": 1.0},
    "st": {"st": 1.0},
    "ct": {"ct": 1.0},
    "%": {"%": 1.0},
    "bpm": {"": 1.0},
    "steps": {"": 1.0},
    ":1": {"": 1.0, ":1": 1.0},
    "x": {"": 1.0, "x": 1.0},
}


def expected(unit, lo, hi):
    """The suffixes a value for this unit may carry, for error messages."""
    if unit == "":
        return "a plain number" + (" or a %" if lo >= -1 and hi <= 1 else "")
    names = [s or "a plain number" for s in SUFFIXES.get(unit, {unit: 1.0})]
    if unit == "Hz":
        names.append("a note name (A4)")
    return ", ".join(names)


def to_raw(text, unit, lo, hi, stepped=False, choices=None):
    """Convert DSL value `text` to the raw value of a param whose kabl unit is `unit` and whose
    range is lo..hi. Raise UnitError with a DSL-level reason; out of range is an error."""
    if choices and text in choices:
        return float(choices.index(text))
    v = note_hz(text) if unit == "Hz" else None
    if v is None:
        m = NUMBER.fullmatch(text)
        if not m:
            hint = f" (one of {', '.join(choices)})" if choices else ""
            raise UnitError(f"'{text}' is not a value{hint}; expected {expected(unit, lo, hi)}")
        num, suffix = float(m.group(1)), m.group(2)
        if unit == "":
            if suffix == "%" and lo >= -1 and hi <= 1:
                v = num / 100.0
            elif suffix == "":
                v = num
            else:
                raise UnitError(f"'{text}' has unit '{suffix}'; expected {expected(unit, lo, hi)}")
        else:
            table = SUFFIXES.get(unit, {unit: 1.0})
            if suffix not in table:
                raise UnitError(f"'{text}' needs a unit; expected {expected(unit, lo, hi)}")
            v = num * table[suffix]
    if stepped and v != int(v):
        raise UnitError(f"'{text}' must be a whole number")
    if not lo <= v <= hi:
        raise UnitError(f"{text} is out of range {show(lo, unit)}..{show(hi, unit)}")
    return float(v)


def show(v, unit):
    """A raw value written back in DSL units, shortest form."""
    if unit == "Hz" and v >= 1000:
        return f"{v / 1000:g}kHz"
    if unit in ("bpm", "steps", ":1", "x", ""):
        return f"{v:g}"
    return f"{v:g}{unit}"


def db_to_level(db):
    """-inf dB (None) -> 0.0, else the linear level."""
    return 0.0 if db is None else 10.0 ** (db / 20.0)


def to_norm(v, lo, hi, taper):
    """kabl's ParamInfo::to_norm: position along the knob travel, where modulation adds."""
    if taper == "Exponential":
        n = math.log(v / lo) / math.log(hi / lo)
    elif taper == "Cubic":
        half = (hi - lo) / 2.0
        x = (v - lo - half) / half
        n = math.copysign(abs(x) ** (1.0 / 3.0), x) / 2.0 + 0.5
    else:
        n = (v - lo) / (hi - lo)
    return min(1.0, max(0.0, n))


def scale_at(scale, t):
    lo, hi = scale["lo"], scale["hi"]
    if scale.get("curve", "linear") == "exponential":
        return lo * (hi / lo) ** t
    return lo + (hi - lo) * t


def scale_position(scale, v):
    lo, hi = scale["lo"], scale["hi"]
    if scale.get("curve", "linear") == "exponential":
        return math.log(v / lo) / math.log(hi / lo)
    return (v - lo) / (hi - lo)

"""Numeric comparator: a value as reported vs another statement or a recomputed number.

Spec: specs/ai-robotix-hackathon-o0q.3-numeric-comparator.md
"""

from __future__ import annotations

import math
import re
from typing import Literal

from pydantic import BaseModel

Op = Literal["=", "<", "<=", ">", ">="]
_EPS = 1e-12

_NUM = r"-?(?:\d+(?:\.\d+)?|\.\d+)"
_SCI = re.compile(
    rf"(?P<op><=|>=|<|>|=)?\s*"
    rf"(?:(?P<m>{_NUM})\s*(?:e(?P<e1>[-+]?\d+)|x\s*10\s*\^?\s*(?P<e2>[-+]?\d+))"
    rf"|10\s*\^\s*(?P<e3>[-+]?\d+)"
    rf"|(?P<n>{_NUM}))",
    re.I,
)
_RANGE_SEP = re.compile(r"^\s*(?:-|to|,|;)\s*", re.I)


class ParsedValue(BaseModel):
    value: float
    op: Op = "="
    tolerance: float
    percent: bool = False
    ci: tuple[float, float] | None = None
    ci_tolerance: float | None = None


class Comparison(BaseModel):
    status: Literal["match", "mismatch", "not_comparable"]
    reported: str
    observed: str
    reported_value: float | None = None
    observed_value: float | None = None
    tolerance: float | None = None
    note: str = ""


_SUPER = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def _prep(text: str) -> str:
    # flattened superscript powers of ten: "10−77" (U+2212), "10⁻⁷⁷", "< 10-77"
    t = re.sub(r"(?<![\d.])10\s*⁻\s*([⁰¹²³⁴⁵⁶⁷⁸⁹]+)",
               lambda m: "10^-" + m.group(1).translate(_SUPER), text)
    t = re.sub(r"(?<![\d.])10\s*[−⁻]\s*(\d+)", r"10^-\1", t)
    t = re.sub(r"([<>=≤≥]\s*)10-(\d+)\b", r"\g<1>10^-\2", t)
    t = t.translate(str.maketrans({c: "-" for c in "−–—‐‑"}))
    t = t.replace("≤", "<=").replace("≥", ">=").replace("×", "x").replace(" ", " ")
    t = re.sub(r"(?<=\d)·(?=\d)", ".", t)
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)  # thousands separators (repeat-safe)
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t)
    return t


def _decimals(num: str) -> int:
    return len(num.split(".")[1]) if "." in num else 0


def _match_value(m: re.Match) -> tuple[float, float]:
    """Value and tolerance of one number match."""
    if m.group("n") is not None:
        n = m.group("n")
        return float(n), 0.5 * 10 ** (-_decimals(n))
    if m.group("e3") is not None:
        e = int(m.group("e3"))
        return 10.0 ** e, 0.5 * 10.0 ** e
    mant = m.group("m")
    e = int(m.group("e1") or m.group("e2"))
    return float(mant) * 10.0 ** e, 0.5 * 10.0 ** (e - _decimals(mant))


def _numbers(text: str, start: int = 0):
    pos = start
    while True:
        m = _SCI.search(text, pos)
        if m is None:
            return
        if m.group(0).strip() == "" or not re.search(r"\d", m.group(0)):
            pos = m.end() + 1
            continue
        yield m
        pos = m.end()


def parse_value(text: str) -> ParsedValue | None:
    if not isinstance(text, str):
        return None
    t = _prep(text)
    first = next(_numbers(t), None)
    if first is None:
        return None
    value, tol = _match_value(first)
    op = first.group("op") or "="
    rest = t[first.end():]
    percent = bool(re.match(r"\s*%", rest))
    ci = ci_tol = None
    after = t[first.end():]
    nums = list(_numbers(after))
    for i, m in enumerate(nums[:-1]):
        tail = after[m.end():]
        if re.match(r"\s*%\s*(?:CI|confidence)", tail, re.I):
            continue  # "95% CI" level label
        nxt = nums[i + 1]
        sep = after[m.end():nxt.start()]
        if m.group("op") is None and nxt.group("op") is None and _RANGE_SEP.match(sep) \
                and _RANGE_SEP.match(sep).end() == len(sep):
            (a, ta), (b, tb) = _match_value(m), _match_value(nxt)
            ci, ci_tol = (a, b), max(ta, tb)
            break
        # "0.886-0.916": the dash was read as the sign of the second number
        if m.group("op") is None and sep == "" and nxt.group(0).startswith("-"):
            (a, ta), (b, tb) = _match_value(m), _match_value(nxt)
            ci, ci_tol = (a, -b), max(ta, tb)
            break
    return ParsedValue(value=value, op=op, tolerance=tol, percent=percent, ci=ci, ci_tolerance=ci_tol)


def _satisfies(x: float, op: Op, bound: float) -> bool:
    return {"<": x < bound, "<=": x <= bound + _EPS, ">": x > bound, ">=": x >= bound - _EPS,
            "=": math.isclose(x, bound)}[op]


def compare(reported: str, observed: str | float) -> Comparison:
    obs_text = observed if isinstance(observed, str) else repr(float(observed))
    out = Comparison(status="not_comparable", reported=str(reported), observed=obs_text)
    r = parse_value(reported) if isinstance(reported, str) else None
    if r is None:
        out.note = f"could not parse reported value {reported!r}"
        return out
    if isinstance(observed, str):
        o = parse_value(observed)
        if o is None:
            out.note = f"could not parse observed value {observed!r}"
            return out
    else:
        if not math.isfinite(float(observed)):
            out.note = "observed value is not finite"
            return out
        o = ParsedValue(value=float(observed), tolerance=0.0)
    out.reported_value = r.value
    notes = []
    if r.percent != o.percent:
        pct, frac = (r, o) if r.percent else (o, r)
        if abs(frac.value) <= 1 and abs(pct.value) > 1:
            frac.value *= 100
            frac.tolerance *= 100
            if frac.ci:
                frac.ci = (frac.ci[0] * 100, frac.ci[1] * 100)
                frac.ci_tolerance = (frac.ci_tolerance or 0) * 100
            notes.append("fraction scaled to %")
        else:
            out.observed_value = o.value
            out.note = "one value is a percentage and the other is not"
            return out
    out.observed_value = o.value

    if r.op == "=":
        if o.op != "=":
            out.note = f"observed is a bound ({o.op} {o.value:g}), reported is a point value"
            return out
        tol = max(r.tolerance, o.tolerance)
        out.tolerance = tol
        if abs(r.value - o.value) > tol + _EPS:
            out.status = "mismatch"
            out.note = "; ".join(notes + [f"{o.value:g} differs from {r.value:g} by more than {tol:g}"])
            return out
        if r.ci and o.ci:
            ctol = max(r.ci_tolerance or 0, o.ci_tolerance or 0)
            if any(abs(a - b) > ctol + _EPS for a, b in zip(r.ci, o.ci)):
                out.status = "mismatch"
                out.note = "; ".join(notes + [
                    f"CI differs: {o.ci[0]:g} to {o.ci[1]:g} vs {r.ci[0]:g} to {r.ci[1]:g}"])
                return out
        out.status = "match"
        out.note = "; ".join(notes)
        return out

    out.tolerance = 0.0
    if o.op == "=":
        ok = _satisfies(o.value, r.op, r.value)
    elif o.op == r.op or {o.op, r.op} in ({"<", "<="}, {">", ">="}):
        ok = (o.value <= r.value + _EPS) if r.op in ("<", "<=") else (o.value >= r.value - _EPS)
    else:
        out.note = f"bounds point in different directions ({r.op} vs {o.op})"
        return out
    out.status = "match" if ok else "mismatch"
    out.note = "; ".join(notes + ([] if ok else [f"{o.op} {o.value:g} does not satisfy {r.op} {r.value:g}"]))
    return out

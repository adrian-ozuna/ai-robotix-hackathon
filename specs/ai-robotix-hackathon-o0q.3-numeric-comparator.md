# Spec: Numeric comparator

- **Beads ID:** `ai-robotix-hackathon-o0q.3` (file name: `specs/ai-robotix-hackathon-o0q.3-numeric-comparator.md`)
- **Epic:** `ai-robotix-hackathon-o0q` · **Architecture:** `notes/architecture.md` § 4 Judge ("code first")
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Deterministic comparison of a value as the paper reports it ("0.901 (95% CI 0.886-0.916)", "P < 0.001", "82%") with another value: the same quantity stated elsewhere in the paper (cross-check, `o0q.2`) or a recomputed number (reproduction, `het.*`). Numbers are compared by code, never by the model, so a "match" or "mismatch" in the dossier is exact and explainable.

## 2. Scope
**In:** parsing written values (decimals, percentages, thousands separators, scientific notation, inequality operators, confidence intervals/ranges, Unicode minus and middle-dot decimals), rounding tolerance, percent/fraction scaling.
**Out:** units other than %; deciding which values to compare (callers do).

## 3. Interfaces
```python
# reviewer/checks/compare.py
Op = Literal["=", "<", "<=", ">", ">="]

class ParsedValue(BaseModel):
    value: float
    op: Op = "="
    tolerance: float          # half a unit of the last written digit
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

def parse_value(text: str) -> ParsedValue | None
def compare(reported: str, observed: str | float) -> Comparison
```

## 4. Behavior
**Parsing** (`parse_value`): normalize `−–—‐` → `-`, `·` between digits → `.`, `×`/`x` before `10` as multiplication; drop thousands commas (`1,234,567`). The primary value is the first number, optionally preceded by an operator (`<`, `≤`, `<=`, `>`, `≥`, `>=`, `=`; text like `P <` is skipped over). Forms: `12`, `-0.5`, `.05`, `1.2e-5`, `1.2 × 10^-5`, `1.2×10−5`, `10^-8`. Flattened superscripts (from PDF text): `10` followed by a Unicode minus `−` or superscript minus `⁻` and digits (`P < 10−77`, `10⁻⁷⁷`) is the power `10^-77`, and so is `10-77` with an ASCII hyphen directly after a comparison operator (`P < 10-77`). Ranges such as `10–20` (en dash) are unaffected. `tolerance = 0.5 × 10^(exponent − decimals of the mantissa)`. `percent` when `%` directly follows the primary number (spaces allowed). CI: the first pair of numbers after the primary one joined by `-`, `to`, `,` or `;` (e.g. `(95% CI 0.886-0.916)`, `[1.2 to 3.4]`); a `95%` confidence level label is skipped. No number → `None`.

**Comparing** (`compare`): `observed` float → parsed as an exact value with the reported value's tolerance; string → parsed the same way as `reported`.
1. Either side unparsable → `not_comparable` ("could not parse …").
2. Percent scaling: one side percent, the other not: if the non-percent value is ≤ 1 and the percent value > 1, the non-percent side is ×100 (note "fraction scaled to %"); otherwise `not_comparable`.
3. Reported op `=`: observed op `=` → tolerance = the larger of the two tolerances (both sides are rounded); `|r − o| ≤ tol (+1e-12)` → match, else mismatch. Observed op not `=` → `not_comparable`.
4. Reported op `<`/`<=`/`>`/`>=` (a bound): observed op `=` → match when it satisfies the bound; observed with the same op → match when the observed bound is at least as strict (e.g. `< 0.001` vs `< 0.01` for reported `< 0.01`); else `not_comparable`.
5. CIs: when both sides have a CI and the point values match, each endpoint is compared with the larger CI tolerance; an endpoint off → mismatch with note "CI differs".
6. `note` explains mismatches with the numbers used.

## 5. Dependencies
- None (pure Python, `re`, `math`).

## 6. Acceptance criteria
- [ ] Unit tests for percentages, p-values, CIs, scientific notation and rounding edge cases pass offline.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_compare.py` | `parse_value` on `0.901 (95% CI 0.886-0.916)`, `P < 0.001`, `82%`, `1,234`, `1.2 × 10−5`, `3e-4`, `P < 10−77`, `10⁻⁸`, `P < 10-77`, `10–20`, `−0.5`, `0·05`, `n/a` | values, ops, tolerances, CI; `None` |
| | `82%` vs `0.82`; `82%` vs `0.8249`; `82%` vs `0.83` | match; match; mismatch |
| | `0.90` vs `0.901` (string) | match |
| | `0.901` vs float `0.9016` | mismatch |
| | `P < 0.001` vs `0.0004`; vs `0.002`; vs `P<0.0001` | match; mismatch; match |
| | CI endpoints differ | mismatch, note |
| | `82%` vs `45` | not_comparable |
| | `12` vs `12.4`; vs `12.6` | match; mismatch |

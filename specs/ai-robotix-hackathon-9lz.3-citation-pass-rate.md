# Spec: Measure citation pass rate on the starter set

- **Beads ID:** `ai-robotix-hackathon-9lz.3` (file name: `specs/ai-robotix-hackathon-9lz.3-citation-pass-rate.md`)
- **Epic:** `ai-robotix-hackathon-9lz` · **Architecture:** `notes/architecture.md` § 5 Verification gate
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
One command that turns the `06_verification.json` files of a run into a per-paper pass-rate table with failure reasons, so the traceability number can go in the writeup and be re-measured after each prompt change.

## 2. Scope
**In:** reading `output/*/06_verification.json`, a Markdown table on stdout, recording the starter-set numbers in the bead notes.
**Out:** changing the checker or gate (`9lz.1`, `9lz.2`); the writeup text itself (`3e1.8`).

## 3. Interfaces
```python
# reviewer/verify/passrate.py
def collect(out_root: Path) -> list[tuple[str, VerificationReport]]   # sorted by paper id; unreadable files skipped
def table(rows: list[tuple[str, VerificationReport]]) -> str          # Markdown
def main(argv: list[str] | None = None) -> int                         # python -m reviewer.verify.passrate [output]
```

## 4. Behavior
- Columns: paper, citations, passed, failed, pass rate (one decimal %, `-` when 0 citations), failure reasons (`reason ×n`, comma-separated, `-` if none); last row `**All**` with totals.
- Missing folder or no reports → prints `no 06_verification.json found under <path>` and returns 1.

## 5. Dependencies
- `9lz.2` report format.

## 6. Acceptance criteria
- [ ] Pass rate per paper recorded in the bead notes.
- [ ] Offline unit test passes.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_passrate.py` | two report folders, one with failures | table rows, totals, reasons |
| | empty folder | exit 1, message |

## 8. Open questions
- None.

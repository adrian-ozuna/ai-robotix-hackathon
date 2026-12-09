"""Citation pass rate per paper, from 06_verification.json files.

Spec: specs/ai-robotix-hackathon-9lz.3-citation-pass-rate.md
"""

from __future__ import annotations

import argparse
from pathlib import Path

from reviewer.verify.gate import VERIFICATION_FILENAME, VerificationReport


def collect(out_root: Path) -> list[tuple[str, VerificationReport]]:
    rows = []
    for path in sorted(Path(out_root).glob(f"*/{VERIFICATION_FILENAME}")):
        try:
            rows.append((path.parent.name,
                         VerificationReport.model_validate_json(path.read_text(encoding="utf-8"))))
        except Exception:  # noqa: BLE001
            continue
    return rows


def _rate(passed: int, total: int) -> str:
    return f"{100 * passed / total:.1f}%" if total else "-"


def _reasons(by_reason: dict[str, int]) -> str:
    return ", ".join(f"{k} ×{v}" for k, v in sorted(by_reason.items())) or "-"


def table(rows: list[tuple[str, VerificationReport]]) -> str:
    out = ["| Paper | Citations | Passed | Failed | Pass rate | Failure reasons |",
           "|---|---|---|---|---|---|"]
    total = passed = 0
    reasons: dict[str, int] = {}
    for paper, r in rows:
        out.append(f"| {paper} | {r.total} | {r.passed} | {r.failed} | "
                   f"{_rate(r.passed, r.total)} | {_reasons(r.by_reason)} |")
        total, passed = total + r.total, passed + r.passed
        for k, v in r.by_reason.items():
            reasons[k] = reasons.get(k, 0) + v
    out.append(f"| **All** | {total} | {passed} | {total - passed} | "
               f"{_rate(passed, total)} | {_reasons(reasons)} |")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m reviewer.verify.passrate",
                                 description="Citation pass rate per paper.")
    ap.add_argument("output", type=Path, nargs="?", default=Path("output"))
    args = ap.parse_args(argv)
    rows = collect(args.output)
    if not rows:
        print(f"no {VERIFICATION_FILENAME} found under {args.output}")
        return 1
    print(table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

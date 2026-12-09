# Spec: Save reproduction scripts as citable evidence

- **Beads ID:** `ai-robotix-hackathon-het.4` (file name: `specs/ai-robotix-hackathon-het.4-repro-scripts.md`)
- **Epic:** `ai-robotix-hackathon-het` · **Architecture:** `notes/architecture.md` § 3 and § Data contracts (`code/<claim>.py`)
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Each submitted script is rerun from scratch. It is then saved as `output/<paper>/code/<claim>.py`, with its output in `code/<claim>.out.txt`. Both files become evidence chunks, so verdicts and data checks can cite the exact output line, and the verification gate can check those citations like any other. The recomputed numbers come from this rerun, not from the model. That makes the reproduction traceable and rerunnable by a reader.

## 2. Scope
**In:**
- The final-script check at `submit_result`.
- Saving the script and its output.
- Parsing `RESULT` lines.
- Comparator results.
- Repro chunks.
- The judge sees the reproduction results.
- Data checks are made from the reproductions.
- The dossier, gate and render use the store plus the repro chunks.

**Out:**
- The agent loop (`het.3`).

## 3. Interfaces
```python
# reviewer/checks/reproduce.py
REPRO_PREFIX = "repro:"                       # evidence file names: repro:code/C2.py, repro:code/C2.out.txt
RESULT_RE = re.compile(r"^RESULT\s+(.+?)\s*=\s*(.+?)\s*$", re.M)
def finalize(claim_id: str, script: str, out_dir: Path, paper_dir: Path, work_root: Path)
        -> tuple[RunResult, dict[str, str], list[Chunk]]   # run, parsed values, chunks
def script_header(claim_id: str) -> str
def result_lines(text: str) -> dict[str, str]
def repro_chunks(claim_id: str, script: str, output: str) -> list[Chunk]

def load_repro(ctx) -> Reproductions | None
def full_store(ctx) -> EvidenceStore | None   # 00_store.json + 04_reproduce.json chunks
# (both in reviewer/checks/reproduce.py: judge and core import them without a cycle)

# reviewer/stages/judge.py
def evidence_block(claims, plan, checks, repro: Reproductions | None = None) -> str
def repro_checks(repro: Reproductions) -> list[DataCheck]
def clean_judgment(raw, claims, plan, store, repro: Reproductions | None = None) -> Judgment
```

## 4. Behavior
- **Final check (at `submit_result` with `recomputed`).**
  - The saved script is `script_header(claim_id) + script`. The header is a comment block: the claim ID; "Reproduction script written by the reviewer agent"; the run command `PAPER_DIR=<paper folder> python <claim>.py`.
  - It is run by `run_python` in a fresh `work_root/<claim>/final/`, under the name `final`.
  - It must exit 0 and print at least one `RESULT` line. Otherwise the tool returns an error with the exit code, stderr and stdout, and the agent can fix and resubmit.
  - Every value name from `submit_result` must have a `RESULT` line. A missing name is listed in a note, and that value gets `recomputed=""`.
- **Saving.**
  - The script goes to `out_dir/code/<claim>.py`. The run's stdout (truncated as in the sandbox) goes to `out_dir/code/<claim>.out.txt`.
  - The values are the `RESULT` lines. The last occurrence of a name wins.
  - Each value with a reported value gets `compare(reported, recomputed)`. If either side is empty, there is no comparison.
- **Chunks.**
  - The script is split with `split_lines` (60-line chunks), giving kind `code` and file `repro:code/<claim>.py` with line locations.
  - The output gives kind `text_file`, file `repro:code/<claim>.out.txt` (`split_lines` too).
  - `meta={"source": "reproduction"}`.
  - `script_id` is the ID of the script's first chunk, and `output_id` the ID of the output's first chunk.
  - The chunks go into `Reproductions.chunks`. Citations to sub-ranges such as `repro:code/C2.out.txt#L3-3` resolve through the existing `resolve_text` sub-range rule.
- **Judge** (version 2; inputs add `reproduce`).
  - `evidence_block` adds a line per claim with a reproduction:
    - `Reproduction: <status>. <summary>`;
    - each value as `<name>: reported <r> vs recomputed <x>: <comparison status> (<note>)`;
    - the output chunk ID.
  - The prompt data block appends the output chunks (`[id]` + text), so the judge can quote `RESULT` lines.
  - `judge.md` rules:
    - a reproduction `match` supports `Verified` (cite the output line, and the paper);
    - a `mismatch` beyond rounding supports `Contradicted` unless the paper explains it;
    - a reproduction from transcribed tables is an internal-consistency check, and should be said so.
  - The judge cites through `cite` against `full_store`.
- **Data checks** (code, replacing the "planned but not run" line for claims with a reproduction).
  - For each reproduction: `match` → `verified`; `mismatch` → `failed`; `not_comparable` and `could_not_run` → `could_not_run`.
  - The text is `<claim>: <summary>` plus `Values: name reported r, recomputed x (status); …`. For `could_not_run`, the reason.
  - Citations: for a recomputed claim, one citation to the output chunk whose quote is the first `RESULT` line, verbatim.
  - The script ID is named in the text: `Script: repro:code/<claim>.py`.
  - Planned `recompute` claims with no reproduction keep the old `could_not_run` line.
- **Dossier** (version 5; inputs add `reproduce`). The gate and `06_verification.json` use `full_store(ctx)`. Reproduce notes become `reproduce: <claim>: <note>` error lines.
- **Render** (version 2; inputs add `reproduce`). Citations are formatted with `full_store(ctx)`, so they show `repro:code/C2.out.txt, L3–3`.

## 5. Dependencies
- `het.3`, `het.1`, `o0q.3` (comparator), `9lz.2` (gate), `o0q.4` (judge).

## 6. Acceptance criteria
- [ ] Saved scripts rerun standalone (`PAPER_DIR=… python output/<paper>/code/<claim>.py`) and print the same `RESULT` lines.
- [ ] The dossier cites them: a data check cites `repro:code/<claim>.out.txt`, and its citation passes the gate.
- [ ] Offline tests pass.

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_reproduce.py` | `finalize` with a good script | files saved; values parsed; chunks with the `repro:` IDs |
| | script exits non-zero / prints no `RESULT` | error back to the agent; nothing saved |
| | saved script rerun standalone with `PAPER_DIR` | same `RESULT` lines |
| | `repro_checks` | `match`→`verified`, `mismatch`→`failed`, citation quote = first `RESULT` line |
| | gate on a dossier citing `repro:code/C1.out.txt#L1-1` with `full_store` | citation passes |
| | `result_lines` | parses `RESULT a b = 62.3%`, ignores other lines, last wins |

## 8. Open questions
- None.

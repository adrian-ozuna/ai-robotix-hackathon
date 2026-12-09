"""Reproduction agent: writes and runs Python on the supplied data to recompute claims.

Specs: specs/ai-robotix-hackathon-het.3-repro-agent.md (loop, tools, stage)
       specs/ai-robotix-hackathon-het.4-repro-scripts.md (final script, saving, chunks)
       specs/ai-robotix-hackathon-het.6-repro-definitions.md (definition flag per value)
       specs/ai-robotix-hackathon-het.7-repro-stated-definition.md (prompt: stated definition first)
"""

from __future__ import annotations

import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reviewer.checks.compare import compare
from reviewer.evidence.code import split_lines
from reviewer.evidence.store import EvidenceStore
from reviewer.llm.gateway import LlmError, get_gateway
from reviewer.pipeline import StageContext
from reviewer.render.render import atomic_write
from reviewer.sandbox.python_runner import RunResult, run_python, truncate
from reviewer.schemas import (
    Chunk, Claim, ClaimPlan, Location, Plan, ReproValue, Reproduction, Reproductions,
)

log = logging.getLogger("reviewer")

MAX_TOOL_CALLS = 16
CLAIM_SECONDS = 900
MAX_OUTPUT_TOKENS = 60_000
RUN_TIMEOUT = 240.0
MAX_WORKERS = 4
READ_CHARS = 8000
LIST_LIMIT = 60
REPRO_PREFIX = "repro:"
REPRODUCE_FILENAME = "04_reproduce.json"
RESULT_RE = re.compile(r"^RESULT\s+(.+?)\s*=\s*(.+?)\s*$", re.M)
REMINDER = ("Call submit_result now: with status 'recomputed' and a final script if you have "
            "recomputed values, otherwise with status 'could_not_run' and the reason.")
LIMIT_REMINDER = "Limit reached ({}). " + REMINDER


def _tool(name: str, description: str, props: dict) -> dict:
    return {
        "name": name, "description": description, "strict": True,
        "input_schema": {"type": "object", "properties": props, "required": list(props),
                         "additionalProperties": False},
    }


TOOLS: list[dict] = [
    _tool("list_evidence",
          "List evidence chunks (paper text blocks, tables, data objects) whose ID or text "
          "contains the query (case-insensitive). Empty query lists everything (first 60).",
          {"query": {"type": "string"}}),
    _tool("read_evidence", "Read the full text of one evidence chunk by its ID.",
          {"evidence_id": {"type": "string"}}),
    _tool("inspect_table",
          "Load a data file from the paper folder and show its shape, columns, dtypes, first rows "
          "and summary statistics. sheet: the Excel sheet name, or empty for CSV / the first sheet. "
          "For .rda files, lists the objects.",
          {"file": {"type": "string"}, "sheet": {"type": "string"}}),
    _tool("run_python",
          "Run a Python script in a sandbox (no network). Read data from os.environ['PAPER_DIR']; "
          "files listed under ext/ are in os.environ['EXT_DIR'] (path without 'ext/'). "
          "pandas, numpy, scipy, statsmodels, scikit-learn, lifelines, openpyxl, xlrd and pyreadr "
          "are available. Returns exit code, stdout and stderr.",
          {"code": {"type": "string"}}),
    _tool("submit_result",
          "Finish. status 'recomputed': `script` is the final self-contained script; it must print "
          "one line 'RESULT <name> = <value>' per entry of `values` (names must match). The values "
          "are taken from running it. Per value, definition 'as_reported' only if you computed the "
          "same quantity as the paper (same numerator, denominator, subset, units); otherwise "
          "'different' with definition_note saying what differs (it is then not compared). "
          "If the paper states the definition or denominator, compute it that way and use "
          "'as_reported' even when the exact samples are uncertain. "
          "status 'could_not_run': explain why in summary; script and values may be empty.",
          {"status": {"type": "string", "enum": ["recomputed", "could_not_run"]},
           "summary": {"type": "string"},
           "values": {"type": "array", "items": {
               "type": "object",
               "properties": {"name": {"type": "string"}, "reported": {"type": "string"},
                              "definition": {"type": "string", "enum": ["as_reported", "different"]},
                              "definition_note": {"type": "string"}},
               "required": ["name", "reported", "definition", "definition_note"],
               "additionalProperties": False}},
           "script": {"type": "string"}}),
]


# --- het.4: final script, saving, chunks ---------------------------------------------------

def script_header(claim_id: str) -> str:
    return (f"# Reproduction script for claim {claim_id}.\n"
            "# Written by the reviewer agent; rerun with:\n"
            f"#   PAPER_DIR=<paper folder> python {claim_id}.py\n")


def result_lines(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for m in RESULT_RE.finditer(text):
        out[m.group(1).strip()] = m.group(2).strip()
    return out


def _chunks(file: str, text: str, kind: str) -> list[Chunk]:
    lines = text.split("\n")
    out = []
    for a, b in split_lines(lines):
        loc = Location(file=file, line_start=a, line_end=b)
        out.append(Chunk(id=loc.to_id(), kind=kind, location=loc, text="\n".join(lines[a - 1:b]),
                         meta={"source": "reproduction"}))
    return out


def repro_chunks(claim_id: str, script: str, output: str) -> list[Chunk]:
    return (_chunks(f"{REPRO_PREFIX}code/{claim_id}.py", script, "code")
            + _chunks(f"{REPRO_PREFIX}code/{claim_id}.out.txt", output, "text_file"))


def finalize(claim_id: str, script: str, out_dir: Path, paper_dir: Path,
             work_root: Path) -> tuple[RunResult, dict[str, str], list[Chunk]]:
    """Rerun the submitted script from scratch; save it and its output if it succeeds."""
    full = script_header(claim_id) + script.rstrip() + "\n"
    run = run_python(full, Path(work_root) / claim_id / "final", paper_dir, name="final",
                     timeout=RUN_TIMEOUT, ext_dir=Path(out_dir) / "ext")
    values = result_lines(run.stdout) if run.ok else {}
    if not run.ok or not values:
        return run, values, []
    output = run.stdout.rstrip("\n")
    code_dir = Path(out_dir) / "code"
    code_dir.mkdir(parents=True, exist_ok=True)
    atomic_write(code_dir / f"{claim_id}.py", full)
    atomic_write(code_dir / f"{claim_id}.out.txt", output + "\n")
    return run, values, repro_chunks(claim_id, full.rstrip("\n"), output)


# --- tools ---------------------------------------------------------------------------------

def _repair_id(eid: str, store: EvidenceStore) -> str:
    eid = eid.strip().strip("[]").strip()
    if store.resolve(eid) is None and "#" not in eid and store.main_paper:
        if store.resolve(f"{store.main_paper}#{eid}") is not None:
            return f"{store.main_paper}#{eid}"
    return eid


INSPECT = r'''
import os, sys, pandas as pd
pd.set_option("display.width", 200); pd.set_option("display.max_columns", 60)
_f = {file!r}; sheet = {sheet!r}
path = (os.path.join(os.environ["EXT_DIR"], _f[len("ext/"):]) if _f.startswith("ext/") and os.environ.get("EXT_DIR")
        else os.path.join(os.environ["PAPER_DIR"], _f))
ext = os.path.splitext(path)[1].lower()
if ext in (".rda", ".rdata", ".rds"):
    import pyreadr
    for k, v in pyreadr.read_r(path).items():
        print(f"object {{k}}: shape {{v.shape}}"); print(v.dtypes.to_string()); print(v.head(5).to_string()); print()
    sys.exit(0)
if ext in (".xlsx", ".xlsm", ".xls"):
    xl = pd.ExcelFile(path); print("sheets:", xl.sheet_names)
    sheet = sheet or xl.sheet_names[0]
    raw = xl.parse(sheet, header=None, nrows=30)
    read = lambda h: xl.parse(sheet, header=h)
    how = f"pd.read_excel(path, sheet_name={{sheet!r}}, header={{{{h}}}})"
else:
    raw = pd.read_csv(path, sep=None, engine="python", header=None, nrows=30)
    read = lambda h: pd.read_csv(path, sep=None, engine="python", header=h)
    how = "pd.read_csv(path, sep=None, engine='python', header={{h}})"
counts = raw.notna().sum(axis=1)
widest = counts.max() if len(counts) else 0
h = next((i for i, c in enumerate(counts) if c >= max(0.5 * widest, min(2, widest))), 0)
for i in range(h):
    cells = [str(x) for x in raw.iloc[i].tolist() if pd.notna(x)]
    if cells:
        print("title row:", " | ".join(cells)[:300])
df = read(h)
print("header row found at index", h, "-> read with:", how.format(h=h))
print("shape", df.shape)
print(df.dtypes.to_string()); print(); print(df.head(5).to_string()); print()
print(df.describe(include="all").T.to_string())
'''


class _Agent:
    def __init__(self, claim: Claim, plan: ClaimPlan, store: EvidenceStore, paper_dir: Path,
                 work_root: Path, out_dir: Path, meter) -> None:
        self.claim, self.plan, self.store = claim, plan, store
        self.paper_dir, self.out_dir = Path(paper_dir), Path(out_dir)
        self.workdir = Path(work_root) / claim.id
        self.work_root = Path(work_root)
        self.meter = meter
        self.files = {f.path for f in store.files}
        self.result: Reproduction | None = None
        self.chunks: list[Chunk] = []
        self.script: str | None = None
        self.notes: list[str] = []

    # tools return (text, is_error)
    def list_evidence(self, query: str) -> tuple[str, bool]:
        q = query.lower().strip()
        hits = [c for c in self.store.chunks if not q or q in c.id.lower() or q in c.text.lower()]
        lines = [f"{c.id} · {c.kind} · {c.text[:100].replace(chr(10), ' ')}" for c in hits[:LIST_LIMIT]]
        more = f"\n(+{len(hits) - LIST_LIMIT} more; narrow the query)" if len(hits) > LIST_LIMIT else ""
        return ("\n".join(lines) + more) if lines else "No matching evidence.", False

    def read_evidence(self, evidence_id: str) -> tuple[str, bool]:
        c = self.store.resolve(_repair_id(evidence_id, self.store))
        if c is None:
            return f"Unknown evidence ID: {evidence_id}. Use list_evidence to find IDs.", True
        return truncate(c.text, READ_CHARS), False

    def inspect_table(self, file: str, sheet: str) -> tuple[str, bool]:
        file = file.strip()
        if "#" in file:
            file, frag = file.split("#", 1)
            if frag.startswith("sheet:") and not sheet:
                sheet = frag[len("sheet:"):]
        if file not in self.files:
            return f"Not a file in the paper folder: {file}. Files: {', '.join(sorted(self.files))}", True
        code = INSPECT.format(file=file, sheet=sheet)
        r = run_python(code, self.workdir / "inspect", self.paper_dir, name="inspect", timeout=RUN_TIMEOUT,
                       ext_dir=self.out_dir / "ext")
        return self._run_text(r), not r.ok

    def run(self, code: str) -> tuple[str, bool]:
        r = run_python(code, self.workdir, self.paper_dir, name="step", timeout=RUN_TIMEOUT,
                       ext_dir=self.out_dir / "ext")
        return self._run_text(r), not r.ok

    @staticmethod
    def _run_text(r: RunResult) -> str:
        head = "TIMED OUT" if r.timed_out else f"exit code {r.exit_code}"
        return f"{head}\n--- stdout ---\n{r.stdout}\n--- stderr ---\n{r.stderr}".rstrip()

    def submit(self, status: str, summary: str, values: list[dict], script: str) -> tuple[str, bool]:
        summary = summary.strip()
        if status != "recomputed":
            self.result = Reproduction(claim_id=self.claim.id, status="could_not_run",
                                       summary=summary or "No reason given.")
            return "Recorded.", False
        if not script.strip():
            return "status 'recomputed' needs the final script.", True
        run, parsed, chunks = finalize(self.claim.id, script, self.out_dir, self.paper_dir,
                                       self.work_root)
        if not run.ok:
            return "The final script failed when rerun from scratch:\n" + self._run_text(run), True
        if not parsed:
            return ("The final script printed no 'RESULT <name> = <value>' lines:\n"
                    + self._run_text(run)), True
        out_values = []
        names = [v.get("name", "").strip() for v in values if v.get("name", "").strip()] or list(parsed)
        given = {v.get("name", "").strip(): v for v in values}
        for name in names:
            rec = parsed.get(name, "")
            if not rec:
                self.notes.append(f"value {name!r} has no RESULT line in the final script's output")
            v = given.get(name, {})
            rep = str(v.get("reported", "")).strip()
            definition = "different" if v.get("definition") == "different" else "as_reported"
            cmp = compare(rep, rec) if definition == "as_reported" and rep and rec else None
            out_values.append(ReproValue(name=name, reported=rep, recomputed=rec, comparison=cmp,
                                         definition=definition,
                                         definition_note=str(v.get("definition_note", "")).strip()))
        statuses = {v.comparison.status for v in out_values if v.comparison}
        st = ("mismatch" if "mismatch" in statuses else "match" if "match" in statuses
              else "not_comparable")
        self.script, self.chunks = script, chunks
        self.result = Reproduction(
            claim_id=self.claim.id, status=st, summary=summary, values=out_values,
            script_id=chunks[0].id, output_id=next(c.id for c in chunks if c.kind == "text_file"))
        return "Recorded.", False

    def dispatch(self, name: str, args: dict, limited: str | None) -> tuple[str, bool]:
        if limited and name != "submit_result":
            return LIMIT_REMINDER.format(limited), True
        try:
            if name == "list_evidence":
                return self.list_evidence(str(args.get("query", "")))
            if name == "read_evidence":
                return self.read_evidence(str(args.get("evidence_id", "")))
            if name == "inspect_table":
                return self.inspect_table(str(args.get("file", "")), str(args.get("sheet", "")))
            if name == "run_python":
                return self.run(str(args.get("code", "")))
            if name == "submit_result":
                return self.submit(str(args.get("status", "")), str(args.get("summary", "")),
                                   list(args.get("values") or []), str(args.get("script", "")))
        except Exception as exc:  # noqa: BLE001
            return f"Tool error: {type(exc).__name__}: {exc}", True
        return f"Unknown tool: {name}", True


def first_message(claim: Claim, plan: ClaimPlan, store: EvidenceStore) -> str:
    from reviewer.stages.plan import claim_line

    lines = ["## Claim to reproduce", "", claim_line(claim), "", "Where the paper states it:"]
    lines += [f'- [{c.evidence_id}] "{c.quote}"' for c in claim.citations]
    lines += ["", "## Plan", f"Why recomputation is possible: {plan.reason}",
              "Data to use: " + ", ".join(plan.data_ids), "", "## Files in the paper folder"]
    for f in store.files:
        lines.append(f"- {f.path} ({f.kind}, {f.size:,} bytes)")
        for c in store.chunks_for(f.path):
            if c.kind == "table" and c.meta.get("sheet") is not None:
                lines.append(f"  - sheet {c.meta['sheet']!r}: about {c.meta.get('n_rows')} rows "
                             f"[{c.id}]")
            elif c.kind == "table":
                lines.append(f"  - about {c.meta.get('n_rows')} rows [{c.id}]")
            elif c.kind == "rdata":
                lines.append(f"  - R object {c.location.obj}")
    if any(f.path.startswith("ext/") for f in store.files):
        lines += ["", "Files under ext/ were downloaded from public resources the paper cites; in scripts "
                  "read them from os.environ['EXT_DIR'] (path without the 'ext/' prefix)."]
    lines += ["", "Spreadsheets may have title rows above the header: use inspect_table, which reports "
              "the header row to pass to pandas.", "",
              "Reproduce the claim's reported values from the data, following your instructions."]
    return "\n".join(lines)


def reproduce_claim(claim: Claim, plan: ClaimPlan, store: EvidenceStore, paper_dir: Path,
                    work_root: Path, out_dir: Path, meter=None) -> tuple[Reproduction, list[Chunk]]:
    from reviewer.stages.plan import load_prompt

    t0 = time.monotonic()
    agent = _Agent(claim, plan, store, paper_dir, work_root, out_dir, meter)
    gw = get_gateway()
    system = load_prompt("reproduce")
    messages: list[dict] = [{"role": "user", "content": first_message(claim, plan, store)}]
    calls = out_tokens = 0
    reminded = False
    limited: str | None = None
    final: Reproduction | None = None
    while True:
        try:
            turn = gw.turn(stage="reproduce", tier="strong", system=system, messages=messages,
                           tools=TOOLS, max_tokens=32000, effort=gw.config.repro_effort, meter=meter)
        except LlmError as exc:
            final = Reproduction(claim_id=claim.id, status="could_not_run",
                                 summary="The model call failed.", notes=[f"model call failed: {exc}"])
            break
        if turn.refused:
            final = Reproduction(claim_id=claim.id, status="could_not_run", refused=True,
                                 summary="The model refused this claim.",
                                 notes=[f"model refused (category {turn.refusal_category or 'none'})"])
            break
        out_tokens += turn.output_tokens
        messages.append({"role": "assistant", "content": turn.content})
        uses = [b for b in turn.content if b.get("type") == "tool_use"]
        if not uses:
            if reminded or limited:
                why = f"limit reached: {limited}" if limited else "agent ended without submitting"
                final = Reproduction(claim_id=claim.id, status="could_not_run",
                                     summary="The agent did not submit a result.", notes=[why])
                break
            reminded = True
            messages.append({"role": "user", "content": REMINDER})
            continue
        results = []
        for u in uses:
            calls += 1
            text, err = agent.dispatch(u.get("name", ""), u.get("input") or {}, limited)
            block = {"type": "tool_result", "tool_use_id": u["id"], "content": text}
            if err:
                block["is_error"] = True
            results.append(block)
            if agent.result is not None:
                break
        if agent.result is not None:
            final = agent.result
            break
        if limited:  # already had its last chance
            final = Reproduction(claim_id=claim.id, status="could_not_run",
                                 summary="The agent did not submit a result.",
                                 notes=[f"limit reached: {limited}"])
            break
        if calls >= MAX_TOOL_CALLS:
            limited = f"{MAX_TOOL_CALLS} tool calls"
        elif time.monotonic() - t0 > CLAIM_SECONDS:
            limited = f"{CLAIM_SECONDS} s"
        elif out_tokens > MAX_OUTPUT_TOKENS:
            limited = f"{MAX_OUTPUT_TOKENS} output tokens"
        if limited:
            results.append({"type": "text", "text": LIMIT_REMINDER.format(limited)})
        messages.append({"role": "user", "content": results})
    final.tool_calls = calls
    final.seconds = round(time.monotonic() - t0, 1)
    final.notes = agent.notes + final.notes
    return final, (agent.chunks if final is agent.result else [])


def load_repro(ctx: StageContext) -> Reproductions | None:
    if not ctx.has("reproduce"):
        return None
    return Reproductions.model_validate_json(ctx.path("reproduce").read_text(encoding="utf-8"))


def full_store(ctx: StageContext) -> EvidenceStore | None:
    """00_store.json plus the reproduction scripts and outputs (spec het.4)."""
    store = ctx.load_store()
    repro = load_repro(ctx)
    if store is not None and repro is not None and repro.chunks:
        seen = {c.id for c in store.chunks}
        store.chunks.extend(c for c in repro.chunks if c.id not in seen)
        store._index = None
    return store


def _plans(plan: Plan, claims: list[Claim], store: EvidenceStore) -> list[tuple[Claim, ClaimPlan]]:
    by_id = {c.id: c for c in claims}
    out = []
    for p in plan.items:
        if p.method != "recompute" or p.claim_id not in by_id:
            continue
        if any(store.resolve(i) is not None for i in p.data_ids):
            out.append((by_id[p.claim_id], p))
    return out


def reproduce(ctx: StageContext) -> Reproductions:
    from reviewer.stages.plan import load_claims

    store = ctx.load_store()
    u = load_claims(ctx)
    if store is None or u is None or not u.claims or not ctx.has("plan"):
        return Reproductions()
    plan = Plan.model_validate_json(ctx.path("plan").read_text(encoding="utf-8"))
    todo = _plans(plan, u.claims, store)
    limit = get_gateway().config.repro_max_claims
    attempted, skipped = todo[:limit], todo[limit:]
    work_root = ctx.out_dir / "work"

    def one(item: tuple[Claim, ClaimPlan]) -> tuple[Reproduction, list[Chunk]]:
        claim, p = item
        try:
            return reproduce_claim(claim, p, store, ctx.paper_dir, work_root, ctx.out_dir, ctx.meter)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s: reproduction %s failed: %s", ctx.paper_id, claim.id, exc)
            return Reproduction(claim_id=claim.id, status="could_not_run",
                                summary="The reproduction failed with an internal error.",
                                notes=[f"internal error: {type(exc).__name__}: {exc}"]), []

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        done = list(pool.map(one, attempted))
    items = [r for r, _ in done]
    chunks = [c for _, cs in done for c in cs]
    items += [Reproduction(claim_id=c.id, status="could_not_run",
                           summary=f"Not attempted: per-paper limit of {limit} claims reached.",
                           notes=[f"not attempted: per-paper limit of {limit} reached"])
              for c, _ in skipped]
    return Reproductions(items=items, chunks=chunks)


__all__ = ["TOOLS", "finalize", "full_store", "load_repro", "repro_chunks", "reproduce", "reproduce_claim", "result_lines",
           "script_header"]

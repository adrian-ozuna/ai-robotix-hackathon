# Spec: Understand stage: summary and claims

- **Beads ID:** `ai-robotix-hackathon-2s4.5` (file name: `specs/ai-robotix-hackathon-2s4.5-understand.md`)
- **Epic:** `ai-robotix-hackathon-2s4` · **Architecture:** `notes/architecture.md` § Overview stage 3, § Design principle 1
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
The first model stage. The fast model reads the paper (as evidence chunks with IDs) and returns a summary of at most 150 words and the paper's numbered main claims, each with a type, the values the paper reports for it, and citations by evidence ID with verbatim quotes. Extraction only, no judgment. Every later stage (plan, checks, judge, verify) works per claim, and the dossier's sections 1–2 come from here.

## 2. Scope
**In:** the prompt view of the store, the prompt, the `understand` stage writing `02_claims.json`, code-side clean-up of the model output (IDs, renumbering, unresolvable citations, word limit), refusal → degraded output, and the dossier stage filling summary and claims from it.
**Out:** fuzzy quote matching and dropping bad quotes (`9lz.1`/`9lz.2`); verdicts (`o0q.4`; claims stay "Cannot be assessed" until then); prompt caching (`2s4.3`); figures as images (`8en.2`).

## 3. Interfaces
```python
# reviewer/schemas.py — additions
ClaimType = Literal["quantitative", "comparative", "associative", "causal", "descriptive", "methodological"]

class ReportedValue(BaseModel):
    name: str            # "C statistic, clinical model + genotype score"
    value: str           # as written: "0.901 (95% CI 0.886-0.916)"

class Claim(BaseModel):  # existing; two new optional fields
    claim_type: ClaimType | None = None
    reported_values: list[ReportedValue] = []

class Understanding(BaseModel):          # 02_claims.json
    summary: str = ""
    summary_citations: list[Citation] = []
    claims: list[Claim] = []
    refused: bool = False
    refusal_category: str | None = None
    notes: list[str] = []                # clean-up actions, shown as dossier errors

# reviewer/stages/understand.py
MIN_BLOCK_CHARS = 20
SMALL_FILE_CHARS = 5000
def prompt_view(store: EvidenceStore) -> str
def understand(ctx: StageContext) -> Understanding
def clean(raw: ModelUnderstanding, store: EvidenceStore) -> Understanding   # pure, testable

# model-facing schema (in understand.py; no `verified`, no IDs we assign)
class Quote(BaseModel): evidence_id: str; quote: str
class ModelClaim(BaseModel): text: str; claim_type: ClaimType; reported_values: list[ReportedValue]; citations: list[Quote]
class ModelUnderstanding(BaseModel): summary: str; summary_citations: list[Quote]; claims: list[ModelClaim]

# reviewer/llm/prompts/understand.md — system prompt (package data)
```
Stage list (`reviewer/stages/core.py`): `ingest → understand(02_claims.json, v1, inputs ingest, uses_llm) → dossier(inputs ingest, understand; tolerant) → render`.

## 4. Behavior
**Prompt view** (deterministic, so it can be cached later), sections in this order, each chunk as `[<evidence id>] <text>`:
1. `## Paper (<main_paper>)`: every chunk of the main paper in store order, except `meta.furniture` chunks and `text` chunks shorter than `MIN_BLOCK_CHARS` after stripping (captions are always kept).
2. `## Other documents`: `text_file` chunks (README etc.) in full; chunks of other PDFs in full when that file's total chunk text ≤ `SMALL_FILE_CHARS` (e.g. corrections), else one line `<file>: <n> chunks, not shown`.
3. `## Data files`: one line per `table`/`rdata`/`code` chunk: `[<id>]` + its first 3 lines (title, shape, columns), each line truncated to 300 chars.
No main paper → section 1 is omitted and the view starts with section 2.

**Empty store** (no chunks): no model call; empty `Understanding` with no notes (ingest already reports why).

**Call**: `get_gateway().call(stage="understand", tier="fast", system=<understand.md>, prompt=<view> + task line, output=ModelUnderstanding, max_tokens=32000, meter=ctx.meter)`.

**Prompt rules** (in `understand.md`): neutral audit framing (preparing a reproducibility audit; describe what the paper reports, no lab procedures); summary ≤ 150 words of what the paper claims; 3–10 main claims, each one checkable statement, in the paper's order; `claim_type` from the list; `reported_values` copied as written; every claim and the summary cite ≥ 1 chunk; `evidence_id` exactly as shown in brackets; `quote` a short contiguous span (≤ 40 words) copied character for character from that chunk's text, including typos, OCR errors, odd spacing and symbols; a quote never spans two chunks; never cite an ID not shown; no evaluation of whether claims are right.

**Clean-up** (`clean`, code):
- Citations whose `evidence_id` does not resolve in the store (after `strip()`) are dropped; note `dropped citation to unknown ID <id> (C<n>)`.
- Claims left with no citation are dropped; note `dropped claim without valid citation: <first 80 chars>`.
- Remaining claims renumbered `C1..Cn` in order.
- Summary over 150 words: cut to the last sentence end within 150 words, else to 150 words + `…`; note `summary cut from <n> to <m> words`.
- Quotes are kept as returned (`verified=None`); the verification gate checks them.

**Refusal**: `LlmResult.refused` → `Understanding(refused=True, refusal_category=…, notes=["model refused (category …); summary and claims cannot be assessed"])`. The stage succeeds, so a rerun does not pay for the refusal again unless forced. `LlmError` propagates → stage fails (retried on the next run).

**Dossier** (`assemble_dossier`, version bump to 2): when `understand` is available, `summary`, `summary_citations` and one `ClaimAssessment(claim=c)` per claim (verdict stays "Cannot be assessed", rationale "Not yet assessed."); each note becomes an error line `understand: <note>`.

## 5. Dependencies
- `2s4.1`/`2s4.2` gateway, `ae1.7` store (`resolve`), `ae1.9` furniture tags, `26p.1` stage runner.

## 6. Acceptance criteria
- [ ] Live: `02_claims.json` for all 5 starter papers; summaries ≤ 150 words; every claim cites ≥ 1 existing evidence ID; `dossier.md` shows summary and claims.
- [ ] Offline unit tests pass (fake gateway client).

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_understand.py` | `prompt_view` on a hand-built store | furniture and tiny blocks hidden, captions kept, small PDF shown, large PDF summarised, data chunk 3 lines |
| | `clean`: unknown ID, claim with only unknown IDs, 3 claims | citation dropped, claim dropped, renumbered C1..C2, notes |
| | `clean`: 170-word summary | cut at sentence end, ≤ 150 words, note |
| | stage with fake client returning a valid answer | `02_claims.json` written; request uses fast model, system prompt from file |
| | stage with refusal (and refused retry) | `refused=True`, empty claims, note; dossier errors contain it |
| | empty store | no request, empty output |
| | full `STAGES` on fake paper, `--no-llm` | understand `not_run`, dossier and render still produced |
| `tests/conftest.py` | autouse fake gateway (cites the first `[id]` in the prompt) | no test can reach the API; existing pipeline tests see 4 stages |

## 8. Open questions
- Claim count 3–10: the live run gave 6–11 (Mathys 11). Acceptable; no cap enforced in code.

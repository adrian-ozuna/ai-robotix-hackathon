# Spec: Citation checker: resolve IDs and match quotes

- **Beads ID:** `ai-robotix-hackathon-9lz.1` (file name: `specs/ai-robotix-hackathon-9lz.1-citation-checker.md`)
- **Epic:** `ai-robotix-hackathon-9lz` · **Architecture:** `notes/architecture.md` § 5 Verification gate
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
A pure, deterministic check of one citation against the evidence store: does the evidence ID point at real evidence, and is the quote really in it? This is the basis of the traceability score: the gate (`9lz.2`) uses it to drop every citation that fails, so nothing in a dossier points at evidence that does not say what is quoted.

## 2. Scope
**In:** ID resolution (exact chunk IDs, plus line sub-ranges of code/text files), text normalization, fuzzy quote matching (threshold 90), quotes spanning a chunk and the next one, a guard against altered numbers and inserted negations (checked in the matched span), table column names.
**Out:** applying results to the dossier and writing `06_verification.json` (`9lz.2`); pass-rate reporting (`9lz.3`); looking up table cell values beyond the chunk preview (open question).

## 3. Interfaces
```python
# reviewer/verify/citations.py
MATCH_THRESHOLD = 90.0
MIN_FUZZY_CHARS = 12          # shorter normalized quotes must be exact substrings

CheckReason = Literal["ok", "unknown_id", "empty_quote", "quote_mismatch", "number_mismatch",
                      "negation_mismatch"]
MatchedIn = Literal["chunk", "chunk+next", "column"]

class CitationCheck(BaseModel):
    evidence_id: str
    quote: str
    passed: bool
    reason: CheckReason
    score: float = 0.0                 # best fuzzy score (0-100), 100 for exact/column matches
    matched_in: MatchedIn | None = None
    missing_numbers: list[str] = []    # numbers in the quote not found in the matched text

def normalize(text: str) -> str
def resolve_text(evidence_id: str, store: EvidenceStore) -> tuple[Chunk, str] | None
def check_citation(citation: Citation, store: EvidenceStore) -> CitationCheck
```

## 4. Behavior
**`normalize`** (applied to quote and evidence text alike): Unicode NFKC; soft hyphen removed; Unicode dashes (‐ ‑ ‒ – — −) → `-`; curly quotes → straight; a hyphen between two letters, optionally followed by whitespace, is removed (`pa-tients`, `pa-\ntients`, `pa- tients` → `patients`; also `two-sided` → `twosided` on both sides, which is harmless); whitespace collapsed to one space; stripped; lowercased.

**`resolve_text`**: `store.resolve(id)` → `(chunk, chunk.text)`. Otherwise, if the ID parses to a line range `L a-b` and a `code`/`text_file` chunk of the same file contains that range, return that chunk with only lines a..b of its text. Otherwise `None`.

**`check_citation`**, in order:
1. Not resolvable → `unknown_id`.
2. Normalized quote empty → `empty_quote`.
3. Candidates: the resolved text (`chunk`), then that text + `" "` + the next chunk of the same file in store order (`chunk+next`; sentences continue across column/page breaks, spike ae1.8).
4. Score per candidate on normalized text: quote shorter than `MIN_FUZZY_CHARS` → 100 if substring else 0; quote no longer than the text → `rapidfuzz.fuzz.partial_ratio`; quote longer than the text → `fuzz.ratio` (a long quote cannot pass by containing a short chunk). Take the first candidate scoring ≥ `MATCH_THRESHOLD`, else the best score.
5. `table`/`rdata` chunk with no passing candidate: a quote equal (normalized) to one of `meta["columns"]` passes with `matched_in="column"`, score 100.
6. No passing candidate → `quote_mismatch` with the best score.
7. Key-token guard (not for column matches): the matched span is the part of the candidate text that `fuzz.partial_ratio_alignment` aligns with the quote (whole candidate when `fuzz.ratio`/substring was used), widened to whole tokens. Every number (`\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?`: commas only as thousands separators, so CSV rows such as `0.61,0.88` split into separate numbers) and every negation word (`not no nor neither never without cannot`) in the normalized quote must occur in that span at least as often as in the quote; else `number_mismatch` (numbers, listed in `missing_numbers`) or `negation_mismatch`. Fuzzy matching alone lets `82%` → `92%` or an inserted "not" through; checking against the whole chunk misses numbers that occur elsewhere in it.
8. Otherwise `ok`, `passed=True`.

Never raises on bad input (non-string ID or quote → `unknown_id` / `empty_quote`).

## 5. Dependencies
- `ae1.7` store (`resolve`, store order), `ae1.1` ID grammar (`parse_evidence_id`), `ae1.6` line chunks, `ae1.8` findings.
- `rapidfuzz`.

## 6. Acceptance criteria
- [ ] Unit tests for valid, wrong-ID, altered-quote, altered-number, hyphenation, cross-chunk and column cases pass offline.
- [ ] All real citations in the 5 starter `02_claims.json` files checked (reported in `9lz.3`).

## 7. Test plan
| Test file | Case | Expected |
|---|---|---|
| `tests/test_citations.py` | `normalize` | hyphen-joins, dashes, whitespace, case |
| | exact quote | passed, `chunk`, score 100 |
| | quote with `pa-tients` vs chunk `patients` (and reverse), line breaks | passed |
| | OCR typo in chunk, quote corrected one word | passed (score ≥ 90) |
| | unknown ID; empty quote | `unknown_id`; `empty_quote` |
| | rewritten quote | `quote_mismatch` |
| | number changed (82% → 92%) | `number_mismatch`, `missing_numbers=["92"]` |
| | changed number that occurs elsewhere in the chunk | `number_mismatch` |
| | inserted "not" | `negation_mismatch` |
| | quote spanning chunk end and next chunk | passed, `chunk+next` |
| | short quote not a substring | fails |
| | quote longer than a short chunk containing it | fails |
| | code line sub-range ID inside a chunk | resolves, passes on those lines only |
| | table column name quote | passed, `column` |

## 8. Open questions
- Table quotes of cell values not in the 10-row preview fail; could load the sheet later if pass rates show it matters.

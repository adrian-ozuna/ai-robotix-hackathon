# Spec: Spike: chunking quality on the 5 papers

- **Beads ID:** `ai-robotix-hackathon-ae1.8` (file name: `specs/ai-robotix-hackathon-ae1.8-chunking-quality.md`)
- **Epic:** `ai-robotix-hackathon-ae1` · **Architecture:** `notes/architecture.md` § 1 ("Risk to test in step 1: chunking quality")
- **Status:** implemented

> Written **before** implementation. The implementation does only what this spec says.
> If the spec turns out to be wrong, update the spec first, then the code.

## 1. Goal
Measure, on the five starter stores, whether PDF chunks are good units to quote before the model starts citing them: are sentences split across chunks, are captions detected, are two-column pages read in order? Decide what (if anything) to change in the PDF chunker.

## 2. Scope
**In:** a throwaway analysis script (scratchpad, not committed), manual reading of sample pages, a findings section in this spec and in the bead, follow-up beads for any chunker changes.
**Out:** making those changes (follow-up beads).

## 3. Interfaces
None (spike). Reads `output/<paper>/00_store.json`.

## 4. Behavior
Metrics per paper (main PDF, `text` chunks):
1. **Split sentences:** consecutive blocks where block *i* does not end in terminal punctuation (`. ? ! :` optionally followed by a closing quote/bracket or a citation number) and block *i+1* starts with a lowercase letter; reported separately within a page and across pages.
2. **Tiny blocks:** blocks under 20 characters (page furniture, table cells).
3. **Caption detection:** compare detected captions with the captions seen when reading the paper.
4. **Reading order:** read 2 body pages per paper in chunk order and note any out-of-order jumps.
5. **Text quality:** OCR noise, ligatures, hyphenation joins.

## 5. Dependencies
- `ai-robotix-hackathon-ae1.7` (stores built).

## 6. Acceptance criteria
- [ ] Findings note below with examples and numbers.
- [ ] Changes needed to the PDF chunker filed as beads (or "none").

## 7. Test plan
Manual; no code committed.

## 8. Findings
Run 2026-12-08 on `output/*/00_store.json` (main `paper.pdf`, `text` chunks).

| Paper | Text blocks | Median len | Tiny (<20 chars) | Split within page | Split across pages |
|---|---|---|---|---|---|
| 01 Meigs | 305 | 48 | 70 (22%) | 14 | 0 |
| 02 Cohen | 110 | 83 | 27 (24%) | 12 | 0 |
| 03 Strittmatter | 120 | 30 | 54 (45%) | 4 | 0 |
| 04 Parsons | 96 | 77 | 19 (19%) | 6 | 0 |
| 05 Mathys | 760 | 7 | 505 (66%) | 36 | 4 |

**Captions:** all main-text tables and figures detected in all 5 papers, no false positives (incl. Meigs Table 3 continued on p8, Strittmatter `FIG. N.`, Mathys `Fig. N |` and Extended Data Figs 1–10 as labelled `bM` chunks).

**Reading order:**
1. **3-column pages are mis-ordered (must fix).** Cohen (Science) is 3 columns (x≈37/215/393). The 2-column rule reads p2 as b2 col1 → b3 col2 → b4 col3 → b5 col2 → b6 col1 … Meigs (NEJM), Parsons (Science Express), Mathys (Nature) 2-column pages read correctly.
2. **Page furniture interrupts sentences.** Running footers (`3 3 4 | N A T U R E | …`, Mathys p3 b97), the rotated sidebar watermark `on May 7, 2018 http://science.sciencemag.org/ Downloaded from` (Cohen, every page) and NEJM headers sit between the end of the left column and the start of the right one, so a sentence that continues across the column break is separated by furniture.
3. Column/page continuation is the main source of split sentences (e.g. Parsons `p2.b4` "…93.0% of" → `p2.b5` "targeted bases in the 22 tumors (Table 1)"). Blocks are otherwise paragraph-sized; this cannot be avoided by the chunker alone.

**Text quality:**
- Mathys: 66% of blocks are vector-figure labels (axis ticks, gene lists, panel letters) — noise in prompts, not wrong.
- Meigs tables: one block per table row (`rs7903146 TCF7L2 10 Intron 6 T 1.37 1.0×10−48 Saxena et al.10`) — good, row-level citations.
- Strittmatter (1993 scan with OCR layer): typos in the text layer (`assocition`, `alele`, `familil Alzheimer disea`) and garbage blocks from figure images. A model that "corrects" typos in its quote will fail an exact match.
- Line-break hyphens kept by normalization (`pa-tients`, `institu-tional`); ambiguous with real compounds (`cell-type`), so they stay in the chunk text.
- No ligature problems (1 block).

**Decisions / follow-ups:**
- Chunker fix (new bead, P0): column detection for N columns (cluster block x-positions) and page-furniture handling (top/bottom margin bands and rotated/edge blocks ordered last and tagged `meta.furniture`), so column continuations become adjacent chunks.
- Verification gate `9lz.1` (notes added): accept a quote spanning a chunk and its next chunk in store order; compare after removing hyphens and collapsing whitespace; keep fuzzy threshold to absorb OCR typos.
- Understand stage `2s4.5` (notes added): prompt view hides tiny/figure-label blocks (< 20 chars) and furniture; instruct the model to copy quotes verbatim, typos included.

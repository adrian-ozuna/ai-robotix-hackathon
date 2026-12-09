# Spec: README (project document)

- **Beads ID:** `ai-robotix-hackathon-3e1.1` · **Epic:** `ai-robotix-hackathon-3e1`
- **Status:** implemented

## 1. Goal
A judge with their own Anthropic key goes from a clean clone to valid output by following only `README.md`. The README is also the project document the Writeup links to.

## 2. Required content
The competition requirements come from `notes/hackathon.md` and `notes/rules.md` §5c–5f.
1. **What it does:** inputs, outputs, and one command.
2. **Setup:** Python ≥ 3.10, venv, `pip install -e .`. Credentials: the `ANTHROPIC_API_KEY` env var or `ant auth login`. Optional `.env` from `.env.example`.
3. **Run:** one paper folder, a collection folder, and `--no-llm`. Output layout, and the main CLI options.
4. **Environment variables:** every variable with its default (§5d). No keys in the repo.
5. **Models and providers:** the model IDs, the tier each stage uses, and the provider (Anthropic API). The fallback model too (§5c).
6. **How it works:**
   - the stages, and how the system reads papers, data and code;
   - how claims are checked against data (reproduction sandbox), figures (vision) and text (cross-check);
   - the judge, citation verification, dossier and collection summary;
   - guaranteed output.
7. **Time and cost:** per paper and per collection, labelled as estimates from development runs (§5e).
8. **Limitations:**
   - R and other non-Python code cannot be executed;
   - fetching limited to an allowlist (GitHub, Zenodo, GEO metadata), within caps;
   - controlled-access data;
   - the definition flag of reproductions.
9. **Rules compliance:** the folder's files plus public resources the paper cites (5a-ii); no search, and blocked review or correction sources (5b); caches.
10. **Tests:** `pip install -e .[dev]`, `pytest`, offline.
11. **Credits:** libraries used (§5f).

## 3. Not in the README
- The documented failure and the detailed run measurements. They go in the Writeup (3e1.2, 3e1.3), because `notes/` is not in the repository.

## 4. Acceptance
- [ ] Every command in the README runs as written in a fresh clone (verified by 3e1.5).
- [ ] Every env var in `reviewer/config.py` is listed with its default.

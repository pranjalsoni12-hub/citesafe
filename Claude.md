# CiteSafe Engine Directives

## Build & Test Commands
- Run application: `streamlit run app.py`
- Run API: `uvicorn api:app --reload --port 8000` (needs `SESSION_SECRET`, `ENCRYPTION_KEY`, `GOOGLE_CLIENT_ID`, `MEM0_API_KEY`, optional `SERPER_API_KEY` (fallback web search), `ADMIN_EMAILS`, `CITESAFE_DB_PATH`; see `.env`, never commit it)
- Regenerate the homepage tour data: `python3 scripts/make_showcase.py`
- Run evaluation harness: `python -m src.evals`
- Run test suite: `pytest tests/ -v`

## Core Technical Invariants
- Ground Truth: Never verify citations using LLM parametric memory. Ground truth must come deterministically from IndianKanoon retrieval via `src/retriever.py` or the SQLite cache in `src/db.py`.
- Status Taxonomy: Every parsed citation resolves to one of four statuses: green `VERIFIED_GOOD_LAW` (full text on IndianKanoon, proposition compared); slate/sky `UNVERIFIED_REFERENCE`, displayed as "Semi-Verified Record" (the authority is real but its judgment text was not read: cited by a court/tribunal order on IndianKanoon, or found on an official portal or the web; never compared with the brief); amber `MISQUOTED_JUDGMENT`; red `FABRICATED_PRECEDENT`. "Authentic Record" no longer exists (older saved runs are upgraded to Semi-Verified on load). Existence-only runs use `EXISTENCE_CONFIRMED` (green). A citation whose lookup keeps failing after retries (rate limit, timeout, outage) gets NO verdict; it is reported as unresolved and can be retried - never guessed. Misquoted is only ever judged on quoted or attributed text (quotation marks, 'held that'...), never on a bare citation, and only for a DIRECT INVERSION (the court held the exact opposite, backed by a passage that is really in the judgment and a second reviewer's agreement) or a FALSE ATTRIBUTION (the claim's subject appears together in no passage of the judgment). Synthesis, condensation, doctrinal shorthand and nuance are Verified Good Law (Paraphrased); the model classifies (`finding`), the pipeline decides (`verifier.rubric_verdict`).
- Fabricated Rule (`src/evidence.py` `decide_missing`, a pure truth table): Fabricated Precedent only when the IndianKanoon waterfall AND the domain-restricted web check (Serper: indiankanoon.org, sci.gov.in, livelaw.in, scconline.com) both ran and found nothing, for any citation kind (open, neutral or vendor), or the citation format is structurally impossible. If the web check could not run (no SERPER_API_KEY, outage) the answer is 'Could not confirm', never a false red; a reference with no citation at all is also 'Could not confirm'. Later judicial history (overruled/reversed) is intentionally not assessed.
- Evidence integrity (`src/evidence.py` `classify_evidence`): a hit counts as the cited judgment only if party names match its TITLE, its decision year is not after the cited volume year, and its forum is compatible with the cited one (a court citation never matches a tribunal order; Supreme Court vs High Court vs a different High Court must agree). A page that merely mentions the citation is `MENTION_ONLY` and can only ever be Unverified Reference. A sentence is never a case name: `sanitize_case_name` runs before any search.
- Regression rule: every wrong result adds one row to `tests/regression/cases.py` before it is fixed.
- Document categories: a standalone compilation (Category B) is never judged for Misquoted: ask for the brief (human in the loop) or run an existence-only check with no model calls. Secondary (embedded) citations are recorded, never verified, scored or charged.
- State Machine: LangGraph StateGraph manages extraction, cache lookup, IndianKanoon retrieval, semantic verification, and report compilation.
- Cost Boundary: Strictly zero infrastructure and API cost for MVP ($0.00). Use a free-tier LLM (Groq Llama via GROQ_API_KEY, or Gemini Flash), local SQLite, and targeted DuckDuckGo retrieval.
- Comprehensive Evals: The evaluation suite must track dual-layer metrics (Retrieval Recall@1, Hallucination Precision/Recall, Critical False Negative Rate, Faithfulness, and Latency).

## Development Rules
1. Always consult `ARCHITECTURE.md` before implementing or modifying data contracts, node functions, or database schemas.
2. Maintain strict type safety across all node boundaries using TypedDict definitions in `src/types.py`.
3. Verify every module with unit tests under `tests/` before completing a task.
# CiteSafe Engine Directives

## Build & Test Commands
- Run application: `streamlit run app.py`
- Run API: `uvicorn api:app --reload --port 8000` (needs `SESSION_SECRET`, `ENCRYPTION_KEY`, `GOOGLE_CLIENT_ID`, `MEM0_API_KEY`, optional `SERPER_API_KEY` (fallback web search), `ADMIN_EMAILS`, `CITESAFE_DB_PATH`; see `.env`, never commit it)
- Regenerate the homepage tour data: `python3 scripts/make_showcase.py`
- Run evaluation harness: `python -m src.evals`
- Run test suite: `pytest tests/ -v`

## Core Technical Invariants
- Ground Truth: Never verify citations using LLM parametric memory. Ground truth must come deterministically from IndianKanoon retrieval via `src/retriever.py` or the SQLite cache in `src/db.py`.
- Status Taxonomy: Every parsed citation resolves to one of five statuses in three colours: green `VERIFIED_GOOD_LAW` (full text on IndianKanoon) and `AUTHENTIC_RECORD` (found on an official court portal or trusted legal reporter, link returned, not quote-checkable); amber `MISQUOTED_JUDGMENT` and `UNVERIFIED_REFERENCE` (found only on non-official web commentary, manual review); red `FABRICATED_PRECEDENT`. Existence-only runs use `EXISTENCE_CONFIRMED` (green). A citation whose lookup keeps failing after retries (rate limit, timeout, outage) gets NO verdict; it is reported as unresolved and can be retried - never guessed. Misquoted is only ever judged on quoted or attributed text (quotation marks, 'held that'...), never on a bare citation.
- Fabricated Rule: Fabricated Precedent only after the alias cache, the whole IndianKanoon waterfall (citation, party names, acronym-expanded names, party + section + forum) AND the domain-restricted fallback search (indiankanoon.org, sci.gov.in, livelaw.in, scconline.com) find nothing, AND the citation is open/neutral or structurally impossible. Zero evidence for a vendor-only citation (MANU, SCC OnLine, ITR, Taxman, DLT...) is reported as unresolved ('Could not confirm'), never as Fabricated. Later judicial history (overruled/reversed) is intentionally not assessed.
- Document categories: a standalone compilation (Category B) is never judged for Misquoted: ask for the brief (human in the loop) or run an existence-only check with no model calls. Secondary (embedded) citations are recorded, never verified, scored or charged.
- State Machine: LangGraph StateGraph manages extraction, cache lookup, IndianKanoon retrieval, semantic verification, and report compilation.
- Cost Boundary: Strictly zero infrastructure and API cost for MVP ($0.00). Use a free-tier LLM (Groq Llama via GROQ_API_KEY, or Gemini Flash), local SQLite, and targeted DuckDuckGo retrieval.
- Comprehensive Evals: The evaluation suite must track dual-layer metrics (Retrieval Recall@1, Hallucination Precision/Recall, Critical False Negative Rate, Faithfulness, and Latency).

## Development Rules
1. Always consult `ARCHITECTURE.md` before implementing or modifying data contracts, node functions, or database schemas.
2. Maintain strict type safety across all node boundaries using TypedDict definitions in `src/types.py`.
3. Verify every module with unit tests under `tests/` before completing a task.
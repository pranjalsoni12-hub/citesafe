# CiteSafe Engine Directives

## Build & Test Commands
- Run application: `streamlit run app.py`
- Run API: `uvicorn api:app --reload --port 8000` (needs `SESSION_SECRET`, `ENCRYPTION_KEY`, `GOOGLE_CLIENT_ID`, `MEM0_API_KEY`, optional `ADMIN_EMAILS`, `CITESAFE_DB_PATH`; see `.env`, never commit it)
- Regenerate the homepage tour data: `python3 scripts/make_showcase.py`
- Run evaluation harness: `python -m src.evals`
- Run test suite: `pytest tests/ -v`

## Core Technical Invariants
- Ground Truth: Never verify citations using LLM parametric memory. Ground truth must come deterministically from IndianKanoon retrieval via `src/retriever.py` or the SQLite cache in `src/db.py`.
- Status Taxonomy: Every parsed citation resolves to exactly one of three verdicts: `VERIFIED_GOOD_LAW`, `MISQUOTED_JUDGMENT`, `FABRICATED_PRECEDENT`. A citation whose lookup keeps failing after retries (rate limit, timeout, outage) gets NO verdict; it is reported as unresolved and can be retried - never guessed.
- Zero-hit Rule: A citation with zero matching canonical judgments on IndianKanoon (after strict + relaxed search) is `FABRICATED_PRECEDENT`. Later judicial history (overruled/reversed) is intentionally not assessed.
- State Machine: LangGraph StateGraph manages extraction, cache lookup, IndianKanoon retrieval, semantic verification, and report compilation.
- Cost Boundary: Strictly zero infrastructure and API cost for MVP ($0.00). Use a free-tier LLM (Groq Llama via GROQ_API_KEY, or Gemini Flash), local SQLite, and targeted DuckDuckGo retrieval.
- Comprehensive Evals: The evaluation suite must track dual-layer metrics (Retrieval Recall@1, Hallucination Precision/Recall, Critical False Negative Rate, Faithfulness, and Latency).

## Development Rules
1. Always consult `ARCHITECTURE.md` before implementing or modifying data contracts, node functions, or database schemas.
2. Maintain strict type safety across all node boundaries using TypedDict definitions in `src/types.py`.
3. Verify every module with unit tests under `tests/` before completing a task.
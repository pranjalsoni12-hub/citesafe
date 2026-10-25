# CiteSafe: Ground-Truth Legal Citation Integrity Engine
System Architecture, Data Specifications & Design System

## 1. System Pipeline & Topology

[User Legal Brief / Petition]
             │
             ▼
[Node: citation_extractor]
  ├─> Primary: High-speed regex parsing (SCC, AIR, SCR, DHC, Del HC, Neutral Cites)
  └─> Fallback: Gemini Flash structured JSON extraction for narrative styles
             │
             ▼
[Node: cache_resolver]
  ├─> Key: SHA256(case_name_normalized + reporter_normalized)
  ├─> Query SQLite `precedent_cache`
  │     ├─> HIT: Pull canonical metadata and verified ratio (0ms latency, $0.00 cost)
  │     └─> MISS: Route to live retrieval
             │
             ▼
[Node: canonical_retriever] (Cache misses only)
  ├─> Target: `site:indiankanoon.org OR site:main.sci.gov.in`
  ├─> Step 1: Strict search with party names and full citation reporter
  ├─> Step 2: On zero hits, relax query to party names and bench only (Max retries: 1)
  └─> Output: Canonical URL (`/doc//`), official case title, and judgment extract
             │
             ▼
[Zero-hit rule] (no separate node)
  ├─> Target found (title gate passed): Route to `semantic_verifier`
  └─> Zero hits remaining after query relaxation: `FABRICATED_PRECEDENT` (Red)
             │
             ▼
[Node: semantic_verifier] (For retrieved matches)
  ├─> Gemini Flash (temperature=0.0), 3 attempts with 2s/4s backoff on 429 / timeout / invalid output
  ├─> Checks: does the retrieved judgment text support the claimed proposition?
  ├─> Supported: `VERIFIED_GOOD_LAW` (Green); contradicted or unsupported: `MISQUOTED_JUDGMENT` (Orange)
  └─> Gemini still failing after retries: NO verdict - citation goes to `unresolved` (UI: "API connection interrupted; click to retry")
             │
             ▼
[Node: report_compiler]
  ├─> Commit newly validated precedents to SQLite cache
  ├─> Calculate document Citation Integrity Score
  └─> Emit structured JSON payload to Streamlit UI

## 2. Typed Data Contracts (`src/types.py`)

from typing import TypedDict, List, Optional, Literal

CitationStatus = Literal[
    "VERIFIED_GOOD_LAW",
    "MISQUOTED_JUDGMENT",
    "FABRICATED_PRECEDENT"
]

class RawCitation(TypedDict):
    id: str
    raw_text: str
    case_name: str
    reporter: Optional[str]
    year: Optional[int]
    court: Optional[str]
    claimed_holding: str

class VerificationResult(TypedDict):
    citation_id: str
    status: CitationStatus
    confidence: float
    canonical_title: Optional[str]
    canonical_url: Optional[str]
    retrieved_text: Optional[str]
    discrepancy_notes: Optional[str]
    source: Literal["CACHE", "LIVE_SCRAPE"]

class AuditState(TypedDict):
    document_text: str
    extracted: List[RawCitation]
    verified: List[VerificationResult]
    unresolved: List[str]
    retry_counts: dict
    audit_score: float

class EvalRunReport(TypedDict):
    run_id: str
    total_samples: int
    retrieval_recall_at_1: float
    query_relaxation_rate: float
    hallucination_precision: float
    hallucination_recall: float
    critical_false_negative_rate: float
    faithfulness_score: float
    ratio_misalignment_f1: float
    cache_hit_ratio: float
    avg_latency_ms: float

## 3. Database Schema (`data/citesafe.db`)

CREATE TABLE IF NOT EXISTS precedent_cache (
    cache_key TEXT PRIMARY KEY,
    case_name TEXT NOT NULL,
    reporter TEXT,
    canonical_title TEXT,
    canonical_url TEXT,
    holding_summary TEXT,
    is_good_law BOOLEAN DEFAULT 1,
    hit_count INTEGER DEFAULT 1,
    last_verified_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS human_overrides (
    id TEXT PRIMARY KEY,
    cache_key TEXT NOT NULL,
    original_status TEXT NOT NULL,
    overridden_status TEXT NOT NULL,
    advocate_notes TEXT,
    order_doc_url TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(cache_key) REFERENCES precedent_cache(cache_key)
);

CREATE TABLE IF NOT EXISTS eval_metrics (
    run_id TEXT PRIMARY KEY,
    total_samples INTEGER NOT NULL,
    retrieval_recall_at_1 REAL NOT NULL,
    query_relaxation_rate REAL NOT NULL,
    hallucination_precision REAL NOT NULL,
    hallucination_recall REAL NOT NULL,
    critical_false_negative_rate REAL NOT NULL,
    faithfulness_score REAL NOT NULL,
    ratio_misalignment_f1 REAL NOT NULL,
    cache_hit_ratio REAL NOT NULL,
    avg_latency_ms REAL NOT NULL,
    executed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS inquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL,
    message TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

## 4. IndianKanoon Search Contract (`src/retriever.py`)
- Engine: DuckDuckGo search wrapper targeted via domain parameters.
- Primary Query String: `site:indiankanoon.org "" ""`
- Relaxed Query String: `site:indiankanoon.org "Party A" "Party B"` (party names quoted separately; IndianKanoon titles use "vs", so a quoted "A v. B" phrase never matches)
- Extraction Target: Canonical document URL matching `/doc//`, document title, and extract snippet.

## 5. UI/UX Specification & Design System (`app.py`)

### Visual Palette (White / Grey / Blue - Michael Page Corporate Style)
- Canvas Background: `#F8FAFC` (Slate 50)
- Surface Cards: `#FFFFFF` (Pure White) with border `1px solid #E2E8F0` and subtle shadow `0 1px 3px rgba(15, 23, 42, 0.05)`
- Brand Navy (Logo & Primary Headers): `#0F1A57` (Blue Zodiac)
- Brand Blue (Buttons & Interactive Links): `#0055A1` (Endeavour Blue)
- Text Colors: `#0F172A` (Slate 900 for titles), `#475569` (Slate 600 for body/captions)
- Status Badges:
  - Green (Verified Good Law): Background `#ECFDF5`, Border `#A7F3D0`, Text `#065F46`
  - Red (Fabricated Precedent): Background `#FEF2F2`, Border `#FECACA`, Text `#991B1B`
  - Orange (Misquoted Judgment): Background `#FFFBEB`, Border `#FDE68A`, Text `#92400E`

### Component & Layout Requirements
- Top Navigation Bar: Minimalist executive header.
  - Left: "Cite**Safe**" text/SVG logo (`assets/logo.svg`).
  - Subtitle: "Legal Citation Integrity & Precedent Verification".
  - Right: Quick-load sample selector dropdown (`Commercial Appeal`, `Fake Citation Demo`, `Overruled Tax Matter`).
- Split Workbench (2 Columns):
  - Left Column (Input): Styled text area on pure white card, word counter, and `Audit Brief` button styled in `#0055A1`.
  - Right Column (Audit Dashboard): Displays document-level Citation Integrity Score gauge, followed by expandable diagnostic cards styled using the color taxonomy.
- Locked Citation Component (temporary user-testing limit: cards 6+ are locked, first 5 free):
  - Cards 6+ for free users render with an off-white background, dashed slate border, lock icon, and a prominent `#0055A1` unlock button.
- 4 Navigation Tabs:
  1. Document Audit (Workbench)
  2. Eval Benchmark Suite (Tracking all 8 multi-layer metrics against 50 test cases)
  3. Cost & Token Economics (Naive RAG vs CiteSafe router savings)
  4. System Architecture & Fallback Specs
### Phase 2 notes (implemented in `src/extractor.py`, `src/retriever.py`)
- Section 4 queries: strict = `site:indiankanoon.org "<case_name>" "<reporter>"`; relaxed = `site:indiankanoon.org "<case_name>"`; canonical URL = `https://indiankanoon.org/doc/<id>/`.
- `RetrievalResult` (`src/types.py`): `found, canonical_url, canonical_title, snippet, query_used, relaxed, hit_count`.
- `classify_zero_hit(citation)`: subordinate court keyword in `court` -> `UNINDEXED_SUBORDINATE`; else formal reporter/neutral format -> `FABRICATED_HALLUCINATION`; else `UNINDEXED_SUBORDINATE`.

### Phase 3 notes (implemented in `src/verifier.py`, `src/graph.py`, `src/llm.py`)
- `AuditState` gains scratch field `retrievals: Dict[str, RetrievalResult]` (retriever -> verifier hand-off).
- Title gate (`verifier.title_matches`): each cited party needs >=50% of its significant tokens (fuzzy, ratio >= 0.85) in the retrieved title; a mismatch is treated as a zero-hit and triaged Red/Gray. Unnamed citations skip the gate and are capped at confidence 0.6.
- Gemini judges only retrieved text (temperature 0). Precedence: overruled/reversed > proposition mismatch > verified. Gemini failure fails closed (`PROPOSITION_MISMATCH`, confidence 0.0 -> HITL).
- Cache stores case identity + retrieved snippet + `is_good_law`, not the verdict. A hit skips DDG; good-law hits are still checked against the claimed proposition; `is_good_law=0` hits resolve to `OVERRULED_BAD_LAW` without an LLM call. Fabricated/unindexed/pending-review results are never cached.
- `confidence_router`: confidence <= 0.75 (incl. fail-closed 0.0) -> `hitl` node (marks `pending_review`; non-blocking until the UI phase).
- `audit_score` = mean of status weights x 100 (VERIFIED 1.0, UNINDEXED 0.5, MISMATCH 0.25, OVERRULED 0, FABRICATED 0); no citations -> 100.

### Phase 4 notes (implemented in `src/evals.py`, `app.py`, `src/ui_helpers.py`, `data/eval_gold_standard.json`)
- `VerificationResult.evidence_quote: Optional[str]` - verbatim excerpt the LLM says drove its answer; Faithfulness = share of quotes that are exact (whitespace-normalised) substrings of `retrieved_text`.
- Failure semantics: `retriever.SearchUnavailable` (search backend error) is never a fabrication verdict; the citation fails closed (`PROPOSITION_MISMATCH`, confidence 0.0, flagged for review). Router flags confidence <= 0.75 (including 0.0).
- Gold set: 50 records (20 VERIFIED / 10 FABRICATED / 10 OVERRULED / 10 MISMATCH); `alt_canonical_urls` lists extra IndianKanoon documents for the same case; Recall@1 accepts any of them. `reporter_verified=false` marks reporter strings not independently confirmed.
- Metrics (`evals.compute_metrics`): Recall@1 over records with an expected URL; relaxation rate; one-vs-rest precision/recall on FABRICATED; Critical FNR = fabricated predicted VERIFIED / fabricated; mismatch F1; cache hit ratio; avg per-record latency. Zero denominators return 0.0.
- UI: cards are ordered severity-first (Fabricated, Overruled, Mismatch, Unindexed, Verified); first 2 unlocked, 3+ locked preview. `db.list_eval_reports` feeds the run-history selector (aggregates only).

### Phase 5 notes (IndianKanoon API routing, `src/retriever.py`)
- `default_search(query)`: if `INDIANKANOON_API_TOKEN` is set (st.secrets, then env) -> `GET https://api.indiankanoon.org/search/?formInput=<query without site:>&pagenum=0` with `Authorization: Token <token>` (POST retry on HTTP 405); results are mapped to the DuckDuckGo shape (`href=/doc/<tid>/`, `title`, `body`=headline, `docsource`). No token, or any API error -> existing DuckDuckGo path. An empty `docs` list is a valid answer (no fallback). 401/402/403 disable the API for 10 minutes.
- `RetrievalResult.docsource: Optional[str]` (e.g. "Supreme Court of India"); `None` for cache-served results.
- The IndianKanoon API is a commercial service: it is opt-in and DuckDuckGo remains the $0 default (CLAUDE.md cost boundary). The token is never logged or displayed; the sidebar shows connection state only.

### Phase 6 notes (judgment text + Gemini resilience)
- `retriever.fetch_doc_text(url)`: `GET https://api.indiankanoon.org/doc/{tid}/` (same token/User-Agent/SSL as search); the JSON `doc` HTML is converted to text (first 120k + last 30k chars kept). Called in `retriever_node` for the accepted hit; on any failure the search snippet is kept. `RetrievalResult.snippet` is therefore "best available judgment text".
- `excerpts.select_excerpt(text, claim, 12_000)`: deterministic head + tail + claim-keyword-relevant passages (verbatim, `[...]` markers). The verifier sends this excerpt to Gemini and records it as `VerificationResult.retrieved_text` (so `evidence_quote` remains a checkable substring). The cache stores the full fetched text in `holding_summary`; each new brief re-selects an excerpt for its own claim.
- Gemini calls retry twice (2 s, 4 s backoff). Each failure logs the exception class + code/status to stdout (never prompt text or keys); 400/401/403/404 are not retried. After the last attempt the citation fails closed (confidence 0.0, reason in `discrepancy_notes`).
- Limit: a judgment's own text seldom records later overruling; `OVERRULED_BAD_LAW` detection needs "cited by" data (future work).

### Phase 7 notes: definitive 3-verdict engine (supersedes earlier status/triage/HITL statements above)
- Verdicts: `VERIFIED_GOOD_LAW` (authentic judgment on IndianKanoon and its text supports the claim), `MISQUOTED_JUDGMENT` (judgment exists but the claim is contradicted or unsupported), `FABRICATED_PRECEDENT` (zero matching canonical judgment after strict + relaxed search - this includes unreported/subordinate citations IndianKanoon does not hold). `OVERRULED_BAD_LAW`, `UNINDEXED_SUBORDINATE`, Red/Gray triage, `confidence_router`, the HITL node and `pending_review` are removed.
- Product decision: later history is ignored, so a real judgment that was subsequently overruled is shown as Verified Good Law. The benchmark keeps those 10 records (`category: overruled`, expected Verified) and reports accuracy per category so the blind spot stays measurable.
- Network failures never become verdicts: `src/resilience.retry_call` (3 attempts, 2 s / 4 s backoff; 400/401/402/403/404 not retried) wraps Gemini, IndianKanoon search/doc fetch and DuckDuckGo. Exhausted retries put the citation in `AuditState.unresolved`; `graph.retry_unresolved` re-runs only those. The score covers resolved citations only.
- `is_good_law` cache column and the `human_overrides` table remain in the schema but are unused by the engine.
- Score weights: Verified 1.0, Misquoted 0.25, Fabricated 0. Cards: severity-first (Fabricated, Misquoted, Verified); first 5 unlocked with claimed proposition, reasoning and source text.

### Phase 8 notes: "Aged Gazette" frontend (supersedes the §5 visual palette and 4-tab layout)
- Pages (`st.navigation`, top): The Hallucination Problem (default), Audit Brief, Chamber & Craft. The Benchmark / Cost / Architecture views live in a private **Admin Lab** page that is only registered for sessions opened with `?dev=<admin key>` (`CITESAFE_ADMIN_KEY` in secrets/env, default `citesafe_admin_2026`). This is obscurity, not authentication.
- Theme: `src/style.py` (`GAZETTE_CSS`); verdict cards use a coloured left border (Verified `#1E5E3A`, Misquoted `#A25700`, Fabricated `#8B1E1E`). shadcn components (`streamlit-shadcn-ui`, requires Streamlit >= 1.60) are used through `src/ui_kit.py`, which falls back to plain Streamlit/HTML when the package is missing or `CITESAFE_NO_SHADCN=1`.
- `VerificationResult.actual_holding: Optional[str]`: one sentence, from the retrieved text only, shown as "Substantive Holding" beside "Claimed in Brief" on Misquoted cards.
- Public copy lives in `src/content.py`; research figures are quoted from Stanford RegLab/HAI (Large Legal Fictions, 69-88%) and Stanford/Yale (Hallucination-Free?, 17-34%).

### Phase 9 notes: 5-page structure (supersedes the Phase 8 page list)
- Public pages (`st.navigation`, top): Home (default; masthead, story, research stats, exhibits, embedded vetting widget), Vet Citations, Pricing, About, Contact. Admin Lab is a 6th page registered only when `?dev=<admin key>` matches (session-remembered); otherwise no page, URL or developer control exists.
- `views/vetting.py::render_vetting_widget()` is the single console used by both Home and Vet Citations.
- `inquiries` table: Contact form submissions (name, email, message). Listed only in Admin Lab. Pricing tiers are informational: no payment is collected.

### Phase 10 notes: HTTP API (`api.py`, FastAPI) for the Next.js frontend
- `GET /api/health` -> `{"status","version"}`.
- `POST /api/vet`: JSON `{"text"}` or multipart `file` (PDF/DOCX/TXT via `src/documents.py`). Runs `audit_brief`. Response: `{"score": int, "counts": {"verified","misquoted","fabricated"}, "verdicts": [{"verdict","citation","title","claim","actual_holding","reason","url"}], "unresolved": [str]}`. Verdicts are severity-first. Citations whose lookup kept failing carry no verdict and are listed in `unresolved`. Errors: 400 bad file, 413 text too long, 422 empty text, 503 upstream API unavailable.
- `POST /api/contact` `{"name","email","message"}` -> row in `inquiries`; 201 `{"status":"received"}`.
- CORS: `http://localhost:3000`, `http://127.0.0.1:3000` only. No auth or rate limit yet.

### Phase 11 notes: LLM provider (Groq first, Gemini fallback)
- `src/llm.py::get_client()` returns an OpenAI-compatible Groq client (`https://api.groq.com/openai/v1`, model `GROQ_MODEL`, default `openai/gpt-oss-120b` (the llama-3.x models were not offered to the project's Groq account)) when `GROQ_API_KEY` is set (st.secrets, then env); otherwise the Gemini client; otherwise None. Both expose `client.models.generate_content(model, contents, config)` -> `.text`, so `judge()` and the extraction fallback are provider-agnostic; JSON output schemas are unchanged (`_Judgement`, `_GeminiCitation`).
- LLM calls retry 3 times (2 s, 4 s) and honour `Retry-After` up to 30 s; a citation whose judgement keeps failing gets no verdict (unresolved).
- Cost boundary: Groq free tier (rate limits apply) or Gemini free tier; no paid infrastructure.

### Phase 12 notes: evidence selection and Groq throughput
- Groq free tier: every chat model measured at ~8,000 tokens/minute (x-ratelimit headers), so model choice does not change throughput. Default model `openai/gpt-oss-20b` with `reasoning_effort=low`; `src/llm.py::_TokenWindow` plans calls under `GROQ_TPM` (default 7000) instead of hitting 429s.
- `fetch_doc_text` returns whole judgments (5M-char sanity cap). `select_excerpt` (default 8,000 chars, `CITESAFE_EXCERPT_CHARS`): head without citation-list boilerplate, operative tail, concluding-language paragraphs (extra weight in the last 20%), then rare-keyword/acronym matches; all passages verbatim.
- Cache: a `holding_summary` under 2,000 chars is a search snippet and is refetched when a document fetcher exists; texts over 500k chars are not cached.

### Phase 13 notes: streaming, parallel vetting, human recheck
- `POST /api/vet-stream` (SSE, `src/vetstream.py`): `progress {current,total,citation,message}`, `citation_resolved {data: verdict}`, `citation_unresolved {citation,name,case_name,reporter,claim,reason}`, `completed {score,total,good_law,misquoted,fabricated,unresolved[]}`, `error {status,message}`; `: ping` comments every 10 s keep proxies from dropping the socket. Citations run concurrently (`asyncio.Semaphore(4)` here; `CITESAFE_CONCURRENCY` threads inside the LangGraph nodes). Every per-citation failure is isolated (`graph.vet_citation` / `_retrieve_one` / `_verify_one` never raise) and becomes `unresolved`.
- Verdict objects now carry `case_name` and `reporter` so a human can correct them.
- `POST /api/vet-citation {case_name, reporter, claim, fresh}`: human-in-the-loop re-verification of ONE citation after the advocate fixed a typo. Taxonomy unchanged (still exactly three verdicts, or unresolved); this is an optional recheck, not a review bucket.
- `src/vetcache.py`: in-memory verdict cache (24 h, 2,000 entries, key = normalized case + reporter + claim + provider:model) so the same draft gives the same verdicts; Verified/Misquoted only; `fresh=true` bypasses it. `CITESAFE_VERDICT_CACHE=0` disables.
- With the IndianKanoon API the party-name query runs first (the strict citation-string query never matched), strict is the fallback.
- CORS: explicit origins + `https://*.vercel.app` regex (+ `CITESAFE_CORS_ORIGINS`).

### Phase 14 notes: accounts, quotas, encrypted history, memory, PDF (Phase 1 of the product roadmap)
- **Identity**: the browser obtains a Google ID token (Google Identity Services); `POST /api/auth/google` verifies it server-side (signature, audience = `GOOGLE_CLIENT_ID`, issuer, expiry, `email_verified`) and returns our session JWT (HS256, `SESSION_SECRET`, 7 days) used as `Authorization: Bearer`. Admin = verified email in `ADMIN_EMAILS` (default `pranjalsoni12@gmail.com`): unlimited units. Every route that spends quota (`/api/vet`, `/api/vet-stream`, `/api/vet-citation`) and all history/PDF/memory routes require a token; only `/api/health`, `/api/auth/google`, `/api/contact` are public.
- **Quota**: a new user gets `CITESAFE_TRIAL_UNITS` (default 1) draft units. A brief with N citations costs `ceil(N/8)` units, reserved atomically (`UPDATE users SET units_used = units_used + ? WHERE email = ? AND units_total - units_used >= ?`) after extraction and before any lookup; insufficient units -> `quota_exceeded` event, nothing spent. Refunded when a run fails fatally, yields no verdict at all, or is interrupted by a restart. Hard cap of 300 citations per run for everyone.
- **Schema additions** (same SQLite file; path = `CITESAFE_DB_PATH`, else `/data/citesafe.db` when `/data` exists, else `./citesafe.db`; WAL + busy timeout):
  - `users(email PK, name, units_total, units_used, created_at, last_login_at)`
  - `runs(run_id PK, user_email, status, created_at, completed_at, citations_total, units_charged, score, good_count, misquoted_count, fabricated_count, unresolved_count, domain, rechecks, brief_enc, title_enc, results_enc)`; index on `(user_email, created_at)`.
- **Encryption at rest**: AES-256-GCM (`src/crypto.py`), key from `ENCRYPTION_KEY` (32 bytes, base64/hex), random 96-bit nonce per value, `user_email|run_id` as associated data. Encrypted: brief text, title, all results (case names, claims, holdings). Plaintext: ids, owner email, timestamps, counts, score, status, derived `domain`.
- **Runs** outlive the HTTP connection: a background worker (`src/runs.py`) vets citations concurrently, persists each result, and the SSE response is only a view of it. `GET /api/history/{id}` returns the stored state (poll while `running`). Events add `run_started`, `quota_exceeded`; verdicts and unresolved events carry a stable `id`; verdicts gain `court`.
- **Endpoints**: `POST /api/auth/google`, `GET /api/me`, `GET /api/history`, `GET /api/history/{run_id}`, `DELETE /api/history/{run_id}`, `GET /api/runs/{run_id}/pdf`, `GET /api/me/insights`, `DELETE /api/me/memory`. `POST /api/vet-citation` gains optional `run_id` + `citation_id` to update the stored run.
- **Mem0** (hosted, `MEM0_API_KEY`, `user_id = email`): after a run, derived facts only (domain, courts, precedents checked, flagged citations), never brief text or claims; failures never affect vetting.
- **PDF** ("Seal of Trust", reportlab): header with score/timestamp, Table of Authorities, comparison blocks, audit footer. The audit note states what was and was not checked (AI-assisted comparison against IndianKanoon text; later judicial history not assessed).
- The shared `precedent_cache` (public judgment names, titles and text, keyed by case and never by user) stays plaintext: it holds public law, not a user's brief, claims or results. Everything user-specific lives in the encrypted `runs` rows.

### Phase 15 notes: authority hierarchy (primary vs secondary), vendor citations, party-search qualifier
- **Pages**: `documents.load_document` keeps page numbers (PDF: plain + `layout` text per page; TXT/pasted: form-feed pages or one page; DOCX: one page). `extract_text` is unchanged.
- **`src/compilation.py`**: `parse_compilation(doc)` returns primaries and secondaries. PRIMARY = a Table-of-Authorities / grid row (serial no. + `A v. B` title + citation, optional date and proposition), rejoined by serial number across line and page breaks. SECONDARY = a citation (reporter string or `MANU/..` id) found in a primary's body segment that is not itself a primary; stored with `found_in_primary_case`, `page_number`, `quoted_context`, `role`, `status_flag = INTERNAL_REFERENCE_OK`. Secondary citations are never verified, scored, charged or called Fabricated. No grid detected -> `hierarchy = "flat"` and every citation is primary (previous behaviour).
- **Exact JSON** (`GET /api/history/{run_id}/authorities`): `total_primary_authorities`, `total_secondary_citations`, `authorities[]` (`entry_type`, `serial_no`, `canonical_title`, `citation`, `court_forum`, `decision_date`, `page_found`, `claimed_proposition_summary`, `secondary_citations_embedded[]`). Stored encrypted in the run state as `authorities`; an `authorities` SSE event carries it right after `run_started`.
- **Retrieval order** (`retrieve_canonical`): Attempt 1 exact reporter citation (skipped for vendor citations `SCC OnLine` / `MANU/`); Attempt 2 both party names (+ year range on the API); Attempt 3 parties + year + forum. Fabricated only when every attempt fails.
- **Contract changes**: `VerificationResult` gains `match_basis` (`CITATION` | `PARTY_NAMES` | `PARTY_YEAR_FORUM`) and `citation_confirmed` (the cited string appears in the retrieved judgment text). Verdicts stay exactly three; "Verified via party search" is a qualifier shown when `citation_confirmed` is false (with "(vendor citation not indexed)" for SCC OnLine / MANU). Verdict objects gain `serial_no`, `match_basis`, `citation_confirmed`, `vendor_citation`.

### Phase 16 notes: document categories, human in the loop, acronym-aware waterfall, safer Fabricated rule
- **Document category** (`src/doctype.py`): `CATEGORY_A_PLEADING` (petition, appeal, plaint, written statement/submissions, pasted narrative) or `CATEGORY_B_COMPILATION` (a recognised Table of Authorities and no pleading markers such as PRAYER/GROUNDS/IN THE ... COURT). Subject area: Income Tax, Indirect Tax, Commercial Arbitration, Company Law / Insolvency, IP, Criminal, Constitutional, Family, Commercial, Civil, General.
- **Human in the loop**: a Category B upload with no brief and `mode != existence_only` emits `needs_brief_context {message, total, document_analysis(hitl_status = PAUSED_NEEDS_BRIEF), authorities}` and stops: no units charged, no run saved. The client re-submits with a second file `brief` (propositions are taken from the brief's sentences that mention each authority; authorities cited only in the brief are added) or with `mode = existence_only`.
- **Existence-only runs** call no model: each authority is `EXISTENCE_CONFIRMED` (with link and match basis) or listed as unresolved "Could not confirm". Summary `{mode, confirmed}` replaces the score (`score` is null); PDF titled "Citation Existence Report". Same unit rule as a normal run.
- **Acronyms** (`src/acronyms.py`): table-driven (tax, authorities, states, company/banking); used by the title-match gate (both sides) and Tier-2 queries.
- **Waterfall**: Tier 1 exact citation (skipped for proprietary reporters: MANU, SCC OnLine, ITR, CTR, Taxman, DLT, Comp Cas); Tier 2 party names as written then acronyms expanded; Tier 3 private party + statutory section + forum + year.
- **Fabricated rule (supersedes the Zero-hit rule)**: Fabricated Precedent only if every tier finds nothing AND (the citation has an open/neutral form IndianKanoon indexes, OR the citation is structurally impossible: future year, pre-reporter year, volume/page 0). Zero hits on a vendor-only citation, or a name with no citation, is not a verdict: it is reported as unresolved "Could not confirm: check this citation" (recheckable, never scored). Verdicts remain exactly three. Judge/bench cross-checks are not performed (benches are not extracted).
- **Naked citations** take their party name from the three sentences either side, or the sentence holding their `[n]` footnote marker (`name_source = "context"`).
- **`GET /api/history/{run_id}/analysis`**: `document_analysis` + flat `authorities[]` (`appearance_type` PRIMARY_AUTHORITY | EMBEDDED_SECONDARY_REFERENCE, `statutory_acronyms_resolved`, `reporter_info`, `search_queries` tier 1-3, `preliminary_verdict`).


## Phase 17: Self-healing lookup, five statuses, alias cache
- `src/fallback.py`: runs only after the IndianKanoon waterfall finds nothing. Domain-restricted search (DuckDuckGo adapter, same queries a Google CSE would take): an `indiankanoon.org/doc/{id}/` link -> fetch the full text and verify as normal; an official portal or trusted reporter -> re-query IndianKanoon by `title:` -> else `AUTHENTIC_RECORD` with the source link; any other site -> `UNVERIFIED_REFERENCE`. A result must match the party names and carry the citation string or year.
- `citation_aliases` table (src/db.py): normalized citation -> case name, Kanoon doc id, source url, kind. Checked before any search. Kanoon hits never expire, Authentic Record 30 days, Unverified Reference 7 days; Fabricated and failures are never stored.
- Score weights: Verified 1, Authentic Record 1, Unverified Reference 0.5, Misquoted 0.25, Fabricated 0 (`src/graph.py` SCORE_WEIGHTS, mirrored in `citesafe-web/src/lib/score.ts`).
- A citation with no quotation marks or attributive phrase ('held that', 'observed that'...) is not tested for Misquoted: located = Verified Good Law with a note, no LLM call.
- Limits: up to 10 UNIQUE citations = 1 draft (unit; was 8 before Phase 34); more = further drafts; admins have no cap; ordinary users keep a 300-citation abuse guard. Non-citation noise (MoRTH, Arbitral Tribunal...) is filtered before counting.
- API JSON uses `case_name` (not `canonical_title`) for authority titles; no user-facing text says "canonical".
- Web fallback search: Serper.dev (Google results). Set SERPER_API_KEY (Railway variable / local .env); without it the fallback is off and behaviour is as before it existed. DuckDuckGo is no longer used for the fallback (it returned nothing for site:-restricted queries when tested live).


## Phase 18: Evidence integrity and the outcome truth table
- `src/evidence.py`: `forum_plausible`, `classify_evidence` (JUDGMENT_FULL_TEXT / OFFICIAL_RECORD / MENTION_ONLY / NONE) and `decide_missing` (FABRICATED / NOT_CONFIRMED). Used by `graph._retrieve_one` and `fallback.resolve` so first pass and fallback agree.
- `sanitize_case_name` (src/extractor.py) is the single validator for case names; a sentence never reaches a query. A Table of Authorities needs a heading or column header; numbered paragraphs are never rows.
- Each verdict carries an `evidence` block; `scripts/probe.py` explains any decision. Regression corpus: `tests/regression/`.

- Cache gates (`src/cachecheck.py`): `citation_aliases` and `precedent_cache` hits are re-validated on read with the same title/year/forum gates as a fresh search and purged if they fail; every API start sweeps both tables the same way. `scripts/purge_caches.py [--db] [--match] [--all] [--yes]` clears by hand; `scripts/probe.py --db` reproduces a poisoned cache.

- Hard gate (`verifier.unvouched_result`, the only door to the proposition checker): a retrieved document decided after the cited volume year, from an incompatible forum (docsource, title suffix or document header: tribunal for a court citation, another High Court, Supreme Court vs High Court) or flagged mention-only returns Unverified Reference with the lead note and never calls the model.

- Leads are hints: an AUTHENTIC/UNVERIFIED alias never stops the IndianKanoon waterfall (it only saves the web call when IndianKanoon finds nothing); UNVERIFIED aliases last 1 day and are swept at every start. Recall: a `title:` tier (distinctive opening words of the private party + forum + date window) runs before Tier 3 because plain queries are drowned by orders that cite a landmark case. Cache-served verdicts say so in `evidence.from_cache`.

- Quotation accuracy: quoted text is judged on legal substance. Spans found in the judgment (>=90% overlap) = `verbatim` with no model call; otherwise the model classifies `paraphrased` (Verified Good Law, note "Substantively accurate; minor variations from reported text.") or `distorted` (Misquoted Judgment), judged against `focused_excerpt` (the passages that discuss the quote), not a generic head/tail excerpt. `evidence.quotation_accuracy` is null when nothing is quoted. Live finding: with the generic excerpt the 20B model rubber-stamped an INVERTED quote as paraphrased; with the focused passages it classified original/inverted/absurd quotes correctly.

- Quotation accuracy applies to every Verified and Misquoted verdict: quoted words, else the asserted proposition sentence (`proposition_target`). Near-verbatim (>=90%) = verbatim (no model call); supported = paraphrased; contradicted or off-subject = distorted. Bare references, Fabricated, Unverified, Authentic and gate-blocked results carry null. If IndianKanoon is configured but failing (quota/auth/outage) and the stand-in search finds nothing, the citation is unresolved (lookup failed), never judged.

- Vendor citations (Phase 19): IndianKanoon queries strip corporate suffixes from quoted phrases and never treat a public body written out in full as the private party (the cause of a false Fabricated for "National Highways Authority of India v. Pune Sholapur ... Co. Ltd."). If a vendor citation still finds nothing, Serper is asked for the bare citation and a party pair is accepted only when it sits immediately before the citation string; that case is then looked up on IndianKanoon through the normal gates. A conflicting brief name gives Unverified Reference. Verdicts carry `brief_location` ("[Brief: Page 4, Line 18]" / "[Brief: Page 2, Para 5]"); bare references get `quotation_accuracy: reference_only`; Groq `json_validate_failed` (HTTP 400) is retried with a varied call, quotes are escape-instructed and max_tokens >= 800.

## Phase 20: Citing-document pivot, "Mentioned in" coordinates, Judicial Mention
- `acronyms.normalise_abbreviations` spells out IndianKanoon title abbreviations (Commr., I.T, Pr., Dy., Govt...) on both sides of `title_matches`: "CIT v. Amitabh Bachchan" now matches "Commr.Of I.T-I.Mumbai vs Amitabh Bachchan".
- `src/pivot.py`: when the waterfall finds no judgment, the orders that cite the authority are read; the party pair printed immediately before the citation (`fallback.pair_before`) is used to re-query IndianKanoon (title/forum/year gates unchanged). Not found: the best citing order becomes `evidence.corroboration` and the amber result is shown as "Judicial Mention / Semi-Verified Record" (status stays UNVERIFIED_REFERENCE). Web-only mentions keep "Unverified Reference".
- Coordinates: Page / blank-line Para / Line, "Mentioned in: ..."; a repeated citation is one card with `brief_locations` (card dropdown, PDF inline with " | ").
- Prompts: legal tests and statutory conditions are judged on the rule stated, not on which party won.

## Phase 21: Authentic Record retired
- Four statuses. An official-portal/trusted-reporter hit, a court order that cites the authority, or a web mention all give `UNVERIFIED_REFERENCE`, displayed as "Semi-Verified Record" (`fallback.OFFICIAL_NOTE`, `evidence.judicial_mention_note`). `userdb.upgrade_legacy` rewrites old saved `AUTHENTIC_RECORD` verdicts on load.
- Summary chips in declining safety: Verified Good Law, Semi-Verified Record (only if >= 1), Misquoted Judgment, Fabricated Precedent (always).
- Every PDF ends with the Auditing Taxonomy & Legend (verdicts + quotation accuracy scale) above the Automated Verification Audit.

## Phase 22: Web-named Kanoon documents
- `fallback.resolve_kanoon_doc`: when the IK waterfall and the citing-document pivot find nothing, Serper (`site:indiankanoon.org "<distinctive name>" "<citation>"`, then `"<A>" vs "<B>"`) names up to 3 candidate documents; each is fetched directly via the IK API and accepted only if its own text shows the cited case (title names both parties, decided not after the cited year, header forum fits, header does not list the reporter with another number). Accepted -> normal proposition audit and a permanent KANOON alias (citation -> doc id, re-validated on read).
- PDF: legend pills coloured per status; cards sorted by Sr. No.; `location_text` normalises every stored location form.

## Phase 23: Semi-Verified card layout
- Card face: "Cited in order: <citing case> (<court>, <date>)", "Location: Para N" (the order's own printed paragraph), "Context", and "Read Judgment Excerpt on IndianKanoon (Para N)". The link uses a real `#p_N` element when the document has several, else a text-fragment anchor on the citation (IK pages held in one block have only `p_1`).
- "Also found in other legal sources (X)": publisher + linked title only (`fallback.external_sources`, recognised publishers, title must carry every distinctive party word). Advisory footer at the bottom of every Semi-Verified card and PDF entry.

## Phase 24: Case name first, ranked sources, audit wording
- Cards (web + PDF): line 1 = case name (bold), line 2 = "Sr. No. N • citation". "Attestation" is retired: the PDF section is "Automated Verification Audit" and every page footer carries the liability disclaimer (`report_pdf.DISCLAIMER`).
- `fallback.external_sources`: four queries (open, tier-1 sites, tier-2 sites, "judgment"), accept case pages or commentary that carries the party words AND the citation (never a page titled for another case), rank Taxmann > SCC Online > LiveLaw > Bar & Bench > CaseMine > vLex > Manupatra > others, show up to 4 (one per publisher first).

## Phase 25: List-formatted briefs
- `extractor._holding`: a numbered/lettered/bulleted item (or table row) citing ONE authority gives that authority the whole item as its proposition (dash, colon and `;` never truncate it; a leading title+citation is dropped). An item citing several authorities is split like prose. A title-only claim in a `;`-run falls back to the sentence's lead-in only if that asserts something. The previous-sentence borrow never takes a sentence that holds another citation. `_MAX_HOLDING` = 900.
- `extractor.content_words` / `MIN_CONTENT_WORDS`: what is left of a claim after party pairs, citations, lead-ins ("this position is supported by the following authorities") are removed. `verifier.tests_proposition` treats fewer than 4 such words as a title (bare reference, Reference Only), whatever spelling of the party names the claim uses.
- `compilation._parse_flat`: when a citation repeats, the occurrence that says most (content words) supplies the claim; all locations stay listed.

## Phase 26: Evidence-gated Misquoted
- Prompts open with the impartial-auditor directive; the model returns `finding` (supports | paraphrase | not_addressed | inverted | alien_subject), not a verdict.
- `verifier.rubric_verdict`: inverted counts only with a passage (contradicting or supporting quote) that is in the judgment and shares claim words, then `confirm_inversion` (an independent second reviewer) must agree; alien_subject counts only when no 1,500-character window of the judgment covers >= 40% of the claim's subject words (`best_window_coverage`); everything else is Verified Good Law (Paraphrased). A snippet can never prove absence; a missing finding never accuses.
- Tests: `tests/regression/test_rubric.py` (NTPC and Rekhi guards, evidence gates, directive text); `tests/_fakes.accusing` builds a rubric-compliant accusation for fakes.

## Phase 27: Entity clustering and billing
- `src/entities.py`: `party_key` (distinctive words of each side, abbreviations expanded, corporate tags and table headings dropped), `near_citations` (same reporter series, at most one number differs: page, volume or year), `same_entity`, `cluster_indices`. Order-independent; two decisions between the same parties in different series, or differing in several numbers, stay separate.
- `compilation.cluster_entities` runs at the end of `parse_compilation` and `merge_with_brief`, so billing (`userdb.units_for(len(citations))`), the Table of Authorities and the report all see the same M. `Parsed.raw_mentions` records N; `run_started` carries `raw_mentions`. The lead citation is the most-cited, table-sourced on ties; `meta[id]['variants']` = `[{citation, count, in_table, locations}]`.
- `graph.vet_entity`: variants are tried until one resolves exactly (`match_basis == CITATION` or header-confirmed). Scenario A: the valid variant is audited, the rest become `discrepancy = {kind: internal, valid, typos}`. Scenario B: a judgment found by party names whose header lists a near-miss citation (`registry_citation`) returns `kind: external`, a Semi-Verified Record with no audit; Accept re-verifies through `POST /api/vet-citation` (same entity, no new credit). Scenario C unchanged.
- `extractor`: DLT's own `65 (1997) DLT 166` shape is recognised; `TABLE_HEADERS` (Principle, Case, Date...) never prefix a party name (`_case_name` also stops at a `|` cell boundary).
- Labels: brief pinpoints "Mentioned in brief: Page X, Para Y, Line Z"; citing order "Cited in order:". PDF: "Internal Discrepancy Detected" / "Potential Citation Typo Detected" blocks, diagnostic cards for unchecked and fabricated authorities.
- Tests: `tests/regression/test_entities.py`, `tests/test_api.py::test_typo_twins_of_one_authority_are_one_entity_and_one_credit`.

## Phase 28: Typo gate, export lock, discrepancy always attached
- `graph.vet_entity`: `discrepancy = {internal, valid, typos}` is attached whenever a judgment was read for an entity cited under several strings and the header does not contradict the chosen one, whatever the path (live, alias or the precedent cache, whose retrieval has no match basis: the cause of the missing banners in run 405d0413). Semi-Verified / Fabricated entities carry none.
- External typo = `discrepancy.kind == "external"`, `action == "required"`; `vetstream.is_pending`. `runs.summarize` returns `pending` and `score: None` while any is open; `userdb.save_state` stores counts without the score; `/api/runs/{id}/pdf` answers 409 and `report_pdf.build_pdf` raises while pending.
- `POST /api/vet-citation`: resolving a pending card never uses the recheck allowance. Accept = normal recheck of the registry citation. `strict_original` = `graph.verify_original` (IndianKanoon exact-citation query whose hit must carry the string in its own header, then the web check by the citation string; nothing -> Fabricated with the diagnostic, kind `declined`), 1 draft unit reserved first (402 quota payload, admin free, refund on an unresolved lookup), added to the run's `units_charged`; the response carries `units_left`.
- Web: badge "Typo Detected - Action Required", chip "Action Required", `ScoreGauge` "Score Pending", disabled export with the hint; `VerdictCard` buttons Accept Suggestion & Verify / Keep Original Citation.
- Tests: `tests/test_typo_gate.py`, warm-cache cases in `tests/regression/test_entities.py`.

## Phase 29: Pending without a flag, build stamp
- `is_pending` (server `vetstream`, web `lib/score.ts`): `UNVERIFIED_REFERENCE` + `discrepancy.kind == "external"`. Resolving a card replaces its verdict, so older saved runs (no `action`) are covered too.
- `/api/health` returns `commit` (`RAILWAY_GIT_COMMIT_SHA`, 7 chars); the web footer (`BuildStamp`) shows "web <VERCEL_GIT_COMMIT_SHA> · api <commit>" and turns amber when they differ (a frontend and API deployed from different commits: the old frontend scores a typo card at half weight and offers an export the new API refuses with 409).
- Export button: disabled, greyed, tooltip "Resolve pending citation typos to unlock export"; Keep Original surfaces every failure on the card.

## Phase 30: Corrected-citation trail and paired labels
- `api.vet_one`: accepting a pending external typo stamps the new Verified/Misquoted verdict with `original_citation` and `discrepancy = {kind: corrected, original_citation, locations, verified_citation, court}`, all from the stored card; an ordinary recheck of the same citation keeps it. It is never pending and never changes the score.
- Web and PDF banner "Citation Corrected During Audit"; Verified cards read "Claimed in brief:" then "Court Held:" ("Note:" when reference-only).

## Phase 31: Quote grounding and redline
- `src/diff_engine.py` (stdlib only): `tokenize` (case/punctuation/quote-style insensitive, punctuation never a difference), `best_match` (inverted-index coarse buckets, top windows refined with `SequenceMatcher` on words; deterministic), `classify_quote` (0.95 / 0.40), `word_diff` (ops + escaped `diff_html`: `<del class="diff-del ...">` words only in the judgment, `<ins class="diff-ins ...">` words only in the brief), `anchor_of` (last printed paragraph marker `(15)` / `15.` before the position; line within it), `holding_snippet` (passage best covering an unquoted claim's distinctive stems, preferring the model's supporting quote when it is really in the judgment).
- `verifier.verify_citation`: quoted claims are graded by `quote_checks` (all Verbatim -> Verified, no model); otherwise the model still judges the substance and the rubric alone decides Misquoted. Result fields: `quotation_accuracy`, `source_anchor`, `diff_html`, `diff_ops`, `judgment_holding_snippet`, `is_direct_quote`, `quote_ratio`, `quote_checks`. A quote under 0.40 shows its anchor as "Closest passage in the judgment".
- API: verdict dicts carry the fields; `/api/vet` also returns `items: CitationVerificationItem[]` (the four CiteSafe verdict names; quotation accuracy Verbatim / Paraphrased / Altered / Distorted / Fabricated Quote / Reference Only).
- Web `QuoteDiffCard` renders ops as React text (never innerHTML); PDF `report_pdf._quote_grounding` uses reportlab markup with the same colours; `.diff-del/.diff-ins` print CSS in `globals.css`.
- Snippets and locators: `snap_to_sentences` / `extract_passage` widen a passage to whole sentences (abbreviation-aware: v., Ltd., Co., Ors., Sec., Art., No., para(s)., Anr., Govt. and initials such as U.P.); no clean boundary within 120 characters behind gives a leading "...", and a cut tail a trailing "...". `anchor_of` prefers the printed paragraph number, then a structural heading (ORDER, JUDGMENT, CONCLUSION, HELD, SUBMISSIONS ... within 1,500 characters), then a relative position (Near Beginning ... Near Conclusion); `anchor_label` prints "Para 3, Line 1" / "Heading: [ORDER], Line 4" / "Unnumbered (Near Conclusion), Line 212" on the web card and in the PDF.
- `scripts/sweep.py`: the live 26-citation regression sweep (17 real, 8 fabricated, the Sunbeam trap).

## Phase 32: Typo recovery, Ratio Unconfirmed, taxonomy tooltips
- Fuzzy typo recovery (`graph.fuzzy_suggestion`, `src/fuzzy.py`): a Fabricated outcome is re-examined with candidates from the exact citation string, each party name searched alone in a window of years, and reporter + page + year. A candidate needs a fuzzy party match on BOTH sides (difflib ratio >= 0.80 per distinctive word) and a header that prints the cited citation (misspelt name: `discrepancy.kind == "name"`, audited normally, non-gating) or a near-miss of it (`external`, the gated Typo card). `discrepancy.suggested_citation` / `suggested_case_name` feed the web "Did you mean ...?" banner. When IndianKanoon's header carries no reporter citation there is no evidence to suggest from and nothing is guessed (no web fallback by decision).
- Decisions on a run are applied to the run as stored at that moment under a per-run lock (`api._run_lock`), so overlapping decisions cannot undo each other.
- Tier 3 `RATIO_UNCONFIRMED` (`verifier.RATIO_UNCONFIRMED_NOTE`): the model's own `finding == "not_addressed"` (rubric agreeing, no measured quote similarity) on a real authority. Score weight 0.5 (`graph.SCORE_WEIGHTS`, `runs.summarize`, `lib/score.ts`; a parity test guards the web copy), `quotation_accuracy == "unconfirmed"` (pill "Citation Exists · Holding Unverified"), no anchor / snippet / redline. A rejected accusation (inverted or alien with no evidence) and a reply without a finding remain Verified Paraphrased.
- Web: `InfoTip` (portalled, fixed-position popover so cards and overflow containers never clip it) with `GLOSSARY` text for every verdict, quotation badge and the Ratio Decidendi / Quotation Accuracy titles. PDF: amber `#D97706` / `#FFFBEB` for Ratio Unconfirmed; the "Citation Corrected During Audit" callout is an amber box and the card header and table row carry "[Typo Corrected]".

## Phase 33: Targeted retrieval for long judgments
- `src/retrieval.py` (stdlib, in memory, no model): `verifier.CHAR_THRESHOLD = 15_000`. A judgment up to it reaches the model whole. A longer one is indexed into paragraphs (`paragraphs`: numbered blocks, fragments merged, blocks over 1,500 characters split at sentence ends) and reduced to a window: quoted words via `diff_engine.best_match` (word n-gram inverted index), stated or paraphrased claims via BM25 over stemmed distinctive terms, statutory provisions (`Article 16(4)` -> `art16_4`, weight 2) and acronyms, scaled by co-occurrence coverage. The top 1-3 paragraphs whose coverage reaches 0.5 (and at least two distinct terms) are kept, each with its neighbouring sentence, capped at 1,200 words (`CITESAFE_WINDOW_WORDS`). With none confident the structural anchors are used: the operative conclusion (last 10-15 paragraphs) and the headnote / syllabus when present.
- `verifier.verify_citation` feeds `build_context(...)` to `judge` and `ratio_of` (never an arbitrary front slice). `retrieval.corroborated` is the gate for Ratio Unconfirmed: the model's `not_addressed` demotes a card only when neither a confident paragraph nor the headnote / conclusion carries the claim's terms; otherwise the card stays Verified Paraphrased with the "confirm the pinpoint" caution. `excerpts.select_excerpt` remains for other callers.

## Phase 34: Compliance pages, unified pricing, upload limits
- `citesafe-web/src/lib/content.ts` is the single source for prices, limits and contact details: Trial Scan (first 2 unique citations, free), 1 Draft Pass Rs 99 (10 unique citations), 5 Drafts Bundle Rs 399 (50), 11 Drafts Pro Bundle Rs 799 (110), extra-citation add-ons 1-5 Rs 49 / 6-10 Rs 99 / 11-15 Rs 149 / 16-20 Rs 199, `UPLOAD_LIMITS` (10 MB, 50 pages), `ENTITY` (CiteSafe, Jhansi, Uttar Pradesh - 284003; support@ / grievance@citesafe.in), `REPORT_ERROR_MAILTO`. Read by the Pricing grid, Terms, Refund, Contact and the upload box.
- Engine: `userdb.UNIT_CITATIONS = 10` (one pass = up to 10 unique citations; entities are already de-duplicated). `documents.MAX_PAGES = 50`: PDFs by real page count, Word / text at 3,000 characters per page; a longer brief is rejected before any model call. The 2-citation trial gate and the pause-after-10 unlock flow are copy only until payments go live (the existing beta free draft now covers up to 10 unique citations).
- Pages: `/terms`, `/privacy` (DPDP Act 2023; describes the real storage: encrypted, kept until the user deletes it, no CiteSafe training, third-party processors named by role; no 24-hour purge and no zero-training promise because the product does neither), `/refund`, `/contact` (details, form, four-step upload troubleshooting with a pre-filled mailto). Footer links all of them.

## Phase 35: Draft terminology and strict refund model
- Units are "drafts" in every visible string (`draftsFor` in `lib/content.ts`: 1-10 unique citations = 1 draft, 11-20 = 2, 21-30 = 3; a case cited many times is one citation). Tiers: Trial (first 2 unique citations), 1 Draft Pass Rs 99, 5 Drafts Bundle Rs 399, 11 Drafts Pro Bundle Rs 799; extra citations unlock in blocks of 5 (Rs 49 / 99 / 149 / 199). Pause-after-10 and the 2-citation trial gate remain copy only until payments go live.
- Refund policy (`app/refund/page.tsx`, constants in `REFUND`): passes are non-cancellable and non-refundable once allocated, unused drafts never expire and are not convertible to cash; money is returned solely for an unrecoverable technical processing failure (unprotected file, <= 10 MB, <= 50 pages, fatal extraction error or timeout), claimed within 72 hours from the registered email with a transaction ID, a full error screenshot and a description; Step 1 immediate Scan Retry Credit, Step 2 full refund of that draft audit within 5 to 7 business days to the original source. Duplicate charges are reversed automatically (a payment error, not a refund); no recurring debit.

## Phase 36: Ratio signalling, derived two-badge taxonomy, eager commentary
- `retrieval.principle_signals`: five families of judicial signalling patterns (bench opinion, settled law, rule framing, adoption / rejection of a submission, statutory scope) boost a paragraph in `bm25_rank` (x1.2 per family, max x1.6); one-line decrees never rank; an OPENING paragraph is skipped only when it is explicit factual narrative (`is_factual_narrative`: dates, appointments, filings, appearances) and signals nothing, never by position alone; when the boosted pool has no confident paragraph the plain BM25 ranking is used (`_confident_paras`) before anything can become Ratio Unconfirmed; `closest_passage` supplies the nearest text for a 'Principle Not Found' card. `verifier._RATIO_GUIDE` gives the model the same categories as examples and tells it to weigh an operative bench holding above a historical survey or obiter remark.
- `src/taxonomy.py` (`derive` / `attach`, never raises, every key always present) derives `analysis` from the engine verdict: Misquoted is the red 'Contrary Ruling', Ratio Unconfirmed the amber 'Principle Not Found', Semi-Verified and Fabricated 'Not Assessed'. Saved before this existed? `userdb.upgrade_legacy` fills it on load.
- `src/commentary.py`: `vetstream.vet_all` (and `api.vet_one` on a recheck) embeds up to four links in `analysis.external_resources` before the card is emitted (20 s cap, never fails a verdict, cached per case, skipped for Fabricated cards and when no search service is configured). The web card and the PDF show them upfront; there is no button and no endpoint.
- Commentary query (`commentary.build_query`): the first distinctive party, suffix-stripped and quoted, plus the trusted sites; both parties institutional -> the unquoted title + the report citation core (`fallback.short_citation`) or the year. Matching stays strict (`_in_context`, `_all_names`): a page naming only the distinctive party (a dealer, a politician) is dropped unless the other party in full or the citation is also shown; an institutional pair is kept only with the citation AND both names.

## Phase 37: Operative ratio vs ultimate disposition
- `retrieval.is_disposition` recognises short outcome sentences in Indian appellate forms (SLP dismissed / as withdrawn, Criminal Appeal stands dismissed / allowed, Rule discharged / made absolute, Section 11 or arbitration petition disposed of, no ground to interfere, decree upheld) and is false for ANY paragraph carrying ratio-signalling wording (`bench_opinion` no longer fires on 'we find no ...'). `bm25_rank` skips dispositions; `rubric_verdict` ignores a disposition quote as evidence of an inversion; all three comparison prompts carry `_DISPOSITION_RULE` (operative doctrine vs formal disposition; the outcome is never evidence).
- Passage snapping: `diff_engine.sentence_spans` / `_cut_to_limit` cut an over-long passage at a sentence end (else a clause break), never mid-word; `retrieval.closest_passage` narrows the nearest paragraph to the best-matching sentence and its neighbours. PDF commentary lines read `[Label] Title · domain` with the bracketed label kept whole.

## Phase 38: Case Assist (Scenario A / B RecommendationCard)
- `src/case_assist.py`: for a Ratio Unconfirmed / Principle Not Found card, `retrieval.best_paragraph` (TF-IDF cosine over the cited judgment's own paragraphs; dispositions and opening narrative never qualify; no embedding model) decides Scenario A (>= `SCENARIO_A_THRESHOLD`, right case wrong pinpoint: the operative paragraph and its number) or Scenario B (the proposition, never the party names, is searched with `doctypes:` filters in tiers Supreme Court, the cited High Court, other High Courts; every hit is fetched, must be `corroborated` and itself reach the threshold; first tier with a hit wins, bench strength orders it, one alternate in a drawer; no hit, no card; always the due-diligence disclaimer).
- The model only rewords the extracted excerpt (`make_draft_fn`); a draft quoting anything not in the excerpt, or any failure, falls back to the verbatim template, never a dropped card. Calibration: `scripts/calibrate_case_assist.py` (live).
- One schema (`RecommendationCard`, `lib/types.ts`) for all four types; only the two scenario types are emitted. `vetstream.case_assist_for` runs eagerly (45 s cap, silent), `api.vet_one` on rechecks; `v["case_assist"]` always present (legacy runs get `[]`). Web: `RecommendationCard.tsx` (copy, dismiss, drawer); PDF: `_case_assist`. Fortify (omitted companions, unpleaded grounds, `is_fortify_enabled`) is deferred. `anchor_of` now counts a paragraph marker at the offset itself.
- Calibration (live, `scripts/calibrate_case_assist.py`, 5 landmark claims against all 5 judgments): a claim against its OWN judgment scored 0.293 (Ambica, duress / no-claim certificate) and 0.171 (Inder Singh Rekhi, limitation) and 0.10-0.59 overall, while cross pairs reached 0.523. Lexical cosine cannot separate a heavily paraphrased rule from shared legal vocabulary, so no cutoff is clean. `SCENARIO_A_THRESHOLD` is locked at 0.38: a false pinpoint sends counsel to the wrong paragraph, whereas a miss only falls through to Scenario B, which still returns a fetched, corroborated authority. Scenario A is therefore deliberately rare.
- Phase 38b (report a03d18b4): Scenario B no longer queries raw sentences. `case_assist.legal_terms` distils the claim (heading words first, multi-word phrases before single words, argument preambles / party acronyms / dates / drafting filler removed, every term a substring of the claim; an optional model pass is validated the same way) and `_rungs` queries the top three terms (phrases quoted) then the single best one, per court tier (<= 6 searches). A replacement must carry the ISSUE (the top terms together, `corroborated` + similarity), not every fact of the paragraph. Scenario A must be a whole sentence (`retrieval.is_complete_sentence`) that itself carries the claim's terms, else it falls to B. The PDF prints the whole card (`report_pdf._case_assist`: formulation, draft box, disclaimer, alternates) and never repeats a passage the card above it shows. Live check on the Classic Motors claim: Supreme Court tier returned 3 hits, none qualified; the Delhi High Court tier returned a fetched, corroborated authority.

## Phase 39: Document Hygiene & Polish
- `src/hygiene.py`: read-only, deterministic (no model, no network, not charged) scanners over the brief's own text: model-output leftovers and markdown (`ai_artifact`, never inside quoted text), placeholders, party-term / "Hon'ble" nomenclature consistency (sentence-initial capitals ignored), statutory format ("Section 16 clause 3" -> "Section 16(3)", "Sec." / "u/s" -> "Section", "of Constitution" -> "of the Constitution", "sub section"). Findings `{kind, severity, text, location, suggestion}` (location through `diff_engine.anchor_of`), at most 100, never rewrite the brief.
- `runs.run_worker` scans the brief (or the document when there is no separate brief) after verification into `run["hygiene"]` (kept through rechecks and aborts; legacy runs `[]`) and emits it on `completed`. Web: collapsed `HygienePanel` under the results; PDF: a "Hygiene notes" section before the audit seal.

## Phase 40: Original brief view
- The submitted text is kept per run, page by page (`documents.source_payload`, JSON in the encrypted `runs.brief_enc`): the pleading when a brief came with the compilation, else the document itself. `compilation.numbered_source` numbers it by the SAME rule as `_location` (Page None for one page, Para = nth blank-line paragraph, Line inside it), so every "Mentioned in brief: Page / Para / Line" reference points at exactly one line (property-tested over many offsets). `userdb.get_source` / `GET /api/history/{run_id}/source` return `{kind, legacy, text, pages}`; runs saved earlier return their flat text as one page with `legacy: true`.
- Web: `SourcePanel` (collapsed "View Original Brief / Pleading", lazy-loaded per run, read-only, Para / Line gutters, Copy Full Brief) and a `SourceNavContext`: each card's "Mentioned in brief" reference is a button that opens the drawer at that line and highlights it. Reloading or reopening a run from Past briefs fetches it again from the server.

## Phase 41: Universal Case Assist, uniform resolution, three-block card
- Bug fixed: the Case Assist result used to be written into the card dict by a worker thread that outlived `wait_for`, AFTER `citation_resolved` was emitted and while `run_worker` stored the same dict, so the stored run and PDF had the card and the browser did not. Now `vetstream.vet_all` emits the card with `case_assist_status: "pending"`, runs the assist on a deep COPY (90 s cap) and sends a `case_assist` event `{id, status, cards, notice}`; `run_worker` stores it under the lock and `completed` is never sent before the last assist. Commentary uses the same copy-then-merge pattern. `api.vet_one` resolves inline.
- Every Ratio Unconfirmed / Principle Not Found card always resolves (`case_assist.resolve`): `found` (cards) or `none` with `NO_AUTHORITY_NOTICE` (or `UNAVAILABLE_NOTICE` when the source failed). Saved runs load with the same guarantee (`userdb.upgrade_legacy`; a run that ended never keeps `pending`).
- `case_assist.distill(claim, case_name)` -> `{rule, provisions, terms}` for any branch of law: strips the card's party names, dates, headings and procedural framing ("Petitioner contends", "learned counsel argued", "It is submitted by the Respondent that"), extracts generic statutory provisions (Section / Article / Order ... Rule, any Act) and ranks legal terms. `search_terms` adds the cited provision and optional canonical doctrine terms from a model pass, which only widen the SEARCH; hits are still accepted only when they carry the claim's OWN issue terms together (similarity >= 0.38, complete sentence, `corroborated`).
- Web: `case_assist` event handled in `lib/api.ts` / `VerificationConsole`; `CaseAssistBlock` always mounts for unconfirmed cards (skeleton, recommended precedent with draft box, or the uniform banner). Cards are three blocks: CLAIMED IN BRIEF (with the clickable location), WHAT THIS JUDGMENT ACTUALLY RULED (closest passage indented beneath), RESOLUTION / CASE ASSIST. Commentary is a collapsed "Practice Notes & Articles (N)" accordion at the bottom. The PDF mirrors the blocks, the banner and the accordion's name.

## Phase 42: Principle test, three disqualifiers, Verification Audit
- Root cause of a valid citation (Boghara) turning Ratio Unconfirmed: some judgments are stored with a blank line after EVERY printed line, so `retrieval.paragraphs` produced ~1,000 one-line "paragraphs"; the claim's terms never sat together in one, so corroboration, the context window and the closest passage all failed (and the passage opened mid-sentence). `paragraphs()` now detects hard-wrapped text and joins its lines back into real paragraphs (numbered markers, sentence ends after 250 characters, page numbers dropped).
- The prompts ask one question (`_PRINCIPLE_TEST`): does ANY paragraph, ratio or obiter, endorse, define or apply the claimed principle? New findings `counsel_only` (A) and `rejected` (B) beside `not_addressed` (C); the model no longer writes a macro summary (`actual_holding` only for an inversion). The earlier "operative holdings only" wording that made the model discount reasoning paragraphs is gone.
- The pipeline decides (`verifier.decide_principle`, `retrieval.attribution` / `principle_evidence` over the WHOLE judgment): a claim-bearing paragraph the bench adopts anywhere (or a counsel submission it accepts within three paragraphs) is Verified, whatever the model said; Ratio Unconfirmed only as COUNSEL_SUBMISSION, REJECTED_OR_DISTINGUISHED or ABSENT; a verbatim match inside a counsel / rejected paragraph is no longer proof (`_not_the_courts_words`); a strict inversion with quote and second reviewer stays Contrary Ruling.
- `audit` on every compared card (`verifier.make_audit`, `taxonomy.audit_for` for older runs): {outcome, reason, title, explanation, paragraph, passage}. Web and PDF block 2 is "VERIFICATION AUDIT" ("Principle Verified in Judicial Reasoning" with the paragraph, or the reason it failed); the macro summary is gone. Case Assist authorities carry a qualified `https://indiankanoon.org/doc/{id}/` link (`case_assist.canonical_doc_url`), on web and in the PDF.

## Phase 43: Authority Auditor and Premium Fortifier
- `src/authority_auditor.py`: later treatment of the SPECIFIC proposition. `retriever.ik_search_with_dates` runs `<treatment ORR terms> citedby: <doc id>` (IndianKanoon requires `citedby` as the last token); later judgments only, subordinate courts dropped, at most `MAX_CITING`, cached per cited document for 30 days. `windows` reads [N-1, N, N+1] around each paragraph naming the case (citation, parallel citations from the header, or BOTH parties), keeps only sentences about the case (or referring back to it), drops counsel's arguments and rejected pleas (`retrieval.attribution`) and negations. `can_overrule` is the pure hierarchy gate; `decide` turns one model answer into a label only when the excerpt's wording and the gate back it. Delivered as an `authority_audit` event like Case Assist; `api.vet_one` re-audits on a recheck.
- `case_assist.find_supporting`: Supreme Court judgments that state the proposition, largest bench then latest, excluding the cited and citing cases; the auditor audits the chosen alternative once.
- `src/premium_fortifier.py`: document level, after verification, before `completed` (`fortifier` event, `run["fortifier"]`). Ground from the model only when its factual anchor is verbatim in the draft; insertion point from the draft's own words (`anchor_of`); authority from `find_supporting` and audited; drafting format from the document (`drafting_format`), checked by `format_ok` and `_faithful`, else the deterministic template.
- Web: `AuthorityAuditBlock` (Good law status, safe / do-not-cite, nested alternative) inside each card; `FortifierBlock` last. PDF: GOOD LAW STATUS block per card, Premium Fortifier section last; the seal and attestation no longer say later history is not assessed.
- Live check (2026-10-21): Bhatia International was first missed (cited-by ranking put the overruling judgment outside the five read, and short-form references were ignored). Fixes: cited-by searches by the case's short name, Supreme Court first, ranked by treatment words in the search headline; a short name ('Bhatia International (supra)') counts once the full reference is in the same judgment; a judgment that only RECORDS an overruling ('the Constitution Bench ... overruled', `reported_only`) is never shown as the overruling judgment: `find_actor` traces the larger bench that did it (BALCO for Bhatia), else the card says "records that a larger bench overruled" with no alternative. Bench strength is what IndianKanoon's header lists (BALCO lists 4 of its 5 judges), shown as such.

## Phase 44: Static Legislative Registry (statutory supersession)
The auditor reads at most five later judgments, so a holding an amending statute took away (Saw Pipes on 'public policy' after the 2015 Arbitration Amendment) was reported "No adverse treatment found". `src/statutory_registry.py` is checked first, in `authority_auditor._audit`, before any cited-by search.
- Curated legal content, the one exception to "ground truth from IndianKanoon": each `StatutoryOverride` names the amending Act, its number, commencement, the substituted provisions, the transition rule and the post-amendment Supreme Court judgment that recognised the change, every fact confirmed on IndianKanoon (Ssangyong doc 95111828, para 12: the Saw Pipes / Western Geco expansion "has been done away with", amended s.34 applies to s.34 applications made on or after 23.10.2015; Mayavti Trading doc 43502055: s.11(6A) and the SBP / Boghara preliminary-issue categories; Katta Sujatha Reddy doc 64833870: 01.10.2018 commencement, substituted s.10 substantive and not retrospective). An unconfirmed entry ships `active=False`.
- Multi-issue guardrails (`screen`): an entry holds ISSUES. A clause of the claim triggers one only with a topic anchor, the forum anchor (if any), a BROAD marker of the pre-amendment standard, no restrictive marker of the amended view ('cannot re-appreciate', 'only if', 'confines ... existence of the arbitration agreement'), no non-trigger ('readiness and willingness'), and no acknowledgement of the amendment anywhere in the claim ('2015 Amendment', 'unamended', 'Ssangyong'). Patent illegality on a domestic award is codified in s.34(2A): a neutral note, never red. Boghara's duress / discharge-voucher holding has no Section 11 anchor and is never caught.
- Identity: IndianKanoon id, report citation or BOTH parties, never a short name; the Specific Relief entry is a class rule (High Court or Supreme Court, decided before 01.10.2018 per the IndianKanoon title).
- Decision: red (`SUPERSEDED_BY_STATUTE`) only when the screen triggers AND one dedicated model call, carrying the `statutory_alert` block and the cited judgment's own relied-on paragraph, answers SUPERSEDED_BY_STATUTE with `affects_user_proposition` (`decide_statutory`). The citing-window prompt never carries the alert. A confirmed hit spends no cited-by credits; the nested alternative is the entry's post-amendment governing authority; `do_not_cite_for` / `safe_to_cite_for` are the triggered and surviving clauses. A screen that triggers without the model's agreement, or a note issue, runs the standard path and adds a neutral `statutory_note`.
- UI: solid red badge (web `bg-red-600`, PDF `#DC2626` fill), statutory note line in both.
- Statutory call is proposition-only (`STATUTORY_EXCERPT`): given the cited judgment's own paragraph, the model read its support as "not adverse" (Saw Pipes public policy 1 of 4); proposition-only it confirmed 24 of 24 triggers, rejected 18 of 21 negative controls, and the 3 it got wrong ("public policy only if fundamental policy ...", the amended law itself) the screen already bypasses. Each issue carries its own `override` text for the alert and the analysis (the whole entry notice buried the Section 11(6A) change).
- Auditor fixes found in the same live check (regression tests first): (1) `decide`: a doubt, reference or disagreement on a DIFFERENT point (`affects_user_proposition` false) never labels unless the gate is ELIGIBLE (then Partially Overruled); (2) "legislatively overruled" / "by virtue of the non obstante clause" is the supersede family, never overrule, and when the registry covers a case and cleared the proposition, a supersession found in citing windows is on another point (N.N. Global quoting "Boghara Polyfab ... legislatively overruled" made Boghara's duress holding a Bench Conflict); (3) a later judgment that RECORDS an overruling ("which overruled it", "was overruled", reported wording anywhere in the window) is never the actor, and `find_actor` accepts only a judgment whose own words overrule (IndianKanoon lists 2 judges for Bhatia, so Hardy Exploration's 3 passed the gate and was named instead of BALCO).
- Live panel (2026-10-21): Saw Pipes public policy SUPERSEDED (no cited-by search, Ssangyong as current law); Saw Pipes liquidated damages NO_ADVERSE (5 checked); Boghara duress / discharge voucher NO_ADVERSE (5 checked); Boghara Section 11 accord and satisfaction SUPERSEDED (Mayavti); Bhatia OVERRULED by BALCO.

## Phase 45: End-to-end QA fixes (live panel, 2026-10-21)
Live panel: a Section 34 petition (arbitration + contract), a specific-performance plaint, IBC Section 7 submissions; IndianKanoon kill-switch armed (never fired); Groq's 200,000 tokens/day cap was reached mid-panel, which is itself finding 3.
- P0 (tests first, `tests/regression/test_qa_end_to_end.py`): one verdict per proposition (Saw Pipes cited for public policy and liquidated damages kept only one claim: `_parse_flat` and `cluster_entities` both kept "the occurrence that says most"); no score when nothing was checked (draft C scored 100 with three unresolved); daily model cap fails fast and stops follow-on work; later treatment never silently missing (unchecked audits printed nothing in the PDF; a window saying "overruled" that no model read printed "No adverse treatment found"); one follow-on queue per run with the time limit running from when work starts; claims tidied ("…, as held in." fragments); CORROBORATED pinpoint-not-confirmed instead of a green card whose reason says "not located"; the structural long-judgment window carries the closest passage (Associate Builders' rule was the closest passage yet absent from the model's window: reproduced on the real judgment).
- P1: adverse status first (red bar, solid red badge top right, Good Law Status under the claim); structured supersession record (Amending Act / In force / Provisions / What changed / Applies to / Current law); coverage line on every block; short "Safe / Do not cite for"; redline legend "in the judgment, missing from your quote / in your quote, not in the judgment", one-line change summary, open by default for <= 8 changed words; nested alternative with a coloured left rule; padded PDF badges; hygiene notes as a table; PDF legend Part 4 Good Law Status; narrow / non-breaking spaces normalised ("Part?I"); one name, Fabricated Precedent, on the table and the card.
- Fortifier: forum detection and a forum -> prerequisite -> gap -> hook prompt; novelty gate (cause of action, relief, already pleaded); section numbers kept only when the draft or the authority's judgment states them.
- Not yet re-run live (Groq daily cap): the three drafts; the Partially Overruled / Bench Conflict alternative route remains unit-tested only.
- Live rerun of draft A (same day, after the fixes): Saw Pipes split into two propositions on one card, public policy SUPERSEDED_BY_STATUTE and liquidated damages Verified with NO_ADVERSE (5 checked); the daily cap was reached again mid-run and failed fast (255 s instead of 512 s; "Daily AI verification limit reached; retry after 19:42 IST"; no score; the Fortifier said why). Two more fixes, tests first: an audit skipped for the cap is 'not checked', never blank (Bhatia's card said nothing); a reading of the judgment the pipeline rejected (an inversion no passage backs, or the second reviewer vetoes) keeps its Verified (Paraphrased) verdict but never prints the rejected 'the court held the opposite' notes under it (the Saw Pipes s.74 proposition read "the plaintiff must prove the damages suffered" on a green card); and a card whose adopting paragraph the pipeline located no longer adds "the exact point was not located".

## Phase 46: Persistent proposition cache (tokenomics)
- `src/propcache.py` + `db.proposition_cache` (`CREATE TABLE IF NOT EXISTS`, created by `init_db`): one judgment cited for one proposition is judged once per 30 days (`TTL_DAYS`), across users and restarts. Waterfall: in-memory `vetcache` -> `propcache.get_verdict` -> judgment-text cache / IndianKanoon -> model; a fresh model verdict is stored (`put_verdict`). Later treatment: `propcache.get_audit` before the follow-on queue (a hit takes no slot and no budget), a completed block stored (`put_audit`); the key carries the Static Legislative Registry's version, so a registry change redoes every audit registry-first.
- Exact wording only: key = citation string (else case name) + SHA-256 of the normalised claim (case name removed; case, punctuation, spacing ignored) + provider:model (+ whether the proposition was tested). No similarity threshold: 'is' vs 'is not' never share a verdict.
- Confidentiality: no client wording in plaintext (hash + `crypto.encrypt_json`, aad = the key); per-brief fields (`citation_id`, `discrepancy`, `resolved_citation`, `sources`) never stored and rebuilt per brief. Every hit passes `cachecheck.entry_ok` (a different party on the same citation misses). Stored: Verified / Ratio Unconfirmed / Misquoted with a judgment URL and `citation_confirmed is not False`; never Fabricated, Semi-Verified, typo or unresolved, never an unavailable audit. A cached audit keeps its own checked date. `fresh=True` bypasses and overwrites; a gate rejection deletes the citation's rows (`delete_citation`).
- A further proposition whose lead verdict came from a cache is still judged: `vetstream.judgment_of` reloads the text (judgment cache, else one fetch of the card's own document).
- Billing unchanged (a cached authority is still one credit). `CITESAFE_PROPOSITION_CACHE=0` disables (the test suite does; cache tests opt in). Tests: `tests/regression/test_proposition_cache.py`.

## Phase 47: Tokenomics forward compatibility (paid tier, PostgreSQL)
- Limits from the environment: `GROQ_DAILY_TOKEN_LIMIT` (`llm._DayBudget`, rolling 24 h on real `usage.total_tokens`; unset / empty / 0 = unlimited, the provider's TPD 429 stays the stop) refuses the call that would pass it before any request and holds the provider under the same daily cap a TPD 429 sets (`resilience.set_daily_limit`; `retry_call` never retries a daily-limit `APIUnavailable`). `GROQ_TPM=0` = no per-minute window (unset keeps the free tier's 7000; before, 0 meant a 1,000 TPM throttle). Per process: a restart starts a fresh count.
- Cache before cap: `vetstream.audit_eligible` (was `audit_qualifies`) no longer tests the daily cap; every eligible card and further proposition is queued and `finish_audit` reads `propcache.get_audit` first (a hit is `done` whatever the cap); only a miss tests the cap (`time_left` 0: 'not checked'). The API recheck serves a cached check under the cap and stores a fresh one. Verdicts were already cache-first. Case Assist and the Fortifier (not cached) keep their cap gate.
- Streamlit parity: `audit_brief`'s `cache_node` reads `propcache.get_verdict`, `compiler_node` stores the verdicts the model just judged and attaches a cached later-treatment block (read-only: the Streamlit path never starts a live audit). The eval harness passes `use_proposition_cache=False` (it measures the model, not a replayed verdict).
- Portable SQL in `src/db.py` and `src/propcache.py`: every query through `db.execute` (`db.sql` maps `?` to the driver's paramstyle, `%s` for psycopg); dates computed in Python (`utc_stamp`, `age_days`: the proposition-cache TTL is `updated_at >= cutoff`, the alias TTL is computed from `created_at`); no `julianday` / `datetime('now')` / `rowid` (eval reports carry a microsecond `executed_at`); booleans as booleans; upserts `ON CONFLICT ... DO UPDATE` with table-qualified self-references. DDL, PRAGMAs and `executescript` stay per-backend in `get_connection` / `init_db`. Still SQLite-specific elsewhere: `src/userdb.py` (one `rowid`). Tests: `tests/regression/test_tokenomics_forward_compat.py`.

## Phase 48: PostHog telemetry
- Web: `citesafe-web/src/components/PostHogProvider.tsx` (wraps the app in `layout.tsx`; inert without `NEXT_PUBLIC_POSTHOG_KEY`): manual `$pageview` per route change (`useSearchParams` inside Suspense), `person_profiles: "identified_only"` and no `identify()` (visitors anonymous), session replay with `maskAllInputs` and `blockSelector: .ph-no-capture`. `VerificationWorkspace` carries `ph-no-capture`, so a client's brief, citations, verdicts and report are never recorded. The privacy page names PostHog.
- API: `src/telemetry.py` (`POSTHOG_API_KEY`, `POSTHOG_HOST`; no key = no-op, nothing built; never raises; constant distinct id `citesafe-api`, person profile off; flushed at exit). `llm.OpenAICompatClient.complete` emits `api_call_made` after a SUCCESSFUL Groq call with `model` and the provider-reported `prompt_tokens` / `completion_tokens` / `total_tokens` only (absent = omitted), never a prompt, reply, user or run. The test suite clears the variables and resets the module (conftest), so it never reaches the network. Tests: `tests/test_telemetry.py`.
- The `phc_` key is public but lives only in the gitignored `.env` / `citesafe-web/.env.local`; hosts need `NEXT_PUBLIC_POSTHOG_KEY` + `NEXT_PUBLIC_POSTHOG_HOST` (Vercel) and `POSTHOG_API_KEY` + `POSTHOG_HOST` (Railway).

## Phase 49: Universal clarity upgrade (2026-10-24)
Principle: a busy lawyer scans every output in seconds; no friction when the reasoning is right; every rule structural (no case, party or brief named). Tests: `tests/regression/test_clarity_upgrade.py`.
- Quotes: a green card's quotation is Paraphrased (no redline, one excerpt box with the judgment's paragraph, `quote_note`) unless `diff_engine.operator_change` finds a changed negation count, modal or number (Altered, with the redline). Near-verbatim quotes that drop a 'not' are Altered.
- One card layout on web and PDF: claimed, (adverse status), Court Held, the judgment's excerpt, Verification audit, Good Law Status, Recommended authorities, further propositions, commentary. No COUNSEL'S SUMMARY column; Misquoted follows the same order. Section names shared (`src/report_labels.py` / `citesafe-web/src/lib/labels.ts`).
- Good Law Status: coverage names a registry Act only when it bears on the case; `later_treatment` (held / effect) from the same per-window call, faithfulness-gated; `proposition_or` for Safe / Do not cite.
- Fortify Your Brief: four parts (gap, strategic impact, authority + verbatim ratio, copy-ready pleading); forum from category or cause title, never 'not stated'; the draft's timeline in the prompt; limitation and jurisdiction grounds checked (section confirmed; dates in the draft, period stated, arithmetic) before they are suggested; paragraphs rendered as paragraphs (`src/textfmt.py`).
- Extraction and lookup: dockets and decision dates are metadata (`docket`, `decided_on`) or, after a party pair, a reporter-less citation; lookup adds party + docket, party + decision date and party + legal phrase without the reporter year.
- Case Assist: also for Semi-Verified (replacement only), Pinpoint Not Confirmed and weakening later treatment (chained after the audit, also on recheck); the web renders it from server data like the PDF. Commentary per card must be about the brief's legal point (`commentary.on_subject`).
- Hygiene: an open "Brief Hygiene Notes" table on the web, matching the PDF.
- Telemetry (same day): synchronous PostHog delivery, `$ai_generation` with `$ai_*` token fields, a terminal log line per call, browser `debug: true` (remove once ingestion is confirmed).

## Phase 50: Langfuse tracing (metadata only)
- Skill: `.claude/skills/langfuse` (installed from github.com/langfuse/skills, markdown only; `skills-lock.json` pins it). SDK `langfuse>=4.18,<5` (5.x needs Python 3.11; 4.x has the same OpenTelemetry-based API). Move to 5.x when Python is upgraded (metadata attributes become JSON-encoded; masking hook is the same).
- `src/tracing.py`: no `LANGFUSE_PUBLIC_KEY` / `LANGFUSE_SECRET_KEY` = no tracing (pass-through helpers, nothing built or imported). Env: `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (EU `https://cloud.langfuse.com`, US `https://us.cloud.langfuse.com`, or self-hosted), optional `LANGFUSE_SAMPLE_RATE`, `LANGFUSE_TRACING_ENVIRONMENT`; release = the Railway commit.
- No client content, three layers: (1) at the source `input` / `output` are dropped and metadata is an allowlist of low-cardinality keys; (2) at export `mask_spans` (`mask_otel_spans`) deletes any input / output / prompt / completion / content attribute and any other metadata key; (3) exceptions are caught by `tracing.observation`, never by the SDK (whose context manager copies `str(exc)` and the stack trace into span events and the status, out of any mask's reach): only the class and an HTTP code are recorded. `LANGFUSE_CAPTURE_CONTENT=1` lifts (1) and (2) for local SYNTHETIC runs only. The account is `tracing.user_id` (keyed hash), never the e-mail.
- Tree (verb-first names, as the best-practices page asks; keep them stable, dashboards and evaluators key on them): `run-verification` (session = run id, tags admin / mode:..) > `vet-citation` > `retrieve-judgment` (retriever; tier reached), `verify-proposition` > `generate-completion` (generation: model, parameters, token usage; one per attempt, ERROR with class and code on failure), `judge-propositions`, `audit-authority`, `assist-case` (chains; cache hit/miss, treatment label), plus `scan-hygiene`, `fortify-brief`, and the integrity score as a numeric score. Pool threads carry the context (`tracing.attach` in `graph._pmap`). Flushed at API shutdown. Groq only (Gemini is not instrumented).
- Tests: `tests/test_tracing.py` (including a real run through the API: tree shape, session, no brief text anywhere).
- Live audit (2026-10-24, `python3 scripts/trace_audit.py run`): one SYNTHETIC run (real pipeline and Langfuse export; IndianKanoon, Groq HTTP, Mem0, PostHog faked or blanked; environment `audit`, tag `synthetic-audit`; no client text) is fetched back with `langfuse-cli` and checked against the best-practices page (20 checks: tree, types, names, model / usage / parameters, environment, release, session, hashed user, tags, error logging, noise, the integrity score, and a leak search for the brief's words, a probe string and the e-mail). Result 19/20; fixed from the first audit: names made verb-first (`run-verification`, `generate-completion`, `audit-authority`, `assist-case`, `scan-hygiene`, `fortify-brief`). Open: cost (Langfuse has no price definition for `openai/gpt-oss-20b`: a project setting, not code), generation latency on a real Groq call (the mock answers instantly), thinking text (withheld on purpose: it derives from the brief), root input / output (withheld on purpose). Synthetic traces stay in the `audit` environment (delete with `langfuse-cli api traces delete-many`, filtered to it).
- Follow-up (same day): a zero-price model definition for `openai/gpt-oss-20b` (Groq free tier) was created in the Langfuse project (`models create`, match pattern `(?i)^openai/gpt-oss-20b$`; the project setting, not code: replace it with real prices when the paid tier starts), so every generation that reports usage now carries a cost. The root observation now has a counts-only input / output (`tracing.summary`: 'verify 2 citations (full)' / '2 citations (1 verified, 0 misquoted, 1 fabricated, 0 unresolved) · score 50'): integers and fixed words only, and the export mask keeps an input / output attribute ONLY if it matches that exact format (a near miss with one extra word is deleted). Live audit 20/20 (`python3 scripts/trace_audit.py run`).

## Phase 51: Golden evaluation set and its runner
- `tests/eval/golden_dataset.json` (v1.0.0, 41 records: 10 core, 15 adversarial, 11 edge / OOD, 5 regression replays): realistic brief snippets, each graded on three independent axes (citation status, precedent status, quotation accuracy) plus flags (`typo_pending`, `single_entity`, `injection_ignored`). Per record: `also_acceptable` (other defensible answers, they pass), `must_not` (a critical failure; checked first, so it always wins), `critical`, `determinism`, `tags`, `known_gap`, and `ground_truth` (IndianKanoon URL with the verbatim judgment and later-treatment passages, or a repo file recording a live-verified result; never model memory). Re-validate quarterly: later treatment changes. `tests/test_golden_dataset.py` checks the file offline.
- Runner (`src/evals.py`): `python -m src.evals [--ids CS-A05,CS-B06] [--bucket adversarial] [--limit N] [--throttle S] [--out report.json]`; `--legacy` runs the old 50-record benchmark through `audit_brief`. Each record goes through the PRODUCTION vetting path (`_pipeline`: parse -> sanitize names -> classify -> `vet_all` with later treatment and Case Assist; `runs.run_worker` minus billing, persistence, memory, hygiene and the Fortifier). A standalone compilation records `paused_for_brief` and then runs existence-only. Isolation: a brand-new database per record, verdict and proposition caches off. One record's exception is an `ERROR` row (exception class only). The run stops with the quota message when IndianKanoon refuses the token.
- Prediction (`predict`, pure) reads the cards the product shows: the target card is matched on letters and digits (citation, reporter, docket, variants tried; a name-only target by case name). Citation = `verdict` (`UNRESOLVED` for an unresolved entry, `EXTRACTION_MISSED` when nothing matches). Precedent = `NOT_AUDITED` unless Verified / Ratio Unconfirmed, else `authority_audit.treatment_status`, or `NOT_CHECKED` when the audit could not run (never read as 'no adverse treatment'). Quotation = `NOT_APPLICABLE` when nothing was quoted; the badge on a Verified card; the raw word-level grounding of the worst span on any other card.
- Metrics (`compute_golden_metrics`, pure): strict and lenient accuracy, critical fails and confusion for each axis; all-axes pass rate; critical cases with the failing ids and axes; critical false negative rate (a fake shown as Verified / Misquoted / Ratio Unconfirmed); dead-law miss rate (overruled / superseded / reversed shown as no adverse treatment); slices by bucket, determinism and tag; counts (not checked, errors, extraction missed, paused). Tests: `tests/test_evals_golden.py` (offline, including an end-to-end pass with the API tests' fakes).
- First live smoke run (2026-10-24, `--ids CS-A05,CS-B06,CS-C07`, Groq + IndianKanoon + Serper): CS-A05 (verbatim quote) and CS-C07 (impossible year) pass every axis. CS-B06 is a critical failure: the out-of-context quote of Puttaswamy (the words appear only in the sentence overruling M P Sharma for saying them) came back Verified Good Law. Cause: a quotation found verbatim short-circuits to Verified (`verifier.py`, quoted branch); `_not_the_courts_words` catches counsel's submissions but not a view the court reports in order to reject or overrule. To be fixed separately, with its regression row first.
- Fix (same day): every verbatim match now gets one stance check before it can be green (`verifier.quote_stance`, temperature 0, the paragraph around the words, never the whole judgment; deterministic fallback `_repudiated` when no answer can be had, so an outage never turns a repudiated quote green; an unreadable reply is not retried). Adopted: Verified Verbatim as before. Rejected + the second reviewer agrees: Misquoted (a direct inversion; `actual_holding` is the overruling passage). Counsel / other / reviewer disagrees: the ordinary judge. The unquoted verbatim shortcut needs 'adopted' too. Cost: one small call per verbatim-matched citation (was none). Regression row `QUOTE_CONTEXT_CASES` (tests/regression/cases.py), tests in `tests/regression/test_quote_context.py`; four tests that asserted the zero-call shortcut now expect the one stance call. Live re-run: CS-B06 passes every axis (Misquoted / not audited / raw grounding verbatim); CS-A05 stays Verified Verbatim; on the real Puttaswamy text the model says 'rejected' for the overruled view and 'adopted' for order (iii), and the fallback agrees on both.
- Registry gaps (same day; regression rows `REGISTRY_CASES` and the Katta fixtures in tests/regression/cases.py, tests in `tests/regression/test_registry_gaps.py`). (1) Associate Builders ((2015) 3 SCC 49 = AIR 2015 SC 620, doc 31621011) is a landmark of arbitration-2015 with `survives` (the points Ssangyong kept: shock the conscience / justice or morality, s.28(3) possible view, no reasons); the overrides quote Ssangyong paras 23, 28 and 30. (2) Katta Sujatha Reddy (doc 64833870) is no longer an authority: the Specific Relief 2018 entry rests on the review that recalled it (Siddamsetty Infra v. Katta Sujatha Reddy, 2024 INSC 861, doc 35702503, para 32 for the pre-amendment discretion), and its transition note says the review left the retrospectivity question open. (3) Authority Auditor: a recall on review is REVERSED: the `reverse` family knows 'recall(ed) the judgment / order' and 'review petitions are allowed' (never 'To recall, ...'); `same_dispute` accepts the parties in either order; in a same-dispute judgment 'the judgment of this Court dated <decision date>' names the case (`dated_reference`); a same-dispute review in the same court passes the gate for REVERSED only; the prompt says a same-party judgment recalling 'the judgment of this Court dated ...' is REVERSED; TREATMENT_QUERY adds recalled / "review petition"; and `citing_candidates` adds ONE title search by the parties in the cited court's doctype (live: IndianKanoon does not list the review among the judgments citing Katta), keeping only later same-dispute judgments, ranked first. Cost: one more IndianKanoon search per audit. Live (`--ids CS-C06,CS-D05`): CS-C06 Verified / REVERSED, CS-D05 Verified / Superseded by Statute, every axis passes. Before the prompt line the model read the window's quotation of Katta's own reasoning as DISTINGUISHED (refused by the pipeline: no distinguishing wording); after it, REVERSED 3 of 3. One run of CS-D05 gave Ratio Unconfirmed on the citation axis (model variation on the Associate Builders claim; Verified on the other two runs).
- First full baseline (2026-10-25, 41 records): all axes 0.7561, critical 0.7308, critical false negative rate 0, dead-law miss 0.125. Clean-up before DSPy: dataset v1.1.0 (every allowed citation status also allows its natural precedent result, enforced by a test; CS-D02 expects no typo flag; CS-C04 accepts 'no adverse treatment' leniently while its known gap stands) and two rule bugs, regression rows first (`QUOTE_NUMBER_CASES`, `BARE_CITATION_CASES`, `tests/regression/test_baseline_rules.py`): number words in `operator_change` (CS-B11) and `verifier.signalled_only` (CS-B09: a 'See' citation of the advocate's own point is never Misquoted).
- Root-cause pass on the clean baseline (2026-10-25, live IndianKanoon, no model needed): CS-A09 was a dataset error (Karnataka High Court, PCIT v. TE Connectivity India, 5 June 2025, para 17: Gabriel India 'clearly distinguishable on facts' on the brief's point; dataset v1.2.0). CS-B15: the extractor cut 'Additional District Magistrate, Jabalpur' at the comma, so `title_matches` refused the right judgment (fixed: an office or institution word may carry ', <Place>' inside a party, `extractor._OFFICE`; 'Court' and 'Tribunal' excluded). CS-C01 and CS-B15: the overruling judgment (Kesavananda; Puttaswamy) was in the cited-by hits but ranked out of the five read by 'latest first' (fixed: `RELEVANCE_SLOTS` = 2 of the five keep IndianKanoon's own top hits of the name + adverse-words Supreme Court query, from a court that can overrule; reading order unchanged); 'held not to be good law' is overrule wording; the namer accepts a joined short name ('Golaknath'); `best_window` prefers the window where the cited case's name is followed in the same clause by the treatment ('Golaknath is not correct and should be overruled'), not one where it overrules another case. Live replay: Puttaswamy and Kesavananda are now read and the windows shown are 'ADM Jabalpur must be and is accordingly overruled' and para 2063. The live model run was blocked by the Groq daily cap; to be confirmed with `--ids CS-A09,CS-B15,CS-C01`.
- Live confirmation and final baseline stabilisation (2026-10-25): CS-A09 (Verified / Distinguished) and CS-B15 (Verified / Overruled) pass; CS-C01 still said 'No adverse treatment found'. Its live trace: production resolved AIR 1967 SC 1643 to IndianKanoon doc 21266288, a second copy of Golak Nath (the golden record and the fixture point at 120358), where Kesavananda is 3rd / 1st / 2nd in the three cited-by searches; query 0's top two (Indra Sawhney, Karunakar) took the reserved slots, none of the five read had a window, and no model call was made (no post-model gate was involved). Fix: the `RELEVANCE_SLOTS` still go only to query 0's hits from a court that can overrule, but ranked by reciprocal rank fusion across all the cited-by searches (`fused_rank`, `RRF_K` = 60; ties keep query 0's order); the reading order and the five read are unchanged. Regression rows `CITED_BY_RANK_CASES` hold the exact live hit lists for both Golak Nath copies and ADM Jabalpur (Kesavananda / Puttaswamy kept). Live: CS-C01 Verified / Overruled.
- DSPy scaffold, offline (2026-10-26; dspy 3.4.1 in `.venv-dspy`, `requirements-dspy.txt`; nothing compiled, no live call). Prompt constants extracted (`verifier._PROPOSITION_FRAMING`, `_QUOTE_FRAMING`, `_QUOTE_TESTS`; `authority_auditor._TREATMENT_INTRO`, `_TREATMENT_RUBRIC`), every rendered prompt byte-identical (sha256 before / after). `src/dspy_programs.py`: six signatures (VerifyProposition, VerifyQuotation, ConfirmInversion, QuoteStance, StateRatio, JudgeTreatment) built from those constants, output fields = `_Judgement` / the treatment JSON; `CitationVerifier` (five `dspy.Predict`; `forward` runs `verifier.verify_citation` inside `routed`, which swaps judge / quote_stance / confirm_inversion / ratio_of for adapters with the same signatures and failure rules and restores them on any exit; one program at a time); `TreatmentJudge.as_judge_fn` (the `make_judge_fn` dict, production truncation); `CiteSafeEngine` (lm15 `complete(Request) -> Response`, the DSPy 3.4 engine contract, over `OpenAICompatClient.complete(..., messages=)`, which keeps the daily cap, the per-minute window, tracing and usage reporting; `num_retries=0`, cache off); `trim_demos`. `evals.golden_metric` (citation + quotation axes through `_outcome`: 1 / 0.5 / 0, a critical fail zeroes the example; in trace mode True only for exact / acceptable) and `evals.verifier_axes`. `src/dspy_optimize.py`: dry run by default (12 `model_dependent` ids, snapshot status, BootstrapFewShot(max_bootstrapped_demos=2, max_labeled_demos=0, max_rounds=1, max_errors=3), ~186k tokens per pass estimated), `--snapshot` (verify_citation's arguments frozen with the verifier short-circuited: no verifier model call; the IndianKanoon kill switch), `--baseline` (per-record axes, score and each predictor's finding / opposite / stance: places CS-B07's failure at the model, the evidence gate or the second reviewer before compiling), `--compile` (saved to gitignored `data/dspy/`). The auditor has no training signal among the model-dependent records (all NO_ADVERSE / NOT_AUDITED); its judge is ready for dead-law records later.
- Golden-set telemetry in Langfuse (2026-10-26; langfuse 4.18, whose API has no `langfuse_context` and no `update_current_trace`: scores via `score_current_trace`, trace attributes via `propagate_attributes`, end-of-record metadata via `update_current_span` on the root). `retriever`: an IndianKanoon request meter at `_ik_request` (search / doc x ok / failed; a served response is counted ok even if its body fails to parse), `ik_usage`, `ik_delta` (requests, search, doc, failed, cost in INR on served requests). `tracing`: `score(name, value, data_type=NUMERIC|BOOLEAN|CATEGORICAL, score_id, config_id)` validated against `_SCORE_NAME` and the closed `_CATEGORIES` (no comment, no metadata; Score Config ids from `LANGFUSE_SCORE_CONFIG_<NAME>`), `current_trace_id`, the `observed` decorator, `run_context(version=, metadata=)`, golden-run keys in `_META`. `evals`: `failure_modes` (closed taxonomy; one record-level label for an unresolved / crashed / never-extracted citation), `unmeasured_axes`, `measured_critical`, `run_golden_record` decorated `evaluate-golden-record` with `_score_record`, `run_golden` in one session (`run_id` returned and written to the JSON report; tags golden-eval and golden-v<dataset version>; version = git short SHA) ending with `_score_run` (`summarise-golden-run`: all-axes pass, critical-case pass, critical false negative, dead-law miss, critical failure on measured axes, unmeasured records, IndianKanoon cost, run status) and a flush. Rows gain `ik_usage`; the grading and metrics in the JSON are unchanged. Tests: `tests/test_eval_telemetry.py` (in-memory exporter, recorded scores, 0 socket connects).

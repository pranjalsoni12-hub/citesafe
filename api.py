"""CiteSafe HTTP API. Run: uvicorn api:app --reload --port 8000

Sign-in is mandatory for everything that spends quota: Google ID token -> /api/auth/google -> session JWT
(Authorization: Bearer). See Architecture.md, Phase 14.
"""
import json
import os
import re
import asyncio
import copy
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src import cachecheck, auth, config, db, memory, runs, tracing, userdb
from src.taxonomy import attach
from src.auth import AuthError, User
from src.documents import MAX_CHARS, Document, DocumentError, load_document, pages_from_text
from src.commentary import add_commentary
from src.graph import Deps, _web_search, check_existence, verify_original, vet_citation
from src.llm import get_client
from src.report_pdf import build_pdf
from src.types import RawCitation
from src.vetstream import PING_S, existence_dict, verdict_dict

config.load_dotenv()

VERSION = "1.1.0"
# Local dev + the production site; every *.vercel.app deployment (previews too) via the regex below.
# Extra custom domains: CITESAFE_CORS_ORIGINS="https://a.example,https://b.example".
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000", "https://citesafe-omega.vercel.app"] + [
    o.strip().rstrip("/") for o in os.environ.get("CITESAFE_CORS_ORIGINS", "").split(",") if o.strip()]
ALLOWED_ORIGIN_REGEX = r"https://.*\.vercel\.app"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def get_deps() -> dict:
    """Overridable in tests via app.dependency_overrides."""
    return {"client": get_client(), "search_fn": None, "db_path": None}


def get_google_verifier() -> Callable[[str], Dict[str, Any]]:
    return auth.verify_google_credential


@asynccontextmanager
async def lifespan(app: FastAPI):
    deps = app.dependency_overrides.get(get_deps, get_deps)()
    await run_in_threadpool(db.ensure_db, deps.get("db_path"))
    purged = await run_in_threadpool(cachecheck.sweep, deps.get("db_path"))
    n_purged = sum(len(v) for v in purged.values())
    if n_purged:
        print(f"[startup] removed {n_purged} stale cache entr{'y' if n_purged == 1 else 'ies'} that fail the current "
              "matching rules (year, forum, parties)", flush=True)
    repaired = await run_in_threadpool(userdb.interrupt_stale_runs, deps.get("db_path"))
    if repaired:
        print(f"[startup] marked {repaired} unfinished run(s) as interrupted and refunded their units", flush=True)
    yield
    await run_in_threadpool(tracing.flush)   # a restart must not lose the traces still queued in the SDK


app = FastAPI(title="CiteSafe API", version=VERSION, lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_origin_regex=ALLOWED_ORIGIN_REGEX,
                   allow_methods=["*"], allow_headers=["*"])


# ---------- auth plumbing ----------

def _client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


def _user_json(u: User) -> Dict[str, Any]:
    return {"email": u.email, "name": u.name, "is_admin": u.is_admin, "units_left": u.units_left,
            "units_total": None if u.is_admin else u.units_total}


async def current_user(request: Request, deps: dict = Depends(get_deps)) -> User:
    try:
        claims = auth.decode_session(auth.bearer_token(request.headers.get("authorization")))
    except AuthError as e:
        raise HTTPException(401, str(e), headers={"WWW-Authenticate": "Bearer"})
    await run_in_threadpool(db.ensure_db, deps.get("db_path"))
    row = await run_in_threadpool(userdb.get_or_create_user, str(claims["sub"]), claims.get("name"), deps.get("db_path"))
    return User(email=row["email"], name=row["name"], is_admin=auth.is_admin(row["email"]),
                units_total=row["units_total"], units_used=row["units_used"])


class GoogleLoginIn(BaseModel):
    credential: str = Field(min_length=10, max_length=8000)


@app.post("/api/auth/google")
async def login_google(body: GoogleLoginIn, request: Request, deps: dict = Depends(get_deps),
                       verify: Callable = Depends(get_google_verifier)) -> dict:
    if auth.rate_limited(f"login:{_client_ip(request)}", 20, 60):
        raise HTTPException(429, "Too many sign-in attempts. Please wait a minute.")
    try:
        info = await run_in_threadpool(verify, body.credential)
        token = auth.mint_session(str(info["email"]), info.get("name"))
    except AuthError as e:
        raise HTTPException(401, str(e))
    await run_in_threadpool(db.ensure_db, deps.get("db_path"))
    row = await run_in_threadpool(userdb.get_or_create_user, str(info["email"]), info.get("name"), deps.get("db_path"))
    user = User(email=row["email"], name=row["name"], is_admin=auth.is_admin(row["email"]),
                units_total=row["units_total"], units_used=row["units_used"])
    return {"token": token, "user": _user_json(user)}


@app.get("/api/me")
async def me(user: User = Depends(current_user)) -> dict:
    return _user_json(user)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": VERSION, "commit": (os.environ.get("RAILWAY_GIT_COMMIT_SHA") or "")[:7] or None}


# ---------- models ----------

class Counts(BaseModel):
    verified: int
    misquoted: int
    fabricated: int


class Verdict(BaseModel):
    id: str = ""
    serial_no: Optional[int] = None
    match_basis: Optional[str] = None
    citation_confirmed: Optional[bool] = None
    vendor_citation: bool = False
    match_note: Optional[str] = None
    verdict: str
    citation: str
    case_name: str = ""
    reporter: Optional[str] = None
    title: Optional[str]
    claim: str
    actual_holding: Optional[str]
    reason: str
    url: Optional[str]
    court: Optional[str] = None
    is_direct_quote: bool = False
    source_anchor: Optional[Dict[str, Any]] = None
    diff_html: Optional[str] = None
    diff_ops: Optional[List[Dict[str, str]]] = None
    judgment_holding_snippet: Optional[str] = None
    authority_audit: Optional[Dict[str, Any]] = None   # CitationAuditBlock: later treatment of the user's proposition (+ nested alternative)
    authority_audit_status: Optional[str] = None   # pending | done | unavailable
    audit: Optional[Dict[str, Any]] = None   # Verification Audit: why the citation passed or failed, with the paragraph and passage
    case_assist_status: Optional[str] = None   # pending | found | none (only for Ratio Unconfirmed / Principle Not Found cards)
    case_assist_notice: Optional[str] = None
    case_assist: List[Dict[str, Any]] = []   # Scenario A / B RecommendationCards (empty unless the proposition was not found)
    analysis: Optional[Dict[str, Any]] = None   # the derived two-badge taxonomy + court analysis + commentary
    suggested_citation: Optional[str] = None   # a Potential Citation Typo: "Did you mean ...?"


class SourceAnchor(BaseModel):
    """Where in the judgment the quoted words (or the supporting passage) sit."""
    para: Optional[int] = None
    line: Optional[int] = None
    court: Optional[str] = None
    heading: Optional[str] = None     # an unnumbered judgment: the structural heading above the passage (ORDER, JUDGMENT, ...)
    relative: Optional[str] = None    # ... or, with no heading either, where in the document (Near Beginning ... Near Conclusion)


PRIMARY_VERDICTS = {"VERIFIED_GOOD_LAW": "Verified Good Law", "EXISTENCE_CONFIRMED": "Verified Good Law",
                    "UNVERIFIED_REFERENCE": "Semi-Verified Record", "MISQUOTED_JUDGMENT": "Misquoted Judgment",
                    "RATIO_UNCONFIRMED": "Ratio Unconfirmed",
                    "FABRICATED_PRECEDENT": "Fabricated Precedent"}
QUOTE_STATUSES = {"verbatim": "Verbatim", "paraphrased": "Paraphrased", "altered": "Altered", "distorted": "Distorted",
                  "fabricated": "Fabricated Quote", "reference_only": "Reference Only",
                  "unconfirmed": "Citation Exists · Holding Unverified"}


class CitationVerificationItem(BaseModel):
    """One citation, quote-grounded. `primary_verdict` uses CiteSafe's four statuses (the 'Distorted' verdict of other schemes is Misquoted
    Judgment here); `diff_html` is escaped and only present for Altered / Distorted quotes, never for Verbatim, Paraphrased or Fabricated."""
    citation_no: int
    raw_citation: str
    case_name: str
    primary_verdict: Literal["Verified Good Law", "Semi-Verified Record", "Ratio Unconfirmed", "Misquoted Judgment", "Fabricated Precedent"]
    quotation_accuracy: Literal["Verbatim", "Paraphrased", "Altered", "Distorted", "Fabricated Quote", "Reference Only",
                                "Citation Exists · Holding Unverified"]
    is_direct_quote: bool
    source_anchor: Optional[SourceAnchor] = None
    diff_html: Optional[str] = None
    judgment_holding_snippet: Optional[str] = None
    finding_summary: str


def to_item(v: Dict[str, Any], position: int) -> CitationVerificationItem:
    """The grounded view of a stored verdict dict."""
    accuracy = QUOTE_STATUSES.get((v.get("evidence") or {}).get("quotation_accuracy") or "", "Reference Only")
    if v["verdict"] == "FABRICATED_PRECEDENT":
        accuracy = "Fabricated Quote"
    return CitationVerificationItem(
        citation_no=v.get("serial_no") or position, raw_citation=v.get("citation") or "", case_name=v.get("case_name") or "",
        primary_verdict=PRIMARY_VERDICTS[v["verdict"]], quotation_accuracy=accuracy, is_direct_quote=bool(v.get("is_direct_quote")),
        source_anchor=SourceAnchor(**v["source_anchor"]) if v.get("source_anchor") else None,
        diff_html=v.get("diff_html"), judgment_holding_snippet=v.get("judgment_holding_snippet"), finding_summary=v.get("reason") or "")


class VetResponse(BaseModel):
    run_id: Optional[str] = None
    score: Optional[int] = None   # None while a typo card awaits counsel
    counts: Counts
    verdicts: List[Verdict]
    items: List[CitationVerificationItem] = []
    unresolved: List[str]


class ContactIn(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(max_length=320)
    message: str = Field(max_length=5000)


class RecheckIn(BaseModel):
    case_name: str = Field(default="", max_length=300)
    reporter: Optional[str] = Field(default=None, max_length=200)
    claim: str = Field(default="", max_length=3000)
    fresh: bool = True
    strict_original: bool = False   # counsel kept the citation as written: verbatim lookup of that string, costs 1 draft unit
    run_id: Optional[str] = Field(default=None, max_length=64)
    citation_id: Optional[str] = Field(default=None, max_length=64)


# ---------- vetting ----------

async def _upload_document(f) -> Document:
    if f is None or not hasattr(f, "read"):
        raise HTTPException(422, "Upload a PDF, DOCX or TXT file.")
    try:
        return load_document(f.filename, await f.read())
    except DocumentError as e:
        raise HTTPException(400, str(e))


async def _read_request(request: Request):
    """(document, accompanying brief or None, mode). Uploaded files keep their page numbers."""
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        f = form.get("file")
        if (f is None or not hasattr(f, "read")) and isinstance(form.get("text"), str) and form.get("text").strip():
            if len(form["text"]) > MAX_CHARS:
                raise HTTPException(413, f"Text is longer than {MAX_CHARS:,} characters.")
            doc = pages_from_text(form["text"])        # pasted text plus an uploaded brief
        elif f is None or not hasattr(f, "read"):
            raise HTTPException(422, "Upload a PDF, DOCX or TXT file in the 'file' field.")
        else:
            doc = await _upload_document(f)
        brief = await _upload_document(form.get("brief")) if form.get("brief") not in (None, "") else None
        mode = str(form.get("mode") or "full")
    else:
        try:
            body = await request.json()
        except Exception:
            raise HTTPException(422, "Send JSON {\"text\": ...} or a multipart 'file'.")
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str):
            raise HTTPException(422, "'text' must be a string.")
        if len(text) > MAX_CHARS:
            raise HTTPException(413, f"Text is longer than {MAX_CHARS:,} characters.")
        doc = pages_from_text(text)
        brief_text = body.get("brief_text")
        brief = pages_from_text(brief_text) if isinstance(brief_text, str) and brief_text.strip() else None
        mode = str(body.get("mode") or "full")
    if mode not in ("full", "existence_only"):
        raise HTTPException(422, "mode must be 'full' or 'existence_only'.")
    return doc, brief, mode


@app.post("/api/vet-stream")
async def vet_stream(request: Request, user: User = Depends(current_user), deps: dict = Depends(get_deps)):
    """Server-Sent Events: run_started, progress, citation_resolved / citation_unresolved as each citation
    finishes, then completed (or quota_exceeded / error). `: ping` comments keep proxies from dropping a slow
    connection. The run itself continues if the connection drops; its results are in /api/history/{run_id}."""
    doc, brief, mode = await _read_request(request)
    if not doc.text.strip():
        raise HTTPException(422, "No text to vet.")
    channel = runs.start_run(user, doc, deps, brief, mode)

    async def events():
        yield ": open\n\n"
        async for event in channel.iterate(PING_S):
            yield ": ping\n\n" if event is None else f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@app.post("/api/vet", response_model=VetResponse)
async def vet(request: Request, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> VetResponse:
    """Non-streaming variant: same quota, same stored run, one JSON answer."""
    doc, brief, mode = await _read_request(request)
    if not doc.text.strip():
        raise HTTPException(422, "No text to vet.")
    channel = runs.start_run(user, doc, deps, brief, mode)
    last: Dict[str, Any] = {}
    async for event in channel.iterate(PING_S):
        if event is None:
            continue
        if event["type"] in ("completed", "quota_exceeded", "error", "needs_brief_context"):
            last = event
    if last.get("type") == "needs_brief_context":
        raise HTTPException(409, {"code": "needs_brief_context", "message": last["message"],
                                  "document_analysis": last["document_analysis"]})
    if last.get("type") == "quota_exceeded":
        raise HTTPException(402, {"code": "quota_exceeded", **{k: last[k] for k in ("needed", "available", "citations")}})
    if last.get("type") == "error":
        raise HTTPException(last["status"], last["message"])
    if not last.get("run_id"):
        return VetResponse(score=100, counts=Counts(verified=0, misquoted=0, fabricated=0), verdicts=[], unresolved=[])
    run = await run_in_threadpool(userdb.get_run, last["run_id"], user.email, deps.get("db_path"))
    verdicts = sorted(run["verdicts"], key=lambda v: ("FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED", "UNVERIFIED_REFERENCE", "VERIFIED_GOOD_LAW", "EXISTENCE_CONFIRMED").index(v["verdict"]))
    return VetResponse(run_id=run["run_id"], score=run["summary"]["score"],
                       counts=Counts(verified=run["summary"]["good"], misquoted=run["summary"]["misquoted"],
                                     fabricated=run["summary"]["fabricated"]),
                       verdicts=[Verdict(**v) for v in verdicts], items=[to_item(v, i) for i, v in enumerate(verdicts, 1)],
                       unresolved=[u["name"] for u in run["unresolved"]])


_RUN_LOCKS: Dict[str, asyncio.Lock] = {}


def _run_lock(run_id: Optional[str]) -> asyncio.Lock:
    """One lock per run for the read-modify-write of a human decision (the lookups themselves stay concurrent)."""
    return _RUN_LOCKS.setdefault(run_id or "", asyncio.Lock())


async def _assist_checked(work: dict, d) -> dict:
    """Case Assist on `work` (90 s), then each replacement authority's later treatment (120 s). A check that runs out of time leaves the cards
    in hand, each saying its later treatment was not checked."""
    from src import vetstream
    from src.vetstream import AUDIT_TIMEOUT_S, CASE_ASSIST_TIMEOUT_S, check_replacements, mark_unchecked
    await asyncio.wait_for(run_in_threadpool(vetstream.case_assist_for, work, d), CASE_ASSIST_TIMEOUT_S)   # module lookup: tests stub it
    mark_unchecked(work)
    checked = copy.deepcopy(work)
    try:
        await asyncio.wait_for(run_in_threadpool(check_replacements, checked, d), AUDIT_TIMEOUT_S)
        return checked
    except Exception:
        return work


@app.post("/api/vet-citation")
async def vet_one(body: RecheckIn, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    """Human in the loop: re-verify ONE citation after the advocate corrected its name, citation or claim.
    With run_id + citation_id the stored run (and so history and the PDF) is updated too."""
    case_name, reporter, claim = body.case_name.strip(), (body.reporter or "").strip() or None, body.claim.strip()
    if not case_name and not reporter:
        raise HTTPException(422, "Enter a case name or a citation.")
    db_path = deps.get("db_path")
    run = None
    old = None
    if body.run_id:
        run = await run_in_threadpool(userdb.get_run, body.run_id, user.email, db_path)
        if run is None:
            raise HTTPException(404, "Run not found.")
        old = next((x for x in (run.get("verdicts") or []) + (run.get("unresolved") or []) if x.get("id") == (body.citation_id or "c1")), None)
        # Resolving a typo card is the advocate's decision, not a free-form recheck: it never uses up the recheck allowance
        resolving = bool(old and (runs.is_pending(old) or (old.get("discrepancy") or {}).get("kind") == "name")) or body.strict_original
        if not resolving and not await run_in_threadpool(userdb.bump_rechecks, body.run_id, user.email, db_path):
            raise HTTPException(429, f"At most {userdb.MAX_RECHECKS} rechecks per brief.")
    if body.strict_original and not (run and old and runs.is_pending(old)):
        raise HTTPException(422, "Keep Original applies to a citation awaiting your decision.")
    charged = 0
    if body.strict_original and not user.is_admin:   # the lookup is work: one draft unit
        if not await run_in_threadpool(userdb.reserve_units, user.email, 1, db_path):
            available = await run_in_threadpool(userdb.units_available, user.email, db_path)
            raise HTTPException(402, {"code": "quota_exceeded", "needed": 1, "available": available, "citations": 1})
        charged = 1
    cid = body.citation_id or "c1"
    citation = RawCitation(id=cid, raw_text=reporter or case_name, case_name=case_name, reporter=reporter,
                           year=None, court=None, claimed_holding=claim)
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=db_path, doc_fn=deps.get("doc_fn"))
    await run_in_threadpool(db.ensure_db, db_path)
    existence = bool(run and run.get("mode") == "existence_only")
    if body.strict_original:
        reg = (old.get("discrepancy") or {}) if old else {}
        kind, payload, _ = await run_in_threadpool(lambda: verify_original(citation, d, registry=reg.get("court_records"), court=reg.get("court")))
        if kind != "verdict":
            if charged:
                await run_in_threadpool(userdb.refund_units, user.email, charged, db_path)
            return {"status": "unresolved", "reason": payload, "name": case_name or reporter}
        verdict = verdict_dict(citation, payload)
    elif existence:  # an existence-only run never calls the model, a recheck included
        kind, payload = await run_in_threadpool(check_existence, citation, d)
        verdict = existence_dict(citation, payload) if kind == "exists" else None
        if verdict is None:
            return {"status": "unresolved", "reason": payload, "name": case_name or reporter}
    else:
        kind, payload, _ = await run_in_threadpool(vet_citation, citation, d, fresh=body.fresh)
        if kind != "verdict":
            return {"status": "unresolved", "reason": payload, "name": case_name or reporter}
        verdict = verdict_dict(citation, payload)
    if charged:
        await run_in_threadpool(userdb.add_units_charged, body.run_id, user.email, charged, db_path)
    summary = None
    if run is not None and old:
        flat = lambda x: re.sub(r"[^a-z0-9]", "", (x or "").lower())  # noqa: E731
        od = old.get("discrepancy") or {}
        if runs.is_pending(old) and not body.strict_original and verdict["verdict"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED"):
            # the advocate accepted the court record's citation: keep a trace so the brief gets corrected before filing
            # (built from the STORED card, never from the request)
            verdict["original_citation"] = od.get("cited")
            verdict["discrepancy"] = {"kind": "corrected", "original_citation": od.get("cited"), "locations": od.get("locations") or [],
                                      "verified_citation": verdict["citation"], "court": od.get("court")}
        elif od.get("kind") == "name" and not body.strict_original and verdict["verdict"] in ("VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED"):
            # accepted the court's spelling of the parties (a corrected name is an audit trail too, built from the stored card)
            verdict["original_citation"] = f'{od.get("cited_name")}, {od.get("cited")}'
            verdict["discrepancy"] = {"kind": "corrected", "original_citation": verdict["original_citation"], "locations": od.get("locations") or [],
                                      "verified_citation": verdict["citation"], "court": verdict.get("court")}
        elif od.get("kind") == "corrected" and not verdict.get("discrepancy") and flat(verdict["citation"]) == flat(od.get("verified_citation")):
            verdict["original_citation"], verdict["discrepancy"] = old.get("original_citation"), od   # an ordinary recheck keeps it
    attach(verdict)   # the two badges follow the verdict as it now stands (corrected trail included)
    if not existence and verdict["verdict"] != "FABRICATED_PRECEDENT":
        prior = ((old or {}).get("analysis") or {}).get("external_resources") or {}
        if old and old.get("case_name") == verdict.get("case_name") and prior.get("commentary_and_analysis"):
            verdict["analysis"]["external_resources"]["commentary_and_analysis"] = prior["commentary_and_analysis"]   # same case: keep what was fetched
        else:
            ws = _web_search(d)
            if ws is not None:
                await run_in_threadpool(add_commentary, verdict, ws)   # one search for the case; never fails the verdict
    if not existence:
        from src.vetstream import assist_qualifies
        if assist_qualifies(verdict, d):   # a recheck resolves the card inline (cards or the uniform notice); a failure is a notice, never blank
            work = copy.deepcopy(verdict)
            try:
                work = await _assist_checked(work, d)
                verdict.update({k: work.get(k) for k in ("case_assist", "case_assist_status", "case_assist_notice") if k in work})
            except Exception:
                verdict.update({"case_assist": [], "case_assist_status": "none", "case_assist_notice": "The authority search could not be completed for this proposition. Manual primary-record review required."})
        else:
            verdict.setdefault("case_assist", [])
        from src import propcache, resilience
        from src.vetstream import audit_eligible, authority_audit_for
        if audit_eligible(verdict, d):   # a recheck re-reads the later treatment of the (possibly corrected) citation
            mid = propcache.model_id(d.client)
            try:
                if resilience.daily_limited():   # the daily model cap: only a check already in the proposition cache can answer
                    block = await run_in_threadpool(propcache.get_audit, verdict, mid, d.db_path)
                else:
                    block = await asyncio.wait_for(run_in_threadpool(authority_audit_for, copy.deepcopy(verdict), d), 120)
                    if block:
                        await run_in_threadpool(propcache.put_audit, verdict, block, mid, d.db_path)
            except Exception:
                block = None
            verdict["authority_audit"], verdict["authority_audit_status"] = block, ("done" if block else "unavailable")
            if block and not verdict.get("case_assist") and assist_qualifies(verdict, d):   # a weakening later treatment: a stronger authority
                work = copy.deepcopy(verdict)
                try:
                    work = await _assist_checked(work, d)
                    verdict.update({k: work.get(k) for k in ("case_assist", "case_assist_status", "case_assist_notice") if k in work})
                except Exception:
                    pass
    if run is not None:
        if old and old.get("brief_location"):   # a recheck keeps pointing at the same place in the brief
            verdict["brief_location"] = old["brief_location"]
            verdict["brief_locations"] = old.get("brief_locations") or [old["brief_location"]]
        async with _run_lock(body.run_id):
            # Verifying is slow and other decisions on this run may finish meanwhile: apply onto the run AS STORED NOW (never the snapshot
            # taken when this request began, which would silently undo them), and save before the next decision reads it.
            fresh_run = await run_in_threadpool(userdb.get_run, body.run_id, user.email, db_path) or run
            state = runs.apply_recheck(fresh_run, cid, verdict)
            summary = state["summary"]
            await run_in_threadpool(lambda: userdb.save_state(body.run_id, user.email, state, score=summary["score"],
                                                              counts=summary, db_path=db_path))
    left = None if user.is_admin else await run_in_threadpool(userdb.units_available, user.email, db_path)
    return {"status": "resolved", "data": verdict, "summary": summary, "units_left": left}


# ---------- history, PDF, memory ----------

@app.get("/api/history")
async def history(user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    return {"runs": await run_in_threadpool(userdb.list_runs, user.email, 50, deps.get("db_path"))}


async def _owned_run(run_id: str, user: User, deps: dict) -> Dict[str, Any]:
    run = await run_in_threadpool(userdb.get_run, run_id, user.email, deps.get("db_path"))
    if run is None:
        raise HTTPException(404, "Run not found.")
    return run


@app.get("/api/history/{run_id}")
async def history_item(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    return await _owned_run(run_id, user, deps)


@app.get("/api/history/{run_id}/source")
async def history_source(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    """The text the run was submitted with (the pleading when a brief came with it), numbered like the 'Mentioned in brief' references."""
    got = await run_in_threadpool(userdb.get_source, run_id, user.email, deps.get("db_path"))
    if got is None:
        raise HTTPException(404, "Run not found.")
    return got


@app.get("/api/history/{run_id}/authorities")
async def history_authorities(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    """The parsed structure of the brief in the documented schema: primary authorities with their embedded
    secondary citations (page, context, role)."""
    run = await _owned_run(run_id, user, deps)
    return run.get("authorities") or {"total_primary_authorities": 0, "total_secondary_citations": 0, "authorities": []}


@app.get("/api/history/{run_id}/analysis")
async def history_analysis(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    """document_analysis (type, HITL status, subject area) plus every authority: primary or embedded secondary,
    its acronyms, reporter type, the three search queries and a preliminary verdict."""
    run = await _owned_run(run_id, user, deps)
    return run.get("analysis") or {"document_analysis": {"document_type": None, "hitl_status": "NONE",
                                                         "primary_subject_area": None, "total_authorities_detected": 0},
                                   "authorities": []}


@app.delete("/api/history/{run_id}")
async def history_delete(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    if not await run_in_threadpool(userdb.delete_run, run_id, user.email, deps.get("db_path")):
        raise HTTPException(404, "Run not found.")
    return {"status": "deleted"}


@app.get("/api/runs/{run_id}/pdf")
async def run_pdf(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> Response:
    run = await _owned_run(run_id, user, deps)
    if run["status"] == "running":
        raise HTTPException(409, "This brief is still being verified.")
    pending = runs.pending_count(run)
    if pending:   # a report is never issued while an authority awaits counsel's decision
        raise HTTPException(409, f"{pending} citation{' needs' if pending == 1 else 's need'} your decision (possible citation typo). "
                                 "Accept the suggestion or keep the original citation, then export the report.")
    pdf = await run_in_threadpool(build_pdf, run)
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="CiteSafe-Report-{run_id[:8]}.pdf"'})


@app.get("/api/me/insights")
async def insights(user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    hist = await run_in_threadpool(userdb.list_runs, user.email, 5, deps.get("db_path"))
    return await run_in_threadpool(memory.insights, user.email, hist)


@app.delete("/api/me/memory")
async def forget_memory(user: User = Depends(current_user)) -> dict:
    return {"status": "deleted" if await run_in_threadpool(memory.forget, user.email) else "unavailable"}


# ---------- contact (public, rate limited) ----------

@app.post("/api/contact", status_code=201)
async def contact(body: ContactIn, request: Request, deps: dict = Depends(get_deps)) -> dict:
    if auth.rate_limited(f"contact:{_client_ip(request)}", 10, 3600):
        raise HTTPException(429, "Too many messages. Please try again later.")
    name, email, message = body.name.strip(), body.email.strip(), body.message.strip()
    if not name or not message:
        raise HTTPException(422, "Name and message are required.")
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Invalid email address.")
    await run_in_threadpool(db.ensure_db, deps.get("db_path"))
    await run_in_threadpool(db.insert_inquiry, name, email, message, deps.get("db_path"))
    return {"status": "received"}

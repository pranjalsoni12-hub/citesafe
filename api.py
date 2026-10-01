"""CiteSafe HTTP API. Run: uvicorn api:app --reload --port 8000"""
import json
import os
import re
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src import db
from src.documents import MAX_CHARS, DocumentError, extract_text
from src.graph import Deps, audit_brief, vet_citation
from src.llm import get_client
from src.resilience import APIUnavailable
from src.types import RawCitation
from src.ui_helpers import sort_findings
from src.vetstream import stream_vet, verdict_dict

VERSION = "1.0.0"
# Local dev + the production site; every *.vercel.app deployment (previews too) via the regex below.
# Extra custom domains: CITESAFE_CORS_ORIGINS="https://a.example,https://b.example".
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000", "https://citesafe-omega.vercel.app"] + [
    o.strip().rstrip("/") for o in os.environ.get("CITESAFE_CORS_ORIGINS", "").split(",") if o.strip()]
ALLOWED_ORIGIN_REGEX = r"https://.*\.vercel\.app"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

app = FastAPI(title="CiteSafe API", version=VERSION)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_origin_regex=ALLOWED_ORIGIN_REGEX,
                   allow_methods=["*"], allow_headers=["*"])


def get_deps() -> dict:
    """Overridable in tests via app.dependency_overrides."""
    return {"client": get_client(), "search_fn": None, "db_path": None}


class Counts(BaseModel):
    verified: int
    misquoted: int
    fabricated: int


class Verdict(BaseModel):
    verdict: str
    citation: str
    case_name: str = ""
    reporter: Optional[str] = None
    title: Optional[str]
    claim: str
    actual_holding: Optional[str]
    reason: str
    url: Optional[str]


class VetResponse(BaseModel):
    score: int
    counts: Counts
    verdicts: List[Verdict]
    unresolved: List[str]


class ContactIn(BaseModel):
    name: str = Field(max_length=200)
    email: str = Field(max_length=320)
    message: str = Field(max_length=5000)


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "version": VERSION}


async def _read_text(request: Request) -> str:
    ctype = request.headers.get("content-type", "")
    if ctype.startswith("multipart/form-data"):
        form = await request.form()
        f = form.get("file")
        if f is None or not hasattr(f, "read"):
            raise HTTPException(422, "Upload a PDF, DOCX or TXT file in the 'file' field.")
        try:
            return extract_text(f.filename, await f.read())
        except DocumentError as e:
            raise HTTPException(400, str(e))
    try:
        body = await request.json()
    except Exception:
        raise HTTPException(422, "Send JSON {\"text\": ...} or a multipart 'file'.")
    text = body.get("text") if isinstance(body, dict) else None
    if not isinstance(text, str):
        raise HTTPException(422, "'text' must be a string.")
    if len(text) > MAX_CHARS:
        raise HTTPException(413, f"Text is longer than {MAX_CHARS:,} characters.")
    return text


def _build_response(state: dict) -> VetResponse:
    findings = sort_findings(state["extracted"], state["verified"])
    verdicts = [Verdict(**verdict_dict(f["citation"], f["result"])) for f in findings]
    n = lambda s: sum(1 for v in verdicts if v.verdict == s)  # noqa: E731
    names = {c["id"]: (c["case_name"] or c["raw_text"]) for c in state["extracted"]}
    return VetResponse(
        score=round(state["audit_score"]),
        counts=Counts(verified=n("VERIFIED_GOOD_LAW"), misquoted=n("MISQUOTED_JUDGMENT"),
                      fabricated=n("FABRICATED_PRECEDENT")),
        verdicts=verdicts, unresolved=[names[i] for i in state["unresolved"]])


@app.post("/api/vet", response_model=VetResponse)
async def vet(request: Request, deps: dict = Depends(get_deps)) -> VetResponse:
    text = await _read_text(request)
    if not text.strip():
        raise HTTPException(422, "No text to vet.")
    try:
        state = await run_in_threadpool(
            audit_brief, text, search_fn=deps.get("search_fn"), client=deps.get("client"),
            db_path=deps.get("db_path"))
    except APIUnavailable:
        raise HTTPException(503, "API connection interrupted; please retry.")
    return _build_response(state)


@app.post("/api/vet-stream")
async def vet_stream(request: Request, deps: dict = Depends(get_deps)):
    """Server-Sent Events: progress, citation_resolved / citation_unresolved as each citation finishes,
    then completed. `: ping` comments keep proxies from dropping a slow connection."""
    text = await _read_text(request)
    if not text.strip():
        raise HTTPException(422, "No text to vet.")

    async def events():
        yield ": open\n\n"
        async for event in stream_vet(text, deps):
            yield ": ping\n\n" if event is None else f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        events(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


class RecheckIn(BaseModel):
    case_name: str = Field(default="", max_length=300)
    reporter: Optional[str] = Field(default=None, max_length=200)
    claim: str = Field(default="", max_length=3000)
    fresh: bool = True


@app.post("/api/vet-citation")
async def vet_one(body: RecheckIn, deps: dict = Depends(get_deps)) -> dict:
    """Human-in-the-loop: re-verify ONE citation after the advocate corrected its name, citation or claim."""
    case_name, reporter, claim = body.case_name.strip(), (body.reporter or "").strip() or None, body.claim.strip()
    if not case_name and not reporter:
        raise HTTPException(422, "Enter a case name or a citation.")
    citation = RawCitation(id="c1", raw_text=reporter or case_name, case_name=case_name, reporter=reporter,
                           year=None, court=None, claimed_holding=claim)
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=deps.get("db_path"),
             doc_fn=deps.get("doc_fn"))
    await run_in_threadpool(db.init_db, d.db_path)
    kind, payload, _ = await run_in_threadpool(vet_citation, citation, d, fresh=body.fresh)
    if kind == "verdict":
        return {"status": "resolved", "data": verdict_dict(citation, payload)}
    return {"status": "unresolved", "reason": payload, "name": case_name or reporter}


@app.post("/api/contact", status_code=201)
def contact(body: ContactIn, deps: dict = Depends(get_deps)) -> dict:
    name, email, message = body.name.strip(), body.email.strip(), body.message.strip()
    if not name or not message:
        raise HTTPException(422, "Name and message are required.")
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Invalid email address.")
    db.init_db(deps.get("db_path"))
    db.insert_inquiry(name, email, message, deps.get("db_path"))
    return {"status": "received"}

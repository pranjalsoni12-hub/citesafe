"""CiteSafe HTTP API. Run: uvicorn api:app --reload --port 8000"""
import re
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src import db
from src.documents import MAX_CHARS, DocumentError, extract_text
from src.graph import audit_brief
from src.llm import get_client
from src.resilience import APIUnavailable
from src.ui_helpers import STATUS_META, sort_findings

VERSION = "1.0.0"
# Add the deployed Vercel origin here before going live.
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

app = FastAPI(title="CiteSafe API", version=VERSION)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"])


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
    verdicts = []
    for f in findings:
        c, r = f["citation"], f["result"]
        verdicts.append(Verdict(
            verdict=r["status"], citation=c["raw_text"], title=r.get("canonical_title") or c["case_name"],
            claim=c["claimed_holding"], actual_holding=r.get("actual_holding"),
            reason=r.get("discrepancy_notes") or STATUS_META[r["status"]]["explain"],
            url=r.get("canonical_url")))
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

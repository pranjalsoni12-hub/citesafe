"""CiteSafe HTTP API. Run: uvicorn api:app --reload --port 8000

Sign-in is mandatory for everything that spends quota: Google ID token -> /api/auth/google -> session JWT
(Authorization: Bearer). See Architecture.md, Phase 14.
"""
import json
import os
import re
from contextlib import asynccontextmanager
from typing import Any, Callable, Dict, List, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from src import auth, config, db, memory, runs, userdb
from src.auth import AuthError, User
from src.documents import MAX_CHARS, DocumentError, extract_text
from src.graph import Deps, vet_citation
from src.llm import get_client
from src.report_pdf import build_pdf
from src.types import RawCitation
from src.vetstream import PING_S, verdict_dict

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
    repaired = await run_in_threadpool(userdb.interrupt_stale_runs, deps.get("db_path"))
    if repaired:
        print(f"[startup] marked {repaired} unfinished run(s) as interrupted and refunded their units", flush=True)
    yield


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
    return {"status": "ok", "version": VERSION}


# ---------- models ----------

class Counts(BaseModel):
    verified: int
    misquoted: int
    fabricated: int


class Verdict(BaseModel):
    id: str = ""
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


class VetResponse(BaseModel):
    run_id: Optional[str] = None
    score: int
    counts: Counts
    verdicts: List[Verdict]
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
    run_id: Optional[str] = Field(default=None, max_length=64)
    citation_id: Optional[str] = Field(default=None, max_length=64)


# ---------- vetting ----------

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


@app.post("/api/vet-stream")
async def vet_stream(request: Request, user: User = Depends(current_user), deps: dict = Depends(get_deps)):
    """Server-Sent Events: run_started, progress, citation_resolved / citation_unresolved as each citation
    finishes, then completed (or quota_exceeded / error). `: ping` comments keep proxies from dropping a slow
    connection. The run itself continues if the connection drops; its results are in /api/history/{run_id}."""
    text = await _read_text(request)
    if not text.strip():
        raise HTTPException(422, "No text to vet.")
    channel = runs.start_run(user, text, deps)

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
    text = await _read_text(request)
    if not text.strip():
        raise HTTPException(422, "No text to vet.")
    channel = runs.start_run(user, text, deps)
    last: Dict[str, Any] = {}
    async for event in channel.iterate(PING_S):
        if event is None:
            continue
        if event["type"] in ("completed", "quota_exceeded", "error"):
            last = event
    if last.get("type") == "quota_exceeded":
        raise HTTPException(402, {"code": "quota_exceeded", **{k: last[k] for k in ("needed", "available", "citations")}})
    if last.get("type") == "error":
        raise HTTPException(last["status"], last["message"])
    if not last.get("run_id"):
        return VetResponse(score=100, counts=Counts(verified=0, misquoted=0, fabricated=0), verdicts=[], unresolved=[])
    run = await run_in_threadpool(userdb.get_run, last["run_id"], user.email, deps.get("db_path"))
    verdicts = sorted(run["verdicts"], key=lambda v: ("FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "VERIFIED_GOOD_LAW").index(v["verdict"]))
    return VetResponse(run_id=run["run_id"], score=run["summary"]["score"],
                       counts=Counts(verified=run["summary"]["good"], misquoted=run["summary"]["misquoted"],
                                     fabricated=run["summary"]["fabricated"]),
                       verdicts=[Verdict(**v) for v in verdicts], unresolved=[u["name"] for u in run["unresolved"]])


@app.post("/api/vet-citation")
async def vet_one(body: RecheckIn, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    """Human in the loop: re-verify ONE citation after the advocate corrected its name, citation or claim.
    With run_id + citation_id the stored run (and so history and the PDF) is updated too."""
    case_name, reporter, claim = body.case_name.strip(), (body.reporter or "").strip() or None, body.claim.strip()
    if not case_name and not reporter:
        raise HTTPException(422, "Enter a case name or a citation.")
    db_path = deps.get("db_path")
    run = None
    if body.run_id:
        run = await run_in_threadpool(userdb.get_run, body.run_id, user.email, db_path)
        if run is None:
            raise HTTPException(404, "Run not found.")
        if not await run_in_threadpool(userdb.bump_rechecks, body.run_id, user.email, db_path):
            raise HTTPException(429, f"At most {userdb.MAX_RECHECKS} rechecks per brief.")
    cid = body.citation_id or "c1"
    citation = RawCitation(id=cid, raw_text=reporter or case_name, case_name=case_name, reporter=reporter,
                           year=None, court=None, claimed_holding=claim)
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=db_path, doc_fn=deps.get("doc_fn"))
    await run_in_threadpool(db.ensure_db, db_path)
    kind, payload, _ = await run_in_threadpool(vet_citation, citation, d, fresh=body.fresh)
    if kind != "verdict":
        return {"status": "unresolved", "reason": payload, "name": case_name or reporter}
    verdict = verdict_dict(citation, payload)
    summary = None
    if run is not None:
        state = runs.apply_recheck(run, cid, verdict)
        summary = state["summary"]
        await run_in_threadpool(lambda: userdb.save_state(body.run_id, user.email, state, score=summary["score"],
                                                          counts=summary, db_path=db_path))
    return {"status": "resolved", "data": verdict, "summary": summary}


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


@app.delete("/api/history/{run_id}")
async def history_delete(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> dict:
    if not await run_in_threadpool(userdb.delete_run, run_id, user.email, deps.get("db_path")):
        raise HTTPException(404, "Run not found.")
    return {"status": "deleted"}


@app.get("/api/runs/{run_id}/pdf")
async def run_pdf(run_id: str, user: User = Depends(current_user), deps: dict = Depends(get_deps)) -> Response:
    run = await _owned_run(run_id, user, deps)
    if run["status"] == "running":
        raise HTTPException(409, "This brief is still being vetted.")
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

"""Background vetting runs. A run is started by a request but is NOT tied to it: if the browser refreshes or a
proxy drops the connection, the worker keeps going and persists every result (encrypted), so history is
always complete. The SSE response is only a view of the run's event channel."""
import asyncio
import contextlib
import re
from typing import Any, AsyncIterator, Dict, List, Optional, Set

from src import hygiene, db, doctype, memory, tracing, userdb
from src.auth import User
from src.analysis import HITL_MESSAGE, build_analysis
from src.compilation import merge_with_brief, parse_compilation
from src.documents import Document, pages_from_text, source_payload
from src.compilation import format_locations
from src.extractor import sanitize_case_name
from src.graph import Deps, SCORE_WEIGHTS
from src.types import RawCitation
from src.resilience import APIUnavailable
from src.premium_fortifier import fortify_enabled
from src.vetstream import FORTIFIER_TIMEOUT_S, PING_S, fortifier_for, is_pending, vet_all

_tasks: Set[asyncio.Task] = set()  # strong references so background runs are not garbage collected


class RunChannel:
    """Append-only event log with async iteration; many readers, one writer."""

    def __init__(self) -> None:
        self.events: List[Dict[str, Any]] = []
        self.done = False
        self._cond = asyncio.Condition()

    async def emit(self, event: Dict[str, Any]) -> None:
        async with self._cond:
            self.events.append(event)
            self._cond.notify_all()

    async def close(self) -> None:
        async with self._cond:
            self.done = True
            self._cond.notify_all()

    async def iterate(self, ping_s: float = PING_S) -> AsyncIterator[Optional[Dict[str, Any]]]:
        """Yield events in order; yield None whenever `ping_s` passes with nothing new (keep-alive)."""
        i = 0
        while True:
            async with self._cond:
                if i >= len(self.events) and not self.done:
                    try:
                        await asyncio.wait_for(self._cond.wait(), ping_s)
                    except asyncio.TimeoutError:
                        pass
                batch = self.events[i:]
                finished = self.done
            for event in batch:
                yield event
            i += len(batch)
            if not batch and not finished:
                yield None
            if finished and i >= len(self.events):
                return


def pending_count(run: Dict[str, Any]) -> int:
    return sum(1 for v in run.get("verdicts") or [] if is_pending(v))


def summarize(verdicts: List[Dict[str, Any]], mode: str = "full", unresolved: int = 0) -> Dict[str, Any]:
    """Score (same weights as src.graph) and counts over resolved verdicts. Existence-only runs have no score:
    they report how many authorities were confirmed to exist. While a typo card awaits counsel the score is withheld
    (`score` None, `pending` > 0) and the PDF cannot be exported. `unchecked` counts citations with no verdict (a lookup or the model kept
    failing); when NOTHING was checked there is no score at all (never 100 for a run that verified nothing)."""
    pending = sum(1 for v in verdicts if is_pending(v))
    n = len(verdicts)
    if n == 0 and unresolved and mode != "existence_only":
        return {"score": None, "pending": 0, "unchecked": unresolved, "good": 0, "unverified": 0, "ratio_unconfirmed": 0, "misquoted": 0,
                "fabricated": 0}
    if mode == "existence_only":
        unverified = sum(1 for v in verdicts if v["verdict"] == "UNVERIFIED_REFERENCE")
        return {"mode": mode, "score": None, "good": n - unverified, "unverified": unverified, "misquoted": 0,
                "fabricated": 0, "confirmed": n - unverified, "pending": 0}
    # every judged proposition counts: an authority cited for two points is two claims the brief makes (an unjudged one is not counted)
    judged = [v["verdict"] for v in verdicts] + [p["verdict"] for v in verdicts for p in v.get("propositions") or []
                                                 if isinstance(p, dict) and p.get("verdict") in SCORE_WEIGHTS]
    score = 100 if n == 0 else round(100.0 * sum(SCORE_WEIGHTS[k] for k in judged) / len(judged))
    count = lambda k: sum(1 for v in verdicts if v["verdict"] == k)  # noqa: E731
    return {"score": None if pending else score, "pending": pending, "unchecked": unresolved, "good": count("VERIFIED_GOOD_LAW"),
            "unverified": count("UNVERIFIED_REFERENCE") - pending, "ratio_unconfirmed": count("RATIO_UNCONFIRMED"),
            "misquoted": count("MISQUOTED_JUDGMENT"), "fabricated": count("FABRICATED_PRECEDENT")}


def make_title(text: str, citations: int) -> str:
    first = re.sub(r"\s+", " ", text).strip()
    first = re.split(r"(?<=[.;:!?])\s", first, maxsplit=1)[0] if first else ""
    first = (first[:80] + "…") if len(first) > 80 else first
    return first or f"Brief with {citations} citations"


def register(task: asyncio.Task) -> None:
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def run_worker(channel: RunChannel, user: User, doc: Document, deps: Dict[str, Any],
                     brief: Optional[Document] = None, mode: str = "full") -> None:
    """Parse, classify, (pause for a brief if needed), reserve quota, vet concurrently, persist, remember.
    Never raises; always closes the channel."""
    db_path = deps.get("db_path")
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=db_path, doc_fn=deps.get("doc_fn"),
             citedby_fn=deps.get("citedby_fn"))   # None in production (the live IndianKanoon cited-by search); injected by tests and the trace audit
    run_id: Optional[str] = None
    charged = 0
    lock = asyncio.Lock()
    state: Dict[str, Any] = {"verdicts": [], "unresolved": [], "summary": None, "mode": mode}
    text = doc.text
    stack = contextlib.ExitStack()   # the Langfuse trace of this run (a no-op without keys): metadata only, never the brief
    stack.enter_context(tracing.observation("run-verification", metadata={"mode": mode}))
    try:
        await asyncio.to_thread(db.init_db, db_path)
        try:
            parsed = await asyncio.to_thread(parse_compilation, doc, d.client)
            if brief is not None:
                parsed = await asyncio.to_thread(merge_with_brief, parsed, brief, d.client)
            parsed.citations = [RawCitation(**{**c, "case_name": sanitize_case_name(c["case_name"])})  # type: ignore[typeddict-item]
                                for c in parsed.citations]
            citations = parsed.citations
        except APIUnavailable:
            await channel.emit({"type": "error", "status": 503, "message": "API connection interrupted; please retry."})
            return
        n = len(citations)
        if n == 0:
            await channel.emit({"type": "completed", "run_id": None, "score": 100, "total": 0, "good_law": 0,
                                "misquoted": 0, "fabricated": 0, "unresolved": []})
            return
        category = doctype.classify(doc, parsed.hierarchy, n)
        # A standalone compilation has no pleading to test a proposition against: ask the human, charge nothing.
        if category["document_type"] == doctype.CATEGORY_B and brief is None and mode != "existence_only":
            analysis = build_analysis(parsed, category, paused=True)
            await channel.emit({"type": "needs_brief_context", "message": HITL_MESSAGE, "total": n,
                                "document_analysis": analysis["document_analysis"],
                                "authorities": analysis["authorities"]})
            return
        if n > userdb.MAX_CITATIONS and not user.is_admin:  # abuse guard for ordinary accounts; admin has no cap
            await channel.emit({"type": "error", "status": 413,
                                "message": f"This brief has {n} citations; the limit per run is {userdb.MAX_CITATIONS}."})
            return
        units = userdb.units_for(n)
        if not user.is_admin:
            if not await asyncio.to_thread(userdb.reserve_units, user.email, units, db_path):
                available = await asyncio.to_thread(userdb.units_available, user.email, db_path)
                await channel.emit({"type": "quota_exceeded", "needed": units, "available": available,
                                    "citations": n})
                return
            charged = units
        domain = memory.infer_domain(text)
        state.update({"authorities": parsed.authorities, "hierarchy": parsed.hierarchy, "notes": parsed.notes,
                      "analysis": build_analysis(parsed, category)})
        run_id = await asyncio.to_thread(
            userdb.create_run, user.email,
            source_payload(brief if brief is not None else doc, "brief" if brief is not None else "document"), make_title(text, n), n, charged, domain, db_path,
            {k: state[k] for k in ("authorities", "hierarchy", "notes", "analysis", "mode")})
        left = None if user.is_admin else await asyncio.to_thread(userdb.units_available, user.email, db_path)
        stack.enter_context(tracing.run_context(run_id, user.email, tags=(["admin"] if user.is_admin else []) + [f"mode:{mode}"]))
        tracing.note(citations=n)
        await channel.emit({"type": "run_started", "run_id": run_id, "total": n, "units_charged": charged,
                            "units_left": left, "raw_mentions": parsed.raw_mentions or n, "hierarchy": parsed.hierarchy, "notes": parsed.notes, "mode": mode,
                            "document_type": category["document_type"]})
        await channel.emit({"type": "authorities", "data": parsed.authorities})
        await channel.emit({"type": "progress", "current": 0, "total": n, "citation": "",
                            "message": f"Found {n} citation{'s' if n != 1 else ''}."})

        async def emit(event: Dict[str, Any]) -> None:
            if event["type"] == "citation_resolved":
                async with lock:
                    state["verdicts"].append(event["data"])
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            elif event["type"] == "case_assist":
                async with lock:   # the card's resolution (cards or the uniform notice) is stored the moment the browser gets it
                    for v in state["verdicts"]:
                        if v["id"] == event["id"]:
                            v["case_assist"], v["case_assist_status"] = event["cards"], event["status"]
                            v.pop("case_assist_notice", None)
                            if event.get("notice"):
                                v["case_assist_notice"] = event["notice"]
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            elif event["type"] == "authority_audit":
                async with lock:
                    for v in state["verdicts"]:
                        if v["id"] == event["id"]:
                            i = event.get("proposition")
                            target = v if i is None else ((v.get("propositions") or [])[i] if i < len(v.get("propositions") or []) else None)
                            if target is not None:
                                target["authority_audit"], target["authority_audit_status"] = event.get("block"), event.get("status")
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            elif event["type"] == "citation_unresolved":
                async with lock:
                    state["unresolved"].append({k: v for k, v in event.items() if k != "type"})
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            await channel.emit(event)

        locations = {c["id"]: format_locations((parsed.meta.get(c["id"]) or {}).get("locations")
                                               or [(parsed.meta.get(c["id"]) or {}).get("location")]) for c in citations}
        verdicts, unresolved = await vet_all(citations, d, emit, mode=mode, locations=locations,
                                             variants={c["id"]: (parsed.meta.get(c["id"]) or {}).get("variants") or [] for c in citations},
                                             propositions={c["id"]: (parsed.meta.get(c["id"]) or {}).get("propositions") or [] for c in citations})
        order = {c["id"]: i for i, c in enumerate(citations)}
        state["verdicts"].sort(key=lambda v: order.get(v["id"], 0))
        state["unresolved"].sort(key=lambda u: order.get(u["id"], 0))
        summary = summarize(state["verdicts"], mode, unresolved=len(state["unresolved"]))
        if not state["verdicts"] and charged:  # nothing could be checked: don't charge for it
            await asyncio.to_thread(userdb.refund_units, user.email, charged, db_path)
            charged = 0
        state["summary"] = summary
        tracing.note(good=summary["good"], misquoted=summary["misquoted"], fabricated=summary["fabricated"], unresolved=len(state["unresolved"]))
        tracing.summary(mode=mode, citations=n, good=summary["good"], misquoted=summary["misquoted"], fabricated=summary["fabricated"],
                        unresolved=len(state["unresolved"]), score=summary["score"])
        if summary["score"] is not None:
            tracing.note(score=summary["score"])
            tracing.score("integrity-score", summary["score"])
        try:   # read-only brief hygiene (no model, no charge); never allowed to fail the audit
            with tracing.observation("scan-hygiene") as obs:
                state["hygiene"] = await asyncio.to_thread(hygiene.scan, (brief.text if brief is not None else text))
                obs.update(metadata={"count": len(state["hygiene"])})
        except Exception:
            state["hygiene"] = []
        if fortify_enabled(user) and mode != "existence_only":   # premium: one missing ground, last in the report
            try:
                state["fortifier"] = await asyncio.wait_for(asyncio.to_thread(fortifier_for, brief.text if brief is not None else text,
                                                                              state["verdicts"], d), FORTIFIER_TIMEOUT_S)
            except Exception:
                state["fortifier"] = {"status": "none", "note": "The Fortifier could not complete for this draft."}
            await channel.emit({"type": "fortifier", **state["fortifier"]})
        found = {v["id"] for v in state["verdicts"] if v["verdict"] != "FABRICATED_PRECEDENT"}
        state["analysis"] = build_analysis(parsed, category, {c["id"]: ("exists" if c["id"] in found else "suspect")
                                                               for c in citations})
        await asyncio.to_thread(userdb.save_state, run_id, user.email, state, status="completed",
                                score=summary["score"], counts=summary, db_path=db_path)
        await channel.emit({"type": "completed", "run_id": run_id, "score": summary["score"], "total": n,
                            "good_law": summary["good"], "misquoted": summary["misquoted"],
                            "fabricated": summary["fabricated"], "mode": mode, "pending": summary.get("pending", 0),
                            "confirmed": summary.get("confirmed"), "hygiene": state.get("hygiene") or [],
                            "unresolved": [u["name"] for u in state["unresolved"]]})
        # memory last, and only after the user already has their results
        final = await asyncio.to_thread(userdb.get_run, run_id, user.email, db_path)
        if final:
            try:
                await asyncio.wait_for(asyncio.to_thread(memory.record_run, user.email, final), timeout=20)
            except Exception:
                pass
    except asyncio.CancelledError:
        await _abort(run_id, user, charged, db_path, "interrupted")
        raise
    except Exception:
        await _abort(run_id, user, charged, db_path, "failed")
        await channel.emit({"type": "error", "status": 500, "message": "Something went wrong during verification."})
    finally:
        stack.close()
        await channel.close()


async def _abort(run_id: Optional[str], user: User, charged: int, db_path, status: str) -> None:
    """Fatal failure: refund the units and mark the stored run, without letting cleanup errors escape."""
    try:
        if charged:
            await asyncio.to_thread(userdb.refund_units, user.email, charged, db_path)
        if run_id:
            run = await asyncio.to_thread(userdb.get_run, run_id, user.email, db_path)
            if run:
                state = {k: run.get(k) for k in ("verdicts", "unresolved", "summary", "authorities", "hierarchy", "notes",
                                                 "analysis", "mode", "hygiene", "fortifier")}
                await asyncio.to_thread(userdb.save_state, run_id, user.email, state, status=status, db_path=db_path)
    except Exception:
        pass


def start_run(user: User, source: Any, deps: Dict[str, Any], brief: Any = None, mode: str = "full") -> RunChannel:
    """`source` is a Document (uploaded file, with pages) or plain text; `brief` the optional accompanying pleading."""
    doc = source if isinstance(source, Document) else pages_from_text(str(source))
    brief_doc = None if brief is None else (brief if isinstance(brief, Document) else pages_from_text(str(brief)))
    channel = RunChannel()
    register(asyncio.create_task(run_worker(channel, user, doc, deps, brief_doc, mode)))
    return channel


def apply_recheck(run: Dict[str, Any], citation_id: str, verdict: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Replace one citation's stored outcome after a human recheck and recompute the summary."""
    verdicts = [v for v in run["verdicts"] if v["id"] != citation_id]
    unresolved = [u for u in run["unresolved"] if u["id"] != citation_id]
    if verdict is not None:
        verdicts.append(verdict)
    order = {v["id"]: i for i, v in enumerate(run["verdicts"] + run["unresolved"])}
    verdicts.sort(key=lambda v: order.get(v["id"], 10_000))
    return {"verdicts": verdicts, "unresolved": unresolved, "summary": summarize(verdicts, run.get("mode") or "full", unresolved=len(unresolved)),
            "authorities": run.get("authorities"), "hierarchy": run.get("hierarchy"), "notes": run.get("notes") or [],
            "analysis": run.get("analysis"), "mode": run.get("mode") or "full", "hygiene": run.get("hygiene") or [], "fortifier": run.get("fortifier")}

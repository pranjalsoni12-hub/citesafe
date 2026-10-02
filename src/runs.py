"""Background vetting runs. A run is started by a request but is NOT tied to it: if the browser refreshes or a
proxy drops the connection, the worker keeps going and persists every result (encrypted), so history is
always complete. The SSE response is only a view of the run's event channel."""
import asyncio
import re
from typing import Any, AsyncIterator, Dict, List, Optional, Set

from src import db, memory, userdb
from src.auth import User
from src.extractor import extract_citations_with_fallback
from src.graph import Deps, SCORE_WEIGHTS
from src.resilience import APIUnavailable
from src.vetstream import PING_S, vet_all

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


def summarize(verdicts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Score (same weights as src.graph) and counts over resolved verdicts."""
    n = len(verdicts)
    score = 100 if n == 0 else round(100.0 * sum(SCORE_WEIGHTS[v["verdict"]] for v in verdicts) / n)
    count = lambda k: sum(1 for v in verdicts if v["verdict"] == k)  # noqa: E731
    return {"score": score, "good": count("VERIFIED_GOOD_LAW"), "misquoted": count("MISQUOTED_JUDGMENT"),
            "fabricated": count("FABRICATED_PRECEDENT")}


def make_title(text: str, citations: int) -> str:
    first = re.sub(r"\s+", " ", text).strip()
    first = re.split(r"(?<=[.;:!?])\s", first, maxsplit=1)[0] if first else ""
    first = (first[:80] + "…") if len(first) > 80 else first
    return first or f"Brief with {citations} citations"


def register(task: asyncio.Task) -> None:
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def run_worker(channel: RunChannel, user: User, text: str, deps: Dict[str, Any]) -> None:
    """Extract, reserve quota, vet concurrently, persist, remember. Never raises; always closes the channel."""
    db_path = deps.get("db_path")
    d = Deps(search_fn=deps.get("search_fn"), client=deps.get("client"), db_path=db_path, doc_fn=deps.get("doc_fn"))
    run_id: Optional[str] = None
    charged = 0
    lock = asyncio.Lock()
    state: Dict[str, Any] = {"verdicts": [], "unresolved": [], "summary": None}
    try:
        await asyncio.to_thread(db.init_db, db_path)
        try:
            citations = await asyncio.to_thread(extract_citations_with_fallback, text, d.client)
        except APIUnavailable:
            await channel.emit({"type": "error", "status": 503, "message": "API connection interrupted; please retry."})
            return
        n = len(citations)
        if n == 0:
            await channel.emit({"type": "completed", "run_id": None, "score": 100, "total": 0, "good_law": 0,
                                "misquoted": 0, "fabricated": 0, "unresolved": []})
            return
        if n > userdb.MAX_CITATIONS:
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
        run_id = await asyncio.to_thread(userdb.create_run, user.email, text, make_title(text, n), n, charged,
                                         domain, db_path)
        left = None if user.is_admin else await asyncio.to_thread(userdb.units_available, user.email, db_path)
        await channel.emit({"type": "run_started", "run_id": run_id, "total": n, "units_charged": charged,
                            "units_left": left})
        await channel.emit({"type": "progress", "current": 0, "total": n, "citation": "",
                            "message": f"Found {n} citation{'s' if n != 1 else ''}."})

        async def emit(event: Dict[str, Any]) -> None:
            if event["type"] == "citation_resolved":
                async with lock:
                    state["verdicts"].append(event["data"])
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            elif event["type"] == "citation_unresolved":
                async with lock:
                    state["unresolved"].append({k: v for k, v in event.items() if k != "type"})
                    await asyncio.to_thread(userdb.save_state, run_id, user.email, state, db_path=db_path)
            await channel.emit(event)

        verdicts, unresolved = await vet_all(citations, d, emit)
        order = {c["id"]: i for i, c in enumerate(citations)}
        state["verdicts"].sort(key=lambda v: order.get(v["id"], 0))
        state["unresolved"].sort(key=lambda u: order.get(u["id"], 0))
        summary = summarize(state["verdicts"])
        if not state["verdicts"] and charged:  # nothing could be checked: don't charge for it
            await asyncio.to_thread(userdb.refund_units, user.email, charged, db_path)
            charged = 0
        state["summary"] = summary
        await asyncio.to_thread(userdb.save_state, run_id, user.email, state, status="completed",
                                score=summary["score"], counts=summary, db_path=db_path)
        await channel.emit({"type": "completed", "run_id": run_id, "score": summary["score"], "total": n,
                            "good_law": summary["good"], "misquoted": summary["misquoted"],
                            "fabricated": summary["fabricated"], "unresolved": [u["name"] for u in state["unresolved"]]})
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
        await channel.emit({"type": "error", "status": 500, "message": "Something went wrong while vetting."})
    finally:
        await channel.close()


async def _abort(run_id: Optional[str], user: User, charged: int, db_path, status: str) -> None:
    """Fatal failure: refund the units and mark the stored run, without letting cleanup errors escape."""
    try:
        if charged:
            await asyncio.to_thread(userdb.refund_units, user.email, charged, db_path)
        if run_id:
            run = await asyncio.to_thread(userdb.get_run, run_id, user.email, db_path)
            if run:
                state = {"verdicts": run["verdicts"], "unresolved": run["unresolved"], "summary": run["summary"]}
                await asyncio.to_thread(userdb.save_state, run_id, user.email, state, status=status, db_path=db_path)
    except Exception:
        pass


def start_run(user: User, text: str, deps: Dict[str, Any]) -> RunChannel:
    channel = RunChannel()
    register(asyncio.create_task(run_worker(channel, user, text, deps)))
    return channel


def apply_recheck(run: Dict[str, Any], citation_id: str, verdict: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Replace one citation's stored outcome after a human recheck and recompute the summary."""
    verdicts = [v for v in run["verdicts"] if v["id"] != citation_id]
    unresolved = [u for u in run["unresolved"] if u["id"] != citation_id]
    if verdict is not None:
        verdicts.append(verdict)
    order = {v["id"]: i for i, v in enumerate(run["verdicts"] + run["unresolved"])}
    verdicts.sort(key=lambda v: order.get(v["id"], 10_000))
    return {"verdicts": verdicts, "unresolved": unresolved, "summary": summarize(verdicts)}

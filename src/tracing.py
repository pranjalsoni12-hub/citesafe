"""Langfuse tracing: what ran, how long, which model, tokens, outcomes. NEVER client content.

* No LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY means no tracing: every helper is a pass-through and nothing is imported, built or sent.
* No text ever leaves the process. Three independent layers:
    1. at the source, `input` / `output` are dropped and metadata is limited to an allowlist of low-cardinality keys (`_META`);
    2. at export, `mask_spans` (Langfuse `mask_otel_spans`) deletes every input / output / prompt / completion / content attribute and every
       metadata key outside the allowlist;
    3. exceptions are caught here, not by the SDK (its context manager copies `str(exc)` and the stack trace into span events and the status,
       which no mask can reach): only the exception class and an HTTP status code are recorded.
  `LANGFUSE_CAPTURE_CONTENT=1` lifts layers 1 and 2, for local runs on SYNTHETIC briefs only; it is never set on a deployed host.
* The account is a keyed hash (`user_id`), never the e-mail address.
* A failure of tracing never reaches the application.
"""
import contextlib
import contextvars
import functools
import hashlib
import hmac
import math
import os
import re
import threading
from typing import Any, Callable, Dict, Iterator, Optional

from src import config

_META = {"mode", "citations", "citation_count", "cache", "verdict", "status", "tier", "found", "source", "kind", "treatment", "outcome",
         "cards", "count", "score", "good", "misquoted", "fabricated", "unresolved", "pending", "reason_code", "n", "format",
         "ground_found", "propositions", "audit", "provider", "attempt",
         # the golden-set runner (src/evals.py): synthetic record ids and IndianKanoon request counts; production never sets these
         "record", "bucket", "determinism", "critical", "dataset_version", "ik_requests", "ik_search", "ik_doc", "ik_failed", "ik_cost_inr",
         # its generation metrics: which producer suggested an authority, how the routing door classed it, the judge's fixed grade word
         "suggestions", "suggestion_source", "suggestion_status", "grade", "generation"}
_CONTENT_KEY = re.compile(r"input|output|prompt|completion|content", re.I)
_META_KEY = re.compile(r"^langfuse\.(?:observation|trace)\.metadata\.(.+)$")

_lock = threading.Lock()
_client: Any = None
_built = False


def capture_content() -> bool:
    return os.environ.get("LANGFUSE_CAPTURE_CONTENT", "").strip() == "1"


def enabled() -> bool:
    """Keys are configured (the client itself is built on first use)."""
    return bool((config.secret("LANGFUSE_PUBLIC_KEY") or "").strip() and (config.secret("LANGFUSE_SECRET_KEY") or "").strip())


def _sample_rate() -> float:
    try:
        return min(1.0, max(0.0, float(os.environ.get("LANGFUSE_SAMPLE_RATE", "1"))))
    except ValueError:
        return 1.0


def _environment() -> str:
    raw = (config.secret("LANGFUSE_TRACING_ENVIRONMENT") or os.environ.get("RAILWAY_ENVIRONMENT_NAME") or "development").lower()
    clean = re.sub(r"[^a-z0-9_-]", "-", raw).strip("-")
    return "default" if not clean or clean.startswith("langfuse") else clean


def _release() -> Optional[str]:
    return (os.environ.get("RAILWAY_GIT_COMMIT_SHA") or "")[:7] or None


def _clean_meta(meta: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Allowlisted keys with scalar values only (strings short): never a claim, a case name or a sentence."""
    if capture_content():
        return dict(meta or {})
    out: Dict[str, Any] = {}
    for k, v in (meta or {}).items():
        if k in _META and (isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) <= 40 and "\n" not in v)):
            out[k] = v
    return out


# The ONLY free-form strings allowed through the mask: the run's counts-only root summary, in a fixed format built from integers
# (`summary` below). Anything else in an input / output attribute, or a near miss with one extra word, is deleted.
_SUMMARY_IN = re.compile(r'^"?verify \d+ citations? \((?:full|existence_only)\)"?$')
_SUMMARY_OUT = re.compile(r'^"?\d+ citations? \(\d+ verified, \d+ misquoted, \d+ fabricated, \d+ unresolved\)(?: \u00b7 score \d+)?"?$')


def _is_summary(key: str, value: Any) -> bool:
    if not isinstance(value, str):
        return False
    return bool((_SUMMARY_IN if "input" in key else _SUMMARY_OUT).match(value)) if ("input" in key) != ("output" in key) else False


def mask_spans(*, params) -> Optional[Any]:
    """Export-time safety net (Langfuse `mask_otel_spans`): delete content attributes (except the counts-only summary) and any metadata key
    outside the allowlist."""
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch
    patches = {}
    for ident, span in params.spans.items():
        doomed = []
        for key, value in span.attributes.items():
            m = _META_KEY.match(key)
            if (m and m.group(1) not in _META) or (not m and _CONTENT_KEY.search(key) and not _is_summary(key, value)):
                doomed.append(key)
        if doomed:
            patches[ident] = OtelSpanPatch(delete_attributes=tuple(doomed), set_attributes={"masking.applied": True})
    return MaskOtelSpansResult(span_patches=patches) if patches else None


def _client_kwargs() -> Dict[str, Any]:
    kw: Dict[str, Any] = {"sample_rate": _sample_rate(), "environment": _environment()}
    if _release():
        kw["release"] = _release()
    if not capture_content():
        kw["mask_otel_spans"] = mask_spans
    return kw


def _build(**kw):
    from langfuse import Langfuse
    return Langfuse(public_key=config.secret("LANGFUSE_PUBLIC_KEY"), secret_key=config.secret("LANGFUSE_SECRET_KEY"),
                    base_url=config.secret("LANGFUSE_BASE_URL") or config.secret("LANGFUSE_HOST") or None, **kw)


def reset() -> None:
    """Forget the client (tests, and after the environment changes)."""
    global _client, _built
    with _lock:
        _client, _built = None, False


def _get() -> Optional[Any]:
    global _client, _built
    with _lock:
        if _built:
            return _client
        _built = True
        if not enabled():
            return None
        try:
            _client = _build(**_client_kwargs())
        except Exception:
            _client = None
        return _client


class _Noop:
    """The handle when tracing is off or failed: accepts everything, does nothing."""

    def update(self, **kw: Any) -> "_Noop":
        return self

    def end(self) -> None:
        return None


_NOOP = _Noop()


class _Handle:
    def __init__(self, obs: Any):
        self._obs = obs

    def update(self, **kw: Any) -> "_Handle":
        """Usage, level, status and allowlisted metadata only; `input` / `output` are dropped unless content capture is on."""
        try:
            if not capture_content():
                kw.pop("input", None)
                kw.pop("output", None)
            if "metadata" in kw:
                kw["metadata"] = _clean_meta(kw["metadata"])
            self._obs.update(**kw)
        except Exception:
            pass
        return self

    def end(self) -> None:
        return None


def _describe(e: BaseException) -> str:
    """'RateLimitError 429': the exception class and an HTTP status code. Never the message (it may quote a brief)."""
    code = getattr(e, "status_code", None) or getattr(e, "code", None)
    return type(e).__name__ + (f" {code}" if isinstance(code, int) else "")


@contextlib.contextmanager
def observation(name: str, *, as_type: str = "span", metadata: Optional[Dict[str, Any]] = None, model: Optional[str] = None,
                model_parameters: Optional[Dict[str, Any]] = None, **content: Any) -> Iterator[Any]:
    """One traced step. Nested calls nest (also across `asyncio.to_thread`; use `attach` for thread pools). An exception inside is recorded as
    its class (and HTTP code) only and then propagates unchanged."""
    lf = _get()
    if lf is None:
        yield _NOOP
        return
    kw: Dict[str, Any] = {"as_type": as_type, "name": name}
    if metadata:
        kw["metadata"] = _clean_meta(metadata)
    if as_type == "generation":
        if model:
            kw["model"] = model
        if model_parameters:
            kw["model_parameters"] = model_parameters
    if capture_content():
        kw.update({k: v for k, v in content.items() if k in ("input", "output")})
    try:
        cm = lf.start_as_current_observation(**kw)
        obs = cm.__enter__()
    except Exception:
        yield _NOOP
        return
    handle = _Handle(obs)
    err: Optional[BaseException] = None
    try:
        yield handle
    except BaseException as e:   # noqa: BLE001 - recorded by class, re-raised below; the SDK must never see it (it would record the message)
        err = e
        handle.update(level="ERROR", status_message=_describe(e))
    try:
        cm.__exit__(None, None, None)
    except Exception:
        pass
    if err is not None:
        raise err


def user_id(email: str) -> str:
    """A stable keyed hash of the account (cost and quality per account, without the address)."""
    key = (config.secret("SESSION_SECRET") or "citesafe").encode()
    return hmac.new(key, (email or "").strip().lower().encode(), hashlib.sha256).hexdigest()[:16]


@contextlib.contextmanager
def run_context(run_id: Optional[str], email: str, tags: Optional[list] = None, *, version: Optional[str] = None,
                metadata: Optional[Dict[str, Any]] = None) -> Iterator[None]:
    """Session (the run), hashed user, tags, and optionally a version and allowlisted trace metadata for every observation made inside."""
    if _get() is None:
        yield
        return
    try:
        from langfuse import propagate_attributes
        extra = [t.strip() for t in (config.secret("LANGFUSE_TAGS") or "").split(",") if t.strip()]   # e.g. 'synthetic-audit' for an audit run
        kw: Dict[str, Any] = {}
        if version and len(version) <= 40:
            kw["version"] = version
        meta = {k: str(v) for k, v in _clean_meta(metadata).items()}
        if meta:
            kw["metadata"] = meta
        cm = propagate_attributes(session_id=run_id or None, user_id=user_id(email),
                                  tags=[t for t in (list(tags or []) + extra) if len(t) <= 40] or None, **kw)
        cm.__enter__()
    except Exception:
        yield
        return
    try:
        yield
    finally:
        try:
            cm.__exit__(None, None, None)
        except Exception:
            pass


def note(**metadata: Any) -> None:
    """Add allowlisted metadata (cache=hit, verdict=...) to the current observation."""
    lf = _get()
    if lf is None:
        return
    try:
        lf.update_current_span(metadata=_clean_meta(metadata))
    except Exception:
        pass


def _count(x: Any) -> Optional[int]:
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 0 else None


def summary(*, mode: str, citations: Any, good: Any, misquoted: Any, fabricated: Any, unresolved: Any, score: Any = None) -> None:
    """The root's input and output, readable at a glance and made of integers only ('2 citations (1 verified, 0 misquoted, 1 fabricated,
    0 unresolved) · score 50'). Anything that is not a non-negative integer, or an unknown mode, drops the whole summary: a root with no
    summary is fine, a root with text is not."""
    lf = _get()
    if lf is None:
        return
    n, g, m, f, u = (_count(x) for x in (citations, good, misquoted, fabricated, unresolved))
    sc = None if score is None else _count(round(score) if isinstance(score, float) else score)
    if None in (n, g, m, f, u) or mode not in ("full", "existence_only") or (score is not None and sc is None):
        return
    word = "citation" if n == 1 else "citations"
    try:
        lf.update_current_span(input=f"verify {n} {word} ({mode})",
                               output=f"{n} {word} ({g} verified, {m} misquoted, {f} fabricated, {u} unresolved)" + (f" \u00b7 score {sc}" if sc is not None else ""))
    except Exception:
        pass


# Scores reach Langfuse through its ingestion API, not as spans, so the export mask never sees them: a score is a fixed name and a number or
# a label from a closed vocabulary, never free text, never a comment or score metadata.
FAILURE_MODES = (
    "Hallucination Accepted", "False Fabrication", "Distorted Holding Missed", "False Contrary Ruling", "Holding Not Located",
    "Judgment Not Read", "Extraction Missed", "Altered Quote Missed", "False Altered Quote", "Dead Law Missed", "False Adverse Treatment",
    "Audit Skipped (Citation Failed)", "Flag Mismatch", "Other: Citation", "Other: Quotation", "Other: Precedent",
    "Not Measured: Unresolved", "Not Measured: Treatment Not Checked", "Not Measured: Pipeline Error",
    "Context Loss",   # the passage that decides the point never came back from IndianKanoon: a retrieval failure, not the model's
    # generation metrics (an authority or ground the product itself suggested; src/suggestions.py, src/generation_judge.py)
    "Unverified Suggestion", "Adverse Suggestion", "Ungrounded Suggestion", "Suggestion Citation Typo", "Irrelevant Ground",
    "Irrelevant Recommendation", "Invalid Alternative", "Redundant Ground", "Missing Suggestion", "Unexpected Suggestion", "AI Leak",
    "Formatting Error", "Not Measured: Judge Ungrounded")
# the Human-AI alignment matrix: human ground truth (Good = cleared to cite) against the product's call
QUADRANTS = ("Q1_Aligned_Success", "Q2_False_Negative", "Q3_False_Positive", "Q4_Aligned_Failure")
RUN_STATUSES = ("Completed", "Stopped: IndianKanoon Quota")
_CATEGORIES = {"failure_mode": FAILURE_MODES, "alignment_quadrant": QUADRANTS, "run_status": RUN_STATUSES}
_SCORE_NAME = re.compile(r"^[a-z][a-z0-9_.-]{0,39}$")


def _score_value(name: str, value: Any, data_type: str) -> Optional[Any]:
    """The value to send, or None when the score is outside the vocabulary (then nothing is sent)."""
    if not _SCORE_NAME.match(name or ""):
        return None
    if data_type == "CATEGORICAL":
        return value if isinstance(value, str) and value in _CATEGORIES.get(name, ()) else None
    if isinstance(value, bool):
        value = int(value)
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    if data_type == "BOOLEAN":
        return float(value) if value in (0, 1) else None
    return float(value) if data_type == "NUMERIC" else None


def score(name: str, value: Any, *, data_type: str = "NUMERIC", score_id: Optional[str] = None, config_id: Optional[str] = None) -> None:
    """A score on the current trace: NUMERIC (a finite number), BOOLEAN (0 / 1) or CATEGORICAL (a label of `_CATEGORIES[name]`). A Langfuse
    Score Config id may be set per score name in the environment (LANGFUSE_SCORE_CONFIG_<NAME>). Anything else is dropped; never raises."""
    _send("score_current_trace", name, value, data_type, score_id, config_id)


def score_span(name: str, value: Any, *, data_type: str = "NUMERIC", score_id: Optional[str] = None, config_id: Optional[str] = None) -> None:
    """`score` on the current OBSERVATION instead of the trace (same names, vocabulary and config ids): one suggested authority's scores
    on its own `verify-suggestion` span, beside the brief citation's trace-level scores."""
    _send("score_current_span", name, value, data_type, score_id, config_id)


def _send(method: str, name: str, value: Any, data_type: str, score_id: Optional[str], config_id: Optional[str]) -> None:
    lf = _get()
    if lf is None:
        return
    sent = _score_value(name, value, data_type)
    if sent is None:
        return
    kw: Dict[str, Any] = {"name": name, "value": sent, "data_type": data_type}
    config_id = config_id or (os.environ.get("LANGFUSE_SCORE_CONFIG_" + re.sub(r"[^A-Z0-9]", "_", name.upper())) or "").strip() or None
    if score_id:
        kw["score_id"] = score_id
    if config_id:
        kw["config_id"] = config_id
    try:
        getattr(lf, method)(**kw)
    except Exception:
        pass


def current_trace_id() -> Optional[str]:
    """The current trace's id (for deterministic score ids), or None when tracing is off or nothing is open."""
    lf = _get()
    if lf is None:
        return None
    try:
        return lf.get_current_trace_id()
    except Exception:
        return None


def current_observation_id() -> Optional[str]:
    """The current observation's id (for deterministic span-score ids), or None when tracing is off or nothing is open."""
    lf = _get()
    if lf is None:
        return None
    try:
        return lf.get_current_observation_id()
    except Exception:
        return None


def observed(name: str, *, as_type: str = "span") -> Callable[[Callable], Callable]:
    """`observation` as a decorator, read like Langfuse's `@observe(name=...)`: the call is one traced step and nested calls nest under it,
    but no argument or return value is recorded and an exception is recorded by class only (the SDK's own decorator records both)."""
    def wrap(fn: Callable) -> Callable:
        @functools.wraps(fn)
        def inner(*a: Any, **k: Any) -> Any:
            with observation(name, as_type=as_type):
                return fn(*a, **k)
        return inner
    return wrap


def attach(fn: Callable) -> Callable:
    """`fn` run in a copy of the CURRENT context, so spans made in a pool thread keep their parent (`ThreadPoolExecutor` does not copy it;
    `asyncio.to_thread` does). One copy per call: a context cannot be entered by two threads at once."""
    base = contextvars.copy_context()
    return lambda *a, **k: base.copy().run(fn, *a, **k)


def flush() -> None:
    lf = _get() if _built else None
    if lf is None:
        return
    try:
        lf.flush()
    except Exception:
        pass

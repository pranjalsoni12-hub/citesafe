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
import hashlib
import hmac
import os
import re
import threading
from typing import Any, Callable, Dict, Iterator, Optional

from src import config

_META = {"mode", "citations", "citation_count", "cache", "verdict", "status", "tier", "found", "source", "kind", "treatment", "outcome",
         "cards", "count", "score", "good", "misquoted", "fabricated", "unresolved", "pending", "reason_code", "n", "format",
         "ground_found", "propositions", "audit", "provider", "attempt"}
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
def run_context(run_id: Optional[str], email: str, tags: Optional[list] = None) -> Iterator[None]:
    """Session (the run), hashed user and tags for every observation made inside."""
    if _get() is None:
        yield
        return
    try:
        from langfuse import propagate_attributes
        extra = [t.strip() for t in (config.secret("LANGFUSE_TAGS") or "").split(",") if t.strip()]   # e.g. 'synthetic-audit' for an audit run
        cm = propagate_attributes(session_id=run_id or None, user_id=user_id(email),
                                  tags=[t for t in (list(tags or []) + extra) if len(t) <= 40] or None)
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


def score(name: str, value: float) -> None:
    """A numeric score on the current trace (the run's integrity score)."""
    lf = _get()
    if lf is None:
        return
    try:
        lf.score_current_trace(name=name, value=float(value), data_type="NUMERIC")
    except Exception:
        pass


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

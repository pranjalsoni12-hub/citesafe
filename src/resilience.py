"""Background retries for flaky network/LLM calls. Failures never turn into verdicts."""
import time
from typing import Callable, Optional, Set, TypeVar

T = TypeVar("T")

RETRY_DELAYS = (2, 4)  # seconds before retry 1 and retry 2 -> 3 attempts in total
PERMANENT_CODES = {400, 401, 402, 403, 404}  # retrying can't help
MAX_RETRY_AFTER_S = 10  # longest Retry-After we will honour before a retry (search/doc calls)
LLM_MAX_RETRY_AFTER_S = 30  # LLM rate limits are per-minute, so a 429 deserves a longer wait


class APIUnavailable(Exception):
    """A dependency kept failing after all retries. Carries the last HTTP-style code, if any."""

    def __init__(self, service: str, reason: str, code: Optional[int] = None):
        super().__init__(f"{service} unavailable ({reason})")
        self.service, self.reason, self.code = service, reason, code


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def error_code(e: BaseException) -> Optional[int]:
    """HTTP-style status code from SDK / urllib / our own errors, if there is one."""
    for attr in ("code", "status", "status_code"):
        v = getattr(e, attr, None)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def is_json_validate_failed(e: BaseException) -> bool:
    """Groq answers HTTP 400 `json_validate_failed` when the model's JSON was malformed (a stray quote, a cut-off string).
    Unlike other 400s this is about one generation, so a retry can succeed."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        err = body.get("error") if isinstance(body.get("error"), dict) else body
        if isinstance(err, dict) and err.get("code") == "json_validate_failed":
            return True
    return "json_validate_failed" in str(e)


def describe(e: BaseException) -> str:
    """Exception class plus code / status when available - never the message (may hold user text)."""
    parts = [type(e).__name__]
    code, status = getattr(e, "code", None), getattr(e, "status", None)
    if not isinstance(code, int) and isinstance(getattr(e, "status_code", None), int):
        code = e.status_code  # openai-style errors
    if isinstance(code, int):
        parts.append(str(code))
    if isinstance(status, str) and status:
        parts.append(status)
    elif isinstance(status, int) and not isinstance(code, int):
        parts.append(str(status))
    return " ".join(parts)


def retry_after_hint(e: BaseException) -> Optional[float]:
    """Seconds from a Retry-After hint: our own `retry_after` attribute or an HTTP response header."""
    v = getattr(e, "retry_after", None)
    if v is None:
        headers = getattr(getattr(e, "response", None), "headers", None)
        try:
            v = headers.get("retry-after") if headers is not None else None
        except Exception:
            v = None
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None  # e.g. an HTTP-date


def retry_call(fn: Callable[[], T], service: str, *, permanent: Set[int] = PERMANENT_CODES,
               max_retry_after: float = MAX_RETRY_AFTER_S) -> T:
    """Call fn(); on failure retry up to 2 more times (2 s, 4 s backoff), then raise APIUnavailable.

    Every failed attempt logs one stdout line with the exception type and code only.
    """
    attempts = len(RETRY_DELAYS) + 1
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            label, code = describe(e), error_code(e)
            if (code in permanent and not is_json_validate_failed(e)) or attempt == attempts:
                print(f"[resilience] {service} call failed (attempt {attempt}/{attempts}): {label} - giving up",
                      flush=True)
                raise APIUnavailable(service, label, code) from None
            delay = RETRY_DELAYS[attempt - 1]
            hinted = retry_after_hint(e)  # server-supplied Retry-After (e.g. on a 429)
            if hinted and hinted > 0:
                delay = max(delay, min(hinted, max_retry_after))
            print(f"[resilience] {service} call failed (attempt {attempt}/{attempts}): {label} - "
                  f"retrying in {delay}s", flush=True)
            _sleep(delay)
    raise APIUnavailable(service, "unknown")  # unreachable

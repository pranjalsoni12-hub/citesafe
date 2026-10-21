"""Background retries for flaky network/LLM calls. Failures never turn into verdicts."""
import re
import time
from typing import Callable, Dict, Optional, Set, TypeVar

T = TypeVar("T")

RETRY_DELAYS = (2, 4)  # seconds before retry 1 and retry 2 -> 3 attempts in total
PERMANENT_CODES = {400, 401, 402, 403, 404}  # retrying can't help
MAX_RETRY_AFTER_S = 10  # longest Retry-After we will honour before a retry (search/doc calls)
LLM_MAX_RETRY_AFTER_S = 30  # LLM rate limits are per-minute, so a 429 deserves a longer wait


class APIUnavailable(Exception):
    """A dependency kept failing after all retries. Carries the last HTTP-style code, if any; `daily_limit` when the provider's DAILY quota
    is spent (retrying today cannot help)."""

    def __init__(self, service: str, reason: str, code: Optional[int] = None, daily_limit: bool = False):
        super().__init__(f"{service} unavailable ({reason})")
        self.service, self.reason, self.code, self.daily_limit = service, reason, code, daily_limit


# A provider's DAILY cap (Groq: 429 'tokens per day (TPD)' / 'requests per day (RPD)'). Retrying for 90 s cannot help, so the first such answer
# blocks further calls to that service until the time the provider names (live QA, 2026-10-21: every remaining call burnt 3 x 30 s, then failed).
_DAILY = re.compile(r"\b(?:tokens|requests)\s+per\s+day\b|\((?:TPD|RPD)\)", re.I)
_WAIT = re.compile(r"try\s+again\s+in\s+((?:\d+(?:\.\d+)?[hms])+)", re.I)
DAILY_DEFAULT_WAIT_S = 3600.0
_DAILY_UNTIL: Dict[str, float] = {}


def daily_limit_wait(e: BaseException) -> Optional[float]:
    """Seconds until a daily-capped provider accepts calls again, or None when `e` is not a daily-cap answer."""
    if error_code(e) != 429 or not _DAILY.search(str(e)):
        return None
    m = _WAIT.search(str(e))
    if not m:
        return retry_after_hint(e) or DAILY_DEFAULT_WAIT_S
    return sum(float(n) * {"h": 3600, "m": 60, "s": 1}[u.lower()] for n, u in re.findall(r"(\d+(?:\.\d+)?)([hms])", m.group(1), re.I))


def daily_limit_until(service: str) -> Optional[float]:
    """Epoch time the service's daily cap lifts (None when it is not capped)."""
    until = _DAILY_UNTIL.get(service)
    if until is not None and until <= time.time():
        _DAILY_UNTIL.pop(service, None)
        return None
    return until


def daily_limited(service: Optional[str] = None) -> bool:
    """Is that service (any service, when None) under a daily cap right now?"""
    return any(daily_limit_until(s) for s in ([service] if service else list(_DAILY_UNTIL)))


def set_daily_limit(service: str, until: float) -> None:
    """Hold `service` under a daily cap until the epoch time `until` (our own budget, GROQ_DAILY_TOKEN_LIMIT, ran out before the provider's)."""
    _DAILY_UNTIL[service] = max(until, _DAILY_UNTIL.get(service, 0.0))


def reset_daily_limits() -> None:
    _DAILY_UNTIL.clear()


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
    if daily_limit_until(service):
        raise APIUnavailable(service, "daily limit", 429, daily_limit=True)
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            if isinstance(e, APIUnavailable) and e.daily_limit:   # our own daily budget refused before any request: never retried
                raise
            label, code = describe(e), error_code(e)
            wait = daily_limit_wait(e)
            if wait is not None:
                _DAILY_UNTIL[service] = time.time() + wait
                print(f"[resilience] {service} daily limit reached: {label} - no retries for {round(wait)}s", flush=True)
                raise APIUnavailable(service, label, code, daily_limit=True) from None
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

"""Background retries for flaky network/LLM calls. Failures never turn into verdicts."""
import time
from typing import Callable, Optional, Set, TypeVar

T = TypeVar("T")

RETRY_DELAYS = (2, 4)  # seconds before retry 1 and retry 2 -> 3 attempts in total
PERMANENT_CODES = {400, 401, 402, 403, 404}  # retrying can't help


class APIUnavailable(Exception):
    """A dependency kept failing after all retries. Carries the last HTTP-style code, if any."""

    def __init__(self, service: str, reason: str, code: Optional[int] = None):
        super().__init__(f"{service} unavailable ({reason})")
        self.service, self.reason, self.code = service, reason, code


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def error_code(e: BaseException) -> Optional[int]:
    """HTTP-style status code from SDK / urllib / our own errors, if there is one."""
    for attr in ("code", "status"):
        v = getattr(e, attr, None)
        if isinstance(v, int) and not isinstance(v, bool):
            return v
    return None


def describe(e: BaseException) -> str:
    """Exception class plus code / status when available - never the message (may hold user text)."""
    parts = [type(e).__name__]
    code, status = getattr(e, "code", None), getattr(e, "status", None)
    if isinstance(code, int):
        parts.append(str(code))
    if isinstance(status, str) and status:
        parts.append(status)
    elif isinstance(status, int) and not isinstance(code, int):
        parts.append(str(status))
    return " ".join(parts)


def retry_call(fn: Callable[[], T], service: str, *, permanent: Set[int] = PERMANENT_CODES) -> T:
    """Call fn(); on failure retry up to 2 more times (2 s, 4 s backoff), then raise APIUnavailable.

    Every failed attempt logs one stdout line with the exception type and code only.
    """
    attempts = len(RETRY_DELAYS) + 1
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            label, code = describe(e), error_code(e)
            if code in permanent or attempt == attempts:
                print(f"[resilience] {service} call failed (attempt {attempt}/{attempts}): {label} - giving up",
                      flush=True)
                raise APIUnavailable(service, label, code) from None
            delay = RETRY_DELAYS[attempt - 1]
            print(f"[resilience] {service} call failed (attempt {attempt}/{attempts}): {label} - "
                  f"retrying in {delay}s", flush=True)
            _sleep(delay)
    raise APIUnavailable(service, "unknown")  # unreachable

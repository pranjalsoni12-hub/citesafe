"""In-memory verdict cache: vetting the same citation + claim again returns the same verdict instantly.

Why: LLM output is not perfectly repeatable, so re-vetting the same draft could flip a verdict. Only
Verified / Misquoted verdicts are stored (Fabricated and unresolved never are, like the SQLite cache), keyed
by normalized case name + reporter + claim and the model that produced them. Per process: a restart clears it.
Disable with CITESAFE_VERDICT_CACHE=0.
"""
import hashlib
import os
import threading
import time
from collections import OrderedDict
from typing import Optional

from src import db
from src.types import RawCitation, VerificationResult

TTL_S = 24 * 3600
MAX_ENTRIES = 2000
_CACHEABLE = {"VERIFIED_GOOD_LAW", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED"}

_lock = threading.Lock()
_entries: "OrderedDict[str, tuple]" = OrderedDict()  # key -> (stored_at, VerificationResult)


def enabled() -> bool:
    return os.environ.get("CITESAFE_VERDICT_CACHE", "1").strip() != "0"


def make_key(citation: RawCitation, model_id: str) -> str:
    parts = (db.normalize_text(citation["case_name"]), db.normalize_text(citation["reporter"] or ""),
             db.normalize_text(citation["claimed_holding"]), model_id)
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def get(key: str) -> Optional[VerificationResult]:
    if not enabled():
        return None
    with _lock:
        item = _entries.get(key)
        if item is None:
            return None
        stored_at, result = item
        if time.monotonic() - stored_at > TTL_S:
            del _entries[key]
            return None
        _entries.move_to_end(key)
        return dict(result)  # type: ignore[return-value]


def put(key: str, result: VerificationResult) -> None:
    if not enabled() or result["status"] not in _CACHEABLE:
        return
    with _lock:
        _entries[key] = (time.monotonic(), dict(result))
        _entries.move_to_end(key)
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)


def clear() -> None:
    with _lock:
        _entries.clear()

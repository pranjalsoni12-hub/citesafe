"""Mem0 semantic memory (hosted). One memory scope per user: user_id = email.

Only DERIVED facts are stored (domain, courts, precedents checked, flagged citations). Never the brief
text or the claims. Every public function swallows failures: memory is a nicety, never a blocker.
"""
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from src import config

os.environ.setdefault("MEM0_TELEMETRY", "False")  # no usage telemetry from the SDK

_client: Any = None
_client_lock = threading.Lock()
_insight_cache: Dict[str, tuple] = {}
INSIGHT_TTL_S = 60

DOMAINS = [  # (label, regex) in priority order
    ("a writ petition", r"\bwrit\b|article\s*(226|32)\b|certiorari|mandamus|habeas"),
    ("a bail or criminal matter", r"\bbail\b|\bfir\b|\bcrpc\b|\bbnss\b|\bipc\b|\bbns\b|cognizable|anticipatory"),
    ("an arbitration matter", r"\barbitrat\w*|\barbitral\b|\bconciliation\b"),
    ("an intellectual property matter", r"trade\s*mark|\bcopyright\b|\bpatent\b|passing\s*off|infring"),
    ("a tax matter", r"income[\s-]*tax|\bgst\b|assessment|\bcustoms\b|\btribunal\b.*tax"),
    ("a constitutional matter", r"fundamental right|article\s*(14|19|21)\b|basic structure|constitutional"),
    ("a commercial dispute", r"commercial\s*(court|suit)|specific performance|breach of contract|\bsarfaesi\b"),
    ("a civil or property matter", r"\bcpc\b|injunction|specific relief|title suit|\bpartition\b|tenan"),
    ("a company law or insolvency matter", r"\bibc\b|insolvency|\bnclt\b|\bnclat\b|companies act"),
    ("a family law matter", r"divorce|maintenance|custody|hindu marriage|muslim personal law|talaq"),
]


def infer_domain(text: str) -> Optional[str]:
    """Cheap keyword heuristic for the brief's area of law (None if nothing matches)."""
    low = (text or "").lower()
    for label, pattern in DOMAINS:
        if re.search(pattern, low):
            return label
    return None


def _court_kind(court: Optional[str]) -> Optional[str]:
    c = (court or "").lower()
    if "supreme court" in c:
        return "Supreme Court of India"
    if "high court" in c:
        return court.strip()
    return court.strip() if court and court.strip() else None


def build_fact(run: Dict[str, Any]) -> Dict[str, Any]:
    """The derived-facts memory for a finished run: {'text': ..., 'metadata': ...}. No brief text, no claims."""
    verdicts = run.get("verdicts", [])
    courts = sorted({k for k in (_court_kind(v.get("court")) for v in verdicts) if k})
    names = [v.get("case_name") or v.get("citation") for v in verdicts]
    fabricated = [v.get("citation") for v in verdicts if v["verdict"] == "FABRICATED_PRECEDENT"]
    misquoted = [v.get("case_name") or v.get("citation") for v in verdicts if v["verdict"] == "MISQUOTED_JUDGMENT"]
    n = run.get("citations_total", len(verdicts))
    parts = [f"Verified {n} citation{'s' if n != 1 else ''} for {run.get('domain') or 'a legal matter'}."]
    if courts:
        parts.append("Courts of the precedents checked: " + ", ".join(courts[:8]) + ".")
    if names:
        parts.append("Precedents checked: " + "; ".join(names[:25]) + ".")
    if fabricated:
        parts.append("Fabricated citations flagged: " + "; ".join(fabricated[:15]) + ".")
    if misquoted:
        parts.append("Misquoted judgments flagged: " + "; ".join(misquoted[:15]) + ".")
    return {"text": " ".join(parts),
            "metadata": {"kind": "vetted_brief", "domain": run.get("domain"), "citations": n,
                         "courts": courts[:8], "fabricated": len(fabricated), "misquoted": len(misquoted),
                         "score": run.get("score"), "run_id": run.get("run_id")}}


def _get_client():
    global _client
    if os.environ.get("CITESAFE_DISABLE_MEMORY") == "1":  # demos and local runs that must not touch real memory
        return None
    with _client_lock:
        if _client is None:
            key = config.secret("MEM0_API_KEY")
            if not key:
                return None
            from mem0 import MemoryClient
            _client = MemoryClient(api_key=key)
        return _client


def set_client(client: Any) -> None:
    """Test seam."""
    global _client
    _client = client
    _insight_cache.clear()


def record_run(email: str, run: Dict[str, Any]) -> bool:
    """Store the run's derived facts. True if stored; False if memory is off or failed."""
    try:
        client = _get_client()
        if client is None:
            return False
        fact = build_fact(run)
        client.add(fact["text"], user_id=email.strip().lower(), metadata=fact["metadata"], infer=False)
        _insight_cache.pop(email.strip().lower(), None)
        return True
    except Exception as e:
        print(f"[memory] could not store memory ({type(e).__name__})", flush=True)
        return False


def _welcome(domain: Optional[str], citations: Optional[int]) -> str:
    if citations:
        return (f"Welcome back. You recently verified {citations} citation{'s' if citations != 1 else ''}"
                + (f" for {domain}." if domain else "."))
    return "Welcome back."


def insights(email: str, history: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Dashboard insight from Mem0 memories (cached briefly); falls back to our own history if Mem0 is
    unavailable or empty. Returns {'welcome': str, 'memories': [str], 'source': 'mem0'|'history'|'none'}."""
    email = email.strip().lower()
    cached = _insight_cache.get(email)
    if cached and time.monotonic() - cached[0] < INSIGHT_TTL_S:
        return cached[1]
    result: Optional[Dict[str, Any]] = None
    try:
        client = _get_client()
        if client is not None:
            data = client.get_all(filters={"user_id": email}, page=1, page_size=20)
            items = data.get("results", []) if isinstance(data, dict) else []
            items = sorted(items, key=lambda m: m.get("created_at") or "", reverse=True)
            if items:
                meta = items[0].get("metadata") or {}
                result = {"welcome": _welcome(meta.get("domain"), meta.get("citations")),
                          "memories": [m.get("memory", "") for m in items[:5] if m.get("memory")],
                          "source": "mem0"}
    except Exception as e:
        print(f"[memory] could not read memories ({type(e).__name__})", flush=True)
    if result is None:
        done = [r for r in history if r.get("status") == "completed"]
        if done:
            last = done[0]
            result = {"welcome": _welcome(last.get("domain"), last.get("citations_total")), "memories": [],
                      "source": "history"}
        else:
            result = {"welcome": "Welcome. Run your first verification to get started.", "memories": [], "source": "none"}
    _insight_cache[email] = (time.monotonic(), result)
    return result


def forget(email: str) -> bool:
    try:
        client = _get_client()
        if client is None:
            return False
        client.delete_all(user_id=email.strip().lower())  # (verified live: the filters= form is rejected)
        _insight_cache.pop(email.strip().lower(), None)
        return True
    except Exception as e:
        print(f"[memory] could not delete memories ({type(e).__name__})", flush=True)
        return False

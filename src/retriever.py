"""IndianKanoon ground-truth retrieval via DuckDuckGo (ARCHITECTURE.md §4)."""
import html
import json
import os
import random
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional

from src.excerpts import html_to_text
from src import config, resilience
from src.resilience import APIUnavailable, retry_call
from src.types import RetrievalResult

MAX_RESULTS = 5
_DOC_RE = re.compile(r"https?://(?:www\.)?indiankanoon\.org/doc/(\d+)/?")
_PARTY_SPLIT_RE = re.compile(r"\s+(?:v\.?|vs\.?|versus)\s+", re.I)
_YEAR_IN_TITLE = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")
_TITLE_SUFFIX = re.compile(r"\s*[-|]\s*Indian Kanoon\s*$", re.I)


IK_API_URL = "https://api.indiankanoon.org/search/"
IK_TIMEOUT_S = 10
IK_USER_AGENT = "CiteSafe/1.0 (legal citation verifier)"  # Cloudflare 1010-blocks the default Python-urllib agent
PACING_DEFAULT = (1.2, 2.5)  # seconds between consecutive outbound search/doc requests
IK_DISABLE_S = 600  # after an auth/credit failure, skip the API for this long
_TAG_RE = re.compile(r"<[^>]+>")
_ik_disabled_until = 0.0
_ik_errored = False
_pace_lock = threading.Lock()
_last_request_at = 0.0


def _pacing_range():
    """CITESAFE_PACING_S="1.2,2.5" (min,max seconds); "0" disables pacing."""
    raw = os.environ.get("CITESAFE_PACING_S", "").strip()
    if not raw:
        return PACING_DEFAULT
    try:
        nums = [float(x) for x in raw.split(",")]
    except ValueError:
        return PACING_DEFAULT
    if not nums or max(nums) <= 0:
        return None
    return (nums[0], nums[-1]) if nums[0] <= nums[-1] else (nums[-1], nums[0])


def _pace() -> None:
    """Keep a randomized gap between consecutive outbound requests (thread-safe), so a burst of
    lookups doesn't trip rate limits. The first request after an idle period is not delayed."""
    global _last_request_at
    rng = _pacing_range()
    with _pace_lock:
        if rng:
            gap = random.uniform(*rng)
            wait = _last_request_at + gap - time.monotonic()
            if wait > 0:
                resilience._sleep(wait)
        _last_request_at = time.monotonic()


class _IKError(Exception):
    """IndianKanoon API failure. Messages never contain the token."""

    def __init__(self, message: str, status: Optional[int] = None, retry_after: Optional[float] = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after  # seconds, from a Retry-After header


def reset_ik_state() -> None:
    global _ik_disabled_until, _ik_errored, _last_request_at
    _ik_disabled_until, _ik_errored, _last_request_at = 0.0, False, 0.0


def get_ik_token() -> Optional[str]:
    """INDIANKANOON_API_TOKEN from st.secrets, then the environment; None if unset."""
    return config.secret("INDIANKANOON_API_TOKEN")


def ik_status() -> str:
    """'missing' (no token), 'error' (API failed this session, using DuckDuckGo) or 'connected'."""
    if not get_ik_token():
        return "missing"
    return "error" if (_ik_errored or time.monotonic() < _ik_disabled_until) else "connected"


class SearchUnavailable(Exception):
    """The search backend failed (rate limit / network) - NOT evidence a case does not exist."""


def build_strict_query(case_name: str, reporter: Optional[str]) -> str:
    parts = ["site:indiankanoon.org"]
    if case_name:
        parts.append(f'"{case_name}"')
    if reporter:
        parts.append(f'"{reporter}"')
    return " ".join(parts)


def title_year(title: str) -> Optional[int]:
    """Decision year at the end of an IndianKanoon title ('... on 24 August, 2017'), if any."""
    years = _YEAR_IN_TITLE.findall(title or "")
    return int(years[-1]) if years else None


def split_parties(case_name: str) -> List[str]:
    """'A v. B' / 'A vs B' -> ['A', 'B'] with whitespace collapsed and edge punctuation trimmed."""
    parts = _PARTY_SPLIT_RE.split(case_name or "", maxsplit=1)
    cleaned = [" ".join(p.split()).strip(" ,;:.-\u2013") for p in parts]
    return [p for p in cleaned if p]


def build_relaxed_query(case_name: str) -> str:
    """Party names only, each quoted separately, so 'v.' vs 'vs' spelling differences cannot break it."""
    parties = split_parties(case_name) or [case_name]
    return "site:indiankanoon.org " + " ".join(f'"{p}"' for p in parties)


def _ddg_search(query: str, max_results: int = MAX_RESULTS) -> List[Dict]:
    """Single network seam. Retries transient failures; raises SearchUnavailable if it keeps failing."""
    try:
        from duckduckgo_search import DDGS
    except ImportError as e:
        raise SearchUnavailable(f"{type(e).__name__}: {e}") from e
    try:
        def call():
            _pace()
            return list(DDGS().text(query, max_results=max_results) or [])
        return retry_call(call, "DuckDuckGo")
    except APIUnavailable as e:
        raise SearchUnavailable(str(e)) from e


def _ik_query(query: str) -> str:
    """Drop the DuckDuckGo-only `site:` operator; IndianKanoon's own search doesn't use it."""
    return re.sub(r"^\s*site:\S+\s*", "", query).strip()


def _ssl_context() -> ssl.SSLContext:
    """python.org builds of Python ship without system CAs; prefer certifi's bundle when present."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _user_agent() -> str:
    return os.environ.get("CITESAFE_USER_AGENT", "").strip() or IK_USER_AGENT


def _retry_after(headers) -> Optional[float]:
    try:
        return float(headers.get("Retry-After")) if headers is not None else None
    except (TypeError, ValueError):
        return None  # missing, or an HTTP-date we don't parse


def _ik_request(url: str, token: str, method: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"" if method == "POST" else None,
        headers={"Authorization": f"Token {token}", "Accept": "application/json",
                 "Accept-Language": "en-IN,en;q=0.9", "User-Agent": _user_agent()})
    _pace()
    try:
        with urllib.request.urlopen(req, timeout=IK_TIMEOUT_S, context=_ssl_context()) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise _IKError(f"IndianKanoon API HTTP {e.code}", e.code, _retry_after(e.headers)) from None
    except Exception as e:  # timeout, DNS, bad JSON, ...
        raise _IKError(f"IndianKanoon API request failed ({type(e).__name__})") from None


def _ik_get_json(url: str, token: str) -> dict:
    """GET, retrying once as POST if the server answers 405."""
    try:
        return _ik_request(url, token, "GET")
    except _IKError as e:
        if e.status != 405:
            raise
        return _ik_request(url, token, "POST")


def _ik_note_failure(code: Optional[int]) -> None:
    global _ik_disabled_until, _ik_errored
    _ik_errored = True
    if code in (401, 402, 403):
        _ik_disabled_until = time.monotonic() + IK_DISABLE_S


def _ik_api_search(query: str, token: str) -> List[Dict]:
    """One IndianKanoon API search (GET, POST retry on 405), mapped to the DuckDuckGo result shape."""
    url = IK_API_URL + "?" + urllib.parse.urlencode({"formInput": query, "pagenum": 0})
    data = _ik_get_json(url, token)
    docs = data.get("docs") if isinstance(data, dict) else None
    if not isinstance(docs, list):
        raise _IKError("IndianKanoon API returned an unexpected response")
    out = []
    for d in docs:
        tid = d.get("tid") if isinstance(d, dict) else None
        if tid is None or not str(tid).isdigit():
            continue
        out.append({
            "href": f"https://indiankanoon.org/doc/{tid}/",
            "title": html.unescape(_TAG_RE.sub("", d.get("title") or "")).strip(),
            "body": html.unescape(_TAG_RE.sub("", d.get("headline") or "")).strip(),
            "docsource": d.get("docsource"),
        })
    return out


def _searx_search(query: str) -> List[Dict]:
    """Optional last-resort backend: a SearXNG instance (SEARXNG_URL) with the JSON format enabled."""
    base = os.environ.get("SEARXNG_URL", "").strip().rstrip("/")
    url = f"{base}/search?" + urllib.parse.urlencode({"q": query, "format": "json"})

    def call() -> List[Dict]:
        _pace()
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": _user_agent()})
        with urllib.request.urlopen(req, timeout=IK_TIMEOUT_S, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return [{"href": x.get("url"), "title": x.get("title") or "", "body": x.get("content") or ""}
                for x in data.get("results", []) if isinstance(x, dict)]
    try:
        return retry_call(call, "SearXNG")
    except APIUnavailable as e:
        raise SearchUnavailable(str(e)) from e


def ik_api_active() -> bool:
    """True when searches will go to the IndianKanoon API (token set, not disabled by an auth failure)."""
    return bool(get_ik_token()) and time.monotonic() >= _ik_disabled_until


def default_search(query: str) -> List[Dict]:
    """IndianKanoon API when a token is configured, then DuckDuckGo, then SearXNG if SEARXNG_URL is set."""
    global _ik_errored
    token = get_ik_token()
    if token and time.monotonic() >= _ik_disabled_until:
        try:
            results = retry_call(lambda: _ik_api_search(_ik_query(query), token), "IndianKanoon")
            _ik_errored = False
            return results
        except APIUnavailable as e:  # retries exhausted or auth failure -> DuckDuckGo fallback
            _ik_note_failure(e.code)
    try:
        return _ddg_search(query)
    except SearchUnavailable:
        if not os.environ.get("SEARXNG_URL", "").strip():
            raise
        return _searx_search(query)


_DOC_URL_RE = re.compile(r"^https://indiankanoon\.org/doc/(\d+)/?$")
# Sanity cap only: excerpts are chosen per claim downstream, so judgments are kept whole up to 5M chars.
DOC_HEAD_CHARS, DOC_TAIL_CHARS = 4_000_000, 1_000_000


def fetch_doc_text(url: Optional[str]) -> Optional[str]:
    """Plain text of an IndianKanoon judgment via the API doc endpoint.

    Returns None when there is nothing to fetch with (no token, API disabled by an auth failure, not an
    IndianKanoon doc URL, empty document): the caller keeps the search snippet. Raises APIUnavailable if
    the API is configured but keeps failing after retries. Judgments over 5M characters keep their first 4M
    and last 1M.
    """
    global _ik_errored
    m = _DOC_URL_RE.match(url or "")
    token = get_ik_token()
    if not m or not token or time.monotonic() < _ik_disabled_until:
        return None
    doc_url = f"https://api.indiankanoon.org/doc/{m.group(1)}/"
    try:
        data = retry_call(lambda: _ik_get_json(doc_url, token), "IndianKanoon")
    except APIUnavailable as e:
        _ik_note_failure(e.code)
        if e.code in (401, 402, 403):  # token problem, not an outage: behave like "not configured"
            return None
        raise
    raw = data.get("doc") if isinstance(data, dict) else None
    text = html_to_text(raw) if isinstance(raw, str) else ""
    if not text:
        return None
    _ik_errored = False
    if len(text) > DOC_HEAD_CHARS + DOC_TAIL_CHARS:
        text = (text[:DOC_HEAD_CHARS] + "\n[... middle of judgment omitted ...]\n"
                + text[-DOC_TAIL_CHARS:])
    return text


def parse_results(raw: List[Dict]) -> List[Dict]:
    """Keep only IndianKanoon /doc/<id>/ hits, with canonical URL and clean title."""
    hits = []
    for r in raw or []:
        m = _DOC_RE.match(r.get("href") or r.get("url") or "")
        if not m:
            continue
        hits.append({
            "url": f"https://indiankanoon.org/doc/{m.group(1)}/",
            "title": _TITLE_SUFFIX.sub("", (r.get("title") or "").strip()),
            "snippet": (r.get("body") or "").strip(),
            "docsource": r.get("docsource"),
        })
    return hits


def _result(query: str, relaxed: bool, hits: List[Dict]) -> RetrievalResult:
    top = hits[0] if hits else None
    return RetrievalResult(
        found=bool(top),
        canonical_url=top["url"] if top else None,
        canonical_title=top["title"] if top else None,
        snippet=top["snippet"] if top else None,
        docsource=top["docsource"] if top else None,
        query_used=query,
        relaxed=relaxed,
        hit_count=len(hits),
    )


def retrieve_canonical(
    case_name: str,
    reporter: Optional[str],
    search_fn: Optional[Callable[[str], List[Dict]]] = None,
    accept: Optional[Callable[[Dict], bool]] = None,
    year: Optional[int] = None,
) -> RetrievalResult:
    """Strict search, then at most one relaxed retry (party names only).

    `accept` filters parsed hits (e.g. a title-match gate); a query whose hits
    are all rejected counts as zero-hit.
    """
    search = search_fn or default_search

    def run(q: str) -> List[Dict]:
        hits = parse_results(search(q))
        hits = [h for h in hits if accept(h)] if accept else hits
        if year:  # several judgments in one case (e.g. a 2015 reference order and the 2017 judgment): prefer
            # the one decided closest to the citation's year; ties keep the search engine's own ranking
            hits = sorted(hits, key=lambda h: abs(year - (title_year(h["title"]) or year)))
        return hits

    if search_fn is None and case_name and ik_api_active():
        # IndianKanoon's own search never matched the strict citation-string query in live tests, so with
        # the API go straight to the party names (one call instead of two) and keep strict as the fallback.
        relaxed_q = build_relaxed_query(case_name)
        if year:  # IndianKanoon date operators: only judgments from the years that can sit in that volume
            relaxed_q += f" fromdate:1-1-{year - 5} todate:31-12-{year}"
        try:
            hits = run(relaxed_q)
        except SearchUnavailable:
            hits = []
        if hits:
            return _result(relaxed_q, True, hits)
        strict = build_strict_query(case_name, reporter)
        return _result(strict, False, run(strict))
    strict = build_strict_query(case_name, reporter)
    try:
        hits = run(strict)
    except SearchUnavailable:
        if not case_name:
            raise
        hits = []  # the strict lookup errored: still try the party-name query before giving up
    if hits or not case_name:
        return _result(strict, False, hits)
    relaxed = build_relaxed_query(case_name)
    return _result(relaxed, True, run(relaxed))

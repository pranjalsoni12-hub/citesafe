"""IndianKanoon ground-truth retrieval via DuckDuckGo (ARCHITECTURE.md §4)."""
import html
import json
import os
import random
import datetime
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Callable, Dict, List, Optional

from src.evidence import forum_from_title, forum_kind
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


SERPER_URL = "https://google.serper.dev/search"


def execute_search_fallback(query: str, num_results: int = 10) -> List[Dict]:
    """Serper.dev (Google results) for the fallback loop, mapped to the {href, title, body} shape.

    No SERPER_API_KEY -> [] (the fallback is simply off). A failure that survives the retries raises
    SearchUnavailable: an outage is not evidence that a case does not exist. The key travels only in the
    request header and never appears in an error message."""
    api_key = config.secret("SERPER_API_KEY")
    if not api_key:
        return []
    body = json.dumps({"q": query, "num": max(1, min(10, num_results))}).encode()

    def call() -> List[Dict]:
        _pace()
        req = urllib.request.Request(SERPER_URL, data=body, method="POST",
                                     headers={"X-API-KEY": api_key, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20, context=_ssl_context()) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        return [{"href": i.get("link", ""), "title": i.get("title", ""), "body": i.get("snippet", "")}
                for i in (data.get("organic") or [])]

    try:
        return retry_call(call, "Serper")
    except APIUnavailable as e:
        raise SearchUnavailable(str(e).replace(api_key, "***")) from e


web_search = execute_search_fallback


def web_search_configured() -> bool:
    """Can the fallback web check run at all? (A SERPER_API_KEY is set.)"""
    return bool(config.secret("SERPER_API_KEY"))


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


# ---- the IndianKanoon request meter: every API request passes `_ik_request`; counts only, never a query or a document ----
IK_PRICE_INR = {"search": 0.50, "doc": 0.20}   # api.indiankanoon.org/pricing (checked 2026-10-26); IK_PRICE_SEARCH_INR / IK_PRICE_DOC_INR override
_IK_USAGE: Dict[str, int] = {}
_ik_usage_lock = threading.Lock()


def _ik_count(url: str, outcome: str) -> None:
    endpoint = "search" if "/search/" in url else ("doc" if "/doc/" in url else "other")
    with _ik_usage_lock:
        key = f"{endpoint}_{outcome}"
        _IK_USAGE[key] = _IK_USAGE.get(key, 0) + 1


def ik_usage() -> Dict[str, int]:
    """A snapshot of the process's IndianKanoon request counts ({'search_ok': n, 'doc_failed': n, ...})."""
    with _ik_usage_lock:
        return dict(_IK_USAGE)


def ik_price(endpoint: str) -> float:
    try:
        return float(os.environ.get(f"IK_PRICE_{endpoint.upper()}_INR", "").strip() or IK_PRICE_INR[endpoint])
    except ValueError:
        return IK_PRICE_INR[endpoint]


def ik_delta(before: Dict[str, int], after: Dict[str, int]) -> Dict[str, object]:
    """Requests made between two snapshots and their estimated cost. Only served requests are costed (a refused or failed request is
    counted, never billed). Pure apart from the price override."""
    d = {k: after.get(k, 0) - before.get(k, 0) for k in set(after) | set(before)}
    side = lambda e: d.get(f"{e}_ok", 0) + d.get(f"{e}_failed", 0)  # noqa: E731
    cost = d.get("search_ok", 0) * ik_price("search") + d.get("doc_ok", 0) * ik_price("doc")
    return {"ik_requests": sum(d.values()), "ik_search": side("search"), "ik_doc": side("doc"),
            "ik_failed": sum(v for k, v in d.items() if k.endswith("_failed")), "ik_cost_inr": round(cost, 2)}


def _ik_request(url: str, token: str, method: str) -> dict:
    req = urllib.request.Request(
        url, method=method, data=b"" if method == "POST" else None,
        headers={"Authorization": f"Token {token}", "Accept": "application/json",
                 "Accept-Language": "en-IN,en;q=0.9", "User-Agent": _user_agent()})
    _pace()
    try:
        with urllib.request.urlopen(req, timeout=IK_TIMEOUT_S, context=_ssl_context()) as resp:
            body = resp.read()
    except urllib.error.HTTPError as e:
        _ik_count(url, "failed")
        raise _IKError(f"IndianKanoon API HTTP {e.code}", e.code, _retry_after(e.headers)) from None
    except Exception as e:  # timeout, DNS, ...
        _ik_count(url, "failed")
        raise _IKError(f"IndianKanoon API request failed ({type(e).__name__})") from None
    _ik_count(url, "ok")   # served (and billed) even if the body then fails to parse
    try:
        return json.loads(body.decode("utf-8"))
    except Exception as e:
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


def ik_search_with_dates(query: str) -> List[Dict]:
    """IndianKanoon API search that also returns each hit's `publishdate` (cited-by queries need the date of the citing judgment).
    IndianKanoon only (no fallback engine: a web hit cannot be a citing judgment); [] when no token is configured."""
    token = get_ik_token()
    if not token or time.monotonic() < _ik_disabled_until:
        return []
    url = IK_API_URL + "?" + urllib.parse.urlencode({"formInput": query, "pagenum": 0})
    data = retry_call(lambda: _ik_get_json(url, token), "IndianKanoon")
    docs = data.get("docs") if isinstance(data, dict) else None
    out = []
    for d in docs if isinstance(docs, list) else []:
        tid = d.get("tid") if isinstance(d, dict) else None
        if tid is None or not str(tid).isdigit():
            continue
        out.append({"href": f"https://indiankanoon.org/doc/{tid}/", "title": html.unescape(_TAG_RE.sub("", d.get("title") or "")).strip(),
                    "body": html.unescape(_TAG_RE.sub("", d.get("headline") or "")).strip(), "docsource": d.get("docsource"),
                    "publishdate": d.get("publishdate")})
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
        results = _ddg_search(query)
    except SearchUnavailable:
        if not os.environ.get("SEARXNG_URL", "").strip():
            raise
        results = _searx_search(query)
    if not results and token and _ik_errored:
        # IndianKanoon is configured but failing (quota, auth, outage) and the stand-in found nothing: that is an outage,
        # not evidence that the case does not exist, so the citation must come back unresolved, never judged.
        raise SearchUnavailable("IndianKanoon is unavailable and the fallback search found nothing")
    return results


_DOC_URL_RE = re.compile(r"^https://indiankanoon\.org/doc/(\d+)/?$")
# Sanity cap only: excerpts are chosen per claim downstream, so judgments are kept whole up to 5M chars.
DOC_HEAD_CHARS, DOC_TAIL_CHARS = 4_000_000, 1_000_000


_RAW_HTML: Dict[str, str] = {}   # the last few fetched documents' HTML (bounded), so an anchor needs no second API call


def paragraph_anchor(url: Optional[str], citation_pattern: "re.Pattern[str]") -> Optional[str]:
    """'#p_15': the id of the paragraph element in which the citation sits, only when the document really is split into
    several p_N elements (a judgment held in one block has just p_1, and a link to it would go nowhere)."""
    m = _DOC_URL_RE.match(url or "")
    raw = _RAW_HTML.get(f"https://api.indiankanoon.org/doc/{m.group(1)}/") if m else None
    if not raw or len(set(re.findall(r'id="p_(\d+)"', raw))) < 3:
        return None
    hit = citation_pattern.search(raw)
    ids = re.findall(r'id="(p_\d+)"', raw[:hit.start()]) if hit else []
    return f"#{ids[-1]}" if ids else None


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
    if isinstance(raw, str):
        _RAW_HTML[doc_url] = raw
        while len(_RAW_HTML) > 8:
            _RAW_HTML.pop(next(iter(_RAW_HTML)))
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
            "docsource": r.get("docsource") or forum_from_title(_TITLE_SUFFIX.sub("", (r.get("title") or "").strip())),
        })
    return hits


def _result(query: str, relaxed: bool, hits: List[Dict], basis: Optional[str] = None) -> RetrievalResult:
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
        match_basis=basis if top else None,
        citation_confirmed=None,
        alternatives=hits[1:3],
    )


def citation_variants(reporter: Optional[str]) -> List[str]:
    """Every citation string inside `reporter` ('(2010) 11 SCC 296 / MANU/SC/0540/2010' -> both), non-vendor first."""
    from src.extractor import extract_with_offsets, is_vendor_citation
    found = [c["raw_text"] for c, _, _ in extract_with_offsets(reporter or "")]
    return sorted(dict.fromkeys(found), key=is_vendor_citation)


def exact_citation(reporter: Optional[str]) -> Optional[str]:
    """The citation to search verbatim (Attempt 1): the first non-vendor one. Vendor identifiers (SCC OnLine,
    MANU/...) are rarely indexed verbatim by open platforms, so they are never used for Attempt 1."""
    from src.extractor import is_vendor_citation
    for c in citation_variants(reporter):
        if not is_vendor_citation(c):
            return c
    return None


def _reporter_family(variant: str) -> str:
    """'(2010) 11 SCC 296' -> 'SCC'; 'AIR 1963 SC 1295' -> 'AIR'; '(2011) 332 ITR 167 (Del)' -> 'ITR'."""
    m = re.search(r"\b(SCC|AIR|SCR|ITR|CTR|DLT|ILR|INSC|DHC)\b", variant)
    return m.group(1) if m else ""


def citation_in_text(reporter: Optional[str], text: Optional[str], head_chars: int = 6000) -> Optional[bool]:
    """Does the judgment's header ('Equivalent citations: ...') carry the cited citation?

    True: it lists exactly this citation. False: it lists the same reporter (e.g. SCC) but not this volume/page,
    which contradicts the citation. None: nothing to compare (no citation, only a search snippet, or the header
    simply does not list that reporter: IndianKanoon omits many SCC / vendor citations, which proves nothing).
    """
    variants = citation_variants(reporter)
    if not variants or not text or len(text) < 2000:
        return None
    raw_head = text[:head_chars]
    head = re.sub(r"[^a-z0-9]", "", raw_head.lower())
    if any(re.sub(r"[^a-z0-9]", "", v.lower()) in head for v in variants):
        return True
    families = {_reporter_family(v) for v in variants} - {""}
    if any(re.search(rf"\b{fam}(?![A-Za-z])", raw_head) for fam in families):   # IK prints 'DLT166' with no space
        return False
    return None


def ik_doctype(court: Optional[str]) -> Optional[str]:
    """IndianKanoon API forum filter for a court name (unknown forum -> no filter)."""
    c = (court or "").lower()
    if "supreme" in c:
        return "supremecourt"
    if "delhi" in c:
        return "delhi"
    if "bombay" in c:
        return "bombay"
    if "high court" in c:
        return "highcourts"
    return None


def build_citation_query(reporter: str) -> str:
    return f'site:indiankanoon.org "{reporter}"'


def _sides(case_name: str) -> List[str]:
    return split_parties(case_name) or [case_name]


_CORP_SUFFIX = {"co", "ltd", "limited", "pvt", "private", "company", "inc", "corp", "llp", "(p)", "(jv)", "(india)"}


def strip_corporate(side: str) -> str:
    """'Pune Sholapur Road Development Co. Ltd.' -> 'Pune Sholapur Road Development': a quoted phrase must match however the
    judgment spells the suffix ('Company Limited', 'Co. Ltd'). Never shortens a name below two words."""
    tokens = side.replace(",", " ").split()
    while tokens and tokens[-1].lower().strip(".") in _CORP_SUFFIX:
        tokens.pop()
    return " ".join(tokens) if len(tokens) >= 2 else side


def party_query_variants(case_name: str) -> List[str]:
    """Tier-2 queries: the party names as written, then (only when an acronym was resolved) spelled out."""
    from src.acronyms import expand_name
    sides = _sides(case_name)
    variants = [sides]
    expanded = [expand_name(s) for s in sides]
    if any(len(e) > 1 for e in expanded):
        for combo in zip(*[(e + [e[-1]] * 3)[1:4] if len(e) > 1 else [e[0]] * 3 for e in expanded]):
            if list(combo) not in variants:
                variants.append(list(combo))
    queries = ["site:indiankanoon.org " + " ".join(f'"{strip_corporate(p)}"' for p in v) for v in variants]
    return list(dict.fromkeys(queries))[:3]  # as written + at most two expanded forms (each is a paced call)


_AUTHORITY_LEAD = re.compile(r"^(?:the\s+)?(?:union of india|state of|government of|govt\.?|commissioner|principal commissioner|"
                             r"collector|registrar|director general|secretary|ministry|municipal)", re.I)
_AUTHORITY_WORD = re.compile(r"\b(?:authority|board|commission|corporation|department|ministry|council|committee)\b", re.I)
_PRIVATE_MARK = re.compile(r"\b(?:pvt|private|ltd|limited|company|co|inc|llp|\(p\))\b\.?", re.I)


def is_authority(side: str) -> bool:
    """A public body written out in full ('National Highways Authority of India', 'Union of India'), not only as an acronym."""
    from src.acronyms import ACRONYMS, _clean
    if _AUTHORITY_LEAD.match(side or ""):
        return True
    norm = _clean(side)
    if any(norm == _clean(form) for forms in ACRONYMS.values() for form in forms):
        return True
    return bool(_AUTHORITY_WORD.search(side or "")) and not _PRIVATE_MARK.search(side or "")


def private_party(case_name: str) -> str:
    """The party that is not a statutory authority (no acronym, not a public body written out): 'Gabriel India Ltd.' in
    'Gabriel India v. CIT', 'Pune Sholapur Road Development Co. Ltd.' in 'National Highways Authority of India v. Pune ...'."""
    from src.acronyms import expand_name
    sides = _sides(case_name)
    for side in sides:
        if len(expand_name(side)) == 1 and not is_authority(side):
            return side
    for side in sides:
        if len(expand_name(side)) == 1:
            return side
    return sides[0]


_CORP_WORDS = {"ltd", "limited", "pvt", "private", "co", "company", "inc", "corp", "corporation", "llp", "and", "the", "m/s"}


def title_query_name(party: str, words: int = 2) -> str:
    """The distinctive opening of a party name for IndianKanoon's title: search ('Ssangyong Engineering & Construction
    Co. Ltd' -> 'Ssangyong Engineering'). Corporate suffixes and '&' are dropped: a '&' makes the title query return nothing."""
    tokens = [t for t in re.sub(r"[^\w\s]", " ", party or "").split() if t.lower() not in _CORP_WORDS]
    return " ".join(tokens[:words])


def plan_queries(case_name: str, reporter: Optional[str], year: Optional[int] = None, court: Optional[str] = None,
                 sections: Optional[List[str]] = None) -> Dict[str, Optional[str]]:
    """The three waterfall queries as human-readable strings (for the analysis JSON)."""
    from src.acronyms import expand_name
    exact = exact_citation(reporter)
    sides = _sides(case_name)
    shown = []
    for side in sides:
        forms = expand_name(side)
        shown.append(f'"{forms[0]}"' if len(forms) == 1 else
                     f'("{forms[0]}" OR ' + " OR ".join(f'"{f}"' for f in forms[1:]) + ")")
    parts = [private_party(case_name)] + ([sections[0]] if sections else []) + ([court] if court else []) \
        + ([str(year)] if year else [])
    return {"tier_1_citation": exact, "tier_2_expanded_party": " AND ".join(shown),
            "tier_3_contextual": " ".join(f'"{p}"' for p in parts)}


def decision_rank(title: str, cited_year: int) -> tuple:
    """Sort key for same-parties judgments: a decision is reported in a volume of the same year or later, so
    those decided in or before the cited year come first (closest first); later ones, which are other orders in
    the same litigation, come last. Ties keep the search engine's own ranking."""
    decided = title_year(title)
    if decided is None:
        return (1, 0)
    return (0, cited_year - decided) if decided <= cited_year else (2, decided - cited_year)


_DOCKET_NUMBER = re.compile(r"(\d{1,6})(?:\s*/\s*([A-Za-z]{2,6}))?\s*(?:/|\s+of\s+)\s*((?:19|20)\d{2})\b", re.I)


def docket_number(docket: Optional[str]) -> str:
    """The searchable core of a case number: 'ITA No. 1234/Del/2006' -> '1234/2006'; 'W.P.(C) No. 4567 of 2019' -> '4567/2019'."""
    m = _DOCKET_NUMBER.search(docket or "")
    return f"{m.group(1)}/{m.group(3)}" if m else ""


def docket_in_text(docket: Optional[str], text: Optional[str], head_chars: int = 6000) -> bool:
    """The judgment's own header carries the cited case number (any spelling: '1234/2006', '1234 of 2006', '1234/Del/2006')."""
    m = _DOCKET_NUMBER.search(docket or "")
    if not m or not text:
        return False
    rx = re.compile(rf"\b{m.group(1)}\s*(?:/\s*[A-Za-z]{{2,6}}\s*)?(?:/|\s+of\s+)\s*{m.group(3)}\b", re.I)
    return bool(rx.search(text[:head_chars]))


def retrieve_canonical(
    case_name: str,
    reporter: Optional[str],
    search_fn: Optional[Callable[[str], List[Dict]]] = None,
    accept: Optional[Callable[[Dict], bool]] = None,
    year: Optional[int] = None,
    court: Optional[str] = None,
    sections: Optional[List[str]] = None,
    docket: Optional[str] = None,
    decided_on: Optional[str] = None,
    phrase: Optional[str] = None,
) -> RetrievalResult:
    """The search waterfall; the first tier with an acceptable hit wins.

    1. the exact reporter citation (skipped for proprietary/vendor reporters: MANU/, SCC OnLine, ITR, Taxman...);
    1b. the party + the unreported case number stated in the brief (`docket`);
    1c. the party + the decision date stated in the brief (`decided_on`, ISO): a print reporter often prints a judgment a year or two after
        it was decided, and a reporter-string search then returns only later orders that quote it;
    2. both party names as written, then with acronyms spelled out (CIT -> Commissioner of Income Tax);
    3. the private party + the statutory section (or, with none, the claim's core legal `phrase`) + forum, never locked to the reporter year.
    `accept` filters parsed hits (title-match gate, plausible year). A case is reported as not found only when
    every query ran and found nothing; if a query errored and nothing was found, SearchUnavailable is raised
    (a failed search is not evidence that a case does not exist).
    """
    search = search_fn or default_search
    api = search_fn is None and ik_api_active()

    def run(q: str) -> List[Dict]:
        hits = parse_results(search(q))
        hits = [h for h in hits if accept(h)] if accept else hits
        if year:  # several judgments in one case (a 2009 judgment and a 2012 order between the same parties)
            # the judgment itself first: reporting-lag rank, then the one from the cited forum (a primary judgment beats
            # a lower-court order between the same parties)
            cited_forum = forum_kind(court)
            hits = sorted(hits, key=lambda h: (decision_rank(h["title"], year),
                                               0 if (not cited_forum or forum_kind(h.get("docsource")) == cited_forum) else 1))
        return hits

    queries: List[str] = []
    errors = 0

    def attempt(q: str) -> List[Dict]:
        nonlocal errors
        queries.append(q)
        try:
            return run(q)
        except SearchUnavailable:
            errors += 1
            return []

    exact = exact_citation(reporter)
    if exact:  # Tier 1
        q1 = build_citation_query(exact)
        hits = attempt(q1)
        if hits:
            return _result(q1, False, hits, "CITATION")
    party = private_party(case_name) if case_name else ""
    if party and docket:   # Tier 1b
        number = docket_number(docket)
        if number:
            q = f'"{party}" "{number}"'
            hits = attempt(q)
            if hits:
                return _result(q, True, hits, "DOCKET")
    if party and decided_on:   # Tier 1c
        try:
            d = datetime.date.fromisoformat(decided_on)
        except ValueError:
            d = None
        if d:
            q = (f'"{party}" fromdate:{d.day}-{d.month}-{d.year} todate:{d.day}-{d.month}-{d.year}' if api
                 else f'"{party}" "{d.day} {d:%B}, {d.year}"')   # IndianKanoon titles end 'on 11 September, 2009'
            hits = attempt(q)
            if hits:
                return _result(q, True, hits, "PARTY_DATE")
    if case_name:
        for q2 in party_query_variants(case_name):  # Tier 2
            if api and year:  # IndianKanoon date operators
                q2 += f" fromdate:1-1-{year - 5} todate:31-12-{year + 3}"
            hits = attempt(q2)
            if hits:
                return _result(q2, True, hits, "PARTY_NAMES")
        tname = title_query_name(private_party(case_name))
        if api and tname:  # Tier 2c: the judgment's own title, where plain queries are drowned by orders that cite it
            q2c = f'title: "{tname}"'
            doctype = ik_doctype(court)
            q2c += f" doctypes: {doctype}" if doctype else ""
            q2c += f" fromdate:1-1-{year - 5} todate:31-12-{year}" if year else ""
            hits = attempt(q2c)
            if hits:
                return _result(q2c, True, hits, "PARTY_YEAR_FORUM")
        if year or court or sections or phrase:  # Tier 3
            q3 = f'site:indiankanoon.org "{private_party(case_name)}"'
            q3 += f' "{sections[0]}"' if sections else (f' "{phrase}"' if phrase else "")
            doctype = ik_doctype(court) if api else None
            q3 += f" doctypes: {doctype}" if doctype else (f" {court}" if court and not api else "")
            hits = attempt(q3)
            if hits:
                return _result(q3, True, hits, "PARTY_YEAR_FORUM")
    if errors:
        raise SearchUnavailable(f"{errors} of {len(queries)} search attempts failed")
    return _result(" | ".join(queries) or build_strict_query(case_name, reporter), bool(case_name), [], None)

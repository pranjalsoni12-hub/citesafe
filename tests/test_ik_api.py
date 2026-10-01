import io
import ssl
import json
import urllib.error
import urllib.parse

import pytest
import streamlit

from src import retriever
from src.retriever import get_ik_token as real_get_ik_token  # conftest patches the module attribute
from src.retriever import default_search, fetch_doc_text, ik_status, retrieve_canonical

TOKEN = "SECRET-TOKEN-123"
DOC = {"tid": 1766147, "title": "Maneka Gandhi vs Union Of India on 25 January, 1978",
       "headline": "Personal <b>liberty</b> &amp; travel", "docsource": "Supreme Court of India"}
DDG_HIT = {"href": "https://indiankanoon.org/doc/999/", "title": "DDG vs Hit", "body": "ddg"}


class Resp:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self.payload if isinstance(self.payload, bytes) else json.dumps(self.payload).encode()


class FakeNet:
    """Stands in for urllib.request.urlopen; items are payloads or exceptions, consumed in order."""

    def __init__(self, *items):
        self.items, self.requests = list(items), []

    def __call__(self, req, timeout=None, context=None):
        assert isinstance(context, ssl.SSLContext)
        self.requests.append(req)
        item = self.items.pop(0)
        if isinstance(item, Exception):
            raise item
        return Resp(item)


def http_error(code):
    return urllib.error.HTTPError("https://api.indiankanoon.org/search/", code, "x", {}, io.BytesIO(b""))


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(retriever, "get_ik_token", lambda: TOKEN)
    ddg = []
    monkeypatch.setattr(retriever, "_ddg_search", lambda q: ddg.append(q) or [DDG_HIT])

    def install(*items):
        net = FakeNet(*items)
        monkeypatch.setattr(retriever.urllib.request, "urlopen", net)
        return net
    install.ddg = ddg
    return install


# ---------- token loading ----------

def test_token_from_secrets_then_env_then_none(monkeypatch):
    monkeypatch.delenv("INDIANKANOON_API_TOKEN", raising=False)
    monkeypatch.setattr(streamlit, "secrets", {"INDIANKANOON_API_TOKEN": " from-secrets "})
    monkeypatch.setenv("INDIANKANOON_API_TOKEN", "from-env")
    assert real_get_ik_token() == "from-secrets"
    monkeypatch.setattr(streamlit, "secrets", {})
    assert real_get_ik_token() == "from-env"
    monkeypatch.delenv("INDIANKANOON_API_TOKEN")
    assert real_get_ik_token() is None


def test_secrets_errors_are_swallowed(monkeypatch):
    class Boom:
        def get(self, *a):
            raise FileNotFoundError("no secrets.toml")

    monkeypatch.setattr(streamlit, "secrets", Boom())
    monkeypatch.setenv("INDIANKANOON_API_TOKEN", "env-token")
    assert real_get_ik_token() == "env-token"
    monkeypatch.setenv("INDIANKANOON_API_TOKEN", "  ")
    assert real_get_ik_token() is None


# ---------- request shape & mapping ----------

def test_request_shape_and_result_mapping(api):
    net = api({"docs": [DOC]})
    out = default_search('site:indiankanoon.org "Maneka Gandhi" "Union of India"')
    (req,) = net.requests
    assert req.get_method() == "GET"
    assert req.full_url.startswith("https://api.indiankanoon.org/search/?")
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(req.full_url).query)
    assert qs == {"formInput": ['"Maneka Gandhi" "Union of India"'], "pagenum": ["0"]}
    assert req.get_header("Authorization") == f"Token {TOKEN}"
    assert req.get_header("User-agent") == retriever.IK_USER_AGENT  # default urllib UA is blocked upstream
    assert TOKEN not in req.full_url
    assert out == [{"href": "https://indiankanoon.org/doc/1766147/", "title": DOC["title"],
                    "body": "Personal liberty & travel", "docsource": "Supreme Court of India"}]
    assert api.ddg == [] and ik_status() == "connected"


def test_retrieve_canonical_uses_api_and_sets_canonical_url_and_docsource(api):
    api({"docs": [DOC]})
    r = retrieve_canonical("Maneka Gandhi v. Union of India", "(1978) 1 SCC 248",
                           accept=lambda h: "Maneka" in h["title"])
    assert r["found"] and r["canonical_url"] == "https://indiankanoon.org/doc/1766147/"
    assert r["docsource"] == "Supreme Court of India"
    assert r["canonical_title"] == "Maneka Gandhi vs Union Of India on 25 January, 1978"


def test_docs_without_numeric_tid_are_skipped(api):
    api({"docs": [{"tid": "abc", "title": "x"}, {"title": "y"}, DOC]})
    assert [d["href"] for d in default_search("q")] == ["https://indiankanoon.org/doc/1766147/"]


# ---------- fallback behaviour ----------

def test_no_token_uses_duckduckgo(monkeypatch, api):
    monkeypatch.setattr(retriever, "get_ik_token", lambda: None)
    net = api()
    assert default_search("q") == [DDG_HIT] and net.requests == []
    assert ik_status() == "missing"


@pytest.mark.parametrize("failure", [
    http_error(500), TimeoutError("slow"), urllib.error.URLError("dns"),
    b"not json", {"errmsg": "bad"}, {"docs": "nope"},
])
def test_api_errors_fall_back_to_duckduckgo(api, failure):
    api(failure, failure, failure)  # 3 attempts, all failing
    assert default_search('site:indiankanoon.org "A" "B"') == [DDG_HIT]
    assert api.ddg == ['site:indiankanoon.org "A" "B"']  # original DDG-syntax query
    assert ik_status() == "error"


def test_empty_docs_is_a_valid_answer_not_an_error(api):
    api({"docs": []})
    assert default_search("q") == [] and api.ddg == [] and ik_status() == "connected"


def test_405_retries_once_with_post(api):
    net = api(http_error(405), {"docs": [DOC]})
    assert len(default_search("q")) == 1
    assert [r.get_method() for r in net.requests] == ["GET", "POST"]
    assert net.requests[1].get_header("Authorization") == f"Token {TOKEN}"


@pytest.mark.parametrize("code", [401, 402, 403])
def test_auth_failure_disables_api_for_later_calls(api, code):
    net = api(http_error(code))
    default_search("q1")
    default_search("q2")
    assert len(net.requests) == 1  # second call skipped the API entirely
    assert api.ddg == ["q1", "q2"] and ik_status() == "error"


def test_transient_error_is_retried_in_the_background_then_succeeds(api, no_real_backoff_sleeps):
    net = api(http_error(429), http_error(500), {"docs": [DOC]})
    out = default_search("q1")
    assert out[0]["href"].endswith("/1766147/") and len(net.requests) == 3
    assert no_real_backoff_sleeps == [2, 4] and api.ddg == [] and ik_status() == "connected"


def test_exhausted_retries_fall_back_to_duckduckgo_without_disabling_api(api, no_real_backoff_sleeps):
    net = api(*[http_error(429)] * 3, {"docs": [DOC]})
    assert default_search("q1") == [DDG_HIT] and len(net.requests) == 3
    assert ik_status() == "error"
    assert default_search("q2")[0]["href"].endswith("/1766147/")  # 429 is transient: API stays enabled
    assert ik_status() == "connected"


def test_error_messages_never_contain_the_token(api):
    api(http_error(403))
    with pytest.raises(retriever._IKError) as ei:
        retriever._ik_api_search("q", TOKEN)
    assert TOKEN not in str(ei.value) and ei.value.status == 403


def test_both_backends_failing_raises_search_unavailable(api, monkeypatch):
    api(*[http_error(500)] * 3)

    def ddg_down(q):
        raise retriever.SearchUnavailable("down")
    monkeypatch.setattr(retriever, "_ddg_search", ddg_down)
    with pytest.raises(retriever.SearchUnavailable):
        retrieve_canonical("A v. B", "SCC")


def _fake_ddg(monkeypatch, cls):
    import sys
    fake = type(sys)("duckduckgo_search")
    fake.DDGS = cls
    monkeypatch.setitem(sys.modules, "duckduckgo_search", fake)


def test_duckduckgo_is_retried_with_backoff(monkeypatch, no_real_backoff_sleeps):
    calls = []

    class Flaky:
        def text(self, q, max_results=5):
            calls.append(q)
            if len(calls) < 3:
                raise RuntimeError("ratelimit")
            return [DDG_HIT]

    _fake_ddg(monkeypatch, Flaky)
    assert retriever._ddg_search("q") == [DDG_HIT]
    assert len(calls) == 3 and no_real_backoff_sleeps == [2, 4]


def test_duckduckgo_gives_up_after_three_attempts(monkeypatch, no_real_backoff_sleeps):
    class Down:
        def text(self, *a, **k):
            raise RuntimeError("down")

    _fake_ddg(monkeypatch, Down)
    with pytest.raises(retriever.SearchUnavailable):
        retriever._ddg_search("q")
    assert no_real_backoff_sleeps == [2, 4]


# ---------- document text (doc endpoint) ----------

DOC_URL = "https://indiankanoon.org/doc/2982624/"
DOC_HTML = "<p>Arnesh Kumar v. State of Bihar</p><p>Arrest is not automatic &amp; must be justified.</p>"


def test_fetch_doc_text_request_and_conversion(api):
    net = api({"tid": 2982624, "doc": DOC_HTML, "title": "x"})
    text = fetch_doc_text(DOC_URL)
    assert text == "Arnesh Kumar v. State of Bihar\nArrest is not automatic & must be justified."
    (req,) = net.requests
    assert req.full_url == "https://api.indiankanoon.org/doc/2982624/" and req.get_method() == "GET"
    assert req.get_header("Authorization") == f"Token {TOKEN}"
    assert req.get_header("User-agent") == retriever.IK_USER_AGENT


def test_fetch_doc_text_no_token_or_wrong_url_makes_no_request(monkeypatch, api):
    net = api({"doc": DOC_HTML})
    assert fetch_doc_text("https://example.com/doc/1/") is None
    assert fetch_doc_text("https://indiankanoon.org/search/?x=1") is None
    assert fetch_doc_text(None) is None
    monkeypatch.setattr(retriever, "get_ik_token", lambda: None)
    assert fetch_doc_text(DOC_URL) is None
    assert net.requests == []


@pytest.mark.parametrize("payload", [{"errmsg": "x"}, {"doc": ""}, {"doc": "<p> </p>"}])
def test_fetch_doc_text_empty_or_odd_responses_return_none(api, payload):
    api(payload)
    assert fetch_doc_text(DOC_URL) is None


@pytest.mark.parametrize("failure", [http_error(500), http_error(429), TimeoutError("slow"), b"not json"])
def test_fetch_doc_text_raises_api_unavailable_after_three_failed_attempts(api, failure, no_real_backoff_sleeps):
    from src.resilience import APIUnavailable
    net = api(failure, failure, failure)
    with pytest.raises(APIUnavailable):
        fetch_doc_text(DOC_URL)
    assert len(net.requests) == 3 and no_real_backoff_sleeps == [2, 4]


def test_fetch_doc_text_recovers_after_a_transient_failure(api, no_real_backoff_sleeps):
    api(http_error(429), {"doc": DOC_HTML})
    assert fetch_doc_text(DOC_URL) and no_real_backoff_sleeps == [2]


def test_fetch_doc_text_405_retries_as_post(api):
    net = api(http_error(405), {"doc": DOC_HTML})
    assert fetch_doc_text(DOC_URL)
    assert [r.get_method() for r in net.requests] == ["GET", "POST"]


def test_fetch_doc_text_auth_failure_disables_api_for_search_too(api):
    net = api(http_error(403))
    assert fetch_doc_text(DOC_URL) is None
    assert default_search("q") == [DDG_HIT] and len(net.requests) == 1
    assert ik_status() == "error"


def test_fetch_doc_text_keeps_long_judgments_whole(api):
    api({"doc": "<p>" + "a" * 200_000 + "</p><p>middle holding</p><p>" + "z" * 200_000 + "</p>"})
    text = fetch_doc_text(DOC_URL)
    assert "middle holding" in text and "omitted" not in text and len(text) > 400_000


def test_fetch_doc_text_caps_huge_judgments(api, monkeypatch):
    monkeypatch.setattr(retriever, "DOC_HEAD_CHARS", 100)
    monkeypatch.setattr(retriever, "DOC_TAIL_CHARS", 50)
    api({"doc": "<p>" + "a" * 500 + "</p><p>" + "z" * 500 + "</p>"})
    text = fetch_doc_text(DOC_URL)
    assert text.startswith("a" * 100) and text.endswith("z" * 50) and "omitted" in text
    assert len(text) < 300

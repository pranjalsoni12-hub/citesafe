"""Langfuse tracing: a no-op without keys, structure a reader can follow, and NEVER client content (briefs, claims, case names, prompts,
replies, emails, exception messages). Only what ran, how long, which model, tokens and outcomes."""
import asyncio
import json

import pytest

from src import tracing

SECRET = "ACME-CLIENT-SECRET-PARAGRAPH"


@pytest.fixture
def exporter(monkeypatch):
    """Tracing on, with an in-memory exporter in place of the network."""
    from langfuse import Langfuse
    from langfuse._client.resource_manager import LangfuseResourceManager
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
    mem = InMemorySpanExporter()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setenv("RAILWAY_GIT_COMMIT_SHA", "abc1234def")
    monkeypatch.setenv("RAILWAY_ENVIRONMENT_NAME", "production")

    def build(**kw):
        lf = Langfuse(base_url="http://127.0.0.1:9", span_exporter=mem, flush_at=1, **kw)
        # scores go through the ingestion API, not the span exporter: keep them in memory so no test opens a socket (even to loopback)
        lf.score_current_trace = lambda **score: mem.__dict__.setdefault("scores", []).append(score)
        lf.score_current_span = lambda **score: mem.__dict__.setdefault("scores", []).append({**score, "_span": True})
        return lf
    monkeypatch.setattr(tracing, "_build", build)
    tracing.reset()
    yield mem
    tracing.flush()
    tracing.reset()
    LangfuseResourceManager.reset()


def spans(mem):
    tracing.flush()
    return mem.get_finished_spans()


def by_name(mem, name):
    return [s for s in spans(mem) if s.name == name]


def meta(span, key):
    """A metadata attribute's value (SDK 4.x stores the raw string, 5.x a JSON-encoded one)."""
    raw = span.attributes[f"langfuse.observation.metadata.{key}"]
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw


def everything(mem) -> str:
    """Every string a span carries: attributes, events (exception messages), status descriptions, resource attributes."""
    out = []
    for s in spans(mem):
        out += [str(v) for v in s.attributes.values()]
        out += [json.dumps(dict(e.attributes), default=str) for e in s.events]
        out.append(str(s.status.description))
        out.append(s.name)
    return "\n".join(out)


# ---------- off: no keys, no tracing ----------

def test_without_keys_nothing_is_built_and_every_helper_is_a_pass_through(monkeypatch):
    built = []
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    monkeypatch.setattr(tracing, "_build", lambda **kw: built.append(1))
    tracing.reset()
    assert tracing.enabled() is False
    with tracing.observation("run-verification", metadata={"mode": "full"}) as h:
        h.update(output="x")
        tracing.note(cache="hit")
        with tracing.run_context("run-1", "a@b.test", tags=["admin"]):
            assert tracing.attach(lambda: 41 + 1)() == 42
    tracing.score("integrity-score", 90)
    tracing.flush()
    assert built == []


def test_an_exception_still_propagates_with_tracing_off(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    tracing.reset()
    with pytest.raises(ValueError):
        with tracing.observation("x"):
            raise ValueError("boom")


# ---------- on: structure ----------

def test_a_run_shows_the_nesting_names_types_session_user_tags_environment_and_release(exporter):
    with tracing.observation("run-verification", metadata={"mode": "full", "citations": 2}):
        with tracing.run_context("run-77", "counsel@firm.test", tags=["admin", "mode:full"]):
            with tracing.observation("vet-citation"):
                with tracing.observation("generate-completion", as_type="generation", model="openai/gpt-oss-20b") as g:
                    g.update(usage_details={"input": 120, "output": 30, "total": 150})
    root, cite, gen = by_name(exporter, "run-verification")[0], by_name(exporter, "vet-citation")[0], by_name(exporter, "generate-completion")[0]
    assert cite.parent.span_id == root.context.span_id and gen.parent.span_id == cite.context.span_id
    assert gen.attributes["langfuse.observation.type"] == "generation" and gen.attributes["langfuse.observation.model.name"] == "openai/gpt-oss-20b"
    assert json.loads(gen.attributes["langfuse.observation.usage_details"]) == {"input": 120, "output": 30, "total": 150}
    assert gen.attributes["session.id"] == "run-77" and gen.attributes["user.id"] == tracing.user_id("counsel@firm.test")
    assert set(gen.attributes["langfuse.trace.tags"]) == {"admin", "mode:full"}
    assert gen.attributes["langfuse.environment"] == "production" and gen.attributes["langfuse.release"] == "abc1234"


def test_the_user_is_a_stable_hash_never_the_email(monkeypatch):
    a, b = tracing.user_id("Counsel@Firm.test"), tracing.user_id("counsel@firm.test ")
    assert a == b and "firm" not in a and "@" not in a and len(a) == 16 and a != tracing.user_id("other@firm.test")


def test_cache_hits_and_scores_are_recorded_as_metadata_only(exporter):
    with tracing.observation("vet-citation"):
        tracing.note(cache="hit", verdict="VERIFIED_GOOD_LAW")
    s = by_name(exporter, "vet-citation")[0]
    assert meta(s, "cache") == "hit" and meta(s, "verdict") == "VERIFIED_GOOD_LAW"
    tracing.score("integrity-score", 90.0)   # reaches the API, never raises


# ---------- on: no client content, ever ----------

def test_no_client_text_reaches_an_exporter_whatever_is_passed_in(exporter):
    with tracing.observation("run-verification", input=SECRET, output=SECRET, metadata={"claim": SECRET, "n": 2}) as run:
        run.update(input=SECRET, output=SECRET, metadata={"case_name": SECRET + " v. Union"})
        with tracing.run_context("run-1", SECRET + "@firm.test", tags=["admin"]):
            with tracing.observation("generate-completion", as_type="generation", model="m", input=[{"role": "user", "content": SECRET}]) as g:
                g.update(output=SECRET, usage_details={"input": 1, "output": 1, "total": 2}, metadata={"prompt": SECRET})
            tracing.note(claim=SECRET)
    text = everything(exporter)
    assert SECRET not in text and SECRET.lower() not in text.lower()
    assert "firm.test" not in text


def test_an_exception_message_never_leaves_the_process_but_the_exception_still_propagates(exporter):
    with pytest.raises(ValueError, match=SECRET):
        with tracing.observation("verify-proposition"):
            raise ValueError(SECRET)
    span = by_name(exporter, "verify-proposition")[0]
    assert span.attributes["langfuse.observation.level"] == "ERROR"
    assert span.attributes["langfuse.observation.status_message"] == "ValueError"
    assert SECRET not in everything(exporter) and not span.events   # no recorded exception event, no stack trace


def test_a_nested_failure_does_not_poison_the_parent(exporter):
    with tracing.observation("vet-citation"):
        try:
            with tracing.observation("retrieve-judgment", as_type="retriever"):
                raise RuntimeError(SECRET)
        except RuntimeError:
            pass
    assert by_name(exporter, "retrieve-judgment")[0].attributes["langfuse.observation.level"] == "ERROR"
    assert "langfuse.observation.level" not in by_name(exporter, "vet-citation")[0].attributes
    assert SECRET not in everything(exporter)


def test_opting_in_to_content_is_the_only_way_the_mask_is_removed(monkeypatch):
    monkeypatch.delenv("LANGFUSE_CAPTURE_CONTENT", raising=False)
    assert tracing._client_kwargs()["mask_otel_spans"] is tracing.mask_spans
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "1")
    assert "mask_otel_spans" not in tracing._client_kwargs()


def test_the_sample_rate_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("LANGFUSE_SAMPLE_RATE", raising=False)
    assert tracing._client_kwargs()["sample_rate"] == 1.0
    monkeypatch.setenv("LANGFUSE_SAMPLE_RATE", "0.25")
    assert tracing._client_kwargs()["sample_rate"] == 0.25
    monkeypatch.setenv("LANGFUSE_SAMPLE_RATE", "nonsense")
    assert tracing._client_kwargs()["sample_rate"] == 1.0


# ---------- the Groq call ----------

def test_a_groq_call_is_a_generation_with_model_usage_and_parameters_but_no_text(exporter):
    from tests.test_llm_groq import client
    from tests.test_telemetry import Usage
    c, fake = client('{"a": 1}')
    real = fake.create

    def create(**kw):
        r = real(**kw)
        r.usage = Usage()
        return r
    fake.create = create
    with tracing.observation("verify-proposition"):
        c.models.generate_content(model="openai/gpt-oss-20b", contents=f"Brief: {SECRET}", config={})
    gen = by_name(exporter, "generate-completion")[0]
    assert gen.parent.span_id == by_name(exporter, "verify-proposition")[0].context.span_id
    assert gen.attributes["langfuse.observation.type"] == "generation" and gen.attributes["langfuse.observation.model.name"] == "openai/gpt-oss-20b"
    assert json.loads(gen.attributes["langfuse.observation.usage_details"]) == {"input": 120, "output": 30, "total": 150}
    assert "max_tokens" in gen.attributes["langfuse.observation.model.parameters"] and SECRET not in everything(exporter)


def test_a_failed_groq_call_is_an_error_generation_with_the_exception_class_and_code_only(exporter):
    from tests.test_llm_groq import client

    class Boom(Exception):
        status_code = 429
    c, _ = client(Boom(f"rate limited for {SECRET}"))
    with pytest.raises(Boom):
        c.models.generate_content(model="m", contents=SECRET, config={})
    gen = by_name(exporter, "generate-completion")[0]
    assert gen.attributes["langfuse.observation.level"] == "ERROR" and gen.attributes["langfuse.observation.status_message"] == "Boom 429"
    assert SECRET not in everything(exporter)


# ---------- thread boundaries ----------

def test_spans_made_in_pool_workers_keep_their_parent(exporter, monkeypatch):
    from src.graph import _pmap
    monkeypatch.setenv("CITESAFE_CONCURRENCY", "4")

    def work(i):
        with tracing.observation("retrieve-judgment", as_type="retriever"):
            return i
    with tracing.observation("vet-citation"):
        assert _pmap(work, [1, 2, 3, 4]) == [1, 2, 3, 4]
    parent = by_name(exporter, "vet-citation")[0].context.span_id
    kids = by_name(exporter, "retrieve-judgment")
    assert len(kids) == 4 and all(k.parent.span_id == parent for k in kids)


def test_asyncio_to_thread_keeps_the_parent(exporter):
    def inner():
        with tracing.observation("retrieve-judgment", as_type="retriever"):
            pass

    async def go():
        with tracing.observation("vet-citation"):
            await asyncio.to_thread(inner)
    asyncio.run(go())
    assert by_name(exporter, "retrieve-judgment")[0].parent.span_id == by_name(exporter, "vet-citation")[0].context.span_id


# ---------- a real run through the API ----------
from tests.test_api import ALICE, BRIEF, env, login, stream  # noqa: E402,F401  (the fixture is imported to be used)


class _GroqLike:
    """The Groq HTTP layer, answering with what the API tests' fake model says (so the real OpenAICompatClient, and its generations, run)."""

    def __init__(self, brain):
        self.chat, self.completions, self.brain = self, self, brain

    def create(self, **kw):
        text = self.brain.generate_content(model=kw["model"], contents=kw["messages"][-1]["content"], config=None).text
        usage = type("U", (), {"prompt_tokens": 200, "completion_tokens": 40, "total_tokens": 240})()
        msg = type("M", (), {"content": text})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()], "usage": usage})()


def test_a_verification_run_is_one_traced_tree_and_none_of_the_brief_is_in_it(env, exporter):
    from src.llm import OpenAICompatClient
    from tests.test_api import Client
    c, state = env
    state["client"] = OpenAICompatClient("k", openai_client=_GroqLike(Client()))
    events, _ = stream(c, login(c, ALICE))
    run_id = next(e["run_id"] for e in events if e["type"] == "run_started")
    spans(exporter)
    names = [s.name for s in spans(exporter)]
    root = by_name(exporter, "run-verification")
    assert len(root) == 1 and root[0].parent is None
    cites = by_name(exporter, "vet-citation")
    assert len(cites) == 3 and all(s.parent.span_id == root[0].context.span_id for s in cites)
    assert by_name(exporter, "scan-hygiene") and by_name(exporter, "retrieve-judgment") and by_name(exporter, "verify-proposition")
    gens = by_name(exporter, "generate-completion")
    assert gens and all(g.attributes["langfuse.observation.type"] == "generation" for g in gens)
    ids = {s.context.span_id: s for s in spans(exporter)}

    def ancestors(s):
        while s.parent is not None and s.parent.span_id in ids:
            s = ids[s.parent.span_id]
            yield s.name
    assert all("verify-proposition" in set(ancestors(g)) and "vet-citation" in set(ancestors(g)) for g in gens)   # every model call sits in its citation
    assert all(s.attributes.get("session.id") == run_id and s.attributes.get("user.id") == tracing.user_id(ALICE) for s in spans(exporter))
    assert meta(root[0], "citations") in (3, "3")
    root_text = " ".join(str(v) for k, v in root[0].attributes.items() if "input" in k or "output" in k)
    assert "verify 3 citations (full)" in root_text and "citations (" in root_text and "verified" in root_text   # counts-only, at a glance
    text = everything(exporter)
    for private in ("Lalita", "Kumari", "Maneka", "Gandhi", "Dhanraj", "Liberty", "FIR", "SCC", ALICE, "example.test"):
        assert private not in text, private
    assert "run-verification" in names


def test_a_run_with_tracing_off_behaves_the_same(env):
    c, _ = env
    events, _ = stream(c, login(c, ALICE))
    assert [e["type"] for e in events][-1] == "completed" and not tracing.enabled()


def test_a_generation_spans_the_real_duration_of_the_call(exporter):
    """The Langfuse latency of a generation is the model call itself (a mock that answers instantly showed none in the live audit)."""
    import time

    from tests.test_llm_groq import client
    c, fake = client('{"a": 1}')
    real = fake.create

    def slow(**kw):
        time.sleep(0.05)
        return real(**kw)
    fake.create = slow
    c.models.generate_content(model="m", contents="p", config={})
    gen = by_name(exporter, "generate-completion")[0]
    assert (gen.end_time - gen.start_time) / 1e9 >= 0.05


# ---------- the counts-only root summary ----------

def test_the_root_reads_at_a_glance_from_integers_alone(exporter):
    with tracing.observation("run-verification"):
        tracing.summary(mode="full", citations=2, good=1, misquoted=0, fabricated=1, unresolved=0, score=50)
    root = by_name(exporter, "run-verification")[0]
    attrs = {k: v for k, v in root.attributes.items() if "input" in k or "output" in k}
    assert "verify 2 citations (full)" in attrs.values()
    assert "2 citations (1 verified, 0 misquoted, 1 fabricated, 0 unresolved) · score 50" in attrs.values()


def test_a_summary_built_from_anything_but_integers_is_dropped(exporter):
    with tracing.observation("run-verification"):
        tracing.summary(mode="full", citations=SECRET, good=1, misquoted=0, fabricated=0, unresolved=0, score=None)
        tracing.summary(mode=SECRET, citations=1, good=1, misquoted=0, fabricated=0, unresolved=0, score=None)
    assert SECRET not in everything(exporter)
    assert not [k for k in by_name(exporter, "run-verification")[0].attributes if "output" in k]


def test_the_export_mask_keeps_only_the_exact_summary_format():
    from types import SimpleNamespace as NS
    good = "1 citation (1 verified, 0 misquoted, 0 fabricated, 0 unresolved)"
    spans = {
        "a": NS(attributes={"langfuse.observation.output": good, "langfuse.observation.input": "verify 1 citation (full)"}),
        "b": NS(attributes={"langfuse.observation.output": good + " " + SECRET}),
        "c": NS(attributes={"langfuse.observation.output": SECRET, "langfuse.observation.input": "verify 1 citation (full) " + SECRET}),
        "d": NS(attributes={"langfuse.trace.output": f'"{good}"'}),
    }
    result = tracing.mask_spans(params=NS(spans=spans))
    deleted = {k: set(p.delete_attributes) for k, p in result.span_patches.items()}
    assert "a" not in deleted and "d" not in deleted
    assert deleted["b"] == {"langfuse.observation.output"}
    assert deleted["c"] == {"langfuse.observation.output", "langfuse.observation.input"}


def test_the_summary_is_a_no_op_without_keys(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    tracing.reset()
    tracing.summary(mode="full", citations=1, good=1, misquoted=0, fabricated=0, unresolved=0, score=100)


# ---------- score vocabularies (scores bypass the export mask, so the vocabulary is the only guard) ----------

@pytest.mark.parametrize("quadrant", ["Q1_Aligned_Success", "Q2_False_Negative", "Q3_False_Positive", "Q4_Aligned_Failure"])
def test_the_four_alignment_quadrants_are_accepted(quadrant):
    assert tracing._score_value("alignment_quadrant", quadrant, "CATEGORICAL") == quadrant


@pytest.mark.parametrize("value", ["Q5_Unknown", "q1_aligned_success", "Dead Law Missed", "Context Loss", SECRET, ""])
def test_anything_else_is_not_an_alignment_quadrant(value):
    assert tracing._score_value("alignment_quadrant", value, "CATEGORICAL") is None


def test_context_loss_is_a_failure_mode_but_not_a_quadrant():
    assert tracing._score_value("failure_mode", "Context Loss", "CATEGORICAL") == "Context Loss"
    assert tracing._score_value("failure_mode", "Q3_False_Positive", "CATEGORICAL") is None


def test_the_vocabularies_are_disjoint_and_short():
    vocab = [tracing.FAILURE_MODES, tracing.QUADRANTS, tracing.RUN_STATUSES]
    labels = [x for v in vocab for x in v]
    assert len(labels) == len(set(labels)) and all(0 < len(x) <= 40 for x in labels)
    assert tracing._CATEGORIES == {"failure_mode": tracing.FAILURE_MODES, "alignment_quadrant": tracing.QUADRANTS,
                                   "run_status": tracing.RUN_STATUSES}


def test_a_quadrant_score_reaches_the_current_trace(exporter, monkeypatch):
    monkeypatch.delenv("LANGFUSE_SCORE_CONFIG_ALIGNMENT_QUADRANT", raising=False)   # a developer's .env may hold the real id
    sent = []
    monkeypatch.setattr(tracing._get(), "score_current_trace", lambda **kw: sent.append(kw))
    with tracing.observation("evaluate-golden-record"):
        tracing.score("alignment_quadrant", "Q3_False_Positive", data_type="CATEGORICAL", score_id="t-alignment_quadrant")
        tracing.score("alignment_quadrant", SECRET, data_type="CATEGORICAL")
    assert sent == [{"name": "alignment_quadrant", "value": "Q3_False_Positive", "data_type": "CATEGORICAL", "score_id": "t-alignment_quadrant"}]

"""The offline DSPy programs (src/dspy_programs.py): signatures built from the production prompt text, the verifier program running the real
decision path, the routing that always restores the verifier, the engine over the production client, the treatment judge and demo trimming.
No network: a scripted lm15 engine or a fake OpenAI client answers every call. Skipped where dspy is not installed (.venv-dspy has it)."""
import json
import re

import pytest

dspy = pytest.importorskip("dspy")

from dspy.lm15 import Message, Response, Usage  # noqa: E402

from src import authority_auditor as aa  # noqa: E402
from src import dspy_programs as dp  # noqa: E402
from src import llm, resilience, verifier  # noqa: E402
from src.resilience import APIUnavailable  # noqa: E402
from tests.test_verifier import OPPOSITE, cit, ret  # noqa: E402

CONTRA = "bail is not a right but a privilege granted only at discretion"


class Scripted:
    """An lm15 engine answering by the signature in the system message (its output field names); records every request."""

    def __init__(self, **answers):
        self.answers, self.requests, self.kinds = answers, [], []

    def complete(self, request):
        self.requests.append(request)
        system = str(request.system or "")
        kind = next(k for k, field in (("quotation", "`quotation_accuracy`"), ("proposition", "`finding`"), ("inversion", "`opposite`"),
                                        ("stance", "`stance`"), ("ratio", "`ratio`"), ("treatment", "`treatment`")) if field in system)
        self.kinds.append(kind)
        answer = self.answers[kind]
        text = answer if isinstance(answer, str) else json.dumps(answer)
        return Response(id=None, model=request.model, message=Message.assistant(text), finish_reason="stop", usage=Usage())


def judgement(**kw):
    base = {"finding": "supports", "contradicting_quote": "", "holding_supported": True, "confidence": 0.9, "notes": "n", "actual_holding": "",
            "supporting_quote": ""}
    base.update(kw)
    return base


def scripted_lm(**answers):
    engine = Scripted(**answers)
    return dspy.LM("citesafe/test", engine=engine, cache=False, num_retries=0), engine


def run(program, lm, **kw):
    with dspy.context(lm=lm, adapter=dspy.JSONAdapter()):
        return program(citation=cit(), retrieval=ret(snippet=OPPOSITE * 40), **kw)


# ---------- signatures ----------

def test_signatures_are_built_from_the_production_prompt_text():
    for part in (verifier._AUDITOR, verifier._PROPOSITION_FRAMING, verifier._PRINCIPLE_TEST, verifier._DISPOSITION_RULE, verifier._RUBRIC):
        assert part in dp.VerifyProposition.instructions
    for part in (verifier._QUOTE_FRAMING, verifier._QUOTE_TESTS, verifier._RUBRIC):
        assert part in dp.VerifyQuotation.instructions
    assert aa._TREATMENT_RUBRIC in dp.JudgeTreatment.instructions and aa._TREATMENT_INTRO in dp.JudgeTreatment.instructions
    assert "second reviewer" in dp.ConfirmInversion.instructions.lower() and "{" not in dp.ConfirmInversion.instructions.replace("{\"", "")
    assert "ADOPTS" in dp.QuoteStance.instructions


def test_the_production_prompts_are_rebuilt_from_the_same_constants():
    assert verifier._PROMPT.startswith(verifier._AUDITOR + "\n\n" + verifier._PROPOSITION_FRAMING)
    assert verifier._QUOTE_FRAMING in verifier._PROMPT_QUOTE and verifier._QUOTE_TESTS in verifier._PROMPT_QUOTE
    assert aa._PROMPT.startswith(aa._TREATMENT_INTRO + "\n{statutory}\n\n" + aa._TREATMENT_RUBRIC)


def test_output_fields_are_the_models_the_pipeline_consumes():
    judgement_fields = set(verifier._Judgement.model_fields)
    assert set(dp.VerifyQuotation.output_fields) == judgement_fields
    assert set(dp.VerifyProposition.output_fields) == judgement_fields - {"quotation_accuracy"}
    treatment_json = set(re.findall(r'"(\w+)":', aa._PROMPT.split("Return JSON", 1)[1]))
    assert set(dp.JudgeTreatment.output_fields) == treatment_json
    assert set(dp.QuoteStance.output_fields["stance"].annotation.__args__) == set(verifier._STANCES)


# ---------- the verifier program: the pipeline still decides ----------

def test_an_inversion_backed_by_the_judgments_own_passage_is_misquoted():
    lm, engine = scripted_lm(proposition=judgement(finding="inverted", contradicting_quote=CONTRA, holding_supported=False),
                             inversion={"opposite": True, "reason": "r"}, ratio={"ratio": "Bail is a privilege."})
    pred = run(dp.CitationVerifier(), lm)
    assert pred.citation == "MISQUOTED_JUDGMENT" and pred.verdict["status"] == "MISQUOTED_JUDGMENT"
    assert engine.kinds[:2] == ["proposition", "inversion"]          # the judge, then the second reviewer, both DSPy predictors


def test_an_inversion_whose_passage_is_not_in_the_judgment_is_never_misquoted():
    lm, _ = scripted_lm(proposition=judgement(finding="inverted", contradicting_quote="bail can never be refused to any accused person at all",
                                              holding_supported=False), inversion={"opposite": True, "reason": "r"}, ratio={"ratio": "x"})
    assert run(dp.CitationVerifier(), lm).citation != "MISQUOTED_JUDGMENT"


def test_a_second_reviewer_who_disagrees_blocks_misquoted():
    lm, _ = scripted_lm(proposition=judgement(finding="inverted", contradicting_quote=CONTRA, holding_supported=False),
                        inversion={"opposite": False, "reason": "r"}, ratio={"ratio": "x"})
    assert run(dp.CitationVerifier(), lm).citation != "MISQUOTED_JUDGMENT"


def test_a_supported_claim_is_verified_with_one_judge_call():
    lm, engine = scripted_lm(proposition=judgement())
    with dspy.context(lm=lm, adapter=dspy.JSONAdapter()):
        pred = dp.CitationVerifier()(citation=cit(), retrieval=ret(snippet="Bail is a right."))
    assert pred.citation == "VERIFIED_GOOD_LAW" and pred.quotation == "NOT_APPLICABLE" and len(engine.requests) == 1


def _originals():
    return {n: getattr(verifier, n) for n in ("judge", "quote_stance", "confirm_inversion", "ratio_of")}


def test_routing_restores_the_verifier_even_when_the_model_fails():
    before = _originals()
    lm, _ = scripted_lm(proposition="not json at all")
    with pytest.raises(APIUnavailable):
        run(dp.CitationVerifier(), lm)
    assert _originals() == before


def test_routing_is_one_program_at_a_time():
    a, b = dp.CitationVerifier(), dp.CitationVerifier()
    with dp.routed(a):
        assert verifier.judge == a._judge
        with pytest.raises(RuntimeError):
            with dp.routed(b):
                pass
    assert verifier.judge is not a._judge


# ---------- the engine over the production client ----------

class FakeOpenAI:
    def __init__(self, content):
        self.content, self.calls = content, []
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls.append(kw)
        usage = type("U", (), {"prompt_tokens": 11, "completion_tokens": 3, "total_tokens": 14})()
        msg = type("M", (), {"content": self.content})()
        return type("R", (), {"choices": [type("C", (), {"message": msg})()], "usage": usage})()


class Budget:
    def __init__(self):
        self.reserved = []

    def reserve(self, estimate, *a):
        self.reserved.append(estimate)
        return [0, estimate]


def test_the_engine_routes_through_the_production_client_with_its_budgets(monkeypatch):
    day, window = Budget(), Budget()
    monkeypatch.setattr(llm, "_DAY", day)
    monkeypatch.setattr(llm, "_WINDOW", window)
    oa = FakeOpenAI(json.dumps({"answer": "4"}))
    client = llm.OpenAICompatClient("test-key", openai_client=oa)
    lm = dp.make_lm(client)
    with dspy.context(lm=lm, adapter=dspy.JSONAdapter()):
        assert dspy.Predict("question -> answer")(question="2+2?").answer == "4"
    call = oa.calls[0]
    assert call["response_format"] == {"type": "json_object"} and call["messages"][0]["role"] == "system"
    assert call["messages"][0]["content"].startswith("Respond with ONE JSON object and nothing else.")
    assert any("question" in str(m["content"]) for m in call["messages"][1:])            # DSPy's own messages follow the JSON instruction
    assert day.reserved and window.reserved
    assert lm.history[-1]["usage"]["prompt_tokens"] == 11


def test_a_spent_daily_cap_fails_fast_with_no_request(monkeypatch):
    monkeypatch.setattr(resilience, "daily_limit_until", lambda service: 9e9)
    oa = FakeOpenAI("{}")
    judge = dp.TreatmentJudge().as_judge_fn()
    with dspy.context(lm=dp.make_lm(llm.OpenAICompatClient("test-key", openai_client=oa)), adapter=dspy.JSONAdapter()):
        with pytest.raises(APIUnavailable) as e:
            judge("X v. Y", "claim", "Later v. Case", "excerpt")
    assert e.value.daily_limit and oa.calls == []


def test_the_single_prompt_path_of_the_client_is_unchanged(monkeypatch):
    monkeypatch.setattr(llm, "_DAY", Budget())
    monkeypatch.setattr(llm, "_WINDOW", Budget())
    oa = FakeOpenAI(json.dumps({"stance": "adopted"}))
    llm.OpenAICompatClient("test-key", openai_client=oa).complete("m", "PROMPT", {"schema": {"type": "object"}})
    msgs = oa.calls[0]["messages"]
    assert [m["role"] for m in msgs] == ["system", "user"] and msgs[1]["content"] == "PROMPT" and "JSON schema" in msgs[0]["content"]


# ---------- the treatment judge ----------

def test_the_treatment_judge_returns_the_dict_the_auditor_decides_on():
    answer = {"treatment": "OVERRULED", "affects_user_proposition": True, "struck_down_point": "the rule", "still_good_for": "", "reason": "r",
              "treated_by": "", "later_court_held": "It was overruled.", "effect_on_you": "Do not cite it."}
    lm, engine = scripted_lm(treatment=answer)
    with dspy.context(lm=lm, adapter=dspy.JSONAdapter()):
        got = dp.TreatmentJudge().as_judge_fn()("Golak Nath", "c" * 5000, "Kesavananda", "e" * 9000)
    assert got == answer and aa.decide(got, ["overrule"], "ELIGIBLE", False) == aa.OVERRULED
    sent = str(engine.requests[0].messages[-1].text)
    assert "c" * 1500 in sent and "c" * 1501 not in sent and "e" * 6001 not in sent   # the production truncation


# ---------- demos ----------

def test_trim_demos_keeps_the_passage_the_answer_relied_on():
    program = dp.CitationVerifier()
    text = "x" * 6000 + " the decisive passage " + "y" * 6000
    program.proposition.demos = [dspy.Example(case="c", claim="k", title="t", text=text, contradicting_quote="the decisive passage",
                                              finding="inverted", augmented=True)]
    program.inversion.demos = [dspy.Example(claim="k", passage="short", opposite=True, reason="r", augmented=True)]
    dp.trim_demos(program, max_chars=1500)
    demo = program.proposition.demos[0]
    assert len(demo["text"]) == 1500 and "the decisive passage" in demo["text"] and demo["finding"] == "inverted"
    assert program.inversion.demos[0]["passage"] == "short"

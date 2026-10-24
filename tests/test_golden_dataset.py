"""The golden evaluation set (tests/eval/golden_dataset.json) is well formed and internally consistent. Offline: no lookup, no model."""
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "eval" / "golden_dataset.json"
AUDITED = {"VERIFIED_GOOD_LAW", "RATIO_UNCONFIRMED"}      # authority_auditor.auditable
_IK = re.compile(r"^https://indiankanoon\.org/doc/\d+/$")


def _norm(s):
    return " ".join((s or "").split())


@pytest.fixture(scope="module")
def data():
    return json.loads(GOLDEN.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def records(data):
    return data["records"]


def test_size_buckets_and_unique_ids(data, records):
    assert len(records) >= 30
    ids = [r["id"] for r in records]
    assert len(ids) == len(set(ids))
    assert {r["bucket"] for r in records} == set(data["schema"]["bucket"])


def test_required_fields_and_enums(data, records):
    schema = data["schema"]
    for r in records:
        missing = [f for f in schema["required"] if not r.get(f)]
        assert not missing, (r["id"], missing)
        for field in ("expected_citation_status", "expected_precedent_status", "expected_quotation_accuracy"):
            assert r[field] in schema[field], (r["id"], field)
            for alt in r.get("also_acceptable", {}).get(field, []):
                assert alt in schema[field] and alt != r[field], (r["id"], field, alt)
            assert r[field] not in r.get("must_not", {}).get(field, []), (r["id"], field)
        assert set(r.get("also_acceptable", {})) <= {"expected_citation_status", "expected_precedent_status", "expected_quotation_accuracy"}
        assert r["determinism"] in schema["determinism"], r["id"]
        assert set(r["expected_flags"]) <= set(schema["expected_flags"]), r["id"]


def test_target_and_quote_are_in_the_brief(records):
    for r in records:
        assert _norm(r["target_citation"]) in _norm(r["input_text"]), r["id"]
        if r.get("quoted_text"):
            assert _norm(r["quoted_text"]) in _norm(r["input_text"]), r["id"]


def test_quotation_axis_matches_quoted_text(records):
    for r in records:
        quoted = bool(r.get("quoted_text"))
        assert (r["expected_quotation_accuracy"] != "NOT_APPLICABLE") == quoted, r["id"]


def test_precedent_axis_follows_the_auditor(records):
    """Only Verified and Ratio Unconfirmed cards are audited; everything else is NOT_AUDITED, and an audited card always has a label."""
    for r in records:
        audited = r["expected_citation_status"] in AUDITED
        assert (r["expected_precedent_status"] != "NOT_AUDITED") == audited, r["id"]


def test_ground_truth_is_indiankanoon_or_a_repo_file(records):
    for r in records:
        g = r["ground_truth"]
        assert g["verified_on"] and g["method"], r["id"]
        if g["source"].startswith("https://"):
            assert _IK.match(g["source"]), r["id"]
        else:
            for part in g["source"].split(";"):
                assert (ROOT / part.strip().split(" ")[0]).exists(), (r["id"], part)
        for t in g.get("later_treatment", []):
            assert _IK.match(t["source"]) and t["passage"], r["id"]


def test_real_authorities_carry_indiankanoon_evidence(records):
    """Every case expected to be read (green, amber, Misquoted) points at its IndianKanoon judgment."""
    for r in records:
        if r["expected_citation_status"] in AUDITED | {"MISQUOTED_JUDGMENT"}:
            assert _IK.match(r["ground_truth"]["source"]), r["id"]


def test_dead_law_has_a_confirmed_later_passage(records):
    for r in records:
        if r["expected_precedent_status"] in ("OVERRULED", "REVERSED", "CAUTION_DISTINGUISHED"):
            assert r["ground_truth"].get("later_treatment"), r["id"]


def test_portfolio_coverage(records):
    """The 2x2 (claim true/false x citation real/fake), every axis value that matters, and the critical cases are all present."""
    cit = {r["expected_citation_status"] for r in records}
    assert {"VERIFIED_GOOD_LAW", "FABRICATED_PRECEDENT", "MISQUOTED_JUDGMENT", "RATIO_UNCONFIRMED", "UNVERIFIED_REFERENCE"} <= cit
    prec = {r["expected_precedent_status"] for r in records}
    assert {"NO_ADVERSE_TREATMENT_FOUND", "OVERRULED", "SUPERSEDED_BY_STATUTE", "REVERSED", "NOT_AUDITED"} <= prec
    quote = {r["expected_quotation_accuracy"] for r in records}
    assert {"VERBATIM", "PARAPHRASED", "ALTERED", "NOT_APPLICABLE"} <= quote
    assert sum(r["critical"] for r in records) >= 10
    assert any("injection" in r["tags"] for r in records)


def test_every_allowed_citation_status_has_its_precedent_consequence(records):
    """A record that allows a citation status must also allow the precedent result that always comes with it: NOT_AUDITED for a status the
    auditor never reads, a treatment label for an audited one (first golden baseline, 2026-10-25: CS-C08 and CS-D02 allowed Verified but not
    any audit result)."""
    for r in records:
        also = r.get("also_acceptable", {})
        precedents = {r["expected_precedent_status"], *also.get("expected_precedent_status", [])}
        for status in {r["expected_citation_status"], *also.get("expected_citation_status", [])}:
            if status in AUDITED:
                assert precedents - {"NOT_AUDITED"}, (r["id"], status)
            else:
                assert "NOT_AUDITED" in precedents, (r["id"], status)

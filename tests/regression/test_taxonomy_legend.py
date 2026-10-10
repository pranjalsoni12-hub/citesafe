"""Authentic Record is retired; four chips in declining safety; the Auditing Taxonomy & Legend closes every PDF."""
import io

from pypdf import PdfReader

from src import userdb
from src.report_pdf import build_pdf


def _v(kind, i, **extra):
    v = {"id": f"c{i}", "verdict": kind, "citation": f"(2017) {i} SCC 1", "case_name": f"A{i} v. B", "title": f"A{i} v. B", "claim": "x.",
         "reason": "note", "url": f"https://indiankanoon.org/doc/{i}/", "court": "Supreme Court of India", "serial_no": i, "evidence": {}}
    v.update(extra)
    return v


def _text(verdicts, **kw):
    run = {"run_id": "r", "created_at": "2026-10-06 10:00:00", "title": "t", "citations_total": len(verdicts), "status": "completed",
           "verdicts": verdicts, "unresolved": [], "summary": {"score": 80}, "mode": "full", **kw}
    return " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(build_pdf(run))).pages).split())


def test_no_authentic_record_anywhere_even_for_legacy_runs():
    text = _text([_v("VERIFIED_GOOD_LAW", 1), _v("AUTHENTIC_RECORD", 2)])
    assert "Authentic" not in text and "Semi-Verified Record" in text


def test_chip_order_declines_in_safety_and_fabricated_is_always_shown():
    text = _text([_v("VERIFIED_GOOD_LAW", 1), _v("UNVERIFIED_REFERENCE", 2), _v("MISQUOTED_JUDGMENT", 3, actual_holding="y")])
    head = text[:text.index("Table of Authorities")]
    order = [head.index(k) for k in ("Verified Good Law", "Semi-Verified Record", "Misquoted Judgment", "Fabricated Precedent")]
    assert order == sorted(order) and "0 Fabricated Precedent" in head


def test_semi_verified_chip_only_when_there_is_one():
    head = _text([_v("VERIFIED_GOOD_LAW", 1)])
    head = head[:head.index("Table of Authorities")]
    assert "Semi-Verified" not in head and "1 Verified Good Law" in head and "0 Fabricated Precedent" in head


def test_the_legend_sits_above_the_audit_section_with_both_parts():
    text = _text([_v("VERIFIED_GOOD_LAW", 1)])
    assert text.index("Auditing Taxonomy") < text.index("Automated Verification Audit")
    for needle in ("Part 1: Primary Verdicts", "Part 2: Quotation Accuracy Scale", "Fabricated Precedent No record found across court portals",
                   "Verbatim Quoted words match the official reported judgment text", "Altered Quoted words differ from the judgment", "Reference Only Authority was cited as a general reference"):
        assert needle in text


def test_old_saved_runs_open_with_authentic_records_as_semi_verified():
    state = {"verdicts": [{"verdict": "AUTHENTIC_RECORD"}, {"verdict": "VERIFIED_GOOD_LAW"}],
             "summary": {"good": 2, "authentic": 1, "unverified": 0}}
    out = userdb.upgrade_legacy(state)
    assert [v["verdict"] for v in out["verdicts"]] == ["UNVERIFIED_REFERENCE", "VERIFIED_GOOD_LAW"]
    assert out["summary"] == {"good": 1, "unverified": 1}

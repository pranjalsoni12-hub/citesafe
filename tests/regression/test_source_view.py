"""The original brief stays available after the audit, numbered exactly like the 'Mentioned in brief: Page / Para / Line' references on the cards."""
import json
import random

import pytest

from src import db, userdb
from src.compilation import _location, numbered_source
from src.documents import pages_from_text, source_payload

TEXTS = {
    "single_block": "First line of the brief\nsecond line Lalita Kumari v. Govt. of U.P.\nthird line",
    "paragraphs": "1. Intro para line one\nline two\n\n2. Second para mentions Maneka Gandhi\nand continues\n\n3. Third para.\n",
    "leading_blank": "\n\nAlpha para\nwith two lines\n\nBeta para here",
    "multi_page": "Page one first para\nsecond line\n\nPage one second para\fPage two single block\nline two\fPage three\n\npara two of page three\nline b",
    "extra_blanks": "A one\n\n\n\nB two\n  \nC three\n\n  \nD four",
}


def _spans(doc):
    spans, pos = [], 0
    for p in doc.pages:
        spans.append((p.number, pos, pos + len(p.text)))
        pos += len(p.text) + 2
    return spans


def _line_at(doc, offset):
    """The real line of the document that holds the offset (what counsel sees on their own page)."""
    text = doc.text
    a = text.rfind("\n", 0, offset) + 1
    b = text.find("\n", offset)
    return text[a: len(text) if b < 0 else b]


def _find(view, page, para, line):
    pg = next(p for p in view if p["page"] == page)
    para_ = next(q for q in pg["paragraphs"] if q["para"] == para)
    return para_["lines"][line - 1]


@pytest.mark.parametrize("name", list(TEXTS))
def test_every_offset_resolves_to_the_line_that_holds_it(name):
    doc = pages_from_text(TEXTS[name])
    view = numbered_source([(p.number, p.text) for p in doc.pages])
    spans = _spans(doc)
    for off in range(len(doc.text)):
        if doc.text[off].isspace():
            continue
        loc = _location(doc.text, spans, off)
        page = loc["page"]
        if page is None:
            assert len(view) == 1
            page = view[0]["page"]
        got = _find(view, page, loc["para"], loc["line"])
        assert got == _line_at(doc, off), (name, off, loc)


def test_random_pastes_hold_the_invariant():
    rnd = random.Random(7)
    words = ["alpha", "Section", "16(3)", "v.", "State", "held", "that"]
    for _ in range(40):
        text = "\f".join("".join(rnd.choice(words) + rnd.choice([" ", " ", "\n", "\n\n", "\n \n"]) for _ in range(rnd.randint(1, 30))) for _ in range(rnd.randint(1, 3)))
        doc = pages_from_text(text)
        view = numbered_source([(p.number, p.text) for p in doc.pages])
        for off in range(0, len(doc.text), 3):
            if doc.text[off].isspace():
                continue
            loc = _location(doc.text, _spans(doc), off)
            page = view[0]["page"] if loc["page"] is None else loc["page"]
            assert _find(view, page, loc["para"], loc["line"]) == _line_at(doc, off)


def test_a_single_page_has_page_none_and_a_multi_page_text_numbers_its_pages():
    one = numbered_source([(1, "a\n\nb")])
    assert [p["page"] for p in one] == [None]
    many = numbered_source([(1, "a"), (2, "b")])
    assert [p["page"] for p in many] == [1, 2]


def test_a_block_without_blank_lines_has_para_none():
    v = numbered_source([(1, "x\ny\nz")])
    assert v[0]["paragraphs"] == [{"para": None, "lines": ["x", "y", "z"]}]


def test_carriage_returns_are_not_shown():
    v = numbered_source([(1, "a\r\nb")])
    assert v[0]["paragraphs"][0]["lines"] == ["a", "b"]


# ---------- persistence ----------

def test_payload_round_trips_and_keeps_every_page_and_character(tmp_path):
    doc = pages_from_text(TEXTS["multi_page"])
    payload = source_payload(doc, "brief")
    path = tmp_path / "s.db"
    db.init_db(path)
    userdb.get_or_create_user("a@x.test", "A", path)
    rid = userdb.create_run("a@x.test", payload, "t", 1, 0, None, path)
    got = userdb.get_source(rid, "a@x.test", path)
    assert got["kind"] == "brief" and got["legacy"] is False and got["text"] == doc.text.replace("\r", "")
    assert [p["page"] for p in got["pages"]] == [1, 2, 3]


def test_a_legacy_plain_text_run_is_one_page_and_marked_legacy(tmp_path):
    path = tmp_path / "s.db"
    db.init_db(path)
    userdb.get_or_create_user("a@x.test", "A", path)
    rid = userdb.create_run("a@x.test", "old plain brief\n\nsecond", "t", 1, 0, None, path)
    got = userdb.get_source(rid, "a@x.test", path)
    assert got["legacy"] is True and got["text"] == "old plain brief\n\nsecond" and len(got["pages"]) == 1


def test_another_user_cannot_read_a_source_and_a_missing_run_is_none(tmp_path):
    path = tmp_path / "s.db"
    db.init_db(path)
    for e in ("a@x.test", "b@x.test"):
        userdb.get_or_create_user(e, e, path)
    rid = userdb.create_run("a@x.test", source_payload(pages_from_text("x"), "document"), "t", 1, 0, None, path)
    assert userdb.get_source(rid, "b@x.test", path) is None and userdb.get_source("nope", "a@x.test", path) is None


def test_unicode_survives():
    doc = pages_from_text("“Hon’ble Court” — धारा 34\n\nदूसरा")
    assert json.loads(source_payload(doc, "brief"))["pages"][0]["text"].startswith("“Hon’ble")


import io

import pytest
from docx import Document

from src import documents
from src.documents import DocumentError, extract_text
from src.extractor import extract_citations

CITE = "In Maneka Gandhi v. Union of India, (1978) 1 SCC 248, the Court held that liberty includes travel."


def make_pdf(text: str) -> bytes:
    """Minimal one-page PDF with a text stream (avoids a PDF-writing test dependency)."""
    content = f"BT /F1 10 Tf 20 100 Td ({text}) Tj ET".encode("latin-1")
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 200] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = io.BytesIO(), []
    out.write(b"%PDF-1.4\n")
    for i, o in enumerate(objs, 1):
        offsets.append(out.tell())
        out.write(f"{i} 0 obj\n".encode() + o + b"\nendobj\n")
    xref = out.tell()
    out.write(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets:
        out.write(f"{off:010d} 00000 n \n".encode())
    out.write(f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return out.getvalue()


def make_docx(paras, table=None) -> bytes:
    d = Document()
    for p in paras:
        d.add_paragraph(p)
    if table:
        t = d.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, val in enumerate(row):
                t.cell(r, c).text = val
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_txt_encodings():
    assert extract_text("a.txt", CITE.encode("utf-8")) == CITE
    assert extract_text("a.TXT", b"\xef\xbb\xbf" + CITE.encode()) == CITE  # BOM stripped
    assert extract_text("a.txt", "Ram – State".encode("cp1252")) == "Ram – State"


def test_pdf_text_extraction_feeds_the_citation_extractor():
    text = extract_text("brief.pdf", make_pdf(CITE))
    cites = extract_citations(text)
    assert len(cites) == 1 and cites[0]["reporter"] == "(1978) 1 SCC 248"
    assert cites[0]["case_name"] == "Maneka Gandhi v. Union of India"


def test_docx_paragraphs_and_tables():
    data = make_docx(["Heading", CITE], table=[["Case", "Cite"], ["Ram v. State", "(2010) 5 SCC 100"]])
    text = extract_text("brief.docx", data)
    assert CITE in text and "Ram v. State | (2010) 5 SCC 100" in text


def test_blank_pdf_reports_scanned_hint():
    with pytest.raises(DocumentError, match="OCR"):
        extract_text("scan.pdf", make_pdf(""))


def test_empty_txt_and_docx():
    with pytest.raises(DocumentError, match="No text"):
        extract_text("a.txt", b"   \n ")
    with pytest.raises(DocumentError, match="No text"):
        extract_text("a.docx", make_docx([""]))


@pytest.mark.parametrize("name,data", [("bad.pdf", b"not a pdf at all"), ("bad.docx", b"not a zip")])
def test_corrupt_files(name, data):
    with pytest.raises(DocumentError, match="Could not read"):
        extract_text(name, data)


def test_unsupported_extension_and_size(monkeypatch):
    with pytest.raises(DocumentError, match="Unsupported"):
        extract_text("a.exe", b"x")
    with pytest.raises(DocumentError, match="Unsupported"):
        extract_text("noext", b"x")
    monkeypatch.setattr(documents, "MAX_BYTES", 10)
    with pytest.raises(DocumentError, match="larger than"):
        extract_text("a.txt", b"x" * 11)


def test_long_text_is_truncated_visibly(monkeypatch):
    monkeypatch.setattr(documents, "MAX_CHARS", 50)
    out = extract_text("a.txt", b"a" * 200)
    assert out.startswith("a" * 50) and "Truncated" in out and len(out) < 200


# ---------- hard limits: 10 MB and 50 pages ----------

def _pdf_of(pages: int) -> bytes:
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    one = PdfReader(io.BytesIO(make_pdf(CITE)))
    for _ in range(pages):
        w.add_page(one.pages[0])
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


def test_the_limits_are_ten_megabytes_and_fifty_pages():
    assert documents.MAX_BYTES == 10 * 1024 * 1024 and documents.MAX_PAGES == 50


def test_a_pdf_of_fifty_pages_is_accepted_and_fifty_one_is_rejected_before_any_text_is_read():
    assert documents.load_document("b.pdf", _pdf_of(50)).pages
    for loader in (documents.extract_text, documents.load_document):
        with pytest.raises(DocumentError, match=r"51 pages; the limit is 50 pages"):
            loader("b.pdf", _pdf_of(51))


def test_text_and_word_files_are_measured_at_3000_characters_a_page():
    ok = ("A" * 99 + " ") * 1500            # 150,000 characters = exactly 50 pages
    assert documents.extract_text("b.txt", ok.encode()).startswith("AAAA")
    too_long = ok + "B" * 10
    for loader in (documents.extract_text, documents.load_document):
        with pytest.raises(DocumentError, match=r"limit is 50 pages"):
            loader("b.txt", too_long.encode())


def test_more_than_ten_megabytes_is_still_rejected():
    with pytest.raises(DocumentError, match="10 MB"):
        extract_text("b.txt", b"x" * (10 * 1024 * 1024 + 1))

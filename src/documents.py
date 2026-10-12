"""Extract plain text from an uploaded brief (PDF, DOCX or TXT). Processed in memory only."""
import io
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 300_000
MAX_PAGES = 50           # hard limit: a longer brief is rejected, never silently cut
CHARS_PER_PAGE = 3_000   # Word and text files carry no page count: they are measured at this rate
SUPPORTED = (".pdf", ".docx", ".txt")


class DocumentError(Exception):
    """User-facing extraction failure."""


def _too_long(pages: int) -> DocumentError:
    return DocumentError(f"This brief is {pages} pages; the limit is {MAX_PAGES} pages. Split it and verify the parts separately.")


def _check_estimated_pages(text: str) -> None:
    pages = -(-len(text) // CHARS_PER_PAGE)
    if pages > MAX_PAGES:
        raise _too_long(pages)


def _txt(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError("This PDF is password-protected. Remove the password and re-upload.")
        if len(reader.pages) > MAX_PAGES:
            raise _too_long(len(reader.pages))
        return "\n\n".join((page.extract_text() or "") for page in reader.pages)
    except DocumentError:
        raise
    except Exception as e:
        raise DocumentError(f"Could not read this PDF ({type(e).__name__}). Is the file corrupt?") from e


def _docx(data: bytes) -> str:
    from docx import Document
    try:
        doc = Document(io.BytesIO(data))
    except Exception as e:
        raise DocumentError(f"Could not read this DOCX ({type(e).__name__}). Is the file corrupt?") from e
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    return "\n".join(parts)


def extract_text(filename: str, data: bytes) -> str:
    """Return the document text, or raise DocumentError with a message safe to show the user.

    Text longer than MAX_CHARS is truncated (a note is appended so the cut is never silent).
    """
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED:
        raise DocumentError(f"Unsupported file type '{ext or filename}'. Upload a PDF, DOCX or TXT file.")
    if len(data) > MAX_BYTES:
        raise DocumentError(f"File is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    text = {".txt": _txt, ".pdf": _pdf, ".docx": _docx}[ext](data).replace("\x00", "").strip()
    if ext != ".pdf":
        _check_estimated_pages(text)
    if not text:
        hint = " It may be a scanned image; OCR is not supported - paste the text instead." if ext == ".pdf" else ""
        raise DocumentError(f"No text could be extracted from this file.{hint}")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n\n[Truncated: only the first {MAX_CHARS:,} characters were loaded.]"
    return text


@dataclass
class Page:
    number: int
    text: str
    layout: str = ""  # same page with columns kept on one line (PDF only); falls back to `text`


@dataclass
class Document:
    pages: List[Page] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n\n".join(p.text for p in self.pages)


def _pdf_pages(data: bytes) -> List[Page]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise DocumentError("This PDF is password-protected. Remove the password and re-upload.")
        if len(reader.pages) > MAX_PAGES:
            raise _too_long(len(reader.pages))
        pages = []
        for i, page in enumerate(reader.pages, 1):
            plain = (page.extract_text() or "").replace("\x00", "")
            try:
                layout = (page.extract_text(extraction_mode="layout") or "").replace("\x00", "")
            except Exception:
                layout = plain
            pages.append(Page(i, plain, layout or plain))
        return pages
    except DocumentError:
        raise
    except Exception as e:
        raise DocumentError(f"Could not read this PDF ({type(e).__name__}). Is the file corrupt?") from e


def source_payload(doc: "Document", kind: str) -> str:
    """The text a run was submitted with, page by page, as the JSON stored (encrypted) for the 'original brief' view.
    kind: 'brief' (the pleading the audit locations point into) or 'document' (the submitted document itself)."""
    import json
    return json.dumps({"v": 1, "kind": kind, "pages": [{"number": p.number, "text": p.text} for p in doc.pages]}, ensure_ascii=False)


def pages_from_text(text: str) -> Document:
    """Pasted/plain text as pages: form feeds (\\f) mark page breaks, otherwise it is one page."""
    parts = [p for p in text.replace("\x00", "").split("\f")] or [""]
    return Document([Page(i, p, p) for i, p in enumerate(parts, 1)])


def load_document(filename: str, data: bytes) -> Document:
    """Like extract_text, but keeps page numbers (PDF: per page; DOCX/TXT: form-feed pages or one page)."""
    ext = Path(filename or "").suffix.lower()
    if ext not in SUPPORTED:
        raise DocumentError(f"Unsupported file type '{ext or filename}'. Upload a PDF, DOCX or TXT file.")
    if len(data) > MAX_BYTES:
        raise DocumentError(f"File is larger than {MAX_BYTES // (1024 * 1024)} MB.")
    if ext == ".pdf":
        doc = Document(_pdf_pages(data))
    else:
        raw = {".txt": _txt, ".docx": _docx}[ext](data)
        _check_estimated_pages(raw.replace("\x00", "").strip())
        doc = pages_from_text(raw)
    doc.pages = [p for p in doc.pages if p.text.strip() or p.layout.strip()] or doc.pages
    if not doc.text.strip():
        hint = " It may be a scanned image; OCR is not supported - paste the text instead." if ext == ".pdf" else ""
        raise DocumentError(f"No text could be extracted from this file.{hint}")
    total = 0
    for p in doc.pages:  # same overall cap as extract_text, applied page by page so numbering stays intact
        room = MAX_CHARS - total
        if room <= 0:
            p.text = p.layout = ""
        elif len(p.text) > room:
            p.text, p.layout = p.text[:room], p.layout[:room]
        total += len(p.text)
    if total >= MAX_CHARS:
        doc.pages.append(Page(doc.pages[-1].number + 1, f"[Truncated: only the first {MAX_CHARS:,} characters were loaded.]"))
    return doc

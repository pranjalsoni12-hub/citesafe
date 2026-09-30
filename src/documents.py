"""Extract plain text from an uploaded brief (PDF, DOCX or TXT). Processed in memory only."""
import io
from pathlib import Path

MAX_BYTES = 10 * 1024 * 1024
MAX_CHARS = 300_000
SUPPORTED = (".pdf", ".docx", ".txt")


class DocumentError(Exception):
    """User-facing extraction failure."""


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
    if not text:
        hint = " It may be a scanned image; OCR is not supported - paste the text instead." if ext == ".pdf" else ""
        raise DocumentError(f"No text could be extracted from this file.{hint}")
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n\n[Truncated: only the first {MAX_CHARS:,} characters were loaded.]"
    return text

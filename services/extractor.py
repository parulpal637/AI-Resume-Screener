"""Safe resume upload handling: validation + text extraction.

Uploaded files are NEVER executed. They are validated (extension, size, magic
bytes, zip structure), parsed as data, and optionally deleted afterwards.
"""
import io
import zipfile

ZIP_MAX_UNCOMPRESSED = 50 * 1024 * 1024  # zip-bomb guard for DOCX


class ExtractionError(Exception):
    """User-facing problem with an uploaded file."""


def validate_upload(filename: str, data: bytes, allowed: set, max_bytes: int) -> str:
    """Return the validated extension ('pdf' | 'docx') or raise ExtractionError."""
    if not filename or "." not in filename:
        raise ExtractionError("File has no extension. Only PDF and DOCX are accepted.")
    ext = filename.rsplit(".", 1)[1].lower()
    if ext not in allowed:
        raise ExtractionError(f"Unsupported file type '.{ext}'. Only PDF and DOCX are accepted.")
    if not data:
        raise ExtractionError("File is empty.")
    if len(data) > max_bytes:
        raise ExtractionError(f"File is larger than the {max_bytes // (1024 * 1024)} MB limit.")

    if ext == "pdf":
        if not data.lstrip()[:5].startswith(b"%PDF"):
            raise ExtractionError("File content is not a real PDF (signature mismatch).")
    else:  # docx
        if not data.startswith(b"PK\x03\x04"):
            raise ExtractionError("File content is not a real DOCX (signature mismatch).")
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = set(zf.namelist())
                if "word/document.xml" not in names:
                    raise ExtractionError("File is not a valid Word document.")
                if sum(i.file_size for i in zf.infolist()) > ZIP_MAX_UNCOMPRESSED:
                    raise ExtractionError("DOCX expands to an unreasonable size and was rejected.")
        except zipfile.BadZipFile:
            raise ExtractionError("DOCX file is corrupted.")
    return ext


def _pymupdf():
    """PyMuPDF >= 1.24.3 is imported as `pymupdf`; older versions as `fitz`."""
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        pass
    try:
        import fitz
        return fitz
    except ImportError:
        return None


def pdf_engine() -> str:
    if _pymupdf() is not None:
        return "PyMuPDF"
    try:
        import pypdf  # noqa: F401
        return "pypdf"
    except ImportError:
        return "none"


def _extract_pdf(data: bytes, max_pages: int) -> str:
    mu = _pymupdf()
    if mu is not None:
        try:
            with mu.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass:
                    raise ExtractionError("PDF is password protected.")
                return "\n".join(page.get_text() for i, page in enumerate(doc) if i < max_pages)
        except ExtractionError:
            raise
        except Exception:
            raise ExtractionError("Could not read this PDF (it may be corrupted).")

    try:
        from pypdf import PdfReader  # fallback
    except ImportError:
        raise ExtractionError("No PDF library installed. Run: pip install PyMuPDF")
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ExtractionError("PDF is password protected.")
        return "\n".join((p.extract_text() or "") for i, p in enumerate(reader.pages) if i < max_pages)
    except ExtractionError:
        raise
    except Exception:
        raise ExtractionError("Could not read this PDF (it may be corrupted).")


def _extract_docx(data: bytes) -> str:
    from docx import Document
    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        raise ExtractionError("Could not read this DOCX (it may be corrupted).")
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(c.text.strip() for c in row.cells))
    return "\n".join(parts)


def extract_text(ext: str, data: bytes, max_pages: int = 30) -> str:
    text = _extract_pdf(data, max_pages) if ext == "pdf" else _extract_docx(data)
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.rstrip() for ln in text.split("\n")]
    cleaned = "\n".join(lines).strip()
    if len(cleaned) < 40:
        raise ExtractionError(
            "No readable text found. Scanned/image-only resumes are not supported (no OCR)."
        )
    return cleaned

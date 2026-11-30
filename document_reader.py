import hashlib
import io
import os
import re
from docx import Document
from pypdf import PdfReader

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}


def format_file_size(num_bytes):
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def clean_extracted_text(text):
    if not text:
        return ""
    # Remove control characters except newline and tab
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    cleaned_lines = []
    for line in text.split("\n"):
        cleaned_lines.append(re.sub(r"[ \t]+", " ", line).strip())

    # Collapse 3+ consecutive blank lines into a single blank line
    cleaned = "\n".join(cleaned_lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _extract_pdf(file_bytes):
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
    except Exception as exc:
        raise ValueError(f"Could not open PDF file. It may be corrupted. ({exc})") from exc

    if reader.is_encrypted:
        raise ValueError("This PDF is password-protected and cannot be read.")

    page_count = len(reader.pages)
    if page_count == 0:
        raise ValueError("The uploaded PDF has no pages.")

    pages = []
    for idx, page in enumerate(reader.pages, start=1):
        page_text = clean_extracted_text(page.extract_text() or "")
        if page_text:
            pages.append(f"[Page {idx}]\n{page_text}")

    if not pages:
        raise ValueError(
            "This PDF appears to be a scanned document without extractable text. "
            "OCR is not supported."
        )

    return "\n\n".join(pages), page_count


def _extract_docx(file_bytes):
    try:
        doc = Document(io.BytesIO(file_bytes))
    except Exception as exc:
        raise ValueError(f"Could not open Word document. It may be corrupted. ({exc})") from exc

    blocks = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            blocks.append(text)

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))

    cleaned = clean_extracted_text("\n\n".join(blocks))
    if not cleaned:
        raise ValueError("The uploaded Word document is empty.")
    return cleaned, None


def _extract_txt(file_bytes):
    text = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = file_bytes.decode(encoding)
            break
        except UnicodeDecodeError:
            continue

    if text is None:
        raise ValueError("Could not decode the text file.")

    cleaned = clean_extracted_text(text)
    if not cleaned:
        raise ValueError("The uploaded text file is empty.")
    return cleaned, None


def read_document(filename, file_bytes):
    if not filename:
        raise ValueError("No filename provided.")

    ext = os.path.splitext(filename)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '{ext or 'unknown'}'. "
            "Please upload a PDF, DOCX, or TXT file."
        )

    if not file_bytes:
        raise ValueError("The uploaded file is empty.")

    if ext == ".pdf":
        text, page_count = _extract_pdf(file_bytes)
    elif ext == ".docx":
        text, page_count = _extract_docx(file_bytes)
    else:
        text, page_count = _extract_txt(file_bytes)

    words = text.split()
    content_hash = hashlib.sha256(file_bytes).hexdigest()
    return {
        "filename": filename,
        "file_type": ext.lstrip(".").upper(),
        "file_size": format_file_size(len(file_bytes)),
        "file_size_bytes": len(file_bytes),
        "page_count": page_count,
        "word_count": len(words),
        "char_count": len(text),
        "content_hash": content_hash,
        "text": text,
    }

import hashlib
import io
import os
import re
import pypdfium2 as pdfium
from docx import Document
from PIL import Image
from pypdf import PdfReader
from ocr_engine import (
    analyze_image_with_vision,
    extract_text_ocr,
    should_use_vision,
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".tiff", ".tif", ".bmp"}
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"} | IMAGE_EXTENSIONS

# Minimum clean alphanumeric characters on a PDF page to treat it as digital text rather than scanned
MIN_DIGITAL_PAGE_CHARS = 8

# In-memory cache keyed by (content_hash, use_vision) to avoid repeating OCR on identical files
_EXTRACTION_CACHE = {}


def clear_extraction_cache():
    _EXTRACTION_CACHE.clear()


def format_file_size(num_bytes):
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def clean_extracted_text(text):
    if not text:
        return ""
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    cleaned_lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.split("\n")]
    cleaned = "\n".join(cleaned_lines)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def _format_ocr_and_vision(ocr_res, pil_img, use_vision=True):
    """Combine OCR text and selective vision interpretation while keeping them distinct."""
    ocr_text = clean_extracted_text(ocr_res.get("text", ""))
    vision_text = ""
    vision_used = False

    if use_vision and should_use_vision(ocr_res):
        vision_reply = clean_extracted_text(
            analyze_image_with_vision(pil_img, ocr_text=ocr_text)
        )
        if vision_reply and not (ocr_text and "no readable content is present" in vision_reply.lower()):
            vision_text = vision_reply
            vision_used = True

    parts = []
    if ocr_text:
        parts.append(ocr_text)
    if vision_text:
        parts.append(f"[Visual Interpretation]:\n{vision_text}")

    return "\n\n".join(parts), vision_used


def _extract_pdf(file_bytes, use_vision=True):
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
    direct_pages = 0
    ocr_pages = 0
    ocr_confs = []
    vision_pages = 0
    warnings = []
    pdf_doc = None

    try:
        for idx, page in enumerate(reader.pages, start=1):
            raw_page_text = clean_extracted_text(page.extract_text() or "")
            alnum_count = sum(c.isalnum() for c in raw_page_text)

            if alnum_count >= MIN_DIGITAL_PAGE_CHARS:
                pages.append(f"[Page {idx}]\n{raw_page_text}")
                direct_pages += 1
                continue

            # Scanned or image-only page: render just this page to save memory
            if pdf_doc is None:
                pdf_doc = pdfium.PdfDocument(file_bytes)

            pil_page = pdf_doc[idx - 1].render(scale=2.0).to_pil()
            try:
                ocr_res = extract_text_ocr(pil_page)
            except RuntimeError as exc:
                if raw_page_text:
                    pages.append(f"[Page {idx}]\n{raw_page_text}")
                    direct_pages += 1
                    warnings.append(f"Page {idx}: {exc}")
                    continue
                raise ValueError(str(exc)) from exc

            if ocr_res["is_blank"]:
                if raw_page_text:
                    pages.append(f"[Page {idx}]\n{raw_page_text}")
                    direct_pages += 1
                continue

            combined_page, used_vision = _format_ocr_and_vision(ocr_res, pil_page, use_vision=use_vision)
            if combined_page:
                tag = f"[Page {idx} (OCR{' + Vision' if used_vision else ''})]"
                pages.append(f"{tag}\n{combined_page}")
                ocr_pages += 1
                if ocr_res["confidence"] > 0:
                    ocr_confs.append(ocr_res["confidence"])
                if used_vision:
                    vision_pages += 1
    finally:
        if pdf_doc is not None:
            pdf_doc.close()

    if not pages:
        raise ValueError("The uploaded PDF contains no extractable text or readable content.")

    if direct_pages and ocr_pages:
        method = "Direct Text + OCR"
    elif ocr_pages:
        method = "OCR"
    else:
        method = "Direct Text"

    if vision_pages:
        method += " + Vision"

    avg_conf = round(sum(ocr_confs) / len(ocr_confs), 1) if ocr_confs else None
    if avg_conf is not None and avg_conf < 60.0:
        warnings.append(f"Low average OCR confidence ({avg_conf}%). Some scanned text may be inaccurate.")

    return {
        "text": "\n\n".join(pages),
        "page_count": page_count,
        "extraction_method": method,
        "direct_status": f"Extracted ({direct_pages}p)" if direct_pages else "None (scanned)",
        "ocr_status": f"Applied ({ocr_pages}p)" if ocr_pages else "Not needed",
        "ocr_confidence": avg_conf,
        "vision_status": f"Used ({vision_pages}p)" if vision_pages else ("Not needed" if use_vision else "Disabled"),
        "warnings": warnings,
    }


def _extract_docx(file_bytes, use_vision=True):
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

    # Inspect embedded images inside the Word package
    ocr_confs = []
    ocr_img_count = 0
    vision_img_count = 0
    warnings = []
    seen_parts = set()

    for rel in doc.part.rels.values():
        if "image" not in rel.reltype:
            continue
        part = rel.target_part
        part_name = os.path.basename(str(part.partname))
        if part_name in seen_parts:
            continue
        seen_parts.add(part_name)

        try:
            pil_img = Image.open(io.BytesIO(part.blob))
            ocr_res = extract_text_ocr(pil_img)
            if ocr_res["is_blank"]:
                continue
            combined_img, used_vision = _format_ocr_and_vision(ocr_res, pil_img, use_vision=use_vision)
            if combined_img:
                ocr_img_count += 1
                if ocr_res["confidence"] > 0:
                    ocr_confs.append(ocr_res["confidence"])
                if used_vision:
                    vision_img_count += 1
                blocks.append(f"[Embedded Image {ocr_img_count} ({part_name}) - OCR]\n{combined_img}")
        except Exception as exc:
            warnings.append(f"Embedded image '{part_name}' could not be OCR'd: {exc}")

    cleaned = clean_extracted_text("\n\n".join(blocks))
    if not cleaned:
        raise ValueError("The uploaded Word document is empty.")

    method = "Direct Text"
    if ocr_img_count:
        method = "Direct Text + OCR"
    if vision_img_count:
        method += " + Vision"

    avg_conf = round(sum(ocr_confs) / len(ocr_confs), 1) if ocr_confs else None
    return {
        "text": cleaned,
        "page_count": None,
        "extraction_method": method,
        "direct_status": "Extracted",
        "ocr_status": f"Applied ({ocr_img_count} image(s))" if ocr_img_count else "Not needed",
        "ocr_confidence": avg_conf,
        "vision_status": f"Used ({vision_img_count} image(s))" if vision_img_count else "Not needed",
        "warnings": warnings,
    }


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

    return {
        "text": cleaned,
        "page_count": None,
        "extraction_method": "Direct Text",
        "direct_status": "Extracted",
        "ocr_status": "Not applicable",
        "ocr_confidence": None,
        "vision_status": "Not applicable",
        "warnings": [],
    }


def _extract_image(file_bytes, use_vision=True):
    try:
        pil_img = Image.open(io.BytesIO(file_bytes))
        pil_img.load()
    except Exception as exc:
        raise ValueError(f"Could not open image file. It may be corrupted. ({exc})") from exc

    try:
        ocr_res = extract_text_ocr(pil_img)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc

    if ocr_res["is_blank"]:
        raise ValueError("The uploaded image is blank and contains no readable text.")

    combined, used_vision = _format_ocr_and_vision(ocr_res, pil_img, use_vision=use_vision)
    warnings = []
    conf = ocr_res.get("confidence", 0.0)

    if not combined:
        raise ValueError("No readable text or content could be extracted from this image.")

    if conf < 55.0:
        warnings.append(
            f"Low OCR confidence ({conf}%). Text may be blurry, rotated, or handwritten; review carefully."
        )

    method = "OCR + Vision" if used_vision else "OCR"
    return {
        "text": combined,
        "page_count": None,
        "extraction_method": method,
        "direct_status": "Not applicable",
        "ocr_status": f"Applied ({ocr_res.get('preprocessing_used', 'original')})",
        "ocr_confidence": conf,
        "vision_status": "Used" if used_vision else ("Not needed" if use_vision else "Disabled"),
        "warnings": warnings,
    }


def read_document(filename, file_bytes, use_vision=True):
    if not filename:
        raise ValueError("No filename provided.")

    ext = os.path.splitext(filename)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise ValueError(
            f"Unsupported file format '{ext or 'unknown'}'. "
            "Please upload a PDF, DOCX, TXT, or image (JPG, PNG, WEBP, TIFF, BMP) file."
        )

    if not file_bytes:
        raise ValueError("The uploaded file is empty.")

    content_hash = hashlib.sha256(file_bytes).hexdigest()
    cache_key = (content_hash, bool(use_vision))
    if cache_key in _EXTRACTION_CACHE:
        cached = dict(_EXTRACTION_CACHE[cache_key])
        cached["filename"] = filename
        return cached

    if ext == ".pdf":
        extracted = _extract_pdf(file_bytes, use_vision=use_vision)
    elif ext == ".docx":
        extracted = _extract_docx(file_bytes, use_vision=use_vision)
    elif ext == ".txt":
        extracted = _extract_txt(file_bytes)
    else:
        extracted = _extract_image(file_bytes, use_vision=use_vision)

    text = extracted["text"]
    result = {
        "filename": filename,
        "file_type": ext.lstrip(".").upper(),
        "file_size": format_file_size(len(file_bytes)),
        "file_size_bytes": len(file_bytes),
        "page_count": extracted["page_count"],
        "word_count": len(text.split()),
        "char_count": len(text),
        "content_hash": content_hash,
        "text": text,
        "extraction_method": extracted["extraction_method"],
        "direct_status": extracted["direct_status"],
        "ocr_status": extracted["ocr_status"],
        "ocr_confidence": extracted["ocr_confidence"],
        "vision_status": extracted["vision_status"],
        "warnings": extracted["warnings"],
    }
    _EXTRACTION_CACHE[cache_key] = dict(result)
    return result

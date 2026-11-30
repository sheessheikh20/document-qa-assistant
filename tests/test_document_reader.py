import io
import os
import sys
import pytest
from docx import Document
from fpdf import FPDF
from pypdf import PdfWriter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import app as flask_app
from assistant import (
    MAX_DOC_CHARS,
    build_combined_context,
    build_messages,
    check_ollama_status,
    validate_document_length,
)
from document_reader import clean_extracted_text, read_document


def _make_pdf_bytes(pages_text, encrypt_password=None):
    pdf = FPDF()
    pdf.set_font("Helvetica", size=11)
    for text in pages_text:
        pdf.add_page()
        if text:
            pdf.multi_cell(0, 7, text)
    raw = bytes(pdf.output())
    if encrypt_password:
        writer = PdfWriter(clone_from=io.BytesIO(raw))
        writer.encrypt(encrypt_password)
        buf = io.BytesIO()
        writer.write(buf)
        return buf.getvalue()
    return raw


def _make_docx_bytes(paragraphs):
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class TestDocumentReader:
    def test_reads_valid_pdf(self):
        pdf_bytes = _make_pdf_bytes(["Page one text.", "Page two text."])
        info = read_document("notes.pdf", pdf_bytes)
        assert info["filename"] == "notes.pdf"
        assert info["file_type"] == "PDF"
        assert info["page_count"] == 2
        assert "[Page 1]" in info["text"]
        assert "[Page 2]" in info["text"]
        assert info["word_count"] >= 6

    def test_reads_valid_docx(self):
        docx_bytes = _make_docx_bytes(["First paragraph.", "Second paragraph."])
        info = read_document("report.docx", docx_bytes)
        assert info["file_type"] == "DOCX"
        assert info["page_count"] is None
        assert "First paragraph." in info["text"]
        assert "Second paragraph." in info["text"]

    def test_reads_valid_txt(self):
        info = read_document("readme.txt", b"Hello world.\n\nSecond line.")
        assert info["file_type"] == "TXT"
        assert info["word_count"] == 4
        assert "Hello world." in info["text"]

    def test_rejects_empty_file(self):
        with pytest.raises(ValueError, match="empty"):
            read_document("empty.txt", b"")

    def test_rejects_whitespace_only_txt(self):
        with pytest.raises(ValueError, match="empty"):
            read_document("blank.txt", b"   \n\t  ")

    def test_rejects_unsupported_extension(self):
        with pytest.raises(ValueError, match="Unsupported"):
            read_document("image.png", b"fakebytes")

    def test_rejects_corrupted_pdf(self):
        with pytest.raises(ValueError, match="corrupted"):
            read_document("bad.pdf", b"not a real pdf")

    def test_rejects_corrupted_docx(self):
        with pytest.raises(ValueError, match="corrupted"):
            read_document("bad.docx", b"not a real docx")

    def test_rejects_scanned_pdf_without_text(self):
        scanned_pdf = _make_pdf_bytes([""])
        with pytest.raises(ValueError, match="OCR is not supported"):
            read_document("scanned.pdf", scanned_pdf)

    def test_rejects_password_protected_pdf(self):
        locked_pdf = _make_pdf_bytes(["Secret"], encrypt_password="pass")
        with pytest.raises(ValueError, match="password-protected"):
            read_document("locked.pdf", locked_pdf)

    def test_clean_extracted_text_preserves_paragraphs_and_removes_control_chars(self):
        raw = "Title\x00\x07\r\n\r\n\r\nParagraph   with   spaces.\nNext line."
        cleaned = clean_extracted_text(raw)
        assert "\x00" not in cleaned
        assert "Paragraph with spaces." in cleaned
        assert "\n\n\n" not in cleaned


class TestAssistantHelpers:
    def test_validate_document_length_accepts_normal_text(self):
        validate_document_length("Short document text.")

    def test_validate_document_length_rejects_oversized_text(self):
        with pytest.raises(ValueError, match="exceeds"):
            validate_document_length("a" * (MAX_DOC_CHARS + 1))

    def test_build_messages_wraps_document_and_history(self):
        msgs = build_messages(
            "Sample content",
            "Follow-up?",
            history=[
                {"role": "user", "content": "First Q"},
                {"role": "assistant", "content": "First A"},
            ],
        )
        assert msgs[0]["role"] == "system"
        assert "<<<DOCUMENT:" in msgs[1]["content"]
        assert msgs[-1]["content"] == "Follow-up?"

    def test_build_messages_supports_both_modes_and_rejects_invalid(self):
        doc_msgs = build_messages("Text", "Q", mode="document_only")
        enh_msgs = build_messages("Text", "Q", mode="enhanced")
        assert "strictly using" in doc_msgs[0]["content"]
        assert "Enhanced Explanation mode" in enh_msgs[0]["content"]
        with pytest.raises(ValueError, match="Unsupported answer mode"):
            build_messages("Text", "Q", mode="unknown_mode")

    def test_ollama_status_handles_unreachable_server(self):
        status = check_ollama_status(base_url="http://127.0.0.1:59999")
        assert status["connected"] is False
        assert status["model_available"] is False


class TestFlaskRoutes:
    def test_home_page_loads(self):
        client = flask_app.app.test_client()
        res = client.get("/")
        assert res.status_code == 200

    def test_upload_and_reject_empty_question(self):
        flask_app.DOCUMENT_STORE.clear()
        client = flask_app.app.test_client()
        res_up = client.post(
            "/api/upload",
            data={"files": [(io.BytesIO(b"Python is a programming language."), "test.txt")]},
            content_type="multipart/form-data",
        )
        assert res_up.status_code == 200
        doc_id = res_up.get_json()["documents"][0]["doc_id"]

        res_ask = client.post("/api/ask", json={"doc_ids": [doc_id], "question": "   "})
        assert res_ask.status_code == 400

    def test_multi_upload_mixed_formats_duplicate_and_bad_file(self):
        flask_app.DOCUMENT_STORE.clear()
        client = flask_app.app.test_client()
        pdf_bytes = _make_pdf_bytes(["PDF content here."])
        docx_bytes = _make_docx_bytes(["DOCX content here."])

        res = client.post(
            "/api/upload",
            data={
                "files": [
                    (io.BytesIO(pdf_bytes), "notes.pdf"),
                    (io.BytesIO(docx_bytes), "lecture.docx"),
                    (io.BytesIO(b"Plain text notes."), "extra.txt"),
                    (io.BytesIO(b"Plain text notes."), "duplicate_extra.txt"),
                    (io.BytesIO(b""), "empty.txt"),
                ]
            },
            content_type="multipart/form-data",
        )
        assert res.status_code == 200
        data = res.get_json()
        assert len(data["added"]) == 3
        assert len(data["skipped"]) == 1
        assert len(data["errors"]) == 1
        assert data["total_docs"] == 3

        first_id = data["documents"][0]["doc_id"]
        prev = client.get(f"/api/documents/{first_id}/preview")
        assert prev.status_code == 200
        assert "PDF content here." in prev.get_json()["text"]

        rem = client.delete(f"/api/documents/{first_id}")
        assert rem.status_code == 200
        assert rem.get_json()["total_docs"] == 2

    def test_combined_context_preserves_filenames_and_rejects_oversized(self):
        docs = [
            {"filename": "a.txt", "text": "Alpha info."},
            {"filename": "b.txt", "text": "Beta info."},
        ]
        combined = build_combined_context(docs)
        assert "<<<DOCUMENT: a.txt>>>" in combined
        assert "<<<DOCUMENT: b.txt>>>" in combined

        oversized = [{"filename": "big.txt", "text": "x" * (MAX_DOC_CHARS + 1)}]
        with pytest.raises(ValueError, match="exceeds"):
            build_messages(oversized, "Question?")

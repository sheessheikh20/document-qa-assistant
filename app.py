import uuid
from flask import Flask, jsonify, render_template, request
from assistant import (
    DEFAULT_MODEL,
    MAX_DOC_CHARS,
    ask_documents,
    check_ollama_status,
)
from document_reader import read_document
from ocr_engine import is_tesseract_available

app = Flask(__name__)

# In-memory store for the active session's uploaded documents (not saved to disk)
DOCUMENT_STORE = {}

SUGGESTED_QUESTIONS = [
    "What are the main topics covered across the selected documents?",
    "Summarize the key points from each document.",
    "Compare the concepts or viewpoints across the documents.",
    "Are there any contradictions or differences between the documents?",
]


def _serialize_doc_meta(doc_id, doc):
    return {
        "doc_id": doc_id,
        "filename": doc["filename"],
        "file_type": doc["file_type"],
        "file_size": doc["file_size"],
        "page_count": doc["page_count"],
        "word_count": doc["word_count"],
        "char_count": doc["char_count"],
        "status": "Ready",
        "extraction_method": doc.get("extraction_method", "Direct Text"),
        "direct_status": doc.get("direct_status", "Extracted"),
        "ocr_status": doc.get("ocr_status", "Not needed"),
        "ocr_confidence": doc.get("ocr_confidence"),
        "vision_status": doc.get("vision_status", "Not needed"),
        "warnings": doc.get("warnings", []),
    }


def _store_snapshot():
    docs = [_serialize_doc_meta(did, d) for did, d in DOCUMENT_STORE.items()]
    return {
        "documents": docs,
        "total_docs": len(docs),
        "total_words": sum(d["word_count"] for d in docs),
        "total_chars": sum(d["char_count"] for d in docs),
        "max_chars": MAX_DOC_CHARS,
        "suggestions": SUGGESTED_QUESTIONS,
    }


@app.route("/")
def index():
    return render_template("index.html", model_name=DEFAULT_MODEL, max_chars=MAX_DOC_CHARS)


@app.route("/api/status", methods=["GET"])
def status():
    info = check_ollama_status()
    info["tesseract_available"] = is_tesseract_available()
    info["vision_supported"] = bool(info.get("connected") and info.get("model_available"))
    return jsonify(info)


@app.route("/api/documents", methods=["GET"])
def list_documents():
    return jsonify(_store_snapshot())


@app.route("/api/documents/<doc_id>/preview", methods=["GET"])
def preview_document(doc_id):
    doc = DOCUMENT_STORE.get(doc_id)
    if not doc:
        return jsonify({"error": "Document not found."}), 404
    return jsonify({
        "doc_id": doc_id,
        "filename": doc["filename"],
        "text": doc["text"],
    })


@app.route("/api/documents/<doc_id>", methods=["DELETE"])
def remove_document(doc_id):
    if doc_id not in DOCUMENT_STORE:
        return jsonify({"error": "Document not found."}), 404
    DOCUMENT_STORE.pop(doc_id)
    return jsonify(_store_snapshot())


@app.route("/api/upload", methods=["POST"])
def upload_documents():
    files = request.files.getlist("files") or request.files.getlist("file")
    if not files or all(not f.filename for f in files):
        return jsonify({"error": "Please select at least one file to upload."}), 400

    existing_hashes = {
        d["content_hash"]: d["filename"] for d in DOCUMENT_STORE.values()
    }

    added = []
    skipped = []
    errors = []

    for uploaded in files:
        if not uploaded or not uploaded.filename:
            continue
        try:
            file_bytes = uploaded.read()
            doc_info = read_document(uploaded.filename, file_bytes)
        except ValueError as exc:
            errors.append({"filename": uploaded.filename, "error": str(exc)})
            continue

        content_hash = doc_info["content_hash"]
        if content_hash in existing_hashes:
            skipped.append({
                "filename": uploaded.filename,
                "reason": f"Duplicate of '{existing_hashes[content_hash]}'",
            })
            continue

        doc_id = str(uuid.uuid4())
        DOCUMENT_STORE[doc_id] = doc_info
        existing_hashes[content_hash] = doc_info["filename"]
        added.append(_serialize_doc_meta(doc_id, doc_info))

    status_code = 200 if (added or skipped or DOCUMENT_STORE) else 400
    if not added and not skipped and errors and not DOCUMENT_STORE:
        status_code = 400

    payload = _store_snapshot()
    payload.update({
        "added": added,
        "skipped": skipped,
        "errors": errors,
    })
    return jsonify(payload), status_code


def _resolve_selected_docs(data):
    doc_ids = data.get("doc_ids")
    if doc_ids is None and data.get("doc_id"):
        doc_ids = [data.get("doc_id")]

    if not doc_ids:
        return list(DOCUMENT_STORE.values())

    selected = []
    for did in doc_ids:
        if did in DOCUMENT_STORE:
            selected.append(DOCUMENT_STORE[did])
    return selected


@app.route("/api/ask", methods=["POST"])
def ask():
    data = request.get_json(silent=True) or {}
    question = (data.get("question") or "").strip()
    history = data.get("history") or []
    mode = (data.get("mode") or "document_only").strip()

    if not DOCUMENT_STORE:
        return jsonify({"error": "Please upload at least one document first."}), 400

    selected_docs = _resolve_selected_docs(data)
    if not selected_docs:
        return jsonify({"error": "Please select at least one document."}), 400

    if not question:
        return jsonify({"error": "Please enter a question."}), 400

    try:
        answer = ask_documents(selected_docs, question, history=history, mode=mode)
        return jsonify({
            "answer": answer,
            "sources": [d["filename"] for d in selected_docs],
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except (ConnectionError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 503


@app.route("/api/summarize", methods=["POST"])
def summarize():
    data = request.get_json(silent=True) or {}
    mode = (data.get("mode") or "document_only").strip()

    if not DOCUMENT_STORE:
        return jsonify({"error": "Please upload at least one document first."}), 400

    selected_docs = _resolve_selected_docs(data)
    if not selected_docs:
        return jsonify({"error": "Please select at least one document."}), 400

    if len(selected_docs) == 1:
        prompt = f"Summarize '{selected_docs[0]['filename']}' clearly and concisely, citing page numbers if present."
    else:
        prompt = (
            "Provide a clear, structured summary covering each selected document and how their "
            "key points relate, citing source filenames and page numbers where available."
        )

    try:
        summary = ask_documents(selected_docs, prompt, history=[], mode=mode)
        return jsonify({
            "answer": summary,
            "sources": [d["filename"] for d in selected_docs],
        })
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except (ConnectionError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 503


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)

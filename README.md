# Document Q&A Assistant

## Project Overview

A local Document Q&A Assistant built with Python, Flask, and Ollama. Users can upload one or more PDF, Word (DOCX), or plain text (TXT) files, preview extracted text, summarize selected files, and ask questions answered using a local `qwen3.5:4b` model.

## Features

- Supports uploading multiple PDF, DOCX, and TXT files simultaneously (and adding or removing individual files anytime)
- Detects duplicate uploads by file content and isolates errors on corrupted, empty, unsupported, scanned, or password-protected files
- Displays per-document metadata (filename, type, size, page count, word count, status) plus total document and word counts
- Individual document text preview with PDF `[Page N]` markers
- Document scope selector: **All Documents** (default) or **Selected Documents**
- Two answer generation modes: **Document Only** (default) and **Enhanced Explanation**
- Multi-document Q&A, comparisons, conflict detection, individual/combined summaries, and follow-up conversation history
- Runs completely locally with no external APIs or permanent document storage

## Technologies Used

- Python 3
- Flask, HTML, Bootstrap 5, Vanilla CSS, and JavaScript (web interface)
- `pypdf` for PDF text extraction
- `python-docx` for Word document extraction
- Requests for Ollama HTTP API communication
- Ollama running `qwen3.5:4b` locally
- pytest for automated tests

## Prerequisites

1. **Python 3.10+**
2. **Ollama** installed and running locally (`http://localhost:11434`)
3. **`qwen3.5:4b`** pulled in Ollama

## Ollama Installation & Model Setup

1. Download and install Ollama from [ollama.com/download](https://ollama.com/download).
2. Pull the model if it is not already installed:

```powershell
ollama pull qwen3.5:4b
```

3. Verify Ollama has the model:

```powershell
ollama list
```

## Installation

1. Open a terminal and navigate to the project directory:

```powershell
cd document-qa-assistant
```

2. Create and activate a virtual environment:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

3. Install the Python dependencies:

```powershell
pip install -r requirements.txt
```

## How to Run

Make sure Ollama is running, then start the Flask application:

```powershell
python app.py
```

Open your browser at `http://127.0.0.1:5000`.

To run the unit tests:

```powershell
pytest tests/ -v
```

## Project Architecture

```text
document-qa-assistant/
├── app.py                     # Flask web server and JSON API
├── document_reader.py         # PDF, DOCX, and TXT extraction and preprocessing
├── assistant.py               # Ollama API client, context checks, and prompt construction
├── requirements.txt
├── README.md
├── .gitignore
├── templates/
│   └── index.html             # Bootstrap 5 web interface
├── static/
│   ├── app.js                 # Frontend upload, preview, and chat logic
│   └── style.css              # Clean light-theme styling
├── samples/
│   └── sample_document.pdf    # Sample PDF for testing
└── tests/
    └── test_document_reader.py
```

## How Document Extraction Works

1. **PDF:** `pypdf` opens the file in memory, checks for encryption and empty pages, extracts text page-by-page with `[Page N]` markers, and flags scanned PDFs where no text can be extracted.
2. **DOCX:** `python-docx` extracts non-empty paragraphs and table rows.
3. **TXT:** Decodes text using UTF-8 (with Latin-1 fallback).
4. **Preprocessing:** Removes invalid control characters, normalizes line endings, and collapses extra spaces while keeping paragraph structure and punctuation intact.

## How Answer Generation Works

1. `assistant.py` checks that Ollama is reachable and `qwen3.5:4b` is available.
2. If the selected documents fit within `50,000` characters, the full text is sent directly; for larger documents (such as long research papers), the most relevant pages or sections are selected automatically to fit the context window.
3. It sends a system prompt, the wrapped document text, recent conversation turns, and the user's question to `http://localhost:11434/api/chat` (`think: false`, `temperature: 0.2`), instructing the model to answer only from the document and state when information is not available.

## Supported File Formats

- `.pdf` (text-based PDFs)
- `.docx` (Microsoft Word)
- `.txt` (plain text)

## Project Limitations

- OCR is not supported for scanned image-only PDFs.
- Documents larger than 50,000 characters use keyword-based page/section selection rather than full semantic vector search.
- Response speed depends on local CPU/GPU hardware.

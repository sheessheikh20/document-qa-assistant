# Document Q&A Assistant

## Project Overview

A local Document Q&A Assistant built with Python, Flask, and Ollama. Users can upload one or more PDF, Word (DOCX), or plain text (TXT) files, preview extracted text, summarize selected files, and ask questions answered using a local `qwen3.5:4b` model.

## Features

- Supports uploading multiple PDF (digital, scanned, or mixed), DOCX (including embedded images), TXT, and image files (JPG, JPEG, PNG, WEBP, TIFF, BMP) simultaneously
- Automatically selects direct text extraction for digital pages and Tesseract OCR for scanned pages or images, avoiding duplicate extraction
- Applies adaptive image preprocessing (orientation correction, deskewing, grayscale contrast enhancement, and adaptive thresholding) only when it improves OCR quality
- Uses `qwen3.5:4b` vision capabilities selectively for diagrams, flowcharts, tables, or low-confidence OCR images, keeping visual interpretations clearly labeled
- Caches extraction results by file hash so identical files are not re-processed repeatedly
- Displays per-document metadata (type, size, page count, word count, extraction method, direct/OCR/vision status, OCR confidence, and warnings)
- Individual document text preview with `[Page N]` and `[Page N (OCR)]` markers
- Document scope selector: **All Documents** (default) or **Selected Documents**
- Two answer generation modes: **Document Only** (default) and **Enhanced Explanation**
- Multi-document Q&A, comparisons, conflict detection, individual/combined summaries, and follow-up conversation history
- Runs completely locally with no external APIs or permanent document storage

## Technologies Used

- Python 3
- Flask, HTML, Bootstrap 5, Vanilla CSS, and JavaScript (web interface)
- `pypdf` for digital PDF text extraction
- `pypdfium2` for rendering scanned PDF pages on demand
- `pytesseract` + Tesseract OCR for optical character recognition
- `opencv-python-headless` and `Pillow` for image preprocessing
- `python-docx` for Word document and embedded image extraction
- Requests for Ollama HTTP API communication
- Ollama running `qwen3.5:4b` locally (text + vision)
- pytest for automated tests

## Prerequisites

1. **Python 3.10+** (tested on Python 3.12)
2. **Ollama** installed and running locally (`http://localhost:11434`)
3. **`qwen3.5:4b`** pulled in Ollama (`ollama pull qwen3.5:4b`)
4. **Tesseract OCR** (required for scanned PDFs, images, and embedded Word images):
   - Windows: `winget install -e --id UB-Mannheim.TesseractOCR` (or install to `%LOCALAPPDATA%\Programs\Tesseract-OCR` / `C:\Program Files\Tesseract-OCR`)
   - macOS: `brew install tesseract`
   - Ubuntu/Debian: `sudo apt install tesseract-ocr`
5. Internet access on page load for the Bootstrap 5.3.3 CSS/JS CDN (`cdn.jsdelivr.net`)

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
├── document_reader.py         # PDF, DOCX, TXT, and image extraction + caching
├── ocr_engine.py              # Tesseract OCR, OpenCV preprocessing, and selective vision
├── assistant.py               # Ollama API client, context selection, and prompt construction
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

1. **PDF:** `pypdf` extracts digital text page-by-page (`[Page N]`). Any page without sufficient extractable text is rendered via `pypdfium2` and processed with Tesseract OCR (`[Page N (OCR)]`).
2. **DOCX:** `python-docx` extracts non-empty paragraphs, table rows, and runs OCR on embedded images.
3. **Images:** Supports JPG, JPEG, PNG, WEBP, TIFF, and BMP with orientation correction, deskewing, contrast enhancement, and adaptive thresholding when needed.
4. **Selective Vision:** Uses `qwen3.5:4b` vision capabilities selectively for diagrams, flowcharts, tables, or low-confidence OCR pages, keeping `[Visual Interpretation]` separate from OCR text.

## How Answer Generation Works

1. `assistant.py` checks that Ollama is reachable and `qwen3.5:4b` is available.
2. If the selected documents fit within `50,000` characters, the full text is sent directly; for larger documents (such as long research papers), the most relevant pages or sections are selected automatically to fit the context window.
3. It sends a system prompt, the wrapped document text, recent conversation turns, and the user's question to `http://localhost:11434/api/chat` (`think: false`, `temperature: 0.2`), instructing the model to answer only from the document and state when information is not available.

## Supported File Formats

- `.pdf` (digital, scanned, or mixed PDFs)
- `.docx` (Microsoft Word, including embedded images)
- `.txt` (plain text)
- `.jpg`, `.jpeg`, `.png`, `.webp`, `.tiff`, `.bmp` (images, screenshots, scanned pages)

## Project Limitations

- Poor-quality handwriting or blurry photographs may still produce inaccurate OCR results.
- Complex mathematical equations may require vision-based interpretation, and complicated tables may lose exact column alignment.
- Documents larger than 50,000 characters use keyword-based page/section selection rather than full semantic vector search.
- Response speed depends on local CPU/GPU hardware.

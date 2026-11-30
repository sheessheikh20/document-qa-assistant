import base64
import io
import os
import re
import shutil
import cv2
import numpy as np
import pytesseract
import requests
from PIL import Image, ImageOps

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3.5:4b")
VISION_TIMEOUT = 90
MAX_OCR_DIM = 2400
MIN_OCR_WIDTH = 900
MAX_VISION_DIM = 1400


def find_tesseract_cmd():
    """Locate the Tesseract executable on Windows/Linux and configure pytesseract."""
    candidates = [
        os.environ.get("TESSERACT_CMD", ""),
        shutil.which("tesseract") or "",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            pytesseract.pytesseract.tesseract_cmd = path
            return path
    return None


def is_tesseract_available():
    return find_tesseract_cmd() is not None


def _pil_to_bgr(pil_img):
    rgb = ImageOps.exif_transpose(pil_img).convert("RGB")
    return cv2.cvtColor(np.array(rgb), cv2.COLOR_RGB2BGR)


def _resize_for_ocr(bgr_img):
    h, w = bgr_img.shape[:2]
    max_side = max(h, w)
    if max_side > MAX_OCR_DIM:
        scale = MAX_OCR_DIM / max_side
        return cv2.resize(bgr_img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    if w < MIN_OCR_WIDTH and w > 0:
        scale = min(2.5, MIN_OCR_WIDTH / w)
        return cv2.resize(bgr_img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
    return bgr_img


def _correct_orientation(bgr_img):
    """Detect 90/180/270-degree page rotation via Tesseract OSD when possible."""
    h, w = bgr_img.shape[:2]
    if h < 150 or w < 150:
        return bgr_img
    try:
        osd = pytesseract.image_to_osd(bgr_img, output_type=pytesseract.Output.DICT)
        rotate = int(osd.get("rotate", 0))
        if rotate == 90:
            return cv2.rotate(bgr_img, cv2.ROTATE_90_CLOCKWISE)
        if rotate == 180:
            return cv2.rotate(bgr_img, cv2.ROTATE_180)
        if rotate == 270:
            return cv2.rotate(bgr_img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    except Exception:
        pass
    return bgr_img


def _deskew_image(gray_img):
    """Correct small skew angles (0.5 to 15 degrees) without distorting straight pages."""
    try:
        inverted = cv2.bitwise_not(gray_img)
        _, thresh = cv2.threshold(inverted, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        coords = np.column_stack(np.where(thresh > 0))
        if len(coords) < 100:
            return gray_img
        angle = cv2.minAreaRect(coords)[-1]
        if angle < -45:
            angle = -(90 + angle)
        else:
            angle = -angle
        if abs(angle) < 0.5 or abs(angle) > 15.0:
            return gray_img
        h, w = gray_img.shape[:2]
        center = (w // 2, h // 2)
        matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
        return cv2.warpAffine(
            gray_img, matrix, (w, h),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )
    except Exception:
        return gray_img


def _run_tesseract_with_confidence(img):
    """Run Tesseract and return (text, mean_confidence, word_count)."""
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    words = []
    confs = []
    for txt, conf in zip(data.get("text", []), data.get("conf", [])):
        cleaned = (txt or "").strip()
        try:
            conf_val = float(conf)
        except (TypeError, ValueError):
            conf_val = -1.0
        if cleaned and conf_val >= 0:
            words.append(cleaned)
            confs.append(conf_val)

    full_text = pytesseract.image_to_string(img).strip()
    mean_conf = round(sum(confs) / len(confs), 1) if confs else 0.0
    return full_text, mean_conf, len(words)


def _is_blank_image(bgr_img):
    gray = cv2.cvtColor(bgr_img, cv2.COLOR_BGR2GRAY)
    return float(np.std(gray)) < 3.0


def extract_text_ocr(pil_img):
    """
    Run Tesseract OCR on a PIL image with adaptive preprocessing.

    Returns a dict with:
      text, confidence, word_count, is_blank, preprocessing_used
    """
    if not find_tesseract_cmd():
        raise RuntimeError(
            "Tesseract OCR executable was not found. Install Tesseract OCR to process scanned files or images."
        )

    bgr = _pil_to_bgr(pil_img)
    if _is_blank_image(bgr):
        return {
            "text": "",
            "confidence": 0.0,
            "word_count": 0,
            "is_blank": True,
            "preprocessing_used": "none",
        }

    bgr = _resize_for_ocr(bgr)
    bgr = _correct_orientation(bgr)

    # Candidate 1: orientation-corrected original
    best_text, best_conf, best_words = _run_tesseract_with_confidence(bgr)
    best_variant = "original"

    # Candidate 2: grayscale + CLAHE contrast + light denoise + deskew
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    gray = _deskew_image(gray)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    enhanced = clahe.apply(gray)
    denoised = cv2.bilateralFilter(enhanced, 5, 50, 50)
    t2, c2, w2 = _run_tesseract_with_confidence(denoised)

    # Prefer preprocessed only if it improves confidence or extracts meaningfully more words
    if (w2 > best_words + 2 and c2 >= best_conf - 5) or (c2 > best_conf + 4 and w2 >= max(1, best_words - 1)):
        best_text, best_conf, best_words = t2, c2, w2
        best_variant = "grayscale_contrast"

    # Candidate 3: adaptive threshold (helpful for uneven lighting / photos)
    if best_conf < 75 or best_words < 10:
        adaptive = cv2.adaptiveThreshold(
            denoised, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 11
        )
        t3, c3, w3 = _run_tesseract_with_confidence(adaptive)
        if (w3 > best_words + 2 and c3 >= best_conf - 5) or (c3 > best_conf + 4 and w3 >= max(1, best_words - 1)):
            best_text, best_conf, best_words = t3, c3, w3
            best_variant = "adaptive_threshold"

    return {
        "text": best_text,
        "confidence": best_conf,
        "word_count": best_words,
        "is_blank": False,
        "preprocessing_used": best_variant,
    }


def _encode_image_for_vision(pil_img):
    rgb = ImageOps.exif_transpose(pil_img).convert("RGB")
    w, h = rgb.size
    if max(w, h) > MAX_VISION_DIM:
        scale = MAX_VISION_DIM / max(w, h)
        rgb = rgb.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    rgb.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def analyze_image_with_vision(pil_img, ocr_text="", model_name=DEFAULT_MODEL, base_url=OLLAMA_URL):
    """
    Use local Ollama vision model selectively for diagrams, equations, tables,
    handwritten notes, or images with poor OCR results.
    """
    b64 = _encode_image_for_vision(pil_img)
    prompt = (
        "Inspect this image carefully. Transcribe any handwritten or unclear text, "
        "mathematical equations, table values, chart/graph data, or diagram labels you see. "
        "Be factual and concise. If the image has no readable text or meaningful content, "
        "state clearly that no readable content is present."
    )
    if ocr_text.strip():
        prompt += f"\n\nPartial OCR already captured:\n{ocr_text[:1000]}"

    payload = {
        "model": model_name,
        "messages": [{"role": "user", "content": prompt, "images": [b64]}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.1, "num_ctx": 4096},
    }
    try:
        res = requests.post(f"{base_url}/api/chat", json=payload, timeout=VISION_TIMEOUT)
        res.raise_for_status()
        reply = res.json().get("message", {}).get("content", "").strip()
        return reply
    except requests.exceptions.RequestException:
        return ""


def should_use_vision(ocr_result):
    """Decide selectively whether an image needs vision-model assistance."""
    if ocr_result.get("is_blank"):
        return False
    conf = ocr_result.get("confidence", 0.0)
    words = ocr_result.get("word_count", 0)
    text = ocr_result.get("text", "")
    # Trigger vision when OCR confidence is low, very few words were found,
    # or text looks fragmented (e.g., diagrams, math symbols, handwriting).
    if words < 8 or conf < 55.0:
        return True
    alnum_ratio = sum(c.isalnum() for c in text) / max(1, len(text))
    if alnum_ratio < 0.45:
        return True
    return False


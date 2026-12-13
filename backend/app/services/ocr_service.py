import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

import cv2
import numpy as np
import pytesseract
from PIL import Image

from .document_service import upright_pil_image
from .extraction_service import DEFAULT_FIELDS, extract_configured_fields, legacy_field_map


OCR_ENGINES = {"tesseract"}
MAX_OCR_IMAGE_PIXELS = 40_000_000
MAX_OCR_IMAGE_SIDE = 3000


class OCRProcessingError(ValueError):
    pass


@dataclass(frozen=True)
class OCRTextResult:
    raw_text: str
    engine: str
    warnings: list[str]
    page_count: int
    confidence: float | None = None


def _read_image(path: Path) -> np.ndarray:
    try:
        with Image.open(path) as image:
            if image.width * image.height > MAX_OCR_IMAGE_PIXELS:
                raise OCRProcessingError(
                    f"Image exceeds the maximum OCR size of {MAX_OCR_IMAGE_PIXELS:,} pixels"
                )
        return np.asarray(upright_pil_image(path))
    except OCRProcessingError:
        raise
    except (OSError, Image.DecompressionBombError) as exc:
        raise OCRProcessingError("The uploaded image is unreadable") from exc


def preprocess_image(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        gray = image
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape[:2]
    if width < 900:
        scale = min(
            2.0,
            900.0 / max(1, width),
            MAX_OCR_IMAGE_SIDE / max(1, height, width),
        )
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.bilateralFilter(gray, 7, 50, 50)
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _prepare_natural_rgb(image: np.ndarray) -> np.ndarray:
    rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB) if image.ndim == 2 else image
    height, width = rgb.shape[:2]
    longest_side = max(height, width)
    if longest_side > MAX_OCR_IMAGE_SIDE:
        scale = MAX_OCR_IMAGE_SIDE / longest_side
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        height, width = rgb.shape[:2]
    if min(height, width) < 600:
        scale = min(
            2.0,
            800.0 / max(1, min(height, width)),
            MAX_OCR_IMAGE_SIDE / max(1, height, width),
        )
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return rgb


def is_usable_ocr_text(text: str) -> bool:
    return any(character.isalnum() for character in text)


def _open_pdf_document(path: Path):
    try:
        import pymupdf as fitz
    except ImportError as exc:
        raise OCRProcessingError("PDF OCR is unavailable because PyMuPDF is not installed") from exc

    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        raise OCRProcessingError(f"Unable to open PDF file: {exc}") from exc

    if getattr(doc, "needs_pass", False) or getattr(doc, "is_encrypted", False):
        doc.close()
        raise OCRProcessingError("Password-protected or encrypted PDF files are not supported")
    if doc.page_count < 1:
        doc.close()
        raise OCRProcessingError("The PDF contains no readable pages")
    return fitz, doc


def _document_pages(
    path: Path,
    on_page_error: Callable[[int, str], None] | None = None,
    rendered_page_numbers: list[int] | None = None,
) -> tuple[Iterator[np.ndarray], bool, int]:
    suffix = path.suffix.lower()
    if suffix != ".pdf":
        if suffix not in {".jpg", ".jpeg", ".png", ".webp"}:
            raise OCRProcessingError("Unsupported document format")
        if rendered_page_numbers is not None:
            rendered_page_numbers.append(1)
        return iter([_read_image(path)]), False, 1

    fitz, doc = _open_pdf_document(path)
    page_count = doc.page_count
    zoom = 200.0 / 72.0
    matrix = fitz.Matrix(zoom, zoom)

    def render_pages() -> Iterator[np.ndarray]:
        try:
            for page_index in range(page_count):
                page_number = page_index + 1
                try:
                    page = doc.load_page(page_index)
                    pix = page.get_pixmap(matrix=matrix, colorspace=fitz.csRGB, alpha=False)
                    if pix.width <= 0 or pix.height <= 0 or not pix.samples:
                        raise ValueError("empty pixmap")
                    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                        pix.height, pix.width, pix.n
                    ).copy()
                    pix = None
                except Exception as exc:
                    message = f"Unable to render PDF page {page_number}: {exc}"
                    if on_page_error is None:
                        raise OCRProcessingError(message) from exc
                    on_page_error(page_number, message)
                    continue
                if rendered_page_numbers is not None:
                    rendered_page_numbers.append(page_number)
                yield image
        finally:
            doc.close()

    return render_pages(), True, page_count


def _configure_tesseract() -> None:
    configured = os.getenv("TESSERACT_CMD")
    if configured:
        pytesseract.pytesseract.tesseract_cmd = configured
        return
    standard_location = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if standard_location.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(standard_location)


def _tesseract_candidate(
    image: np.ndarray,
    language: str,
) -> tuple[str, float | None]:
    data = pytesseract.image_to_data(
        image,
        lang=language,
        config="--psm 6",
        output_type=pytesseract.Output.DICT,
    )
    line_words: dict[tuple[int, int, int, int], list[str]] = {}
    confidences = []
    for index, value in enumerate(data.get("text", [])):
        word = str(value).strip()
        if not word:
            continue
        line_key = tuple(
            int(data.get(key, [0] * len(data["text"]))[index])
            for key in ("page_num", "block_num", "par_num", "line_num")
        )
        line_words.setdefault(line_key, []).append(word)
        try:
            confidence = float(data.get("conf", [])[index])
        except (IndexError, TypeError, ValueError):
            continue
        if confidence >= 0:
            confidences.append(confidence)
    text = "\n".join(" ".join(words) for words in line_words.values())
    confidence = sum(confidences) / len(confidences) if confidences else None
    return text, confidence


def _tesseract_text(
    image: np.ndarray,
    language: str,
) -> tuple[str, list[str], float | None]:
    _configure_tesseract()
    languages = pytesseract.get_languages(config="")
    requested = ("eng", "kan") if language in {"kan", "eng+kan"} else (language,)
    available = [item for item in requested if item in languages]
    if not available:
        raise OCRProcessingError(f"Tesseract language data is unavailable for {language}")
    missing = [item for item in requested if item not in available]
    warnings = [f"Tesseract language data is missing: {', '.join(missing)}"] if missing else []
    lang_arg = "+".join(available)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if image.ndim != 2 else image
    height, width = gray.shape[:2]
    longest_side = max(height, width)
    if longest_side > MAX_OCR_IMAGE_SIDE:
        scale = MAX_OCR_IMAGE_SIDE / longest_side
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)

    candidates = [gray, preprocess_image(gray)]
    recognized = []
    for candidate in candidates:
        text, confidence = _tesseract_candidate(candidate, lang_arg)
        recognized.append((text, confidence))
    text, confidence = max(
        recognized,
        key=lambda result: (
            result[1] is not None,
            result[1] if result[1] is not None else -1.0,
            is_usable_ocr_text(result[0]),
            len(result[0]),
        ),
    )
    return text, warnings, confidence


def _run_page(
    image: np.ndarray,
    engine: str,
    language: str,
    allow_fallback: bool = True,
) -> tuple[str, str, list[str], float | None]:
    del allow_fallback
    warnings: list[str] = []
    try:
        text, engine_warnings, confidence = _tesseract_text(image, language)
        warnings.extend(engine_warnings)
        text = text.strip()
    except Exception as exc:
        warnings.append(f"{engine} OCR failed: {exc}")
        return "", engine, warnings, None
    if is_usable_ocr_text(text):
        return text, "tesseract", warnings, confidence
    warnings.append("tesseract OCR returned no readable text.")
    return "", engine, warnings, None


def extract_document_text(
    path: Path,
    engine: str = "tesseract",
    language: str = "eng+kan",
    allow_fallback: bool = True,
) -> OCRTextResult:
    if engine not in OCR_ENGINES:
        raise OCRProcessingError(f"Unsupported OCR engine: {engine}")
    if language not in {"eng", "kan", "eng+kan"}:
        raise OCRProcessingError(f"Unsupported OCR language: {language}")
    page_texts = []
    used_engines = []
    warnings = []
    rendered_page_numbers: list[int] = []
    confidences = []

    def record_page_error(page_number: int, message: str) -> None:
        warnings.append(message)
        page_texts.append(f"--- Page {page_number} ---\n[Page could not be rendered]")

    pages, is_pdf, page_count = _document_pages(
        path,
        on_page_error=record_page_error,
        rendered_page_numbers=rendered_page_numbers,
    )
    for page, page_number in zip(pages, rendered_page_numbers):
        page_result = (
            _run_page(page, engine, language)
            if allow_fallback
            else _run_page(page, engine, language, allow_fallback=False)
        )
        if len(page_result) == 4:
            text, used_engine, page_warnings, confidence = page_result
        else:
            text, used_engine, page_warnings = page_result
            confidence = None
        if text:
            used_engines.append(used_engine)
        if confidence is not None:
            confidences.append(confidence)
        if is_pdf:
            page_texts.append(f"--- Page {page_number} ---\n{text}")
        else:
            page_texts.append(text)
        warnings.extend(page_warnings)
    selected_engines = list(dict.fromkeys(used_engines))
    engine_used = "+".join(selected_engines) if selected_engines else engine
    return OCRTextResult(
        raw_text="\n\n".join(page_texts),
        engine=engine_used,
        warnings=list(dict.fromkeys(warnings)),
        page_count=page_count,
        confidence=sum(confidences) / len(confidences) if confidences else None,
    )


def extract_local_fallback(
    path: Path,
    language: str,
    handwritten: bool = False,
) -> OCRTextResult:
    del handwritten
    return extract_document_text(path, "tesseract", language)


def extract_receipt_text(path: Path) -> str:
    return extract_document_text(path).raw_text


def extract_fields(text: str) -> dict[str, dict[str, str | None]]:
    fields = extract_configured_fields(text, DEFAULT_FIELDS)
    return legacy_field_map(fields)


def extract_amount_box_value(path: Path) -> str | None:
    """Detect rectangular amount boxes on upright receipt images and OCR handwritten digits."""
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"} or not path.is_file():
        return None
    try:
        image = _read_image(path)
    except OCRProcessingError:
        return None

    height, width = image.shape[:2]
    if height < 80 or width < 80:
        return None

    _configure_tesseract()
    lower_y = int(height * 0.55)
    roi = image[lower_y:, :]
    gray = cv2.cvtColor(roi, cv2.COLOR_RGB2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 40, 140)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    candidates: list[np.ndarray] = []
    for cnt in contours:
        x, y, w, h = cv2.boundingRect(cnt)
        if w < width * 0.14 or w > width * 0.65 or h < 24 or h > height * 0.25:
            continue
        aspect = w / max(1, h)
        if 1.6 <= aspect <= 8.0:
            pad_x = max(2, int(w * 0.04))
            pad_y = max(2, int(h * 0.06))
            crop = roi[max(0, y + pad_y):max(1, y + h - pad_y), max(0, x + pad_x):max(1, x + w - pad_x)]
            if crop.size > 0:
                candidates.append(crop)

    if not candidates:
        candidates.append(roi[:, : int(width * 0.52)])

    import re
    for crop in candidates:
        upscaled = cv2.resize(crop, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
        crop_gray = cv2.cvtColor(upscaled, cv2.COLOR_RGB2GRAY)
        thresh = cv2.threshold(crop_gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
        for psm in (7, 6):
            try:
                text = pytesseract.image_to_string(
                    thresh,
                    lang="eng",
                    config=f"--psm {psm} -c tessedit_char_whitelist=0123456789.,/-",
                )
            except Exception:
                continue
            match = re.search(r"(\d[\d,]*(?:\.\d{1,2})?)", text)
            if match:
                raw_num = match.group(1).replace(",", "")
                try:
                    val = float(raw_num)
                except ValueError:
                    continue
                if 1 <= val <= 1_000_000:
                    return f"{val:.2f}"
    return None

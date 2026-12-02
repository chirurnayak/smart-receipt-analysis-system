import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Iterator

import cv2
import numpy as np
import pytesseract

from .extraction_service import DEFAULT_FIELDS, extract_configured_fields, legacy_field_map


OCR_ENGINES = {"tesseract", "paddle", "trocr"}
TROCR_MODEL_ID = "microsoft/trocr-base-handwritten"


class OCRProcessingError(ValueError):
    pass


@dataclass(frozen=True)
class OCRTextResult:
    raw_text: str
    engine: str
    warnings: list[str]
    page_count: int


def _read_image(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise OCRProcessingError("The uploaded image is unreadable")
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def preprocess_image(image: np.ndarray) -> np.ndarray:
    if image.ndim == 2:
        gray = image
    else:
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    height, width = gray.shape[:2]
    if width < 900:
        scale = min(2.0, 900.0 / max(1, width))
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    gray = cv2.bilateralFilter(gray, 7, 50, 50)
    return cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]


def _prepare_natural_rgb(image: np.ndarray) -> np.ndarray:
    rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB) if image.ndim == 2 else image
    height, width = rgb.shape[:2]
    if min(height, width) < 600:
        scale = min(2.0, 800.0 / max(1, min(height, width)))
        rgb = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return rgb


def _poppler_path() -> str | None:
    configured = os.getenv("POPPLER_PATH")
    if not configured:
        return None
    path = Path(configured)
    if path.is_file():
        return str(path.parent)
    return str(path)


def _pdf_page_count(path: Path, poppler_path: str | None) -> int:
    try:
        from pdf2image import pdfinfo_from_path

        pages = int(pdfinfo_from_path(str(path), poppler_path=poppler_path).get("Pages", 0))
    except Exception as exc:
        raise OCRProcessingError(
            "Unable to inspect the PDF. Check that Poppler (pdfinfo) is installed and available."
        ) from exc
    if pages < 1:
        raise OCRProcessingError("The PDF contains no readable pages")
    return pages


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

    try:
        from pdf2image import convert_from_path
    except ImportError as exc:
        raise OCRProcessingError("PDF OCR is unavailable because pdf2image is not installed") from exc

    poppler_path = _poppler_path()
    page_count = _pdf_page_count(path, poppler_path)

    def render_pages() -> Iterator[np.ndarray]:
        for page_number in range(1, page_count + 1):
            try:
                rendered = convert_from_path(
                    str(path),
                    dpi=200,
                    first_page=page_number,
                    last_page=page_number,
                    poppler_path=poppler_path,
                )
            except Exception as exc:
                message = f"Unable to render PDF page {page_number}: {exc}"
                if on_page_error is None:
                    raise OCRProcessingError(message) from exc
                on_page_error(page_number, message)
                continue
            if not rendered:
                message = f"Poppler returned no image for PDF page {page_number}"
                if on_page_error is None:
                    raise OCRProcessingError(message)
                on_page_error(page_number, message)
                continue
            if rendered_page_numbers is not None:
                rendered_page_numbers.append(page_number)
            yield np.asarray(rendered[0].convert("RGB"))

    return render_pages(), True, page_count


def _configure_tesseract() -> None:
    configured = os.getenv("TESSERACT_CMD")
    if configured:
        pytesseract.pytesseract.tesseract_cmd = configured
        return
    standard_location = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if standard_location.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(standard_location)


def _tesseract_text(image: np.ndarray, language: str) -> tuple[str, list[str]]:
    _configure_tesseract()
    languages = pytesseract.get_languages(config="")
    requested = ("eng", "kan") if language == "eng+kan" else (language,)
    available = [item for item in requested if item in languages]
    if not available:
        raise OCRProcessingError(f"Tesseract language data is unavailable for {language}")
    missing = [item for item in requested if item not in available]
    warnings = [f"Tesseract language data is missing: {', '.join(missing)}"] if missing else []
    lang_arg = "+".join(available)
    prepared = preprocess_image(image)
    text = pytesseract.image_to_string(prepared, lang=lang_arg, config="--psm 6")
    if len(text.strip()) < 10:
        gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if image.ndim != 2 else image
        alt_text = pytesseract.image_to_string(gray, lang=lang_arg, config="--psm 6")
        if len(alt_text.strip()) > len(text.strip()):
            text = alt_text
    return text, warnings


def _paddle_engine(language: str):
    os.environ["PADDLE_PDX_ENABLE_MKLDNN_BYDEFAULT"] = "False"
    import torch  # Load the PyTorch DLLs before Paddle on Windows.
    from paddleocr import PaddleOCR

    return PaddleOCR(
        lang="ka" if language == "kan" else "en",
        device="cpu",
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )


@lru_cache(maxsize=2)
def _get_paddle_engine(language: str = "eng"):
    return _paddle_engine(language)


def _reconstruct_lines(texts: list[str], polygons: list) -> str:
    if not texts:
        return ""
    if len(polygons) != len(texts):
        return "\n".join(text for text in texts if text)

    entries = []
    heights = []
    for text, polygon in zip(texts, polygons):
        clean = str(text).strip()
        if not clean:
            continue
        points = np.asarray(polygon, dtype=np.float32)
        if points.ndim != 2 or points.shape[0] < 2:
            entries.append((0.0, 0.0, 20.0, clean))
            continue
        x_min = float(np.min(points[:, 0]))
        y_min = float(np.min(points[:, 1]))
        y_max = float(np.max(points[:, 1]))
        height = max(8.0, y_max - y_min)
        heights.append(height)
        entries.append((x_min, (y_min + y_max) / 2.0, height, clean))

    if not entries:
        return ""

    median_height = float(np.median(heights)) if heights else 20.0
    y_tolerance = max(10.0, median_height * 0.55)
    entries.sort(key=lambda item: (item[1], item[0]))

    rows: list[list[tuple[float, float, float, str]]] = []
    for entry in entries:
        if not rows:
            rows.append([entry])
            continue
        row_y = sum(item[1] for item in rows[-1]) / len(rows[-1])
        if abs(entry[1] - row_y) <= y_tolerance:
            rows[-1].append(entry)
        else:
            rows.append([entry])

    lines = []
    for row in rows:
        row.sort(key=lambda item: item[0])
        lines.append("   ".join(item[3] for item in row))
    return "\n".join(lines)


def _paddle_text(image: np.ndarray, language: str) -> tuple[str, list[np.ndarray]]:
    rgb_image = _prepare_natural_rgb(image)
    selected_language = "kan" if language == "kan" else "eng"
    predictions = list(_get_paddle_engine(selected_language).predict(rgb_image))
    texts = []
    polygons = []
    for prediction in predictions:
        texts.extend(prediction.get("rec_texts", []))
        polys = prediction.get("dt_polys")
        if polys is None or len(polys) == 0:
            polys = prediction.get("rec_polys", [])
        polygons.extend(polys)
    return _reconstruct_lines(texts, polygons), polygons


@lru_cache(maxsize=1)
def _get_trocr_components():
    import torch
    from transformers import TrOCRProcessor, VisionEncoderDecoderModel

    try:
        processor = TrOCRProcessor.from_pretrained(TROCR_MODEL_ID, local_files_only=True)
        model = VisionEncoderDecoderModel.from_pretrained(
            TROCR_MODEL_ID, local_files_only=True
        ).to("cpu")
    except OSError:
        processor = TrOCRProcessor.from_pretrained(TROCR_MODEL_ID)
        model = VisionEncoderDecoderModel.from_pretrained(TROCR_MODEL_ID).to("cpu")
    model.eval()
    return torch, processor, model


def _trocr_text(image: np.ndarray, language: str) -> tuple[str, list[str]]:
    if language == "kan":
        raise OCRProcessingError("TrOCR supports English handwriting, not Kannada")
    rgb_image = _prepare_natural_rgb(image)
    _, polygons = _paddle_text(rgb_image, "eng")
    height, width = rgb_image.shape[:2]
    line_crops = []
    boxes = []
    for polygon in polygons:
        points = np.asarray(polygon, dtype=np.int32)
        x, y, box_width, box_height = cv2.boundingRect(points)
        x1 = max(0, x - 3)
        y1 = max(0, y - 3)
        x2 = min(width, x + box_width + 3)
        y2 = min(height, y + box_height + 3)
        if x2 > x1 and y2 > y1:
            boxes.append((y1, x1, rgb_image[y1:y2, x1:x2]))
    line_crops.extend(crop for _, _, crop in sorted(boxes, key=lambda item: (item[0], item[1])))
    if not line_crops:
        return "", ["PaddleOCR did not detect text lines for TrOCR."]

    torch, processor, model = _get_trocr_components()
    pixel_values = processor(images=line_crops, return_tensors="pt").pixel_values
    with torch.inference_mode():
        generated = model.generate(pixel_values, max_new_tokens=128)
    text = "\n".join(processor.batch_decode(generated, skip_special_tokens=True))
    warnings = (
        ["TrOCR recognizes English handwriting only; Kannada text may be missed."]
        if language == "eng+kan"
        else []
    )
    return text, warnings


def _run_page(image: np.ndarray, engine: str, language: str) -> tuple[str, str, list[str]]:
    runners = {
        "tesseract": lambda: _tesseract_text(image, language),
        "paddle": lambda: _paddle_text(image, language)[0],
        "trocr": lambda: _trocr_text(image, language),
    }
    fallback_order = {
        "tesseract": ("tesseract", "paddle"),
        "paddle": ("paddle", "tesseract"),
        "trocr": ("trocr", "paddle", "tesseract"),
    }
    warnings = []
    for candidate in fallback_order[engine]:
        try:
            result = runners[candidate]()
            if isinstance(result, tuple):
                text, engine_warnings = result
                warnings.extend(engine_warnings)
            else:
                text = result
            text = text.strip()
        except Exception as exc:
            warnings.append(f"{candidate} OCR failed: {exc}")
            continue
        if text:
            if candidate == "paddle" and language == "eng+kan":
                warnings.append("PaddleOCR used its English model; Kannada text may not be recognized.")
            if candidate != engine:
                warnings.append(f"{engine} returned no usable text; {candidate} was used as fallback.")
            return text, candidate, warnings
        warnings.append(f"{candidate} OCR returned no readable text.")
    return "", engine, warnings


def extract_document_text(
    path: Path,
    engine: str = "tesseract",
    language: str = "eng+kan",
) -> OCRTextResult:
    if engine not in OCR_ENGINES:
        raise OCRProcessingError(f"Unsupported OCR engine: {engine}")
    if language not in {"eng", "kan", "eng+kan"}:
        raise OCRProcessingError(f"Unsupported OCR language: {language}")
    page_texts = []
    used_engines = []
    warnings = []
    rendered_page_numbers: list[int] = []

    def record_page_error(page_number: int, message: str) -> None:
        warnings.append(message)
        page_texts.append(f"--- Page {page_number} ---\n[Page could not be rendered]")

    pages, is_pdf, page_count = _document_pages(
        path,
        on_page_error=record_page_error,
        rendered_page_numbers=rendered_page_numbers,
    )
    for page, page_number in zip(pages, rendered_page_numbers):
        text, used_engine, page_warnings = _run_page(page, engine, language)
        if text:
            used_engines.append(used_engine)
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
    )


def extract_local_fallback(
    path: Path,
    language: str,
    handwritten: bool = False,
) -> OCRTextResult:
    result = extract_document_text(path, "paddle", language)
    if not handwritten or language == "kan":
        return result

    trocr_result = extract_document_text(path, "trocr", language)
    warnings = list(dict.fromkeys(result.warnings + trocr_result.warnings))
    if trocr_result.raw_text.strip():
        warnings.append("Gemini was unavailable; local TrOCR was used for English handwriting.")
        return OCRTextResult(
            raw_text=trocr_result.raw_text,
            engine=trocr_result.engine,
            warnings=list(dict.fromkeys(warnings)),
            page_count=trocr_result.page_count,
        )
    return OCRTextResult(
        raw_text=result.raw_text,
        engine=result.engine,
        warnings=list(dict.fromkeys(warnings)),
        page_count=result.page_count,
    )


def extract_receipt_text(path: Path) -> str:
    return extract_document_text(path).raw_text


def extract_fields(text: str) -> dict[str, dict[str, str | None]]:
    fields = extract_configured_fields(text, DEFAULT_FIELDS)
    return legacy_field_map(fields)

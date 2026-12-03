import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Callable, Iterator

import cv2
import numpy as np
import pytesseract
from PIL import Image

from .extraction_service import DEFAULT_FIELDS, extract_configured_fields, legacy_field_map


OCR_ENGINES = {"easyocr", "tesseract", "paddle", "trocr"}
TROCR_MODEL_ID = "microsoft/trocr-base-handwritten"
MAX_OCR_IMAGE_PIXELS = 40_000_000
MAX_OCR_IMAGE_SIDE = 3000
_EASYOCR_READER = None
_EASYOCR_READER_LOCK = Lock()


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
    except OCRProcessingError:
        raise
    except (OSError, Image.DecompressionBombError) as exc:
        raise OCRProcessingError("The uploaded image is unreadable") from exc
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


def _prepare_easyocr_image(image: np.ndarray, language: str = "eng") -> np.ndarray:
    rgb = cv2.cvtColor(image, cv2.COLOR_GRAY2RGB) if image.ndim == 2 else image
    height, width = rgb.shape[:2]
    longest_side = max(height, width)
    if longest_side > MAX_OCR_IMAGE_SIDE:
        scale = MAX_OCR_IMAGE_SIDE / longest_side
        rgb = cv2.resize(
            rgb,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_AREA,
        )
    elif longest_side < MAX_OCR_IMAGE_SIDE and (
        longest_side < 1200 or language in {"kan", "eng+kan"}
    ):
        scale = min(1.5, MAX_OCR_IMAGE_SIDE / longest_side)
        rgb = cv2.resize(
            rgb,
            None,
            fx=scale,
            fy=scale,
            interpolation=cv2.INTER_CUBIC,
        )
    lab = cv2.cvtColor(rgb, cv2.COLOR_RGB2LAB)
    lightness, a_channel, b_channel = cv2.split(lab)
    if float(np.std(lightness)) < 15:
        lightness = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(lightness)
    return cv2.cvtColor(
        cv2.merge((lightness, a_channel, b_channel)),
        cv2.COLOR_LAB2RGB,
    )


def _get_easyocr_reader():
    global _EASYOCR_READER
    if _EASYOCR_READER is None:
        with _EASYOCR_READER_LOCK:
            if _EASYOCR_READER is None:
                try:
                    import easyocr

                    _EASYOCR_READER = easyocr.Reader(["kn", "en"], gpu=False, verbose=False)
                except Exception as exc:
                    raise OCRProcessingError(f"EasyOCR initialization failed: {exc}") from exc
    return _EASYOCR_READER


def _easyocr_text(
    image: np.ndarray,
    language: str,
) -> tuple[str, list[str], float | None]:
    predictions = _get_easyocr_reader().readtext(
        _prepare_easyocr_image(image, language),
        detail=1,
        paragraph=False,
    )
    texts = []
    polygons = []
    confidences = []
    for prediction in predictions:
        if len(prediction) < 3:
            continue
        polygon, text, confidence = prediction[:3]
        if float(confidence) < 0.1 or not str(text).strip():
            continue
        texts.append(str(text).strip())
        polygons.append(polygon)
        confidences.append(float(confidence))
    confidence = sum(confidences) / len(confidences) if confidences else None
    return _reconstruct_lines(texts, polygons), [], confidence


def is_usable_ocr_text(text: str) -> bool:
    return any(character.isalnum() for character in text)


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
    selected_language = "kan" if language in {"kan", "eng+kan"} else "eng"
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


def _run_page(
    image: np.ndarray,
    engine: str,
    language: str,
    allow_fallback: bool = True,
) -> tuple[str, str, list[str], float | None]:
    runners = {
        "easyocr": lambda: _easyocr_text(image, language),
        "tesseract": lambda: _tesseract_text(image, language),
        "paddle": lambda: _paddle_text(image, language)[0],
        "trocr": lambda: _trocr_text(image, language),
    }
    fallback_order = {
        "easyocr": ("easyocr",),
        "tesseract": ("tesseract", "paddle"),
        "paddle": ("paddle", "tesseract"),
        "trocr": ("trocr", "paddle", "tesseract"),
    }
    warnings = []
    candidates = fallback_order[engine] if allow_fallback else (engine,)
    for candidate in candidates:
        try:
            result = runners[candidate]()
            if isinstance(result, tuple):
                if len(result) == 3:
                    text, engine_warnings, confidence = result
                else:
                    text, engine_warnings = result
                    confidence = None
                warnings.extend(engine_warnings)
            else:
                text = result
                confidence = None
            text = text.strip()
        except Exception as exc:
            warnings.append(f"{candidate} OCR failed: {exc}")
            continue
        if is_usable_ocr_text(text):
            if candidate == "paddle" and language == "eng+kan":
                warnings.append("PaddleOCR used its Kannada model; English text may not be recognized.")
            if candidate != engine:
                warnings.append(f"{engine} returned no usable text; {candidate} was used as fallback.")
            return text, candidate, warnings, confidence
        warnings.append(f"{candidate} OCR returned no readable text.")
    return "", engine, warnings, None


def extract_document_text(
    path: Path,
    engine: str = "easyocr",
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
    result = extract_document_text(path, "tesseract", language)
    if not handwritten or language == "kan":
        return result

    trocr_result = extract_document_text(path, "trocr", language)
    warnings = list(dict.fromkeys(result.warnings + trocr_result.warnings))
    if trocr_result.raw_text.strip():
        warnings.append("Local TrOCR was used as an additional English handwriting fallback.")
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

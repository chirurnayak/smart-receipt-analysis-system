from io import BytesIO
import os
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
import pytesseract
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def _configure_tesseract_for_osd() -> None:
    configured = os.getenv("TESSERACT_CMD")
    if configured:
        pytesseract.pytesseract.tesseract_cmd = configured
        return
    standard_location = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    if standard_location.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(standard_location)


def upright_pil_image(path: Path) -> Image.Image:
    """Open an image, apply EXIF orientation, and auto-rotate sideways text upright via OSD."""
    with Image.open(path) as opened:
        image = ImageOps.exif_transpose(opened).convert("RGB")
        image.load()

    if min(image.size) >= 120:
        try:
            _configure_tesseract_for_osd()
            probe = image
            longest = max(probe.size)
            if longest > 1400:
                scale = 1400.0 / longest
                probe = probe.resize(
                    (max(1, int(probe.width * scale)), max(1, int(probe.height * scale))),
                    Image.Resampling.BILINEAR,
                )
            osd = pytesseract.image_to_osd(probe, output_type=pytesseract.Output.DICT)
            rotate_cw = int(osd.get("rotate", 0) or 0)
            conf = float(osd.get("orientation_conf", 0) or 0)
            if conf >= 1.0:
                if rotate_cw == 90:
                    image = image.transpose(Image.Transpose.ROTATE_270)
                elif rotate_cw == 180:
                    image = image.transpose(Image.Transpose.ROTATE_180)
                elif rotate_cw == 270:
                    image = image.transpose(Image.Transpose.ROTATE_90)
        except Exception:
            pass
    return image


def _image_pdf(path: Path) -> BytesIO:
    try:
        image = upright_pil_image(path)
    except (OSError, UnidentifiedImageError) as exc:
        raise ValueError(f"Unable to read image file {path.name}") from exc

    width, height = image.size
    page_size = landscape(A4) if width > height else A4
    page_width, page_height = page_size
    scale = min(page_width / width, page_height / height)
    draw_width = width * scale
    draw_height = height * scale

    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=page_size, pageCompression=1)
    pdf.drawImage(
        ImageReader(image),
        (page_width - draw_width) / 2,
        (page_height - draw_height) / 2,
        width=draw_width,
        height=draw_height,
    )
    pdf.showPage()
    pdf.save()
    output.seek(0)
    return output


def combine_documents_to_pdf(paths: list[Path]) -> BytesIO:
    if not paths:
        raise ValueError("At least one document is required")

    writer = PdfWriter()
    for path in paths:
        if path.suffix.lower() == ".pdf":
            try:
                reader = PdfReader(str(path), strict=False)
                if reader.is_encrypted:
                    raise ValueError(f"Encrypted PDF files are not supported: {path.name}")
                if not reader.pages:
                    raise ValueError(f"PDF contains no pages: {path.name}")
            except PdfReadError as exc:
                raise ValueError(f"Unable to read PDF file {path.name}") from exc
            for page in reader.pages:
                writer.add_page(page)
        else:
            reader = PdfReader(_image_pdf(path), strict=False)
            writer.add_page(reader.pages[0])

    output = BytesIO()
    writer.write(output)
    output.seek(0)
    return output


SUPPORTED_EXPORT_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}


def combine_valid_documents_to_pdf(
    items: list[tuple[str, Path]],
) -> tuple[BytesIO | None, list[str]]:
    """Combine supported image and PDF files in order, reporting per-file issues."""
    writer = PdfWriter()
    warnings: list[str] = []
    added_pages = 0

    for label, path in items:
        if not path.is_file():
            warnings.append(f"{label}: original file not found")
            continue
        suffix = path.suffix.lower()
        if suffix not in SUPPORTED_EXPORT_EXTENSIONS:
            warnings.append(f"{label}: unsupported file type ({suffix or 'unknown'})")
            continue
        if suffix == ".pdf":
            try:
                reader = PdfReader(str(path), strict=False)
                if reader.is_encrypted:
                    warnings.append(f"{label}: encrypted PDF cannot be merged")
                    continue
                if not reader.pages:
                    warnings.append(f"{label}: PDF contains no pages")
                    continue
                for page in reader.pages:
                    writer.add_page(page)
                    added_pages += 1
            except (PdfReadError, OSError) as exc:
                warnings.append(f"{label}: unable to read PDF ({exc})")
        else:
            try:
                reader = PdfReader(_image_pdf(path), strict=False)
                writer.add_page(reader.pages[0])
                added_pages += 1
            except (ValueError, PdfReadError, OSError) as exc:
                warnings.append(f"{label}: unable to convert image ({exc})")

    if added_pages == 0:
        return None, warnings
    output = BytesIO()
    writer.write(output)
    output.seek(0)
    return output, warnings


def append_source_pdf(report: BytesIO, source_pdf_path: Path) -> BytesIO:
    report.seek(0)
    source_reader = PdfReader(str(source_pdf_path), strict=False)
    if source_reader.is_encrypted:
        raise ValueError("The stored source PDF is encrypted")

    writer = PdfWriter()
    for page in PdfReader(report, strict=False).pages:
        writer.add_page(page)
    for page in source_reader.pages:
        writer.add_page(page)

    output = BytesIO()
    writer.write(output)
    output.seek(0)
    return output

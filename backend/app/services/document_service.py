from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def _image_pdf(path: Path) -> BytesIO:
    try:
        with Image.open(path) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGB")
            image.load()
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

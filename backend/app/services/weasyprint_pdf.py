import os
from io import BytesIO
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape


APP_DIR = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = APP_DIR / "templates"
FONTS_DIR = APP_DIR / "assets" / "fonts"

_DLL_HANDLES: list[Any] = []
_WEASYPRINT_INITIALIZED = False


def _configure_windows_dlls() -> None:
    global _WEASYPRINT_INITIALIZED
    if _WEASYPRINT_INITIALIZED or os.name != "nt":
        _WEASYPRINT_INITIALIZED = True
        return
    candidates: list[str] = []
    configured = os.getenv("WEASYPRINT_DLL_DIRECTORIES")
    if configured:
        candidates.extend(p.strip() for p in configured.split(";") if p.strip())
    candidates.extend([
        r"C:\Program Files\GTK3-Runtime Win64\bin",
        r"C:\msys64\mingw64\bin",
        r"C:\Program Files\Tesseract-OCR",
    ])
    for directory in candidates:
        path = Path(directory)
        if path.is_dir() and (path / "libgobject-2.0-0.dll").is_file():
            _DLL_HANDLES.append(os.add_dll_directory(str(path)))
            break
    _WEASYPRINT_INITIALIZED = True


def _font_uri(filename: str) -> str | None:
    font_path = FONTS_DIR / filename
    return font_path.resolve().as_uri() if font_path.is_file() else None


def render_html_to_pdf(template_name: str, context: dict[str, Any]) -> BytesIO:
    _configure_windows_dlls()
    import weasyprint

    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    template = env.get_template(template_name)
    full_context = {
        **context,
        "noto_sans_uri": _font_uri("NotoSans.ttf"),
        "noto_kannada_uri": _font_uri("NotoSansKannada.ttf"),
    }
    html = template.render(**full_context)
    pdf_bytes = weasyprint.HTML(string=html, base_url=str(APP_DIR)).write_pdf()
    output = BytesIO(pdf_bytes)
    output.seek(0)
    return output

"""Verify local OCR packages, external tools, language data, and model caches."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.util
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path


PACKAGES = (
    ("fastapi", "fastapi"),
    ("numpy", "numpy"),
    ("opencv-contrib-python", "cv2"),
    ("pytesseract", "pytesseract"),
    ("pdf2image", "pdf2image"),
    ("easyocr", "easyocr"),
    ("paddlepaddle", "paddle"),
    ("paddleocr", "paddleocr"),
    ("torch", "torch"),
    ("transformers", "transformers"),
)


def package_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, capture_output=True, text=True, check=False)


def resolve_tesseract(argument: str | None) -> Path | None:
    configured = argument or os.environ.get("TESSERACT_CMD")
    if configured:
        path = Path(configured)
        if path.is_file():
            return path
        resolved = shutil.which(configured)
        if resolved:
            return Path(resolved)

    on_path = shutil.which("tesseract")
    if on_path:
        return Path(on_path)

    standard_location = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
    return standard_location if standard_location.is_file() else None


def resolve_poppler(argument: str | None) -> Path | None:
    configured = argument or os.environ.get("POPPLER_PATH")
    if configured:
        configured_path = Path(configured)
        executable = configured_path / "pdftoppm.exe" if configured_path.is_dir() else configured_path
        if executable.is_file():
            return executable
        resolved = shutil.which(configured)
        if resolved:
            return Path(resolved)

    on_path = shutil.which("pdftoppm")
    return Path(on_path) if on_path else None


def resolve_pdfinfo(argument: str | None) -> Path | None:
    configured = argument or os.environ.get("POPPLER_PATH")
    if configured:
        configured_path = Path(configured)
        if configured_path.is_dir():
            executable = configured_path / "pdfinfo.exe"
        elif configured_path.is_file():
            executable = configured_path.parent / "pdfinfo.exe"
        else:
            executable = None
        if executable and executable.is_file():
            return executable
    on_path = shutil.which("pdfinfo")
    return Path(on_path) if on_path else None


def report_tesseract(argument: str | None) -> bool:
    executable = resolve_tesseract(argument)
    if executable is None:
        print("Tesseract: NOT FOUND (PATH, TESSERACT_CMD, and standard install path checked)")
        return False

    version = run_command([str(executable), "--version"])
    print(f"Tesseract executable: {executable}")
    print(f"Tesseract version: {(version.stdout or version.stderr).splitlines()[0] if version.returncode == 0 else 'ERROR'}")
    if version.returncode != 0:
        print((version.stderr or version.stdout).strip())
        return False

    languages = run_command([str(executable), "--list-langs"])
    language_names = {
        line.strip()
        for line in (languages.stdout + languages.stderr).splitlines()
        if line.strip() and not line.startswith("List of available languages")
    }
    print("Tesseract languages: " + (", ".join(sorted(language_names)) or "none detected"))
    for language in ("eng", "kan"):
        print(f"  {language}: {'available' if language in language_names else 'MISSING'}")

    try:
        import pytesseract

        pytesseract.pytesseract.tesseract_cmd = str(executable)
        print(f"pytesseract executable check: {pytesseract.get_tesseract_version()}")
    except Exception as exc:
        print(f"pytesseract executable check: FAILED ({exc})")
        return False

    return languages.returncode == 0 and {"eng", "kan"}.issubset(language_names)


def report_poppler(argument: str | None) -> bool:
    executable = resolve_poppler(argument)
    pdfinfo = resolve_pdfinfo(argument)
    if executable is None or pdfinfo is None:
        missing = []
        if executable is None:
            missing.append("pdftoppm")
        if pdfinfo is None:
            missing.append("pdfinfo")
        print(f"Poppler: NOT FOUND ({', '.join(missing)}; check PATH or POPPLER_PATH)")
        return False

    result = run_command([str(executable), "-v"])
    output = (result.stdout or result.stderr).strip().splitlines()
    print(f"Poppler pdftoppm: {executable}")
    print(f"Poppler pdfinfo: {pdfinfo}")
    print(f"Poppler version: {output[0] if output else 'unknown'}")
    return result.returncode == 0


def report_paddle_runtime() -> bool:
    try:
        import paddle

        print(f"Paddle device: {paddle.device.get_device()}")
        print(f"Paddle CUDA build: {paddle.device.is_compiled_with_cuda()}")
        paddle.utils.run_check()
        return not paddle.device.is_compiled_with_cuda()
    except Exception as exc:
        print(f"Paddle CPU smoke test: FAILED ({exc})")
        return False


def report_torch_runtime() -> bool:
    try:
        import torch

        tensor = torch.ones((1,), device="cpu")
        print(f"PyTorch CUDA available: {torch.cuda.is_available()}")
        print(f"PyTorch CPU tensor: {tensor}")
        return not torch.cuda.is_available() and tensor.device.type == "cpu"
    except Exception as exc:
        print(f"PyTorch CPU smoke test: FAILED ({exc})")
        return False


def report_ocr_imports() -> bool:
    try:
        import easyocr
        import torch
        from paddleocr import PaddleOCR
        from transformers import TrOCRProcessor, VisionEncoderDecoderModel

        supported_languages = set(easyocr.config.all_lang_list)
        easyocr_languages = {"kn", "en"}
        print(f"OCR framework import order: PyTorch {torch.__version__} before PaddleOCR")
        print(f"EasyOCR API: {easyocr.__version__}")
        print(
            "EasyOCR Kannada/English language codes: "
            + (", ".join(sorted(easyocr_languages & supported_languages)) or "none")
        )
        print(f"PaddleOCR API: {PaddleOCR.__name__}")
        print(f"TrOCR API: {TrOCRProcessor.__name__}, {VisionEncoderDecoderModel.__name__}")
        return easyocr_languages.issubset(supported_languages)
    except Exception as exc:
        print(f"OCR API import check: FAILED ({exc})")
        return False


def report_model_caches() -> None:
    home = Path.home()
    easyocr_root = Path(os.environ.get("EASYOCR_MODULE_PATH", home / ".EasyOCR")) / "model"
    easyocr_models = sorted(entry.name for entry in easyocr_root.glob("*.pth"))
    print(
        "EasyOCR cached model files: "
        + (", ".join(easyocr_models) if easyocr_models else f"none found in {easyocr_root}")
    )

    paddle_roots = {
        Path(os.environ["PADDLE_PDX_CACHE_HOME"])
        if os.environ.get("PADDLE_PDX_CACHE_HOME")
        else home / ".paddlex" / "official_models",
        home / ".paddleocr",
    }
    paddle_models = sorted(
        entry.name
        for root in paddle_roots
        if root.is_dir()
        for entry in root.iterdir()
        if entry.is_dir()
    )
    print("PaddleOCR cached models: " + (", ".join(paddle_models) if paddle_models else "none found"))

    hf_home = Path(os.environ.get("HF_HOME", home / ".cache" / "huggingface"))
    hf_cache = Path(os.environ.get("HF_HUB_CACHE", hf_home / "hub"))
    trocr_cache = hf_cache / "models--microsoft--trocr-base-handwritten"
    cached = trocr_cache.is_dir() and any((trocr_cache / "snapshots").glob("*"))
    print(f"TrOCR microsoft/trocr-base-handwritten cache: {'available' if cached else 'not downloaded'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tesseract-cmd", help="Path to tesseract.exe")
    parser.add_argument("--poppler-path", help="Poppler bin directory or path to pdftoppm.exe")
    args = parser.parse_args()

    print(f"Python: {sys.version.split()[0]} ({sys.executable})")
    print(f"Platform: {sys.platform}, {8 * struct.calcsize('P')}-bit")
    failures: list[str] = []

    for distribution, module in PACKAGES:
        version = package_version(distribution)
        try:
            importable = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            importable = False
        state = f"{version} ({'importable' if importable else 'import missing'})" if version else "NOT INSTALLED"
        print(f"{distribution}: {state}")
        if version is None or not importable:
            failures.append(distribution)

    # On this Windows setup, importing Paddle before PyTorch breaks torch DLL loading.
    if package_version("torch"):
        if not report_torch_runtime():
            failures.append("PyTorch CPU runtime")
    if package_version("paddlepaddle"):
        if not report_paddle_runtime():
            failures.append("PaddlePaddle CPU runtime")
    if package_version("paddleocr") and package_version("transformers"):
        if not report_ocr_imports():
            failures.append("OCR API imports")

    if not report_tesseract(args.tesseract_cmd):
        failures.append("Tesseract/eng/kan")
    if not report_poppler(args.poppler_path):
        failures.append("Poppler")
    report_model_caches()

    if failures:
        print("Verification incomplete: " + ", ".join(failures))
        return 1
    print("OCR environment checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

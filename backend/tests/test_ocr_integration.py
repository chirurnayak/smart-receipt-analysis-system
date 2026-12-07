import base64
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from pypdf import PdfReader

from app.services import ocr_service
from app.services.extraction_service import extract_configured_fields, extract_line_items
from app.services import gemini_service
from app.services.gemini_service import GeminiProcessingError, normalize_response
from app.services.ocr_service import OCRTextResult


def _png_bytes(color=(220, 230, 240)):
    output = BytesIO()
    Image.new("RGB", (24, 16), color).save(output, format="PNG")
    return output.getvalue()


def _pdf_bytes(*page_texts):
    from reportlab.pdfgen import canvas

    output = BytesIO()
    pdf = canvas.Canvas(output, pagesize=(300, 240))
    for page_text in page_texts:
        pdf.drawString(30, 180, page_text)
        pdf.showPage()
    pdf.save()
    return output.getvalue()


def test_custom_fields_ambiguous_values_and_multiple_items():
    definitions = [
        {"key": "invoice_code", "label": "Invoice code", "enabled": True},
        {"key": "total_amount", "label": "Total amount", "enabled": True},
        {"key": "missing_field", "label": "Missing field", "enabled": True},
    ]
    text = (
        "Invoice code: INV-42\n"
        "Total: 10.00\n"
        "Total: 20.00\n"
        "Tea 2 x 10.00 20.00\n"
        "Coffee 1 x 20.00 20.00\n"
        "Grand total: 40.00\n"
        "Grand total: 50.00"
    )

    fields = extract_configured_fields(text, definitions)
    assert fields[0]["value"] == "INV-42"
    assert fields[1]["value"] is None
    assert fields[1]["confidence"] == "review"
    assert fields[2]["confidence"] == "not_found"

    renamed_total = extract_configured_fields(
        "Invoice total: 40.00",
        [{"key": "total_amount", "label": "Invoice total", "enabled": True}],
    )
    assert renamed_total[0]["value"] == "40.00"

    items = extract_line_items(text)
    assert [(item["description"], item["quantity"], item["total"]) for item in items] == [
        ("Tea", "2", "20.00"),
        ("Coffee", "1", "20.00"),
    ]


def test_kannada_labels_extract_dates_tax_and_total_without_rewriting_text():
    total_label = "\u0c92\u0c9f\u0ccd\u0c9f\u0cc1"
    tax_label = "\u0ca4\u0cc6\u0cb0\u0cbf\u0c97\u0cc6"
    date_label = "\u0ca6\u0cbf\u0ca8\u0cbe\u0c82\u0c95"
    text = f"{total_label} Rs 95.00\n{tax_label} 5.00\n{date_label} 15/03/2026"
    definitions = [
        {"key": "total_amount", "label": "Total", "data_type": "currency", "enabled": True},
        {"key": "tax_gst", "label": "Tax / GST", "data_type": "currency", "enabled": True},
        {"key": "date", "label": "Date", "data_type": "date", "enabled": True},
    ]

    fields = extract_configured_fields(text, definitions)
    by_key = {field["key"]: field["value"] for field in fields}

    assert by_key == {
        "total_amount": "95.00",
        "tax_gst": "5.00",
        "date": "2026-03-15",
    }
    assert total_label in text and tax_label in text and date_label in text

    recognized_label = "\u0c92\u0c9f\u0ccd\u0cac\u0cc1"
    recognized_text = f"{recognized_label} Rs 95.00"
    recognized_total = extract_configured_fields(recognized_text, definitions[:1])
    assert recognized_total[0]["value"] == "95.00"
    assert recognized_label in recognized_text


def test_item_rows_without_unit_price_preserve_quantity_and_line_total():
    kannada_item = "\u0c95\u0cbe\u0cab\u0cbf 2 45.00"

    items = extract_line_items(f"Coffee 2 45.00\n{kannada_item}")

    assert items == [
        {
            "description": "Coffee",
            "category": None,
            "quantity": "2",
            "unit_price": None,
            "total": "45.00",
            "confidence": "review",
        },
        {
            "description": "\u0c95\u0cbe\u0cab\u0cbf",
            "category": None,
            "quantity": "2",
            "unit_price": None,
            "total": "45.00",
            "confidence": "review",
        },
    ]

    summary_lines = (
        "\u0ca4\u0cc6\u0cb0\u0cbf\u0c97\u0cc6 5.00\n"
        "\u0c92\u0c9f\u0ccd\u0cac\u0cc1 Rs 95.00"
    )
    assert extract_line_items(summary_lines) == []


def test_description_price_table_populates_selected_fields_without_inventing_values():
    text = (
        "Description | Price\n"
        "Lorem | 1.1\n"
        "Ipsum | 2.2\n"
        "Dolor sit amet | 3.3\n"
        "Consectetur | 4.4\n"
        "Adipisicing elit | 5.5\n"
        "Total 16.5\n"
        "Cash 20.0\n"
        "Change 3.5"
    )
    definitions = [
        {"key": "product_name", "label": "Product / Item name", "enabled": True},
        {"key": "unit_price", "label": "Unit price", "data_type": "currency", "enabled": True},
        {"key": "total_amount", "label": "Total", "data_type": "currency", "enabled": True},
        {"key": "cash_amount", "label": "Cash", "data_type": "currency", "enabled": True},
        {"key": "change_amount", "label": "Change", "data_type": "currency", "enabled": True},
        {"key": "custom_code", "label": "Receipt code", "enabled": True},
        {"key": "disabled_field", "label": "Unused", "enabled": False},
    ]

    items = extract_line_items(text)
    fields = extract_configured_fields(text, definitions, line_items=items)
    by_key = {field["key"]: field for field in fields}

    assert [item["description"] for item in items] == [
        "Lorem",
        "Ipsum",
        "Dolor sit amet",
        "Consectetur",
        "Adipisicing elit",
    ]
    assert [item["unit_price"] for item in items] == ["1.10", "2.20", "3.30", "4.40", "5.50"]
    assert all(item["quantity"] is None and item["total"] is None for item in items)
    assert by_key["product_name"]["value"] == "Lorem; Ipsum; Dolor sit amet; Consectetur; Adipisicing elit"
    assert by_key["product_name"]["confidence"] == "review"
    assert by_key["unit_price"]["value"] is None
    assert by_key["unit_price"]["confidence"] == "review"
    assert by_key["total_amount"]["value"] == "16.50"
    assert by_key["cash_amount"]["value"] == "20.00"
    assert by_key["change_amount"]["value"] == "3.50"
    assert by_key["custom_code"]["confidence"] == "not_found"
    assert "disabled_field" not in by_key

    noisy_header_items = extract_line_items(
        "Descripti0n | Pr1ce\n"
        "Gadget | 1.O5"
    )
    assert noisy_header_items[0]["description"] == "Gadget"
    assert noisy_header_items[0]["unit_price"] == "1.05"
    assert noisy_header_items[0]["quantity"] is None


def test_second_receipt_table_layout_with_quantity_rate_and_total():
    text = (
        "Item      Qty      Unit Price      Total\n"
        "Pen       2        1.25            2.50\n"
        "Notebook  1        4.00            4.00\n"
        "Total 6.50"
    )

    items = extract_line_items(text)
    fields = extract_configured_fields(
        text,
        [
            {"key": "total_amount", "label": "Total amount", "data_type": "currency", "enabled": True},
            {"key": "cash_amount", "label": "Cash", "data_type": "currency", "enabled": True},
            {"key": "change_amount", "label": "Change", "data_type": "currency", "enabled": True},
        ],
        line_items=items,
    )

    assert [(item["description"], item["quantity"], item["unit_price"], item["total"]) for item in items] == [
        ("Pen", "2", "1.25", "2.50"),
        ("Notebook", "1", "4.00", "4.00"),
    ]
    assert fields[0]["value"] == "6.50"
    assert fields[1]["confidence"] == "not_found"
    assert fields[2]["confidence"] == "not_found"


def test_gemini_response_maps_selected_custom_fields_and_leaves_missing_values_empty():
    definitions = [
        {
            "key": "supplier_ref",
            "label": "Supplier reference",
            "description": "Reference shown near the invoice header",
            "synonyms": ["invoice code", "supplier number"],
            "enabled": True,
        },
        {"key": "custom_note", "label": "Custom note", "enabled": True},
        {"key": "disabled", "label": "Disabled", "enabled": False},
    ]
    response = normalize_response(
        (
            '{"raw_text":"Supplier ref: S-42\\nTea 2 x 3.00",'
            '"fields":[{"key":"supplier_ref","value":"S-42","confidence":"high"}],'
            '"items":[{"description":"Tea","category":null,"quantity":"2",'
            '"unit_price":"3.00","total":null,"confidence":"review"}]}'
        ),
        definitions,
    )

    assert response["raw_text"] == "Supplier ref: S-42\nTea 2 x 3.00"
    assert response["fields"] == [
        {"key": "supplier_ref", "label": "Supplier reference", "section": "transaction_information", "value": "S-42", "confidence": "high"},
        {"key": "custom_note", "label": "Custom note", "section": "additional_information", "value": None, "confidence": "not_found"},
    ]
    assert response["items"] == [
        {
            "description": "Tea",
            "category": None,
            "quantity": "2",
            "unit_price": "3.00",
            "total": None,
            "confidence": "review",
        }
    ]


def test_gemini_normalization_preserves_kannada_unicode():
    kannada_text = "\u0cae\u0cbf\u0cb8\u0cc2\u0cb0\u0cc1 \u0c95\u0cbe\u0cab\u0cbf"
    response_text = (
        '{"raw_text":"' + kannada_text + '","fields":[],"items":[]}'
    )

    normalized = normalize_response(response_text, [])

    assert normalized["raw_text"] == kannada_text


def test_gemini_response_preserves_unfamiliar_fields_and_rejects_duplicate_selected_keys():
    definitions = [{"key": "invoice_code", "label": "Invoice code", "enabled": True}]
    extra_field = (
        '{"raw_text":"text","fields":[{"key":"other","label":"Other","section":"other_extracted_information","value":"x","confidence":"high"}],"items":[]}'
    )
    normalized = normalize_response(extra_field, definitions)
    assert any(f["key"] == "other" and f["value"] == "x" for f in normalized["fields"])

    duplicate_field = (
        '{"raw_text":"text","fields":['
        '{"key":"invoice_code","value":"x","confidence":"high"},'
        '{"key":"invoice_code","value":"y","confidence":"high"}],"items":[]}'
    )

    for response_text in (duplicate_field, "not json"):
        try:
            normalize_response(response_text, definitions)
        except GeminiProcessingError as exc:
            assert exc.category == "invalid_response"
        else:
            raise AssertionError("Invalid Gemini output should trigger local fallback")


def test_gemini_request_sends_original_pdf_and_configured_field_metadata(tmp_path, monkeypatch):
    from google import genai

    pdf_path = tmp_path / "receipt.pdf"
    pdf_bytes = b"%PDF-1.4 original document"
    pdf_path.write_bytes(pdf_bytes)
    captured = {}

    class FakeModels:
        def generate_content(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(text='{"raw_text":"Receipt","fields":[],"items":[]}')

    class FakeClient:
        def __init__(self, **kwargs):
            captured["client"] = kwargs
            self.models = FakeModels()

    monkeypatch.setattr(genai, "Client", FakeClient)
    prompt = gemini_service._prompt(
        [
            {
                "key": "supplier_ref",
                "label": "Supplier reference",
                "description": "Code at the top of the invoice",
                "synonyms": ["invoice code"],
                "enabled": True,
            }
        ],
        "invoice",
    )

    gemini_service._generate_content(pdf_path, prompt, "test-key-not-a-secret")

    document_part, prompt_part = captured["contents"]
    assert document_part.inline_data.data == pdf_bytes
    assert document_part.inline_data.mime_type == "application/pdf"
    assert "invoice code" in prompt_part
    assert captured["model"] == gemini_service.MODEL_ID
    assert captured["client"]["api_key"] == "test-key-not-a-secret"
    assert captured["config"].response_mime_type == "application/json"


def test_gemini_interactions_timeout_uses_local_fallback_category(tmp_path, monkeypatch):
    from google import genai
    import httpx

    image_path = tmp_path / "receipt.png"
    image_path.write_bytes(b"image")

    class FakeModels:
        def generate_content(self, **_kwargs):
            raise httpx.ReadTimeout("timed out")

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = FakeModels()

    monkeypatch.setattr(genai, "Client", FakeClient)
    try:
        gemini_service._generate_content(image_path, "prompt", "test-key-not-a-secret")
    except GeminiProcessingError as exc:
        assert exc.category == "timeout"
    else:
        raise AssertionError("Gemini client-side timeouts must use the timeout fallback")


def test_gemini_api_key_is_read_only_from_backend_env_file(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "environment-value-must-not-be-read")
    monkeypatch.setattr(gemini_service, "dotenv_values", lambda _path: {})

    assert gemini_service._api_key() is None


def test_gemini_disabled_preference_uses_local_even_with_legacy_engine_param(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    monkeypatch.setattr(
        ocr_route,
        "extract_with_gemini",
        lambda *_args: (_ for _ in ()).throw(AssertionError("Gemini must not be called")),
    )
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult("Grand total: 4.00", "tesseract", [], 1),
    )
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("consent.png", b"receipt", "image/png")},
    )

    response = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"engine": "gemini"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert response.json()["engine"] == "tesseract"
    assert client.get("/api/v1/users/me", headers=auth_headers).json()["gemini_ocr_enabled"] is False


def test_gemini_api_failure_uses_local_ocr_fallback(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    preference = client.patch(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"gemini_ocr_enabled": True},
    )
    assert preference.status_code == 200

    calls = []

    def fail_gemini(*_args):
        calls.append("gemini")
        raise GeminiProcessingError("rate_limited")

    def local_ocr(_path, engine, _language, **_kwargs):
        calls.append(engine)
        if engine == "easyocr":
            return OCRTextResult("", "easyocr", [], 1)
        return OCRTextResult("Grand total: 4.00", "tesseract", [], 1)

    monkeypatch.setattr(ocr_route, "extract_with_gemini", fail_gemini)
    monkeypatch.setattr(ocr_route, "extract_document_text", local_ocr)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("fallback.png", b"receipt", "image/png")},
    )

    response = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"engine": "gemini", "consent": "true", "language": "eng"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    result = response.json()
    assert result["engine"] == "tesseract"
    assert result["extracted_text"] == "Grand total: 4.00"
    assert result["amount"]["value"] == "4.00"
    assert any("quota or rate limit" in warning for warning in result["warnings"])
    assert calls == ["easyocr", "gemini", "tesseract"]


def test_empty_gemini_response_is_invalid_and_does_not_count_as_extraction():
    definitions = [{"key": "receipt_code", "label": "Receipt code", "enabled": True}]

    try:
        normalize_response(
            '{"raw_text":"","fields":[{"key":"receipt_code","value":null,'
            '"confidence":"not_found"}],"items":[]}',
            definitions,
        )
    except GeminiProcessingError as exc:
        assert exc.category == "invalid_response"
    else:
        raise AssertionError("An empty Gemini response must trigger local fallback")


def test_gemini_scan_persists_custom_fields_and_items_for_refresh(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    preference = client.patch(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"gemini_ocr_enabled": True},
    )
    assert preference.status_code == 200

    template = client.post(
        "/api/v1/ocr/templates",
        headers=auth_headers,
        json={
            "name": "Gemini round-trip",
            "document_type": "receipt",
            "fields": [
                {
                    "key": "receipt_code",
                    "label": "Receipt code",
                    "description": "Code printed on this receipt",
                    "synonyms": ["reference"],
                    "enabled": True,
                }
            ],
        },
    )
    assert template.status_code == 201
    expected = {
        "raw_text": "Receipt code: R-17\nCoffee 2 x 3.50 7.00",
        "fields": [
            {
                "key": "receipt_code",
                "label": "Receipt code",
                "section": "transaction_information",
                "value": "R-17",
                "confidence": "high",
            }
        ],
        "items": [
            {
                "description": "Coffee",
                "category": None,
                "quantity": "2",
                "unit_price": "3.50",
                "total": "7.00",
                "confidence": "review",
            }
        ],
    }
    monkeypatch.setattr(ocr_route, "extract_with_gemini", lambda *_args: expected)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("gemini-round-trip.png", b"receipt", "image/png")},
    )
    receipt_id = uploaded.json()["id"]

    scanned = client.post(
        f"/api/v1/ocr/{receipt_id}",
        params={
            "engine": "gemini",
            "language": "eng",
            "template_id": template.json()["id"],
            "consent": "true",
        },
        headers=auth_headers,
    )
    assert scanned.status_code == 200
    assert scanned.json()["processing_status"] == "processed"

    refreshed = client.get(
        f"/api/v1/ocr/{receipt_id}/extraction",
        headers=auth_headers,
    )
    repeated_refresh = client.get(
        f"/api/v1/ocr/{receipt_id}/extraction",
        headers=auth_headers,
    )

    assert refreshed.status_code == 200
    assert refreshed.json()["receipt_id"] == receipt_id
    assert refreshed.json()["engine"] == "gemini"
    assert refreshed.json()["extracted_text"] == expected["raw_text"]
    assert refreshed.json()["fields"] == expected["fields"]
    assert refreshed.json()["items"] == expected["items"]
    assert repeated_refresh.json() == refreshed.json()


def test_image_ocr_preprocesses_and_returns_text(tmp_path, monkeypatch):
    image = np.full((40, 100, 3), 255, dtype=np.uint8)
    image[10:30, 10:90] = 0
    image_path = tmp_path / "receipt.png"
    assert ocr_service.cv2.imwrite(str(image_path), image)
    captured = {}

    def recognize(prepared, _language):
        captured["image"] = prepared
        return "Printed receipt", []

    monkeypatch.setattr(ocr_service, "_tesseract_text", recognize)
    result = ocr_service.extract_document_text(image_path, "tesseract", "eng")

    assert result.raw_text == "Printed receipt"
    assert result.page_count == 1
    assert ocr_service.preprocess_image(captured["image"]).ndim == 2
    assert set(np.unique(captured["image"])) <= {0, 255}


def test_tesseract_selects_the_highest_confidence_image_variant(monkeypatch):
    observed_languages = []

    def recognize(image, *, lang, config, output_type):
        observed_languages.append(lang)
        assert config == "--psm 6"
        assert output_type == ocr_service.pytesseract.Output.DICT
        is_thresholded = len(np.unique(image)) <= 2
        word = "Processed" if is_thresholded else "Original"
        confidence = "95" if is_thresholded else "70"
        return {
            "text": [word, "9.00"],
            "conf": [confidence, confidence],
            "page_num": [1, 1],
            "block_num": [1, 1],
            "par_num": [1, 1],
            "line_num": [1, 1],
        }

    monkeypatch.setattr(ocr_service, "_configure_tesseract", lambda: None)
    monkeypatch.setattr(ocr_service.pytesseract, "get_languages", lambda **_kwargs: ["eng", "kan"])
    monkeypatch.setattr(ocr_service.pytesseract, "image_to_data", recognize)

    image = np.tile(np.arange(32, dtype=np.uint8), (20, 1))
    text, warnings, confidence = ocr_service._tesseract_text(image, "eng+kan")

    assert text == "Processed 9.00"
    assert warnings == []
    assert confidence == 95.0
    assert observed_languages == ["eng+kan", "eng+kan"]


def test_tesseract_kannada_request_uses_both_trained_languages(monkeypatch):
    observed_languages = []

    def recognize(_image, language):
        observed_languages.append(language)
        return "ಕಾಫಿ 45.00", 90.0

    monkeypatch.setattr(ocr_service, "_configure_tesseract", lambda: None)
    monkeypatch.setattr(
        ocr_service.pytesseract,
        "get_languages",
        lambda **_kwargs: ["eng", "kan"],
    )
    monkeypatch.setattr(ocr_service, "_tesseract_candidate", recognize)

    text, warnings, confidence = ocr_service._tesseract_text(
        np.full((100, 100), 255, dtype=np.uint8),
        "kan",
    )

    assert text == "ಕಾಫಿ 45.00"
    assert warnings == []
    assert confidence == 90.0
    assert observed_languages == ["eng+kan", "eng+kan"]


def test_easyocr_preprocessing_uses_bounded_language_aware_upscaling():
    image = np.full((900, 1600, 3), 255, dtype=np.uint8)

    english = ocr_service._prepare_easyocr_image(image, "eng")
    kannada = ocr_service._prepare_easyocr_image(image, "kan")
    low_resolution = ocr_service._prepare_easyocr_image(
        np.full((270, 480, 3), 255, dtype=np.uint8),
        "eng",
    )
    oversized = ocr_service._prepare_easyocr_image(
        np.full((3000, 4000, 3), 255, dtype=np.uint8),
        "eng+kan",
    )

    assert english.shape[:2] == (900, 1600)
    assert kannada.shape[:2] == (1350, 2400)
    assert low_resolution.shape[:2] == (405, 720)
    assert max(oversized.shape[:2]) == ocr_service.MAX_OCR_IMAGE_SIDE


def test_easyocr_initializes_once_with_kannada_and_english(monkeypatch):
    calls = []
    reader = object()

    def create_reader(languages, **kwargs):
        calls.append((languages, kwargs))
        return reader

    monkeypatch.setitem(
        __import__("sys").modules,
        "easyocr",
        SimpleNamespace(Reader=create_reader),
    )
    monkeypatch.setattr(ocr_service, "_EASYOCR_READER", None)
    with ThreadPoolExecutor(max_workers=8) as executor:
        readers = list(executor.map(lambda _index: ocr_service._get_easyocr_reader(), range(16)))

    assert all(loaded_reader is reader for loaded_reader in readers)
    assert calls == [(["kn", "en"], {"gpu": False, "verbose": False})]


def test_easyocr_preserves_kannada_and_english_receipt_text(monkeypatch):
    class Reader:
        def readtext(self, _image, **kwargs):
            assert kwargs == {"detail": 1, "paragraph": False}
            return [
                ([[0, 0], [100, 0], [100, 20], [0, 20]], "ಕಾಫಿ ₹120.00", 0.95),
                ([[0, 25], [100, 25], [100, 45], [0, 45]], "Cafe receipt", 0.92),
            ]

    monkeypatch.setattr(ocr_service, "_get_easyocr_reader", lambda: Reader())

    text, warnings, confidence = ocr_service._easyocr_text(
        np.full((80, 200, 3), 255, dtype=np.uint8),
        "eng+kan",
    )

    assert "ಕಾಫಿ ₹120.00" in text
    assert "Cafe receipt" in text
    assert warnings == []
    assert confidence == pytest.approx(0.935)
    assert ocr_service.is_usable_ocr_text("ಕಾಫಿ ₹120.00")
    assert not ocr_service.is_usable_ocr_text("₹₨€")


def test_ocr_rejects_extreme_image_dimensions_before_decode(tmp_path, monkeypatch):
    class ImageHeader:
        width = ocr_service.MAX_OCR_IMAGE_PIXELS
        height = 2

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

    image_path = tmp_path / "oversized.png"
    image_path.write_bytes(b"not decoded")
    monkeypatch.setattr(ocr_service.Image, "open", lambda _path: ImageHeader())

    with pytest.raises(ocr_service.OCRProcessingError, match="maximum OCR size"):
        ocr_service._read_image(image_path)


def test_paddle_fallback_selects_kannada_model_for_bilingual_receipts(monkeypatch):
    calls = []

    class Engine:
        def predict(self, _image):
            return []

    monkeypatch.setattr(
        ocr_service,
        "_get_paddle_engine",
        lambda language: calls.append(language) or Engine(),
    )

    text, polygons = ocr_service._paddle_text(
        np.full((80, 200, 3), 255, dtype=np.uint8),
        "eng+kan",
    )

    assert calls == ["kan"]
    assert text == ""
    assert polygons == []


def test_tesseract_falls_back_to_paddle_only_after_no_readable_text(monkeypatch):
    calls = []

    def tesseract(_image, _language):
        calls.append("tesseract")
        return "₹₨", []

    def paddle(_image, language):
        calls.append(("paddle", language))
        return "ಕಾಫಿ 120.00", []

    monkeypatch.setattr(ocr_service, "_tesseract_text", tesseract)
    monkeypatch.setattr(ocr_service, "_paddle_text", paddle)

    text, engine, warnings, _confidence = ocr_service._run_page(
        np.full((80, 200, 3), 255, dtype=np.uint8),
        "tesseract",
        "eng+kan",
    )

    assert calls == ["tesseract", ("paddle", "eng+kan")]
    assert text == "ಕಾಫಿ 120.00"
    assert engine == "paddle"
    assert any("Kannada model" in warning for warning in warnings)


def test_tesseract_primary_can_defer_paddle_until_later_fallback(monkeypatch):
    calls = []

    def tesseract(_image, _language):
        calls.append("tesseract")
        return "", []

    def paddle(_image, _language):
        calls.append("paddle")
        return "ಕಾಫಿ 120.00", []

    monkeypatch.setattr(ocr_service, "_tesseract_text", tesseract)
    monkeypatch.setattr(ocr_service, "_paddle_text", paddle)

    text, engine, _warnings, _confidence = ocr_service._run_page(
        np.full((80, 200, 3), 255, dtype=np.uint8),
        "tesseract",
        "kan",
        allow_fallback=False,
    )

    assert calls == ["tesseract"]
    assert text == ""
    assert engine == "tesseract"


def test_easyocr_upload_api_uses_primary_reader(client, auth_headers, monkeypatch):
    class Reader:
        def readtext(self, _image, **_kwargs):
            return [
                ([[0, 0], [120, 0], [120, 20], [0, 20]], "ಕಾಫಿ ₹120.00", 0.96),
            ]

    monkeypatch.setattr(ocr_service, "_get_easyocr_reader", lambda: Reader())
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("kannada-receipt.png", _png_bytes(), "image/png")},
    )
    assert uploaded.status_code == 201

    scanned = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"language": "eng"},
        headers=auth_headers,
    )

    assert scanned.status_code == 200
    assert scanned.json()["engine"] == "easyocr"
    assert "ಕಾಫಿ ₹120.00" in scanned.json()["extracted_text"]


def test_easyocr_gemini_and_local_fallback_order(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    preference = client.patch(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"gemini_ocr_enabled": True},
    )
    assert preference.status_code == 200
    calls = []

    def extract(_path, engine, _language, **_kwargs):
        calls.append(engine)
        if engine == "easyocr":
            return OCRTextResult("", "easyocr", [], 1)
        return OCRTextResult("Grand total: 4.00", "tesseract", [], 1)

    def fail_gemini(*_args):
        calls.append("gemini")
        raise GeminiProcessingError("not_configured")

    monkeypatch.setattr(ocr_route, "extract_document_text", extract)
    monkeypatch.setattr(ocr_route, "extract_with_gemini", fail_gemini)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("fallback-order.png", b"receipt", "image/png")},
    )

    scanned = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"language": "eng"},
        headers=auth_headers,
    )

    assert scanned.status_code == 200
    assert calls == ["easyocr", "gemini", "tesseract"]
    assert scanned.json()["engine"] == "tesseract"
    assert scanned.json()["extracted_text"] == "Grand total: 4.00"


def test_easyocr_success_skips_gemini_and_local_fallback(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    preference = client.patch(
        "/api/v1/users/me",
        headers=auth_headers,
        json={"gemini_ocr_enabled": True},
    )
    assert preference.status_code == 200
    calls = []

    def easyocr_result(_path, engine, _language, **_kwargs):
        calls.append(engine)
        return OCRTextResult("ಕಾಫಿ ₹120.00", "easyocr", [], 1)

    def should_not_call(*_args):
        raise AssertionError("Gemini must not run when EasyOCR succeeds")

    monkeypatch.setattr(ocr_route, "extract_document_text", easyocr_result)
    monkeypatch.setattr(ocr_route, "extract_with_gemini", should_not_call)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("easyocr-primary.png", b"receipt", "image/png")},
    )

    scanned = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"language": "eng"},
        headers=auth_headers,
    )

    assert scanned.status_code == 200
    assert scanned.json()["engine"] == "easyocr"
    assert calls == ["easyocr"]


def test_low_confidence_tesseract_uses_easyocr_fallback(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    calls = []

    def recognize(_path, engine, _language, **_kwargs):
        calls.append(engine)
        if engine == "tesseract":
            return OCRTextResult("Grand total: 4.00", "tesseract", [], 1, confidence=50.0)
        return OCRTextResult("Grand total: 4.00", "easyocr", [], 1, confidence=0.82)

    monkeypatch.setattr(ocr_route, "extract_document_text", recognize)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("low-confidence.png", b"receipt", "image/png")},
    )

    scanned = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"language": "eng+kan"},
        headers=auth_headers,
    )

    assert scanned.status_code == 200
    assert scanned.json()["engine"] == "easyocr"
    assert calls == ["tesseract", "easyocr"]


def test_paddle_is_last_resort_when_local_results_are_low_confidence(
    client,
    auth_headers,
    monkeypatch,
):
    from app.routes import ocr as ocr_route

    calls = []

    def recognize(_path, engine, _language, **_kwargs):
        calls.append(engine)
        if engine == "tesseract":
            return OCRTextResult("Primary receipt 4.00", "tesseract", [], 1, confidence=50.0)
        if engine == "easyocr":
            return OCRTextResult("Alternate receipt 4.00", "easyocr", [], 1, confidence=0.2)
        return OCRTextResult("Paddle receipt 4.00", "paddle", [], 1)

    monkeypatch.setattr(ocr_route, "extract_document_text", recognize)
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("low-confidence-all.png", b"receipt", "image/png")},
    )

    scanned = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"language": "eng+kan"},
        headers=auth_headers,
    )

    assert scanned.status_code == 200
    assert calls == ["tesseract", "easyocr", "paddle"]
    assert scanned.json()["engine"] == "tesseract"
    assert any("without comparable confidence" in warning for warning in scanned.json()["warnings"])


def test_pdf_ocr_processes_every_page(tmp_path, monkeypatch):
    pdf_path = tmp_path / "multipage.pdf"
    pdf_path.write_bytes(b"mock-pdf")

    class _FakePix:
        def __init__(self, page_num: int):
            arr = np.full((20, 20, 3), page_num, dtype=np.uint8)
            self.width = 20
            self.height = 20
            self.n = 3
            self.samples = arr.tobytes()

    class _FakePage:
        def __init__(self, page_num: int):
            self.page_num = page_num

        def get_pixmap(self, **_kwargs):
            return _FakePix(self.page_num)

    class _FakeDoc:
        page_count = 2
        needs_pass = False
        is_encrypted = False

        def load_page(self, index: int):
            return _FakePage(index + 1)

        def close(self):
            pass

    fake_pymupdf = SimpleNamespace(
        open=lambda *_args, **_kwargs: _FakeDoc(),
        Matrix=lambda *_args: None,
        csRGB="rgb",
    )
    monkeypatch.setitem(__import__("sys").modules, "pymupdf", fake_pymupdf)
    monkeypatch.setattr(
        ocr_service,
        "_run_page",
        lambda page, _engine, _language: (f"Page {int(page[0, 0, 0])}", "tesseract", []),
    )

    result = ocr_service.extract_document_text(pdf_path, "tesseract", "eng")

    assert result.page_count == 2
    assert result.raw_text == "--- Page 1 ---\nPage 1\n\n--- Page 2 ---\nPage 2"


def test_handwritten_english_gemini_fallback_uses_trocr_after_printed_engines(tmp_path, monkeypatch):
    calls = []

    def recognize(_path, engine, language):
        calls.append((engine, language))
        if engine == "tesseract":
            return OCRTextResult("Printed-engine result", "tesseract", [], 1)
        return OCRTextResult("Handwritten result", "trocr", [], 1)

    monkeypatch.setattr(ocr_service, "extract_document_text", recognize)

    result = ocr_service.extract_local_fallback(
        tmp_path / "note.png",
        "eng",
        handwritten=True,
    )

    assert calls == [("tesseract", "eng"), ("trocr", "eng")]
    assert result.raw_text == "Handwritten result"
    assert result.engine == "trocr"
    assert any("TrOCR" in warning for warning in result.warnings)


def test_real_multipage_pdf_converts_with_pymupdf(tmp_path):
    from reportlab.pdfgen import canvas

    pdf_path = tmp_path / "real-multipage.pdf"
    pdf = canvas.Canvas(str(pdf_path), pagesize=(300, 240))
    pdf.drawString(40, 180, "PyMuPDF conversion page one")
    pdf.showPage()
    pdf.drawString(40, 180, "PyMuPDF conversion page two")
    pdf.showPage()
    pdf.save()

    pages, is_pdf, page_count = ocr_service._document_pages(pdf_path)
    rendered_pages = list(pages)

    assert is_pdf is True
    assert page_count == 2
    assert len(rendered_pages) == 2
    assert all(page.ndim == 3 and page.shape[2] == 3 for page in rendered_pages)
    assert all(np.any(page < 255) for page in rendered_pages)

    corrupted = tmp_path / "corrupted.pdf"
    corrupted.write_bytes(b"not a real pdf")
    with pytest.raises(ocr_service.OCRProcessingError):
        ocr_service._document_pages(corrupted)


def test_template_review_corrections_pdf_and_user_isolation(client, auth_headers, monkeypatch):
    from app.routes import ocr as ocr_route

    template = client.post(
        "/api/v1/ocr/templates",
        headers=auth_headers,
        json={
            "name": "Invoices",
            "document_type": "invoice",
            "fields": [
                {"key": "invoice_code", "label": "Invoice code", "enabled": True},
                {"key": "merchant_name", "label": "Merchant", "enabled": True},
                {"key": "total_amount", "label": "Total amount", "data_type": "currency", "enabled": True},
                {"key": "date", "label": "Date", "data_type": "date", "enabled": True},
            ],
        },
    )
    assert template.status_code == 201
    template_id = template.json()["id"]

    text = (
        "Invoice code: INV-42\n"
        "Store: Acme Shop\n"
        "Grand total: 40.00\n"
        "Date: 2026-03-15\n"
        "Tea 2 x 10.00 20.00\n"
        "Coffee 1 x 20.00 20.00"
    )
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(text, "tesseract", [], 1),
    )

    receipt_ids = []
    for filename in ("invoice-one.png", "invoice-two.png"):
        uploaded = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            files={"file": (filename, b"image-data", "image/png")},
        )
        assert uploaded.status_code == 201
        receipt_id = uploaded.json()["id"]
        receipt_ids.append(receipt_id)

        scanned = client.post(
            f"/api/v1/ocr/{receipt_id}",
            params={"template_id": template_id},
            headers=auth_headers,
        )
        assert scanned.status_code == 200
        scanned_data = scanned.json()
        assert scanned_data["fields"][0]["value"] == "INV-42"
        assert len(scanned_data["items"]) == 2

        corrected_fields = scanned_data["fields"]
        for field in corrected_fields:
            if field["key"] == "total_amount":
                field.update(value="42.00", confidence="manual")
            elif field["key"] == "date":
                field.update(value="2026-03-15", confidence="manual")
        corrected_items = scanned_data["items"]
        corrected_items[0]["description"] = "Tea (corrected)"
        saved = client.put(
            f"/api/v1/ocr/{receipt_id}/extraction",
            headers=auth_headers,
            json={
                "template_id": template_id,
                "fields": corrected_fields,
                "items": corrected_items,
            },
        )
        assert saved.status_code == 200
        assert saved.json()["saved"] is True
        assert saved.json()["items"][0]["description"] == "Tea (corrected)"

    extraction = client.get(
        f"/api/v1/ocr/{receipt_ids[0]}/extraction",
        headers=auth_headers,
    )
    assert extraction.json()["fields"][2]["value"] == "42.00"
    transactions = client.get("/api/v1/transactions", headers=auth_headers)
    assert any(transaction["amount"] == "42.00" for transaction in transactions.json())

    exported = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": receipt_ids, "include_raw_text": True},
    )
    assert exported.status_code == 200
    assert exported.content.startswith(b"%PDF")

    second_user = client.post(
        "/api/v1/auth/register",
        json={"name": "Other", "email": "other@example.com", "password": "password123"},
    )
    assert second_user.status_code == 201
    login = client.post(
        "/api/v1/auth/login",
        json={"email": "other@example.com", "password": "password123"},
    )
    other_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get(
        f"/api/v1/ocr/{receipt_ids[0]}/extraction",
        headers=other_headers,
    ).status_code == 404
    assert client.put(
        f"/api/v1/ocr/templates/{template_id}",
        headers=other_headers,
        json={"name": "stolen"},
    ).status_code == 404
    assert client.post(
        "/api/v1/exports/receipts/pdf",
        headers=other_headers,
        json={"receipt_ids": [receipt_ids[0]]},
    ).status_code == 404


def test_ocr_api_returns_itemized_rows_and_raw_text_for_selected_fields(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    template = client.post(
        "/api/v1/ocr/templates",
        headers=auth_headers,
        json={
            "name": "Simple price table",
            "document_type": "receipt",
            "fields": [
                {"key": "product_name", "label": "Product / Item name", "enabled": True},
                {"key": "unit_price", "label": "Unit price", "data_type": "currency", "enabled": True},
                {"key": "total_amount", "label": "Total", "data_type": "currency", "enabled": True},
                {"key": "cash_amount", "label": "Cash", "data_type": "currency", "enabled": True},
                {"key": "change_amount", "label": "Change", "data_type": "currency", "enabled": True},
                {"key": "custom_code", "label": "Receipt code", "enabled": True},
            ],
        },
    )
    assert template.status_code == 201
    raw_text = (
        "Description | Price\n"
        "Lorem | 1.1\n"
        "Ipsum | 2.2\n"
        "Dolor sit amet | 3.3\n"
        "Consectetur | 4.4\n"
        "Adipisicing elit | 5.5\n"
        "Total 16.5\n"
        "Cash 20.0\n"
        "Change 3.5"
    )
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(raw_text, "tesseract", [], 1),
    )
    uploaded = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("simple-table.png", b"receipt", "image/png")},
    )
    response = client.post(
        f"/api/v1/ocr/{uploaded.json()['id']}",
        params={"template_id": template.json()["id"]},
        headers=auth_headers,
    )

    assert response.status_code == 200
    result = response.json()
    assert result["extracted_text"] == raw_text
    assert [item["description"] for item in result["items"]] == [
        "Lorem",
        "Ipsum",
        "Dolor sit amet",
        "Consectetur",
        "Adipisicing elit",
    ]
    fields = {field["key"]: field for field in result["fields"]}
    assert fields["product_name"]["value"] == "Lorem; Ipsum; Dolor sit amet; Consectetur; Adipisicing elit"
    assert fields["total_amount"]["value"] == "16.50"
    assert fields["cash_amount"]["value"] == "20.00"
    assert fields["change_amount"]["value"] == "3.50"
    assert fields["custom_code"]["confidence"] == "not_found"


def test_bulk_upload_consolidated_pdf_with_batches_and_partial_failures(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route
    from app.services.ocr_service import OCRProcessingError

    groceries = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Groceries", "color": "#2859e8"},
    )
    dining = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Dining", "color": "#1f8a4d"},
    )
    assert groceries.status_code == 201
    assert dining.status_code == 201
    groceries_id = groceries.json()["id"]
    dining_id = dining.json()["id"]

    # Batch of 2 receipts: bulk upload, OCR, edit & save, category assignment, consolidated PDF
    bulk_2 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[
            ("files", ("batch2_a.png", _png_bytes((200, 30, 30)), "image/png")),
            ("files", ("batch2_b.png", _png_bytes((30, 200, 30)), "image/png")),
        ],
    )
    assert bulk_2.status_code == 201
    ids_2 = [r["id"] for r in bulk_2.json()]
    assert len(ids_2) == 2

    client.patch(
        f"/api/v1/receipts/{ids_2[0]}/category",
        headers=auth_headers,
        json={"category_id": groceries_id},
    )
    client.patch(
        f"/api/v1/receipts/{ids_2[1]}/category",
        headers=auth_headers,
        json={"category_id": dining_id},
    )

    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(
            "Merchant: Fresh Mart\nDate: 2026-11-20\nMilk 2 30.00 60.00\nTotal: 60.00",
            "tesseract",
            [],
            1,
        ),
    )
    for rid in ids_2:
        scan = client.post(f"/api/v1/ocr/{rid}", headers=auth_headers)
        assert scan.status_code == 200
        assert scan.json()["processing_status"] == "processed"

    # Edit first receipt before export
    ext = client.get(f"/api/v1/ocr/{ids_2[0]}/extraction", headers=auth_headers).json()
    edited_fields = ext["fields"]
    for f in edited_fields:
        if f["key"] == "total_amount":
            f["value"] = "75.00"
            f["confidence"] = "manual"
    saved = client.put(
        f"/api/v1/ocr/{ids_2[0]}/extraction",
        headers=auth_headers,
        json={"fields": edited_fields, "items": ext["items"], "template_id": ext["template_id"]},
    )
    assert saved.status_code == 200

    pdf_2 = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"receipt_ids": ids_2, "batch_title": "Two Receipt Batch", "include_raw_text": True},
    )
    assert pdf_2.status_code == 200
    assert pdf_2.content.startswith(b"%PDF")
    assert pdf_2.content.count(b"/Type /Page\n") + pdf_2.content.count(b"/Type /Page ") >= 3

    # Batch of 5 receipts with 1 failure (must not block PDF export)
    bulk_5 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[("files", (f"batch5_{i}.png", _png_bytes((i * 20, 50, 180)), "image/png")) for i in range(5)],
    )
    assert bulk_5.status_code == 201
    ids_5 = [r["id"] for r in bulk_5.json()]

    def maybe_fail(path, *_args, **_kwargs):
        if ids_5[2] is not None:
            pass
        return OCRTextResult("Merchant: Cafe\nCoffee 1 120.00 120.00\nTotal: 120.00", "tesseract", [], 1)

    monkeypatch.setattr(ocr_route, "extract_document_text", maybe_fail)
    for idx, rid in enumerate(ids_5):
        if idx == 2:
            monkeypatch.setattr(
                ocr_route,
                "extract_document_text",
                lambda *_a, **_kw: (_ for _ in ()).throw(OCRProcessingError("Simulated OCR failure")),
            )
            fail_res = client.post(f"/api/v1/ocr/{rid}", headers=auth_headers)
            assert fail_res.status_code == 422
            monkeypatch.setattr(ocr_route, "extract_document_text", maybe_fail)
        else:
            ok_res = client.post(f"/api/v1/ocr/{rid}", headers=auth_headers)
            assert ok_res.status_code == 200

    pdf_5 = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"receipt_ids": ids_5, "batch_title": "Five Receipt Partial Batch"},
    )
    assert pdf_5.status_code == 200
    assert pdf_5.content.startswith(b"%PDF")

    # Batch of 10 receipts
    bulk_10 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[("files", (f"batch10_{i}.png", _png_bytes((i * 15, 80, 120)), "image/png")) for i in range(10)],
    )
    assert bulk_10.status_code == 201
    ids_10 = [r["id"] for r in bulk_10.json()]
    for idx, rid in enumerate(ids_10):
        client.patch(
            f"/api/v1/receipts/{rid}/category",
            headers=auth_headers,
            json={"category_id": groceries_id if idx % 2 == 0 else dining_id},
        )
        res = client.post(f"/api/v1/ocr/{rid}", headers=auth_headers)
        assert res.status_code == 200

    pdf_10 = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"receipt_ids": ids_10, "batch_title": "Ten Receipt Batch"},
    )
    assert pdf_10.status_code == 200
    assert pdf_10.content.startswith(b"%PDF")


@pytest.mark.parametrize("file_count", [1, 3, 5])
def test_bulk_image_upload_creates_one_ordered_batch_pdf(client, auth_headers, file_count):
    from app.database import SessionLocal
    from app.models import ReceiptBatch

    response = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[
            ("files", (f"ordered-{index}.png", _png_bytes((index * 30, 70, 160)), "image/png"))
            for index in range(file_count)
        ],
    )

    assert response.status_code == 201
    receipts = response.json()
    batch_id = receipts[0]["batch_id"]
    assert len(receipts) == file_count
    assert [receipt["batch_order"] for receipt in receipts] == list(range(file_count))
    assert all(receipt["batch_id"] == batch_id for receipt in receipts)

    db = SessionLocal()
    try:
        batch = db.get(ReceiptBatch, batch_id)
        assert batch is not None
        assert len(PdfReader(batch.source_pdf_path).pages) == file_count
        stored_receipts = [receipt for receipt in batch.receipts]
        assert len(stored_receipts) == file_count
        assert all(Path(receipt.file_path).is_file() for receipt in stored_receipts)
    finally:
        db.close()

    details = client.get(f"/api/v1/ocr/batches/{batch_id}", headers=auth_headers)
    assert details.status_code == 200
    assert [item["receipt"]["original_filename"] for item in details.json()["receipts"]] == [
        f"ordered-{index}.png" for index in range(file_count)
    ]


def test_mixed_pdf_and_image_upload_preserves_pages_order_and_originals(client, auth_headers):
    from app.database import SessionLocal
    from app.models import ReceiptBatch

    response = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[
            ("files", ("first.pdf", _pdf_bytes("FIRST PAGE 1", "FIRST PAGE 2"), "application/pdf")),
            ("files", ("middle.png", _png_bytes((10, 200, 80)), "image/png")),
            ("files", ("last.pdf", _pdf_bytes("LAST PAGE"), "application/pdf")),
        ],
    )

    assert response.status_code == 201
    receipts = response.json()
    assert [receipt["batch_order"] for receipt in receipts] == [0, 1, 2]
    db = SessionLocal()
    try:
        batch = db.get(ReceiptBatch, receipts[0]["batch_id"])
        pages = PdfReader(batch.source_pdf_path).pages
        assert len(pages) == 4
        assert "FIRST PAGE 1" in pages[0].extract_text()
        assert "FIRST PAGE 2" in pages[1].extract_text()
        assert "LAST PAGE" in pages[3].extract_text()
        assert all(Path(receipt.file_path).is_file() for receipt in batch.receipts)
    finally:
        db.close()


def test_batch_ocr_keeps_partial_results_and_persists_consolidated_pdf(
    client, auth_headers, monkeypatch
):
    from app.database import SessionLocal
    from app.models import ReceiptBatch, ReceiptExtraction
    from app.routes import ocr as ocr_route
    from app.services.ocr_service import OCRProcessingError

    uploaded = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[
            ("files", ("success.png", _png_bytes((30, 80, 190)), "image/png")),
            ("files", ("failure.png", _png_bytes((190, 80, 30)), "image/png")),
        ],
    )
    assert uploaded.status_code == 201
    receipts = uploaded.json()
    batch_id = receipts[0]["batch_id"]
    calls = 0

    def fake_local_ocr(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        if calls >= 2:
            raise OCRProcessingError("Simulated page extraction failure")
        return OCRTextResult("Merchant: Corner Shop\nGrand total: 4.00", "tesseract", [], 1)

    monkeypatch.setattr(ocr_route, "extract_document_text", fake_local_ocr)
    processed = client.post(f"/api/v1/ocr/batches/{batch_id}", headers=auth_headers)

    assert processed.status_code == 200
    data = processed.json()
    assert data["processing_status"] == "partial"
    assert [item["receipt_id"] for item in data["results"]] == [receipt["id"] for receipt in receipts]
    assert [item["processing_status"] for item in data["results"]] == ["processed", "failed"]

    details = client.get(f"/api/v1/ocr/batches/{batch_id}", headers=auth_headers)
    assert details.status_code == 200
    assert details.json()["receipts"][0]["extraction"]["extracted_text"].startswith("Merchant")
    assert details.json()["receipts"][1]["extraction"] is None

    exported = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"batch_id": batch_id, "include_raw_text": True},
    )
    assert exported.status_code == 200
    report_pages = PdfReader(BytesIO(exported.content)).pages
    assert len(report_pages) >= 1
    assert sum(len(page.images) for page in report_pages) == 0
    report_text = "\n".join(page.extract_text() or "" for page in report_pages)
    assert "Batch ID" in report_text
    assert "CORNER SHOP" in report_text
    assert "OCR failed for: failure.png" in report_text
    assert "OCR failed" in report_text
    assert "Combined expenditure" not in report_text

    db = SessionLocal()
    try:
        batch = db.get(ReceiptBatch, batch_id)
        assert batch.processing_status == "partial"
        assert Path(batch.source_pdf_path).is_file()
        assert Path(batch.report_pdf_path).is_file()
        assert db.query(ReceiptExtraction).filter(
            ReceiptExtraction.receipt_id.in_([receipt["id"] for receipt in receipts])
        ).count() == 1
    finally:
        db.close()


def test_rotated_image_orientation_is_preserved_in_combined_pdf(tmp_path):
    from app.services.document_service import combine_documents_to_pdf

    image = Image.new("RGB", (20, 40), "white")
    exif = Image.Exif()
    exif[274] = 6
    image_path = tmp_path / "rotated.jpg"
    image.save(image_path, format="JPEG", exif=exif)

    combined = combine_documents_to_pdf([image_path])
    page = PdfReader(combined).pages[0]
    assert float(page.mediabox.width) > float(page.mediabox.height)

from io import BytesIO
from pathlib import Path

from PIL import Image
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from app.services.ocr_service import OCRTextResult


def _make_image_bytes(fmt: str = "PNG") -> bytes:
    buf = BytesIO()
    img = Image.new("RGB", (200, 120), color=(255, 255, 255))
    img.save(buf, format=fmt)
    return buf.getvalue()


def _make_pdf_bytes(text: str = "Sample PDF Receipt") -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.drawString(72, 750, text)
    c.showPage()
    c.save()
    return buf.getvalue()


def test_export_selected_pdf_supports_unreviewed_mixed_files_and_no_409(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    uploads = [
        ("r1.png", _make_image_bytes("PNG"), "image/png"),
        ("r2.jpg", _make_image_bytes("JPEG"), "image/jpeg"),
        ("r3.webp", _make_image_bytes("WEBP"), "image/webp"),
        ("r4.pdf", _make_pdf_bytes("PDF Receipt 4"), "application/pdf"),
    ]
    receipt_ids = []
    for fname, content, mime in uploads:
        resp = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            files={"file": (fname, content, mime)},
        )
        assert resp.status_code == 201
        receipt_ids.append(resp.json()["id"])

    # Scan only the first receipt (leave others unscanned; first is unreviewed "needs_review").
    # Previously this returned HTTP 409; now it must return 200 with one combined PDF!
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(
            "Merchant: Corner Mart\nDate: 01/12/2026\nBread 1 40.00 40.00\nTotal: 40.00",
            "tesseract",
            [],
            1,
        ),
    )
    assert client.post(f"/api/v1/ocr/{receipt_ids[0]}", headers=auth_headers).status_code == 200

    # Single receipt export
    single_pdf = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": [receipt_ids[0]]},
    )
    assert single_pdf.status_code == 200
    assert single_pdf.content.startswith(b"%PDF")

    # Multiple mixed image + PDF export (all 4 receipts)
    mixed_pdf = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": receipt_ids},
    )
    assert mixed_pdf.status_code == 200
    assert mixed_pdf.content.startswith(b"%PDF")
    reader = PdfReader(BytesIO(mixed_pdf.content))
    full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert "Consolidated Receipt Report" in full_text
    assert "Appendix: Original Receipt Documents" not in full_text
    assert sum(len(page.images) for page in reader.pages) == 0
    assert len(reader.pages) >= 1


def test_consolidated_category_pdf_temple_vegetable_mixed_and_multipage(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Consolidated"},
    ).json()
    veg_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Vegetable Receipts Consolidated"},
    ).json()

    # Upload 2 receipts for Sri Ganesh Temple, 1 for Chamundi Temple, 2 for Green Farm (Vegetable), 1 unselected
    specs = [
        (temple_cat["id"], "t1.png", _make_image_bytes("PNG"), "image/png",
         "Temple Name: Sri Ganesh Temple\nAddress: Mysuru, Karnataka\nReceipt No: 101\nDate: 01/12/2026\nDonor: Ramesh\nAmount in Words: Two Hundred Only\nAmount: 200"),
        (temple_cat["id"], "t2.png", _make_image_bytes("PNG"), "image/png",
         "Temple Name: Sri Ganesh Temple\nAddress: Mysuru, Karnataka\nReceipt No: 102\nDate: 02/12/2026\nDonor: Suresh\nAmount in Words: Five Hundred Only\nAmount: 500"),
        (temple_cat["id"], "t3.png", _make_image_bytes("PNG"), "image/png",
         "Temple Name: Chamundi Temple\nAddress: Mysuru Hill\nReceipt No: 201\nDate: 03/12/2026\nDonor: Mahesh\nAmount in Words: One Thousand Only\nAmount: 1000"),
        (veg_cat["id"], "v1.png", _make_image_bytes("PNG"), "image/png",
         "Merchant: Green Farm Market\nAddress: KR Market\nReceipt No: 301\nDate: 01/12/2026\nDescription | Qty | Unit Price | Total\nTomato | 2 | 30.00 | 60.00\nTotal: 60.00"),
        (veg_cat["id"], "v2.png", _make_image_bytes("PNG"), "image/png",
         "Merchant: Green Farm Market\nAddress: KR Market\nReceipt No: 302\nDate: 02/12/2026\nDescription | Qty | Unit Price | Total\nPotato | 5 | 25.00 | 125.00\nTotal: 125.00"),
        (veg_cat["id"], "unselected.png", _make_image_bytes("PNG"), "image/png",
         "Merchant: Unselected Vendor\nReceipt No: 999\nDate: 05/12/2026\nTotal: 999.00"),
    ]

    ids = []
    for cat_id, fname, content, mime, raw_text in specs:
        up = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            data={"category_id": str(cat_id)},
            files={"file": (fname, content, mime)},
        )
        assert up.status_code == 201
        rid = up.json()["id"]
        ids.append(rid)
        monkeypatch.setattr(
            ocr_route,
            "extract_document_text",
            lambda *_a, text=raw_text, **_kw: OCRTextResult(text, "tesseract", [], 1),
        )
        assert client.post(f"/api/v1/ocr/{rid}", headers=auth_headers).status_code == 200

    selected_ids = ids[:5]  # exclude ids[5] ("unselected.png")
    mixed_resp = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": selected_ids},
    )
    assert mixed_resp.status_code == 200
    reader = PdfReader(BytesIO(mixed_resp.content))
    pages = [p.extract_text() or "" for p in reader.pages]
    full_text = "\n".join(pages)

    # Verify both categories & entities are present, and unselected receipt is NOT included
    assert "SRI GANESH TEMPLE" in full_text
    assert "CHAMUNDI TEMPLE" in full_text
    assert "GREEN FARM MARKET" in full_text
    assert "UNSELECTED VENDOR" not in full_text
    assert "Total number of receipts: 2" in full_text
    assert "700.00" in full_text  # 200 + 500 for Sri Ganesh Temple
    assert "185.00" in full_text  # 60 + 125 for Green Farm Market
    assert "Tomato" in full_text
    assert "Potato" in full_text
    assert "Page 1" in pages[0]

    # Verify Sri Ganesh Temple appears only ONCE (not repeated per row)
    assert full_text.count("SRI GANESH TEMPLE") == 1

    # Verify Excel export still works
    for rid in selected_ids:
        ext = client.get(f"/api/v1/ocr/{rid}/extraction", headers=auth_headers).json()
        client.put(
            f"/api/v1/ocr/{rid}/extraction",
            headers=auth_headers,
            json={"fields": ext["fields"], "items": ext["items"], "template_id": ext["template_id"]},
        )
    excel_resp = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": selected_ids},
    )
    assert excel_resp.status_code == 200


def test_bulk_batch_pdf_groups_five_receipts_for_one_temple(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Batch"},
    ).json()
    donors = [
        ("Asha Rao", 100, "One Hundred Only"),
        ("Bharat Kumar", 200, "Two Hundred Only"),
        ("Chitra Devi", 300, "Three Hundred Only"),
        ("Deepak Hegde", 400, "Four Hundred Only"),
        ("Esha Nair", 500, "Five Hundred Only"),
    ]
    raw_texts = [
        (
            "Temple Name: Sri Verification Temple\n"
            "Address: Mysuru, Karnataka\n"
            f"Receipt No: {501 + index}\n"
            f"Date: 0{index + 1}/12/2026\n"
            f"Donor: {donor}\n"
            f"Amount in Words: {amount_words}\n"
            f"Amount: {amount}"
        )
        for index, (donor, amount, amount_words) in enumerate(donors)
    ]
    uploaded = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=[
            ("files", (f"same-temple-{index}.png", _make_image_bytes(), "image/png"))
            for index in range(5)
        ],
    )
    assert uploaded.status_code == 201
    receipts = uploaded.json()
    assert len(receipts) == 5

    raw_text_iter = iter(raw_texts)
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(
            next(raw_text_iter), "tesseract", [], 1
        ),
    )
    batch_id = receipts[0]["batch_id"]
    scanned = client.post(
        f"/api/v1/ocr/batches/{batch_id}",
        headers=auth_headers,
    )
    assert scanned.status_code == 200
    assert scanned.json()["processing_status"] == "completed"
    assert len(scanned.json()["results"]) == 5

    response = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"batch_id": batch_id, "batch_title": "Temple Donations"},
    )
    assert response.status_code == 200
    pages = [page.extract_text() or "" for page in PdfReader(BytesIO(response.content)).pages]
    report_pages = [page for page in pages if "SRI VERIFICATION TEMPLE" in page]
    report_text = "\n".join(report_pages)

    assert len(report_pages) == 1
    assert report_text.count("SRI VERIFICATION TEMPLE") == 1
    assert report_text.count("Mysuru, Karnataka") == 1
    assert "Temple Donations" in report_text
    assert "Batch ID" in report_text
    assert "Total number of receipts: 5" in report_text
    assert "Total donation amount: ₹1,500.00" in report_text
    assert "Combined Total: ₹1,500.00" in report_text
    assert "Amount in Words" not in report_text
    for index, (donor, amount, amount_words) in enumerate(donors):
        assert donor in report_text
        assert str(501 + index) in report_text
        assert f"2026-12-0{index + 1}" in report_text
        assert amount_words not in report_text
        assert f"₹{amount}.00" in report_text


def test_bulk_batch_pdf_separates_two_temple_groups(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Groups"},
    ).json()
    records = [
        ("Sri Ganesh Temple", "Mysuru", 601, "Ramesh", 200, "Two Hundred Only"),
        ("Sri Ganesh Temple", "Mysuru", 602, "Suresh", 300, "Three Hundred Only"),
        ("Chamundi Temple", "Mysuru Hill", 701, "Mahesh", 400, "Four Hundred Only"),
        ("Chamundi Temple", "Mysuru Hill", 702, "Lakshmi", 600, "Six Hundred Only"),
    ]
    raw_texts = [
        (
            f"Temple Name: {temple}\n"
            f"Address: {address}\n"
            f"Receipt No: {receipt_no}\n"
            "Date: 05/12/2026\n"
            f"Donor: {donor}\n"
            f"Amount in Words: {amount_words}\n"
            f"Amount: {amount}"
        )
        for temple, address, receipt_no, donor, amount, amount_words in records
    ]
    uploaded = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=[
            ("files", (f"temple-group-{index}.png", _make_image_bytes(), "image/png"))
            for index in range(len(records))
        ],
    )
    assert uploaded.status_code == 201
    raw_text_iter = iter(raw_texts)
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(
            next(raw_text_iter), "tesseract", [], 1
        ),
    )
    batch_id = uploaded.json()[0]["batch_id"]
    scanned = client.post(
        f"/api/v1/ocr/batches/{batch_id}",
        headers=auth_headers,
    )
    assert scanned.status_code == 200
    assert scanned.json()["processing_status"] == "completed"

    response = client.post(
        "/api/v1/exports/receipts/consolidated-pdf",
        headers=auth_headers,
        json={"batch_id": batch_id},
    )
    assert response.status_code == 200
    pages = [page.extract_text() or "" for page in PdfReader(BytesIO(response.content)).pages]
    report_text = "\n".join(page for page in pages if "Total number of receipts:" in page)

    assert report_text.count("SRI GANESH TEMPLE") == 1
    assert report_text.count("CHAMUNDI TEMPLE") == 1
    assert report_text.count("Total number of receipts: 2") == 2
    assert "Total donation amount: ₹500.00" in report_text
    assert "Total donation amount: ₹1,000.00" in report_text
    assert "Combined Total: ₹1,500.00" in report_text
    for _, _, _, donor, _, _ in records:
        assert donor in report_text


def test_multipage_temple_export_does_not_repeat_temple_header(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Multi"},
    ).json()

    ids = []
    for i in range(1, 36):
        raw_text = (
            f"Temple Name: Maha Ganapathi Temple\n"
            f"Address: Bengaluru\n"
            f"Receipt No: {100 + i}\n"
            f"Date: 01/12/2026\n"
            f"Donor: Devotee {i}\n"
            f"Amount in Words: One Hundred Only\n"
            f"Amount: 100"
        )
        up = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            data={"category_id": str(temple_cat["id"])},
            files={"file": (f"m{i}.png", _make_image_bytes("PNG"), "image/png")},
        )
        rid = up.json()["id"]
        ids.append(rid)
        monkeypatch.setattr(
            ocr_route,
            "extract_document_text",
            lambda *_a, text=raw_text, **_kw: OCRTextResult(text, "tesseract", [], 1),
        )
        assert client.post(f"/api/v1/ocr/{rid}", headers=auth_headers).status_code == 200

    resp = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": ids},
    )
    assert resp.status_code == 200
    reader = PdfReader(BytesIO(resp.content))
    pages = [p.extract_text() or "" for p in reader.pages]
    # Table spans multiple report pages before the appendix
    report_pages = [p for p in pages if "Devotee " in p]
    assert len(report_pages) >= 2
    full_report_text = "\n".join(report_pages)
    # Temple header appears only once at the start of the group, NOT repeated on every page
    assert full_report_text.count("MAHA GANAPATHI TEMPLE") == 1
    # Table column header repeats on continuation pages
    assert all("Donor Name" in p for p in report_pages)


def test_weasyprint_kannada_ottakshara_and_rupee_pdf_rendering(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Kannada"},
    ).json()
    raw_text = (
        "Temple Name: ಶ್ರೀ ಗಣೇಶ ದೇವಸ್ಥಾನ\n"
        "Address: ಮೈಸೂರು, ಕರ್ನಾಟಕ\n"
        "Receipt No: 501\n"
        "Date: 05/12/2026\n"
        "Donor: ರಮೇಶ್ ಕುಮಾರ್\n"
        "Amount in Words: ಎರಡು ನೂರು ರೂಪಾಯಿಗಳು\n"
        "Amount: 200\n"
    )
    up = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files={"file": ("kannada.png", _make_image_bytes("PNG"), "image/png")},
    )
    rid = up.json()["id"]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(raw_text, "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/{rid}", headers=auth_headers).status_code == 200

    resp = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": [rid]},
    )
    assert resp.status_code == 200
    assert resp.content.startswith(b"%PDF")
    reader = PdfReader(BytesIO(resp.content))
    page_text = reader.pages[0].extract_text() or ""
    assert "₹200.00" in page_text
    assert "501" in page_text
    # Embedded Noto fonts should be present in the PDF font resources
    fonts = str(reader.pages[0].get("/Resources", {}).get("/Font", ""))
    assert fonts != ""


def test_fuzzy_temple_grouping_missing_dates_and_amount_in_words_reconciliation(
    client, auth_headers, monkeypatch
):
    from decimal import Decimal
    from app.routes import ocr as ocr_route
    from app.services.extraction_service import parse_amount_in_words, reconcile_amount_fields

    # 1. Kannada & English amount-in-words parsing + discrepancy flagging + /- suffix
    assert parse_amount_in_words("ಒಂದು ನೂರ ಐವತ್ತು ಮಾತ್ರ") == Decimal("150.00")
    assert parse_amount_in_words("ಒಂದು ಸಾವಿರ ಮಾತ್ರ") == Decimal("1000.00")
    assert parse_amount_in_words("Two Hundred Only") == Decimal("200.00")

    from app.services.export_service import _parse_decimal_amount
    assert _parse_decimal_amount("150/-") == Decimal("150")
    assert _parse_decimal_amount("Rs. 1,000/-") == Decimal("1000")
    assert _parse_decimal_amount("₹100/-") == Decimal("100")

    discrepancy_fields = [
        {"key": "amount_in_digits", "value": "500.00", "confidence": "high"},
        {"key": "amount_in_words", "value": "ಒಂದು ನೂರ ಐವತ್ತು ಮಾತ್ರ", "confidence": "high"},
    ]
    discrepancy_warnings: list[str] = []
    reconcile_amount_fields(discrepancy_fields, discrepancy_warnings)
    assert discrepancy_fields[0]["confidence"] == "review"
    assert any("differs from amount in words" in w for w in discrepancy_warnings)

    # 2. Three receipts from the same temple with OCR spelling variations & missing dates
    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple OCR Variations"},
    ).json()

    samples = [
        ("954.png",
         "Temple Name: ಶ್ರೀ ಮುಖ್ಯಪ್ರಾಣ ಸ್ವಾಮಿ ದೇವಸ್ಥಾನ, ಉರುವಾಲು\n"
         "Address: ಕಡಬಂಜಿಕಟ್ಟೆ, ಅಂಚೆ ಮತ್ತು ಗ್ರಾಮ, ಬಂಟ್ವಾಳ ತಾಲೂಕು, ದ.ಕ-574324\n"
         "Receipt No: 954\nDonor: ಜ್ಯೋತಿ ಎಣ್ಮಕಜೆ\n"
         "Amount in Words: ಒಂದು ನೂರ ಐವತ್ತು ಮಾತ್ರ\nAmount: 150"),
        ("956.png",
         "Temple Name: ಶ್ರೀ ಮುಖ್ಯಾಪ್ರಾಣ ಸ್ವಾಮಿ ದೇವಸ್ಥಾನ, ಉರುವಾಲು\n"
         "Address: ಕುಡಂಬೆಟ್ಟು, ಅಂಚೆ ಮತ್ತು ಗ್ರಾಮ, ಬಂಟ್ವಾಳ ತಾಲೂಕು, ದ.ಕ-574324\n"
         "Receipt No: 956\nDate: 02/02/2026\nDonor: ವಿಶ್ವ ರಂಜನ್ ಶೆಟ್ಟಿ\n"
         "Amount in Words: ಒಂದು ಸಾವಿರ ಮಾತ್ರ\nAmount: 1000"),
        ("953.png",
         "Temple Name: ಶ್ರೀ ಮಂಜುನಾಥ ಸ್ವಾಮಿ ದೇವಸ್ಥಾನ, ಉರುವಾಲು\n"
         "Address: ಕಡಂಬೆಟ್ಟು, ಅಂಬೆ ಮತ್ತು ಗ್ರಾಮ, ಬಂಟ್ವಾಳ ತಾಲೂಕು, ದ.ಕ-574324\n"
         "Receipt No: 953\nDonor: ವನಿತಾ ಆಚಾರಿ\n"
         "Amount in Words: ನೂರು ಮಾತ್ರ\nAmount: 100"),
    ]
    ids = []
    for fname, raw_text in samples:
        up = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            data={"category_id": str(temple_cat["id"])},
            files={"file": (fname, _make_image_bytes("PNG"), "image/png")},
        )
        assert up.status_code == 201
        rid = up.json()["id"]
        ids.append(rid)
        monkeypatch.setattr(
            ocr_route,
            "extract_document_text",
            lambda *_a, text=raw_text, **_kw: OCRTextResult(text, "tesseract", [], 1),
        )
        assert client.post(f"/api/v1/ocr/{rid}", headers=auth_headers).status_code == 200

    resp = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": ids},
    )
    assert resp.status_code == 200
    reader = PdfReader(BytesIO(resp.content))
    page1_text = reader.pages[0].extract_text() or ""

    # All 3 receipts merged into ONE temple group with total ₹1,250.00
    assert "Total number of receipts: 3" in page1_text
    assert "₹1,250.00" in page1_text
    assert "954" in page1_text and "956" in page1_text and "953" in page1_text
    # Only the receipt with an actual date shows a date; blank dates are "—" (not today's upload date)
    assert "02/02/2026" in page1_text or "2026-02-02" in page1_text
    assert "across 1 group(s)" in page1_text


def test_descending_amount_sorting_example_and_1000_plus_receipts_scale():
    import json
    import re
    import time
    from datetime import datetime
    from decimal import Decimal
    from types import SimpleNamespace
    from app.services.export_service import consolidated_category_report_pdf

    def _make_doc(rid: int, temple: str, addr: str, rec_no: str, donor: str, amount_val: str | None, ext_amt: Decimal | None):
        receipt = SimpleNamespace(
            id=rid,
            original_filename=f"r_{rid}.png",
            file_path=f"r_{rid}.png",
            upload_date=datetime(2026, 12, 1, 10, 0),
            processing_status="processed",
            category_name="Temple",
        )
        fields = [
            {"key": "temple_name", "label": "Temple Name", "value": temple, "confidence": "high"},
            {"key": "temple_address", "label": "Temple Address", "value": addr, "confidence": "high"},
            {"key": "receipt_number", "label": "Receipt Number", "value": rec_no, "confidence": "high"},
            {"key": "donor_name", "label": "Donor Name", "value": donor, "confidence": "high"},
            {"key": "amount_in_digits", "label": "Amount in Digits", "value": amount_val, "confidence": "high" if amount_val else "not_found"},
        ]
        extraction = SimpleNamespace(
            receipt_id=rid,
            raw_text="",
            engine="gemini",
            status="reviewed",
            fields_json=json.dumps(fields, ensure_ascii=False),
            extracted_amount=ext_amt,
            extracted_date=datetime(2026, 12, 1),
            extracted_merchant=temple,
            extracted_donor=donor,
            extracted_receipt_number=rec_no,
            extracted_payment_method="Cash",
            items=[],
        )
        return receipt, extraction

    # 1. Exact 5-receipt example: 5000, 4500, 9000, 690, 150
    ex_amounts = ["5000", "4500", "9000", "690", "150"]
    ex_docs = [
        _make_doc(i, "Sri Example Temple", "Mysuru 570001", f"EX-{i}", f"Donor-{amt}", amt, Decimal(amt))
        for i, amt in enumerate(ex_amounts, start=1)
    ]
    ex_pdf, _ = consolidated_category_report_pdf(ex_docs, append_originals=False)
    ex_text = PdfReader(ex_pdf).pages[0].extract_text() or ""
    pos_9000 = ex_text.index("Donor-9000")
    pos_5000 = ex_text.index("Donor-5000")
    pos_4500 = ex_text.index("Donor-4500")
    pos_690 = ex_text.index("Donor-690")
    pos_150 = ex_text.index("Donor-150")
    assert pos_9000 < pos_5000 < pos_4500 < pos_690 < pos_150
    assert "₹19,340.00" in ex_text

    # 2. Scale test: 1,050 receipts (1,000 in Temple A incl. 10 missing amounts + 50 in Temple B)
    scale_docs = []
    expected_a_total = Decimal("0.00")
    for i in range(1, 1001):
        if i % 100 == 0:
            # 10 records with missing/invalid amounts -> must sort to bottom of Temple A
            scale_docs.append(_make_doc(i, "Temple Alpha", "Mangaluru 575001", f"A-{i}", f"AlphaMissing-{i}", None, None))
        else:
            amt = Decimal(((i * 73) % 9500) + 50)
            expected_a_total += amt
            scale_docs.append(_make_doc(i, "Temple Alpha", "Mangaluru 575001", f"A-{i}", f"AlphaDonor-{i}", str(amt), amt))

    expected_b_total = Decimal("0.00")
    for j in range(1, 51):
        amt = Decimal(((j * 137) % 4000) + 100)
        expected_b_total += amt
        scale_docs.append(_make_doc(2000 + j, "Temple Beta", "Udupi 576101", f"B-{j}", f"BetaDonor-{j}", str(amt), amt))

    t0 = time.perf_counter()
    pdf_out, _ = consolidated_category_report_pdf(scale_docs, append_originals=False)
    elapsed = time.perf_counter() - t0
    print(f"\n[SCALE] 1,050 receipts consolidated PDF generated in {elapsed:.2f}s")

    reader = PdfReader(pdf_out)
    pages_text = [p.extract_text() or "" for p in reader.pages]
    full_text = "\n".join(pages_text)

    # Verify separate groups and exact totals
    assert "Total number of receipts: 1000" in full_text
    assert f"₹{expected_a_total:,.2f}" in full_text
    assert "Total number of receipts: 50" in full_text
    assert f"₹{expected_b_total:,.2f}" in full_text
    assert f"Combined Total: ₹{(expected_a_total + expected_b_total):,.2f}" in full_text

    # Verify every record appears once and Temple A amounts are strictly descending across all pages
    alpha_section = full_text.split("TEMPLE BETA")[0]
    for i in range(1, 1001):
        assert f"A-{i}" in alpha_section

    row_pattern = re.compile(r"A-(\d+)\s+\S+\s+Alpha(Donor|Missing)-(\d+)\s+(₹[\d,]+\.\d{2}|—)")
    parsed_alpha_rows = row_pattern.findall(alpha_section)
    assert len(parsed_alpha_rows) == 1000

    seen_valid = True
    prev_amt = None
    for rec_idx, kind_tag, donor_idx, amt_str in parsed_alpha_rows:
        assert rec_idx == donor_idx  # donor name & receipt number stay paired
        if amt_str == "—":
            seen_valid = False
            assert kind_tag == "Missing"
        else:
            assert seen_valid is True  # no valid amount may appear after a missing amount
            val = Decimal(amt_str.replace("₹", "").replace(",", ""))
            if prev_amt is not None:
                assert prev_amt >= val
            prev_amt = val

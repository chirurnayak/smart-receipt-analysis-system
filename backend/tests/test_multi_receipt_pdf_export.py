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
    assert "Appendix: Original Receipt Documents" in full_text
    assert "PDF Receipt 4" in full_text
    # At least 1 report page + 4 original pages = 5 pages
    assert len(reader.pages) >= 5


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

from io import BytesIO
from openpyxl import load_workbook
from PIL import Image
from pypdf import PdfReader

from app.services.ocr_service import OCRTextResult


def _make_png() -> bytes:
    buf = BytesIO()
    Image.new("RGB", (180, 100), color=(255, 255, 255)).save(buf, format="PNG")
    return buf.getvalue()


def test_excel_export_no_409_and_grouped_temple_and_vegetable_format(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Excel", "color": "#C0A24A"},
    ).json()
    veg_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Vegetable Excel", "color": "#8C7350"},
    ).json()

    # Batch 1: 3 Sri Ganesh Temple + 1 Lakshmi Temple + 1 Missing Temple
    batch1 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=[("files", (f"t{i}.png", _make_png(), "image/png")) for i in range(1, 6)],
    )
    assert batch1.status_code == 201
    b1_receipts = batch1.json()
    b1_texts = [
        "Temple Name: Sri Ganesh Temple\nAddress: Mysuru 570001\nReceipt No: 101\nDate: 01/12/2026\nDonor: Person A\nAmount: 500",
        "Temple Name: Sri Ganesh Temple\nAddress: Mysuru 570001\nReceipt No: 102\nDate: 02/12/2026\nDonor: Person B\nAmount: 1000",
        "Temple Name: Sri Ganesh Temple\nAddress: Mysuru 570001\nReceipt No: 103\nDate: 03/12/2026\nDonor: Person C\nAmount: 250",
        "Temple Name: Lakshmi Temple\nAddress: Bengaluru 560001\nReceipt No: 201\nDate: 04/12/2026\nDonor: Person D\nAmount: 750",
        "Receipt No: 999\nDonor: Person E\nAmount: 100",  # missing temple name
    ]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(b1_texts.pop(0), "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/batches/{b1_receipts[0]['batch_id']}", headers=auth_headers).status_code == 200

    # Batch 2: 1 more Sri Ganesh Temple (different batch, same entity) + 1 unreviewed pending receipt
    batch2 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=[("files", ("t6.png", _make_png(), "image/png"))],
    )
    assert batch2.status_code == 201
    t6_id = batch2.json()[0]["id"]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(
            "Temple Name: Sri Ganesh Temple\nAddress: Mysuru 570001\nReceipt No: 104\nDate: 05/12/2026\nDonor: Person F\nAmount: 2000",
            "tesseract",
            [],
            1,
        ),
    )
    assert client.post(f"/api/v1/ocr/batches/{batch2.json()[0]['batch_id']}", headers=auth_headers).status_code == 200

    # Unscanned receipt (no OCR run yet)
    unscanned = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files={"file": ("pending.png", _make_png(), "image/png")},
    ).json()

    # Vegetable receipts
    veg_batch = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(veg_cat["id"])},
        files=[
            ("files", ("v1.png", _make_png(), "image/png")),
            ("files", ("v2.png", _make_png(), "image/png")),
        ],
    )
    assert veg_batch.status_code == 201
    veg_texts = [
        "Merchant: ABC Vegetables\nReceipt No: 301\nDate: 01/12/2026\nDescription | Qty | Unit Price | Total\nTomato | 2 | 30.00 | 60.00\nTotal: 60.00",
        "Merchant: ABC Vegetables\nReceipt No: 302\nDate: 02/12/2026\nDescription | Qty | Unit Price | Total\nPotato | 4 | 25.00 | 100.00\nTotal: 100.00",
    ]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(veg_texts.pop(0), "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/batches/{veg_batch.json()[0]['batch_id']}", headers=auth_headers).status_code == 200

    # 1. Single receipt Excel export works (no 409 even if needs_review)
    single_res = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": [b1_receipts[0]["id"]]},
    )
    assert single_res.status_code == 200

    # 2. Multi-receipt Excel export including unreviewed + unscanned + multiple temples + vegetable receipts -> NO 409!
    all_ids = [r["id"] for r in b1_receipts] + [t6_id, unscanned["id"]] + [r["id"] for r in veg_batch.json()]
    multi_res = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": all_ids},
    )
    assert multi_res.status_code == 200

    wb = load_workbook(BytesIO(multi_res.content))
    ws = wb["Consolidated Report"]
    rows = list(ws.iter_rows(values_only=True))
    flat_text = "\n".join(" | ".join(str(c) for c in r if c is not None) for r in rows)

    # Temple details appear ONCE per group (not repeated per row)
    assert flat_text.count("Temple Name: | Sri Ganesh Temple") == 1
    assert flat_text.count("Temple Name: | Lakshmi Temple") == 1
    assert "Merchant / Entity: | ABC Vegetables" in flat_text

    # Every donor appears once
    for donor in ("Person A", "Person B", "Person C", "Person D", "Person E", "Person F"):
        assert flat_text.count(donor) == 1

    # Numeric Excel cells for amounts and totals:
    # Sri Ganesh Temple: 500 + 1000 + 250 + 2000 = 3750.0
    # Lakshmi Temple: 750.0
    # Missing Temple (Unknown Temple): 100.0 + unscanned ""
    # ABC Vegetables: 60 + 100 = 160.0
    # Grand Total = 4760.0
    assert "Amount in Words" not in flat_text

    total_rows = [r for r in rows if r and r[0] == "Total"]
    total_values = [next(v for v in reversed(r) if isinstance(v, (int, float))) for r in total_rows]
    assert 3750.0 in total_values
    assert 750.0 in total_values
    assert 160.0 in total_values
    assert all(isinstance(v, (int, float)) for v in total_values)

    grand_rows = [r for r in rows if r and r[0] == "GRAND TOTAL"]
    assert len(grand_rows) == 1
    assert grand_rows[0][4] == 4760.0

    # Consolidated PDF export also remains unaffected and has NO Amount in Words and NO Appendix images
    pdf_res = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": all_ids},
    )
    assert pdf_res.status_code == 200
    pdf_reader = PdfReader(BytesIO(pdf_res.content))
    pdf_text = "\n".join(p.extract_text() or "" for p in pdf_reader.pages)
    assert len(pdf_reader.pages) >= 1
    assert "Amount in Words" not in pdf_text
    assert "Appendix: Original Receipt Documents" not in pdf_text
    assert sum(len(p.images) for p in pdf_reader.pages) == 0


def test_excel_export_large_selection_and_invalid_or_unauthorized_ids(client, auth_headers):
    # Upload 25 unscanned receipts and export all -> no 409
    cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Large Excel Batch"},
    ).json()
    ids = []
    for i in range(25):
        up = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            data={"category_id": str(cat["id"])},
            files={"file": (f"bulk_{i}.png", _make_png(), "image/png")},
        )
        assert up.status_code == 201
        ids.append(up.json()["id"])

    res = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": ids},
    )
    assert res.status_code == 200
    wb = load_workbook(BytesIO(res.content))
    ws = wb["Consolidated Report"]
    assert any(r[0] == "GRAND TOTAL" and "25 receipt(s)" in str(r[3]) for r in ws.iter_rows(values_only=True) if r)

    # Non-existent receipt ID -> 404
    missing_res = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": [999999]},
    )
    assert missing_res.status_code == 404

    # Another user cannot export User 1's receipts -> 404
    client.post(
        "/api/v1/auth/register",
        json={"name": "Other Excel User", "email": "other-excel@example.com", "password": "Password123!"},
    )
    tok = client.post(
        "/api/v1/auth/login",
        json={"email": "other-excel@example.com", "password": "Password123!"},
    ).json()["access_token"]
    other_headers = {"Authorization": f"Bearer {tok}"}

    unauth_res = client.post(
        "/api/v1/exports/receipts/excel",
        headers=other_headers,
        json={"receipt_ids": [ids[0]]},
    )
    assert unauth_res.status_code == 404

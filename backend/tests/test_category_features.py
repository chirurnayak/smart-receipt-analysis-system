from io import BytesIO
from pypdf import PdfReader

from app.services.ocr_service import OCRTextResult


def test_category_field_configuration_persistence_and_category_aware_ocr(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    # 1. Create Temple category (gets default Temple fields)
    created = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple", "description": "Temple donations", "color": "#2859e8"},
    )
    assert created.status_code == 201
    temple_cat = created.json()
    field_keys = [f["key"] for f in temple_cat["fields"]]
    assert "temple_name" in field_keys
    assert "donor_name" in field_keys
    assert "amount_in_digits" in field_keys

    # 2. Add custom field "Festival Name", reorder, mark optional, save, and verify persistence
    updated_fields = list(temple_cat["fields"])
    updated_fields.append({
        "key": "festival_name",
        "label": "Festival Name",
        "data_type": "text",
        "required": False,
        "display_order": 2,
        "extract_by_ocr": True,
        "editable": True,
        "description": "Special occasion or festival",
        "synonyms": ["festival", "utsava"],
    })
    saved_fields = client.put(
        f"/api/v1/categories/{temple_cat['id']}/fields",
        headers=auth_headers,
        json={"fields": updated_fields},
    )
    assert saved_fields.status_code == 200
    fetched = client.get("/api/v1/categories", headers=auth_headers)
    assert fetched.status_code == 200
    persisted_cat = next(c for c in fetched.json() if c["id"] == temple_cat["id"])
    assert any(f["key"] == "festival_name" for f in persisted_cat["fields"])

    # 3. Upload receipt with category_id before scanning
    upload = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files={"file": ("temple1.png", b"temple-img", "image/png")},
    )
    assert upload.status_code == 201
    receipt_id = upload.json()["id"]
    assert upload.json()["category_id"] == temple_cat["id"]

    # 4. Category-aware OCR extraction (with missing optional fields like secretary_name)
    raw_text = (
        "Temple Name: Sri Ganesh Temple\n"
        "Address: Mysuru\n"
        "Receipt No: 125\n"
        "Date: 04/12/2026\n"
        "Donor: Ramesh\n"
        "Festival: Ganesh Chaturthi\n"
        "Amount in Words: Rupees Two Hundred Only\n"
        "Amount: 200\n"
    )
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_args, **_kwargs: OCRTextResult(raw_text, "tesseract", [], 1),
    )
    scan = client.post(f"/api/v1/ocr/{receipt_id}", headers=auth_headers)
    assert scan.status_code == 200
    fields_by_key = {f["key"]: f for f in scan.json()["fields"]}
    assert fields_by_key["temple_name"]["value"] == "Sri Ganesh Temple"
    assert fields_by_key["donor_name"]["value"] == "Ramesh"
    assert fields_by_key["festival_name"]["value"] == "Ganesh Chaturthi"
    assert fields_by_key["amount_in_digits"]["value"] == "200.00"
    # Missing optional field must NOT be fabricated
    assert fields_by_key["secretary_name"]["value"] is None
    assert fields_by_key["secretary_name"]["confidence"] == "not_found"

    # 5. Edit extracted donor name and amount, save, verify persistence
    edited_fields = scan.json()["fields"]
    for f in edited_fields:
        if f["key"] == "donor_name":
            f["value"] = "Ramesh Kumar"
            f["confidence"] = "manual"
        if f["key"] == "amount_in_digits":
            f["value"] = "550.00"
            f["confidence"] = "manual"
    saved = client.put(
        f"/api/v1/ocr/{receipt_id}/extraction",
        headers=auth_headers,
        json={"fields": edited_fields, "items": [], "template_id": scan.json()["template_id"]},
    )
    assert saved.status_code == 200
    reloaded = client.get(f"/api/v1/ocr/{receipt_id}/extraction", headers=auth_headers)
    reloaded_map = {f["key"]: f for f in reloaded.json()["fields"]}
    assert reloaded_map["donor_name"]["value"] == "Ramesh Kumar"
    assert reloaded_map["amount_in_digits"]["value"] == "550.00"


def test_numeric_amount_filtering_summaries_and_grouped_temple_pdf(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_resp = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Donations"},
    )
    assert temple_resp.status_code == 201, temple_resp.text
    temple_cat = temple_resp.json()
    shopping_resp = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Shopping Bills"},
    )
    assert shopping_resp.status_code == 201, shopping_resp.text
    shopping_cat = shopping_resp.json()

    samples = [
        ("t1.png", "Temple Name: Sri Ganesh Temple\nAddress: Mysuru\nReceipt No: 101\nDate: 01/12/2026\nDonor: Ramesh\nAmount in Words: Two Hundred Only\nAmount: 200\nPayment Method: Cash"),
        ("t2.png", "Temple Name: Sri Ganesh Temple\nAddress: Mysuru\nReceipt No: 102\nDate: 02/12/2026\nDonor: Suresh\nAmount in Words: Five Hundred Only\nAmount: 500\nPayment Method: UPI"),
        ("t3.png", "Temple Name: Sri Ganesh Temple\nAddress: Mysuru\nReceipt No: 103\nDate: 04/12/2026\nDonor: Mahesh\nAmount in Words: One Thousand Only\nAmount: 1000\nPayment Method: Cash"),
        ("t4.png", "Temple Name: Chamundeshwari Temple\nAddress: Mysuru Hill\nReceipt No: 201\nDate: 03/12/2026\nDonor: Ramesh\nAmount in Words: Three Hundred Only\nAmount: 300\nPayment Method: UPI"),
    ]
    temple_ids = []
    for fname, raw_text in samples:
        up = client.post(
            "/api/v1/receipts",
            headers=auth_headers,
            data={"category_id": str(temple_cat["id"])},
            files={"file": (fname, b"img", "image/png")},
        )
        assert up.status_code == 201
        rid = up.json()["id"]
        temple_ids.append(rid)
        monkeypatch.setattr(
            ocr_route,
            "extract_document_text",
            lambda *_a, text=raw_text, **_kw: OCRTextResult(text, "tesseract", [], 1),
        )
        assert client.post(f"/api/v1/ocr/{rid}", headers=auth_headers).status_code == 200

    # Numeric filtering: > 200 (must return 500, 1000, 300 — proves 1000 > 200 numerically!)
    gt_200 = client.get(
        "/api/v1/receipts",
        headers=auth_headers,
        params={"category_id": temple_cat["id"], "amount_min": "200.01"},
    )
    assert gt_200.status_code == 200
    assert len(gt_200.json()) == 3

    # Range 100..1000 + donor filter "Ramesh"
    ramesh = client.get(
        "/api/v1/receipts",
        headers=auth_headers,
        params={"category_id": temple_cat["id"], "amount_min": "100", "amount_max": "1000", "donor": "Ramesh"},
    )
    assert len(ramesh.json()) == 2

    # Filter summary for all 4 temple receipts (200 + 500 + 1000 + 300 = 2000, unique donors: Ramesh, Suresh, Mahesh = 3)
    summary = client.get(
        "/api/v1/receipts/filter-summary",
        headers=auth_headers,
        params={"category_id": temple_cat["id"]},
    )
    assert summary.status_code == 200
    s_json = summary.json()
    assert s_json["matching_receipts"] == 4
    assert float(s_json["total_amount"]) == 2000.0
    assert float(s_json["highest_amount"]) == 1000.0
    assert float(s_json["lowest_amount"]) == 200.0
    assert s_json["unique_donors"] == 3

    # Grouped Temple PDF (must separate Sri Ganesh Temple and Chamundeshwari Temple onto separate pages)
    pdf_resp = client.post(
        "/api/v1/exports/receipts/temple-pdf",
        headers=auth_headers,
        json={"receipt_ids": temple_ids},
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF")
    reader = PdfReader(BytesIO(pdf_resp.content))
    assert len(reader.pages) == 2
    pages_text = [page.extract_text() for page in reader.pages]
    ganesh_page = next(text for text in pages_text if "SRI GANESH TEMPLE" in text)
    chamundi_page = next(text for text in pages_text if "CHAMUNDESHWARI TEMPLE" in text)
    assert "CHAMUNDESHWARI TEMPLE" not in ganesh_page
    assert "SRI GANESH TEMPLE" not in chamundi_page
    assert "Total number of donations: 3" in ganesh_page
    assert "Total number of donations: 1" in chamundi_page

    # Non-temple category PDF retains standard behaviour
    shop_up = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        data={"category_id": str(shopping_cat["id"])},
        files={"file": ("shop.png", b"img", "image/png")},
    )
    shop_id = shop_up.json()["id"]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult("Merchant: Mart\nDate: 01/12/2026\nMilk 1 50.00 50.00\nTotal: 50.00", "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/{shop_id}", headers=auth_headers).status_code == 200
    shop_ext = client.get(f"/api/v1/ocr/{shop_id}/extraction", headers=auth_headers).json()
    client.put(
        f"/api/v1/ocr/{shop_id}/extraction",
        headers=auth_headers,
        json={"fields": shop_ext["fields"], "items": shop_ext["items"], "template_id": shop_ext["template_id"]},
    )
    shop_pdf = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": [shop_id]},
    )
    assert shop_pdf.status_code == 200
    assert "Consolidated Receipt Report" in PdfReader(BytesIO(shop_pdf.content)).pages[0].extract_text()

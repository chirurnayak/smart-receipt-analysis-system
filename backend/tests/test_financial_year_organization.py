from datetime import datetime
from io import BytesIO
from PIL import Image

from app.models import Receipt, indian_financial_year_label
from app.services.ocr_service import OCRTextResult


def _make_png_bytes(color=(255, 255, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (200, 120), color=color).save(buf, format="PNG")
    return buf.getvalue()


def test_indian_financial_year_boundaries():
    assert indian_financial_year_label(datetime(2026, 12, 9)) == "FY 2026/27"
    assert indian_financial_year_label(datetime(2027, 1, 1)) == "FY 2026/27"
    assert indian_financial_year_label(datetime(2027, 3, 31)) == "FY 2026/27"
    assert indian_financial_year_label(datetime(2027, 4, 1)) == "FY 2027/28"
    assert indian_financial_year_label(None) is None


def test_financial_year_uses_upload_date_exclusively(
    client, auth_headers, monkeypatch
):
    from app.database import SessionLocal
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple", "description": "Temple receipts", "color": "#C0A24A"},
    ).json()
    veg_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Vegetable Receipts", "description": "Produce", "color": "#16a34a"},
    ).json()

    # Upload batch with receipts printed in 2023, 2020, 2026, and missing date
    temple_upload = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=[
            ("files", ("r2023.png", _make_png_bytes(), "image/png")),
            ("files", ("r2020.png", _make_png_bytes(), "image/png")),
            ("files", ("lakshmi_mar2027.png", _make_png_bytes(), "image/png")),
            ("files", ("apr2027_upload.png", _make_png_bytes(), "image/png")),
            ("files", ("nodate.png", _make_png_bytes(), "image/png")),
        ],
    )
    assert temple_upload.status_code == 201
    temple_receipts = temple_upload.json()
    temple_batch_id = temple_receipts[0]["batch_id"]

    veg_upload = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(veg_cat["id"])},
        files=[
            ("files", ("veg2022.png", _make_png_bytes(), "image/png")),
        ],
    )
    assert veg_upload.status_code == 201
    veg_receipts = veg_upload.json()
    veg_batch_id = veg_receipts[0]["batch_id"]

    # Simulate exact upload timestamps:
    # - r2023, r2020, nodate, veg2022 uploaded on Dec 9, 2026 -> FY 2026/27
    # - lakshmi_mar2027 uploaded on Mar 31, 2027 -> FY 2026/27
    # - apr2027_upload uploaded on Apr 1, 2027 -> FY 2027/28
    upload_dates = {
        "r2023.png": datetime(2026, 12, 9, 10, 0, 0),
        "r2020.png": datetime(2026, 12, 9, 10, 5, 0),
        "lakshmi_mar2027.png": datetime(2027, 3, 31, 23, 50, 0),
        "apr2027_upload.png": datetime(2027, 4, 1, 0, 5, 0),
        "nodate.png": datetime(2026, 12, 9, 10, 10, 0),
        "veg2022.png": datetime(2026, 12, 9, 10, 15, 0),
    }
    with SessionLocal() as db_session:
        for row in temple_receipts + veg_receipts:
            db_receipt = db_session.get(Receipt, row["id"])
            assert db_receipt is not None
            db_receipt.upload_date = upload_dates[row["original_filename"]]
        db_session.commit()

    texts_by_filename = {
        "r2023.png": (
            "Temple Name: Sri Ganesh Temple\nAddress: MG Road, Bengaluru\n"
            "Receipt No: 101\nDate: 15-08-2023\nDonor: Asha\nAmount: 500\n"
        ),
        "r2020.png": (
            "Temple Name: Sri Ganesh Temple\nAddress: MG Road, Bengaluru\n"
            "Receipt No: 102\nDate: 10-02-2020\nDonor: Kiran\nAmount: 750\n"
        ),
        "lakshmi_mar2027.png": (
            "Temple Name: Lakshmi Temple\nAddress: Temple Street, Mysuru\n"
            "Receipt No: 201\nDate: 05-05-2024\nDonor: Sita\nAmount: 400\n"
        ),
        "apr2027_upload.png": (
            "Temple Name: Sri Ganesh Temple\nAddress: MG Road, Bengaluru\n"
            "Receipt No: 104\nDate: 20-01-2026\nDonor: Ravi\nAmount: 1000\n"
        ),
        "nodate.png": (
            "Temple Name: Sri Ganesh Temple\nAddress: MG Road, Bengaluru\n"
            "Receipt No: 105\nDonor: NoDate Donor\nAmount: 250\n"
        ),
        "veg2022.png": (
            "Shop Name: ABC Vegetables\nAddress: Market Road\n"
            "Invoice No: V-10\nDate: 12-11-2022\n"
            "Tomato 2 kg 80.00\nTotal: 80.00\n"
        ),
    }

    queued_texts = [texts_by_filename[r["original_filename"]] for r in temple_receipts + veg_receipts]

    def fake_extract_text(_path, *_args, **_kwargs):
        return OCRTextResult(queued_texts.pop(0), "tesseract", [], 1)

    monkeypatch.setattr(ocr_route, "extract_document_text", fake_extract_text)

    assert client.post(f"/api/v1/ocr/batches/{temple_batch_id}", headers=auth_headers).status_code == 200
    assert client.post(f"/api/v1/ocr/batches/{veg_batch_id}", headers=auth_headers).status_code == 200

    all_receipts = client.get("/api/v1/receipts", headers=auth_headers).json()
    by_name = {r["original_filename"]: r for r in all_receipts}
    assert by_name["r2023.png"]["financial_year"] == "FY 2026/27"
    assert by_name["r2020.png"]["financial_year"] == "FY 2026/27"
    assert by_name["lakshmi_mar2027.png"]["financial_year"] == "FY 2026/27"
    assert by_name["nodate.png"]["financial_year"] == "FY 2026/27"
    assert by_name["veg2022.png"]["financial_year"] == "FY 2026/27"
    assert by_name["apr2027_upload.png"]["financial_year"] == "FY 2027/28"

    # Hierarchy separates FY 2026/27 and FY 2027/28 by upload date while preserving Category -> Entity -> Receipts
    hierarchy = client.get("/api/v1/receipts/hierarchy", headers=auth_headers).json()
    fy_map = {node["financial_year"]: node for node in hierarchy["financial_years"]}
    assert "FY 2026/27" in fy_map
    assert "FY 2027/28" in fy_map

    fy26_cats = {c["category_name"]: c for c in fy_map["FY 2026/27"]["categories"]}
    assert fy26_cats["Temple"]["receipt_count"] == 4
    fy26_temple_entities = {e["entity_name"]: e for e in fy26_cats["Temple"]["entities"]}
    assert fy26_temple_entities["Sri Ganesh Temple"]["receipt_count"] == 3
    assert fy26_temple_entities["Lakshmi Temple"]["receipt_count"] == 1
    fy26_veg_entities = {e["entity_name"]: e for e in fy26_cats["Vegetable Receipts"]["entities"]}
    assert fy26_veg_entities["ABC Vegetables"]["receipt_count"] == 1

    fy27_cats = {c["category_name"]: c for c in fy_map["FY 2027/28"]["categories"]}
    assert fy27_cats["Temple"]["receipt_count"] == 1
    assert fy27_cats["Temple"]["entities"][0]["entity_name"] == "Sri Ganesh Temple"

    # Filtering by financial_year uses upload_date
    fy26_filtered = client.get("/api/v1/receipts?financial_year=FY%202026/27", headers=auth_headers).json()
    assert {r["original_filename"] for r in fy26_filtered} == {
        "r2023.png",
        "r2020.png",
        "lakshmi_mar2027.png",
        "nodate.png",
        "veg2022.png",
    }

    # Editing a receipt's transaction date must NOT change its Financial Year
    r2023_id = by_name["r2023.png"]["id"]
    ext = client.get(f"/api/v1/ocr/{r2023_id}/extraction", headers=auth_headers).json()
    updated_fields = [
        ({**f, "value": "2028-06-15", "confidence": "manual"} if f["key"] in {"date", "receipt_date", "transaction_date"} else f)
        for f in ext["fields"]
    ]
    save_res = client.put(
        f"/api/v1/ocr/{r2023_id}/extraction",
        headers=auth_headers,
        json={"template_id": ext.get("template_id"), "fields": updated_fields, "items": ext["items"]},
    )
    assert save_res.status_code == 200

    after_edit = {
        r["original_filename"]: r
        for r in client.get("/api/v1/receipts", headers=auth_headers).json()
    }
    assert after_edit["r2023.png"]["financial_year"] == "FY 2026/27"

    # Existing PDF and Excel exports remain unchanged
    selected_ids = [by_name["r2023.png"]["id"], by_name["apr2027_upload.png"]["id"]]
    pdf_resp = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"receipt_ids": selected_ids, "include_raw_text": False},
    )
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"

    excel_resp = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"receipt_ids": selected_ids, "include_raw_text": False},
    )
    assert excel_resp.status_code == 200
    assert "spreadsheetml" in excel_resp.headers["content-type"]

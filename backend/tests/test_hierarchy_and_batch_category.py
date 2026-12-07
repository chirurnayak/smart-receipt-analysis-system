from io import BytesIO
from PIL import Image
from pypdf import PdfReader

from app.services.ocr_service import OCRTextResult


def _make_png_bytes(color=(255, 255, 255)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (200, 120), color=color).save(buf, format="PNG")
    return buf.getvalue()


def _make_multipage_pdf_bytes(pages: int = 2) -> bytes:
    import fitz

    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=400, height=300)
        page.insert_text((40, 60), f"Page {i + 1} Receipt")
    data = doc.tobytes()
    doc.close()
    return data


def test_batch_category_10_temple_receipts_and_entity_grouping(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    temple_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Temple Hierarchy Batch", "description": "Temple donations", "color": "#2859e8"},
    ).json()

    # Upload 10 receipts in one batch with ONE category selection
    files = [
        ("files", (f"t{i}.png", _make_png_bytes(), "image/png"))
        for i in range(1, 11)
    ]
    upload = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(temple_cat["id"])},
        files=files,
    )
    assert upload.status_code == 201
    uploaded = upload.json()
    assert len(uploaded) == 10
    batch_id = uploaded[0]["batch_id"]
    assert all(r["batch_id"] == batch_id for r in uploaded)
    assert all(r["category_id"] == temple_cat["id"] for r in uploaded)
    assert all(r["category_name"] == "Temple Hierarchy Batch" for r in uploaded)

    # First 5: Sri Ganesh Temple (with minor OCR punctuation/case variations)
    # Next 4: Lakshmi Temple
    # Last 1: Missing entity name
    texts_by_filename = {}
    for i in range(1, 6):
        variant = "Sri Ganesh Temple" if i % 2 == 1 else "SRI  GANESH  TEMPLE."
        texts_by_filename[f"t{i}.png"] = (
            f"Temple Name: {variant}\nAddress: Mysuru 570001\nReceipt No: {100 + i}\nDonor: Donor {i}\nAmount: {100 * i}"
        )
    for i in range(6, 10):
        texts_by_filename[f"t{i}.png"] = (
            f"Temple Name: Lakshmi Temple\nAddress: Bengaluru 560001\nReceipt No: {200 + i}\nDonor: Donor {i}\nAmount: {200 * i}"
        )
    texts_by_filename["t10.png"] = "Receipt No: 999\nDonor: Anonymous\nAmount: 50"

    def fake_extract(path, *_args, **_kwargs):
        # Match by receipt order using stored file or counter
        return OCRTextResult(fake_extract.queue.pop(0), "tesseract", [], 1)

    fake_extract.queue = [texts_by_filename[r["original_filename"]] for r in uploaded]
    monkeypatch.setattr(ocr_route, "extract_document_text", fake_extract)

    batch_ocr = client.post(f"/api/v1/ocr/batches/{batch_id}", headers=auth_headers)
    assert batch_ocr.status_code == 200

    hierarchy_res = client.get("/api/v1/receipts/hierarchy", headers=auth_headers)
    assert hierarchy_res.status_code == 200
    hierarchy = hierarchy_res.json()
    assert hierarchy["total_receipts"] >= 10
    cat_node = next(c for c in hierarchy["categories"] if c["category_id"] == temple_cat["id"])
    assert cat_node["receipt_count"] == 10

    entities = {e["entity_name"]: e for e in cat_node["entities"]}
    assert "Sri Ganesh Temple" in entities
    assert entities["Sri Ganesh Temple"]["receipt_count"] == 5
    assert "Lakshmi Temple" in entities
    assert entities["Lakshmi Temple"]["receipt_count"] == 4
    assert "Unknown Entity" in entities
    assert entities["Unknown Entity"]["is_missing"] is True
    assert entities["Unknown Entity"]["receipt_count"] == 1

    # Correct the missing entity name on t10.png -> should move into Lakshmi Temple
    missing_receipt_id = entities["Unknown Entity"]["receipts"][0]["id"]
    patch_res = client.patch(
        f"/api/v1/receipts/{missing_receipt_id}/entity",
        headers=auth_headers,
        json={"entity_name": "Lakshmi Temple"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["entity_name"] == "Lakshmi Temple"
    assert patch_res.json()["entity_missing"] is False

    hierarchy_after = client.get("/api/v1/receipts/hierarchy", headers=auth_headers).json()
    cat_after = next(c for c in hierarchy_after["categories"] if c["category_id"] == temple_cat["id"])
    entities_after = {e["entity_name"]: e for e in cat_after["entities"]}
    assert "Unknown Entity" not in entities_after
    assert entities_after["Lakshmi Temple"]["receipt_count"] == 5

    # Export PDF filtered by entity_group_id
    lakshmi_group_id = entities_after["Lakshmi Temple"]["entity_group_id"]
    entity_pdf = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"entity_group_id": lakshmi_group_id},
    )
    assert entity_pdf.status_code == 200
    pdf_text = "\n".join(p.extract_text() or "" for p in PdfReader(BytesIO(entity_pdf.content)).pages)
    assert "LAKSHMI TEMPLE" in pdf_text.upper()


def test_cross_batch_same_entity_vegetable_mixed_pdf_and_user_isolation(
    client, auth_headers, monkeypatch
):
    from app.routes import ocr as ocr_route

    veg_cat = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Vegetable Receipts", "description": "Produce", "color": "#16a34a"},
    ).json()

    # Batch 1: mixed image + multi-page PDF
    batch1 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(veg_cat["id"])},
        files=[
            ("files", ("v1.png", _make_png_bytes(), "image/png")),
            ("files", ("v2.pdf", _make_multipage_pdf_bytes(2), "application/pdf")),
        ],
    )
    assert batch1.status_code == 201
    b1_items = batch1.json()
    b1_texts = [
        "Merchant: ABC Vegetables\nDate: 01/12/2026\nTotal: 120.00",
        "Merchant: XYZ Vegetable Store\nDate: 02/12/2026\nTotal: 250.00",
    ]
    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult(b1_texts.pop(0), "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/batches/{b1_items[0]['batch_id']}", headers=auth_headers).status_code == 200

    # Batch 2: another receipt from ABC Vegetables -> must join the SAME entity group
    batch2 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        data={"category_id": str(veg_cat["id"])},
        files=[("files", ("v3.png", _make_png_bytes(), "image/png"))],
    )
    assert batch2.status_code == 201
    b2_items = batch2.json()
    assert b2_items[0]["batch_id"] != b1_items[0]["batch_id"]

    monkeypatch.setattr(
        ocr_route,
        "extract_document_text",
        lambda *_a, **_kw: OCRTextResult("Merchant: ABC Vegetables\nDate: 03/12/2026\nTotal: 80.00", "tesseract", [], 1),
    )
    assert client.post(f"/api/v1/ocr/batches/{b2_items[0]['batch_id']}", headers=auth_headers).status_code == 200

    hierarchy = client.get("/api/v1/receipts/hierarchy", headers=auth_headers).json()
    veg_node = next(c for c in hierarchy["categories"] if c["category_id"] == veg_cat["id"])
    entities = {e["entity_name"]: e for e in veg_node["entities"]}
    assert entities["ABC Vegetables"]["receipt_count"] == 2
    assert entities["XYZ Vegetable Store"]["receipt_count"] == 1

    # Second user cannot access User 1's hierarchy or entity update
    reg2 = client.post(
        "/api/v1/auth/register",
        json={"name": "Other User", "email": "other-hier@example.com", "password": "Password123!"},
    )
    assert reg2.status_code == 201
    login2 = client.post(
        "/api/v1/auth/login",
        json={"email": "other-hier@example.com", "password": "Password123!"},
    )
    user2_headers = {"Authorization": f"Bearer {login2.json()['access_token']}"}

    other_hier = client.get("/api/v1/receipts/hierarchy", headers=user2_headers)
    assert other_hier.status_code == 200
    assert other_hier.json()["total_receipts"] == 0

    forbidden_patch = client.patch(
        f"/api/v1/receipts/{b1_items[0]['id']}/entity",
        headers=user2_headers,
        json={"entity_name": "Hijacked"},
    )
    assert forbidden_patch.status_code == 404

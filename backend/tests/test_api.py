import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

import jwt
from openpyxl import load_workbook
from sqlalchemy import create_engine, text

from app.database import BACKEND_DIR, _resolve_database_url, upgrade_schema
from app.models import ReceiptExtraction, ReceiptLineItem
from app.services.ocr_service import extract_fields
from app.services.ocr_service import OCRProcessingError


def test_registration_login_and_invalid_login(client):
    registered = client.post("/api/v1/auth/register", json={
        "name": "Alice",
        "email": "alice@example.com",
        "password": "secret123",
    })
    assert registered.status_code == 201
    logged_in = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "secret123"})
    assert logged_in.status_code == 200
    assert "access_token" in logged_in.json()
    assert client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong"}).status_code == 401


def test_current_user_and_unauthorized(client, auth_headers):
    assert client.get("/api/v1/users/me").status_code in (401, 403)
    response = client.get("/api/v1/users/me", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["email"] == "test@example.com"


def test_expired_access_token_is_rejected(client):
    expired = jwt.encode(
        {"sub": "1", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)},
        "test-secret-key-for-pytest-only",
        algorithm="HS256",
    )

    response = client.get(
        "/api/v1/users/me",
        headers={"Authorization": f"Bearer {expired}"},
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired token"


def test_relative_sqlite_url_is_anchored_to_backend_directory():
    database_url = _resolve_database_url("sqlite:///app.db")

    assert database_url.database == str((BACKEND_DIR / "app.db").resolve())


def test_frontend_cors_preflight(client):
    response = client.options(
        "/api/v1/transactions",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
    assert response.headers["access-control-allow-credentials"] == "true"


def test_receipt_upload_and_user_access(client, auth_headers):
    upload = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("receipt.png", b"fake-png-content", "image/png")},
    )
    assert upload.status_code == 201
    receipt_id = upload.json()["id"]
    assert client.get(f"/api/v1/receipts/{receipt_id}", headers=auth_headers).status_code == 200
    assert client.delete(f"/api/v1/receipts/{receipt_id}", headers=auth_headers).status_code == 204


def test_transaction_crud_duplicate_and_filters(client, auth_headers):
    payload = {
        "payer_name": "John Doe",
        "transaction_id": "TXN-100",
        "amount": "250.50",
        "transaction_date": "2026-01-10T10:30:00",
        "payment_method": "UPI",
        "reference_number": "REF-1",
    }
    created = client.post("/api/v1/transactions", json=payload, headers=auth_headers)
    assert created.status_code == 201
    first = created.json()

    duplicate = client.post("/api/v1/transactions", json=payload, headers=auth_headers)
    assert duplicate.status_code == 201
    assert duplicate.json()["duplicate_status"] is True

    found = client.get("/api/v1/transactions", params={"payer_name": "john", "payment_method": "UPI"}, headers=auth_headers)
    assert found.status_code == 200
    assert len(found.json()) >= 2

    updated = client.put(f"/api/v1/transactions/{first['id']}", json={"payer_name": "Jane Doe"}, headers=auth_headers)
    assert updated.status_code == 200
    assert updated.json()["payer_name"] == "Jane Doe"
    assert client.delete(f"/api/v1/transactions/{first['id']}", headers=auth_headers).status_code == 204
    assert client.get("/api/v1/analytics/summary", headers=auth_headers).status_code == 404


def test_ocr_field_extraction_and_missing_fields():
    fields = extract_fields(
        "Merchant Receipt\nPayer: Sam Jones\nTransaction ID: TX123\nReference No: REF9\n"
        "Payment method: UPI\nDate: 2026-03-15\nAmount: Rs. 125.50"
    )
    assert fields["payer_name"]["value"] == "Sam Jones"
    assert fields["transaction_id"]["value"] == "TX123"
    assert fields["reference_number"]["value"] == "REF9"
    assert fields["amount"]["value"] == "125.50"
    missing = extract_fields("Unreadable receipt")
    assert missing["transaction_date"]["confidence"] == "not_extracted"


def test_ocr_missing_tesseract_returns_actionable_error(client, auth_headers, monkeypatch):
    upload = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("receipt.png", b"receipt-image", "image/png")},
    )
    assert upload.status_code == 201

    from app.routes import ocr as ocr_route

    def missing_tesseract(_path, _engine, _language, **_kwargs):
        raise OCRProcessingError("Tesseract is not installed or it's not in your PATH.")

    monkeypatch.setattr(ocr_route, "extract_document_text", missing_tesseract)
    response = client.post(f"/api/v1/ocr/{upload.json()['id']}", headers=auth_headers)
    assert response.status_code == 422
    detail = response.json()["detail"].lower()
    assert "tesseract is not installed" in detail
    assert client.delete(f"/api/v1/receipts/{upload.json()['id']}", headers=auth_headers).status_code == 204


def test_additive_schema_upgrade_preserves_existing_receipts(tmp_path):
    legacy_engine = create_engine(f"sqlite:///{tmp_path / 'legacy.db'}")
    with legacy_engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, name VARCHAR(100), "
            "email VARCHAR(255), hashed_password VARCHAR(255), created_at DATETIME)"
        ))
        connection.execute(text(
            "CREATE TABLE receipts (id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, "
            "original_filename VARCHAR(255) NOT NULL, stored_filename VARCHAR(255) NOT NULL, "
            "file_path TEXT NOT NULL, upload_date DATETIME, processing_status VARCHAR(50))"
        ))
        connection.execute(text(
            "INSERT INTO users (id, name, email, hashed_password) "
            "VALUES (1, 'Legacy', 'legacy@example.com', 'hash')"
        ))
        connection.execute(text(
            "INSERT INTO receipts (id, user_id, original_filename, stored_filename, file_path) "
            "VALUES (42, 1, 'old.png', 'old.png', 'old.png')"
        ))

    upgrade_schema(legacy_engine)
    upgrade_schema(legacy_engine)

    with legacy_engine.connect() as connection:
        receipt = connection.execute(
            text("SELECT id, original_filename, category_id FROM receipts WHERE id = 42")
        ).one()
        assert receipt == (42, "old.png", None)
    legacy_engine.dispose()


def test_category_crud_assignment_filters_analytics_and_user_isolation(client, auth_headers):
    created = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "  Groceries ", "description": "Food shopping", "color": "#12abef"},
    )
    assert created.status_code == 201
    category = created.json()
    assert category["name"] == "Groceries"
    assert category["color"] == "#12abef"
    assert client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "groceries"},
    ).status_code == 409

    updated = client.patch(
        f"/api/v1/categories/{category['id']}",
        headers=auth_headers,
        json={"name": "Market", "description": "Weekly purchases"},
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Market"

    first = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("market.png", b"receipt-one", "image/png")},
    ).json()
    second = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("other.png", b"receipt-two", "image/png")},
    ).json()
    assert client.patch(
        f"/api/v1/receipts/{first['id']}/category",
        headers=auth_headers,
        json={"category_id": category["id"]},
    ).status_code == 200
    assert client.patch(
        f"/api/v1/receipts/{second['id']}/category",
        headers=auth_headers,
        json={"category_id": category["id"]},
    ).status_code == 200

    transaction = {
        "receipt_id": first["id"],
        "payer_name": "Corner Market",
        "amount": "45.00",
        "transaction_date": "2026-03-15T10:00:00",
        "payment_method": "Cash",
    }
    assert client.post("/api/v1/transactions", headers=auth_headers, json=transaction).status_code == 201
    transaction["amount"] = "75.00"
    assert client.post("/api/v1/transactions", headers=auth_headers, json=transaction).status_code == 201
    user_id = client.get("/api/v1/users/me", headers=auth_headers).json()["id"]
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        extraction = ReceiptExtraction(
            receipt_id=first["id"],
            user_id=user_id,
            raw_text="Corner Market Milk",
            engine="tesseract",
            status="reviewed",
            fields_json=json.dumps([
                {"key": "merchant_name", "label": "Merchant", "value": "Corner Market", "confidence": "manual"},
                {"key": "total_amount", "label": "Total", "value": "75.00", "confidence": "manual"},
            ]),
            warnings_json="[]",
        )
        db.add(extraction)
        db.flush()
        db.add(ReceiptLineItem(
            extraction_id=extraction.id,
            position=0,
            description="Organic milk",
            confidence="manual",
        ))
        db.commit()
    finally:
        db.close()

    filtered = client.get(
        "/api/v1/receipts",
        headers=auth_headers,
        params={
            "category_id": category["id"],
            "date_from": "2026-03-01T00:00:00",
            "date_to": "2026-03-31T23:59:59",
            "amount_min": "50",
            "merchant": "Market",
            "product": "milk",
            "status_filter": "uploaded",
        },
    )
    assert filtered.status_code == 200
    assert [row["id"] for row in filtered.json()] == [first["id"]]

    registered = client.post(
        "/api/v1/auth/register",
        json={"name": "Other", "email": "other-category@example.com", "password": "password123"},
    )
    assert registered.status_code == 201
    other_token = client.post(
        "/api/v1/auth/login",
        json={"email": "other-category@example.com", "password": "password123"},
    ).json()["access_token"]
    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert client.get("/api/v1/categories", headers=other_headers).json() == []
    assert client.patch(
        f"/api/v1/receipts/{first['id']}/category",
        headers=other_headers,
        json={"category_id": category["id"]},
    ).status_code == 404

    deleted = client.delete(f"/api/v1/categories/{category['id']}", headers=auth_headers)
    assert deleted.status_code == 204
    unassigned = client.get(f"/api/v1/receipts/{first['id']}", headers=auth_headers)
    assert unassigned.status_code == 200
    assert unassigned.json()["category_id"] is None


def test_list_receipt_batches_counts_and_user_isolation(client, auth_headers):
    from io import BytesIO
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (40, 40), color=(255, 255, 255)).save(buf, format="PNG")
    png_bytes = buf.getvalue()

    # Create two batches for user 1
    b1 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[
            ("files", ("b1_a.png", png_bytes, "image/png")),
            ("files", ("b1_b.png", png_bytes, "image/png")),
        ],
    )
    assert b1.status_code == 201
    batch1_id = b1.json()[0]["batch_id"]

    b2 = client.post(
        "/api/v1/receipts/bulk",
        headers=auth_headers,
        files=[("files", ("b2_a.png", png_bytes, "image/png"))],
    )
    assert b2.status_code == 201
    batch2_id = b2.json()[0]["batch_id"]

    res = client.get("/api/v1/receipts/batches", headers=auth_headers)
    assert res.status_code == 200
    by_id = {row["batch_id"]: row for row in res.json()}
    assert by_id[batch1_id]["receipt_count"] == 2
    assert by_id[batch2_id]["receipt_count"] == 1

    # Register & login a second user -> must not see user 1's batches
    client.post(
        "/api/v1/auth/register",
        json={"name": "Batch Isolation User", "email": "batch_iso@example.com", "password": "Password123!"},
    )
    token2 = client.post(
        "/api/v1/auth/login",
        json={"email": "batch_iso@example.com", "password": "Password123!"},
    ).json()["access_token"]
    other_res = client.get(
        "/api/v1/receipts/batches",
        headers={"Authorization": f"Bearer {token2}"},
    )
    assert other_res.status_code == 200
    assert other_res.json() == []


def test_filtered_receipt_pdf_export_includes_category_scope(client, auth_headers):
    category = client.post(
        "/api/v1/categories",
        headers=auth_headers,
        json={"name": "Travel"},
    ).json()
    receipt = client.post(
        "/api/v1/receipts",
        headers=auth_headers,
        files={"file": ("travel.png", b"travel-receipt", "image/png")},
    ).json()
    client.patch(
        f"/api/v1/receipts/{receipt['id']}/category",
        headers=auth_headers,
        json={"category_id": category["id"]},
    )
    from app.database import SessionLocal

    user_id = client.get("/api/v1/users/me", headers=auth_headers).json()["id"]
    db = SessionLocal()
    try:
        db.add(ReceiptExtraction(
            receipt_id=receipt["id"],
            user_id=user_id,
            raw_text="Travel",
            engine="tesseract",
            status="needs_review",
            fields_json="[]",
            warnings_json="[]",
        ))
        db.commit()
    finally:
        db.close()
    unreviewed_export = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={"category_id": category["id"]},
    )
    assert unreviewed_export.status_code == 200
    assert unreviewed_export.content.startswith(b"%PDF")
    db = SessionLocal()
    try:
        db.query(ReceiptExtraction).filter(
            ReceiptExtraction.receipt_id == receipt["id"]
        ).update({"status": "reviewed"})
        db.commit()
    finally:
        db.close()
    response = client.post(
        "/api/v1/exports/receipts/pdf",
        headers=auth_headers,
        json={
            "category_id": category["id"],
            "date_from": "2020-01-01T00:00:00",
            "date_to": "2030-01-01T00:00:00",
        },
    )
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    excel = client.post(
        "/api/v1/exports/receipts/excel",
        headers=auth_headers,
        json={"category_id": category["id"]},
    )
    assert excel.status_code == 200
    workbook = load_workbook(BytesIO(excel.content), read_only=True)
    summary = workbook["Category Summary"]
    assert list(summary.values)[1][:5] == ("Travel", 1, 0, 1, 0)

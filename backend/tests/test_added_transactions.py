def test_manual_transactions_create_and_reuse_added_transactions_category(
    client, auth_headers, second_user_headers=None
):
    # Create first manual transaction -> auto-creates "Added Transactions" category
    first = client.post(
        "/api/v1/transactions",
        headers=auth_headers,
        json={
            "receipt_id": None,
            "payer_name": "Ramesh Rao",
            "transaction_id": "TXN-1001",
            "amount": "1250.00",
            "transaction_date": "2026-12-10T11:30:00",
            "payment_method": "UPI",
            "reference_number": "REF-1001",
        },
    )
    assert first.status_code == 201
    first_data = first.json()
    assert first_data["category_name"] == "Added Transactions"
    assert first_data["category_id"] is not None
    added_cat_id = first_data["category_id"]

    # Create second manual transaction -> reuses the same "Added Transactions" category without duplicates
    second = client.post(
        "/api/v1/transactions",
        headers=auth_headers,
        json={
            "receipt_id": None,
            "payer_name": "Sita Devi",
            "transaction_id": "TXN-1002",
            "amount": "500.00",
            "transaction_date": "2026-12-10T12:00:00",
            "payment_method": "Cash",
            "reference_number": None,
        },
    )
    assert second.status_code == 201
    assert second.json()["category_id"] == added_cat_id

    # Categories endpoint lists "Added Transactions" exactly once
    categories = client.get("/api/v1/categories", headers=auth_headers).json()
    added_cats = [c for c in categories if c["name"] == "Added Transactions"]
    assert len(added_cats) == 1

    # Querying transactions by Added Transactions category_id returns both manual transactions
    cat_txns = client.get(
        f"/api/v1/transactions?category_id={added_cat_id}",
        headers=auth_headers,
    ).json()
    assert len(cat_txns) == 2
    assert {t["payer_name"] for t in cat_txns} == {"Ramesh Rao", "Sita Devi"}


def test_added_transactions_user_isolation(client, auth_headers):
    # User 1 adds a manual transaction
    res = client.post(
        "/api/v1/transactions",
        headers=auth_headers,
        json={
            "receipt_id": None,
            "payer_name": "Private Donor",
            "amount": "900.00",
            "transaction_date": "2026-12-10T10:00:00",
            "payment_method": "Cash",
        },
    )
    assert res.status_code == 201
    cat_id = res.json()["category_id"]

    # Register & login User 2
    client.post(
        "/api/v1/auth/register",
        json={"name": "User Two", "email": "usertwo_added@example.com", "password": "Password123!"},
    )
    token2 = client.post(
        "/api/v1/auth/login",
        json={"email": "usertwo_added@example.com", "password": "Password123!"},
    ).json()["access_token"]
    headers2 = {"Authorization": f"Bearer {token2}"}

    assert client.get("/api/v1/categories", headers=headers2).json() == []
    assert client.get("/api/v1/transactions", headers=headers2).json() == []
    assert client.get(f"/api/v1/transactions?category_id={cat_id}", headers=headers2).json() == []


def test_duplicate_added_transactions_categories_are_consolidated(client, auth_headers):
    from sqlalchemy import text
    from app.database import SessionLocal, upgrade_schema
    from app.models import Category, Transaction

    # Create a manual transaction via API -> creates canonical Added Transactions category
    first = client.post(
        "/api/v1/transactions",
        headers=auth_headers,
        json={
            "receipt_id": None,
            "payer_name": "First Manual",
            "amount": "100.00",
            "transaction_date": "2026-12-10T10:00:00",
        },
    )
    assert first.status_code == 201
    canonical_id = first.json()["category_id"]

    # Simulate pre-existing duplicate category + transaction before unique index existed
    with SessionLocal() as db:
        db.execute(text("DROP INDEX IF EXISTS uq_categories_user_lower_name"))
        user_id = db.get(Category, canonical_id).user_id
        dup = Category(
            user_id=user_id,
            name="Added Transactions",
            description="Duplicate",
            color="#8C7350",
            fields_json="[]",
        )
        db.add(dup)
        db.flush()
        txn2 = Transaction(
            user_id=user_id,
            receipt_id=None,
            category_id=dup.id,
            payer_name="Second Manual",
            amount="250.00",
            transaction_date=first.json()["transaction_date"]
            if isinstance(first.json()["transaction_date"], object)
            else None,
        )
        # Use datetime object directly
        from datetime import datetime
        txn2.transaction_date = datetime(2026, 12, 10, 11, 0, 0)
        db.add(txn2)
        db.commit()

    # Running upgrade_schema() consolidates duplicates and enforces unique index
    upgrade_schema()

    cats = [c for c in client.get("/api/v1/categories", headers=auth_headers).json() if c["name"] == "Added Transactions"]
    assert len(cats) == 1
    assert cats[0]["id"] == canonical_id

    txns = client.get(f"/api/v1/transactions?category_id={canonical_id}", headers=auth_headers).json()
    assert {"First Manual", "Second Manual"}.issubset({t["payer_name"] for t in txns})

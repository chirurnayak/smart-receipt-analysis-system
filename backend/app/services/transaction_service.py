import json
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..models import Category, EntityGroup, Receipt, Transaction

ADDED_TRANSACTIONS_CATEGORY_NAME = "Added Transactions"


def consolidate_duplicate_added_transactions_categories(
    db: Session, user_id: int | None = None
) -> None:
    """Merge any duplicate 'Added Transactions' categories per user into the lowest-ID canonical row."""
    query = db.query(Category).filter(
        func.lower(func.trim(Category.name)) == ADDED_TRANSACTIONS_CATEGORY_NAME.lower()
    )
    if user_id is not None:
        query = query.filter(Category.user_id == user_id)
    rows = query.order_by(Category.user_id.asc(), Category.id.asc()).all()
    if len(rows) <= 1:
        return

    by_user: dict[int, list[Category]] = {}
    for row in rows:
        by_user.setdefault(row.user_id, []).append(row)

    changed = False
    for uid, user_cats in by_user.items():
        if len(user_cats) <= 1:
            continue
        canonical = user_cats[0]
        dup_ids = [c.id for c in user_cats[1:]]
        db.query(Transaction).filter(
            Transaction.user_id == uid,
            Transaction.category_id.in_(dup_ids),
        ).update({Transaction.category_id: canonical.id}, synchronize_session=False)
        db.query(Receipt).filter(
            Receipt.user_id == uid,
            Receipt.category_id.in_(dup_ids),
        ).update({Receipt.category_id: canonical.id}, synchronize_session=False)
        db.query(EntityGroup).filter(
            EntityGroup.user_id == uid,
            EntityGroup.category_id.in_(dup_ids),
        ).update({EntityGroup.category_id: canonical.id}, synchronize_session=False)
        db.flush()
        for dup in user_cats[1:]:
            db.delete(dup)
        changed = True
    if changed:
        db.commit()


def ensure_added_transactions_category(db: Session, user_id: int) -> Category:
    consolidate_duplicate_added_transactions_categories(db, user_id)
    existing = (
        db.query(Category)
        .filter(
            Category.user_id == user_id,
            func.lower(func.trim(Category.name)) == ADDED_TRANSACTIONS_CATEGORY_NAME.lower(),
        )
        .order_by(Category.id.asc())
        .first()
    )
    if existing is not None:
        return existing
    category = Category(
        user_id=user_id,
        name=ADDED_TRANSACTIONS_CATEGORY_NAME,
        description="Manually added transactions from the Dashboard.",
        color="#8C7350",
        fields_json=json.dumps([], ensure_ascii=False),
    )
    try:
        with db.begin_nested():
            db.add(category)
            db.flush()
        return category
    except IntegrityError:
        existing = (
            db.query(Category)
            .filter(
                Category.user_id == user_id,
                func.lower(func.trim(Category.name)) == ADDED_TRANSACTIONS_CATEGORY_NAME.lower(),
            )
            .order_by(Category.id.asc())
            .first()
        )
        if existing is not None:
            return existing
        raise


def backfill_manual_transaction_categories(db: Session, user_id: int) -> None:
    consolidate_duplicate_added_transactions_categories(db, user_id)
    orphan_manual = (
        db.query(Transaction)
        .filter(
            Transaction.user_id == user_id,
            Transaction.receipt_id.is_(None),
            Transaction.category_id.is_(None),
        )
        .all()
    )
    if not orphan_manual:
        return
    category = ensure_added_transactions_category(db, user_id)
    for txn in orphan_manual:
        txn.category_id = category.id
    db.commit()


def normalize_reference(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    return value or None


def update_duplicate_status(db: Session, user_id: int, transaction: Transaction) -> None:
    duplicate = False
    transaction_id = normalize_reference(transaction.transaction_id)
    if transaction_id:
        duplicate = db.query(Transaction).filter(
            Transaction.user_id == user_id,
            Transaction.transaction_id == transaction_id,
            Transaction.id != transaction.id,
        ).first() is not None
    if not duplicate and transaction.payer_name:
        payer = " ".join(transaction.payer_name.lower().split())
        for other in db.query(Transaction).filter(
            Transaction.user_id == user_id,
            Transaction.id != transaction.id,
        ).all():
            if (
                other.payer_name
                and " ".join(other.payer_name.lower().split()) == payer
                and other.amount == transaction.amount
                and other.transaction_date == transaction.transaction_date
            ):
                duplicate = True
                break
    transaction.duplicate_status = duplicate

from datetime import datetime, timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, case, func, or_
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Category, Receipt, ReceiptExtraction, ReceiptLineItem, Transaction, User
from ..services.analytics_service import normalized_payer_count, scoped_query


router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/summary")
def summary(
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    threshold: Decimal = Query(default=Decimal("0")),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    query = scoped_query(db, current_user.id, date_from, date_to)
    result = query.with_entities(
        func.coalesce(func.sum(Transaction.amount), 0),
        func.count(Transaction.id),
        func.avg(Transaction.amount),
        func.max(Transaction.amount),
        func.min(Transaction.amount),
    ).one()
    totals = {}
    payers = {}
    for (payer,) in query.with_entities(Transaction.payer_name).all():
        if payer:
            key = " ".join(payer.casefold().split())
            payers[key] = 0
    payer_sums = {}
    for transaction in query.all():
        if transaction.payer_name:
            key = " ".join(transaction.payer_name.casefold().split())
            payer_sums[key] = payer_sums.get(key, Decimal("0")) + Decimal(transaction.amount)
    above_threshold = sum(1 for amount in payer_sums.values() if amount > threshold)
    total, count, average, highest, lowest = result
    return {
        "total_amount": Decimal(total or 0),
        "transaction_count": count,
        "unique_payers": normalized_payer_count(db, current_user.id, date_from, date_to),
        "payers_above_threshold": above_threshold,
        "average_amount": Decimal(average or 0),
        "highest_payment": Decimal(highest or 0),
        "lowest_payment": Decimal(lowest or 0),
    }


@router.get("/smart")
def smart_analytics(
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    category_id: int | None = Query(default=None, gt=0),
    receipt_id: int | None = Query(default=None, gt=0),
    payment_page: int = Query(default=1, ge=1),
    payment_page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if date_from is not None and date_to is not None and date_from > date_to:
        raise HTTPException(status_code=422, detail="date_from must be before date_to")
    if category_id is not None:
        category = db.get(Category, category_id)
        if category is None or category.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Category not found")
    if receipt_id is not None:
        receipt = db.get(Receipt, receipt_id)
        if receipt is None or receipt.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Receipt not found")

    filters = [Transaction.user_id == current_user.id]
    if date_from is not None:
        filters.append(Transaction.transaction_date >= date_from)
    if date_to is not None:
        filters.append(Transaction.transaction_date <= date_to)
    if category_id is not None:
        filters.append(Receipt.category_id == category_id)
    if receipt_id is not None:
        filters.append(Transaction.receipt_id == receipt_id)

    transactions = db.query(Transaction, Receipt.original_filename).outerjoin(
        Receipt, Transaction.receipt_id == Receipt.id
    ).filter(*filters)
    unique_transactions = transactions.filter(Transaction.duplicate_status.is_(False))
    amount, transaction_count, average = unique_transactions.with_entities(
        func.coalesce(func.sum(Transaction.amount), 0),
        func.count(Transaction.id),
        func.avg(Transaction.amount),
    ).one()
    possible_duplicate_count = transactions.filter(Transaction.duplicate_status.is_(True)).count()

    receipt_payment_filters = [
        Transaction.receipt_id == Receipt.id,
        Transaction.user_id == current_user.id,
        Transaction.duplicate_status.is_(False),
    ]
    if date_from is not None:
        receipt_payment_filters.append(Transaction.transaction_date >= date_from)
    if date_to is not None:
        receipt_payment_filters.append(Transaction.transaction_date <= date_to)
    receipt_rows = (
        db.query(
            Receipt.id,
            Receipt.original_filename,
            Receipt.category_id,
            Category.name,
            func.coalesce(func.sum(Transaction.amount), 0),
            func.count(Transaction.id),
        )
        .outerjoin(Transaction, and_(*receipt_payment_filters))
        .outerjoin(Category, Category.id == Receipt.category_id)
        .filter(Receipt.user_id == current_user.id)
    )
    if category_id is not None:
        receipt_rows = receipt_rows.filter(Receipt.category_id == category_id)
    if receipt_id is not None:
        receipt_rows = receipt_rows.filter(Receipt.id == receipt_id)
    receipt_rows = receipt_rows.group_by(
        Receipt.id, Receipt.original_filename, Receipt.category_id, Category.name
    ).order_by(Receipt.original_filename, Receipt.id).all()

    daily_rows = unique_transactions.with_entities(
        func.date(Transaction.transaction_date),
        func.sum(Transaction.amount),
        func.count(Transaction.id),
    ).group_by(func.date(Transaction.transaction_date)).order_by(
        func.date(Transaction.transaction_date)
    ).all()

    comparison_amount = None
    if date_from is not None and date_to is not None:
        period_duration = date_to - date_from + timedelta(seconds=1)
        previous_start = date_from - period_duration
        previous_query = (
            db.query(Transaction)
            .outerjoin(Receipt, Transaction.receipt_id == Receipt.id)
            .filter(
                Transaction.user_id == current_user.id,
                Transaction.duplicate_status.is_(False),
                Transaction.transaction_date >= previous_start,
                Transaction.transaction_date < date_from,
            )
        )
        if category_id is not None:
            previous_query = previous_query.filter(Receipt.category_id == category_id)
        if receipt_id is not None:
            previous_query = previous_query.filter(Transaction.receipt_id == receipt_id)
        comparison_amount = previous_query.with_entities(
            func.coalesce(func.sum(Transaction.amount), 0)
        ).scalar()

    payment_count = transactions.count()
    payments = [
        {
            "id": transaction.id,
            "receipt_id": transaction.receipt_id,
            "receipt_title": receipt_title,
            "payer_name": transaction.payer_name,
            "transaction_id": transaction.transaction_id,
            "amount": transaction.amount,
            "transaction_date": transaction.transaction_date,
            "payment_method": transaction.payment_method,
            "reference_number": transaction.reference_number,
            "duplicate_status": transaction.duplicate_status,
            "created_at": transaction.created_at,
        }
        for transaction, receipt_title in transactions.order_by(
            Transaction.transaction_date.desc(), Transaction.id.desc()
        ).offset((payment_page - 1) * payment_page_size).limit(payment_page_size).all()
    ]

    return {
        "filters": {
            "date_from": date_from,
            "date_to": date_to,
            "category_id": category_id,
            "receipt_id": receipt_id,
        },
        "summary": {
            "recorded_amount": Decimal(amount or 0),
            "transaction_count": transaction_count,
            "average_transaction_value": Decimal(str(average)) if average is not None else None,
            "possible_duplicates_excluded": possible_duplicate_count,
            "comparison_period_amount": (
                Decimal(comparison_amount) if comparison_amount is not None else None
            ),
        },
        "payment_outcomes_tracked": False,
        "refunds_tracked": False,
        "payment_count": payment_count,
        "payment_page": payment_page,
        "payment_page_size": payment_page_size,
        "receipts": [
            {
                "receipt_id": row[0],
                "receipt_title": row[1],
                "category_id": row[2],
                "category_name": row[3],
                "recorded_amount": Decimal(row[4] or 0),
                "transaction_count": row[5],
            }
            for row in receipt_rows
        ],
        "daily_trend": [
            {
                "date": str(day),
                "recorded_amount": Decimal(day_amount or 0),
                "transaction_count": count,
            }
            for day, day_amount, count in daily_rows
        ],
        "payments": payments,
    }


@router.get("/daily")
def daily(date_from: datetime | None = None, date_to: datetime | None = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = scoped_query(db, current_user.id, date_from, date_to).with_entities(
        func.date(Transaction.transaction_date),
        func.sum(Transaction.amount),
        func.count(Transaction.id),
    ).group_by(func.date(Transaction.transaction_date)).order_by(func.date(Transaction.transaction_date)).all()
    return [{"date": str(day), "total_amount": Decimal(amount), "transaction_count": count} for day, amount, count in rows]


@router.get("/monthly")
def monthly(date_from: datetime | None = None, date_to: datetime | None = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = scoped_query(db, current_user.id, date_from, date_to).with_entities(
        func.strftime("%Y-%m", Transaction.transaction_date),
        func.sum(Transaction.amount),
        func.count(Transaction.id),
    ).group_by(func.strftime("%Y-%m", Transaction.transaction_date)).order_by(func.strftime("%Y-%m", Transaction.transaction_date)).all()
    return [{"month": str(month), "total_amount": Decimal(amount), "transaction_count": count} for month, amount, count in rows]


@router.get("/payment-methods")
def payment_methods(date_from: datetime | None = None, date_to: datetime | None = None, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    rows = scoped_query(db, current_user.id, date_from, date_to).with_entities(
        func.coalesce(Transaction.payment_method, "Unknown"),
        func.sum(Transaction.amount),
        func.count(Transaction.id),
    ).group_by(Transaction.payment_method).order_by(func.sum(Transaction.amount).desc()).all()
    return [{"payment_method": method, "total_amount": Decimal(amount), "transaction_count": count} for method, amount, count in rows]


@router.get("/categories")
def category_breakdown(
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    category_id: int | None = Query(default=None, gt=0),
    uncategorized: bool = False,
    month: int | None = Query(default=None, ge=1, le=12),
    year: int | None = Query(default=None, ge=2000, le=2100),
    amount_min: Decimal | None = Query(default=None, ge=0),
    amount_max: Decimal | None = Query(default=None, ge=0),
    merchant: str | None = None,
    product: str | None = None,
    status_filter: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    if category_id is not None:
        if uncategorized:
            raise HTTPException(status_code=422, detail="Choose either a category or uncategorized receipts")
        category = db.get(Category, category_id)
        if category is None or category.user_id != current_user.id:
            raise HTTPException(status_code=404, detail="Category not found")

    latest_transactions = (
        db.query(
            Transaction.receipt_id.label("receipt_id"),
            func.max(Transaction.id).label("transaction_id"),
        )
        .filter(Transaction.user_id == current_user.id, Transaction.receipt_id.isnot(None))
        .group_by(Transaction.receipt_id)
        .subquery()
    )
    filters = [Receipt.user_id == current_user.id]
    if category_id is not None:
        filters.append(Receipt.category_id == category_id)
    elif uncategorized:
        filters.append(Receipt.category_id.is_(None))
    if status_filter:
        filters.append(Receipt.processing_status == status_filter)
    financial_date = func.coalesce(Transaction.transaction_date, Receipt.upload_date)
    if date_from is not None:
        filters.append(financial_date >= date_from)
    if date_to is not None:
        filters.append(financial_date <= date_to)
    if month is not None:
        filters.append(func.strftime("%m", financial_date) == f"{month:02d}")
    if year is not None:
        filters.append(func.strftime("%Y", financial_date) == str(year))
    if amount_min is not None:
        filters.append(Transaction.amount >= amount_min)
    if amount_max is not None:
        filters.append(Transaction.amount <= amount_max)
    if merchant:
        term = f"%{merchant.strip()}%"
        field_match = db.query(ReceiptExtraction.id).filter(
            ReceiptExtraction.receipt_id == Receipt.id,
            ReceiptExtraction.user_id == current_user.id,
            ReceiptExtraction.fields_json.ilike(term),
        ).exists()
        filters.append(or_(Transaction.payer_name.ilike(term), field_match))
    if product:
        product_exists = (
            db.query(ReceiptLineItem.id)
            .join(ReceiptExtraction, ReceiptLineItem.extraction_id == ReceiptExtraction.id)
            .filter(
                ReceiptExtraction.receipt_id == Receipt.id,
                ReceiptExtraction.user_id == current_user.id,
                ReceiptLineItem.description.ilike(f"%{product.strip()}%"),
            )
            .exists()
        )
        filters.append(product_exists)
    query = (
        db.query(
            Receipt.category_id,
            Category.name,
            Category.color,
            func.count(Receipt.id),
            func.sum(case((Transaction.id.isnot(None), 1), else_=0)),
            func.coalesce(func.sum(Transaction.amount), 0),
            func.avg(Transaction.amount),
            func.max(Transaction.amount),
            func.min(Transaction.amount),
        )
        .select_from(Receipt)
        .outerjoin(latest_transactions, latest_transactions.c.receipt_id == Receipt.id)
        .outerjoin(Transaction, Transaction.id == latest_transactions.c.transaction_id)
        .outerjoin(Category, Category.id == Receipt.category_id)
        .filter(*filters)
    )
    grouped = query.group_by(Receipt.category_id, Category.name, Category.color).all()

    rows = []
    for row in grouped:
        category_filter = (
            Receipt.category_id == row[0] if row[0] is not None else Receipt.category_id.is_(None)
        )

        def period_trend(period: str):
            return (
                db.query(
                    func.strftime(period, financial_date),
                    func.coalesce(func.sum(Transaction.amount), 0),
                    func.count(Transaction.id),
                )
                .select_from(Receipt)
                .outerjoin(latest_transactions, latest_transactions.c.receipt_id == Receipt.id)
                .outerjoin(Transaction, Transaction.id == latest_transactions.c.transaction_id)
                .filter(*filters, category_filter)
                .group_by(func.strftime(period, financial_date))
                .order_by(func.strftime(period, financial_date))
                .all()
            )

        trends = period_trend("%Y-%m-%d")
        weekly_trends = period_trend("%Y-%W")
        monthly_trends = period_trend("%Y-%m")
        recent_receipts = (
            db.query(
                Receipt.id,
                Receipt.original_filename,
                Transaction.amount,
            )
            .select_from(Receipt)
            .outerjoin(latest_transactions, latest_transactions.c.receipt_id == Receipt.id)
            .outerjoin(Transaction, Transaction.id == latest_transactions.c.transaction_id)
            .filter(*filters, category_filter)
            .order_by(financial_date.desc(), Receipt.id.desc())
            .limit(3)
            .all()
        )
        receipt_count, confirmed_count = row[3], row[4]
        rows.append({
            "category_id": row[0],
            "category_name": row[1] or "Uncategorized",
            "color": row[2] or "#8993a6",
            "receipt_count": receipt_count,
            "confirmed_receipt_count": confirmed_count,
            "incomplete_receipt_count": receipt_count - confirmed_count,
            "total_amount": Decimal(row[5] or 0),
            "average_amount": Decimal(row[6] or 0),
            "highest_amount": Decimal(row[7] or 0),
            "lowest_amount": Decimal(row[8] or 0),
            "spending_over_time": [
                {"date": str(day), "total_amount": Decimal(amount or 0), "receipt_count": count}
                for day, amount, count in trends
            ],
            "spending_by_week": [
                {"week": str(week), "total_amount": Decimal(amount or 0), "receipt_count": count}
                for week, amount, count in weekly_trends
            ],
            "spending_by_month": [
                {"month": str(month), "total_amount": Decimal(amount or 0), "receipt_count": count}
                for month, amount, count in monthly_trends
            ],
            "recent_receipts": [
                {
                    "receipt_id": receipt_id,
                    "filename": filename,
                    "amount": Decimal(amount) if amount is not None else None,
                }
                for receipt_id, filename, amount in recent_receipts
            ],
        })
    return rows

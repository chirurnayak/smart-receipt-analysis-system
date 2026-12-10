import json

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..auth import get_current_user
from ..database import get_db
from ..models import Category, Receipt, User
from ..schemas import (
    CategoryCreate,
    CategoryFieldDefinition,
    CategoryFieldsUpdate,
    CategoryOut,
    CategoryUpdate,
)
from ..services.category_fields import (
    default_fields_for_category,
    normalize_category_fields,
    parse_category_fields_json,
)
from ..services.transaction_service import backfill_manual_transaction_categories


router = APIRouter(prefix="/categories", tags=["categories"])


def _owned_category(db: Session, category_id: int, user: User) -> Category:
    category = db.get(Category, category_id)
    if category is None or category.user_id != user.id:
        raise HTTPException(status_code=404, detail="Category not found")
    return category


def _ensure_unique_name(db: Session, user_id: int, name: str, exclude_id: int | None = None) -> None:
    query = db.query(Category).filter(
        Category.user_id == user_id,
        func.lower(Category.name) == name.casefold(),
    )
    if exclude_id is not None:
        query = query.filter(Category.id != exclude_id)
    if query.first():
        raise HTTPException(status_code=409, detail="A category with this name already exists")


def _category_out(category: Category) -> CategoryOut:
    fields = parse_category_fields_json(getattr(category, "fields_json", None))
    if not fields and getattr(category, "fields_json", "[]") == "[]":
        fields = default_fields_for_category(category.name)
    return CategoryOut(
        id=category.id,
        name=category.name,
        description=category.description,
        color=category.color,
        fields=[CategoryFieldDefinition(**field) for field in fields],
        created_at=category.created_at,
    )


@router.get("/presets", response_model=list[CategoryFieldDefinition])
def get_category_field_preset(
    name: str = Query(default="general", min_length=1, max_length=80),
    current_user: User = Depends(get_current_user),
):
    del current_user
    return [CategoryFieldDefinition(**field) for field in default_fields_for_category(name)]


@router.get("", response_model=list[CategoryOut])
def list_categories(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    backfill_manual_transaction_categories(db, current_user.id)
    categories = (
        db.query(Category)
        .filter(Category.user_id == current_user.id)
        .order_by(Category.name)
        .all()
    )
    return [_category_out(category) for category in categories]


@router.post("", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Category name cannot be empty")
    _ensure_unique_name(db, current_user.id, name)
    fields = (
        normalize_category_fields([field.model_dump() for field in payload.fields])
        if payload.fields is not None
        else default_fields_for_category(name)
    )
    category = Category(
        user_id=current_user.id,
        name=name,
        description=payload.description.strip(),
        color=payload.color,
        fields_json=json.dumps(fields, ensure_ascii=False),
    )
    db.add(category)
    db.commit()
    db.refresh(category)
    return _category_out(category)


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: int,
    payload: CategoryUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    category = _owned_category(db, category_id, current_user)
    changes = payload.model_dump(exclude_unset=True)
    if "name" in changes:
        name = changes["name"].strip()
        if not name:
            raise HTTPException(status_code=422, detail="Category name cannot be empty")
        _ensure_unique_name(db, current_user.id, name, category.id)
        changes["name"] = name
    if "description" in changes:
        changes["description"] = changes["description"].strip()
    if "fields" in changes:
        raw_fields = changes.pop("fields")
        category.fields_json = json.dumps(
            normalize_category_fields(raw_fields or []),
            ensure_ascii=False,
        )
    for field, value in changes.items():
        setattr(category, field, value)
    db.commit()
    db.refresh(category)
    return _category_out(category)


@router.put("/{category_id}/fields", response_model=CategoryOut)
def update_category_fields(
    category_id: int,
    payload: CategoryFieldsUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    category = _owned_category(db, category_id, current_user)
    normalized = normalize_category_fields([field.model_dump() for field in payload.fields])
    category.fields_json = json.dumps(normalized, ensure_ascii=False)
    db.commit()
    db.refresh(category)
    return _category_out(category)


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(
    category_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    category = _owned_category(db, category_id, current_user)
    db.query(Receipt).filter(
        Receipt.user_id == current_user.id,
        Receipt.category_id == category.id,
    ).update({Receipt.category_id: None}, synchronize_session=False)
    db.delete(category)
    db.commit()

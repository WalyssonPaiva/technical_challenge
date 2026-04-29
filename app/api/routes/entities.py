from __future__ import annotations

from typing import TypeVar
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session
from app.api.schemas import (
    AddressCreate,
    PageResponse,
    AddressRead,
    AddressUpdate,
    CompanyCreate,
    CompanyRead,
    CompanyUpdate,
    ContactCreate,
    ContactRead,
    ContactUpdate,
    DealCreate,
    DealRead,
    DealUpdate,
)
from app.core.time import utcnow
from app.db.models import Address, Company, Contact, ContactDeal, Deal

router = APIRouter(prefix="/api/v1", tags=["entities"])

T = TypeVar("T")
DEFAULT_PAGE = 1
DEFAULT_LIMIT = 20
MAX_LIMIT = 100


def _apply_local_change(record: object) -> None:
    now = utcnow()
    record.updated_at = now
    record.deleted_at = None
    record.needs_sync = True
    record.needs_review = False
    record.sync_error = None


def _soft_delete(record: object) -> None:
    now = utcnow()
    record.updated_at = now
    record.deleted_at = now
    record.needs_sync = True
    record.needs_review = False
    record.sync_error = None


def _active_filter(stmt: Select[T], model, include_deleted: bool) -> Select[T]:
    if include_deleted:
        return stmt
    return stmt.where(model.deleted_at.is_(None))


def _paginate(
    session: Session,
    stmt: Select[T],
    *,
    page: int,
    limit: int,
) -> tuple[list[T], int, int]:
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    pages = (total + limit - 1) // limit if total else 0
    items = session.scalars(stmt.offset((page - 1) * limit).limit(limit)).all()
    return items, total, pages


def _page_response(items: list[T], *, page: int, limit: int, total: int, pages: int) -> PageResponse[T]:
    return PageResponse[T](
        items=items,
        page=page,
        limit=limit,
        total=total,
        pages=pages,
        has_next=page < pages,
        has_previous=page > 1,
    )


def _get_or_404(
    session: Session,
    model,
    entity_id: UUID,
    *,
    include_deleted: bool = False,
    label: str,
):
    record = session.get(model, entity_id)
    if record is None or (record.deleted_at is not None and not include_deleted):
        raise HTTPException(status_code=404, detail=f"{label} {entity_id} not found")
    return record


def _get_active_company(session: Session, company_id: UUID) -> Company:
    return _get_or_404(session, Company, company_id, label="Company")


def _deal_to_read(session: Session, deal: Deal) -> DealRead:
    contact_ids = session.scalars(
        select(ContactDeal.contact_id).where(ContactDeal.deal_id == deal.id).order_by(ContactDeal.contact_id.asc())
    ).all()
    return DealRead.model_validate(
        {
            "id": deal.id,
            "name": deal.name,
            "stage": deal.stage,
            "amount": deal.amount,
            "currency": deal.currency,
            "close_date": deal.close_date,
            "contact_ids": contact_ids,
            "created_at": deal.created_at,
            "updated_at": deal.updated_at,
            "deleted_at": deal.deleted_at,
            "external_id": deal.external_id,
            "remote_updated_at": deal.remote_updated_at,
            "needs_sync": deal.needs_sync,
            "needs_review": deal.needs_review,
            "sync_error": deal.sync_error,
        }
    )


def _commit_and_refresh(session: Session, record: object) -> None:
    session.add(record)
    session.commit()
    session.refresh(record)


@router.get("/companies", response_model=PageResponse[CompanyRead])
def list_companies(
    include_deleted: bool = Query(False),
    page: int = Query(DEFAULT_PAGE, ge=1),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    session: Session = Depends(get_db_session),
) -> PageResponse[CompanyRead]:
    stmt = _active_filter(select(Company).order_by(Company.created_at.asc()), Company, include_deleted)
    items, total, pages = _paginate(session, stmt, page=page, limit=limit)
    return _page_response(
        [CompanyRead.model_validate(record) for record in items],
        page=page,
        limit=limit,
        total=total,
        pages=pages,
    )


@router.get("/companies/{company_id}", response_model=CompanyRead)
def get_company(
    company_id: UUID,
    include_deleted: bool = Query(False),
    session: Session = Depends(get_db_session),
) -> CompanyRead:
    return CompanyRead.model_validate(
        _get_or_404(session, Company, company_id, include_deleted=include_deleted, label="Company")
    )


@router.post("/companies", response_model=CompanyRead, status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyCreate,
    session: Session = Depends(get_db_session),
) -> CompanyRead:
    company = Company(
        name=payload.name,
        domain=payload.domain,
        industry=payload.industry,
        size=payload.size,
    )
    _apply_local_change(company)
    _commit_and_refresh(session, company)
    return CompanyRead.model_validate(company)


@router.patch("/companies/{company_id}", response_model=CompanyRead)
def patch_company(
    company_id: UUID,
    payload: CompanyUpdate,
    session: Session = Depends(get_db_session),
) -> CompanyRead:
    company = _get_or_404(session, Company, company_id, label="Company")
    data = payload.model_dump(exclude_unset=True)
    if data:
        for field, value in data.items():
            setattr(company, field, value)
        _apply_local_change(company)
        _commit_and_refresh(session, company)
    return CompanyRead.model_validate(company)


@router.delete("/companies/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_company(
    company_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    company = _get_or_404(session, Company, company_id, label="Company")
    _soft_delete(company)
    _commit_and_refresh(session, company)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/addresses", response_model=PageResponse[AddressRead])
def list_addresses(
    include_deleted: bool = Query(False),
    page: int = Query(DEFAULT_PAGE, ge=1),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    session: Session = Depends(get_db_session),
) -> PageResponse[AddressRead]:
    stmt = _active_filter(select(Address).order_by(Address.created_at.asc()), Address, include_deleted)
    items, total, pages = _paginate(session, stmt, page=page, limit=limit)
    return _page_response(
        [AddressRead.model_validate(record) for record in items],
        page=page,
        limit=limit,
        total=total,
        pages=pages,
    )


@router.get("/addresses/{address_id}", response_model=AddressRead)
def get_address(
    address_id: UUID,
    include_deleted: bool = Query(False),
    session: Session = Depends(get_db_session),
) -> AddressRead:
    return AddressRead.model_validate(
        _get_or_404(session, Address, address_id, include_deleted=include_deleted, label="Address")
    )


@router.post("/addresses", response_model=AddressRead, status_code=status.HTTP_201_CREATED)
def create_address(
    payload: AddressCreate,
    session: Session = Depends(get_db_session),
) -> AddressRead:
    _get_active_company(session, payload.company_id)

    existing = session.scalar(select(Address).where(Address.company_id == payload.company_id))
    if existing is not None and existing.deleted_at is None:
        raise HTTPException(status_code=409, detail=f"Company {payload.company_id} already has an address")

    address = existing or Address(company_id=payload.company_id)
    address.line1 = payload.line1
    address.line2 = payload.line2
    address.city = payload.city
    address.state = payload.state
    address.postal_code = payload.postal_code
    address.country = payload.country
    _apply_local_change(address)
    _commit_and_refresh(session, address)
    return AddressRead.model_validate(address)


@router.patch("/addresses/{address_id}", response_model=AddressRead)
def patch_address(
    address_id: UUID,
    payload: AddressUpdate,
    session: Session = Depends(get_db_session),
) -> AddressRead:
    address = _get_or_404(session, Address, address_id, label="Address")
    data = payload.model_dump(exclude_unset=True)
    if data:
        for field, value in data.items():
            setattr(address, field, value)
        _apply_local_change(address)
        _commit_and_refresh(session, address)
    return AddressRead.model_validate(address)


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(
    address_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    address = _get_or_404(session, Address, address_id, label="Address")
    _soft_delete(address)
    _commit_and_refresh(session, address)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/contacts", response_model=PageResponse[ContactRead])
def list_contacts(
    include_deleted: bool = Query(False),
    page: int = Query(DEFAULT_PAGE, ge=1),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    session: Session = Depends(get_db_session),
) -> PageResponse[ContactRead]:
    stmt = _active_filter(select(Contact).order_by(Contact.created_at.asc()), Contact, include_deleted)
    items, total, pages = _paginate(session, stmt, page=page, limit=limit)
    return _page_response(
        [ContactRead.model_validate(record) for record in items],
        page=page,
        limit=limit,
        total=total,
        pages=pages,
    )


@router.get("/contacts/{contact_id}", response_model=ContactRead)
def get_contact(
    contact_id: UUID,
    include_deleted: bool = Query(False),
    session: Session = Depends(get_db_session),
) -> ContactRead:
    return ContactRead.model_validate(
        _get_or_404(session, Contact, contact_id, include_deleted=include_deleted, label="Contact")
    )


@router.post("/contacts", response_model=ContactRead, status_code=status.HTTP_201_CREATED)
def create_contact(
    payload: ContactCreate,
    session: Session = Depends(get_db_session),
) -> ContactRead:
    _get_active_company(session, payload.company_id)
    contact = Contact(
        company_id=payload.company_id,
        first_name=payload.first_name,
        last_name=payload.last_name,
        email=payload.email,
        phone=payload.phone,
        title=payload.title,
    )
    _apply_local_change(contact)
    _commit_and_refresh(session, contact)
    return ContactRead.model_validate(contact)


@router.patch("/contacts/{contact_id}", response_model=ContactRead)
def patch_contact(
    contact_id: UUID,
    payload: ContactUpdate,
    session: Session = Depends(get_db_session),
) -> ContactRead:
    contact = _get_or_404(session, Contact, contact_id, label="Contact")
    data = payload.model_dump(exclude_unset=True)
    if "company_id" in data and data["company_id"] is not None:
        _get_active_company(session, data["company_id"])
    if data:
        for field, value in data.items():
            setattr(contact, field, value)
        _apply_local_change(contact)
        _commit_and_refresh(session, contact)
    return ContactRead.model_validate(contact)


@router.delete("/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_contact(
    contact_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    contact = _get_or_404(session, Contact, contact_id, label="Contact")
    _soft_delete(contact)
    _commit_and_refresh(session, contact)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/deals", response_model=PageResponse[DealRead])
def list_deals(
    include_deleted: bool = Query(False),
    page: int = Query(DEFAULT_PAGE, ge=1),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    session: Session = Depends(get_db_session),
) -> PageResponse[DealRead]:
    stmt = _active_filter(select(Deal).order_by(Deal.created_at.asc()), Deal, include_deleted)
    items, total, pages = _paginate(session, stmt, page=page, limit=limit)
    return _page_response(
        [_deal_to_read(session, record) for record in items],
        page=page,
        limit=limit,
        total=total,
        pages=pages,
    )


@router.get("/deals/{deal_id}", response_model=DealRead)
def get_deal(
    deal_id: UUID,
    include_deleted: bool = Query(False),
    session: Session = Depends(get_db_session),
) -> DealRead:
    deal = _get_or_404(session, Deal, deal_id, include_deleted=include_deleted, label="Deal")
    return _deal_to_read(session, deal)


@router.post("/deals", response_model=DealRead, status_code=status.HTTP_201_CREATED)
def create_deal(
    payload: DealCreate,
    session: Session = Depends(get_db_session),
) -> DealRead:
    deal = Deal(
        name=payload.name,
        stage=payload.stage.value,
        amount=payload.amount,
        currency=payload.currency,
        close_date=payload.close_date,
    )
    _apply_local_change(deal)
    _commit_and_refresh(session, deal)
    return _deal_to_read(session, deal)


@router.patch("/deals/{deal_id}", response_model=DealRead)
def patch_deal(
    deal_id: UUID,
    payload: DealUpdate,
    session: Session = Depends(get_db_session),
) -> DealRead:
    deal = _get_or_404(session, Deal, deal_id, label="Deal")
    data = payload.model_dump(exclude_unset=True)
    if "stage" in data and data["stage"] is not None:
        data["stage"] = data["stage"].value
    if data:
        for field, value in data.items():
            setattr(deal, field, value)
        _apply_local_change(deal)
        _commit_and_refresh(session, deal)
    return _deal_to_read(session, deal)


@router.delete("/deals/{deal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_deal(
    deal_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    deal = _get_or_404(session, Deal, deal_id, label="Deal")
    _soft_delete(deal)
    _commit_and_refresh(session, deal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/deals/{deal_id}/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def associate_deal_contact(
    deal_id: UUID,
    contact_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    deal = _get_or_404(session, Deal, deal_id, label="Deal")
    _get_or_404(session, Contact, contact_id, label="Contact")
    existing = session.get(ContactDeal, (deal_id, contact_id))
    if existing is None:
        session.add(ContactDeal(deal_id=deal_id, contact_id=contact_id))
        _apply_local_change(deal)
        session.add(deal)
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/deals/{deal_id}/contacts/{contact_id}", status_code=status.HTTP_204_NO_CONTENT)
def disassociate_deal_contact(
    deal_id: UUID,
    contact_id: UUID,
    session: Session = Depends(get_db_session),
) -> Response:
    deal = _get_or_404(session, Deal, deal_id, label="Deal")
    existing = session.get(ContactDeal, (deal_id, contact_id))
    if existing is not None:
        session.delete(existing)
        _apply_local_change(deal)
        session.add(deal)
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)

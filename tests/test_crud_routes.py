from __future__ import annotations

from collections.abc import Iterator

from fastapi.testclient import TestClient

from app.api.dependencies import get_db_session
from app.main import create_app


def make_client(session_factory) -> TestClient:
    app = create_app()

    def override_get_db_session() -> Iterator:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db_session] = override_get_db_session
    return TestClient(app)


def test_local_crud_routes_cover_all_entities(session_factory):
    client = make_client(session_factory)

    company = client.post(
        "/api/v1/companies",
        json={
            "name": "Local Co",
            "domain": "local.test",
            "industry": "Software",
            "size": "11-50",
        },
    )
    assert company.status_code == 201
    company_body = company.json()
    company_id = company_body["id"]
    assert company_body["needs_sync"] is True
    assert company_body["external_id"] is None

    address = client.post(
        "/api/v1/addresses",
        json={
            "company_id": company_id,
            "line1": "123 Main St",
            "line2": None,
            "city": "Sao Paulo",
            "state": "SP",
            "postal_code": "01000-000",
            "country": "br",
        },
    )
    assert address.status_code == 201
    assert address.json()["country"] == "BR"

    contact = client.post(
        "/api/v1/contacts",
        json={
            "company_id": company_id,
            "first_name": "Ana",
            "last_name": "Silva",
            "email": "ana@local.test",
            "phone": "+55 11 99999-9999",
            "title": "CTO",
        },
    )
    assert contact.status_code == 201
    contact_id = contact.json()["id"]

    deal = client.post(
        "/api/v1/deals",
        json={
            "name": "Pilot",
            "stage": "qualified",
            "amount": "1000.00",
            "currency": "brl",
            "close_date": "2026-05-15",
        },
    )
    assert deal.status_code == 201
    deal_id = deal.json()["id"]
    assert deal.json()["currency"] == "BRL"

    associate = client.post(f"/api/v1/deals/{deal_id}/contacts/{contact_id}")
    assert associate.status_code == 204

    deal_read = client.get(f"/api/v1/deals/{deal_id}")
    assert deal_read.status_code == 200
    assert deal_read.json()["contact_ids"] == [contact_id]

    patch_company = client.patch(f"/api/v1/companies/{company_id}", json={"domain": "updated.test"})
    assert patch_company.status_code == 200
    assert patch_company.json()["domain"] == "updated.test"
    assert patch_company.json()["needs_sync"] is True

    delete_contact = client.delete(f"/api/v1/contacts/{contact_id}")
    assert delete_contact.status_code == 204
    assert client.get(f"/api/v1/contacts/{contact_id}").status_code == 404
    deleted_contact = client.get(f"/api/v1/contacts/{contact_id}?include_deleted=true")
    assert deleted_contact.status_code == 200
    assert deleted_contact.json()["deleted_at"] is not None


def test_company_list_excludes_deleted_by_default(session_factory):
    client = make_client(session_factory)

    created = client.post("/api/v1/companies", json={"name": "Ghost Co"})
    company_id = created.json()["id"]

    assert client.delete(f"/api/v1/companies/{company_id}").status_code == 204

    companies = client.get("/api/v1/companies")
    assert companies.status_code == 200
    assert companies.json()["items"] == []
    assert companies.json()["total"] == 0

    companies_with_deleted = client.get("/api/v1/companies?include_deleted=true")
    assert companies_with_deleted.status_code == 200
    assert len(companies_with_deleted.json()["items"]) == 1
    assert companies_with_deleted.json()["total"] == 1


def test_company_list_uses_page_and_limit_pagination(session_factory):
    client = make_client(session_factory)

    for index in range(5):
        response = client.post("/api/v1/companies", json={"name": f"Company {index}"})
        assert response.status_code == 201

    page_one = client.get("/api/v1/companies?page=1&limit=2")
    assert page_one.status_code == 200
    page_one_body = page_one.json()
    assert page_one_body["page"] == 1
    assert page_one_body["limit"] == 2
    assert page_one_body["total"] == 5
    assert page_one_body["pages"] == 3
    assert page_one_body["has_next"] is True
    assert page_one_body["has_previous"] is False
    assert len(page_one_body["items"]) == 2
    assert page_one_body["items"][0]["name"] == "Company 0"

    page_three = client.get("/api/v1/companies?page=3&limit=2")
    assert page_three.status_code == 200
    page_three_body = page_three.json()
    assert page_three_body["page"] == 3
    assert page_three_body["limit"] == 2
    assert page_three_body["total"] == 5
    assert page_three_body["pages"] == 3
    assert page_three_body["has_next"] is False
    assert page_three_body["has_previous"] is True
    assert len(page_three_body["items"]) == 1
    assert page_three_body["items"][0]["name"] == "Company 4"

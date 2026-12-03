"""Fast phone-format and owner-access checks; no WhatsApp or database connection."""

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

import app.whatsapp as pairing
from app.db import get_db
from app.whatsapp_contacts import ContactIn, ContactUpdate, normalize_phone, router


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("98765 43210", "+919876543210"),
        ("919876543210", "+919876543210"),
        ("+91 (98765) 43210", "+919876543210"),
        ("0012025550101", "+12025550101"),
        ("+1 (202) 555-0101", "+12025550101"),
    ],
)
def test_numbers_have_one_canonical_identity(raw, expected):
    assert normalize_phone(raw) == expected


@pytest.mark.parametrize(
    "phone",
    [
        "",
        "123",
        "+0123456789",
        "++919876543210",
        "my number 9876543210",
        "+1234567890123456",
        "१२३४५६७८९०",
    ],
)
def test_invalid_numbers_are_rejected(phone):
    with pytest.raises((ValueError, ValidationError)):
        ContactIn(phone=phone)


def test_patch_does_not_enable_a_contact_unintentionally():
    assert ContactUpdate(name="Renamed").model_dump(exclude_unset=True) == {
        "name": "Renamed"
    }
    assert ContactUpdate(enabled=False).model_dump(exclude_unset=True) == {
        "enabled": False
    }
    with pytest.raises(ValidationError):
        ContactUpdate(phone=None)
    assert ContactIn(phone="+12025550101", name="  Test  Friend ").name == "Test Friend"


def test_contact_routes_require_owner_access_before_using_database(monkeypatch):
    settings = SimpleNamespace(
        app_env="production",
        cors_origins="http://localhost:8081",
        whatsapp_admin_key="owner-key",
    )
    monkeypatch.setattr(pairing, "get_settings", lambda: settings)

    async def no_db():
        yield None

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = no_db
    with TestClient(app, client=("192.168.1.20", 1234)) as c:
        for method, path, body in [
            ("GET", "/whatsapp/contacts", None),
            ("POST", "/whatsapp/contacts", {"phone": "+12025550101"}),
            ("PATCH", "/whatsapp/contacts/1", {"enabled": False}),
            ("DELETE", "/whatsapp/contacts/1", None),
        ]:
            assert c.request(method, path, json=body).status_code == 401
        assert (
            c.get(
                "/whatsapp/contacts",
                headers={
                    "Origin": "https://untrusted.example",
                    "X-WhatsApp-Admin-Key": "owner-key",
                },
            ).status_code
            == 403
        )

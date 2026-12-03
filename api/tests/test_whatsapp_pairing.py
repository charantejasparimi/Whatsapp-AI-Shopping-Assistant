"""QR pairing proxy tests; no database, account pairing or message sending."""

import asyncio
import base64
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.whatsapp as wa


@pytest.fixture
def settings(monkeypatch):
    settings = SimpleNamespace(
        app_env="development",
        cors_origins="http://localhost:8081",
        whatsapp_admin_key="",
        whatsapp_bridge_secret="bridge-test-secret",
        whatsapp_bridge_url="http://127.0.0.1:3002",
    )
    monkeypatch.setattr(wa, "get_settings", lambda: settings)
    return settings


def client(host="127.0.0.1"):
    app = FastAPI()
    app.include_router(wa.router)
    return TestClient(app, client=(host, 12345))


def test_status_has_no_connect_side_effect_and_is_not_cached(settings, monkeypatch):
    calls = []

    async def bridge(method, path):
        calls.append((method, path))
        return wa.ConnectionStatus(status="disconnected")

    monkeypatch.setattr(wa, "_bridge", bridge)
    with client() as c:
        r = c.get("/whatsapp/status", headers={"Origin": "http://localhost:8081"})
        assert r.status_code == 200
        assert r.json()["auto_replies_enabled"] is False
        assert r.headers["cache-control"] == "no-store, private"
        assert calls == [("GET", "/status")]
        r = c.post("/whatsapp/connect")
        assert r.status_code == 200
        assert calls[-1] == ("POST", "/connect")


@pytest.mark.parametrize(
    "host,production", [("192.168.1.20", False), ("127.0.0.1", True)]
)
def test_remote_and_production_require_owner_key(
    settings, monkeypatch, host, production
):
    settings.app_env = "production" if production else "development"

    async def bridge(*_args):
        return wa.ConnectionStatus(status="disconnected")

    monkeypatch.setattr(wa, "_bridge", bridge)
    with client(host) as c:
        assert c.get("/whatsapp/status").status_code == 401
        settings.whatsapp_admin_key = "owner-test-secret"
        assert (
            c.get(
                "/whatsapp/status", headers={"X-WhatsApp-Admin-Key": "wrong"}
            ).status_code
            == 401
        )
        assert (
            c.get(
                "/whatsapp/status",
                headers={"X-WhatsApp-Admin-Key": settings.whatsapp_admin_key},
            ).status_code
            == 200
        )


def test_configured_key_is_required_locally_too(settings):
    settings.whatsapp_admin_key = "owner-test-secret"
    with client() as c:
        assert c.post("/whatsapp/connect").status_code == 401


def test_other_websites_cannot_control_local_pairing(settings):
    with client() as c:
        for origin in ("https://untrusted.example", "null"):
            assert (
                c.post("/whatsapp/connect", headers={"Origin": origin}).status_code
                == 403
            )


def qr_payload(**extra):
    return {
        "status": "qr",
        "qr_data_url": "data:image/png;base64,"
        + base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(),
        "qr_expires_at": (datetime.now(UTC) + timedelta(seconds=45)).isoformat(),
        "auto_replies_enabled": False,
    } | extra


def test_expired_qr_is_never_returned():
    result = wa._clean_status(
        qr_payload(qr_expires_at=(datetime.now(UTC) - timedelta(seconds=1)).isoformat())
    )
    assert result.status == "disconnected" and result.last_error == "qr_expired"
    assert result.qr_data_url is None


def test_pairing_and_connected_states_hide_old_qr_and_phone():
    payload = qr_payload(phone="+919000000000")
    assert wa._clean_status(payload).phone is None
    result = wa._clean_status(payload | {"status": "connected"})
    assert (
        result.phone == "+919000000000"
        and result.qr_data_url is None
        and result.qr_expires_at is None
    )
    assert wa._clean_status(payload | {"status": "reconnecting"}).qr_data_url is None
    assert (
        wa._clean_status(
            payload | {"status": "connected", "phone": "private@jid"}
        ).phone
        is None
    )


@pytest.mark.parametrize(
    "extra",
    [
        {"qr_data_url": "https://untrusted.example/qr.png"},
        {"qr_data_url": "data:image/png;base64,not-base64"},
        {"qr_expires_at": None},
        {"qr_expires_at": "2026-01-01T00:00:00"},
    ],
)
def test_invalid_or_non_private_bridge_response_is_rejected(extra):
    with pytest.raises(ValueError):
        wa._clean_status(qr_payload(**extra))


def test_bridge_proxy_is_authenticated_and_errors_are_sanitized(settings, monkeypatch):
    real_client = httpx.AsyncClient
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(
            200, json=qr_payload(last_error="a secret-bearing upstream failure")
        )

    monkeypatch.setattr(
        wa.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    result = asyncio.run(wa._bridge("GET", "/status"))
    assert result.status == "qr" and result.last_error == "connection_failed"
    assert calls[0].headers["Authorization"] == "Bearer bridge-test-secret"
    assert calls[0].url.path == "/status"


def test_missing_bridge_config_is_unavailable_without_network(settings):
    settings.whatsapp_bridge_secret = ""
    result = asyncio.run(wa._bridge("GET", "/status"))
    assert result.status == "unavailable" and result.last_error == "bridge_unavailable"


def test_failed_upstream_does_not_expose_credentials(settings, monkeypatch):
    real_client = httpx.AsyncClient

    def handler(request):
        raise httpx.ConnectError("server secret must not be returned", request=request)

    monkeypatch.setattr(
        wa.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    result = asyncio.run(wa._bridge("POST", "/connect"))
    assert result.model_dump()["last_error"] == "bridge_unavailable"
    assert "secret" not in result.model_dump_json()


def test_connected_bridge_can_report_enabled_messaging():
    result = wa._clean_status(
        {
            "status": "connected",
            "phone": "+12025550101",
            "messaging_ready": True,
            "auto_replies_enabled": True,
        }
    )
    assert result.auto_replies_enabled is True
    assert result.messaging_ready is True

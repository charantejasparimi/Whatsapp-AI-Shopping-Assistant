"""Owner-only QR pairing proxy. No messages or customer data pass through this API."""

import base64
import binascii
import ipaddress
import re
import secrets
from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError

from app.config import get_settings

Status = Literal[
    "disconnected",
    "connecting",
    "qr",
    "connected",
    "reconnecting",
    "logged_out",
    "unavailable",
    "error",
]
ErrorCode = Literal[
    "connection_failed",
    "logged_out",
    "qr_expired",
    "bridge_unavailable",
    "invalid_response",
]


class ConnectionStatus(BaseModel):
    status: Status
    qr_data_url: str | None = Field(default=None, max_length=700_000)
    qr_expires_at: datetime | None = None
    phone: str | None = Field(default=None, max_length=30)
    last_error: str | None = Field(default=None, max_length=200)
    auto_replies_enabled: bool = False
    messaging_ready: bool = False


def owner_access(request: Request) -> None:
    """Local development only unless the owner supplies a server-held access key."""
    settings = get_settings()
    origin = request.headers.get("origin")
    allowed = {
        value.strip().rstrip("/")
        for value in settings.cors_origins.split(",")
        if value.strip() != "*"
    }
    if origin is not None and origin.rstrip("/") not in allowed:
        raise HTTPException(403, "This origin cannot access WhatsApp pairing")
    supplied = request.headers.get("x-whatsapp-admin-key", "")
    if settings.whatsapp_admin_key and secrets.compare_digest(
        supplied.encode(), settings.whatsapp_admin_key.encode()
    ):
        return
    try:
        local = (
            request.client is not None
            and ipaddress.ip_address(request.client.host).is_loopback
        )
    except ValueError:
        local = False
    if settings.app_env != "production" and local and not settings.whatsapp_admin_key:
        return
    raise HTTPException(401, "WhatsApp owner access key required")


router = APIRouter(
    prefix="/whatsapp", tags=["WhatsApp pairing"], dependencies=[Depends(owner_access)]
)


def _status(status: Status, error: ErrorCode | None = None) -> ConnectionStatus:
    return ConnectionStatus(status=status, last_error=error)


def _clean_status(payload: object) -> ConnectionStatus:
    result = ConnectionStatus.model_validate(payload)
    if result.last_error not in {None, "connection_failed", "logged_out", "qr_expired"}:
        result.last_error = "connection_failed"
    if (
        result.status != "connected"
        or not result.phone
        or not re.fullmatch(r"\+?\d{6,16}", result.phone)
    ):
        result.phone = None
    if result.status != "qr":
        result.qr_data_url = None
        result.qr_expires_at = None
        return result
    now = datetime.now(UTC)
    expiry = result.qr_expires_at
    if expiry is None or expiry.tzinfo is None:
        raise ValueError("QR expiry required")
    if expiry <= now:
        return _status("disconnected", "qr_expired")
    if (expiry - now).total_seconds() > 120:
        raise ValueError("Invalid QR lifetime")
    prefix = "data:image/png;base64,"
    if not result.qr_data_url or not result.qr_data_url.startswith(prefix):
        raise ValueError("Only an inline PNG QR is accepted")
    try:
        raw = base64.b64decode(result.qr_data_url[len(prefix) :], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid QR image") from exc
    if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Invalid PNG image")
    return result


async def _bridge(method: str, path: str) -> ConnectionStatus:
    settings = get_settings()
    if not settings.whatsapp_bridge_secret:
        return _status("unavailable", "bridge_unavailable")
    try:
        async with httpx.AsyncClient(
            timeout=8, trust_env=False, follow_redirects=False
        ) as client:
            result = await client.request(
                method,
                settings.whatsapp_bridge_url.rstrip("/") + path,
                headers={"Authorization": "Bearer " + settings.whatsapp_bridge_secret},
            )
        result.raise_for_status()
        if len(result.content) > 750_000:
            return _status("error", "invalid_response")
        return _clean_status(result.json())
    except (httpx.HTTPError, OSError):
        return _status("unavailable", "bridge_unavailable")
    except (ValidationError, ValueError, TypeError):
        return _status("error", "invalid_response")


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"


@router.get("/status", response_model=ConnectionStatus)
async def connection_status(response: Response):
    _private(response)
    return await _bridge("GET", "/status")


@router.post("/connect", response_model=ConnectionStatus)
async def connect(response: Response):
    _private(response)
    return await _bridge("POST", "/connect")

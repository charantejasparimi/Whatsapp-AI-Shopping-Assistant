"""Opt-in isolated PostgreSQL session tests. Never uses the live WhatsApp bridge."""

import os
import time

import pytest
from fastapi.testclient import TestClient

import app.db as database
from app.config import get_settings

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_WHATSAPP_AGENT_DB_TESTS") != "1",
    reason="isolated database branch only",
)


def test_session_flow_and_history_are_bounded(monkeypatch):
    from app import whatsapp_agent as agent
    from app.main import app

    database._engine = None

    async def fake_reply(db, text_value, context, te):
        return "Verified stock test response", {"query": "hoodie"}, [], False

    monkeypatch.setattr(agent, "shopping_reply", fake_reply)
    config = get_settings()
    assert config.whatsapp_bridge_secret
    headers = {"Authorization": "Bearer " + config.whatsapp_bridge_secret}
    admin = (
        {"X-WhatsApp-Admin-Key": config.whatsapp_admin_key}
        if config.whatsapp_admin_key
        else {}
    )
    owned = []
    with TestClient(app, client=("127.0.0.1", 12345)) as c:
        r = c.post(
            "/whatsapp/contacts",
            json={"phone": "+12025550190", "name": "Isolated agent test"},
            headers=admin,
        )
        assert r.status_code == 201, r.text
        contact = r.json()
        owned.append(contact["id"])
        cid = contact["id"]

        def event(n, content="hi", **overrides):
            body = {
                "message_id": "agent-test-" + str(n),
                "chat_jid": "12025550190@s.whatsapp.net",
                "sender_phone": "+12025550190",
                "text": content,
                "timestamp": int(time.time()),
                "self_chat": True,
                "from_me": True,
                **overrides,
            }
            result = c.post("/whatsapp/internal/event", json=body, headers=headers)
            assert result.status_code == 200, result.text
            return result.json()

        try:
            settings = c.get("/whatsapp/agent", headers=admin).json()
            assert settings == {"enabled": False, "self_chat": False}
            assert event(1) == {}
            assert (
                c.patch(
                    "/whatsapp/agent", headers=admin, json={"self_chat": True}
                ).status_code
                == 200
            )
            assert event(2) == {}
            c.patch("/whatsapp/agent", headers=admin, json={"enabled": True})
            first = event(3)
            assert "Shopping assistant" in first["reply"]
            assert event(3) == {}
            permit = {
                "reply_token": first["reply_token"],
                "chat_jid": "12025550190@s.whatsapp.net",
            }
            assert c.post(
                "/whatsapp/internal/permit", json=permit, headers=headers
            ).json()["allowed"]
            assert "What are you looking for" in event(4, "1")["reply"]
            assert event(5, "hoodie XL")["reply"] == "Verified stock test response"
            assert event(6, "owner")["reply"].startswith("I’ll leave")
            assert event(7, "hi") == {}
            c.post(f"/whatsapp/agent/resume/{cid}", headers=admin)
            assert "Shopping assistant" in event(8)["reply"]
            assert event(9, "old", source="history") == {}
            assert event(10, "old", timestamp=int(time.time()) - 700) == {}
            c.patch("/whatsapp/agent", headers=admin, json={"self_chat": False})
            assert not c.post(
                "/whatsapp/internal/permit", json=permit, headers=headers
            ).json()["allowed"]
            c.patch("/whatsapp/agent", headers=admin, json={"self_chat": True})
            for n in range(11, 23):
                assert event(n, "historical", source="history") == {}
            history = c.get(f"/whatsapp/agent/history/{cid}", headers=admin).json()
            assert len(history["messages"]) == 10
            assert (
                event(
                    30,
                    sender_phone="+12025550199",
                    chat_jid="12025550199@s.whatsapp.net",
                )
                == {}
            )
        finally:
            c.patch(
                "/whatsapp/agent",
                headers=admin,
                json={"enabled": False, "self_chat": False},
            )
            for contact_id in owned:
                c.delete(f"/whatsapp/contacts/{contact_id}", headers=admin)
            c.portal.call(database.get_engine().dispose)
    database._engine = None

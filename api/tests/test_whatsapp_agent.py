"""Deterministic controls and bounded history; no WhatsApp network calls."""

from datetime import UTC, datetime
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.whatsapp_agent import SearchIntent, append_message, internal, owner_choice


def test_history_keeps_latest_ten_in_timestamp_order():
    session = SimpleNamespace(messages=[], seen_ids=[])
    for n in reversed(range(15)):
        append_message(
            session,
            {
                "id": str(n),
                "text": str(n),
                "created_at": datetime.fromtimestamp(1900000000 + n, UTC).isoformat(),
            },
        )
    assert [m["id"] for m in session.messages] == [str(n) for n in range(5, 15)]
    append_message(
        session,
        {
            "id": "14",
            "text": "updated",
            "created_at": datetime.fromtimestamp(1900000014, UTC).isoformat(),
        },
    )
    assert len(session.messages) == 10 and session.messages[-1]["text"] == "updated"


def test_choices_are_contextual_and_numeric_size_is_not_owner():
    assert owner_choice("2", "choice")
    assert not owner_choice("2", "assistant")
    assert owner_choice("owner", "assistant")
    assert (
        SearchIntent.model_validate(
            {"query": "hoodie", "size": "XL", "budget": 1000}
        ).size
        == "XL"
    )


def test_internal_requires_bridge_secret_before_database(monkeypatch):
    monkeypatch.setattr(
        "app.whatsapp_agent.get_settings",
        lambda: SimpleNamespace(whatsapp_bridge_secret="bridge-test"),
    )
    app = FastAPI()
    app.include_router(internal)
    with TestClient(app) as c:
        for path, method, body in [
            ("/config", "GET", None),
            ("/event", "POST", {}),
            ("/permit", "POST", {}),
            ("/delivery", "POST", {}),
        ]:
            result = c.request(method, "/whatsapp/internal" + path, json=body)
            assert result.status_code == 401


def test_stock_reply_uses_current_quantity_price_and_filters_before_limit(monkeypatch):
    import asyncio
    from decimal import Decimal

    from sqlalchemy.dialects import postgresql

    from app import whatsapp_agent as agent

    async def intent(*args):
        return SearchIntent(
            query="hoodies", size="XL", colour="red", budget=1000, audience="Men"
        )

    monkeypatch.setattr(agent, "extract_intent", intent)
    size = SimpleNamespace(size_label="XL", qty=2)
    colour = SimpleNamespace(key="red", sizes=[size], photos=[])
    model = SimpleNamespace(
        title_en="Cotton hoodie",
        title_te=None,
        price=Decimal(799),
        fabric="Cotton",
        colours=[colour],
    )

    class DB:
        async def execute(self, statement):
            sql = str(statement.compile(dialect=postgresql.dialect()))
            assert (
                "EXISTS" in sql
                and "colour_sizes.qty" in sql
                and "stock_options.name_en" in sql
            )
            assert statement.compile().params["param_1"] == 3
            return self

        def scalars(self):
            return self

        def unique(self):
            return self

        def all(self):
            return [model]

    reply, filters, images, human = asyncio.run(
        agent.shopping_reply(DB(), "red XL hoodie under 1000", {}, False)
    )
    assert "₹799.00" in reply and "XL (2)" in reply and "Cotton hoodie" in reply
    assert not human and not images and filters["audience"] == "Men"
    size.qty = 0
    reply, *_ = asyncio.run(
        agent.shopping_reply(DB(), "red XL hoodie under 1000", {}, False)
    )
    assert "couldn’t confirm in-stock matches" in reply

"""Per-turn database cost: the memo catalogue, the eager-load shape, requests only when asked,
and earlier unanswered customer messages merged into the next turn.
FixtureCatalogue, fake sessions and scripted planners: no database, no AI."""

import asyncio
import copy
import json
import time
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy.orm import strategy_options

import app.whatsapp_dialogue as dialogue
from app import whatsapp_agent as agent
from app.whatsapp_agent import Event, history_lines, mark_bot_turn, unanswered_before
from app.whatsapp_catalogue import (
    FixtureCatalogue,
    MemoCatalogue,
    SqlCatalogue,
    _load_options,
)
from app.whatsapp_types import (
    DialogueInput,
    DialogueOutput,
    DialogueState,
    FilterPatch,
    Filters,
    PlanOutcome,
    PlanResult,
    Step,
    TextPatch,
)

FIXTURE = Path(__file__).parent / "fixtures" / "whatsapp_conversations.json"


def run(coro):
    return asyncio.run(coro)


def fixture_catalogue() -> FixtureCatalogue:
    rows = copy.deepcopy(json.loads(FIXTURE.read_text())["inventory"])
    for row in rows:
        row.setdefault("photo", f"products/{row['id']}/{row['colour']}.jpg")
    return FixtureCatalogue(rows)


class Spy:
    """Inner catalogue that records every call."""

    def __init__(self, inner):
        self.inner = inner
        self.ids: Counter = Counter()
        self.searches: Counter = Counter()
        self.incomplete: Counter = Counter()

    async def search(self, f, limit=3):
        self.searches[f.model_dump_json()] += 1
        return await self.inner.search(f, limit)

    async def get(self, ids):
        self.ids.update(ids)
        return await self.inner.get(ids)

    async def incomplete_matches(self, f):
        self.incomplete[f.model_dump_json()] += 1
        return await self.inner.incomplete_matches(f)


# --- MemoCatalogue ----------------------------------------------------------------------------


def test_memo_returns_what_the_inner_catalogue_returns():
    plain, memo = fixture_catalogue(), MemoCatalogue(fixture_catalogue())
    for f in (Filters(), Filters(category="hoodie"), Filters(brand="Adidas", category="shirt"), Filters(colour="blue")):
        for limit in (1, 3, 8, 30):
            assert run(memo.search(f, limit)) == run(plain.search(f, limit))
        assert run(memo.incomplete_matches(f)) == run(plain.incomplete_matches(f))
    ids = [3, 1, 999, 3, 2]
    assert run(memo.get(ids)) == run(plain.get(ids))  # order kept, unknown dropped, repeats kept
    assert run(memo.get([])) == []


def test_memo_fetches_each_id_and_search_once():
    spy = Spy(fixture_catalogue())
    memo = MemoCatalogue(spy)
    run(memo.get([1, 2]))
    run(memo.get([2, 1, 3, 999]))
    run(memo.get([999, 3]))
    assert spy.ids == Counter({1: 1, 2: 1, 3: 1, 999: 1})
    f = Filters(category="hoodie")
    first = run(memo.search(f, 1))
    run(memo.search(f, 3))
    run(memo.search(f, 8))  # within the SQL_CANDIDATES the first call already asked for
    assert spy.searches[f.model_dump_json()] == 1 and len(first) == 1
    run(memo.incomplete_matches(Filters(brand="Adidas", category="saree")))
    run(memo.incomplete_matches(Filters(brand="Adidas", category="saree")))
    assert sum(spy.incomplete.values()) == 1


def test_memo_search_results_fill_the_id_cache():
    spy = Spy(fixture_catalogue())
    memo = MemoCatalogue(spy)
    hits = run(memo.search(Filters(category="hoodie"), 3))
    assert hits and run(memo.get([p.id for p in hits])) == hits
    assert not spy.ids  # served from the search results


def test_memo_refetches_only_when_a_larger_limit_may_hold_more():
    rows = json.loads(FIXTURE.read_text())["inventory"]
    stocked = [r for r in rows if not r.get("archived") and any(int(q) > 0 for q in (r.get("sizes") or {}).values())]
    many = [dict(stocked[i % len(stocked)], id=i + 1, title=f"Cotton Shirt {i + 1}") for i in range(40)]
    spy = Spy(FixtureCatalogue(many))
    memo = MemoCatalogue(spy)
    total = len(run(FixtureCatalogue(many).search(Filters(), 500)))
    assert total > 20  # more than SQL_CANDIDATES in-stock products
    run(memo.search(Filters(), 3))
    run(memo.search(Filters(), 20))
    assert sum(spy.searches.values()) == 1
    assert len(run(memo.search(Filters(), 500))) == total
    assert sum(spy.searches.values()) == 2
    run(memo.search(Filters(), 100))  # the 500 answer was short, so it is complete
    assert sum(spy.searches.values()) == 2


def test_a_whole_turn_fetches_each_product_at_most_once(monkeypatch):
    monkeypatch.setattr(dialogue, "_engine", lambda: "v3")
    monkeypatch.setattr(dialogue, "_shop_name", lambda: "")

    async def no_model(req):
        raise AssertionError("no v2 interpreter on the v3 path")

    plans = [
        PlanOutcome(plan=PlanResult(steps=[Step(action="search", filters=FilterPatch(
            category=TextPatch(op="set", value="hoodie")))])),
        PlanOutcome(plan=None, error="provider_error"),  # type: ignore[arg-type]
        PlanOutcome(plan=PlanResult(steps=[Step(action="details", product_ids=[1])])),
    ]

    async def planner(req):
        return plans.pop(0)

    spy = Spy(fixture_catalogue())
    state = DialogueState(language="en", last_results=[1, 2, 3], selected=1)
    for text in ("black hoodie L size", "adidas shirt under 900", "first one details"):
        spy.ids.clear()
        spy.searches.clear()
        inp = DialogueInput(text=text, stage="assistant", state=state)
        out = run(dialogue.handle_turn(inp, MemoCatalogue(spy), no_model, planner))
        assert out.reply
        assert spy.ids and max(spy.ids.values()) == 1, spy.ids
        assert max(spy.searches.values(), default=1) == 1, spy.searches
        state = out.state


# --- SQL shape -----------------------------------------------------------------------------------


def test_many_to_one_rows_are_joined_and_collections_selected():
    strategies = {}
    for opt in _load_options():
        for ctx in opt.context:
            path = ".".join(str(p).split(".")[-1] for p in ctx.path.natural_path[1::2])
            strategies[path] = dict(ctx.strategy)["lazy"]
    assert strategies["brand"] == strategies["audience"] == strategies["category"] == "joined"
    assert strategies["colours"] == "selectin" and strategies["colours.photos"] == "selectin"
    assert strategies["colours.sizes"] == "joined"
    assert isinstance(_load_options()[0], strategy_options._AbstractLoad)


class StatementCounter:
    """Fake AsyncSession: counts execute() calls, returns no rows."""

    def __init__(self):
        self.calls = 0

    async def execute(self, query):
        self.calls += 1

        class R:
            def scalars(self):
                return self

            def unique(self):
                return self

            def all(self):
                return []

        return R()


def test_memo_over_sql_runs_one_query_per_distinct_lookup():
    db = StatementCounter()
    memo = MemoCatalogue(SqlCatalogue(db))
    run(memo.get([1, 2]))
    run(memo.get([2, 1]))
    run(memo.search(Filters(category="shirt"), 3))
    run(memo.search(Filters(category="shirt"), 6))
    assert db.calls == 2


# --- unanswered messages ------------------------------------------------------------------------


def m_in(i, text, turn=None):
    out = {"id": f"in{i}", "direction": "in", "text": text, "created_at": f"2026-12-04T10:00:{i:02d}+00:00"}
    if turn is not None:
        out["bot_turn"] = turn
    return out


def m_out(i, rev, delivery, text="reply"):
    return {"id": f"out{i}", "direction": "out", "text": text, "revision": rev, "delivery": delivery,
            "created_at": f"2026-12-04T10:00:{i:02d}+00:00"}


def test_unanswered_merges_overtaken_and_failed_turns():
    msgs = [m_in(1, "hi", 1), m_out(2, 1, "sent"), m_in(3, "black shirt", 2), m_in(4, "L size", 3),
            m_out(5, 2, "failed"), m_in(6, "under 500")]
    merged, dead = unanswered_before(msgs, "in6")
    assert [m["text"] for m in merged] == ["black shirt", "L size"] and dead == ["out5"]
    lines = history_lines(msgs, exclude_id="in6", exclude_ids=[m["id"] for m in merged] + dead)
    assert [line.text for line in lines] == ["hi", "reply"]


def test_unanswered_is_capped_at_two_earlier_texts():
    msgs = [m_in(1, "a", 1), m_in(2, "b", 2), m_in(3, "c", 3), m_in(4, "now")]
    merged, _ = unanswered_before(msgs, "in4")
    assert [m["text"] for m in merged] == ["b", "c"]


def test_answered_silent_owner_and_non_bot_messages_stop_the_merge():
    # A reply sent after the next message arrived still answers its own turn (linked by revision).
    msgs = [m_in(1, "a", 1), m_in(2, "b", 2), m_out(3, 1, "sent"), m_in(4, "now")]
    assert [m["text"] for m in unanswered_before(msgs, "in4")[0]] == ["b"]
    msgs = [m_in(1, "a", 1), m_out(2, 1, "pending"), m_in(3, "now")]
    assert unanswered_before(msgs, "in3") == ([], [])  # pending may still reach the chat
    msgs = [m_in(1, "ok", False), m_in(2, "now")]
    assert unanswered_before(msgs, "in2") == ([], [])  # a deliberate silence
    msgs = [m_in(1, "a", 1), {"id": "o", "direction": "owner", "text": "hello"}, m_in(2, "now")]
    assert unanswered_before(msgs, "in2") == ([], [])
    msgs = [m_in(1, "legacy"), m_in(2, "now")]
    assert unanswered_before(msgs, "in2") == ([], [])


def test_mark_bot_turn_reassigns_the_list():
    s = type("S", (), {})()
    s.messages = [m_in(1, "a")]
    before = s.messages
    mark_bot_turn(s, "in1", 4)
    assert s.messages is not before and s.messages[0]["bot_turn"] == 4 and "bot_turn" not in before[0]


def test_delivery_accepts_failed_and_skipped():
    for status in ("sent", "failed", "skipped"):
        agent.Delivery(reply_token="t", chat_jid="j", status=status)


# --- live event(): merge, requests and the memo -------------------------------------------------

PHONE = "+12025550190"
JID = "12025550190@s.whatsapp.net"


@pytest.fixture()
def live(monkeypatch):
    from tests.test_whatsapp_handover_note import FakeDb

    seen = []

    async def turn(inp, catalogue, interpret, **kw):
        seen.append((inp, catalogue))
        return DialogueOutput(reply="ok", stage="assistant", state=inp.state.model_copy(deep=True),
                              action="search", resolved_by="rule")

    asked = []

    async def requests(db, contact_id, catalogue=None):
        asked.append(catalogue)
        return ()

    monkeypatch.setattr(agent.dialogue, "handle_turn", turn)
    monkeypatch.setattr(agent, "planner", None)
    monkeypatch.setattr(agent, "SqlCatalogue", lambda db: fixture_catalogue())
    monkeypatch.setattr(agent, "customer_requests", requests)
    db = FakeDb(context=DialogueState(language="en").model_dump(mode="json"))
    return db, seen, asked


def send(db, mid, text, at):
    return run(agent.event(Event(message_id=mid, chat_jid=JID, sender_phone=PHONE, text=text, timestamp=at), db))


def test_live_turn_merges_a_message_whose_reply_was_dropped(live):
    db, seen, asked = live
    now = int(time.time())
    first = send(db, "c1", "black shirt", now - 5)
    assert first["reply"] == "ok"
    # The bridge dropped the reply as stale (a newer message was queued).
    db.session.messages = [dict(m, delivery="failed") if m["id"] == first["reply_token"] else m
                           for m in db.session.messages]
    send(db, "c2", "L size", now - 2)
    inp, catalogue = seen[-1]
    assert inp.text == "black shirt\nL size"
    assert [line.text for line in inp.history] == []  # merged text and the dropped reply left out
    assert isinstance(catalogue, MemoCatalogue)
    assert asked == []  # not an order-status question
    # The second reply is pending (answered): the next message is not merged.
    send(db, "c3", "where is my order", now - 1)
    inp, _ = seen[-1]
    assert inp.text == "where is my order" and len(asked) == 1 and isinstance(asked[0], MemoCatalogue)
    stored = {m["id"]: m for m in db.session.messages}
    assert all(isinstance(stored[c].get("bot_turn"), int) for c in ("c1", "c2", "c3"))


def test_live_merge_only_in_the_assistant_stage(live):
    db, seen, _ = live
    db.session.state = "language"
    now = int(time.time())
    db.session.messages = [m_in(1, "hello", 1) | {"created_at": "2026-12-04T10:00:00+00:00"}]
    send(db, "c9", "2", now)
    assert seen[-1][0].text == "2"


def test_bot_turn_is_hidden_from_the_owner_view():
    assert "bot_turn" not in agent.history_message(m_in(1, "a", 3))

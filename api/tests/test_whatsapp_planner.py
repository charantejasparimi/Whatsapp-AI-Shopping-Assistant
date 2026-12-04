"""v3 planner without real AIs: schema, prompt/message budget, provider fallback, sanitising."""

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any, get_args

import httpx
import pytest
from groq import BadRequestError, RateLimitError

from app import whatsapp_planner as planner
from app.whatsapp_planner import (
    PLAN_SCHEMA,
    SYSTEM_PROMPT,
    _example_step,
    build_plan_messages,
    load_examples,
    parse_plan,
    plan_turn,
    sanitize_plan,
)
from app.whatsapp_types import (
    FILTER_FIELDS,
    HistoryLine,
    PlanRequest,
    PlanResult,
    ShortItem,
    Step,
    StepName,
)


def run(coro):
    return asyncio.run(coro)


def item(i: int, **kw) -> ShortItem:
    base = dict(
        id=i, name=f"Cotton Formal Shirt {i}", brand="Peter England", category="shirt", price=799.0,
        stock={"blue": ["M", "L", "XL"], "white": ["M", "2XL"]}, fabric="Cotton", has_photo=True,
    )
    base.update(kw)
    return ShortItem(**base)


def request(message: str = "blue shirt XL lo teesukuntanu", **kw) -> PlanRequest:
    base: dict[str, Any] = dict(
        language="tenglish", stage="assistant", expect=None, filters={"category": "shirt", "brand": None},
        last_results=[{"position": 1, "id": 101, "label": "Cotton Formal Shirt 101"}], selected=None,
        quoted=None, forwarded=False, recent=[], shortlist=[item(100 + i) for i in range(8)],
        policies={"address": "12 Main Road", "hours": "Mon-Sat 10am-9pm", "phone": "90000 00000"},
        message=message,
    )
    base.update(kw)
    return PlanRequest(**base)


def step_json(action: str = "search", **kw) -> dict[str, Any]:
    """A full step as the strict schema makes the model emit it."""
    d: dict[str, Any] = {
        "action": action,
        "product_ids": [],
        "filters": {f: {"op": "keep", "value": None} for f in FILTER_FIELDS},
        "detail_topic": None,
        "policy_topics": [],
        "service": {"kind": None, "design": None, "sizes": None, "date": None, "quantity": None},
        "language": None,
        "answer": None,
        "value": None,
        "new_request": False,
    }
    d.update(kw)
    return d


def plan_json(*steps, draft=None) -> str:
    return json.dumps({"steps": list(steps) or [step_json()], "draft_reply": draft})


# --------------------------------------------------------------------------- schema


def _check_strict(node: dict[str, Any], path: str = "$") -> None:
    if node.get("type") == "object":
        assert node["additionalProperties"] is False, path
        assert sorted(node["required"]) == sorted(node["properties"]), path
        for k, v in node["properties"].items():
            _check_strict(v, f"{path}.{k}")
    elif node.get("type") == "array":
        _check_strict(node["items"], f"{path}[]")


def test_schema_is_strict_everywhere():
    _check_strict(PLAN_SCHEMA)


def test_schema_mirrors_step_model():
    step = PLAN_SCHEMA["properties"]["steps"]["items"]
    assert set(step["properties"]) <= set(Step.model_fields)
    assert step["properties"]["action"]["enum"] == list(get_args(StepName))
    assert set(step["properties"]["filters"]["properties"]) == set(FILTER_FIELDS)
    assert list(PLAN_SCHEMA["properties"]) == ["steps", "draft_reply"]  # plan before drafting


def test_full_schema_shaped_output_validates():
    plan, err = parse_plan(plan_json(step_json("order", product_ids=[101]), draft="Sare andi"))
    assert err is None and plan.steps[0].product_ids == [101]


def test_schema_compact():
    assert len(json.dumps(PLAN_SCHEMA, separators=(",", ":"))) < 3200


# --------------------------------------------------------------------------- examples and prompt


def test_examples_are_valid_steps():
    examples = load_examples()
    assert 18 <= len(examples) <= 30
    for ex in examples:
        assert 1 <= len(ex["s"]) <= 3, ex["m"]
        for raw in ex["s"]:
            _example_step(raw)  # raises on anything the contract rejects
        assert ex["d"] is None or (len(ex["d"]) <= 600 and ex["d"].count("?") <= 1)
        assert ex["m"] in SYSTEM_PROMPT


def test_examples_cover_the_brief():
    actions = {s["action"] for ex in load_examples() for s in ex["s"]}
    assert {"order", "browse", "cheapest", "compare", "answer_expect", "search", "service", "policy",
            "owner", "clarify", "details", "photo"} <= actions
    assert any(len(ex["s"]) > 1 for ex in load_examples())


def test_prompt_mentions_untrusted_input_and_no_promises():
    assert "untrusted" in SYSTEM_PROMPT
    assert "never promise" in SYSTEM_PROMPT


def _estimate_tokens(messages) -> float:
    return sum(len(m["content"]) for m in messages) / 3.5


def test_full_prompt_token_budget_with_eight_items_and_long_history():
    req = request(recent=[HistoryLine("customer" if i % 2 else "assistant", "x" * 300) for i in range(12)])
    messages = build_plan_messages(req)
    assert _estimate_tokens(messages) < 2500, _estimate_tokens(messages)


def test_user_payload_is_compact():
    req = request(
        recent=[HistoryLine("customer", "  hello   there ")] + [HistoryLine("assistant", "y" * 500)] * 11,
        quoted={"text": "q" * 900, "resolved_ids": [101]},
        expect={"kind": "photo", "product_ids": [101], "field": None},
    )
    user = json.loads(build_plan_messages(req)[1]["content"])
    assert len(user["items"]) == 8
    assert user["items"][0] == {
        "id": 100, "n": "Cotton Formal Shirt 100", "b": "Peter England", "c": "shirt", "p": 799,
        "s": {"blue": ["M", "L", "XL"], "white": ["M", "2XL"]}, "f": "Cotton", "ph": True,
    }
    assert len(user["hist"]) <= 10 and all(len(h) <= 203 for h in user["hist"])
    assert user["hist"][-1].startswith("a: ")
    assert user["filters"] == {"category": "shirt"}
    assert user["last"] == [{"id": 101, "n": "Cotton Formal Shirt 101"}]
    assert user["expect"] == {"kind": "photo", "product_ids": [101]}
    assert len(user["quoted"]["text"]) == 200
    assert user["msg"] == "blue shirt XL lo teesukuntanu"


def test_json_object_fallback_appends_schema():
    system = build_plan_messages(request(), json_object_fallback=True)[0]["content"]
    assert '"draft_reply"' in system


# --------------------------------------------------------------------------- parsing


def test_parse_errors():
    assert parse_plan(None) == (None, "invalid_json")
    assert parse_plan("not json") == (None, "invalid_json")
    assert parse_plan("[]") == (None, "schema")
    assert parse_plan('{"steps": [], "draft_reply": null}') == (None, "schema")
    assert parse_plan('{"steps": [{"action": "dance"}], "draft_reply": null}') == (None, "schema")


def test_parse_truncates_steps_and_overlong_draft_and_fences():
    raw = plan_json(*[step_json(a) for a in ("greeting", "search", "thanks", "owner")], draft="x" * 700)
    plan, err = parse_plan(f"```json\n{raw}\n```")
    assert err is None
    assert [s.action for s in plan.steps] == ["greeting", "search", "thanks"]
    assert plan.draft_reply is None


# --------------------------------------------------------------------------- sanitize


def _plan(*steps: dict, draft: str | None = None) -> PlanResult:
    return PlanResult.model_validate({"steps": list(steps), "draft_reply": draft})


def test_sanitize_drops_unknown_ids_and_draft():
    plan = _plan(step_json("compare", product_ids=[101, 999]), draft="999 is great")
    out = sanitize_plan(plan, request())
    assert out.steps[0].product_ids == [101]
    assert out.draft_reply is None


def test_sanitize_step_with_only_unknown_ids_becomes_clarify():
    out = sanitize_plan(_plan(step_json("order", product_ids=[999])), request())
    assert out.steps[0].action == "clarify"


def test_sanitize_ids_from_selected_expect_quoted_are_known():
    req = request(
        shortlist=[], last_results=[], selected={"id": 5, "label": "x"},
        expect={"kind": "photo", "product_ids": [6]}, quoted={"text": "q", "resolved_ids": [7]},
    )
    out = sanitize_plan(_plan(step_json("compare", product_ids=[5, 6, 7])), req)
    assert out.steps[0].product_ids == [5, 6, 7]


def test_sanitize_normalises_filters():
    filters = {f: {"op": "keep", "value": None} for f in FILTER_FIELDS}
    filters.update(
        size={"op": "set", "value": "xxl"}, colour={"op": "set", "value": "neeli"},
        category={"op": "set", "value": "Shirts"}, brand={"op": "set", "value": "   "},
        budget={"op": "set", "value": -5},
    )
    f = sanitize_plan(_plan(step_json("search", filters=filters)), request()).steps[0].filters
    assert (f.size.value, f.colour.value, f.category.value) == ("2XL", "blue", "shirt")
    assert f.brand.op == "keep" and f.budget.op == "keep"


def test_sanitize_unknown_colour_is_dropped():
    filters = {f: {"op": "keep", "value": None} for f in FILTER_FIELDS}
    filters["colour"] = {"op": "set", "value": "rainbow sparkle"}
    f = sanitize_plan(_plan(step_json("search", filters=filters)), request()).steps[0].filters
    assert f.colour.op == "keep"


def test_sanitize_answer_expect():
    req = request(expect={"kind": "size", "product_ids": [101]})
    out = sanitize_plan(_plan(step_json("answer_expect", value=" xl ")), req)
    assert out.steps[0].value == "XL"
    colour = sanitize_plan(_plan(step_json("answer_expect", value="erupu")), request(expect={"kind": "colour"}))
    assert colour.steps[0].value == "red"
    no_expect = sanitize_plan(_plan(step_json("answer_expect", answer="yes")), request())
    assert no_expect.steps[0].action == "ack"


def test_sanitize_clears_fields_that_do_not_apply_and_dedupes():
    s = step_json("search", detail_topic="price", policy_topics=["hours"], answer="yes", language="te")
    s["service"]["kind"] = "printing"
    out = sanitize_plan(_plan(s, step_json("search", detail_topic="fabric")), request())
    assert len(out.steps) == 1
    st = out.steps[0]
    assert st.detail_topic is None and st.policy_topics == [] and st.answer is None
    assert st.language is None and st.service.kind is None


def test_sanitize_policy_topics_deduped_and_language_needs_value():
    out = sanitize_plan(_plan(step_json("policy", policy_topics=["hours", "hours", "location"])), request())
    assert out.steps[0].policy_topics == ["hours", "location"]
    assert sanitize_plan(_plan(step_json("language")), request()).steps[0].action == "clarify"


def test_sanitize_strips_empty_draft():
    assert sanitize_plan(_plan(step_json("greeting"), draft="   "), request()).draft_reply is None
    assert sanitize_plan(_plan(step_json("greeting"), draft=" Namaste andi "), request()).draft_reply == "Namaste andi"


# --------------------------------------------------------------------------- providers


class FakeHttp:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    async def post(self, url, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        # The planner retries Isoquant once; a single scripted response answers both tries.
        r = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(r, BaseException):
            raise r
        status, body = r
        return SimpleNamespace(status_code=status, json=lambda: body)


def iso_ok(content: str, usage=None):
    return (200, {"choices": [{"message": {"content": content}}], "usage": usage or {"total_tokens": 10}})


class FakeGroq:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def with_options(self, **_kw):
        return self

    async def _create(self, **kw):
        self.calls.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, BaseException):
            raise r
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=r))], usage=None)


def _resp(status: int) -> httpx.Response:
    return httpx.Response(status, request=httpx.Request("POST", "https://x"), headers={"retry-after": "0.5"})


@pytest.fixture(autouse=True)
def _settings(monkeypatch):
    s = SimpleNamespace(
        isoquant_api_key="k", groq_api_key="g", ai_primary="isoquant", ai_model="groq-model",
        fallback_ai_model="iso-model", fallback_ai_url="https://iso.example/v1/chat/completions",
    )
    monkeypatch.setattr(planner, "get_settings", lambda: s)
    return s


def test_isoquant_first_success_with_zdr_and_strict_schema():
    http = FakeHttp(iso_ok(plan_json(step_json("cheapest"), draft="Sare andi")))
    groq = FakeGroq()
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert out.error is None and out.provider == "isoquant"
    assert out.plan.steps[0].action == "cheapest" and out.plan.draft_reply == "Sare andi"
    call = http.calls[0]
    assert call["headers"]["Isoquant-ZDR"] == "required"
    assert call["json"]["model"] == "iso-model"
    assert call["json"]["response_format"]["json_schema"]["strict"] is True
    assert groq.calls == []


@pytest.mark.parametrize(
    "iso_response, iso_error",
    [
        ((429, {}), "rate_limited"),
        ((500, {}), "provider"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (iso_ok("nope"), "invalid_json"),
        (iso_ok('{"steps": []}'), "schema"),
        (ValueError("boom"), "provider"),
    ],
)
def test_groq_backup_after_isoquant_failure(iso_response, iso_error):
    http = FakeHttp(iso_response)
    groq = FakeGroq(plan_json(step_json("browse")))
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert out.provider == "groq" and out.error is None
    assert out.plan.steps[0].action == "browse"
    assert groq.calls[0]["model"] == "groq-model"


@pytest.mark.parametrize(
    "iso_response, iso_error",
    [((429, {}), "rate_limited"), ((503, {}), "provider"), (httpx.ConnectTimeout("x"), "timeout"), (iso_ok("{}"), "schema")],
)
def test_isoquant_errors_map_when_alone(iso_response, iso_error):
    out = run(plan_turn(request(), isoquant=FakeHttp(iso_response)))
    assert out.plan is None and out.error == iso_error and out.provider == "isoquant"


def test_both_fail_reports_last_real_error():
    groq = FakeGroq(RateLimitError("slow down", response=_resp(429), body=None))
    out = run(plan_turn(request(), isoquant=FakeHttp((500, {})), groq=groq, rate_limit_wait=0))
    assert out.plan is None and out.error == "rate_limited" and out.provider == "groq"


def test_groq_schema_rejection_falls_back_to_json_object():
    bad = BadRequestError("response_format json_schema not supported", response=_resp(400), body=None)
    groq = FakeGroq(bad, plan_json(step_json("thanks")))
    out = run(plan_turn(request(), groq=groq))
    assert out.plan.steps[0].action == "thanks"
    assert groq.calls[1]["response_format"] == {"type": "json_object"}


def test_groq_other_bad_request_is_provider_error():
    groq = FakeGroq(BadRequestError("context too long", response=_resp(400), body=None))
    assert run(plan_turn(request(), groq=groq)).error == "provider"


def test_groq_rate_limit_waited_out_when_last_resort(monkeypatch):
    slept: list[float] = []

    async def fake_sleep(s):
        slept.append(s)

    monkeypatch.setattr(planner.asyncio, "sleep", fake_sleep)
    groq = FakeGroq(RateLimitError("slow", response=_resp(429), body=None), plan_json(step_json("greeting")))
    out = run(plan_turn(request(), groq=groq, rate_limit_wait=5))
    assert out.plan.steps[0].action == "greeting" and slept == [0.5]


def test_ai_primary_groq_reverses_order(_settings):
    _settings.ai_primary = "groq"
    http = FakeHttp(iso_ok(plan_json(step_json("owner"))))
    groq = FakeGroq(plan_json(step_json("thanks")))
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert out.provider == "groq" and http.calls == []


def test_no_keys_means_no_key(_settings):
    _settings.isoquant_api_key = None
    _settings.groq_api_key = None
    out = run(plan_turn(request()))
    assert out.plan is None and out.error == "no_key"


def test_plan_turn_sanitizes_model_output():
    http = FakeHttp(iso_ok(plan_json(step_json("photo", product_ids=[424242]), draft="Photo ivigo")))
    out = run(plan_turn(request(), isoquant=http))
    assert out.plan.steps[0].action == "clarify" and out.plan.draft_reply is None


def test_plan_turn_never_raises_even_if_sanitize_breaks(monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("bug")

    monkeypatch.setattr(planner, "sanitize_plan", boom)
    out = run(plan_turn(request(), isoquant=FakeHttp(iso_ok(plan_json()))))
    assert out.plan is None and out.error == "provider"


def test_isoquant_is_retried_once_before_groq():
    http = FakeHttp((503, {}), iso_ok(plan_json(step_json("browse"))))
    out = run(plan_turn(request(), isoquant=http))
    assert out.error is None and out.provider == "isoquant" and len(http.calls) == 2


# --------------------------------------------------------------------------- deadline


class SlowHttp(FakeHttp):
    def __init__(self, delay, *responses):
        super().__init__(*responses)
        self.delay = delay

    async def post(self, url, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers, "started": True})
        await asyncio.sleep(self.delay)
        self.calls.pop()
        return await super().post(url, json=json, headers=headers)


class SlowGroq(FakeGroq):
    def __init__(self, delay, *responses):
        super().__init__(*responses)
        self.delay = delay

    async def _create(self, **kw):
        self.calls.append(kw)  # counted when started, even if the deadline cancels it
        await asyncio.sleep(self.delay)
        self.calls.pop()
        return await super()._create(**kw)


@pytest.fixture
def short_budget(monkeypatch):
    monkeypatch.setattr(planner, "DEADLINE_S", 0.6)
    monkeypatch.setattr(planner, "RETRY_SKIP_AFTER_S", 0.15)
    monkeypatch.setattr(planner, "MIN_ATTEMPT_S", 0.05)


def test_slow_isoquant_failure_is_not_retried(short_budget):
    http = SlowHttp(0.2, (500, {}))
    groq = FakeGroq(plan_json(step_json("browse")))
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert len(http.calls) == 1  # first try took > RETRY_SKIP_AFTER_S: straight to the backup
    assert out.provider == "groq" and out.plan.steps[0].action == "browse"


def test_fast_isoquant_failure_is_retried_once(short_budget):
    http = FakeHttp((500, {}))
    groq = FakeGroq(plan_json(step_json("browse")))
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert len(http.calls) == 2 and out.provider == "groq"


def test_hung_providers_stop_at_the_deadline(short_budget):
    http = SlowHttp(5, (500, {}))
    groq = SlowGroq(5, plan_json(step_json("browse")))
    t0 = time.perf_counter()
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert time.perf_counter() - t0 < 1.0
    assert out.plan is None and out.error == "timeout"
    assert len(http.calls) == 1 and groq.calls == []  # Isoquant used the whole budget; no backup started


def test_groq_backup_only_gets_the_remaining_budget(short_budget):
    http = SlowHttp(0.3, (500, {}))  # slow failure: no retry; ~0.3 s left
    groq = SlowGroq(1.0, plan_json(step_json("browse")))
    t0 = time.perf_counter()
    out = run(plan_turn(request(), isoquant=http, groq=groq))
    assert time.perf_counter() - t0 < 1.0
    assert len(groq.calls) == 1 and out.plan is None and out.error == "timeout" and out.provider == "groq"

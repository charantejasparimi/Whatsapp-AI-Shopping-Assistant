"""Gold evaluation set: schema checks, and the gold runner/grader exercised with a fake engine.

No AI, network, WhatsApp or database: the gold set itself is live-only, so here a scripted
fake engine stands in, and --ai-off makes every interpreter/planner call fail locally.
"""

import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import benchmark_whatsapp as bench
from scripts import telugu_review

GOLD = bench.GOLD_FIXTURES


@pytest.fixture(scope="module")
def gold():
    return bench.load_fixture(GOLD)


# ------------------------------------------------------------------------------- schema


def test_gold_file_is_gold_and_references_corpus_inventory(gold):
    raw = json.loads(GOLD.read_text())
    assert bench.is_gold(raw)
    assert "inventory" not in raw, "reference the corpus inventory, don't copy it"
    corpus = json.loads((GOLD.parent / raw["inventory_ref"]).read_text())
    assert gold["inventory"] == corpus["inventory"]


def test_size_and_persona_mix(gold):
    convs = gold["conversations"]
    turns = sum(len(c["turns"]) for c in convs)
    assert 30 <= len(convs) <= 45 and 100 <= turns <= 160
    assert {c["persona"] for c in convs} == set(bench.GOLD_PERSONAS)
    assert {c["language"] for c in convs} == set(bench.GOLD_LANGUAGES)
    assert len({c["id"] for c in convs}) == len(convs), "conversation ids must be unique"


def test_conversations_start_idle_unless_flagged_mid_chat(gold):
    for c in gold["conversations"]:
        stage = c.get("stage", "idle")
        assert stage in bench.GOLD_STAGES, c["id"]
        if stage != "idle":
            assert c.get("mid_chat") is True, f"{c['id']} starts at {stage} without mid_chat: true"
        else:
            assert not c.get("state"), f"{c['id']} starts idle with a preset state"
            first = c["turns"][0]["expect"]
            # The language question is mandatory: the first reply is never a product answer.
            assert first.get("stage") in ("language", "choice", "human"), c["id"]
            assert first.get("products", []) == [], c["id"]


def test_expectations_use_known_keys_ids_and_languages(gold):
    inventory = {int(r["id"]): r for r in gold["inventory"]}
    sellable = {i for i, r in inventory.items() if not r.get("archived") and any(q > 0 for q in r["sizes"].values())}
    for c in gold["conversations"]:
        assert c["persona"] in bench.GOLD_PERSONAS and c["language"] in bench.GOLD_LANGUAGES, c["id"]
        assert c["turns"], c["id"]
        for n, t in enumerate(c["turns"], 1):
            where = f"{c['id']} #{n}"
            assert set(t) <= bench.GOLD_TURN_KEYS, where
            assert "actions" not in t and "intent" not in t, f"{where}: gold turns carry no scripted actions"
            assert isinstance(t["text"], str) and t["text"].strip(), where
            e = t["expect"]
            assert set(e) <= bench.GOLD_EXPECT_KEYS, f"{where}: unknown keys {set(e) - bench.GOLD_EXPECT_KEYS}"
            for key in ("products", "products_any", "products_allowed"):
                ids = set(e.get(key) or [])
                assert ids <= set(inventory), f"{where}: {key} ids not in inventory"
                assert ids <= sellable, f"{where}: {key} names an archived/out-of-stock product"
            if e.get("products_any") and "products_allowed" in e:
                assert set(e["products_any"]) & set(e["products_allowed"]), where
            for key in ("language", "reply_language"):
                if e.get(key) is not None:
                    assert e[key] in bench.GOLD_LANGUAGES, where
            if e.get("stage") is not None:
                assert set(bench._stages(e["stage"])) <= set(bench.GOLD_STAGES), where
            for key in ("must_contain_any", "must_contain_all", "must_not_contain"):
                assert all(isinstance(w, str) and w for w in e.get(key, [])), where
            if e.get("reply_language"):
                assert e["reply_language"] == c["language"], f"{where}: reply language differs from the chat's"


def test_no_real_looking_phone_numbers_in_customer_text(gold):
    mobile = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
    texts = [t["text"] for c in gold["conversations"] for t in c["turns"]] + list(gold.get("shop", {}).values())
    assert not [t for t in texts if mobile.search(t or "")]


# ------------------------------------------------------------------------------- grader


def grade(e, reply, stage="assistant", shown=(), handover=False, prev=None, lang=None):
    return bench.grade_gold_turn(e, reply=reply, stage_after=stage, language_after=lang, shown=list(shown),
                                 options=[], handover=handover, prev_reply=prev)


def test_grader_menu_loop_unclear_and_phrases():
    menu = "Sure.\n1 — Assistant\n2 — Owner"
    assert grade({"stage": "choice"}, menu, stage="choice")["no menu loop"]
    assert not grade({"stage": "assistant"}, menu)["no menu loop"]
    assert not grade({}, menu, prev=menu)["no menu loop"]
    assert not grade({}, "Adi naaku ardham kaaledu.")["understood"]
    assert not grade({}, "I didn't understand that.")["understood"]
    assert grade({"allow_unclear": True}, "I didn't understand that.").get("understood") is None
    checks = grade({"must_contain_any": ["799", "XL"], "must_contain_all": ["deliver", "return"],
                    "must_not_contain": ["100"]}, "We deliver; returns: owner confirms. ₹799")
    assert checks["contains any"] and checks["contains all"] and checks["must not contain"]


def test_grader_products_language_and_handover():
    e = {"products_any": [1, 5], "products_allowed": [1, 3, 5], "max_products": 1, "reply_language": "te"}
    assert all(grade(e, "హూడీ ₹799 ఉంది", shown=[1]).values())
    assert not grade(e, "హూడీ", shown=[1, 5])["max products"]
    assert not grade(e, "Hoodie ₹799", shown=[2])["products allowed"]
    assert not grade(e, "Hoodie ₹799", shown=[1])["reply language"]
    assert grade({"reply_language": "tenglish"}, "Sare andi, hoodie undi")["reply language"]
    assert not grade({"reply_language": "tenglish"}, "హూడీ ఉంది")["reply language"]
    assert not grade({}, "ok", handover=True)["handover"]  # handover defaults to "must not happen"
    assert "handover" not in grade({"handover": None}, "ok", handover=True)
    assert grade({"stage": ["choice", "assistant"]}, "ok")["stage"]


# ------------------------------------------------------------------------------- runner


def _mini_gold(tmp_path):
    turns = [
        {"text": "hi", "expect": {"stage": "language", "products": []}},
        {"text": "2", "expect": {"stage": "choice", "language": "en", "reply_language": "en", "products": []}},
        {"text": "shirt", "expect": {"stage": "assistant", "products_any": [2], "must_contain_any": ["200"]}},
        {"text": "cheaper", "expect": {"stage": "assistant", "products_allowed": [2]}},  # fails: unclear
        {"text": "again", "expect": {"stage": "assistant"}},  # fails: menu loop
        {"text": "price", "expect": {"stage": "assistant", "products_allowed": [2]}},  # fails: unbacked ₹150
    ]
    data = {
        "gold_version": 1,
        "inventory_ref": str(bench.DEFAULT_FIXTURES),
        "shop": {"shop_address": "12 Market Road, Sample Town"},
        "conversations": [
            {"id": "mini-en", "persona": "educated_english", "language": "en", "turns": turns},
            {"id": "mini-owner", "persona": "elderly", "language": "te", "stage": "assistant", "mid_chat": True,
             "state": {"language": "te"}, "turns": [
                 {"text": "ఓనర్", "expect": {"stage": "human", "handover": True, "products": []}},
                 {"text": "హలో", "expect": {"stage": "human", "no_reply": True, "products": []}},
             ]},
        ],
    }
    path = tmp_path / "gold.json"
    path.write_text(json.dumps(data, ensure_ascii=False))
    return path


def _fake_engine(seen):
    from app.whatsapp_types import DialogueOutput, DialogueState

    script = {
        "hi": ("Welcome\n1 — తెలుగు\n2 — English", "language", [], False, None, []),
        "2": ("Sure.\n1 — Shopping assistant\n2 — Shop owner", "choice", [], False, None, []),
        "shirt": ("Classic Formal Shirt is ₹200.", "assistant", [2], False, True, []),
        "cheaper": ("I didn't understand that.", "assistant", [], False, False, ["unbacked price: ₹150", "two questions"]),
        "again": ("1 — Shopping assistant\n2 — Shop owner", "assistant", [], False, None, []),
        "price": ("It is ₹150.", "assistant", [2], False, None, []),
        "ఓనర్": ("సరే, ఓనర్‌కి వదిలేస్తాను.", "human", [], True, None, []),
    }

    async def handle_turn(inp, catalogue, interpret):
        from app.config import get_settings

        seen.append((inp.text, getattr(get_settings(), "whatsapp_engine", None),
                     getattr(get_settings(), "shop_address", None)))
        result = await interpret(None)  # with AI off this fails locally; never a network call
        reply, stage, shown, handover, draft_used, problems = script[inp.text]
        state = DialogueState.model_validate({"language": "te" if inp.text == "ఓనర్" else "en"})
        out = DialogueOutput(reply=reply, stage=stage, state=state, action="search", resolved_by="model",
                             shown_product_ids=shown, handover=handover, provider_error=result.error)
        if draft_used is not None:
            out.draft_used = draft_used
            out.draft_problems = problems
        return out

    return SimpleNamespace(handle_turn=handle_turn, __name__="fake_engine")


def test_gold_refuses_offline_mode(tmp_path):
    with pytest.raises(SystemExit, match="cannot run offline"):
        asyncio.run(bench.run_benchmark(_mini_gold(tmp_path), engine=_fake_engine([])))


def test_gold_runner_grades_outcomes_with_fake_engine_ai_off(tmp_path):
    from app.config import get_settings

    before = getattr(get_settings(), "whatsapp_engine", None)
    seen = []
    result = asyncio.run(bench.run_benchmark(_mini_gold(tmp_path), ai_off=True, engine_version="v3",
                                             engine=_fake_engine(seen), label="fake"))
    assert result["mode"] == "ai-off" and result["metadata"]["fixture_kind"] == "gold"
    assert result["metadata"]["engine_version"] == "v3"
    # whatsapp_engine and the synthetic shop facts are pinned during the run, then restored.
    assert all(v == "v3" and a == "12 Market Road, Sample Town" for _, v, a in seen)
    assert getattr(get_settings(), "whatsapp_engine", None) == before
    assert bench.AI_OFF is False
    # The human stage is never passed to the engine.
    assert [t for t, _, _ in seen] == ["hi", "2", "shirt", "cheaper", "again", "price", "ఓనర్"]

    rows = {(r["scenario"], r["turn"]): r for r in result["turns"]}
    assert [rows[("mini-en", n)]["passed"] for n in range(1, 7)] == [True, True, True, False, False, False]
    assert "understood" in rows[("mini-en", 4)]["failures"]
    assert "no menu loop" in rows[("mini-en", 5)]["failures"]
    assert rows[("mini-en", 6)]["hard_failures"] == {"unbacked_price": 1}
    assert rows[("mini-owner", 1)]["passed"] and rows[("mini-owner", 2)]["passed"]
    assert rows[("mini-en", 3)]["provider_error"] == "provider"  # AI-off failure recorded, not hidden

    m = result["metrics"]
    assert m["turns"] == 8 and m["passed"] == 5 and m["hard_failures"] == 1
    assert m["draft_used"] == 1 and m["draft_rejected"] == 1 and m["draft_acceptance"].startswith("1/2")
    assert m["top_draft_rejection_reasons"] == {"unbacked price": 1, "two questions": 1}
    assert m["pass_rate_by_language"] == {"en": "3/6 (50%)", "te": "2/2 (100%)"}
    assert m["pass_rate_by_persona"]["elderly"] == "2/2 (100%)"
    assert m["conversations_passed"] == "1/2 (50%)"
    assert "Pass rate by language" in bench.report(result)


def test_full_gold_file_runs_through_the_runner(tmp_path):
    """Every gold turn goes through the runner and grader without crashing (fake engine)."""
    from app.whatsapp_types import DialogueOutput

    async def handle_turn(inp, catalogue, interpret):
        stage = {"idle": "language", "language": "choice"}.get(inp.stage, "assistant")
        return DialogueOutput(reply="Sare andi.", stage=stage, state=inp.state, action="search", resolved_by="rule")

    result = asyncio.run(bench.run_benchmark(GOLD, ai_off=True, engine=SimpleNamespace(handle_turn=handle_turn)))
    m = result["metrics"]
    gold = json.loads(GOLD.read_text())
    assert m["turns"] == sum(len(c["turns"]) for c in gold["conversations"]) and m["errors"] == 0
    assert set(m["pass_rate_by_persona"]) == set(bench.GOLD_PERSONAS)
    assert set(m["pass_rate_by_language"]) == set(bench.GOLD_LANGUAGES)


def test_telugu_review_sheet(tmp_path):
    turns = [
        {"scenario": f"s{n % 7}", "turn": n, "language": "te" if n % 2 else "tenglish", "text": "1",
         "prev_text": "షర్ట్ కావాలి", "reply": f"reply {n} | ok\nline", "action": "search", "stage_after": "assistant"}
        for n in range(1, 50)
    ] + [{"scenario": "x", "turn": 1, "language": "en", "text": "hi", "reply": "Hello", "action": "search",
          "stage_after": "assistant"},
         {"scenario": "y", "turn": 1, "language": "te", "text": "hi", "reply": "menu", "action": "language_choice",
          "stage_after": "choice"}]
    src = tmp_path / "run.json"
    src.write_text(json.dumps({"label": "v3 gold live", "mode": "live-ai", "metadata": {}, "turns": turns}))
    rows = telugu_review.pick(telugu_review.candidates(json.loads(src.read_text())))
    assert len(rows) == 30 and {r["language"] for r in rows} == {"te", "tenglish"}
    assert len({r["scenario"] for r in rows}) == 7
    text = telugu_review.sheet({"label": "v3 gold live", "turns": turns}, rows, str(src))
    assert "Naturalness (1-5)" in text and "Correct (1-5)" in text and "Comments" in text
    assert "(షర్ట్ కావాలి) → 1" in text and "\\|" in text and "<br>" in text
    assert telugu_review.slug("v3 gold live") == "v3-gold-live"
    assert Path(telugu_review.OUT_DIR).name == "benchmarks"

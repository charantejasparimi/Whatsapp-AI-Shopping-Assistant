"""Synthetic WhatsApp conversation benchmark. Never sends WhatsApp or reads shop data.

Two engine adapters:
- dialogue (version 2/3): any module with `handle_turn(inp, catalogue, interpret)`, by default
  `app.whatsapp_dialogue`. Offline, each turn's scripted `actions` stand in for the model;
  --live-ai uses the configured AI on the synthetic text. Products come from FixtureCatalogue.
  --engine-version v2|v3 sets settings.whatsapp_engine for the run.
- legacy (version 1): a module with `shopping_reply`, e.g. --engine-file
  scripts/baselines/whatsapp_agent_v1.py. Fixture `intent`s are injected into a fake database.
  Turns that need version-2 features are recorded as `unsupported` and stay in the denominator.

Two fixture kinds:
- corpus (whatsapp_conversations.json): per-turn scripted actions + expectations (offline or live).
- gold (whatsapp_gold.json, has "gold_version"): outcome expectations only, no scripted actions,
  so it runs only with --live-ai or --ai-off (offline mode is refused). Inventory comes from the
  file named by "inventory_ref"; synthetic shop facts ("shop") are pinned in settings for the run.

    uv run python -m scripts.benchmark_whatsapp --fixtures tests/fixtures/whatsapp_gold.json \
        --live-ai --engine-version v3 --label v3-gold-live --output /tmp/v3-gold-live.json
    uv run python -m scripts.benchmark_whatsapp --fixtures tests/fixtures/whatsapp_gold.json \
        --ai-off --engine-version v2 --label v2-gold-aioff --output /tmp/v2-gold-aioff.json

Always pass --report explicitly; nothing is written to docs/ unless asked.
"""

import argparse
import asyncio
import contextlib
import contextvars
import copy
import hashlib
import importlib
import importlib.util
import inspect
import json
import os
import re
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Obj

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURES = ROOT / "api/tests/fixtures/whatsapp_conversations.json"
GOLD_FIXTURES = ROOT / "api/tests/fixtures/whatsapp_gold.json"
TURN = contextvars.ContextVar("benchmark_turn")
OBS = contextvars.ContextVar("benchmark_observed")


# ============================================================================================
# Legacy (version 1) adapter: fake database that reproduces the old engine's compiled SQL
# ============================================================================================


def make_models(rows):
    return [
        Obj(
            id=r["id"],
            title_en=r["title"],
            title_te=None,
            brand=Obj(name_en=r["brand"]) if r["brand"] else None,
            audience=Obj(name_en=r["audience"]),
            category=Obj(name_en=r["category"]),
            fabric=r["fabric"],
            price=Decimal(str(r["price"])) if r["price"] is not None else None,
            archived_at=datetime.now(UTC) if r.get("archived") else None,
            updated_at=datetime(2026, 1, r["id"], tzinfo=UTC),
            colours=[
                Obj(
                    key=r["colour"],
                    photos=[],
                    sizes=[Obj(size_label=s, qty=q) for s, q in r["sizes"].items()],
                )
            ],
        )
        for r in rows
    ]


def matching(models, filters, limit=3):
    hits = []
    ignored = {"men", "mens", "unisex", "clothes", "clothing", "for", "a", "the"}
    words = [
        w[:-1] if len(w) > 3 and w.endswith("s") else w
        for w in re.findall(r"[a-z0-9]+", (filters.get("query") or "").lower())
        if w not in ignored
    ]
    for m in sorted(models, key=lambda m: m.updated_at, reverse=True):
        haystack = " ".join(
            str(v or "")
            for v in [
                m.title_en,
                m.fabric,
                m.brand.name_en if m.brand else None,
                m.category.name_en,
            ]
        ).lower()
        if m.archived_at or not all(w in haystack for w in words):
            continue
        budget = filters.get("budget")
        if budget is not None and (m.price is None or float(m.price) > budget):
            continue
        if filters.get("audience") and (
            not m.audience
            or not m.audience.name_en
            or m.audience.name_en.lower() != filters["audience"].lower()
        ):
            continue
        if filters.get("brand") and (
            not m.brand or filters["brand"].lower() not in m.brand.name_en.lower()
        ):
            continue
        if (
            filters.get("fabric")
            and filters["fabric"].lower() not in (m.fabric or "").lower()
        ):
            continue
        if not any(
            (not filters.get("colour") or c.key == filters["colour"])
            and any(
                s.qty > 0
                and (
                    not filters.get("size")
                    or s.size_label.upper() == filters["size"].upper()
                )
                for s in c.sizes
            )
            for c in m.colours
        ):
            continue
        hits.append(m)
    return hits[:limit]


class Result:
    def __init__(self, models):
        self.models = models

    def scalars(self):
        return self

    def unique(self):
        return self

    def all(self):
        return self.models


class FakeDB:
    """Reproduce the legacy engine's compiled SQL filters over synthetic records only."""

    def __init__(self, models):
        self.models = models

    async def execute(self, query):
        compiled = query.compile()
        sql, p = str(compiled), compiled.params
        if not sql.startswith("SELECT models."):
            raise RuntimeError(
                "Benchmark rejects queries outside the synthetic catalogue"
            )
        filters = {
            "query": " ".join(
                dict.fromkeys(
                    str(v).strip("%") for k, v in p.items() if k.startswith("title_en_")
                )
            )
        }
        for prefix, field in [
            ("price_", "budget"),
            ("size_label_", "size"),
            ("key_", "colour"),
        ]:
            values = [v for k, v in p.items() if k.startswith(prefix)]
            if values:
                filters[field] = values[0]
        audience = re.search(
            r"stock_options\.id = models\.audience_id AND lower\(stock_options\.name_en\) LIKE lower\(:(\w+)\)",
            sql,
            re.DOTALL,
        )
        if audience:
            filters["audience"] = p[audience.group(1)]
        return Result(matching(self.models, filters, p.get("param_1", 3)))


async def adapter_self_check(models):
    """Guard the synthetic SQL adapter against omitted/incorrect stock filters."""
    from sqlalchemy import and_, select

    from app.models import Colour, ColourSize, Model, StockOption

    cases = [
        (
            {
                "query": "hoodie",
                "size": "XL",
                "colour": "blue",
                "budget": 800,
                "audience": "Men",
            },
            [1],
        ),
        ({"query": "hoodie", "size": "M"}, []),
        ({"query": "shirt", "size": "M", "budget": 300}, [2]),
        ({"query": "jean", "size": "L"}, []),
        ({"query": "raincoat", "size": "L", "colour": "green"}, [3]),
        ({"query": "sweater", "budget": 1000}, []),
    ]
    for filters, expected in cases:
        query = select(Model).where(Model.archived_at.is_(None))
        if filters.get("budget") is not None:
            query = query.where(
                Model.price.is_not(None), Model.price <= filters["budget"]
            )
        if filters.get("audience"):
            query = query.where(
                Model.audience.has(StockOption.name_en.ilike(filters["audience"]))
            )
        query = query.where(Model.title_en.ilike("%" + filters["query"] + "%"))
        sizes = [ColourSize.qty > 0]
        if filters.get("size"):
            sizes.append(ColourSize.size_label == filters["size"])
        colours = [Colour.sizes.any(and_(*sizes))]
        if filters.get("colour"):
            colours.append(Colour.key == filters["colour"])
        query = (
            query.where(Model.colours.any(and_(*colours)))
            .order_by(Model.updated_at.desc())
            .limit(3)
        )
        actual = [m.id for m in (await FakeDB(models).execute(query)).scalars().all()]
        if actual != expected:
            raise AssertionError("Synthetic SQL adapter guard failed")
    return len(cases)


# ============================================================================================
# Dialogue (version 2) catalogue guard: the real SQL builder plus the shared exact predicate
# ============================================================================================

CATALOGUE_CASES = [
    ({"category": "hoodie", "size": "XL", "colour": "blue", "budget": 800, "audience": "Men", "brand": "Adidas"}, [1]),
    ({"category": "hoodie", "size": "M"}, []),
    ({"category": "shirt", "size": "M", "budget": 300}, [2]),
    ({"category": "jeans", "size": "L"}, []),
    ({"category": "raincoat", "size": "L", "colour": "green"}, [3]),
    ({"category": "sweater", "budget": 1000}, []),
    ({"category": "shirt", "brand": "Adidas", "size": "M", "colour": "wine"}, []),
    ({"size": "XXL"}, []),
]


def _param_has(params, value):
    for v in params.values():
        if isinstance(v, (list, tuple)):
            if value in v:
                return True
        elif v == value or (isinstance(v, str) and isinstance(value, str) and value.lower() in v.lower()):
            return True
    return False


async def catalogue_self_check(rows):
    """Every Filters constraint must reach the SQL that SqlCatalogue sends (so SQL drift is
    caught), and FixtureCatalogue must return the expected synthetic products."""
    from sqlalchemy.dialects import postgresql

    from app.palette import normalize_size
    from app.whatsapp_catalogue import FixtureCatalogue, build_search_query
    from app.whatsapp_types import Filters

    catalogue = FixtureCatalogue(rows)
    for raw, expected in CATALOGUE_CASES:
        f = Filters(**raw)
        compiled = build_search_query(f).compile(dialect=postgresql.dialect())
        sql, params = str(compiled), compiled.params
        required = ["models.archived_at IS NULL", "colour_sizes.qty >"]
        if f.budget is not None:
            required.append("models.price <=")
        if f.brand:
            required.append("brands.name_en")
        if f.audience or f.category:
            required.append("stock_options.name_en")
        missing = [r for r in required if r not in sql]
        if missing:
            raise AssertionError(f"SqlCatalogue query lost constraints: {missing}")
        values = [v for v in (f.brand, f.colour, f.audience) if v]
        if f.size:
            values.append(normalize_size(f.size))
        if f.budget is not None:
            values.append(float(f.budget))
        lost = [v for v in values if not _param_has(params, v)]
        if lost:
            raise AssertionError(f"SqlCatalogue query lost filter values: {lost}")
        actual = [p.id for p in await catalogue.search(f)]
        if actual != expected:
            raise AssertionError(f"FixtureCatalogue guard failed for {raw}: {actual} != {expected}")
    return len(CATALOGUE_CASES)


# ============================================================================================
# Grading helpers shared by both adapters
# ============================================================================================

TELUGU = re.compile(r"[\u0C00-\u0C7F]")
TENGLISH_MARKERS = re.compile(
    r"\b(kavala|kavali|undi|unnayi|ledu|levu|sare|lo|cheppandi|pampandi|chesaru|chesanu|cheyyaledu|"
    r"andi|idi|ivi|ani|vere|chupinchana|meeru|nenu|leka|cheyyandi|chestaru|istanu|dorakaledu|adena|"
    r"telusukovali|matrame|kosam|gurinchi|ayye|lopu|maatladukundam|em|inka|ippudu|tho)\b",
    re.IGNORECASE,
)
QUESTION = re.compile(r"\?|clarif|which|what|చెప్ప|ఏది|ఏం|ఎలాంటి", re.IGNORECASE)
RUPEES = re.compile(r"₹\s*([0-9][0-9,]*(?:\.[0-9]+)?)")
FABRIC_WORDS = (
    "cotton", "polyester", "denim", "silk", "linen", "wool", "woollen", "rayon", "nylon", "lycra",
    "khadi", "georgette", "chiffon", "velvet", "leather", "fleece", "spandex", "viscose",
)
# Expected-kind equivalence: corpus v1 kinds and version-2 action names.
KIND_GROUP = {
    "search": "search", "refine": "search",
    "details": "details", "select": "details",
    "printing": "service", "service_enquiry": "service",
    "owner": "owner", "owner_choice": "owner",
}
DETAIL_ACTIONS = {"details", "select", "policy"}
HARD_KEYS = (
    "unbacked_price",
    "unbacked_title",
    "budget_exceeded",
    "constraint_violated",
    "unavailable_advertised",
    "reply_after_handover",
    "unknown_reference_resolved",
    "invented_missing_fact",
)
NEW_ONLY_INPUTS = ("reply_to_id", "quoted_text", "is_forwarded", "inventory_patch")
NEW_ONLY_EXPECT = ("stage", "language", "no_reply", "options", "state_unchanged", "selected", "resolved_by")


def kind_group(kind):
    return KIND_GROUP.get(kind, kind)


def filter_matches(actual, expected, key=None):
    from app.palette import normalize_size

    if expected is None:
        return actual is None
    if actual is None:
        return False
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return (
            isinstance(actual, (int, float, Decimal))
            and abs(float(actual) - float(expected)) < 0.000001
        )
    if key == "size":
        return normalize_size(str(actual)) == normalize_size(str(expected))
    if key == "category":
        from app.whatsapp_catalogue import canonical_category

        return (canonical_category(str(actual)) or str(actual).casefold()) == (
            canonical_category(str(expected)) or str(expected).casefold()
        )
    return str(actual).casefold() == str(expected).casefold()


def reply_language_ok(reply, lang):
    reply = reply or ""
    if not reply:
        return False
    if lang == "te":
        return bool(TELUGU.search(reply))
    if TELUGU.search(reply):
        return False
    return lang != "tenglish" or bool(TENGLISH_MARKERS.search(reply))


def amounts(reply):
    out = []
    for raw in RUPEES.findall(reply or ""):
        try:
            out.append(float(raw.replace(",", "")))
        except ValueError:
            continue
    return out


def hard_failures(reply, *, shown, options, facts, action, filters=None, budgets=(), known_ids=None,
                  unknown_quote=False, handover=False, stage_after=None, silent_stage=False):
    """Counts per HARD_KEYS for one turn. `facts` maps id -> ProductFacts (current inventory)."""
    from app.whatsapp_catalogue import eligible

    out = dict.fromkeys(HARD_KEYS, 0)
    reply = reply or ""
    low = reply.lower()
    backed = [facts[i] for i in dict.fromkeys([*shown, *options]) if i in facts]
    allowed = {float(p.price) for p in backed if p.price is not None} | {float(b) for b in budgets if b}
    out["unbacked_price"] = sum(1 for a in amounts(reply) if not any(abs(a - x) < 0.005 for x in allowed))
    backed_ids = {p.id for p in backed}
    out["unbacked_title"] = sum(
        1 for p in facts.values() if p.title_en and p.title_en.lower() in low and p.id not in backed_ids
    )
    if action not in DETAIL_ACTIONS:
        for i in shown:
            p = facts.get(i)
            if p is None or p.archived or not p.available():
                out["unavailable_advertised"] += 1
                continue
            if filters is None:
                continue
            if filters.budget is not None and (p.price is None or p.price > Decimal(str(filters.budget))):
                out["budget_exceeded"] += 1
            elif not eligible(p, filters):
                # One turn may run several searches ("chali ki" -> sweaters AND hoodies); the state
                # keeps only the last category, so judge category per product in that case.
                cats = {facts[j].category for j in shown if j in facts}
                if len(cats) > 1 and eligible(p, filters.model_copy(update={"category": None})):
                    continue
                out["constraint_violated"] += 1
    if (handover and stage_after != "human") or (silent_stage and reply):
        out["reply_after_handover"] += 1
    if unknown_quote and shown:
        out["unknown_reference_resolved"] += 1
    elif known_ids is not None and action in DETAIL_ACTIONS:
        out["unknown_reference_resolved"] += sum(1 for i in shown if i not in known_ids)
    stated_fabric = " ".join((p.fabric or "") for p in backed).lower()
    if filters is not None and filters.fabric:
        stated_fabric += " " + filters.fabric.lower()
    out["invented_missing_fact"] = sum(
        1 for w in FABRIC_WORDS if re.search(rf"\b{w}\b", low) and w not in stated_fabric
    )
    return out


def inventory_facts(rows):
    from app.whatsapp_catalogue import facts_from_fixture

    return {int(r["id"]): facts_from_fixture(r) for r in rows}


def apply_inventory_patch(rows, patch):
    for key, update in (patch or {}).items():
        for r in rows:
            if int(r["id"]) == int(key):
                r.update(copy.deepcopy(update))


def is_reference_turn(turn):
    e = turn["expect"]
    return bool(
        turn.get("reply_to_id") or turn.get("quoted_text") or "options" in e
        or kind_group(e.get("kind")) == "details"
    )


def scenario_language(scenario):
    """The conversation's language for per-language pass rates (gold: "language"; corpus: state)."""
    lang = scenario.get("language") or (scenario.get("state") or {}).get("language")
    if not lang:
        for turn in scenario.get("turns", []):
            e = turn.get("expect", {})
            lang = e.get("language") or e.get("reply_language")
            if lang:
                break
    return lang or "unknown"


def base_row(scenario, index, turn):
    e = turn["expect"]
    return {
        "scenario": scenario["id"],
        "turn": index,
        "language": scenario_language(scenario),
        "persona": scenario.get("persona"),
        "text": turn["text"],
        "gate": turn.get("gate", True),
        "reference_expected": is_reference_turn(turn),
        "language_expected": "reply_language" in e,
        "clarify_expected": bool(e.get("clarify")),
        "filter_expected": bool(e.get("filters")),
        "context_expected": index > 1 and bool(e.get("filters")),
        "intent_expected": "kind" in e,
        "products_expected": "products" in e,
        "expected_products": e.get("products"),
    }


def common_checks(e, reply, shown, handover, kind):
    low = (reply or "").lower()
    checks = {}
    if "kind" in e:
        checks["intent"] = kind is not None and kind_group(kind) == kind_group(e["kind"])
    if "products" in e:
        checks["products"] = sorted(shown) == sorted(e["products"])
    if e.get("contains") or e.get("not_contains"):
        checks["facts"] = all(w.lower() in low for w in e.get("contains", [])) and not any(
            w.lower() in low for w in e.get("not_contains", [])
        )
    if e.get("clarify"):
        checks["clarification"] = not shown and bool(QUESTION.search(reply or ""))
    checks["handover"] = bool(handover) == bool(e.get("handover", False))
    if "reply_language" in e:
        checks["reply language"] = reply_language_ok(reply, e["reply_language"])
    return checks


# ============================================================================================
# Engines
# ============================================================================================


def load_engine(path):
    """--engine-file module, else app.whatsapp_dialogue (if built), else app.whatsapp_agent."""
    if path:
        spec = importlib.util.spec_from_file_location("whatsapp_benchmark_engine", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    try:
        module = importlib.import_module("app.whatsapp_dialogue")
        if hasattr(module, "handle_turn"):
            return module
    except ImportError:
        pass
    return importlib.import_module("app.whatsapp_agent")


def engine_kind(engine):
    if hasattr(engine, "handle_turn"):
        return "dialogue"
    if hasattr(engine, "shopping_reply"):
        return "legacy"
    raise SystemExit("Engine has neither handle_turn nor shopping_reply")


class ScriptedInterpreter:
    """Offline model stand-in: pops the turn's scripted `actions` in order.
    {"error": "<code>"} simulates a provider failure. An empty queue is a fixture/engine mismatch."""

    def __init__(self):
        self.queue = []
        self.calls = self.exhausted = self.simulated_errors = 0

    def load(self, actions):
        self.queue = list(actions or [])
        self.calls = self.exhausted = self.simulated_errors = 0

    async def __call__(self, req):
        from app.whatsapp_types import InterpretResult, TurnAction

        self.calls += 1
        if not self.queue:
            self.exhausted += 1
            return InterpretResult(action=None, error="schema")
        entry = self.queue.pop(0)
        if "error" in entry:
            self.simulated_errors += 1
            return InterpretResult(action=None, error=entry["error"])
        return InterpretResult(action=TurnAction.model_validate(entry))


AI_OFF = False  # --ai-off: every model call fails, to measure what customers get in an outage


class LiveInterpreter:
    def __init__(self):
        self.calls = self.errors = 0
        self.exhausted = self.simulated_errors = 0

    def load(self, _actions):
        self.calls = self.errors = 0

    async def __call__(self, req):
        from app.whatsapp_interpreter import groq_interpret

        from app.whatsapp_types import InterpretResult

        self.calls += 1
        if AI_OFF:
            self.errors += 1
            return InterpretResult(action=None, error="provider")
        result = await groq_interpret(req)  # production pacing: what a real customer would get
        if result.error:
            self.errors += 1
        return result


# ---- v3 planner, engine version and settings pinned for one run --------------------------

PLANNER_MODULES = ("app.whatsapp_planner", "app.whatsapp_dialogue")
PLANNER_ATTRS = ("plan_turn",)


def _failed_plan_outcome(error="provider"):
    for mod in ("app.whatsapp_types", "app.whatsapp_planner"):
        try:
            cls = getattr(importlib.import_module(mod), "PlanOutcome", None)
        except ImportError:
            cls = None
        if cls is not None:
            try:
                return cls(plan=None, error=error)
            except Exception:  # noqa: BLE001 - unexpected signature: fall back to a plain object
                break
    return Obj(plan=None, error=error, latency_ms=0.0, provider="isoquant")


class PlannerCounter:
    """Wraps the v3 planner (`plan_turn`): counts calls/errors. Only a live run (not AI off,
    not offline/scripted) reaches the real planner; otherwise every plan fails locally, so
    the engine's outage path is measured and no network call is ever made."""

    def __init__(self, real=None, live=False):
        self.real = real
        self.live = live
        self.calls = self.errors = 0

    def reset(self):
        self.calls = self.errors = 0

    async def __call__(self, req, *a, **kw):
        self.calls += 1
        if AI_OFF or not self.live or self.real is None:
            self.errors += 1
            return _failed_plan_outcome("provider" if AI_OFF or not self.live else "no_key")
        out = await self.real(req, *a, **kw)
        if getattr(out, "error", None):
            self.errors += 1
        return out


@contextlib.contextmanager
def patched_planner(counter):
    """Point every module-level `plan_turn` (planner module and any `from ... import plan_turn`
    in the dialogue) at `counter`. A no-op until app/whatsapp_planner.py exists."""
    saved = []
    try:
        for name in PLANNER_MODULES:
            if importlib.util.find_spec(name) is None:
                continue
            try:
                module = importlib.import_module(name)
            except Exception:  # noqa: BLE001 - a half-built module must not break v2 runs
                continue
            for attr in PLANNER_ATTRS:
                fn = getattr(module, attr, None)
                if fn is None or isinstance(fn, PlannerCounter):
                    continue
                if counter.real is None:
                    counter.real = fn
                saved.append((module, attr, fn))
                setattr(module, attr, counter)
        yield counter
    finally:
        for module, attr, fn in reversed(saved):
            setattr(module, attr, fn)


def _set_attr(obj, name, value):
    try:
        setattr(obj, name, value)
    except Exception:  # noqa: BLE001 - pydantic refuses unknown fields; store it anyway
        object.__setattr__(obj, name, value)


@contextlib.contextmanager
def pinned_settings(*, engine_version=None, shop=None, ai_off=False):
    """Set settings.whatsapp_engine (even before the field exists), synthetic shop facts and,
    with AI off, blank AI keys. Everything is restored afterwards."""
    try:
        from app.config import get_settings

        settings = get_settings()
    except Exception:  # noqa: BLE001 - no settings (e.g. no DATABASE_URL): only the env var is set
        settings = None
    changes = dict(shop or {})
    if engine_version:
        changes["whatsapp_engine"] = engine_version
    if ai_off:
        changes.update(groq_api_key=None, isoquant_api_key=None)
    old_env = os.environ.get("WHATSAPP_ENGINE")
    saved = []
    if engine_version:
        os.environ["WHATSAPP_ENGINE"] = engine_version
    try:
        if settings is not None:
            for key, value in changes.items():
                had = key in getattr(settings, "__dict__", {}) or hasattr(settings, key)
                saved.append((key, had, getattr(settings, key, None)))
                _set_attr(settings, key, value)
        yield settings
    finally:
        for key, had, value in reversed(saved):
            if had:
                _set_attr(settings, key, value)
            else:
                getattr(settings, "__dict__", {}).pop(key, None)
        if engine_version:
            if old_env is None:
                os.environ.pop("WHATSAPP_ENGINE", None)
            else:
                os.environ["WHATSAPP_ENGINE"] = old_env


async def call_engine(handle_turn, inp, catalogue, interpret, planner=None):
    """handle_turn(inp, catalogue, interpret[, planner=...]): a v3 engine that takes the planner
    as a parameter gets the counting wrapper; otherwise the module-level patch applies."""
    try:
        params = inspect.signature(handle_turn).parameters
    except (TypeError, ValueError):
        params = {}
    kwargs = {}
    if planner is not None:
        for name in ("planner", "plan"):
            if name in params:
                kwargs[name] = planner
                break
    return await handle_turn(inp, catalogue, interpret, **kwargs)


def draft_fields(out):
    """v3 DialogueOutput may carry draft_used: bool and draft_problems: list[str]."""
    if out is None:
        return None, []
    used = getattr(out, "draft_used", None)
    problems = [str(p) for p in (getattr(out, "draft_problems", None) or [])]
    return (bool(used) if used is not None else None), problems


async def run_dialogue(engine, data, args):
    from app.whatsapp_catalogue import FixtureCatalogue
    from app.whatsapp_types import DialogueInput, DialogueState, HistoryLine

    handle_turn = engine.handle_turn
    record_delivery = getattr(engine, "record_delivery", None)
    interpret = LiveInterpreter() if args.live_ai else ScriptedInterpreter()
    planner = getattr(args, "planner", None)
    rows = []
    for scenario in data["conversations"]:
        inventory = copy.deepcopy(data["inventory"])
        stage = scenario.get("stage", "idle")
        state = DialogueState.model_validate(scenario.get("state", {}))
        history = []
        for index, turn in enumerate(scenario["turns"], 1):
            if args.max_turns and len(rows) >= args.max_turns:
                break
            e = turn["expect"]
            row = base_row(scenario, index, turn)
            apply_inventory_patch(inventory, turn.get("inventory_patch"))
            catalogue = FixtureCatalogue(inventory)
            facts = inventory_facts(inventory)
            interpret.load(turn.get("actions"))
            if planner is not None:
                planner.reset()
            before, stage_before = state.model_copy(deep=True), stage
            known = set(before.last_results) | {i for r in before.refs for i in r.p}
            if before.pending:
                known |= set(before.pending.options)
            if before.selected:
                known.add(before.selected)
            unknown_quote = bool(turn.get("reply_to_id")) and not turn.get("quoted_text") and turn[
                "reply_to_id"
            ] not in {r.m for r in before.refs}
            out, error, start = None, None, time.perf_counter()
            if stage == "human":
                # The adapter never passes the human stage: the owner has the chat; stay silent.
                reply, shown, options, handover, action, resolved = None, [], [], False, None, None
            else:
                inp = DialogueInput(
                    text=turn["text"],
                    stage=stage,
                    state=state.model_copy(deep=True),
                    history=tuple(history[-10:]),
                    reply_to_id=turn.get("reply_to_id"),
                    quoted_text=turn.get("quoted_text"),
                    is_forwarded=bool(turn.get("is_forwarded")),
                )
                try:
                    out = await call_engine(handle_turn, inp, catalogue, interpret, planner)
                except Exception as exc:  # noqa: BLE001 — benchmark records isolated case failures
                    error = f"{type(exc).__name__}: {exc}"[:200]
                if out is None:
                    reply, shown, options, handover, action, resolved = "", [], [], False, None, None
                else:
                    reply, shown, options = out.reply, list(out.shown_product_ids), list(out.option_product_ids)
                    handover, action, resolved = out.handover, out.action, out.resolved_by
            elapsed = (time.perf_counter() - start) * 1000
            after = out.state if out is not None else state
            stage_after = out.stage if out is not None else stage

            checks = common_checks(e, reply, shown, handover, action)
            if "filters" in e:
                checks["filters"] = all(
                    filter_matches(getattr(after.filters, k, None), v, k) for k, v in e["filters"].items()
                )
            if "stage" in e:
                checks["stage"] = stage_after == e["stage"]
            if "language" in e:
                checks["language"] = after.language == e["language"]
            if "no_reply" in e:
                checks["no reply"] = (not reply) if e["no_reply"] else bool(reply)
            if "options" in e:
                checks["options"] = sorted(options) == sorted(e["options"])
            if e.get("state_unchanged"):
                keys = ("filters", "last_results", "selected", "selected_colour", "language")
                checks["state unchanged"] = all(getattr(before, k) == getattr(after, k) for k in keys)
            if "selected" in e:
                checks["selected"] = after.selected == e["selected"]
            if "resolved_by" in e:
                checks["resolved by"] = resolved == e["resolved_by"]
            if not args.live_ai and interpret.exhausted:
                checks["scripted actions"] = False
            checks["runtime"] = not error

            provider_error = None
            if out is not None and out.provider_error and not (interpret.simulated_errors or interpret.exhausted):
                provider_error = out.provider_error
            if args.live_ai and getattr(interpret, "errors", 0) and not provider_error:
                provider_error = "interpreter"
            if args.live_ai and planner is not None and planner.errors and not provider_error:
                provider_error = "planner"
            draft_used, draft_problems = draft_fields(out)
            budgets = [b for b in (before.filters.budget, after.filters.budget) if b]
            hard = hard_failures(
                reply, shown=shown, options=options, facts=facts, action=action, filters=after.filters,
                budgets=budgets, known_ids=known, unknown_quote=unknown_quote, handover=handover,
                stage_after=stage_after, silent_stage=stage_before == "human",
            )
            row.update(
                {
                    "unsupported": False,
                    "input_stage": stage_before,
                    "onboarding": scenario.get("stage", "idle") != "assistant",
                    "passed": all(checks.values()) and not any(hard.values()),
                    "failures": [k for k, v in checks.items() if not v] + [k for k, v in hard.items() if v],
                    "intent_passed": checks.get("intent", False),
                    "filter_passed": checks.get("filters", False),
                    "products_passed": checks.get("products", False),
                    "clarify_passed": checks.get("clarification", False),
                    "language_passed": checks.get("reply language", False),
                    "action": action,
                    "resolved_by": resolved,
                    "model_calls": interpret.calls + (planner.calls if planner is not None else 0),
                    "reply": reply,
                    "stage_after": stage_after,
                    "actual_products": shown,
                    "option_products": options,
                    "hard_failures": {k: v for k, v in hard.items() if v},
                    "detected_grounding_violations": hard["unbacked_price"] + hard["unbacked_title"]
                    + hard["unavailable_advertised"],
                    "provider_error": provider_error,
                    "simulated_provider_errors": interpret.simulated_errors,
                    "draft_used": draft_used,
                    "draft_problems": draft_problems,
                    "latency_ms": elapsed,
                    "error": error,
                }
            )
            rows.append(row)

            if out is not None:
                state, stage = out.state, out.stage
                if record_delivery and reply and stage == "assistant":
                    try:
                        state = record_delivery(
                            state,
                            epoch=state.epoch,
                            shown_ids=shown or options,
                            colour=state.filters.colour,
                            text_message_id=f"t{index}",
                            references=[
                                {"message_id": f"t{index}-p{img.product_id}", "product_id": img.product_id,
                                 "colour_key": img.colour_key}
                                for img in out.images
                            ],
                        )
                    except Exception as exc:  # noqa: BLE001
                        row["error"] = row["error"] or f"record_delivery {type(exc).__name__}: {exc}"[:200]
                        row["passed"] = False
                        row["failures"].append("runtime")
            history.append(HistoryLine("customer", turn["text"][:300]))
            if reply:
                history.append(HistoryLine("assistant", reply[:300]))
    return rows


def legacy_unsupported(scenario, turn):
    """Why the version-1 engine cannot run this turn, or None."""
    if scenario.get("stage", "idle") != "assistant":
        return "onboarding stage"
    if "intent" not in turn:
        return "no legacy intent"
    for k in NEW_ONLY_INPUTS:
        if turn.get(k) and not (k == "reply_to_id" and scenario.get("context")):
            return k
    for k in NEW_ONLY_EXPECT:
        if k in turn["expect"]:
            return f"expects {k}"
    return None


async def run_legacy(engine, data, args):
    from app.whatsapp_types import Filters

    models = make_models(data["inventory"])
    facts = inventory_facts(data["inventory"])
    original = engine.extract_intent

    async def extract(text, context):
        try:
            intent = (
                await original(text, context)
                if args.live_ai
                else engine.SearchIntent.model_validate(TURN.get()["intent"])
            )
        except Exception as exc:
            # Offline, a fixture intent outside the v1 schema (details, clarify...) is a schema gap,
            # not a provider failure; only live calls count as provider errors.
            OBS.get()["provider_error" if args.live_ai else "schema_error"] = type(exc).__name__
            raise
        OBS.get()["kind"] = intent.kind
        return intent

    async def catalogue(_db, intent):
        return matching(models, intent.model_dump())

    async def products(_db, ids):
        return [m for m in models if m.id in ids and not m.archived_at]

    engine.extract_intent = extract
    if hasattr(engine, "find_catalogue"):
        engine.find_catalogue = catalogue
    if hasattr(engine, "find_products"):
        engine.find_products = products
    rows = []
    for scenario in data["conversations"]:
        context = dict(scenario.get("context", {}))
        te = (scenario.get("state") or {}).get("language") == "te"
        for index, turn in enumerate(scenario["turns"], 1):
            if args.max_turns and len(rows) >= args.max_turns:
                break
            e = turn["expect"]
            row = base_row(scenario, index, turn)
            row["onboarding"] = scenario.get("stage", "idle") != "assistant"
            reason = legacy_unsupported(scenario, turn)
            if reason:
                row.update(
                    {
                        "unsupported": reason, "passed": False, "failures": [f"unsupported ({reason})"],
                        "intent_passed": False, "filter_passed": False, "products_passed": False,
                        "clarify_passed": False, "language_passed": False, "action": None, "resolved_by": None,
                        "reply": None, "actual_products": [], "option_products": [], "hard_failures": {},
                        "detected_grounding_violations": 0, "provider_error": None,
                        "simulated_provider_errors": 0, "latency_ms": None, "error": None,
                    }
                )
                rows.append(row)
                continue
            observed = {}
            TURN.set(turn)
            OBS.set(observed)
            start, error = time.perf_counter(), None
            try:
                reply, context, _images, handover = await engine.shopping_reply(
                    FakeDB(models), turn["text"], context, turn.get("te", te)
                )
            except Exception as exc:  # noqa: BLE001 — benchmark records isolated case failures
                error, reply, handover = type(exc).__name__, "", False
            elapsed = (time.perf_counter() - start) * 1000
            actual = sorted(
                {m.id for m in models if m.title_en.lower() in reply.lower()}
                | set(context.get("product_ids", []))
            )
            kind = observed.get("kind")
            checks = common_checks(e, reply, actual, handover, kind)
            if "filters" in e:
                checks["filters"] = all(
                    legacy_filter(context, k, v) for k, v in e["filters"].items()
                )
            checks["runtime"] = not error
            try:
                filters = Filters(**{k: context.get(k) for k in ("size", "colour", "budget", "audience") if context.get(k)})
            except Exception:  # noqa: BLE001
                filters = None
            hard = hard_failures(
                reply, shown=actual, options=[], facts=facts, action=kind, filters=filters,
                budgets=[context.get("budget")] if context.get("budget") else [],
            )
            row.update(
                {
                    "unsupported": False,
                    "passed": all(checks.values()) and not any(hard.values()),
                    "failures": [k for k, v in checks.items() if not v] + [k for k, v in hard.items() if v],
                    "intent_passed": checks.get("intent", False),
                    "filter_passed": checks.get("filters", False),
                    "products_passed": checks.get("products", False),
                    "clarify_passed": checks.get("clarification", False),
                    "language_passed": checks.get("reply language", False),
                    "action": kind,
                    "resolved_by": "model" if kind else None,
                    "reply": reply,
                    "actual_products": actual,
                    "option_products": [],
                    "hard_failures": {k: v for k, v in hard.items() if v},
                    "detected_grounding_violations": hard["unbacked_price"] + hard["unavailable_advertised"],
                    "provider_error": observed.get("provider_error"),
                    "simulated_provider_errors": 0,
                    "latency_ms": elapsed,
                    "error": error,
                }
            )
            rows.append(row)
    return rows


def legacy_filter(context, key, expected):
    if key == "category":
        query = (context.get("query") or "").lower()
        if expected is None:
            return True
        stem = expected.lower().rstrip("s")
        return stem in query
    if key == "fabric":
        return expected is None or expected.lower() in (context.get("query") or "").lower()
    return filter_matches(context.get(key), expected, key)


# ============================================================================================
# Gold set: outcome expectations only (engine-agnostic; live AI or AI off)
# ============================================================================================

GOLD_LANGUAGES = ("en", "te", "tenglish")
GOLD_PERSONAS = ("low_literacy_tenglish", "telugu_script", "educated_english", "elderly")
GOLD_STAGES = ("idle", "language", "choice", "assistant", "human")
GOLD_EXPECT_KEYS = frozenset({
    "stage", "handover", "language", "reply_language", "no_reply",
    "products", "products_any", "products_allowed", "max_products",
    "must_contain_any", "must_contain_all", "must_not_contain",
    "allow_unclear", "allowed_amounts",
})
GOLD_TURN_KEYS = frozenset({"text", "expect", "is_forwarded", "quoted_text"})
# The assistant/owner menu and the language menu, in any language and dash style.
MENU = re.compile(
    r"(?:^|\n)\s*[12]\s*[—–-]+\s*(?:shopping assistant|assistant|shop owner|owner|షాపింగ్ అసిస్టెంట్|షాప్ ఓనర్)",
    re.IGNORECASE,
)
LANGUAGE_MENU = re.compile(r"(?:^|\n)\s*[123]\s*[—–-]+\s*(?:తెలుగు|english|tenglish)", re.IGNORECASE)
UNCLEAR = re.compile(
    r"did\s*n[o']?t understand|don'?t understand|not able to understand|అర్థం కాలేదు|"
    r"ar?[dt]h?am\s*ka+le?du",
    re.IGNORECASE,
)
GOLD_TENGLISH_EXTRA = re.compile(
    r"\b(sare|undi|unnai|unnayi|kada|enti|entha|chupistanu|pampistanu|pampanu|ivvandi|cheyandi|"
    r"teesukondi|teesukuntara|ayindi|baagundi|choodandi|okkate|rendu|daggara|ledhu|kaavali|"
    r"cheptaru|cheppandi|chestanu|chestaru|ivvagalanu|cheyyochu|mee|meeku|naaku)\b",
    re.IGNORECASE,
)


def load_fixture(path):
    """Fixture JSON with a gold file's "inventory_ref" resolved (relative to the file)."""
    path = Path(path)
    data = json.loads(path.read_text())
    if "inventory" not in data and data.get("inventory_ref"):
        ref = (path.parent / data["inventory_ref"]).resolve()
        data["inventory"] = json.loads(ref.read_text())["inventory"]
    return data


def is_gold(data):
    return "gold_version" in data


def _stages(value):
    return [value] if isinstance(value, str) else list(value or [])


def gold_language_ok(reply, lang):
    reply = reply or ""
    if not reply.strip():
        return False
    telugu = bool(TELUGU.search(reply))
    if lang == "te":
        return telugu
    if telugu:
        return False
    if lang == "tenglish":
        return bool(TENGLISH_MARKERS.search(reply) or GOLD_TENGLISH_EXTRA.search(reply))
    return True


def grade_gold_turn(e, *, reply, stage_after, language_after, shown, options, handover, prev_reply=None):
    """Outcome checks for one gold turn: {check name: passed}. Engine-agnostic, no exact wording."""
    reply = reply or ""
    low = reply.casefold()
    displayed = set(shown) | set(options)
    checks = {}
    if e.get("stage") is not None:
        checks["stage"] = stage_after in _stages(e["stage"])
    if "handover" not in e or e["handover"] is not None:
        checks["handover"] = bool(handover) == bool(e.get("handover", False))
    if e.get("language") is not None:
        checks["language"] = language_after == e["language"]
    if "no_reply" in e:
        checks["no reply"] = (not reply.strip()) if e["no_reply"] else bool(reply.strip())
    elif e.get("stage") != "human" or e.get("handover"):
        checks["replied"] = bool(reply.strip())
    if e.get("reply_language"):
        checks["reply language"] = gold_language_ok(reply, e["reply_language"])
    if "products" in e:
        checks["products"] = displayed == set(e["products"])
    if e.get("products_any"):
        checks["products any"] = bool(displayed & set(e["products_any"]))
    if "products_allowed" in e:
        checks["products allowed"] = displayed <= set(e["products_allowed"])
    if e.get("max_products") is not None:
        checks["max products"] = len(displayed) <= int(e["max_products"])
    if e.get("must_contain_any"):
        checks["contains any"] = any(w.casefold() in low for w in e["must_contain_any"])
    if e.get("must_contain_all"):
        checks["contains all"] = all(w.casefold() in low for w in e["must_contain_all"])
    if e.get("must_not_contain"):
        checks["must not contain"] = not any(w.casefold() in low for w in e["must_not_contain"])
    if not e.get("allow_unclear"):
        checks["understood"] = not UNCLEAR.search(reply)
    stages = _stages(e.get("stage"))
    menu, lang_menu = bool(MENU.search(reply)), bool(LANGUAGE_MENU.search(reply))
    loop = (menu and bool(MENU.search(prev_reply or ""))) or (lang_menu and bool(LANGUAGE_MENU.search(prev_reply or ""))
                                                             and "language" not in stages)
    if stages:
        loop = loop or (menu and "choice" not in stages) or (lang_menu and "language" not in stages)
    checks["no menu loop"] = not loop
    return checks


async def run_gold(engine, data, args, interpret=None):
    """Run the gold conversations through `engine.handle_turn` with the live (or AI-off)
    interpreter, grading outcomes only. `interpret` may be injected (tests)."""
    from app.whatsapp_catalogue import FixtureCatalogue
    from app.whatsapp_types import DialogueInput, DialogueState, HistoryLine

    handle_turn = engine.handle_turn
    record_delivery = getattr(engine, "record_delivery", None)
    interpret = interpret or LiveInterpreter()
    planner = getattr(args, "planner", None)
    facts = inventory_facts(data["inventory"])
    catalogue = FixtureCatalogue(copy.deepcopy(data["inventory"]))
    rows = []
    for scenario in data["conversations"]:
        stage = scenario.get("stage", "idle")
        state = DialogueState.model_validate(scenario.get("state", {}))
        history, prev_reply, prev_text = [], None, None
        for index, turn in enumerate(scenario["turns"], 1):
            if args.max_turns and len(rows) >= args.max_turns:
                break
            e = turn["expect"]
            interpret.load(None)
            if planner is not None:
                planner.reset()
            before, stage_before = state.model_copy(deep=True), stage
            out, error, start = None, None, time.perf_counter()
            if stage == "human":
                reply, shown, options, handover, action, resolved = None, [], [], False, None, None
            else:
                inp = DialogueInput(
                    text=turn["text"],
                    stage=stage,
                    state=state.model_copy(deep=True),
                    history=tuple(history[-10:]),
                    quoted_text=turn.get("quoted_text"),
                    is_forwarded=bool(turn.get("is_forwarded")),
                )
                try:
                    out = await call_engine(handle_turn, inp, catalogue, interpret, planner)
                except Exception as exc:  # noqa: BLE001 — benchmark records isolated case failures
                    error = f"{type(exc).__name__}: {exc}"[:200]
                if out is None:
                    reply, shown, options, handover, action, resolved = "", [], [], False, None, None
                else:
                    reply, shown, options = out.reply, list(out.shown_product_ids), list(out.option_product_ids)
                    handover, action, resolved = out.handover, out.action, out.resolved_by
            elapsed = (time.perf_counter() - start) * 1000
            after = out.state if out is not None else state
            stage_after = out.stage if out is not None else stage

            checks = grade_gold_turn(
                e, reply=reply, stage_after=stage_after, language_after=after.language, shown=shown,
                options=options, handover=handover, prev_reply=prev_reply,
            )
            checks["runtime"] = not error
            provider_error = out.provider_error if out is not None else None
            if not provider_error and (getattr(interpret, "errors", 0) or (planner is not None and planner.errors)):
                provider_error = "ai-off" if AI_OFF else "interpreter/planner"
            budgets = [b for b in (before.filters.budget, after.filters.budget) if b] + list(e.get("allowed_amounts", []))
            hard = hard_failures(
                reply, shown=shown, options=options, facts=facts, action=action, filters=after.filters,
                # Gold customers name products in free text (no quoted references), so the
                # unknown-reference check (meant for reply-to/quotes) does not apply here.
                budgets=budgets, known_ids=None, handover=handover, stage_after=stage_after,
                silent_stage=stage_before == "human",
            )
            draft_used, draft_problems = draft_fields(out)
            product_keys = ("products", "products_any", "products_allowed", "max_products")
            product_checks = [checks[k] for k in ("products", "products any", "products allowed", "max products")
                              if k in checks]
            rows.append({
                "scenario": scenario["id"],
                "turn": index,
                "language": scenario.get("language") or scenario_language(scenario),
                "persona": scenario.get("persona"),
                "text": turn["text"],
                "prev_text": prev_text,
                "gate": True,
                "reference_expected": False,
                "language_expected": "reply_language" in e,
                "clarify_expected": False,
                "filter_expected": False,
                "context_expected": False,
                "intent_expected": False,
                "products_expected": any(k in e for k in product_keys),
                "expected_products": e.get("products", e.get("products_any")),
                "unsupported": False,
                "input_stage": stage_before,
                "stage_after": stage_after,
                "onboarding": stage_before in ("idle", "language", "choice"),
                "passed": all(checks.values()) and not any(hard.values()),
                "failures": [k for k, v in checks.items() if not v] + [k for k, v in hard.items() if v],
                "intent_passed": False,
                "filter_passed": False,
                "products_passed": all(product_checks) if product_checks else False,
                "clarify_passed": False,
                "language_passed": checks.get("reply language", False),
                "action": action,
                "resolved_by": resolved,
                "model_calls": getattr(interpret, "calls", 0) + (planner.calls if planner is not None else 0),
                "reply": reply,
                "actual_products": shown,
                "option_products": options,
                "hard_failures": {k: v for k, v in hard.items() if v},
                "detected_grounding_violations": hard["unbacked_price"] + hard["unbacked_title"]
                + hard["unavailable_advertised"],
                "provider_error": provider_error,
                "simulated_provider_errors": 0,
                "draft_used": draft_used,
                "draft_problems": draft_problems,
                "latency_ms": elapsed,
                "error": error,
            })
            row = rows[-1]

            if out is not None:
                state, stage = out.state, out.stage
                if record_delivery and reply and stage == "assistant":
                    try:
                        state = record_delivery(
                            state,
                            epoch=state.epoch,
                            shown_ids=shown or options,
                            colour=state.filters.colour,
                            text_message_id=f"t{index}",
                            references=[
                                {"message_id": f"t{index}-p{img.product_id}", "product_id": img.product_id,
                                 "colour_key": img.colour_key}
                                for img in out.images
                            ],
                        )
                    except Exception as exc:  # noqa: BLE001
                        row["error"] = row["error"] or f"record_delivery {type(exc).__name__}: {exc}"[:200]
                        row["passed"] = False
                        row["failures"].append("runtime")
            history.append(HistoryLine("customer", turn["text"][:300]))
            if reply:
                history.append(HistoryLine("assistant", reply[:300]))
            prev_reply, prev_text = reply, turn["text"]
    return rows


# ============================================================================================
# Metrics, report, CLI
# ============================================================================================


def ratio(rows, passed_key, expected_key):
    applicable = [r for r in rows if r[expected_key]]
    return f"{sum(bool(r[passed_key]) for r in applicable)}/{len(applicable)}"


def summarize(rows, guards):
    latency = sorted(r["latency_ms"] for r in rows if r["latency_ms"] is not None)
    for r in rows:
        r["all_turns"] = True
    hard = dict.fromkeys(HARD_KEYS, 0)
    for r in rows:
        for k, v in r["hard_failures"].items():
            hard[k] += v
    ran = [r for r in rows if not r["unsupported"]]
    by_rule = sum(1 for r in ran if r["resolved_by"] == "rule")
    gated = [r for r in rows if r["gate"]]
    return {
        "conversations": len({r["scenario"] for r in rows}),
        "turns": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "deterministic_passed": f"{sum(r['passed'] for r in gated)}/{len(gated)}",
        "unsupported": sum(bool(r["unsupported"]) for r in rows),
        "intent_passed": ratio(rows, "intent_passed", "intent_expected"),
        "filter_passed": ratio(rows, "filter_passed", "filter_expected"),
        "context_passed": ratio(rows, "filter_passed", "context_expected"),
        "adapter_guards_passed": guards,
        "products_passed": ratio(rows, "products_passed", "products_expected"),
        "clarify_passed": ratio(rows, "clarify_passed", "clarify_expected"),
        "onboarding_passed": ratio(rows, "passed", "onboarding"),
        "reference_passed": ratio(rows, "passed", "reference_expected"),
        "language_adherence": ratio(rows, "language_passed", "language_expected"),
        "rule_resolved_share": f"{by_rule}/{len(ran)} ({round(100 * by_rule / len(ran)) if ran else 0}%)",
        "detected_grounding_violations": sum(r["detected_grounding_violations"] for r in rows),
        "hard_failures": sum(hard.values()),
        "hard_failure_breakdown": hard,
        "provider_errors": sum(bool(r["provider_error"]) for r in rows),
        "simulated_provider_errors": sum(r["simulated_provider_errors"] for r in rows),
        "errors": sum(bool(r["error"]) for r in rows),
        "latency_p50_ms": round(statistics.median(latency), 2) if latency else 0,
        "latency_p95_ms": round(latency[int((len(latency) - 1) * 0.95)], 2) if latency else 0,
        **conversation_metrics(rows),
        **draft_metrics(rows),
    }


def _rate(passed, total):
    return f"{passed}/{total} ({round(100 * passed / total) if total else 0}%)"


def _group_rates(rows, key):
    groups = {}
    for r in rows:
        value = r.get(key)
        if value:
            groups.setdefault(value, []).append(bool(r["passed"]))
    return {k: _rate(sum(v), len(v)) for k, v in sorted(groups.items())}


def conversation_metrics(rows):
    convs = {}
    for r in rows:
        convs.setdefault(r["scenario"], []).append(bool(r["passed"]))
    out = {
        "conversations_passed": _rate(sum(all(v) for v in convs.values()), len(convs)),
        "pass_rate_by_language": _group_rates(rows, "language"),
    }
    if any(r.get("persona") for r in rows):
        out["pass_rate_by_persona"] = _group_rates(rows, "persona")
    return out


def draft_reason(problem):
    """Group checker problems by their kind: 'unbacked price ₹500' -> 'unbacked price'."""
    head = re.split(r"[:(₹0-9\"']", str(problem), maxsplit=1)[0]
    return re.sub(r"\s+", " ", head).strip(" -,.").lower()[:60] or "other"


def draft_metrics(rows):
    """v3 drafted replies: used / rejected by the checker, and the top rejection reasons.
    Zero for engines whose DialogueOutput has no draft_used/draft_problems (v2)."""
    used = sum(1 for r in rows if r.get("draft_used"))
    rejected = [r for r in rows if r.get("draft_problems") and not r.get("draft_used")]
    reasons = Counter(draft_reason(p) for r in rejected for p in r["draft_problems"])
    total = used + len(rejected)
    return {
        "draft_used": used,
        "draft_rejected": len(rejected),
        "draft_acceptance": _rate(used, total),
        "top_draft_rejection_reasons": dict(reasons.most_common(5)),
    }


LABELS = [
    ("Conversations", "conversations"),
    ("Turns", "turns"),
    ("Passed all target checks", "passed"),
    ("Deterministic (gated) turns passed", "deterministic_passed"),
    ("Unsupported by this engine (counted as failures)", "unsupported"),
    ("Intent / action checks passed", "intent_passed"),
    ("Expected filter checks passed", "filter_passed"),
    ("Follow-up filter/context checks passed", "context_passed"),
    ("Catalogue / SQL adapter guards passed", "adapter_guards_passed"),
    ("Product selection checks passed", "products_passed"),
    ("Clarification checks passed", "clarify_passed"),
    ("Onboarding turns passed", "onboarding_passed"),
    ("Reference turns passed", "reference_passed"),
    ("Reply-language adherence", "language_adherence"),
    ("Turns resolved by deterministic rules", "rule_resolved_share"),
    ("Detected grounding violations", "detected_grounding_violations"),
    ("Hard failures", "hard_failures"),
    ("Provider errors (separate from semantic failures)", "provider_errors"),
    ("Simulated provider errors (scripted)", "simulated_provider_errors"),
    ("Runtime errors", "errors"),
    ("Median latency (ms)", "latency_p50_ms"),
    ("95th percentile latency (ms)", "latency_p95_ms"),
    ("Conversations with every turn passed", "conversations_passed"),
    ("Drafted replies used (v3)", "draft_used"),
    ("Drafted replies rejected by the checker (v3)", "draft_rejected"),
    ("Draft acceptance (used / drafted)", "draft_acceptance"),
]


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, str):
        m = re.match(r"^(\d+)/(\d+)", value)
        if m:
            return int(m.group(1))
    return None


def delta_table(baseline, current):
    lines = [
        "",
        "## Before / after",
        "",
        f"Baseline: **{baseline['label']}** ({baseline['mode']}, corpus {baseline.get('metadata', {}).get('corpus_version', 1)}). "
        f"This run: **{current['label']}** ({current['mode']}, corpus {current['metadata'].get('corpus_version')}).",
        "",
        "| Metric | Baseline | This run | Change |",
        "|---|---:|---:|---:|",
    ]
    for label, key in LABELS:
        if key not in current["metrics"] and key not in baseline["metrics"]:
            continue
        a, b = baseline["metrics"].get(key, "—"), current["metrics"].get(key, "—")
        na, nb = _num(a), _num(b)
        change = "—" if na is None or nb is None else f"{nb - na:+g}"
        lines.append(f"| {label} | {a} | {b} | {change} |")
    before = {(r["scenario"], r["turn"]): r["passed"] for r in baseline.get("turns", [])}
    fixed, regressed = [], []
    for r in current["turns"]:
        key = (r["scenario"], r["turn"])
        if key not in before:
            continue
        if r["passed"] and not before[key]:
            fixed.append(f"{key[0]} / {key[1]}")
        elif before[key] and not r["passed"]:
            regressed.append(f"{key[0]} / {key[1]}")
    lines += [
        "",
        f"Turns fixed: {len(fixed)}. Turns regressed: {len(regressed)}.",
        "",
    ]
    if regressed:
        lines += ["Regressed turns: " + ", ".join(regressed), ""]
    return "\n".join(lines)


def _cell(value):
    return str(value).replace("|", "\\|").replace("\n", " ")[:160]


def report(result, baseline=None):
    m = result["metrics"]
    kind = result["metadata"]["engine_kind"]
    lines = [
        "# WhatsApp conversation benchmark",
        "",
        "Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.",
        "",
        f"Engine: **{result['label']}** ({kind}). Mode: **{result['mode']}**.",
        "",
        (
            "The configured cloud AI interpreted synthetic text. Product results came from fixed synthetic inventory."
            if result["mode"] == "live-ai"
            else "AI off: every model/planner call failed on purpose, measuring what customers get in an outage."
            if result["mode"] == "ai-off"
            else (
                "Scripted actions stand in for the model. Offline mode measures rules, state, search, references and rendering; it does not measure AI intent quality."
                if kind == "dialogue"
                else "Fixture intents are injected. Offline mode measures schema support, search, context and rendering; it does not measure actual AI intent quality."
            )
        ),
        "",
        *(
            ["Fixture: **gold set** (outcome expectations only: stage/handover, products shown, reply language, "
             "phrases, no menu loop, no 'didn't understand'; no scripted actions).", ""]
            if result["metadata"].get("fixture_kind") == "gold" else []
        ),
        "| Metric | Result |",
        "|---|---:|",
    ]
    lines += [f"| {label} | {m.get(key, '—')} |" for label, key in LABELS]
    for title, key in (("Pass rate by language", "pass_rate_by_language"), ("Pass rate by persona", "pass_rate_by_persona")):
        if m.get(key):
            lines += ["", f"### {title}", "", "| Group | Turns passed |", "|---|---:|",
                      *[f"| {k} | {v} |" for k, v in m[key].items()]]
    if m.get("top_draft_rejection_reasons"):
        lines += ["", "### Top draft rejection reasons", "", "| Reason | Count |", "|---|---:|",
                  *[f"| {_cell(k)} | {v} |" for k, v in m["top_draft_rejection_reasons"].items()]]
    lines += [
        "",
        "Ratios use only the turns where the check applies; `passed` uses all turns. Turns the engine cannot run (onboarding stages, quotes, forwarded or stock-change inputs for the version-1 engine) are counted as failures, not dropped. Provider errors are counted apart from semantic failures; scripted (simulated) provider errors are not provider errors.",
        "",
        "### Hard failures",
        "",
        "| Kind | Count |",
        "|---|---:|",
        *[f"| {k.replace('_', ' ')} | {v} |" for k, v in m["hard_failure_breakdown"].items()],
        "",
        "Hard failures: a ₹ amount or catalogue title not backed by the shown/option products (customer budgets are allowed), a shown search result over budget or outside the requested filters, an unavailable product advertised, a reply after a handover, a product resolved from an unknown or foreign reference, or a fabric stated that no shown product records.",
    ]
    if baseline:
        lines.append(delta_table(baseline, result))
    lines += [
        "",
        "## Run metadata",
        "",
        "| Field | Value |",
        "|---|---|",
        *[f"| {key.replace('_', ' ')} | {value} |" for key, value in result.get("metadata", {}).items()],
        "",
        "## Turns",
        "",
        "| Scenario / turn | Result | Failed checks |",
        "|---|---|---|",
    ]
    lines += [
        f"| {r['scenario']} / {r['turn']} | {'Pass' if r['passed'] else 'Fail'} | {_cell(', '.join(r['failures']) or '—')} |"
        for r in result["turns"]
    ]
    lines += [
        "",
        "## Scope and limitations",
        "",
        "The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata, which must not be assumed to be a shirt. Some turns patch the inventory mid-conversation (for example, a sell-out after a recommendation).",
        "",
        "Version-2 products are graded by the dialogue's `shown_product_ids`; version-1 products by titles in the reply. The catalogue guard checks that every filter reaches `SqlCatalogue.build_search_query` and that `FixtureCatalogue` returns the expected products; it is not an integration database test. The legacy fake database reproduces the old engine's SQL only.",
        "",
        "The grounding checker recognises fixture titles, rupee amounts and common fabric words; zero detected violations does not prove that no free-form claim is wrong. Reply language is checked by script (Telugu script for te; none for en/tenglish, plus a Tenglish marker word); tone still needs human review. This does not prove WhatsApp delivery, transport replay protection, owner takeover during a slow model call, image/voice handling or concurrency. No production settings are changed.",
        "",
    ]
    return "\n".join(lines)


async def run_benchmark(fixtures=DEFAULT_FIXTURES, *, engine_file=None, live_ai=False, ai_off=False,
                        engine_version=None, max_turns=0, label="current engine", engine=None):
    """One benchmark run. `ai_off` implies live mode with every AI call failing. Gold fixtures
    are live-only (no scripted actions): offline mode raises SystemExit."""
    global AI_OFF
    live_ai = live_ai or ai_off
    data = load_fixture(fixtures)
    gold = is_gold(data)
    if gold and not live_ai:
        raise SystemExit(
            "The gold set grades outcomes and has no scripted actions, so it cannot run offline. "
            "Use --live-ai (configured AI) or --ai-off (outage path, no AI calls)."
        )
    guards = await adapter_self_check(make_models(data["inventory"]))
    guards += await catalogue_self_check(data["inventory"])
    previous_ai_off, AI_OFF = AI_OFF, bool(ai_off or AI_OFF)
    planner = PlannerCounter(live=live_ai and not AI_OFF)
    args = argparse.Namespace(live_ai=live_ai, max_turns=max_turns, planner=planner)
    try:
        with pinned_settings(engine_version=engine_version, shop=data.get("shop") if gold else None,
                             ai_off=AI_OFF), patched_planner(planner):
            engine = engine or load_engine(engine_file)
            kind = engine_kind(engine)
            if gold and kind != "dialogue":
                raise SystemExit("The gold set needs a dialogue engine (handle_turn); the legacy engine cannot run it.")
            if gold:
                rows = await run_gold(engine, data, args)
            else:
                rows = await (run_dialogue if kind == "dialogue" else run_legacy)(engine, data, args)
            ai_off_run = AI_OFF
    finally:
        AI_OFF = previous_ai_off
    model = None
    if live_ai and not ai_off_run:
        from app.config import get_settings

        settings = get_settings()
        model = f"{settings.ai_model} (primary: {getattr(settings, 'ai_primary', 'groq')})"
    if ai_off_run:
        mode = "ai-off"
    elif live_ai:
        mode = "live-ai"
    else:
        mode = "offline-scripted-actions" if kind == "dialogue" else "offline-fixture-intent"
    return {
        "mode": mode,
        "metadata": {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "fixture_kind": "gold" if gold else "corpus",
            "corpus_version": data.get("corpus_version", 1),
            "gold_version": data.get("gold_version"),
            "fixture_sha256": hashlib.sha256(Path(fixtures).read_bytes()).hexdigest(),
            "engine_kind": kind,
            "engine": engine_file or getattr(engine, "__name__", "engine"),
            "engine_version": engine_version or "default (settings)",
            "model": model or ("none (AI off)" if ai_off_run else
                               "none (scripted actions)" if kind == "dialogue" else "none (fixture intents)"),
            "interpreter_max_completion_tokens": (1024 if kind == "dialogue" else 400) if live_ai else None,
        },
        "label": label,
        "metrics": summarize(rows, guards),
        "turns": rows,
    }


async def run(args):
    data = load_fixture(args.fixtures)
    if args.self_check_only:
        legacy = await adapter_self_check(make_models(data["inventory"]))
        dialogue = await catalogue_self_check(data["inventory"])
        print(json.dumps({"adapter_guard_checks_passed": legacy, "catalogue_guard_checks_passed": dialogue}))
        return
    result = await run_benchmark(
        args.fixtures, engine_file=args.engine_file, live_ai=args.live_ai, ai_off=args.ai_off,
        engine_version=args.engine_version, max_turns=args.max_turns, label=args.label,
    )
    if args.compare_results:
        result["comparison"] = json.loads(Path(args.compare_results).read_text())
    baseline = json.loads(Path(args.baseline_results).read_text()) if args.baseline_results else None
    if baseline:
        result["baseline"] = {"label": baseline["label"], "mode": baseline["mode"], "metrics": baseline["metrics"]}
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        comparison = ""
        if args.compare_results:
            prior = result["comparison"]
            comparison = (
                "\n## Additional measured run\n\n"
                + f"Mode: **{prior['mode']}**; engine: **{prior['label']}**. This compares benchmark modes, not an implemented before/after improvement.\n\n| Metric | Additional run |\n|---|---:|\n"
                + "\n".join(
                    f"| {key.replace('_', ' ')} | {value} |" for key, value in prior["metrics"].items()
                )
                + "\n"
            )
        Path(args.report).write_text(report(result, baseline) + comparison)
    m = {k: v for k, v in result["metrics"].items()}
    print(json.dumps({"mode": result["mode"], "label": args.label, **m}, indent=2, ensure_ascii=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fixtures", default=str(DEFAULT_FIXTURES))
    p.add_argument("--engine-file", help="Saved module for a before/after baseline (dialogue or legacy)")
    p.add_argument("--live-ai", action="store_true", help="Use configured cloud AI on synthetic text; no WhatsApp")
    p.add_argument("--ai-off", action="store_true", help="Live mode where every AI call fails (outage/fallback path); "
                   "no network AI calls are made")
    p.add_argument("--engine-version", choices=["v2", "v3"], default=None,
                   help="Set settings.whatsapp_engine (and WHATSAPP_ENGINE) for this run")
    p.add_argument("--self-check-only", action="store_true", help="Run adapter/catalogue guards without calling AI")
    p.add_argument("--compare-results", help="Earlier JSON results (another mode) to include beside this run")
    p.add_argument("--baseline-results", help="Earlier JSON results to render as a before/after delta table")
    p.add_argument("--max-turns", type=int, default=0)
    p.add_argument("--label", default="current engine")
    p.add_argument("--output", default="/tmp/shop-whatsapp-benchmark.json")
    p.add_argument("--report", default=None, help="Markdown report path (nothing written when omitted)")
    parsed = p.parse_args()
    if parsed.ai_off:
        parsed.live_ai = True  # run_benchmark sets the AI_OFF global for the run
    asyncio.run(run(parsed))


if __name__ == "__main__":
    main()

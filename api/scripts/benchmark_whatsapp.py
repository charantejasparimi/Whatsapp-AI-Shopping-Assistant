"""Synthetic WhatsApp conversation benchmark. Never sends WhatsApp or reads shop data.

Offline mode injects fixture intents to exercise real filters/context/rendering.
--live-ai calls the existing cloud extractor with synthetic text, using fake stock.
"""

import argparse
import asyncio
import contextvars
import hashlib
import importlib.util
import json
import re
import statistics
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace as Obj

ROOT = Path(__file__).resolve().parents[2]
TURN = contextvars.ContextVar("benchmark_turn")
OBS = contextvars.ContextVar("benchmark_observed")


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
    """Reproduce current engine's compiled SQL filters over synthetic records only."""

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


def filter_matches(actual, expected):
    if expected is None:
        return actual is None
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        return (
            isinstance(actual, (int, float, Decimal))
            and abs(float(actual) - float(expected)) < 0.000001
        )
    return str(actual).casefold() == str(expected).casefold()


def load_engine(path):
    if not path:
        from app import whatsapp_agent

        return whatsapp_agent
    spec = importlib.util.spec_from_file_location("whatsapp_benchmark_engine", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def report(result):
    m = result["metrics"]
    lines = [
        "# WhatsApp conversation benchmark",
        "",
        "Synthetic conversations only: no WhatsApp connection or sends, shop database access, real customer data, storage requests or product-photo downloads.",
        "",
        f"Engine: **{result['label']}**. Mode: **{result['mode']}**.",
        "",
        (
            "The configured cloud AI extractor processed synthetic text. Product results came from fixed synthetic inventory."
            if result["mode"] == "live-ai"
            else "Fixture intents are injected. Offline mode measures schema support, search, context and rendering; it does not measure actual AI intent quality."
        ),
        "",
        "| Metric | Result |",
        "|---|---:|",
    ]
    labels = [
        ("Conversations", "conversations"),
        ("Turns", "turns"),
        ("Passed all target checks", "passed"),
        ("Intent classification / offline schema support", "intent_passed"),
        ("Expected filter checks passed", "filter_passed"),
        ("Follow-up filter/context checks passed", "context_passed"),
        ("Synthetic SQL adapter guards passed", "adapter_guards_passed"),
        ("Product selection checks passed", "products_passed"),
        ("Clarification checks passed", "clarify_passed"),
        ("Detected grounding violations", "detected_grounding_violations"),
        ("Runtime errors", "errors"),
        ("Median latency (ms)", "latency_p50_ms"),
        ("95th percentile latency (ms)", "latency_p95_ms"),
    ]
    lines += [f"| {label} | {m[key]} |" for label, key in labels]
    lines += [
        "",
        "Intent, product-selection and all-target counts use all turns as the denominator. Filter and follow-up context ratios include only applicable turns; clarification uses only the two clarification targets. Latency measures the complete shopping-reply call, including extraction in live-AI mode.",
        "",
        "## Run metadata",
        "",
        "| Field | Value |",
        "|---|---|",
        *[
            f"| {key.replace('_', ' ')} | {value} |"
            for key, value in result.get("metadata", {}).items()
        ],
    ]
    lines += [
        "",
        "## Target checks and known gaps",
        "",
        "These fixtures describe desired behaviour, including detail references, greetings, clarification and brand reset. Failures are known gaps in the current implementation, not a claim that these features have been completed.",
        "",
        "| Scenario / turn | Result | Failed checks |",
        "|---|---|---|",
    ]
    lines += [
        f"| {r['scenario']} / {r['turn']} | {'Pass' if r['passed'] else 'Fail'} | {', '.join(r['failures']) or '—'} |"
        for r in result["turns"]
    ]
    lines += [
        "",
        "## Scope and limitations",
        "",
        "The inventory contains eight synthetic products: an available Adidas hoodie, formal shirt, raincoat, sweater with unknown price/fabric, and jersey; an out-of-stock pair of jeans; an archived shirt; and an Adidas item with missing category/audience metadata. It must not be assumed to be a shirt. Exact titles identify displayed products. Numeric rupee prices must match displayed products. Zero quantity and archived products must not be advertised as available.",
        "",
        "The fake database reproduces the current SQL filters and result ordering; it is not an integration database test. Future engine SQL changes must update the adapter or use injected catalogue functions before results are trusted. Intent accuracy in offline mode is not AI accuracy. Live-AI results depend on the configured model and can vary.",
        "",
        "The grounding checker recognizes known fixture titles and rupee prices; zero detected violations does not prove the absence of every possible free-form hallucinated claim. Language-choice onboarding and Telugu/Tenglish output tone need manual evaluation and are not graded here. This does not prove WhatsApp delivery, history sync, transport replay protection, menu/session transitions, owner takeover cancellation, image/voice handling or concurrency. Test those separately. No production settings are changed.",
        "",
    ]
    return "\n".join(lines)


async def run(args):
    data = json.loads(Path(args.fixtures).read_text())
    models = make_models(data["inventory"])
    guards = await adapter_self_check(models)
    if args.self_check_only:
        print(json.dumps({"adapter_guard_checks_passed": guards}))
        return
    engine = load_engine(args.engine_file)
    original = engine.extract_intent

    async def extract(text, context):
        intent = (
            await original(text, context)
            if args.live_ai
            else engine.SearchIntent.model_validate(TURN.get()["intent"])
        )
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
        for index, turn in enumerate(scenario["turns"], 1):
            if args.max_turns and len(rows) >= args.max_turns:
                break
            expected, observed = turn["expect"], {}
            TURN.set(turn)
            OBS.set(observed)
            start, error = time.perf_counter(), None
            try:
                reply, context, _images, handover = await engine.shopping_reply(
                    FakeDB(models), turn["text"], context, turn.get("te", False)
                )
            except Exception as exc:  # noqa: BLE001 — benchmark records isolated case failures
                error, reply, handover = type(exc).__name__, "", False
            elapsed = (time.perf_counter() - start) * 1000
            actual = sorted(
                {m.id for m in models if m.title_en.lower() in reply.lower()}
                | set(context.get("product_ids", []))
            )
            checks = {
                "intent": observed.get("kind") == expected["kind"],
                "filters": all(
                    filter_matches(context.get(k), v)
                    for k, v in expected.get("filters", {}).items()
                ),
                "products": actual == sorted(expected.get("products", [])),
                "facts": all(
                    w.lower() in reply.lower() for w in expected.get("contains", [])
                )
                and not any(
                    w.lower() in reply.lower() for w in expected.get("not_contains", [])
                ),
                "clarification": not expected.get("clarify")
                or (
                    not actual
                    and bool(
                        re.search(
                            r"\?|clarif|which|what|చెప్ప|ఏది|ఏం|ఎలాంటి", reply, re.IGNORECASE
                        )
                    )
                ),
                "handover": handover == expected.get("handover", False),
                "runtime": not error,
            }
            invalid = [
                i
                for i in actual
                if not any(
                    m.id == i
                    and not m.archived_at
                    and any(s.qty > 0 for c in m.colours for s in c.sizes)
                    for m in models
                )
            ]
            prices = {
                float(m.price) for m in models if m.id in actual and m.price is not None
            }
            invalid += [
                "unbacked_price"
                for amount in re.findall(r"₹\s*([0-9,]+(?:\.[0-9]+)?)", reply)
                if float(amount.replace(",", "")) not in prices
            ]
            checks["stock grounding"] = not invalid
            rows.append(
                {
                    "scenario": scenario["id"],
                    "turn": index,
                    "passed": all(checks.values()),
                    "failures": [k for k, v in checks.items() if not v],
                    "intent_passed": checks["intent"],
                    "filter_passed": checks["filters"],
                    "products_passed": checks["products"],
                    "clarify_expected": bool(expected.get("clarify")),
                    "filter_expected": bool(expected.get("filters")),
                    "context_expected": index > 1 and bool(expected.get("filters")),
                    "clarify_passed": checks["clarification"],
                    "actual_products": actual,
                    "expected_products": expected.get("products", []),
                    "detected_grounding_violations": len(invalid),
                    "latency_ms": elapsed,
                    "error": error,
                }
            )
    latency = sorted(r["latency_ms"] for r in rows)
    m = {
        "conversations": len({r["scenario"] for r in rows}),
        "turns": len(rows),
        "passed": sum(r["passed"] for r in rows),
        "intent_passed": sum(r["intent_passed"] for r in rows),
        "filter_passed": f"{sum(r['filter_passed'] for r in rows if r['filter_expected'])}/{sum(r['filter_expected'] for r in rows)}",
        "context_passed": f"{sum(r['filter_passed'] for r in rows if r['context_expected'])}/{sum(r['context_expected'] for r in rows)}",
        "adapter_guards_passed": guards,
        "products_passed": sum(r["products_passed"] for r in rows),
        "clarify_passed": f"{sum(r['clarify_passed'] for r in rows if r['clarify_expected'])}/{sum(r['clarify_expected'] for r in rows)}",
        "detected_grounding_violations": sum(
            r["detected_grounding_violations"] for r in rows
        ),
        "errors": sum(bool(r["error"]) for r in rows),
        "latency_p50_ms": round(statistics.median(latency), 2) if latency else 0,
        "latency_p95_ms": round(latency[int((len(latency) - 1) * 0.95)], 2)
        if latency
        else 0,
    }
    result = {
        "mode": "live-ai" if args.live_ai else "offline-fixture-intent",
        "metadata": {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "fixture_sha256": hashlib.sha256(
                Path(args.fixtures).read_bytes()
            ).hexdigest(),
            "model": engine.get_settings().ai_model if args.live_ai else None,
            "extractor_max_completion_tokens": 400 if args.live_ai else None,
        },
        "label": args.label,
        "metrics": m,
        "turns": rows,
    }
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    if args.compare_results:
        result["comparison"] = json.loads(Path(args.compare_results).read_text())
    Path(args.output).write_text(json.dumps(result, indent=2) + "\n")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        comparison = ""
        if args.compare_results:
            prior = json.loads(Path(args.compare_results).read_text())
            comparison = (
                "\n## Additional measured run\n\n"
                + f"Mode: **{prior['mode']}**; engine: **{prior['label']}**. This compares benchmark modes, not an implemented before/after improvement.\n\n| Metric | Additional run |\n|---|---:|\n"
                + "\n".join(
                    f"| {key.replace('_', ' ')} | {value} |"
                    for key, value in prior["metrics"].items()
                )
                + "\n"
            )
        Path(args.report).write_text(report(result) + comparison)
    print(json.dumps({"mode": result["mode"], "label": args.label, **m}, indent=2))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--fixtures",
        default=str(ROOT / "api/tests/fixtures/whatsapp_conversations.json"),
    )
    p.add_argument("--engine-file", help="Saved module for a before/after baseline")
    p.add_argument(
        "--live-ai",
        action="store_true",
        help="Use configured cloud AI on synthetic text; no WhatsApp",
    )
    p.add_argument(
        "--self-check-only",
        action="store_true",
        help="Run adapter guards without calling AI",
    )
    p.add_argument(
        "--compare-results", help="Earlier JSON results to include beside this run"
    )
    p.add_argument("--max-turns", type=int, default=0)
    p.add_argument("--label", default="current engine")
    p.add_argument("--output", default="/tmp/shop-whatsapp-benchmark.json")
    p.add_argument(
        "--report", default=str(ROOT / "docs/whatsapp-agent/benchmark-report.md")
    )
    asyncio.run(run(p.parse_args()))


if __name__ == "__main__":
    main()

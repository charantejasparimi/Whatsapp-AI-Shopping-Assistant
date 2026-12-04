"""Release gate: the offline benchmark on the synthetic corpus, run in-process.

Scripted actions stand in for the model, so no AI key, network, WhatsApp or database is used.
"""

import asyncio
import importlib.util

import pytest

from scripts.benchmark_whatsapp import DEFAULT_FIXTURES, run_benchmark

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("app.whatsapp_dialogue") is None,
    reason="app/whatsapp_dialogue.py (version-2 dialogue) is not built yet; the gate runs once it exists",
)


@pytest.fixture(scope="module")
def result():
    # Scripted interpreter actions drive the v2 path only; v3 is measured live (--live-ai / --ai-off).
    return asyncio.run(run_benchmark(DEFAULT_FIXTURES, label="pytest offline gate", engine_version="v2"))


def test_runs_the_dialogue_engine_on_corpus_2(result):
    assert result["metadata"]["engine_kind"] == "dialogue"
    assert result["metadata"]["corpus_version"] == 2
    assert result["mode"] == "offline-scripted-actions"


def test_no_hard_failures_errors_or_provider_errors(result):
    m = result["metrics"]
    assert m["hard_failures"] == 0, m["hard_failure_breakdown"]
    assert m["errors"] == 0, [(r["scenario"], r["turn"], r["error"]) for r in result["turns"] if r["error"]]
    assert m["provider_errors"] == 0


def test_all_deterministic_turns_pass(result):
    failed = [
        (r["scenario"], r["turn"], r["failures"], r["reply"])
        for r in result["turns"]
        if r["gate"] and not r["passed"]
    ]
    assert not failed, failed

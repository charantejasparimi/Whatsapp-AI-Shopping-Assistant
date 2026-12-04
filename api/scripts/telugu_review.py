"""Export ~30 Telugu / Tenglish bot replies from a benchmark JSON into a markdown sheet the
shop owner scores by hand (Naturalness 1-5, Correct 1-5, comments). Release gate: median >= 4.

    uv run python -m scripts.benchmark_whatsapp --fixtures tests/fixtures/whatsapp_gold.json \
        --live-ai --engine-version v3 --label v3-gold-live --output /tmp/v3-gold-live.json
    uv run python -m scripts.telugu_review /tmp/v3-gold-live.json
    # -> docs/whatsapp-agent/benchmarks/telugu-review-v3-gold-live.md

Selection: only te/tenglish conversations, only real answers (not the fixed language/menu
onboarding texts or empty replies), spread over conversations and actions, about half te and
half tenglish. No AI, network or database.
"""

import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "docs/whatsapp-agent/benchmarks"
LANGS = ("te", "tenglish")
# Fixed onboarding texts are owner-approved templates, not what we are reviewing.
SKIP_ACTIONS = {"language_choice", "greeting", "unsupported_media"}
SKIP_STAGES = {"language", "choice"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "run").lower()).strip("-")[:60] or "run"


def candidates(result: dict) -> list[dict]:
    out = []
    for r in result.get("turns", []):
        lang = r.get("language")
        reply = (r.get("reply") or "").strip()
        if lang not in LANGS or not reply:
            continue
        if r.get("action") in SKIP_ACTIONS or r.get("stage_after") in SKIP_STAGES:
            continue
        out.append(r)
    return out


def pick(rows: list[dict], limit: int = 30) -> list[dict]:
    """Alternate te / tenglish; within a language, one turn per conversation per round (a new
    action before a repeated one), so the sheet covers many situations."""
    per_lang: dict[str, list[dict]] = {}
    for lang in LANGS:
        scenarios: dict[str, list[dict]] = {}
        for r in rows:
            if r["language"] == lang:
                scenarios.setdefault(r["scenario"], []).append(r)
        queues = []
        for turns in scenarios.values():
            seen: set = set()
            first, later = [], []
            for t in turns:
                (later if t.get("action") in seen else first).append(t)
                seen.add(t.get("action"))
            queues.append(first + later)
        ordered = []
        while any(queues):
            for q in queues:
                if q:
                    ordered.append(q.pop(0))
        per_lang[lang] = ordered
    chosen: list[dict] = []
    i = 0
    while len(chosen) < limit and any(per_lang.values()):
        lang = LANGS[i % len(LANGS)]
        i += 1
        if per_lang[lang]:
            chosen.append(per_lang[lang].pop(0))
    order = {lang: n for n, lang in enumerate(LANGS)}
    return sorted(chosen, key=lambda r: (order[r["language"]], r["scenario"], r["turn"]))


def _cell(text) -> str:
    return str(text or "").replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def sheet(result: dict, rows: list[dict], source: str) -> str:
    label = result.get("label", "run")
    meta = result.get("metadata", {})
    lines = [
        f"# Telugu / Tenglish reply review: {label}",
        "",
        f"Source: `{source}` (mode **{result.get('mode')}**, engine version **{meta.get('engine_version', '?')}**, "
        f"generated {meta.get('generated_at_utc', '?')}). Synthetic conversations only.",
        "",
        "For each reply, score:",
        "",
        "- **Naturalness (1-5)**: would a customer in the shop say/read it this way? 5 = sounds like you, 1 = robotic or wrong script.",
        "- **Correct (1-5)**: does it answer what was asked, with right facts and no promises? 5 = fully right, 1 = wrong or misleading.",
        "- **Comments**: a better wording, if you have one.",
        "",
        "Release gate: median Naturalness and median Correct both at least 4.",
        "",
        "| # | Lang | Situation | Customer | Bot reply | Naturalness (1-5) | Correct (1-5) | Comments |",
        "|---:|---|---|---|---|:---:|:---:|---|",
    ]
    for i, r in enumerate(rows, 1):
        customer = r.get("text") or ""
        if r.get("prev_text") and (customer.strip().isdigit() or len(customer.strip()) <= 3):
            customer = f"({r['prev_text']}) → {customer}"  # "1" alone means nothing to the reviewer
        situation = f"{r['scenario']} #{r['turn']}" + (f" · {r['action']}" if r.get("action") else "")
        lines.append(
            f"| {i} | {r['language']} | {_cell(situation)} | {_cell(customer)} | {_cell(r['reply'])} |  |  |  |"
        )
    lines += [
        "",
        "## Summary (owner fills in)",
        "",
        "| | Median | Lowest |",
        "|---|---:|---:|",
        "| Naturalness |  |  |",
        "| Correct |  |  |",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("results", help="Benchmark JSON (--output of scripts.benchmark_whatsapp)")
    ap.add_argument("--label", help="Sheet label (default: the run's label)")
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--output", help="Markdown path (default docs/whatsapp-agent/benchmarks/telugu-review-<label>.md)")
    args = ap.parse_args()
    result = json.loads(Path(args.results).read_text())
    rows = pick(candidates(result), args.limit)
    if not rows:
        raise SystemExit("No Telugu/Tenglish assistant replies in this result (run the gold set first).")
    label = slug(args.label or result.get("label", "run"))
    out = Path(args.output) if args.output else OUT_DIR / f"telugu-review-{label}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(sheet(result, rows, args.results))
    counts = {lang: sum(r["language"] == lang for r in rows) for lang in LANGS}
    print(f"wrote {out} ({len(rows)} replies: {counts})")


if __name__ == "__main__":
    main()

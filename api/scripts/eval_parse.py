"""Score the WhatsApp post parser on the sample posts in tests/fixtures/whatsapp_posts.json.

    cd api && uv run python -m scripts.eval_parse

Calls Groq for real. Add the shop's own posts to the file to check them too.
"""

import asyncio
import json
import re
import sys
from pathlib import Path

from app.ai_routes import PARSE_SCHEMA, PARSE_SYSTEM, _complete, clean_draft

POSTS = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "whatsapp_posts.json"


def _sq(v) -> str:
    return re.sub(r"[\s\-_.:#/']+", "", str(v or "")).lower()


def check(field: str, want, got) -> bool:
    if field in ("brand", "fabric"):
        return _sq(want) == _sq(got)
    if field == "code":
        return (want is None and got is None) or (want is not None and got is not None and _sq(want) in _sq(got))
    if field == "colours":
        return set(want) == set(got)
    return want == got


async def main() -> int:
    posts = json.loads(POSTS.read_text())
    passed = 0
    for p in posts:
        draft = clean_draft(await _complete(PARSE_SYSTEM, p["text"], PARSE_SCHEMA, "stock_post"), p["text"])
        misses = [f"{k}: want {v!r} got {draft.get(k)!r}" for k, v in p["expect"].items() if not check(k, v, draft.get(k))]
        ok = not misses
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {p['name']}  (title: {draft['title_en']!r})")
        for m in misses:
            print(f"        {m}")
    print(f"\n{passed}/{len(posts)} posts parsed correctly")
    return 0 if passed == len(posts) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))

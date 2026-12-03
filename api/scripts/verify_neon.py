"""End-to-end check of each backing service (Neon, Groq) through the running API.

Start the API first (`npm run dev:api` from the repo root), then run `npm run verify`.
Prints PASS/FAIL per service and exits non-zero if any fail. Never prints secrets.
"""

import os
import sys

import httpx

BASE = os.environ.get("VERIFY_API_URL", "http://localhost:8000")
CHECKS = [
    ("Postgres", "GET", "/health"),
    ("Object Storage", "POST", "/checks/storage"),
    ("Groq AI", "POST", "/checks/ai"),
]


def main() -> int:
    failed = 0
    with httpx.Client(base_url=BASE, timeout=90) as client:
        for name, method, path in CHECKS:
            try:
                r = client.request(method, path)
                if r.status_code == 200:
                    print(f"PASS: {name} {method} {path} -> {r.json()}")
                    continue
                print(f"FAIL: {name} {method} {path} -> HTTP {r.status_code} {r.text[:200]}")
            except httpx.HTTPError as e:
                print(f"FAIL: {name} {method} {path} -> {type(e).__name__}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

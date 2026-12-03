"""Chat with the offline simulator one message at a time (nothing is sent to WhatsApp).

    uv run python -m scripts.sim_chat --session /tmp/s1.json "hi"
    uv run python -m scripts.sim_chat --session /tmp/s1.json "naku shirt kavali"
    uv run python -m scripts.sim_chat --session /tmp/s1.json --reply-to last-photo "idi entha"
    uv run python -m scripts.sim_chat --session /tmp/s1.json --reset

The session file keeps stage/state/messages between calls. Uses POST /whatsapp/agent/simulate
on a test API (default http://localhost:8001), synthetic catalogue unless --catalogue shop.
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("text", nargs="?")
    ap.add_argument("--session", required=True)
    ap.add_argument("--api", default="http://localhost:8001")
    ap.add_argument("--catalogue", choices=["synthetic", "shop"], default="synthetic")
    ap.add_argument("--reply-to", help="a sim message id, or 'last' / 'last-photo' (latest bot message / photo)")
    ap.add_argument("--forwarded", action="store_true")
    ap.add_argument("--reset", action="store_true")
    args = ap.parse_args()

    path = Path(args.session)
    if args.reset or not path.exists():
        path.write_text(json.dumps({"stage": "idle", "state": {}, "messages": []}))
        if args.reset:
            print("session reset")
            return
    if not args.text:
        sys.exit("give a message")
    session = json.loads(path.read_text())

    reply_to = args.reply_to
    if reply_to in ("last", "last-photo"):
        outs = [m for m in session["messages"] if m["direction"] == "out" and (reply_to == "last" or m.get("image"))]
        reply_to = outs[-1]["id"] if outs else None

    body = {**session, "text": args.text, "catalogue": args.catalogue, "reply_to_id": reply_to, "is_forwarded": args.forwarded}
    req = urllib.request.Request(f"{args.api}/whatsapp/agent/simulate", json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        out = json.load(urllib.request.urlopen(req, timeout=90))
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode()[:300]}")
    seen = {m["id"] for m in session["messages"]}
    new = [m for m in out["messages"] if m["id"] not in seen and m["direction"] == "out"]
    print(f"[stage={out['stage']} action={out['action']} by={out['resolved_by']} ai_error={out['provider_error']} "
          f"shown={out['shown_product_ids']} lang={out['state'].get('language') if out['state'] else None}]")
    if not new:
        print("(no reply)")
    for m in new:
        tag = f"[photo of product {m['product_ids']}] " if m.get("image") else ""
        print(f"BOT ({m['id']}): {tag}{m['text']}")
    path.write_text(json.dumps({k: out[k] for k in ("stage", "state", "messages")}))


if __name__ == "__main__":
    main()

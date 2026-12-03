"""Start the local WhatsApp bridge with server settings, without exposing keys in argv."""

import ipaddress
import os
import shutil
from urllib.parse import urlsplit

from app.config import ROOT, get_settings


def main() -> None:
    settings = get_settings()
    if not settings.whatsapp_bridge_secret:
        raise SystemExit(
            "Set WHATSAPP_BRIDGE_SECRET in the server .env.local before starting the pairing service."
        )
    target = urlsplit(settings.whatsapp_bridge_url)
    try:
        loopback = ipaddress.ip_address(target.hostname or "").is_loopback
    except ValueError:
        loopback = target.hostname == "localhost"
    if (
        target.scheme != "http"
        or not loopback
        or target.path not in ("", "/")
        or target.username
    ):
        raise SystemExit(
            "The local launcher requires a loopback HTTP WHATSAPP_BRIDGE_URL."
        )
    node = shutil.which("node")
    if not node:
        raise SystemExit(
            "Node.js is required. Run nvm use from the project folder first."
        )
    entry = ROOT / "whatsapp-bridge" / "src" / "index.js"
    if not entry.exists():
        raise SystemExit("WhatsApp bridge source is missing.")
    env = dict(os.environ)
    env.update(
        {
            "BRIDGE_SECRET": settings.whatsapp_bridge_secret,
            "BRIDGE_PORT": str(target.port or 80),
            "BIND_HOST": target.hostname or "127.0.0.1",
            "SESSION_PATH": str(ROOT / "whatsapp-bridge" / ".runtime" / "session"),
        }
    )
    print(
        "Starting the local WhatsApp bridge. Message handling follows the app’s approved contacts and assistant controls.",
        flush=True,
    )
    os.execve(node, [node, str(entry)], env)


if __name__ == "__main__":
    main()

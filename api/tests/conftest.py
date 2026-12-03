import os
from pathlib import Path

import pytest

# Without the Neon env file (CI), give settings a harmless URL; database tests then skip themselves.
if not (Path(__file__).resolve().parents[2] / ".env.local").exists():
    os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/test")


def track_owned(client) -> dict[str, set[int]]:
    """Record the uploads and export jobs a test client creates, so clean-up deletes only those.

    The database tests run against the real Neon database and bucket. Deleting "everything created
    since the test started" would also delete photos or downloads someone made in the app meanwhile.
    """
    owned: dict[str, set[int]] = {"uploads": set(), "exports": set()}
    post = client.post

    def tracking_post(url, *args, **kwargs):
        r = post(url, *args, **kwargs)
        if r.status_code < 300:
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if url.startswith("/uploads/photo"):
                owned["uploads"].update(i for i in (body.get("upload_id"), body.get("thumb_upload_id")) if i)
            elif url == "/exports" and body.get("id"):
                owned["exports"].add(body["id"])
        return r

    client.post = tracking_post
    client.owned = owned
    return owned


@pytest.fixture(autouse=True, scope="module")
def _fresh_engine():
    """Each test file runs its own event loop (one TestClient per module), and an async engine
    can only be used on the loop that created it. Start and end every module with a new one."""
    import app.db as db

    db._engine = None
    yield
    db._engine = None

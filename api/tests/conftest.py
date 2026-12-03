import os
from pathlib import Path

# Without the Neon env file (CI), give settings a harmless URL; database tests then skip themselves.
if not (Path(__file__).resolve().parents[2] / ".env.local").exists():
    os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/test")

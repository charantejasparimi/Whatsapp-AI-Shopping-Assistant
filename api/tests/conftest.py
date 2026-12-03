import os

# Unit tests never touch Neon; give settings harmless values when .env.local is absent (CI).
os.environ.setdefault("DATABASE_URL", "postgresql://u:p@localhost/test")

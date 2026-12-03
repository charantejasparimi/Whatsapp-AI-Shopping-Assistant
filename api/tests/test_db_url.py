from app.db import to_asyncpg_url


def test_neon_url_becomes_asyncpg_without_libpq_options():
    url = "postgresql://user:pw@ep-x-pooler.us-east-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    assert to_asyncpg_url(url) == "postgresql+asyncpg://user:pw@ep-x-pooler.us-east-2.aws.neon.tech/neondb"


def test_other_query_options_are_kept():
    url = "postgresql://u:p@h/db?sslmode=require&application_name=shop"
    assert to_asyncpg_url(url) == "postgresql+asyncpg://u:p@h/db?application_name=shop"

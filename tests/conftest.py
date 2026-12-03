import os
import pathlib

import pytest

TEST_DB = os.getenv(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://discovery:discovery@localhost:5432/discovery_test",
)
os.environ["DATABASE_URL"] = TEST_DB
os.environ.setdefault("APP_ENV", "development")

from sqlalchemy import text  # noqa: E402

from app.core import engine  # noqa: E402
from app.tasks import celery  # noqa: E402

# Aucune dépendance à un worker ou à Redis : tout s'exécute dans le processus de test.
celery.conf.task_always_eager = True
celery.conf.task_eager_propagates = False

MIGRATION = pathlib.Path(__file__).resolve().parent.parent / "migrations" / "001_schema.sql"


@pytest.fixture(scope="session", autouse=True)
def schema():
    sql = MIGRATION.read_text()
    with engine.begin() as c:
        c.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
        c.exec_driver_sql("CREATE SCHEMA public")
    with engine.begin() as c:
        c.exec_driver_sql(sql)
    yield
    with engine.begin() as c:
        c.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
        c.exec_driver_sql("CREATE SCHEMA public")


@pytest.fixture(autouse=True)
def clean_tables(schema):
    """Chaque test part d'une base vide sauf les référentiels."""
    with engine.begin() as c:
        c.exec_driver_sql(
            "TRUNCATE prospects, prospect_phones, prospect_sources, job_prospects, "
            "raw_listings, job_sources, search_jobs, domain_crawl, exports, "
            "suppressions, call_log, dnc_entries RESTART IDENTITY CASCADE"
        )
    from app.domain import invalidate_legal_forms, invalidate_ranges
    invalidate_legal_forms()
    invalidate_ranges()
    yield
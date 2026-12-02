from dataclasses import replace
from uuid import uuid4

import psycopg
from psycopg import sql
from alembic import command
from alembic.config import Config
from sqlalchemy.engine import make_url
import pytest
from hsu_guide.config.settings import Settings, BACKEND_ROOT
from hsu_guide.retrieval.rules import Departments, FilterResolver


@pytest.fixture
def settings():
    # Tests must never scan docs/pdf or append to the real manifest at app start-up.
    return replace(Settings.load(), auto_sync_enabled=False)


@pytest.fixture
def db_settings(settings, monkeypatch):
    # Connect to the maintenance DB so a running PostgreSQL server is sufficient;
    # neither the service schema nor its documents are required for tests.
    name = "hsu_guide_v2_test_" + uuid4().hex
    test_url = make_url(settings.db_url).set(database=name).render_as_string(hide_password=False)
    isolated = replace(settings, db_url=test_url, api_key="")
    with psycopg.connect(
        settings.db_url, dbname="postgres", user=settings.db_username,
        password=settings.db_password, autocommit=True,
    ) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            monkeypatch.setenv("HSU_DB_URL", test_url)
            monkeypatch.setenv("HSU_DB_USERNAME", isolated.db_username)
            monkeypatch.setenv("HSU_DB_PASSWORD", isolated.db_password)
            monkeypatch.setenv("OPENAI_API_KEY", "")
            command.upgrade(Config(str(BACKEND_ROOT / "alembic.ini")), "head")
            yield isolated
        finally:
            # Only the random database created by this fixture is removed.
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


@pytest.fixture
def resolver(settings):
    return FilterResolver(Departments(settings))

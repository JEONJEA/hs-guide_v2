import psycopg
import pytest
from alembic.config import Config
from alembic import command
from hsu_guide.config.settings import BACKEND_ROOT

pytestmark = pytest.mark.integration


def test_fresh_database_migrations_preserve_schema_and_seed(db_settings):
    with psycopg.connect(
        db_settings.db_url, user=db_settings.db_username, password=db_settings.db_password
    ) as conn:
        assert conn.execute("SELECT count(*) FROM documents").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM official_links").fetchone()[0] == 2
        assert (
            conn.execute(
                "SELECT format_type(atttypid, atttypmod) FROM pg_attribute WHERE attrelid='document_chunks'::regclass AND attname='embedding'"
            ).fetchone()[0]
            == "vector(1536)"
        )
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone()[0] == "0001"
        assert (
            conn.execute(
                "SELECT count(*) FROM pg_indexes WHERE tablename='document_chunks' AND indexdef LIKE '%%hnsw%%'"
            ).fetchone()[0]
            == 1
        )
    command.upgrade(Config(str(BACKEND_ROOT / "alembic.ini")), "head")

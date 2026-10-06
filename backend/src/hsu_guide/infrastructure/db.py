from contextlib import contextmanager
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from hsu_guide.api.errors import ApiError


class Database:
    def __init__(self, settings):
        self.settings = settings
        self.pool = ConnectionPool(
            settings.db_url,
            kwargs={
                "user": settings.db_username,
                "password": settings.db_password,
                "row_factory": dict_row,
                "connect_timeout": 5,
                "options": "-c log_error_verbosity=terse",
            },
            min_size=1,
            max_size=8,
            open=False,
            timeout=10,
        )

    def open(self, *, validate=True):
        try:
            self.pool.open(wait=True, timeout=10)
            if validate:
                self.validate()
        except Exception:
            self.pool.close()
            raise

    def close(self):
        self.pool.close()

    @contextmanager
    def connection(self):
        with self.pool.connection() as conn:
            yield conn

    def query(self, sql, params=None):
        with self.connection() as conn:
            return conn.execute(sql, params or {}).fetchall()

    def validate(self):
        rows = self.query("""SELECT format_type(a.atttypid, a.atttypmod) AS type
            FROM pg_attribute a WHERE a.attrelid = to_regclass('document_chunks')
            AND a.attname = 'embedding' AND NOT a.attisdropped""")
        if not rows or rows[0]["type"] != f"vector({self.settings.dimensions})":
            raise ApiError(503, "DATABASE_UNAVAILABLE", "DB 스키마와 임베딩 차원을 확인해 주세요.")

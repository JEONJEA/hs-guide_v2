from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from hsu_guide.config.settings import Settings

settings = Settings.load()
url = make_url(settings.db_url).set(
    drivername="postgresql+psycopg", username=settings.db_username, password=settings.db_password
)
if not (url.database or "").startswith("hsu_guide_v2"):
    raise RuntimeError("Migrations are restricted to the independent hsu_guide_v2 database")
if context.is_offline_mode():
    context.configure(url=url, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    with create_engine(url).connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()

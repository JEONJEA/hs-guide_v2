from pathlib import Path
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    if connection.exec_driver_sql("SELECT to_regclass('documents') IS NOT NULL").scalar():
        raise RuntimeError(
            "Existing schema: validate and use hsu-guide db baseline instead of replaying legacy SQL"
        )
    sql_dir = Path(__file__).resolve().parents[1] / "sql"
    for file in sorted(sql_dir.glob("V*.sql"), key=lambda p: int(p.name.split("__")[0][1:])):
        connection.exec_driver_sql(
            file.read_text(encoding="utf-8-sig"), execution_options={"no_parameters": True}
        )


def downgrade():
    raise RuntimeError("Destructive schema downgrade is not supported; restore an explicit backup")

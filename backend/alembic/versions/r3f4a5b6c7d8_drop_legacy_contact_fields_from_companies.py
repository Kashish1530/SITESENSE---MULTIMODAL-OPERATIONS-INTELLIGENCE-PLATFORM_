"""Drop legacy company phone and address fields."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "r3f4a5b6c7d8"
down_revision: Union[str, None] = "q2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    if "companies" not in sa.inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("companies")}
    for name in ("contact_phone", "contact_ph_no", "address"):
        if name in columns:
            op.drop_column("companies", name)


def downgrade() -> None:
    bind = op.get_bind()
    if "companies" not in sa.inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(bind).get_columns("companies")}
    if "contact_phone" not in columns:
        op.add_column("companies", sa.Column("contact_phone", sa.String(100), nullable=True))
    if "address" not in columns:
        op.add_column("companies", sa.Column("address", sa.String(500), nullable=True))

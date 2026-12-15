"""Drop account_setup_tokens table while direct SMTP credentials flow is active."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j1e2f3a4b5c6"
down_revision: Union[str, None] = "i0d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    is_pg = bind.dialect.name == "postgresql"
    schema = "public" if is_pg else None
    tables = set(inspector.get_table_names(schema=schema))

    if "account_setup_tokens" in tables:
        if is_pg:
            op.execute(sa.text("DROP TABLE IF EXISTS public.account_setup_tokens CASCADE"))
        else:
            op.drop_table("account_setup_tokens")


def downgrade() -> None:
    # Disabled while direct SMTP credentials flow is active; re-enable AccountSetupToken if needed later.
    pass

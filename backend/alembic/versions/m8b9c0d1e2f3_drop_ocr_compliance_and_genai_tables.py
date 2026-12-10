"""Drop ocr_compliance_checks and ocr_genai_contexts tables."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "m8b9c0d1e2f3"
down_revision: Union[str, None] = "l7a8b9c0d1e2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    for table in ("ocr_compliance_checks", "ocr_genai_contexts"):
        if table in existing:
            if is_pg:
                op.execute(sa.text(f'DROP TABLE IF EXISTS "{table}" CASCADE'))
            else:
                op.drop_table(table)


def downgrade() -> None:
    pass

"""Drop ocr_review_queue table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "l7a8b9c0d1e2"
down_revision: Union[str, None] = "k6f7a8b9c0d1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "ocr_review_queue" in set(inspector.get_table_names()):
        if "postgres" in bind.dialect.name.lower():
            op.execute(sa.text("DROP TABLE IF EXISTS ocr_review_queue CASCADE"))
        else:
            op.drop_table("ocr_review_queue")


def downgrade() -> None:
    pass

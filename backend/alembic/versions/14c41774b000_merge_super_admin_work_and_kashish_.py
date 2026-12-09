"""merge super_admin_work and kashish multi_site heads

Revision ID: 14c41774b000
Revises: c3e8a7f1b529, d9e2a4b81c52
Create Date: 2026-12-09 12:13:15.874238

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '14c41774b000'
down_revision: Union[str, None] = ('c3e8a7f1b529', 'd9e2a4b81c52')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass

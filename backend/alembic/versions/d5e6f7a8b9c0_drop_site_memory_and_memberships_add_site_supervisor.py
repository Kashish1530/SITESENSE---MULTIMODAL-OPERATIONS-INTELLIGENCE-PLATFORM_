"""Drop site_memory and site_memberships; add sites.supervisor_name and users.site_id."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, None] = "c4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names(schema="public"))

    site_cols = {c["name"] for c in inspector.get_columns("sites", schema="public")}
    if "supervisor_name" not in site_cols:
        op.add_column(
            "sites",
            sa.Column("supervisor_name", sa.String(length=255), nullable=True),
            schema="public",
        )

    user_cols = {c["name"] for c in inspector.get_columns("users", schema="public")}
    if "site_id" not in user_cols:
        op.add_column(
            "users",
            sa.Column("site_id", sa.Uuid(), nullable=True),
            schema="public",
        )
        op.create_index(
            "ix_users_site_id",
            "users",
            ["site_id"],
            unique=False,
            schema="public",
        )
        op.create_foreign_key(
            "fk_users_site_id",
            "users",
            "sites",
            ["site_id"],
            ["site_id"],
            source_schema="public",
            referent_schema="public",
            ondelete="SET NULL",
        )

    if "site_memberships" in tables:
        op.execute(
            sa.text(
                """
                UPDATE public.sites AS s
                SET supervisor_name = COALESCE(
                    (
                        SELECT NULLIF(TRIM(CONCAT(COALESCE(u.first_name, ''), ' ', COALESCE(u.last_name, ''))), '')
                        FROM public.site_memberships AS sm
                        JOIN public.users AS u ON u.user_id = sm.user_id
                        WHERE sm.site_id = s.site_id
                          AND COALESCE(sm.is_active, TRUE) = TRUE
                          AND COALESCE(u.is_active, TRUE) = TRUE
                          AND LOWER(u.role) = 'manager'
                        ORDER BY sm.created_at ASC
                        LIMIT 1
                    ),
                    (
                        SELECT NULLIF(TRIM(CONCAT(COALESCE(lead.first_name, ''), ' ', COALESCE(lead.last_name, ''))), '')
                        FROM public.users AS lead
                        WHERE lead.user_id = s.user_id
                    )
                )
                WHERE s.supervisor_name IS NULL OR TRIM(s.supervisor_name) = '';
                """
            )
        )
        op.execute(
            sa.text(
                """
                UPDATE public.users AS u
                SET site_id = (
                    SELECT sm.site_id
                    FROM public.site_memberships AS sm
                    JOIN public.sites AS s ON s.site_id = sm.site_id
                    WHERE sm.user_id = u.user_id
                      AND COALESCE(sm.is_active, TRUE) = TRUE
                      AND COALESCE(s.is_active, TRUE) = TRUE
                    ORDER BY sm.created_at ASC
                    LIMIT 1
                )
                WHERE u.site_id IS NULL
                  AND LOWER(u.role) NOT IN ('admin', 'super_admin');
                """
            )
        )
        op.drop_table("site_memberships", schema="public")
    else:
        op.execute(
            sa.text(
                """
                UPDATE public.sites AS s
                SET supervisor_name = (
                    SELECT NULLIF(TRIM(CONCAT(COALESCE(lead.first_name, ''), ' ', COALESCE(lead.last_name, ''))), '')
                    FROM public.users AS lead
                    WHERE lead.user_id = s.user_id
                )
                WHERE s.supervisor_name IS NULL OR TRIM(s.supervisor_name) = '';
                """
            )
        )

    if "site_memory" in tables:
        op.drop_table("site_memory", schema="public")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names(schema="public"))

    if "site_memory" not in tables:
        op.create_table(
            "site_memory",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("site_id", sa.Uuid(), nullable=True),
            sa.Column("site_name", sa.String(length=255), nullable=True),
            sa.Column("key", sa.String(length=100), nullable=False),
            sa.Column("value", sa.Text(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP")),
            sa.ForeignKeyConstraint(["site_id"], ["public.sites.site_id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("site_id", "key", name="unique_site_key"),
            schema="public",
        )

    if "site_memberships" not in tables:
        op.create_table(
            "site_memberships",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
            sa.Column("role_override", sa.String(length=50), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("site_id", sa.Uuid(), nullable=False),
            sa.ForeignKeyConstraint(["user_id"], ["public.users.user_id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["site_id"], ["public.sites.site_id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "site_id", name="uq_user_site_membership"),
            schema="public",
        )

    user_cols = {c["name"] for c in inspector.get_columns("users", schema="public")}
    if "site_id" in user_cols:
        op.drop_constraint("fk_users_site_id", "users", schema="public", type_="foreignkey")
        op.drop_index("ix_users_site_id", table_name="users", schema="public")
        op.drop_column("users", "site_id", schema="public")

    site_cols = {c["name"] for c in inspector.get_columns("sites", schema="public")}
    if "supervisor_name" in site_cols:
        op.drop_column("sites", "supervisor_name", schema="public")

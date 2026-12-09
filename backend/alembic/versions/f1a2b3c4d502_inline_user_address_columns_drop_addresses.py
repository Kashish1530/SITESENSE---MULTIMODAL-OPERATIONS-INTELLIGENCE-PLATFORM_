"""Store country, state, city, pincode directly on users table and drop separate addresses table."""

from typing import Sequence, Union
import uuid

from alembic import op
import sqlalchemy as sa


revision: str = "f1a2b3c4d502"
down_revision: Union[str, None] = "e8f3c1a2d401"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if "users" not in existing_tables:
        return

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    for col_name, length in (("country", 100), ("state", 100), ("city", 100), ("pincode", 20)):
        if col_name not in user_cols:
            op.add_column("users", sa.Column(col_name, sa.String(length=length), nullable=True))

    if "address_id" in user_cols and "addresses" in existing_tables:
        if is_pg:
            bind.execute(
                sa.text(
                    "UPDATE users u "
                    "SET country = a.country, state = a.state, city = a.city, pincode = a.pincode "
                    "FROM addresses a "
                    "WHERE u.address_id = a.address_id"
                )
            )
        else:
            rows = bind.execute(
                sa.text(
                    "SELECT u.user_id, a.country, a.state, a.city, a.pincode "
                    "FROM users u JOIN addresses a ON u.address_id = a.address_id"
                )
            ).fetchall()
            for uid, country, state, city, pincode in rows:
                bind.execute(
                    sa.text(
                        "UPDATE users SET country = :country, state = :state, city = :city, pincode = :pincode "
                        "WHERE user_id = :uid"
                    ),
                    {"country": country, "state": state, "city": city, "pincode": pincode, "uid": uid},
                )

    user_indexes = {idx["name"] for idx in inspector.get_indexes("users")}
    user_fks = {fk["name"] for fk in inspector.get_foreign_keys("users")}
    if "ix_users_address_id" in user_indexes:
        op.drop_index("ix_users_address_id", table_name="users")
    if "fk_users_address_id_addresses" in user_fks:
        op.drop_constraint("fk_users_address_id_addresses", "users", type_="foreignkey")
    if "address_id" in user_cols:
        op.drop_column("users", "address_id")

    if "addresses" in existing_tables:
        op.drop_table("addresses")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "addresses" not in existing_tables:
        op.create_table(
            "addresses",
            sa.Column("address_id", sa.Uuid(), nullable=False),
            sa.Column("country", sa.String(length=100), nullable=True),
            sa.Column("state", sa.String(length=100), nullable=True),
            sa.Column("city", sa.String(length=100), nullable=True),
            sa.Column("pincode", sa.String(length=20), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.PrimaryKeyConstraint("address_id"),
        )

    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "address_id" not in user_cols:
            op.add_column("users", sa.Column("address_id", sa.Uuid(), nullable=True))
            op.create_foreign_key(
                "fk_users_address_id_addresses",
                "users",
                "addresses",
                ["address_id"],
                ["address_id"],
                ondelete="SET NULL",
            )
            op.create_index("ix_users_address_id", "users", ["address_id"], unique=False)

        rows = bind.execute(
            sa.text("SELECT user_id, country, state, city, pincode FROM users")
        ).fetchall()
        for uid, country, state, city, pincode in rows:
            if not any((country, state, city, pincode)):
                continue
            aid = uuid.uuid4()
            bind.execute(
                sa.text(
                    "INSERT INTO addresses (address_id, country, state, city, pincode) "
                    "VALUES (:aid, :country, :state, :city, :pincode)"
                ),
                {"aid": aid, "country": country, "state": state, "city": city, "pincode": pincode},
            )
            bind.execute(
                sa.text("UPDATE users SET address_id = :aid WHERE user_id = :uid"),
                {"aid": aid, "uid": uid},
            )

        for col_name in ("pincode", "city", "state", "country"):
            if col_name in user_cols:
                op.drop_column("users", col_name)

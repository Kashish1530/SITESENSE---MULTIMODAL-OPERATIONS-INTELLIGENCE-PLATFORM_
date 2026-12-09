"""Normalize addresses into dedicated table, drop phone_number/is_valid, link users.company_id."""

from typing import Any, Dict, Sequence, Union
import json
import uuid

from alembic import op
import sqlalchemy as sa


revision: str = "e8f3c1a2d401"
down_revision: Union[str, None] = "14c41774b000"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if "addresses" not in existing_tables:
        op.create_table(
            "addresses",
            sa.Column("address_id", sa.Uuid(), nullable=False),
            sa.Column("country", sa.String(length=100), nullable=True),
            sa.Column("state", sa.String(length=100), nullable=True),
            sa.Column("city", sa.String(length=100), nullable=True),
            sa.Column("pincode", sa.String(length=20), nullable=True),
            sa.Column(
                "created_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.PrimaryKeyConstraint("address_id"),
        )

    if "users" not in existing_tables:
        return

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    user_fks = {fk["name"] for fk in inspector.get_foreign_keys("users")}
    user_indexes = {idx["name"] for idx in inspector.get_indexes("users")}

    if "company_id" not in user_cols:
        op.add_column("users", sa.Column("company_id", sa.Uuid(), nullable=True))
    if "companies" in existing_tables and "fk_users_company_id_companies" not in user_fks:
        op.create_foreign_key(
            "fk_users_company_id_companies",
            "users",
            "companies",
            ["company_id"],
            ["id"],
            ondelete="SET NULL",
        )
    if "ix_users_company_id" not in user_indexes:
        op.create_index("ix_users_company_id", "users", ["company_id"], unique=False)

    if "address_id" not in user_cols:
        op.add_column("users", sa.Column("address_id", sa.Uuid(), nullable=True))
    if "fk_users_address_id_addresses" not in user_fks:
        op.create_foreign_key(
            "fk_users_address_id_addresses",
            "users",
            "addresses",
            ["address_id"],
            ["address_id"],
            ondelete="SET NULL",
        )
    if "ix_users_address_id" not in user_indexes:
        op.create_index("ix_users_address_id", "users", ["address_id"], unique=False)

    # Backfill addresses table from legacy users.address JSON before dropping legacy column
    if "address" in user_cols:
        rows = bind.execute(sa.text("SELECT user_id, address, address_id FROM users")).fetchall()
        for user_id, raw_addr, existing_addr_id in rows:
            if existing_addr_id is not None or raw_addr is None:
                continue
            parsed: Any = raw_addr
            if isinstance(raw_addr, str):
                try:
                    parsed = json.loads(raw_addr)
                except Exception:
                    parsed = None
            if not isinstance(parsed, dict):
                continue
            cleaned: Dict[str, Any] = {}
            for key in ("country", "state", "city", "pincode"):
                val = parsed.get(key)
                if val is not None and str(val).strip():
                    cleaned[key] = str(val).strip()
            if not cleaned:
                continue
            new_addr_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    "INSERT INTO addresses (address_id, country, state, city, pincode) "
                    "VALUES (:address_id, :country, :state, :city, :pincode)"
                ),
                {
                    "address_id": new_addr_id,
                    "country": cleaned.get("country"),
                    "state": cleaned.get("state"),
                    "city": cleaned.get("city"),
                    "pincode": cleaned.get("pincode"),
                },
            )
            bind.execute(
                sa.text("UPDATE users SET address_id = :address_id WHERE user_id = :user_id"),
                {"address_id": new_addr_id, "user_id": user_id},
            )

    # Backfill users.company_id from assigned site_id when available
    if "sites" in existing_tables:
        if is_pg:
            bind.execute(
                sa.text(
                    "UPDATE users u SET company_id = s.company_id "
                    "FROM sites s "
                    "WHERE u.site_id = s.site_id AND u.company_id IS NULL "
                    "AND s.company_id IS NOT NULL AND u.role <> 'super_admin'"
                )
            )
        else:
            site_company_rows = bind.execute(
                sa.text("SELECT site_id, company_id FROM sites WHERE company_id IS NOT NULL")
            ).fetchall()
            for s_id, c_id in site_company_rows:
                bind.execute(
                    sa.text(
                        "UPDATE users SET company_id = :cid "
                        "WHERE site_id = :sid AND company_id IS NULL AND role <> 'super_admin'"
                    ),
                    {"cid": c_id, "sid": s_id},
                )

    for legacy_col in ("address", "phone_number", "is_valid"):
        if legacy_col in user_cols:
            op.drop_column("users", legacy_col)


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "phone_number" not in user_cols:
            op.add_column("users", sa.Column("phone_number", sa.String(length=50), nullable=True))
        if "is_valid" not in user_cols:
            op.add_column(
                "users",
                sa.Column("is_valid", sa.Boolean(), server_default="true", nullable=False),
            )
        if "address" not in user_cols:
            op.add_column("users", sa.Column("address", sa.JSON(), nullable=True))

        if "address_id" in user_cols and "addresses" in existing_tables:
            rows = bind.execute(
                sa.text(
                    "SELECT u.user_id, a.country, a.state, a.city, a.pincode "
                    "FROM users u JOIN addresses a ON u.address_id = a.address_id"
                )
            ).fetchall()
            for uid, country, state, city, pincode in rows:
                payload = {
                    k: v
                    for k, v in (
                        ("country", country),
                        ("state", state),
                        ("city", city),
                        ("pincode", pincode),
                    )
                    if v is not None
                }
                bind.execute(
                    sa.text("UPDATE users SET address = :addr WHERE user_id = :uid"),
                    {"addr": json.dumps(payload), "uid": uid},
                )

        user_indexes = {idx["name"] for idx in inspector.get_indexes("users")}
        user_fks = {fk["name"] for fk in inspector.get_foreign_keys("users")}
        for idx_name in ("ix_users_address_id", "ix_users_company_id"):
            if idx_name in user_indexes:
                op.drop_index(idx_name, table_name="users")
        for fk_name in ("fk_users_address_id_addresses", "fk_users_company_id_companies"):
            if fk_name in user_fks:
                op.drop_constraint(fk_name, "users", type_="foreignkey")
        for col_name in ("address_id", "company_id"):
            if col_name in user_cols:
                op.drop_column("users", col_name)

    if "addresses" in existing_tables:
        op.drop_table("addresses")

"""Add serial_no, country/state/city/pincode, user_id to companies and drop is_active, contact_phone, address."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "i4d5e6f7a8b9"
down_revision: Union[str, None] = "h3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if not is_pg:
        if "users" in existing_tables:
            user_cols = {c["name"] for c in inspector.get_columns("users")}
            if "is_active" in user_cols:
                with op.batch_alter_table("users") as batch_op:
                    batch_op.drop_column("is_active")

        if "companies" in existing_tables:
            comp_cols = {c["name"] for c in inspector.get_columns("companies")}
            with op.batch_alter_table("companies") as batch_op:
                if "serial_no" not in comp_cols:
                    batch_op.add_column(sa.Column("serial_no", sa.Integer(), nullable=True))
                for col_name, length in (
                    ("country", 100),
                    ("state", 100),
                    ("city", 100),
                    ("pincode", 20),
                ):
                    if col_name not in comp_cols:
                        batch_op.add_column(sa.Column(col_name, sa.String(length), nullable=True))
                if "user_id" not in comp_cols:
                    batch_op.add_column(sa.Column("user_id", sa.Uuid(as_uuid=True), nullable=True))
                for drop_col in ("contact_phone", "address", "is_active"):
                    if drop_col in comp_cols:
                        batch_op.drop_column(drop_col)
        return

    # 1. PostgreSQL: drop users.is_active in place (preserves column order with company_id FK last)
    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "is_active" in user_cols:
            bind.execute(sa.text("ALTER TABLE users DROP COLUMN IF EXISTS is_active"))

    if "companies" not in existing_tables:
        return

    comp_cols = {c["name"] for c in inspector.get_columns("companies")}

    # Capture inbound FKs referencing companies (users, sites, account_setup_tokens, etc.)
    inbound_fks = bind.execute(
        sa.text(
            """
            SELECT conrelid::regclass::text AS table_name,
                   conname,
                   pg_get_constraintdef(oid, true) AS condef
            FROM pg_constraint
            WHERE confrelid = 'public.companies'::regclass
              AND contype = 'f'
            ORDER BY conrelid::regclass::text, conname
            """
        )
    ).fetchall()

    # Capture non-internal triggers on companies
    triggers = bind.execute(
        sa.text(
            """
            SELECT tgname, pg_get_triggerdef(oid, true) AS tgdef
            FROM pg_trigger
            WHERE tgrelid = 'public.companies'::regclass
              AND NOT tgisinternal
            ORDER BY tgname
            """
        )
    ).fetchall()

    for table_name, conname, _condef in inbound_fks:
        clean_tbl = table_name.replace("public.", "")
        bind.execute(
            sa.text(f"ALTER TABLE {_ident(clean_tbl)} DROP CONSTRAINT IF EXISTS {_ident(conname)}")
        )

    # Ensure sequence exists for companies.serial_no
    bind.execute(sa.text("CREATE SEQUENCE IF NOT EXISTS companies_serial_no_seq"))

    src_id_col = "company_id" if "company_id" in comp_cols else "id"
    serial_expr = (
        "COALESCE(c.serial_no, ROW_NUMBER() OVER (ORDER BY c.created_at ASC, c.name ASC)::integer)"
        if "serial_no" in comp_cols
        else "ROW_NUMBER() OVER (ORDER BY c.created_at ASC, c.name ASC)::integer"
    )
    city_expr = (
        "COALESCE(NULLIF(TRIM(c.city), ''), NULLIF(LEFT(TRIM(c.address), 100), ''))"
        if "city" in comp_cols and "address" in comp_cols
        else (
            "NULLIF(TRIM(c.city), '')"
            if "city" in comp_cols
            else (
                "NULLIF(LEFT(TRIM(c.address), 100), '')"
                if "address" in comp_cols
                else "NULL::varchar(100)"
            )
        )
    )
    country_expr = "NULLIF(TRIM(c.country), '')" if "country" in comp_cols else "NULL::varchar(100)"
    state_expr = "NULLIF(TRIM(c.state), '')" if "state" in comp_cols else "NULL::varchar(100)"
    pincode_expr = "NULLIF(TRIM(c.pincode), '')" if "pincode" in comp_cols else "NULL::varchar(20)"
    user_id_expr = (
        f"COALESCE(c.user_id, matched.user_id)" if "user_id" in comp_cols else "matched.user_id"
    )

    src_count = int(bind.execute(sa.text("SELECT count(*) FROM companies")).scalar() or 0)

    bind.execute(sa.text("DROP TABLE IF EXISTS companies__rebuild"))
    bind.execute(
        sa.text(
            """
            CREATE TABLE companies__rebuild (
                serial_no INTEGER NOT NULL DEFAULT nextval('companies_serial_no_seq'::regclass),
                company_id UUID NOT NULL DEFAULT gen_random_uuid(),
                name VARCHAR(255) NOT NULL,
                code VARCHAR(50) NOT NULL,
                industry VARCHAR(100) NOT NULL DEFAULT 'industrial',
                contact_person VARCHAR(255),
                contact_email VARCHAR(255),
                country VARCHAR(100),
                state VARCHAR(100),
                city VARCHAR(100),
                pincode VARCHAR(20),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                user_id UUID
            )
            """
        )
    )

    bind.execute(
        sa.text(
            f"""
            INSERT INTO companies__rebuild (
                serial_no,
                company_id,
                name,
                code,
                industry,
                contact_person,
                contact_email,
                country,
                state,
                city,
                pincode,
                created_at,
                updated_at,
                user_id
            )
            SELECT
                {serial_expr},
                c.{_ident(src_id_col)},
                c.name,
                c.code,
                COALESCE(NULLIF(TRIM(c.industry), ''), 'industrial'),
                COALESCE(
                    NULLIF(TRIM(CONCAT_WS(' ', matched.first_name, matched.last_name)), ''),
                    NULLIF(TRIM(c.contact_person), '')
                ),
                COALESCE(NULLIF(TRIM(matched.email), ''), NULLIF(TRIM(c.contact_email), '')),
                COALESCE(NULLIF(TRIM(matched.country), ''), {country_expr}),
                COALESCE(NULLIF(TRIM(matched.state), ''), {state_expr}),
                COALESCE(NULLIF(TRIM(matched.city), ''), {city_expr}),
                COALESCE(NULLIF(TRIM(matched.pincode), ''), {pincode_expr}),
                COALESCE(c.created_at, CURRENT_TIMESTAMP),
                COALESCE(c.updated_at, CURRENT_TIMESTAMP),
                {user_id_expr}
            FROM companies c
            LEFT JOIN LATERAL (
                SELECT u.user_id, u.first_name, u.last_name, u.email,
                       u.country, u.state, u.city, u.pincode
                FROM users u
                WHERE LOWER(u.role) = 'admin'
                  AND (
                      (c.contact_email IS NOT NULL AND LOWER(u.email) = LOWER(TRIM(c.contact_email)))
                      OR u.company_id = c.{_ident(src_id_col)}
                  )
                ORDER BY
                    CASE
                        WHEN c.contact_email IS NOT NULL AND LOWER(u.email) = LOWER(TRIM(c.contact_email))
                        THEN 0 ELSE 1
                    END,
                    u.serial_no ASC NULLS LAST
                LIMIT 1
            ) matched ON TRUE
            ORDER BY c.created_at ASC, c.name ASC
            """
        )
    )

    dst_count = int(bind.execute(sa.text("SELECT count(*) FROM companies__rebuild")).scalar() or 0)
    if dst_count != src_count:
        raise RuntimeError(
            f"Row count mismatch while rebuilding companies: src={src_count}, dst={dst_count}"
        )

    bind.execute(sa.text("ALTER SEQUENCE companies_serial_no_seq OWNED BY NONE"))
    bind.execute(sa.text("DROP TABLE companies"))
    bind.execute(sa.text("ALTER TABLE companies__rebuild RENAME TO companies"))

    bind.execute(sa.text("ALTER TABLE companies ADD CONSTRAINT companies_pkey PRIMARY KEY (serial_no)"))
    bind.execute(sa.text("ALTER TABLE companies ADD CONSTRAINT companies_company_id_key UNIQUE (company_id)"))
    bind.execute(sa.text("CREATE UNIQUE INDEX ix_companies_name ON companies (name)"))
    bind.execute(sa.text("CREATE UNIQUE INDEX ix_companies_code ON companies (code)"))
    bind.execute(sa.text("CREATE INDEX ix_companies_user_id ON companies (user_id)"))
    bind.execute(
        sa.text(
            "ALTER TABLE companies ADD CONSTRAINT fk_companies_user_id "
            "FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL"
        )
    )

    bind.execute(sa.text("ALTER SEQUENCE companies_serial_no_seq OWNED BY companies.serial_no"))
    max_serial = int(
        bind.execute(sa.text("SELECT COALESCE(MAX(serial_no), 0) FROM companies")).scalar() or 0
    )
    bind.execute(
        sa.text("SELECT setval('companies_serial_no_seq', :val, :is_called)"),
        {"val": max(max_serial, 1), "is_called": max_serial > 0},
    )

    # Keep assigned admin user's company_id/company_name synchronized with linked companies
    bind.execute(
        sa.text(
            """
            UPDATE users u
            SET company_id = c.company_id,
                company_name = c.name
            FROM companies c
            WHERE c.user_id = u.user_id
              AND (u.company_id IS DISTINCT FROM c.company_id OR u.company_name IS DISTINCT FROM c.name)
            """
        )
    )

    for _tgname, tgdef in triggers:
        bind.execute(sa.text(tgdef))

    # Restore inbound FKs onto companies(company_id)
    for table_name, conname, condef in inbound_fks:
        clean_tbl = table_name.replace("public.", "")
        bind.execute(
            sa.text(f"ALTER TABLE {_ident(clean_tbl)} ADD CONSTRAINT {_ident(conname)} {condef}")
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "is_active" not in user_cols:
            op.add_column(
                "users",
                sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=True),
            )

    if "companies" in existing_tables and is_pg:
        comp_cols = {c["name"] for c in inspector.get_columns("companies")}
        if "contact_phone" not in comp_cols:
            op.add_column("companies", sa.Column("contact_phone", sa.String(100), nullable=True))
        if "address" not in comp_cols:
            op.add_column("companies", sa.Column("address", sa.String(500), nullable=True))
        if "is_active" not in comp_cols:
            op.add_column(
                "companies",
                sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
            )

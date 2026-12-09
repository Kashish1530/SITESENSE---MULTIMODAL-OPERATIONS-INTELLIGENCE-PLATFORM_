"""Remove token_version, add company_name, and arrange users columns in clean logical order."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g2b3c4d5e6f7"
down_revision: Union[str, None] = "f1a2b3c4d502"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "users" not in existing_tables:
        return

    is_pg = "postgres" in bind.dialect.name.lower()
    user_cols = {c["name"] for c in inspector.get_columns("users")}

    if not is_pg:
        if "company_name" not in user_cols:
            op.add_column("users", sa.Column("company_name", sa.String(length=255), nullable=True))
            if "companies" in existing_tables and "company_id" in user_cols:
                comp_rows = bind.execute(sa.text("SELECT id, name FROM companies")).fetchall()
                for cid, cname in comp_rows:
                    bind.execute(
                        sa.text("UPDATE users SET company_name = :cname WHERE company_id = :cid"),
                        {"cname": cname, "cid": cid},
                    )
        if "token_version" in user_cols:
            op.drop_column("users", "token_version")
        return

    # PostgreSQL: rebuild users table with clean logical column ordering while preserving
    # every sequence value, index, and inbound foreign key constraint across the schema.
    inbound_fks = bind.execute(
        sa.text(
            "SELECT conrelid::regclass::text AS table_name, conname, pg_get_constraintdef(oid) AS condef "
            "FROM pg_constraint "
            "WHERE confrelid = 'users'::regclass AND contype = 'f' "
            "ORDER BY conrelid::regclass::text, conname"
        )
    ).fetchall()

    seq_row = bind.execute(
        sa.text("SELECT pg_get_serial_sequence('users', 'serial_no')")
    ).scalar()
    has_seq = bool(seq_row)

    company_name_select = (
        "u.company_name"
        if "company_name" in user_cols
        else ("c.name" if "companies" in existing_tables else "NULL::varchar(255)")
    )
    join_companies = (
        "LEFT JOIN companies c ON u.company_id = c.id"
        if "companies" in existing_tables and "company_id" in user_cols
        else ""
    )
    serial_default = f"DEFAULT nextval('{seq_row}'::regclass)" if has_seq else ""

    bind.execute(
        sa.text(
            f"""
            CREATE TABLE users_reordered (
                serial_no INTEGER NOT NULL {serial_default},
                user_id UUID NOT NULL DEFAULT gen_random_uuid(),
                first_name VARCHAR(100),
                last_name VARCHAR(100),
                email VARCHAR(255) NOT NULL,
                hashed_password VARCHAR(255),
                gender VARCHAR(20),
                role VARCHAR(50) NOT NULL DEFAULT 'field',
                supervision VARCHAR(255),
                company_id UUID,
                company_name VARCHAR(255),
                site_id UUID,
                country VARCHAR(100),
                state VARCHAR(100),
                city VARCHAR(100),
                pincode VARCHAR(20),
                is_active BOOLEAN DEFAULT true,
                last_login_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (serial_no),
                UNIQUE (user_id),
                UNIQUE (email)
            )
            """
        )
    )

    bind.execute(
        sa.text(
            f"""
            INSERT INTO users_reordered (
                serial_no, user_id, first_name, last_name, email, hashed_password, gender,
                role, supervision, company_id, company_name, site_id,
                country, state, city, pincode,
                is_active, last_login_at, created_at, updated_at
            )
            SELECT
                u.serial_no,
                u.user_id,
                u.first_name,
                u.last_name,
                u.email,
                u.hashed_password,
                u.gender,
                u.role,
                u.supervision,
                u.company_id,
                {company_name_select},
                u.site_id,
                u.country,
                u.state,
                u.city,
                u.pincode,
                u.is_active,
                u.last_login_at,
                u.created_at,
                u.updated_at
            FROM users u
            {join_companies}
            ORDER BY u.serial_no ASC
            """
        )
    )

    for tbl_name, con_name, _con_def in inbound_fks:
        bind.execute(
            sa.text(f"ALTER TABLE {tbl_name} DROP CONSTRAINT {_ident(con_name)}")
        )

    if has_seq:
        bind.execute(sa.text(f"ALTER SEQUENCE {seq_row} OWNED BY NONE"))

    bind.execute(sa.text("DROP TABLE users"))
    bind.execute(sa.text("ALTER TABLE users_reordered RENAME TO users"))

    bind.execute(sa.text("ALTER TABLE users RENAME CONSTRAINT users_reordered_pkey TO users_pkey"))
    bind.execute(sa.text("ALTER TABLE users RENAME CONSTRAINT users_reordered_user_id_key TO users_user_id_key"))
    bind.execute(sa.text("ALTER TABLE users RENAME CONSTRAINT users_reordered_email_key TO users_email_key"))

    if has_seq:
        bind.execute(sa.text(f"ALTER SEQUENCE {seq_row} OWNED BY users.serial_no"))
        bind.execute(
            sa.text(
                f"SELECT setval('{seq_row}', GREATEST(COALESCE((SELECT MAX(serial_no) FROM users), 0), 1), true)"
            )
        )

    bind.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_users_company_id ON users (company_id)"))
    if "sites" in existing_tables:
        bind.execute(
            sa.text(
                "ALTER TABLE users ADD CONSTRAINT users_site_id_fkey "
                "FOREIGN KEY (site_id) REFERENCES sites(site_id) ON DELETE SET NULL"
            )
        )
    if "companies" in existing_tables:
        bind.execute(
            sa.text(
                "ALTER TABLE users ADD CONSTRAINT fk_users_company_id_companies "
                "FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE SET NULL"
            )
        )

    for tbl_name, con_name, con_def in inbound_fks:
        bind.execute(
            sa.text(f"ALTER TABLE {tbl_name} ADD CONSTRAINT {_ident(con_name)} {con_def}")
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return

    user_cols = {c["name"] for c in inspector.get_columns("users")}
    if "token_version" not in user_cols:
        op.add_column(
            "users",
            sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
        )
    if "company_name" in user_cols:
        op.drop_column("users", "company_name")

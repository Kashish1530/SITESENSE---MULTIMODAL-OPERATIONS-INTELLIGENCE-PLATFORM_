"""Rename companies.id to company_id, drop users.site_id, and shift all FKs to the end of every table."""

import re
from typing import Dict, List, Sequence, Set, Tuple, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h3c4d5e6f7a8"
down_revision: Union[str, None] = "g2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_NEXTVAL_RE = re.compile(r"nextval\('([^']+)'::regclass\)")


def _ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _table_fks(bind, table_name: str) -> List[Tuple[str, str, str]]:
    rows = bind.execute(
        sa.text(
            """
            SELECT conname, kcu.column_name, pg_get_constraintdef(c.oid, true)
            FROM pg_constraint c
            JOIN pg_class rel ON rel.oid = c.conrelid
            JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
            JOIN information_schema.key_column_usage kcu
              ON kcu.constraint_name = c.conname
             AND kcu.table_schema = nsp.nspname
             AND kcu.table_name = rel.relname
            WHERE nsp.nspname = 'public'
              AND rel.relname = :t
              AND c.contype = 'f'
            ORDER BY conname
            """
        ),
        {"t": table_name},
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def _rebuild_postgres_table_order(
    bind,
    table_name: str,
    ordered_cols: List[str],
    triggers: List[Tuple[str, str]],
) -> None:
    col_rows = bind.execute(
        sa.text(
            """
            SELECT a.attname,
                   pg_catalog.format_type(a.atttypid, a.atttypmod) AS col_type,
                   a.attnotnull,
                   pg_get_expr(ad.adbin, ad.adrelid) AS col_default
            FROM pg_attribute a
            JOIN pg_class c ON c.oid = a.attrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            LEFT JOIN pg_attrdef ad ON ad.adrelid = a.attrelid AND ad.adnum = a.attnum
            WHERE n.nspname = 'public'
              AND c.relname = :t
              AND a.attnum > 0
              AND NOT a.attisdropped
            ORDER BY a.attnum
            """
        ),
        {"t": table_name},
    ).fetchall()
    col_meta: Dict[str, Tuple[str, bool, Union[str, None]]] = {
        r[0]: (r[1], bool(r[2]), r[3]) for r in col_rows
    }

    # Capture non-FK table constraints (PK, UNIQUE, CHECK; NOT NULL comes cleanly from column DDL)
    constraints = bind.execute(
        sa.text(
            """
            SELECT conname, contype, pg_get_constraintdef(oid, true)
            FROM pg_constraint
            WHERE conrelid = (:qname)::regclass
              AND contype IN ('p', 'u', 'c')
            ORDER BY CASE contype WHEN 'p' THEN 0 WHEN 'u' THEN 1 ELSE 2 END, conname
            """
        ),
        {"qname": f"public.{table_name}"},
    ).fetchall()

    # Capture standalone indexes (excluding constraint-backing indexes)
    standalone_indexes = bind.execute(
        sa.text(
            """
            SELECT i.relname AS index_name, pg_get_indexdef(idx.indexrelid) AS index_def
            FROM pg_index idx
            JOIN pg_class i ON i.oid = idx.indexrelid
            JOIN pg_class t ON t.oid = idx.indrelid
            JOIN pg_namespace n ON n.oid = t.relnamespace
            LEFT JOIN pg_constraint c ON c.conindid = idx.indexrelid
            WHERE n.nspname = 'public'
              AND t.relname = :t
              AND c.oid IS NULL
            ORDER BY i.relname
            """
        ),
        {"t": table_name},
    ).fetchall()

    # Track sequences linked to serial/default columns
    seq_links: List[Tuple[str, str]] = []
    for col_name in ordered_cols:
        col_default = col_meta[col_name][2]
        seq_name = bind.execute(
            sa.text("SELECT pg_get_serial_sequence(:qname, :c)"),
            {"qname": f"public.{table_name}", "c": col_name},
        ).scalar()
        if not seq_name and col_default:
            m = _NEXTVAL_RE.search(col_default)
            if m:
                seq_name = m.group(1)
        if seq_name:
            seq_links.append((col_name, seq_name))

    tmp_table = f"{table_name}__fk_tmp"
    col_defs: List[str] = []
    for col_name in ordered_cols:
        col_type, not_null, col_default = col_meta[col_name]
        parts = [_ident(col_name), col_type]
        if col_default is not None:
            parts.append(f"DEFAULT {col_default}")
        if not_null:
            parts.append("NOT NULL")
        col_defs.append(" ".join(parts))

    quoted_cols = ", ".join(_ident(c) for c in ordered_cols)
    src_count = int(bind.execute(sa.text(f"SELECT count(*) FROM {_ident(table_name)}")).scalar() or 0)

    bind.execute(sa.text(f"DROP TABLE IF EXISTS {_ident(tmp_table)}"))
    bind.execute(sa.text(f"CREATE TABLE {_ident(tmp_table)} ({', '.join(col_defs)})"))
    bind.execute(
        sa.text(
            f"INSERT INTO {_ident(tmp_table)} ({quoted_cols}) "
            f"SELECT {quoted_cols} FROM {_ident(table_name)}"
        )
    )
    dst_count = int(bind.execute(sa.text(f"SELECT count(*) FROM {_ident(tmp_table)}")).scalar() or 0)
    if dst_count != src_count:
        raise RuntimeError(
            f"Row count mismatch while reordering {table_name}: src={src_count}, dst={dst_count}"
        )

    for _col_name, seq_name in seq_links:
        bind.execute(sa.text(f"ALTER SEQUENCE {seq_name} OWNED BY NONE"))

    bind.execute(sa.text(f"DROP TABLE {_ident(table_name)}"))
    bind.execute(sa.text(f"ALTER TABLE {_ident(tmp_table)} RENAME TO {_ident(table_name)}"))

    for conname, _contype, condef in constraints:
        bind.execute(
            sa.text(f"ALTER TABLE {_ident(table_name)} ADD CONSTRAINT {_ident(conname)} {condef}")
        )

    for _index_name, index_def in standalone_indexes:
        bind.execute(sa.text(index_def))

    for col_name, seq_name in seq_links:
        bind.execute(
            sa.text(f"ALTER SEQUENCE {seq_name} OWNED BY {_ident(table_name)}.{_ident(col_name)}")
        )
        max_val = int(
            bind.execute(
                sa.text(f"SELECT COALESCE(MAX({_ident(col_name)}), 0) FROM {_ident(table_name)}")
            ).scalar()
            or 0
        )
        bind.execute(
            sa.text(
                f"SELECT setval('{seq_name}', :val, :is_called)"
            ),
            {"val": max(max_val, 1), "is_called": max_val > 0},
        )

    for _tgname, tgdef in triggers:
        bind.execute(sa.text(tgdef))


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if not is_pg:
        if "companies" in existing_tables:
            comp_cols = {c["name"] for c in inspector.get_columns("companies")}
            if "id" in comp_cols and "company_id" not in comp_cols:
                op.alter_column("companies", "id", new_column_name="company_id")
        if "users" in existing_tables:
            user_cols = {c["name"] for c in inspector.get_columns("users")}
            if "site_id" in user_cols:
                op.drop_column("users", "site_id")
        return

    # 1. Rename companies.id -> companies.company_id (PostgreSQL automatically updates referencing FKs)
    if "companies" in existing_tables:
        comp_cols = {c["name"] for c in inspector.get_columns("companies")}
        if "id" in comp_cols and "company_id" not in comp_cols:
            bind.execute(sa.text("ALTER TABLE companies RENAME COLUMN id TO company_id"))

    # 2. Ensure all users.site_id values exist in site_memberships and company links, then drop users.site_id
    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "site_id" in user_cols:
            if "site_memberships" in existing_tables:
                bind.execute(
                    sa.text(
                        """
                        INSERT INTO site_memberships (id, user_id, site_id, created_at)
                        SELECT gen_random_uuid(), u.user_id, u.site_id, NOW()
                        FROM users u
                        WHERE u.site_id IS NOT NULL
                          AND EXISTS (SELECT 1 FROM sites s WHERE s.site_id = u.site_id)
                          AND NOT EXISTS (
                              SELECT 1 FROM site_memberships sm
                              WHERE sm.user_id = u.user_id AND sm.site_id = u.site_id
                          )
                        """
                    )
                )
            if "sites" in existing_tables and "companies" in existing_tables:
                bind.execute(
                    sa.text(
                        """
                        UPDATE users u
                        SET company_id = s.company_id,
                            company_name = COALESCE(u.company_name, c.name)
                        FROM sites s
                        LEFT JOIN companies c ON c.company_id = s.company_id
                        WHERE u.site_id = s.site_id
                          AND u.company_id IS NULL
                          AND s.company_id IS NOT NULL
                        """
                    )
                )
            bind.execute(sa.text("ALTER TABLE users DROP COLUMN site_id"))

    # 3. Link account_setup_tokens.company_id -> companies(company_id) and ocr_*.report_id -> ocr_reports(report_id)
    if "account_setup_tokens" in existing_tables and "companies" in existing_tables:
        tok_cols = {c["name"] for c in inspector.get_columns("account_setup_tokens")}
        if "company_id" in tok_cols:
            bind.execute(
                sa.text(
                    """
                    UPDATE account_setup_tokens t
                    SET company_id = NULL
                    WHERE t.company_id IS NOT NULL
                      AND NOT EXISTS (SELECT 1 FROM companies c WHERE c.company_id = t.company_id)
                    """
                )
            )
            existing_tok_fks = {fk[0] for fk in _table_fks(bind, "account_setup_tokens")}
            if "fk_account_setup_tokens_company_id" not in existing_tok_fks and not any(
                fk[1] == "company_id" for fk in _table_fks(bind, "account_setup_tokens")
            ):
                bind.execute(
                    sa.text(
                        "ALTER TABLE account_setup_tokens "
                        "ADD CONSTRAINT fk_account_setup_tokens_company_id "
                        "FOREIGN KEY (company_id) REFERENCES companies(company_id) ON DELETE SET NULL"
                    )
                )
            bind.execute(
                sa.text(
                    "CREATE INDEX IF NOT EXISTS ix_account_setup_tokens_company_id "
                    "ON account_setup_tokens (company_id)"
                )
            )

    if "ocr_reports" in existing_tables:
        for ocr_child in (
            "ocr_compliance_checks",
            "ocr_entities",
            "ocr_genai_contexts",
            "ocr_review_queue",
        ):
            if ocr_child not in existing_tables:
                continue
            existing_ocr_fks = _table_fks(bind, ocr_child)
            if not any(fk[1] == "report_id" for fk in existing_ocr_fks):
                bind.execute(
                    sa.text(
                        f"DELETE FROM {_ident(ocr_child)} t "
                        "WHERE NOT EXISTS (SELECT 1 FROM ocr_reports r WHERE r.report_id = t.report_id)"
                    )
                )
                bind.execute(
                    sa.text(
                        f"ALTER TABLE {_ident(ocr_child)} "
                        f"ADD CONSTRAINT {_ident(f'fk_{ocr_child}_report_id')} "
                        "FOREIGN KEY (report_id) REFERENCES ocr_reports(report_id) ON DELETE CASCADE"
                    )
                )

    # 4. Snapshot ALL foreign keys and triggers across public schema before rebuilding table column orders
    all_fks = bind.execute(
        sa.text(
            """
            SELECT rel.relname AS table_name,
                   c.conname AS conname,
                   pg_get_constraintdef(c.oid, true) AS condef
            FROM pg_constraint c
            JOIN pg_class rel ON rel.oid = c.conrelid
            JOIN pg_namespace nsp ON nsp.oid = rel.relnamespace
            WHERE nsp.nspname = 'public'
              AND c.contype = 'f'
            ORDER BY rel.relname, c.conname
            """
        )
    ).fetchall()

    triggers_by_table: Dict[str, List[Tuple[str, str]]] = {}
    for row in bind.execute(
        sa.text(
            """
            SELECT c.relname, t.tgname, pg_get_triggerdef(t.oid, true)
            FROM pg_trigger t
            JOIN pg_class c ON c.oid = t.tgrelid
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public'
              AND NOT t.tgisinternal
            ORDER BY c.relname, t.tgname
            """
        )
    ).fetchall():
        triggers_by_table.setdefault(row[0], []).append((row[1], row[2]))

    tables = [
        r[0]
        for r in bind.execute(
            sa.text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename <> 'alembic_version' ORDER BY tablename"
            )
        ).fetchall()
    ]

    fk_cols_by_table: Dict[str, Set[str]] = {}
    for tbl in tables:
        fk_cols_by_table[tbl] = {fk[1] for fk in _table_fks(bind, tbl)}

    rebuild_targets: Dict[str, List[str]] = {}
    for tbl in tables:
        cur_cols = [
            r[0]
            for r in bind.execute(
                sa.text(
                    """
                    SELECT a.attname
                    FROM pg_attribute a
                    JOIN pg_class c ON c.oid = a.attrelid
                    JOIN pg_namespace n ON n.oid = c.relnamespace
                    WHERE n.nspname = 'public'
                      AND c.relname = :t
                      AND a.attnum > 0
                      AND NOT a.attisdropped
                    ORDER BY a.attnum
                    """
                ),
                {"t": tbl},
            ).fetchall()
        ]
        fk_set = fk_cols_by_table.get(tbl, set())
        if tbl == "companies":
            preferred = [
                "company_id",
                "name",
                "code",
                "industry",
                "contact_person",
                "contact_email",
                "contact_phone",
                "address",
                "is_active",
                "created_at",
                "updated_at",
            ]
            target_cols = [c for c in preferred if c in cur_cols] + [
                c for c in cur_cols if c not in preferred
            ]
        else:
            target_cols = [c for c in cur_cols if c not in fk_set] + [
                c for c in cur_cols if c in fk_set
            ]

        if target_cols != cur_cols:
            rebuild_targets[tbl] = target_cols

    if not rebuild_targets:
        return

    # Drop ALL FKs cleanly before table swaps so referenced PK/UNIQUE tables can be recreated in place
    for tbl_name, con_name, _con_def in all_fks:
        bind.execute(
            sa.text(f"ALTER TABLE {_ident(tbl_name)} DROP CONSTRAINT {_ident(con_name)}")
        )

    for tbl in sorted(rebuild_targets.keys()):
        _rebuild_postgres_table_order(
            bind,
            tbl,
            rebuild_targets[tbl],
            triggers_by_table.get(tbl, []),
        )

    # Restore EVERY foreign key constraint across public schema
    for tbl_name, con_name, con_def in all_fks:
        bind.execute(
            sa.text(
                f"ALTER TABLE {_ident(tbl_name)} ADD CONSTRAINT {_ident(con_name)} {con_def}"
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())
    if "users" in existing_tables:
        user_cols = {c["name"] for c in inspector.get_columns("users")}
        if "site_id" not in user_cols:
            op.add_column("users", sa.Column("site_id", sa.Uuid(as_uuid=True), nullable=True))
    if "companies" in existing_tables:
        comp_cols = {c["name"] for c in inspector.get_columns("companies")}
        if "company_id" in comp_cols and "id" not in comp_cols:
            op.alter_column("companies", "company_id", new_column_name="id")

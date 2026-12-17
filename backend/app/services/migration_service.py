"""Multi-site schema migration, lossless site_id backfill, and legacy single-site DB consolidation (Feature 1.7)."""

import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.agent_review import Review
from app.models.computer_vision import Detection, ZoneConfig
from app.models.inspections_media import Inspection, Media
from app.models.knowledge_compliance import Finding, Rule
from app.models.system import Report
from app.models.users_sites import Company, Site, User

MULTI_SITE_OWNED_TABLES = (
    "media",
    "detections",
    "findings",
    "reports",
    "reviews",
)

MULTI_COMPANY_TOPOLOGY: List[Dict[str, Any]] = [
    {
        "code": "APEX",
        "name": "Apex Logistics Group",
        "industry": "warehouse",
        "sites": [
            {"name": "Apex Central Logistics & Fulfilment Hub", "type": "warehouse", "city": "London", "state": "Greater London", "country": "United Kingdom"},
            {"name": "Apex West Coast Fulfilment Center", "type": "warehouse", "city": "Oakland", "state": "California", "country": "United States"},
            {"name": "Apex Midwest Cross-Dock Depot", "type": "warehouse", "city": "Chicago", "state": "Illinois", "country": "United States"},
        ],
    },
    {
        "code": "SKYLINE",
        "name": "Skyline Construction Corp",
        "industry": "construction",
        "sites": [
            {"name": "Skyline Horizon Commercial Tower", "type": "construction", "city": "Manchester", "state": "Greater Manchester", "country": "United Kingdom"},
            {"name": "Skyline Harbour Bridge Annex", "type": "construction", "city": "Liverpool", "state": "Merseyside", "country": "United Kingdom"},
            {"name": "Skyline Tech Park Block B", "type": "construction", "city": "Birmingham", "state": "West Midlands", "country": "United Kingdom"},
        ],
    },
    {
        "code": "VANGUARD",
        "name": "Vanguard Manufacturing Ltd",
        "industry": "construction",
        "sites": [
            {"name": "Vanguard Detroit Assembly Plant", "type": "construction", "city": "Detroit", "state": "Michigan", "country": "United States"},
            {"name": "Vanguard Austin Precision Foundry", "type": "construction", "city": "Austin", "state": "Texas", "country": "United States"},
            {"name": "Vanguard Sheffield Robotics Works", "type": "construction", "city": "Sheffield", "state": "South Yorkshire", "country": "United Kingdom"},
        ],
    },
    {
        "code": "METRO",
        "name": "Metro Retail Holdings",
        "industry": "warehouse",
        "sites": [
            {"name": "Metro Downtown Flagship Store", "type": "warehouse", "city": "New York", "state": "New York", "country": "United States"},
            {"name": "Metro Eastside Supercenter", "type": "warehouse", "city": "Boston", "state": "Massachusetts", "country": "United States"},
            {"name": "Metro Leeds Retail Megastore", "type": "warehouse", "city": "Leeds", "state": "West Yorkshire", "country": "United Kingdom"},
        ],
    },
    {
        "code": "CFD",
        "name": "Continental Freight Depots",
        "industry": "warehouse",
        "sites": [
            {"name": "Continental Rotterdam Rail Terminal", "type": "warehouse", "city": "Rotterdam", "state": "South Holland", "country": "Netherlands"},
            {"name": "Continental Hamburg Port Yard", "type": "warehouse", "city": "Hamburg", "state": "Hamburg", "country": "Germany"},
            {"name": "Continental Antwerp Cold Storage", "type": "warehouse", "city": "Antwerp", "state": "Flanders", "country": "Belgium"},
        ],
    },
]


def _as_uuid(val: Any) -> Optional[uuid.UUID]:
    if val is None or val == "":
        return None
    if isinstance(val, uuid.UUID):
        return val
    return uuid.UUID(str(val))


def _parse_json_val(val: Any, default: Any) -> Any:
    if val is None:
        return default
    if isinstance(val, (dict, list)):
        return val
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return default


def _parse_dt(val: Any) -> datetime:
    if isinstance(val, datetime):
        return val
    if isinstance(val, str) and val.strip():
        try:
            return datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            pass
    return datetime.now(timezone.utc)


class MultiSiteMigrationService:
    """Provides idempotent in-place backfill and legacy one-DB-per-site -> multi-site consolidation."""

    @classmethod
    def ensure_multi_site_schema_and_backfill(
        cls, target_engine: Engine
    ) -> Dict[str, Any]:
        """
        Idempotently ensure `site_id` ownership columns and indexes exist on:
        inspections, media, detections, findings, reports, and reviews,
        and backfill NULL `site_id` values from parent inspections/media losslessly.
        """
        inspector = sa_inspect(target_engine)
        existing_tables = set(inspector.get_table_names())
        is_pg = "postgres" in target_engine.dialect.name.lower()

        if "companies" not in existing_tables:
            Company.__table__.create(bind=target_engine, checkfirst=True)
            existing_tables.add("companies")

        added_columns: List[str] = []
        with target_engine.begin() as conn:
            if "sites" in existing_tables:
                site_cols = {c["name"] for c in inspector.get_columns("sites")}
                if "company_id" not in site_cols:
                    if is_pg:
                        conn.execute(
                            text(
                                "ALTER TABLE sites ADD COLUMN IF NOT EXISTS company_id UUID REFERENCES companies(id) ON DELETE SET NULL"
                            )
                        )
                    else:
                        conn.execute(
                            text("ALTER TABLE sites ADD COLUMN company_id CHAR(36)")
                        )
                    added_columns.append("sites.company_id")
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_sites_company_id ON sites (company_id)")
                )

            for tbl in MULTI_SITE_OWNED_TABLES:
                if tbl not in existing_tables:
                    continue
                cols = {c["name"] for c in inspector.get_columns(tbl)}
                if "site_id" not in cols:
                    if is_pg:
                        conn.execute(
                            text(
                                f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS site_id UUID REFERENCES sites(site_id) ON DELETE CASCADE"
                            )
                        )
                    else:
                        conn.execute(
                            text(f"ALTER TABLE {tbl} ADD COLUMN site_id CHAR(36)")
                        )
                    added_columns.append(f"{tbl}.site_id")

                idx_name = f"ix_{tbl}_site_id"
                conn.execute(
                    text(f"CREATE INDEX IF NOT EXISTS {idx_name} ON {tbl} (site_id)")
                )

            if "policies" in existing_tables:
                pol_cols = {c["name"] for c in inspector.get_columns("policies")}
                if "company_id" not in pol_cols:
                    if is_pg:
                        conn.execute(
                            text(
                                "ALTER TABLE policies ADD COLUMN IF NOT EXISTS company_id UUID REFERENCES companies(company_id) ON DELETE SET NULL"
                            )
                        )
                    else:
                        conn.execute(
                            text("ALTER TABLE policies ADD COLUMN company_id CHAR(36)")
                        )
                    added_columns.append("policies.company_id")
                conn.execute(
                    text("CREATE INDEX IF NOT EXISTS ix_policies_company_id ON policies (company_id)")
                )
                if "sites" in existing_tables:
                    needs_policy_backfill = (
                        "site_id" in pol_cols
                        and conn.execute(
                            text(
                                "SELECT 1 FROM policies WHERE company_id IS NULL AND site_id IS NOT NULL LIMIT 1"
                            )
                        ).first() is not None
                    )
                    if needs_policy_backfill:
                        if is_pg:
                            conn.execute(
                                text(
                                    """
                                    UPDATE policies p
                                    SET company_id = s.company_id
                                    FROM sites s
                                    WHERE p.site_id = s.site_id
                                      AND p.company_id IS NULL
                                      AND s.company_id IS NOT NULL
                                    """
                                )
                            )
                        else:
                            conn.execute(
                                text(
                                    """
                                    UPDATE policies
                                    SET company_id = (
                                        SELECT s.company_id FROM sites s
                                        WHERE s.site_id = policies.site_id
                                    )
                                    WHERE company_id IS NULL
                                      AND site_id IS NOT NULL
                                    """
                                )
                            )

                # Policies are company-owned and may cover multiple company
                # sites. Retire the legacy single-site column after preserving
                # any company ownership that can be resolved from its site.
                if is_pg and "site_id" in pol_cols:
                    unresolved = conn.execute(
                        text(
                            "SELECT 1 FROM public.policies "
                            "WHERE company_id IS NULL AND site_id IS NOT NULL LIMIT 1"
                        )
                    ).first()
                    if unresolved is None:
                        for fk in inspector.get_foreign_keys("policies", schema="public"):
                            if "site_id" in (fk.get("constrained_columns") or []):
                                fk_name = (fk.get("name") or "").replace('"', '""')
                                if fk_name:
                                    conn.exec_driver_sql(
                                        f'ALTER TABLE public.policies DROP CONSTRAINT IF EXISTS "{fk_name}"'
                                    )
                        for index in inspector.get_indexes("policies", schema="public"):
                            if "site_id" in (index.get("column_names") or []):
                                index_name = (index.get("name") or "").replace('"', '""')
                                if index_name:
                                    conn.exec_driver_sql(
                                        f'DROP INDEX IF EXISTS public."{index_name}"'
                                    )
                        conn.execute(text("ALTER TABLE public.policies DROP COLUMN IF EXISTS site_id"))
                        added_columns.append("policies.site_id (removed)")

                if "is_active" not in pol_cols:
                    conn.execute(
                        text(
                            "ALTER TABLE policies ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true"
                            if is_pg
                            else "ALTER TABLE policies ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"
                        )
                    )
                    added_columns.append("policies.is_active")

            if "users" in existing_tables:
                usr_cols = {c["name"] for c in inspector.get_columns("users")}
                if "is_active" not in usr_cols:
                    conn.execute(
                        text(
                            "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT true"
                            if is_pg
                            else "ALTER TABLE users ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT 1"
                        )
                    )
                    added_columns.append("users.is_active")
                if "user_context_archive" in usr_cols:
                    if is_pg:
                        conn.execute(text("ALTER TABLE public.users DROP COLUMN IF EXISTS user_context_archive"))
                    else:
                        conn.execute(text("ALTER TABLE users DROP COLUMN user_context_archive"))
                    added_columns.append("users.user_context_archive (removed)")

            existing_views = set(inspector.get_view_names())
            for legacy_tbl in (
                "agent_tool_calls",
                "agent_runs",
                "account_setup_tokens",
                "user_memory",
                "site_memory",
                "site_memberships",
            ):
                if legacy_tbl in existing_views:
                    conn.execute(
                        text(
                            f"DROP VIEW IF EXISTS public.{legacy_tbl} CASCADE"
                            if is_pg
                            else f"DROP VIEW IF EXISTS {legacy_tbl}"
                        )
                    )
                    added_columns.append(f"{legacy_tbl} view (removed)")
                elif legacy_tbl in existing_tables:
                    conn.execute(
                        text(
                            f"DROP TABLE IF EXISTS public.{legacy_tbl} CASCADE"
                            if is_pg
                            else f"DROP TABLE IF EXISTS {legacy_tbl}"
                        )
                    )
                    added_columns.append(f"{legacy_tbl} (removed)")

            counts = cls.backfill_site_ids_in_connection(
                conn, existing_tables=existing_tables, is_pg=is_pg
            )

        return {
            "added_columns": added_columns,
            "backfilled": counts,
        }

    @staticmethod
    def backfill_site_ids_in_connection(
        conn: Connection,
        *,
        existing_tables: Optional[set] = None,
        is_pg: Optional[bool] = None,
    ) -> Dict[str, int]:
        """Backfill NULL site_id values in existing tables without altering non-NULL values."""
        if existing_tables is None:
            existing_tables = set(sa_inspect(conn).get_table_names())
        if is_pg is None:
            is_pg = "postgres" in conn.dialect.name.lower()

        backfilled: Dict[str, int] = {t: 0 for t in MULTI_SITE_OWNED_TABLES}

        # 1. media.site_id <- inspections.site_id
        if {"media", "inspections"}.issubset(existing_tables):
            sql = (
                """
                UPDATE media m
                SET site_id = i.site_id
                FROM inspections i
                WHERE m.inspection_id = i.inspection_id
                  AND m.site_id IS NULL
                """
                if is_pg
                else """
                UPDATE media
                SET site_id = (
                    SELECT i.site_id FROM inspections i
                    WHERE i.inspection_id = media.inspection_id
                )
                WHERE site_id IS NULL
                  AND EXISTS (
                    SELECT 1 FROM inspections i WHERE i.inspection_id = media.inspection_id
                  )
                """
            )
            res = conn.execute(text(sql))
            backfilled["media"] = max(0, res.rowcount or 0)

        # 2. detections.site_id <- media.site_id / inspections.site_id
        if {"detections", "media"}.issubset(existing_tables):
            sql = (
                """
                UPDATE detections d
                SET site_id = COALESCE(m.site_id, i.site_id)
                FROM media m
                LEFT JOIN inspections i ON i.inspection_id = m.inspection_id
                WHERE d.media_id = m.media_id
                  AND d.site_id IS NULL
                  AND COALESCE(m.site_id, i.site_id) IS NOT NULL
                """
                if is_pg
                else """
                UPDATE detections
                SET site_id = COALESCE(
                    (SELECT m.site_id FROM media m WHERE m.media_id = detections.media_id),
                    (
                        SELECT i.site_id FROM media m
                        JOIN inspections i ON i.inspection_id = m.inspection_id
                        WHERE m.media_id = detections.media_id
                    )
                )
                WHERE site_id IS NULL
                """
            )
            res = conn.execute(text(sql))
            backfilled["detections"] = max(0, res.rowcount or 0)

        # 3. findings.site_id <- inspections.site_id / media.site_id
        if {"findings", "inspections"}.issubset(existing_tables):
            sql = (
                """
                UPDATE findings f
                SET site_id = COALESCE(i.site_id, m.site_id)
                FROM inspections i
                LEFT JOIN media m ON m.inspection_id = i.inspection_id
                WHERE f.inspection_id = i.inspection_id
                  AND f.site_id IS NULL
                  AND COALESCE(i.site_id, m.site_id) IS NOT NULL
                """
                if is_pg
                else """
                UPDATE findings
                SET site_id = (
                    SELECT i.site_id FROM inspections i
                    WHERE i.inspection_id = findings.inspection_id
                )
                WHERE site_id IS NULL
                  AND EXISTS (
                    SELECT 1 FROM inspections i WHERE i.inspection_id = findings.inspection_id
                  )
                """
            )
            res = conn.execute(text(sql))
            backfilled["findings"] = max(0, res.rowcount or 0)

        # 4. reports.site_id <- inspections.site_id
        if {"reports", "inspections"}.issubset(existing_tables):
            sql = (
                """
                UPDATE reports r
                SET site_id = i.site_id
                FROM inspections i
                WHERE r.inspection_id = i.inspection_id
                  AND r.site_id IS NULL
                """
                if is_pg
                else """
                UPDATE reports
                SET site_id = (
                    SELECT i.site_id FROM inspections i
                    WHERE i.inspection_id = reports.inspection_id
                )
                WHERE site_id IS NULL
                  AND EXISTS (
                    SELECT 1 FROM inspections i WHERE i.inspection_id = reports.inspection_id
                  )
                """
            )
            res = conn.execute(text(sql))
            backfilled["reports"] = max(0, res.rowcount or 0)

        # 5. reviews.site_id <- inspections.site_id / findings.site_id / detections.site_id / extractions->media.site_id
        if "reviews" in existing_tables and "inspections" in existing_tables:
            sql_insp = (
                """
                UPDATE reviews r
                SET site_id = i.site_id
                FROM inspections i
                WHERE r.inspection_id = i.inspection_id
                  AND r.site_id IS NULL
                """
                if is_pg
                else """
                UPDATE reviews
                SET site_id = (
                    SELECT i.site_id FROM inspections i
                    WHERE i.inspection_id = reviews.inspection_id
                )
                WHERE site_id IS NULL
                  AND inspection_id IS NOT NULL
                  AND EXISTS (
                    SELECT 1 FROM inspections i WHERE i.inspection_id = reviews.inspection_id
                  )
                """
            )
            res = conn.execute(text(sql_insp))
            count_reviews = max(0, res.rowcount or 0)

            if "findings" in existing_tables:
                sql_find = (
                    """
                    UPDATE reviews r
                    SET site_id = f.site_id
                    FROM findings f
                    WHERE r.item_type = 'finding'
                      AND r.item_id = f.findings_id
                      AND r.site_id IS NULL
                      AND f.site_id IS NOT NULL
                    """
                    if is_pg
                    else """
                    UPDATE reviews
                    SET site_id = (
                        SELECT f.site_id FROM findings f WHERE f.findings_id = reviews.item_id
                    )
                    WHERE item_type = 'finding' AND site_id IS NULL
                    """
                )
                res_f = conn.execute(text(sql_find))
                count_reviews += max(0, res_f.rowcount or 0)

            if "detections" in existing_tables:
                det_cols = {c["name"] for c in sa_inspect(conn).get_columns("detections")}
                det_pk_col = (
                    "id"
                    if "id" in det_cols
                    else ("detection_id" if "detection_id" in det_cols else ("detections_id" if "detections_id" in det_cols else None))
                )
                if det_pk_col:
                    sql_det = (
                        f"""
                        UPDATE reviews r
                        SET site_id = d.site_id
                        FROM detections d
                        WHERE r.item_type = 'detection'
                          AND r.item_id = d.{det_pk_col}
                          AND r.site_id IS NULL
                          AND d.site_id IS NOT NULL
                        """
                        if is_pg
                        else f"""
                        UPDATE reviews
                        SET site_id = (
                            SELECT d.site_id FROM detections d WHERE d.{det_pk_col} = reviews.item_id
                        )
                        WHERE item_type = 'detection' AND site_id IS NULL
                        """
                    )
                    res_d = conn.execute(text(sql_det))
                    count_reviews += max(0, res_d.rowcount or 0)

            if {"extractions", "media"}.issubset(existing_tables):
                ext_cols = {c["name"] for c in sa_inspect(conn).get_columns("extractions")}
                ext_pk_col = "id" if "id" in ext_cols else ("extractions_id" if "extractions_id" in ext_cols else None)
                if ext_pk_col:
                    sql_ext = (
                        f"""
                        UPDATE reviews r
                        SET site_id = m.site_id
                        FROM extractions e
                        JOIN media m ON m.media_id = e.media_id
                        WHERE r.item_type = 'extraction'
                          AND r.item_id = e.{ext_pk_col}
                          AND r.site_id IS NULL
                          AND m.site_id IS NOT NULL
                        """
                        if is_pg
                        else f"""
                        UPDATE reviews
                        SET site_id = (
                            SELECT m.site_id FROM extractions e
                            JOIN media m ON m.media_id = e.media_id
                            WHERE e.{ext_pk_col} = reviews.item_id
                        )
                        WHERE item_type = 'extraction' AND site_id IS NULL
                        """
                    )
                    res_e = conn.execute(text(sql_ext))
                    count_reviews += max(0, res_e.rowcount or 0)

            backfilled["reviews"] = count_reviews

        return backfilled

    @classmethod
    def migrate_legacy_site_database(
        cls,
        source_db_url: str,
        target_db: Session,
        *,
        default_site_name: Optional[str] = None,
        default_site_type: str = "warehouse",
        default_site_location: str = "Migrated Site",
    ) -> Dict[str, Any]:
        """
        Migrate all existing records from a legacy single-site database (including older schemas
        without site_id on detections/findings/reports/reviews or even without inspections.site_id)
        into the shared multi-site database while preserving IDs, FK relationships, and site_id.
        """
        src_engine = create_engine(source_db_url)
        src_insp = sa_inspect(src_engine)
        src_tables = set(src_insp.get_table_names())

        summary: Dict[str, int] = {
            "sites": 0,
            "users": 0,
            "inspections": 0,
            "media": 0,
            "detections": 0,
            "rules": 0,
            "findings": 0,
            "reports": 0,
            "reviews": 0,
            "zone_configs": 0,
        }
        site_id_map: Dict[str, uuid.UUID] = {}
        user_id_map: Dict[str, uuid.UUID] = {}
        rule_id_map: Dict[str, uuid.UUID] = {}
        inspection_site_map: Dict[str, uuid.UUID] = {}
        media_site_map: Dict[str, uuid.UUID] = {}

        def _fetch_rows(table_name: str) -> List[Dict[str, Any]]:
            if table_name not in src_tables:
                return []
            with src_engine.connect() as sconn:
                return [dict(r) for r in sconn.execute(text(f"SELECT * FROM {table_name}")).mappings().all()]

        # 1. Sites (or create one site representing this legacy single-site DB)
        src_sites = _fetch_rows("sites")
        default_site_uuid: Optional[uuid.UUID] = None
        if src_sites:
            for s in src_sites:
                raw_id = str(s.get("site_id") or s.get("id"))
                sid = uuid.UUID(raw_id)
                existing_site = target_db.query(Site).filter(Site.id == sid).first()
                if not existing_site:
                    existing_site = Site(
                        id=sid,
                        name=str(s.get("name") or default_site_name or "Migrated Site"),
                        type=str(s.get("type") or default_site_type),
                        location=str(s.get("city") or s.get("location") or default_site_location),
                        active=bool(s.get("is_active", True)),
                    )
                    target_db.add(existing_site)
                    target_db.flush()
                    summary["sites"] += 1
                site_id_map[raw_id] = existing_site.id
                if default_site_uuid is None:
                    default_site_uuid = existing_site.id
        else:
            default_site_uuid = uuid.uuid4()
            new_site = Site(
                id=default_site_uuid,
                name=default_site_name or "Legacy Migrated Site",
                type=default_site_type,
                location=default_site_location,
                active=True,
            )
            target_db.add(new_site)
            target_db.flush()
            summary["sites"] += 1

        # 2. Users (upsert cleanly by email so cross-site consolidation never fails on unique email)
        for u in _fetch_rows("users"):
            raw_uid = str(u.get("user_id") or u.get("id"))
            uid = uuid.UUID(raw_uid)
            email = str(u.get("email") or f"migrated_{uid.hex[:8]}@sitesense.io")
            target_user = target_db.query(User).filter(User.email == email).first()
            if not target_user:
                target_user = target_db.query(User).filter(User.id == uid).first()
            if not target_user:
                raw_usite = u.get("site_id")
                mapped_usite = site_id_map.get(str(raw_usite), default_site_uuid) if raw_usite else default_site_uuid
                target_user = User(
                    id=uid,
                    email=email,
                    hashed_password=str(u.get("password_hash") or u.get("hashed_password") or hash_password("SiteSense@2026")),
                    full_name=str(u.get("full_name") or u.get("name") or email.split("@")[0]),
                    role=str(u.get("role") or "field"),
                )
                target_db.add(target_user)
                target_db.flush()
                summary["users"] += 1
            user_id_map[raw_uid] = target_user.id

            assign_site = mapped_usite or default_site_uuid
            if assign_site and getattr(target_user, "site_id", None) is None:
                target_user.site_id = assign_site

        # 3. Rules (dedup by rule_name)
        for r in _fetch_rows("rules"):
            raw_rid = str(r.get("rules_id") or r.get("id"))
            rid = uuid.UUID(raw_rid)
            rname = str(r.get("rule_name") or r.get("name") or f"Rule {rid.hex[:6]}")
            target_rule = target_db.query(Rule).filter(Rule.name == rname).first()
            if not target_rule:
                target_rule = target_db.query(Rule).filter(Rule.id == rid).first()
            if not target_rule:
                target_rule = Rule(
                    id=rid,
                    name=rname,
                    description=str(r.get("description") or rname),
                    rule_type=str(r.get("rule_type") or "clear_zone"),
                    parameters=_parse_json_val(r.get("parameters") or r.get("condition"), {}),
                    policy_ref=str(r.get("policy_ref") or r.get("policy_reference") or "Migrated Standard"),
                    severity=str(r.get("severity") or "medium"),
                    is_active=bool(r.get("is_active", True)),
                )
                target_db.add(target_rule)
                target_db.flush()
                summary["rules"] += 1
            rule_id_map[raw_rid] = target_rule.id

        # 4. Inspections
        for insp in _fetch_rows("inspections"):
            raw_iid = str(insp.get("inspection_id") or insp.get("id"))
            iid = uuid.UUID(raw_iid)
            raw_isite = insp.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_isite))
                or (_as_uuid(raw_isite) if raw_isite and str(raw_isite) in site_id_map else None)
                or default_site_uuid
            )
            inspection_site_map[raw_iid] = resolved_site
            existing_insp = target_db.query(Inspection).filter(Inspection.id == iid).first()
            if not existing_insp:
                raw_uid = insp.get("user_id")
                target_db.add(
                    Inspection(
                        id=iid,
                        site_id=resolved_site,
                        user_id=user_id_map.get(str(raw_uid)) if raw_uid else None,
                        status=str(insp.get("status") or "completed"),
                        job_id=insp.get("job_id"),
                        pass_rate=insp.get("pass_rate"),
                        summary=insp.get("summary"),
                        comments=insp.get("comments"),
                        created_at=_parse_dt(insp.get("created_at")),
                        updated_at=_parse_dt(insp.get("updated_at")),
                    )
                )
                target_db.flush()
                summary["inspections"] += 1

        # 5. Media
        for m in _fetch_rows("media"):
            raw_mid = str(m.get("media_id") or m.get("id"))
            mid = uuid.UUID(raw_mid)
            raw_iid = str(m.get("inspection_id"))
            raw_msite = m.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_msite))
                if raw_msite
                else inspection_site_map.get(raw_iid, default_site_uuid)
            )
            media_site_map[raw_mid] = resolved_site
            if not target_db.query(Media).filter(Media.id == mid).first():
                raw_up = m.get("uploaded_by")
                target_db.add(
                    Media(
                        id=mid,
                        inspection_id=uuid.UUID(raw_iid),
                        site_id=resolved_site,
                        filename=m.get("file_name") or m.get("filename") or f"media_{mid.hex[:6]}.jpg",
                        path=str(m.get("file_path") or m.get("storage_path") or m.get("path") or f"uploads/{mid}.jpg"),
                        type=str(m.get("media_type") or m.get("type") or "image"),
                        mime_type=m.get("mime_type"),
                        file_size_bytes=m.get("file_size") or m.get("file_size_bytes") or 0,
                        uploaded_by=user_id_map.get(str(raw_up)) if raw_up else None,
                        metadata_json=_parse_json_val(m.get("metadata") or m.get("metadata_json"), {}),
                        created_at=_parse_dt(m.get("created_at")),
                    )
                )
                target_db.flush()
                summary["media"] += 1

        # 6. Detections
        for d in _fetch_rows("detections"):
            did = uuid.UUID(str(d.get("id")))
            raw_mid = str(d.get("media_id"))
            raw_dsite = d.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_dsite))
                if raw_dsite
                else media_site_map.get(raw_mid, default_site_uuid)
            )
            if not target_db.query(Detection).filter(Detection.id == did).first():
                target_db.add(
                    Detection(
                        id=did,
                        media_id=uuid.UUID(raw_mid),
                        site_id=resolved_site,
                        class_name=str(d.get("class_name") or "object"),
                        confidence=float(d.get("confidence") or 0.5),
                        bounding_box=_parse_json_val(d.get("bounding_box") or d.get("bbox"), None),
                        timestamp_seconds=round(float(d.get("timestamp_seconds") or d.get("timestamp_sec") or 0.0), 2),
                        zone=d.get("zone"),
                        frame_no=int(d.get("frame_no") or 0),
                        track_id=int(d.get("track_id") or 0),
                        model_version=d.get("model_version"),
                        metadata_json=_parse_json_val(d.get("metadata") or d.get("metadata_json"), None),
                        created_at=_parse_dt(d.get("created_at")),
                    )
                )
                target_db.flush()
                summary["detections"] += 1

        # 7. Findings
        for f in _fetch_rows("findings"):
            fid = uuid.UUID(str(f.get("findings_id") or f.get("id")))
            raw_iid = str(f.get("inspection_id"))
            raw_fsite = f.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_fsite))
                if raw_fsite
                else inspection_site_map.get(raw_iid, default_site_uuid)
            )
            if not target_db.query(Finding).filter(Finding.id == fid).first():
                raw_rid = str(f.get("rule_id"))
                target_db.add(
                    Finding(
                        id=fid,
                        inspection_id=uuid.UUID(raw_iid),
                        site_id=resolved_site,
                        rule_id=rule_id_map.get(raw_rid, uuid.UUID(raw_rid)),
                        media_id=_as_uuid(f.get("media_id")),
                        title=f.get("title"),
                        reasoning=f.get("description") or f.get("reasoning"),
                        severity=str(f.get("severity") or "medium"),
                        status=str(f.get("status") or "fail"),
                        evidence_ids=_parse_json_val(f.get("evidence_reference") or f.get("evidence_ids"), []),
                        created_at=_parse_dt(f.get("created_at")),
                        updated_at=_parse_dt(f.get("updated_at")),
                    )
                )
                target_db.flush()
                summary["findings"] += 1

        # 8. Reports
        for rep in _fetch_rows("reports"):
            rep_id = uuid.UUID(str(rep.get("reports_id") or rep.get("id")))
            raw_iid = str(rep.get("inspection_id"))
            raw_rsite = rep.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_rsite))
                if raw_rsite
                else inspection_site_map.get(raw_iid, default_site_uuid)
            )
            if not target_db.query(Report).filter(Report.id == rep_id).first():
                raw_gen = rep.get("generated_by")
                target_db.add(
                    Report(
                        id=rep_id,
                        inspection_id=uuid.UUID(raw_iid),
                        site_id=resolved_site,
                        generated_by=user_id_map.get(str(raw_gen)) if raw_gen else None,
                        format=str(rep.get("report_type") or rep.get("format") or "pdf"),
                        file_path=str(rep.get("file_path") or f"reports/{rep_id}.pdf"),
                        status=str(rep.get("status") or "completed"),
                        created_at=_parse_dt(rep.get("created_at")),
                    )
                )
                target_db.flush()
                summary["reports"] += 1

        # 9. Reviews
        for rev in _fetch_rows("reviews"):
            rev_id = uuid.UUID(str(rev.get("id")))
            raw_iid = rev.get("inspection_id")
            raw_rev_site = rev.get("site_id")
            resolved_site = (
                site_id_map.get(str(raw_rev_site))
                if raw_rev_site
                else (inspection_site_map.get(str(raw_iid), default_site_uuid) if raw_iid else default_site_uuid)
            )
            if not target_db.query(Review).filter(Review.id == rev_id).first():
                raw_reviewer = str(rev.get("reviewer_id"))
                target_db.add(
                    Review(
                        id=rev_id,
                        item_type=str(rev.get("item_type") or "finding"),
                        item_id=uuid.UUID(str(rev.get("item_id"))),
                        inspection_id=_as_uuid(raw_iid),
                        site_id=resolved_site,
                        original_value=_parse_json_val(rev.get("original_value"), {}),
                        corrected_value=_parse_json_val(rev.get("corrected_value"), None),
                        action=str(rev.get("action") or "accepted"),
                        reviewer_id=user_id_map.get(raw_reviewer, uuid.UUID(raw_reviewer)),
                        reviewer_notes=rev.get("reviewer_notes"),
                        created_at=_parse_dt(rev.get("created_at")),
                    )
                )
                target_db.flush()
                summary["reviews"] += 1

        # 10. ZoneConfigs
        for z in _fetch_rows("zone_configs"):
            zid = uuid.UUID(str(z.get("id")))
            raw_zsite = z.get("site_id")
            resolved_site = site_id_map.get(str(raw_zsite), default_site_uuid) if raw_zsite else default_site_uuid
            if not target_db.query(ZoneConfig).filter(ZoneConfig.id == zid).first():
                target_db.add(
                    ZoneConfig(
                        id=zid,
                        site_id=resolved_site,
                        camera_id=z.get("camera_id"),
                        name=str(z.get("name") or "Migrated Zone"),
                        zone_type=str(z.get("zone_type") or "polygon"),
                        coordinates=_parse_json_val(z.get("coordinates"), [[0, 0], [50, 0], [50, 50]]),
                        applicable_classes=_parse_json_val(z.get("applicable_classes"), []),
                        rules_config=_parse_json_val(z.get("rules_config"), None),
                        is_active=bool(z.get("is_active", True)),
                    )
                )
                target_db.flush()
                summary["zone_configs"] += 1

        target_db.commit()
        src_engine.dispose()
        return {
            "target_site_id": str(default_site_uuid),
            "migrated_counts": summary,
        }

    @classmethod
    def seed_multi_company_hierarchy(
        cls,
        db: Session,
        *,
        create_sample_records: bool = True,
    ) -> Dict[str, Any]:
        """
        Idempotently ensure the shared multi-site database contains 5 companies
        with 3 physical sites each (15 total sites) and site-owned operational records
        across inspections, media, detections, findings, reports, and reviews.
        Preserves existing live site IDs and existing records without loss.
        """
        rule = db.query(Rule).filter(Rule.name == "Hardhat Mandate on Active Site").first()
        if not rule:
            rule = db.query(Rule).first()
        if not rule:
            rule = Rule(
                name="Hardhat Mandate on Active Site",
                description="Workers in active operational zones must wear certified safety helmets.",
                rule_type="required_object",
                parameters={"required_class": "safety_helmet"},
                policy_ref="PPE-001 · Head Protection",
                severity="critical",
                is_active=True,
            )
            db.add(rule)
            db.flush()

        admin_actor = db.query(User).filter(User.role == "admin").first()
        reviewer_actor = db.query(User).filter(User.role == "reviewer").first() or admin_actor

        created_companies = 0
        created_sites = 0
        created_records = {
            "inspections": 0,
            "media": 0,
            "detections": 0,
            "findings": 0,
            "reports": 0,
            "reviews": 0,
        }

        for comp_spec in MULTI_COMPANY_TOPOLOGY:
            company = db.query(Company).filter(Company.code == comp_spec["code"]).first()
            if not company:
                company = Company(
                    name=comp_spec["name"],
                    code=comp_spec["code"],
                    industry=comp_spec["industry"],
                    is_active=True,
                )
                db.add(company)
                db.flush()
                created_companies += 1
            elif company.industry not in ("construction", "warehouse"):
                company.industry = comp_spec["industry"]

            for site_idx, s_spec in enumerate(comp_spec["sites"], start=1):
                site = db.query(Site).filter(Site.name == s_spec["name"]).first()
                if not site:
                    site = Site(
                        name=s_spec["name"],
                        type=s_spec["type"],
                        city=s_spec["city"],
                        state=s_spec["state"],
                        country=s_spec["country"],
                        company_id=company.id,
                        active=True,
                    )
                    db.add(site)
                    db.flush()
                    created_sites += 1
                else:
                    if site.company_id != company.id:
                        site.company_id = company.id
                    if site.type not in ("construction", "warehouse"):
                        site.type = s_spec["type"]
                    if not site.city:
                        site.city = s_spec["city"]
                    if not site.state:
                        site.state = s_spec["state"]
                    if not site.country:
                        site.country = s_spec["country"]

                # Ensure each site has an assigned field operator / membership for site separation testing
                site_slug = f"{comp_spec['code'].lower()}_s{site_idx}"
                site_email = f"inspector_{site_slug}@sitesense.io"
                site_user = db.query(User).filter(User.email == site_email).first()
                if not site_user:
                    site_user = User(
                        email=site_email,
                        hashed_password=hash_password("SiteSense@2026"),
                        full_name=f"{comp_spec['code']} Site {site_idx} Inspector",
                        role="field",
                        company_id=company.id,
                        company_name=company.name,
                        site_id=site.id,
                        is_active=True,
                    )
                    db.add(site_user)
                    db.flush()
                elif getattr(site_user, "site_id", None) is None:
                    site_user.site_id = site.id

                if not create_sample_records:
                    continue

                # Ensure baseline multi-site operational chain exists for this site
                insp = (
                    db.query(Inspection)
                    .filter(Inspection.site_id == site.id)
                    .order_by(Inspection.created_at.desc())
                    .first()
                )
                if not insp:
                    insp = Inspection(
                        site_id=site.id,
                        user_id=site_user.id,
                        status="completed",
                        pass_rate=85.0,
                        summary=f"Baseline Safety Audit — {site.name}",
                    )
                    db.add(insp)
                    db.flush()
                    created_records["inspections"] += 1

                med = (
                    db.query(Media)
                    .filter(Media.inspection_id == insp.id)
                    .first()
                )
                if not med:
                    med = Media(
                        inspection_id=insp.id,
                        site_id=site.id,
                        filename=f"{site_slug}_frame.jpg",
                        path=f"uploads/{site_slug}_frame.jpg",
                        type="image",
                        mime_type="image/jpeg",
                        uploaded_by=site_user.id,
                        metadata_json={"source": "multi_site_seed", "company_code": comp_spec["code"]},
                    )
                    db.add(med)
                    db.flush()
                    created_records["media"] += 1
                elif med.site_id is None:
                    med.site_id = site.id

                det = (
                    db.query(Detection)
                    .filter(Detection.media_id == med.id)
                    .first()
                )
                if not det:
                    det = Detection(
                        media_id=med.id,
                        site_id=site.id,
                        user_id=site_user.id,
                        class_name="person",
                        confidence=0.92,
                        timestamp_seconds=0.0,
                        zone="Primary Operations Floor",
                        frame_no=0,
                        track_id=1,
                        model_version="yolo11s_sitesense_best3",
                    )
                    db.add(det)
                    db.flush()
                    created_records["detections"] += 1
                elif det.site_id is None:
                    det.site_id = site.id

                finding = (
                    db.query(Finding)
                    .filter(Finding.inspection_id == insp.id)
                    .first()
                )
                if not finding:
                    finding = Finding(
                        inspection_id=insp.id,
                        site_id=site.id,
                        rule_id=rule.id,
                        media_id=med.id,
                        status="fail" if site_idx % 2 == 0 else "pass",
                        severity="high" if site_idx % 2 == 0 else "low",
                        reasoning=f"Site safety compliance verification recorded for {site.name} ({company.name}).",
                        evidence_ids=[str(det.id)],
                    )
                    db.add(finding)
                    db.flush()
                    created_records["findings"] += 1
                elif finding.site_id is None:
                    finding.site_id = site.id

                report = (
                    db.query(Report)
                    .filter(Report.inspection_id == insp.id)
                    .first()
                )
                if not report:
                    report = Report(
                        inspection_id=insp.id,
                        site_id=site.id,
                        generated_by=(admin_actor.id if admin_actor else site_user.id),
                        format="pdf",
                        file_path=f"storage/reports/report_{site_slug}.pdf",
                        status="completed",
                    )
                    db.add(report)
                    db.flush()
                    created_records["reports"] += 1
                elif report.site_id is None:
                    report.site_id = site.id

                review = (
                    db.query(Review)
                    .filter(Review.inspection_id == insp.id)
                    .first()
                )
                if not review:
                    review = Review(
                        item_type="finding",
                        item_id=finding.id,
                        inspection_id=insp.id,
                        site_id=site.id,
                        original_value={"status": finding.status, "severity": finding.severity},
                        corrected_value=None,
                        action="accepted",
                        reviewer_id=(reviewer_actor.id if reviewer_actor else site_user.id),
                        reviewer_notes=f"Verified site-owned finding for {site.name}",
                    )
                    db.add(review)
                    db.flush()
                    created_records["reviews"] += 1
                elif review.site_id is None:
                    review.site_id = site.id

        db.commit()
        return {
            "companies_total": db.query(Company).count(),
            "sites_total": db.query(Site).count(),
            "created_companies": created_companies,
            "created_sites": created_sites,
            "created_records": created_records,
        }

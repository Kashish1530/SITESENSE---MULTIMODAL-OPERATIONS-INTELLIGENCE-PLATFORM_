"""CLI script to migrate schema and seed 5 companies x 3 sites (15 sites) into the shared database."""

import os
import sys

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from app.db.session import SessionLocal, engine
from app.services.migration_service import MultiSiteMigrationService


def main() -> None:
    schema_res = MultiSiteMigrationService.ensure_multi_site_schema_and_backfill(engine)
    print("Schema & backfill:", schema_res)

    session = SessionLocal()
    try:
        seed_res = MultiSiteMigrationService.seed_multi_company_hierarchy(
            session, create_sample_records=True
        )
        print("Multi-company seed result:", seed_res)
    finally:
        session.close()


if __name__ == "__main__":
    main()

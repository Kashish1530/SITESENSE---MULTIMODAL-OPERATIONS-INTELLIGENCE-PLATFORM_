import time
from typing import Any, Dict, Generator
from sqlalchemy import create_engine, inspect as sa_inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker, with_loader_criteria
from app.config.settings import get_settings
from app.core.logging import get_logger

logger = get_logger("app.db")
settings = get_settings()

# Engine creation supporting PostgreSQL and SQLite
engine_kwargs: Dict[str, Any] = {}
if settings.is_sqlite:
    engine_kwargs["connect_args"] = settings.database_connect_args
else:
    engine_kwargs.update({
        "pool_size": settings.DB_POOL_SIZE,
        "max_overflow": settings.DB_MAX_OVERFLOW,
        "pool_pre_ping": settings.DB_POOL_PRE_PING,
        "pool_recycle": 180,
    })

engine: Engine = create_engine(settings.DATABASE_URL, **engine_kwargs)


@event.listens_for(engine, "connect")
def _set_public_search_path(dbapi_connection: Any, _connection_record: Any) -> None:
    if engine.dialect.name == "postgresql":
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET search_path TO public")
        finally:
            cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@event.listens_for(Session, "do_orm_execute")
def _exclude_soft_deleted_rows(execute_state: Any) -> None:
    """Hide archived primary records from ORM reads unless explicitly opted out."""
    if not execute_state.is_select or execute_state.execution_options.get("include_inactive"):
        return
    from app.models.agent_review import ChatSession
    from app.models.inspections_media import Inspection, Media
    from app.models.users_sites import Company

    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(Company, lambda row: row.is_active.is_(True), include_aliases=True),
        with_loader_criteria(Inspection, lambda row: row.is_active.is_(True), include_aliases=True),
        with_loader_criteria(Media, lambda row: row.is_active.is_(True), include_aliases=True),
        with_loader_criteria(ChatSession, lambda row: row.is_active.is_(True), include_aliases=True),
    )


@event.listens_for(Session, "before_flush")
def _assign_sequential_serial_no(session: Session, _flush_context: Any, _instances: Any) -> None:
    """Assign contiguous 1..N serial_no values on new ORM rows before flush so rollbacks leave no gaps."""
    if not session.new:
        return

    pending_by_table: Dict[str, list[Any]] = {}
    explicit_max_by_table: Dict[str, int] = {}

    for obj in session.new:
        mapper = sa_inspect(type(obj))
        if "serial_no" not in mapper.column_attrs:
            continue
        tbl_name = mapper.local_table.name
        existing_val = getattr(obj, "serial_no", None)
        if existing_val is not None:
            try:
                explicit_max_by_table[tbl_name] = max(
                    explicit_max_by_table.get(tbl_name, 0),
                    int(existing_val),
                )
            except (TypeError, ValueError):
                pass
            continue
        pending_by_table.setdefault(tbl_name, []).append(obj)

    if not pending_by_table:
        return

    conn = session.connection()
    is_pg = conn.dialect.name == "postgresql"

    for tbl_name in sorted(pending_by_table.keys()):
        if is_pg:
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
                {"lock_key": f"serial_no:{tbl_name}"},
            )
        tbl_ref = f'public."{tbl_name}"' if is_pg else f'"{tbl_name}"'
        db_max = int(conn.execute(text(f"SELECT COALESCE(MAX(serial_no), 0) FROM {tbl_ref}")).scalar() or 0)
        next_sn = max(db_max, explicit_max_by_table.get(tbl_name, 0))
        for obj in pending_by_table[tbl_name]:
            next_sn += 1
            obj.serial_no = next_sn
        if is_pg and next_sn > 0:
            seq_name = conn.execute(
                text("SELECT pg_get_serial_sequence(:tbl_ref, 'serial_no')"),
                {"tbl_ref": tbl_ref},
            ).scalar()
            if seq_name:
                conn.execute(
                    text("SELECT setval(:seq, :val, true)"),
                    {"seq": seq_name, "val": next_sn},
                )


def get_db() -> Generator[Session, None, None]:
    """Dependency provider yielding a database session per request."""
    from app.core.exceptions import AppException

    db: Session = SessionLocal()
    try:
        yield db
    except AppException as e:
        # Expected HTTP 4xx auth/validation/not-found errors are handled by app.handlers
        logger.debug(f"Database session rollback on HTTP {e.status_code}: {e.message}")
        db.rollback()
        raise
    except Exception as e:
        logger.error(f"Database session rollback due to exception: {e}")
        db.rollback()
        raise
    finally:
        db.close()


def check_database_connection() -> Dict[str, Any]:
    """Execute a test query against the database to confirm connectivity and measure latency."""
    start_time = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        return {
            "status": "healthy",
            "connected": True,
            "dialect": engine.dialect.name,
            "latency_ms": round(latency_ms, 2),
        }
    except Exception as exc:
        latency_ms = (time.perf_counter() - start_time) * 1000.0
        logger.error(f"Database health check failed: {exc}")
        return {
            "status": "unhealthy",
            "connected": False,
            "dialect": engine.dialect.name,
            "error": str(exc),
            "latency_ms": round(latency_ms, 2),
        }


from sqlalchemy import text
from app.db.session import engine

queries = {
    "DATABASE": """
        SELECT current_database(), current_schema()
    """,
    "MEDIA COLUMNS": """
        SELECT table_schema, column_name, data_type, udt_name,
               is_nullable, column_default
        FROM information_schema.columns
        WHERE table_name = 'media'
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
        ORDER BY table_schema, ordinal_position
    """,
    "MEDIA CONSTRAINTS": """
        SELECT tc.table_schema, tc.constraint_name,
               tc.constraint_type, kcu.column_name,
               ccu.table_name AS referenced_table,
               ccu.column_name AS referenced_column
        FROM information_schema.table_constraints AS tc
        LEFT JOIN information_schema.key_column_usage AS kcu
          ON tc.constraint_name = kcu.constraint_name
         AND tc.table_schema = kcu.table_schema
        LEFT JOIN information_schema.constraint_column_usage AS ccu
          ON tc.constraint_name = ccu.constraint_name
         AND tc.table_schema = ccu.table_schema
        WHERE tc.table_name = 'media'
          AND tc.table_schema NOT IN ('pg_catalog', 'information_schema')
        ORDER BY tc.table_schema, tc.constraint_name,
                 kcu.ordinal_position
    """,
    "ALEMBIC REVISION TABLES": """
        SELECT table_schema
        FROM information_schema.tables
        WHERE table_name = 'alembic_version'
          AND table_schema NOT IN ('pg_catalog', 'information_schema')
    """
}

with engine.connect() as conn:
    with conn.begin():
        conn.execute(text("SET TRANSACTION READ ONLY"))

        for name, query in queries.items():
            print(f"\n=== {name} ===")
            for row in conn.execute(text(query)):
                print(row)

        schemas = conn.execute(
            text(queries["ALEMBIC REVISION TABLES"])
        ).all()

        for (schema,) in schemas:
            print(f"\n=== ALEMBIC REVISION: {schema} ===")
            result = conn.execute(
                text(f'SELECT version_num FROM "{schema}".alembic_version')
            )
            for row in result:
                print(row)

print("\nRead-only inspection finished.")

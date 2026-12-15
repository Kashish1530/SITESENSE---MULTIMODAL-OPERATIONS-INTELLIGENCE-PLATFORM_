"""Drop bbox column from detections table."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "j5e6f7a8b9c0"
down_revision: Union[str, None] = "i4d5e6f7a8b9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "detections" not in set(inspector.get_table_names()):
        return
    cols = {col["name"] for col in inspector.get_columns("detections")}
    if "bbox" in cols:
        if "postgres" in bind.dialect.name.lower():
            op.execute(sa.text("ALTER TABLE detections DROP COLUMN IF EXISTS bbox"))
            op.execute(
                sa.text(
                    """
                    DO $$
                    BEGIN
                        IF EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'sync_cv_mirror_cols') THEN
                            CREATE OR REPLACE FUNCTION public.sync_cv_mirror_cols()
                             RETURNS trigger
                             LANGUAGE plpgsql
                            AS $function$
                            BEGIN
                                IF TG_TABLE_NAME = 'detections' THEN
                                    NEW.detections_id := COALESCE(NEW.detections_id, NEW.id);
                                    NEW.frame_number := COALESCE(NEW.frame_number, NEW.frame_no, 0);
                                    NEW.timestamp_seconds := COALESCE(
                                        NEW.timestamp_seconds,
                                        ROUND((COALESCE(NEW.frame_no, 0)::numeric / 30.0), 2)::double precision
                                    );
                                ELSIF TG_TABLE_NAME = 'tracking_results' THEN
                                    NEW.tracking_results_id := COALESCE(NEW.tracking_results_id, NEW.id);
                                ELSIF TG_TABLE_NAME = 'zone_configs' THEN
                                    NEW.zone_configs_id := COALESCE(NEW.zone_configs_id, NEW.id);
                                    NEW.geometry := COALESCE(NEW.geometry, NEW.coordinates::jsonb);
                                END IF;
                                RETURN NEW;
                            END;
                            $function$;
                        END IF;
                    END $$;
                    """
                )
            )
        else:
            with op.batch_alter_table("detections") as batch_op:
                batch_op.drop_column("bbox")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "detections" not in set(inspector.get_table_names()):
        return
    cols = {col["name"] for col in inspector.get_columns("detections")}
    if "bbox" not in cols:
        op.add_column(
            "detections",
            sa.Column("bbox", sa.JSON(), nullable=True),
        )

"""Normalize the 5 OCR tables by dropping redundant/unnecessary columns and linking ocr_review_queue to ocr_entities."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "k6f7a8b9c0d1"
down_revision: Union[str, None] = "j5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _drop_cols(table: str, cols_to_drop: list[str], is_pg: bool, existing_cols: set[str]) -> None:
    present = [c for c in cols_to_drop if c in existing_cols]
    if not present:
        return
    if is_pg:
        for col in present:
            op.execute(sa.text(f'ALTER TABLE "{table}" DROP COLUMN IF EXISTS "{col}" CASCADE'))
    else:
        with op.batch_alter_table(table) as batch_op:
            for col in present:
                batch_op.drop_column(col)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    tables = set(inspector.get_table_names())
    is_pg = "postgres" in bind.dialect.name.lower()

    if "ocr_reports" in tables:
        cols = {c["name"] for c in inspector.get_columns("ocr_reports")}
        if is_pg:
            op.execute(sa.text("ALTER TABLE ocr_reports DROP CONSTRAINT IF EXISTS ck_ocr_reports_proc_ms"))
        _drop_cols("ocr_reports", ["is_translated", "processing_time_ms", "annotated_image_base64"], is_pg, cols)

    if "ocr_entities" in tables:
        cols = {c["name"] for c in inspector.get_columns("ocr_entities")}
        _drop_cols("ocr_entities", ["bounding_box", "review_reason"], is_pg, cols)

    if "ocr_review_queue" in tables:
        cols = {c["name"] for c in inspector.get_columns("ocr_review_queue")}
        if is_pg:
            # Ensure existing ocr_review_queue rows point to valid ocr_entities rows before adding FK
            op.execute(
                sa.text(
                    """
                    UPDATE ocr_review_queue rq
                    SET entity_id = matched.entity_id
                    FROM (
                        SELECT DISTINCT ON (rq2.entity_id) rq2.entity_id AS old_id, e.entity_id
                        FROM ocr_review_queue rq2
                        JOIN ocr_entities e
                          ON e.report_id = rq2.report_id
                         AND e.raw_text = rq2.raw_text
                        WHERE rq2.entity_id NOT IN (SELECT entity_id FROM ocr_entities)
                    ) AS matched
                    WHERE rq.entity_id = matched.old_id
                      AND matched.entity_id NOT IN (SELECT entity_id FROM ocr_review_queue)
                    """
                )
            )
            op.execute(
                sa.text(
                    "DELETE FROM ocr_review_queue WHERE entity_id NOT IN (SELECT entity_id FROM ocr_entities)"
                )
            )
            for cname in (
                "ck_ocr_review_queue_entity_type",
                "ck_ocr_review_queue_confidence",
                "ck_ocr_review_queue_verification_status",
            ):
                op.execute(sa.text(f"ALTER TABLE ocr_review_queue DROP CONSTRAINT IF EXISTS {cname}"))

        _drop_cols(
            "ocr_review_queue",
            ["entity_type", "raw_text", "normalized_value", "confidence", "bounding_box", "verification_status"],
            is_pg,
            cols,
        )

        if is_pg:
            op.execute(
                sa.text(
                    """
                    DO $$
                    BEGIN
                        IF NOT EXISTS (
                            SELECT 1 FROM pg_constraint WHERE conname = 'fk_ocr_review_queue_entity_id'
                        ) THEN
                            ALTER TABLE ocr_review_queue
                            ADD CONSTRAINT fk_ocr_review_queue_entity_id
                            FOREIGN KEY (entity_id) REFERENCES ocr_entities(entity_id) ON DELETE CASCADE;
                        END IF;
                    END $$;
                    """
                )
            )

    if "ocr_compliance_checks" in tables:
        cols = {c["name"] for c in inspector.get_columns("ocr_compliance_checks")}
        _drop_cols("ocr_compliance_checks", ["policy_reference", "evidence_text"], is_pg, cols)

    if "ocr_genai_contexts" in tables:
        cols = {c["name"] for c in inspector.get_columns("ocr_genai_contexts")}
        _drop_cols("ocr_genai_contexts", ["metadata"], is_pg, cols)


def downgrade() -> None:
    pass

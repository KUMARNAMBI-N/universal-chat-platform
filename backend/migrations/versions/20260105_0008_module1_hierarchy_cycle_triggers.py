"""Module 1 hardening: PostgreSQL-enforced concurrent hierarchy cycle prevention triggers.

Revision ID: 20260105_0008
Revises: 20260105_0007
Create Date: 2026-01-05 18:00:00+00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "20260105_0008"
down_revision: str | None = "20260105_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_HIERARCHY_TABLES: tuple[tuple[str, str], ...] = (
    ("companies", "parent_company_id"),
    ("branches", "parent_branch_id"),
    ("departments", "parent_department_id"),
    ("teams", "parent_team_id"),
    ("designations", "parent_designation_id"),
)


def upgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION erp.prevent_hierarchy_cycle()
        RETURNS TRIGGER
        LANGUAGE plpgsql
        AS $$
        DECLARE
            parent_col TEXT := TG_ARGV[0];
            parent_val UUID;
            has_cycle BOOLEAN := FALSE;
        BEGIN
            EXECUTE format('SELECT ($1).%I', parent_col)
                INTO parent_val
                USING NEW;

            IF parent_val IS NULL THEN
                RETURN NEW;
            END IF;

            IF parent_val = NEW.id THEN
                RAISE EXCEPTION 'Circular hierarchy detected in erp.%: record % cannot reference itself',
                    TG_TABLE_NAME, NEW.id
                    USING ERRCODE = '23514';
            END IF;

            -- Serialize concurrent hierarchy mutations per table inside the active transaction
            -- so simultaneous updates (e.g. A->B and B->A) cannot commit a cycle under READ COMMITTED.
            PERFORM pg_advisory_xact_lock(hashtext('erp_hierarchy_trigger:' || TG_TABLE_NAME));

            EXECUTE format(
                'WITH RECURSIVE ancestors(id, parent_id, depth) AS (
                    SELECT id, %1$I, 1
                    FROM erp.%2$I
                    WHERE id = $1
                    UNION ALL
                    SELECT t.id, t.%1$I, a.depth + 1
                    FROM erp.%2$I t
                    INNER JOIN ancestors a ON t.id = a.parent_id
                    WHERE a.parent_id IS NOT NULL AND a.depth < 128
                )
                SELECT EXISTS(SELECT 1 FROM ancestors WHERE id = $2)',
                parent_col,
                TG_TABLE_NAME
            )
            INTO has_cycle
            USING parent_val, NEW.id;

            IF has_cycle THEN
                RAISE EXCEPTION 'Circular hierarchy detected in erp.% for record %',
                    TG_TABLE_NAME, NEW.id
                    USING ERRCODE = '23514';
            END IF;

            RETURN NEW;
        END;
        $$;
        """
    )

    for table_name, parent_col in _HIERARCHY_TABLES:
        op.execute(
            f"""
            CREATE TRIGGER trg_{table_name}_prevent_hierarchy_cycle
            BEFORE INSERT OR UPDATE OF {parent_col} ON erp.{table_name}
            FOR EACH ROW
            EXECUTE FUNCTION erp.prevent_hierarchy_cycle('{parent_col}');
            """
        )


def downgrade() -> None:
    for table_name, _ in reversed(_HIERARCHY_TABLES):
        op.execute(
            f"DROP TRIGGER IF EXISTS trg_{table_name}_prevent_hierarchy_cycle ON erp.{table_name};"
        )
    op.execute("DROP FUNCTION IF EXISTS erp.prevent_hierarchy_cycle();")

"""accounting: explicitly recorded unit conversions for pricing a sale in a different unit

Revision ID: 0008_conversions
Revises: 0007_whatsapp_document
Create Date: 2026-11-29
"""

from alembic import op

revision = "0008_conversions"
down_revision = "0007_whatsapp_document"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UNITS = "('crate', 'peti', 'bag', 'kg', 'quintal')"


def upgrade() -> None:
    op.execute(
        f"""
CREATE TABLE unit_conversion (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    from_unit text NOT NULL CHECK (from_unit IN {UNITS}),
    to_unit text NOT NULL CHECK (to_unit IN {UNITS}),
    factor numeric(18, 6) NOT NULL CHECK (factor > 0),
    provenance text NOT NULL CHECK (length(provenance) BETWEEN 1 AND 500),
    version integer NOT NULL CHECK (version > 0),
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (from_unit <> to_unit),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, from_unit, to_unit, version)
);
ALTER TABLE unit_conversion ENABLE ROW LEVEL SECURITY;
ALTER TABLE unit_conversion FORCE ROW LEVEL SECURITY;
CREATE POLICY unit_conversion_scope ON unit_conversion
    USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});

ALTER TABLE sale DROP CONSTRAINT sale_check;
ALTER TABLE sale ADD COLUMN conversion_id uuid;
ALTER TABLE sale ADD COLUMN conversion_factor numeric(18, 6);
ALTER TABLE sale ADD COLUMN conversion_version integer;
ALTER TABLE sale ADD COLUMN priced_quantity numeric(20, 6);
ALTER TABLE sale ADD FOREIGN KEY (workspace_id, conversion_id) REFERENCES unit_conversion (workspace_id, id);
ALTER TABLE sale ADD CONSTRAINT sale_price_unit_conversion_check CHECK (
    (price_unit = unit AND conversion_id IS NULL AND conversion_factor IS NULL AND conversion_version IS NULL)
    OR (price_unit <> unit AND conversion_id IS NOT NULL AND conversion_factor > 0 AND conversion_version > 0
        AND priced_quantity > 0)
);
"""
    )


def downgrade() -> None:
    op.execute("ALTER TABLE sale DROP CONSTRAINT IF EXISTS sale_price_unit_conversion_check")
    op.execute(
        "ALTER TABLE sale DROP COLUMN IF EXISTS conversion_id, DROP COLUMN IF EXISTS conversion_factor, "
        "DROP COLUMN IF EXISTS conversion_version, DROP COLUMN IF EXISTS priced_quantity"
    )
    op.execute("DROP TABLE IF EXISTS unit_conversion")

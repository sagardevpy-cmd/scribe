"""accounting: commission true-up records after an amendment reverses a sale

Revision ID: 0006_commission_true_up
Revises: 0003_accounting
Create Date: 2026-11-29
"""

from alembic import op

revision = "0006_commission_true_up"
down_revision = "0003_accounting"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"


def upgrade() -> None:
    op.execute(
        f"""
CREATE TABLE commission_adjustment (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    side text NOT NULL CHECK (side IN ('farmer', 'buyer')),
    party_id uuid NOT NULL,
    amount_paise bigint NOT NULL CHECK (amount_paise <> 0),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX commission_adjustment_lot ON commission_adjustment (workspace_id, lot_id);
ALTER TABLE commission_adjustment ENABLE ROW LEVEL SECURITY;
ALTER TABLE commission_adjustment FORCE ROW LEVEL SECURITY;
CREATE POLICY commission_adjustment_scope ON commission_adjustment
    USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});

ALTER TABLE receivable DROP CONSTRAINT receivable_source_type_check;
ALTER TABLE receivable ADD CONSTRAINT receivable_source_type_check
    CHECK (source_type IN ('sale', 'sale_fee_farmer', 'sale_fee_buyer', 'commission_true_up'));
ALTER TABLE receivable DROP CONSTRAINT receivable_sale_id_source_type_key;
CREATE UNIQUE INDEX receivable_sale_source_once ON receivable (sale_id, source_type)
    WHERE source_type <> 'commission_true_up';

ALTER TABLE settlement_item ADD COLUMN commission_adjustment_id uuid;
ALTER TABLE settlement_item ADD FOREIGN KEY (workspace_id, commission_adjustment_id)
    REFERENCES commission_adjustment (workspace_id, id);
ALTER TABLE settlement_item DROP CONSTRAINT settlement_item_item_type_check;
ALTER TABLE settlement_item ADD CONSTRAINT settlement_item_item_type_check
    CHECK (item_type IN ('sale', 'lot_charge', 'commission_adjustment'));
ALTER TABLE settlement_item ADD CONSTRAINT settlement_item_adjustment_check
    CHECK ((item_type = 'commission_adjustment') = (commission_adjustment_id IS NOT NULL));
CREATE INDEX settlement_item_adjustment ON settlement_item (workspace_id, commission_adjustment_id)
    WHERE commission_adjustment_id IS NOT NULL;
"""
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS commission_adjustment")

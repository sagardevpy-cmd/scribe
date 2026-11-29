"""slice 2-3 accounting: sales, receivables, payments, allocations, settlements, returns

Revision ID: 0003_accounting
Revises: 0001a_shared_enums
Create Date: 2026-11-29
"""

from alembic import op

revision = "0003_accounting"
down_revision = "0001a_shared_enums"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"

SCHEMA = """
CREATE TABLE sale (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    farmer_id uuid NOT NULL,
    buyer_id uuid NOT NULL,
    deal_mode text NOT NULL CHECK (deal_mode IN ('full_settlement', 'fee_only')),
    quantity numeric(14, 3) NOT NULL CHECK (quantity > 0),
    unit text NOT NULL CHECK (unit IN ('crate', 'peti', 'bag', 'kg', 'quintal')),
    rate_rupees numeric(14, 2) NOT NULL CHECK (rate_rupees > 0),
    price_unit text NOT NULL CHECK (price_unit = unit),
    gross_paise bigint NOT NULL CHECK (gross_paise > 0),
    farmer_fee_paise bigint NOT NULL CHECK (farmer_fee_paise >= 0),
    buyer_fee_paise bigint NOT NULL CHECK (buyer_fee_paise >= 0),
    cumulative_gross_paise bigint NOT NULL CHECK (cumulative_gross_paise > 0),
    buyer_labour_paise bigint NOT NULL DEFAULT 0 CHECK (buyer_labour_paise >= 0),
    buyer_transport_paise bigint NOT NULL DEFAULT 0 CHECK (buyer_transport_paise >= 0),
    payment_mode text NOT NULL CHECK (payment_mode IN ('credit', 'cash', 'upi', 'bank')),
    amount_received_paise bigint NOT NULL DEFAULT 0 CHECK (amount_received_paise >= 0),
    source_message_id uuid,
    business_event_id uuid NOT NULL,
    effective_date date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, business_event_id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, farmer_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, buyer_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX sale_lot ON sale (workspace_id, lot_id);
CREATE INDEX sale_buyer ON sale (workspace_id, buyer_id);
CREATE INDEX sale_date ON sale (workspace_id, effective_date);

CREATE TABLE receivable (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    party_id uuid NOT NULL,
    account text NOT NULL CHECK (account IN ('buyer_receivable', 'fee_receivable')),
    source_type text NOT NULL CHECK (source_type IN ('sale', 'sale_fee_farmer', 'sale_fee_buyer')),
    sale_id uuid NOT NULL,
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    effective_date date NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (sale_id, source_type),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, sale_id) REFERENCES sale (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX receivable_party ON receivable (workspace_id, party_id);

CREATE TABLE payment (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('collection', 'payout', 'advance', 'cost_payment')),
    party_id uuid,
    category text CHECK (category IN ('labour', 'transport')),
    money_account text NOT NULL CHECK (money_account IN ('cash', 'upi', 'bank', 'party_credit')),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    payable_paise bigint NOT NULL DEFAULT 0 CHECK (payable_paise >= 0),
    advance_paise bigint NOT NULL DEFAULT 0 CHECK (advance_paise >= 0),
    unapplied_paise bigint NOT NULL DEFAULT 0 CHECK (unapplied_paise >= 0),
    sale_id uuid,
    lot_id uuid,
    note text,
    business_event_id uuid NOT NULL,
    effective_date date NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((kind = 'cost_payment') OR party_id IS NOT NULL),
    CHECK ((kind = 'cost_payment') = (category IS NOT NULL)),
    CHECK (money_account <> 'party_credit' OR (kind = 'collection' AND unapplied_paise = 0)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, sale_id) REFERENCES sale (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX payment_party ON payment (workspace_id, party_id);
CREATE INDEX payment_date ON payment (workspace_id, effective_date);

CREATE TABLE allocation (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    payment_id uuid NOT NULL,
    receivable_id uuid,
    opening_entry_id uuid,
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((receivable_id IS NULL) <> (opening_entry_id IS NULL)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, payment_id) REFERENCES payment (workspace_id, id),
    FOREIGN KEY (workspace_id, receivable_id) REFERENCES receivable (workspace_id, id),
    FOREIGN KEY (workspace_id, opening_entry_id) REFERENCES opening_entry (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX allocation_receivable ON allocation (workspace_id, receivable_id);
CREATE INDEX allocation_opening ON allocation (workspace_id, opening_entry_id);

CREATE TABLE settlement (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    subject_type text NOT NULL CHECK (subject_type IN ('lot', 'farmer_day')),
    lot_id uuid,
    farmer_id uuid NOT NULL,
    business_date date NOT NULL,
    gross_paise bigint NOT NULL,
    farmer_fee_paise bigint NOT NULL,
    labour_paise bigint NOT NULL,
    transport_paise bigint NOT NULL,
    proceeds_paise bigint NOT NULL,
    recovery_paise bigint NOT NULL CHECK (recovery_paise >= 0),
    net_paise bigint NOT NULL,
    snapshot jsonb NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((subject_type = 'lot') = (lot_id IS NOT NULL)),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, business_event_id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, farmer_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX settlement_farmer ON settlement (workspace_id, farmer_id);

CREATE TABLE settlement_item (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    settlement_id uuid NOT NULL,
    item_type text NOT NULL CHECK (item_type IN ('sale', 'lot_charge')),
    sale_id uuid,
    lot_charge_id uuid,
    CHECK ((item_type = 'sale') = (sale_id IS NOT NULL) AND (item_type = 'lot_charge') = (lot_charge_id IS NOT NULL)),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, settlement_id) REFERENCES settlement (workspace_id, id),
    FOREIGN KEY (workspace_id, sale_id) REFERENCES sale (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_charge_id) REFERENCES lot_charge (workspace_id, id)
);

CREATE INDEX settlement_item_sale ON settlement_item (workspace_id, sale_id);
CREATE INDEX settlement_item_charge ON settlement_item (workspace_id, lot_charge_id);

CREATE TABLE advance_recovery (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    settlement_id uuid NOT NULL,
    advance_id uuid NOT NULL,
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, settlement_id) REFERENCES settlement (workspace_id, id),
    FOREIGN KEY (workspace_id, advance_id) REFERENCES advance (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX advance_recovery_advance ON advance_recovery (workspace_id, advance_id);

CREATE TABLE money_reversal (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    original_event_id uuid NOT NULL,
    reversal_event_id uuid NOT NULL,
    original_kind text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (original_event_id <> reversal_event_id),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, original_event_id),
    FOREIGN KEY (workspace_id, original_event_id) REFERENCES business_event (workspace_id, id),
    FOREIGN KEY (workspace_id, reversal_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE stock_return (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    quantity numeric(14, 3) NOT NULL CHECK (quantity > 0),
    reason text NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
"""

TABLES = (
    "sale",
    "receivable",
    "payment",
    "allocation",
    "settlement",
    "settlement_item",
    "advance_recovery",
    "stock_return",
    "money_reversal",
)


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(SCHEMA)
    parts = []
    for table in TABLES:
        parts.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        parts.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        parts.append(
            f"CREATE POLICY {table}_scope ON {table} USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});"
        )
    bind.exec_driver_sql("\n".join(parts))


def downgrade() -> None:
    bind = op.get_bind()
    for table in reversed(TABLES):
        bind.exec_driver_sql(f"DROP TABLE IF EXISTS {table} CASCADE")

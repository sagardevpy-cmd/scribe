"""Widen shared enum checks used by slices 2-4 (owned by the primary to avoid conflicting heads).

Revision ID: 0001a_shared_enums
Revises: 0001_slice1
"""

from alembic import op

revision = "0001a_shared_enums"
down_revision = "0001_slice1"
branch_labels = None
depends_on = None

DRAFT_KINDS = (
    "party_create",
    "lot_intake",
    "lot_arrival",
    "opening_balance",
    "sale",
    "collection",
    "payout",
    "advance",
    "cost_payment",
    "settlement",
    "lot_return",
    "lot_carry",
    "lot_close",
    "day_close",
    "amendment",
    "party_merge",
    "document_delivery",
)
MOVEMENT_TYPES = ("received", "sold", "returned", "damaged", "amend_out", "amend_in")
ADVANCE_SOURCES = ("new_cash", "opening", "payout_excess")
OUTBOX_STATES = ("pending", "delivered_internal", "sent", "delivered", "read", "uncertain", "failed", "dead")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _replace(table: str, constraint: str, expr: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {constraint}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {constraint} CHECK ({expr})")


def upgrade() -> None:
    _replace("draft", "draft_kind_check", f"kind IN ({_in(DRAFT_KINDS)})")
    _replace("quantity_movement", "quantity_movement_movement_type_check", f"movement_type IN ({_in(MOVEMENT_TYPES)})")
    _replace("short_ref_counter", "short_ref_counter_kind_check", "kind ~ '^[a-z_]{1,40}$'")
    _replace("advance", "advance_source_check", f"source IN ({_in(ADVANCE_SOURCES)})")
    _replace("outbox", "outbox_state_check", f"state IN ({_in(OUTBOX_STATES)})")


def downgrade() -> None:
    _replace("draft", "draft_kind_check", "kind IN ('party_create', 'lot_intake', 'lot_arrival', 'opening_balance')")
    _replace(
        "quantity_movement",
        "quantity_movement_movement_type_check",
        "movement_type IN ('received', 'sold', 'returned', 'damaged')",
    )
    _replace("short_ref_counter", "short_ref_counter_kind_check", "kind IN ('farmer', 'buyer', 'lot', 'receipt')")
    _replace("advance", "advance_source_check", "source IN ('new_cash', 'opening')")
    _replace("outbox", "outbox_state_check", "state IN ('pending', 'delivered_internal', 'failed')")

"""generalise parked voice proposals (any draft kind waiting for a new farmer or buyer); query-only turns

Revision ID: 0010_voice_pending
Revises: 0009_email_auth
Create Date: 2026-11-29
"""

from alembic import op

revision = "0010_voice_pending"
down_revision = "0009_email_auth"
branch_labels = None
depends_on = None

UPGRADE = """
ALTER TABLE voice_pending_sale DROP CONSTRAINT voice_pending_sale_party_role_check;
ALTER TABLE voice_pending_sale ADD CONSTRAINT voice_pending_sale_party_role_check
    CHECK (party_role IN ('buyer', 'farmer'));
ALTER TABLE voice_pending_sale ADD COLUMN draft_kind text NOT NULL DEFAULT 'sale';
ALTER TABLE voice_pending_sale ADD COLUMN party_field text NOT NULL DEFAULT 'buyer_id'
    CHECK (party_field IN ('buyer_id', 'farmer_id', 'party_id'));

ALTER TABLE source_message DROP CONSTRAINT source_message_stage_check;
ALTER TABLE source_message ADD CONSTRAINT source_message_stage_check
    CHECK (stage IN ('received', 'media_ready', 'transcribed', 'interpreted', 'drafted', 'clarification',
                     'answered', 'rejected', 'failed'));
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(UPGRADE)


def downgrade() -> None:
    raise NotImplementedError("restore from backup")

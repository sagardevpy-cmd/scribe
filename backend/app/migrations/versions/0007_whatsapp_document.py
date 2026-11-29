"""slice 4: WhatsApp outbound document messages (canonical PDF delivery)

Revision ID: 0007_whatsapp_document
Revises: 0006_release
Create Date: 2026-11-29
"""

from alembic import op

revision = "0007_whatsapp_document"
down_revision = "0007_adk_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE whatsapp_outbound DROP CONSTRAINT IF EXISTS whatsapp_outbound_message_type_check")
    op.execute(
        "ALTER TABLE whatsapp_outbound ADD CONSTRAINT whatsapp_outbound_message_type_check "
        "CHECK (message_type IN ('text', 'interactive', 'template', 'document'))"
    )


def downgrade() -> None:
    raise NotImplementedError("restore from backup")

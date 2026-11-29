"""voice follow-ups: day-close listing ignores the note that is asking to close; patti issued after settlement

Revision ID: 0011_voice_followups
Revises: 0010_voice_pending
Create Date: 2026-11-29
"""

from alembic import op

revision = "0011_voice_followups"
down_revision = "0010_voice_pending"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UID = "nullif(current_setting('app.user_id', true), '')::uuid"
TURN = "nullif(current_setting('app.voice_turn_source', true), '')::uuid"

UPGRADE = f"""
CREATE OR REPLACE FUNCTION app_day_close_sources(ws uuid, d date)
RETURNS TABLE (id uuid, kind text, stage text, state text, received_at timestamptz, error_code text,
               error_message text)
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF ws IS NULL OR ws IS DISTINCT FROM {WS} THEN
        RAISE EXCEPTION USING MESSAGE = 'day-close source listing outside the current workspace scope',
            ERRCODE = '42501';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM membership m
        WHERE m.workspace_id = ws AND m.user_id = {UID} AND m.status = 'active'
          AND 'close_day' = ANY (m.capabilities)
    ) THEN
        RAISE EXCEPTION USING MESSAGE = 'day-close source listing requires close_day', ERRCODE = '42501';
    END IF;
    -- The voice note that is itself asking to close the day (set transaction-locally by the voice worker for the
    -- caller's own in-flight turn) is not a pending source; every other in-flight message still blocks.
    RETURN QUERY
        SELECT s.id, s.kind, s.stage, s.state, s.received_at, s.error_code, s.error_message
        FROM source_message s
        WHERE s.workspace_id = ws
          AND (s.received_at AT TIME ZONE 'Asia/Kolkata')::date <= d
          AND s.stage IN ('received', 'media_ready', 'transcribed', 'interpreted', 'rejected', 'failed')
          AND NOT (s.id = {TURN} AND s.actor_user_id = {UID} AND s.stage = 'interpreted')
        ORDER BY s.received_at;
END
$$;
REVOKE ALL ON FUNCTION app_day_close_sources(uuid, date) FROM PUBLIC;

CREATE TABLE voice_pending_document (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    conversation_id uuid NOT NULL,
    source_message_id uuid NOT NULL,
    settlement_draft_id uuid NOT NULL,
    request jsonb NOT NULL,
    state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'issued', 'failed')),
    document_id uuid,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, conversation_id) REFERENCES conversation (workspace_id, id),
    FOREIGN KEY (workspace_id, source_message_id) REFERENCES source_message (workspace_id, id),
    FOREIGN KEY (workspace_id, settlement_draft_id) REFERENCES draft (workspace_id, id)
);
CREATE INDEX voice_pending_document_draft ON voice_pending_document (workspace_id, settlement_draft_id)
    WHERE state = 'waiting';
ALTER TABLE voice_pending_document ENABLE ROW LEVEL SECURITY;
ALTER TABLE voice_pending_document FORCE ROW LEVEL SECURITY;
CREATE POLICY voice_pending_document_actor_scope ON voice_pending_document
    USING (workspace_id = {WS} AND actor_user_id = {UID})
    WITH CHECK (workspace_id = {WS} AND actor_user_id = {UID});
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(UPGRADE)
    # CREATE OR REPLACE keeps existing grants; grant again for a database migrated before 0002 had them.
    from app.config import get_settings

    role = get_settings().app_db_role
    if (
        role.replace("_", "").isalnum()
        and bind.exec_driver_sql("SELECT 1 FROM pg_roles WHERE rolname = %(r)s", {"r": role}).scalar()
    ):
        bind.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION app_day_close_sources(uuid, date) TO {role}")


def downgrade() -> None:
    raise NotImplementedError("restore from backup")

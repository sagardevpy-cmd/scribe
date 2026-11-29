"""ADK session store row-level security; pending voice sales awaiting a new party's confirmation

Revision ID: 0007_adk_rls
Revises: 0006_release
Create Date: 2026-11-29
"""

from alembic import op

revision = "0007_adk_rls"
down_revision = "0006_release"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UID = "nullif(current_setting('app.user_id', true), '')::uuid"
ADK_KEY = (
    "(nullif(current_setting('app.workspace_id', true), '') || ':' || nullif(current_setting('app.user_id', true), ''))"
)

ADK_RLS = f"""
ALTER TABLE adk.sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk.sessions FORCE ROW LEVEL SECURITY;
CREATE POLICY adk_sessions_scope ON adk.sessions
    USING (user_id = {ADK_KEY}) WITH CHECK (user_id = {ADK_KEY});

ALTER TABLE adk.events ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk.events FORCE ROW LEVEL SECURITY;
CREATE POLICY adk_events_scope ON adk.events
    USING (user_id = {ADK_KEY}) WITH CHECK (user_id = {ADK_KEY});

ALTER TABLE adk.user_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk.user_states FORCE ROW LEVEL SECURITY;
CREATE POLICY adk_user_states_scope ON adk.user_states
    USING (user_id = {ADK_KEY}) WITH CHECK (user_id = {ADK_KEY});

-- App-wide state is shared by every tenant, so it may exist but never carry data.
ALTER TABLE adk.app_states ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk.app_states FORCE ROW LEVEL SECURITY;
CREATE POLICY adk_app_states_empty ON adk.app_states
    USING (app_name = 'tradescribe')
    WITH CHECK (app_name = 'tradescribe' AND state::text IN ('{{}}', 'null'));

ALTER TABLE adk.adk_internal_metadata ENABLE ROW LEVEL SECURITY;
ALTER TABLE adk.adk_internal_metadata FORCE ROW LEVEL SECURITY;
CREATE POLICY adk_metadata_read ON adk.adk_internal_metadata FOR SELECT USING (true);
"""

PENDING = f"""
CREATE TABLE voice_pending_sale (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    conversation_id uuid NOT NULL,
    source_message_id uuid NOT NULL,
    party_draft_id uuid NOT NULL,
    party_role text NOT NULL CHECK (party_role IN ('buyer')),
    sale_fields jsonb NOT NULL,
    state text NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'drafted', 'failed')),
    sale_draft_id uuid,
    error_message text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, conversation_id) REFERENCES conversation (workspace_id, id),
    FOREIGN KEY (workspace_id, source_message_id) REFERENCES source_message (workspace_id, id),
    FOREIGN KEY (workspace_id, party_draft_id) REFERENCES draft (workspace_id, id),
    FOREIGN KEY (workspace_id, sale_draft_id) REFERENCES draft (workspace_id, id)
);
CREATE INDEX voice_pending_sale_party ON voice_pending_sale (workspace_id, party_draft_id) WHERE state = 'waiting';
ALTER TABLE voice_pending_sale ENABLE ROW LEVEL SECURITY;
ALTER TABLE voice_pending_sale FORCE ROW LEVEL SECURITY;
CREATE POLICY voice_pending_sale_actor_scope ON voice_pending_sale
    USING (workspace_id = {WS} AND actor_user_id = {UID})
    WITH CHECK (workspace_id = {WS} AND actor_user_id = {UID});
"""


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(ADK_RLS)
    bind.exec_driver_sql(PENDING)


def downgrade() -> None:
    raise NotImplementedError("restore from backup")

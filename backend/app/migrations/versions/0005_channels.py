"""slice 4: day close, lot carry/close, notifications, preferences, WhatsApp channel, amendments, party merge

Revision ID: 0005_channels
Revises: 0001a_shared_enums
Create Date: 2026-11-29
"""

from alembic import op

revision = "0005_channels"
down_revision = "0001a_shared_enums"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UID = "nullif(current_setting('app.user_id', true), '')::uuid"

SCHEMA = """
CREATE TABLE day_close_snapshot (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    business_day_id uuid NOT NULL,
    local_date date NOT NULL,
    snapshot jsonb NOT NULL,
    snapshot_hash text NOT NULL,
    exceptions jsonb NOT NULL DEFAULT '[]'::jsonb,
    closed_by uuid NOT NULL REFERENCES app_user (id),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, business_day_id),
    FOREIGN KEY (workspace_id, business_day_id) REFERENCES business_day (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE day_close_exception (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    business_day_id uuid NOT NULL,
    source_type text NOT NULL,
    source_id uuid NOT NULL,
    reason text NOT NULL CHECK (length(reason) BETWEEN 3 AND 500),
    excluded_by uuid NOT NULL REFERENCES app_user (id),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, business_day_id, source_id),
    FOREIGN KEY (workspace_id, business_day_id) REFERENCES business_day (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE lot_carry (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    from_date date NOT NULL,
    to_date date NOT NULL CHECK (to_date > from_date),
    quantity numeric(14, 3) NOT NULL CHECK (quantity > 0),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, lot_id, from_date),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE lot_closure (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    disposition jsonb NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, lot_id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE notification (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    recipient_user_id uuid NOT NULL REFERENCES app_user (id),
    kind text NOT NULL,
    title text NOT NULL,
    body text,
    target_type text,
    target_id text,
    logical_key text NOT NULL,
    read_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, logical_key)
);
CREATE INDEX notification_recipient ON notification (recipient_user_id, created_at DESC);

CREATE TABLE user_preference (
    user_id uuid PRIMARY KEY REFERENCES app_user (id),
    notify_in_app boolean NOT NULL DEFAULT true,
    notify_whatsapp boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE amendment_link (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    amendment_event_id uuid NOT NULL,
    original_event_id uuid NOT NULL,
    reversal_journal_id uuid,
    replacement_journal_id uuid,
    action text NOT NULL CHECK (action IN ('reverse', 'replace')),
    reason text NOT NULL,
    original_effective_date date NOT NULL,
    posting_date date NOT NULL,
    prior_period boolean NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, original_event_id),
    FOREIGN KEY (workspace_id, amendment_event_id) REFERENCES business_event (workspace_id, id),
    FOREIGN KEY (workspace_id, original_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE party_merge (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    source_party_id uuid NOT NULL,
    target_party_id uuid NOT NULL,
    mapping_version integer NOT NULL CHECK (mapping_version > 0),
    impact jsonb NOT NULL,
    business_event_id uuid NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (source_party_id <> target_party_id),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, source_party_id),
    UNIQUE (workspace_id, mapping_version),
    FOREIGN KEY (workspace_id, source_party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, target_party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

-- WhatsApp ingress/identity tables are global (pre-scope) and reached only through app.channels.
CREATE TABLE link_challenge (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user (id),
    code_digest text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    consumed_at timestamptz,
    consumed_wa_id text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX link_challenge_user ON link_challenge (user_id, created_at DESC);

CREATE TABLE whatsapp_webhook_delivery (
    id uuid PRIMARY KEY,
    body_sha256 text NOT NULL UNIQUE,
    body text NOT NULL,
    state text NOT NULL DEFAULT 'received' CHECK (state IN ('received', 'processed', 'failed')),
    received_at timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz
);

CREATE TABLE whatsapp_contact (
    wa_id text PRIMARY KEY,
    user_id uuid REFERENCES app_user (id),
    active_workspace_id uuid REFERENCES workspace (id),
    last_inbound_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE whatsapp_inbound (
    id uuid PRIMARY KEY,
    provider_message_id text NOT NULL UNIQUE,
    delivery_id uuid NOT NULL REFERENCES whatsapp_webhook_delivery (id),
    wa_id text NOT NULL,
    phone_number_id text NOT NULL,
    message_type text NOT NULL,
    payload jsonb NOT NULL,
    provider_timestamp timestamptz,
    state text NOT NULL DEFAULT 'received' CHECK (state IN
        ('received', 'routed', 'onboarding', 'awaiting_selection', 'awaiting_pipeline', 'ignored', 'failed')),
    workspace_id uuid REFERENCES workspace (id),
    user_id uuid REFERENCES app_user (id),
    result jsonb,
    error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX whatsapp_inbound_ws ON whatsapp_inbound (workspace_id, state);

CREATE TABLE whatsapp_outbound (
    id uuid PRIMARY KEY,
    workspace_id uuid REFERENCES workspace (id),
    logical_key text NOT NULL UNIQUE,
    to_wa_id text NOT NULL,
    message_type text NOT NULL CHECK (message_type IN ('text', 'interactive', 'template')),
    body jsonb NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN
        ('pending', 'sending', 'sent', 'delivered', 'read', 'failed', 'uncertain', 'disabled', 'blocked_window')),
    provider_message_id text UNIQUE,
    attempts integer NOT NULL DEFAULT 0,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    sent_at timestamptz,
    status_at timestamptz
);

CREATE TABLE whatsapp_status_event (
    id uuid PRIMARY KEY,
    provider_message_id text NOT NULL,
    status text NOT NULL,
    provider_timestamp timestamptz,
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider_message_id, status)
);
"""

SCOPED = ("day_close_snapshot", "day_close_exception", "lot_carry", "lot_closure", "amendment_link", "party_merge")

FUNCTIONS = f"""
-- Lists workspaces whose reminder time has passed today and whose day is not closed. Exposes ids only.
CREATE POLICY workspace_reminder_scan ON workspace FOR SELECT TO CURRENT_USER
    USING (current_setting('app.reminder_scan', true) = 'on');
CREATE POLICY business_day_reminder_scan ON business_day FOR SELECT TO CURRENT_USER
    USING (current_setting('app.reminder_scan', true) = 'on');

-- Runs as the schema owner; the scan policies above apply only to that role, never to the runtime role.
CREATE FUNCTION app_due_day_close_reminders(at_ts timestamptz) RETURNS TABLE (workspace_id uuid, local_date date)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = public AS $$
DECLARE
    d date := (at_ts AT TIME ZONE 'Asia/Kolkata')::date;
    t time := (at_ts AT TIME ZONE 'Asia/Kolkata')::time;
BEGIN
    PERFORM set_config('app.reminder_scan', 'on', true);
    RETURN QUERY
    SELECT w.id, d
    FROM workspace w
    WHERE w.day_close_reminder_time IS NOT NULL AND NOT w.is_sample AND t >= w.day_close_reminder_time
      AND NOT EXISTS (
          SELECT 1 FROM business_day bd
          WHERE bd.workspace_id = w.id AND bd.local_date = d AND bd.status IN ('closed', 'closed_with_amendments'));
    PERFORM set_config('app.reminder_scan', '', true);
END
$$;
REVOKE ALL ON FUNCTION app_due_day_close_reminders(timestamptz) FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'scribe_app') THEN
        GRANT EXECUTE ON FUNCTION app_due_day_close_reminders(timestamptz) TO scribe_app;
    END IF;
END $$;

ALTER TABLE whatsapp_inbound ENABLE ROW LEVEL SECURITY;
ALTER TABLE whatsapp_inbound FORCE ROW LEVEL SECURITY;
ALTER TABLE whatsapp_outbound ENABLE ROW LEVEL SECURITY;
ALTER TABLE whatsapp_outbound FORCE ROW LEVEL SECURITY;
-- Business-scoped reads see their own rows; the channel ingress module opts in explicitly for pre-scope routing.
CREATE POLICY whatsapp_inbound_scope ON whatsapp_inbound
    USING (workspace_id = {WS} OR current_setting('app.channel_ingress', true) = 'on')
    WITH CHECK (workspace_id = {WS} OR current_setting('app.channel_ingress', true) = 'on');
CREATE POLICY whatsapp_outbound_scope ON whatsapp_outbound
    USING (workspace_id = {WS} OR current_setting('app.channel_ingress', true) = 'on')
    WITH CHECK (workspace_id = {WS} OR current_setting('app.channel_ingress', true) = 'on');

CREATE POLICY notification_scope ON notification
    USING (workspace_id = {WS}
           OR (recipient_user_id = {UID} AND workspace_id IN (SELECT app_current_user_workspace_ids())))
    WITH CHECK (workspace_id = {WS}
           OR (recipient_user_id = {UID} AND workspace_id IN (SELECT app_current_user_workspace_ids())));
"""


def _rls() -> str:
    parts = []
    for table in (*SCOPED, "notification"):
        parts.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        parts.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    for table in SCOPED:
        parts.append(
            f"CREATE POLICY {table}_scope ON {table} USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});"
        )
    return "\n".join(parts)


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(SCHEMA)
    bind.exec_driver_sql(_rls())
    bind.exec_driver_sql(FUNCTIONS)


def downgrade() -> None:
    raise NotImplementedError("slice 4 schema is not reversible; restore from backup")

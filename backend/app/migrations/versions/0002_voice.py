"""slice 2 voice intake: conversations, source messages, transcripts, timeline events, ADK session schema

Revision ID: 0002_voice
Revises: 0001a_shared_enums
Create Date: 2026-11-29
"""

import re

from alembic import op

revision = "0002_voice"
down_revision = "0001a_shared_enums"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UID = "nullif(current_setting('app.user_id', true), '')::uuid"

SCHEMA = """
CREATE TABLE conversation (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    last_event_at timestamptz NOT NULL DEFAULT now(),
    turn_lease_holder uuid,
    turn_lease_until timestamptz,
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, actor_user_id)
);

CREATE TABLE source_message (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    conversation_id uuid NOT NULL,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    actor_is_sample boolean NOT NULL DEFAULT false,
    channel text NOT NULL CHECK (channel IN ('web', 'whatsapp', 'sample')),
    kind text NOT NULL CHECK (kind IN ('audio', 'text')),
    client_request_id text,
    provider_message_id text,
    payload_hash text NOT NULL,
    reply_to_draft_id uuid,
    text_body text,
    artifact_id uuid,
    content_type text,
    size_bytes bigint,
    provider_timestamp timestamptz,
    schema_version integer NOT NULL DEFAULT 1,
    job_id uuid NOT NULL,
    stage text NOT NULL DEFAULT 'received'
        CHECK (stage IN ('received', 'media_ready', 'transcribed', 'interpreted', 'drafted', 'clarification',
                         'rejected', 'failed')),
    state text NOT NULL DEFAULT 'received',
    duration_ms integer,
    media_artifact_id uuid,
    clarification jsonb,
    interpretation jsonb,
    error_code text,
    error_message text,
    draft_ids uuid[] NOT NULL DEFAULT '{}',
    stage_times jsonb NOT NULL DEFAULT '{}'::jsonb,
    received_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, job_id),
    FOREIGN KEY (workspace_id, conversation_id) REFERENCES conversation (workspace_id, id),
    FOREIGN KEY (workspace_id, artifact_id) REFERENCES artifact (workspace_id, id),
    FOREIGN KEY (workspace_id, media_artifact_id) REFERENCES artifact (workspace_id, id),
    FOREIGN KEY (workspace_id, reply_to_draft_id) REFERENCES draft (workspace_id, id),
    CHECK ((kind = 'audio') = (artifact_id IS NOT NULL)),
    CHECK (kind <> 'text' OR text_body IS NOT NULL)
);
CREATE UNIQUE INDEX source_message_client_request
    ON source_message (workspace_id, actor_user_id, channel, client_request_id) WHERE client_request_id IS NOT NULL;
CREATE UNIQUE INDEX source_message_provider_message
    ON source_message (workspace_id, channel, provider_message_id) WHERE provider_message_id IS NOT NULL;
CREATE INDEX source_message_conversation ON source_message (workspace_id, conversation_id, received_at);

CREATE TABLE transcript (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    source_message_id uuid NOT NULL,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    provider text NOT NULL,
    model text NOT NULL,
    provider_request_id text,
    language_code text,
    language_probability numeric,
    text_body text NOT NULL,
    raw jsonb NOT NULL DEFAULT '{}'::jsonb,
    latency_ms integer,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, source_message_id),
    FOREIGN KEY (workspace_id, source_message_id) REFERENCES source_message (workspace_id, id)
);

CREATE TABLE conversation_event (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    seq bigserial NOT NULL UNIQUE,
    conversation_id uuid NOT NULL,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    source_message_id uuid,
    kind text NOT NULL CHECK (kind IN ('user_audio', 'user_text', 'transcript', 'assistant', 'clarification',
                                        'draft', 'error')),
    body jsonb NOT NULL DEFAULT '{}'::jsonb,
    logical_key text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, logical_key),
    FOREIGN KEY (workspace_id, conversation_id) REFERENCES conversation (workspace_id, id),
    FOREIGN KEY (workspace_id, source_message_id) REFERENCES source_message (workspace_id, id)
);
CREATE INDEX conversation_event_timeline ON conversation_event (workspace_id, conversation_id, seq);
"""

ACTOR_TABLES = ("conversation", "source_message", "transcript", "conversation_event")


def _rls_sql() -> str:
    parts = []
    for table in ACTOR_TABLES:
        parts.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        parts.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        parts.append(
            f"CREATE POLICY {table}_actor_scope ON {table} "
            f"USING (workspace_id = {WS} AND actor_user_id = {UID}) "
            f"WITH CHECK (workspace_id = {WS} AND actor_user_id = {UID});"
        )
    return "\n".join(parts)


DAY_CLOSE_FUNCTION = f"""
CREATE FUNCTION app_day_close_sources(ws uuid, d date)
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
    RETURN QUERY
        SELECT s.id, s.kind, s.stage, s.state, s.received_at, s.error_code, s.error_message
        FROM source_message s
        WHERE s.workspace_id = ws
          AND (s.received_at AT TIME ZONE 'Asia/Kolkata')::date <= d
          AND s.stage IN ('received', 'media_ready', 'transcribed', 'interpreted', 'rejected', 'failed')
        ORDER BY s.received_at;
END
$$;
REVOKE ALL ON FUNCTION app_day_close_sources(uuid, date) FROM PUBLIC;
"""


def _day_close_sql(owner: str) -> str:
    # The definer runs as the schema owner, which FORCE RLS still restricts; this policy lets only that role
    # read every actor's source rows of the current workspace (the runtime role can never assume it).
    return DAY_CLOSE_FUNCTION + (
        f"CREATE POLICY source_message_day_close ON source_message FOR SELECT "
        f"USING (workspace_id = {WS} AND current_user = '{owner}');"
    )


def _grant_day_close(bind) -> None:  # type: ignore[no-untyped-def]
    # Also listed in app/voice/grants.py FUNCTION_GRANTS; granted here so the runtime role has it right away.
    from app.config import get_settings

    role = get_settings().app_db_role
    if (
        re.fullmatch(r"[a-z_][a-z0-9_]*", role)
        and bind.exec_driver_sql("SELECT 1 FROM pg_roles WHERE rolname = %(r)s", {"r": role}).scalar()
    ):
        bind.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION app_day_close_sources(uuid, date) TO {role}")


def _adk_schema(bind) -> None:  # type: ignore[no-untyped-def]
    from google.adk.sessions.migration import _schema_check_utils
    from google.adk.sessions.schemas.v1 import Base

    # This revision creates the ADK store; any adk schema present before it is a leftover (e.g. a reset public
    # schema in tests) and must not carry stale sessions or policies into the new database state.
    bind.exec_driver_sql("DROP SCHEMA IF EXISTS adk CASCADE")
    bind.exec_driver_sql("CREATE SCHEMA adk")
    bind.exec_driver_sql("SET LOCAL search_path TO adk")
    Base.metadata.create_all(bind=bind)
    bind.exec_driver_sql(
        "INSERT INTO adk.adk_internal_metadata (key, value) VALUES (%(k)s, %(v)s) ON CONFLICT (key) DO NOTHING",
        {"k": _schema_check_utils.SCHEMA_VERSION_KEY, "v": _schema_check_utils.LATEST_SCHEMA_VERSION},
    )
    bind.exec_driver_sql("SET LOCAL search_path TO public")


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(SCHEMA)
    bind.exec_driver_sql(_rls_sql())
    owner = bind.exec_driver_sql("SELECT current_user").scalar()
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", owner or ""):
        raise ValueError("unexpected migration role name")
    bind.exec_driver_sql(_day_close_sql(owner))
    _grant_day_close(bind)
    _adk_schema(bind)


def downgrade() -> None:
    raise NotImplementedError("voice intake migration is not reversible; restore from backup")

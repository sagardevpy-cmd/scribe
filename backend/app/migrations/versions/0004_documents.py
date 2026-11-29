"""slice 3 documents: canonical snapshot revisions, per-language renderings, serial counters

Revision ID: 0004_documents
Revises: 0001a_shared_enums
Create Date: 2026-11-29
"""

from alembic import op

revision = "0004_documents"
down_revision = "0001a_shared_enums"
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"

SCHEMA = """
CREATE TABLE document_counter (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    doc_type text NOT NULL CHECK (doc_type IN ('lot_patti', 'farmer_daily_patti', 'buyer_statement')),
    next_value integer NOT NULL CHECK (next_value > 0),
    PRIMARY KEY (workspace_id, doc_type)
);

CREATE TABLE document (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    doc_type text NOT NULL CHECK (doc_type IN ('lot_patti', 'farmer_daily_patti', 'buyer_statement')),
    serial text NOT NULL,
    logical_key text NOT NULL,
    subject_type text NOT NULL CHECK (subject_type IN ('lot', 'party')),
    subject_id uuid NOT NULL,
    subject_date date,
    revision integer NOT NULL CHECK (revision > 0),
    predecessor_id uuid,
    source_snapshot jsonb NOT NULL,
    source_hash text NOT NULL CHECK (source_hash ~ '^[0-9a-f]{64}$'),
    source_event_ids uuid[] NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((revision = 1) = (predecessor_id IS NULL)),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, logical_key, revision),
    UNIQUE (workspace_id, serial, revision),
    FOREIGN KEY (workspace_id, predecessor_id) REFERENCES document (workspace_id, id)
);
CREATE INDEX document_subject ON document (workspace_id, subject_id, created_at);

CREATE TABLE document_rendering (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    document_id uuid NOT NULL,
    language text NOT NULL CHECK (language IN ('hi', 'en', 'te', 'ta', 'mr', 'pa', 'bn')),
    artifact_id uuid NOT NULL,
    sha256 text NOT NULL,
    renderer text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, document_id, language),
    FOREIGN KEY (workspace_id, document_id) REFERENCES document (workspace_id, id),
    FOREIGN KEY (workspace_id, artifact_id) REFERENCES artifact (workspace_id, id)
);

CREATE FUNCTION document_immutable() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION USING MESSAGE = TG_TABLE_NAME || ' rows are immutable; issue a new revision',
        ERRCODE = '55000';
END
$$;

CREATE TRIGGER document_no_change BEFORE UPDATE OR DELETE ON document
    FOR EACH ROW EXECUTE FUNCTION document_immutable();
CREATE TRIGGER document_rendering_no_change BEFORE UPDATE OR DELETE ON document_rendering
    FOR EACH ROW EXECUTE FUNCTION document_immutable();
"""

TABLES = ("document_counter", "document", "document_rendering")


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
    bind.exec_driver_sql("DROP FUNCTION IF EXISTS document_immutable()")

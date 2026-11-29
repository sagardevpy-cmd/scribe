"""slice 5 release: merge the slice 2-5 heads; artifact_blob for ARTIFACT_BACKEND=postgres (D35)

Revision ID: 0006_release
Revises: 0002_voice, 0004_documents, 0005_channels, 0006_commission_true_up (which follows 0003_accounting)
Create Date: 2026-11-29
"""

from alembic import op

revision = "0006_release"
down_revision = ("0002_voice", "0004_documents", "0005_channels", "0006_commission_true_up")
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
MAX_BYTES = 16 * 1024 * 1024

UPGRADE = f"""
ALTER TABLE artifact DROP CONSTRAINT artifact_storage_backend_check;
ALTER TABLE artifact ADD CONSTRAINT artifact_storage_backend_check
    CHECK (storage_backend IN ('local', 'r2', 'postgres'));

CREATE TABLE artifact_blob (
    workspace_id uuid NOT NULL,
    artifact_id uuid NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{{64}}$'),
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0 AND size_bytes <= {MAX_BYTES}),
    content bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, artifact_id),
    UNIQUE (artifact_id),
    CHECK (octet_length(content) = size_bytes),
    FOREIGN KEY (workspace_id, artifact_id) REFERENCES artifact (workspace_id, id)
);
ALTER TABLE artifact_blob ALTER COLUMN content SET STORAGE EXTERNAL;
ALTER TABLE artifact_blob ENABLE ROW LEVEL SECURITY;
ALTER TABLE artifact_blob FORCE ROW LEVEL SECURITY;
CREATE POLICY artifact_blob_scope ON artifact_blob USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});
"""

DOWNGRADE = """
DROP TABLE artifact_blob;
ALTER TABLE artifact DROP CONSTRAINT artifact_storage_backend_check;
ALTER TABLE artifact ADD CONSTRAINT artifact_storage_backend_check CHECK (storage_backend IN ('local', 'r2'));
"""


def upgrade() -> None:
    op.execute(UPGRADE)


def downgrade() -> None:
    op.execute(DOWNGRADE)

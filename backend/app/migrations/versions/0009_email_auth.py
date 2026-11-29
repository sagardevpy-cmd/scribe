"""identity: email + password sign-in (D38); invites bound to an email

Revision ID: 0009_email_auth
Revises: 0008_conversions
Create Date: 2026-11-29
"""

from alembic import op

revision = "0009_email_auth"
down_revision = "0008_conversions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
ALTER TABLE app_user
    ADD COLUMN email text CHECK (email IS NULL OR (email = lower(btrim(email)) AND length(email) BETWEEN 3 AND 254)),
    ADD COLUMN password_hash text,
    ADD COLUMN password_changed_at timestamptz,
    ADD CONSTRAINT app_user_password_needs_email CHECK (password_hash IS NULL OR email IS NOT NULL),
    ADD CONSTRAINT app_user_sample_no_email CHECK (NOT is_sample OR (email IS NULL AND password_hash IS NULL));
CREATE UNIQUE INDEX app_user_email_unique ON app_user (lower(email)) WHERE email IS NOT NULL;

ALTER TABLE invite
    ADD COLUMN intended_email text CHECK (intended_email IS NULL OR intended_email = lower(btrim(intended_email))),
    ALTER COLUMN intended_phone DROP NOT NULL,
    ADD CONSTRAINT invite_has_contact CHECK (intended_email IS NOT NULL OR intended_phone IS NOT NULL);

CREATE POLICY invite_intended_email ON invite FOR SELECT
    USING (intended_email = nullif(current_setting('app.verified_email', true), ''));
"""
    )


def downgrade() -> None:
    op.execute(
        """
DROP POLICY IF EXISTS invite_intended_email ON invite;
DELETE FROM invite WHERE intended_phone IS NULL;
ALTER TABLE invite DROP CONSTRAINT invite_has_contact, DROP COLUMN intended_email,
    ALTER COLUMN intended_phone SET NOT NULL;
DROP INDEX IF EXISTS app_user_email_unique;
ALTER TABLE app_user DROP CONSTRAINT app_user_sample_no_email, DROP CONSTRAINT app_user_password_needs_email,
    DROP COLUMN password_changed_at, DROP COLUMN password_hash, DROP COLUMN email;
"""
    )

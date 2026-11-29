"""slice 1 foundation: identity, workspaces, parties, lots, drafts, ledger, operations

Revision ID: 0001_slice1
Revises:
Create Date: 2026-11-29
"""

from alembic import op

revision = "0001_slice1"
down_revision = None
branch_labels = None
depends_on = None

WS = "nullif(current_setting('app.workspace_id', true), '')::uuid"
UID = "nullif(current_setting('app.user_id', true), '')::uuid"

ACCOUNTS = (
    "cash",
    "upi",
    "bank",
    "buyer_receivable",
    "farmer_payable",
    "farmer_advance_receivable",
    "commission_income",
    "labour_payable",
    "transport_payable",
    "fee_receivable",
    "party_credit",
    "opening_balance_control",
)

SCHEMA = f"""
CREATE TABLE app_user (
    id uuid PRIMARY KEY,
    display_name text,
    preferred_language text,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
    is_sample boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE channel_identity (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user (id),
    provider text NOT NULL CHECK (provider IN ('phone_otp', 'whatsapp')),
    provider_contact_id text NOT NULL,
    normalised_phone text,
    verified_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, provider_contact_id)
);
CREATE INDEX channel_identity_user ON channel_identity (user_id);

CREATE TABLE otp_challenge (
    id uuid PRIMARY KEY,
    phone text NOT NULL,
    purpose text NOT NULL DEFAULT 'login' CHECK (purpose IN ('login')),
    provider text NOT NULL CHECK (provider IN ('log', 'twilio', 'test')),
    code_digest text,
    requester_ip text,
    expires_at timestamptz NOT NULL,
    resend_available_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 5 CHECK (max_attempts > 0),
    consumed_at timestamptz,
    delivery_status text NOT NULL DEFAULT 'pending'
        CHECK (delivery_status IN ('pending', 'sent', 'failed')),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX otp_challenge_phone ON otp_challenge (phone, created_at DESC);

CREATE TABLE web_session (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user (id),
    token_hash text NOT NULL UNIQUE,
    issued_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    last_seen_at timestamptz
);
CREATE INDEX web_session_user ON web_session (user_id);

CREATE TABLE rate_limit_hit (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    bucket text NOT NULL,
    key_hash text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX rate_limit_hit_lookup ON rate_limit_hit (bucket, key_hash, created_at DESC);

CREATE TABLE worker_heartbeat (
    worker_id text PRIMARY KEY,
    hostname text NOT NULL,
    pid integer NOT NULL,
    started_at timestamptz NOT NULL DEFAULT now(),
    last_heartbeat_at timestamptz NOT NULL DEFAULT now(),
    stopped_at timestamptz
);

CREATE TABLE workspace (
    id uuid PRIMARY KEY,
    business_name text NOT NULL CHECK (length(business_name) BETWEEN 1 AND 120),
    mandi_city text NOT NULL,
    shop_ref text,
    configuration text NOT NULL CHECK (configuration IN ('commission_agent', 'independent_broker')),
    timezone text NOT NULL DEFAULT 'Asia/Kolkata' CHECK (timezone = 'Asia/Kolkata'),
    preferred_language text NOT NULL CHECK (preferred_language IN ('hi', 'en', 'te', 'ta', 'mr', 'pa', 'bn')),
    day_close_reminder_time time,
    charges jsonb NOT NULL,
    setup_status text NOT NULL DEFAULT 'active' CHECK (setup_status IN ('active')),
    is_sample boolean NOT NULL DEFAULT false,
    settings_version integer NOT NULL DEFAULT 1 CHECK (settings_version > 0),
    created_by uuid REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE membership (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES app_user (id),
    role_preset text NOT NULL CHECK (role_preset IN ('owner', 'sales', 'payments', 'trusted')),
    capabilities text[] NOT NULL,
    status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz,
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, user_id)
);
CREATE INDEX membership_user ON membership (user_id);

CREATE TABLE invite (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    intended_phone text NOT NULL,
    role_preset text NOT NULL CHECK (role_preset IN ('owner', 'sales', 'payments', 'trusted')),
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    accepted_at timestamptz,
    accepted_by uuid REFERENCES app_user (id),
    revoked_at timestamptz,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id)
);

CREATE TABLE short_ref_counter (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    kind text NOT NULL CHECK (kind IN ('farmer', 'buyer', 'lot', 'receipt')),
    next_value integer NOT NULL CHECK (next_value > 0),
    PRIMARY KEY (workspace_id, kind)
);

CREATE TABLE party (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    short_ref text NOT NULL,
    display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 120),
    normalized_name text NOT NULL,
    original_script_name text,
    normalized_original text,
    locality text,
    normalized_locality text,
    description text,
    phone text,
    phone_digits text,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    created_by uuid REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, short_ref)
);
CREATE INDEX party_norm_name ON party (workspace_id, normalized_name);
CREATE INDEX party_phone ON party (workspace_id, phone_digits);

CREATE TABLE party_role (
    workspace_id uuid NOT NULL,
    party_id uuid NOT NULL,
    role text NOT NULL CHECK (role IN ('farmer', 'buyer')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, party_id, role),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id)
);

CREATE TABLE party_alias (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    party_id uuid NOT NULL,
    alias text NOT NULL,
    normalized text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id)
);
CREATE INDEX party_alias_norm ON party_alias (workspace_id, normalized);

CREATE TABLE business_day (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    local_date date NOT NULL,
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'reviewing_close', 'closed', 'closed_with_amendments')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz,
    close_snapshot_hash text,
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, local_date)
);

CREATE TABLE draft (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    kind text NOT NULL CHECK (kind IN ('party_create', 'lot_intake', 'lot_arrival', 'opening_balance')),
    status text NOT NULL CHECK (status IN
        ('awaiting_confirmation', 'blocked', 'committed', 'cancelled', 'expired', 'superseded')),
    revision integer NOT NULL CHECK (revision > 0),
    preview_hash text NOT NULL,
    payload jsonb NOT NULL,
    preview jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    committed_at timestamptz,
    UNIQUE (workspace_id, id)
);
CREATE INDEX draft_creator ON draft (workspace_id, created_by, status);

CREATE TABLE draft_revision (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    draft_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    payload jsonb NOT NULL,
    preview jsonb NOT NULL,
    preview_hash text NOT NULL,
    status text NOT NULL CHECK (status IN ('current', 'superseded', 'committed', 'cancelled')),
    expires_at timestamptz NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (draft_id, revision),
    FOREIGN KEY (workspace_id, draft_id) REFERENCES draft (workspace_id, id)
);

CREATE TABLE business_event (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    kind text NOT NULL,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    idempotency_key text NOT NULL,
    draft_id uuid,
    business_day_id uuid NOT NULL,
    effective_date date NOT NULL,
    posting_date date NOT NULL,
    posted_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, idempotency_key),
    UNIQUE (workspace_id, draft_id),
    FOREIGN KEY (workspace_id, draft_id) REFERENCES draft (workspace_id, id),
    FOREIGN KEY (workspace_id, business_day_id) REFERENCES business_day (workspace_id, id)
);

CREATE TABLE lot (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    short_ref text NOT NULL,
    farmer_id uuid NOT NULL,
    crop text NOT NULL CHECK (length(crop) BETWEEN 1 AND 80),
    normalized_crop text NOT NULL,
    unit text NOT NULL CHECK (unit IN ('crate', 'peti', 'bag', 'kg', 'quintal')),
    status text NOT NULL DEFAULT 'open'
        CHECK (status IN ('intake_pending', 'open', 'ready_to_close', 'closed')),
    charge_snapshot jsonb NOT NULL,
    charge_snapshot_version integer NOT NULL,
    advance_context jsonb NOT NULL,
    version integer NOT NULL DEFAULT 1 CHECK (version > 0),
    business_event_id uuid NOT NULL,
    created_by uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, short_ref),
    FOREIGN KEY (workspace_id, farmer_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX lot_farmer ON lot (workspace_id, farmer_id);

CREATE TABLE arrival (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    quantity numeric(14, 3) NOT NULL CHECK (quantity > 0),
    unit text NOT NULL CHECK (unit IN ('crate', 'peti', 'bag', 'kg', 'quintal')),
    business_event_id uuid NOT NULL,
    confirmed_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX arrival_lot ON arrival (workspace_id, lot_id);

CREATE TABLE quantity_movement (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    arrival_id uuid,
    movement_type text NOT NULL CHECK (movement_type IN ('received', 'sold', 'returned', 'damaged')),
    quantity numeric(14, 3) NOT NULL CHECK (quantity > 0),
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, arrival_id) REFERENCES arrival (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);
CREATE INDEX quantity_movement_lot ON quantity_movement (workspace_id, lot_id);

CREATE TABLE lot_charge (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    lot_id uuid NOT NULL,
    arrival_id uuid NOT NULL,
    category text NOT NULL CHECK (category IN ('labour', 'transport')),
    payer text NOT NULL CHECK (payer IN ('farmer', 'buyer')),
    basis text NOT NULL,
    quantity numeric(14, 3),
    rate_rupees numeric(14, 4),
    amount_paise bigint NOT NULL CHECK (amount_paise >= 0),
    posted boolean NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, arrival_id) REFERENCES arrival (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE advance (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    farmer_id uuid NOT NULL,
    lot_id uuid,
    source text NOT NULL CHECK (source IN ('new_cash', 'opening')),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    money_account text,
    effective_date date NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, farmer_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, lot_id) REFERENCES lot (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE journal (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    business_event_id uuid NOT NULL,
    status text NOT NULL DEFAULT 'posted' CHECK (status IN ('posted')),
    effective_date date NOT NULL,
    posting_date date NOT NULL,
    posted_at timestamptz NOT NULL DEFAULT now(),
    memo text,
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, business_event_id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE journal_line (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    journal_id uuid NOT NULL,
    line_no integer NOT NULL CHECK (line_no > 0),
    account text NOT NULL CHECK (account IN ({", ".join(f"'{a}'" for a in ACCOUNTS)})),
    party_id uuid,
    debit_paise bigint NOT NULL DEFAULT 0 CHECK (debit_paise >= 0),
    credit_paise bigint NOT NULL DEFAULT 0 CHECK (credit_paise >= 0),
    CHECK ((debit_paise > 0) <> (credit_paise > 0)),
    UNIQUE (workspace_id, id),
    UNIQUE (journal_id, line_no),
    FOREIGN KEY (workspace_id, journal_id) REFERENCES journal (workspace_id, id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id)
);
CREATE INDEX journal_line_party ON journal_line (workspace_id, party_id, account);

CREATE TABLE confirmation_receipt (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    short_ref text NOT NULL,
    draft_id uuid NOT NULL UNIQUE,
    kind text NOT NULL,
    business_event_id uuid NOT NULL,
    idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 8 AND 200),
    revision integer NOT NULL,
    preview_hash text NOT NULL,
    summary text NOT NULL,
    result jsonb NOT NULL,
    actor_user_id uuid NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, draft_id),
    UNIQUE (workspace_id, idempotency_key),
    UNIQUE (workspace_id, short_ref),
    FOREIGN KEY (workspace_id, draft_id) REFERENCES draft (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE opening_entry (
    workspace_id uuid NOT NULL,
    id uuid PRIMARY KEY,
    party_id uuid NOT NULL,
    kind text NOT NULL CHECK (kind IN ('buyer_receivable', 'farmer_advance', 'farmer_payable')),
    amount_paise bigint NOT NULL CHECK (amount_paise > 0),
    effective_date date NOT NULL,
    source_note text NOT NULL,
    business_event_id uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id),
    FOREIGN KEY (workspace_id, business_event_id) REFERENCES business_event (workspace_id, id)
);

CREATE TABLE party_opening_status (
    workspace_id uuid NOT NULL,
    party_id uuid NOT NULL,
    status text NOT NULL CHECK (status IN ('known')),
    marked_none_at timestamptz,
    marked_none_by uuid REFERENCES app_user (id),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, party_id),
    FOREIGN KEY (workspace_id, party_id) REFERENCES party (workspace_id, id)
);

CREATE TABLE artifact (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    sha256 text NOT NULL,
    size_bytes bigint NOT NULL CHECK (size_bytes >= 0),
    content_type text NOT NULL,
    storage_backend text NOT NULL CHECK (storage_backend IN ('local', 'r2')),
    storage_path text NOT NULL,
    created_by uuid REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id)
);

CREATE TABLE job (
    id uuid PRIMARY KEY,
    workspace_id uuid REFERENCES workspace (id),
    kind text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{{}}'::jsonb,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'running', 'done', 'dead')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
    max_attempts integer NOT NULL DEFAULT 8 CHECK (max_attempts > 0),
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    lease_until timestamptz,
    leased_by text,
    last_error text,
    idempotency_key text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    UNIQUE (workspace_id, id)
);
CREATE INDEX job_ready ON job (next_attempt_at) WHERE state IN ('pending', 'running');

CREATE TABLE outbox (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    logical_key text NOT NULL,
    kind text NOT NULL,
    channel text NOT NULL DEFAULT 'internal',
    payload jsonb NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending', 'delivered_internal', 'failed')),
    attempts integer NOT NULL DEFAULT 0,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    delivered_at timestamptz,
    UNIQUE (workspace_id, id),
    UNIQUE (workspace_id, logical_key)
);

CREATE TABLE audit_event (
    workspace_id uuid NOT NULL REFERENCES workspace (id),
    id uuid PRIMARY KEY,
    actor_user_id uuid REFERENCES app_user (id),
    action text NOT NULL,
    target_type text NOT NULL,
    target_id uuid,
    before jsonb,
    after jsonb,
    correlation_id text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (workspace_id, id)
);
CREATE INDEX audit_event_target ON audit_event (workspace_id, target_type, target_id);
"""

FUNCTIONS = f"""
CREATE FUNCTION app_current_user_workspace_ids() RETURNS SETOF uuid
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT m.workspace_id FROM membership m
    WHERE m.user_id = {UID} AND m.status = 'active'
$$;
REVOKE ALL ON FUNCTION app_current_user_workspace_ids() FROM PUBLIC;

CREATE FUNCTION journal_balance_check() RETURNS trigger
LANGUAGE plpgsql SET search_path = public AS $$
DECLARE
    jid uuid;
    jws uuid;
    prev_ws text;
    is_posted boolean;
    n integer;
    d bigint;
    c bigint;
BEGIN
    IF TG_TABLE_NAME = 'journal' THEN
        jid := NEW.id;
        jws := NEW.workspace_id;
    ELSIF TG_OP = 'DELETE' THEN
        jid := OLD.journal_id;
        jws := OLD.workspace_id;
    ELSE
        jid := NEW.journal_id;
        jws := NEW.workspace_id;
    END IF;
    -- Evaluate under the journal's own workspace so a scope change cannot hide its lines.
    prev_ws := current_setting('app.workspace_id', true);
    PERFORM set_config('app.workspace_id', jws::text, true);
    SELECT status = 'posted' INTO is_posted FROM journal WHERE id = jid;
    SELECT count(*), coalesce(sum(debit_paise), 0), coalesce(sum(credit_paise), 0)
      INTO n, d, c FROM journal_line WHERE journal_id = jid;
    PERFORM set_config('app.workspace_id', coalesce(prev_ws, ''), true);
    IF is_posted IS NULL THEN
        IF n > 0 THEN
            RAISE EXCEPTION USING MESSAGE = 'journal lines without journal ' || jid::text,
                ERRCODE = '23514';
        END IF;
        RETURN NULL;
    END IF;
    IF is_posted AND (n < 2 OR d <> c OR d <= 0) THEN
        RAISE EXCEPTION USING
            MESSAGE = 'posted journal must have at least two lines and balanced nonzero totals (journal '
                || jid::text || ', lines ' || n::text || ', debit ' || d::text || ', credit ' || c::text || ')',
            ERRCODE = '23514', CONSTRAINT = 'journal_balanced';
    END IF;
    RETURN NULL;
END
$$;

CREATE CONSTRAINT TRIGGER journal_balanced
    AFTER INSERT OR UPDATE ON journal
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION journal_balance_check();

CREATE CONSTRAINT TRIGGER journal_line_balanced
    AFTER INSERT OR UPDATE OR DELETE ON journal_line
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION journal_balance_check();
"""

SCOPED_TABLES = (
    "invite",
    "short_ref_counter",
    "party",
    "party_role",
    "party_alias",
    "business_day",
    "draft_revision",
    "business_event",
    "lot",
    "arrival",
    "quantity_movement",
    "lot_charge",
    "advance",
    "journal",
    "journal_line",
    "confirmation_receipt",
    "opening_entry",
    "party_opening_status",
    "artifact",
    "outbox",
    "audit_event",
)

SPECIAL_POLICIES = f"""
CREATE POLICY workspace_scope ON workspace
    USING (id = {WS} OR id IN (SELECT app_current_user_workspace_ids()))
    WITH CHECK (id = {WS});

CREATE POLICY membership_scope ON membership
    USING (workspace_id = {WS} OR user_id = {UID})
    WITH CHECK (workspace_id = {WS});

CREATE POLICY draft_scope ON draft
    USING (workspace_id = {WS}
           OR (created_by = {UID} AND workspace_id IN (SELECT app_current_user_workspace_ids())))
    WITH CHECK (workspace_id = {WS});

CREATE POLICY job_scope ON job
    USING (workspace_id = {WS} OR current_setting('app.job_dispatch', true) = 'on')
    WITH CHECK (workspace_id = {WS} OR current_setting('app.job_dispatch', true) = 'on');
"""

INVITE_PHONE_POLICY = """
CREATE POLICY invite_intended_phone ON invite FOR SELECT
    USING (intended_phone = nullif(current_setting('app.verified_phone', true), ''));
"""


def _rls_sql() -> str:
    parts = []
    for table in (*SCOPED_TABLES, "workspace", "membership", "draft", "job"):
        parts.append(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        parts.append(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
    for table in SCOPED_TABLES:
        parts.append(
            f"CREATE POLICY {table}_scope ON {table} USING (workspace_id = {WS}) WITH CHECK (workspace_id = {WS});"
        )
    return "\n".join(parts) + SPECIAL_POLICIES + INVITE_PHONE_POLICY


def upgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql(SCHEMA)
    bind.exec_driver_sql(FUNCTIONS)
    bind.exec_driver_sql(_rls_sql())


def downgrade() -> None:
    raise NotImplementedError("slice 1 foundation is not reversible; restore from backup")

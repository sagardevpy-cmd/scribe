export type Paise = string;
export type DecimalString = string;
export type UUID = string;
export type Timestamp = string;

export type Language = "hi" | "en" | "te" | "ta" | "mr" | "pa" | "bn";
export type RolePreset = "owner" | "sales" | "payments" | "trusted";
export type Capability =
  | "record_arrivals"
  | "record_sales"
  | "record_payments"
  | "settle"
  | "manage_parties"
  | "merge_parties"
  | "amend_finalised"
  | "close_day"
  | "manage_settings"
  | "manage_staff"
  | "view_reports";

export interface ProviderStatus {
  configured: boolean;
}

export interface AppConfig {
  app_env: string;
  providers: {
    sms?: { configured: boolean; provider: "twilio" | "log" | null; label: string };
    speech: ProviderStatus;
    model: ProviderStatus;
    whatsapp: ProviderStatus & { enabled?: boolean };
  };
  sample_mode_available: boolean;
  auth?: { methods: string[] };
  whatsapp?: { enabled: boolean };
}

export interface Membership {
  membership_id: UUID;
  workspace_id: UUID;
  workspace_name: string;
  role_preset: RolePreset;
  capabilities: Capability[];
  is_sample: boolean;
}

export interface Me {
  user: {
    id: UUID;
    display_name: string | null;
    email?: string | null;
    phone_masked?: string | null;
    preferred_language: string | null;
    is_sample: boolean;
  };
  memberships: Membership[];
}

export interface SignupRequest {
  email: string;
  password: string;
  display_name?: string;
}

export type Configuration = "commission_agent" | "independent_broker";
export type CommissionPayer = "farmer" | "buyer" | "both" | "none";
export type ChargePayer = "farmer" | "buyer";

export interface CommissionCharge {
  payer: CommissionPayer;
  farmer_percent: DecimalString;
  buyer_percent: DecimalString;
}

export type LabourCharge =
  | { basis: "none" }
  | { basis: "per_unit"; payer: ChargePayer; rate_rupees: DecimalString; unit: string }
  | { basis: "flat_per_lot"; payer: ChargePayer };

export type TransportCharge = { basis: "none" } | { basis: "per_lot_confirmed"; payer: ChargePayer };

export interface Charges {
  commission: CommissionCharge;
  labour: LabourCharge;
  transport: TransportCharge;
}

export interface CreateWorkspaceRequest {
  business_name: string;
  mandi_city: string;
  shop_ref: string | null;
  configuration: Configuration;
  preferred_language: Language;
  day_close_reminder_time: string;
  charges: Charges;
}

export interface Workspace {
  id: UUID;
  business_name: string;
  mandi_city: string;
  shop_ref: string | null;
  configuration: Configuration;
  timezone: string;
  preferred_language: Language;
  day_close_reminder_time: string;
  charges: Charges;
  setup_status: string;
  is_sample: boolean;
  settings_version: number;
  created_at: Timestamp;
}

export interface InviteCreated {
  invite_id: UUID;
  token: string;
  invite_url: string;
  expires_at: Timestamp;
  email?: string;
}

export interface MembershipRow {
  membership_id: UUID;
  user: { id: UUID; display_name: string | null; email?: string | null; email_masked?: string | null; phone_masked?: string | null };
  role_preset: RolePreset;
  status: "active" | "revoked";
  created_at: Timestamp;
}

export type PartyRole = "farmer" | "buyer";

export interface Party {
  id: UUID;
  short_ref: string;
  display_name: string;
  original_script_name: string | null;
  roles: PartyRole[];
  locality: string | null;
  description: string | null;
  phone: string | null;
  aliases: string[];
  version: number;
  created_at: Timestamp;
}

export interface CreatePartyRequest {
  display_name: string;
  original_script_name?: string;
  roles: PartyRole[];
  locality?: string;
  description?: string;
  phone?: string;
  aliases?: string[];
}

export interface PartyBalanceSet {
  buyer_receivable_paise: Paise;
  farmer_payable_paise: Paise;
  farmer_advance_paise: Paise;
  party_credit_paise: Paise;
}

export interface MergedSourceBalances {
  party_id: UUID;
  short_ref: string;
  balances: PartyBalanceSet;
}

export interface PartyBalances {
  party_id: UUID;
  balances: PartyBalanceSet;
  opening_status: "known" | "unknown";
  /** Parties merged into this one; each keeps its own history. Present on servers with party merge. */
  merged_sources?: MergedSourceBalances[];
  /** Own balances plus every merged source's. */
  aggregated_balances?: PartyBalanceSet;
}

export type OpeningBalanceKind = "buyer_receivable" | "farmer_advance" | "farmer_payable";

export interface CreateOpeningBalanceRequest {
  party_id: UUID;
  kind: OpeningBalanceKind;
  amount_paise: Paise;
  effective_date: string;
  source_note: string;
}

export type AdvanceContext =
  | { kind: "none" }
  | { kind: "existing" }
  | { kind: "new_cash"; amount_paise: Paise };

export interface CreateLotRequest {
  farmer_id: UUID;
  crop: string;
  quantity: DecimalString;
  unit: string;
  advance_context: AdvanceContext;
  transport_paise?: Paise;
  labour_flat_paise?: Paise;
}

export interface CreateArrivalRequest {
  quantity: DecimalString;
  transport_paise?: Paise;
  labour_flat_paise?: Paise;
}

export interface LotArrival {
  id: UUID;
  quantity: DecimalString;
  confirmed_at: Timestamp;
  receipt_ref: string;
}

export interface Lot {
  id: UUID;
  short_ref: string;
  farmer: { id: UUID; short_ref: string; display_name: string };
  crop: string;
  unit: string;
  status: string;
  received_quantity: DecimalString;
  available_quantity: DecimalString;
  arrivals: LotArrival[];
  charge_snapshot: Record<string, unknown>;
  created_at: Timestamp;
}

export type DraftKind =
  | "party_create"
  | "lot_intake"
  | "lot_arrival"
  | "opening_balance"
  | "sale"
  | "collection"
  | "payout"
  | "advance"
  | "cost_payment"
  | "settlement"
  | "lot_return"
  | "lot_carry"
  | "lot_close"
  | "day_close"
  | "amendment"
  | "party_merge"
  | "document_delivery";
export type DraftStatus = "awaiting_confirmation" | "blocked" | "committed" | "cancelled" | "expired" | "superseded";

export interface JournalLine {
  account: string;
  party_ref: string | null;
  debit_paise: Paise;
  credit_paise: Paise;
}

export interface HandlingCharge {
  category: "labour" | "transport";
  payer: string;
  basis: string;
  amount_paise: Paise;
}

export type DraftEffect = string | { label?: string; description?: string; summary?: string; [key: string]: unknown };

export interface DraftPreview {
  summary: string;
  effects: DraftEffect[];
  journal_lines: JournalLine[];
  warnings: string[];
  missing_fields: string[];
  candidates?: Party[];
  proposed_lot_ref?: string;
  lot?: { id: UUID; short_ref: string } | null;
  farmer?: Party | { id: UUID; short_ref: string; display_name: string; locality?: string | null };
  crop?: string;
  quantity?: DecimalString;
  unit?: string;
  charge_snapshot?: Record<string, unknown>;
  handling_charges?: HandlingCharge[];
  stock_before?: DecimalString;
  stock_after?: DecimalString;
  party?: Partial<Party>;
  [key: string]: unknown;
}

export interface Receipt {
  id: UUID;
  short_ref: string;
  draft_id: UUID;
  kind: DraftKind;
  business_event_id: UUID | null;
  summary: string;
  created_at: Timestamp;
  result: { party?: Party; lot?: Lot; opening_balance?: Record<string, unknown>; [key: string]: unknown };
}

export interface Draft {
  id: UUID;
  workspace_id: UUID;
  kind: DraftKind;
  status: DraftStatus;
  revision: number;
  preview_hash: string;
  expires_at: Timestamp;
  payload: Record<string, unknown>;
  preview: DraftPreview;
  can_confirm: boolean;
  receipt: Receipt | null;
  created_at: Timestamp;
}

export interface ConfirmResult {
  receipt: Receipt;
  draft: Draft;
}

export interface ItemList<T> {
  items: T[];
}

export function accountLabel(user: { email?: string | null; email_masked?: string | null; phone_masked?: string | null }): string {
  return user.email ?? user.email_masked ?? user.phone_masked ?? "";
}

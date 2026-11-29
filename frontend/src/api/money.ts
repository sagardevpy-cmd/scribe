import { apiRequest } from "./client";
import type { DecimalString, Draft, Paise, Timestamp, UUID } from "./types";

export type PaymentMode = "cash" | "upi" | "bank" | "credit";
export type MoneyMode = Exclude<PaymentMode, "credit">;
export type CollectionMode = MoneyMode | "party_credit";

export interface CreateSaleRequest {
  lot_id: UUID;
  buyer_id: UUID;
  quantity: DecimalString;
  rate_rupees: DecimalString;
  price_unit: string;
  payment_mode: PaymentMode;
  amount_received_paise?: Paise;
}

export interface AllocationInput {
  debt_id: UUID;
  amount_paise: Paise;
}

export interface CreateCollectionRequest {
  party_id: UUID;
  amount_paise: Paise;
  mode: CollectionMode;
  allocations?: AllocationInput[] | null;
  note?: string;
}

export interface CreatePayoutRequest {
  farmer_id: UUID;
  amount_paise: Paise;
  mode: MoneyMode;
  excess_as_advance?: boolean;
  note?: string;
}

export interface CreateAdvanceRequest {
  farmer_id: UUID;
  amount_paise: Paise;
  mode: MoneyMode;
  lot_id?: UUID;
  note?: string;
}

export interface CreateCostPaymentRequest {
  category: "labour" | "transport";
  amount_paise: Paise;
  mode: MoneyMode;
  note?: string;
}

export type CreateSettlementRequest =
  | { subject: "lot"; lot_id: UUID; advance_ids?: UUID[] }
  | { subject: "farmer_day"; farmer_id: UUID; business_date?: string; advance_ids?: UUID[] };

export interface CreateReturnRequest {
  quantity: DecimalString;
  reason: string;
}

export interface LedgerEntry {
  entry_id?: string;
  line_no?: number;
  journal_id: UUID;
  business_event_id: UUID;
  event_kind: string;
  receipt_ref: string | null;
  memo: string | null;
  effective_date: string;
  posting_date: string;
  posted_at: Timestamp;
  account: string;
  debit_paise: Paise;
  credit_paise: Paise;
  running_balance_paise: Paise;
}

export interface LedgerDebt {
  debt_id: UUID;
  debt_type: string;
  account: string;
  effective_date: string;
  label: string;
  amount_paise: Paise;
  outstanding_paise: Paise;
}

export interface LedgerAllocation {
  id: UUID;
  payment_id: UUID;
  debt_id: UUID;
  amount_paise: Paise;
  money_account: string;
  effective_date: string;
  receipt_ref: string | null;
  reversed?: boolean;
}

export interface OutstandingAdvance {
  advance_id: UUID;
  source: string;
  effective_date: string;
  amount_paise: Paise;
  outstanding_paise: Paise;
}

export interface PartyLedger {
  party_id: UUID;
  entries: LedgerEntry[];
  debts: LedgerDebt[];
  allocations: LedgerAllocation[];
  advances: OutstandingAdvance[];
  balances: Record<string, Paise>;
}

export interface UnitConversion {
  id: UUID;
  from_unit: string;
  to_unit: string;
  factor: DecimalString;
  provenance: string;
  version: number;
  created_at: Timestamp;
}

export interface CreateUnitConversionRequest {
  from_unit: string;
  to_unit: string;
  factor: DecimalString;
  provenance: string;
}

const enc = encodeURIComponent;

export const moneyApi = {
  createSaleDraft: (workspaceId: string, body: CreateSaleRequest) =>
    apiRequest<Draft>("/api/sales/drafts", { method: "POST", body, workspaceId }),
  createCollectionDraft: (workspaceId: string, body: CreateCollectionRequest) =>
    apiRequest<Draft>("/api/collections/drafts", { method: "POST", body, workspaceId }),
  createPayoutDraft: (workspaceId: string, body: CreatePayoutRequest) =>
    apiRequest<Draft>("/api/payouts/drafts", { method: "POST", body, workspaceId }),
  createAdvanceDraft: (workspaceId: string, body: CreateAdvanceRequest) =>
    apiRequest<Draft>("/api/advances/drafts", { method: "POST", body, workspaceId }),
  createCostPaymentDraft: (workspaceId: string, body: CreateCostPaymentRequest) =>
    apiRequest<Draft>("/api/cost-payments/drafts", { method: "POST", body, workspaceId }),
  createSettlementDraft: (workspaceId: string, body: CreateSettlementRequest) =>
    apiRequest<Draft>("/api/settlements/drafts", { method: "POST", body, workspaceId }),
  createReturnDraft: (workspaceId: string, lotId: string, body: CreateReturnRequest) =>
    apiRequest<Draft>(`/api/lots/${enc(lotId)}/returns/drafts`, { method: "POST", body, workspaceId }),
  unitConversions: (workspaceId: string) => apiRequest<{ items: UnitConversion[] }>("/api/unit-conversions", { workspaceId }),
  createUnitConversion: (workspaceId: string, body: CreateUnitConversionRequest) =>
    apiRequest<UnitConversion>("/api/unit-conversions", { method: "POST", body, workspaceId }),
  partyLedger: (workspaceId: string, partyId: string) =>
    apiRequest<PartyLedger>(`/api/parties/${enc(partyId)}/ledger`, { workspaceId }),
};

export const moneyKeys = {
  conversions: (ws: string) => ["workspace", ws, "unit-conversions"] as const,
  ledger: (ws: string, partyId: string) => ["workspace", ws, "party", partyId, "ledger"] as const,
};

export const MODE_LABELS: Record<PaymentMode, string> = {
  cash: "Cash",
  upi: "UPI",
  bank: "Bank transfer",
  credit: "Credit (udhaar)",
};

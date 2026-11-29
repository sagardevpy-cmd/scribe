import { apiRequest } from "./client";
import type { DecimalString, Draft, Language, MembershipRow, RolePreset, Timestamp, UUID } from "./types";

export type DayStatus = "open" | "reviewing_close" | "closed" | "closed_with_amendments";

export interface BusinessDay {
  business_date: string;
  status: DayStatus;
  closed_at: Timestamp | null;
  closed_by_name?: string | null;
}

export type LotDisposition = "carry" | "return" | "close";

export interface DayCloseOpenLot {
  id: UUID;
  short_ref: string;
  crop: string;
  farmer_name?: string | null;
  available_quantity: DecimalString;
  unit: string;
  disposition: LotDisposition | "sold_out" | null;
  needs_disposition?: boolean;
}

export interface DayClosePendingDraft {
  id: UUID;
  kind: string;
  summary: string;
  created_at?: Timestamp;
}

export interface DayCloseFailedSource {
  id: UUID;
  kind?: string;
  received_at?: Timestamp;
  summary?: string;
  error?: string | null;
  source_type?: string;
  excluded?: boolean;
  exclusion_reason?: string | null;
}

export interface DayCloseExclusion {
  source_id: UUID;
  reason: string;
}

export interface DayClosePreview {
  business_date?: string;
  day_status?: DayStatus;
  pending_drafts?: DayClosePendingDraft[];
  stale_drafts?: DayClosePendingDraft[];
  pending_sources?: DayCloseFailedSource[];
  failed_sources?: DayCloseFailedSource[];
  open_lots?: DayCloseOpenLot[];
  charge_issues?: { lot_id?: UUID; short_ref?: string; message: string }[];
  exclusions?: DayCloseExclusion[];
  blockers?: string[];
}

export interface Notification {
  id: UUID;
  kind: string;
  title: string;
  body?: string | null;
  created_at: Timestamp;
  read_at: Timestamp | null;
  target?: { type: string; id: string } | null;
}

export interface NotificationList {
  items: Notification[];
  unread_count?: number;
}

export interface Preferences {
  preferred_language: Language | null;
  notify_in_app?: boolean;
  notify_whatsapp?: boolean;
  whatsapp_available?: boolean;
}

export interface LinkChallenge {
  challenge_id: UUID;
  code: string;
  expires_at: Timestamp;
  whatsapp_number?: string | null;
  channel_configured?: boolean;
  instructions?: string | null;
}

export interface ChannelIdentity {
  channel: string;
  phone_masked?: string;
  linked_at?: Timestamp;
}

export type AmendTargetKind = "opening_balance" | "sale" | "arrival" | "lot_arrival" | "lot_intake" | "payment";

export interface AmendmentSide {
  summary?: string;
  fields?: Record<string, unknown>;
  receipt_ref?: string;
  kind?: string;
  effective_date?: string;
  posting_date?: string;
}

export interface AmendmentPreview {
  original?: AmendmentSide;
  replacement?: AmendmentSide;
  effective_date?: string;
  posting_date?: string;
  prior_period?: boolean;
  action?: "replace" | "reverse";
  reason?: string;
  links?: { original_ref?: string; reversal_ref?: string | null; replacement_ref?: string | null };
}

export interface PartyBalanceSet {
  buyer_receivable_paise: string;
  farmer_payable_paise: string;
  farmer_advance_paise: string;
  party_credit_paise: string;
}

export interface MergeImpact {
  lots?: number;
  sales?: number;
  payments?: number;
  balances_moved?: { label: string; amount_paise: string }[];
  journal_lines?: number;
  opening_entries?: number;
  open_drafts?: number;
  source_balances?: PartyBalanceSet;
  target_balances?: PartyBalanceSet;
  roles_added_to_target?: string[];
}

const enc = encodeURIComponent;

export const s4api = {
  currentDay: (workspaceId: string) => apiRequest<BusinessDay>("/api/business-days/current", { workspaceId }),
  dayCloseDraft: (workspaceId: string, body: { business_date?: string; exclusions?: DayCloseExclusion[] }) =>
    apiRequest<Draft>("/api/day-close/drafts", { method: "POST", body, workspaceId }),

  carryDraft: (workspaceId: string, lotId: string) =>
    apiRequest<Draft>(`/api/lots/${enc(lotId)}/carry/drafts`, { method: "POST", body: {}, workspaceId }),
  closeLotDraft: (workspaceId: string, lotId: string) =>
    apiRequest<Draft>(`/api/lots/${enc(lotId)}/close/drafts`, { method: "POST", body: {}, workspaceId }),

  updateMembership: (workspaceId: string, membershipId: string, body: { role_preset?: RolePreset; status?: "revoked" }) =>
    apiRequest<MembershipRow>(`/api/memberships/${enc(membershipId)}`, { method: "PATCH", body, workspaceId }),
  preferences: () => apiRequest<Preferences>("/api/preferences"),
  updatePreferences: (body: Partial<Preferences>) => apiRequest<Preferences>("/api/preferences", { method: "PATCH", body }),

  notifications: (workspaceId: string) => apiRequest<NotificationList>("/api/notifications", { workspaceId }),
  markRead: (workspaceId: string, id: string) =>
    apiRequest<unknown>(`/api/notifications/${enc(id)}/read`, { method: "POST", workspaceId }),
  markAllRead: (workspaceId: string) => apiRequest<unknown>("/api/notifications/read-all", { method: "POST", workspaceId }),

  createLinkChallenge: (workspaceId: string) =>
    apiRequest<LinkChallenge>("/api/link-challenges", { method: "POST", body: {}, workspaceId }),
  channelIdentities: () => apiRequest<{ items: ChannelIdentity[] }>("/api/channel-identities"),

  amendmentDraft: (
    workspaceId: string,
    body: { target_kind: AmendTargetKind; target_id: string; action: "replace" | "reverse"; replacement?: Record<string, unknown>; reason: string },
  ) => apiRequest<Draft>("/api/amendments/drafts", { method: "POST", body, workspaceId }),

  mergeDraft: (workspaceId: string, source_party_id: string, target_party_id: string) =>
    apiRequest<Draft>("/api/parties/merge-drafts", { method: "POST", body: { source_party_id, target_party_id }, workspaceId }),

};

export const s4keys = {
  currentDay: (ws: string) => ["workspace", ws, "business-day"] as const,
  notifications: (ws: string) => ["workspace", ws, "notifications"] as const,
  channelIdentities: ["channel-identities"] as const,
  preferences: ["preferences"] as const,
};

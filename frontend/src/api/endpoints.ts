import { apiRequest } from "./client";
import type {
  AppConfig,
  ConfirmResult,
  CreateArrivalRequest,
  CreateLotRequest,
  CreateOpeningBalanceRequest,
  CreatePartyRequest,
  CreateWorkspaceRequest,
  Draft,
  InviteCreated,
  ItemList,
  Lot,
  Me,
  MembershipRow,
  SignupRequest,
  Party,
  PartyBalances,
  PartyRole,
  RolePreset,
  Workspace,
} from "./types";

function qs(params: Record<string, string | undefined | null>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) search.set(key, value);
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}

const enc = encodeURIComponent;

export const api = {
  config: () => apiRequest<AppConfig>("/api/config"),

  me: () => apiRequest<Me>("/api/auth/me"),
  signup: (body: SignupRequest) => apiRequest<Me>("/api/auth/signup", { method: "POST", body }),
  login: (email: string, password: string) => apiRequest<Me>("/api/auth/login", { method: "POST", body: { email, password } }),
  changePassword: (current_password: string, new_password: string) =>
    apiRequest<unknown>("/api/auth/password", { method: "POST", body: { current_password, new_password } }),
  logout: () => apiRequest<void>("/api/auth/logout", { method: "POST" }),
  startSample: () => apiRequest<Me>("/api/sample/session", { method: "POST" }),

  createWorkspace: (body: CreateWorkspaceRequest) => apiRequest<Workspace>("/api/workspaces", { method: "POST", body }),
  workspace: (id: string) => apiRequest<Workspace>(`/api/workspaces/${enc(id)}`, { workspaceId: id }),

  memberships: (workspaceId: string) =>
    apiRequest<ItemList<MembershipRow>>(`/api/workspaces/${enc(workspaceId)}/memberships`, { workspaceId }),
  createInvite: (workspaceId: string, email: string, role_preset: RolePreset) =>
    apiRequest<InviteCreated>("/api/invites", { method: "POST", body: { email, role_preset }, workspaceId }),
  acceptInvite: (token: string) => apiRequest<Me>(`/api/invites/${enc(token)}/accept`, { method: "POST" }),

  parties: (workspaceId: string, q?: string, role?: PartyRole | "") =>
    apiRequest<ItemList<Party>>(`/api/parties${qs({ q: q?.trim(), role: role || undefined })}`, { workspaceId }),
  party: (workspaceId: string, id: string) => apiRequest<Party>(`/api/parties/${enc(id)}`, { workspaceId }),
  partyBalances: (workspaceId: string, id: string) =>
    apiRequest<PartyBalances>(`/api/parties/${enc(id)}/balances`, { workspaceId }),
  createPartyDraft: (workspaceId: string, body: CreatePartyRequest) =>
    apiRequest<Draft>("/api/parties/drafts", { method: "POST", body, workspaceId }),

  createOpeningBalanceDraft: (workspaceId: string, body: CreateOpeningBalanceRequest) =>
    apiRequest<Draft>("/api/opening-balances/drafts", { method: "POST", body, workspaceId }),
  markOpeningNone: (workspaceId: string, party_id: string) =>
    apiRequest<unknown>("/api/opening-balances/none", { method: "POST", body: { party_id }, workspaceId }),

  lots: (workspaceId: string, q?: string, status?: string) =>
    apiRequest<ItemList<Lot>>(`/api/lots${qs({ q: q?.trim(), status })}`, { workspaceId }),
  lot: (workspaceId: string, id: string) => apiRequest<Lot>(`/api/lots/${enc(id)}`, { workspaceId }),
  createLotDraft: (workspaceId: string, body: CreateLotRequest) =>
    apiRequest<Draft>("/api/lots/drafts", { method: "POST", body, workspaceId }),
  createArrivalDraft: (workspaceId: string, lotId: string, body: CreateArrivalRequest) =>
    apiRequest<Draft>(`/api/lots/${enc(lotId)}/arrivals/drafts`, { method: "POST", body, workspaceId }),

  draft: (workspaceId: string, id: string) => apiRequest<Draft>(`/api/drafts/${enc(id)}`, { workspaceId }),
  patchDraft: (workspaceId: string, id: string, expected_revision: number, patch: Record<string, unknown>) =>
    apiRequest<Draft>(`/api/drafts/${enc(id)}`, { method: "PATCH", body: { expected_revision, patch }, workspaceId }),
  confirmDraft: (workspaceId: string, id: string, revision: number, preview_hash: string, idempotency_key: string) =>
    apiRequest<ConfirmResult>(`/api/drafts/${enc(id)}/confirm`, {
      method: "POST",
      body: { revision, preview_hash, idempotency_key },
      workspaceId,
    }),
  cancelDraft: (workspaceId: string, id: string) =>
    apiRequest<Draft>(`/api/drafts/${enc(id)}/cancel`, { method: "POST", workspaceId }),
};

export const queryKeys = {
  config: ["config"] as const,
  me: ["me"] as const,
  workspace: (id: string) => ["workspace", id] as const,
  memberships: (id: string) => ["workspace", id, "memberships"] as const,
  parties: (ws: string, q: string, role: string) => ["workspace", ws, "parties", { q, role }] as const,
  partiesAll: (ws: string) => ["workspace", ws, "parties"] as const,
  party: (ws: string, id: string) => ["workspace", ws, "party", id] as const,
  partyBalances: (ws: string, id: string) => ["workspace", ws, "party", id, "balances"] as const,
  lots: (ws: string, q: string, status: string) => ["workspace", ws, "lots", { q, status }] as const,
  lotsAll: (ws: string) => ["workspace", ws, "lots"] as const,
  lot: (ws: string, id: string) => ["workspace", ws, "lot", id] as const,
  draft: (id: string) => ["draft", id] as const,
};

import { useQuery } from "@tanstack/react-query";
import { documentKeys, documentsApi } from "../../api/documents";
import { netToUs } from "../../components/app/balance";
import { todayInKolkata } from "../../lib/format";

interface BalanceRow {
  party_id?: string;
  buyer_receivable_paise?: string;
  party_credit_paise?: string;
  farmer_payable_paise?: string;
  farmer_advance_paise?: string;
  opening_status?: string;
}

export interface PartyPosition {
  toUs: string;
  buyer_receivable_paise: string;
  party_credit_paise: string;
  farmer_payable_paise: string;
  farmer_advance_paise: string;
  opening_unknown: boolean;
}

function rows(raw: unknown): BalanceRow[] {
  if (typeof raw !== "object" || raw === null) return [];
  const items = (raw as { items?: unknown }).items;
  return Array.isArray(items) ? (items as BalanceRow[]) : [];
}

export function mergePositions(buyerRows: BalanceRow[], farmerRows: BalanceRow[]): Map<string, PartyPosition> {
  const out = new Map<string, PartyPosition>();
  for (const r of [...buyerRows, ...farmerRows]) {
    if (!r.party_id) continue;
    const cur = out.get(r.party_id) ?? {
      toUs: "0",
      buyer_receivable_paise: "0",
      party_credit_paise: "0",
      farmer_payable_paise: "0",
      farmer_advance_paise: "0",
      opening_unknown: false,
    };
    if (r.buyer_receivable_paise !== undefined) cur.buyer_receivable_paise = r.buyer_receivable_paise;
    if (r.party_credit_paise !== undefined) cur.party_credit_paise = r.party_credit_paise;
    if (r.farmer_payable_paise !== undefined) cur.farmer_payable_paise = r.farmer_payable_paise;
    if (r.farmer_advance_paise !== undefined) cur.farmer_advance_paise = r.farmer_advance_paise;
    cur.opening_unknown = cur.opening_unknown || r.opening_status === "unknown";
    cur.toUs = netToUs(cur);
    out.set(r.party_id, cur);
  }
  return out;
}

/** Every party's current position in two report calls (buyer dues + farmer payables), refreshed on a short poll. */
export function usePartyPositions(workspaceId: string, enabled: boolean) {
  const today = todayInKolkata();
  const opts = { enabled, staleTime: 5_000, refetchInterval: 10_000, retry: false } as const;
  const buyers = useQuery({
    queryKey: documentKeys.report(workspaceId, "buyer-dues", today),
    queryFn: () => documentsApi.report(workspaceId, "buyer-dues", { date: today }),
    ...opts,
  });
  const farmers = useQuery({
    queryKey: documentKeys.report(workspaceId, "farmer-payables", today),
    queryFn: () => documentsApi.report(workspaceId, "farmer-payables", { date: today }),
    ...opts,
  });
  const ready = buyers.isSuccess && farmers.isSuccess;
  return {
    ready,
    loading: enabled && (buyers.isPending || farmers.isPending),
    positions: ready ? mergePositions(rows(buyers.data), rows(farmers.data)) : new Map<string, PartyPosition>(),
  };
}

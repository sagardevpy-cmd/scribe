import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ApiError, isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import type { Party, PartyRole } from "../api/types";

export function useDebounced<T>(value: T, delay = 250): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(value), delay);
    return () => window.clearTimeout(id);
  }, [value, delay]);
  return debounced;
}

export function useParties(workspaceId: string, q: string, role: PartyRole | "") {
  return useQuery({
    queryKey: queryKeys.parties(workspaceId, q.trim(), role),
    queryFn: () => api.parties(workspaceId, q, role),
    placeholderData: keepPreviousData,
  });
}

function routeMissing(error: unknown): boolean {
  return isApiError(error) && (error.status === 405 || (error.status === 404 && error.code !== "not_found"));
}

export async function fetchParty(workspaceId: string, id: string): Promise<Party> {
  try {
    return await api.party(workspaceId, id);
  } catch (error) {
    if (!routeMissing(error)) throw error;
    const list = await api.parties(workspaceId);
    const found = list.items.find((p) => p.id === id);
    if (!found) throw new ApiError(404, "not_found", "We could not find that party in this business.");
    return found;
  }
}

export function useParty(workspaceId: string, id: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.party(workspaceId, id ?? ""),
    queryFn: () => fetchParty(workspaceId, id ?? ""),
    enabled: Boolean(id),
  });
}

export function useLots(workspaceId: string, q: string, status = "") {
  return useQuery({
    queryKey: queryKeys.lots(workspaceId, q.trim(), status),
    queryFn: () => api.lots(workspaceId, q, status || undefined),
    placeholderData: keepPreviousData,
  });
}

export function useLot(workspaceId: string, id: string) {
  return useQuery({ queryKey: queryKeys.lot(workspaceId, id), queryFn: () => api.lot(workspaceId, id) });
}

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";
import { useNavigate } from "react-router";
import { isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import type { AppConfig, Me } from "../api/types";
import { clearScopedState, lastWorkspace } from "../lib/storage";
import { clearOfflineQueue } from "../features/offline/queue";

export function whatsappEnabledIn(config: AppConfig | undefined): boolean {
  return (config?.whatsapp?.enabled ?? config?.providers.whatsapp.enabled) === true;
}

export function useConfig() {
  return useQuery({ queryKey: queryKeys.config, queryFn: api.config, staleTime: 60_000 });
}

export async function fetchMeOrNull(): Promise<Me | null> {
  try {
    return await api.me();
  } catch (error) {
    if (isApiError(error) && error.status === 401) return null;
    throw error;
  }
}

export function useMe() {
  return useQuery({ queryKey: queryKeys.me, queryFn: fetchMeOrNull, staleTime: 30_000 });
}

export function homePathFor(me: Me): string {
  const memberships = me.memberships;
  if (memberships.length === 0) return me.user.is_sample ? "/" : "/onboarding";
  if (memberships.length === 1) return `/w/${memberships[0]!.workspace_id}`;
  const last = lastWorkspace.get();
  if (last && memberships.some((m) => m.workspace_id === last)) return `/w/${last}`;
  return "/businesses";
}

export function useSignOut() {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  return useCallback(async () => {
    try {
      await api.logout();
    } catch {
      // The session is cleared locally even if the server is unreachable.
    }
    await queryClient.cancelQueries();
    queryClient.clear();
    clearScopedState();
    await clearOfflineQueue().catch(() => undefined);
    queryClient.setQueryData(queryKeys.me, null);
    await navigate("/", { replace: true });
  }, [navigate, queryClient]);
}

/** WhatsApp UI is shown only when the server explicitly says the channel is enabled (D39: off by default). */
export function useWhatsAppEnabled(): boolean {
  const config = useConfig();
  return whatsappEnabledIn(config.data);
}

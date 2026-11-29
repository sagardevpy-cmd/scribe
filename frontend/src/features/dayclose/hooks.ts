import { useQuery } from "@tanstack/react-query";
import { isApiError } from "../../api/client";
import { s4api, s4keys, type BusinessDay } from "../../api/s4";

export function useCurrentDay(workspaceId: string) {
  return useQuery({
    queryKey: s4keys.currentDay(workspaceId),
    queryFn: async (): Promise<BusinessDay | null> => {
      try {
        return await s4api.currentDay(workspaceId);
      } catch (error) {
        if (isApiError(error) && (error.status === 404 || error.status === 405)) return null;
        throw error;
      }
    },
    staleTime: 30_000,
  });
}

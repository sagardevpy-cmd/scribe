import { useQuery } from "@tanstack/react-query";
import { isApiError } from "../../api/client";
import { s4api, s4keys, type NotificationList } from "../../api/s4";

export function useNotifications(workspaceId: string) {
  return useQuery({
    queryKey: s4keys.notifications(workspaceId),
    queryFn: async (): Promise<NotificationList | null> => {
      try {
        return await s4api.notifications(workspaceId);
      } catch (error) {
        if (isApiError(error) && (error.status === 404 || error.status === 405)) return null;
        throw error;
      }
    },
    refetchInterval: 60_000,
    staleTime: 15_000,
  });
}

export function unreadCount(list: NotificationList | null | undefined): number {
  if (!list) return 0;
  return list.unread_count ?? list.items.filter((n) => !n.read_at).length;
}

export function targetPath(target: { type: string; id: string } | null | undefined): string | null {
  if (!target) return null;
  switch (target.type) {
    case "draft":
      return `drafts/${target.id}`;
    case "lot":
      return `lots/${target.id}`;
    case "party":
      return `parties/${target.id}`;
    case "day":
      return "day-close";
    default:
      return null;
  }
}

import { useQuery } from "@tanstack/react-query";
import { moneyApi, moneyKeys, type UnitConversion } from "../../api/money";
import { useWorkspace } from "../../state/workspace";

export function useUnitConversions() {
  const ws = useWorkspace();
  return useQuery({ queryKey: moneyKeys.conversions(ws.workspaceId), queryFn: () => moneyApi.unitConversions(ws.workspaceId), staleTime: 60_000 });
}

/** Latest version per direction; the inverse direction is never derived. */
export function latestConversions(items: UnitConversion[]): UnitConversion[] {
  const best = new Map<string, UnitConversion>();
  for (const c of items) {
    const key = `${c.from_unit}>${c.to_unit}`;
    const prev = best.get(key);
    if (!prev || c.version > prev.version) best.set(key, c);
  }
  return [...best.values()];
}

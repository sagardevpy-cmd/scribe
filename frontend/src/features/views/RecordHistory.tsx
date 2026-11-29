import type { ReactNode } from "react";
import { Alert, SkeletonList } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";
import { GROUP_ORDER, useScopedActivity, type ActivityScope } from "./activity";
import { GROUP_META } from "./describe";
import { ActivityLine, SectionTitle } from "./parts";

/**
 * Everything recorded against one lot or one party, grouped in the order of the day story
 * (came in, sold, money, leftover stock, corrections). Read-only; each line opens its receipt.
 */
export function RecordHistory({ scope, title, emptyText, fallback }: { scope: ActivityScope; title: string; emptyText: string; fallback?: ReactNode }) {
  const ws = useWorkspace();
  const history = useScopedActivity(ws.workspaceId, scope);
  const headingId = "lot_id" in scope ? "lot-history-title" : "party-history-title";

  if (history.isPending) return <SkeletonList rows={3} label="Loading history…" />;
  if (history.isError) return <Alert tone="error">{history.error.message}</Alert>;
  if (history.data === null) return <>{fallback ?? null}</>;
  const items = history.data;

  return (
    <section aria-labelledby={headingId} className="rounded-xl border border-line bg-white p-3 shadow-card sm:p-4" data-testid="record-history">
      <SectionTitle id={headingId} title={title} count={items.length || undefined} />
      {items.length === 0 ? (
        <p className="px-2 py-3 text-stone-600">{emptyText}</p>
      ) : (
        <div className="flex flex-col gap-4">
          {GROUP_ORDER.map((group) => {
            const groupItems = items.filter((i) => i.group === group);
            if (groupItems.length === 0) return null;
            const meta = GROUP_META[group];
            return (
              <div key={group} data-testid={`history-${group}`}>
                <h3 className="px-2 text-sm font-semibold tracking-wide text-stone-600 uppercase">
                  {meta.title} <span lang="hi" className="normal-case">· {meta.hindi}</span>
                </h3>
                <ul className="-mx-1 flex flex-col divide-y divide-line">
                  {groupItems.map((item) => (
                    <ActivityLine key={item.id} item={item} withDate />
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}

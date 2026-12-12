import { Alert, SkeletonList } from "../../components/ui";
import type { HintKey } from "../voice/hints";
import { GROUP_ORDER, type ActivityGroup, type DayActivity } from "./activity";
import { GROUP_META } from "./describe";
import { ActivityLine, SectionTitle, SpeakEntry, VoiceEmpty } from "./parts";

const ALWAYS_SHOWN: ActivityGroup[] = ["arrival", "sale", "money"];

const EMPTY_COPY: Record<"arrival" | "sale" | "money", { title: string; say: string; hint: HintKey }> = {
  arrival: { title: "No arrivals yet.", say: "Aaj Ramesh 40 crate tamatar laaya", hint: "arrival" },
  sale: { title: "No sales yet.", say: "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar", hint: "sale" },
  money: { title: "No money in or out yet.", say: "Salim ne 2000 cash diye", hint: "payment" },
};

const STAGGER = ["stagger-1", "stagger-2", "stagger-3", "stagger-4"];

const SECTION_HINT: Partial<Record<ActivityGroup, HintKey>> = { arrival: "arrival", sale: "sale", money: "payment", lot: "return" };

/**
 * The day as a story, in the order it happens at the mandi: farmers arrive with lots,
 * sales are spoken against those lots, then money moves, then leftover stock and day close.
 */
export function TodayTimeline({ data, loading, error, isToday, canSpeak }: { data: DayActivity | undefined; loading: boolean; error: Error | null; isToday: boolean; canSpeak: boolean }) {
  if (loading && !data) return <SkeletonList rows={4} label="Loading the day…" />;
  if (error && !data) return <Alert tone="error">{error.message}</Alert>;
  const items = data?.items ?? [];

  if (!isToday && items.length === 0) {
    return (
      <div className="rounded-card border border-dashed border-line-strong bg-surface-muted px-5 py-8 text-center text-stone-700" data-testid="timeline-empty-past">
        Nothing was recorded on this day.
      </div>
    );
  }

  const firstEmpty = GROUP_ORDER.find((group) => ALWAYS_SHOWN.includes(group) && !items.some((i) => i.group === group));

  return (
    <ol className="flex flex-col gap-5" aria-label="The day, in order" data-testid="day-timeline">
      {GROUP_ORDER.filter((group) => {
        const n = items.filter((i) => i.group === group).length;
        if (n > 0) return true;
        if (!isToday || !ALWAYS_SHOWN.includes(group)) return false;
        return group === "arrival" || data?.complete !== false;
      }).map((group, index) => {
        const groupItems = items.filter((i) => i.group === group);
        const meta = GROUP_META[group];
        const hint = SECTION_HINT[group];
        const id = `story-${group}`;
        return (
          <li key={group} className={`animate-fade-up relative ${STAGGER[Math.min(index, 3)]}`} data-testid={`story-${group}`}>
            <section aria-labelledby={id} className="rounded-card border border-line bg-white p-3 shadow-card sm:p-4">
              <SectionTitle
                id={id}
                title={`${index + 1}. ${meta.title}`}
                hindi={meta.hindi}
                count={groupItems.length || undefined}
                action={hint && canSpeak && isToday && groupItems.length > 0 ? <SpeakEntry hint={hint} label="Speak" size="sm" /> : null}
              />
              {groupItems.length === 0 ? (
                canSpeak ? (
                  <VoiceEmpty icon={meta.icon} {...EMPTY_COPY[group as "arrival" | "sale" | "money"]} showSpeak={group === firstEmpty} />
                ) : (
                  <p className="px-2 py-3 text-stone-600">{EMPTY_COPY[group as "arrival" | "sale" | "money"].title}</p>
                )
              ) : (
                <ul className="-mx-1 flex flex-col divide-y divide-line">
                  {groupItems.map((item) => (
                    <ActivityLine key={item.id} item={item} />
                  ))}
                </ul>
              )}
            </section>
          </li>
        );
      })}
      {data && !data.complete ? (
        <li>
          <Alert tone="info" live={false}>
            This server shows arrivals only. Sales and money will appear here after the next update.
          </Alert>
        </li>
      ) : null}
    </ol>
  );
}

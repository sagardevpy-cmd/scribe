import { Link } from "react-router";
import { LotCard } from "../../components/records/LotCard";
import { Alert, Card, Loading, PageTitle } from "../../components/ui";
import { useLots } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

function ActionTile({ to, title, description }: { to: string; title: string; description: string }) {
  return (
    <Link to={to} className="flex min-h-24 flex-col justify-center rounded-2xl bg-brand-800 px-4 py-4 text-white shadow-sm hover:bg-brand-900">
      <span className="text-xl font-bold">{title}</span>
      <span className="text-sm text-brand-100">{description}</span>
    </Link>
  );
}

export function Home() {
  const ws = useWorkspace();
  const lots = useLots(ws.workspaceId, "", "open");
  const open = (lots.data?.items ?? []).filter((l) => l.status === "open");
  return (
    <>
      <PageTitle sub={ws.workspace?.mandi_city ?? undefined}>{ws.businessName}</PageTitle>
      {ws.can("record_sales") ? (
        <Link
          to={ws.path("assistant")}
          className="mb-3 flex min-h-28 items-center gap-4 rounded-2xl bg-brand-900 px-5 py-4 text-white shadow-md hover:bg-brand-800"
          data-testid="home-speak"
        >
          <span className="flex size-16 shrink-0 items-center justify-center rounded-full bg-white/15" aria-hidden="true">
            <svg viewBox="0 0 24 24" className="size-9" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
              <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3zM5 11a7 7 0 0 0 14 0M12 18v3" />
            </svg>
          </span>
          <span className="flex flex-col">
            <span className="text-2xl font-bold">Speak a sale</span>
            <span className="text-brand-100">Record or type it, then check and confirm</span>
          </span>
        </Link>
      ) : null}
      <div className="grid gap-3 sm:grid-cols-2">
        {ws.can("record_sales") ? <ActionTile to={ws.path("sales/new")} title="New sale" description="Lot, buyer, quantity and rate" /> : null}
        {ws.can("record_payments") ? <ActionTile to={ws.path("money")} title="Money" description="Received, paid, advances" /> : null}
        {ws.can("record_arrivals") ? <ActionTile to={ws.path("lots/new")} title="New lot arrival" description="Farmer, crop and quantity" /> : null}
        {ws.can("manage_parties") ? <ActionTile to={ws.path("parties/new")} title="Add a farmer or buyer" description="With village or shop details" /> : null}
      </div>

      <Card className="mt-6" labelledBy="open-lots-title">
        <div className="flex items-baseline justify-between gap-3">
          <h2 id="open-lots-title" className="text-lg font-bold">
            Open lots
          </h2>
          <Link to={ws.path("lots")} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
            All lots
          </Link>
        </div>
        {lots.isPending ? (
          <Loading label="Loading lots…" />
        ) : lots.isError ? (
          <Alert tone="error">{lots.error.message}</Alert>
        ) : open.length === 0 ? (
          <p className="py-2 text-stone-700">No open lots yet. Record a lot arrival to see stock here.</p>
        ) : (
          <ul className="mt-2 flex flex-col gap-2">
            {open.slice(0, 6).map((lot) => (
              <li key={lot.id}>
                <LotCard lot={lot} to={ws.path(`lots/${lot.id}`)} />
              </li>
            ))}
          </ul>
        )}
      </Card>
    </>
  );
}

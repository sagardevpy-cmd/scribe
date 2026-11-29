import { Link, useParams } from "react-router";
import { isApiError } from "../../api/client";
import { Alert, Card, LinkButton, Loading, PageTitle, RefBadge } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { formatDateTime } from "../../lib/format";
import { useLot } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

export function LotDetail() {
  const { lotId = "" } = useParams();
  const ws = useWorkspace();
  const lot = useLot(ws.workspaceId, lotId);

  if (lot.isPending) return <Loading label="Loading lot…" />;
  if (lot.isError) {
    return (
      <>
        <PageTitle>Lot</PageTitle>
        <Alert tone="error">{isApiError(lot.error, "not_found") ? "This lot does not exist in this business." : lot.error.message}</Alert>
      </>
    );
  }
  const l = lot.data;
  return (
    <>
      <PageTitle>
        <span className="flex flex-wrap items-center gap-2">
          {l.crop} <RefBadge>{l.short_ref}</RefBadge>
        </span>
      </PageTitle>
      <p className="-mt-2 mb-4 text-stone-700">
        Farmer:{" "}
        <Link to={ws.path(`parties/${l.farmer.id}`)} className="inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          {l.farmer.display_name} ({l.farmer.short_ref})
        </Link>
      </p>

      <div className="grid grid-cols-2 gap-3">
        <Card>
          <p className="text-sm text-stone-600">Available</p>
          <p className="tabular text-3xl font-bold text-brand-800" data-testid="lot-detail-available">
            {formatQuantity(l.available_quantity, l.unit)}
          </p>
        </Card>
        <Card>
          <p className="text-sm text-stone-600">Received in total</p>
          <p className="tabular text-3xl font-bold">{formatQuantity(l.received_quantity, l.unit)}</p>
        </Card>
      </div>

      {ws.can("record_arrivals") && l.status === "open" ? (
        <LinkButton to={ws.path(`lots/${l.id}/arrivals/new`)} variant="secondary" block className="mt-4">
          Add another delivery
        </LinkButton>
      ) : null}

      <Card className="mt-4" labelledBy="arrivals-title">
        <h2 id="arrivals-title" className="text-lg font-bold">
          Deliveries
        </h2>
        {l.arrivals.length === 0 ? (
          <p className="text-stone-700">No confirmed deliveries yet.</p>
        ) : (
          <ol className="divide-y divide-stone-200">
            {l.arrivals.map((a, i) => (
              <li key={a.id} className="flex items-baseline justify-between gap-3 py-2">
                <span>
                  <span className="font-semibold">Delivery {i + 1}</span>
                  <span className="block text-sm text-stone-600">
                    {formatDateTime(a.confirmed_at)} · receipt {a.receipt_ref}
                  </span>
                </span>
                <span className="tabular text-lg font-semibold">{formatQuantity(a.quantity, l.unit)}</span>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </>
  );
}

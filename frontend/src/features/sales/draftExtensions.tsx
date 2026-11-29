import { useQuery } from "@tanstack/react-query";
import { api, queryKeys } from "../../api/endpoints";
import type { Draft, Receipt } from "../../api/types";
import { Amount, Card, KeyValues, LinkButton } from "../../components/ui";
import { formatQuantity } from "../../lib/decimal";
import { str } from "../../lib/payload";
import { useLot } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { CollectionDraftCard, CostPaymentDraftCard, PayoutDraftCard } from "../payments/PaymentDraftCards";
import { ReturnDraftCard, SettlementDraftCard } from "../settlement/SettlementDraftCard";
import { DeliveryDraftCard } from "../statements/DeliveryDraftCard";
import { SaleDraftCard, type ExtensionProps } from "./SaleDraftCard";
import { hasDraftExtension } from "./draftKinds";
import { obj, paise } from "./previewData";

const CARDS: Record<string, (props: ExtensionProps) => React.JSX.Element> = {
  sale: SaleDraftCard,
  collection: CollectionDraftCard,
  payout: PayoutDraftCard,
  advance: PayoutDraftCard,
  cost_payment: CostPaymentDraftCard,
  settlement: SettlementDraftCard,
  lot_return: ReturnDraftCard,
  document_delivery: DeliveryDraftCard,
};


export function DraftExtension(props: ExtensionProps) {
  const Comp = CARDS[props.draft.kind];
  return Comp ? <Comp {...props} /> : null;
}

export function ReceiptExtras({ draft, receipt }: { draft: Draft; receipt: Receipt }) {
  const ws = useWorkspace();
  if (!hasDraftExtension(draft.kind)) return null;
  const result = obj((receipt.result as Record<string, unknown>)[draft.kind]) ?? {};
  const lotId = str(obj(result["lot"])?.["id"]) ?? str(result["lot_id"]) ?? str(draft.payload["lot_id"]);
  const buyerId = str(obj(result["buyer"])?.["id"]) ?? (draft.kind === "collection" ? str(draft.payload["party_id"]) : null);
  const saleId = draft.kind === "sale" ? str(result["id"]) : null;
  const paymentId = ["collection", "payout", "advance", "cost_payment"].includes(draft.kind) ? str(result["payment_id"]) : null;
  const amendTarget = saleId ? { kind: "sale", id: saleId } : paymentId ? { kind: "payment", id: paymentId } : null;
  return (
    <Card labelledBy="receipt-extras-title">
      <h2 id="receipt-extras-title" className="text-lg font-bold">
        Now
      </h2>
      {lotId && (draft.kind === "sale" || draft.kind === "lot_return") ? <LotNow lotId={lotId} /> : null}
      {buyerId ? <BuyerDueNow buyerId={buyerId} /> : null}
      <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        {draft.kind === "sale" ? (
          <>
            <LinkButton to={ws.path("assistant")} variant="secondary">
              Speak another sale
            </LinkButton>
            <LinkButton to={ws.path(lotId ? `sales/new?lot=${encodeURIComponent(lotId)}` : "sales/new")} variant="secondary">
              Another sale
            </LinkButton>
          </>
        ) : null}
        {draft.kind === "settlement" && str(draft.payload["lot_id"]) ? (
          <LinkButton to={ws.path(`statements?lot=${encodeURIComponent(str(draft.payload["lot_id"])!)}`)} variant="secondary">
            Issue lot patti
          </LinkButton>
        ) : null}
        {buyerId ? (
          <LinkButton to={ws.path(`parties/${buyerId}`)} variant="secondary">
            Open buyer account
          </LinkButton>
        ) : null}
        {amendTarget && ws.can("amend_finalised") ? (
          <LinkButton to={ws.path(`amend/${amendTarget.kind}/${encodeURIComponent(amendTarget.id)}`)} variant="ghost">
            Correct this
          </LinkButton>
        ) : null}
      </div>
    </Card>
  );
}

function LotNow({ lotId }: { lotId: string }) {
  const ws = useWorkspace();
  const lot = useLot(ws.workspaceId, lotId);
  if (!lot.data) return null;
  return (
    <KeyValues
      items={[
        {
          label: `Lot ${lot.data.short_ref} stock`,
          value: <span data-testid="receipt-lot-stock">{formatQuantity(lot.data.available_quantity, lot.data.unit)}</span>,
        },
      ]}
    />
  );
}

function BuyerDueNow({ buyerId }: { buyerId: string }) {
  const ws = useWorkspace();
  const b = useQuery({ queryKey: queryKeys.partyBalances(ws.workspaceId, buyerId), queryFn: () => api.partyBalances(ws.workspaceId, buyerId) });
  if (!b.data) return null;
  return (
    <KeyValues
      items={[
        { label: "Buyer due", value: <span data-testid="receipt-buyer-due"><Amount paise={b.data.balances.buyer_receivable_paise} /></span> },
        ...(paise(b.data.balances.party_credit_paise) && b.data.balances.party_credit_paise !== "0"
          ? [{ label: "Credit held for this buyer", value: <Amount paise={b.data.balances.party_credit_paise} /> }]
          : []),
      ]}
    />
  );
}

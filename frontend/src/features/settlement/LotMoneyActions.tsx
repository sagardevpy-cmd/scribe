import type { Lot } from "../../api/types";
import { LinkButton } from "../../components/ui";
import { compareDecimal } from "../../lib/decimal";
import { useWorkspace } from "../../state/workspace";

export function LotMoneyActions({ lot }: { lot: Lot }) {
  const ws = useWorkspace();
  const hasStock = compareDecimal(lot.available_quantity, "0") > 0;
  const open = lot.status === "open";
  const enc = encodeURIComponent(lot.id);
  return (
    <div className="mt-4 flex flex-col gap-2 sm:flex-row sm:flex-wrap">
      {open && hasStock && ws.can("record_sales") ? (
        <LinkButton to={ws.path(`sales/new?lot=${enc}`)} block className="sm:w-auto">
          Sell from this lot
        </LinkButton>
      ) : null}
      {lot.status !== "closed" && ws.can("settle") ? (
        <LinkButton to={ws.path(`lots/${lot.id}/settle`)} variant="secondary">
          Settle lot
        </LinkButton>
      ) : null}
      {open && hasStock && ws.can("record_arrivals") ? (
        <LinkButton to={ws.path(`lots/${lot.id}/return`)} variant="secondary">
          Return stock to farmer
        </LinkButton>
      ) : null}
      <LinkButton to={ws.path(`statements?lot=${enc}`)} variant="secondary">
        Lot patti
      </LinkButton>
    </div>
  );
}

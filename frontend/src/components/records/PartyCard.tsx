import { Link } from "react-router";
import type { Party } from "../../api/types";
import { RefBadge } from "../ui";

export function PartyCard({ party, to }: { party: Party; to: string }) {
  return (
    <Link
      to={to}
      className="flex min-h-16 flex-col justify-center rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm hover:border-brand-700"
      data-testid="party-card"
    >
      <span className="flex flex-wrap items-center gap-2">
        <span className="font-bold break-words">{party.display_name}</span>
        <RefBadge>{party.short_ref}</RefBadge>
        {party.original_script_name ? <span className="text-stone-700">{party.original_script_name}</span> : null}
      </span>
      <span className="text-sm text-stone-700">
        {[party.roles.map((r) => (r === "farmer" ? "Farmer" : "Buyer")).join(" and "), party.locality, party.phone ? `Phone ${party.phone}` : null]
          .filter(Boolean)
          .join(" · ")}
      </span>
    </Link>
  );
}

import { Link } from "react-router";
import type { Party } from "../../api/types";
import { RefBadge } from "../ui";
import { Avatar, RowChevron } from "./Avatar";
import { toneForRoles } from "./avatarTone";

export function PartyCard({ party, to }: { party: Party; to: string }) {
  return (
    <Link
      to={to}
      className="group lift press focus-ring flex min-h-16 items-start gap-3 rounded-card border border-line bg-white px-3.5 py-3 shadow-card transition-colors hover:border-brand-300 sm:px-4"
      data-testid="party-card"
    >
      <span className="mt-0.5 shrink-0">
          <Avatar name={party.display_name} tone={toneForRoles(party.roles)} />
        </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex flex-wrap items-center gap-2">
          <span className="font-bold break-words">{party.display_name}</span>
          <RefBadge>{party.short_ref}</RefBadge>
          {party.original_script_name ? <span className="text-stone-700">{party.original_script_name}</span> : null}
        </span>
        <span className="text-sm text-stone-700">
          {[party.roles.map((r) => (r === "farmer" ? "Farmer" : "Buyer")).join(" and "), party.locality, party.phone ? `Phone ${party.phone}` : null].filter(Boolean).join(" · ")}
        </span>
      </span>
      <span className="self-center">
          <RowChevron />
        </span>
    </Link>
  );
}

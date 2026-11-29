import type { Draft, DraftEffect, HandlingCharge, JournalLine, Party } from "../../api/types";
import { formatQuantity } from "../../lib/decimal";
import { accountLabel, formatDate } from "../../lib/format";
import { formatPaise, paiseSign } from "../../lib/money";
import { str } from "../../lib/payload";
import { Amount, Card, KeyValues, RefBadge } from "../ui";

function effectText(effect: DraftEffect): string {
  if (typeof effect === "string") return effect;
  return str(effect.label) ?? str(effect.description) ?? str(effect.summary) ?? JSON.stringify(effect);
}

export function EffectsList({ effects }: { effects: DraftEffect[] }) {
  if (!effects.length) return null;
  return (
    <ul className="list-disc space-y-1 pl-5">
      {effects.map((e, i) => (
        <li key={i}>{effectText(e)}</li>
      ))}
    </ul>
  );
}

export function WarningsList({ warnings }: { warnings: string[] }) {
  if (!warnings.length) return null;
  return (
    <div className="rounded-xl border-l-4 border-amber-600 bg-amber-50 px-4 py-3 text-amber-950">
      <p className="font-bold">Please check</p>
      <ul className="mt-1 list-disc pl-5">
        {warnings.map((w, i) => (
          <li key={i}>{w}</li>
        ))}
      </ul>
    </div>
  );
}

export function JournalTable({ lines }: { lines: JournalLine[] }) {
  return (
    <Card labelledBy="journal-title">
      <h2 id="journal-title" className="text-lg font-bold">
        Account entries
      </h2>
      {lines.length === 0 ? (
        <p className="mt-1 text-stone-700">No money entries. This only records stock.</p>
      ) : (
        <div className="mt-2 -mx-1 overflow-x-auto">
          <table className="w-full min-w-0 border-collapse text-left text-sm sm:text-base">
            <caption className="sr-only">Debit and credit lines that will be saved</caption>
            <thead>
              <tr className="border-b border-stone-300 text-stone-600">
                <th scope="col" className="px-1 py-2 font-semibold">Account</th>
                <th scope="col" className="px-1 py-2 text-right font-semibold">Debit</th>
                <th scope="col" className="px-1 py-2 text-right font-semibold">Credit</th>
              </tr>
            </thead>
            <tbody>
              {lines.map((l, i) => (
                <tr key={i} className="border-b border-stone-200 align-top">
                  <th scope="row" className="px-1 py-2 font-normal">
                    <span className="block font-semibold">{accountLabel(l.account)}</span>
                    {l.party_ref ? <RefBadge>{l.party_ref}</RefBadge> : null}
                  </th>
                  <td className="tabular px-1 py-2 text-right whitespace-nowrap">{paiseSign(l.debit_paise) ? formatPaise(l.debit_paise) : "—"}</td>
                  <td className="tabular px-1 py-2 text-right whitespace-nowrap">{paiseSign(l.credit_paise) ? formatPaise(l.credit_paise) : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

export function PartyIdentity({ party, compact = false }: { party: Partial<Party> & { display_name?: string }; compact?: boolean }) {
  return (
    <div className="min-w-0">
      <p className="flex flex-wrap items-center gap-2">
        <span className={`${compact ? "text-base" : "text-lg"} font-bold break-words`}>{party.display_name ?? "Unnamed"}</span>
        {party.short_ref ? <RefBadge>{party.short_ref}</RefBadge> : null}
      </p>
      {party.original_script_name ? <p className="text-stone-800">{party.original_script_name}</p> : null}
      <p className="text-sm text-stone-700">
        {[party.roles?.map((r) => (r === "farmer" ? "Farmer" : "Buyer")).join(" and "), party.locality, party.phone ? `Phone ${party.phone}` : null]
          .filter(Boolean)
          .join(" · ") || "No locality or phone recorded"}
      </p>
      {party.description ? <p className="text-sm text-stone-700">{party.description}</p> : null}
    </div>
  );
}

export function PartyDraftPreview({ draft }: { draft: Draft }) {
  const p = { ...(draft.preview.party ?? {}), ...pickPartyFields(draft.payload) };
  const aliases = Array.isArray(p.aliases) ? p.aliases : [];
  return (
    <Card labelledBy="party-preview-title">
      <h2 id="party-preview-title" className="text-lg font-bold">
        New person
      </h2>
      <KeyValues
        items={[
          { label: "Name", value: p.display_name ?? "—" },
          { label: "Name in own script", value: p.original_script_name ?? "—" },
          { label: "Role", value: p.roles?.map((r) => (r === "farmer" ? "Farmer" : "Buyer")).join(" and ") ?? "—" },
          { label: "Village or locality", value: p.locality ?? "Not given" },
          { label: "Description", value: p.description ?? "Not given" },
          { label: "Phone", value: p.phone ?? "Not given" },
          { label: "Other names", value: aliases.length ? aliases.join(", ") : "None" },
        ]}
      />
    </Card>
  );
}

function pickPartyFields(payload: Record<string, unknown>): Partial<Party> {
  const out: Partial<Party> = {};
  const name = str(payload["display_name"]);
  if (name) out.display_name = name;
  const script = str(payload["original_script_name"]);
  if (script) out.original_script_name = script;
  if (Array.isArray(payload["roles"])) out.roles = payload["roles"] as Party["roles"];
  const locality = str(payload["locality"]);
  if (locality) out.locality = locality;
  const description = str(payload["description"]);
  if (description) out.description = description;
  const phone = str(payload["phone"]);
  if (phone) out.phone = phone;
  if (Array.isArray(payload["aliases"])) out.aliases = (payload["aliases"] as unknown[]).filter((a): a is string => typeof a === "string");
  return out;
}

function HandlingCharges({ charges }: { charges: HandlingCharge[] }) {
  if (!charges.length) return <p className="text-stone-700">No handling charges for this delivery.</p>;
  return (
    <ul className="divide-y divide-stone-200">
      {charges.map((c, i) => (
        <li key={i} className="flex items-baseline justify-between gap-3 py-2">
          <span>
            <span className="font-semibold">{c.category === "labour" ? "Labour" : "Transport"}</span>
            <span className="block text-sm text-stone-600">Paid by the {c.payer}</span>
          </span>
          <Amount paise={c.amount_paise} />
        </li>
      ))}
    </ul>
  );
}

function StockChange({ before, after, unit }: { before?: string | undefined; after?: string | undefined; unit?: string | undefined }) {
  return (
    <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-2 rounded-xl bg-stone-100 p-3 text-center" data-testid="stock-change">
      <div>
        <p className="text-sm text-stone-600">Stock now</p>
        <p className="tabular text-2xl font-bold" data-testid="stock-before">{formatQuantity(before ?? "0", unit)}</p>
      </div>
      <span aria-hidden="true" className="text-2xl text-stone-500">→</span>
      <div>
        <p className="text-sm text-stone-600">After you confirm</p>
        <p className="tabular text-2xl font-bold text-brand-800" data-testid="stock-after">{formatQuantity(after ?? "—", unit)}</p>
      </div>
    </div>
  );
}

function advanceText(payload: Record<string, unknown>): string {
  const ctx = payload["advance_context"];
  if (ctx && typeof ctx === "object") {
    const kind = (ctx as { kind?: unknown }).kind;
    if (kind === "existing") return "Already recorded earlier (nothing new is posted)";
    if (kind === "new_cash") return `New cash advance of ${formatPaise(str((ctx as { amount_paise?: unknown }).amount_paise))}`;
  }
  return "No advance";
}

export function LotDraftPreview({ draft }: { draft: Draft }) {
  const pv = draft.preview;
  const unit = pv.unit ?? str(draft.payload["unit"]) ?? undefined;
  const quantity = pv.quantity ?? str(draft.payload["quantity"]);
  const farmer = pv.farmer;
  const isArrival = draft.kind === "lot_arrival";
  const lotRef = pv.proposed_lot_ref ?? pv.lot?.short_ref ?? str(pv["lot_ref"]);
  return (
    <Card labelledBy="lot-preview-title">
      <h2 id="lot-preview-title" className="flex flex-wrap items-center gap-2 text-lg font-bold">
        {isArrival ? "Another delivery for lot" : "New lot"}
        {lotRef ? <RefBadge>{lotRef}</RefBadge> : null}
      </h2>
      {farmer ? (
        <div className="mt-2">
          <PartyIdentity party={farmer} compact />
        </div>
      ) : null}
      <KeyValues
        items={[
          { label: "Crop", value: pv.crop ?? str(draft.payload["crop"]) ?? "—" },
          { label: isArrival ? "This delivery" : "Quantity", value: <span className="tabular">{formatQuantity(quantity, unit)}</span> },
          ...(isArrival ? [] : [{ label: "Advance", value: advanceText(draft.payload) }]),
        ]}
      />
      <div className="mt-3">
        <StockChange before={pv.stock_before} after={pv.stock_after} unit={unit} />
      </div>
      <h3 className="mt-4 font-bold">Handling charges</h3>
      <HandlingCharges charges={pv.handling_charges ?? []} />
    </Card>
  );
}

const OPENING_KIND_LABELS: Record<string, string> = {
  buyer_receivable: "Buyer owed you (to collect)",
  farmer_advance: "Advance you had given the farmer",
  farmer_payable: "You owed the farmer",
};

export function OpeningDraftPreview({ draft }: { draft: Draft }) {
  const p = draft.payload;
  const party = draft.preview.party;
  return (
    <Card labelledBy="opening-preview-title">
      <h2 id="opening-preview-title" className="text-lg font-bold">
        Opening balance
      </h2>
      {party ? (
        <div className="mt-2">
          <PartyIdentity party={party} compact />
        </div>
      ) : null}
      <KeyValues
        items={[
          { label: "Type", value: OPENING_KIND_LABELS[str(p["kind"]) ?? ""] ?? str(p["kind"]) ?? "—" },
          { label: "Amount", value: <Amount paise={str(p["amount_paise"])} size="lg" /> },
          { label: "As of", value: formatDate(str(p["effective_date"])) },
          { label: "Source", value: str(p["source_note"]) ?? "—" },
        ]}
      />
    </Card>
  );
}

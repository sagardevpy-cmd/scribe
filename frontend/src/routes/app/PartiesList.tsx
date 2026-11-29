import { useState } from "react";
import { Link } from "react-router";
import type { Party, PartyRole } from "../../api/types";
import { LENA_DENA_LABELS } from "../../components/app/balance";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { Alert, Amount, EmptyState, PageHeader, RefBadge, SkeletonList, StatTile, TextField } from "../../components/ui";
import { usePartyPositions, type PartyPosition } from "../../features/views/balances";
import { FilterPills, SpeakEntry, VoiceEmpty } from "../../features/views/parts";
import { useDebounced, useParties } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

function roleText(p: Party): string {
  return p.roles.map((r) => (r === "farmer" ? "Farmer" : "Buyer")).join(" and ");
}

function PartyRow({ party, position, showBalance }: { party: Party; position: PartyPosition | undefined; showBalance: boolean }) {
  const ws = useWorkspace();
  return (
    <li>
      <Link
        to={ws.path(`parties/${party.id}`)}
        className="flex min-h-16 items-center justify-between gap-3 rounded-xl border border-line bg-white px-4 py-3 shadow-card hover:border-brand-300"
        data-testid="party-card"
      >
        <span className="min-w-0">
          <span className="flex flex-wrap items-center gap-2">
            <span className="font-bold break-words text-stone-900">{party.display_name}</span>
            <RefBadge>{party.short_ref}</RefBadge>
            {party.original_script_name ? <span className="text-stone-700">{party.original_script_name}</span> : null}
          </span>
          <span className="block text-sm text-stone-600">{[roleText(party), party.locality].filter(Boolean).join(" · ")}</span>
        </span>
        {showBalance ? (
          <span className="shrink-0">
            <LenaDenaAmount toUsPaise={position?.toUs ?? "0"} size="sm" testId="party-balance" />
          </span>
        ) : null}
      </Link>
    </li>
  );
}

export function PartiesList() {
  const ws = useWorkspace();
  const [q, setQ] = useState("");
  const [role, setRole] = useState<PartyRole | "">("");
  const debounced = useDebounced(q);
  const parties = useParties(ws.workspaceId, debounced, role);
  const canBalances = ws.can("view_reports");
  const { positions, ready } = usePartyPositions(ws.workspaceId, canBalances);
  const items = parties.data?.items ?? [];

  let lena = 0n;
  let dena = 0n;
  for (const p of positions.values()) {
    const v = BigInt(p.toUs);
    if (v > 0n) lena += v;
    else dena -= v;
  }
  const canSpeak = ws.can("manage_parties");

  return (
    <>
      <PageHeader
        title="Farmers & Buyers"
        subtitle={<span lang="hi">किसान और व्यापारी</span>}
        actions={canSpeak ? <SpeakEntry hint="party" label="Speak a new party" /> : null}
      />
      {canBalances ? (
        <div className="mb-4 grid grid-cols-2 gap-3" data-testid="parties-totals">
          <StatTile
            label={`Total ${LENA_DENA_LABELS.lena.en}`}
            icon="arrowDown"
            tone="success"
            loading={!ready}
            value={<Amount paise={lena.toString()} size="lg" />}
            sub={<span lang="hi">{LENA_DENA_LABELS.lena.hi}</span>}
            testId="parties-total-lena"
          />
          <StatTile
            label={`Total ${LENA_DENA_LABELS.dena.en}`}
            icon="arrowUp"
            tone="warning"
            loading={!ready}
            value={<Amount paise={dena.toString()} size="lg" />}
            sub={<span lang="hi">{LENA_DENA_LABELS.dena.hi}</span>}
            testId="parties-total-dena"
          />
        </div>
      ) : null}
      <div className="flex flex-col gap-3">
        <TextField label="Search" type="search" hint="Name, village, other names or phone digits" value={q} onChange={(e) => setQ(e.target.value)} id="party-search" autoComplete="off" />
        <FilterPills
          label="Show"
          value={role === "" ? "all" : role}
          onChange={(v) => setRole(v === "all" ? "" : v)}
          options={[
            { value: "all" as const, label: "Everyone" },
            { value: "farmer" as const, label: "Farmers" },
            { value: "buyer" as const, label: "Buyers" },
          ]}
        />
      </div>
      <div className="mt-4" aria-live="polite" aria-busy={parties.isFetching}>
        {parties.isPending ? (
          <SkeletonList rows={4} label="Loading farmers and buyers…" />
        ) : parties.isError ? (
          <Alert tone="error">{parties.error.message}</Alert>
        ) : items.length === 0 ? (
          debounced || role || !canSpeak ? (
            <EmptyState icon={debounced ? "search" : "users"} title={debounced ? `No one matches “${debounced}”.` : "No one here yet."}>
              {debounced ? "Try a different spelling, reference or village." : "Farmers and buyers appear here once they are spoken in."}
            </EmptyState>
          ) : (
            <VoiceEmpty icon="users" title="No farmers or buyers yet." say="Naya kisaan Ramesh, Baldi gaon" hint="party">
              A farmer is also added the first time you speak their arrival.
            </VoiceEmpty>
          )
        ) : (
          <>
            <p className="sr-only">{items.length} found</p>
            <ul className="flex flex-col gap-2">
              {items.map((p) => (
                <PartyRow key={p.id} party={p} position={positions.get(p.id)} showBalance={canBalances && ready} />
              ))}
            </ul>
          </>
        )}
      </div>
    </>
  );
}

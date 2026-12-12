import { useState } from "react";
import { Link } from "react-router";
import type { Party, PartyRole } from "../../api/types";
import { LENA_DENA_LABELS } from "../../components/app/balance";
import { LenaDenaAmount } from "../../components/app/LenaDenaAmount";
import { Avatar, RowChevron } from "../../components/records/Avatar";
import { toneForRoles } from "../../components/records/avatarTone";
import { Alert, Amount, EmptyState, PageHeader, RefBadge, SkeletonList, StatTile, TextField } from "../../components/ui";
import { usePartyPositions, type PartyPosition } from "../../features/views/balances";
import { FilterPills, SpeakEntry, VoiceEmpty } from "../../features/views/parts";
import { useDebounced, useParties } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";

function PartyRow({ party, position, showBalance }: { party: Party; position: PartyPosition | undefined; showBalance: boolean }) {
  const ws = useWorkspace();
  return (
    <li>
      <Link
        to={ws.path(`parties/${party.id}`)}
        className="group lift press focus-ring flex min-h-18 items-start gap-3 rounded-card border border-line bg-white px-3.5 py-3 shadow-card transition-colors hover:border-brand-300 sm:px-4"
        data-testid="party-card"
      >
        <span className="mt-0.5 shrink-0">
          <Avatar name={party.display_name} tone={toneForRoles(party.roles)} />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-bold break-words text-stone-900">{party.display_name}</span>
            <RefBadge>{party.short_ref}</RefBadge>
            {party.original_script_name ? <span className="text-sm text-stone-700">{party.original_script_name}</span> : null}
          </span>
          <span className="mt-1.5 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
            <span className="flex min-w-0 flex-wrap items-center gap-1.5 text-sm text-stone-600">
              {party.roles.map((r) => (
                <span key={r} className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-semibold ${r === "farmer" ? "bg-brand-50 text-brand-800" : "bg-accent-50 text-accent-800"}`}>
                  {r === "farmer" ? "Farmer" : "Buyer"}
                </span>
              ))}
              {party.locality ? <span className="min-w-0 break-words">{party.locality}</span> : null}
            </span>
            {showBalance ? (
              <span className="ml-auto shrink-0 text-right">
                <LenaDenaAmount toUsPaise={position?.toUs ?? "0"} size="sm" testId="party-balance" />
              </span>
            ) : null}
          </span>
        </span>
        <span className="self-center">
          <RowChevron />
        </span>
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
      <PageHeader title="Farmers & Buyers" subtitle={<span lang="hi">किसान और व्यापारी</span>} actions={canSpeak ? <SpeakEntry hint="party" label="Speak a new party" /> : null} />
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
            <ul className="grid gap-2.5 lg:grid-cols-2">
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

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate, useParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { OpeningBalanceKind } from "../../api/types";
import { PartyIdentity } from "../../components/draft/PreviewParts";
import { Alert, Button, Card, ChoiceGroup, ErrorSummary, Loading, PageTitle, TextField } from "../../components/ui";
import { todayInKolkata } from "../../lib/format";
import { rupeesToPaise } from "../../lib/money";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { MergedPartyNotice } from "../../features/sales/MergedPartyNotice";

type Errors = Partial<Record<"kind" | "amount" | "effective_date" | "source_note", string>>;

export function OpeningBalanceNew() {
  const { partyId = "" } = useParams();
  const ws = useWorkspace();
  const party = useParty(ws.workspaceId, partyId);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<OpeningBalanceKind | "">("");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState("");
  const [source, setSource] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const summaryRef = useRef<HTMLDivElement>(null);
  const today = todayInKolkata();

  const create = useMutation({
    mutationFn: (body: Parameters<typeof api.createOpeningBalanceDraft>[1]) => api.createOpeningBalanceDraft(ws.workspaceId, body),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
    onError: (error) => {
      if (isApiError(error, "validation_failed")) {
        const f = error.fields;
        setErrors({ kind: f["kind"], amount: f["amount_paise"], effective_date: f["effective_date"], source_note: f["source_note"] });
      }
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  if (party.isPending) return <Loading />;
  if (party.isError) return <Alert tone="error">{party.error.message}</Alert>;
  const p = party.data;

  const options = [
    ...(p.roles.includes("buyer") ? [{ value: "buyer_receivable" as const, label: "Buyer owed me", description: "Money still to collect from this buyer" }] : []),
    ...(p.roles.includes("farmer")
      ? [
          { value: "farmer_advance" as const, label: "I had given an advance", description: "Advance not yet recovered from this farmer" },
          { value: "farmer_payable" as const, label: "I owed the farmer", description: "Money still to pay this farmer" },
        ]
      : []),
  ];

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    if (!kind) errs.kind = "Choose what kind of balance this is.";
    const money = rupeesToPaise(amount);
    if (!money.ok) errs.amount = money.error;
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) errs.effective_date = "Choose the date of this balance.";
    else if (date > today) errs.effective_date = "The date cannot be in the future.";
    if (!source.trim()) errs.source_note = "Say where this comes from, for example “old khata page 12”.";
    setErrors(errs);
    if (Object.keys(errs).length || !kind || !money.ok) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    create.mutate({ party_id: p.id, kind, amount_paise: money.paise, effective_date: date, source_note: source.trim() });
  }

  const ids: Record<keyof Errors, string> = { kind: "ob-kind", amount: "ob-amount", effective_date: "ob-date", source_note: "ob-source" };
  const summary = (Object.entries(errors) as [keyof Errors, string | undefined][])
    .filter((e): e is [keyof Errors, string] => Boolean(e[1]))
    .map(([k, message]) => ({ id: ids[k], message }));

  return (
    <>
      <PageTitle sub="For amounts from before you started using TradeScribe. You will see a preview first.">Earlier balance</PageTitle>
      <Card className="mb-4">
        <PartyIdentity party={p} compact />
      </Card>
      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={summary} focusRef={summaryRef} />
        <ChoiceGroup id="ob-kind" legend="What kind of balance?" name="ob-kind" value={kind} onChange={setKind} error={errors.kind} options={options} />
        <TextField id="ob-amount" label="Amount" prefix="₹" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} error={errors.amount} />
        <TextField id="ob-date" label="As of date" type="date" max={today} value={date} onChange={(e) => setDate(e.target.value)} error={errors.effective_date} />
        <TextField
          id="ob-source"
          label="Where does this come from?"
          hint="For example: old khata book, page 12."
          value={source}
          onChange={(e) => setSource(e.target.value)}
          error={errors.source_note}
          maxLength={300}
        />
        {create.error && !isApiError(create.error, "validation_failed") ? <Alert tone="error">{create.error.message}</Alert> : null}
        <MergedPartyNotice error={create.error} />
        <Button type="submit" block loading={create.isPending} loadingText="Preparing preview…">
          Preview
        </Button>
      </form>
    </>
  );
}

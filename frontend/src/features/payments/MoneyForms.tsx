import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";
import {
  moneyApi,
  MODE_LABELS,
  type CreateAdvanceRequest,
  type CreateCollectionRequest,
  type CreateCostPaymentRequest,
  type CreatePayoutRequest,
  type CollectionMode,
  type MoneyMode,
} from "../../api/money";
import type { Party, PartyRole } from "../../api/types";
import { Alert, Button, ChoiceGroup, ErrorSummary, Loading, PageTitle, TextField } from "../../components/ui";
import { rupeesToPaise } from "../../lib/money";
import { useParty } from "../../state/queries";
import { useWorkspace } from "../../state/workspace";
import { MergedPartyNotice } from "../sales/MergedPartyNotice";
import { PartyPicker } from "../sales/pickers";
import { errorList, useDraftForm, type FieldErrors } from "../sales/useDraftForm";

const MODES: MoneyMode[] = ["cash", "upi", "bank"];

function ModeChoice<M extends CollectionMode>({
  value,
  onChange,
  error,
  allowCredit = false,
}: {
  value: M | "";
  onChange: (m: M) => void;
  error?: string | undefined;
  allowCredit?: boolean;
}) {
  const options: { value: M; label: string; description?: string }[] = MODES.map((m) => ({ value: m as M, label: MODE_LABELS[m] }));
  if (allowCredit) options.push({ value: "party_credit" as M, label: "Use buyer's credit", description: "Apply credit already held for this buyer; no new money" });
  return <ChoiceGroup<M> id="money-mode" legend="Paid by" name="mode" value={value} onChange={onChange} columns={2} error={error} options={options} />;
}

const IDS: Record<string, string> = {
  party: "money-party",
  party_id: "money-party",
  farmer_id: "money-party",
  amount_paise: "money-amount",
  mode: "money-mode",
  lot_id: "money-lot",
  category: "money-category",
  payee: "money-payee",
};

function usePrefillParty(role: PartyRole) {
  const ws = useWorkspace();
  const [params] = useSearchParams();
  const id = params.get(role) ?? params.get("party");
  const q = useParty(ws.workspaceId, id);
  return { loading: Boolean(id) && q.isPending, party: q.data?.roles.includes(role) ? q.data : null };
}

type PartyKind = "collection" | "payout" | "advance";

const COPY: Record<PartyKind, { title: string; sub: string; role: PartyRole; button: string }> = {
  collection: {
    title: "Money received from buyer",
    sub: "By default it is applied to the oldest dues first. You can change that on the preview.",
    role: "buyer",
    button: "Preview collection",
  },
  payout: {
    title: "Pay a farmer",
    sub: "Pays from what is owed to the farmer. Paying more than that needs a separate advance.",
    role: "farmer",
    button: "Preview payment",
  },
  advance: {
    title: "Give a new advance",
    sub: "New cash given to a farmer now, to be recovered at settlement.",
    role: "farmer",
    button: "Preview advance",
  },
};

export function CollectionNew() {
  return <PartyMoneyPage kind="collection" />;
}
export function PayoutNew() {
  return <PartyMoneyPage kind="payout" />;
}
export function AdvanceNew() {
  return <PartyMoneyPage kind="advance" />;
}

function PartyMoneyPage({ kind }: { kind: PartyKind }) {
  const prefill = usePrefillParty(COPY[kind].role);
  if (prefill.loading) return <Loading label="Loading…" />;
  return <PartyMoneyForm kind={kind} initialParty={prefill.party} />;
}

type Body = CreateCollectionRequest | CreatePayoutRequest | CreateAdvanceRequest;

function PartyMoneyForm({ kind, initialParty }: { kind: PartyKind; initialParty: Party | null }) {
  const ws = useWorkspace();
  const copy = COPY[kind];
  const [party, setParty] = useState<Party | null>(initialParty);
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState<CollectionMode | "">("");
  const [note, setNote] = useState("");
  const create = (workspaceId: string, body: Body) =>
    kind === "collection"
      ? moneyApi.createCollectionDraft(workspaceId, body as CreateCollectionRequest)
      : kind === "payout"
        ? moneyApi.createPayoutDraft(workspaceId, body as CreatePayoutRequest)
        : moneyApi.createAdvanceDraft(workspaceId, body as CreateAdvanceRequest);
  const form = useDraftForm<Body>(create, { party_id: "party", farmer_id: "party" });

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!party) errs["party"] = `Choose the ${copy.role}.`;
    const a = rupeesToPaise(amount);
    if (!a.ok) errs["amount_paise"] = a.error;
    if (!mode) errs["mode"] = "Choose cash, UPI or bank.";
    let body: Body | null = null;
    if (party && a.ok && mode) {
      const base = { amount_paise: a.paise, mode, ...(note.trim() ? { note: note.trim() } : {}) };
      if (kind === "collection") body = { ...base, party_id: party.id };
      else if (mode !== "party_credit") body = { ...base, mode, farmer_id: party.id };
    }
    form.submit(errs, body);
  }

  return (
    <>
      <PageTitle sub={copy.sub}>{copy.title}</PageTitle>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={errorList(form.errors, IDS)} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <PartyPicker
          id={IDS["party"]!}
          label={copy.role === "buyer" ? "Buyer" : "Farmer"}
          role={copy.role}
          workspaceId={ws.workspaceId}
          value={party}
          onChange={setParty}
          error={form.errors["party"]}
        />
        <TextField id={IDS["amount_paise"]} label="Amount" prefix="₹" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} error={form.errors["amount_paise"]} />
        <ModeChoice<CollectionMode> value={mode} onChange={setMode} error={form.errors["mode"]} allowCredit={kind === "collection"} />
        <TextField id="money-note" label="Note" optional value={note} onChange={(e) => setNote(e.target.value)} />
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          {copy.button}
        </Button>
      </form>
    </>
  );
}

export function CostPaymentNew() {
  const [category, setCategory] = useState<"labour" | "transport" | "">("");
  const [note, setNote] = useState("");
  const [amount, setAmount] = useState("");
  const [mode, setMode] = useState<MoneyMode | "">("");
  const form = useDraftForm<CreateCostPaymentRequest>(moneyApi.createCostPaymentDraft);

  function onSubmit(e: FormEvent) {
    e.preventDefault();
    const errs: FieldErrors = {};
    if (!category) errs["category"] = "Choose labour or transport.";
    const a = rupeesToPaise(amount);
    if (!a.ok) errs["amount_paise"] = a.error;
    if (!mode) errs["mode"] = "Choose cash, UPI or bank.";
    const body: CreateCostPaymentRequest | null =
      category && a.ok && mode
        ? { category, amount_paise: a.paise, mode, ...(note.trim() ? { note: note.trim() } : {}) }
        : null;
    form.submit(errs, body);
  }

  return (
    <>
      <PageTitle sub="Records paying labour or transport that is already owed. It is not a new expense.">Pay labour or transport</PageTitle>
      <form onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={errorList(form.errors, IDS)} focusRef={form.summaryRef} />
        <MergedPartyNotice error={form.lastError} />
        {form.formError ? (
          <Alert tone="error" title="Could not make the preview" focusRef={form.summaryRef}>
            {form.formError}
          </Alert>
        ) : null}
        <ChoiceGroup<"labour" | "transport">
          id={IDS["category"]}
          legend="What are you paying?"
          name="category"
          value={category}
          onChange={setCategory}
          columns={2}
          error={form.errors["category"]}
          options={[
            { value: "labour", label: "Labour (hamali)" },
            { value: "transport", label: "Transport" },
          ]}
        />
        <TextField id={IDS["amount_paise"]} label="Amount" prefix="₹" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} error={form.errors["amount_paise"]} />
        <ModeChoice value={mode} onChange={setMode} error={form.errors["mode"]} />
        <TextField id="cost-note" label="Note (who was paid, for which lot)" optional value={note} onChange={(e) => setNote(e.target.value)} />
        <Button type="submit" block className="min-h-14 text-lg" loading={form.pending} loadingText="Making preview…">
          Preview payment
        </Button>
      </form>
    </>
  );
}

function Tile({ to, title, description }: { to: string; title: string; description: string }) {
  return (
    <li>
      <Link to={to} className="flex min-h-16 flex-col justify-center rounded-2xl border border-stone-200 bg-white px-4 py-3 shadow-sm hover:border-brand-700">
        <span className="text-lg font-bold">{title}</span>
        <span className="text-sm text-stone-700">{description}</span>
      </Link>
    </li>
  );
}

export function MoneyHub() {
  const ws = useWorkspace();
  const canPay = ws.can("record_payments");
  return (
    <>
      <PageTitle sub="Every entry shows a preview first. Nothing is saved until you confirm.">Money</PageTitle>
      {!canPay ? (
        <Alert tone="info" live={false}>
          Your role does not allow recording payments. Ask the owner if you need this.
        </Alert>
      ) : (
        <ul className="flex flex-col gap-2">
          <Tile to={ws.path("money/collection/new")} title="Money received from buyer" description="Cash, UPI or bank; applied to dues" />
          <Tile to={ws.path("money/payout/new")} title="Pay a farmer" description="From what is owed to them" />
          <Tile to={ws.path("money/advance/new")} title="Give a new advance" description="Cash to a farmer, recovered later" />
          <Tile to={ws.path("money/cost/new")} title="Pay labour or transport" description="Settle hamali or transport owed" />
          {ws.can("settle") ? <Tile to={ws.path("settlements/farmer-day")} title="Settle farmer for a day" description="All of a farmer's sales on one day" /> : null}
        </ul>
      )}
    </>
  );
}

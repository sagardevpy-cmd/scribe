import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { queryKeys } from "../../api/endpoints";
import { s4api, type AmendTargetKind, type AmendmentPreview, type AmendmentSide } from "../../api/s4";
import type { Draft, Receipt } from "../../api/types";
import { Alert, Button, Card, ChoiceGroup, PageTitle, RefBadge, TextArea, TextField } from "../../components/ui";
import { normaliseDecimal } from "../../lib/decimal";
import { formatDate, fieldLabel } from "../../lib/format";
import { rupeesToPaise } from "../../lib/money";
import { useWorkspace } from "../../state/workspace";
import { DraftPanel } from "../dayclose/DraftPanel";
import { errorText, problemsOf } from "../dayclose/errors";

const KINDS: Record<AmendTargetKind, { title: string; fields: { key: string; label: string; money?: boolean }[] }> = {
  opening_balance: { title: "Correct an earlier balance", fields: [{ key: "amount_paise", label: "Correct amount (₹)", money: true }] },
  arrival: { title: "Correct a delivery", fields: [{ key: "quantity", label: "Correct quantity" }] },
  lot_arrival: { title: "Correct a delivery", fields: [{ key: "quantity", label: "Correct quantity" }] },
  lot_intake: { title: "Correct a lot intake", fields: [{ key: "quantity", label: "Correct quantity" }] },
  sale: {
    title: "Correct a sale",
    fields: [
      { key: "quantity", label: "Correct quantity" },
      { key: "rate_rupees", label: "Correct rate (₹)" },
    ],
  },
  payment: { title: "Correct a payment", fields: [{ key: "amount_paise", label: "Correct amount (₹)", money: true }] },
};

function isKind(v: string): v is AmendTargetKind {
  return v in KINDS;
}

export function AmendmentPage() {
  const { targetKind = "", targetId = "" } = useParams();
  const ws = useWorkspace();
  if (!isKind(targetKind)) {
    return (
      <>
        <PageTitle>Correct a record</PageTitle>
        <Alert tone="error">This kind of record cannot be corrected here.</Alert>
      </>
    );
  }
  if (!ws.can("amend_finalised")) {
    return (
      <>
        <PageTitle>{KINDS[targetKind].title}</PageTitle>
        <Alert tone="info" live={false} title="You cannot correct saved records">
          Only the owner or a trusted munim can correct a saved record. Ask them to make the correction.
        </Alert>
      </>
    );
  }
  return <AmendmentForm kind={targetKind} targetId={targetId} />;
}

function AmendmentForm({ kind, targetId }: { kind: AmendTargetKind; targetId: string }) {
  const ws = useWorkspace();
  const spec = KINDS[kind];
  const [values, setValues] = useState<Record<string, string>>({});
  const [reason, setReason] = useState("");
  const [action, setAction] = useState<"replace" | "reverse">("replace");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [draft, setDraft] = useState<Draft | null>(null);
  const [receipt, setReceipt] = useState<Receipt | null>(null);

  const start = useMutation({
    mutationFn: (replacement: Record<string, unknown> | null) =>
      s4api.amendmentDraft(ws.workspaceId, {
        target_kind: kind,
        target_id: targetId,
        action: replacement ? "replace" : "reverse",
        ...(replacement ? { replacement } : {}),
        reason: reason.trim(),
      }),
    onSuccess: setDraft,
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    const replacement: Record<string, unknown> = {};
    for (const f of action === "reverse" ? [] : spec.fields) {
      const raw = (values[f.key] ?? "").trim();
      if (!raw) continue;
      if (f.money) {
        const r = rupeesToPaise(raw);
        if (!r.ok) errs[f.key] = r.error;
        else replacement[f.key] = r.paise;
      } else {
        const v = normaliseDecimal(raw);
        if (!/^\d+(\.\d+)?$/.test(v)) errs[f.key] = "Enter a number.";
        else replacement[f.key] = v;
      }
    }
    if (action === "replace" && Object.keys(replacement).length === 0 && Object.keys(errs).length === 0)
      errs["_"] = "Enter at least one corrected value.";
    if (reason.trim().length < 3) errs["reason"] = "Write why this correction is needed.";
    setErrors(errs);
    if (Object.keys(errs).length) return;
    start.mutate(action === "reverse" ? null : replacement);
  }

  if (receipt) {
    return (
      <>
        <PageTitle>Correction saved</PageTitle>
        <Alert tone="success" title="Saved">
          {receipt.summary} <RefBadge>{receipt.short_ref}</RefBadge>
        </Alert>
        <p className="mt-3 text-stone-700">The original record and documents are kept. The correction is linked to them.</p>
        <Link to={ws.path()} className="mt-3 inline-flex min-h-11 items-center font-semibold text-brand-900 underline underline-offset-4">
          Back to home
        </Link>
      </>
    );
  }

  return (
    <>
      <PageTitle sub="The original stays in history. A linked correction is added; nothing is deleted.">{spec.title}</PageTitle>
      {draft ? (
        <DraftPanel
          draft={draft}
          title="Check the correction"
          confirmLabel="Confirm correction"
          onDraftChange={setDraft}
          onCancelled={() => setDraft(null)}
          invalidate={[[...queryKeys.lotsAll(ws.workspaceId)], [...queryKeys.partiesAll(ws.workspaceId)]]}
          onDone={setReceipt}
        >
          <AmendmentComparison preview={draft.preview as AmendmentPreview} />
        </DraftPanel>
      ) : (
        <Card>
          <form onSubmit={submit} noValidate className="flex flex-col gap-4">
            <ChoiceGroup
              name="amend-action"
              legend="What kind of correction?"
              value={action}
              onChange={setAction}
              options={[
                { value: "replace", label: "Change the values", description: "The original is reversed and a corrected entry is added." },
                { value: "reverse", label: "Reverse it completely", description: "The original is cancelled out. This is a bookkeeping entry, not a refund." },
              ]}
            />
            {(action === "reverse" ? [] : spec.fields).map((f) => (
              <TextField
                key={f.key}
                label={f.label}
                optional={spec.fields.length > 1}
                inputMode="decimal"
                prefix={f.money ? "₹" : undefined}
                value={values[f.key] ?? ""}
                onChange={(e) => setValues((v) => ({ ...v, [f.key]: e.target.value }))}
                error={errors[f.key]}
              />
            ))}
            <TextArea label="Why is this being corrected?" value={reason} onChange={(e) => setReason(e.target.value)} error={errors["reason"]} />
            {errors["_"] ? <Alert tone="error">{errors["_"]}</Alert> : null}
            {start.error ? (
              <Alert tone="error">
                {errorText(start.error)}
                {problemsOf(start.error).length > 0 ? (
                  <ul className="mt-1 list-disc pl-5">
                    {problemsOf(start.error).map((p, i) => (
                      <li key={i}>{p}</li>
                    ))}
                  </ul>
                ) : null}
              </Alert>
            ) : null}
            <Button type="submit" block loading={start.isPending} loadingText="Preparing preview…">
              Preview correction
            </Button>
          </form>
        </Card>
      )}
    </>
  );
}

function SideFields({ side }: { side: AmendmentSide | undefined }) {
  if (!side) return <p className="text-stone-600">—</p>;
  return (
    <div>
      {side.summary ? <p className="font-semibold">{side.summary}</p> : null}
      {side.fields ? (
        <dl className="mt-1 text-sm">
          {Object.entries(side.fields).map(([k, v]) => (
            <div key={k} className="flex justify-between gap-2">
              <dt className="text-stone-600">{fieldLabel(k)}</dt>
              <dd className="tabular font-semibold break-all">{typeof v === "string" || typeof v === "number" || typeof v === "boolean" ? String(v) : JSON.stringify(v)}</dd>
            </div>
          ))}
        </dl>
      ) : null}
    </div>
  );
}

export function AmendmentComparison({ preview }: { preview: AmendmentPreview }) {
  const originalDates = preview.original?.effective_date
    ? `Effective ${formatDate(preview.original.effective_date)} · posted ${formatDate(preview.original.posting_date)}`
    : null;
  return (
    <div className="flex flex-col gap-3" data-testid="amendment-compare">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-xl border border-stone-300 p-3">
          <h3 className="text-sm font-bold text-stone-600 uppercase">Original (kept)</h3>
          {preview.original?.receipt_ref ? <RefBadge>{preview.original.receipt_ref}</RefBadge> : null}
          <SideFields side={preview.original} />
          {originalDates ? <p className="mt-1 text-sm text-stone-600">{originalDates}</p> : null}
        </div>
        <div className="rounded-xl border-2 border-brand-700 p-3">
          <h3 className="text-sm font-bold text-brand-900 uppercase">{preview.action === "reverse" ? "Reversal only" : "Replacement"}</h3>
          {preview.action === "reverse" && !preview.replacement ? (
            <p className="text-stone-700">No replacement. The original is cancelled out.</p>
          ) : (
            <SideFields side={preview.replacement ?? undefined} />
          )}
        </div>
      </div>
      <dl className="grid grid-cols-2 gap-2 text-sm">
        <div>
          <dt className="text-stone-600">Effective date</dt>
          <dd className="font-semibold">{formatDate(preview.effective_date)}</dd>
        </div>
        <div>
          <dt className="text-stone-600">Posting date</dt>
          <dd className="font-semibold">{formatDate(preview.posting_date)}</dd>
        </div>
      </dl>
      {preview.prior_period ? (
        <Alert tone="warning" live={false}>
          This corrects a closed day. It is shown as a prior-period adjustment, not as new trade today. The original close stays as it was.
        </Alert>
      ) : null}
      {preview.links ? (
        <p className="text-sm text-stone-700">
          Linked records: original {preview.links.original_ref ? <RefBadge>{preview.links.original_ref}</RefBadge> : "—"}
          {preview.links.reversal_ref ? (
            <>
              {" "}
              · reversal <RefBadge>{preview.links.reversal_ref}</RefBadge>
            </>
          ) : null}
          {preview.links.replacement_ref ? (
            <>
              {" "}
              · replacement <RefBadge>{preview.links.replacement_ref}</RefBadge>
            </>
          ) : null}
        </p>
      ) : null}
      <p className="text-sm text-stone-700">A reversal is a bookkeeping entry, not a real refund of money.</p>
    </div>
  );
}

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { isFieldError } from "../../api/client";
import { moneyApi, moneyKeys } from "../../api/money";
import { Alert, Button, Card, Loading, SelectField, TextField } from "../../components/ui";
import { formatDateTime } from "../../lib/format";
import { UNIT_LABELS, UNITS } from "../../lib/decimal";
import { useWorkspace } from "../../state/workspace";
import { useUnitConversions } from "./conversions";

const FACTOR_RE = /^\d{1,7}(?:\.\d{1,6})?$/;

const unitOptions = UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u].one }));

export function UnitConversionsCard() {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const list = useUnitConversions();
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [factor, setFactor] = useState("");
  const [provenance, setProvenance] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const create = useMutation({
    mutationFn: () => moneyApi.createUnitConversion(ws.workspaceId, { from_unit: from, to_unit: to, factor: factor.trim(), provenance: provenance.trim() }),
    onSuccess: async () => {
      setFactor("");
      setProvenance("");
      await queryClient.invalidateQueries({ queryKey: moneyKeys.conversions(ws.workspaceId) });
    },
    onError: (e) => {
      if (isFieldError(e)) setErrors(e.fields);
    },
  });
  const canEdit = ws.can("manage_settings");

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    if (!from) errs["from_unit"] = "Choose the unit you count in.";
    if (!to) errs["to_unit"] = "Choose the unit the rate is quoted in.";
    if (from && to && from === to) errs["to_unit"] = "Choose two different units.";
    if (!FACTOR_RE.test(factor.trim()) || /^0+(?:\.0+)?$/.test(factor.trim())) errs["factor"] = "Enter an exact number greater than zero, for example 20.5 (up to 6 decimal places).";
    if (!provenance.trim()) errs["provenance"] = "Say how this was established, for example: weighed 5 crates on 29 Nov.";
    setErrors(errs);
    if (!Object.keys(errs).length) create.mutate();
  }

  const items = list.data?.items ?? [];
  return (
    <Card className="mt-4" labelledBy="conversions-title">
      <h2 id="conversions-title" className="text-lg font-bold">
        Unit conversions
      </h2>
      <p className="text-sm text-stone-700">
        Needed only when a sale is priced in a different unit than the lot is counted in (for example crates sold per kg). Nothing is guessed: each
        direction must be recorded. Recording the same pair again makes a new version; old sales keep the version they used.
      </p>
      {list.isPending ? (
        <Loading label="Loading conversions…" />
      ) : list.isError ? (
        <Alert tone="error">{list.error.message}</Alert>
      ) : items.length === 0 ? (
        <p className="mt-2 text-stone-700">No conversions recorded.</p>
      ) : (
        <ul className="mt-2 divide-y divide-stone-200" data-testid="conversion-list">
          {items.map((c) => (
            <li key={c.id} className="py-2">
              <p className="tabular font-semibold">
                1 {c.from_unit} = {c.factor} {c.to_unit} <span className="text-sm font-normal text-stone-600">· version {c.version}</span>
              </p>
              <p className="text-sm text-stone-700">
                {c.provenance} · {formatDateTime(c.created_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
      {canEdit ? (
        <form onSubmit={submit} noValidate className="mt-4 flex flex-col gap-3 border-t border-stone-200 pt-3">
          <h3 className="font-bold">Record a conversion</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <SelectField id="conv-from" label="1 unit of" value={from} onChange={(e) => setFrom(e.target.value)} options={unitOptions} placeholder="Choose" error={errors["from_unit"]} />
            <SelectField id="conv-to" label="equals, in" value={to} onChange={(e) => setTo(e.target.value)} options={unitOptions} placeholder="Choose" error={errors["to_unit"]} />
          </div>
          <TextField id="conv-factor" label="How many" inputMode="decimal" value={factor} onChange={(e) => setFactor(e.target.value)} error={errors["factor"]} hint="Exact number, for example 20.5" />
          <TextField id="conv-provenance" label="How this was established" value={provenance} onChange={(e) => setProvenance(e.target.value)} error={errors["provenance"]} />
          {create.isError && !isFieldError(create.error) ? <Alert tone="error">{create.error.message}</Alert> : null}
          {create.isSuccess ? <Alert tone="success">Conversion recorded.</Alert> : null}
          <Button type="submit" variant="secondary" loading={create.isPending} loadingText="Saving…">
            Record conversion
          </Button>
        </form>
      ) : null}
    </Card>
  );
}

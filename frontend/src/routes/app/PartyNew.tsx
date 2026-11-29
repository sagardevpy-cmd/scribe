import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { isApiError } from "../../api/client";
import { api, queryKeys } from "../../api/endpoints";
import type { CreatePartyRequest, PartyRole } from "../../api/types";
import { Alert, Button, ChoiceGroup, ErrorSummary, PageTitle, TextArea, TextField } from "../../components/ui";
import { normalisePhone } from "../../lib/phone";
import { useWorkspace } from "../../state/workspace";

type Errors = Partial<Record<"display_name" | "roles" | "phone" | "aliases", string>>;

export function PartyNew() {
  const ws = useWorkspace();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [params] = useSearchParams();
  const initialRole = params.get("role");
  const [name, setName] = useState("");
  const [script, setScript] = useState("");
  const [roles, setRoles] = useState<PartyRole[]>(initialRole === "farmer" || initialRole === "buyer" ? [initialRole] : []);
  const [locality, setLocality] = useState("");
  const [description, setDescription] = useState("");
  const [phone, setPhone] = useState("");
  const [aliases, setAliases] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const summaryRef = useRef<HTMLDivElement>(null);

  const create = useMutation({
    mutationFn: (body: CreatePartyRequest) => api.createPartyDraft(ws.workspaceId, body),
    onSuccess: async (draft) => {
      queryClient.setQueryData(queryKeys.draft(draft.id), draft);
      await navigate(ws.path(`drafts/${draft.id}`));
    },
    onError: (error) => {
      if (isApiError(error, "validation_failed")) {
        setErrors((e) => ({ ...e, ...(error.fields as Errors) }));
      }
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  function toggleRole(r: PartyRole) {
    setRoles((current) => (current.includes(r) ? current.filter((x) => x !== r) : [...current, r]));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: Errors = {};
    if (!name.trim()) errs.display_name = "Enter the person’s name.";
    if (roles.length === 0) errs.roles = "Choose farmer, buyer or both.";
    let phoneValue: string | undefined;
    if (phone.trim()) {
      const r = normalisePhone("+91", phone);
      if (r.ok) phoneValue = r.e164;
      else errs.phone = r.error;
    }
    setErrors(errs);
    if (Object.keys(errs).length) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    const aliasList = aliases
      .split(/[,\n]/)
      .map((a) => a.trim())
      .filter(Boolean);
    const body: CreatePartyRequest = { display_name: name.trim(), roles };
    if (script.trim()) body.original_script_name = script.trim();
    if (locality.trim()) body.locality = locality.trim();
    if (description.trim()) body.description = description.trim();
    if (phoneValue) body.phone = phoneValue;
    if (aliasList.length) body.aliases = aliasList;
    create.mutate(body);
  }

  const summary = Object.entries(errors)
    .filter((e): e is [string, string] => typeof e[1] === "string")
    .map(([k, message]) => ({ id: k === "roles" ? "party-roles" : `party-${k}`, message }));

  return (
    <>
      <PageTitle sub="You will see a preview before anything is saved.">Add a farmer or buyer</PageTitle>
      <form onSubmit={submit} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={summary} focusRef={summaryRef} />
        <TextField id="party-display_name" label="Name" hint="As you usually write it, for example Ramesh Kumar." value={name} onChange={(e) => setName(e.target.value)} error={errors.display_name} autoComplete="off" maxLength={120} />
        <TextField
          id="party-script"
          label="Name in their own script"
          optional
          hint="For example रमेश. Kept exactly as typed."
          value={script}
          onChange={(e) => setScript(e.target.value)}
          autoComplete="off"
          maxLength={120}
        />
        <ChoiceGroup
          id="party-roles"
          legend="Role"
          hint="One person can be both."
          name="roles"
          multiple
          value={roles}
          onChange={toggleRole}
          error={errors.roles}
          columns={2}
          options={[
            { value: "farmer" as const, label: "Farmer", description: "Brings produce" },
            { value: "buyer" as const, label: "Buyer", description: "Buys produce" },
          ]}
        />
        <TextField
          id="party-locality"
          label="Village or locality"
          optional
          hint="Helps tell apart people with the same name."
          value={locality}
          onChange={(e) => setLocality(e.target.value)}
          autoComplete="off"
          maxLength={120}
        />
        <TextArea
          id="party-description"
          label="Description"
          optional
          hint="For example shop name, or “tall, comes on Tuesdays”."
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          maxLength={300}
        />
        <TextField
          id="party-phone"
          label="Phone"
          optional
          type="tel"
          inputMode="tel"
          hint="Not required. Families may share one phone."
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          error={errors.phone}
          autoComplete="off"
        />
        <TextField
          id="party-aliases"
          label="Other names"
          optional
          hint="Separate with commas, for example Ramu, Ramesh bhai."
          value={aliases}
          onChange={(e) => setAliases(e.target.value)}
          error={errors.aliases}
          autoComplete="off"
        />
        {create.error && !isApiError(create.error, "validation_failed") ? <Alert tone="error">{create.error.message}</Alert> : null}
        <Button type="submit" block loading={create.isPending} loadingText="Preparing preview…">
          Preview
        </Button>
      </form>
    </>
  );
}

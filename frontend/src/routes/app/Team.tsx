import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, queryKeys } from "../../api/endpoints";
import type { InviteCreated, RolePreset } from "../../api/types";
import { Alert, Button, Card, ChoiceGroup, Loading, PageTitle, TextField } from "../../components/ui";
import { formatDateTime, ROLE_PRESET_LABELS } from "../../lib/format";
import { normalisePhone } from "../../lib/phone";
import { useWorkspace } from "../../state/workspace";

const PRESETS: Exclude<RolePreset, "owner">[] = ["sales", "payments", "trusted"];

function absoluteUrl(url: string): string {
  if (/^https?:\/\//.test(url)) return url;
  return `${window.location.origin}${url.startsWith("/") ? "" : "/"}${url}`;
}

export function Team() {
  const ws = useWorkspace();
  if (!ws.can("manage_staff")) {
    return (
      <>
        <PageTitle>Team</PageTitle>
        <Alert tone="info" live={false}>Only the owner can manage the team.</Alert>
      </>
    );
  }
  return <TeamManager />;
}

function TeamManager() {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const members = useQuery({ queryKey: queryKeys.memberships(ws.workspaceId), queryFn: () => api.memberships(ws.workspaceId) });
  const [countryCode, setCountryCode] = useState("+91");
  const [phone, setPhone] = useState("");
  const [preset, setPreset] = useState<Exclude<RolePreset, "owner"> | "">("");
  const [errors, setErrors] = useState<{ phone?: string; preset?: string }>({});
  const [invite, setInvite] = useState<InviteCreated | null>(null);
  const [copied, setCopied] = useState(false);

  const create = useMutation({
    mutationFn: (vars: { phone: string; preset: RolePreset }) => api.createInvite(ws.workspaceId, vars.phone, vars.preset),
    onSuccess: async (data) => {
      setInvite(data);
      setCopied(false);
      setPhone("");
      setPreset("");
      await queryClient.invalidateQueries({ queryKey: queryKeys.memberships(ws.workspaceId) });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: typeof errors = {};
    const r = normalisePhone(countryCode, phone);
    if (!r.ok) errs.phone = r.error;
    if (!preset) errs.preset = "Choose what this person can do.";
    setErrors(errs);
    if (!r.ok || !preset) return;
    create.mutate({ phone: r.e164, preset });
  }

  const link = invite ? absoluteUrl(invite.invite_url) : "";

  return (
    <>
      <PageTitle>Team</PageTitle>
      <Card labelledBy="members-title">
        <h2 id="members-title" className="text-lg font-bold">People with access</h2>
        {members.isPending ? (
          <Loading />
        ) : members.isError ? (
          <Alert tone="error">{members.error.message}</Alert>
        ) : (
          <ul className="divide-y divide-stone-200">
            {members.data.items.map((m) => (
              <li key={m.membership_id} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
                <span>
                  <span className="font-semibold">{m.user.display_name ?? m.user.phone_masked}</span>
                  {m.user.display_name ? <span className="block text-sm text-stone-600 tabular">{m.user.phone_masked}</span> : null}
                </span>
                <span className="text-right text-sm">
                  <span className="font-semibold">{ROLE_PRESET_LABELS[m.role_preset]?.label ?? m.role_preset}</span>
                  {m.status === "revoked" ? <span className="block text-red-800">Access removed</span> : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="mt-4" labelledBy="invite-title">
        <h2 id="invite-title" className="text-lg font-bold">Invite a munim</h2>
        <p className="text-stone-700">They sign in with their own phone. Only that phone number can accept the invitation.</p>
        {ws.isSample ? (
          <div className="mt-3">
            <Alert tone="info" live={false}>
              Sample businesses cannot invite real people. Set up your own business to invite munims.
            </Alert>
          </div>
        ) : (
        <form onSubmit={submit} noValidate className="mt-3 flex flex-col gap-4">
          <div className="grid grid-cols-[6.5rem_1fr] gap-3">
            <TextField id="invite-cc" label="Country code" value={countryCode} onChange={(e) => setCountryCode(e.target.value)} inputMode="tel" maxLength={4} />
            <TextField id="invite-phone" label="Their mobile number" type="tel" inputMode="tel" value={phone} onChange={(e) => setPhone(e.target.value)} error={errors.phone} autoComplete="off" />
          </div>
          <ChoiceGroup
            id="invite-preset"
            name="invite-preset"
            legend="What can they do?"
            value={preset}
            onChange={setPreset}
            error={errors.preset}
            options={PRESETS.map((p) => ({ value: p, label: ROLE_PRESET_LABELS[p]!.label, description: ROLE_PRESET_LABELS[p]!.description }))}
          />
          {create.error ? <Alert tone="error">{create.error.message}</Alert> : null}
          <Button type="submit" loading={create.isPending} loadingText="Creating invitation…" block>
            Create invitation link
          </Button>
        </form>
        )}
        {invite ? (
          <div className="mt-4 flex flex-col gap-3">
            <Alert tone="success" title="Invitation created">
              Send this link to them yourself (for example by SMS or WhatsApp). It is shown only once and expires{" "}
              {formatDateTime(invite.expires_at)}.
            </Alert>
            <TextField id="invite-link" label="Invitation link" value={link} readOnly onFocus={(e) => e.currentTarget.select()} />
            <Button
              variant="secondary"
              onClick={() => {
                void navigator.clipboard
                  ?.writeText(link)
                  .then(() => setCopied(true))
                  .catch(() => setCopied(false));
              }}
            >
              {copied ? "Copied" : "Copy link"}
            </Button>
            <span className="sr-only" aria-live="polite">{copied ? "Link copied" : ""}</span>
          </div>
        ) : null}
      </Card>
    </>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api, queryKeys } from "../../api/endpoints";
import { accountLabel, type InviteCreated, type RolePreset } from "../../api/types";
import { Alert, Button, Card, ChoiceGroup, Loading, PageTitle, TextField } from "../../components/ui";
import { formatDateTime, ROLE_PRESET_LABELS } from "../../lib/format";
import { isEmail, normaliseEmail } from "../../lib/email";
import { useWorkspace } from "../../state/workspace";
import { Avatar } from "../../components/records/Avatar";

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
        <Alert tone="info" live={false}>
          Only the owner can manage the team.
        </Alert>
      </>
    );
  }
  return <TeamManager />;
}

function TeamManager() {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const members = useQuery({
    queryKey: queryKeys.memberships(ws.workspaceId),
    queryFn: () => api.memberships(ws.workspaceId),
  });
  const [email, setEmail] = useState("");
  const [preset, setPreset] = useState<Exclude<RolePreset, "owner"> | "">("");
  const [errors, setErrors] = useState<{ email?: string; preset?: string }>({});
  const [invite, setInvite] = useState<InviteCreated | null>(null);
  const [copied, setCopied] = useState(false);

  const create = useMutation({
    mutationFn: (vars: { email: string; preset: RolePreset }) => api.createInvite(ws.workspaceId, vars.email, vars.preset),
    onSuccess: async (data) => {
      setInvite(data);
      setCopied(false);
      setEmail("");
      setPreset("");
      await queryClient.invalidateQueries({
        queryKey: queryKeys.memberships(ws.workspaceId),
      });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    const errs: typeof errors = {};
    const clean = normaliseEmail(email);
    if (!clean) errs.email = "Enter their email address.";
    else if (!isEmail(clean)) errs.email = "Enter a valid email address, like name@example.com.";
    if (!preset) errs.preset = "Choose what this person can do.";
    setErrors(errs);
    if (errs.email || !preset) return;
    create.mutate({ email: clean, preset });
  }

  const link = invite ? absoluteUrl(invite.invite_url) : "";

  return (
    <>
      <PageTitle>Team</PageTitle>
      <Card labelledBy="members-title">
        <h2 id="members-title" className="text-lg font-bold">
          People with access
        </h2>
        {members.isPending ? (
          <Loading />
        ) : members.isError ? (
          <Alert tone="error">{members.error.message}</Alert>
        ) : (
          <ul className="mt-1 divide-y divide-line">
            {members.data.items.map((m) => (
              <li key={m.membership_id} className="flex items-center justify-between gap-3 py-3">
                <Avatar name={m.user.display_name ?? accountLabel(m.user)} tone={m.status === "revoked" ? "neutral" : "farmer"} size="sm" />
                <span className="min-w-0 flex-1 break-words">
                  <span className="font-semibold">{m.user.display_name ?? accountLabel(m.user)}</span>
                  {m.user.display_name ? <span className="block text-sm text-stone-600">{accountLabel(m.user)}</span> : null}
                </span>
                <span className="shrink-0 text-right text-sm">
                  <span className="inline-flex rounded-full bg-brand-50 px-2.5 py-0.5 font-semibold text-brand-800 ring-1 ring-brand-200 ring-inset">
                    {ROLE_PRESET_LABELS[m.role_preset]?.label ?? m.role_preset}
                  </span>
                  {m.status === "revoked" ? <span className="block text-red-800">Access removed</span> : null}
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <Card className="mt-4" labelledBy="invite-title">
        <h2 id="invite-title" className="text-lg font-bold">
          Invite a munim
        </h2>
        <p className="text-stone-700">They log in with their own email and password. Only someone signed in with that email address can accept the invitation.</p>
        {ws.isSample ? (
          <div className="mt-3">
            <Alert tone="info" live={false}>
              Sample businesses cannot invite real people. Set up your own business to invite munims.
            </Alert>
          </div>
        ) : (
          <form onSubmit={submit} noValidate className="mt-3 flex flex-col gap-4">
            <TextField
              id="invite-email"
              label="Their email address"
              type="email"
              inputMode="email"
              autoCapitalize="none"
              spellCheck={false}
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              error={errors.email}
              autoComplete="off"
              placeholder="name@example.com"
            />
            <ChoiceGroup
              id="invite-preset"
              name="invite-preset"
              legend="What can they do?"
              value={preset}
              onChange={setPreset}
              error={errors.preset}
              options={PRESETS.map((p) => ({
                value: p,
                label: ROLE_PRESET_LABELS[p]!.label,
                description: ROLE_PRESET_LABELS[p]!.description,
              }))}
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
              Send this link to {invite.email ?? "them"} yourself (for example by email, SMS or WhatsApp). They must sign up or log in with that email address to accept. It is shown only once and
              expires {formatDateTime(invite.expires_at)}.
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
            <span className="sr-only" aria-live="polite">
              {copied ? "Link copied" : ""}
            </span>
          </div>
        ) : null}
      </Card>
    </>
  );
}

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, queryKeys } from "../../api/endpoints";
import { s4api } from "../../api/s4";
import { accountLabel, type MembershipRow, type RolePreset } from "../../api/types";
import { Alert, Button, Card, Loading, SelectField } from "../../components/ui";
import { ROLE_PRESET_LABELS } from "../../lib/format";
import { Team as InviteAndList } from "../../routes/app/Team";
import { useWorkspace } from "../../state/workspace";
import { errorText } from "../dayclose/errors";
import { Avatar } from "../../components/records/Avatar";

const PRESETS: Exclude<RolePreset, "owner">[] = ["sales", "payments", "trusted"];

export function TeamPage() {
  const ws = useWorkspace();
  if (!ws.can("manage_staff")) return <InviteAndList />;
  return (
    <>
      <InviteAndList />
      <ManageMembers />
    </>
  );
}

function ManageMembers() {
  const ws = useWorkspace();
  const members = useQuery({
    queryKey: queryKeys.memberships(ws.workspaceId),
    queryFn: () => api.memberships(ws.workspaceId),
  });
  const staff = (members.data?.items ?? []).filter((m) => m.role_preset !== "owner" && m.status === "active");
  const [notice, setNotice] = useState<string | null>(null);
  return (
    <Card className="mt-4" labelledBy="manage-title">
      <h2 id="manage-title" className="text-lg font-bold">
        Change access
      </h2>
      <p className="text-stone-700">Changes take effect immediately. Removing access blocks their pending drafts.</p>
      <div aria-live="polite" className="mt-2" data-testid="team-notice">
        {notice ? <Alert tone="success">{notice}</Alert> : null}
      </div>
      {members.isPending ? (
        <Loading />
      ) : members.isError ? (
        <Alert tone="error">{errorText(members.error)}</Alert>
      ) : staff.length === 0 ? (
        <p className="mt-2 text-stone-700">No munims with active access.</p>
      ) : (
        <ul className="mt-2 flex flex-col gap-3">
          {staff.map((m) => (
            <MemberRow key={m.membership_id} member={m} onDone={setNotice} />
          ))}
        </ul>
      )}
    </Card>
  );
}

function MemberRow({ member, onDone }: { member: MembershipRow; onDone: (message: string) => void }) {
  const ws = useWorkspace();
  const queryClient = useQueryClient();
  const [preset, setPreset] = useState<RolePreset>(member.role_preset);
  const [confirming, setConfirming] = useState(false);
  const name = member.user.display_name ?? accountLabel(member.user);

  const mutate = useMutation({
    mutationFn: (body: { role_preset?: RolePreset; status?: "revoked" }) => s4api.updateMembership(ws.workspaceId, member.membership_id, body),
    onSuccess: async (_d, body) => {
      onDone(body.status === "revoked" ? `Access removed for ${name}.` : `${name} is now ${ROLE_PRESET_LABELS[body.role_preset ?? ""]?.label ?? body.role_preset}.`);
      setConfirming(false);
      await queryClient.invalidateQueries({
        queryKey: queryKeys.memberships(ws.workspaceId),
      });
    },
  });

  return (
    <li className="rounded-card border border-line bg-surface-muted p-3.5" data-testid="member-row">
      <div className="flex items-center gap-3">
        <Avatar name={name} tone="farmer" size="sm" />
        <div className="min-w-0 break-words">
          <p className="font-semibold">{name}</p>
          {member.user.display_name ? <p className="text-sm text-stone-600">{accountLabel(member.user)}</p> : null}
        </div>
      </div>
      <div className="mt-2 flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="flex-1">
          <SelectField
            label={`What ${name} can do`}
            value={preset}
            onChange={(e) => setPreset(e.target.value as RolePreset)}
            options={PRESETS.map((p) => ({
              value: p,
              label: ROLE_PRESET_LABELS[p]!.label,
            }))}
          />
        </div>
        <Button
          variant="secondary"
          disabled={preset === member.role_preset}
          loading={mutate.isPending && mutate.variables?.role_preset !== undefined}
          loadingText="Saving…"
          onClick={() => mutate.mutate({ role_preset: preset })}
        >
          Save role
        </Button>
      </div>
      {confirming ? (
        <div className="mt-3 rounded-xl border-2 border-red-700 bg-red-50 p-3" role="alertdialog" aria-labelledby={`revoke-${member.membership_id}`}>
          <p id={`revoke-${member.membership_id}`} className="font-semibold text-red-950">
            Remove {name}'s access to {ws.businessName}?
          </p>
          <p className="text-sm text-red-950">They will lose access to this business straight away. Their saved records stay.</p>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <Button variant="danger" onClick={() => mutate.mutate({ status: "revoked" })} loading={mutate.isPending && mutate.variables?.status === "revoked"} loadingText="Removing…">
              Yes, remove access
            </Button>
            <Button variant="secondary" onClick={() => setConfirming(false)}>
              Keep access
            </Button>
          </div>
        </div>
      ) : (
        <Button variant="danger" className="mt-3" onClick={() => setConfirming(true)}>
          Remove access…
        </Button>
      )}
      <div aria-live="polite" className="mt-2">
        {mutate.error ? <Alert tone="error">{errorText(mutate.error)}</Alert> : null}
      </div>
    </li>
  );
}

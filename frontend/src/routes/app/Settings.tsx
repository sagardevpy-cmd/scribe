import { Card, KeyValues, Loading, PageTitle } from "../../components/ui";
import { describeCommission, describeLabour, describeTransport, LANGUAGES } from "../../lib/onboarding";
import { useWorkspace } from "../../state/workspace";
import { UnitConversionsCard } from "../../features/sales/UnitConversions";
import { ChangePasswordCard } from "../../features/account/ChangePasswordCard";

export function Settings() {
  const ws = useWorkspace();
  const w = ws.workspace;
  if (!w) return <Loading label="Loading settings…" />;
  const lang = LANGUAGES.find((l) => l.code === w.preferred_language);
  return (
    <>
      <PageTitle sub={w.is_sample ? "Sample charges are fictional and labelled as samples." : undefined}>Settings</PageTitle>
      <Card labelledBy="biz-title">
        <h2 id="biz-title" className="text-lg font-bold">Business</h2>
        <KeyValues
          items={[
            { label: "Name", value: w.business_name },
            { label: "Mandi or city", value: w.mandi_city },
            { label: "Shop reference", value: w.shop_ref ?? "None" },
            { label: "Works as", value: w.configuration === "commission_agent" ? "Commission agent" : "Independent broker" },
            { label: "Language", value: lang ? `${lang.native} (${lang.label})` : w.preferred_language },
            { label: "Day-close reminder", value: w.day_close_reminder_time },
            { label: "Time zone", value: w.timezone },
          ]}
        />
      </Card>
      <Card className="mt-4" labelledBy="charges-title">
        <h2 id="charges-title" className="text-lg font-bold">Charges</h2>
        <ul className="mt-1 list-disc space-y-1 pl-5">
          <li>{describeCommission(w.charges.commission, w.configuration)}</li>
          <li>{describeLabour(w.charges.labour)}</li>
          <li>{describeTransport(w.charges.transport)}</li>
        </ul>
        <p className="mt-3 text-sm text-stone-600">
          Changing charges affects new lots only; lots already recorded keep the charges they were confirmed with.
          {ws.can("manage_settings") ? " Editing settings will be available in a later update." : ""}
        </p>
      </Card>
      <UnitConversionsCard />
      {ws.me.user.is_sample ? null : <ChangePasswordCard />}
    </>
  );
}

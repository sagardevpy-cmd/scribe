import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { queryKeys } from "../../api/endpoints";
import { s4api, s4keys, type Preferences } from "../../api/s4";
import type { Language } from "../../api/types";
import { Alert, Button, Card, ChoiceGroup, Loading, PageTitle, SelectField } from "../../components/ui";
import { LANGUAGES } from "../../lib/onboarding";
import { useWhatsAppEnabled } from "../../state/session";
import { useWorkspace } from "../../state/workspace";
import { errorText } from "../dayclose/errors";

export function PreferencesPage() {
  const ws = useWorkspace();
  const prefs = useQuery({
    queryKey: s4keys.preferences,
    queryFn: async (): Promise<Preferences | null> => {
      try {
        return await s4api.preferences();
      } catch {
        return null;
      }
    },
  });
  if (prefs.isPending) return <Loading />;
  return (
    <PreferencesForm
      initial={prefs.data ?? { preferred_language: (ws.me.user.preferred_language ?? null) as Language | null, notify_whatsapp: false }}
    />
  );
}

function PreferencesForm({ initial }: { initial: Preferences }) {
  const queryClient = useQueryClient();
  const [language, setLanguage] = useState<string>(initial.preferred_language ?? "");
  const [whatsapp, setWhatsapp] = useState<"on" | "off">(initial.notify_whatsapp ? "on" : "off");
  const whatsappEnabled = useWhatsAppEnabled();
  const showWhatsapp = whatsappEnabled && initial.whatsapp_available !== false;
  const save = useMutation({
    mutationFn: () =>
      s4api.updatePreferences({
        preferred_language: (language || null) as Language | null,
        ...(showWhatsapp ? { notify_whatsapp: whatsapp === "on" } : {}),
      }),
    onSuccess: async (data) => {
      queryClient.setQueryData(s4keys.preferences, data);
      await queryClient.invalidateQueries({ queryKey: queryKeys.me });
    },
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    save.mutate();
  }

  return (
    <>
      <PageTitle sub="These are your own settings. They do not change the business or anyone else.">My preferences</PageTitle>
      <Card>
        <form onSubmit={submit} noValidate className="flex flex-col gap-4">
          <SelectField
            label="My language"
            value={language}
            onChange={(e) => setLanguage(e.target.value)}
            placeholder="Use the business language"
            options={LANGUAGES.map((l) => ({ value: l.code, label: `${l.native} (${l.label})` }))}
          />
          {showWhatsapp ? (
          <ChoiceGroup
            name="notify-whatsapp"
            legend="Also send my alerts on WhatsApp?"
            hint="In-app alerts are always kept. WhatsApp copies need a linked WhatsApp number."
            value={whatsapp}
            onChange={setWhatsapp}
            options={[
              { value: "off", label: "No, in-app only" },
              { value: "on", label: "Yes, also on WhatsApp" },
            ]}
          />
          ) : null}
          <div aria-live="polite">
            {save.isSuccess ? <Alert tone="success">Preferences saved.</Alert> : null}
            {save.error ? <Alert tone="error">{errorText(save.error)}</Alert> : null}
          </div>
          <Button type="submit" block loading={save.isPending} loadingText="Saving…">
            Save preferences
          </Button>
        </form>
      </Card>
    </>
  );
}

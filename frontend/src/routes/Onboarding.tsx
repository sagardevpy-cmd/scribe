import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { isApiError } from "../api/client";
import { api, queryKeys } from "../api/endpoints";
import type { Me } from "../api/types";
import { PublicShell } from "../components/PublicShell";
import { Alert, Button, Card, ChoiceGroup, ErrorSummary, LinkButton, PageTitle, SelectField, TextField } from "../components/ui";
import { UNIT_LABELS, UNITS } from "../lib/decimal";
import {
  buildCharges,
  buildWorkspaceRequest,
  describeCommission,
  describeLabour,
  describeTransport,
  EMPTY_ONBOARDING,
  LANGUAGES,
  ONBOARDING_STEPS,
  validateStep,
  type FieldErrors,
  type OnboardingForm,
  type OnboardingStep,
} from "../lib/onboarding";
import { lastWorkspace } from "../lib/storage";
import { RequireAuth } from "./RequireAuth";

const STEP_TITLES: Record<OnboardingStep, string> = {
  business: "Your business",
  configuration: "How you work",
  charges: "Charges",
  preferences: "Language and reminder",
  review: "Check and create",
};

const FIELD_IDS: Record<keyof OnboardingForm, string> = {
  business_name: "business_name",
  mandi_city: "mandi_city",
  shop_ref: "shop_ref",
  configuration: "configuration",
  commission_payer: "commission_payer",
  farmer_percent: "farmer_percent",
  buyer_percent: "buyer_percent",
  labour_basis: "labour_basis",
  labour_payer: "labour_payer",
  labour_rate: "labour_rate",
  labour_unit: "labour_unit",
  transport_basis: "transport_basis",
  transport_payer: "transport_payer",
  preferred_language: "preferred_language",
  reminder_time: "reminder_time",
};

const PAYER_OPTIONS = [
  { value: "farmer" as const, label: "Farmer pays" },
  { value: "buyer" as const, label: "Buyer pays" },
];

export function Onboarding() {
  return <RequireAuth>{(me) => <OnboardingWizard me={me} />}</RequireAuth>;
}

function OnboardingWizard({ me }: { me: Me }) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [form, setForm] = useState<OnboardingForm>(EMPTY_ONBOARDING);
  const [stepIndex, setStepIndex] = useState(0);
  const [errors, setErrors] = useState<FieldErrors>({});
  const [serverErrors, setServerErrors] = useState<{ id: string; message: string }[]>([]);
  const summaryRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const step = ONBOARDING_STEPS[stepIndex]!;

  const create = useMutation({
    mutationFn: () => api.createWorkspace(buildWorkspaceRequest(form)),
    onSuccess: async (ws) => {
      lastWorkspace.set(ws.id);
      await queryClient.invalidateQueries({ queryKey: queryKeys.me });
      await navigate(`/w/${ws.id}/assistant`, { replace: true });
    },
    onError: (error) => {
      if (isApiError(error, "validation_failed")) {
        setServerErrors(Object.entries(error.fields).map(([field, message]) => ({ id: "review-summary", message: `${field}: ${message}` })));
      }
      window.setTimeout(() => summaryRef.current?.focus(), 0);
    },
  });

  if (me.user.is_sample) {
    return (
      <PublicShell>
        <PageTitle>Set up your business</PageTitle>
        <Alert tone="warning" title="This is a sample session" live={false}>
          Sample sessions cannot create real businesses. Sign out of the sample and log in with your email to set up your
          own business.
        </Alert>
        <LinkButton to="/" variant="secondary" className="mt-4">
          Back to the start page
        </LinkButton>
      </PublicShell>
    );
  }

  function update<K extends keyof OnboardingForm>(key: K, value: OnboardingForm[K]) {
    setForm((f) => ({ ...f, [key]: value }));
    setErrors((e) => {
      if (!e[key]) return e;
      const next = { ...e };
      delete next[key];
      return next;
    });
  }

  function goTo(index: number) {
    setStepIndex(index);
    setErrors({});
    window.setTimeout(() => headingRef.current?.focus(), 0);
  }

  function next(e: FormEvent) {
    e.preventDefault();
    const stepErrors = validateStep(step, form);
    setErrors(stepErrors);
    if (Object.keys(stepErrors).length > 0) {
      window.setTimeout(() => summaryRef.current?.focus(), 0);
      return;
    }
    if (step === "review") {
      setServerErrors([]);
      create.mutate();
      return;
    }
    goTo(stepIndex + 1);
  }

  const summaryErrors = (Object.entries(errors) as [keyof OnboardingForm, string][]).map(([k, message]) => ({
    id: FIELD_IDS[k],
    message,
  }));

  const isBroker = form.configuration === "independent_broker";
  const feeNoun = isBroker ? "brokerage fee" : "commission";

  return (
    <PublicShell>
      <p className="text-sm font-semibold text-stone-600">
        Step {stepIndex + 1} of {ONBOARDING_STEPS.length}
      </p>
      <h1 ref={headingRef} tabIndex={-1} className="mb-1 text-2xl font-bold tracking-tight sm:text-3xl">
        {STEP_TITLES[step]}
      </h1>
      <ol className="mb-5 flex gap-1" aria-label="Setup progress">
        {ONBOARDING_STEPS.map((s, i) => (
          <li
            key={s}
            className={`h-1.5 flex-1 rounded-full ${i <= stepIndex ? "bg-brand-800" : "bg-stone-300"}`}
            aria-label={`${STEP_TITLES[s]}${i < stepIndex ? " (done)" : i === stepIndex ? " (current)" : ""}`}
          />
        ))}
      </ol>

      <form onSubmit={next} noValidate className="flex flex-col gap-5">
        <ErrorSummary errors={summaryErrors} focusRef={summaryRef} />

        {step === "business" ? (
          <>
            <TextField
              id="business_name"
              label="Business name"
              hint="As your customers know it, for example Sharma Traders."
              value={form.business_name}
              onChange={(e) => update("business_name", e.target.value)}
              error={errors.business_name}
              autoComplete="organization"
              maxLength={120}
            />
            <TextField
              id="mandi_city"
              label="Mandi or city"
              hint="For example Azadpur, Delhi."
              value={form.mandi_city}
              onChange={(e) => update("mandi_city", e.target.value)}
              error={errors.mandi_city}
              maxLength={120}
            />
            <TextField
              id="shop_ref"
              label="Shop number or reference"
              optional
              value={form.shop_ref}
              onChange={(e) => update("shop_ref", e.target.value)}
              error={errors.shop_ref}
              maxLength={40}
            />
          </>
        ) : null}

        {step === "configuration" ? (
          <ChoiceGroup
            id="configuration"
            name="configuration"
            legend="Which describes you?"
            value={form.configuration}
            onChange={(v) => update("configuration", v)}
            error={errors.configuration}
            options={[
              {
                value: "commission_agent",
                label: "Commission agent (arhtiya)",
                description: "Farmers bring produce to your shop; you sell it to buyers and keep a commission.",
              },
              {
                value: "independent_broker",
                label: "Independent broker",
                description: "You bring buyers and sellers together and earn a brokerage fee.",
              },
            ]}
          />
        ) : null}

        {step === "charges" ? (
          <>
            <Alert tone="info" live={false}>
              Choose each charge yourself. Nothing is filled in for you. Choosing zero is fine — pick the “No …” option.
            </Alert>
            <Card>
              <ChoiceGroup
                id="commission_payer"
                name="commission_payer"
                legend={`Who pays ${feeNoun}?`}
                value={form.commission_payer}
                onChange={(v) => update("commission_payer", v)}
                error={errors.commission_payer}
                columns={2}
                options={[
                  { value: "farmer", label: "Farmer pays" },
                  { value: "buyer", label: "Buyer pays" },
                  { value: "both", label: "Both pay" },
                  { value: "none", label: `No ${feeNoun} (zero)` },
                ]}
              />
              <div className="mt-4 grid gap-4 sm:grid-cols-2">
                {form.commission_payer === "farmer" || form.commission_payer === "both" ? (
                  <TextField
                    id="farmer_percent"
                    label="Farmer’s percent"
                    hint="For example 6 or 2.5"
                    inputMode="decimal"
                    value={form.farmer_percent}
                    onChange={(e) => update("farmer_percent", e.target.value)}
                    error={errors.farmer_percent}
                  />
                ) : null}
                {form.commission_payer === "buyer" || form.commission_payer === "both" ? (
                  <TextField
                    id="buyer_percent"
                    label="Buyer’s percent"
                    hint="For example 1 or 1.5"
                    inputMode="decimal"
                    value={form.buyer_percent}
                    onChange={(e) => update("buyer_percent", e.target.value)}
                    error={errors.buyer_percent}
                  />
                ) : null}
              </div>
            </Card>

            <Card>
              <ChoiceGroup
                id="labour_basis"
                name="labour_basis"
                legend="Labour (hammali) charge"
                value={form.labour_basis}
                onChange={(v) => update("labour_basis", v)}
                error={errors.labour_basis}
                options={[
                  { value: "none", label: "No labour charge (zero)" },
                  { value: "per_unit", label: "A rate per unit", description: "For example ₹5 per crate." },
                  { value: "flat_per_lot", label: "A flat amount for each lot", description: "You enter the amount when a lot arrives." },
                ]}
              />
              {form.labour_basis === "per_unit" || form.labour_basis === "flat_per_lot" ? (
                <div className="mt-4 flex flex-col gap-4">
                  {form.labour_basis === "per_unit" ? (
                    <div className="grid gap-4 sm:grid-cols-2">
                      <TextField
                        id="labour_rate"
                        label="Rate in rupees"
                        prefix="₹"
                        inputMode="decimal"
                        value={form.labour_rate}
                        onChange={(e) => update("labour_rate", e.target.value)}
                        error={errors.labour_rate}
                      />
                      <SelectField
                        id="labour_unit"
                        label="Per"
                        value={form.labour_unit}
                        onChange={(e) => update("labour_unit", e.target.value as OnboardingForm["labour_unit"])}
                        error={errors.labour_unit}
                        placeholder="Choose a unit"
                        options={UNITS.map((u) => ({ value: u, label: UNIT_LABELS[u].one }))}
                      />
                    </div>
                  ) : null}
                  <ChoiceGroup
                    id="labour_payer"
                    name="labour_payer"
                    legend="Who pays labour?"
                    value={form.labour_payer}
                    onChange={(v) => update("labour_payer", v)}
                    error={errors.labour_payer}
                    columns={2}
                    options={PAYER_OPTIONS}
                  />
                </div>
              ) : null}
            </Card>

            <Card>
              <ChoiceGroup
                id="transport_basis"
                name="transport_basis"
                legend="Transport (bhada) charge"
                value={form.transport_basis}
                onChange={(v) => update("transport_basis", v)}
                error={errors.transport_basis}
                options={[
                  { value: "none", label: "No transport charge (zero)" },
                  {
                    value: "per_lot_confirmed",
                    label: "Amount confirmed for each lot",
                    description: "You enter the transport amount when a lot arrives (it can be zero).",
                  },
                ]}
              />
              {form.transport_basis === "per_lot_confirmed" ? (
                <div className="mt-4">
                  <ChoiceGroup
                    id="transport_payer"
                    name="transport_payer"
                    legend="Who pays transport?"
                    value={form.transport_payer}
                    onChange={(v) => update("transport_payer", v)}
                    error={errors.transport_payer}
                    columns={2}
                    options={PAYER_OPTIONS}
                  />
                </div>
              ) : null}
            </Card>
          </>
        ) : null}

        {step === "preferences" ? (
          <>
            <ChoiceGroup
              id="preferred_language"
              name="preferred_language"
              legend="Preferred language"
              hint="Used for replies and documents. You can change it later."
              value={form.preferred_language}
              onChange={(v) => update("preferred_language", v)}
              error={errors.preferred_language}
              columns={2}
              options={LANGUAGES.map((l) => ({
                value: l.code,
                label: (
                  <span>
                    <span lang={l.code}>{l.native}</span>
                    {l.native !== l.label ? <span className="font-normal text-stone-600"> · {l.label}</span> : null}
                  </span>
                ),
              }))}
            />
            <TextField
              id="reminder_time"
              type="time"
              label="Day-close reminder time"
              hint="We remind you to close the day's book at this time (India time)."
              value={form.reminder_time}
              onChange={(e) => update("reminder_time", e.target.value)}
              error={errors.reminder_time}
            />
          </>
        ) : null}

        {step === "review" ? <Review form={form} onEdit={goTo} /> : null}

        {step === "review" && create.error ? (
          <div id="review-summary">
            <Alert tone="error" title="Could not create the business" focusRef={summaryRef}>
              <p>{create.error.message}</p>
              {serverErrors.length > 0 ? (
                <ul className="mt-1 list-disc pl-5">
                  {serverErrors.map((e, i) => (
                    <li key={i}>{e.message}</li>
                  ))}
                </ul>
              ) : null}
            </Alert>
          </div>
        ) : null}

        {step === "review" ? (
          <p className="mb-3 rounded-lg bg-brand-50 px-3 py-2 text-stone-800" data-testid="onboarding-voice-note">
            Next, just speak your entries. Complete entries are recorded automatically and shown in a table; if something is missing, the assistant
            asks. To fix one, say “galat hai, hata do” or tap Undo.
          </p>
        ) : null}
        <div className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-between">
          {stepIndex > 0 ? (
            <Button variant="secondary" onClick={() => goTo(stepIndex - 1)}>
              Back
            </Button>
          ) : (
            <span />
          )}
          <Button type="submit" loading={create.isPending} loadingText="Creating…">
            {step === "review" ? "Create business" : "Continue"}
          </Button>
        </div>
      </form>
    </PublicShell>
  );
}

function ReviewBlock({ title, onEdit, children }: { title: string; onEdit: () => void; children: ReactNode }) {
  return (
    <Card>
      <div className="flex items-start justify-between gap-3">
        <h2 className="text-lg font-bold">{title}</h2>
        <Button variant="ghost" className="-mt-2 -mr-2" onClick={onEdit} aria-label={`Change ${title.toLowerCase()}`}>
          Change
        </Button>
      </div>
      <div className="mt-1 text-stone-800">{children}</div>
    </Card>
  );
}

function safeBuildCharges(form: OnboardingForm): ReturnType<typeof buildCharges> | null {
  try {
    return buildCharges(form);
  } catch {
    return null;
  }
}

function Review({ form, onEdit }: { form: OnboardingForm; onEdit: (i: number) => void }) {
  const charges = safeBuildCharges(form);
  const lang = LANGUAGES.find((l) => l.code === form.preferred_language);
  return (
    <div className="flex flex-col gap-3">
      <p className="text-stone-700">Check everything below. You can change any part before creating the business.</p>
      <ReviewBlock title="Business" onEdit={() => onEdit(0)}>
        <p className="font-semibold">{form.business_name}</p>
        <p>{form.mandi_city}</p>
        {form.shop_ref ? <p>Shop: {form.shop_ref}</p> : null}
      </ReviewBlock>
      <ReviewBlock title="How you work" onEdit={() => onEdit(1)}>
        {form.configuration === "commission_agent" ? "Commission agent" : form.configuration === "independent_broker" ? "Independent broker" : "Not chosen"}
      </ReviewBlock>
      <ReviewBlock title="Charges" onEdit={() => onEdit(2)}>
        {charges ? (
          <ul className="list-disc pl-5">
            <li>{describeCommission(charges.commission, form.configuration)}</li>
            <li>{describeLabour(charges.labour)}</li>
            <li>{describeTransport(charges.transport)}</li>
          </ul>
        ) : (
          <p>Charges are incomplete.</p>
        )}
      </ReviewBlock>
      <ReviewBlock title="Language and reminder" onEdit={() => onEdit(3)}>
        <p>
          {lang ? (
            <>
              <span lang={lang.code}>{lang.native}</span> ({lang.label})
            </>
          ) : (
            "No language chosen"
          )}
        </p>
        <p>Day-close reminder at {form.reminder_time || "—"}</p>
      </ReviewBlock>
    </div>
  );
}

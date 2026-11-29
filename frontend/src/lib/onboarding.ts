import type {
  ChargePayer,
  Charges,
  CommissionPayer,
  Configuration,
  CreateWorkspaceRequest,
  Language,
  LabourCharge,
  TransportCharge,
} from "../api/types";
import { isUnit, validatePercent, validateRate, type Unit } from "./decimal";

export const LANGUAGES: { code: Language; label: string; native: string }[] = [
  { code: "hi", label: "Hindi", native: "हिन्दी" },
  { code: "en", label: "English", native: "English" },
  { code: "te", label: "Telugu", native: "తెలుగు" },
  { code: "ta", label: "Tamil", native: "தமிழ்" },
  { code: "mr", label: "Marathi", native: "मराठी" },
  { code: "pa", label: "Punjabi", native: "ਪੰਜਾਬੀ" },
  { code: "bn", label: "Bengali", native: "বাংলা" },
];

export interface OnboardingForm {
  business_name: string;
  mandi_city: string;
  shop_ref: string;
  configuration: "" | Configuration;
  commission_payer: "" | CommissionPayer;
  farmer_percent: string;
  buyer_percent: string;
  labour_basis: "" | "none" | "per_unit" | "flat_per_lot";
  labour_payer: "" | ChargePayer;
  labour_rate: string;
  labour_unit: "" | Unit;
  transport_basis: "" | "none" | "per_lot_confirmed";
  transport_payer: "" | ChargePayer;
  preferred_language: "" | Language;
  reminder_time: string;
}

export const EMPTY_ONBOARDING: OnboardingForm = {
  business_name: "",
  mandi_city: "",
  shop_ref: "",
  configuration: "",
  commission_payer: "",
  farmer_percent: "",
  buyer_percent: "",
  labour_basis: "",
  labour_payer: "",
  labour_rate: "",
  labour_unit: "",
  transport_basis: "",
  transport_payer: "",
  preferred_language: "",
  reminder_time: "",
};

export const ONBOARDING_STEPS = ["business", "configuration", "charges", "preferences", "review"] as const;
export type OnboardingStep = (typeof ONBOARDING_STEPS)[number];

export type FieldErrors = Partial<Record<keyof OnboardingForm, string>>;

const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

export function validateStep(step: OnboardingStep, form: OnboardingForm): FieldErrors {
  const errors: FieldErrors = {};
  if (step === "business" || step === "review") {
    if (!form.business_name.trim()) errors.business_name = "Enter your business name.";
    else if (form.business_name.trim().length > 120) errors.business_name = "Keep the name under 120 characters.";
    if (!form.mandi_city.trim()) errors.mandi_city = "Enter your mandi or city.";
    if (form.shop_ref.trim().length > 40) errors.shop_ref = "Keep the shop number under 40 characters.";
  }
  if (step === "configuration" || step === "review") {
    if (!form.configuration) errors.configuration = "Choose how you work.";
  }
  if (step === "charges" || step === "review") {
    Object.assign(errors, validateCharges(form));
  }
  if (step === "preferences" || step === "review") {
    if (!form.preferred_language) errors.preferred_language = "Choose a language.";
    if (!TIME_RE.test(form.reminder_time)) errors.reminder_time = "Choose a reminder time, for example 20:00.";
  }
  return errors;
}

function validateCharges(form: OnboardingForm): FieldErrors {
  const errors: FieldErrors = {};
  const p = form.commission_payer;
  if (!p) errors.commission_payer = "Choose who pays commission, or choose no commission.";
  if (p === "farmer" || p === "both") {
    const r = validatePercent(form.farmer_percent);
    if (!r.ok) errors.farmer_percent = r.error;
  }
  if (p === "buyer" || p === "both") {
    const r = validatePercent(form.buyer_percent);
    if (!r.ok) errors.buyer_percent = r.error;
  }

  if (!form.labour_basis) errors.labour_basis = "Choose how labour is charged, or choose no labour charge.";
  if (form.labour_basis === "per_unit" || form.labour_basis === "flat_per_lot") {
    if (!form.labour_payer) errors.labour_payer = "Choose who pays labour.";
  }
  if (form.labour_basis === "per_unit") {
    const r = validateRate(form.labour_rate);
    if (!r.ok) errors.labour_rate = r.error;
    if (!form.labour_unit || !isUnit(form.labour_unit)) errors.labour_unit = "Choose the unit for the labour rate.";
  }

  if (!form.transport_basis) errors.transport_basis = "Choose how transport is charged, or choose no transport charge.";
  if (form.transport_basis === "per_lot_confirmed" && !form.transport_payer) {
    errors.transport_payer = "Choose who pays transport.";
  }
  return errors;
}

export function buildCharges(form: OnboardingForm): Charges {
  const p = form.commission_payer;
  if (!p) throw new Error("commission payer missing");
  const farmerPct = p === "farmer" || p === "both" ? mustPercent(form.farmer_percent) : "0";
  const buyerPct = p === "buyer" || p === "both" ? mustPercent(form.buyer_percent) : "0";

  let labour: LabourCharge;
  if (form.labour_basis === "none") labour = { basis: "none" };
  else if (form.labour_basis === "per_unit") {
    const rate = validateRate(form.labour_rate);
    if (!rate.ok || !form.labour_payer || !form.labour_unit) throw new Error("labour incomplete");
    labour = { basis: "per_unit", payer: form.labour_payer, rate_rupees: rate.value, unit: form.labour_unit };
  } else if (form.labour_basis === "flat_per_lot") {
    if (!form.labour_payer) throw new Error("labour payer missing");
    labour = { basis: "flat_per_lot", payer: form.labour_payer };
  } else throw new Error("labour basis missing");

  let transport: TransportCharge;
  if (form.transport_basis === "none") transport = { basis: "none" };
  else if (form.transport_basis === "per_lot_confirmed") {
    if (!form.transport_payer) throw new Error("transport payer missing");
    transport = { basis: "per_lot_confirmed", payer: form.transport_payer };
  } else throw new Error("transport basis missing");

  return { commission: { payer: p, farmer_percent: farmerPct, buyer_percent: buyerPct }, labour, transport };
}

function mustPercent(input: string): string {
  const r = validatePercent(input);
  if (!r.ok) throw new Error(r.error);
  return r.value;
}

export function buildWorkspaceRequest(form: OnboardingForm): CreateWorkspaceRequest {
  const errors = validateStep("review", form);
  if (Object.keys(errors).length > 0) throw new Error("form incomplete");
  if (!form.configuration || !form.preferred_language) throw new Error("form incomplete");
  return {
    business_name: form.business_name.trim(),
    mandi_city: form.mandi_city.trim(),
    shop_ref: form.shop_ref.trim() || null,
    configuration: form.configuration,
    preferred_language: form.preferred_language,
    day_close_reminder_time: form.reminder_time,
    charges: buildCharges(form),
  };
}

const PAYER_WORDS: Record<string, string> = { farmer: "farmer", buyer: "buyer" };

export function describeCommission(c: Charges["commission"], configuration?: Configuration | ""): string {
  const noun = configuration === "independent_broker" ? "Brokerage" : "Commission";
  switch (c.payer) {
    case "none":
      return `No ${noun.toLowerCase()} (zero)`;
    case "farmer":
      return `${noun} ${c.farmer_percent}% paid by the farmer`;
    case "buyer":
      return `${noun} ${c.buyer_percent}% paid by the buyer`;
    case "both":
      return `${noun} ${c.farmer_percent}% from the farmer and ${c.buyer_percent}% from the buyer`;
  }
}

export function describeLabour(l: LabourCharge): string {
  if (l.basis === "none") return "No labour charge (zero)";
  if (l.basis === "per_unit") return `Labour ₹${l.rate_rupees} per ${l.unit}, paid by the ${PAYER_WORDS[l.payer] ?? l.payer}`;
  return `Labour as a flat amount entered for each lot, paid by the ${PAYER_WORDS[l.payer] ?? l.payer}`;
}

export function describeTransport(t: TransportCharge): string {
  if (t.basis === "none") return "No transport charge (zero)";
  return `Transport amount confirmed for each lot, paid by the ${PAYER_WORDS[t.payer] ?? t.payer}`;
}

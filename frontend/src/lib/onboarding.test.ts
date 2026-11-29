import { describe, expect, it } from "vitest";
import { buildWorkspaceRequest, EMPTY_ONBOARDING, validateStep, type OnboardingForm } from "./onboarding";

const complete: OnboardingForm = {
  ...EMPTY_ONBOARDING,
  business_name: " Sharma Traders ",
  mandi_city: "Azadpur, Delhi",
  configuration: "commission_agent",
  commission_payer: "farmer",
  farmer_percent: "6",
  labour_basis: "per_unit",
  labour_payer: "farmer",
  labour_rate: "5.00",
  labour_unit: "crate",
  transport_basis: "per_lot_confirmed",
  transport_payer: "farmer",
  preferred_language: "hi",
  reminder_time: "20:00",
};

describe("onboarding validation", () => {
  it("starts with nothing chosen, so every charge block needs an explicit choice", () => {
    const errors = validateStep("charges", EMPTY_ONBOARDING);
    expect(errors.commission_payer).toBeDefined();
    expect(errors.labour_basis).toBeDefined();
    expect(errors.transport_basis).toBeDefined();
  });

  it("accepts an all-zero explicit choice", () => {
    const form: OnboardingForm = {
      ...complete,
      commission_payer: "none",
      farmer_percent: "",
      labour_basis: "none",
      labour_payer: "",
      labour_rate: "",
      labour_unit: "",
      transport_basis: "none",
      transport_payer: "",
    };
    expect(validateStep("review", form)).toEqual({});
    expect(buildWorkspaceRequest(form).charges).toEqual({
      commission: { payer: "none", farmer_percent: "0", buyer_percent: "0" },
      labour: { basis: "none" },
      transport: { basis: "none" },
    });
  });

  it("builds the contract body", () => {
    expect(buildWorkspaceRequest(complete)).toEqual({
      business_name: "Sharma Traders",
      mandi_city: "Azadpur, Delhi",
      shop_ref: null,
      configuration: "commission_agent",
      preferred_language: "hi",
      day_close_reminder_time: "20:00",
      charges: {
        commission: { payer: "farmer", farmer_percent: "6", buyer_percent: "0" },
        labour: { basis: "per_unit", payer: "farmer", rate_rupees: "5", unit: "crate" },
        transport: { basis: "per_lot_confirmed", payer: "farmer" },
      },
    });
  });

  it("requires both percents when both pay", () => {
    const errors = validateStep("charges", { ...complete, commission_payer: "both", buyer_percent: "" });
    expect(errors.buyer_percent).toBeDefined();
    expect(errors.farmer_percent).toBeUndefined();
  });

  it("requires rate and unit for per-unit labour", () => {
    const errors = validateStep("charges", { ...complete, labour_rate: "abc", labour_unit: "" });
    expect(errors.labour_rate).toBeDefined();
    expect(errors.labour_unit).toBeDefined();
  });

  it("requires business identity and preferences", () => {
    const errors = validateStep("review", { ...complete, business_name: "", mandi_city: "", reminder_time: "25:00" });
    expect(Object.keys(errors).sort()).toEqual(["business_name", "mandi_city", "reminder_time"]);
  });
});

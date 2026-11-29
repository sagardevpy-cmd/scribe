export const EXTENSION_TITLES: Record<string, string> = {
  sale: "Check sale",
  collection: "Check money received",
  payout: "Check payment to farmer",
  advance: "Check new advance",
  cost_payment: "Check cost payment",
  settlement: "Check lot settlement",
  lot_return: "Check stock return",
  document_delivery: "Check statement delivery",
};

export function hasDraftExtension(kind: string): boolean {
  return kind in EXTENSION_TITLES;
}

import { absPaise, formatPaise, paiseSign } from "../../lib/money";

const NEGATIVE_DIRECTION: [RegExp, string][] = [
  [/farmer_payable|total_payable/, "farmer owes you"],
  [/buyer_receivable|buyer_due|total_due/, "you owe the buyer"],
  [/farmer_advance|advances_outstanding/, "farmer has paid back more than the advance"],
  [/party_credit/, "party owes you"],
  [/position|closing|cash|upi|bank/, "short"],
];

export function negativeDirection(key: string): string {
  for (const [re, label] of NEGATIVE_DIRECTION) if (re.test(key)) return label;
  return "in the other direction";
}

export function directionalPaise(paise: string | null | undefined, negativeLabel: string): { amount: string; direction: string | null } {
  if (paiseSign(paise) < 0 && paise) return { amount: formatPaise(absPaise(paise)), direction: negativeLabel };
  return { amount: formatPaise(paise), direction: null };
}

export function formatBalanceForKey(key: string, paise: string): string {
  const { amount, direction } = directionalPaise(paise, negativeDirection(key));
  return direction ? `${amount} (${direction})` : amount;
}

export type LenaDena = { amount: string; direction: "lena" | "dena" | "settled" };

/** Net position with a party, from our side: positive means they owe us (lena hai). Never a minus sign. */
export function lenaDena(toUsPaise: string | null | undefined): LenaDena {
  const sign = paiseSign(toUsPaise);
  if (sign === 0 || !toUsPaise) return { amount: formatPaise("0"), direction: "settled" };
  return { amount: formatPaise(absPaise(toUsPaise)), direction: sign > 0 ? "lena" : "dena" };
}

export const LENA_DENA_LABELS: Record<LenaDena["direction"], { hi: string; en: string }> = {
  lena: { hi: "लेना है", en: "to receive" },
  dena: { hi: "देना है", en: "to pay" },
  settled: { hi: "बराबर", en: "settled" },
};

/** buyer receivable + farmer advance - farmer payable - credit held, as a paise string. */
export function netToUs(b: { buyer_receivable_paise?: string; farmer_advance_paise?: string; farmer_payable_paise?: string; party_credit_paise?: string }): string {
  const n = (v: string | undefined) => (v && /^-?\d+$/.test(v) ? BigInt(v) : 0n);
  return (n(b.buyer_receivable_paise) + n(b.farmer_advance_paise) - n(b.farmer_payable_paise) - n(b.party_credit_paise)).toString();
}

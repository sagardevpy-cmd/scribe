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

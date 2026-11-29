export type HintKey = "arrival" | "party" | "sale" | "payment" | "advance" | "settle" | "return" | "patti" | "balance" | "dayclose" | "correction" | "merge";

export interface VoiceExample {
  key: HintKey;
  label: string;
  say: string;
}

/** One spoken example per action. Shown on the assistant; ?hint=<key> highlights the matching one. */
export const VOICE_EXAMPLES: VoiceExample[] = [
  { key: "arrival", label: "Lot arrival", say: "Aaj Ramesh 40 crate tamatar laya" },
  { key: "party", label: "New farmer or buyer", say: "Naya kisaan Vignesh, Baldi gaon" },
  { key: "sale", label: "Sale", say: "Ramesh ka tamatar, barah crate, teen sau chalees, Salim bhai, udhaar" },
  { key: "payment", label: "Money received", say: "Salim ne 2000 cash diye" },
  { key: "advance", label: "Payout or advance", say: "Ramesh ko 5000 cash diye" },
  { key: "settle", label: "Settle a lot", say: "Ramesh ka lot settle karo" },
  { key: "return", label: "Return or carry stock", say: "Ramesh ke 5 crate wapas kar do" },
  { key: "patti", label: "Patti / statement", say: "Ramesh ki patti banao" },
  { key: "balance", label: "Ask a balance", say: "Salim ka kitna baaki hai?" },
  { key: "dayclose", label: "Close the day", say: "Aaj ka din band karo" },
  { key: "correction", label: "Correct a saved record", say: "Kal Salim wali sale ka rate 330 tha, 340 nahi" },
  { key: "merge", label: "Merge duplicate people", say: "F-104 aur F-109 ek hi aadmi hain, merge karo" },
];

const PATH_HINTS: [RegExp, HintKey][] = [
  [/\/parties\/new$/, "party"],
  [/\/parties\/[^/]+\/opening$/, "balance"],
  [/\/lots\/new$/, "arrival"],
  [/\/lots\/[^/]+\/arrivals\/new$/, "arrival"],
  [/\/lots\/[^/]+\/settle$/, "settle"],
  [/\/lots\/[^/]+\/return$/, "return"],
  [/\/sales\/new$/, "sale"],
  [/\/money\/(payout|advance)\/new$/, "advance"],
  [/\/money(\/.*)?$/, "payment"],
  [/\/settlements\/.*$/, "settle"],
  [/\/amend\/.*$/, "correction"],
  [/\/parties\/[^/]+\/merge$/, "merge"],
];

export function hintForPath(pathname: string): HintKey {
  return PATH_HINTS.find(([re]) => re.test(pathname))?.[1] ?? "sale";
}

export function isHintKey(v: string | null): v is HintKey {
  return VOICE_EXAMPLES.some((e) => e.key === v);
}

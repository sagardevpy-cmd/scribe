import type { Lot } from "../../api/types";
import { TextLinkish } from "./TextLinkish";
import { SpeakButton } from "../voice/SpeakButton";

export function LotMoneyActions({ lot }: { lot: Lot }) {
  return (
    <div className="mt-4 flex flex-col gap-3">
      <SpeakButton hint={lot.status === "open" ? "sale" : "settle"} label={`Speak about lot ${lot.short_ref}`} />
      <TextLinkish to={`statements?lot=${encodeURIComponent(lot.id)}`}>Lot pattis issued for this lot</TextLinkish>
    </div>
  );
}

import { useState } from "react";
import { Button } from "../../components/ui";
import { countUnsentRecordings } from "./queue";

export function SignOutButton({ userId, signOut }: { userId: string; signOut: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [unsent, setUnsent] = useState(0);

  async function go(force: boolean) {
    if (!force) {
      const n = await countUnsentRecordings(userId).catch(() => 0);
      if (n > 0) {
        setUnsent(n);
        return;
      }
    }
    setBusy(true);
    await signOut();
  }

  return (
    <>
      {unsent > 0 ? (
        <div role="alertdialog" aria-labelledby="unsent-title" className="mt-3 rounded-xl border-2 border-red-700 bg-red-50 p-3 text-red-950">
          <p id="unsent-title" className="font-bold">
            {unsent} recording{unsent === 1 ? " has" : "s have"} not been sent
          </p>
          <p className="text-sm">
            Signing out deletes {unsent === 1 ? "it" : "them"} from this device. TradeScribe has not received {unsent === 1 ? "it" : "them"}, so
            nothing from {unsent === 1 ? "it" : "them"} is saved. Go back online and send first if you need {unsent === 1 ? "it" : "them"}.
          </p>
          <div className="mt-2 flex flex-col gap-2 sm:flex-row">
            <Button variant="danger" onClick={() => void go(true)} loading={busy} loadingText="Signing out…">
              Delete and sign out
            </Button>
            <Button variant="secondary" onClick={() => setUnsent(0)}>
              Stay signed in
            </Button>
          </div>
        </div>
      ) : null}
      <Button variant="danger" block className="mt-3" loading={busy} loadingText="Signing out…" onClick={() => void go(false)}>
        Sign out
      </Button>
    </>
  );
}

import type { ReactNode } from "react";
import { Link } from "react-router";
import { useWorkspace } from "../../state/workspace";

export function TextLinkish({ to, children }: { to: string; children: ReactNode }) {
  const ws = useWorkspace();
  return (
    <Link to={ws.path(to)} className="inline-flex min-h-11 items-center self-start font-semibold text-brand-900 underline underline-offset-4">
      {children}
    </Link>
  );
}

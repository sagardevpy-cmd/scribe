import { createContext, useContext } from "react";
import type { Capability, Me, Membership, Workspace } from "../api/types";

export interface WorkspaceContextValue {
  workspaceId: string;
  membership: Membership;
  memberships: Membership[];
  workspace: Workspace | undefined;
  me: Me;
  isSample: boolean;
  businessName: string;
  can: (capability: Capability) => boolean;
  path: (sub?: string) => string;
}

export const WorkspaceContext = createContext<WorkspaceContextValue | null>(null);

export function useWorkspace(): WorkspaceContextValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace used outside a workspace route");
  return value;
}

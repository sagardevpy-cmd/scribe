import { Navigate, useLocation } from "react-router";
import { useWorkspace } from "../../state/workspace";
import { hintForPath } from "./hints";

/** D40: old manual-entry URLs open the assistant with the matching spoken example highlighted. */
export function VoiceRedirect() {
  const ws = useWorkspace();
  const { pathname } = useLocation();
  return <Navigate to={ws.path(`assistant?hint=${hintForPath(pathname)}`)} replace />;
}

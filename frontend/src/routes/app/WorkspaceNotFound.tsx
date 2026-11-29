import { LinkButton, PageTitle } from "../../components/ui";
import { useWorkspace } from "../../state/workspace";

export function WorkspaceNotFound() {
  const ws = useWorkspace();
  return (
    <>
      <PageTitle sub="This page does not exist.">Page not found</PageTitle>
      <LinkButton to={ws.path()} variant="secondary">Back to home</LinkButton>
    </>
  );
}

import { PublicShell } from "../components/PublicShell";
import { LinkButton, PageTitle } from "../components/ui";

export function NotFound() {
  return (
    <PublicShell>
      <PageTitle sub="The page you asked for does not exist or you do not have access to it.">Page not found</PageTitle>
      <LinkButton to="/" variant="secondary">
        Go to the start page
      </LinkButton>
    </PublicShell>
  );
}

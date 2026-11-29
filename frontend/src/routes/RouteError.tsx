import { useEffect } from "react";
import { isRouteErrorResponse, useRouteError } from "react-router";
import { PublicShell } from "../components/PublicShell";
import { Button, LinkButton, PageTitle } from "../components/ui";
import { isChunkLoadError, reloadOnceForNewVersion } from "../lib/chunkReload";
import { NotFound } from "./NotFound";

export function RouteError() {
  const error = useRouteError();
  const chunk = isChunkLoadError(error);

  useEffect(() => {
    if (chunk) reloadOnceForNewVersion();
  }, [chunk]);

  if (isRouteErrorResponse(error) && error.status === 404) return <NotFound />;

  return (
    <PublicShell>
      <PageTitle
        sub={
          chunk
            ? "TradeScribe was updated while this page was open. Reload to get the latest version; nothing you confirmed is lost."
            : "Something went wrong while opening this page. Your confirmed records are safe."
        }
      >
        {chunk ? "A new version is available" : "This page could not be opened"}
      </PageTitle>
      <div className="flex flex-wrap gap-3">
        <Button type="button" onClick={() => window.location.reload()}>
          Reload
        </Button>
        <LinkButton to="/" variant="secondary">
          Go to the start page
        </LinkButton>
      </div>
    </PublicShell>
  );
}

import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { createBrowserRouter, RouterProvider } from "react-router";
import { Loading } from "./components/ui";
import { createQueryClient } from "./queryClient";
import { Landing } from "./routes/Landing";
import { NotFound } from "./routes/NotFound";
import { RootLayout } from "./routes/RootLayout";

const router = createBrowserRouter([
  {
    element: <RootLayout />,
    hydrateFallbackElement: <Loading />,
    children: [
      { path: "/", element: <Landing /> },
      { path: "/login", lazy: () => import("./routes/Login").then((m) => ({ Component: m.Login })) },
      { path: "/onboarding", lazy: () => import("./routes/Onboarding").then((m) => ({ Component: m.Onboarding })) },
      { path: "/businesses", lazy: () => import("./routes/BusinessChooser").then((m) => ({ Component: m.BusinessChooser })) },
      { path: "/invite/:token", lazy: () => import("./routes/InviteAccept").then((m) => ({ Component: m.InviteAccept })) },
      {
        path: "/w/:workspaceId",
        lazy: () => import("./routes/app/WorkspaceLayout").then((m) => ({ Component: m.WorkspaceLayout })),
        children: [
          { index: true, lazy: () => import("./routes/app/Home").then((m) => ({ Component: m.Home })) },
          { path: "parties", lazy: () => import("./routes/app/PartiesList").then((m) => ({ Component: m.PartiesList })) },
          { path: "parties/new", lazy: () => import("./routes/app/PartyNew").then((m) => ({ Component: m.PartyNew })) },
          { path: "parties/:partyId", lazy: () => import("./routes/app/PartyDetail").then((m) => ({ Component: m.PartyDetail })) },
          {
            path: "parties/:partyId/opening",
            lazy: () => import("./routes/app/OpeningBalanceNew").then((m) => ({ Component: m.OpeningBalanceNew })),
          },
          { path: "lots", lazy: () => import("./routes/app/LotsList").then((m) => ({ Component: m.LotsList })) },
          { path: "lots/new", lazy: () => import("./routes/app/LotNew").then((m) => ({ Component: m.LotNew })) },
          { path: "lots/:lotId", lazy: () => import("./routes/app/LotDetail").then((m) => ({ Component: m.LotDetail })) },
          {
            path: "lots/:lotId/arrivals/new",
            lazy: () => import("./routes/app/ArrivalNew").then((m) => ({ Component: m.ArrivalNew })),
          },
          { path: "drafts/:draftId", lazy: () => import("./routes/app/DraftPage").then((m) => ({ Component: m.DraftPage })) },
          { path: "more", lazy: () => import("./routes/app/More").then((m) => ({ Component: m.More })) },
          { path: "team", lazy: () => import("./routes/app/Team").then((m) => ({ Component: m.Team })) },
          { path: "settings", lazy: () => import("./routes/app/Settings").then((m) => ({ Component: m.Settings })) },
          { path: "*", lazy: () => import("./routes/app/WorkspaceNotFound").then((m) => ({ Component: m.WorkspaceNotFound })) },
        ],
      },
      { path: "*", element: <NotFound /> },
    ],
  },
]);

export function App() {
  const [queryClient] = useState(createQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  );
}

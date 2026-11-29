import { QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { createBrowserRouter, RouterProvider } from "react-router";
import { Loading } from "./components/ui";
import { createQueryClient } from "./queryClient";
import { Landing } from "./routes/Landing";
import { NotFound } from "./routes/NotFound";
import { RootLayout } from "./routes/RootLayout";
import { RouteError } from "./routes/RouteError";

const router = createBrowserRouter([
  {
    element: <RootLayout />,
    errorElement: <RouteError />,
    hydrateFallbackElement: <Loading />,
    children: [
      { path: "/", element: <Landing /> },
      { path: "/login", lazy: () => import("./routes/Login").then((m) => ({ Component: m.Login })) },
      { path: "/signup", lazy: () => import("./routes/Login").then((m) => ({ Component: m.Signup })) },
      { path: "/privacy", lazy: () => import("./features/marketing/LegalPages").then((m) => ({ Component: m.PrivacyPage })) },
      { path: "/terms", lazy: () => import("./features/marketing/LegalPages").then((m) => ({ Component: m.TermsPage })) },
      { path: "/contact", lazy: () => import("./features/marketing/LegalPages").then((m) => ({ Component: m.ContactPage })) },
      { path: "/onboarding", lazy: () => import("./routes/Onboarding").then((m) => ({ Component: m.Onboarding })) },
      { path: "/businesses", lazy: () => import("./routes/BusinessChooser").then((m) => ({ Component: m.BusinessChooser })) },
      { path: "/invite/:token", lazy: () => import("./routes/InviteAccept").then((m) => ({ Component: m.InviteAccept })) },
      {
        path: "/w/:workspaceId",
        lazy: () => import("./routes/app/WorkspaceLayout").then((m) => ({ Component: m.WorkspaceLayout })),
        children: [
          { index: true, lazy: () => import("./routes/app/Home").then((m) => ({ Component: m.Home })) },
          { path: "parties", lazy: () => import("./routes/app/PartiesList").then((m) => ({ Component: m.PartiesList })) },
          { path: "parties/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "parties/:partyId", lazy: () => import("./routes/app/PartyDetail").then((m) => ({ Component: m.PartyDetail })) },
          { path: "parties/:partyId/opening", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "lots", lazy: () => import("./routes/app/LotsList").then((m) => ({ Component: m.LotsList })) },
          { path: "lots/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "lots/:lotId", lazy: () => import("./routes/app/LotDetail").then((m) => ({ Component: m.LotDetail })) },
          { path: "lots/:lotId/arrivals/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "drafts/:draftId", lazy: () => import("./routes/app/DraftPage").then((m) => ({ Component: m.DraftPage })) },
          { path: "assistant", lazy: () => import("./features/voice/AssistantPage").then((m) => ({ Component: m.AssistantPage })) },
          { path: "sales/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "money", lazy: () => import("./features/views/MoneyPage").then((m) => ({ Component: m.MoneyPage })) },
          { path: "sales", lazy: () => import("./features/views/SalesPage").then((m) => ({ Component: m.SalesPage })) },
          { path: "money/*", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "settlements/*", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "money/collection/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "money/payout/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "money/advance/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "money/cost/new", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "settlements/farmer-day", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "lots/:lotId/settle", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "lots/:lotId/return", lazy: () => import("./features/voice/VoiceRedirect").then((m) => ({ Component: m.VoiceRedirect })) },
          { path: "statements", lazy: () => import("./features/statements/StatementsPage").then((m) => ({ Component: m.StatementsPage })) },
          { path: "reports", lazy: () => import("./features/reports/ReportsPage").then((m) => ({ Component: m.ReportsPage })) },
          { path: "more", lazy: () => import("./routes/app/More").then((m) => ({ Component: m.More })) },
          { path: "team", lazy: () => import("./features/team/TeamPage").then((m) => ({ Component: m.TeamPage })) },
          { path: "preferences", lazy: () => import("./features/team/PreferencesPage").then((m) => ({ Component: m.PreferencesPage })) },
          { path: "day-close", lazy: () => import("./features/dayclose/DayClosePage").then((m) => ({ Component: m.DayClosePage })) },
          { path: "inbox", lazy: () => import("./features/inbox/InboxPage").then((m) => ({ Component: m.InboxPage })) },
          { path: "whatsapp", lazy: () => import("./features/whatsapp/WhatsAppLinkPage").then((m) => ({ Component: m.WhatsAppLinkPage })) },
          { path: "offline", lazy: () => import("./features/offline/OfflineQueuePage").then((m) => ({ Component: m.OfflineQueuePage })) },
          {
            path: "amend/:targetKind/:targetId",
            lazy: () => import("./features/amendments/AmendmentPage").then((m) => ({ Component: m.AmendmentPage })),
          },
          { path: "parties/:partyId/merge", lazy: () => import("./features/merge/MergePage").then((m) => ({ Component: m.MergePage })) },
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

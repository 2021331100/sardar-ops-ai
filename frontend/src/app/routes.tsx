// Owner: Sagor. All nine routes are fixed here at H1 so nobody else needs to edit this file (PLAN.md §4).
import { lazy, Suspense, type ComponentType } from "react";
import { createBrowserRouter } from "react-router-dom";
import ApprovalsPage from "../features/approvals/ApprovalsPage";
import ControlsPage from "../features/controls/ControlsPage";
import IncidentDetailPage from "../features/incidents/IncidentDetailPage";
import IncidentsPage from "../features/incidents/IncidentsPage";
import LearnPage from "../features/learn/LearnPage";
import OverviewPage from "../features/overview/OverviewPage";
import PlatformPage from "../features/platform/PlatformPage";
import ScenariosPage from "../features/scenarios/ScenariosPage";
import SloPage from "../features/slo/SloPage";
import { NotFound, RouteError } from "./NotFound";
import { Placeholder } from "./Placeholder";
import { Shell } from "./Shell";

// Dev-only design-system preview (Ebratul): picked up automatically once src/ui/Preview.tsx exists.
const uiPreview = import.meta.glob<{ default: ComponentType }>("../ui/Preview.tsx");
const UiPreview = uiPreview["../ui/Preview.tsx"]
  ? lazy(uiPreview["../ui/Preview.tsx"])
  : () => <Placeholder title="Design system preview" owner="Ebratul (src/ui/Preview.tsx)" />;

export const router = createBrowserRouter([
  {
    path: "/",
    element: <Shell />,
    errorElement: <RouteError />,
    children: [
      { index: true, element: <OverviewPage /> },
      { path: "incidents", element: <IncidentsPage /> },
      { path: "incidents/:id", element: <IncidentDetailPage /> },
      { path: "slo", element: <SloPage /> },
      { path: "scenarios", element: <ScenariosPage /> },
      { path: "approvals", element: <ApprovalsPage /> },
      { path: "controls", element: <ControlsPage /> },
      { path: "learn", element: <LearnPage /> },
      { path: "platform", element: <PlatformPage /> },
      ...(import.meta.env.DEV
        ? [{ path: "__ui", element: <Suspense fallback={null}><UiPreview /></Suspense> }]
        : []),
      { path: "*", element: <NotFound /> },
    ],
  },
]);

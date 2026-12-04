// Owner: Sagor. Incident detail shell: header + the seven tabs of CONTRACTS.md §10 (tab synced to URL hash).
import type { ComponentType } from "react";
import { useLocation, useNavigate, useParams } from "react-router-dom";
import CauseTab from "../cause/CauseTab";
import ImpactTab from "../impact/ImpactTab";
import PlanTab from "../plan/PlanTab";
import VerifyTab from "../plan/VerifyTab";
import TrajectoryTab from "../trajectory/TrajectoryTab";
import HistoryTab from "./HistoryTab";
import SummaryTab from "./SummaryTab";

const TABS: { key: string; label: string; Component: ComponentType<{ incidentId: string }> }[] = [
  { key: "summary", label: "Summary", Component: SummaryTab },
  { key: "impact", label: "Impact", Component: ImpactTab },
  { key: "cause", label: "Cause", Component: CauseTab },
  { key: "agent", label: "Agent", Component: TrajectoryTab },
  { key: "plan", label: "Plan & actions", Component: PlanTab },
  { key: "verify", label: "Verify & close", Component: VerifyTab },
  { key: "history", label: "History", Component: HistoryTab },
];

export default function IncidentDetailPage() {
  const { id = "" } = useParams();
  const { hash } = useLocation();
  const navigate = useNavigate();
  const active = TABS.find((t) => `#${t.key}` === hash) ?? TABS[0];
  return (
    <div className="flex flex-col gap-4">
      <header className="flex items-baseline gap-3">
        <h1 className="font-mono text-lg font-semibold">{id}</h1>
      </header>
      <div role="tablist" className="flex gap-1 border-b border-border">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            aria-selected={t.key === active.key}
            onClick={() => navigate({ hash: t.key }, { replace: true })}
            className={`-mb-px h-8 border-b-2 px-3 ${
              t.key === active.key ? "border-accent text-text" : "border-transparent text-text-2 hover:text-text"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>
      <active.Component incidentId={id} />
    </div>
  );
}

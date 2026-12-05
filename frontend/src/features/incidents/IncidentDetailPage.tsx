// Owner: Sagor. Incident detail: header (ID, severity, status, service, autonomy, opened) + the seven tabs of
// CONTRACTS.md §10. The active tab lives in the URL hash (#plan), so a link opens the right tab.
import { ArrowLeft } from "lucide-react";
import { Link, useParams } from "react-router-dom";
import {
  AutonomyBadge,
  Empty,
  Panel,
  Mono,
  SeverityBadge,
  Skeleton,
  StatusBadge,
  Tabs,
  Timestamp,
} from "../../ui";
import CauseTab from "../cause/CauseTab";
import ImpactTab from "../impact/ImpactTab";
import PlanTab from "../plan/PlanTab";
import VerifyTab from "../plan/VerifyTab";
import TrajectoryTab from "../trajectory/TrajectoryTab";
import { useIncident } from "./api";
import HistoryTab from "./HistoryTab";
import SummaryTab from "./SummaryTab";
import WorkflowPanel from "./WorkflowPanel";

export default function IncidentDetailPage() {
  const { id = "" } = useParams();
  const { data: inc, isLoading, isError, error } = useIncident(id);

  if (isLoading) return <Skeleton variant="rows" count={4} label="Loading incident" />;
  if (isError || !inc) {
    return (
      <Panel>
        <Empty
          title={`Incident ${id} could not be loaded`}
          hint={(error as Error | null)?.message}
          action={
            <Link className="font-semibold text-accent underline" to="/incidents">
              Back to all incidents
            </Link>
          }
        />
      </Panel>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      <Link to="/incidents" className="flex w-fit items-center gap-1 text-sm text-text-2 hover:text-text">
        <ArrowLeft size={14} aria-hidden /> Incidents
      </Link>
      <header className="flex flex-col gap-3 rounded-md border border-l-4 border-border border-l-sec-sky bg-surface px-4 py-4 shadow-panel sm:px-6">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="m-0 font-mono text-lg font-semibold">{inc.id}</h1>
          <SeverityBadge severity={inc.severity} />
          <StatusBadge status={inc.status} />
          <AutonomyBadge level={inc.autonomy} />
        </div>
        <p className="m-0 max-w-[80ch] text-md text-text">{inc.summary}</p>
        <div className="flex flex-wrap items-center gap-x-6 gap-y-1 text-sm text-text-2">
          <span>
            Service <Mono>{inc.service}</Mono>
          </span>
          <span>
            Opened <Timestamp value={inc.opened_at} showRelative />
          </span>
          {inc.closed_at && (
            <span>
              Closed <Timestamp value={inc.closed_at} />
            </span>
          )}
          <span>
            Run <Mono>{inc.run_id}</Mono>
          </span>
          {inc.recurrence_of && (
            <span>
              Recurrence of{" "}
              <Link to={`/incidents/${inc.recurrence_of}`} className="text-accent hover:underline">
                <Mono>{inc.recurrence_of}</Mono>
              </Link>
            </span>
          )}
        </div>
      </header>

      <WorkflowPanel incident={inc} />

      <div id="incident-tabs" className="scroll-mt-4">
      <Tabs
        syncHash
        tabs={[
          { id: "summary", color: "sky", label: "Summary", content: <SummaryTab incidentId={inc.id} /> },
          { id: "impact", color: "teal", label: "Impact", content: <ImpactTab incidentId={inc.id} /> },
          { id: "cause", color: "plum", label: "Cause", content: <CauseTab incidentId={inc.id} /> },
          { id: "agent", color: "ochre", label: "Agent", content: <TrajectoryTab incidentId={inc.id} /> },
          { id: "plan", color: "indigo", label: "Plan & actions", count: inc.plan_ids.length || undefined, content: <PlanTab incidentId={inc.id} /> },
          { id: "verify", color: "leaf", label: "Verify & close", content: <VerifyTab incidentId={inc.id} /> },
          { id: "history", color: "slate", label: "History", content: <HistoryTab incidentId={inc.id} /> },
        ]}
      />
      </div>
    </div>
  );
}

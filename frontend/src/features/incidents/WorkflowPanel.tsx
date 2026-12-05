// Owner: Sagor. The incident's workflow at the top of its page: seven numbered steps from detection to
// closure, and one "next step" line that says what to do now and opens the tab where it is done.
import { ArrowRight, Route } from "lucide-react";
import { Link } from "react-router-dom";
import { Button, Panel, Stepper, cx } from "../../ui";
import { usePendingApprovals, useSagas } from "../plan/api";
import { useHistory, type IncidentDoc } from "./api";
import QuickStep from "./QuickStep";
import { STEP_LABEL, STEP_TAB, latestSaga, workflowOf, type NextAction } from "./workflow";

const edge: Record<NextAction["tone"], string> = {
  accent: "border-l-accent bg-accent-soft",
  sev2: "border-l-sev2 bg-sev2-soft",
  sev1: "border-l-sev1 bg-sev1-soft",
  ok: "border-l-ok bg-ok-soft",
  info: "border-l-info bg-info-soft",
};

/** Opens an incident tab: the tab set follows the URL hash, then the page scrolls to it. */
export function openTab(tab: string) {
  if (window.location.hash !== `#${tab}`) window.location.hash = tab;
  document.getElementById("incident-tabs")?.scrollIntoView({ behavior: "smooth", block: "start" });
}

export default function WorkflowPanel({ incident }: { incident: IncidentDoc }) {
  const sagas = useSagas(incident.id);
  const pending = usePendingApprovals();
  const history = useHistory(incident.id);
  const waiting = (pending.data ?? []).filter((p) => p.incident_id === incident.id).length;
  const view = workflowOf(incident, sagas.data, waiting, history.data ?? []);
  const next = view.next;
  const latestPlan = incident.plan_ids[incident.plan_ids.length - 1];
  const saga = latestSaga((sagas.data ?? []).filter((s) => s.plan_id === latestPlan));

  return (
    <Panel
      icon={Route}
      color="sky"
      title="Workflow"
      description="Where this incident is, from detection to closure. The lightning button runs the next step; the other opens its tab for detail."
    >
      <div className="flex flex-col gap-4">
        <Stepper
          label="Incident workflow"
          steps={view.steps.map((s) => ({
            id: s.id,
            label: STEP_LABEL[s.id],
            state: s.state,
            detail: s.detail,
            onSelect: () => openTab(STEP_TAB[s.id]),
          }))}
        />
        <div
          className={cx(
            "flex flex-wrap items-center justify-between gap-x-6 gap-y-3 rounded-sm border border-l-4 border-border px-4 py-3",
            edge[next.tone],
          )}
          role="status"
        >
          <div className="min-w-0 max-w-[72ch]">
            <div className="text-sm font-medium text-text-2">Next step</div>
            <div className="text-md font-semibold text-text">{next.title}</div>
            <p className="m-0 mt-0.5 text-text-2">{next.body}</p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            {view.current === "approve" && (
              <Link to="/approvals" className="text-sm text-accent hover:underline">
                All approvals
              </Link>
            )}
            <QuickStep incident={incident} current={view.current} saga={saga} />
            {next.cta && (
              <Button variant="secondary" onClick={() => openTab(next.cta!.tab)}>
                {next.cta.label}
                <ArrowRight size={18} aria-hidden />
              </Button>
            )}
          </div>
        </div>
      </div>
    </Panel>
  );
}

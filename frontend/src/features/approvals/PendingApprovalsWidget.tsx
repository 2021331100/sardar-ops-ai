// Owner: Ebratul. Overview widget: steps waiting for a human, soonest to escalate first.
import { Link } from "react-router-dom";
import { Hourglass } from "lucide-react";
import { ActionKindBadge, Empty, GuardBadge, Mono, Panel, Skeleton } from "../../ui";
import { usePendingApprovals } from "../plan/api";
import { ErrorBanner } from "../plan/parts";
import { Countdown } from "./Countdown";

export default function PendingApprovalsWidget() {
  const { data, isLoading, error } = usePendingApprovals();
  const rows = [...(data ?? [])].sort((a, b) => a.timeout_at.localeCompare(b.timeout_at));
  return (
    <Panel
      color="plum"
      icon={Hourglass}
      tone={rows.length > 0 ? "accent" : undefined}
      title="Pending approvals"
      description={data ? `${data.length} waiting` : undefined}
      actions={
        <Link to="/approvals" className="rounded-sm px-2 py-1 font-medium text-sec-plum underline-offset-2 transition-colors duration-150 hover:bg-surface hover:underline">
          All approvals
        </Link>
      }
    >
      {isLoading ? (
        <Skeleton variant="rows" count={3} label="Loading approvals" />
      ) : error ? (
        <ErrorBanner title="Could not load approvals" error={error} />
      ) : rows.length === 0 ? (
        <Empty title="No step is waiting for approval" hint="Held steps show up here until someone decides or they escalate." />
      ) : (
        <ul className="flex flex-col divide-y divide-border">
          {rows.slice(0, 5).map((r) => {
            const held = r.action?.gate.find((d) => d.verdict !== "allow");
            return (
              <li key={r.action_id} className="flex items-center justify-between gap-3 py-2.5">
                <div className="flex min-w-0 items-baseline gap-2">
                  <Link to={`/incidents/${r.incident_id}#plan`} className="font-mono text-accent underline-offset-2 hover:underline">
                    {r.incident_id}
                  </Link>
                  {r.action?.kind ? <ActionKindBadge kind={r.action.kind} /> : <Mono>{r.action_id}</Mono>}
                  {held && <GuardBadge guard={held.guard} />}
                </div>
                <Countdown until={r.timeout_at} />
              </li>
            );
          })}
          {rows.length > 5 && <li className="py-1.5 text-text-3">{rows.length - 5} more on the approvals page</li>}
        </ul>
      )}
    </Panel>
  );
}

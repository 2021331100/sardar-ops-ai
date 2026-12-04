// Owner: Milon. Incident Impact tab: blast radius, user-visible vs internal, amplification
// with the counters it came from, and severity with its reason (R3).
import { ArrowRight } from "lucide-react";
import { Banner, EvidenceLink, Panel, SeverityBadge, Skeleton, Stat, Table } from "../../ui";
import { useIncidentImpact } from "../slo/api";
import { int, pct, ratio } from "../slo/format";
import { BarList, FigureTitle, SplitBar } from "../slo/viz";

function loadAmplification(c: Record<string, number>): string {
  const total = c.upstream_rq_total;
  const retry = c.upstream_rq_retry;
  if (total === undefined || retry === undefined || total <= retry) return "—";
  return (total / (total - retry)).toFixed(2);
}

const sevTone = (s: string) => (s === "SEV-1" ? "sev1" : s === "SEV-2" ? "sev2" : s === "SEV-3" ? "sev3" : "neutral") as
  | "sev1"
  | "sev2"
  | "sev3"
  | "neutral";

/** The request path as a chain: callers first, the failing service last. */
function ServicePath({ services }: { services: string[] }) {
  if (!services.length) return <p className="m-0 text-text-3">No service named.</p>;
  return (
    <ol className="m-0 flex list-none flex-wrap items-center gap-2 p-0" aria-label="Affected services along the request path">
      {services.map((s, i) => (
        <li key={s} className="flex items-center gap-2">
          <span
            className={
              i === services.length - 1
                ? "rounded-sm border border-sev1-border bg-sev1-soft px-2.5 py-1 font-mono text-sev1"
                : "rounded-sm border border-border bg-surface-2 px-2.5 py-1 font-mono"
            }
          >
            {s}
          </span>
          {i < services.length - 1 && <ArrowRight size={14} className="text-text-3" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

function Chips({ items, empty }: { items: string[]; empty: string }) {
  if (!items.length) return <p className="m-0 text-text-3">{empty}</p>;
  return (
    <ul className="m-0 flex list-none flex-wrap gap-1.5 p-0">
      {items.map((x) => (
        <li key={x} className="rounded-sm border border-border bg-surface-2 px-2 py-0.5 font-mono text-sm">
          {x}
        </li>
      ))}
    </ul>
  );
}

export default function ImpactTab({ incidentId }: { incidentId: string }) {
  const q = useIncidentImpact(incidentId);
  if (q.isLoading) return <Skeleton variant="rows" count={4} label="Loading impact" />;
  if (q.isError || !q.data) return <Banner tone="warning" title="Impact unavailable">{(q.error as Error | null)?.message}</Banner>;
  const { impact, severity, severity_reason, sli } = q.data;

  return (
    <div className="flex flex-col gap-5">
      <Panel title="Severity" tone={sevTone(severity)} actions={<SeverityBadge severity={severity} />}>
        <p className="m-0 text-md">{severity_reason || "Awaiting impact assessment."}</p>
        {sli && (
          <p className="m-0 mt-1 text-text-2">
            Measured with SLO config {sli.config_version}: objective {pct(sli.objective, 2)}, {sli.window_days}-day window.
          </p>
        )}
      </Panel>
      {!impact ? (
        <Banner tone="info" title="No impact recorded yet">The Observe stage records impact when it opens or recomputes the incident.</Banner>
      ) : (
        <>
          <Panel title="User-visible and internal" description="The budget is charged on user-visible failures only">
            <div className="grid grid-cols-2 gap-x-6 gap-y-4 md:grid-cols-4">
              <Stat
                label="User-visible failed / requests"
                value={ratio(impact.user_visible_errors, impact.user_visible_requests)}
                tone={impact.user_visible_errors > 0 ? "sev1" : "ok"}
                hint={pct(impact.user_visible_rate)}
              />
              <Stat label="Internal failed / attempts" value={ratio(impact.internal_errors, impact.internal_attempts)} hint={pct(impact.internal_rate)} />
              <Stat
                label="Attempts per failed request"
                value={impact.amplification === null ? "—" : impact.amplification.toFixed(2)}
                hint="retry amplification"
              />
              <Stat
                label="Load amplification"
                value={loadAmplification(impact.amplification_counters)}
                hint="upstream_rq_total / (total - retry)"
              />
            </div>
            <div className="mt-5 grid grid-cols-1 gap-6 border-t border-border pt-4 lg:grid-cols-2">
              <div>
                <FigureTitle hint="what users saw">User-visible requests</FigureTitle>
                <SplitBar
                  label="User-visible requests by outcome"
                  segments={[
                    { key: "ok", label: "Succeeded", value: impact.user_visible_requests - impact.user_visible_errors, tone: "ok" },
                    { key: "bad", label: "Failed", value: impact.user_visible_errors, tone: "sev1" },
                  ]}
                />
              </div>
              <div>
                <FigureTitle hint="every attempt inside the mesh, retries included">Internal attempts</FigureTitle>
                <SplitBar
                  label="Internal attempts by outcome"
                  segments={[
                    { key: "ok", label: "Succeeded", value: impact.internal_attempts - impact.internal_errors, tone: "ok" },
                    { key: "bad", label: "Failed", value: impact.internal_errors, tone: "sev2" },
                  ]}
                />
              </div>
            </div>
            {impact.internal_attempts > 0 && impact.user_visible_requests > 0 && (
              <div className="mt-5 border-t border-border pt-4">
                <FigureTitle hint="same scale">Load reaching the failing service</FigureTitle>
                <BarList
                  labelWidth="sm:w-44"
                  rows={[
                    { key: "user", label: "User requests", value: impact.user_visible_requests, tone: "accent" },
                    {
                      key: "attempts",
                      label: "Internal attempts",
                      value: impact.internal_attempts,
                      tone: impact.internal_attempts > impact.user_visible_requests ? "sev2" : "accent",
                      hint:
                        impact.internal_attempts > impact.user_visible_requests
                          ? `+${int(impact.internal_attempts - impact.user_visible_requests)} from retries`
                          : undefined,
                    },
                  ]}
                />
              </div>
            )}
          </Panel>

          <Panel title="Blast radius" description="Callers along the edge request path, never shared namespace or team">
            <div className="flex flex-col gap-4">
              <div>
                <FigureTitle hint={`${impact.affected_services.length} services`}>Request path</FigureTitle>
                <ServicePath services={impact.affected_services} />
              </div>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div>
                  <FigureTitle hint={`${impact.affected_routes.length}`}>Routes</FigureTitle>
                  <Chips items={impact.affected_routes} empty="No route named." />
                </div>
                <div>
                  <FigureTitle hint={`${impact.affected_pods.length}`}>Pods</FigureTitle>
                  <Chips items={impact.affected_pods} empty="No pod named." />
                </div>
              </div>
            </div>
          </Panel>

          {Object.keys(impact.amplification_counters).length > 0 && (
            <Panel title="Amplification counters" description="The raw counters behind the figures above" flush>
              <Table
                label="Counters behind amplification"
                rows={Object.entries(impact.amplification_counters)}
                rowKey={([k]) => k}
                columns={[
                  { id: "name", header: "Counter", mono: true, cell: ([k]) => k },
                  { id: "value", header: "Value", numeric: true, cell: ([, v]) => (Number.isInteger(v) ? int(v) : v.toFixed(3)) },
                ]}
              />
            </Panel>
          )}
          {impact.evidence.length > 0 && (
            <Panel title="Evidence">
              <div className="flex flex-wrap gap-2">
                {impact.evidence.map((e) => (
                  <EvidenceLink key={e.id} kind={e.kind} id={e.id} note={e.note} />
                ))}
              </div>
            </Panel>
          )}
        </>
      )}
    </div>
  );
}

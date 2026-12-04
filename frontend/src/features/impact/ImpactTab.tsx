// Owner: Milon. Incident Impact tab: blast radius, user-visible vs internal, amplification
// with the counters it came from, and severity with its reason (R3).
import { Banner, EvidenceLink, KeyValue, Panel, SeverityBadge, Skeleton, Stat, Table } from "../../ui";
import { useIncidentImpact } from "../slo/api";
import { int, pct, ratio } from "../slo/format";

function loadAmplification(c: Record<string, number>): string {
  const total = c.upstream_rq_total;
  const retry = c.upstream_rq_retry;
  if (total === undefined || retry === undefined || total <= retry) return "—";
  return (total / (total - retry)).toFixed(2);
}

export default function ImpactTab({ incidentId }: { incidentId: string }) {
  const q = useIncidentImpact(incidentId);
  if (q.isLoading) return <Skeleton variant="rows" count={4} label="Loading impact" />;
  if (q.isError || !q.data) return <Banner tone="warning" title="Impact unavailable">{(q.error as Error | null)?.message}</Banner>;
  const { impact, severity, severity_reason, sli } = q.data;

  return (
    <div className="flex flex-col gap-4">
      <Panel title="Severity" actions={<SeverityBadge severity={severity} />}>
        <p>{severity_reason || "Awaiting impact assessment."}</p>
        {sli && (
          <p className="text-text-2">
            Measured with SLO config {sli.config_version}: objective {pct(sli.objective, 2)}, {sli.window_days}-day window.
          </p>
        )}
      </Panel>
      {!impact ? (
        <Banner tone="info" title="No impact recorded yet">The Observe stage records impact when it opens or recomputes the incident.</Banner>
      ) : (
        <>
          <Panel title="User-visible and internal" description="The budget is charged on user-visible failures only.">
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              <Stat label="User-visible failed / requests" value={ratio(impact.user_visible_errors, impact.user_visible_requests)} hint={pct(impact.user_visible_rate)} />
              <Stat label="Internal failed / attempts" value={ratio(impact.internal_errors, impact.internal_attempts)} hint={pct(impact.internal_rate)} />
              <Stat
                label="Attempts per failed request"
                value={impact.amplification === null ? "—" : impact.amplification.toFixed(2)}
                hint="retry amplification"
              />
              <Stat
                label="Load amplification"
                value={loadAmplification(impact.amplification_counters)}
                hint="upstream_rq_total / (upstream_rq_total - upstream_rq_retry)"
              />
            </div>
          </Panel>
          <Panel title="Blast radius" description="Callers of the failing service along the edge request path, never shared namespace or team.">
            <KeyValue
              items={[
                { label: "Affected services", value: impact.affected_services.join(" → ") || "none named", mono: true },
                { label: "Affected routes", value: impact.affected_routes.join(", ") || "—", mono: true },
                { label: "Affected pods", value: impact.affected_pods.join(", ") || "—", mono: true },
              ]}
            />
          </Panel>
          {Object.keys(impact.amplification_counters).length > 0 && (
            <Panel title="Amplification counters" flush>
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

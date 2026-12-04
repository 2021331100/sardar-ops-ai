// Owner: Sagor. The incident at a glance, then three columns from its history:
// what the machine proposed, what a human decided, what the system refused (and which guard said so).
import type { ReactNode } from "react";
import { Badge, Empty, KeyValue, Mono, Panel, Skeleton, Timestamp } from "../../ui";
import { int, pct } from "../slo/format";
import { column, eventLabel, eventReason, useHistory, useIncident, type HistoryEvent } from "./api";

function yesNo(v: boolean | undefined): ReactNode {
  if (v === undefined) return "—";
  return v ? <Badge tone="ok">Yes</Badge> : <Badge tone="sev1">No</Badge>;
}

function EventList({ events, empty }: { events: HistoryEvent[]; empty: string }) {
  if (events.length === 0) return <Empty title={empty} />;
  return (
    <ol className="flex flex-col divide-y divide-border">
      {events.map((e) => {
        const guard = typeof e.payload.guard === "string" ? e.payload.guard : undefined;
        return (
          <li key={e.id} className="flex flex-col gap-1 px-4 py-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium">{eventLabel(e.type)}</span>
              {guard && <Badge tone="sev2" variant="outline" mono>{guard}</Badge>}
              <span className="ml-auto text-sm text-text-3">
                <Timestamp value={e.ts} format="time" />
              </span>
            </div>
            {eventReason(e) && <p className="text-text-2">{eventReason(e)}</p>}
            <div className="text-sm text-text-3">
              <Mono>{e.actor}</Mono> · {e.role}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export default function SummaryTab({ incidentId }: { incidentId: string }) {
  const incident = useIncident(incidentId);
  const history = useHistory(incidentId);
  const inc = incident.data;

  if (incident.isLoading || history.isLoading) return <Skeleton variant="rows" count={5} label="Loading summary" />;
  if (!inc) return <Empty title="Incident not found" />;

  const events = history.data ?? [];
  const proposed = events.filter((e) => column(e) === "proposed").reverse();
  const confirmed = events.filter((e) => column(e) === "confirmed").reverse();
  const refused = events.filter((e) => column(e) === "refused").reverse();

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Panel title="Now">
          <KeyValue
            items={[
              { label: "Severity reason", value: inc.severity_reason || "—" },
              { label: "Signature", value: inc.signature, mono: true },
              { label: "Plans", value: inc.plan_ids.length ? inc.plan_ids.join(", ") : "None yet", mono: inc.plan_ids.length > 0 },
              { label: "Version", value: inc.version, mono: true, hint: "number of events on this incident" },
            ]}
          />
        </Panel>
        <Panel title="Indicator" description={inc.sli ? `objective ${pct(inc.sli.objective, 1)}` : undefined}>
          {inc.sli ? (
            <KeyValue
              items={[
                { label: "SLI", value: pct(inc.sli.sli, 3), mono: true },
                { label: "Error rate", value: pct(inc.sli.error_rate), mono: true },
                { label: "Pages", value: yesNo(inc.sli.page) },
                {
                  label: "Budget consumed",
                  value: inc.sli.budget_total
                    ? `${int(inc.budget_consumed)} of ${int(inc.sli.budget_total)} (${pct((inc.budget_consumed ?? 0) / inc.sli.budget_total, 1)})`
                    : int(inc.budget_consumed),
                  mono: true,
                  hint: "bad requests charged to the error budget",
                },
                { label: "Budget remaining", value: pct(inc.sli.budget_remaining_ratio, 1), mono: true },
              ]}
            />
          ) : (
            <Empty title="No indicator computed yet" />
          )}
        </Panel>
        <Panel title="Cause and recovery">
          <KeyValue
            items={[
              {
                label: "Attribution",
                value: inc.attribution ? (
                  <span className="flex flex-wrap gap-2">
                    <Badge tone={inc.attribution.verdict === "attributed" ? "accent" : "sev2"}>
                      {eventLabel(inc.attribution.verdict)}
                    </Badge>
                    {inc.attribution.review_state && <Badge>{eventLabel(inc.attribution.review_state)}</Badge>}
                  </span>
                ) : (
                  "Not attributed yet"
                ),
              },
              { label: "Narrative", value: inc.attribution?.narrative || "—" },
              { label: "Cause removed", value: yesNo(inc.verification?.cause_removed) },
              { label: "Symptom resolved", value: yesNo(inc.verification?.symptom_resolved) },
            ]}
          />
        </Panel>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Panel title="Machine proposed" description="the pipeline and the agent" flush>
          <EventList events={proposed} empty="Nothing proposed yet" />
        </Panel>
        <Panel title="Human decided" description="SRE, platform, owner or manager" flush>
          <EventList events={confirmed} empty="No human decision yet" />
        </Panel>
        <Panel title="System refused" description="guards, guardrails, timeouts, declines" flush>
          <EventList events={refused} empty="Nothing refused" />
        </Panel>
      </div>
    </div>
  );
}

// Owner: Omi. Learn page: measured calibration of attribution (precision, abstention, recall,
// evidence validity) with its label, every operator correction with where its rule was applied (R14), and the
// post-incident review of each incident.
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { GraduationCap } from "lucide-react";
import { Badge, Banner, Button, Empty, Mono, PageHeader, PAGES, Panel, Skeleton, Stat, Table, Timestamp } from "../../ui";
import {
  errorText,
  ratio,
  useCalibration,
  useCorrections,
  useIncidents,
  useWrite,
  verdictLabel,
  type CalibrationRun,
  type CorrectionRow,
  type Ratio,
} from "../cause/api";
import { ReviewDrawer } from "./ReviewDrawer";

const page = PAGES.find((p) => p.path === "/learn")!;

const frac = (r: Ratio) => `${r.numerator} of ${r.denominator}`;

function ruleText(c: CorrectionRow): string {
  const r = c.rule;
  if (!r) return "no rule";
  if (r.kind === "exclude_object") return `exclude ${r.object_ref}${r.service ? ` on ${r.service}` : ""}`;
  const who = [r.author && `author ${r.author}`, r.message_prefix && `message "${r.message_prefix}…"`].filter(Boolean).join(", ");
  return `intent ${r.intent} for ${who}`;
}

function Latest({ run }: { run: CalibrationRun }) {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <Stat label="Attribution precision" value={ratio(run.attribution_precision)} hint={frac(run.attribution_precision)} />
        <Stat label="Correct abstention" value={ratio(run.correct_abstention_rate)} hint={frac(run.correct_abstention_rate)} />
        <Stat label="Attribution recall" value={ratio(run.attribution_recall)} hint={frac(run.attribution_recall)} />
        <Stat label="Evidence path validity" value={ratio(run.evidence_path_validity)} hint={frac(run.evidence_path_validity)} />
      </div>
      <Table
        label="Calibration cases"
        rows={run.cases}
        rowKey={(c) => c.case}
        columns={[
          { id: "case", header: "Case", mono: true, cell: (c) => c.case },
          { id: "expect", header: "Expected", cell: (c) => c.expect },
          { id: "verdict", header: "Verdict", cell: (c) => c.verdict },
          { id: "ok", header: "Result", cell: (c) => <Badge tone={c.correct ? "ok" : "sev1"}>{c.correct ? "correct" : "wrong"}</Badge> },
          {
            // an attribution names the object and field; a decline says why, so one column holds either
            id: "named",
            header: "Named, or why not",
            cell: (c) => (
              <div className="flex min-w-56 flex-col gap-0.5 sm:min-w-72">
                {c.named?.map((n) => (
                  <span key={n} className="font-mono text-sm whitespace-nowrap">{n}</span>
                ))}
                {c.note && <span className="text-sm text-text-2">{c.note}</span>}
                {!c.named?.length && !c.note && "—"}
              </div>
            ),
          },
          { id: "cited", header: "Cited ids", numeric: true, cell: (c) => c.cited },
          {
            id: "unres",
            header: "Unresolved",
            cell: (c) => (c.unresolved.length ? <Mono>{c.unresolved.join(", ")}</Mono> : <span className="text-text-3">none</span>),
          },
        ]}
      />
    </div>
  );
}

export default function LearnPage() {
  const [reviewing, setReviewing] = useState<string | null>(null);
  const incidents = useIncidents();
  const cal = useCalibration();
  const cor = useCorrections();
  const run = useWrite(() => api.post<CalibrationRun>("/learn/calibration"));
  const runErr = errorText(run.error);
  const runs = cal.data ?? [];

  return (
    <div className="flex flex-col gap-4">
      <PageHeader title="Learn" color={page.color} icon={GraduationCap} description={page.purpose} />
      {runErr && (
        <Banner tone="danger" title="Calibration not run">
          {runErr.message}
          {runErr.detail && <span className="block">{runErr.detail}</span>}
        </Banner>
      )}
      <Panel
        title="Calibration"
        description={
          runs[0]
            ? `${runs[0].label}. Measured by replaying labelled fixtures through the attribute stage; no number here is estimated.`
            : "Replays labelled fixtures through the attribute stage and measures the result."
        }
        actions={
          <Button variant="secondary" loading={run.isPending} onClick={() => run.mutate(undefined)}>
            Run calibration
          </Button>
        }
      >
        {cal.isLoading ? (
          <Skeleton variant="rows" count={4} label="Loading calibration" />
        ) : runs[0] ? (
          <Latest run={runs[0]} />
        ) : (
          <Empty title="No calibration run yet" hint="Run one to measure precision and abstention on the fixtures." />
        )}
      </Panel>

      {runs.length > 1 && (
        <Panel title="Earlier runs" flush>
          <Table
            label="Calibration runs"
            rows={runs}
            rowKey={(r) => r.id}
            columns={[
              { id: "id", header: "Run", mono: true, cell: (r) => r.id },
              { id: "label", header: "Label", cell: (r) => r.label },
              { id: "p", header: "Precision", numeric: true, cell: (r) => ratio(r.attribution_precision) },
              { id: "a", header: "Abstention", numeric: true, cell: (r) => ratio(r.correct_abstention_rate) },
              { id: "r", header: "Recall", numeric: true, cell: (r) => ratio(r.attribution_recall) },
              { id: "v", header: "Evidence valid", numeric: true, cell: (r) => ratio(r.evidence_path_validity) },
              { id: "at", header: "Started", cell: (r) => <Timestamp value={r.started_at} /> },
            ]}
          />
        </Panel>
      )}

      <Panel
        title="Post-incident reviews"
        description="Written from each incident's history and agent trajectory: timeline, cause, impact, budget, what worked."
        flush
      >
        {incidents.isLoading ? (
          <Skeleton variant="rows" count={3} label="Loading incidents" />
        ) : (
          <Table
            label="Post-incident reviews"
            rows={incidents.data ?? []}
            rowKey={(i) => i.id}
            empty={<Empty title="No incident yet" hint="Replay a scenario; a review is written for every incident." />}
            columns={[
              {
                id: "id",
                header: "Incident",
                mono: true,
                cell: (i) => (
                  <Link className="text-accent underline" to={`/incidents/${i.id}#cause`}>
                    {i.id}
                  </Link>
                ),
              },
              { id: "service", header: "Service", mono: true, cell: (i) => i.service },
              { id: "status", header: "Status", cell: (i) => i.status },
              {
                id: "verdict",
                header: "Cause",
                cell: (i) => (i.attribution ? verdictLabel[i.attribution.verdict] ?? i.attribution.verdict : "not attributed yet"),
              },
              {
                id: "open",
                header: "",
                cell: (i) => (
                  <Button size="sm" variant="secondary" onClick={() => setReviewing(i.id)}>
                    Open review
                  </Button>
                ),
              },
            ]}
          />
        )}
      </Panel>
      <ReviewDrawer incidentId={reviewing} onClose={() => setReviewing(null)} />

      <Panel
        title="Operator corrections"
        description="Each rule changes later attributions; every time it did is listed under it."
        flush
      >
        {cor.isLoading ? (
          <Skeleton variant="rows" count={3} label="Loading corrections" />
        ) : (
          <Table
            label="Corrections"
            rows={cor.data ?? []}
            rowKey={(c) => c.id}
            empty={<Empty title="No correction yet" hint="Confirm or correct a cause on an incident's Cause tab." />}
            renderExpanded={(c) =>
              c.applied.length ? (
                <Table
                  label={`Applications of ${c.id}`}
                  rows={c.applied}
                  rowKey={(a) => `${a.incident_id}:${a.at}:${a.decision}`}
                  columns={[
                    {
                      id: "inc",
                      header: "Incident",
                      mono: true,
                      cell: (a) => (
                        <Link className="text-accent underline" to={`/incidents/${a.incident_id}#cause`}>
                          {a.incident_id}
                        </Link>
                      ),
                    },
                    { id: "d", header: "Decision changed", cell: (a) => a.decision },
                    { id: "b", header: "Before", mono: true, cell: (a) => a.before ?? "—" },
                    { id: "a", header: "After", mono: true, cell: (a) => a.after ?? "—" },
                    { id: "at", header: "At", cell: (a) => <Timestamp value={a.at} /> },
                  ]}
                />
              ) : (
                <p className="p-3 text-text-3">Not applied yet.</p>
              )
            }
            columns={[
              { id: "id", header: "Correction", mono: true, cell: (c) => c.id },
              {
                id: "inc",
                header: "From incident",
                mono: true,
                cell: (c) => (
                  <Link className="text-accent underline" to={`/incidents/${c.incident_id}#cause`}>
                    {c.incident_id}
                  </Link>
                ),
              },
              { id: "kind", header: "Review", cell: (c) => c.kind },
              { id: "who", header: "By", cell: (c) => `${c.actor} (${c.role})` },
              { id: "why", header: "Rationale", cell: (c) => c.rationale },
              { id: "rule", header: "Rule", mono: true, cell: (c) => ruleText(c) },
              { id: "used", header: "Applied", numeric: true, cell: (c) => c.applied.length },
            ]}
          />
        )}
      </Panel>
    </div>
  );
}

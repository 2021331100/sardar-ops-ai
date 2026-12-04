// Owner: Ebratul. Verify & close tab (R6, R12): cause removed and symptom resolved are separate checks;
// closure needs a recorded recovery and a human. Escalations show the evidence bundle handed over.
import { useMemo, useState, type ReactNode } from "react";
import { History, PackageOpen, ShieldCheck, Timer } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import {
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  DiffValue,
  Empty,
  KeyValue,
  Mono,
  Panel,
  Skeleton,
  Stat,
  StatusBadge,
  Table,
  Timestamp,
  type Column,
  cx,
} from "../../ui";
import {
  HUMAN_ROLES,
  errorInfo,
  int,
  pct,
  useHistory,
  useIncident,
  useVerifications,
  useWrite,
  type HistoryEvent,
  type VerificationRecord,
  type VerifyWindow,
} from "./api";
import { ErrorBanner } from "./parts";

export default function VerifyTab({ incidentId }: { incidentId: string }) {
  const { role } = useRole();
  const incident = useIncident(incidentId);
  const records = useVerifications(incidentId);
  const history = useHistory(incidentId);
  const [closing, setClosing] = useState(false);

  const verify = useWrite(() => api.post(`/incidents/${incidentId}/verification`), incidentId);
  const close = useWrite(
    (note: string) => api.post(`/incidents/${incidentId}/closure`, { recovery_note: note }),
    incidentId,
  );

  const events = history.data ?? [];
  const lastOf = (type: string): HistoryEvent | undefined => [...events].reverse().find((e) => e.type === type);
  const escalation = useMemo(() => lastOf("incident_escalated"), [events]); // eslint-disable-line react-hooks/exhaustive-deps
  const resolved = useMemo(() => lastOf("incident_resolved"), [events]); // eslint-disable-line react-hooks/exhaustive-deps

  if (incident.isLoading || records.isLoading) return <Skeleton variant="rows" count={5} label="Loading verification" />;
  if (incident.error || records.error) {
    return <ErrorBanner title="Could not load verification" error={incident.error ?? records.error} />;
  }

  const inc = incident.data!;
  const list = records.data ?? [];
  const latest = list[list.length - 1];
  const recovered = inc.verification?.recovered === true;
  const human = HUMAN_ROLES.includes(role);

  const verifyBlock =
    inc.status !== "VERIFYING"
      ? `Verification runs after a step is applied (incident is ${inc.status})`
      : recovered
        ? "Recovery is already verified"
        : undefined;
  const closeBlock = !human
    ? "Closure is a human decision"
    : inc.status === "RESOLVED"
      ? "Incident is already resolved"
      : !inc.verification
        ? "Close needs a recorded verification"
        : !recovered
          ? "The last verification did not show recovery"
          : undefined;

  return (
    <div className="flex flex-col gap-4">
      {inc.status === "RESOLVED" && (
        <Banner tone="info" title="Resolved after verified recovery">
          {resolved?.payload?.recovery_note ?? "Closed."} Closed by {resolved?.actor ?? "a human"}
          {resolved?.ts && (
            <>
              {" "}
              at <Timestamp value={resolved.ts} />
            </>
          )}
          {typeof resolved?.payload?.budget_consumed === "number" && (
            <> · {budgetSpent(resolved.payload.budget_consumed, inc.sli?.budget_total)}</>
          )}
        </Banner>
      )}
      <ErrorBanner title="Verification not run" error={verify.error} />

      <Panel
        color="leaf"
        icon={ShieldCheck}
        tone={inc.verification ? (recovered ? "ok" : "sev1") : undefined}
        title="Verification"
        description="Cause removed and symptom resolved are checked separately"
        actions={
          <>
            <StatusBadge status={inc.status} />
            <Button
              onClick={() => verify.mutate()}
              loading={verify.isPending}
              disabledReason={verifyBlock}
              hint="Checks the changed field is restored and the error rate stays inside the SLO for the hold windows."
            >
              Run verification
            </Button>
            <Button
              variant="primary"
              onClick={() => setClosing(true)}
              disabledReason={closeBlock}
              hint="Marks the incident resolved. Needs a recovered verification and a recovery note."
            >
              Close incident
            </Button>
          </>
        }
      >
        {latest ? (
          <LatestVerification record={latest} />
        ) : (
          <Empty
            title="Not verified yet"
            hint="After a step is applied, verification checks that the changed field is restored and the error rate stays inside the SLO for the hold windows."
          />
        )}
      </Panel>

      {latest && latest.windows.length > 0 && (
        <Panel color="teal" icon={Timer} title="Hold windows" description="Post-remediation telemetry, newest verification" flush>
          <Table label="Hold windows" rows={latest.windows} rowKey={(w) => String(w.index)} columns={windowColumns(latest)} />
        </Panel>
      )}

      {list.length > 0 && (
        <Panel color="slate" icon={History} title="Verification history" description={`${list.length} recorded`} flush>
          <Table
            label="Verification history"
            rows={[...list].reverse()}
            rowKey={(r) => `${r.at}-${r.plan_id}`}
            columns={historyColumns}
          />
        </Panel>
      )}

      {escalation && <EvidenceBundle event={escalation} incidentId={incidentId} />}

      <ConfirmDialog
        open={closing}
        onCancel={() => {
          setClosing(false);
          close.reset();
        }}
        title={`Close ${incidentId}`}
        description="Closing records the recovery note with the verification it rests on."
        confirmLabel="Close incident"
        reasonLabel="Recovery note"
        reasonPlaceholder="What recovered and how you know"
        error={errorInfo(close.error)?.message}
        loading={close.isPending}
        onConfirm={async (note) => {
          await close.mutateAsync(note);
          setClosing(false);
        }}
      >
        {inc.verification && (
          <KeyValue
            items={[
              { label: "Verification", value: inc.verification.note },
              { label: "SLI", value: <DiffValue before={pct(inc.verification.sli_before)} after={pct(inc.verification.sli_after)} /> },
            ]}
          />
        )}
      </ConfirmDialog>
    </div>
  );
}

function Check({ label, ok, children }: { label: string; ok: boolean; children: ReactNode }) {
  return (
    <div className={cx("flex min-w-0 flex-col gap-1.5 rounded-md border border-l-4 px-4 py-3", ok ? "border-ok-border border-l-ok bg-ok-soft" : "border-sev1-border border-l-sev1 bg-sev1-soft")}>
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium text-text">{label}</span>
        <Badge tone={ok ? "ok" : "sev1"}>{ok ? "Yes" : "No"}</Badge>
      </div>
      <div className="min-w-0 break-words text-text-2">{children}</div>
    </div>
  );
}

function LatestVerification({ record }: { record: VerificationRecord }) {
  const v = record.verification;
  const causeNote = v.note.split("; error rate")[0].replace(/^(recovered|not recovered|cause removed, symptom persists): /, "");
  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center gap-2">
        <Badge tone={v.recovered ? "ok" : "sev1"} variant="solid">
          {v.recovered ? "Recovered" : "Not recovered"}
        </Badge>
        <span className="text-text-2">
          <Timestamp value={record.at} /> by {record.actor} · plan <Mono>{record.plan_id}</Mono>
        </span>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        <Check label="Cause removed" ok={v.cause_removed}>
          {causeNote}
        </Check>
        <Check label="Symptom resolved" ok={v.symptom_resolved}>
          Error rate {pct(record.error_rate)} over {record.windows.length} windows; limit {pct(record.threshold)} (
          {record.burn.toFixed(1)}x burn)
        </Check>
      </div>
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <Stat label="SLI before → after" value={<DiffValue before={pct(v.sli_before)} after={pct(v.sli_after)} />} />
        <Stat label="Held" value={v.hold_seconds} unit="s" hint={`${record.windows.length} windows`} />
        <Stat label="Burn rate after" value={record.burn.toFixed(1)} unit="x" deltaTone={v.symptom_resolved ? "good" : "bad"} />
      </div>
      {!v.recovered && <span className="text-text-2">{v.note}</span>}
    </div>
  );
}

function windowColumns(record: VerificationRecord): Column<VerifyWindow>[] {
  return [
    { id: "i", header: "Window", numeric: true, width: 72, cell: (w) => <Mono>{w.index}</Mono> },
    {
      id: "span",
      header: "Time",
      cell: (w) => (
        <span>
          <Timestamp value={w.start} format="time" /> – <Timestamp value={w.end} format="time" />
        </span>
      ),
    },
    { id: "mode", header: "Telemetry", cell: (w) => <Mono>{w.mode}</Mono> },
    { id: "before", header: "Error rate before", numeric: true, cell: (w) => pct(w.error_rate_before) },
    {
      id: "after",
      header: "Error rate after",
      numeric: true,
      cell: (w) => (
        <span className={w.error_rate_after <= record.threshold ? "text-text" : "text-sev1"}>{pct(w.error_rate_after)}</span>
      ),
    },
    { id: "s", header: "Seconds", numeric: true, cell: (w) => w.seconds },
    { id: "why", header: "Reason", cell: (w) => <span className="text-text-2">{w.reason}</span> },
  ];
}

const historyColumns: Column<VerificationRecord>[] = [
  { id: "at", header: "Recorded", cell: (r) => <Timestamp value={r.at} />, sortValue: (r) => r.at },
  {
    id: "result",
    header: "Result",
    cell: (r) => (
      <Badge tone={r.verification.recovered ? "ok" : "sev1"}>{r.verification.recovered ? "Recovered" : "Failed"}</Badge>
    ),
  },
  { id: "cause", header: "Cause removed", cell: (r) => (r.verification.cause_removed ? "Yes" : "No") },
  { id: "symptom", header: "Symptom resolved", cell: (r) => (r.verification.symptom_resolved ? "Yes" : "No") },
  { id: "sli", header: "SLI after", numeric: true, cell: (r) => pct(r.verification.sli_after) },
  { id: "plan", header: "Plan", cell: (r) => <Mono>{r.plan_id}</Mono> },
];

interface BundleAction {
  key: string;
  action_id: string;
  state: string;
  result: { outcome?: string; message?: string; kind?: string } | null;
}

function EvidenceBundle({ event, incidentId }: { event: HistoryEvent; incidentId: string }) {
  const b = event.payload?.evidence_bundle ?? {};
  const guard = event.payload?.guard;
  const actions: BundleAction[] = b.actions ?? [];
  const cause = b.attribution?.cause;
  return (
    <Panel tone="sev1" icon={PackageOpen} title="Escalation evidence bundle" description={<Timestamp value={event.ts} />}>
      <div className="flex flex-col gap-3">
        <KeyValue
          items={[
            { label: "Reason", value: event.payload?.reason },
            {
              label: "Stopped by",
              value: guard ? (
                <span>
                  <Mono>{guard.guard}</Mono> {guard.detail?.error && <Mono muted>{String(guard.detail.error)}</Mono>} {guard.reason}
                </span>
              ) : null,
            },
            {
              label: "Attributed cause",
              value: cause ? (
                <span>
                  <Mono>{cause.object_ref}</Mono> <Mono muted>{cause.field}</Mono>{" "}
                  <DiffValue before={String(cause.previous ?? "")} after={String(cause.current ?? "")} />
                </span>
              ) : (
                b.attribution?.verdict ?? null
              ),
            },
            { label: "Plans", value: (b.plans ?? []).join(", "), mono: true },
            { label: "Verifications", value: String((b.verifications ?? []).length) },
            {
              label: "Trail",
              value: (
                <span className="flex gap-3">
                  <Link className="text-accent underline-offset-2 hover:underline" to={`/incidents/${incidentId}#agent`}>
                    Agent trajectory
                  </Link>
                  <Link className="text-accent underline-offset-2 hover:underline" to={`/incidents/${incidentId}#history`}>
                    History
                  </Link>
                </span>
              ),
            },
          ]}
        />
        {actions.length > 0 && (
          <Table
            label="Steps attempted"
            rows={actions}
            rowKey={(a) => a.key}
            columns={[
              { id: "action", header: "Action", cell: (a) => <Mono>{a.action_id}</Mono> },
              { id: "kind", header: "Step", cell: (a) => <Mono>{a.result?.kind ?? ""}</Mono> },
              { id: "outcome", header: "Outcome", cell: (a) => a.result?.outcome ?? a.state },
              { id: "msg", header: "Result", cell: (a) => <span className="text-text-2">{a.result?.message}</span> },
              { id: "key", header: "Idempotency key", cell: (a) => <Mono muted>{a.key}</Mono> },
            ]}
          />
        )}
      </div>
    </Panel>
  );
}

/** budget_consumed is a count of bad requests: "4,260 bad requests charged to the error budget (1.6% of 259,200)". */
function budgetSpent(consumed: number, total?: number): string {
  const share = total ? ` (${pct(consumed / total, 1)} of ${int(total)})` : "";
  return `${int(consumed)} bad requests charged to the error budget${share}`;
}

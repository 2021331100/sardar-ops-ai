// Owner: Ebratul. Plan & actions tab: the recovery ladder, the safety chain per step, approvals,
// dry run and idempotent execute (R4, R5, R15). The server decides; this tab shows why.
import { useMemo, useState } from "react";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import {
  ApprovalBadge,
  AutonomyBadge,
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  DiffValue,
  Dialog,
  Empty,
  Field,
  KeyValue,
  Mono,
  Panel,
  SafetyBadge,
  Select,
  Skeleton,
  StatusBadge,
  Table,
  Textarea,
  Timestamp,
  type Column,
} from "../../ui";
import {
  errorInfo,
  newIdempotencyKey,
  overallVerdict,
  useControls,
  useHistory,
  useIncident,
  usePlans,
  useWrite,
  verdictLabel,
  verdictTone,
  type ActionOutcome,
  type ErrorInfo,
  type Plan,
  type PlanAction,
  type ProposeResult,
} from "./api";
import { ActionArgs, ErrorBanner, GuardChain } from "./parts";

const PROPOSABLE = ["ATTRIBUTED", "PLANNING"];
const EXECUTABLE = ["PLANNING", "AWAITING_APPROVAL", "EXECUTING"];
type Decision = "approve" | "reject" | "escalate";

interface LastRun {
  action: PlanAction;
  key: string;
  dryRun: boolean;
  out: ActionOutcome;
}

export default function PlanTab({ incidentId }: { incidentId: string }) {
  const { role } = useRole();
  const incident = useIncident(incidentId);
  const plans = usePlans(incidentId);
  const controls = useControls();
  const history = useHistory(incidentId);

  const [planId, setPlanId] = useState<string | null>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [last, setLast] = useState<LastRun | null>(null);
  const [refusal, setRefusal] = useState<ErrorInfo | null>(null);
  const [deciding, setDeciding] = useState<{ action: PlanAction; decision: Decision } | null>(null);
  const [editing, setEditing] = useState<PlanAction | null>(null);
  const [resuming, setResuming] = useState(false);

  const all = plans.data ?? [];
  const plan: Plan | undefined = all.find((p) => p.id === planId) ?? all[all.length - 1];
  const status = incident.data?.status ?? "";
  const approvers = controls.data?.roles.approvers ?? ["platform", "sre"];
  const canApprove = approvers.includes(role);
  const isLatest = plan !== undefined && plan.id === all[all.length - 1]?.id;

  const escalation = useMemo(
    () => [...(history.data ?? [])].reverse().find((e) => e.type === "incident_escalated"),
    [history.data],
  );

  const propose = useWrite(
    () => api.post<ProposeResult>(`/incidents/${incidentId}/plans`, { created_by: "operator" }),
    incidentId,
  );
  const decide = useWrite(
    (v: { action: PlanAction; decision: Decision; rationale: string }) =>
      api.post(`/incidents/${incidentId}/approvals`, {
        action_id: v.action.id,
        decision: v.decision,
        rationale: v.rationale,
      }),
    incidentId,
  );
  const execute = useWrite(
    (v: { action: PlanAction; key: string; dryRun: boolean }) =>
      api.post<ActionOutcome>(`/incidents/${incidentId}/actions`, {
        plan_id: v.action.plan_id,
        action_id: v.action.id,
        idempotency_key: v.key,
        dry_run: v.dryRun,
      }),
    incidentId,
  );
  const resume = useWrite(
    (reason: string) => api.post(`/incidents/${incidentId}/resume`, { reason }),
    incidentId,
  );

  const keyFor = (a: PlanAction) => keys[a.id] ?? newIdempotencyKey(a.id);

  const run = async (action: PlanAction, dryRun: boolean) => {
    const key = keyFor(action);
    if (!dryRun) setKeys((k) => ({ ...k, [action.id]: key })); // a retry reuses the key
    setRefusal(null);
    try {
      const out = await execute.mutateAsync({ action, key, dryRun });
      setLast({ action, key, dryRun, out });
    } catch (e) {
      setLast(null);
      setRefusal(errorInfo(e));
    }
  };

  if (incident.isLoading || plans.isLoading) return <Skeleton variant="rows" count={6} label="Loading the plan" />;
  if (incident.error || plans.error) return <ErrorBanner title="Could not load the plan" error={incident.error ?? plans.error} />;

  const proposeBlocked = PROPOSABLE.includes(status)
    ? undefined
    : `A plan is made once the cause is attributed (incident is ${status})`;
  const proposeButton = (
    <Button
      variant={plan ? "secondary" : "primary"}
      onClick={() => {
        setRefusal(null);
        propose.mutate();
      }}
      loading={propose.isPending}
      disabledReason={proposeBlocked}
    >
      {plan ? "Propose new plan" : "Propose plan"}
    </Button>
  );

  return (
    <div className="flex flex-col gap-4">
      {status === "ESCALATED" && (
        <Banner
          tone="danger"
          title="Escalated to a human"
          action={
            <Button onClick={() => setResuming(true)} disabledReason={roleBlock(role, "Resume")}>
              Resume planning
            </Button>
          }
        >
          {escalation?.payload?.reason ?? "The agent stopped and handed this incident over."}
          {escalation?.payload?.guard?.guard && (
            <>
              {" "}
              Guard: <Mono>{escalation.payload.guard.guard}</Mono>
              {escalation.payload.guard.detail?.error && <> ({String(escalation.payload.guard.detail.error)})</>}
            </>
          )}
        </Banner>
      )}
      {controls.data?.kill_switch && (
        <Banner tone="warning" title="Kill switch is on">
          Every step is held at L0 until a platform engineer or SRE turns it off on the Controls page.
        </Banner>
      )}
      <ErrorBanner title="Plan not proposed" error={propose.error} />
      {propose.data && !propose.isPending && (
        <Banner tone={propose.data.next === "escalated" ? "danger" : "info"} title={nextTitle(propose.data.next)}>
          {propose.data.reason}
        </Banner>
      )}

      {!plan ? (
        <Panel title="Recovery plan">
          <Empty
            title="No plan yet"
            hint={
              proposeBlocked
                ? "The pipeline proposes a plan after attribution; you can also propose one here."
                : "Build the least invasive ladder for the attributed cause and run every step through the safety chain."
            }
            action={proposeButton}
          />
        </Panel>
      ) : (
        <>
          <Panel
            title="Recovery plan"
            description="Least to most invasive. Every step passes the safety chain before it runs."
            actions={
              <>
                {all.length > 1 && (
                  <Select
                    aria-label="Plan version"
                    className="w-56"
                    value={plan.id}
                    onChange={(e) => setPlanId(e.target.value)}
                    options={[...all].reverse().map((p) => ({
                      value: p.id,
                      label: `${p.id}${p.edited_from ? ` (edit of ${p.edited_from})` : ""}`,
                    }))}
                  />
                )}
                {proposeButton}
              </>
            }
          >
            <KeyValue
              items={[
                { label: "Plan", value: plan.id, mono: true, hint: isLatest ? "latest" : "older version" },
                { label: "Incident status", value: <StatusBadge status={status} /> },
                { label: "Incident autonomy", value: <AutonomyBadge level={incident.data?.autonomy ?? "L1"} /> },
                { label: "Proposed by", value: plan.created_by },
                { label: "Edited from", value: plan.edited_from, mono: true },
                { label: "Created", value: <Timestamp value={plan.created_at} /> },
              ]}
            />
          </Panel>

          <ErrorBanner
            title={refusal ? `Refused: ${refusal.code}` : ""}
            info={refusal}
            hint="Nothing changed. The refusal is recorded in the incident history."
          />
          {last && <OutcomeBanner last={last} />}

          <Panel title="Steps" description={`${plan.actions.length} steps`} flush>
            <Table
              label="Plan steps"
              rows={plan.actions}
              rowKey={(a) => a.id}
              defaultExpanded={plan.primary_action_id ? [plan.primary_action_id] : []}
              columns={stepColumns({
                plan,
                status,
                role,
                canApprove,
                approvers,
                isLatest,
                busy: execute.isPending,
                onDecide: (action, decision) => setDeciding({ action, decision }),
                onRun: run,
                onEdit: setEditing,
                keyOf: (a) => keys[a.id],
              })}
              renderExpanded={(a) => <StepDetail action={a} />}
              empty="This plan has no steps."
            />
          </Panel>

          <LadderNotes plan={plan} />
        </>
      )}

      <ConfirmDialog
        open={deciding !== null}
        onCancel={() => {
          setDeciding(null);
          decide.reset();
        }}
        title={deciding ? `${decisionVerb[deciding.decision]} ${deciding.action.kind} on ${deciding.action.target}` : ""}
        description="An approval covers this step with exactly these arguments. Changed arguments need a new approval."
        confirmLabel={deciding ? decisionVerb[deciding.decision] : ""}
        tone={deciding?.decision === "approve" ? "primary" : "danger"}
        reasonLabel="Rationale"
        error={errorInfo(decide.error)?.message}
        loading={decide.isPending}
        onConfirm={async (rationale) => {
          if (!deciding) return;
          await decide.mutateAsync({ ...deciding, rationale });
          setDeciding(null);
        }}
      >
        {deciding && <ActionArgs action={deciding.action} />}
      </ConfirmDialog>

      <ConfirmDialog
        open={resuming}
        onCancel={() => {
          setResuming(false);
          resume.reset();
        }}
        title="Resume planning"
        description="The incident goes back to PLANNING. The escalation reason stays in the history."
        confirmLabel="Resume"
        error={errorInfo(resume.error)?.message}
        loading={resume.isPending}
        onConfirm={async (reason) => {
          await resume.mutateAsync(reason);
          setResuming(false);
        }}
      />

      {editing && plan && (
        <EditStepDialog plan={plan} action={editing} incidentId={incidentId} onClose={() => setEditing(null)} />
      )}
    </div>
  );
}

const decisionVerb: Record<Decision, string> = { approve: "Approve", reject: "Reject", escalate: "Escalate" };

function nextTitle(next: ProposeResult["next"]): string {
  if (next === "executing") return "Plan proposed: the first step is allowed by every guard and runs now";
  if (next === "awaiting_approval") return "Plan proposed: the first step waits for approval";
  return "Plan proposed: the first step cannot run, incident escalated";
}

function roleBlock(role: string, what: string): string | undefined {
  return ["sre", "platform", "service_owner", "manager"].includes(role) ? undefined : `${what} is a human decision`;
}

interface ColumnArgs {
  plan: Plan;
  status: string;
  role: string;
  canApprove: boolean;
  approvers: string[];
  isLatest: boolean;
  busy: boolean;
  onDecide: (a: PlanAction, d: Decision) => void;
  onRun: (a: PlanAction, dryRun: boolean) => void;
  onEdit: (a: PlanAction) => void;
  keyOf: (a: PlanAction) => string | undefined;
}

function stepColumns(c: ColumnArgs): Column<PlanAction>[] {
  const executeBlock = (a: PlanAction): string | undefined => {
    if (!c.isLatest) return "This is an older plan version";
    if (a.kind === "escalate" || a.kind === "ask_operator") {
      return ["RESOLVED"].includes(c.status) ? "Incident is resolved" : undefined;
    }
    if (!EXECUTABLE.includes(c.status)) return `Steps run in planning, approval or executing (incident is ${c.status})`;
    return undefined;
  };
  const approveBlock = c.canApprove ? undefined : `Approval needs role ${c.approvers.join(" or ")}`;
  return [
    { id: "level", header: "Rung", numeric: true, width: 56, cell: (a) => <Mono>{a.ladder_level}</Mono>, sortValue: (a) => a.ladder_level },
    {
      id: "step",
      header: "Step",
      cell: (a) => (
        <div className="flex min-w-0 flex-col">
          <span className="flex items-center gap-1.5">
            <Mono>{a.kind}</Mono>
            {a.id === c.plan.primary_action_id && <Badge tone="accent">Primary</Badge>}
          </span>
          <Mono muted>{a.target}</Mono>
        </div>
      ),
    },
    {
      id: "safety",
      header: "Safety",
      cell: (a) => <SafetyBadge idempotencyClass={a.idempotency_class} reversible={a.reversible} note={a.reversibility_note} />,
    },
    { id: "blast", header: "Blast radius", cell: (a) => <Mono>{a.blast_radius}</Mono> },
    { id: "autonomy", header: "Needs", cell: (a) => <AutonomyBadge level={a.required_autonomy} /> },
    {
      id: "gate",
      header: "Safety chain",
      cell: (a) => {
        const v = overallVerdict(a.gate);
        if (!v) return <span className="text-text-3">Not run</span>;
        const blocking = a.gate.find((d) => d.verdict === v && v !== "allow");
        return (
          <Badge tone={verdictTone[v]} title={blocking ? `${blocking.guard}: ${blocking.reason}` : "Every guard allows"}>
            {verdictLabel[v]}
            {blocking && <span className="font-mono font-normal">{blocking.guard}</span>}
          </Badge>
        );
      },
    },
    { id: "approval", header: "Approval", cell: (a) => <ApprovalBadge state={a.approval_state} /> },
    {
      id: "do",
      header: "",
      align: "right",
      cell: (a) => {
        const block = executeBlock(a);
        const pending = a.approval_state === "pending";
        const key = c.keyOf(a);
        return (
          <div className="flex justify-end gap-1.5">
            {pending && (
              <>
                <Button size="sm" variant="primary" disabledReason={approveBlock} onClick={() => c.onDecide(a, "approve")}>
                  Approve
                </Button>
                <Button size="sm" disabledReason={approveBlock} onClick={() => c.onDecide(a, "reject")}>
                  Reject
                </Button>
              </>
            )}
            {a.kind !== "escalate" && a.kind !== "ask_operator" && (
              <>
                <Button size="sm" variant="ghost" disabledReason={c.isLatest ? roleBlock(c.role, "Editing a plan") : "This is an older plan version"} onClick={() => c.onEdit(a)}>
                  Edit
                </Button>
                <Button size="sm" variant="ghost" disabledReason={block} loading={c.busy} onClick={() => c.onRun(a, true)}>
                  Dry run
                </Button>
              </>
            )}
            <Button
              size="sm"
              variant={a.kind === "escalate" ? "danger" : "secondary"}
              disabledReason={block}
              loading={c.busy}
              onClick={() => c.onRun(a, false)}
            >
              {a.kind === "escalate" ? "Escalate" : key ? "Execute again" : "Execute"}
            </Button>
          </div>
        );
      },
    },
  ];
}

function StepDetail({ action }: { action: PlanAction }) {
  return (
    <div className="grid gap-4 py-1 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="min-w-0">
        <div className="mb-1.5 font-medium text-text">Safety chain, in order</div>
        <GuardChain gate={action.gate} />
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <div className="mb-1.5 font-medium text-text">Change</div>
          <ActionArgs action={action} />
        </div>
        <KeyValue
          items={[
            { label: "Reversibility", value: action.reversibility_note },
            { label: "Undo", value: action.undo ? <Mono>{String(action.undo.kind ?? "")}</Mono> : "None" },
            { label: "Action", value: action.id, mono: true },
            ...(action.approval && action.approval.state !== "pending"
              ? [{ label: "Decided by", value: `${action.approval.approver} (${action.approval.role}): ${action.approval.rationale}` }]
              : []),
          ]}
        />
      </div>
    </div>
  );
}

function OutcomeBanner({ last }: { last: LastRun }) {
  const { out, action, key } = last;
  const doc = out.result ?? out.original;
  const keyLine = (
    <>
      Idempotency key <Mono>{key}</Mono>
    </>
  );
  if (out.outcome === "replayed") {
    return (
      <Banner tone="info" title="Replayed, no additional effect">
        {keyLine} was already used for this step; the original result is returned
        {out.original_event_id && (
          <>
            {" "}
            (event <Mono>{out.original_event_id}</Mono>)
          </>
        )}
        . {doc?.message}
      </Banner>
    );
  }
  if (out.outcome === "dry_run") {
    const v = out.gate?.verdict;
    return (
      <Banner tone={v === "allow" ? "info" : "warning"} title={`Dry run of ${action.kind}: ${v ? verdictLabel[v] : "no verdict"}`}>
        {out.gate?.message || doc?.message || "Nothing was written."} Nothing was written.
      </Banner>
    );
  }
  if (out.outcome === "failed") {
    return (
      <Banner tone="danger" title={`${action.kind} failed; incident escalated`}>
        {doc?.message}
      </Banner>
    );
  }
  return (
    <Banner tone="info" title={`${action.kind} applied on ${action.target}; verifying recovery`}>
      {doc?.message}. {keyLine}. A repeat with the same key is a replay.
    </Banner>
  );
}

function LadderNotes({ plan }: { plan: Plan }) {
  const { skipped, excluded } = plan.ladder ?? { skipped: [], excluded: [] };
  if (!skipped?.length && !excluded?.length) return null;
  return (
    <Panel title="Not in this plan" description="Rungs the ladder left out, and why">
      <ul className="flex flex-col gap-1">
        {skipped.map((s) => (
          <li key={`s-${s.kind}`} className="flex gap-2">
            <Mono>{s.kind}</Mono>
            <span className="text-text-2">{s.reason}</span>
          </li>
        ))}
        {excluded.map((x, i) => (
          <li key={`x-${i}`} className="flex gap-2">
            <Mono>{x.kinds.join(", ")}</Mono>
            <span className="text-text-2">{x.reason}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}

function EditStepDialog({
  plan,
  action,
  incidentId,
  onClose,
}: {
  plan: Plan;
  action: PlanAction;
  incidentId: string;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<"args" | "remove">("args");
  const [text, setText] = useState(() => JSON.stringify(action.args, null, 2));
  const [rationale, setRationale] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const edit = useWrite(
    (body: { actions: { action_id: string; args?: Record<string, unknown>; remove?: boolean }[]; rationale: string }) =>
      api.put<ProposeResult>(`/plans/${plan.id}`, body),
    incidentId,
  );

  const submit = async () => {
    let args: Record<string, unknown> | undefined;
    if (mode === "args") {
      try {
        args = JSON.parse(text);
      } catch (e) {
        setParseError(`Arguments are not valid JSON: ${(e as Error).message}`);
        return;
      }
    }
    setParseError(null);
    await edit.mutateAsync({
      actions: [{ action_id: action.id, ...(mode === "remove" ? { remove: true } : { args }) }],
      rationale: rationale.trim(),
    });
    onClose();
  };

  return (
    <Dialog
      open
      onClose={onClose}
      size="lg"
      title={`Edit ${action.kind} in ${plan.id}`}
      description="An edit makes a new plan version and is recorded as a correction. The new steps go through the safety chain again."
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button
            variant="primary"
            loading={edit.isPending}
            disabledReason={rationale.trim().length < 3 ? "Say why the plan changes" : undefined}
            onClick={() => submit().catch(() => undefined)}
          >
            Save as new plan
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        <Field label="Change">
          <Select
            value={mode}
            onChange={(e) => setMode(e.target.value as "args" | "remove")}
            options={[
              { value: "args", label: "Change the arguments" },
              { value: "remove", label: "Remove this step" },
            ]}
          />
        </Field>
        {mode === "args" && (
          <Field label="Arguments (JSON)" error={parseError ?? undefined}>
            <Textarea mono rows={10} value={text} onChange={(e) => setText(e.target.value)} />
          </Field>
        )}
        <Field label="Rationale" hint="Recorded with the correction">
          <Textarea rows={2} value={rationale} onChange={(e) => setRationale(e.target.value)} />
        </Field>
        <ErrorBanner title="Edit refused" error={edit.error} />
        <DiffPreview before={action.args} after={mode === "remove" ? null : text} />
      </div>
    </Dialog>
  );
}

function DiffPreview({ before, after }: { before: Record<string, unknown>; after: string | null }) {
  if (after === null) return <span className="text-text-2">The step is dropped from the new plan.</span>;
  let parsed: Record<string, unknown>;
  try {
    parsed = JSON.parse(after);
  } catch {
    return null;
  }
  const changed = Object.keys({ ...before, ...parsed }).filter(
    (k) => JSON.stringify(before[k]) !== JSON.stringify(parsed[k]),
  );
  if (!changed.length) return <span className="text-text-3">No argument changed yet.</span>;
  return (
    <ul className="flex flex-col gap-1">
      {changed.map((k) => (
        <li key={k} className="flex gap-2">
          <Mono>{k}</Mono>
          <DiffValue before={fmt(before[k])} after={fmt(parsed[k])} />
        </li>
      ))}
    </ul>
  );
}

const fmt = (v: unknown) => (v === undefined ? "" : typeof v === "string" ? v : JSON.stringify(v));


// Owner: Ebratul. Plan & actions tab: the recovery ladder, the safety chain per step, approvals,
// dry run and idempotent execute (R4, R5, R15), and the Git-first saga (R11). The server decides;
// this tab shows why.
import { useMemo, useState, type ReactNode } from "react";
import { ListOrdered, ListX, Route } from "lucide-react";
import { api } from "../../api/client";
import { useRole } from "../../app/role";
import {
  ActionKindBadge,
  ApprovalBadge,
  AutonomyBadge,
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  Dialog,
  DiffValue,
  Empty,
  Field,
  GuardBadge,
  KeyValue,
  Keyword,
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
  useSagas,
  useWrite,
  verdictLabel,
  verdictTone,
  type ActionOutcome,
  type ErrorInfo,
  type HistoryEvent,
  type Plan,
  type PlanAction,
  type ProposeResult,
  type Saga,
  type StopResult,
} from "./api";
import { ActionArgs, ErrorBanner, GuardChain } from "./parts";
import { DiffBlock, SagaPanel, SagaStatusBadge } from "./SagaPanel";
import { STOPPABLE, StopDialog, StopResultBanner, StuckBanner, stepsInEffect, useStuck } from "./StopControls";

const PROPOSABLE = ["ATTRIBUTED", "PLANNING"];
const EXECUTABLE = ["PLANNING", "AWAITING_APPROVAL", "EXECUTING"];
type Decision = "approve" | "reject" | "escalate";

/** What an event says happened to one step, for the step's "Last change" column. */
const STEP_EVENT: Record<string, string> = {
  approval_requested: "Approval asked",
  approval_granted: "Approved",
  approval_rejected: "Approval rejected",
  approval_timed_out: "Approval timed out",
  action_refused: "Refused",
  action_executed: "Executed",
  action_failed: "Failed",
  action_replayed: "Replayed",
  saga_step: "Revert PR",
  saga_compensated: "Compensated",
};

const stepEventLabel = (e: HistoryEvent) => {
  if (e.type === "saga_step" && e.payload.step) return `Revert PR: ${String(e.payload.step).replace(/_/g, " ")}`;
  if (e.type === "saga_compensated") {
    if (!e.payload.direct) return "Revert PR compensated";
    const ok = (e.payload.compensations ?? []).every((c: { ok: boolean }) => c.ok);
    return ok ? "Rolled back" : "Roll back failed";
  }
  return STEP_EVENT[e.type];
};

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
  const sagas = useSagas(incidentId);

  const [planId, setPlanId] = useState<string | null>(null);
  const [keys, setKeys] = useState<Record<string, string>>({});
  const [last, setLast] = useState<LastRun | null>(null);
  const [refusal, setRefusal] = useState<ErrorInfo | null>(null);
  const [deciding, setDeciding] = useState<{ action: PlanAction; decision: Decision } | null>(null);
  const [editing, setEditing] = useState<PlanAction | null>(null);
  const [resuming, setResuming] = useState<"plain" | "git" | null>(null);
  const [stopping, setStopping] = useState<"stop" | "roll_back" | null>(null);
  const [stopped, setStopped] = useState<StopResult | null>(null);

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

  // The newest event per step (action_id), from the incident history: the server's record, nothing derived here.
  const lastEvent = useMemo(() => {
    const out = new Map<string, HistoryEvent>();
    for (const e of history.data ?? []) {
      const id = e.payload?.action_id;
      if (typeof id === "string" && STEP_EVENT[e.type]) out.set(id, e);
    }
    return out;
  }, [history.data]);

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

  const sagaOf = (a: PlanAction): Saga | undefined =>
    [...(sagas.data ?? [])].reverse().find((sg) => sg.action_id === a.id);
  /**
   * One idempotency key per intended effect; a retry of the same effect reuses it. A revert PR has two
   * effects (open the PR, then merge it once approved), so each phase gets its own key.
   */
  const slot = (a: PlanAction) => {
    if (a.kind !== "open_revert_pr") return a.id;
    const sg = sagaOf(a);
    return `${a.id}:${!sg || sg.status === "compensated" ? `open-${sagas.data?.length ?? 0}` : "merge"}`;
  };
  const keyFor = (a: PlanAction) => keys[slot(a)] ?? newIdempotencyKey(a.id);

  const run = async (action: PlanAction, dryRun: boolean) => {
    const key = keyFor(action);
    const s = slot(action);
    if (!dryRun) setKeys((k) => ({ ...k, [s]: key })); // a retry reuses the key
    setRefusal(null);
    try {
      const out = await execute.mutateAsync({ action, key, dryRun });
      setLast({ action, key, dryRun, out });
    } catch (e) {
      setLast(null);
      setRefusal(errorInfo(e));
    }
  };

  const live = useMemo(() => stepsInEffect(history.data ?? [], sagas.data ?? []), [history.data, sagas.data]);
  const stuck = useStuck(status, history.data ?? [], controls.data?.limits);
  const stopBlock = roleBlock(role, "Stopping");

  const gitAction = plan?.actions.find((a) => a.kind === "open_revert_pr");
  const gitSaga = gitAction ? sagaOf(gitAction) : undefined;
  const gitPath = isLatest && gitAction && (!gitSaga || gitSaga.status === "compensated") ? gitAction : undefined;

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

  const waiting = plan?.actions.some((a) => a.approval_state === "pending" && overallVerdict(a.gate) !== "refuse") ?? false;

  return (
    <div className="flex flex-col gap-4">
      {waiting && !canApprove && (
        <Banner tone="warning" title={`You are acting as ${role}, which cannot approve`}>
          Approve and Reject need role {approvers.join(" or ")}. Switch "Acting as" at the top right.
        </Banner>
      )}
      {stopped && <StopResultBanner out={stopped} />}
      {stuck?.stuck && <StuckBanner stuck={stuck} status={status} onStop={() => setStopping("stop")} stopBlock={stopBlock} />}
      {status === "ESCALATED" && (
        <Banner
          tone="danger"
          title="Escalated to a human"
          action={
            <div className="flex gap-1.5">
              {live.length > 0 && (
                <Button variant="danger" onClick={() => setStopping("roll_back")} disabledReason={stopBlock}>
                  Roll back
                </Button>
              )}
              {gitPath && (
                <Button variant="primary" onClick={() => setResuming("git")} disabledReason={roleBlock(role, "Resume")}>
                  Resume through Git
                </Button>
              )}
              <Button onClick={() => setResuming("plain")} disabledReason={roleBlock(role, "Resume")}>
                Resume planning
              </Button>
            </div>
          }
        >
          {escalation?.payload?.reason ?? "The agent stopped and handed this incident over."}
          {escalation?.payload?.guard?.guard && (
            <>
              {" "}
              Guard: <GuardBadge guard={escalation.payload.guard.guard} />
              {escalation.payload.guard.detail?.error && <> ({String(escalation.payload.guard.detail.error)})</>}
            </>
          )}
          {live.length > 0 && (
            <span className="mt-1 block text-text-2">
              {live.length} executed step{live.length === 1 ? " is" : "s are"} still in effect ({live.join(", ")}). Roll
              back puts each one back to the value it found; resume keeps them.
            </span>
          )}
          {gitPath && (
            <span className="mt-1 block text-text-2">
              A Git path is in the plan: <ActionKindBadge kind="open_revert_pr" /> proposes the same field-level revert as a PR that the
              GitOps controller syncs after a named human merges it, so nothing fights the controller.
            </span>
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
        <Panel color="leaf" icon={Route} title="Recovery plan">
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
            color="leaf"
            icon={Route}
            title="Recovery plan"
            description="Least to most invasive. Every step passes the safety chain before it runs."
            actions={
              <>
                {all.length > 1 && (
                  <Select
                    aria-label="Plan version"
                    className="w-44 sm:w-56"
                    value={plan.id}
                    onChange={(e) => setPlanId(e.target.value)}
                    options={[...all].reverse().map((p) => ({
                      value: p.id,
                      label: `${p.id}${p.edited_from ? ` (edit of ${p.edited_from})` : ""}`,
                    }))}
                  />
                )}
                {STOPPABLE.includes(status) && (
                  <Button variant="danger" onClick={() => setStopping("stop")} disabledReason={stopBlock}>
                    Stop
                  </Button>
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

          {plan.ladder?.basis?.state === "cause_removed_symptom_persists" && (
            <Banner tone="warning" title="Cause removed, symptom persists">
              {String(plan.ladder.basis.state_note ?? "")}. The same revert is not offered again; a held load-shedding
              step lets the upstream drain instead of looping.
            </Banner>
          )}

          {plan.ladder?.basis?.state === "remediation_caused" && (
            <Banner tone="danger" title="The cause is a remediation that already ran">
              {String(plan.ladder.basis.state_note ?? "")} The plan hands the incident to a human with the evidence
              bundle.
            </Banner>
          )}

          <ErrorBanner
            title={refusal ? `Refused: ${refusal.code}` : ""}
            info={refusal}
            hint="Nothing changed. The refusal is recorded in the incident history."
          />
          {last && <OutcomeBanner last={last} />}

          {sagas.data && sagas.data.some((sg) => sg.plan_id === plan.id || isLatest) && (
            <SagaPanel sagas={sagas.data} action={gitAction} />
          )}

          <Panel color="sky" icon={ListOrdered} title="Steps" description={`${plan.actions.length} steps, least invasive first. Open a step to see each guard's verdict.`} flush>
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
                running: execute.isPending && !execute.variables?.dryRun ? execute.variables?.action.id : undefined,
                onDecide: (action, decision) => setDeciding({ action, decision }),
                onRun: run,
                keyOf: (a) => keys[slot(a)],
                sagaOf,
                lastEventOf: (a) => lastEvent.get(a.id),
              })}
              renderExpanded={(a) => (
                <StepDetail
                  action={a}
                  tools={
                    a.kind !== "escalate" && a.kind !== "ask_operator" ? (
                      <>
                        <Button
                          size="sm"
                          variant="ghost"
                          disabledReason={isLatest ? roleBlock(role, "Editing a plan") : "This is an older plan version"}
                          onClick={() => setEditing(a)}
                        >
                          Edit step
                        </Button>
                        <Button
                          size="sm"
                          disabledReason={isLatest ? undefined : "This is an older plan version"}
                          loading={execute.isPending}
                          onClick={() => run(a, true)}
                        >
                          {a.kind === "open_revert_pr" ? "Preview PR" : "Dry run"}
                        </Button>
                      </>
                    ) : null
                  }
                />
              )}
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
        open={resuming !== null}
        onCancel={() => {
          setResuming(null);
          resume.reset();
        }}
        title={resuming === "git" ? "Resume and open the revert PR" : "Resume planning"}
        description={
          resuming === "git"
            ? "The incident goes back to PLANNING and the open_revert_pr step runs: a branch, a PR and CI. Nothing reaches the cluster until a named human merges it."
            : "The incident goes back to PLANNING. The escalation reason stays in the history."
        }
        confirmLabel={resuming === "git" ? "Resume and open PR" : "Resume"}
        error={errorInfo(resume.error)?.message}
        loading={resume.isPending || execute.isPending}
        onConfirm={async (reason) => {
          await resume.mutateAsync(reason);
          const git = resuming === "git" ? gitPath : undefined;
          setResuming(null);
          if (git) await run(git, false);
        }}
      />

      <StopDialog
        incidentId={incidentId}
        open={stopping !== null}
        mode={stopping ?? "stop"}
        live={live}
        canRollBack={canApprove}
        approvers={approvers}
        killSwitch={controls.data?.kill_switch ?? false}
        onClose={() => setStopping(null)}
        onDone={(out) => {
          setStopping(null);
          setLast(null);
          setRefusal(null);
          setStopped(out);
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
  /** the step whose run is in flight: only its button spins, the others wait for it */
  running: string | undefined;
  onDecide: (a: PlanAction, d: Decision) => void;
  onRun: (a: PlanAction, dryRun: boolean) => void;
  keyOf: (a: PlanAction) => string | undefined;
  sagaOf: (a: PlanAction) => Saga | undefined;
  lastEventOf: (a: PlanAction) => HistoryEvent | undefined;
}

/** The execute button's words for a step, given its saga (a revert PR is opened, then merged). */
function executeLabel(a: PlanAction, saga: Saga | undefined, key: string | undefined, running: boolean): string {
  if (running && a.kind === "open_revert_pr") {
    // opening builds the branch and runs CI, a few seconds: say so instead of "again"
    return !saga || saga.status === "compensated" ? "Opening PR" : "Merging";
  }
  if (a.kind === "escalate") return "Escalate";
  if (a.kind === "ask_operator") return "Ask operator";
  if (a.kind === "open_revert_pr") {
    if (!saga || saga.status === "compensated") return key ? "Open PR again" : "Open PR";
    if (saga.status === "waiting_approval") return key ? "Merge again" : "Merge";
    return "Run again";
  }
  return key ? "Execute again" : "Execute";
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
    {
      id: "level",
      header: "Rung",
      numeric: true,
      width: 52,
      cell: (a) => <Mono>{a.ladder_level}</Mono>,
      sortValue: (a) => a.ladder_level,
    },
    {
      id: "step",
      header: "Step",
      cell: (a) => {
        const saga = a.kind === "open_revert_pr" ? c.sagaOf(a) : undefined;
        return (
          <div className="flex min-w-0 max-w-[280px] flex-col items-start gap-1">
            <span className="flex flex-wrap items-center gap-1.5">
              <ActionKindBadge kind={a.kind} />
              {a.id === c.plan.primary_action_id && <Badge tone="accent">Primary</Badge>}
              {a.args?.via === "git_pr" && !saga && (
                <Badge tone="accent" variant="outline">
                  Git path
                </Badge>
              )}
            </span>
            <span className="truncate" title={a.target}>
              <Mono muted>{a.target}</Mono>
            </span>
            {saga && <SagaStatusBadge status={saga.status} />}
          </div>
        );
      },
    },
    {
      id: "risk",
      header: "Risk",
      cell: (a) => (
        <div className="flex flex-col items-start gap-1">
          <SafetyBadge idempotencyClass={a.idempotency_class} reversible={a.reversible} note={a.reversibility_note} className="flex-wrap" />
          <span className="flex items-center gap-1.5 text-sm text-text-2">
            Needs <AutonomyBadge level={a.required_autonomy} />
          </span>
        </div>
      ),
    },
    {
      id: "gate",
      header: "Safety chain",
      cell: (a) => {
        const v = overallVerdict(a.gate);
        if (!v) return <span className="text-text-3">Not run</span>;
        const blocking = a.gate.find((d) => d.verdict === v && v !== "allow");
        return (
          <div className="flex flex-col items-start gap-1">
            <Badge tone={verdictTone[v]} title={blocking ? `${blocking.guard}: ${blocking.reason}` : "Every guard allows"}>
              {verdictLabel[v]}
            </Badge>
            {blocking && <GuardBadge guard={blocking.guard} />}
          </div>
        );
      },
    },
    {
      id: "approval",
      header: "Approval",
      cell: (a) =>
        overallVerdict(a.gate) === "refuse" && a.approval_state === "pending" ? (
          <span className="text-text-3" title="A refused step cannot run, so no approval is asked for">
            Not asked
          </span>
        ) : (
          <ApprovalBadge state={a.approval_state} />
        ),
    },
    {
      id: "when",
      header: "Last change",
      sortValue: (a) => c.lastEventOf(a)?.ts ?? c.plan.created_at,
      cell: (a) => {
        const last = c.lastEventOf(a);
        return (
          <div className="flex flex-col items-start gap-0.5">
            <span className="text-sm whitespace-nowrap text-text-2">{last ? stepEventLabel(last) : "Planned"}</span>
            <Timestamp value={last?.ts ?? c.plan.created_at} />
          </div>
        );
      },
    },
    {
      id: "do",
      header: <span className="sr-only">Decide or run</span>,
      align: "right",
      cell: (a) => {
        const block = executeBlock(a);
        const pending = a.approval_state === "pending" && overallVerdict(a.gate) !== "refuse";
        const key = c.keyOf(a);
        const saga = a.kind === "open_revert_pr" ? c.sagaOf(a) : undefined;
        const sagaBlock =
          saga && !["waiting_approval", "compensated"].includes(saga.status)
            ? "The revert PR is merged; the saga continues on its own"
            : saga?.status === "waiting_approval" && a.approval_state !== "approved"
              ? "Merging needs an approval first"
              : undefined;
        return (
          // Decision on top, the run below it: the column stays narrow enough that the table fits its panel.
          <div className="flex flex-col items-end gap-1.5 whitespace-nowrap">
            {pending && (
              <div className="flex gap-1.5">
                <Button size="sm" variant="primary" disabledReason={approveBlock} onClick={() => c.onDecide(a, "approve")}>
                  Approve
                </Button>
                <Button size="sm" variant="danger" disabledReason={approveBlock} onClick={() => c.onDecide(a, "reject")}>
                  Reject
                </Button>
              </div>
            )}
            <Button
              size="sm"
              variant={a.kind === "escalate" ? "danger" : pending ? "ghost" : "secondary"}
              disabledReason={block ?? sagaBlock ?? (c.running && c.running !== a.id ? "Another step is running" : undefined)}
              loading={c.running === a.id}
              onClick={() => c.onRun(a, false)}
            >
              {executeLabel(a, saga, key, c.running === a.id)}
            </Button>
          </div>
        );
      },
    },
  ];
}

function StepDetail({ action, tools }: { action: PlanAction; tools?: ReactNode }) {
  return (
    <div className="grid grid-cols-1 gap-5 py-1 2xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
      <div className="min-w-0">
        <div className="mb-1.5 flex items-center justify-between gap-2">
          <span className="font-medium text-text">Safety chain, in order</span>
          {tools && <span className="flex gap-1.5">{tools}</span>}
        </div>
        <GuardChain gate={action.gate} />
      </div>
      <div className="flex min-w-0 flex-col gap-3">
        <div>
          <div className="mb-1.5 font-medium text-text">Change</div>
          <ActionArgs action={action} />
        </div>
        <KeyValue
          items={[
            { label: "Blast radius", value: action.blast_radius, mono: true },
            { label: "Reversibility", value: action.reversibility_note },
            { label: "Undo", value: action.undo ? <ActionKindBadge kind={String(action.undo.kind ?? "")} /> : "None" },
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
    const diff = out.result?.diff;
    return (
      <Banner tone={v === "allow" ? "info" : "warning"} title={`Dry run of ${action.kind}: ${v ? verdictLabel[v] : "no verdict"}`}>
        {out.gate?.message || doc?.message || ""} Nothing was written.
        {diff && (
          <>
            <span className="mt-1 block text-text-2">{doc?.message}:</span>
            <DiffBlock diff={diff} className="mt-1.5 bg-surface" />
          </>
        )}
      </Banner>
    );
  }
  if (out.outcome === "pr_opened") {
    return (
      <Banner tone="info" title="Revert PR opened and CI passed; waiting for a named human to merge">
        {doc?.message}. {keyLine}. Nothing reaches the cluster until the merge.
      </Banner>
    );
  }
  if (out.outcome === "waiting_sync") {
    return (
      <Banner tone="warning" title="Revert PR merged; the controller syncs it when the deny window closes">
        {doc?.message}. {keyLine}. Main holds the fix now; nothing is compensated. The worker retries the sync
        and moves the incident to verification once the window is over.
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
  if (action.kind === "open_revert_pr") {
    return (
      <Banner tone="info" title="Revert PR merged and synced by the controller; verifying recovery">
        {doc?.message}. {keyLine}. A repeat with the same key is a replay.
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
    <Panel color="slate" icon={ListX} title="Not in this plan" description="Rungs the ladder left out, and why">
      <ul className="flex flex-col gap-2.5">
        {skipped.map((s) => (
          <li key={`s-${s.kind}`} className="flex items-start gap-3">
            <ActionKindBadge kind={s.kind} className="shrink-0" />
            <span className="text-text-2">{s.reason}</span>
          </li>
        ))}
        {excluded.map((x, i) => (
          <li key={`x-${i}`} className="flex items-start gap-3">
            <span className="flex shrink-0 flex-wrap gap-1">
              {x.kinds.map((k) => (
                <Keyword key={k} color="slate">
                  {k}
                </Keyword>
              ))}
            </span>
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


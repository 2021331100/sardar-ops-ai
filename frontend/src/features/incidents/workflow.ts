// Owner: Sagor. One incident's place in the workflow, derived only from what the server returned
// (status, attribution, plans, sagas, approvals, history). Nothing here decides; it only reads.
import type { StepState } from "../../ui";
import type { Saga } from "../plan/api";
import type { HistoryEvent, IncidentDoc } from "./api";

export type StepId = "detect" | "cause" | "plan" | "approve" | "execute" | "verify" | "close";

/** Which incident tab handles each step. */
export const STEP_TAB: Record<StepId, string> = {
  detect: "impact",
  cause: "cause",
  plan: "plan",
  approve: "plan",
  execute: "plan",
  verify: "verify",
  close: "verify",
};

export const STEP_LABEL: Record<StepId, string> = {
  detect: "Detected",
  cause: "Find cause",
  plan: "Plan",
  approve: "Approve",
  execute: "Fix / PR",
  verify: "Verify",
  close: "Closed",
};

const ORDER: StepId[] = ["detect", "cause", "plan", "approve", "execute", "verify", "close"];

/** Where each status sits in the workflow, and whether the system or a person moves it on. */
const AT: Record<string, { step: StepId; state: StepState }> = {
  DETECTED: { step: "cause", state: "active" },
  ATTRIBUTING: { step: "cause", state: "active" },
  NEEDS_REVIEW: { step: "cause", state: "waiting" },
  ATTRIBUTED: { step: "plan", state: "waiting" },
  PLANNING: { step: "plan", state: "waiting" },
  AWAITING_APPROVAL: { step: "approve", state: "waiting" },
  EXECUTING: { step: "execute", state: "active" },
  VERIFYING: { step: "verify", state: "waiting" },
};

export interface NextAction {
  title: string;
  body: string;
  /** Button words and the tab it opens; none when the system is working on its own. */
  cta?: { label: string; tab: string };
  tone: "accent" | "sev2" | "sev1" | "ok" | "info";
}

export interface WorkflowView {
  steps: { id: StepId; state: StepState; detail?: string }[];
  current: StepId | null;
  next: NextAction;
}

export function latestSaga(sagas: Saga[] | undefined): Saga | undefined {
  return sagas && sagas.length ? sagas[sagas.length - 1] : undefined;
}

function prLine(saga: Saga | undefined): string | undefined {
  if (saga?.status === "compensated") return saga.pr ? "PR stopped, undone" : "PR could not open";
  if (!saga?.pr) return saga ? "Rollback in the cluster" : undefined;
  if (saga.pr.state === "merged") return "PR merged";
  if (saga.pr.state === "closed") return "PR closed";
  if (!saga.checks.length) return "PR open, CI running";
  return saga.checks.every((c) => c.ok) ? "PR open, CI passed" : "PR open, CI failed";
}

const APPROVAL_EVENTS = new Set(["approval_requested", "approval_granted", "approval_rejected", "approval_timed_out"]);

/** Events since the incident was last resumed: an earlier, escalated attempt says nothing about this one. */
function sinceResume(events: HistoryEvent[]): HistoryEvent[] {
  for (let i = events.length - 1; i >= 0; i--) {
    if (events[i].payload?.resumed_from !== undefined) return events.slice(i + 1);
  }
  return events;
}

const lastIndex = (events: HistoryEvent[], type: string) => events.map((e) => e.type).lastIndexOf(type);

/**
 * A failed verification sends the incident back to PLANNING for another plan (the same plan twice escalates).
 * `failed` is that verification; `cycle` holds the events after it, once a new plan exists, so the new
 * try is judged on its own. Until then the failed verification is where this attempt stands.
 */
function currentCycle(attempt: HistoryEvent[]): { cycle: HistoryEvent[]; failed?: HistoryEvent; stuckAtVerify: boolean } {
  const vf = lastIndex(attempt, "verification_failed");
  if (vf < 0) return { cycle: attempt, stuckAtVerify: false };
  const replanned = lastIndex(attempt, "plan_proposed") > vf;
  return { cycle: replanned ? attempt.slice(vf + 1) : attempt, failed: attempt[vf], stuckAtVerify: !replanned };
}

/** The note of a failed verification, e.g. "cause removed, symptom persists: error rate 9.1% ...". */
const failedNote = (e: HistoryEvent | undefined): string | undefined => {
  const v = e?.payload?.verification as { note?: unknown } | undefined;
  return typeof v?.note === "string" ? v.note.trim().replace(/\.+$/, "") : undefined;
};

/** Each step's newest approval event, keyed by action_id: a step still waits while its newest one is a request. */
function approvals(events: HistoryEvent[]): { open: number; granted: number } {
  const last = new Map<string, string>();
  for (const e of events) {
    const id = e.payload?.action_id;
    if (APPROVAL_EVENTS.has(e.type) && typeof id === "string") last.set(id, e.type);
  }
  const types = [...last.values()];
  return { open: types.filter((t) => t === "approval_requested").length, granted: types.filter((t) => t === "approval_granted").length };
}

/** Where an escalated incident stopped, from what this attempt actually reached. */
function stoppedAt(inc: IncidentDoc, saga: Saga | undefined, events: HistoryEvent[]): StepId {
  if (!inc.attribution || inc.attribution.verdict !== "attributed") return "cause";
  if (!inc.plan_ids.length) return "plan";
  if (events.some((e) => e.type === "approval_rejected" || e.type === "approval_timed_out")) return "approve";
  // The fix landed (a step ran, or the revert PR merged and synced): what stopped it is the verification.
  if (saga && ["verifying", "verify_failed", "done"].includes(saga.status)) return "verify";
  if (events.some((e) => e.type === "action_executed")) return "verify";
  if (saga || events.some((e) => e.type === "action_failed" || e.type === "action_refused")) return "execute";
  if (events.some((e) => e.type === "approval_requested")) return "approve";
  // Nothing ran and nobody was asked: the safety chain refused the plan's step when the plan was made.
  return "plan";
}

/** Why the newest escalation happened, as the server wrote it. */
function escalationReason(events: HistoryEvent[]): string | undefined {
  const e = [...events].reverse().find((x) => x.type === "incident_escalated");
  const r = e?.payload?.reason;
  return typeof r === "string" && r.trim() ? r.trim().replace(/\.+$/, "") : undefined;
}

/** The guard that refused, from the newest escalation, e.g. "action_budget". */
// The guard's own name means nothing to the person reading the step; say what it found instead.
const GUARD_REASON: Record<string, string> = {
  action_budget: "Hourly action limit reached",
  human_recency: "A person changed it recently",
  emergency: "Emergency change in place",
  self_heal_ownership: "A controller would undo it",
  sync_window: "Outside the change window",
  idempotency: "Already run once",
  blast_radius: "Reaches too many callers",
  autonomy: "Needs a higher autonomy level",
  approval: "Approval refused or timed out",
};

function escalationGuard(events: HistoryEvent[]): string | undefined {
  const e = [...events].reverse().find((x) => x.type === "incident_escalated");
  const g = (e?.payload?.guard as { guard?: unknown } | undefined)?.guard;
  return typeof g === "string" ? g : undefined;
}

export function workflowOf(
  inc: IncidentDoc,
  sagas: Saga[] | undefined,
  pendingApprovals: number,
  events: HistoryEvent[],
): WorkflowView {
  // Only the current plan's revert PR counts: a PR from an earlier plan version is history, not this try.
  const latestPlan = inc.plan_ids[inc.plan_ids.length - 1];
  const saga = latestSaga((sagas ?? []).filter((s) => s.plan_id === latestPlan));
  const attempt = sinceResume(events);
  const { cycle, failed, stuckAtVerify } = currentCycle(attempt);
  const askedApproval = cycle.some((e) => e.type === "approval_requested");
  const decided = approvals(cycle);
  const resolved = inc.status === "RESOLVED";
  const escalated = inc.status === "ESCALATED";

  let current: StepId | null;
  let state: StepState;
  if (resolved) {
    current = null;
    state = "done";
  } else if (escalated) {
    current = stuckAtVerify ? "verify" : stoppedAt(inc, saga, cycle);
    state = "blocked";
  } else {
    const at = AT[inc.status] ?? { step: "cause" as StepId, state: "active" as StepState };
    current = at.step;
    state = at.state;
    // Every approval asked for is granted: the step is the person's to run now (AWAITING_APPROVAL
    // stays until it runs). The history decides, so a slow approvals list cannot move it on early.
    if (current === "approve" && pendingApprovals === 0 && decided.open === 0 && decided.granted > 0) {
      current = "execute";
      state = "waiting";
    }
    // A revert PR held for a named human to merge is a person's step, not the system's.
    if (current === "execute" && saga?.status === "waiting_approval") state = "waiting";
  }
  const ci = current ? ORDER.indexOf(current) : ORDER.length;

  const details: Partial<Record<StepId, string>> = {
    detect: inc.sli ? `Error rate ${(inc.sli.error_rate * 100).toFixed(2)}%` : undefined,
    cause:
      inc.attribution?.verdict === "attributed"
        ? inc.attribution.review_state === "confirmed"
          ? "Confirmed by a person"
          : "Attributed"
        : inc.status === "NEEDS_REVIEW"
          ? inc.attribution?.verdict === "declined"
            ? "No cause proven"
            : "Confirm or correct it"
          : undefined,
    plan:
      escalated && current === "plan" && escalationGuard(cycle)
        ? (GUARD_REASON[escalationGuard(cycle)!] ?? `Refused by ${escalationGuard(cycle)}`)
        : failed && current === "plan"
          ? "Verify failed, plan again"
          : inc.plan_ids.length
          ? `${inc.plan_ids.length} plan version${inc.plan_ids.length > 1 ? "s" : ""}`
          : undefined,
    approve: pendingApprovals
      ? `${pendingApprovals} step${pendingApprovals > 1 ? "s" : ""} waiting`
      : ci > ORDER.indexOf("approve")
        ? askedApproval
          ? "Approved"
          : escalated && !cycle.some((e) => e.type === "action_executed") && saga?.status !== "done"
            ? "Not reached" // stopped before anyone was asked (a revert PR asks only after it opens)
            : "Not needed"
        : undefined,
    execute: prLine(saga) ?? (current === "execute" && state === "waiting" ? "Approved, ready to run" : undefined),
    verify:
      failed && ci <= ORDER.indexOf("verify") && (current !== "verify" || stuckAtVerify)
        ? stuckAtVerify
          ? "Not recovered"
          : "Last try not recovered"
        : inc.verification
          ? inc.verification.recovered
            ? "Recovered"
            : "Not recovered yet"
          : undefined,
    close: resolved ? "Resolved" : escalated ? "Escalated to a person" : undefined,
  };

  const steps = ORDER.map((id, i) => ({
    id,
    state: (i < ci ? "done" : i === ci ? state : "upcoming") as StepState,
    detail: details[id],
  }));

  return {
    steps,
    current,
    next: nextAction(inc, current, state, saga, pendingApprovals, {
      reason: escalated ? escalationReason(attempt) : undefined,
      failedNote: failed ? failedNote(failed) : undefined,
    }),
  };
}

function nextAction(
  inc: IncidentDoc,
  current: StepId | null,
  state: StepState,
  saga: Saga | undefined,
  pending: number,
  why: { reason?: string; failedNote?: string } = {},
): NextAction {
  if (current === null) {
    return {
      tone: "ok",
      title: "Incident resolved",
      body: "The cause is removed and the symptom recovered. The full record is in History.",
      cta: { label: "Read the history", tab: "history" },
    };
  }
  if (state === "blocked") {
    return {
      tone: "sev1",
      title: "Escalated to a person",
      body: why.reason
        ? `${why.reason}. Read the evidence, then resume with a new plan or close it by hand.`
        : "The pipeline stopped and handed this incident over with its evidence. Read why, then resume with a new plan or close it by hand.",
      cta: { label: "Review and resume", tab: "plan" },
    };
  }
  switch (current) {
    case "cause":
      if (state === "waiting" && inc.attribution?.verdict === "declined") {
        return {
          tone: "sev2",
          title: "No cause in the mesh: a person decides",
          body:
            "The agent searched the evidence and found no change that explains this symptom, so it proposes no fix " +
            "(nothing is invented). If you know the cause, use Correct to name it and the plan starts from there; " +
            "otherwise the incident stays open for the owning team with the agent's question in the Cause tab.",
          cta: { label: "Name the cause", tab: "cause" },
        };
      }
      return state === "waiting"
        ? {
            tone: "sev2",
            title: "Confirm the cause",
            body: "The agent was not sure enough to go on alone. Check its evidence, then confirm, correct or decline the cause.",
            cta: { label: "Review the cause", tab: "cause" },
          }
        : {
            tone: "info",
            title: "Finding the cause",
            body: "Correlating telemetry, changes and dependencies. This page updates on its own.",
            cta: { label: "Watch the agent", tab: "agent" },
          };
    case "plan":
      if (why.failedNote) {
        return {
          tone: "sev2",
          title: "The fix ran, but the service has not recovered",
          body: `Verification: ${why.failedNote}. The incident went back to planning for a different step; the same plan is never run a third time.`,
          cta: { label: inc.plan_ids.length ? "Open the new plan" : "Propose a plan", tab: "plan" },
        };
      }
      return inc.plan_ids.length
        ? {
            tone: "accent",
            title: "Run the recovery plan",
            body: "A plan is ready. Each step passes the safety chain first; dry run it, then execute.",
            cta: { label: "Open the plan", tab: "plan" },
          }
        : {
            tone: "accent",
            title: "Propose a recovery plan",
            body: "The cause is known. Ask for a plan: the cheapest safe step first, each one checked by the safety chain.",
            cta: { label: "Propose a plan", tab: "plan" },
          };
    case "approve":
      return {
        tone: "sev2",
        title: pending > 1 ? `${pending} steps need your approval` : "A step needs your approval",
        body: "The safety chain held a step for a person. Read its exact arguments and approve, reject or escalate with a reason.",
        cta: { label: "Review and approve", tab: "plan" },
      };
    case "execute":
      if (saga?.status === "waiting_approval") {
        return {
          tone: "sev2",
          title: "Revert PR ready to merge",
          body: "The PR is open and CI has run. Nothing reaches the cluster until a named person merges it.",
          cta: { label: "Review the PR", tab: "plan" },
        };
      }
      if (state === "waiting") {
        return {
          tone: "sev2",
          title: "Run the approved step",
          body: "The step is approved. Open the plan and execute it; the safety chain checks it once more right before it runs.",
          cta: { label: "Execute the step", tab: "plan" },
        };
      }
      return {
        tone: "info",
        title: saga?.pr ? "Revert PR in progress" : "Running the fix",
        body: saga?.pr
          ? "Branch, PR, CI, merge and controller sync run in order; each step is shown in the plan."
          : "The approved step is running. Results appear in the plan as they land.",
        cta: { label: "Follow progress", tab: "plan" },
      };
    case "verify":
    case "close":
      return {
        tone: "accent",
        title: "Verify recovery and close",
        body: "Check that the cause is gone and the SLI is back above its objective, then close with a recovery note.",
        cta: { label: "Verify and close", tab: "verify" },
      };
    default:
      return { tone: "info", title: "Detected", body: "Observe opened this incident." };
  }
}

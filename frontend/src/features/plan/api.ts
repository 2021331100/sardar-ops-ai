// Owner: Ebratul. Types and queries for plans, approvals, actions, verification and controls
// (CONTRACTS.md §9). Shared by features/plan, features/approvals and features/controls.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "../../api/client";

export type Verdict = "allow" | "refuse" | "require_approval";

export interface GateDecision {
  guard: string;
  verdict: Verdict;
  reason: string;
  detail: Record<string, unknown>;
}

export interface GateResult {
  verdict: Verdict;
  error: string | null;
  message: string;
  decisions: GateDecision[];
}

export interface ApprovalRow {
  action_id: string;
  incident_id: string;
  plan_id: string;
  args_digest: string;
  state: "pending" | "approved" | "rejected" | "timed_out";
  approver: string;
  role: string;
  rationale: string;
  requested_at: string;
  decided_at: string | null;
}

export interface PlanAction {
  id: string;
  plan_id: string;
  ladder_level: number;
  kind: string;
  target: string;
  args: Record<string, unknown>;
  idempotency_class: string;
  reversible: boolean;
  reversibility_note: string;
  blast_radius: string;
  required_autonomy: string;
  requires_approval: boolean;
  approval_state: string;
  gate: GateDecision[];
  undo?: Record<string, unknown> | null;
  approval?: ApprovalRow;
}

export interface SkippedRung {
  level: number;
  kind: string;
  reason: string;
}

export interface Plan {
  id: string;
  incident_id: string;
  actions: PlanAction[];
  created_by: string;
  edited_from: string | null;
  created_at: string;
  primary_action_id: string | null;
  sim_now: string;
  ladder: { skipped: SkippedRung[]; excluded: { kinds: string[]; reason: string }[]; basis: Record<string, unknown> };
}

export interface ProposeResult {
  plan: Plan;
  next: "executing" | "awaiting_approval" | "escalated";
  reason?: string;
  idempotency_key?: string;
}

/** POST /incidents/{id}/stop: what the stop closed, kept and undid. */
export interface StopResult {
  incident: { status: string };
  stopped: boolean;
  roll_back: boolean;
  approvals_closed: string[];
  prs_compensated: { saga_id: string; action_id: string; merged: boolean }[];
  prs_kept: { saga_id: string; action_id: string; note: string }[];
  undone: { action_id: string; kind: string; message: string }[];
  undo_failed: { action_id: string; kind?: string; message: string }[];
  nothing_to_undo: { action_id: string; kind: string; message: string }[];
}

export interface ActionResultDoc {
  action_id: string;
  outcome: string;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  message: string;
  idempotency_key?: string;
  kind?: string;
  target?: string;
  actor?: string;
  at?: string;
}

export interface ActionOutcome {
  outcome: "applied" | "replayed" | "dry_run" | "failed" | "pr_opened" | "waiting_sync";
  result?: (ActionResultDoc & { diff?: string; saga_id?: string; merge_sha?: string }) | null;
  original?: ActionResultDoc | null;
  original_event_id?: string;
  message?: string;
  gate?: GateResult;
  saga?: Saga | null;
  next?: string;
}

// ---------------------------------------------------------------- Git saga (R11)

export type SagaStepName = "safety_chain" | "open_pr" | "ci" | "approval" | "merge" | "sync" | "verify";
export type SagaStepStatus = "pending" | "running" | "waiting" | "done" | "failed" | "compensated";
export type SagaStatus = "running" | "waiting_approval" | "waiting_sync" | "verifying" | "done" | "verify_failed" | "compensated";

export interface SagaStep {
  name: SagaStepName;
  status: SagaStepStatus;
  detail: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
  at: string | null;
}

export interface CiCheck {
  name: string;
  ok: boolean;
  detail: string;
}

export interface PullRequest {
  branch: string;
  base: string;
  head: string;
  diff: string;
  path: string;
  title: string;
  state: "open" | "merged" | "closed";
  merge_sha?: string;
}

export interface Compensation {
  step: string;
  compensation: "resync" | "revert_merge" | "close_pr";
  ok: boolean;
  detail?: Record<string, unknown>;
  error?: string;
}

export interface GitCommit {
  sha: string;
  short: string;
  author: string;
  date: string;
  subject: string;
  merge: boolean;
}

export interface Saga {
  id: string;
  incident_id: string;
  plan_id: string;
  action_id: string;
  run_id: string;
  status: SagaStatus;
  pr: PullRequest | null;
  checks: CiCheck[];
  compensations: Compensation[];
  steps: SagaStep[];
  reason?: string;
  git_log?: GitCommit[];
}

export interface VerificationDoc {
  incident_id: string;
  cause_removed: boolean;
  symptom_resolved: boolean;
  hold_seconds: number;
  sli_before: number;
  sli_after: number;
  recovered: boolean;
  note: string;
  recorded_at: string;
}

export interface VerifyWindow {
  index: number;
  mode: string;
  reason: string;
  start: string;
  end: string;
  seconds: number;
  error_rate_before: number;
  error_rate_after: number;
}

export interface VerificationRecord {
  type: "recovery_verified" | "verification_failed";
  at: string;
  actor: string;
  verification: VerificationDoc;
  plan_id: string;
  plan_signature: string;
  threshold: number;
  error_rate: number;
  burn: number;
  windows: VerifyWindow[];
}

export interface IncidentDoc {
  id: string;
  run_id: string;
  service: string;
  summary: string;
  status: string;
  severity: string;
  autonomy: string;
  plan_ids: string[];
  verification: VerificationDoc | null;
  /** Bad requests charged to the error budget (a count, not a ratio). */
  budget_consumed: number | null;
  /** The SLO report the incident carries; budget_total is the period's allowed bad requests. */
  sli?: { budget_total?: number } | null;
  closed_at: string | null;
}

export interface HistoryEvent {
  id: string;
  seq: number | null;
  type: string;
  actor: string;
  role: string;
  ts: string;
  payload: Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
}

export interface PendingApproval extends ApprovalRow {
  timeout_at: string;
  action: PlanAction | null;
}

export interface PolicyChange {
  type: "autonomy_changed" | "kill_switch_toggled";
  actor: string;
  role: string;
  reason: string;
  at: string | null;
  scope?: string;
  from: string | boolean;
  to: string | boolean;
}

export interface ControlsView {
  level: string;
  kill_switch: boolean;
  incident_levels: Record<string, string>;
  per_action: Record<string, string>;
  history: PolicyChange[];
  tools: Record<string, string[]>;
  limits: {
    max_actions_per_hour: number;
    approval_timeout_minutes: number;
    human_change_hold_minutes: number;
    max_identical_plans: number;
    /** watchdog (safety.yaml): longer than this in EXECUTING / VERIFYING and the worker escalates it */
    stuck_executing_minutes?: number;
    stuck_verifying_minutes?: number;
  };
  roles: { approvers: string[]; autonomy: string[] };
  agent_budgets: Record<string, number>;
  /** adapters.yaml ports.remediation: roll back in the cluster, or go through a revert PR (R11). */
  remediation_mode: "simulated" | "git_pr" | string;
}

export const keys = {
  incident: (id: string) => ["incident", id] as const,
  plans: (id: string) => ["plans", id] as const,
  verification: (id: string) => ["verification", id] as const,
  history: (id: string) => ["history", id] as const,
  sagas: (id: string) => ["sagas", id] as const,
  approvals: ["approvals", "pending"] as const,
  notifications: ["notifications"] as const,
  controls: ["controls"] as const,
};

export const useIncident = (id: string) =>
  useQuery({ queryKey: keys.incident(id), queryFn: () => api.get<IncidentDoc>(`/incidents/${id}`) });

export const usePlans = (id: string) =>
  useQuery({ queryKey: keys.plans(id), queryFn: () => api.get<Plan[]>(`/incidents/${id}/plans`) });

export const useVerifications = (id: string) =>
  useQuery({
    queryKey: keys.verification(id),
    queryFn: () => api.get<VerificationRecord[]>(`/incidents/${id}/verification`),
  });

export const useSagas = (id: string) =>
  useQuery({ queryKey: keys.sagas(id), queryFn: () => api.get<Saga[]>(`/incidents/${id}/sagas`) });

export const useHistory = (id: string) =>
  useQuery({ queryKey: keys.history(id), queryFn: () => api.get<HistoryEvent[]>(`/history/${id}`) });

export const usePendingApprovals = () =>
  useQuery({ queryKey: keys.approvals, queryFn: () => api.get<PendingApproval[]>("/approvals?state=pending") });

export interface Notice {
  id: number;
  event_id: string;
  incident_id: string | null;
  type: string;
  level: "action" | "warning" | "info";
  title: string;
  body: string;
  actor: string;
  at: string;
  link: string | null;
  read_at: string | null;
  read_by: string | null;
}

export interface Inbox {
  items: Notice[];
  unread: { total: number; action?: number; warning?: number; info?: number };
  mode: string;
}

export const useNotifications = (unread = false) =>
  useQuery({
    queryKey: [...keys.notifications, unread],
    queryFn: () => api.get<Inbox>(`/notifications?limit=30${unread ? "&unread=true" : ""}`),
  });

export const useControls = () =>
  useQuery({ queryKey: keys.controls, queryFn: () => api.get<ControlsView>("/controls/autonomy") });

/** A write that refreshes everything this feature shows once it settles (success or refusal). */
export function useWrite<TVars, TOut>(fn: (vars: TVars) => Promise<TOut>, incidentId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => {
      if (incidentId) {
        for (const k of [keys.incident, keys.plans, keys.verification, keys.history, keys.sagas]) {
          qc.invalidateQueries({ queryKey: k(incidentId) });
        }
      }
      qc.invalidateQueries({ queryKey: keys.approvals });
      qc.invalidateQueries({ queryKey: keys.notifications });
      qc.invalidateQueries({ queryKey: keys.controls });
    },
  });
}

export interface ErrorInfo {
  code: string;
  message: string;
  detail: string;
}

export function errorInfo(e: unknown): ErrorInfo | null {
  if (!e) return null;
  if (e instanceof ApiError) return { code: e.body.error, message: e.body.message, detail: e.body.detail };
  return { code: "ERROR", message: e instanceof Error ? e.message : String(e), detail: "" };
}

/** One idempotency key per intended action; a retry reuses it (CONTRACTS.md §7). */
export function newIdempotencyKey(actionId: string): string {
  const rand = Math.random().toString(36).slice(2, 8);
  return `ui-${actionId}-${Date.now().toString(36)}-${rand}`;
}

export const verdictLabel: Record<Verdict, string> = {
  allow: "Allowed",
  require_approval: "Needs approval",
  refuse: "Refused",
};

export const verdictTone = { allow: "ok", require_approval: "sev2", refuse: "sev1" } as const;

/** The step's overall verdict: the strictest guard decides. */
export function overallVerdict(gate: GateDecision[]): Verdict | null {
  if (!gate.length) return null;
  if (gate.some((d) => d.verdict === "refuse")) return "refuse";
  if (gate.some((d) => d.verdict === "require_approval")) return "require_approval";
  return "allow";
}

export const HUMAN_ROLES = ["sre", "platform", "service_owner", "manager"];

export const pct = (v: number, digits = 3) => `${(v * 100).toFixed(digits)}%`;
export const int = (v: number) => Math.round(v).toLocaleString("en-US");

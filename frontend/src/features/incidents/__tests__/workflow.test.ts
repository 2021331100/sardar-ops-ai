import { describe, expect, it } from "vitest";
import type { Saga } from "../../plan/api";
import type { HistoryEvent, IncidentDoc } from "../api";
import { workflowOf } from "../workflow";

function inc(over: Partial<IncidentDoc> = {}): IncidentDoc {
  return {
    id: "INC-X", run_id: "RUN-X", service: "svc", summary: "", signature: "", status: "DETECTED", severity: "SEV-2",
    severity_reason: "", autonomy: "L1", sli: null, attribution: null, verification: null, plan_ids: [],
    budget_consumed: null, opened_at: "2026-12-05T00:00:00Z", closed_at: null, recurrence_of: null, version: 1, ...over,
  };
}

const ev = (type: string, payload: Record<string, unknown> = {}): HistoryEvent => ({
  id: type, seq: 1, entity_id: "INC-X", entity_type: "incident", type, actor: "a", role: "sre", ts: "", payload,
  correlation_id: null, category: "processing",
});

const states = (v: ReturnType<typeof workflowOf>) => Object.fromEntries(v.steps.map((s) => [s.id, s.state]));

describe("incident workflow", () => {
  it("is finding the cause right after detection", () => {
    const v = workflowOf(inc(), [], 0, []);
    expect(v.current).toBe("cause");
    expect(states(v)).toMatchObject({ detect: "done", cause: "active", plan: "upcoming" });
    expect(v.next.cta?.tab).toBe("agent");
  });

  it("asks a person to confirm the cause on NEEDS_REVIEW", () => {
    const v = workflowOf(inc({ status: "NEEDS_REVIEW" }), [], 0, []);
    expect(states(v).cause).toBe("waiting");
    expect(v.next.cta?.tab).toBe("cause");
  });

  it("points at the plan tab to propose a plan once attributed", () => {
    const v = workflowOf(inc({ status: "ATTRIBUTED", attribution: { verdict: "attributed" } }), [], 0, []);
    expect(v.current).toBe("plan");
    expect(v.next.title).toMatch(/Propose/);
  });

  it("counts the steps waiting for approval", () => {
    const v = workflowOf(inc({ status: "AWAITING_APPROVAL", plan_ids: ["P1"] }), [], 2, []);
    expect(states(v)).toMatchObject({ plan: "done", approve: "waiting" });
    expect(v.steps.find((s) => s.id === "approve")?.detail).toBe("2 steps waiting");
  });

  it("marks a revert PR waiting to merge as a person's step", () => {
    const saga = { plan_id: "P1", status: "waiting_approval", pr: { state: "open" }, checks: [{ name: "ci", ok: true, detail: "" }] } as unknown as Saga;
    const v = workflowOf(inc({ status: "EXECUTING", plan_ids: ["P1"] }), [saga], 0, [ev("approval_requested")]);
    expect(states(v)).toMatchObject({ approve: "done", execute: "waiting" });
    expect(v.steps.find((s) => s.id === "execute")?.detail).toBe("PR open, CI passed");
    expect(v.steps.find((s) => s.id === "approve")?.detail).toBe("Approved");
  });

  it("is all done when resolved", () => {
    const v = workflowOf(inc({ status: "RESOLVED" }), [], 0, []);
    expect(v.current).toBeNull();
    expect(v.steps.every((s) => s.state === "done")).toBe(true);
  });

  it("moves on to running the step once every approval asked for is granted", () => {
    const events = [ev("approval_requested", { action_id: "A2" }), ev("approval_granted", { action_id: "A2" })];
    const v = workflowOf(inc({ status: "AWAITING_APPROVAL", plan_ids: ["P1"] }), [], 0, events);
    expect(v.current).toBe("execute");
    expect(states(v)).toMatchObject({ approve: "done", execute: "waiting" });
    expect(v.steps.find((s) => s.id === "approve")?.detail).toBe("Approved");
    expect(v.steps.find((s) => s.id === "execute")?.detail).toBe("Approved, ready to run");
    expect(v.next.title).toBe("Run the approved step");
    expect(v.next.cta?.tab).toBe("plan");
  });

  it("keeps waiting while one step is approved and another is still asked for", () => {
    const events = [
      ev("approval_requested", { action_id: "A1" }),
      ev("approval_requested", { action_id: "A2" }),
      ev("approval_granted", { action_id: "A2" }),
    ];
    const v = workflowOf(inc({ status: "AWAITING_APPROVAL", plan_ids: ["P1"] }), [], 0, events);
    expect(v.current).toBe("approve");
    expect(v.next.title).toMatch(/needs your approval/);
  });

  it("shows a plan refused by the safety chain as stopped at the plan, naming the guard", () => {
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [], 0, [
      ev("plan_proposed"),
      ev("incident_escalated", { reason: "roll_back refused by action_budget", guard: { guard: "action_budget" } }),
    ]);
    expect(v.current).toBe("plan");
    expect(states(v)).toMatchObject({ plan: "blocked", approve: "upcoming", execute: "upcoming" });
    expect(v.steps.find((s) => s.id === "plan")?.detail).toBe("Hourly action limit reached");
    expect(v.steps.find((s) => s.id === "approve")?.detail).toBeUndefined();
  });

  it("puts a step that ran and then escalated at verify", () => {
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [], 0, [
      ev("action_executed", { action_id: "A2" }),
      ev("incident_escalated", { reason: "same plan failed verification twice" }),
    ]);
    expect(v.current).toBe("verify");
  });

  it("forgets an earlier, escalated attempt once the incident is resumed", () => {
    const events = [
      ev("approval_requested", { action_id: "A1" }),
      ev("approval_rejected", { action_id: "A1" }),
      ev("incident_escalated", { reason: "rejected" }),
      ev("status_changed", { resumed_from: "ESCALATED" }),
      ev("approval_requested", { action_id: "A2" }),
      ev("approval_granted", { action_id: "A2" }),
    ];
    const v = workflowOf(inc({ status: "AWAITING_APPROVAL", plan_ids: ["P1", "P2"] }), [], 0, events);
    expect(v.current).toBe("execute");
  });

  it("ignores a revert PR from an earlier plan version", () => {
    const old = { plan_id: "P1", status: "compensated", pr: { state: "closed" }, checks: [] } as unknown as Saga;
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1", "P2"] }), [old], 0, [
      ev("plan_proposed"),
      ev("incident_escalated", { reason: "roll_back refused by action_budget", guard: { guard: "action_budget" } }),
      ev("status_changed", { resumed_from: "ESCALATED" }),
      ev("plan_proposed"),
      ev("incident_escalated", { reason: "load_shed refused by action_budget", guard: { guard: "action_budget" } }),
    ]);
    expect(v.current).toBe("plan");
    expect(v.steps.find((s) => s.id === "execute")?.detail).toBeUndefined();
    expect(v.next.body).toMatch(/^load_shed refused by action_budget\./);
  });

  it("says a revert PR that could not open stopped the fix, before any approval", () => {
    const saga = { plan_id: "P1", status: "compensated", pr: null, checks: [] } as unknown as Saga;
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [saga], 0, [
      ev("plan_proposed"),
      ev("incident_escalated", { reason: "revert PR stopped and compensated: could not open the PR." }),
    ]);
    expect(v.current).toBe("execute");
    expect(v.steps.find((s) => s.id === "execute")?.detail).toBe("PR could not open");
    expect(v.steps.find((s) => s.id === "approve")?.detail).toBe("Not reached");
    expect(v.next.body).toMatch(/^revert PR stopped and compensated: could not open the PR\. Read/);
  });

  it("stops at verify when the merged revert PR did not recover the service", () => {
    const saga = { plan_id: "P1", status: "verify_failed", pr: { state: "merged" }, checks: [] } as unknown as Saga;
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [saga], 0, [
      ev("incident_escalated", { reason: "revert PR did not recover" }),
    ]);
    expect(v.current).toBe("verify");
    expect(states(v)).toMatchObject({ execute: "done", verify: "blocked" });
  });

  it("explains a failed verification that sent the incident back to planning", () => {
    const failed = ev("verification_failed", { verification: { note: "cause removed, symptom persists: error rate 9.10%" } });
    const v = workflowOf(inc({ status: "PLANNING", attribution: { verdict: "attributed" }, plan_ids: ["P1", "P2"] }), [], 0, [
      ev("plan_proposed"),
      ev("action_executed", { action_id: "A1" }),
      failed,
      ev("plan_proposed"),
    ]);
    expect(v.current).toBe("plan");
    expect(v.steps.find((s) => s.id === "plan")?.detail).toBe("Verify failed, plan again");
    expect(v.steps.find((s) => s.id === "verify")?.detail).toBe("Last try not recovered");
    expect(v.next.title).toMatch(/has not recovered/);
    expect(v.next.body).toContain("symptom persists");
  });

  it("stops at verify when the same plan failed verification twice", () => {
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [], 0, [
      ev("plan_proposed"),
      ev("action_executed", { action_id: "A1" }),
      ev("verification_failed", { verification: { note: "not recovered" } }),
      ev("incident_escalated", { reason: "the same plan failed verification 2 times" }),
    ]);
    expect(v.current).toBe("verify");
    expect(v.steps.find((s) => s.id === "verify")?.detail).toBe("Not recovered");
  });

  it("shows where an escalated incident stopped", () => {
    const v = workflowOf(inc({ status: "ESCALATED", attribution: { verdict: "attributed" }, plan_ids: ["P1"] }), [], 0, [
      ev("approval_rejected"),
    ]);
    expect(v.current).toBe("approve");
    expect(states(v).approve).toBe("blocked");
  });
});

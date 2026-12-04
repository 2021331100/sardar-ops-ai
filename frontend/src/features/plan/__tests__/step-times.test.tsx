// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, render, screen, within } from "@testing-library/react";
import type { HistoryEvent, Plan, PlanAction } from "../api";

const action = (id: string, kind: string, level: number): PlanAction => ({
  id,
  plan_id: "PLAN-1",
  ladder_level: level,
  kind,
  target: "route:/v1/payments/charge",
  args: {},
  idempotency_class: "idempotent",
  reversible: true,
  reversibility_note: "",
  blast_radius: "single_route",
  required_autonomy: "L2",
  requires_approval: false,
  approval_state: "pending",
  gate: [{ guard: "action_budget", verdict: "refuse", reason: "3 of 3 this hour", detail: {} }],
});

const plan: Plan = {
  id: "PLAN-1",
  incident_id: "INC-1",
  actions: [action("ACT-1", "circuit_break", 3), action("ACT-2", "roll_back", 5), action("ACT-3", "load_shed", 6)],
  created_by: "agent",
  edited_from: null,
  created_at: "2026-12-04T23:27:05Z",
  primary_action_id: "ACT-2",
  sim_now: "2026-12-04T23:27:05Z",
  ladder: { skipped: [], excluded: [], basis: {} },
};

const ev = (type: string, ts: string, payload: Record<string, unknown>): HistoryEvent => ({
  id: `EV-${type}-${ts}`,
  seq: null,
  type,
  actor: "sre-demo",
  role: "sre",
  ts,
  payload,
});

const history: HistoryEvent[] = [
  ev("plan_proposed", "2026-12-04T23:27:05Z", { id: "PLAN-1" }),
  ev("action_refused", "2026-12-04T23:28:10Z", { action_id: "ACT-2", guard: "action_budget" }),
  ev("approval_requested", "2026-12-04T23:29:00Z", { action_id: "ACT-1" }),
  ev("approval_granted", "2026-12-04T23:30:45Z", { action_id: "ACT-1" }),
];

const query = <T,>(data: T) => ({ isLoading: false, error: null, data });

vi.mock("../api", async (orig) => ({
  ...(await orig<typeof import("../api")>()),
  useIncident: () => query({ id: "INC-1", status: "ESCALATED", autonomy: "L1", plan_ids: ["PLAN-1"] }),
  usePlans: () => query([plan]),
  useControls: () => query({ roles: { approvers: ["platform", "sre"], autonomy: ["platform", "sre"] } }),
  useHistory: () => query(history),
  useSagas: () => query([]),
  useWrite: () => ({ mutate: vi.fn(), mutateAsync: vi.fn(), reset: vi.fn(), isPending: false, error: null }),
}));

const { default: PlanTab } = await import("../PlanTab");

afterEach(cleanup);

describe("Plan steps: last change", () => {
  it("shows the newest event and its time for each step, and the plan's time when nothing happened yet", () => {
    render(<PlanTab incidentId="INC-1" />);
    const table = screen.getByRole("table", { name: "Plan steps" });
    const rowOf = (kind: string) => within(table).getByText(kind).closest("tr")!;

    // The "Last change" cell: the label above the time.
    const when = (kind: string) => within(rowOf(kind)).getByText(/\d\d:\d\d:\d\d/).closest("div")!.textContent;
    expect(when("circuit_break")).toMatch(/^Approved.*05:30:45/);
    expect(when("roll_back")).toMatch(/^Refused.*05:28:10/);
    expect(when("load_shed")).toMatch(/^Planned.*05:27:05/);
  });
});

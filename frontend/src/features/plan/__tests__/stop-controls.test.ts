import { describe, expect, it } from "vitest";
import type { HistoryEvent, Saga } from "../api";
import { stepsInEffect } from "../StopControls";

const ev = (type: string, payload: Record<string, unknown>): HistoryEvent => ({
  id: `EV-${type}-${String(payload.action_id)}`,
  seq: null,
  type,
  actor: "sre-demo",
  role: "sre",
  ts: "2026-12-05T00:37:20Z",
  payload,
});

const saga = (action_id: string, status: string, merged: boolean): Saga =>
  ({
    id: `SAGA-${action_id}`,
    action_id,
    status,
    steps: [{ name: "merge", status: merged ? "done" : "pending", detail: {}, at: null }],
  }) as unknown as Saga;

describe("stepsInEffect", () => {
  it("lists executed steps until a successful roll back, never a handoff", () => {
    const events = [
      ev("action_executed", { action_id: "ACT-1", kind: "roll_back" }),
      ev("action_executed", { action_id: "ACT-2", kind: "circuit_break" }),
      ev("action_executed", { action_id: "ACT-3", kind: "escalate" }),
      ev("saga_compensated", { action_id: "ACT-1", direct: true, compensations: [{ ok: true }] }),
      ev("saga_compensated", { action_id: "ACT-2", direct: true, compensations: [{ ok: false }] }),
    ];
    expect(stepsInEffect(events, [])).toEqual(["ACT-2"]);
  });

  it("counts a merged revert PR until it is compensated, and an unmerged one never", () => {
    expect(stepsInEffect([], [saga("ACT-9", "verifying", true), saga("ACT-8", "waiting_approval", false)])).toEqual(["ACT-9"]);
    expect(stepsInEffect([], [saga("ACT-9", "compensated", true)])).toEqual([]);
  });
});

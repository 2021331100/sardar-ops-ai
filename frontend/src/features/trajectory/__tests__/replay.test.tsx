// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { ROW_FLASH_MS } from "../../../ui";
import type { Trajectory, TrajectoryStep } from "../../cause/api";

const step = (n: number): TrajectoryStep => ({
  event_id: `EV-${n}`,
  step: n,
  stage: "correlate",
  input_digest: "in",
  reasoning_summary: `summary ${n}`,
  tool: null,
  args: {},
  result_digest: "out",
  guardrails: [],
  duration_ms: 0,
  tokens_in: 0,
  tokens_out: 0,
  at: "2026-12-03T20:05:00Z",
  actor: "sardar-correlate",
  role: "agent",
});

const data: Trajectory = { incident_id: "INC-1", steps: [step(1), step(2), step(3)], guardrails: [], taken_over: null, tokens: 0 };

vi.mock("../../cause/api", async (orig) => ({
  ...(await orig<typeof import("../../cause/api")>()),
  useTrajectory: () => ({ isLoading: false, error: null, data }),
  useWrite: () => ({ mutateAsync: vi.fn(), isPending: false, error: null }),
}));

const { default: TrajectoryTab } = await import("../TrajectoryTab");

const shown = () => screen.queryAllByText(/^summary \d$/).map((n) => n.textContent);
const flashed = () => screen.getAllByRole("row").filter((r) => r.classList.contains("row-flash")).map((r) => r.textContent);

beforeEach(() => {
  vi.useFakeTimers();
  Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("Agent tab replay", () => {
  it("moves on to the next step every ROW_FLASH_MS, highlighting each, and stops at the last", () => {
    render(<TrajectoryTab incidentId="INC-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Replay step by step" }));
    expect(shown()).toEqual(["summary 1"]);
    expect(flashed()).toHaveLength(1);

    act(() => vi.advanceTimersByTime(ROW_FLASH_MS));
    expect(shown()).toEqual(["summary 1", "summary 2"]);
    expect(flashed()[0]).toContain("summary 2");

    act(() => vi.advanceTimersByTime(ROW_FLASH_MS));
    expect(shown()).toEqual(["summary 1", "summary 2", "summary 3"]);
    act(() => vi.advanceTimersByTime(ROW_FLASH_MS * 3));
    expect(shown()).toHaveLength(3);
    expect(screen.getByText(/step 3 of 3, finished/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "Replay again" })).toBeTruthy();
  });

  it("pauses on Pause and on a manual move, and resumes on Play", () => {
    render(<TrajectoryTab incidentId="INC-1" />);
    fireEvent.click(screen.getByRole("button", { name: "Replay step by step" }));
    fireEvent.click(screen.getByRole("button", { name: "Pause" }));
    act(() => vi.advanceTimersByTime(ROW_FLASH_MS * 2));
    expect(shown()).toEqual(["summary 1"]);

    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    act(() => vi.advanceTimersByTime(ROW_FLASH_MS));
    expect(shown()).toHaveLength(2);

    fireEvent.click(screen.getByRole("button", { name: "Previous" }));
    act(() => vi.advanceTimersByTime(ROW_FLASH_MS * 2));
    expect(shown()).toEqual(["summary 1"]);
    expect(screen.getByText(/step 1 of 3, paused/)).toBeTruthy();
  });
});

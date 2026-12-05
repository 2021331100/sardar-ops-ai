// Owner: Ebratul. Stop (and roll back) a running or stuck remediation: POST /incidents/{id}/stop.
// The server decides what is closed, kept and undone; this file only asks and shows the answer.
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import { Banner, Button, Checkbox, ConfirmDialog, Mono, formatDuration } from "../../ui";
import { errorInfo, useWrite, type HistoryEvent, type Saga, type StopResult } from "./api";

export const STOPPABLE = ["PLANNING", "AWAITING_APPROVAL", "EXECUTING", "VERIFYING"];

/**
 * Steps whose change is still live, read from the history: executed and not undone by a stop since,
 * plus revert PRs that were merged and not compensated. Only used to offer roll back; the server checks again.
 */
export function stepsInEffect(events: HistoryEvent[], sagas: Saga[]): string[] {
  const live = new Set<string>();
  for (const e of events) {
    const id = e.payload?.action_id;
    if (typeof id !== "string") continue;
    if (e.type === "action_executed" && e.payload?.kind !== "escalate" && e.payload?.kind !== "ask_operator") live.add(id);
    if (e.type === "saga_compensated" && e.payload?.direct && e.payload?.compensations?.every((c: { ok: boolean }) => c.ok)) {
      live.delete(id);
    }
  }
  for (const sg of sagas) {
    const merged = sg.steps?.some((st) => st.name === "merge" && st.status === "done");
    if (sg.status === "compensated") live.delete(sg.action_id);
    else if (merged) live.add(sg.action_id);
  }
  return [...live];
}

/** Ticks so a "running for N min" line moves without a new poll result. */
function useNow(everyMs: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), everyMs);
    return () => window.clearInterval(t);
  }, [everyMs]);
  return now;
}

/** How long the incident has been in its current EXECUTING / VERIFYING status, and whether that passed the limit. */
export function useStuck(
  status: string,
  events: HistoryEvent[],
  limits: { stuck_executing_minutes?: number; stuck_verifying_minutes?: number } | undefined,
): { stuck: boolean; minutes: number; limit: number } | null {
  const now = useNow(15_000);
  const limit = status === "EXECUTING" ? limits?.stuck_executing_minutes : status === "VERIFYING" ? limits?.stuck_verifying_minutes : undefined;
  if (!limit) return null;
  const entered = [...events].reverse().find((e) => e.type === "status_changed" && e.payload?.to === status);
  if (!entered) return null;
  const ms = now - new Date(entered.ts).getTime();
  return { stuck: ms >= limit * 60_000, minutes: ms / 60_000, limit };
}

interface StopDialogProps {
  incidentId: string;
  open: boolean;
  /** "stop": stop, roll back optional. "roll_back": the incident is already stopped; undo what is live. */
  mode: "stop" | "roll_back";
  live: string[];
  canRollBack: boolean;
  approvers: string[];
  killSwitch: boolean;
  onClose: () => void;
  onDone: (out: StopResult) => void;
}

export function StopDialog({ incidentId, open, mode, live, canRollBack, approvers, killSwitch, onClose, onDone }: StopDialogProps) {
  const [rollBack, setRollBack] = useState(false);
  const stop = useWrite(
    (v: { reason: string; roll_back: boolean }) => api.post<StopResult>(`/incidents/${incidentId}/stop`, v),
    incidentId,
  );
  const wantRollBack = mode === "roll_back" || rollBack;
  const rollBackBlock = !canRollBack
    ? `Rolling back needs role ${approvers.join(" or ")}`
    : killSwitch
      ? "The kill switch is on: turn it off on the Controls page to roll back"
      : live.length === 0
        ? "No executed step is still in effect"
        : undefined;

  return (
    <ConfirmDialog
      open={open}
      onCancel={() => {
        setRollBack(false);
        stop.reset();
        onClose();
      }}
      title={mode === "roll_back" ? "Roll back the steps still in effect" : "Stop this remediation"}
      description={
        mode === "roll_back"
          ? "Each step still in effect is undone, newest first, to the value it found. A merged revert PR is reverted in Git and resynced. A value someone changed since is left as it is and reported."
          : "The incident goes to ESCALATED now: no step starts after this, pending approvals close and a revert PR nobody merged is closed. Resume and a new plan restart it."
      }
      confirmLabel={wantRollBack ? (mode === "roll_back" ? "Roll back" : "Stop and roll back") : "Stop"}
      tone="danger"
      reasonLabel="Why"
      error={errorInfo(stop.error)?.message}
      loading={stop.isPending}
      onConfirm={async (reason) => {
        const out = await stop.mutateAsync({ reason, roll_back: wantRollBack });
        setRollBack(false);
        onDone(out);
      }}
    >
      {mode === "stop" && (
        <Checkbox
          label="Also roll back the steps already applied"
          hint={
            rollBackBlock ??
            `${live.length} step${live.length === 1 ? "" : "s"} in effect (${live.join(", ")}): each goes back to the value it found`
          }
          checked={rollBack}
          disabled={rollBackBlock !== undefined}
          onChange={setRollBack}
        />
      )}
      {mode === "roll_back" && rollBackBlock && <p className="text-sm text-text-2">{rollBackBlock}</p>}
    </ConfirmDialog>
  );
}

export function StuckBanner({ stuck, status, onStop, stopBlock }: { stuck: { minutes: number; limit: number }; status: string; onStop: () => void; stopBlock?: string }) {
  return (
    <Banner
      tone="warning"
      title={`This step looks stuck: ${status} for ${formatDuration(stuck.minutes * 60_000)}`}
      action={
        <Button variant="danger" onClick={onStop} disabledReason={stopBlock}>
          Stop
        </Button>
      }
    >
      A step normally finishes in seconds. After {stuck.limit} min the worker escalates it to a human; nothing is undone
      by itself. If the worker is down (see Platform), it cannot do that either: Stop hands it over now.
    </Banner>
  );
}

export function StopResultBanner({ out }: { out: StopResult }) {
  const failed = out.undo_failed.length > 0;
  return (
    <Banner tone={failed ? "danger" : "info"} title={out.roll_back ? (failed ? "Stopped; some steps were not rolled back" : "Stopped and rolled back") : "Stopped"}>
      Incident is {out.incident.status}.
      {out.approvals_closed.length > 0 && <> Closed approval{out.approvals_closed.length > 1 ? "s" : ""} {out.approvals_closed.join(", ")}.</>}
      {out.prs_compensated.length > 0 && (
        <> {out.prs_compensated.map((p) => (p.merged ? `Merged revert PR of ${p.action_id} reverted in Git.` : `Revert PR of ${p.action_id} closed.`)).join(" ")}</>
      )}
      {out.prs_kept.map((p) => (
        <span key={p.saga_id} className="mt-1 block">
          <Mono>{p.action_id}</Mono>: {p.note}
        </span>
      ))}
      {out.undone.map((u) => (
        <span key={u.action_id} className="mt-1 block">
          <Mono>{u.action_id}</Mono> undone: {u.message}
        </span>
      ))}
      {out.nothing_to_undo.map((u) => (
        <span key={u.action_id} className="mt-1 block">
          <Mono>{u.action_id}</Mono>: {u.message}
        </span>
      ))}
      {out.undo_failed.map((u) => (
        <span key={u.action_id} className="mt-1 block">
          <Mono>{u.action_id}</Mono> not undone: {u.message}
        </span>
      ))}
    </Banner>
  );
}

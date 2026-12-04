// Owner: Omi. Agent tab: every step the bounded agent took (tool, arguments, digests, guards, tokens),
// every guardrail that fired with the raw model output kept, and a human takeover (R15, R16).
import { useEffect, useState } from "react";
import { api } from "../../api/client";
import {
  Badge,
  Banner,
  Button,
  ConfirmDialog,
  Empty,
  KeyValue,
  Mono,
  Panel,
  ROW_FLASH_MS,
  Skeleton,
  Stat,
  Table,
  Timestamp,
} from "../../ui";
import { errorText, useTrajectory, useWrite, type GateDecision, type TrajectoryStep } from "../cause/api";

const gateTone = (v: string) => (v === "allow" ? "ok" : v === "refuse" || v === "reject" ? "sev1" : "sev2");

function Guards({ gates }: { gates: GateDecision[] }) {
  const notable = gates.filter((g) => g.verdict !== "allow");
  if (!gates.length) return <span className="text-text-3">—</span>;
  if (!notable.length) return <Badge tone="ok">{gates.length} passed</Badge>;
  return (
    <span className="flex flex-wrap gap-1">
      {notable.map((g, i) => (
        <Badge key={i} tone={gateTone(g.verdict)} mono title={g.reason}>
          {g.guard}
        </Badge>
      ))}
    </span>
  );
}

function StepDetail({ s }: { s: TrajectoryStep }) {
  return (
    <div className="flex flex-col gap-3 p-3">
      <KeyValue
        items={[
          { label: "Input digest", value: s.input_digest, mono: true, hint: "sha256 of what the model saw" },
          { label: "Result digest", value: s.result_digest, mono: true },
          { label: "Recorded by", value: `${s.actor} (${s.role})` },
        ]}
      />
      {Object.keys(s.args ?? {}).length > 0 && (
        <pre className="overflow-auto rounded-sm border border-border bg-surface-2 p-2 font-mono text-sm">
          {JSON.stringify(s.args, null, 2)}
        </pre>
      )}
      {s.guardrails.length > 0 && (
        <Table
          label="Guard decisions"
          rows={s.guardrails}
          rowKey={(g) => g.guard}
          columns={[
            { id: "guard", header: "Guard", mono: true, cell: (g) => g.guard },
            { id: "verdict", header: "Verdict", cell: (g) => <Badge tone={gateTone(g.verdict)}>{g.verdict}</Badge> },
            { id: "reason", header: "Reason", cell: (g) => g.reason },
          ]}
        />
      )}
    </div>
  );
}

/** Each attribution attempt starts a new agent run whose step numbers restart at 1. */
function agentRuns(steps: { event_id: string; stage: string; step: number }[]): Map<string, number> {
  const out = new Map<string, number>();
  let run = 0;
  let last = Infinity;
  for (const s of steps) {
    if (s.stage !== "agent") continue;
    if (s.step <= last) run += 1;
    last = s.step;
    out.set(s.event_id, run);
  }
  return out;
}

export default function TrajectoryTab({ incidentId }: { incidentId: string }) {
  const t = useTrajectory(incidentId);
  const [asking, setAsking] = useState(false);
  const [cursor, setCursor] = useState<number | null>(null); // null: show all; n: replay up to step index n
  const [playing, setPlaying] = useState(false); // the replay moves on by itself, one step every ROW_FLASH_MS
  const takeover = useWrite(
    (reason: string) => api.post(`/incidents/${incidentId}/agent/takeover`, { reason }),
    incidentId,
  );

  const count = t.data?.steps.length ?? 0;
  const atEnd = cursor !== null && cursor >= count - 1;
  const running = playing && cursor !== null && !atEnd;
  useEffect(() => {
    if (!running) return;
    // Each step stays highlighted for ROW_FLASH_MS, then the replay moves to the next one.
    const timer = window.setTimeout(() => setCursor((c) => (c === null ? c : c + 1)), ROW_FLASH_MS);
    return () => window.clearTimeout(timer);
  }, [running, cursor]);
  const goTo = (n: number | null) => {
    setPlaying(false); // a manual move pauses the replay
    setCursor(n);
  };
  const play = (from: number) => {
    setCursor(from);
    setPlaying(true);
  };

  if (t.isLoading) return <Skeleton variant="rows" count={6} label="Loading the trajectory" />;
  const loadErr = errorText(t.error);
  if (loadErr || !t.data)
    return (
      <Banner tone="danger" title="Could not load the trajectory">
        {loadErr?.message}
      </Banner>
    );

  const { steps, guardrails, taken_over, tokens } = t.data;
  const agentSteps = steps.filter((s) => s.stage === "agent");
  const runOf = agentRuns(steps);
  const ms = steps.reduce((n, s) => n + (s.duration_ms || 0), 0);

  return (
    <div className="flex flex-col gap-4">
      {taken_over && (
        <Banner tone="info" title="A human has taken over">
          {taken_over}. The agent will not take another step on this incident.
        </Banner>
      )}
      <Panel
        title="Agent run"
        description="The model picks one tool per step; code checks every answer and runs only read tools. Proposals go to a human and the safety chain."
        actions={
          <Button
            variant="secondary"
            onClick={() => setAsking(true)}
            disabledReason={taken_over ? "Already taken over" : undefined}
          >
            Take over
          </Button>
        }
      >
        <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
          <Stat label="Steps" value={steps.length} hint={`${agentSteps.length} by the agent`} />
          <Stat label="Tokens" value={tokens} />
          <Stat label="Time in steps" value={(ms / 1000).toFixed(1)} unit="s" />
          <Stat label="Guardrails fired" value={guardrails.length} />
        </div>
      </Panel>

      <Panel
        title="Steps"
        description={
          cursor === null
            ? undefined
            : `Replay: step ${cursor + 1} of ${steps.length}${running ? `, next in ${ROW_FLASH_MS / 1000} s` : atEnd ? ", finished" : ", paused"}`
        }
        actions={
          cursor === null ? (
            <Button size="sm" variant="secondary" onClick={() => play(0)} disabledReason={steps.length ? undefined : "No steps to replay"}>
              Replay step by step
            </Button>
          ) : (
            <div className="flex gap-2">
              {running ? (
                <Button size="sm" variant="secondary" onClick={() => setPlaying(false)}>
                  Pause
                </Button>
              ) : (
                <Button size="sm" variant="secondary" onClick={() => play(atEnd ? 0 : cursor)}>
                  {atEnd ? "Replay again" : "Play"}
                </Button>
              )}
              <Button size="sm" variant="secondary" onClick={() => goTo(cursor - 1)} disabledReason={cursor === 0 ? "First step" : undefined}>
                Previous
              </Button>
              <Button size="sm" variant="primary" onClick={() => goTo(cursor + 1)} disabledReason={atEnd ? "Last step" : undefined}>
                Next step
              </Button>
              <Button size="sm" variant="ghost" onClick={() => goTo(null)}>
                Show all
              </Button>
            </div>
          )
        }
        flush
      >
        <Table
          label="Trajectory"
          rows={cursor === null ? steps : steps.slice(0, cursor + 1)}
          rowKey={(s) => s.event_id}
          renderExpanded={(s) => <StepDetail s={s} />}
          selectedKey={cursor === null ? undefined : steps[cursor]?.event_id}
          flashKey={cursor === null ? undefined : steps[cursor]?.event_id}
          empty={<Empty title="The agent has not run for this incident" hint="Steps appear while the incident is attributed." />}
          columns={[
            { id: "n", header: "#", numeric: true, cell: (s) => steps.indexOf(s) + 1 },
            {
              id: "stage",
              header: "Stage",
              cell: (s) =>
                runOf.has(s.event_id) ? (
                  <span className="whitespace-nowrap">
                    <Mono>agent</Mono> <span className="text-text-3">run {runOf.get(s.event_id)}, step {s.step}</span>
                  </span>
                ) : (
                  <Mono>{s.stage}</Mono>
                ),
            },
            { id: "tool", header: "Tool", mono: true, cell: (s) => s.tool ?? "—" },
            { id: "summary", header: "What and why", cell: (s) => s.reasoning_summary },
            { id: "guards", header: "Guards", cell: (s) => <Guards gates={s.guardrails} /> },
            { id: "tok", header: "Tokens", numeric: true, cell: (s) => s.tokens_in + s.tokens_out },
            { id: "ms", header: "ms", numeric: true, cell: (s) => s.duration_ms },
            { id: "at", header: "At", cell: (s) => <Timestamp value={s.at} /> },
          ]}
        />
      </Panel>

      <Panel title="Guardrail events" description="The model's raw output is kept exactly as received." flush>
        <Table
          label="Guardrail events"
          rows={guardrails}
          rowKey={(g) => g.event_id}
          renderExpanded={(g) =>
            g.raw ? (
              <pre className="overflow-auto whitespace-pre-wrap p-3 font-mono text-sm">{g.raw}</pre>
            ) : null
          }
          empty={<Empty title="No guardrail fired" />}
          columns={[
            { id: "layer", header: "Layer", mono: true, cell: (g) => g.layer },
            { id: "guard", header: "Guard", mono: true, cell: (g) => g.guard },
            { id: "reason", header: "Reason", cell: (g) => g.reason },
            { id: "model", header: "Model", cell: (g) => (g.model ? <Mono>{g.model}</Mono> : "—") },
            { id: "at", header: "At", cell: (g) => <Timestamp value={g.recorded_at} /> },
          ]}
        />
      </Panel>

      <ConfirmDialog
        open={asking}
        onCancel={() => setAsking(false)}
        onConfirm={async (reason) => {
          await takeover.mutateAsync(reason);
          setAsking(false);
        }}
        title="Take over from the agent"
        description="The agent stops before its next step. Your name and reason go into the incident history."
        confirmLabel="Take over"
        tone="danger"
        loading={takeover.isPending}
        error={errorText(takeover.error)?.message}
      />
    </div>
  );
}

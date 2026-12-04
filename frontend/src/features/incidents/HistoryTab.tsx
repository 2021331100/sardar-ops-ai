// Owner: Sagor. Full audit trail of the incident (and its plans/actions via correlation_id): actor, role,
// BST time, before -> after. Filter: decision (a human acted) / processing (pipeline) / agent (trajectory).
import { useState } from "react";
import { Empty, Panel, Skeleton, Timeline, type TimelineItem, type Tone } from "../../ui";
import { eventLabel, eventReason, useHistory, type HistoryCategory, type HistoryEvent } from "./api";

const FILTERS: { id: HistoryCategory | "all"; label: string }[] = [
  { id: "all", label: "All" },
  { id: "decision", label: "Decisions" },
  { id: "processing", label: "Processing" },
  { id: "agent", label: "Agent" },
];

function tone(e: HistoryEvent): Tone {
  if (/refused|failed|timed_out|rejected|flagged|guardrail|declined|compensated/.test(e.type)) return "sev2";
  if (/resolved|verified|granted|confirmed/.test(e.type)) return "ok";
  if (e.category === "decision") return "accent";
  if (e.category === "agent") return "info";
  return "neutral";
}

function show(v: unknown): string {
  if (v === null || v === undefined) return "—";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

function toItem(e: HistoryEvent): TimelineItem {
  const hasChange = "from" in e.payload && "to" in e.payload;
  const where = e.entity_id !== e.correlation_id && e.entity_type !== "incident" ? ` (${e.entity_id})` : "";
  return {
    id: e.id,
    ts: e.ts,
    actor: e.actor,
    role: e.role,
    type: `${eventLabel(e.type)}${where}`,
    note: eventReason(e),
    before: hasChange ? show(e.payload.from) : undefined,
    after: hasChange ? show(e.payload.to) : undefined,
    tone: tone(e),
  };
}

export default function HistoryTab({ incidentId }: { incidentId: string }) {
  const [filter, setFilter] = useState<HistoryCategory | "all">("all");
  const { data, isLoading, isError, error } = useHistory(incidentId, filter === "all" ? undefined : filter);

  return (
    <Panel
      title="History"
      description="append-only; every event, who did it and why"
      actions={
        <div className="flex gap-1" role="group" aria-label="Filter history">
          {FILTERS.map((f) => (
            <button
              key={f.id}
              type="button"
              aria-pressed={filter === f.id}
              onClick={() => setFilter(f.id)}
              className={`h-6 rounded-sm border px-2 text-sm ${
                filter === f.id ? "border-accent bg-accent-soft text-accent" : "border-border bg-surface text-text-2 hover:bg-surface-2"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>
      }
    >
      {isLoading ? (
        <Skeleton variant="rows" count={6} label="Loading history" />
      ) : isError ? (
        <Empty title="Could not load history" hint={(error as Error).message} />
      ) : (
        <Timeline
          items={[...(data ?? [])].reverse().map(toItem)}
          empty={<Empty title="No events in this category" />}
        />
      )}
    </Panel>
  );
}

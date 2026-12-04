import type { ReactNode } from "react";
import { cx } from "./lib/cx";
import type { TimeInput } from "./lib/time";
import type { Tone } from "./Badge";
import { DiffValue } from "./DiffValue";
import { Empty } from "./Empty";
import { Timestamp } from "./Timestamp";

export interface TimelineItem {
  id: string;
  ts: TimeInput;
  /** e.g. "auto-agent", "sre-demo" */
  actor: string;
  /** e.g. "agent", "sre" */
  role?: string;
  /** Event type, e.g. "action_refused" */
  type: string;
  note?: ReactNode;
  before?: ReactNode;
  after?: ReactNode;
  /** Colours the marker: refusals sev1, approvals ok, and so on. */
  tone?: Tone;
}

export interface TimelineProps {
  items: TimelineItem[];
  /** Simulation clock, for the relative age on hover. */
  now?: TimeInput;
  empty?: ReactNode;
  className?: string;
}

const marker: Record<Tone, string> = {
  neutral: "bg-text-3",
  accent: "bg-accent",
  sev1: "bg-sev1",
  sev2: "bg-sev2",
  sev3: "bg-sev3",
  ok: "bg-ok",
  info: "bg-info",
};

/** Event history: time, actor · role, type, note, before → after. Oldest first unless the caller sorts otherwise. */
export function Timeline({ items, now, empty, className }: TimelineProps) {
  if (items.length === 0) return <>{empty ?? <Empty title="No events recorded yet." />}</>;
  return (
    <ol className={cx("m-0 list-none p-0", className)}>
      {items.map((item, i) => (
        <li key={item.id} className="grid grid-cols-[16px_minmax(0,1fr)] gap-x-3 sm:grid-cols-[180px_16px_minmax(0,1fr)]">
          <div className="col-start-2 row-start-1 pt-2 text-sm text-text-2 sm:col-start-auto sm:row-start-auto">
            <Timestamp value={item.ts} now={now} />
          </div>
          <div className="relative col-start-1 row-span-2 row-start-1 flex justify-center sm:col-start-auto sm:row-span-1 sm:row-start-auto" aria-hidden>
            {i < items.length - 1 && <span className="absolute top-4 bottom-0 w-px bg-border" />}
            {i > 0 && <span className="absolute top-0 h-3 w-px bg-border" />}
            <span className={cx("relative mt-2.5 h-2.5 w-2.5 rounded-full ring-2 ring-surface", marker[item.tone ?? "neutral"])} />
          </div>
          <div className="col-start-2 min-w-0 pb-2 sm:col-start-auto sm:py-2">
            <div className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-mono text-sm font-medium text-text">{item.type}</span>
              <span className="text-sm text-text-2">
                {item.actor}
                {item.role && <span className="text-text-3"> · {item.role}</span>}
              </span>
            </div>
            {item.note && <div className="text-text">{item.note}</div>}
            {(item.before !== undefined || item.after !== undefined) && (
              <div className="mt-0.5">
                <DiffValue before={item.before} after={item.after} />
              </div>
            )}
          </div>
        </li>
      ))}
    </ol>
  );
}

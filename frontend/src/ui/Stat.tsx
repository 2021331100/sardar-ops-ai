import type { ReactNode } from "react";
import { cx } from "./lib/cx";

export interface StatProps {
  label: ReactNode;
  value: ReactNode;
  /** e.g. "×", "%", "req/s" */
  unit?: ReactNode;
  /** e.g. "+3.1× vs prior window". The caller decides whether it is good or bad. */
  delta?: ReactNode;
  deltaTone?: "good" | "bad" | "neutral";
  /** One line of context: window, threshold, source. */
  hint?: ReactNode;
  className?: string;
}

const deltaClass = { good: "text-ok", bad: "text-sev1", neutral: "text-text-2" };

/** A small figure with its label. Not a KPI card: no border, no icon, no big number. */
export function Stat({ label, value, unit, delta, deltaTone = "neutral", hint, className }: StatProps) {
  return (
    <div className={cx("min-w-0", className)}>
      <div className="truncate text-sm text-text-2">{label}</div>
      <div className="flex items-baseline gap-1.5">
        <span className="text-md font-semibold tabular-nums text-text">{value}</span>
        {unit && <span className="text-sm text-text-2">{unit}</span>}
        {delta && <span className={cx("text-sm tabular-nums", deltaClass[deltaTone])}>{delta}</span>}
      </div>
      {hint && <div className="truncate text-sm text-text-3">{hint}</div>}
    </div>
  );
}

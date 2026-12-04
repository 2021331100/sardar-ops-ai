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
  /** Colour the figure itself when its state is the point: sev1 for a breach, ok for within target. */
  tone?: "sev1" | "sev2" | "ok" | "info" | "accent";
  /** One line of context: window, threshold, source. */
  hint?: ReactNode;
  className?: string;
}

const deltaClass = { good: "text-ok", bad: "text-sev1", neutral: "text-text-2" };
const valueClass = { sev1: "text-sev1", sev2: "text-sev2", ok: "text-ok", info: "text-info", accent: "text-accent" };

/** A figure with its label. Not a KPI card: no border, no icon, no hero number; 22px (text-lg) at most. */
export function Stat({ label, value, unit, delta, deltaTone = "neutral", tone, hint, className }: StatProps) {
  return (
    <div className={cx("min-w-0", className)}>
      <div className="truncate text-sm font-medium text-text-3">{label}</div>
      <div className="mt-0.5 flex items-baseline gap-1.5">
        <span className={cx("text-lg font-semibold tabular-nums tracking-[-0.01em]", tone ? valueClass[tone] : "text-text")}>{value}</span>
        {unit && <span className="text-sm text-text-2">{unit}</span>}
        {delta && <span className={cx("text-sm tabular-nums", deltaClass[deltaTone])}>{delta}</span>}
      </div>
      {hint && <div className="truncate text-sm text-text-3">{hint}</div>}
    </div>
  );
}

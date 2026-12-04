import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";
import { SECTION, type SectionFamily } from "./sections";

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
  /** Section colour: a tinted card, for a row of figures that belong to one section. */
  color?: SectionFamily;
  /** Small icon beside the label. */
  icon?: LucideIcon;
  /** No card: just the label and the figure (inside a dense table or a KeyValue-like row). */
  plain?: boolean;
  className?: string;
}

const deltaClass = { good: "text-ok", bad: "text-sev1", neutral: "text-text-2" };
const valueClass = { sev1: "text-sev1", sev2: "text-sev2", ok: "text-ok", info: "text-info", accent: "text-accent" };
// A figure whose state is the point also marks its card's left edge, so a breach is seen before it is read.
const edgeClass = { sev1: "border-l-sev1", sev2: "border-l-sev2", ok: "border-l-ok", info: "border-l-info", accent: "border-l-accent" };

/** A figure with its label, as a small card. Not a hero KPI: 26px (text-lg) at most, no decoration. */
export function Stat({ label, value, unit, delta, deltaTone = "neutral", tone, hint, color, icon: Icon, plain, className }: StatProps) {
  const sec = color ? SECTION[color] : undefined;
  return (
    <div
      className={cx(
        "min-w-0",
        !plain &&
          cx(
            "rounded-md border px-4 py-3.5 transition-[border-color,box-shadow] duration-200 ease-out hover:shadow-raised",
            sec ? cx(sec.soft, sec.border) : "border-border bg-surface shadow-panel hover:border-border-strong",
            tone && cx("border-l-4", edgeClass[tone]),
          ),
        className,
      )}
    >
      <div className={cx("flex items-center gap-1.5 truncate text-sm font-medium", sec ? sec.text : "text-text-2")}>
        {Icon && <Icon size={16} aria-hidden className="shrink-0" />}
        <span className="truncate">{label}</span>
      </div>
      <div className="mt-1 flex flex-wrap items-baseline gap-x-1.5">
        <span className={cx("text-lg font-semibold tabular-nums tracking-[-0.01em]", tone ? valueClass[tone] : "text-text")}>{value}</span>
        {unit && <span className="text-sm text-text-2">{unit}</span>}
        {delta && <span className={cx("text-sm tabular-nums", deltaClass[deltaTone])}>{delta}</span>}
      </div>
      {hint && <div className="mt-0.5 truncate text-sm text-text-3">{hint}</div>}
    </div>
  );
}

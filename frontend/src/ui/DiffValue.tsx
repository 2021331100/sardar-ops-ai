import type { ReactNode } from "react";
import { cx } from "./lib/cx";

export interface DiffValueProps {
  before: ReactNode;
  after: ReactNode;
  /** Mono by default: diffs are usually config values. */
  mono?: boolean;
  /** Appended to both sides, e.g. "×" or "%". */
  unit?: string;
  className?: string;
}

const blank = (v: ReactNode) => v === null || v === undefined || v === "";

/**
 * `200 → 20`. The old value is grey, not struck through: it is history, not an error.
 */
export function DiffValue({ before, after, mono = true, unit, className }: DiffValueProps) {
  const show = (v: ReactNode) =>
    blank(v) ? (
      <span className="text-text-3">—</span>
    ) : (
      <>
        {v}
        {unit}
      </>
    );
  return (
    <span className={cx("inline-flex items-baseline gap-1.5 whitespace-nowrap", mono && "font-mono text-sm tabular-nums", className)}>
      <span className="text-text-3">{show(before)}</span>
      <span aria-label="changed to" className="text-text-3">
        →
      </span>
      <span className="font-medium text-text">{show(after)}</span>
    </span>
  );
}

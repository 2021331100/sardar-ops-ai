import { cx } from "./lib/cx";

export interface SkeletonProps {
  /** text: a paragraph of bars · rows: table-height rows (--row-height, 44px) */
  variant?: "text" | "rows";
  /** Number of lines or rows. */
  count?: number;
  label?: string;
  className?: string;
}

const widths = ["100%", "92%", "78%", "86%", "64%"];

/** Placeholder while data loads. A slow pulse, switched off for reduced motion. */
export function Skeleton({ variant = "text", count = 3, label = "Loading", className }: SkeletonProps) {
  const bar = "rounded-sm bg-surface-2 animate-pulse motion-reduce:animate-none";
  return (
    <div role="status" aria-label={label} aria-busy="true" className={cx("flex flex-col", variant === "text" ? "gap-2" : "", className)}>
      {Array.from({ length: count }, (_, i) =>
        variant === "rows" ? (
          <div key={i} className="flex h-[var(--row-height)] items-center gap-4 border-b border-border px-4">
            <div className={cx(bar, "h-3 w-20")} />
            <div className={cx(bar, "h-3 flex-1")} style={{ maxWidth: widths[i % widths.length] }} />
            <div className={cx(bar, "h-3 w-16")} />
          </div>
        ) : (
          <div key={i} className={cx(bar, "h-3")} style={{ width: widths[i % widths.length] }} />
        ),
      )}
      <span className="sr-only">{label}</span>
    </div>
  );
}

import { cx } from "./lib/cx";

export interface SparklineProps {
  /** null = no data (scrape gap); the line breaks there instead of dropping to zero. */
  values: Array<number | null>;
  width?: number;
  height?: number;
  /** Dashed reference line, e.g. the page burn threshold. */
  threshold?: number;
  /** Text colour class for the line, e.g. "text-accent" or "text-sev1". */
  className?: string;
  /** Required: a sparkline has no axes, so say what it shows. */
  label: string;
}

/** Tiny inline trend. Drawn with currentColor, so it follows the token colour of `className`. */
export function Sparkline({ values, width = 96, height = 24, threshold, className = "text-accent", label }: SparklineProps) {
  const nums = values.filter((v): v is number => typeof v === "number" && Number.isFinite(v));
  const pad = 2;
  if (nums.length === 0) {
    return (
      <svg width={width} height={height} role="img" aria-label={`${label}: no data`} className="text-text-3">
        <line x1={pad} x2={width - pad} y1={height / 2} y2={height / 2} stroke="currentColor" strokeDasharray="2 3" />
      </svg>
    );
  }
  const lo = Math.min(...nums, threshold ?? Infinity);
  const hi = Math.max(...nums, threshold ?? -Infinity);
  const span = hi - lo || 1;
  const step = values.length > 1 ? (width - pad * 2) / (values.length - 1) : 0;
  const x = (i: number) => pad + i * step;
  const y = (v: number) => height - pad - ((v - lo) / span) * (height - pad * 2);

  let d = "";
  let pen = false;
  values.forEach((v, i) => {
    if (typeof v !== "number" || !Number.isFinite(v)) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  });

  let lastIdx = values.length - 1;
  while (lastIdx >= 0 && typeof values[lastIdx] !== "number") lastIdx--;
  const last = lastIdx >= 0 ? (values[lastIdx] as number) : undefined;

  return (
    <svg width={width} height={height} role="img" aria-label={`${label}: latest ${last ?? "no data"}`} className={cx("shrink-0", className)}>
      {threshold !== undefined && (
        <line x1={pad} x2={width - pad} y1={y(threshold)} y2={y(threshold)} className="text-sev1" stroke="currentColor" strokeWidth={1} strokeDasharray="3 2" />
      )}
      <path d={d} fill="none" stroke="currentColor" strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" />
      {last !== undefined && <circle cx={x(lastIdx)} cy={y(last)} r={2} fill="currentColor" />}
    </svg>
  );
}

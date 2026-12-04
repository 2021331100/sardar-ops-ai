// Owner: Milon. Small, token-only visual marks for the SLO, Impact and Scenarios views.
// Every mark carries its number as text next to it: colour adds meaning, never replaces it.
import type { ReactNode } from "react";
import { Tooltip, cx } from "../../ui";
import { burn, int, pct } from "./format";

export type VizTone = "accent" | "sev1" | "sev2" | "sev3" | "ok" | "info" | "muted";

const fill: Record<VizTone, string> = {
  accent: "bg-accent",
  sev1: "bg-sev1",
  sev2: "bg-sev2",
  sev3: "bg-sev3",
  ok: "bg-ok",
  info: "bg-info",
  muted: "bg-border-strong",
};

const clamp01 = (x: number) => (Number.isFinite(x) ? Math.min(1, Math.max(0, x)) : 0);

/** A thin horizontal meter: one value against its full scale. */
export function Meter({
  value,
  tone = "accent",
  label,
  height = 6,
  marker,
  className,
}: {
  /** 0..1 of the track */
  value: number;
  tone?: VizTone;
  /** accessible name, e.g. "Budget left 82%" */
  label: string;
  height?: number;
  /** optional reference tick on the track, 0..1 (e.g. an objective) */
  marker?: number;
  className?: string;
}) {
  return (
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(clamp01(value) * 100)}
      className={cx("relative w-full overflow-hidden rounded-full bg-surface-3", className)}
      style={{ height }}
    >
      <div className={cx("h-full rounded-full", fill[tone])} style={{ width: `${clamp01(value) * 100}%` }} />
      {marker !== undefined && (
        <div className="absolute inset-y-0 w-0.5 bg-text" style={{ left: `calc(${clamp01(marker) * 100}% - 1px)` }} aria-hidden />
      )}
    </div>
  );
}

/** Budget left: green while healthy, amber under a half, red under a tenth. */
export function budgetTone(remaining: number): VizTone {
  if (remaining < 0.1) return "sev1";
  if (remaining < 0.5) return "sev2";
  return "ok";
}

export function BudgetMeter({ remaining, compact }: { remaining: number; compact?: boolean }) {
  return (
    <div className={cx("flex items-center gap-2", compact ? "min-w-32" : "min-w-44")}>
      <Meter value={remaining} tone={budgetTone(remaining)} label={`Budget left ${pct(remaining, 1)}`} className="flex-1" />
      <span className="w-14 shrink-0 text-right font-mono tabular-nums">{pct(remaining, 1)}</span>
    </div>
  );
}

/** Log position for burn rates: 0.1× at the left edge, `max` at the right. */
function logPos(x: number | null, max: number): number {
  if (x === null || x <= 0) return 0;
  const lo = Math.log10(0.1);
  return clamp01((Math.log10(Math.max(x, 0.1)) - lo) / (Math.log10(max) - lo));
}

/** Rounds a burn axis up to the next power of ten (10×, 100×, 1000×). */
export function burnAxisMax(values: (number | null | undefined)[], thresholds: number[]): number {
  const top = Math.max(10, ...values.map((v) => v ?? 0), ...thresholds.map((t) => t * 1.5));
  return 10 ** Math.ceil(Math.log10(top));
}

/**
 * One burn-ladder tier as a bullet: long window (accent, thick) and short window
 * (grey, thin) on a log scale, the page threshold as a red tick. Pages only when both
 * bars cross the tick.
 */
export function BurnBullet({
  long,
  short,
  threshold,
  max,
  firing,
}: {
  long: number | null;
  short: number | null;
  threshold: number;
  max: number;
  firing: boolean;
}) {
  return (
    <Tooltip
      content={
        <span className="font-mono tabular-nums">
          long {burn(long)} · short {burn(short)} · page at {threshold}×
        </span>
      }
      className="flex w-full"
    >
      <div
        className="relative h-5 w-full min-w-40 rounded-sm bg-surface-2"
        role="img"
        aria-label={`Long ${burn(long)}, short ${burn(short)}, page at ${threshold}×, ${firing ? "firing" : "below"}`}
      >
        <div className={cx("absolute left-0 top-1 h-2 rounded-r-sm", firing ? "bg-sev1" : "bg-accent")} style={{ width: `${logPos(long, max) * 100}%` }} />
        <div className="absolute left-0 top-3.5 h-1 rounded-r-sm bg-text-2" style={{ width: `${logPos(short, max) * 100}%` }} />
        <div className="absolute inset-y-0 w-0.5 bg-sev1" style={{ left: `calc(${logPos(threshold, max) * 100}% - 1px)` }} />
      </div>
    </Tooltip>
  );
}

/** Log-scale tick labels under a column of BurnBullets. */
export function BurnAxis({ max }: { max: number }) {
  const ticks: number[] = [];
  for (let v = 0.1; v <= max * 1.0001; v *= 10) ticks.push(Number(v.toPrecision(1)));
  return (
    <div className="relative h-4 w-full min-w-40 text-sm text-text-3" aria-hidden>
      {ticks.map((t) => {
        const p = logPos(t, max) * 100;
        return (
          <span
            key={t}
            className="absolute font-mono tabular-nums"
            style={{ left: `${p}%`, transform: p === 0 ? undefined : p >= 99 ? "translateX(-100%)" : "translateX(-50%)" }}
          >
            {t}×
          </span>
        );
      })}
    </div>
  );
}

export interface BarRow {
  key: string;
  label: ReactNode;
  value: number;
  /** text shown at the end of the row; defaults to the value */
  display?: ReactNode;
  tone?: VizTone;
  hint?: ReactNode;
}

/** Ranked horizontal bars: label on the left, bar, value on the right. One scale for all rows. */
export function BarList({
  rows,
  max,
  labelWidth = "sm:w-48",
  valueWidth = "sm:w-36",
  empty = "Nothing to show.",
}: {
  rows: BarRow[];
  max?: number;
  labelWidth?: string;
  valueWidth?: string;
  empty?: ReactNode;
}) {
  if (!rows.length) return <p className="m-0 text-text-3">{empty}</p>;
  const top = max ?? Math.max(...rows.map((r) => r.value), 0);
  return (
    <ul className="m-0 flex list-none flex-col gap-2 p-0">
      {rows.map((r) => (
        // narrow screens: label and value share the first line, the bar takes the full second line
        <li key={r.key} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 sm:flex sm:gap-y-0">
          <span
            className={cx("min-w-0 max-w-full shrink-0 truncate font-mono", labelWidth)}
            title={typeof r.label === "string" ? r.label : undefined}
          >
            {r.label}
          </span>
          <div className="relative order-last col-span-2 h-4 rounded-sm bg-surface-2 sm:order-none sm:min-w-24 sm:flex-1">
            <div
              className={cx("h-full rounded-r-sm", fill[r.tone ?? "accent"])}
              style={{ width: `${top > 0 ? Math.max(clamp01(r.value / top) * 100, r.value > 0 ? 0.8 : 0) : 0}%` }}
            />
          </div>
          <span className={cx("max-w-full shrink-0 whitespace-nowrap text-right font-mono tabular-nums", valueWidth)}>
            {r.display ?? int(r.value)}
          </span>
          {r.hint && <span className="col-span-2 truncate text-sm text-text-3 sm:w-40 sm:shrink-0">{r.hint}</span>}
        </li>
      ))}
    </ul>
  );
}

export interface Segment {
  key: string;
  label: string;
  value: number;
  tone: VizTone;
}

/** One 100% bar split into parts, with a legend that names each part and its count. */
export function SplitBar({ segments, label, height = 14 }: { segments: Segment[]; label: string; height?: number }) {
  const total = segments.reduce((s, x) => s + Math.max(0, x.value), 0);
  return (
    <figure className="m-0 flex flex-col gap-2">
      <div className="flex w-full gap-0.5 overflow-hidden rounded-sm bg-surface-3" style={{ height }} role="img" aria-label={label}>
        {total > 0 &&
          segments
            .filter((s) => s.value > 0)
            .map((s) => (
              <div
                key={s.key}
                title={`${s.label}: ${int(s.value)} (${pct(s.value / total, 1)})`}
                className={cx("h-full", fill[s.tone])}
                style={{ width: `${(s.value / total) * 100}%`, minWidth: 2 }}
              />
            ))}
      </div>
      <figcaption className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-text-2">
        {segments.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span className={cx("inline-block size-2.5 rounded-sm", fill[s.tone])} aria-hidden />
            {s.label}
            <span className="font-mono tabular-nums text-text">{int(s.value)}</span>
            {total > 0 && <span className="font-mono tabular-nums text-text-3">{pct(s.value / total, 1)}</span>}
          </span>
        ))}
      </figcaption>
    </figure>
  );
}

/** Section heading inside a panel body: names a figure without another bordered box. */
export function FigureTitle({ children, hint }: { children: ReactNode; hint?: ReactNode }) {
  return (
    <div className="mb-2 flex flex-wrap items-baseline gap-x-2">
      <h3 className="m-0 text-base font-semibold text-text">{children}</h3>
      {hint && <span className="text-sm text-text-3">{hint}</span>}
    </div>
  );
}

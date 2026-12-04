import { cx } from "./lib/cx";
import { formatBst, formatBstTime, formatRelative, formatUtc, toDate, type TimeInput } from "./lib/time";

export interface TimestampProps {
  value: TimeInput | null | undefined;
  /**
   * The simulation clock (ScenarioRun.sim_now). Needed for "4 min ago";
   * without it only absolute times are shown, never the browser's wall clock.
   */
  now?: TimeInput;
  /** full: "03 Dec 02:01:00 BST" · time: "02:01:00" */
  format?: "full" | "time";
  /** Also print the relative age inline: "03 Dec 02:01:00 BST · 4 min ago". */
  showRelative?: boolean;
  className?: string;
}

/** BST on screen; UTC and the relative age on hover. */
export function Timestamp({ value, now, format = "full", showRelative, className }: TimestampProps) {
  if (value === null || value === undefined || value === "") {
    return <span className={cx("text-text-3", className)}>—</span>;
  }
  const d = toDate(value);
  if (Number.isNaN(d.getTime())) {
    return (
      <span className={cx("text-sev1", className)} title="Unparseable timestamp">
        {String(value)}
      </span>
    );
  }
  const relative = now !== undefined ? formatRelative(d, now) : "";
  const title = relative ? `${formatUtc(d)} · ${relative}` : formatUtc(d);
  return (
    <time dateTime={d.toISOString()} title={title} className={cx("whitespace-nowrap tabular-nums", className)}>
      {format === "time" ? formatBstTime(d) : formatBst(d)}
      {showRelative && relative && <span className="text-text-3"> · {relative}</span>}
    </time>
  );
}

import { ChartLine, GitCommitHorizontal, ScrollText, Search, Waypoints, type LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";

/** Matches EvidenceKind in CONTRACTS.md §3. */
export type EvidenceKind = "metric" | "log" | "span" | "change" | "query";

const icons: Record<EvidenceKind, LucideIcon> = {
  metric: ChartLine,
  log: ScrollText,
  span: Waypoints,
  change: GitCommitHorizontal,
  query: Search,
};

export interface EvidenceLinkProps {
  kind: EvidenceKind | string;
  id: string;
  /** Short note after the ID, e.g. "upstream_cx_overflow". */
  note?: string;
  /** Opens the evidence, usually in a Drawer. Without it the ID renders as plain text. */
  onOpen?: (ref: { kind: string; id: string }) => void;
  className?: string;
}

/** A kind icon and a mono ID that opens the underlying metric, log line, span, change or query. */
export function EvidenceLink({ kind, id, note, onOpen, className }: EvidenceLinkProps) {
  const Icon = icons[kind as EvidenceKind] ?? Search;
  const body = (
    <>
      <Icon size={14} aria-hidden className="shrink-0" />
      <span className="font-mono text-sm">{id}</span>
      {note && <span className="text-sm text-text-2">{note}</span>}
    </>
  );
  const base = "inline-flex max-w-full items-center gap-1 rounded-sm align-baseline";
  if (!onOpen) {
    return (
      <span className={cx(base, "text-text-2", className)} title={`${kind} evidence`}>
        {body}
      </span>
    );
  }
  return (
    <button
      type="button"
      onClick={() => onOpen({ kind, id })}
      aria-label={`Open ${kind} evidence ${id}`}
      className={cx(
        base,
        "border border-accent-border bg-accent-soft px-1.5 py-px text-accent-hover transition-colors duration-150 hover:border-accent hover:bg-accent-soft-hover",
        className,
      )}
    >
      {body}
    </button>
  );
}

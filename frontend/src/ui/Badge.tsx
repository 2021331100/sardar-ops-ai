import type { ReactNode } from "react";
import { cx } from "./lib/cx";
import { Tooltip } from "./Tooltip";
import { SECTION, type SectionFamily } from "./sections";

export type Tone = "neutral" | "accent" | "sev1" | "sev2" | "sev3" | "ok" | "info";

export interface BadgeProps {
  children: ReactNode;
  tone?: Tone;
  /**
   * soft = tinted background with a tinted edge (default); solid = filled; outline = neutral pill with a
   * coloured dot; dot = tinted background with a coloured dot (states: the colour and the word together).
   */
  variant?: "soft" | "solid" | "outline" | "dot";
  mono?: boolean;
  /**
   * A section colour instead of a meaning tone, for a word that names a kind of thing (an action kind, a
   * guard, an autonomy level) rather than a state. Soft and dot variants only.
   */
  color?: SectionFamily;
  title?: string;
  className?: string;
}

const soft: Record<Tone, string> = {
  neutral: "border-border bg-surface-2 text-text-2",
  accent: "border-accent-border bg-accent-soft text-accent",
  sev1: "border-sev1-border bg-sev1-soft text-sev1",
  sev2: "border-sev2-border bg-sev2-soft text-sev2",
  sev3: "border-sev3-border bg-sev3-soft text-sev3",
  ok: "border-ok-border bg-ok-soft text-ok",
  info: "border-info-border bg-info-soft text-info",
};

const solid: Record<Tone, string> = {
  neutral: "border-text-2 bg-text-2 text-on-accent",
  accent: "border-accent bg-accent text-on-accent",
  sev1: "border-sev1 bg-sev1 text-on-accent",
  sev2: "border-sev2 bg-sev2 text-on-accent",
  sev3: "border-sev3 bg-sev3 text-on-accent",
  ok: "border-ok bg-ok text-on-accent",
  info: "border-info bg-info text-on-accent",
};

const dot: Record<Tone, string> = {
  neutral: "bg-text-3",
  accent: "bg-accent",
  sev1: "bg-sev1",
  sev2: "bg-sev2",
  sev3: "bg-sev3",
  ok: "bg-ok",
  info: "bg-info",
};

export function Badge({ children, tone = "neutral", variant = "soft", mono, color, title, className }: BadgeProps) {
  const sec = color && (variant === "soft" || variant === "dot") ? SECTION[color] : undefined;
  return (
    <span
      title={title}
      className={cx(
        "inline-flex h-7 items-center gap-1.5 whitespace-nowrap rounded-badge border px-2.5 text-sm font-medium leading-none",
        mono && "font-mono",
        sec ? cx(sec.soft, sec.border, sec.text) : (variant === "soft" || variant === "dot") && soft[tone],
        variant === "solid" && solid[tone],
        variant === "outline" && "border-border bg-surface text-text",
        className,
      )}
    >
      {(variant === "outline" || variant === "dot") && (
        <span aria-hidden className={cx("h-2 w-2 shrink-0 rounded-full", sec ? sec.dotBg : dot[tone])} />
      )}
      {children}
    </span>
  );
}

/* ---------------- Severity ---------------- */

export type SeverityValue = "SEV-1" | "SEV-2" | "SEV-3" | "UNATTRIBUTED";

const severityStyle: Record<SeverityValue, { tone: Tone; variant: BadgeProps["variant"]; title: string }> = {
  "SEV-1": { tone: "sev1", variant: "solid", title: "User-visible failures burning the error budget above the page threshold" },
  "SEV-2": { tone: "sev2", variant: "soft", title: "Degradation confined to a subset: a canary, a pod, a route or an internal dependency" },
  "SEV-3": { tone: "sev3", variant: "soft", title: "Anomaly with no measured user-visible impact" },
  UNATTRIBUTED: { tone: "neutral", variant: "soft", title: "Evidence does not support a specific cause" },
};

export function SeverityBadge({ severity, className }: { severity: SeverityValue | string; className?: string }) {
  const style = severityStyle[severity as SeverityValue];
  if (!style) {
    return (
      <Badge tone="neutral" mono title="Unknown severity value" className={className}>
        {severity}
      </Badge>
    );
  }
  return (
    <Badge tone={style.tone} variant={style.variant} title={style.title} className={cx("font-mono", className)}>
      {severity === "UNATTRIBUTED" ? "Unattributed" : severity}
    </Badge>
  );
}

/* ---------------- Status (Section 9 lifecycle) ---------------- */

export type StatusValue =
  | "DETECTED"
  | "ATTRIBUTING"
  | "ATTRIBUTED"
  | "NEEDS_REVIEW"
  | "PLANNING"
  | "AWAITING_APPROVAL"
  | "EXECUTING"
  | "VERIFYING"
  | "RESOLVED"
  | "ESCALATED";

const statusStyle: Record<StatusValue, { tone: Tone; label: string }> = {
  DETECTED: { tone: "info", label: "Detected" },
  ATTRIBUTING: { tone: "info", label: "Attributing" },
  ATTRIBUTED: { tone: "info", label: "Attributed" },
  NEEDS_REVIEW: { tone: "sev2", label: "Needs review" },
  PLANNING: { tone: "neutral", label: "Planning" },
  AWAITING_APPROVAL: { tone: "sev2", label: "Awaiting approval" },
  EXECUTING: { tone: "accent", label: "Executing" },
  VERIFYING: { tone: "accent", label: "Verifying" },
  RESOLVED: { tone: "ok", label: "Resolved" },
  ESCALATED: { tone: "sev1", label: "Escalated" },
};

export function StatusBadge({ status, className }: { status: StatusValue | string; className?: string }) {
  const style = statusStyle[status as StatusValue] ?? { tone: "neutral" as Tone, label: status };
  return (
    <Badge tone={style.tone} variant="dot" title={status} className={className}>
      {style.label}
    </Badge>
  );
}

/* ---------------- Safety classification (R4) ---------------- */

export type IdempotencyValue = "idempotent" | "non-idempotent" | "irreversible";

const idempotencyStyle: Record<IdempotencyValue, { tone: Tone; label: string }> = {
  idempotent: { tone: "ok", label: "Idempotent" },
  "non-idempotent": { tone: "sev2", label: "Non-idempotent" },
  irreversible: { tone: "sev1", label: "Irreversible" },
};

export interface SafetyBadgeProps {
  idempotencyClass: IdempotencyValue | string;
  reversible: boolean;
  /** reversibility_note, shown on hover. */
  note?: string;
  className?: string;
}

export function SafetyBadge({ idempotencyClass, reversible, note, className }: SafetyBadgeProps) {
  const style = idempotencyStyle[idempotencyClass as IdempotencyValue] ?? { tone: "neutral" as Tone, label: idempotencyClass };
  const content = (
    <span className={cx("inline-flex items-center gap-1", className)}>
      <Badge tone={style.tone}>{style.label}</Badge>
      <Badge tone={reversible ? "ok" : "sev1"} variant="dot" title={reversible ? "Reversible" : "Not reversible"}>
        {reversible ? "Reversible ✓" : "Reversible ✗"}
      </Badge>
    </span>
  );
  return note ? <Tooltip content={note}>{content}</Tooltip> : content;
}

/* ---------------- Autonomy (Section 20) ---------------- */

export type AutonomyValue = "L0" | "L1" | "L2" | "L3";

const autonomyLabel: Record<AutonomyValue, string> = {
  L0: "Observe",
  L1: "Suggest",
  L2: "Act with approval",
  L3: "Act within guardrails",
};

// One colour per level, from watching (slate) to acting alone (tea green), so the four read apart at a glance.
const autonomyColor: Record<AutonomyValue, SectionFamily> = { L0: "slate", L1: "sky", L2: "ochre", L3: "leaf" };

export function AutonomyBadge({ level, className }: { level: AutonomyValue | string; className?: string }) {
  const label = autonomyLabel[level as AutonomyValue];
  return (
    <Badge color={autonomyColor[level as AutonomyValue] ?? "slate"} className={className}>
      <span className="font-mono">{level}</span>
      {label && <span className="font-normal">{label}</span>}
    </Badge>
  );
}

/* ---------------- Approval state ---------------- */

export type ApprovalValue = "not_required" | "pending" | "approved" | "rejected" | "timed_out";

const approvalStyle: Record<ApprovalValue, { tone: Tone; label: string }> = {
  not_required: { tone: "neutral", label: "No approval needed" },
  pending: { tone: "sev2", label: "Approval pending" },
  approved: { tone: "ok", label: "Approved" },
  rejected: { tone: "sev1", label: "Rejected" },
  timed_out: { tone: "sev1", label: "Approval timed out" },
};

export function ApprovalBadge({ state, className }: { state: ApprovalValue | string; className?: string }) {
  const style = approvalStyle[state as ApprovalValue] ?? { tone: "neutral" as Tone, label: state };
  return (
    <Badge tone={style.tone} className={className}>
      {style.label}
    </Badge>
  );
}

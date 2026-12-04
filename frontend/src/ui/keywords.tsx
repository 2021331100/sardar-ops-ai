/**
 * Keyword chips: the words an operator scans for (an action kind, a guard) each carry a colour family,
 * so "roll_back" or "self_heal_ownership" is found by colour before it is read. A family groups words
 * that do the same kind of thing; it never says whether something passed or failed (verdicts and
 * states keep the meaning tones on Badge).
 *
 * Unknown words fall back to slate, so a new kind from the backend still renders.
 */
import type { ReactNode } from "react";
import { Badge } from "./Badge";
import type { SectionFamily } from "./sections";

/** What a remediation step does, from gentlest to a person taking over. */
const ACTION_FAMILY: Record<string, SectionFamily> = {
  // ask the dependency again, or renew what expired
  retry_with_backoff: "sky",
  refresh: "sky",
  refresh_credentials: "sky",
  // shape traffic around the fault
  circuit_break: "teal",
  circuit_break_single_route: "teal",
  fall_back: "teal",
  // undo the change: directly or through Git
  roll_back: "indigo",
  open_revert_pr: "indigo",
  merge_revert_pr: "indigo",
  // take capacity out of the fault's way
  quarantine: "ochre",
  load_shed: "ochre",
  // hand to a person (the Approvals colour)
  escalate: "plum",
  ask_operator: "plum",
};

/** What a safety guard protects. */
const GUARD_FAMILY: Record<string, SectionFamily> = {
  // a person's recent or declared work
  human_recency: "plum",
  emergency: "plum",
  approval: "plum",
  // the GitOps controller that owns the object
  self_heal_ownership: "sky",
  sync_window: "sky",
  // the step itself
  idempotency: "teal",
  blast_radius: "ochre",
  // the limits set on the Controls page (its colour)
  autonomy: "indigo",
  action_budget: "indigo",
  kill_switch: "indigo",
};

export const actionKindColor = (kind: string): SectionFamily => ACTION_FAMILY[kind] ?? "slate";
export const guardColor = (guard: string): SectionFamily => GUARD_FAMILY[guard] ?? "slate";

export interface KeywordProps {
  children: ReactNode;
  color?: SectionFamily;
  /** Shown on hover: what the word means. */
  title?: string;
  className?: string;
}

/** A mono word in a tinted chip: a field name, a tool, any identifier worth spotting in a sentence. */
export function Keyword({ children, color = "slate", title, className }: KeywordProps) {
  return (
    <Badge mono color={color} title={title} className={className}>
      {children}
    </Badge>
  );
}

/** A remediation step's kind, coloured by what it does (ACTION_FAMILY). */
export function ActionKindBadge({ kind, className }: { kind: string; className?: string }) {
  return (
    <Keyword color={actionKindColor(kind)} title="Remediation step" className={className}>
      {kind}
    </Keyword>
  );
}

/** A safety guard's name, coloured by what it protects (GUARD_FAMILY). */
export function GuardBadge({ guard, className }: { guard: string; className?: string }) {
  return (
    <Keyword color={guardColor(guard)} title="Safety guard" className={className}>
      {guard}
    </Keyword>
  );
}

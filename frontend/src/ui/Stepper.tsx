import type { ReactNode } from "react";
import { AlertTriangle, Check, Hand, LoaderCircle } from "lucide-react";
import { cx } from "./lib/cx";

/**
 * done: finished. active: the system is working on it. waiting: a person must act. blocked: refused or
 * escalated. upcoming: not reached yet.
 */
export type StepState = "done" | "active" | "waiting" | "blocked" | "upcoming";

export interface StepItem {
  id: string;
  label: ReactNode;
  /** One short line under the label: what happened or what is needed. */
  detail?: ReactNode;
  state: StepState;
  /** Makes the step a button, e.g. to open the tab where that step is handled. */
  onSelect?: () => void;
}

export interface StepperProps {
  steps: StepItem[];
  /** Accessible name of the list, e.g. "Incident workflow". */
  label: string;
  className?: string;
}

const dot: Record<StepState, string> = {
  done: "border-ok bg-ok text-on-accent",
  active: "border-accent bg-accent-soft text-accent",
  waiting: "border-sev2 bg-sev2-soft text-sev2",
  blocked: "border-sev1 bg-sev1-soft text-sev1",
  upcoming: "border-border-strong bg-surface text-text-3",
};

const word: Record<StepState, string> = {
  done: "Done",
  active: "In progress",
  waiting: "Needs you",
  blocked: "Stopped",
  upcoming: "Not started",
};

const wordTone: Record<StepState, string> = {
  done: "text-ok",
  active: "text-accent",
  waiting: "text-sev2",
  blocked: "text-sev1",
  upcoming: "text-text-3",
};

function Marker({ state, n }: { state: StepState; n: number }) {
  return (
    <span
      aria-hidden
      className={cx(
        "relative z-10 inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 font-mono text-sm font-semibold tabular-nums",
        dot[state],
      )}
    >
      {state === "done" ? (
        <Check size={16} strokeWidth={3} />
      ) : state === "active" ? (
        <LoaderCircle size={16} className="animate-spin motion-reduce:animate-none" />
      ) : state === "waiting" ? (
        <Hand size={15} />
      ) : state === "blocked" ? (
        <AlertTriangle size={15} />
      ) : (
        n
      )}
    </span>
  );
}

/**
 * A numbered workflow: one row on wide screens, a vertical list on narrow ones. The line between two
 * steps turns green once the earlier one is done, so progress reads at a glance.
 */
export function Stepper({ steps, label, className }: StepperProps) {
  return (
    <ol aria-label={label} className={cx("m-0 flex list-none flex-col gap-0 p-0 lg:flex-row", className)}>
      {steps.map((s, i) => {
        const last = i === steps.length - 1;
        const current = s.state === "active" || s.state === "waiting" || s.state === "blocked";
        const body = (
          <>
            <Marker state={s.state} n={i + 1} />
            <span className="flex min-w-0 flex-col lg:items-center lg:text-center">
              <span className={cx("text-sm", current ? "font-semibold text-text" : s.state === "done" ? "font-medium text-text" : "text-text-2")}>
                {s.label}
              </span>
              <span className={cx("text-sm", wordTone[s.state])}>{word[s.state]}</span>
              {s.detail && <span className="text-sm text-text-3 lg:max-w-[10rem]">{s.detail}</span>}
            </span>
          </>
        );
        const inner = cx(
          "flex w-full min-w-0 items-start gap-3 rounded-sm px-2 py-2 text-left lg:flex-col lg:items-center lg:gap-2",
          current && "bg-surface-2",
        );
        return (
          <li key={s.id} aria-current={current ? "step" : undefined} className="relative flex min-w-0 flex-1">
            {!last && (
              <span
                aria-hidden
                className={cx(
                  "absolute z-0",
                  // vertical connector under the marker; horizontal one through the marker's centre
                  "left-[23px] top-10 bottom-0 w-0.5 lg:left-[calc(50%+16px)] lg:right-[calc(-50%+16px)] lg:top-[23px] lg:bottom-auto lg:h-0.5 lg:w-auto",
                  s.state === "done" ? "bg-ok" : "bg-border",
                )}
              />
            )}
            {s.onSelect ? (
              <button
                type="button"
                onClick={s.onSelect}
                className={cx(inner, !current && "bg-transparent", "cursor-pointer border-0 hover:bg-surface-2 focus-visible:outline-2 focus-visible:outline-accent")}
              >
                {body}
              </button>
            ) : (
              <div className={inner}>{body}</div>
            )}
          </li>
        );
      })}
    </ol>
  );
}

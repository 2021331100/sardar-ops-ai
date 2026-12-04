import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";
import { cx } from "./lib/cx";

export interface EmptyProps {
  /** What has not happened, in one line: "No incidents for this run." */
  title: ReactNode;
  /** What to do next: "Replay a scenario from Scenarios to generate one." */
  hint?: ReactNode;
  action?: ReactNode;
  icon?: LucideIcon;
  className?: string;
}

export function Empty({ title, hint, action, icon: Icon, className }: EmptyProps) {
  return (
    <div className={cx("flex items-start gap-3 px-5 py-8", className)}>
      {Icon && (
        <span aria-hidden className="inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-sm bg-surface-3 text-text-2">
          <Icon size={20} />
        </span>
      )}
      <div className="min-w-0">
        <p className="m-0 font-medium text-text">{title}</p>
        {hint && <p className="m-0 text-sm text-text-2">{hint}</p>}
        {action && <div className="mt-3">{action}</div>}
      </div>
    </div>
  );
}
